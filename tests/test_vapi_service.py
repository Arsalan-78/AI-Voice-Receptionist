from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from app.services.vapi_service import (
    build_assistant_payload,
    build_receptionist_system_prompt,
    build_vapi_tools,
    sync_vapi_assistant,
)


def test_build_receptionist_system_prompt_includes_live_config():
    now = datetime(2026, 12, 8, 11, 30)
    prompt = build_receptionist_system_prompt(now=now)
    assert "2026-12-08 11:30" in prompt
    assert "check_availability" in prompt
    assert "save_booking" in prompt
    assert "Monday: 10:00 to 19:00" in prompt
    assert "Sunday: Closed" in prompt


def test_build_vapi_tools_structure():
    tools = build_vapi_tools("https://example.com/vapi/webhook", "my-secret")
    assert len(tools) == 2
    names = {t["function"]["name"] for t in tools}
    assert names == {"check_availability", "save_booking"}
    for tool in tools:
        assert tool["server"]["url"] == "https://example.com/vapi/webhook"
        assert tool["server"]["secret"] == "my-secret"


def test_build_assistant_payload():
    payload = build_assistant_payload("https://example.com/vapi/webhook")
    assert "Receptionist" in payload["name"]
    assert "tool-calls" in payload["serverMessages"]
    assert "end-of-call-report" in payload["serverMessages"]
    assert len(payload["model"]["tools"]) == 2


@pytest.mark.asyncio
async def test_sync_vapi_assistant_creates_when_no_id():
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.json.return_value = {"id": "asst_123", "name": "Luxe Salon & Spa Receptionist"}

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with patch("app.services.vapi_service.get_settings") as mock_settings, \
         patch("app.services.vapi_service.httpx.AsyncClient", return_value=mock_client):
        s = MagicMock()
        s.vapi_private_api_key = "priv_test"
        s.vapi_assistant_id = ""
        s.vapi_webhook_secret = "sec"
        s.business_name = "Luxe Salon & Spa"
        s.business_timezone = "UTC"
        s.business_hours = {0: {"open": "10:00", "close": "19:00"}}
        s.available_services = ["haircut"]
        s.groq_model = "llama-3.3-70b-versatile"
        s.groq_temperature = 0.2
        mock_settings.return_value = s

        result = await sync_vapi_assistant("https://example.com/vapi/webhook")
        assert result["id"] == "asst_123"
        mock_client.post.assert_awaited_once()
