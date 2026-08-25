"""
GET /bookings — paginated list of bookings for the admin view.
"""
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, BookingStatus
from app.db.session import get_db
from app.utils.logging_config import get_logger

router = APIRouter()
logger = get_logger(__name__)


# ── Response schemas ──────────────────────────────────────────────────────────

class BookingOut(BaseModel):
    id: UUID
    caller_number: str
    customer_name: str | None = None
    service: str
    requested_date: Any  # date
    requested_time: Any  # time
    status: BookingStatus
    created_at: Any  # datetime

    model_config = {"from_attributes": True}


class BookingListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[BookingOut]


# ── Route ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=BookingListResponse, summary="List bookings")
async def list_bookings(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Results per page"),
    status: BookingStatus | None = Query(default=None, description="Filter by status"),
    db: AsyncSession = Depends(get_db),
):
    """Return a paginated list of bookings, optionally filtered by status."""
    stmt = select(Booking).order_by(Booking.created_at.desc())
    if status:
        stmt = stmt.where(Booking.status == status)

    # Total count
    from sqlalchemy import func, select as sa_select
    count_stmt = sa_select(func.count()).select_from(stmt.subquery())
    total: int = (await db.execute(count_stmt)).scalar_one()

    # Paginated results
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()

    logger.info("Listed bookings", extra={"page": page, "total": total, "status": status})
    return BookingListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[BookingOut.model_validate(b) for b in rows],
    )
