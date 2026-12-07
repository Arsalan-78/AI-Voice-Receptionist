"""
POST /vapi/webhook — Vapi Server URL & Custom Tools webhook handler.

Handles the complete Vapi Server URL lifecycle:
- `tool-calls` / `function-call`: Executes `check_availability` & `save_booking`
  and returns `{"results": [{"toolCallId": ..., "result": "<json>"}]}`.
- `assistant-request`: Returns dynamic assistant overrides with today's live date/time.
- `end-of-call-report`: Persists call transcript, duration, and outcome to `call_logs`.
- `status-update` / `hang` / `speech-update`: Acknowledges cleanly with HTTP 200.
"""
import json
from typing import Any
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Booking, CallLog, CallOutcome
from app.db.session import get_db
from app.services.booking_service import check_availability, save_booking
from app.services.vapi_service import build_receptionist_system_prompt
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
    model_config = ConfigDict(extra="allow")

    type: str = Field(default="tool-calls", description="Vapi message type")
    toolCallList: list[dict[str, Any]] | None = Field(default=None, description="Vapi list of tool calls")
    toolCalls: list[dict[str, Any]] | None = Field(default=None, description="Alternative Vapi list of tool calls")
    functionCall: VapiFunctionCallPayload | None = None
    call: dict[str, Any] | None = Field(default=None, description="Vapi call metadata")


class VapiWebhookRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    message: VapiMessage


# ── Helpers ───────────────────────────────────────────────────────────────────

def _extract_caller_phone(call_data: dict[str, Any]) -> str:
    customer_data = call_data.get("customer") or {}
    if isinstance(customer_data, dict):
        return str(customer_data.get("number") or call_data.get("from") or "unknown")
    return str(call_data.get("from") or "unknown")


def _parse_transcript_for_storage(msg: dict[str, Any]) -> list[dict[str, str]]:
    """Normalize Vapi end-of-call-report transcript/messages into [{role, content}]."""
    artifact = msg.get("artifact") or {}
    messages = artifact.get("messages") or msg.get("messages")
    if isinstance(messages, list) and messages:
        normalized = []
        for item in messages:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "unknown")
            content = str(item.get("message") or item.get("content") or "").strip()
            if content:
                normalized.append({"role": role, "content": content})
        if normalized:
            return normalized

    raw = artifact.get("transcript") or msg.get("transcript") or ""
    if isinstance(raw, str) and raw.strip():
        lines = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("AI:"):
                lines.append({"role": "assistant", "content": line[3:].strip()})
            elif line.startswith("User:"):
                lines.append({"role": "user", "content": line[5:].strip()})
            else:
                lines.append({"role": "unknown", "content": line})
        return lines
    return []


async def _persist_end_of_call_report(
    msg_dict: dict[str, Any],
    caller_phone: str,
    db: AsyncSession,
) -> None:
    """Save end-of-call-report into PostgreSQL `call_logs`."""
    duration = msg_dict.get("durationSeconds")
    if duration is None:
        duration = msg_dict.get("durationMs")
        if isinstance(duration, (int, float)):
            duration = duration / 1000.0

    ended_reason = str(msg_dict.get("endedReason") or "").lower()
    transcript = _parse_transcript_for_storage(msg_dict)

    # Determine outcome: check if caller has a recent confirmed booking, else map endedReason
    outcome = CallOutcome.fallback
    if caller_phone != "unknown":
        recent_booking = (
            await db.execute(
                select(Booking)
                .where(Booking.caller_number == caller_phone)
                .order_by(Booking.created_at.desc())
                .limit(1)
            )
        ).scalars().first()
        if recent_booking:
            outcome = CallOutcome.booked

    if outcome != CallOutcome.booked and any(
        k in ended_reason for k in ("hangup", "silence", "no-answer", "busy", "error")
    ):
        outcome = CallOutcome.abandoned

    log_row = CallLog(
        caller_number=caller_phone,
        transcript=transcript,
        duration_seconds=float(duration) if isinstance(duration, (int, float)) else None,
        outcome=outcome,
    )
    db.add(log_row)
    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.exception("Failed to persist end-of-call-report to call_logs", exc_info=exc)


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
    summary="Vapi Server URL & Custom Tools Webhook",
)
@limiter.limit(f"{settings.rate_limit_per_minute}/minute")
async def vapi_webhook(
    request: Request,
    payload: VapiWebhookRequest,
    x_vapi_secret: str | None = Header(default=None, alias="x-vapi-secret"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Vapi Server URL endpoint.
    Authenticates requests with x-vapi-secret and handles tool calls,
    assistant-request, end-of-call-report, and status events.
    """
    # 1. Authenticate incoming request via VAPI_WEBHOOK_SECRET
    if not x_vapi_secret or x_vapi_secret != settings.vapi_webhook_secret:
        logger.warning("Unauthorized webhook access attempt: invalid or missing secret")
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    msg = payload.message
    msg_dict = msg.model_dump()
    call_data = msg.call or {}
    caller_phone = _extract_caller_phone(call_data)

    # 2. Handle non-tool Vapi Server URL lifecycle events
    if msg.type == "assistant-request":
        logger.info("Handling Vapi assistant-request", extra={"caller_phone": caller_phone})
        return {
            "assistant": {
                "firstMessage": (
                    f"Thank you for calling {settings.business_name}. "
                    "How may I help you book an appointment today?"
                ),
                "model": {
                    "provider": "groq",
                    "model": settings.groq_model,
                    "temperature": settings.groq_temperature,
                    "messages": [
                        {
                            "role": "system",
                            "content": build_receptionist_system_prompt(),
                        }
                    ],
                },
            }
        }

    if msg.type == "end-of-call-report":
        logger.info("Persisting Vapi end-of-call-report", extra={"caller_phone": caller_phone})
        await _persist_end_of_call_report(msg_dict, caller_phone, db)
        return {"ok": True}

    if msg.type in ("status-update", "hang", "speech-update", "conversation-update", "transcript"):
        return {"ok": True}

    # 3. Collect tool calls from toolCallList, toolCalls, or legacy functionCall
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

    # 4. Process each tool call and format results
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

        try:
            exec_result = await dispatch_single_tool(
                tool_name=tool_name,
                tool_args=parsed_args,
                caller_phone=caller_phone,
                db=db,
            )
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

    return {"results": results_list}
