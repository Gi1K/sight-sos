import asyncio

import httpx
import pytest

from server.config import settings
from server.core.models import GpsFix
from server.services import tmap


@pytest.fixture
def mock_tmap(monkeypatch):
    original_client = httpx.AsyncClient
    monkeypatch.setattr(settings, "TMAP_APP_KEY", "test-app-key")

    def install(handler):
        monkeypatch.setattr(tmap.httpx, "AsyncClient", lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler), **kwargs,
        ))

    return install


@pytest.fixture
def fix():
    return GpsFix(lat=37.50685148, lng=127.05979309, ts=1, source="simulated_gps")


@pytest.mark.parametrize("address", ["서울특별시 강남구 테헤란로88길 10", "서울특별시 강남구 테헤란로88길 10 신안메트로칸"])
async def test_reverse_geocode_uses_a04_and_includes_building_once(mock_tmap, fix, address):
    def handler(request):
        assert request.method == "GET"
        assert str(request.url.copy_with(query=None)) == tmap.REVERSE_GEOCODING_URL
        assert dict(request.url.params) == {
            "version": "1", "lat": str(fix.lat), "lon": str(fix.lng),
            "coordType": "WGS84GEO", "addressType": "A04", "newAddressExtend": "N",
        }
        assert request.headers["appKey"] == "test-app-key"
        assert request.extensions["timeout"]["read"] == 1.5
        return httpx.Response(200, json={"addressInfo": {"fullAddress": address, "buildingName": "신안메트로칸"}})

    mock_tmap(handler)
    assert await tmap.reverse_geocode(fix) == "서울특별시 강남구 테헤란로88길 10 신안메트로칸"


@pytest.mark.parametrize("response", [
    httpx.Response(429), httpx.Response(200, text="not JSON"),
    httpx.Response(200, json=[]), httpx.Response(200, json={"addressInfo": None}),
    httpx.Response(200, json={"addressInfo": {"fullAddress": "  ", "buildingName": "신안메트로칸"}}),
])
async def test_reverse_geocode_falls_back_on_empty_and_invalid_responses(mock_tmap, fix, response):
    mock_tmap(lambda _: response)
    assert await tmap.reverse_geocode(fix) is None


async def test_reverse_geocode_wall_clock_timeout(mock_tmap, fix, monkeypatch):
    async def handler(_):
        await asyncio.Future()

    mock_tmap(handler)
    monkeypatch.setattr(tmap, "REVERSE_TIMEOUT_S", 0.02)
    assert await asyncio.wait_for(tmap.reverse_geocode(fix), 1) is None
