"""WS /ws/glasses?token=<GLASSES_TOKEN> — 안경 제어 채널 (+ 예비 오디오). docs/03_CONTRACTS.md §5.

- 텍스트(JSON) → core.flow.on_glasses_message. 서버 → 안경 메시지는 core.hub가 이 소켓으로 보낸다.
- 바이너리(PCM16LE mono 16kHz)는 GLASSES_AUDIO=bridge일 때만 Agora 채널 sos-glasses로 중계한다.
  기본(whip)에서는 안경이 Agora에 직접 붙으므로 여기로는 제어 메시지만 오간다.
- 반이중: 에이전트 음성을 내보내는 동안과 그 뒤 300ms는 마이크 프레임을 버린다 (안경 스피커 → 마이크 되먹임 방지).
- 연결이 끊겨도 브리지는 닫지 않고 다음 연결에서 재사용한다.
- 안경은 1대. 이미 연결이 있을 때 온 새 연결은 `hello`를 볼 때까지 대기시키고 `_decide`로 가른다:
  같은 클라이언트의 재접속이면 교체, 다른 클라이언트면 한 번만 교체하고 밀려난 쪽의 재접속은 거절(4409)한다.
  실기기(`device=rokid`)는 시뮬레이터·테스트(`fake_glasses` 등)에게 밀려나지 않는다. → 서로 끊는 재접속 루프가 없다.
"""
import asyncio
import hmac
import json
import logging
import math
import struct
import time

from fastapi import APIRouter, Header, HTTPException, WebSocket, WebSocketDisconnect

from server.bridge import loadtest, manager
from server.config import settings
from server.core import flow, hub
from server.core.state import state

router = APIRouter()
log = logging.getLogger("sightsos.glasses_ws")

CHUNK_BYTES = 3200        # 안경으로 보내는 단위: 약 100ms
FLUSH_AFTER_S = 0.06      # 발화 끝의 자투리를 이만큼 기다렸다가 내보낸다
HALF_DUPLEX_TAIL_S = 0.3
PING_EVERY_S = 15.0
MAX_TEXT = 4096
MAX_MIC_FRAME = 32000     # 1초. 계약은 100–250ms 단위
HELLO_WAIT_S = 5.0        # 대기 중인 연결이 이 안에 hello를 안 보내면 닫는다
CLOSE_BUSY = 4409         # 다른 클라이언트가 이미 안경 자리를 쓰고 있다
CLOSE_NO_HELLO = 4408
REAL_DEVICE = "rokid"

_current: "GlassesSession | None" = None
_rejected = 0             # 자리가 차서 거절한 연결 수 (/api/bridge/stats)


def _tone(seconds: float = 1.0, hz: float = 440.0, amp: int = 6000) -> bytes:
    n = int(16000 * seconds)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * hz * i / 16000)) for i in range(n)))


class GlassesSession:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        h = ws.headers
        ip = (h.get("x-forwarded-for") or "").split(",")[0].strip() or (ws.client.host if ws.client else "")
        self.key: tuple = ("ua", h.get("user-agent", ""), ip)   # hello에 client_id가 있으면 그걸로 바뀐다
        self.device: str | None = None
        self.banned: set[tuple] = set()   # 이 연결이 살아 있는 동안 재접속을 거절할 (밀려난) 클라이언트
        self.send_lock = asyncio.Lock()
        self.bridge = None
        self.tasks: list[asyncio.Task] = []
        self.mute_until = 0.0          # 이 시각 전의 마이크 프레임은 버린다 (반이중)
        self.mic_frames = self.mic_dropped = self.agent_chunks = 0

    # 전송은 락으로 직렬화 (hub·펌프·핑이 같은 소켓에 쓴다)
    async def send_json(self, msg: dict) -> None:
        async with self.send_lock:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False))

    async def send_bytes(self, data: bytes) -> None:
        async with self.send_lock:
            await self.ws.send_bytes(data)

    def spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self.tasks.append(task)
        task.add_done_callback(_log_task_error)

    async def send_agent_audio(self, pcm: bytes) -> None:
        now = time.monotonic()
        self.mute_until = max(self.mute_until - HALF_DUPLEX_TAIL_S, now) + len(pcm) / 32000 + HALF_DUPLEX_TAIL_S
        if await hub.send_glasses_audio(pcm):
            self.agent_chunks += 1

    # ── hello 뒤 ──
    async def after_hello(self) -> None:
        if settings.DEBUG_TONE:
            pcm = _tone()
            for i in range(0, len(pcm), CHUNK_BYTES):
                await self.send_agent_audio(pcm[i:i + CHUNK_BYTES])
        if settings.GLASSES_AUDIO != "bridge" or self.bridge is not None:
            return
        try:
            bridge = await manager.ensure_glasses_bridge()
        except Exception as e:
            log.error("glasses bridge unavailable: %s", e)
            await hub.hud(["음성 연결 실패", "버튼으로 SOS", ""], "warn")
            return
        bridge.clear_inbound()  # 연결이 없던 동안 쌓인 옛 음성은 버린다
        self.bridge = bridge
        self.spawn(self.pump())
        log.info("glasses audio bridge attached")

    async def pump(self) -> None:
        """에이전트 A 음성(10ms 프레임) → 약 100ms씩 모아 안경으로."""
        buf = bytearray()
        while True:
            try:
                frame = await asyncio.wait_for(self.bridge.recv_pcm16(), FLUSH_AFTER_S if buf else None)
            except asyncio.TimeoutError:
                await self.send_agent_audio(bytes(buf))
                buf.clear()
                continue
            buf.extend(frame)
            while len(buf) >= CHUNK_BYTES:
                await self.send_agent_audio(bytes(buf[:CHUNK_BYTES]))
                del buf[:CHUNK_BYTES]

    def on_mic(self, pcm: bytes) -> None:
        if self.bridge is None or len(pcm) > MAX_MIC_FRAME:
            return
        if time.monotonic() < self.mute_until:
            self.mic_dropped += 1
            return
        self.mic_frames += 1
        self.bridge.push_pcm16(pcm[:len(pcm) & ~1])

    async def ping_loop(self) -> None:
        while True:
            await asyncio.sleep(PING_EVERY_S)
            await self.send_json({"type": "ping"})

    async def close(self) -> None:
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


def _log_task_error(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() and not isinstance(task.exception(), (WebSocketDisconnect, RuntimeError)):
        log.error("glasses task failed: %r", task.exception())


def _decide(cur: "GlassesSession | None", new: GlassesSession) -> str:
    """이미 연결(cur)이 있을 때 hello를 보낸 새 연결(new)을 어떻게 할지: "replace" | "reject"."""
    if cur is None or cur is new or new.key == cur.key:
        return "replace"                      # 빈자리이거나 같은 클라이언트의 재접속
    if new.key in cur.banned:
        return "reject"                       # 방금 밀려난 쪽이 되돌아와 다시 밀어내는 루프를 끊는다
    if cur.device == REAL_DEVICE and new.device != REAL_DEVICE:
        return "reject"                       # 시뮬레이터·테스트는 실기기를 밀어내지 못한다
    return "replace"


async def _activate(sess: GlassesSession) -> None:
    """sess를 유일한 안경 연결로 만든다. 다른 클라이언트를 밀어냈으면 그쪽 재접속은 sess가 끝날 때까지 거절."""
    global _current
    prev, _current = _current, sess
    if prev is not None and prev is not sess:
        if prev.key != sess.key:
            sess.banned = (prev.banned | {prev.key}) - {sess.key}
        log.info("glasses %s; closing previous socket (device %s -> %s)",
                 "reconnected" if prev.key == sess.key else "taken over by another client", prev.device, sess.device)
        try:
            await prev.ws.close(code=1000)
        except Exception:
            pass
    hub.register_glasses(sess.send_json, sess.send_bytes)
    sess.spawn(sess.ping_loop())


def _token_ok(token: str | None) -> bool:
    if not settings.GLASSES_TOKEN:
        return True  # 다른 창구(diag·agent-a/register)와 같은 규칙: 토큰을 안 정한 개발 환경은 통과
    return bool(token) and hmac.compare_digest(token.encode(), settings.GLASSES_TOKEN.encode())


@router.get("/api/bridge/stats")
async def bridge_stats(x_glasses_token: str | None = Header(default=None)) -> dict:
    """브리지 지표 (프레임 수·최대 간격·머문 시간)와 마지막 부하 시험 결과. 비밀값 없음."""
    if not _token_ok(x_glasses_token):
        raise HTTPException(status_code=401, detail="bad token")
    sess = _current
    return {**manager.stats(), "loadtest": loadtest.last,
            "glasses_rejected": _rejected,
            "glasses_session": None if sess is None else {
                "device": sess.device, "audio_bridge": sess.bridge is not None, "mic_frames": sess.mic_frames,
                "mic_dropped": sess.mic_dropped, "agent_chunks": sess.agent_chunks}}


@router.post("/api/bridge/loadtest")
async def bridge_loadtest(seconds: float = 10.0, x_glasses_token: str | None = Header(default=None)) -> dict:
    """B6: 이 서버 프로세스 안에서 시험 채널 브리지 2개(전화·안경 경로)를 seconds초 돌린다. 발신·에이전트 없음.
    상대역은 `scripts/bridge_selftest.py --server <이 서버>`."""
    if not _token_ok(x_glasses_token):
        raise HTTPException(status_code=401, detail="bad token")
    return await loadtest.start(seconds)


@router.websocket("/ws/glasses")
async def glasses_ws(ws: WebSocket, token: str | None = None) -> None:
    global _current, _rejected
    if not _token_ok(token):
        await ws.close(code=1008)
        return
    await ws.accept()
    sess = GlassesSession(ws)
    active = _current is None
    if active:
        await _activate(sess)   # 빈자리면 바로 (hello 전 메시지도 받는다)
    try:
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive(), None if active else HELLO_WAIT_S)
            except asyncio.TimeoutError:
                await ws.close(code=CLOSE_NO_HELLO, reason="hello required")
                break
            if msg["type"] == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data is not None:
                if active:
                    sess.on_mic(data)
                continue
            text = msg.get("text")
            if not text or len(text) > MAX_TEXT:
                continue
            try:
                obj = json.loads(text)
            except ValueError:
                log.warning("glasses sent non-JSON text")
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("type") == "hello":
                if isinstance(obj.get("device"), str):
                    sess.device = obj["device"][:40]
                if isinstance(obj.get("client_id"), str) and obj["client_id"]:
                    sess.key = ("id", obj["client_id"][:80])
                if _current is not sess:
                    if _decide(_current, sess) == "reject":
                        _rejected += 1
                        log.info("glasses connection refused: seat taken (current device=%s, refused device=%s)",
                                 _current.device, sess.device)
                        await ws.close(code=CLOSE_BUSY, reason="glasses seat taken by another client")
                        break
                    await _activate(sess)
                    active = True
            elif not active:
                continue        # 대기 중에는 hello만 본다
            try:
                await flow.on_glasses_message(obj)
            except Exception:
                log.exception("on_glasses_message failed type=%s", obj.get("type"))
            if obj.get("type") == "hello":
                sess.spawn(sess.after_hello())  # 브리지 접속이 제어 메시지를 막지 않게 뒤에서
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        # 취소(서버 종료 등)로 빠져나올 때도 등록 해제가 되도록 await 없는 정리를 먼저 한다
        if _current is sess:
            _current = None
            hub.unregister_glasses()
            state.glasses_connected = False
        log.info("glasses disconnected mic_frames=%d mic_dropped=%d agent_chunks=%d",
                 sess.mic_frames, sess.mic_dropped, sess.agent_chunks)
        await sess.close()
