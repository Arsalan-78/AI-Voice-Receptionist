"""
GET /call-logs — paginated list of real Vapi calls for the admin view.
Proxies Vapi Calls API securely server-side. Never exposes private key to client.
"""
from typing import Any
import httpx
from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime

from app.config import get_settings
from app.db.models import Booking
from app.db.session import get_db
from app.utils.logging_config import get_logger

router = APIRouter()
logger = get_logger(__name__)
settings = get_settings()

VAPI_BASE_URL = "https://api.vapi.ai"


def _safe_dict(val: Any, key: str, default="Unknown") -> str:
    """Safely extract a key from a value that might be a dict or empty string."""
    if isinstance(val, dict):
        return val.get(key, default)
    return default


def _get_vapi_headers():
    if not settings.vapi_private_api_key:
        logger.error("VAPI_PRIVATE_API_KEY is not configured.")
        raise HTTPException(status_code=500, detail="Vapi API key not configured")
    return {"Authorization": f"Bearer {settings.vapi_private_api_key}"}


class BookingInfo(BaseModel):
    service: str
    date: str
    time: str
    status: str


class CallLogOut(BaseModel):
    id: str
    caller_number: str
    duration_seconds: float | None = None
    outcome: str | None = None
    status: str | None = None
    created_at: str | None = None
    ended_reason: str | None = None
    booking: BookingInfo | None = None
    has_recording: bool = False
    has_transcript: bool = False
    call_type: str | None = None
    cost: float | None = None


class CallLogListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[CallLogOut]


@router.get("", response_model=CallLogListResponse, summary="List Vapi call logs")
async def list_call_logs(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Results per page"),
    db: AsyncSession = Depends(get_db),
):
    """Fetch call history from Vapi and join with local bookings."""
    headers = _get_vapi_headers()

    try:
        async with httpx.AsyncClient(base_url=VAPI_BASE_URL, timeout=15.0) as client:
            resp = await client.get("/call", headers=headers, params={"limit": 100})
    except httpx.RequestError as e:
        logger.error(f"Vapi request failed: {e}")
        raise HTTPException(status_code=502, detail="Unable to load call history right now.")

    if resp.status_code != 200:
        logger.error(f"Vapi API error: {resp.status_code} - {resp.text[:200]}")
        raise HTTPException(status_code=502, detail="Unable to load call history right now.")

    calls = resp.json()
    if not isinstance(calls, list):
        logger.error(f"Unexpected Vapi response format: {type(calls)}")
        raise HTTPException(status_code=502, detail="Unexpected response from Vapi.")

    # Fetch recent bookings to associate with calls
    stmt = select(Booking).order_by(Booking.created_at.desc()).limit(200)
    recent_bookings = (await db.execute(stmt)).scalars().all()

    mapped_calls = []
    for c in calls:
        if not isinstance(c, dict):
            continue

        # customer can be an empty string OR a dict {number: ...}
        customer = c.get("customer", "")
        caller_number = _safe_dict(customer, "number") if isinstance(customer, dict) else "Unknown"

        # Calculate duration from startedAt / endedAt
        duration = None
        started_at = c.get("startedAt")
        ended_at = c.get("endedAt")
        if started_at and ended_at:
            try:
                start_dt = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                end_dt = datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
                duration = (end_dt - start_dt).total_seconds()
            except Exception:
                pass

        # Transcript: Vapi returns a plain string for webCall type
        transcript_val = c.get("transcript", "")
        has_transcript = bool(transcript_val and isinstance(transcript_val, str) and len(transcript_val) > 10)

        # Recording
        recording_url = c.get("recordingUrl", "")
        has_recording = bool(recording_url and isinstance(recording_url, str))

        # Try to match booking by caller number (if available) OR by proximity in time
        matched_booking = None
        if caller_number != "Unknown":
            matched_booking = next(
                (b for b in recent_bookings if b.caller_number == caller_number), None
            )

        booking_data = None
        if matched_booking:
            booking_data = BookingInfo(
                service=matched_booking.service,
                date=str(matched_booking.requested_date),
                time=str(matched_booking.requested_time),
                status=matched_booking.status.value,
            )

        mapped_calls.append(CallLogOut(
            id=c.get("id", ""),
            caller_number=caller_number,
            duration_seconds=duration,
            outcome=c.get("endedReason"),
            status=c.get("status"),
            created_at=started_at or c.get("createdAt"),
            ended_reason=c.get("endedReason"),
            booking=booking_data,
            has_recording=has_recording,
            has_transcript=has_transcript,
            call_type=c.get("type"),
            cost=c.get("cost"),
        ))

    # Manual pagination
    total = len(mapped_calls)
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    paginated_items = mapped_calls[start_idx:end_idx]

    return CallLogListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=paginated_items,
    )


@router.get("/{call_id}", summary="Get call details from Vapi")
async def get_call_details(call_id: str):
    """Retrieve full call details and transcript from Vapi."""
    headers = _get_vapi_headers()

    try:
        async with httpx.AsyncClient(base_url=VAPI_BASE_URL, timeout=15.0) as client:
            resp = await client.get(f"/call/{call_id}", headers=headers)
    except httpx.RequestError as e:
        logger.error(f"Vapi request failed: {e}")
        raise HTTPException(status_code=502, detail="Failed to fetch call details")

    if resp.status_code != 200:
        logger.error(f"Vapi API error: {resp.status_code} - {resp.text[:200]}")
        raise HTTPException(status_code=502, detail="Failed to fetch call details")

    data = resp.json()

    # Parse transcript string into structured messages for the UI.
    # Vapi webCall transcript is a plain string like "AI: ...\nUser: ..."
    raw_transcript = data.get("transcript", "")
    structured_transcript = []
    if raw_transcript and isinstance(raw_transcript, str):
        for line in raw_transcript.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("AI:"):
                structured_transcript.append({"role": "assistant", "message": line[3:].strip()})
            elif line.startswith("User:"):
                structured_transcript.append({"role": "user", "message": line[5:].strip()})
            else:
                # Fallback — include as-is
                structured_transcript.append({"role": "unknown", "message": line})

    # Normalise customer field
    customer = data.get("customer", "")
    caller_number = _safe_dict(customer, "number") if isinstance(customer, dict) else "Unknown"

    return {
        "id": data.get("id"),
        "type": data.get("type"),
        "status": data.get("status"),
        "startedAt": data.get("startedAt"),
        "endedAt": data.get("endedAt"),
        "createdAt": data.get("createdAt"),
        "endedReason": data.get("endedReason"),
        "cost": data.get("cost"),
        "caller_number": caller_number,
        "recordingUrl": data.get("recordingUrl"),  # only used to determine has_recording; not exposed as direct signed URL
        "has_recording": bool(data.get("recordingUrl")),
        "transcript": structured_transcript,
    }


@router.get("/{call_id}/recording", summary="Proxy Vapi call recording")
async def get_call_recording(call_id: str):
    """
    Securely proxy the recording URL.
    Vapi's /mono-recording returns a 302 redirect to a signed storage URL.
    We capture that URL and redirect the browser to it — never exposing the private key.
    """
    headers = _get_vapi_headers()

    try:
        async with httpx.AsyncClient(base_url=VAPI_BASE_URL, timeout=15.0) as client:
            resp = await client.get(
                f"/call/{call_id}/mono-recording",
                headers=headers,
                follow_redirects=False,
            )
    except httpx.RequestError as e:
        logger.error(f"Vapi recording request failed: {e}")
        raise HTTPException(status_code=502, detail="Failed to retrieve recording")

    if resp.status_code in (301, 302, 303, 307, 308):
        redirect_url = resp.headers.get("location")
        if redirect_url:
            return RedirectResponse(url=redirect_url)

    # If Vapi gives us a direct recording URL in the call object,
    # fall back to fetching the call and using its recordingUrl
    try:
        async with httpx.AsyncClient(base_url=VAPI_BASE_URL, timeout=15.0) as client:
            call_resp = await client.get(f"/call/{call_id}", headers=headers)
        if call_resp.status_code == 200:
            call_data = call_resp.json()
            recording_url = call_data.get("recordingUrl")
            if recording_url:
                return RedirectResponse(url=recording_url)
    except Exception:
        pass

    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Recording not found or not ready yet")

    logger.error(f"Vapi Recording API error: {resp.status_code} - {resp.text[:200]}")
    raise HTTPException(status_code=502, detail="Failed to retrieve recording")
