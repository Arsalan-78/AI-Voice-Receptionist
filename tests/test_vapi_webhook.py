import json
import pytest
from unittest.mock import patch
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.config import get_settings

settings = get_settings()


@pytest.mark.asyncio
async def test_webhook_unauthorized_missing_secret():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "check_availability",
                            "arguments": {"service": "Haircut", "date": "2026-08-28", "time": "15:00"}
                        }
                    }
                ]
            }
        }
        resp = await ac.post("/vapi/webhook", json=payload)
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Invalid webhook secret"


@pytest.mark.asyncio
async def test_webhook_unauthorized_invalid_secret():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "check_availability",
                            "arguments": {"service": "Haircut", "date": "2026-08-28", "time": "15:00"}
                        }
                    }
                ]
            }
        }
        headers = {"x-vapi-secret": "wrong_secret"}
        resp = await ac.post("/vapi/webhook", json=payload, headers=headers)
        assert resp.status_code == 401


@pytest.mark.asyncio
@patch("app.api.webhook.check_availability")
async def test_check_availability_available(mock_check):
    mock_check.return_value = {
        "available": True,
        "service": "Haircut",
        "date": "2026-08-28",
        "time": "15:00"
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "check_availability",
                            "arguments": {"service": "Haircut", "date": "2026-08-28", "time": "15:00"}
                        }
                    }
                ]
            }
        }
        headers = {"x-vapi-secret": settings.vapi_webhook_secret}
        resp = await ac.post("/vapi/webhook", json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "results" in data
        assert len(data["results"]) == 1
        assert data["results"][0]["toolCallId"] == "call_123"
        
        # Verify result is a stringified JSON
        result_payload = json.loads(data["results"][0]["result"])
        assert result_payload["available"] is True
        assert result_payload["service"] == "Haircut"
        assert result_payload["date"] == "2026-08-28"
        assert result_payload["time"] == "15:00"


@pytest.mark.asyncio
@patch("app.api.webhook.check_availability")
async def test_check_availability_unavailable(mock_check):
    mock_check.return_value = {
        "available": False,
        "service": "Haircut",
        "date": "2026-08-28",
        "time": "15:00",
        "message": "That time is not available.",
        "alternative_times": ["16:00", "17:00"]
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "check_availability",
                            "arguments": json.dumps({"service": "Haircut", "date": "2026-08-28", "time": "15:00"})
                        }
                    }
                ]
            }
        }
        headers = {"x-vapi-secret": settings.vapi_webhook_secret}
        resp = await ac.post("/vapi/webhook", json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"][0]["toolCallId"] == "call_123"
        result_payload = json.loads(data["results"][0]["result"])
        assert result_payload["available"] is False
        assert result_payload["alternative_times"] == ["16:00", "17:00"]


@pytest.mark.asyncio
@patch("app.api.webhook.save_booking")
async def test_save_booking_success(mock_save):
    mock_save.return_value = {
        "success": True,
        "booking_id": "123",
        "service": "Haircut",
        "date": "2026-08-28",
        "time": "15:00",
        "customer_name": "John Doe"
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_456",
                        "type": "function",
                        "function": {
                            "name": "save_booking",
                            "arguments": {
                                "service": "Haircut",
                                "date": "2026-08-28",
                                "time": "15:00",
                                "customer_name": "John Doe",
                                "customer_phone": "+15551234567"
                            }
                        }
                    }
                ]
            }
        }
        headers = {"x-vapi-secret": settings.vapi_webhook_secret}
        resp = await ac.post("/vapi/webhook", json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"][0]["toolCallId"] == "call_456"
        result_payload = json.loads(data["results"][0]["result"])
        assert result_payload["success"] is True
        assert result_payload["booking_id"] == "123"
        assert result_payload["customer_name"] == "John Doe"


@pytest.mark.asyncio
async def test_save_booking_missing_args():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_err",
                        "type": "function",
                        "function": {
                            "name": "save_booking",
                            "arguments": {
                                "service": "Haircut",
                                "date": "2026-08-28"
                            }
                        }
                    }
                ]
            }
        }
        headers = {"x-vapi-secret": settings.vapi_webhook_secret}
        resp = await ac.post("/vapi/webhook", json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["results"][0]["toolCallId"] == "call_err"
        result_payload = json.loads(data["results"][0]["result"])
        assert result_payload["success"] is False
        assert "Missing required arguments" in result_payload["error"]


@pytest.mark.asyncio
async def test_multiple_tool_calls():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        payload = {
            "message": {
                "type": "tool-calls",
                "toolCallList": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "check_availability",
                            "arguments": {"service": "Haircut", "date": "2026-08-28", "time": "15:00"}
                        }
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "unknown_tool",
                            "arguments": {}
                        }
                    }
                ]
            }
        }
        headers = {"x-vapi-secret": settings.vapi_webhook_secret}
        resp = await ac.post("/vapi/webhook", json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["results"]) == 2
        assert data["results"][0]["toolCallId"] == "call_1"
        assert data["results"][1]["toolCallId"] == "call_2"
        res2 = json.loads(data["results"][1]["result"])
        assert "Unknown tool" in res2["error"]
