"""
LangGraph node functions.

Each node:
  1. Receives the current BookingState
  2. Does its work (LLM call, DB query, etc.)
  3. Returns a partial state dict

Nodes use MOCKED responses in Step 3; real Groq calls are wired in Step 4.
"""
from __future__ import annotations

from typing import Any

from app.config import get_settings
from app.graph.state import BookingState
from app.utils.logging_config import get_logger

settings = get_settings()
logger = get_logger(__name__)

MAX_DATETIME_RETRIES = 2


# ── Helper ────────────────────────────────────────────────────────────────────

def _append_message(role: str, content: str) -> list[dict]:
    return [{"role": role, "content": content}]


# ── Node: greeting ────────────────────────────────────────────────────────────

async def greeting_node(state: BookingState) -> dict:
    logger.info("Node: greeting", extra={"caller": state.get("caller_number")})
    text = (
        f"Thank you for calling {settings.business_name}! "
        "How can I help you today? I can book appointments for haircuts, "
        "facials, manicures, pedicures, massages, and hair-color treatments."
    )
    return {
        "current_node": "greeting",
        "next_response": text,
        "messages": _append_message("assistant", text),
    }


# ── Node: collect_service ─────────────────────────────────────────────────────

async def collect_service_node(state: BookingState) -> dict:
    logger.info("Node: collect_service", extra={"caller": state.get("caller_number")})

    last_user_msg = next(
        (m["content"] for m in reversed(state.get("messages", [])) if m["role"] == "user"),
        "",
    )

    from app.services.groq_client import call_llm

    prompt = f"""
You are an intent extraction AI for a salon/spa. 
The available services are: {', '.join(settings.available_services)}.
Extract the requested service from the user's message.
Reply ONLY with the exact name of the service from the list. If no service is clearly requested, or it's not in the list, reply exactly with "None".
"""
    try:
        response = await call_llm(prompt, last_user_msg, temperature=0.0, max_tokens=100)
        detected_service = response.strip() if response.strip() in settings.available_services else None
    except Exception as exc:
        logger.error(f"LLM extraction failed: {exc}")
        detected_service = None

    if detected_service:
        text = (
            f"Great choice! I can book a {detected_service} for you. "
            "What date would you prefer? For example, 'next Monday' or 'August 30th'."
        )
        return {
            "current_node": "collect_service",
            "service": detected_service,
            "next_response": text,
            "messages": _append_message("assistant", text),
        }

    text = (
        "I'm sorry, I didn't catch the service you're looking for. "
        f"We offer: {', '.join(settings.available_services)}. Which one would you like?"
    )
    return {
        "current_node": "collect_service",
        "service": None,
        "next_response": text,
        "messages": _append_message("assistant", text),
    }


# ── Node: collect_datetime ────────────────────────────────────────────────────

async def collect_datetime_node(state: BookingState) -> dict:
    logger.info("Node: collect_datetime", extra={"caller": state.get("caller_number")})

    last_user_msg = next(
        (m["content"] for m in reversed(state.get("messages", [])) if m["role"] == "user"),
        "",
    )
    
    from app.services.groq_client import call_llm
    from datetime import datetime
    import json
    import re
    
    today = datetime.now()
    
    prompt = f"""
You are an entity extraction AI for a salon/spa. 
Extract the requested date and time from the user's message.
Assume the current year is {today.year} and today's date is {today.strftime('%Y-%m-%d')} ({today.strftime('%A')}).
If they say "tomorrow", calculate the correct date. 
Reply ONLY with a JSON dictionary in this exact format:
{{"date": "YYYY-MM-DD", "time": "HH:MM"}}
If one is missing, use null. For example: {{"date": "2026-08-26", "time": null}}
If neither is present, reply exactly: {{"date": null, "time": null}}
Do not include markdown blocks or any other text.
"""
    
    req_date, req_time = None, None
    try:
        response = await call_llm(prompt, last_user_msg, temperature=0.0, max_tokens=150)
        # Strip markdown json blocks if the LLM adds them
        clean_resp = re.sub(r'```(?:json)?|```', '', response).strip()
        data = json.loads(clean_resp)
        req_date = data.get("date")
        req_time = data.get("time")
    except Exception as exc:
        logger.error(f"LLM datetime extraction failed: {exc}")
        
    state_date = state.get("requested_date") or req_date
    state_time = state.get("requested_time") or req_time
    retry = state.get("retry_count", 0)
    
    if retry > 0:
        text = (
            "I'm sorry, that time slot isn't available. "
            "Could you suggest another time? For example, morning, afternoon, or evening."
        )
    elif not state_date and not state_time:
        text = "What date and time would you prefer? For example, 'tomorrow at 2 PM'."
    elif not state_date:
        text = f"I've got the time, {state_time}. What date would you like?"
    elif not state_time:
        text = f"I've got the date, {state_date}. What time works for you?"
    else:
        text = "" # Silent transition to check_availability

    return {
        "current_node": "collect_datetime",
        "requested_date": state_date,
        "requested_time": state_time,
        "next_response": text,
        "messages": _append_message("assistant", text) if text else [],
    }


# ── Node: check_availability ──────────────────────────────────────────────────

async def check_availability_node(state: BookingState) -> dict:
    """
    Queries time_slots table. Returns branching info via 'available' key.
    """
    logger.info(
        "Node: check_availability",
        extra={
            "caller": state.get("caller_number"),
            "service": state.get("service"),
            "date": state.get("requested_date"),
            "time": state.get("requested_time"),
        },
    )

    from sqlalchemy import select
    from app.db.models import TimeSlot
    from datetime import datetime
    
    is_available = False
    
    req_date_str = state.get("requested_date")
    req_time_str = state.get("requested_time")
    service = state.get("service")
    
    # We retrieve the db session from a context variable or it must be passed in.
    # Since we added `db` to the webhook dispatch but nodes only take `state`, 
    # we can pass `db` via `state` or inject it. 
    # Wait, BookingState is a TypedDict. Let's retrieve db from state if we add it there!
    # Let's temporarily fetch db from state.
    db = state.get("db")

    if db and req_date_str and req_time_str and service:
        try:
            req_date = datetime.strptime(req_date_str, "%Y-%m-%d").date()
            req_time = datetime.strptime(req_time_str, "%H:%M").time()
            
            stmt = select(TimeSlot).where(
                TimeSlot.service == service,
                TimeSlot.date == req_date,
                TimeSlot.time == req_time,
                TimeSlot.is_available == True
            )
            result = await db.execute(stmt)
            slot = result.scalars().first()
            if slot:
                is_available = True
        except ValueError:
            logger.error("Failed to parse date/time in check_availability_node")
            is_available = False
    else:
        # Fallback to mock logic if db is not present or params missing
        is_available = state.get("retry_count", 0) == 0

    return {
        "current_node": "check_availability",
        "available": is_available,
        "next_response": "",
    }


# ── Node: confirm_booking ─────────────────────────────────────────────────────

async def confirm_booking_node(state: BookingState) -> dict:
    logger.info("Node: confirm_booking", extra={"caller": state.get("caller_number")})
    svc = state.get("service", "appointment")
    dt = state.get("requested_date", "the requested date")
    tm = state.get("requested_time", "the requested time")

    text = (
        f"Just to confirm: I have a {svc} booked for you on {dt} at {tm}. "
        "Does that sound right? Please say 'yes' to confirm or 'no' to change."
    )
    return {
        "current_node": "confirm_booking",
        "next_response": text,
        "messages": _append_message("assistant", text),
    }


# ── Node: save_booking ────────────────────────────────────────────────────────

async def save_booking_node(state: BookingState) -> dict:
    """
    Writes to the bookings table and marks the time slot as unavailable.
    """
    logger.info(
        "Node: save_booking",
        extra={
            "caller": state.get("caller_number"),
            "service": state.get("service"),
            "date": state.get("requested_date"),
            "time": state.get("requested_time"),
        },
    )

    from sqlalchemy import select
    from app.db.models import Booking, BookingStatus, TimeSlot
    from datetime import datetime
    import uuid

    booking_id = str(uuid.uuid4())
    db = state.get("db")
    
    req_date_str = state.get("requested_date")
    req_time_str = state.get("requested_time")
    service = state.get("service")

    if db and req_date_str and req_time_str and service:
        try:
            req_date = datetime.strptime(req_date_str, "%Y-%m-%d").date()
            req_time = datetime.strptime(req_time_str, "%H:%M").time()
            
            # 1. Create booking
            new_booking = Booking(
                id=uuid.UUID(booking_id),
                caller_number=state.get("caller_number", "unknown"),
                service=service,
                requested_date=req_date,
                requested_time=req_time,
                status=BookingStatus.confirmed,
            )
            db.add(new_booking)
            
            # 2. Mark time slot unavailable
            stmt = select(TimeSlot).where(
                TimeSlot.service == service,
                TimeSlot.date == req_date,
                TimeSlot.time == req_time,
                TimeSlot.is_available == True
            )
            result = await db.execute(stmt)
            slot = result.scalars().first()
            if slot:
                slot.is_available = False
                
            await db.commit()
        except Exception as e:
            await db.rollback()
            logger.exception("Failed to save booking to database")

    text = (
        f"You're all set! Your {state.get('service')} appointment is confirmed "
        f"for {state.get('requested_date')} at {state.get('requested_time')}. "
        f"Your booking reference is {booking_id[:8].upper()}. "
        "We look forward to seeing you. Have a wonderful day!"
    )
    return {
        "current_node": "save_booking",
        "booking_id": booking_id,
        "outcome": "booked",
        "confirmed": True,
        "next_response": text,
        "messages": _append_message("assistant", text),
    }


# ── Node: fallback ────────────────────────────────────────────────────────────

async def fallback_node(state: BookingState) -> dict:
    logger.warning(
        "Node: fallback triggered",
        extra={
            "caller": state.get("caller_number"),
            "last_node": state.get("current_node"),
        },
    )
    text = (
        "I'm sorry, I'm only able to help with appointment bookings right now. "
        "I'll flag your call and have a team member follow up with you shortly. "
        "Thank you for your patience!"
    )
    return {
        "current_node": "fallback",
        "outcome": "fallback",
        "next_response": text,
        "messages": _append_message("assistant", text),
    }
