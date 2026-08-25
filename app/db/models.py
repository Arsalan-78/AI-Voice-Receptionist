"""
SQLAlchemy ORM models for the AI Voice Receptionist.

Tables:
    bookings   — confirmed/pending appointment records
    time_slots — mock availability grid for the booking check
    call_logs  — full transcript and outcome for every call
"""
import enum
import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    Integer,
    String,
    Text,
    Time,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# ── Enums ─────────────────────────────────────────────────────────────────────

class BookingStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    cancelled = "cancelled"


class CallOutcome(str, enum.Enum):
    booked = "booked"
    abandoned = "abandoned"
    fallback = "fallback"


# ── Models ────────────────────────────────────────────────────────────────────

class Booking(Base):
    __tablename__ = "bookings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    caller_number = Column(String(30), nullable=False, index=True)
    customer_name = Column(String(100), nullable=True)
    service = Column(String(100), nullable=False)
    requested_date = Column(Date, nullable=False)
    requested_time = Column(Time, nullable=False)
    status = Column(
        Enum(BookingStatus, name="booking_status"),
        nullable=False,
        default=BookingStatus.pending,
        server_default=BookingStatus.pending.value,
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<Booking {self.id} | {self.service} | "
            f"{self.requested_date} {self.requested_time} | {self.status}>"
        )


class TimeSlot(Base):
    __tablename__ = "time_slots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    service = Column(String(100), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    time = Column(Time, nullable=False)
    is_available = Column(Boolean, nullable=False, default=True)

    def __repr__(self) -> str:
        return (
            f"<TimeSlot {self.service} | {self.date} {self.time} | "
            f"available={self.is_available}>"
        )


class CallLog(Base):
    __tablename__ = "call_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    caller_number = Column(String(30), nullable=False, index=True)
    transcript = Column(JSON, nullable=True)  # list of {role, content} dicts
    duration_seconds = Column(Float, nullable=True)
    outcome = Column(
        Enum(CallOutcome, name="call_outcome"),
        nullable=False,
        default=CallOutcome.abandoned,
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"<CallLog {self.id} | {self.caller_number} | {self.outcome}>"
