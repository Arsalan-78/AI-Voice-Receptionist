"""
GET /dashboard/metrics — aggregated metrics for the admin dashboard.
"""
from datetime import date
from pydantic import BaseModel
from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, BookingStatus
from app.db.session import get_db
from app.utils.logging_config import get_logger

router = APIRouter()
logger = get_logger(__name__)

class DashboardMetricsResponse(BaseModel):
    today_bookings: int
    upcoming_bookings: int
    confirmed_bookings: int
    total_bookings: int

@router.get("/metrics", response_model=DashboardMetricsResponse, summary="Get dashboard metrics")
async def get_metrics(db: AsyncSession = Depends(get_db)):
    """Return aggregated booking metrics for the dashboard."""
    today = date.today()
    
    # Total bookings
    stmt_total = select(func.count()).select_from(Booking)
    total_bookings = (await db.execute(stmt_total)).scalar_one()

    # Today's bookings
    stmt_today = select(func.count()).select_from(Booking).where(Booking.requested_date == today)
    today_bookings = (await db.execute(stmt_today)).scalar_one()

    # Upcoming bookings
    stmt_upcoming = select(func.count()).select_from(Booking).where(Booking.requested_date > today)
    upcoming_bookings = (await db.execute(stmt_upcoming)).scalar_one()

    # Confirmed bookings
    stmt_confirmed = select(func.count()).select_from(Booking).where(Booking.status == BookingStatus.confirmed)
    confirmed_bookings = (await db.execute(stmt_confirmed)).scalar_one()

    return DashboardMetricsResponse(
        today_bookings=today_bookings,
        upcoming_bookings=upcoming_bookings,
        confirmed_bookings=confirmed_bookings,
        total_bookings=total_bookings,
    )
