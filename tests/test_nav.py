import json
from dataclasses import replace
from itertools import pairwise
from urllib.parse import quote

import httpx
import pytest

from server.config import ROOT, settings
from server.core.models import Facility, GpsFix
from server.services import nav, tmap


@pytest.fixture
def sample():
    return json.loads((ROOT / "data" / "fixtures" / "tmap_sample.json").read_text(encoding="utf-8"))


@pytest.fixture
def target():
    return Facility(id="station", name="삼성역", road_address="테헤란로", lat=37.50824028, lng=127.06379268, source="fixture")


def gps(point, accuracy=10):
    lng, lat = point
    return GpsFix(lng=lng, lat=lat, accuracy_m=accuracy, ts=1, source="simulated_gps")


def test_parse_tmap_sample(sample, target):
    route = tmap.parse_route(sample, target)
    assert route.facility == target
    assert route.points[0] == tuple(sample["features"][0]["geometry"]["coordinates"])
    assert route.points[-1] == route.steps[-1].point
    assert all(a != b for a, b in pairwise(route.points))
    assert len(route.steps) == 7
    assert route.steps[1].turn_type == 213
    assert route.total_distance_m == 511
    assert route.total_time_s == 451


def test_projected_route_distance_decreases_until_arrival(sample, target):
    route = tmap.parse_route(sample, target)
    fixes = [route.points[0]]
    for start, end in pairwise(route.points):
        fixes.append(((start[0] + end[0]) / 2, (start[1] + end[1]) / 2))
        fixes.append(end)
    updates = [nav.progress(route, gps(point)) for point in fixes]
    assert updates[0].remaining_m == pytest.approx(511, abs=10)
    assert all(a.remaining_m >= b.remaining_m - 0.001 for a, b in pairwise(updates))
    assert not any(update.off_route for update in updates)
    assert updates[-1].arrived
    assert updates[-1].remaining_m == 0
    final = nav.speak_line(updates[0], updates[-1], "ko")
    assert final == "도착했나요? 도움을 받았는지 알려 주세요."
    assert nav.speak_line(updates[-1], updates[-1], "ko") is None


def test_off_route_and_low_accuracy_suppress_directions(sample, target):
    route = tmap.parse_route(sample, target)
    lng, lat = route.points[0]
    paused = nav.progress(route, gps((lng, lat), accuracy=151))
    assert paused.paused_reason == "low_accuracy"
    assert not paused.arrived
    assert not nav.progress(route, gps((target.lng, target.lat), accuracy=151)).arrived
    assert nav.progress(route, gps((lng, lat), accuracy=50)).paused_reason is None
    assert not nav.progress(route, gps((lng, lat - 0.00035))).off_route
    off_route = nav.progress(route, gps((lng, lat - 0.00037)))
    assert off_route.off_route
    for update in (paused, off_route):
        assert update.next_instruction is None
        assert update.distance_to_next_m is None
        assert not nav.hud_lines(update, "ko")[0].startswith("→")
        assert nav.speak_line(None, update, "ko") is None


def test_off_route_threshold_grows_with_reported_accuracy(sample, target):
    route = tmap.parse_route(sample, target)
    lng, lat = route.points[0]
    position = (lng, lat - 0.00055)
    assert nav.progress(route, gps(position, accuracy=30)).off_route
    assert not nav.progress(route, gps(position, accuracy=80)).off_route


def test_direction_check_warns_after_three_increases_and_recovers_once(sample, target):
    route = tmap.parse_route(sample, target)
    check = nav.DirectionCheck.start(route, gps(route.points[0]))
    point = gps(route.points[0])
    for remaining in (400, 401, 402, 400, 401, 402):
        assert check.update(point, remaining) is None
    assert check.update(point, 403) == "wrong"
    assert check.update(point, 404) is None
    assert check.update(point, 399) == "corrected"
    assert all(check.update(point, remaining) is None for remaining in (408, 409, 410, 411))


def test_hud_and_speech_use_tmap_description(sample, target):
    route = tmap.parse_route(sample, target)
    route = replace(route, steps=(route.steps[0], replace(route.steps[1], turn_type=9999), *route.steps[2:]))
    lng, lat = route.points[0]
    start = nav.progress(route, gps((lng, lat)))
    upcoming = nav.progress(route, gps(route.points[1]))
    assert start.next_instruction == route.steps[0].description
    assert upcoming.next_instruction == route.steps[1].description
    assert nav.speak_line(None, start, "ko") == start.next_instruction
    assert nav.speak_line(start, start, "ko") is None
    assert nav.speak_line(start, upcoming, "ko").endswith(upcoming.next_instruction)
    assert upcoming.distance_to_next_m > 0
    lines = nav.hud_lines(upcoming, "ko")
    assert lines[0] == "→ 삼성역"
    assert "우측 횡단보도" in lines[1]
    assert lines[2].startswith("남은 ")
    assert all(len(line) <= 16 for line in lines)


def test_distinct_guide_points_can_have_the_same_description(sample, target):
    route = tmap.parse_route(sample, target)
    second = replace(route.steps[1], description=route.steps[0].description)
    route = replace(route, steps=(route.steps[0], second, *route.steps[2:]))
    first_update = nav.progress(route, gps(route.points[0]))
    second_update = nav.progress(route, gps(route.points[1]))
    assert first_update.next_instruction == second_update.next_instruction
    assert nav.speak_line(first_update, second_update, "ko") is not None
    assert "_guide_point" not in second_update.model_dump()


def test_static_shows_only_straight_line_distance(sample, target):
    route = tmap.parse_route(sample, target)
    fix = gps(route.points[0])
    update = nav.static_update(fix, target)
    assert update.paused_reason == "static_mode"
    assert update.next_instruction is None
    assert 0 < update.remaining_m < nav.progress(route, fix).remaining_m
    assert nav.hud_lines(update, "ko")[2].startswith("직선 ")
    assert nav.speak_line(None, update, "ko") is None


def mock_http(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(settings, "TMAP_APP_KEY", "test-app-key")
    monkeypatch.setattr(tmap.httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))


async def test_route_request_uses_verified_tmap_parameters(monkeypatch, sample, target):
    fix = gps(sample["features"][0]["geometry"]["coordinates"])
    monkeypatch.setattr(settings, "TMAP_SEARCH_OPTION", "4")

    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == tmap.PEDESTRIAN_URL + "?version=1"
        assert request.headers["appKey"] == "test-app-key"
        assert json.loads(request.content) == {
            "startX": fix.lng, "startY": fix.lat,
            "endX": target.lng, "endY": target.lat,
            "startName": quote("현재 위치"), "endName": quote("삼성역"),
            "reqCoordType": "WGS84GEO", "resCoordType": "WGS84GEO", "searchOption": "4",
        }
        return httpx.Response(200, json=sample)

    mock_http(monkeypatch, handler)
    result = await tmap.route(fix, target)
    assert result.total_distance_m == 511


@pytest.mark.parametrize("failure", ["http", "timeout", "empty", "malformed", "disconnected"])
async def test_route_raises_route_unavailable_on_api_failure(monkeypatch, sample, target, failure):
    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if failure == "http":
            return httpx.Response(429)
        if failure == "malformed":
            return httpx.Response(200, text="not JSON")
        if failure == "disconnected":
            sample["features"][3]["geometry"]["coordinates"][0][1] += 0.001
            return httpx.Response(200, json=sample)
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    mock_http(monkeypatch, handler)
    with pytest.raises(tmap.RouteUnavailable, match="TMAP"):
        await tmap.route(gps((127.0, 37.5)), target)
