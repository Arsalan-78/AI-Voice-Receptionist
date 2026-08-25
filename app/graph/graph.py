"""
LangGraph state machine construction and the run_node() dispatch helper.

Graph flow:
    greeting → collect_service → collect_datetime → check_availability
                   ↑                    ↑                   |
                   └────────────────────┘    unavailable ───┘
                                              available → confirm_booking → save_booking
    Any node can route → fallback on out-of-scope input.
"""
from __future__ import annotations

from typing import Any, Literal

from langgraph.graph import END, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph.nodes import (
    check_availability_node,
    collect_datetime_node,
    collect_service_node,
    confirm_booking_node,
    fallback_node,
    greeting_node,
    save_booking_node,
    MAX_DATETIME_RETRIES,
)
from app.graph.state import BookingState
from app.utils.logging_config import get_logger

logger = get_logger(__name__)


# ── Edge routing helpers ───────────────────────────────────────────────────────

def route_after_service(state: BookingState) -> Literal["collect_datetime", "collect_service", "fallback"]:
    """After collect_service: proceed if service identified, else loop."""
    if state.get("service"):
        return "collect_datetime"
    return "collect_service"


def route_after_availability(state: BookingState) -> Literal["confirm_booking", "collect_datetime", "fallback"]:
    """After check_availability: confirm if slot is open, else retry or fallback."""
    if state.get("available"):
        return "confirm_booking"
    retry = state.get("retry_count", 0)
    if retry >= MAX_DATETIME_RETRIES:
        logger.warning("Max datetime retries reached — routing to fallback")
        return "fallback"
    return "collect_datetime"


def route_after_confirm(state: BookingState) -> Literal["save_booking", "collect_datetime", "fallback"]:
    """After confirm_booking: save if confirmed, else re-collect or fallback."""
    confirmed_text = ""
    for msg in reversed(state.get("messages", [])):
        if msg["role"] == "user":
            confirmed_text = msg["content"].lower()
            break

    # Split into words for exact matching (avoids "change" inside "not sure")
    words = set(confirmed_text.split())

    if words & {"yes", "correct", "confirm", "yeah", "yep"}:
        return "save_booking"
    if words & {"no", "change", "different", "wrong", "nope", "nah"}:
        return "collect_datetime"
    return "fallback"


# ── Graph compilation ─────────────────────────────────────────────────────────

def build_graph() -> StateGraph:
    g = StateGraph(BookingState)

    # Nodes
    g.add_node("greeting", greeting_node)
    g.add_node("collect_service", collect_service_node)
    g.add_node("collect_datetime", collect_datetime_node)
    g.add_node("check_availability", check_availability_node)
    g.add_node("confirm_booking", confirm_booking_node)
    g.add_node("save_booking", save_booking_node)
    g.add_node("fallback", fallback_node)

    # Entry point
    g.set_entry_point("greeting")

    # Edges
    g.add_edge("greeting", "collect_service")
    g.add_conditional_edges("collect_service", route_after_service)
    g.add_edge("collect_datetime", "check_availability")
    g.add_conditional_edges("check_availability", route_after_availability)
    g.add_conditional_edges("confirm_booking", route_after_confirm)
    g.add_edge("save_booking", END)
    g.add_edge("fallback", END)

    return g


# Compile once at module import; reused across requests
_compiled_graph = build_graph().compile()


# ── In-Memory State Store ─────────────────────────────────────────────────────
# In production, this would be Redis or a database table (e.g. `call_states`).
CALL_STATE_STORE: dict[str, BookingState] = {}


# ── Public dispatch helper (called from webhook) ──────────────────────────────

async def run_node(
    node_name: str,
    params: dict[str, Any],
    caller_number: str,
    db: AsyncSession,
    call_id: str = "unknown",
) -> str:
    """
    Execute a single named node against the current state and return the
    text response to be spoken back to the caller.
    """
    # 1. Load or initialize state for this call
    state = CALL_STATE_STORE.get(call_id)
    if not state:
        state = {
            "caller_number": caller_number,
            "service": None,
            "requested_date": None,
            "requested_time": None,
            "current_node": node_name,
            "retry_count": 0,
            "confirmed": False,
            "next_response": "",
            "messages": [],
            "booking_id": None,
            "outcome": None,
        }

    # 2. Apply any explicit params sent by Vapi in this turn
    if params.get("service"):
        state["service"] = params["service"]
    if params.get("requested_date"):
        state["requested_date"] = params["requested_date"]
    if params.get("requested_time"):
        state["requested_time"] = params["requested_time"]
    if "retry_count" in params:
        state["retry_count"] = params["retry_count"]
    if "confirmed" in params:
        state["confirmed"] = params["confirmed"]
        
    # If Vapi sent a transcript string (e.g. last_user_message), append it to messages
    if "last_user_message" in params and params["last_user_message"]:
        state["messages"].append({"role": "user", "content": params["last_user_message"]})
        
    state["current_node"] = node_name
    
    # Inject current request's DB session into state (not persisted)
    state["db"] = db

    # 3. Dispatch to node function
    node_fn_map = {
        "greeting": greeting_node,
        "collect_service": collect_service_node,
        "collect_datetime": collect_datetime_node,
        "check_availability": check_availability_node,
        "confirm_booking": confirm_booking_node,
        "save_booking": save_booking_node,
        "fallback": fallback_node,
    }

    node_fn = node_fn_map.get(node_name)
    if node_fn is None:
        logger.warning("Unknown node requested: %s", node_name)
        raise NotImplementedError(f"Node '{node_name}' not found in graph")

    result = await node_fn(state)
    
    # 4. Merge node results back into state
    for k, v in result.items():
        if k == "messages":
            state["messages"].extend(v)
        else:
            state[k] = v

    # 5. Persist state
    # Remove db from state before saving to prevent caching closed sessions
    state.pop("db", None)
    CALL_STATE_STORE[call_id] = state

    return state.get("next_response", "Thank you for calling.")
