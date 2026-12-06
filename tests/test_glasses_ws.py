"""WS2 /ws/glasses: 토큰, 제어 메시지 → flow, hub 전송, bridge 모드 오디오·반이중. 외부 접속 없음 (브리지는 가짜)."""
import asyncio
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.bridge import manager
from server.bridge.agora_bridge import AgoraAudioBridge
from server.config import settings
from server.core import hub
from server.core.state import state
from server.routers import glasses_ws

TOKEN = "test-glasses-token"


class FakeBridge:
    """AgoraAudioBridge와 같은 모양 (계약 §7)."""

    def __init__(self):
        self.pushed = bytearray()
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.cleared = 0

    def push_pcm16(self, pcm: bytes) -> None:
        self.pushed.extend(pcm)

    async def recv_pcm16(self) -> bytes:
        return await self.queue.get()

    def clear_inbound(self) -> None:
        self.cleared += 1
        while not self.queue.empty():
            self.queue.get_nowait()


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "GLASSES_AUDIO", "whip")
    monkeypatch.setattr(settings, "DEBUG_TONE", False)
    monkeypatch.setattr(settings, "GPS_MODE", "live")
    bridge = FakeBridge()
    calls = {"ensure": 0}

    async def fake_ensure():
        calls["ensure"] += 1
        return bridge

    monkeypatch.setattr(manager, "ensure_glasses_bridge", fake_ensure)
    app = FastAPI()
    app.include_router(glasses_ws.router)
    with TestClient(app) as client:
        yield client, bridge, calls
    hub.unregister_glasses()
    glasses_ws._current = None


def connect(client, token=TOKEN):
    return client.websocket_connect(f"/ws/glasses?token={token}")


def hello(ws):
    ws.send_json({"type": "hello", "device": "rokid", "app_version": "0.1.0"})
    assert ws.receive_json() == {"type": "hello_ack", "incident_id": None}
    assert ws.receive_json()["type"] == "hud"


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_rejects_bad_or_missing_token(rig):
    client, _, _ = rig
    for url in ("/ws/glasses?token=wrong", "/ws/glasses"):
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect(url):
                pass
        assert e.value.code == 1008


def test_hello_gps_sos_reach_flow(rig):
    client, _, calls = rig
    with connect(client) as ws:
        hello(ws)
        assert state.glasses_connected
        ws.send_json({"type": "gps", "lat": 37.5068, "lng": 127.0598, "accuracy_m": 12.0, "ts": 1765000000000})
        ws.send_json({"type": "sos", "source": "key"})
        msgs = [ws.receive_json(), ws.receive_json()]
        capture = next(m for m in msgs if m["type"] == "capture")
        assert capture["purpose"] == "initial" and capture["request_id"]
        assert any(m["type"] == "hud" for m in msgs)
        assert state.last_gps and state.last_gps.lat == 37.5068
        assert state.incident and state.incident.trigger == "key"
        assert state.incident.card.location.source == "live_gps"
    assert calls["ensure"] == 0          # whip 모드: 브리지를 만들지 않는다
    assert wait_for(lambda: not state.glasses_connected)


def test_bad_frames_do_not_kill_socket(rig):
    client, bridge, _ = rig
    with connect(client) as ws:
        ws.send_text("not json")
        ws.send_text("[1,2]")
        ws.send_text('{"type":"gps","lat":"x"}')
        ws.send_bytes(b"\x00" * 3200)    # whip 모드의 바이너리는 버린다
        ws.send_json({"type": "log", "msg": "x" * 10})
        hello(ws)                        # 여전히 살아 있다
    assert not bridge.pushed


def test_hub_sends_serialized_to_socket(rig):
    client, _, _ = rig
    with connect(client) as ws:
        hello(ws)

        async def burst():
            await asyncio.gather(*(hub.hud([f"줄 {i}"], "nav") for i in range(5)), hub.send_glasses_audio(b"\x01\x02" * 100))

        client.portal.call(burst)
        got = [ws.receive() for _ in range(6)]
        texts = [m for m in got if m.get("text")]
        assert len(texts) == 5 and sum(1 for m in got if m.get("bytes")) == 1
    assert wait_for(lambda: hub._send_json is None)


def test_bridge_mode_audio_both_ways(rig, monkeypatch):
    client, bridge, calls = rig
    monkeypatch.setattr(settings, "GLASSES_AUDIO", "bridge")
    bridge.queue.put_nowait(b"\x09" * 320)          # 연결 전에 쌓인 옛 음성
    with connect(client) as ws:
        hello(ws)
        assert wait_for(lambda: calls["ensure"] == 1 and bridge.cleared == 1)
        assert wait_for(lambda: glasses_ws._current and glasses_ws._current.bridge is bridge)
        # 마이크 → 브리지
        ws.send_bytes(b"\x01\x00" * 1600)
        assert wait_for(lambda: len(bridge.pushed) == 3200)
        # 에이전트 → 안경: 10ms 프레임 25개(250ms) → 100ms 둘 + 자투리 50ms
        for _ in range(25):
            client.portal.call(bridge.queue.put, b"\x02\x00" * 160)
        sizes = [len(ws.receive_bytes()) for _ in range(3)]
        assert sizes == [3200, 3200, 1600]
        # 반이중: 에이전트 음성 직후의 마이크는 버린다
        ws.send_bytes(b"\x03\x00" * 1600)
        ws.send_json({"type": "log", "msg": "sync"})
        time.sleep(0.05)
        assert len(bridge.pushed) == 3200
        # 꼬리(250ms 재생 + 300ms)가 지나면 다시 통과
        time.sleep(0.7)
        ws.send_bytes(b"\x04\x00" * 1600)
        assert wait_for(lambda: len(bridge.pushed) == 6400)
        ws.send_json({"type": "hello"})             # hello를 다시 보내도 브리지·펌프는 하나
        ws.receive_json(); ws.receive_json()
    assert calls["ensure"] == 1


def test_debug_tone_after_hello(rig, monkeypatch):
    client, _, _ = rig
    monkeypatch.setattr(settings, "DEBUG_TONE", True)
    with connect(client) as ws:
        hello(ws)
        total = sum(len(ws.receive_bytes()) for _ in range(10))
        assert total == 32000                        # 1초 440Hz


def test_same_client_reconnect_replaces_old(rig):
    client, _, _ = rig
    with connect(client) as old:
        hello(old)
        with connect(client) as new:
            hello(new)
            with pytest.raises(WebSocketDisconnect):
                old.receive_json()
            client.portal.call(hub.hud, ["새 연결"], "info")
            assert new.receive_json()["lines"][0] == "새 연결"
            assert state.glasses_connected           # 옛 소켓 정리가 새 등록을 지우지 않는다


def connect_as(client, ua):
    return client.websocket_connect(f"/ws/glasses?token={TOKEN}", headers={"user-agent": ua})


def refused(ws, device):
    ws.send_json({"type": "hello", "device": device, "app_version": "0.1.0"})
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_json()
    return e.value.code


def test_simulator_cannot_displace_real_device(rig):
    client, _, _ = rig
    with connect_as(client, "rokid-webview") as dev:
        hello(dev)
        before = state.last_gps
        with connect_as(client, "python-sim") as sim:
            sim.send_json({"type": "gps", "lat": 1.5, "lng": 2.5, "accuracy_m": 5.0, "ts": 1765000000000})   # 대기 중 메시지는 flow로 가지 않는다
            assert refused(sim, "fake_glasses") == glasses_ws.CLOSE_BUSY
        assert state.last_gps is before
        client.portal.call(hub.hud, ["아직 기기"], "info")
        assert dev.receive_json()["lines"][0] == "아직 기기"
        assert state.glasses_connected


def test_other_client_takes_over_once_then_displaced_one_is_refused(rig):
    """같은 device 이름의 두 클라이언트(실기기 + 시뮬레이터): 나중 것이 한 번 이기고, 밀려난 쪽 재접속은 거절 → 루프 없음."""
    client, _, _ = rig
    with connect_as(client, "sim-chrome") as a:
        hello(a)
        with connect_as(client, "rokid-webview") as b:
            hello(b)
            with pytest.raises(WebSocketDisconnect):
                a.receive_json()
            for _ in range(2):                                   # 밀려난 a의 자동 재접속
                with connect_as(client, "sim-chrome") as a2:
                    assert refused(a2, "rokid") == glasses_ws.CLOSE_BUSY
            client.portal.call(hub.hud, ["b 유지"], "info")
            assert b.receive_json()["lines"][0] == "b 유지"
        assert wait_for(lambda: glasses_ws._current is None)
    with connect_as(client, "sim-chrome") as a3:                 # b가 끝나면 다시 들어올 수 있다
        hello(a3)


def test_real_device_displaces_simulator_and_client_id_marks_same_client(rig):
    client, _, _ = rig
    with connect_as(client, "python-sim") as sim:
        hello(sim)
        with connect_as(client, "rokid-webview") as dev:
            hello(dev)
            with pytest.raises(WebSocketDisconnect):
                sim.receive_json()
    assert wait_for(lambda: glasses_ws._current is None)
    with connect_as(client, "ua-1") as one:
        one.send_json({"type": "hello", "device": "rokid", "client_id": "glass-7"})
        assert one.receive_json()["type"] == "hello_ack"
        with connect_as(client, "ua-2") as two:                  # IP·UA가 바뀌어도 같은 client_id면 재접속
            two.send_json({"type": "hello", "device": "rokid", "client_id": "glass-7"})
            assert two.receive_json()["type"] == "hello_ack"
            assert glasses_ws._current.banned == set()


def test_waiting_connection_without_hello_is_closed(rig, monkeypatch):
    client, _, _ = rig
    monkeypatch.setattr(glasses_ws, "HELLO_WAIT_S", 0.05)
    with connect(client) as cur:
        hello(cur)
        with connect(client) as idle:
            with pytest.raises(WebSocketDisconnect) as e:
                idle.receive_json()
            assert e.value.code == glasses_ws.CLOSE_NO_HELLO
        assert state.glasses_connected


# ── 브리지 단위 (SDK 없이) ──
class FakeConn:
    def __init__(self):
        self.pushed = []

    def push_audio_pcm_data(self, data, rate, channels):
        assert isinstance(data, bytearray) and rate == 16000 and channels == 1
        self.pushed.append(len(data))
        return 0


async def test_bridge_push_only_640_byte_bytearrays():
    b = AgoraAudioBridge("c", "9001", "", listen_uid="2000")
    b.push_pcm16(b"\x00" * 100)                      # 접속 전: 조용히 버린다
    b._conn = FakeConn()
    for n in (638, 640, 2, 1000, 1):
        b.push_pcm16(b"\x00" * n)
    assert b._conn.pushed == [640, 640, 640] and len(b._up) == 2281 - 1920
    assert b.stats()["frames_out"] == 3


async def test_bridge_queue_drops_oldest_and_clears():
    from server.bridge import agora_bridge
    b = AgoraAudioBridge("c", "9001", "", listen_uid="2000")
    for i in range(agora_bridge.MAX_QUEUE_FRAMES + 3):
        b._enqueue(i.to_bytes(2, "little") * 160)
    assert b.dropped_in == 3
    assert await b.recv_pcm16() == (3).to_bytes(2, "little") * 160   # 가장 오래된 3개가 빠졌다
    b.clear_inbound()
    assert b.stats()["queued"] == 0


def test_phone_channel_name():
    assert manager.phone_channel(1) == "sos-phone-001"
    assert manager.phone_channel(12) == "sos-phone-012"


def test_service_is_not_started_under_pytest_and_release_closes_connections(monkeypatch):
    """테스트에서는 네이티브 SDK를 띄우지 않는다. release_service는 연결 → 서비스 순서로 닫는다 (가짜로 확인)."""
    from server.bridge import agora_bridge
    assert agora_bridge._service is None
    with pytest.raises(RuntimeError):
        agora_bridge.get_service()
    order = []

    class Conn:
        def disconnect(self): order.append("disconnect")
        def release(self): order.append("conn.release")

    class Svc:
        def release(self): order.append("svc.release")

    conn = Conn()
    monkeypatch.setattr(agora_bridge, "_service", Svc())
    agora_bridge._open_conns.add(conn)
    b = AgoraAudioBridge("c", "9001", "")
    b._conn = conn
    agora_bridge.release_service()
    assert order == ["disconnect", "conn.release", "svc.release"]
    assert agora_bridge._service is None and not agora_bridge._open_conns
    b._release()                       # 이미 닫힌 연결을 다시 닫지 않는다
    agora_bridge.release_service()     # 여러 번 불러도 된다
    assert order == ["disconnect", "conn.release", "svc.release"]


def test_bridge_stats_and_loadtest_need_token(rig, monkeypatch):
    client, _, _ = rig
    assert client.get("/api/bridge/stats").status_code == 401
    assert client.post("/api/bridge/loadtest").status_code == 401
    body = client.get("/api/bridge/stats", headers={"X-Glasses-Token": TOKEN}).json()
    assert body["glasses"] is None and body["phones"] == {} and body["glasses_session"] is None
    from server.bridge import loadtest

    async def fake_start(seconds):
        return {"ok": True, "seconds": seconds}

    monkeypatch.setattr(loadtest, "start", fake_start)
    assert client.post("/api/bridge/loadtest?seconds=3", headers={"X-Glasses-Token": TOKEN}).json() == {"ok": True, "seconds": 3.0}


async def test_loadtest_echoes_both_paths_without_sdk(monkeypatch):
    """서버 안 부하 시험: 안경 경로는 그대로, 전화 경로는 μ-law 왕복 뒤 되돌린다 (SDK 대신 가짜 브리지)."""
    from server.bridge import loadtest
    made = []

    class Fake(FakeBridge):
        def __init__(self, channel, uid, token, listen_uid=None):
            super().__init__()
            self.channel, self.uid, self.listen_uid = channel, uid, listen_uid
            made.append(self)

        async def start(self): pass
        async def close(self): pass
        def stats(self): return {"channel": self.channel, "pushed": len(self.pushed)}

    monkeypatch.setattr(loadtest, "AgoraAudioBridge", Fake)
    monkeypatch.setattr(manager, "bridge_token", lambda channel, uid: "")
    info = await loadtest.start(1.0)
    assert info["ok"] and info["channels"]["phone"]["agent_uid"] == "2000" and info["channels"]["glasses"]["bridge_uid"] == "8001"
    assert (await loadtest.start(1.0))["error"] == "already_running"
    g, p = made
    assert (g.uid, g.listen_uid, p.uid, p.listen_uid) == ("8001", "1000", "9001", "2000")
    for _ in range(10):                      # 100ms
        g.queue.put_nowait(b"\x05\x00" * 160)
        p.queue.put_nowait(b"\x05\x00" * 160)
    await asyncio.sleep(0.1)
    assert len(g.pushed) == 3200
    assert 3190 <= len(p.pushed) <= 3200     # 리샘플러 첫 프레임만 1샘플 짧다
    await loadtest._task
    assert loadtest.last["status"] == "done" and loadtest.last["phone"]["channel"].endswith("-p")
