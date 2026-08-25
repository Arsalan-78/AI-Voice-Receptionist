"""
Unit tests for LangGraph state transitions.

Tests verify that:
  - check_availability branches correctly on conflict vs no conflict
  - collect_service extracts service from user message
  - retry counter triggers fallback after MAX_DATETIME_RETRIES
  - save_booking produces a booking ID
"""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app.graph.nodes import (
    MAX_DATETIME_RETRIES,
    check_availability_node,
    collect_service_node,
    confirm_booking_node,
    fallback_node,
    greeting_node,
    save_booking_node,
)
from app.graph.graph import route_after_availability, route_after_confirm, route_after_service
from app.graph.state import BookingState

# Mock for Groq LLM to prevent network calls during testing
async def mock_call_llm(prompt: str, user_msg: str, **kwargs) -> str:
    user_msg_lower = user_msg.lower()
    if "haircut" in user_msg_lower:
        return "haircut"
    if "massage" in user_msg_lower:
        return "massage"
    if "tomorrow at 2 pm" in user_msg_lower:
        return '{"date": "2026-08-26", "time": "14:00"}'
    return "None"

@pytest.fixture(autouse=True)
def patch_llm(monkeypatch):
    monkeypatch.setattr("app.services.groq_client.call_llm", mock_call_llm)


# ── Fixtures ──────────────────────────────────────────────────────────────────

def make_state(**overrides) -> BookingState:
    base: BookingState = {
        "caller_number": "+15550001234",
        "service": None,
        "requested_date": None,
        "requested_time": None,
        "current_node": "greeting",
        "retry_count": 0,
        "confirmed": False,
        "next_response": "",
        "messages": [],
        "booking_id": None,
        "outcome": None,
    }
    base.update(overrides)
    return base


# ── Greeting node ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_greeting_node_produces_response():
    state = make_state()
    result = await greeting_node(state)
    assert result["current_node"] == "greeting"
    assert len(result["next_response"]) > 0
    assert result["messages"][0]["role"] == "assistant"


# ── collect_service node ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_collect_service_detects_known_service():
    state = make_state(messages=[{"role": "user", "content": "I'd like a haircut please"}])
    result = await collect_service_node(state)
    assert result["service"] == "haircut"


@pytest.mark.asyncio
async def test_collect_service_unknown_service_loops():
    state = make_state(messages=[{"role": "user", "content": "I want something obscure"}])
    result = await collect_service_node(state)
    assert result["service"] is None


# ── route_after_service ───────────────────────────────────────────────────────

def test_route_after_service_with_service_goes_to_datetime():
    state = make_state(service="facial")
    assert route_after_service(state) == "collect_datetime"


def test_route_after_service_without_service_loops():
    state = make_state(service=None)
    assert route_after_service(state) == "collect_service"


# ── check_availability node & routing ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_check_availability_available_on_first_try():
    state = make_state(retry_count=0)
    result = await check_availability_node(state)
    assert result["available"] is True


@pytest.mark.asyncio
async def test_check_availability_unavailable_on_retry():
    state = make_state(retry_count=1)
    result = await check_availability_node(state)
    assert result["available"] is False


def test_route_after_availability_available():
    state = make_state(available=True)
    assert route_after_availability(state) == "confirm_booking"


def test_route_after_availability_unavailable_retries():
    state = make_state(available=False, retry_count=0)
    assert route_after_availability(state) == "collect_datetime"


def test_route_after_availability_max_retries_fallback():
    state = make_state(available=False, retry_count=MAX_DATETIME_RETRIES)
    assert route_after_availability(state) == "fallback"


# ── confirm_booking routing ───────────────────────────────────────────────────

def test_route_after_confirm_yes():
    state = make_state(messages=[{"role": "user", "content": "yes that's correct"}])
    assert route_after_confirm(state) == "save_booking"


def test_route_after_confirm_no():
    state = make_state(messages=[{"role": "user", "content": "no, please change the time"}])
    assert route_after_confirm(state) == "collect_datetime"


def test_route_after_confirm_ambiguous_fallback():
    state = make_state(messages=[{"role": "user", "content": "um I'm not sure"}])
    assert route_after_confirm(state) == "fallback"


# ── save_booking node ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_save_booking_produces_booking_id():
    state = make_state(
        service="manicure",
        requested_date="2026-09-01",
        requested_time="14:00",
    )
    result = await save_booking_node(state)
    assert result["booking_id"] is not None
    assert result["outcome"] == "booked"
    assert result["confirmed"] is True


# ── fallback node ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_fallback_node_sets_outcome():
    state = make_state()
    result = await fallback_node(state)
    assert result["outcome"] == "fallback"
    assert result["current_node"] == "fallback"
