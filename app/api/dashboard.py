"""
Dashboard API endpoints — live metrics, analytics, and salon configuration.
"""
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Booking, BookingStatus
from app.db.session import get_db
from app.utils.logging_config import get_logger

router = APIRouter()
logger = get_logger(__name__)

_DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_FULL_DAY_NAMES = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]


def _get_salon_now() -> datetime:
    """Return current datetime in the configured business timezone."""
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.business_timezone)
        return datetime.now(tz)
    except ZoneInfoNotFoundError:
        return datetime.now(timezone.utc)


def _format_hours_summary(business_hours: dict[int, dict[str, str]]) -> str:
    """Build a human-readable hours summary from business_hours config."""
    open_days = [
        (day_idx, hrs)
        for day_idx in range(7)
        if (hrs := business_hours.get(day_idx)) and hrs.get("open") and hrs.get("close")
    ]
    if not open_days:
        return "Currently closed"

    # Group contiguous days with identical hours
    first_day, first_hrs = open_days[0]
    same_hours = all(
        hrs.get("open") == first_hrs["open"] and hrs.get("close") == first_hrs["close"]
        for _, hrs in open_days
    )
    if same_hours and len(open_days) > 1:
        last_day, _ = open_days[-1]
        return (
            f"Open {_FULL_DAY_NAMES[first_day]} to {_FULL_DAY_NAMES[last_day]}, "
            f"{first_hrs['open']} to {first_hrs['close']}"
        )

    parts = [
        f"{_DAY_NAMES[idx]} {hrs['open']}–{hrs['close']}"
        for idx, hrs in open_days
    ]
    return "Open " + ", ".join(parts)


def _is_salon_open_now(now: datetime, business_hours: dict[int, dict[str, str]]) -> bool:
    """Check whether the salon is currently within configured operating hours."""
    hrs = business_hours.get(now.weekday())
    if not hrs or not hrs.get("open") or not hrs.get("close"):
        return False
    try:
        open_t = time.fromisoformat(hrs["open"])
        close_t = time.fromisoformat(hrs["close"])
    except ValueError:
        return False
    current_t = now.time().replace(tzinfo=None)
    return open_t <= current_t <= close_t


class DashboardMetricsResponse(BaseModel):
    today_bookings: int
    upcoming_bookings: int
    confirmed_bookings: int
    total_bookings: int


class WeeklyDayOut(BaseModel):
    day: str
    weekday: int
    count: int
    is_closed: bool
    open: str | None = None
    close: str | None = None


class ServiceBreakdownOut(BaseModel):
    service: str
    count: int
    percentage: int


class SalonConfigOut(BaseModel):
    name: str
    phone: str
    timezone: str
    hours_summary: str
    is_open_now: bool
    available_services: list[str]
    slot_minutes: int


class SystemStatusOut(BaseModel):
    status: str
    environment: str
    version: str
    vapi_configured: bool
    vapi_public_key: str = ""
    vapi_assistant_id: str = ""
    synced_at: str


class DashboardOverviewResponse(BaseModel):
    metrics: DashboardMetricsResponse
    weekly_distribution: list[WeeklyDayOut]
    service_breakdown: list[ServiceBreakdownOut]
    salon: SalonConfigOut
    system: SystemStatusOut


@router.get("/metrics", response_model=DashboardMetricsResponse, summary="Get dashboard metrics")
async def get_metrics(db: AsyncSession = Depends(get_db)):
    """Return aggregated booking metrics for the dashboard."""
    today = _get_salon_now().date()

    total_bookings = (
        await db.execute(select(func.count()).select_from(Booking))
    ).scalar_one()

    today_bookings = (
        await db.execute(
            select(func.count()).select_from(Booking).where(Booking.requested_date == today)
        )
    ).scalar_one()

    upcoming_bookings = (
        await db.execute(
            select(func.count()).select_from(Booking).where(Booking.requested_date > today)
        )
    ).scalar_one()

    confirmed_bookings = (
        await db.execute(
            select(func.count())
            .select_from(Booking)
            .where(Booking.status == BookingStatus.confirmed)
        )
    ).scalar_one()

    return DashboardMetricsResponse(
        today_bookings=today_bookings,
        upcoming_bookings=upcoming_bookings,
        confirmed_bookings=confirmed_bookings,
        total_bookings=total_bookings,
    )


@router.get("/overview", response_model=DashboardOverviewResponse, summary="Get live dashboard overview")
async def get_overview(db: AsyncSession = Depends(get_db)):
    """Return live metrics, full-database analytics, salon config, and system status."""
    settings = get_settings()
    now = _get_salon_now()
    today = now.date()

    # Core counts
    total_bookings = (
        await db.execute(select(func.count()).select_from(Booking))
    ).scalar_one()

    today_bookings = (
        await db.execute(
            select(func.count()).select_from(Booking).where(Booking.requested_date == today)
        )
    ).scalar_one()

    upcoming_bookings = (
        await db.execute(
            select(func.count()).select_from(Booking).where(Booking.requested_date > today)
        )
    ).scalar_one()

    confirmed_bookings = (
        await db.execute(
            select(func.count())
            .select_from(Booking)
            .where(Booking.status == BookingStatus.confirmed)
        )
    ).scalar_one()

    # Weekly schedule distribution across ALL bookings (Postgres DOW: 0=Sun..6=Sat)
    dow_rows = (
        await db.execute(
            select(
                extract("dow", Booking.requested_date).label("dow"),
                func.count().label("cnt"),
            ).group_by("dow")
        )
    ).all()

    counts_by_weekday = {i: 0 for i in range(7)}
    for row in dow_rows:
        if row.dow is not None:
            pg_dow = int(row.dow)  # 0=Sun, 1=Mon..6=Sat
            py_weekday = 6 if pg_dow == 0 else pg_dow - 1
            counts_by_weekday[py_weekday] = int(row.cnt)

    weekly_distribution = []
    for idx in range(7):
        hrs = settings.business_hours.get(idx) or {}
        is_closed = not (hrs.get("open") and hrs.get("close"))
        weekly_distribution.append(
            WeeklyDayOut(
                day=_DAY_NAMES[idx],
                weekday=idx,
                count=counts_by_weekday[idx],
                is_closed=is_closed,
                open=hrs.get("open"),
                close=hrs.get("close"),
            )
        )

    # Service breakdown across ALL bookings
    svc_rows = (
        await db.execute(
            select(Booking.service, func.count().label("cnt"))
            .group_by(Booking.service)
            .order_by(func.count().desc())
        )
    ).all()

    service_breakdown = []
    for svc_name, cnt in svc_rows:
        pct = round((int(cnt) / total_bookings) * 100) if total_bookings > 0 else 0
        service_breakdown.append(
            ServiceBreakdownOut(
                service=svc_name or "Other",
                count=int(cnt),
                percentage=pct,
            )
        )

    return DashboardOverviewResponse(
        metrics=DashboardMetricsResponse(
            today_bookings=today_bookings,
            upcoming_bookings=upcoming_bookings,
            confirmed_bookings=confirmed_bookings,
            total_bookings=total_bookings,
        ),
        weekly_distribution=weekly_distribution,
        service_breakdown=service_breakdown,
        salon=SalonConfigOut(
            name=settings.business_name,
            phone=settings.business_phone,
            timezone=settings.business_timezone,
            hours_summary=_format_hours_summary(settings.business_hours),
            is_open_now=_is_salon_open_now(now, settings.business_hours),
            available_services=settings.available_services,
            slot_minutes=settings.appointment_slot_minutes,
        ),
        system=SystemStatusOut(
            status="ok",
            environment=settings.environment,
            version=settings.app_version,
            vapi_configured=bool(settings.vapi_private_api_key),
            vapi_public_key=settings.vapi_public_key,
            vapi_assistant_id=settings.vapi_assistant_id,
            synced_at=now.isoformat(),
        ),
    )


class VapiConfigIn(BaseModel):
    vapi_public_key: str
    vapi_assistant_id: str


@router.post("/vapi-config", summary="Save Vapi Public Key and Assistant ID")
async def save_vapi_config(payload: VapiConfigIn):
    """Update Vapi Public Key and Assistant ID in runtime settings and .env."""
    import os

    pub = payload.vapi_public_key.strip()
    asst = payload.vapi_assistant_id.strip()
    settings = get_settings()
    settings.vapi_public_key = pub
    settings.vapi_assistant_id = asst

    env_path = os.path.join(os.getcwd(), ".env")
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        updates = {"VAPI_PUBLIC_KEY": pub, "VAPI_ASSISTANT_ID": asst}
        seen = set()
        new_lines = []
        for line in lines:
            key = line.split("=", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}={updates[key]}\n")
                seen.add(key)
            else:
                new_lines.append(line)
        for key, val in updates.items():
            if key not in seen:
                new_lines.append(f"{key}={val}\n")

        with open(env_path, "w", encoding="utf-8") as f:
            f.writelines(new_lines)

    return {"ok": True, "vapi_public_key": pub, "vapi_assistant_id": asst}
