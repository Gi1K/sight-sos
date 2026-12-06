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
from scripts.gps_replay import replay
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
    monkeypatch.setattr(settings, "NAV_MAX_ACCURACY_M", 80)
    monkeypatch.setattr(settings, "NAV_VOICE", True)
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
    low_accuracy = off_route.model_copy(update={"accuracy_m": 151})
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
    await flow.on_gps(destination.model_copy(update={"accuracy_m": 100}))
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


async def test_guidance_cues_and_turn_marker_survive_gps_jitter(incident, monkeypatch):
    from server.services import agora_agents

    state.agent_a_id = "agent-a"
    sent = AsyncMock()
    monkeypatch.setattr(agora_agents, "speak", sent)
    target = nearest(*START)[-1][0]
    length = haversine_m(*START, target.lat, target.lng)

    def point(m):
        return (START[1] + (target.lng - START[1]) * m / length,
                START[0] + (target.lat - START[0]) * m / length)

    guides = (
        tmap.RouteStep(point(0), "보행자도로를 따라 이동", 200, "SP"),
        tmap.RouteStep(point(70), "건물에서 우회전 후 이동", 13, "GP"),
        tmap.RouteStep(point(180), "편의점에서 좌회전 후 이동", 12, "GP"),
        tmap.RouteStep(point(length), "도착", 201, "EP"),
    )
    route = tmap.Route(target, tuple(guide.point for guide in guides), guides, length, length)
    monkeypatch.setattr(tmap, "route", AsyncMock(return_value=route))

    async def advance(m, accuracy=10):
        lng, lat = point(m)
        await flow.on_gps(gps(lat, lng, accuracy))
        await asyncio.sleep(0)

    await flow.start_navigation(target.id, announce_intro=False)
    await until(lambda: incident.nav.status == "active")
    assert sent.await_count == 0
    assert hub.last_hud["turn"] is None

    await advance(20)
    await until(lambda: sent.await_count == 1)
    assert sent.await_args.args == ("agent-a", "다음은 오른쪽이에요.")
    assert sent.await_args.kwargs == {"priority": "APPEND"}
    assert hub.last_hud["turn"] == {"dir": "right", "dist_m": 50}

    incident.call.status = "in-progress"
    await advance(40.2, accuracy=80)
    await until(lambda: sent.await_count == 2)
    assert sent.await_args.args == ("agent-a", "30미터 앞에서 오른쪽이에요.")
    assert sent.await_args.kwargs == {"priority": "IGNORE"}
    assert hub.last_hud["turn"] == {"dir": "right", "dist_m": 30}
    await advance(39)
    await advance(42)
    assert sent.await_count == 2

    trusted_lines = hub.last_hud["lines"][:2]
    await advance(140, accuracy=92)
    assert incident.nav.status == "active"
    assert hub.last_hud["lines"] == [*trusted_lines, "위치 오차 큼 · ±92m"]
    assert hub.last_hud["turn"] is None
    assert sent.await_count == 2

    await advance(140, accuracy=80)
    await until(lambda: sent.await_count == 3)
    assert sent.await_args.args == ("agent-a", "다음은 왼쪽이에요.")
    assert hub.last_hud["turn"] == {"dir": "left", "dist_m": 40}
    await advance(152)
    await until(lambda: sent.await_count == 4)
    assert sent.await_args.args == ("agent-a", "28미터 앞에서 왼쪽이에요.")
    await advance(44)  # GPS moves back to a previously announced step.
    await advance(154)
    assert sent.await_count == 4

    await advance(length)
    assert incident.nav.status == "arrived_pending_confirm"
    assert hub.last_hud["turn"] == {"dir": "arrive", "dist_m": 0}


async def test_reroute_voice_is_once_and_nav_voice_switch_keeps_hud(incident, monkeypatch):
    sent = AsyncMock()
    lookup = AsyncMock(side_effect=walking_route)
    target = nearest(*START)[-1][0]
    monkeypatch.setattr(tmap, "route", lookup)
    monkeypatch.setattr(flow, "announce", sent)
    await flow.start_navigation(target.id)
    await until(lambda: incident.nav.status == "active")
    assert all("다시 찾았어요" not in call.args[0] for call in sent.await_args_list)

    away = gps(START[0] + 0.001, START[1], accuracy=80)
    await flow.on_gps(away)
    await flow.on_gps(away)
    await until(lambda: lookup.await_count == 2 and incident.nav.status == "active")
    await until(lambda: any("길을 다시 찾았어요." in call.args[0] for call in sent.await_args_list))
    await flow.on_gps(away)
    await flow.on_gps(away)
    assert sum("길을 다시 찾았어요." in call.args[0] for call in sent.await_args_list) == 1

    monkeypatch.setattr(settings, "NAV_VOICE", False)
    sent.reset_mock()
    await flow.start_navigation(target.id)
    await until(lambda: lookup.await_count == 3 and incident.nav.status == "active")
    await flow.on_gps(gps(target.lat, target.lng))
    await asyncio.sleep(0)
    sent.assert_not_awaited()
    assert incident.nav.status == "arrived_pending_confirm"
    assert hub.last_hud["turn"] == {"dir": "arrive", "dist_m": 0}


@pytest.mark.parametrize("enabled", [True, False])
async def test_gps_replay_wrong_departure_and_recovery(incident, monkeypatch, enabled):
    monkeypatch.setattr(settings, "NAV_WRONG_WAY", enabled)
    target = nearest(*START)[-1][0]
    distance = haversine_m(*START, target.lat, target.lng)

    def point(m):
        return (START[1] + (target.lng - START[1]) * m / distance,
                START[0] + (target.lat - START[0]) * m / distance)

    spoken = AsyncMock()
    frames = []
    send = hub.hud

    async def record(lines, level="info", **kwargs):
        frames.append((lines[:], level))
        await send(lines, level, **kwargs)

    route = AsyncMock(side_effect=walking_route)
    monkeypatch.setattr(tmap, "route", route)
    monkeypatch.setattr(flow, "announce", spoken)
    monkeypatch.setattr(hub, "hud", record)
    await flow.start_navigation(target.id, announce_intro=False)
    await until(lambda: incident.nav.status == "active")
    async with navigation_server() as address:
        await replay(address, (point(0), point(-35), point(10)), speed=20, accuracy=10, jitter=0)
        if enabled:
            await until(lambda: any(call.args[0] == "맞아요, 이쪽이에요." for call in spoken.await_args_list))

    if not enabled:
        assert flow._navigation.direction is None
        assert incident.nav.status == "active"
        assert not any(lines[1] in ("반대 방향이에요", "맞아요, 이쪽이에요") for lines, _ in frames)
        assert frames[-1][1] == "nav"
        assert frames[-1][0][:2] == [f"→ {target.name}", "보행자도로를 따라 이동"]
        spoken.assert_not_awaited()
        assert route.await_count == 1
        return

    messages = [call.args[0] for call in spoken.await_args_list]
    assert messages.count("반대 방향이에요. 뒤로 돌아서 가세요.") == 1
    assert messages.count("맞아요, 이쪽이에요.") == 1
    assert any(lines[1:] == ["반대 방향이에요", "뒤로 돌아서 가세요"] and level == "warn" for lines, level in frames)
    assert sum(lines[1] == "맞아요, 이쪽이에요" for lines, _ in frames) == 1
    assert route.await_count == 1  # The walk stayed within the lateral off-route threshold.
