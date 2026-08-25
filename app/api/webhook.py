"""
POST /vapi/webhook — Vapi Custom Tools webhook handler.

Complies strictly with Vapi's Tool Calls Webhook specification:
- Receives message.toolCallList or message.toolCalls (or functionCall fallback).
- Authenticates using the configured VAPI_WEBHOOK_SECRET (via x-vapi-secret header).
- Processes every tool call in the request.
- Returns HTTP 200 with structured results array:
  {
    "results": [
      {
        "toolCallId": "<tool_call_id>",
        "result": "<single-line stringified JSON result>"
      }
    ]
  }
"""
import json
from typing import Any
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import get_db
from app.services.booking_service import check_availability, save_booking
from app.utils.logging_config import get_logger

router = APIRouter()
settings = get_settings()
logger = get_logger(__name__)

# ── Rate limiter ──────────────────────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address)


# ── Vapi payload schemas ──────────────────────────────────────────────────────

class VapiFunctionCallPayload(BaseModel):
    name: str = Field(..., description="Name of the function to invoke")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Function arguments")


class VapiMessage(BaseModel):
    type: str = Field(default="tool-calls", description="Vapi message type (e.g. 'tool-calls', 'function-call')")
    toolCallList: list[dict[str, Any]] | None = Field(default=None, description="Vapi list of tool calls")
    toolCalls: list[dict[str, Any]] | None = Field(default=None, description="Alternative Vapi list of tool calls")
    functionCall: VapiFunctionCallPayload | None = None
    call: dict[str, Any] | None = Field(default=None, description="Vapi call metadata")


class VapiWebhookRequest(BaseModel):
    message: VapiMessage


# ── Single Tool Dispatcher ───────────────────────────────────────────────────

async def dispatch_single_tool(
    tool_name: str,
    tool_args: dict[str, Any],
    caller_phone: str,
    db: AsyncSession,
) -> dict[str, Any]:
    """Execute business logic for a single tool call and return dictionary."""
    if tool_name == "check_availability":
        service = tool_args.get("service")
        date_val = tool_args.get("date")
        time_val = tool_args.get("time")

        if not service or not date_val or not time_val:
            return {
                "available": False,
                "error": "Missing required arguments: service, date, and time are required.",
                "message": "Please provide service, date, and time.",
            }
        return await check_availability(
            db=db,
            service=str(service),
            date_str=str(date_val),
            time_str=str(time_val),
        )

    elif tool_name == "save_booking":
        service = tool_args.get("service")
        date_val = tool_args.get("date")
        time_val = tool_args.get("time")
        customer_name = tool_args.get("customer_name")
        customer_phone = tool_args.get("customer_phone") or caller_phone

        if not service or not date_val or not time_val or not customer_name:
            return {
                "success": False,
                "error": "Missing required arguments: service, date, time, and customer_name are required.",
            }
        return await save_booking(
            db=db,
            service=str(service),
            date_str=str(date_val),
            time_str=str(time_val),
            customer_name=str(customer_name),
            customer_phone=str(customer_phone),
        )

    logger.warning("Unknown tool invoked: %s", tool_name)
    return {
        "error": f"Unknown tool: '{tool_name}'",
        "message": f"Tool '{tool_name}' is not supported.",
    }


# ── Route ─────────────────────────────────────────────────────────────────────

@router.post(
    "/webhook",
    summary="Vapi Custom Tools Webhook",
)
@limiter.limit(f"{settings.rate_limit_per_minute}/minute")
async def vapi_webhook(
    request: Request,
    payload: VapiWebhookRequest,
    x_vapi_secret: str | None = Header(default=None, alias="x-vapi-secret"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Vapi custom tools webhook endpoint.
    Authenticates requests with x-vapi-secret and returns Vapi tool result structure.
    """
    # 1. Authenticate incoming request via VAPI_WEBHOOK_SECRET
    if not x_vapi_secret or x_vapi_secret != settings.vapi_webhook_secret:
        logger.warning("Unauthorized webhook access attempt: invalid or missing secret")
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    msg = payload.message
    call_data = msg.call or {}
    customer_data = call_data.get("customer", {})
    caller_phone = customer_data.get("number") or call_data.get("from") or "unknown"

    # 2. Collect tool calls from toolCallList, toolCalls, or legacy functionCall
    incoming_tools: list[dict[str, Any]] = []

    if msg.toolCallList and len(msg.toolCallList) > 0:
        incoming_tools = msg.toolCallList
    elif msg.toolCalls and len(msg.toolCalls) > 0:
        incoming_tools = msg.toolCalls
    elif msg.functionCall:
        incoming_tools = [
            {
                "id": "legacy_call",
                "function": {
                    "name": msg.functionCall.name,
                    "arguments": msg.functionCall.parameters or {},
                },
            }
        ]

    if not incoming_tools:
        logger.warning("No tool calls found in Vapi message payload", extra={"msg_type": msg.type})
        return {
            "results": [
                {
                    "toolCallId": "unknown",
                    "error": "No valid tool calls found in payload"
                }
            ]
        }

    # 3. Process each tool call and format results
    results_list: list[dict[str, str]] = []

    for tool in incoming_tools:
        tool_id = str(tool.get("id") or "call_unknown")
        fn_obj = tool.get("function", {})
        tool_name = fn_obj.get("name") or tool.get("name") or ""
        raw_args = fn_obj.get("arguments") or tool.get("parameters") or {}

        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args)
            except Exception:
                parsed_args = {}
        else:
            parsed_args = dict(raw_args)

        logger.info(
            "Executing Vapi tool call",
            extra={
                "tool_call_id": tool_id,
                "tool_name": tool_name,
                "caller_phone": caller_phone,
                "tool_args": parsed_args,
            },
        )

        # Execute tool
        try:
            exec_result = await dispatch_single_tool(
                tool_name=tool_name,
                tool_args=parsed_args,
                caller_phone=caller_phone,
                db=db,
            )
            # Vapi specification: result should be a single-line string
            result_str = json.dumps(exec_result, separators=(",", ":"))
            results_list.append({
                "toolCallId": tool_id,
                "result": result_str,
            })
        except Exception as exc:
            logger.exception("Unexpected error executing tool %s", tool_name, exc_info=exc)
            results_list.append({
                "toolCallId": tool_id,
                "error": f"Internal execution error: {str(exc)}",
            })

    # 4. Return standard Vapi tool response format
    return {"results": results_list}
