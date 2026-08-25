"""
LangGraph state schema — the single source of truth that flows through every node.

Every node receives a BookingState and returns a partial dict with updated fields.
No node relies on raw LLM memory; all structured data lives here.
"""
from __future__ import annotations

from typing import Annotated, Any
from datetime import date, time

from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


# ── Conversation message (role + content) ─────────────────────────────────────

class Message(TypedDict):
    role: str   # "system" | "assistant" | "user"
    content: str


# ── Main state dataclass ──────────────────────────────────────────────────────

class BookingState(TypedDict):
    # Caller identity
    caller_number: str

    # Booking details collected during the conversation
    service: str | None            # e.g. "haircut"
    requested_date: str | None     # ISO 8601 date string "YYYY-MM-DD"
    requested_time: str | None     # "HH:MM" 24h

    # Flow control
    current_node: str              # last node that ran
    retry_count: int               # how many times collect_datetime looped
    confirmed: bool                # caller confirmed booking

    # The text the assistant should speak next
    next_response: str

    # Transcript accumulator — append-only via add_messages operator
    messages: Annotated[list[Message], add_messages]

    # Outcome tracking (written at terminal nodes)
    booking_id: str | None
    outcome: str | None            # "booked" | "abandoned" | "fallback"
