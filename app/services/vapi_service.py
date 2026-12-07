"""
Vapi.ai integration service:
- Builds the dynamic receptionist system prompt with live date, hours, and services.
- Defines custom Vapi server tools (check_availability, save_booking).
- Creates or updates the Vapi Assistant via the Vapi REST API.
"""
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.config import get_settings
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

VAPI_BASE_URL = "https://api.vapi.ai"
_DAY_NAMES = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]


def _salon_now() -> datetime:
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.business_timezone)
        return datetime.now(tz)
    except ZoneInfoNotFoundError:
        return datetime.now(timezone.utc)


def _format_business_hours_for_prompt(business_hours: dict[int, dict[str, str]]) -> str:
    lines: list[str] = []
    for idx, day_name in enumerate(_DAY_NAMES):
        hrs = business_hours.get(idx) or {}
        if hrs.get("open") and hrs.get("close"):
            lines.append(f"- {day_name}: {hrs['open']} to {hrs['close']}")
        else:
            lines.append(f"- {day_name}: Closed")
    return "\n".join(lines)


def build_receptionist_system_prompt(now: datetime | None = None) -> str:
    """Build the receptionist system prompt grounded in live salon config and date."""
    settings = get_settings()
    current_dt = now or _salon_now()
    services_list = ", ".join(settings.available_services)
    hours_text = _format_business_hours_for_prompt(settings.business_hours)

    return (
        f"You are the friendly, concise AI voice receptionist for {settings.business_name}.\n"
        f"Current date and time ({settings.business_timezone}): "
        f"{current_dt.strftime('%A, %Y-%m-%d %H:%M')}.\n\n"
        f"Available services: {services_list}.\n"
        f"Business hours:\n{hours_text}\n\n"
        "Booking rules:\n"
        "1. Greet the caller warmly and ask how you can help.\n"
        "2. Collect the requested service, preferred date (YYYY-MM-DD), and time (HH:MM in 24h format).\n"
        "3. ALWAYS call `check_availability` before confirming any slot.\n"
        "4. If unavailable, offer the returned `alternative_times` naturally.\n"
        "5. Once a slot is available, ask for the caller's full name and confirm their phone number.\n"
        "6. Call `save_booking` only after the caller confirms the service, date, time, and name.\n"
        "7. Keep responses brief, natural for spoken audio, and never invent availability."
    )


def build_vapi_tools(server_url: str, secret: str) -> list[dict[str, Any]]:
    """Build Vapi custom tool definitions pointing to our FastAPI /vapi/webhook."""
    server_cfg: dict[str, Any] = {"url": server_url}
    if secret:
        server_cfg["secret"] = secret

    return [
        {
            "type": "function",
            "async": False,
            "server": server_cfg,
            "function": {
                "name": "check_availability",
                "description": (
                    "Check if a salon service is available on a given date and time. "
                    "Must be called before booking."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "service": {
                            "type": "string",
                            "description": "Requested treatment, e.g. haircut, facial, manicure, pedicure, massage, hair-color.",
                        },
                        "date": {
                            "type": "string",
                            "description": "Appointment date in YYYY-MM-DD format.",
                        },
                        "time": {
                            "type": "string",
                            "description": "Appointment time in 24-hour HH:MM format.",
                        },
                    },
                    "required": ["service", "date", "time"],
                },
            },
        },
        {
            "type": "function",
            "async": False,
            "server": server_cfg,
            "function": {
                "name": "save_booking",
                "description": (
                    "Save a confirmed appointment after checking availability and confirming details with the caller."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "service": {
                            "type": "string",
                            "description": "Confirmed salon service.",
                        },
                        "date": {
                            "type": "string",
                            "description": "Confirmed date in YYYY-MM-DD format.",
                        },
                        "time": {
                            "type": "string",
                            "description": "Confirmed time in 24-hour HH:MM format.",
                        },
                        "customer_name": {
                            "type": "string",
                            "description": "Caller's full name.",
                        },
                        "customer_phone": {
                            "type": "string",
                            "description": "Caller's phone number.",
                        },
                    },
                    "required": ["service", "date", "time", "customer_name"],
                },
            },
        },
    ]


def build_assistant_payload(server_url: str) -> dict[str, Any]:
    """Build the complete Vapi Assistant configuration payload."""
    settings = get_settings()
    tools = build_vapi_tools(server_url=server_url, secret=settings.vapi_webhook_secret)

    server_cfg: dict[str, Any] = {"url": server_url}
    if settings.vapi_webhook_secret:
        server_cfg["secret"] = settings.vapi_webhook_secret

    return {
        "name": f"{settings.business_name} Receptionist",
        "firstMessage": f"Thank you for calling {settings.business_name}. How may I help you book an appointment today?",
        "server": server_cfg,
        "serverMessages": [
            "tool-calls",
            "end-of-call-report",
            "status-update",
        ],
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
            "tools": tools,
        },
    }


async def sync_vapi_assistant(
    server_url: str,
    assistant_id: str | None = None,
) -> dict[str, Any]:
    """
    Create a new Vapi Assistant or update an existing one via Vapi REST API.
    """
    settings = get_settings()
    if not settings.vapi_private_api_key:
        raise RuntimeError("VAPI_PRIVATE_API_KEY is not configured in .env")

    target_id = (assistant_id or settings.vapi_assistant_id or "").strip()
    payload = build_assistant_payload(server_url=server_url)
    headers = {
        "Authorization": f"Bearer {settings.vapi_private_api_key}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(base_url=VAPI_BASE_URL, timeout=20.0) as client:
        if target_id:
            resp = await client.patch(f"/assistant/{target_id}", json=payload, headers=headers)
        else:
            resp = await client.post("/assistant", json=payload, headers=headers)

    if resp.status_code not in (200, 201):
        logger.error("Vapi assistant sync failed: %s - %s", resp.status_code, resp.text[:300])
        raise RuntimeError(f"Vapi API error ({resp.status_code}): {resp.text[:300]}")

    return resp.json()
