import asyncio
import json
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import websockets

from scripts import gps_replay
from server.config import ROOT, settings
from server.core.models import GpsFix
from server.services import tmap
from server.services.facilities import haversine_m, load_facilities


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


async def test_load_points_replays_smoke_fixture_without_fetching(monkeypatch):
    fetch = AsyncMock(side_effect=AssertionError("saved response must work offline"))
    monkeypatch.setattr(tmap, "_fetch_route_json", fetch)
    saved = ROOT / "data" / "fixtures" / "tmap_sample.json"
    points = await gps_replay.load_points(None, None, saved)
    assert points[0] == pytest.approx((127.05977087, 37.50684641))
    assert points[-1] == pytest.approx((127.06379824, 37.50822688))
    fetch.assert_not_awaited()


async def test_load_points_looks_up_facility_ids_and_saves_original_json(monkeypatch, tmp_path):
    origin, target = load_facilities()[:2]
    payload = json.loads((ROOT / "data" / "fixtures" / "tmap_sample.json").read_text())
    fetch = AsyncMock(return_value=payload)
    monkeypatch.setattr(tmap, "_fetch_route_json", fetch)

    saved = tmp_path / "nested" / "route.json"
    assert await gps_replay.load_points(origin.id, target.id, saved) == tmap.parse_route_points(payload)
    start_fix, destination = fetch.await_args.args
    assert (start_fix.lat, start_fix.lng, start_fix.source) == (origin.lat, origin.lng, "simulated_gps")
    assert destination == target
    assert json.loads(saved.read_text()) == payload
    assert await gps_replay.load_points(None, None, saved) == tmap.parse_route_points(payload)
    fetch.assert_awaited_once()


def test_timed_points_cross_turn_at_constant_speed_and_include_end():
    points = ((127.0, 37.5), (127.0001, 37.5), (127.0001, 37.5001))
    start, corner, end = points
    first_leg = haversine_m(start[1], start[0], corner[1], corner[0])
    second_leg = haversine_m(corner[1], corner[0], end[1], end[0])
    frames = list(gps_replay.timed_points(points, speed=5))

    assert frames[0] == (0.0, start)
    assert frames[1][0] == 1
    assert haversine_m(start[1], start[0], frames[1][1][1], frames[1][1][0]) == pytest.approx(5, abs=0.001)
    assert frames[2][0] == 2 and frames[2][1][0] == corner[0]
    assert haversine_m(corner[1], corner[0], frames[2][1][1], frames[2][1][0]) == pytest.approx(10 - first_leg, abs=0.001)
    assert frames[-1][0] == pytest.approx((first_leg + second_leg) / 5)
    assert frames[-1][1] == end


def test_jitter_is_repeatable_and_keeps_exact_endpoints():
    points = ((127.0, 37.5), (127.0, 37.501))
    reference = list(gps_replay.timed_points(points, speed=10))
    jittered = list(gps_replay.timed_points(points, speed=10, jitter=60))
    assert jittered[0] == reference[0] and jittered[-1] == reference[-1]
    assert jittered[1][1][0] > 127.0 and jittered[2][1][0] > 127.0 and jittered[4][1][0] < 127.0
    for (plain_time, (lng, lat)), (offset_time, (offset_lng, offset_lat)) in zip(reference[1:-1], jittered[1:-1]):
        assert plain_time == offset_time
        assert haversine_m(lat, lng, offset_lat, offset_lng) == pytest.approx(60, abs=0.001)


async def test_replay_sends_gps_over_glasses_websocket(monkeypatch):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "test-token")
    seen = []
    paths = []
    finished = asyncio.Event()

    async def glasses_socket(ws):
        paths.append(urlsplit(ws.request.path))
        async for frame in ws:
            message = json.loads(frame)
            seen.append(message)
            if message["type"] == "hello":
                await ws.send(json.dumps({"type": "hello_ack", "incident_id": None}))
        finished.set()

    points = ((127.0, 37.5), (127.0, 37.50001))
    async with websockets.serve(glasses_socket, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        total = await asyncio.wait_for(gps_replay.replay(f"http://127.0.0.1:{port}", points, 10, 80, 0), 3)
        await asyncio.wait_for(finished.wait(), 3)

    assert paths[0].path == "/ws/glasses"
    assert parse_qs(paths[0].query) == {"token": ["test-token"]}
    assert seen[0] == {"type": "hello", "device": "gps_replay", "app_version": "0.1.0"}
    assert total == len(points) == len(seen) - 1
    first, last = seen[1:]
    for frame, (lng, lat) in zip((first, last), points, strict=True):
        assert frame == {"type": "gps", "lat": lat, "lng": lng, "accuracy_m": 80, "ts": frame["ts"]}
        assert isinstance(frame["ts"], int)
    distance = haversine_m(37.5, 127.0, 37.50001, 127.0)
    assert last["ts"] - first["ts"] == round(distance / 10 * 1000)
