import asyncio

import httpx
import pytest
from fastapi import FastAPI

from server.config import settings
from server.core import flow
from server.core.models import CallState, Facility, GpsFix, Incident, SituationCard
from server.core.state import state
from server.routers.nav import router
from server.services import facilities, tmap


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


def fix(lat=37.5, lng=127.0, accuracy=10):
    return GpsFix(lat=lat, lng=lng, ts=1, accuracy_m=accuracy, source="live_gps")


async def idle_until(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(0)


async def test_empty_route_is_read_only_and_not_cached(client):
    response = await client.get("/api/nav/route")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"incident_id": None, "place_id": None, "route_id": None, "coordinates": []}


async def test_route_coordinates_follow_active_destination_and_reroutes(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "NAV_MODE", "tmap")
    monkeypatch.setattr(settings, "GPS_MODE", "live")
    monkeypatch.setattr(settings, "NAV_MAX_ACCURACY_M", 80)
    monkeypatch.setattr(flow, "LOG_DIR", tmp_path)
    monkeypatch.setattr(flow, "_navigation", None)
    state.last_gps = fix()
    inc = Incident(
        incident_id="DEMO-001", seq=1, started_at=1, trigger="manual",
        card=SituationCard(incident_id="DEMO-001", created_at=1, updated_at=1),
        call=CallState(mode="browser"),
    )
    state.incident = inc
    first = Facility(id="f_first", name="첫 점포", road_address="테스트로 1", lat=37.503, lng=127, source="test")
    second = Facility(id="f_second", name="다른 점포", road_address="테스트로 2", lat=37.504, lng=127, source="test")
    monkeypatch.setattr(facilities, "load_facilities", lambda: [first, second])
    ready = asyncio.Event()

    async def fake_route(start, target):
        await ready.wait()
        return tmap.Route(target, ((start.lng, start.lat), (target.lng, target.lat)), (), 400, 280)

    monkeypatch.setattr(tmap, "route", fake_route)

    async def view():
        return (await client.get("/api/nav/route")).raise_for_status().json()

    async def no_geometry(place):
        assert await view() == {
            "incident_id": inc.incident_id, "place_id": place.id, "route_id": None, "coordinates": [],
        }

    try:
        await flow.start_navigation(first.id)
        await no_geometry(first)
        ready.set()
        await idle_until(lambda: inc.nav.status == "active")
        original = await view()
        assert original["coordinates"] == [[127.0, 37.5], [127.0, 37.503]]
        assert original["route_id"] and await view() == original

        await flow.on_gps(fix(accuracy=151))
        await no_geometry(first)
        await flow.on_gps(fix())
        assert await view() == original

        ready.clear()
        await flow.start_navigation(second.id)
        await no_geometry(second)
        ready.set()
        await idle_until(lambda: inc.nav.status == "active")
        switched = await view()
        assert switched["place_id"] == second.id and switched["route_id"] != original["route_id"]

        ready.clear()
        away = fix(lng=127.001)
        await flow.on_gps(away)
        await no_geometry(second)
        await flow.on_gps(away)
        await no_geometry(second)
        ready.set()
        await idle_until(lambda: inc.nav.status == "active")
        rerouted = await view()
        assert rerouted["route_id"] != switched["route_id"]
        assert rerouted["coordinates"][0] == [127.001, 37.5]

        await flow.on_gps(fix(lat=second.lat, lng=second.lng))
        assert inc.nav.status == "arrived_pending_confirm"
        await no_geometry(second)
        await flow.confirm_arrival(True, False)
        await no_geometry(second)

        monkeypatch.setattr(settings, "NAV_MODE", "static")
        await flow.start_navigation(first.id)
        await no_geometry(first)
    finally:
        if flow._navigation:
            run = flow._navigation
            tasks = [*run.speech, *([run.lookup] if run.lookup else [])]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
