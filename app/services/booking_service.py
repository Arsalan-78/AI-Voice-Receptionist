"""
Booking and availability business logic service layer.
"""
from datetime import date, datetime, time, timedelta
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Booking, BookingStatus, TimeSlot
from app.utils.logging_config import get_logger

settings = get_settings()
logger = get_logger(__name__)


def parse_date(date_str: str) -> date:
    """Parse ISO YYYY-MM-DD or standard date strings."""
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d").date()
    except ValueError:
        pass
    return date.fromisoformat(date_str.strip())


def parse_time(time_str: str) -> time:
    """Parse HH:MM or HH:MM:SS string."""
    time_str = time_str.strip()
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p"):
        try:
            return datetime.strptime(time_str, fmt).time()
        except ValueError:
            continue
    return time.fromisoformat(time_str)


def _is_within_business_hours(req_date: date, req_time: time) -> tuple[bool, str]:
    """
    Check whether a given date/time falls within configured business hours.

    Returns:
        (is_within, reason_message)
    """
    weekday = req_date.weekday()
    hours = settings.business_hours.get(weekday, {})
    if not hours:
        return False, f"{req_date.strftime('%A')} is not a business day."

    open_str = hours.get("open")
    close_str = hours.get("close")
    if not open_str or not close_str:
        return False, f"Business hours are not configured for {req_date.strftime('%A')}."

    open_time = parse_time(open_str)
    close_time = parse_time(close_str)

    if req_time < open_time:
        return (
            False,
            f"That time is before opening hours. The salon opens at {open_time.strftime('%H:%M')} on {req_date.strftime('%A')}.",
        )
    if req_time >= close_time:
        return (
            False,
            f"That time is after closing hours. The salon closes at {close_time.strftime('%H:%M')} on {req_date.strftime('%A')}.",
        )

    return True, ""


def _generate_alternative_times(
    req_date: date,
    skip_time: time | None = None,
) -> list[str]:
    """
    Generate a list of candidate alternative times on the given date that fall
    within business hours, using the configured appointment slot granularity.

    Does NOT check database availability — that is done by the caller.
    """
    weekday = req_date.weekday()
    hours = settings.business_hours.get(weekday, {})
    if not hours:
        return []

    open_str = hours.get("open")
    close_str = hours.get("close")
    if not open_str or not close_str:
        return []

    open_time = parse_time(open_str)
    close_time = parse_time(close_str)
    step = timedelta(minutes=settings.appointment_slot_minutes)

    candidates: list[str] = []
    current_dt = datetime.combine(req_date, open_time)
    close_dt = datetime.combine(req_date, close_time)

    while current_dt < close_dt:
        t = current_dt.time()
        if skip_time and t == skip_time:
            current_dt += step
            continue
        candidates.append(t.strftime("%H:%M"))
        current_dt += step

    return candidates


async def check_availability(
    db: AsyncSession,
    service: str,
    date_str: str,
    time_str: str,
) -> dict[str, Any]:
    """
    READ-ONLY availability check.

    A slot is AVAILABLE when:
      - It falls within the salon's configured business hours.
      - There is no existing confirmed Booking for that exact service/date/time.
      - There is no explicit TimeSlot with is_available=False for that slot.

    A slot is UNAVAILABLE when any of the above conditions fail.

    This function never creates or modifies TimeSlot or Booking records.
    """
    try:
        req_date = parse_date(date_str)
        req_time = parse_time(time_str)
    except Exception as e:
        logger.warning(
            "Invalid date/time format in check_availability",
            extra={"date": date_str, "time": time_str, "error": str(e)},
        )
        return {
            "available": False,
            "service": service,
            "date": date_str,
            "time": time_str,
            "message": "Invalid date or time format provided. Please use YYYY-MM-DD and HH:MM format.",
        }

    clean_service = service.strip().lower()

    hours_ok, hours_msg = _is_within_business_hours(req_date, req_time)
    if not hours_ok:
        alt_times = _generate_alternative_times(req_date, skip_time=req_time)
        response: dict[str, Any] = {
            "available": False,
            "service": service,
            "date": req_date.strftime("%Y-%m-%d"),
            "time": req_time.strftime("%H:%M"),
            "message": hours_msg,
        }
        if alt_times:
            response["alternative_times"] = alt_times
        return response

    blocked_stmt = select(TimeSlot).where(
        TimeSlot.service.ilike(clean_service),
        TimeSlot.date == req_date,
        TimeSlot.time == req_time,
        TimeSlot.is_available == False,
    )
    blocked_result = await db.execute(blocked_stmt)
    blocked_slot = blocked_result.scalars().first()

    if blocked_slot:
        alt_times = await _find_available_alternatives(
            db, clean_service, req_date, req_time
        )
        response = {
            "available": False,
            "service": service,
            "date": req_date.strftime("%Y-%m-%d"),
            "time": req_time.strftime("%H:%M"),
            "message": "That time is not available.",
        }
        if alt_times:
            response["alternative_times"] = alt_times
            response["message"] = (
                f"That time is not available. Alternative times available on "
                f"{req_date.strftime('%Y-%m-%d')}: {', '.join(alt_times)}."
            )
        return response

    booking_stmt = select(Booking).where(
        Booking.service.ilike(clean_service),
        Booking.requested_date == req_date,
        Booking.requested_time == req_time,
        Booking.status == BookingStatus.confirmed,
    )
    booking_result = await db.execute(booking_stmt)
    existing_booking = booking_result.scalars().first()

    if existing_booking:
        alt_times = await _find_available_alternatives(
            db, clean_service, req_date, req_time
        )
        response = {
            "available": False,
            "service": service,
            "date": req_date.strftime("%Y-%m-%d"),
            "time": req_time.strftime("%H:%M"),
            "message": "That time is not available.",
        }
        if alt_times:
            response["alternative_times"] = alt_times
            response["message"] = (
                f"That time is not available. Alternative times available on "
                f"{req_date.strftime('%Y-%m-%d')}: {', '.join(alt_times)}."
            )
        return response

    return {
        "available": True,
        "service": service,
        "date": req_date.strftime("%Y-%m-%d"),
        "time": req_time.strftime("%H:%M"),
    }


async def _find_available_alternatives(
    db: AsyncSession,
    clean_service: str,
    req_date: date,
    skip_time: time,
) -> list[str]:
    """
    Filter the business-hours candidate slots, excluding those that are
    already booked (confirmed) or explicitly blocked (TimeSlot.is_available=False).
    """
    candidates = _generate_alternative_times(req_date, skip_time=skip_time)
    if not candidates:
        return []

    blocked_stmt = select(TimeSlot).where(
        TimeSlot.service.ilike(clean_service),
        TimeSlot.date == req_date,
        TimeSlot.is_available == False,
    )
    blocked_result = await db.execute(blocked_stmt)
    blocked_times = {s.time.strftime("%H:%M") for s in blocked_result.scalars().all()}

    booking_stmt = select(Booking).where(
        Booking.service.ilike(clean_service),
        Booking.requested_date == req_date,
        Booking.status == BookingStatus.confirmed,
    )
    booking_result = await db.execute(booking_stmt)
    booked_times = {
        b.requested_time.strftime("%H:%M") for b in booking_result.scalars().all()
    }

    return [t for t in candidates if t not in blocked_times and t not in booked_times]


async def save_booking(
    db: AsyncSession,
    service: str,
    date_str: str,
    time_str: str,
    customer_name: str,
    customer_phone: str,
) -> dict[str, Any]:
    """
    Save a confirmed booking.

    Performs the same availability guards as check_availability, then:
      - Inserts the Booking row with status=confirmed.
      - If a TimeSlot exists for the slot, sets is_available=False.
      - If no TimeSlot exists, creates one dynamically with is_available=False
        so subsequent calls see the slot as occupied.
    Prevents double booking.
    """
    if not customer_phone or not customer_name:
        return {
            "success": False,
            "error": "customer_name and customer_phone are required.",
        }

    try:
        req_date = parse_date(date_str)
        req_time = parse_time(time_str)
    except Exception as e:
        logger.warning(
            "Invalid date/time format in save_booking",
            extra={"date": date_str, "time": time_str, "error": str(e)},
        )
        return {
            "success": False,
            "error": "Invalid date or time format provided.",
        }

    clean_service = service.strip().lower()

    hours_ok, hours_msg = _is_within_business_hours(req_date, req_time)
    if not hours_ok:
        return {
            "success": False,
            "error": hours_msg,
        }

    existing_booking_stmt = select(Booking).where(
        Booking.service.ilike(clean_service),
        Booking.requested_date == req_date,
        Booking.requested_time == req_time,
        Booking.status == BookingStatus.confirmed,
    )
    existing_booking_result = await db.execute(existing_booking_stmt)
    existing_booking = existing_booking_result.scalars().first()
    if existing_booking:
        return {
            "success": False,
            "error": "This time slot is already booked.",
        }

    blocked_stmt = select(TimeSlot).where(
        TimeSlot.service.ilike(clean_service),
        TimeSlot.date == req_date,
        TimeSlot.time == req_time,
        TimeSlot.is_available == False,
    )
    blocked_result = await db.execute(blocked_stmt)
    blocked_slot = blocked_result.scalars().first()
    if blocked_slot:
        return {
            "success": False,
            "error": "This time slot is not available.",
        }

    slot_stmt = select(TimeSlot).where(
        TimeSlot.service.ilike(clean_service),
        TimeSlot.date == req_date,
        TimeSlot.time == req_time,
    )
    slot_result = await db.execute(slot_stmt)
    slot = slot_result.scalars().first()

    booking_id = uuid.uuid4()
    new_booking = Booking(
        id=booking_id,
        caller_number=customer_phone.strip(),
        customer_name=customer_name.strip(),
        service=service.strip(),
        requested_date=req_date,
        requested_time=req_time,
        status=BookingStatus.confirmed,
    )
    db.add(new_booking)

    if slot:
        slot.is_available = False
    else:
        new_slot = TimeSlot(
            service=service.strip().lower(),
            date=req_date,
            time=req_time,
            is_available=False,
        )
        db.add(new_slot)

    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.exception("Failed to commit booking to database", exc_info=exc)
        return {
            "success": False,
            "error": "Database error while saving booking.",
        }

    return {
        "success": True,
        "booking_id": str(booking_id),
        "service": service,
        "date": req_date.strftime("%Y-%m-%d"),
        "time": req_time.strftime("%H:%M"),
        "customer_name": customer_name,
    }
