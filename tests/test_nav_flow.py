import asyncio
import os
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from scripts.fake_glasses import connected, monitored
from server.config import settings
from server.core import flow, hub
from server.core.models import CallState, GpsFix, Incident, SituationCard
from server.core.state import snapshot, state
from server.services import tmap
from server.services.facilities import haversine_m, nearest

START = (37.50685148, 127.05979309)


def gps(lat, lng, accuracy=10):
    return GpsFix(lat=lat, lng=lng, accuracy_m=accuracy, ts=flow.now_ms(), source="live_gps")


def walking_route(fix, target):
    start, end = (fix.lng, fix.lat), (target.lng, target.lat)
    distance = haversine_m(fix.lat, fix.lng, target.lat, target.lng)
    return tmap.Route(target, (start, end), (
        tmap.RouteStep(start, "보행자도로를 따라 이동", 200, "SP"),
        tmap.RouteStep(end, "도착", 201, "EP"),
    ), distance, distance)


async def until(predicate):
    async with asyncio.timeout(7):
        while not predicate():
            await asyncio.sleep(0.01)


@pytest.fixture
async def incident(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "GPS_MODE", "live")
    monkeypatch.setattr(settings, "NAV_MODE", "tmap")
    monkeypatch.setattr(settings, "DEMO_LANG", "ko")
    monkeypatch.setattr(flow, "LOG_DIR", tmp_path)
    monkeypatch.setattr(flow, "_navigation", None)
    state.last_gps = gps(*START)
    state.incident = Incident(
        incident_id="DEMO-001", seq=1, started_at=1, trigger="manual",
        card=SituationCard(incident_id="DEMO-001", created_at=1, updated_at=1),
        call=CallState(mode="browser"),
    )
    yield state.incident
    run = flow._navigation
    if run:
        tasks = [*run.speech, *([run.lookup] if run.lookup else [])]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def test_switch_is_immediate_and_ignores_superseded_lookup(incident, monkeypatch):
    old_target, new_target = [place for place, _ in nearest(*START)][::2]
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()
    hud = AsyncMock()
    announce = AsyncMock()
    monkeypatch.setattr(hub, "hud", hud)
    monkeypatch.setattr(flow, "announce", announce)

    async def route(fix, target):
        if target == old_target:
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
            finished.set()
        return walking_route(fix, target)

    monkeypatch.setattr(tmap, "route", route)
    assert (await asyncio.wait_for(flow.start_navigation(None), 1)).facility == old_target
    await started.wait()
    assert incident.card.destination_place_id == old_target.id
    assert "도보 경로 확인 중" in hud.await_args.args[0]

    incident.pending_question = "evidence_consent"
    assert await flow.start_navigation("unknown") is None
    assert incident.nav.target == old_target
    assert (await flow.start_navigation(new_target.id)).facility == new_target
    assert incident.card.destination_place_id == new_target.id
    assert incident.pending_question == "evidence_consent"
    await until(lambda: incident.nav.status == "active")
    release.set()
    await finished.wait()
    assert incident.nav.last.facility == new_target
    await until(lambda: any("새 목적지는" in call.args[0] for call in announce.await_args_list))


async def test_accuracy_pause_and_consecutive_off_route_fixes(incident, monkeypatch):
    target = nearest(*START)[-1][0]
    off_route = gps(START[0] + 0.001, START[1])
    route = AsyncMock(side_effect=walking_route)
    announce = AsyncMock()
    monkeypatch.setattr(tmap, "route", route)
    monkeypatch.setattr(flow, "announce", announce)
    await flow.start_navigation(target.id)
    await until(lambda: incident.nav.status == "active")
    await flow.on_gps(off_route)
    assert incident.nav.last.off_route and incident.card.navigation_status == "paused"
    low_accuracy = off_route.model_copy(update={"accuracy_m": 80})
    await flow.on_gps(low_accuracy)
    assert incident.nav.last.paused_reason == "low_accuracy"
    assert incident.nav.last.next_instruction is None
    await until(lambda: any("정확도" in call.args[0] for call in announce.await_args_list))
    await flow.on_gps(off_route)
    assert route.await_count == 1
    await flow.on_gps(off_route)
    await until(lambda: route.await_count == 2 and incident.nav.status == "active")
    assert route.await_args.args == (off_route, target)
    await flow.on_gps(off_route)
    assert route.await_count == 2


async def test_route_failure_and_static_mode_never_give_directions(incident, monkeypatch):
    target = nearest(*START)[-1][0]
    fail = AsyncMock(side_effect=tmap.RouteUnavailable)
    announce = AsyncMock()
    monkeypatch.setattr(tmap, "route", fail)
    monkeypatch.setattr(flow, "announce", announce)
    await flow.start_navigation(target.id)
    await until(lambda: incident.nav.last.paused_reason == "route_unavailable")
    assert incident.card.navigation_status == "paused"
    assert incident.nav.last.next_instruction is None
    await until(lambda: any("경로를 확인하지 못했어요" in call.args[0] for call in announce.await_args_list))
    await flow.on_gps(gps(*START))
    assert fail.await_count == 1

    monkeypatch.setattr(settings, "NAV_MODE", "static")
    update = await flow.start_navigation(target.id)
    assert update.paused_reason == "static_mode" and update.next_instruction is None
    assert update.remaining_m == pytest.approx(311, abs=1)
    assert fail.await_count == 1


async def test_arrival_denial_waits_until_reentering_radius(incident, monkeypatch):
    target = nearest(*START)[-1][0]
    monkeypatch.setattr(tmap, "route", AsyncMock(side_effect=walking_route))
    await flow.start_navigation(target.id)
    await until(lambda: incident.nav.status == "active")
    destination = gps(target.lat, target.lng)
    await flow.on_gps(destination.model_copy(update={"accuracy_m": 80}))
    assert incident.pending_question is None
    await flow.on_gps(destination)
    assert incident.pending_question == "arrival_confirm"
    await flow.confirm_arrival(False, None)
    await flow.on_gps(destination)
    assert incident.pending_question is None and incident.nav.status == "paused"
    await flow.on_gps(gps(*START))
    await flow.on_gps(destination)
    assert incident.pending_question == "arrival_confirm"


@asynccontextmanager
async def navigation_server():
    """Use the contract transports in the test while WS2/WS3 routers are being built."""
    app = FastAPI()
    app.get("/api/state")(snapshot)

    @app.websocket("/ws/glasses")
    async def glasses(ws: WebSocket):
        await ws.accept()
        hub.register_glasses(ws.send_json, ws.send_bytes)
        try:
            while True:
                await flow.on_glasses_message(await ws.receive_json())
        except WebSocketDisconnect:
            pass
        finally:
            hub.unregister_glasses()

    @app.post("/tools/a/startNavigation")
    async def start_navigation(body: dict):
        result = await flow.start_navigation(body.get("placeId"))
        return {"ok": result is not None, "say": "", "data": {}}

    @app.post("/tools/a/confirmArrival")
    async def confirm_arrival(body: dict):
        await flow.confirm_arrival(body["arrived"], body.get("gotHelp"))
        return {"ok": True, "say": "", "data": {}}

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await until(lambda: server.started or task.done())
            if task.done():
                await task
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            await task


async def exercise_fake_glasses(route_points):
    async with navigation_server() as address, httpx.AsyncClient(base_url=address) as http:
        async with connected(address, "test-token", http, display=False) as (glasses, workers):
            async def scenario():
                await glasses.ack.wait()
                glasses.lat, glasses.lng = START
                await glasses.send_fix()
                await until(lambda: state.last_gps is not None and state.last_gps.lat == START[0])
                response = await http.post("/tools/a/startNavigation", json={})
                assert response.json()["ok"]
                inc = state.incident
                await until(lambda: inc.nav.status == "arrived_pending_confirm")
                first = inc.nav.target
                assert inc.pending_question == "arrival_confirm"
                assert any(first.name in lines[0] and "도착했나요?" in lines for _, lines, _ in glasses.huds)

                target, _ = (await flow.find_help_places(exclude_current=True))[0]
                since = glasses.hud_seq
                response = await http.post("/tools/a/startNavigation", json={"placeId": target.id})
                assert response.json()["ok"]
                assert inc.card.destination_place_id == target.id
                assert inc.pending_question is None
                await http.post("/tools/a/confirmArrival", json={"arrived": True})
                await until(lambda: inc.nav.status == "active")
                await until(lambda: any(n > since and target.name in lines[0] and lines[1]
                                        for n, lines, _ in glasses.huds))

                initial_m = inc.nav.last.remaining_m
                for lng, lat in route_points():
                    glasses.lat, glasses.lng = lat, lng
                    await glasses.send_fix()
                    await until(lambda: state.last_gps.lat == lat and state.last_gps.lng == lng)
                    if inc.nav.status == "arrived_pending_confirm":
                        break
                assert initial_m > inc.nav.last.remaining_m
                await until(lambda: any(target.name in lines[0] and "도착했나요?" in lines
                                        for _, lines, _ in glasses.huds))
                assert inc.card.navigation_status == "arrived_pending_confirm"
                assert inc.pending_question == "arrival_confirm"
                response = await http.post("/tools/a/confirmArrival", json={"arrived": True, "gotHelp": False})
                assert response.json()["ok"]
                await until(lambda: any("도착을 확인했어요" in lines for _, lines, _ in glasses.huds))
                assert inc.card.navigation_status == "confirmed"
                assert inc.pending_question is None and inc.call.status == "none"
                result = (await http.get("/api/state")).json()["incident"]
                assert result["card"]["destination_place_id"] == target.id
                assert '"arrived": true, "got_help": false' in Path(flow.LOG_DIR, "DEMO-001.jsonl").read_text()
                return first.name, target.name

            return await monitored(asyncio.wait_for(scenario(), 20), workers)


async def test_fake_glasses_navigation_switch_and_arrival(incident, monkeypatch):
    routes = []
    live_tmap = os.getenv("WS5_LIVE_TMAP") == "1"
    fetch = tmap.route

    async def route(fix, target):
        result = await fetch(fix, target) if live_tmap else walking_route(fix, target)
        routes.append(result)
        return result

    monkeypatch.setattr(tmap, "route", route)
    assert await exercise_fake_glasses(lambda: routes[-1].points) == ("CU 대치메트로칸점", "세븐일레븐 대치으뜸점")
