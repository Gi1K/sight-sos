"""WS6 전화: 서명(Node 데모와 같은 결과), VoiceML XML, allowlist, 중복 발신 방지, Stream start 검증, status form/JSON.

다른 레인 모듈(agora_agents, bridge.manager)과 한국AI통신 REST는 여기서 가짜로 바꾼다. 실제 발신은 없다.
"""
import asyncio
import base64
import json
import sys
import time
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.config import settings
from server.core import flow
from server.core.state import state
from server.routers import phone
from server.services import koreaaitel as kat
from server.services import phone_call

PUBLIC = "https://example.ngrok-free.dev"
SECRET = "test-secret"
ACCOUNT = "AC1"
TO = "01012345678"
FMT = {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}
LOUD = base64.b64encode(b"\x00" * 160).decode()      # 유성 프레임
QUIET = base64.b64encode(b"\xff" * 160).decode()


class FakeAgents(types.ModuleType):
    def __init__(self):
        super().__init__("server.services.agora_agents")
        self.started, self.spoken, self.left, self.fail_speak = [], [], [], False

    async def start_agent_b(self, incident):
        self.started.append(incident.incident_id)
        return f"agent-b-{len(self.started)}"

    async def speak(self, agent_id, text, priority="APPEND", interruptable=True):
        if self.fail_speak:
            raise RuntimeError("speak down")
        self.spoken.append((agent_id, text, priority, interruptable))

    async def history(self, agent_id):
        return [{"role": "assistant", "content": "지금 위치는 테헤란로 88길 10 근처로 보여요."}]

    async def leave(self, agent_id):
        self.left.append(agent_id)


class FakeBridge:
    def __init__(self, agent_frames: int):
        self.pushed = bytearray()
        self.cleared = 0
        self.q: asyncio.Queue[bytes] = asyncio.Queue()
        for _ in range(agent_frames):                # 에이전트 음성 10ms(320바이트)씩, 큰 진폭
            self.q.put_nowait(b"\x00\x40" * 160)

    def push_pcm16(self, pcm):
        self.pushed.extend(pcm)

    async def recv_pcm16(self):
        return await self.q.get()

    def clear_inbound(self):
        self.cleared += 1


class FakeManager(types.ModuleType):
    def __init__(self):
        super().__init__("server.bridge.manager")
        self.opened, self.closed, self.bridge, self.agent_frames = [], [], None, 100

    async def open_phone_bridge(self, seq):
        self.opened.append(seq)
        self.bridge = FakeBridge(self.agent_frames)
        return self.bridge

    async def close_phone_bridge(self, seq):
        self.closed.append(seq)


@pytest.fixture
def env(monkeypatch, tmp_path):
    for k, v in {"PUBLIC_BASE_URL": PUBLIC, "KAT_WEBHOOK_SECRET": SECRET, "KAT_ACCOUNT_ID": ACCOUNT,
                 "KAT_API_KEY": "k", "KAT_FROM": "070-0000-0000", "CALL_ALLOWLIST": f"+82 10-1234-5678,01099998888",
                 "PHONE_MODE": "agora_bridge", "TOOL_SECRET": "tool", "DEMO_LANG": "ko"}.items():
        monkeypatch.setattr(settings, k, v)
    agents, manager, created = FakeAgents(), FakeManager(), []

    async def fake_create_call(body, idempotency_key):
        created.append((body, idempotency_key))
        return {"callId": f"CA{len(created)}", "status": "queued", "recording": True}

    monkeypatch.setitem(sys.modules, "server.services.agora_agents", agents)
    monkeypatch.setitem(sys.modules, "server.bridge.manager", manager)
    monkeypatch.setattr(kat, "create_call", fake_create_call)
    monkeypatch.setattr(flow, "LOG_DIR", tmp_path)
    monkeypatch.setattr(phone, "OPENING_DELAY_S", 0.0)
    monkeypatch.setattr(phone, "OPENING_RETRY_S", 0.0)
    monkeypatch.setattr(phone, "OPENING_GUARD_S", 0.0)
    monkeypatch.setattr(phone, "_streams", 0)
    monkeypatch.setattr(phone_call, "PREPARE", False)      # 미리 준비는 전용 테스트에서만
    phone_call.reset()
    yield types.SimpleNamespace(agents=agents, manager=manager, created=created, logs=tmp_path)
    phone_call.reset()


@pytest.fixture
def client(env):
    app = FastAPI()
    app.include_router(phone.router)
    with TestClient(app) as c:
        yield c


def signed(path: str, form: dict) -> dict:
    return {"X-Signature": kat.compute_signature(PUBLIC + path, form, SECRET)}


def voiceml_form(call_id: str) -> dict:
    return {"AccountId": ACCOUNT, "CallId": call_id, "CallStatus": "in-progress", "Direction": "outbound",
            "From": "07000000000", "To": TO}


async def new_incident():
    return await flow.start_sos("누가 따라오는 것 같아요", "manual")


def placed(client) -> tuple[str, str]:
    """인시던트를 만들고 발신한 뒤 VoiceML까지 받아 (call_id, stream token)."""
    inc = asyncio.run(new_incident())
    result = asyncio.run(phone_call.place_call(inc))
    r = client.post("/phone/voiceml", data=voiceml_form(result.call_id), headers=signed("/phone/voiceml", voiceml_form(result.call_id)))
    assert r.status_code == 200
    token = r.text.split('name="token" value="')[1].split('"')[0]
    return result.call_id, token


def start_event(call_id, token, **over) -> str:
    start = {"accountId": ACCOUNT, "callId": call_id, "customParameters": {"token": token}, "mediaFormat": FMT,
             "streamId": "S1", "tracks": ["inbound"]}
    start.update(over)
    return json.dumps({"event": "start", "start": start})


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


# ───────────── 서명 ─────────────
def test_signature_matches_node_demo(env):
    """Node `verifyForm`(clawops-core-demo/voice.mjs)에 같은 입력을 넣어 얻은 값과 같아야 한다."""
    url = PUBLIC + "/phone/voiceml?mode=say"
    form = kat.parse_form(b"To=01012345678&From=07000000000&CallId=CA123&AccountId=AC1&Direction=outbound&CallStatus=in-progress")
    node = "p3PkWFQ4l2KbNzqNwDmB1U7JtXOSBC3oGzr3AUggOvI="
    assert kat.compute_signature(url, form, SECRET) == node
    assert kat.verify_signature(url, form, node)
    assert not kat.verify_signature(PUBLIC + "/phone/voiceml", form, node)          # 쿼리가 빠지면 불일치
    assert not kat.verify_signature(url, {**form, "To": "01000000000"}, node)
    assert not kat.verify_signature(url, form, None)
    assert not kat.verify_signature(url, form, "")
    # URL 인코딩된 한글·더하기·빈 값
    form2 = kat.parse_form(b"CallId=CA%2B1&Note=%ED%95%9C%EA%B8%80+%EA%B0%92&Empty=")
    assert form2 == {"CallId": "CA+1", "Note": "한글 값", "Empty": ""}
    assert kat.verify_signature(PUBLIC + "/phone/status", form2, "N+n2HVAt4oISasEnqLzkpBvooA8eof1Xn3j1o6YqLho=")


def test_duplicate_keys_and_missing_secret_rejected(env, monkeypatch):
    assert kat.parse_form(b"CallId=a&CallId=b") is None
    assert kat.parse_form(b"x" * 9000) is None
    monkeypatch.setattr(settings, "KAT_WEBHOOK_SECRET", "")
    assert not kat.verify_signature(PUBLIC, {}, kat.compute_signature(PUBLIC, {}, ""))


def test_normalize_number():
    assert kat.normalize_number("+82 10-1234-5678") == TO
    assert kat.normalize_number("0082-10-1234-5678") == TO
    assert kat.normalize_number("821012345678") == TO
    assert kat.is_mobile(TO) and not kat.is_mobile("07000000000") and not kat.is_mobile("123")


# ───────────── 발신 ─────────────
async def test_place_call_uses_first_allowlist_number_only(env):
    inc = await new_incident()
    result = await phone_call.place_call(inc)
    assert (result.mode, result.status, result.call_id, result.agent_b_id) == ("agora_bridge", "queued", "CA1", "agent-b-1")
    body, key = env.created[0]
    assert body["To"] == TO and body["From"] == "07000000000" and key == f"{inc.incident_id}-{inc.started_at}"
    assert body["Url"] == PUBLIC + "/phone/voiceml" and body["StatusCallback"] == PUBLIC + "/phone/status"
    assert body["Method"] == "POST" and body["Timeout"] == 30
    assert body["Record"] is False                                   # 통화 녹음 끔
    assert "AgentId" not in body and "CallContext" not in body


@pytest.mark.parametrize("allow,cause", [("", "allowlist_empty"), ("0212345678", "allowlist_not_mobile"),
                                         ("123", "allowlist_not_mobile")])
async def test_no_call_outside_allowlist(env, monkeypatch, allow, cause):
    monkeypatch.setattr(settings, "CALL_ALLOWLIST", allow)
    result = await phone_call.place_call(await new_incident())
    assert result.status == "failed" and result.hangup_cause == cause
    assert env.created == [] and env.agents.started == []          # 발신도 에이전트도 없음


async def test_duplicate_call_prevented(env):
    inc = await new_incident()
    first, second = await asyncio.gather(phone_call.place_call(inc), phone_call.place_call(inc))
    third = await phone_call.place_call(inc)
    assert first.call_id == second.call_id == third.call_id == "CA1"
    assert len(env.created) == 1 and len(env.agents.started) == 1


async def test_retry_only_after_failure(env):
    inc = await new_incident()
    await phone_call.place_call(inc)
    await phone_call.note_status(phone_call.record("CA1"), "no-answer")
    assert env.agents.left == ["agent-b-1"]                          # Stream 없이 끝난 통화는 B를 내보낸다
    again = await phone_call.place_call(inc)
    assert again.call_id == "CA2" and env.created[1][1] == f"{inc.incident_id}-{inc.started_at}-2"


async def test_create_call_error_is_failed_and_agent_leaves(env, monkeypatch):
    async def boom(body, key):
        raise kat.KatError(403, {"code": "api_key_scope_denied"})
    monkeypatch.setattr(kat, "create_call", boom)
    result = await phone_call.place_call(await new_incident())
    assert result.status == "failed" and result.hangup_cause == "http_403:api_key_scope_denied"
    assert env.agents.left == ["agent-b-1"]


async def test_browser_mode_never_dials(env, monkeypatch):
    monkeypatch.setattr(settings, "PHONE_MODE", "browser")
    result = await phone_call.place_call(await new_incident())
    assert (result.mode, result.status, result.call_id) == ("browser", "in-progress", None)
    assert env.created == [] and env.agents.started


# ───────────── VoiceML ─────────────
def test_voiceml_stream_xml(client, env):
    call_id, token = placed(client)
    form = voiceml_form(call_id)
    r = client.post("/phone/voiceml", data=form, headers=signed("/phone/voiceml", form))
    assert r.headers["content-type"].startswith("application/xml")
    assert r.text == ('<?xml version="1.0" encoding="UTF-8"?>\n<Response><Connect>'
                      f'<Stream url="wss://example.ngrok-free.dev/ws/phone"><Parameter name="token" value="{token}"/>'
                      '</Stream></Connect><Hangup/></Response>')
    assert len(token) >= 32


def test_voiceml_rejects_bad_signature_and_account(client, env):
    call_id, _ = placed(client)
    form = voiceml_form(call_id)
    assert client.post("/phone/voiceml", data=form).status_code == 403
    assert client.post("/phone/voiceml", data=form, headers={"X-Signature": "AAAA"}).status_code == 403
    # 쿼리를 붙이면 서명 URL이 달라진다
    assert client.post("/phone/voiceml?mode=say", data=form, headers=signed("/phone/voiceml", form)).status_code == 403
    other = {**form, "AccountId": "AC2"}
    assert client.post("/phone/voiceml", data=other, headers=signed("/phone/voiceml", other)).status_code == 403


def test_voiceml_unknown_call_hangs_up(client, env):
    form = voiceml_form("CA-unknown")
    r = client.post("/phone/voiceml", data=form, headers=signed("/phone/voiceml", form))
    assert r.status_code == 200 and "<Hangup/>" in r.text and "<Stream" not in r.text


def test_voiceml_say_mode_speaks_disclaimer(client, env):
    call_id, _ = placed(client)
    form = voiceml_form(call_id)
    r = client.post("/phone/voiceml?mode=say", data=form, headers=signed("/phone/voiceml?mode=say", form))
    assert "<Say>해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다." in r.text
    assert r.text.endswith("</Say><Hangup/></Response>") and "<Stream" not in r.text


def test_smoke_requires_secret_and_dials_allowlist(client, env):
    assert client.post("/phone/smoke?mode=say").status_code == 401
    r = client.post("/phone/smoke?mode=echo", headers={"X-Tool-Secret": "tool"}).json()
    assert r["ok"] and r["call_id"] == "CA1"
    body, _ = env.created[0]
    assert body["To"] == TO and body["Url"] == PUBLIC + "/phone/voiceml?mode=echo" and body["Record"] is False
    form = voiceml_form("CA1")
    xml = client.post("/phone/voiceml?mode=echo", data=form, headers=signed("/phone/voiceml?mode=echo", form)).text
    assert xml.index("<Say>해커톤 모의 신고입니다.") < xml.index("<Connect>")


# ───────────── StatusCallback ─────────────
def test_status_form_and_json(client, env):
    call_id, _ = placed(client)
    form = {"AccountId": ACCOUNT, "CallId": call_id, "CallStatus": "ringing", "Direction": "outbound",
            "From": "07000000000", "To": TO, "Timestamp": "1"}
    assert client.post("/phone/status", data=form, headers=signed("/phone/status", form)).json() == {"ok": True}
    assert state.incident.call.status == "ringing" and state.incident.card.call_status == "ringing"
    assert client.post("/phone/status", data=form, headers={"X-Signature": "bad"}).status_code == 403

    body = {"CallId": call_id, "CallStatus": "completed", "HangupCause": "normal_clearing", "Duration": "54"}
    assert client.post("/phone/status", json=body).status_code == 200            # 서명 없는 JSON
    assert state.incident.call.status == "completed" and state.incident.call.hangup_cause == "normal_clearing"
    assert client.post("/phone/status", json=body, headers={"X-Signature": "bad"}).status_code == 403
    assert env.agents.left == ["agent-b-1"]


def test_status_for_unknown_call_changes_nothing(client, env):
    placed(client)
    r = client.post("/phone/status", json={"CallId": "CA-other", "CallStatus": "failed"})
    assert r.status_code == 200 and state.incident.call.status != "failed"


# ───────────── Stream ─────────────
def expect_closed(ws) -> int:
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_text()
    return e.value.code


@pytest.mark.parametrize("mutate", [
    lambda c, t: start_event("CA-unknown", t),
    lambda c, t: start_event(c, "wrong-token"),
    lambda c, t: start_event(c, t, accountId="AC2"),
    lambda c, t: start_event(c, t, mediaFormat={**FMT, "sampleRate": 16000}),
    lambda c, t: start_event(c, t, customParameters=None),
    lambda c, t: json.dumps({"event": "media", "media": {"payload": QUIET}}),
    lambda c, t: "not json",
])
def test_stream_start_validation_closes_1008(client, env, mutate):
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(json.dumps({"event": "connected"}))
        ws.send_text(mutate(call_id, token))
        assert expect_closed(ws) == 1008
    assert env.manager.opened == []


def test_stream_start_timeout(client, env, monkeypatch):
    monkeypatch.setattr(phone, "START_TIMEOUT_S", 0.1)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(json.dumps({"event": "connected"}))
        assert expect_closed(ws) == 1008


def test_stream_token_is_one_time(client, env):
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        assert json.loads(ws.receive_text())["event"] == "media"
        ws.send_text(json.dumps({"event": "stop"}))
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        assert expect_closed(ws) == 1008


def test_stream_bridges_audio_both_ways(client, env):
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(json.dumps({"event": "connected"}))
        ws.send_text(start_event(call_id, token))
        frames = [json.loads(ws.receive_text()) for _ in range(40)]
        assert all(f["event"] == "media" and "streamSid" not in f for f in frames)
        assert all(len(base64.b64decode(f["media"]["payload"])) == 160 for f in frames)   # 정확히 20ms씩
        assert wait_for(lambda: env.agents.spoken)
        agent_id, text, priority, interruptable = env.agents.spoken[0]
        assert agent_id == "agent-b-1" and priority == "INTERRUPT" and interruptable is False
        assert "해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다." in text
        for _ in range(5):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": QUIET}}))
        ws.send_text(json.dumps({"event": "media", "media": {"track": "outbound", "payload": QUIET}}))   # 무시
        ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": "A" * 600}}))  # 너무 큼
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: env.manager.closed == [1])
    assert env.manager.opened == [1]
    assert 5 * 636 <= len(env.manager.bridge.pushed) <= 5 * 640          # 5프레임만 PCM16 16k로 전달
    assert env.agents.left == ["agent-b-1"]
    log = (env.logs / "DEMO-001.jsonl").read_text()
    assert "phone_opening_spoken" in log and "agent_b_history" in log and "phone_stream_end" in log


def test_barge_in_sends_clear(client, env):
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        assert json.loads(ws.receive_text())["event"] == "media"
        assert wait_for(lambda: env.agents.spoken)
        for _ in range(11):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": LOUD}}))
        ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": QUIET}}))   # 끊기면 다시 센다
        for _ in range(12):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": LOUD}}))
        events = []
        while "clear" not in events:
            events.append(json.loads(ws.receive_text())["event"])
        ws.send_text(json.dumps({"event": "stop"}))
    assert env.manager.bridge.cleared == 1


def test_no_conversation_without_disclaimer(client, env):
    """고지문 speak가 끝내 실패하면 상대 음성을 B에 넘기지 않고 통화를 끊는다."""
    env.agents.fail_speak = True
    env.manager.agent_frames = 0
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        for _ in range(5):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": LOUD}}))
        expect_closed(ws)
    assert env.manager.bridge.pushed == bytearray() and env.manager.closed == [1]
    assert "phone_opening_failed" in (env.logs / "DEMO-001.jsonl").read_text()


def test_echo_stream(client, env):
    rec = client.post("/phone/smoke?mode=echo", headers={"X-Tool-Secret": "tool"}).json()
    form = voiceml_form(rec["call_id"])
    xml = client.post("/phone/voiceml?mode=echo", data=form, headers=signed("/phone/voiceml?mode=echo", form)).text
    token = xml.split('name="token" value="')[1].split('"')[0]
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(rec["call_id"], token))
        ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": LOUD}}))
        assert json.loads(ws.receive_text()) == {"event": "media", "media": {"payload": LOUD}}
        ws.send_text(json.dumps({"event": "stop"}))
    assert env.manager.opened == []


def test_fake_mode_never_dials_but_bridges(client, env):
    """mode=fake: 한국AI통신을 부르지 않고 B와 통화 기록만 만든다 (가짜 전화 스트림 점검용)."""
    r = client.post("/phone/smoke?mode=fake", headers={"X-Tool-Secret": "tool"}).json()
    assert r["ok"] and r["call_id"].startswith("FAKE-") and r["account_id"] == ACCOUNT
    assert env.created == [] and env.agents.started == [r["incident_id"]]
    assert state.incident.call.status == "in-progress"
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(r["call_id"], r["token"]))
        assert json.loads(ws.receive_text())["event"] == "media"
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: state.incident.call.status == "completed")
    assert env.agents.left == ["agent-b-1"] and env.created == []


def test_burst_is_paced_and_barge_in_clears_our_queue(client, env):
    """Agora는 TTS를 실시간보다 빨리 준다: 통신사에는 1초 분량만 앞서 보내고 나머지는 우리 쪽에 둔다. 끼어들면 둘 다 비운다."""
    env.manager.agent_frames = 300                       # 3초 분량이 한꺼번에 온다
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        t0 = time.monotonic()
        for _ in range(50):                              # 처음 1초 분량은 바로 온다
            assert json.loads(ws.receive_text())["event"] == "media"
        fast = time.monotonic() - t0
        for _ in range(25):                              # 그다음 0.5초 분량은 실시간 속도로
            assert json.loads(ws.receive_text())["event"] == "media"
        paced = time.monotonic() - t0 - fast
        assert fast < 0.3 and 0.35 < paced < 1.0
        assert wait_for(lambda: env.agents.spoken)
        for _ in range(12):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": LOUD}}))
        events = []
        while "clear" not in events:
            events.append(json.loads(ws.receive_text())["event"])
        time.sleep(0.6)                                  # clear 뒤에는 남은 음성이 없다 → 더 오지 않고, 다시 끊지도 않는다
        for _ in range(12):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": LOUD}}))
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: env.manager.closed == [1])
    assert env.manager.bridge.cleared == 1
    end = [json.loads(l) for l in (env.logs / "DEMO-001.jsonl").read_text().splitlines() if "phone_stream_end" in l][-1]
    assert end["frames_out"] < 110 and end["backlog_max_s"] <= 1.05 and end["held_max_s"] >= 1.5


def test_summary_for_wearer_is_factual(env):
    s = phone_call.summary_for_wearer
    assert s("completed", 54, True) == "모의 신고 전화가 끝났어요. 55초쯤 통화했어요. 위치와 본인이 말한 상황을 전했어요."
    assert s("completed", 3, False) == "모의 신고 전화가 연결됐지만, 상황을 전하기 전에 끊겼어요."
    assert s("completed") == "모의 신고 전화가 끝났어요."
    assert s("no-answer") == "상대가 모의 신고 전화를 받지 않았어요."
    assert s("ringing") is None
    for text in (s("completed", 54, True), s("failed"), s("busy")):
        assert "출동" not in text and "접수" not in text


def test_prepared_call_plays_opening_at_once(client, env, monkeypatch):
    """벨이 울리는 동안 브리지를 열고 고지문을 말해 두면, Stream이 열리자마자 큐의 음성이 나간다 (speak는 한 번)."""
    monkeypatch.setattr(phone_call, "PREPARE", True)
    monkeypatch.setattr(phone_call, "PREPARE_DELAY_S", 0.0)
    r = client.post("/phone/smoke?mode=fake", headers={"X-Tool-Secret": "tool"}).json()
    assert wait_for(lambda: env.agents.spoken) and env.manager.opened == [1]
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(r["call_id"], r["token"]))
        assert json.loads(ws.receive_text())["event"] == "media"
        ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": QUIET}}))
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: env.manager.closed == [1])
    assert len(env.agents.spoken) == 1 and env.manager.opened == [1]        # 다시 열지도, 다시 말하지도 않음
    assert len(env.manager.bridge.pushed) >= 636                             # 고지가 끝났으니 상대 음성이 B에 전달됨


def test_prepare_failure_falls_back_to_in_stream_opening(client, env, monkeypatch):
    monkeypatch.setattr(phone_call, "PREPARE", True)
    monkeypatch.setattr(phone_call, "PREPARE_DELAY_S", 0.0)
    env.agents.fail_speak = True
    r = client.post("/phone/smoke?mode=fake", headers={"X-Tool-Secret": "tool"}).json()
    assert wait_for(lambda: phone_call.record(r["call_id"]).prepare_task.done())
    env.agents.fail_speak = False
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(r["call_id"], r["token"]))
        assert json.loads(ws.receive_text())["event"] == "media"
        assert wait_for(lambda: len(env.agents.spoken) == 1)                 # Stream 안에서 고지문 speak
        ws.send_text(json.dumps({"event": "stop"}))


def test_unanswered_prepared_call_closes_bridge(client, env, monkeypatch):
    monkeypatch.setattr(phone_call, "PREPARE", True)
    monkeypatch.setattr(phone_call, "PREPARE_DELAY_S", 0.0)
    r = client.post("/phone/smoke?mode=fake", headers={"X-Tool-Secret": "tool"}).json()
    assert wait_for(lambda: env.agents.spoken)
    assert client.post("/phone/status", json={"CallId": r["call_id"], "CallStatus": "no-answer"}).status_code == 200
    assert env.manager.closed == [1] and env.agents.left == ["agent-b-1"]


async def test_idempotency_key_differs_after_server_restart(env):
    """서버 재시작 뒤 같은 번호(DEMO-001)의 새 인시던트는 다른 키로 건다 — 예전 통화가 되돌아오면 실패로 알린다."""
    first = await new_incident()
    await phone_call.place_call(first)
    state.incident, state.seq = None, 0                   # 재시작 흉내: 번호가 다시 001부터
    phone_call.reset()
    await asyncio.sleep(0.002)
    second = await new_incident()
    assert second.incident_id == first.incident_id
    await phone_call.place_call(second)
    assert env.created[0][1] != env.created[1][1]


async def test_stale_call_from_provider_is_failure(env, monkeypatch):
    async def replay(body, key):
        return {"callId": "CA-old", "status": "completed"}
    monkeypatch.setattr(kat, "create_call", replay)
    result = await phone_call.place_call(await new_incident())
    assert result.status == "failed" and result.hangup_cause == "http_409:stale_call_returned"
    assert env.agents.left == ["agent-b-1"]


async def test_sim_mode_never_dials_and_starts_auto_callee(env, monkeypatch):
    """PHONE_MODE=sim: 한국AI통신을 부르지 않고 자동 모의 수신자가 받는다. 인시던트당 1통·allowlist 규칙은 그대로."""
    ran = []

    async def fake_callee(rec):
        ran.append(rec.call_id)

    monkeypatch.setattr(settings, "PHONE_MODE", "sim")
    monkeypatch.setattr(phone_call, "_sim_callee", fake_callee)
    inc = await new_incident()
    first, second = await asyncio.gather(phone_call.place_call(inc), phone_call.place_call(inc))
    await asyncio.sleep(0)
    assert first.call_id == second.call_id and first.call_id.startswith("SIM-")
    assert (first.mode, first.status, first.agent_b_id) == ("agora_bridge", "ringing", "agent-b-1")
    assert env.created == [] and ran == [first.call_id]            # 실제 발신 없음, 모의 수신자 1번
    rec = phone_call.record(first.call_id)
    assert rec.sim and rec.fake and rec.kind == "bridge"
    assert phone_call.SIM_LINES["ko"][-1] == "알겠습니다. 경찰 출동할게요."


async def test_sim_mode_keeps_allowlist_rule(env, monkeypatch):
    monkeypatch.setattr(settings, "PHONE_MODE", "sim")
    monkeypatch.setattr(settings, "CALL_ALLOWLIST", "")
    result = await phone_call.place_call(await new_incident())
    assert result.status == "failed" and result.hangup_cause == "allowlist_empty" and env.agents.started == []


def test_sim_stream_ends_as_completed_normal_clearing(client, env, monkeypatch):
    """모의 수신자가 끊으면 실통화처럼 completed(normal_clearing)가 flow로 간다."""
    async def idle_callee(rec):
        return None

    monkeypatch.setattr(settings, "PHONE_MODE", "sim")
    monkeypatch.setattr(phone_call, "_sim_callee", idle_callee)
    r = client.post("/phone/smoke?mode=bridge", headers={"X-Tool-Secret": "tool"}).json()
    assert r["ok"] and r["call_id"].startswith("SIM-") and env.created == []
    rec = phone_call.record(r["call_id"])
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(r["call_id"], phone_call.issue_token(rec)))
        assert json.loads(ws.receive_text())["event"] == "media"
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: state.incident.call.status == "completed")
    assert state.incident.call.hangup_cause == "normal_clearing"


def test_recording_is_off_by_default(client, env, monkeypatch, tmp_path):
    monkeypatch.delenv("PHONE_RECORD_WAV", raising=False)
    monkeypatch.setattr(phone_call, "record_enabled", lambda: False)
    monkeypatch.setattr(phone_call, "RECORD_DIR", tmp_path / "calls")
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        ws.receive_text()
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: env.manager.closed == [1])
    assert not (tmp_path / "calls").exists()
    assert "phone_recording_saved" not in (env.logs / "DEMO-001.jsonl").read_text()


def test_record_flag_reads_env(env, monkeypatch):
    monkeypatch.setenv("PHONE_RECORD_WAV", "1")
    assert phone_call.record_enabled() is True
    monkeypatch.setenv("PHONE_RECORD_WAV", "0")
    assert phone_call.record_enabled() is False


def test_recording_saves_stereo_wav_and_logs_path(client, env, monkeypatch, tmp_path):
    import wave
    monkeypatch.setenv("PHONE_RECORD_WAV", "1")
    monkeypatch.setattr(phone_call, "RECORD_DIR", tmp_path / "calls")
    call_id, token = placed(client)
    with client.websocket_connect("/ws/phone") as ws:
        ws.send_text(start_event(call_id, token))
        for _ in range(20):
            ws.receive_text()                                   # B → 전화 (오른쪽)
        assert wait_for(lambda: env.agents.spoken)
        for _ in range(10):
            ws.send_text(json.dumps({"event": "media", "media": {"track": "inbound", "payload": QUIET}}))
        ws.send_text(json.dumps({"event": "stop"}))
        assert wait_for(lambda: env.manager.closed == [1])
    path = tmp_path / "calls" / f"{call_id}.wav"
    assert wait_for(path.exists)
    with wave.open(str(path), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 2, 8000)
        assert w.getnframes() >= 20 * 160                       # 두 채널 길이가 같게 무음으로 맞춰짐
    assert wait_for(lambda: "phone_recording_saved" in (env.logs / "DEMO-001.jsonl").read_text())
    assert str(path) in (env.logs / "DEMO-001.jsonl").read_text()


def test_recorder_pads_silence_to_keep_time_axis():
    r = phone_call.CallRecorder("CA1")
    r.write(1, 0.0, b"\xff" * 160)
    r.write(0, 1.0, b"\xff" * 160)             # 수신자는 1초 뒤에 말함 → 왼쪽 앞 1초는 무음
    assert len(r.ch[0]) == 16000 + 320 and len(r.ch[1]) == 320
    r.write(1, 0.5, b"\xff" * 160)
    r.cut(1, 0.5)                              # 말 끊기: 0.5초 뒤 B 음성은 버려짐
    assert len(r.ch[1]) == 8000
