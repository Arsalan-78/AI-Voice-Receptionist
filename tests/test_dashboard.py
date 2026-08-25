import pytest
from httpx import AsyncClient, ASGITransport

from app.main import app


@pytest.mark.asyncio
async def test_dashboard_route_serves_html():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/dashboard")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "Luxe Salon & Spa" in resp.text
        assert "Management Console" in resp.text


@pytest.mark.asyncio
async def test_static_css_and_js_served():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        css_resp = await ac.get("/static/css/dashboard.css")
        assert css_resp.status_code == 200
        assert "--accent-color" in css_resp.text

        js_resp = await ac.get("/static/js/dashboard.js")
        assert js_resp.status_code == 200
        assert "loadAppointments" in js_resp.text
