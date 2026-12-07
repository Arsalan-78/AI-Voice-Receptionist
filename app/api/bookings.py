"""
Bookings API — list, search, create, confirm, cancel, and reschedule bookings.
"""
from datetime import datetime, timezone
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Booking, BookingStatus, TimeSlot
from app.db.session import get_db
from app.services.booking_service import (
    _is_within_business_hours,
    parse_date,
    parse_time,
)
from app.utils.logging_config import get_logger

router = APIRouter()
logger = get_logger(__name__)


def _salon_today():
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.business_timezone)
        return datetime.now(tz).date()
    except ZoneInfoNotFoundError:
        return datetime.now(timezone.utc).date()


# ── Schemas ───────────────────────────────────────────────────────────────────

class BookingOut(BaseModel):
    id: UUID
    caller_number: str
    customer_name: str | None = None
    service: str
    requested_date: Any
    requested_time: Any
    status: BookingStatus
    created_at: Any

    model_config = {"from_attributes": True}


class BookingListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[BookingOut]


class BookingUpdateIn(BaseModel):
    status: BookingStatus | None = None
    requested_date: str | None = None
    requested_time: str | None = None
    service: str | None = None
    customer_name: str | None = None


async def _set_slot_availability(
    db: AsyncSession,
    service: str,
    req_date,
    req_time,
    is_available: bool,
) -> None:
    """Update or create a TimeSlot record to match booking state."""
    clean_service = service.strip().lower()
    stmt = select(TimeSlot).where(
        TimeSlot.service.ilike(clean_service),
        TimeSlot.date == req_date,
        TimeSlot.time == req_time,
    )
    slot = (await db.execute(stmt)).scalars().first()
    if slot:
        slot.is_available = is_available
    elif not is_available:
        db.add(
            TimeSlot(
                service=clean_service,
                date=req_date,
                time=req_time,
                is_available=False,
            )
        )


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("", response_model=BookingListResponse, summary="List bookings")
async def list_bookings(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Results per page"),
    status: BookingStatus | None = Query(default=None, description="Filter by status"),
    date_filter: str | None = Query(
        default=None,
        description="Filter by 'today', 'upcoming', or YYYY-MM-DD",
    ),
    q: str | None = Query(default=None, description="Search by client name, phone, or service"),
    db: AsyncSession = Depends(get_db),
):
    """Return a paginated list of bookings with live status, date, and search filters."""
    stmt = select(Booking).order_by(Booking.requested_date.desc(), Booking.requested_time.desc())
    if status:
        stmt = stmt.where(Booking.status == status)

    if date_filter:
        df = date_filter.strip().lower()
        today = _salon_today()
        if df == "today":
            stmt = stmt.where(Booking.requested_date == today)
        elif df == "upcoming":
            stmt = stmt.where(Booking.requested_date >= today)
        else:
            try:
                parsed = parse_date(df)
                stmt = stmt.where(Booking.requested_date == parsed)
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid date_filter format. Use YYYY-MM-DD.")

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Booking.customer_name.ilike(pattern),
                Booking.caller_number.ilike(pattern),
                Booking.service.ilike(pattern),
            )
        )

    from sqlalchemy import func, select as sa_select
    count_stmt = sa_select(func.count()).select_from(stmt.subquery())
    total: int = (await db.execute(count_stmt)).scalar_one()

    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()

    return BookingListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[BookingOut.model_validate(b) for b in rows],
    )


@router.patch("/{booking_id}", response_model=BookingOut, summary="Update or reschedule booking")
async def update_booking(
    booking_id: UUID,
    payload: BookingUpdateIn,
    db: AsyncSession = Depends(get_db),
):
    """Update booking status (confirm/cancel) or reschedule date, time, or service."""
    booking = (await db.execute(select(Booking).where(Booking.id == booking_id))).scalar_one_or_none()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found.")

    old_service = booking.service
    old_date = booking.requested_date
    old_time = booking.requested_time
    old_status = booking.status

    new_service = payload.service.strip() if payload.service else old_service
    try:
        new_date = parse_date(payload.requested_date) if payload.requested_date else old_date
        new_time = parse_time(payload.requested_time) if payload.requested_time else old_time
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid date or time format. Use YYYY-MM-DD and HH:MM.")

    new_status = payload.status if payload.status is not None else old_status
    rescheduled = (new_service.lower() != old_service.lower()) or (new_date != old_date) or (new_time != old_time)

    # Validate business hours & conflict if confirming or rescheduling an active booking
    if new_status == BookingStatus.confirmed and (rescheduled or old_status != BookingStatus.confirmed):
        hours_ok, hours_msg = _is_within_business_hours(new_date, new_time)
        if not hours_ok:
            raise HTTPException(status_code=400, detail=hours_msg)

        conflict = (
            await db.execute(
                select(Booking).where(
                    Booking.id != booking.id,
                    Booking.service.ilike(new_service.strip().lower()),
                    Booking.requested_date == new_date,
                    Booking.requested_time == new_time,
                    Booking.status == BookingStatus.confirmed,
                )
            )
        ).scalars().first()
        if conflict:
            raise HTTPException(status_code=409, detail="That time slot is already booked.")

    if payload.customer_name is not None:
        booking.customer_name = payload.customer_name.strip() or booking.customer_name

    booking.service = new_service
    booking.requested_date = new_date
    booking.requested_time = new_time
    booking.status = new_status

    # Keep TimeSlot table synchronized
    if rescheduled and old_status == BookingStatus.confirmed:
        await _set_slot_availability(db, old_service, old_date, old_time, True)

    if new_status == BookingStatus.cancelled:
        await _set_slot_availability(db, new_service, new_date, new_time, True)
    elif new_status == BookingStatus.confirmed:
        await _set_slot_availability(db, new_service, new_date, new_time, False)

    await db.commit()
    await db.refresh(booking)
    return BookingOut.model_validate(booking)
