"""WS7 계약 시험. 테스트 서버는 루프백 임시 포트만 열고 외부 서비스에 접속하지 않는다."""
import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
import json
import math
import socket
import time
import wave

from fastapi import FastAPI, Form, Header, UploadFile, WebSocket
from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest
import uvicorn

from scripts import e2e_fake, fake_glasses as fake
from server.core.models import CallState, EvidenceRequest, Facility, GpsFix, Incident, SituationCard, VisualObservation
from server.routers import demo

TOKEN = "local-glasses"
SECRET = "local-tool"


@asynccontextmanager
async def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", access_log=False, log_level="critical"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        task.result()
                    await asyncio.sleep(.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 5)


class Rig:
    """아직 병합 전인 WS2/3/4와 길안내 완료 이벤트의 계약 상대편."""

    def __init__(self):
        self.app = FastAPI()
        self.ws = self.gps = self.inc = None
        self.done = {}
        self.tools = []
        self.photos = []
        self.health = {"gps_mode": "live", "evidence_enabled": True, "glasses_audio": "bridge"}
        self.a = self.b = None
        self.app.get("/api/state")(self.state)
        self.app.post("/tools/{role}/{name}")(self.tool)
        self.app.websocket("/ws/glasses")(self.glasses)
        self.app.post("/api/photo")(self.photo)

    def state(self):
        return {"settings": self.health, "incident": self.inc, "last_gps": self.gps,
                "glasses_connected": self.ws is not None}

    async def glasses(self, ws: WebSocket, token: str):
        assert token == TOKEN
        await ws.accept()
        self.ws = ws
        try:
            async for raw in ws.iter_text():
                msg = json.loads(raw)
                if msg["type"] == "hello":
                    assert msg["device"] == "fake_glasses"
                    await ws.send_json({"type": "hello_ack", "incident_id": None})
                elif msg["type"] == "gps":
                    assert abs(time.time() - msg["ts"] / 1000) < 10
                    self.gps = GpsFix(**msg, source="simulated_gps")
                    if self.inc and self.inc.nav.target:
                        target = self.inc.nav.target
                        if math.hypot(self.gps.lat - target.lat, self.gps.lng - target.lng) < .00005:
                            self.inc.nav.status = "arrived_pending_confirm"
                elif msg["type"] == "capture_done":
                    self.done[msg["request_id"]] = msg["ok"]
        finally:
            self.ws = None

    async def photo(self, file: UploadFile, request_id: str = Form(), captured_at: int = Form(),
                    source: str = Form(), x_glasses_token: str = Header()):
        assert x_glasses_token == TOKEN
        assert source == "phone_camera" and file.content_type == "image/jpeg"
        data = await file.read()
        with Image.open(BytesIO(data)) as img:
            assert img.format == "JPEG"
        purpose = "evidence" if self.inc.evidence else "initial"
        assert data == fake.photo_jpeg("addr" if purpose == "evidence" else "cu")
        self.photos.append(request_id)
        self.inc.capture_status = "analyzed"
        self.inc.card.visual = VisualObservation(request_id=request_id, captured_at=captured_at, purpose=purpose,
                                                 source=source, summary="훈련 주소판 10", readable=True,
                                                 model="contract-double", latency_ms=1)
        self.inc.card.session_version += 1
        if self.inc.evidence:
            self.inc.evidence[-1].status = "answered"
            self.inc.evidence[-1].observation_request_id = request_id
        return {"ok": True}

    async def tool(self, role: str, name: str, body: dict, x_tool_secret: str = Header(), incident: str | None = None):
        assert x_tool_secret == SECRET
        assert role == "a" or (role == "b" and incident == self.inc.incident_id)
        self.tools.append(name)
        data = {}
        if name == "startSOS":
            ts = self.gps.ts
            self.inc = Incident(incident_id="DEMO-001", seq=1, started_at=ts, trigger="voice",
                                card=SituationCard(incident_id="DEMO-001", created_at=ts, updated_at=ts),
                                call=CallState(mode="browser"))
            def facility(key, delta):
                return Facility(id=key, name="안심지킴이집 " + key, road_address="훈련로 " + key,
                                lat=self.gps.lat + delta, lng=self.gps.lng, source="fixture")
            self.a, self.b = facility("가", .0006), facility("나", -.0002)
            await self.ws.send_json({"type": "capture", "request_id": "first", "purpose": "initial"})
        elif name == "getSituation":
            photo = self.inc.card.visual.model_dump(include={"texts", "readable", "purpose", "source"})
            data = {"observed": {"photo": photo}}
        elif name == "requestEvidence":
            assert body["kind"] == "building_number"
            self.inc.evidence.append(EvidenceRequest(request_id="question", kind=body["kind"],
                                                     asked_at=self.gps.ts, status="asked_wearer"))
        elif name == "answerEvidenceRequest":
            assert body["consent"] is True
            self.inc.evidence[-1].status = "capturing"
            await self.ws.send_json({"type": "capture", "request_id": "next", "purpose": "evidence"})
        elif name == "findHelpPlace":
            f = self.b if body.get("excludeCurrent") else self.a
            data = {"places": [{"placeId": f.id, "name": f.name, "distance_m": 60}]}
        elif name == "startNavigation":
            target = self.a if body["placeId"] == self.a.id else self.b
            self.inc.nav.target = target
            self.inc.nav.status = "active"
            self.inc.card.destination_place_id = target.id
            await self.ws.send_json({"type": "hud", "lines": ["→ " + target.name, "다음 안내", "남은 거리"], "level": "nav"})
        elif name == "confirmArrival":
            assert body == {"arrived": True} and self.inc.nav.status == "arrived_pending_confirm"
            self.inc.nav.status = "confirmed"
        elif name == "requestTestCall":
            assert body == {"consent": True}
            self.inc.call.status = "requested"
        else:
            pytest.fail("예상 밖의 도구 " + name)
        return {"ok": True, "data": data, "say": "확인했어요."}


@pytest.mark.parametrize("with_call", [False, True])
async def test_e2e_over_local_http_and_ws(with_call, capsys):
    rig = Rig()
    async with serve(rig.app) as server:
        await e2e_fake.run(server, TOKEN, SECRET, call=with_call)
    assert rig.photos == ["first", "next"] and rig.done == {"first": True, "next": True}
    assert rig.tools.count("getSituation") == 2 and rig.tools.count("startNavigation") == 2
    assert rig.tools.count("requestTestCall") == int(with_call)
    assert rig.inc.nav.status == "confirmed"
    output = capsys.readouterr().out
    assert "FAIL" not in output and "PASS" in output and TOKEN not in output and SECRET not in output


async def test_existing_glasses_are_not_replaced():
    rig = Rig()
    rig.ws = object()
    async with serve(rig.app) as server:
        with pytest.raises(e2e_fake.CheckFailed, match="기존 안경"):
            await e2e_fake.run(server, TOKEN, SECRET)
    assert rig.tools == []


class Frames:
    def __init__(self, incoming=()):
        self.incoming = incoming
        self.sent = []

    async def send(self, frame):
        self.sent.append(frame)

    async def __aiter__(self):
        for frame in self.incoming:
            yield frame


async def test_failed_upload_acknowledged_without_echoing_response(capsys):
    def reject(req):
        assert req.headers["X-Glasses-Token"] == TOKEN
        return httpx.Response(401, text=TOKEN)

    ws = Frames()
    async with httpx.AsyncClient(transport=httpx.MockTransport(reject), base_url=fake.LOCAL_SERVER) as http:
        glasses = fake.FakeGlasses(ws, http, TOKEN)
        await glasses.capture({"type": "capture", "request_id": "r1", "purpose": "initial"})
    assert json.loads(ws.sent[-1]) == {"type": "capture_done", "request_id": "r1", "ok": False,
                                       "error": "photo upload HTTP 401"}
    assert TOKEN not in capsys.readouterr().err


async def test_audio_reset_drops_old_pcm_and_wav_uses_100ms(tmp_path):
    audio = fake.Audio()
    ws = Frames([bytes([1]) * 640, '{"type":"audio_reset"}', bytes([2]) * 40])
    glasses = fake.FakeGlasses(ws, None, TOKEN, audio=audio)
    with pytest.raises(ConnectionError):
        await glasses.receive()
    output = bytearray(64)
    audio.render(output, 32, None, None)
    assert output == bytes([2]) * 40 + bytes(24)
    path = tmp_path / "short.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes([3]) * 36)
    task = asyncio.create_task(fake.send_wav(ws, path))
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert ws.sent == [bytes([3]) * 36 + bytes(3200 - 36)]


def test_steps_photos_and_hud():
    lat, lng = 37.5, 127.06
    destination = {"lat": lat + .0003, "lng": lng}
    next_lat, next_lng = fake.step_toward(lat, lng, destination)
    assert math.radians(next_lat - lat) * 6371000 == pytest.approx(10)
    assert next_lng == lng
    assert fake.step_toward(lat, lng, {"lat": lat, "lng": lng}) == (lat, lng)
    assert fake.ws_address("https://example.test/", "+&") == "wss://example.test/ws/glasses?token=%2B%26"
    assert len(fake.hud_box(["가" * 20], "info").splitlines()) == 6
    assert len({fake.photo_jpeg(photo) for photo in fake.SIGNS}) == 3


def test_browser_pages_served_through_router():
    app = FastAPI()
    app.include_router(demo.router)
    with TestClient(app) as client:
        for path in ("/demo", "/static/rtc_client.html"):
            response = client.get(path)
            assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
            assert 'lang="ko"' in response.text


async def test_keyboard_uses_next_photo_and_current_target(monkeypatch):
    import os

    target = {"lat": 37.51, "lng": 127.06}
    ws = Frames()

    def state(req):
        assert req.url.path == "/api/state"
        return httpx.Response(200, json={"incident": {"nav": {"target": target}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(state), base_url=fake.LOCAL_SERVER) as http:
        glasses = fake.FakeGlasses(ws, http, TOKEN)
        rfd, wfd = os.pipe()
        with os.fdopen(rfd) as reader, os.fdopen(wfd, "wb") as writer:
            monkeypatch.setattr("sys.stdin", reader)
            writer.write(b"pswq")
            writer.flush()
            await asyncio.wait_for(glasses.keyboard(), 2)
        assert glasses.photo == "seven"
        sos, gps = map(json.loads, ws.sent)
        assert sos == {"type": "sos", "source": "key"}
        assert (gps["lat"], gps["lng"]) == (glasses.lat, glasses.lng) and gps["type"] == "gps"


async def test_fake_upload_matches_available_photo_router(tmp_path, monkeypatch):
    from server.config import settings
    from server.core import flow

    router = pytest.importorskip("server.routers.photo")
    app = FastAPI()
    app.include_router(router.router)
    monkeypatch.setattr(settings, "GLASSES_TOKEN", TOKEN)
    monkeypatch.setattr(router, "PHOTO_DIR", tmp_path)
    seen = []

    async def on_photo(request_id, path, captured_at, source):
        with Image.open(path) as img:
            assert img.format == "JPEG"
        seen.append((request_id, source))

    monkeypatch.setattr(flow, "on_photo", on_photo)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=fake.LOCAL_SERVER) as http:
        ws = Frames()
        glasses = fake.FakeGlasses(ws, http, TOKEN)
        await glasses.capture({"request_id": "capture-test", "purpose": "initial"})
    assert seen == [("capture-test", "phone_camera")]
    assert json.loads(ws.sent[-1])["ok"] is True


@pytest.mark.parametrize("recording", [False, True], ids=["projector", "record"])
def test_projector_reply_receipt_and_destination_history(tmp_path, recording):
    """카드 반영·B 전송을 구분하고 GPS 약화나 인시던트 교체 때 이전 안내를 지운다."""
    from pathlib import Path
    import shutil
    import subprocess

    chrome = shutil.which("chromium") or shutil.which("google-chrome")
    if not chrome:
        mac_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if not mac_chrome.is_file():
            pytest.skip("프로젝터 회귀 확인용 Chrome 미설치")
        chrome = str(mac_chrome)

    html = (demo.STATIC / "demo.html").read_text()
    offline = "<script>window.fetch = () => new Promise(() => {});</script>"
    checks = """
        const req = {status:"answered", kind:"building_number", card_version:3,
                     reply_text:"사진에 10이 보여요.", reply_sent_at:null};
        const target = {id:"first", name:"첫 목적지"};
        const nav = {status:"active", target, last:{facility:target, remaining_m:45, next_instruction:"직진"}};
        const state = {incident:{incident_id:"DEMO-001", started_at:1, nav, evidence:[req],
                                 card:{session_version:9}}, time:1000};
        function check(ok, message) { if (!ok) throw Error(message); }
        try {
          render(state);
          check(el("cardStep").textContent === "카드 v2 → v3", "관측 버전");
          check(el("replyStatus").textContent.includes("미전송"), "미전송 표시");
          req.reply_sent_at = 1100;
          nav.target = nav.last.facility = {id:"second", name:"다음 목적지"};
          render(state);
          check(el("replyStep").textContent === "B 답변 전송", "전송 영수증");
          check(el("changesList").children.length === 1, "목적지 교체");
          nav.status = "paused"; nav.last.paused_reason = "low_accuracy";
          render(state);
          check(el("distanceField").hidden && el("instructionField").hidden, "약한 GPS");
          check(el("changesList").children.length === 1, "같은 목적지");
          state.incident.incident_id = "DEMO-002";
          render(state); check(el("changes").hidden, "새 인시던트");
          document.body.dataset.verdict = "PASS";
        } catch (err) { document.body.dataset.verdict = err.message; }
    """
    if recording:
        checks = """
          try {
            const hud = {lines:["→ 목적지", "", "남은 46m"], level:"nav", ts:1234000};
            render({time:1234000, hud, settings:{}, incident:null});
            const canvas = el("recordCanvas").getBoundingClientRect();
            const camera = document.querySelector(".rec-camera").getBoundingClientRect();
            const frame = el("recFrame").getBoundingClientRect();
            if (Math.abs(canvas.width/canvas.height - 16/9) > .001 ||
                Math.abs(camera.width/canvas.width - .5) > .001 ||
                Math.abs(frame.width/frame.height - 480/352) > .003) throw Error("녹화 화면 비율");
            const lines = [0,1,2].map(n => el("rec"+n).textContent);
            if (JSON.stringify(lines) !== JSON.stringify(hud.lines)) throw Error("HUD 원문");
            if (el("recHudTime").textContent !== at(hud.ts) ||
                !/^\\d{2}:\\d{2}:\\d{2}$/.test(el("recClock").textContent)) throw Error("동기화 시각");
            if (!el("recA").contains(el("bubbleA")) || !el("recB").contains(el("bubbleB")) ||
                el("recExchange").querySelectorAll(".steps li").length !== 5) throw Error("하단 대화");
            document.body.dataset.verdict = "PASS";
          } catch (err) { document.body.dataset.verdict = err.message; }
        """
    page = tmp_path / "projector.html"
    page.write_text(html.replace("</head>", offline + "</head>").replace("</body>", "<script>" + checks + "</script></body>"))
    result = subprocess.run(
        [chrome, "--headless", "--disable-background-networking", "--no-first-run",
         f"--user-data-dir={tmp_path / 'profile'}", "--window-size=1920,1080", "--host-resolver-rules=MAP * ~NOTFOUND", "--dump-dom", page.as_uri() + ("?mode=record" if recording else "")],
        capture_output=True, text=True, timeout=20, check=True,
    )
    body = result.stdout.partition("<body")[2].partition(">")[0]
    assert 'data-verdict="PASS"' in body, body


async def test_demo_speech_caches_only_current_assistant_lines(monkeypatch):
    from fastapi import Response
    from types import SimpleNamespace

    current = SimpleNamespace(incident_id="DEMO-007", started_at=11,
                              call=SimpleNamespace(status="in-progress", agent_b_id="b7"))
    monkeypatch.setattr(demo.state, "incident", current)
    monkeypatch.setattr(demo.state, "agent_a_id", "a7")
    monkeypatch.setattr(demo, "_cached_context", None)
    monkeypatch.setattr(demo, "_speech_lock", asyncio.Lock())
    seen = []

    async def history(agent):
        seen.append(agent)
        await asyncio.sleep(0)
        return [{"role": "assistant", "content": "이전 발화"}, {"role": "assistant", "content": f"<{agent}> 새 발화"},
                {"role": "user", "content": "사용자 원문"}]

    monkeypatch.setattr(demo.agora_agents, "history", history)
    expected = {"incident_id": "DEMO-007", "started_at": 11, "a": "a7 새 발화", "b": "b7 새 발화"}
    first, second = await asyncio.gather(demo.demo_speech(Response()), demo.demo_speech(Response()))
    assert first == second == expected
    assert sorted(seen) == ["a7", "b7"]
    current.call.status = "completed"
    assert (await demo.demo_speech(Response()))["b"] == ""
    monkeypatch.setattr(demo.state, "incident", None)
    monkeypatch.setattr(demo.state, "agent_a_id", None)
    assert await demo.demo_speech(Response()) == {"incident_id": None, "started_at": None, "a": "", "b": ""}


async def test_demo_speech_partial_failure_and_incident_switch(monkeypatch):
    from fastapi import Response
    from types import SimpleNamespace

    i = SimpleNamespace(incident_id="DEMO-007", started_at=22,
                        call=SimpleNamespace(status="in-progress", agent_b_id="b"))
    monkeypatch.setattr(demo.state, "incident", i)
    monkeypatch.setattr(demo.state, "agent_a_id", "a")
    monkeypatch.setattr(demo, "_cached_context", None)
    monkeypatch.setattr(demo, "_speech_lock", asyncio.Lock())

    async def delayed(agent):
        if agent == "a":
            await asyncio.sleep(60)
        return [{"role": "assistant", "content": "건물번호 10이에요."}]

    monkeypatch.setattr(demo.agora_agents, "history", delayed)
    result = await asyncio.wait_for(demo.demo_speech(Response()), timeout=2.5)
    assert (result["a"], result["b"]) == ("", "건물번호 10이에요.")

    async def switch(agent):
        demo.state.incident = None
        return [{"role": "assistant", "content": "이전 인시던트 문장"}]

    monkeypatch.setattr(demo, "_cached_until", 0)
    monkeypatch.setattr(demo.agora_agents, "history", switch)
    assert await demo.demo_speech(Response()) == {"incident_id": None, "started_at": None, "a": "", "b": ""}

async def test_no_call_run_stops_before_sos_if_auto_call_is_on():
    rig = Rig()
    rig.health["auto_call"] = True
    async with serve(rig.app) as server:
        with pytest.raises(e2e_fake.CheckFailed, match="AUTO_CALL=0"):
            await e2e_fake.run(server, TOKEN, SECRET)
    assert not rig.tools and rig.inc is None


async def test_auto_demo_voice_events_cache_and_playback_order(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import openai
    from scripts import auto_demo

    monkeypatch.setattr(auto_demo, "DIR", tmp_path)
    monkeypatch.setattr(demo, "VOICE_DIR", tmp_path)
    monkeypatch.setattr(demo, "_tts_lock", asyncio.Lock())
    journal = auto_demo.Journal()
    roles = ["wearer", "a", "b", "callee"]
    for role in roles:
        journal.add(role, f"{role} 테스트 문장")
    calls = []

    class SpeechClient:
        def __init__(self, **kwargs):
            self.audio = SimpleNamespace(speech=self)
        async def __aenter__(self):
            return self
        async def __aexit__(self, *exc):
            pass
        async def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(content=b"cached-audio")

    monkeypatch.setattr(openai, "AsyncOpenAI", SpeechClient)
    app = FastAPI()
    app.include_router(demo.router)
    audio_path = f"/api/demo-voice/{journal.id}"
    headers = {"X-Demo-Playback": "ended"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1234)),
                                 base_url="http://localhost") as client:
        events = (await client.get("/api/demo-voice")).json()["events"]
        assert [e["role"] for e in events] == roles
        for seq in (1, 1, 2, 3, 4):
            response = await client.get(f"{audio_path}/{seq}/audio")
            assert response.status_code == 200 and response.content == b"cached-audio"
        assert [c["voice"] for c in calls] == ["nova", "marin", "cedar", "alloy"]
        assert all(c["model"] == "gpt-4o-mini-tts" for c in calls)
        assert (await client.post(f"{audio_path}/2/played", headers=headers)).status_code == 409
        assert (await client.post(f"{audio_path}/1/played", headers=headers)).is_success
        assert (await client.post(f"{audio_path}/1/played", headers=headers)).is_success
        await journal.heard(1, timeout=.5)
        res = await client.get("/api/demo-voice", params={"run": journal.id, "after": 3})
        assert [e["seq"] for e in res.json()["events"]] == [4]
        assert (await client.get(f"{audio_path}/5/audio")).status_code == 404
        assert (await client.post(f"{audio_path}/2/played", headers={**headers,"x-forwarded-for":"192.0.2.1"})).status_code == 403


async def test_auto_demo_refuses_real_phone_before_reset(monkeypatch):
    from scripts import auto_demo
    async def real_phone(_):
        return {"settings": {"phone_mode": "agora_bridge", "auto_call": True}}
    monkeypatch.setattr(auto_demo.Scenario, "state", real_phone)
    with pytest.raises(RuntimeError, match="sim"):
        await auto_demo.main(use_open_screen=True)


@pytest.mark.parametrize(("connected", "a_id", "message"), [
    (False, None, "실안경을 연결"),
    (True, None, "음성 세션"),
])
async def test_physical_demo_requires_device_and_voice_before_reset(monkeypatch, connected, a_id, message):
    from scripts import auto_demo

    async def state(_):
        return {
            "settings": {"phone_mode": "sim", "auto_call": True, "evidence_enabled": True,
                         "dispatch_relay": True, "gps_mode": "live", "nav_mode": "tmap"},
            "glasses_connected": connected, "agent_a": {"id": a_id},
        }

    monkeypatch.setattr(auto_demo.Scenario, "state", state)
    with pytest.raises(RuntimeError, match=message):
        await auto_demo.main(False, real_glasses=True)


async def test_physical_demo_routes_say_and_both_capture_ids(monkeypatch, tmp_path):
    from pathlib import Path
    from unittest.mock import AsyncMock
    from scripts import auto_demo
    from server.app import app
    from server.core import flow

    monkeypatch.setattr(auto_demo, "DIR", tmp_path)
    monkeypatch.setattr(flow.settings, "GLASSES_TOKEN", TOKEN)
    monkeypatch.setattr(flow.settings, "TOOL_SECRET", SECRET)
    monkeypatch.setattr(flow.state, "glasses_connected", True)
    monkeypatch.setattr(flow.state, "agent_a_id", "glasses-a")
    monkeypatch.setattr(flow, "_navigation", None)
    monkeypatch.setattr(flow, "demo", {"gps_override": False})
    monkeypatch.setattr(flow, "on_photo", AsyncMock())
    monkeypatch.setattr(auto_demo.agora_agents, "speak", AsyncMock())
    incident = Incident(incident_id="DEMO-001", seq=1, started_at=1, trigger="voice", capture_request_id="cu-id",
                        call=CallState(mode="browser"), card=SituationCard(incident_id="DEMO-001", updated_at=1, created_at=1))
    flow.state.incident = incident
    journal = auto_demo.Journal(real_glasses=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                                 headers={"X-Tool-Secret": SECRET}) as client:
        scene = auto_demo.Scenario(client)
        await auto_demo.send_position(None, scene, *auto_demo.ORIGIN)
        assert flow.demo["gps_override"] and flow.state.last_gps.source == "simulated_gps"
        camera = asyncio.create_task(auto_demo.watch_captures(scene, incident.incident_id))
        try:
            async with asyncio.timeout(2):
                while flow.on_photo.await_count != 1:
                    await asyncio.sleep(.02)
            request = EvidenceRequest(request_id="b-question", kind="building_number", asked_at=1, status="asked_wearer")
            incident.evidence.append(request)
            await auto_demo.wearer_tool(scene, journal, "answerEvidenceRequest", consent=True)
            async with asyncio.timeout(2):
                while flow.on_photo.await_count < 2:
                    await asyncio.sleep(.02)
            await asyncio.sleep(.15)
            photos = [(a.args[0], Path(a.args[1]).name, a.args[3]) for a in flow.on_photo.await_args_list]
            assert photos == [("cu-id", "sign_cu.png", "fixture"),
                              (request.observation_request_id, "sign_addr.png", "fixture")]
            assert auto_demo.agora_agents.speak.await_count == 1
            who, text = auto_demo.agora_agents.speak.await_args.args
            assert who == "glasses-a" and text
            assert not journal.events and not journal.glasses_captions
            narration = auto_demo.Narration(journal, flow.LOG_DIR / "DEMO-001.jsonl", 0, scene)
            narration.log_updates()
            assert journal.glasses_captions == [text]
            journal.add("wearer", "도착했어")
            assert [e["role"] for e in journal.events] == ["wearer"]
            assert journal.events[0]["glasses_captions"] == [text]
            flow.state.glasses_connected = False
            with pytest.raises(RuntimeError, match="연결이 끊겼습니다"):
                await asyncio.wait_for(camera, 1)
        finally:
            camera.cancel()
            await asyncio.gather(camera, return_exceptions=True)
            await auto_demo.demo_input(client, "stop")
            await flow.reset_incident()
        assert not flow.demo["gps_override"]
