"""Initial schema — bookings, time_slots, call_logs

Revision ID: 0001_initial_schema
Revises: 
Create Date: 2026-08-25
"""
from typing import Sequence, Union
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── bookings ──────────────────────────────────────────────────────────────
    op.create_table(
        "bookings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("caller_number", sa.String(30), nullable=False),
        sa.Column("service", sa.String(100), nullable=False),
        sa.Column("requested_date", sa.Date, nullable=False),
        sa.Column("requested_time", sa.Time, nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM("pending", "confirmed", "cancelled", name="booking_status"),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_bookings_caller_number", "bookings", ["caller_number"])

    # ── time_slots ────────────────────────────────────────────────────────────
    op.create_table(
        "time_slots",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("service", sa.String(100), nullable=False),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("time", sa.Time, nullable=False),
        sa.Column("is_available", sa.Boolean, nullable=False, server_default="true"),
    )
    op.create_index("ix_time_slots_service", "time_slots", ["service"])
    op.create_index("ix_time_slots_date", "time_slots", ["date"])

    # ── call_logs ─────────────────────────────────────────────────────────────
    op.create_table(
        "call_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("caller_number", sa.String(30), nullable=False),
        sa.Column("transcript", postgresql.JSON, nullable=True),
        sa.Column("duration_seconds", sa.Float, nullable=True),
        sa.Column(
            "outcome",
            postgresql.ENUM("booked", "abandoned", "fallback", name="call_outcome"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_call_logs_caller_number", "call_logs", ["caller_number"])


def downgrade() -> None:
    op.drop_table("call_logs")
    op.drop_table("time_slots")
    op.drop_table("bookings")

    op.execute("DROP TYPE IF EXISTS call_outcome")
    op.execute("DROP TYPE IF EXISTS booking_status")
