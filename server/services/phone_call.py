"""발신과 통화 기록 (docs/03_CONTRACTS.md §7 WS6, 06_AGENT_B_PHONE.md).

- 수신 번호는 `settings.allowlist[0]`뿐. 인시던트당 통화 1개 (실패로 끝났을 때만 다시 걸 수 있다).
- `call_id → CallRecord(incident, seq, agent_b_id, 1회용 token)` 을 들고 있고 `/phone/voiceml`·`/ws/phone`이 확인한다.
- 카드는 건드리지 않는다. `CallState`를 돌려주면 `core.flow`가 반영한다.
"""
import asyncio
import importlib
import logging
import os
import secrets
import time
from dataclasses import dataclass, field

from server.config import settings
from server.core.models import CallState, Incident
from server.core.state import now_ms
from server.services import koreaaitel as kat

log = logging.getLogger("sightsos.phone")

DISCLAIMER = {"ko": "해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다.",
              "en": "This is a hackathon drill call, not a real emergency."}
OPENING = {"ko": "안녕하세요. 해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. 궁금한 거 물어보시면 확인된 것만 말씀드릴게요.",
           "en": "Hello. This is a hackathon drill call, not a real emergency. Ask me anything and I'll tell you only what is confirmed."}
RETRYABLE = frozenset({"failed", "busy", "no-answer", "canceled", "rejected"})
MAX_ATTEMPTS = 3
TOKEN_TTL_S = 45  # VoiceML 응답 뒤 이 시간 안에 Stream start가 와야 한다
# 벨이 울리는 동안 브리지를 미리 열고 고지문을 미리 말하게 해 둔다 → 받자마자 고지문이 들린다.
# 실패하면 예전 방식(Stream 시작 뒤 speak)으로 자동 복귀. 끄려면 서버를 PHONE_PREPARE=0 으로 띄운다.
PREPARE = os.environ.get("PHONE_PREPARE", "1") != "0"
PREPARE_DELAY_S = 0.5

# PHONE_MODE=sim (야외 시험: 사람이 전화를 못 받는다) — 한국AI통신에 걸지 않고, 서버 안의 '자동 모의 수신자'가
# 가짜 전화처럼 /ws/phone에 붙어 대본대로 B와 통화한다. 음성은 실제로 B(Agora)와 오가므로 전사·요약·출동 감지가 그대로 돈다.
SIM_WS_URL = os.environ.get("PHONE_SIM_WS", "ws://127.0.0.1:8000/ws/phone")
SIM_LABEL = "자동 모의 수신자"
SIM_RING_S = 2.0
SIM_VOICE = "alloy"
SIM_EVIDENCE_WAIT_S = 45.0
SIM_LINES = {"ko": ["네, 무슨 일이세요?", "지금 정확히 어디예요?", "건물 번호 같은 거 보여요?", "알겠습니다. 경찰 출동할게요."],
             "en": ["Yes, what's the matter?", "Where exactly are you now?", "Can you see a building number?",
                    "Understood. Police are on the way."]}
SIM_EVIDENCE_LINE = 2   # 역질의를 부르는 줄 (0부터)


@dataclass
class CallRecord:
    call_id: str
    kind: str                         # "bridge" | "say" | "echo"
    incident_id: str | None = None
    seq: int | None = None
    agent_b_id: str | None = None
    token: str | None = None          # 1회용. start에서 쓰면 None
    token_expiry: float = 0.0
    status: str = "queued"
    created: float = field(default_factory=time.monotonic)
    stream_started: bool = False
    finished: bool = False
    fake: bool = False                # 발신 없는 점검용 (가짜 전화 스트림)
    sim: bool = False                 # PHONE_MODE=sim: 자동 모의 수신자가 받는다
    sim_task: asyncio.Task | None = None
    bridge: object | None = None      # 미리 연 브리지 (PREPARE)
    opening_spoken: bool = False      # 고지문 speak가 이미 성공했는가
    prepare_task: asyncio.Task | None = None


_calls: dict[str, CallRecord] = {}
_by_incident: dict[str, CallState] = {}
_attempts: dict[str, int] = {}
_lock = asyncio.Lock()


def lang() -> str:
    return "en" if settings.DEMO_LANG == "en" else "ko"


def reset() -> None:
    """테스트용."""
    _calls.clear()
    _by_incident.clear()
    _attempts.clear()


def record(call_id: str | None) -> CallRecord | None:
    return _calls.get(call_id or "")


def issue_token(rec: CallRecord) -> str | None:
    """VoiceML 응답에 넣을 1회용 토큰. 이미 Stream이 시작됐거나 끝난 통화면 None."""
    if rec.stream_started or rec.finished:
        return None
    rec.token = rec.token or secrets.token_urlsafe(32)
    rec.token_expiry = time.monotonic() + TOKEN_TTL_S
    return rec.token


def consume_token(rec: CallRecord, supplied: object) -> bool:
    ok = (bool(rec.token) and isinstance(supplied, str) and time.monotonic() <= rec.token_expiry
          and secrets.compare_digest(rec.token.encode(), supplied.encode()))
    if ok:
        rec.token = None
        rec.stream_started = True
    return ok


def _agents():
    return importlib.import_module("server.services.agora_agents")


def _call_body(mode_query: str = "") -> tuple[dict | None, str | None]:
    """(본문, 오류 원인). 수신은 allowlist 첫 번호만."""
    allow = settings.allowlist
    if not allow:
        return None, "allowlist_empty"
    to = kat.normalize_number(allow[0])
    if not kat.is_mobile(to):
        return None, "allowlist_not_mobile"
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    if not base.startswith("https://"):
        return None, "public_base_url_missing"
    if not (settings.KAT_API_KEY and settings.KAT_ACCOUNT_ID and settings.KAT_FROM and settings.KAT_WEBHOOK_SECRET):
        return None, "kat_config_missing"
    return {"To": to, "From": kat.normalize_number(settings.KAT_FROM), "Url": f"{base}/phone/voiceml{mode_query}",
            "Method": "POST", "StatusCallback": f"{base}/phone/status",
            "StatusCallbackEvent": "initiated ringing answered completed", "Timeout": 30,
            "Record": False}, None   # 이 통화는 녹음하지 않는다 (공식 문서 createCall, lead 결정 12/6)


def _failed(mode: str, cause: str, agent_b_id: str | None = None) -> CallState:
    log.warning("place_call failed: %s", cause)
    return CallState(mode=mode, status="failed", hangup_cause=cause, agent_b_id=agent_b_id, updated_at=now_ms())


async def place_call(incident: Incident) -> CallState:
    """PHONE_MODE 분기, allowlist, 중복 방지. 예외를 던지지 않고 실패는 status=failed + hangup_cause."""
    iid = incident.incident_id
    async with _lock:
        prev = _by_incident.get(iid)
        if prev and prev.status not in RETRYABLE:
            return prev.model_copy()                       # 인시던트당 통화 1개
        attempt = _attempts.get(iid, 0) + 1
        if attempt > MAX_ATTEMPTS:
            return _failed(prev.mode if prev else "agora_bridge", "too_many_attempts")
        _attempts[iid] = attempt
        result = await _place(incident, attempt)
        _by_incident[iid] = result
        return result.model_copy()


async def _place(incident: Incident, attempt: int) -> CallState:
    mode = "browser" if settings.PHONE_MODE == "browser" else "agora_bridge"
    body = None
    if mode == "agora_bridge":                              # 에이전트를 띄우기 전에 발신 조건부터 확인
        body, cause = _call_body()
        if body is None:
            return _failed(mode, cause or "config")
    try:
        agent_b_id = await _agents().start_agent_b(incident)
    except Exception as e:
        log.exception("start_agent_b failed")
        return _failed(mode, f"agent_b_start_failed:{type(e).__name__}")
    if mode == "browser":                                   # 발신 없음. 브라우저 클라이언트가 uid 9001로 들어온다
        return CallState(mode="browser", status="in-progress", agent_b_id=agent_b_id, updated_at=now_ms())

    # 서버를 다시 띄우면 인시던트 번호가 DEMO-001부터 다시 시작한다. 키에 인시던트 시작 시각을 넣지 않으면
    # 한국AI통신이 예전(같은 번호) 통화를 그대로 돌려주고 새로 걸지 않는다 (12/6 13:55 실제로 겪음).
    if settings.PHONE_MODE == "sim":                       # 발신 없음: 자동 모의 수신자가 받는다
        call_id = f"SIM-{secrets.token_hex(6)}"
        rec = _calls[call_id] = CallRecord(call_id=call_id, kind="bridge", incident_id=incident.incident_id,
                                           seq=incident.seq, agent_b_id=agent_b_id, status="ringing", fake=True, sim=True)
        start_prepare(rec)
        rec.sim_task = asyncio.create_task(_sim_callee(rec))
        log.info("sim call (no dialing) incident=%s call=%s", incident.incident_id, call_id)
        return CallState(mode=mode, status="ringing", call_id=call_id, agent_b_id=agent_b_id, updated_at=now_ms())

    key = f"{incident.incident_id}-{incident.started_at}" + ("" if attempt == 1 else f"-{attempt}")
    try:
        data = await kat.create_call(body, key)
        call_id = kat.call_id_of(data)
        if not call_id:
            raise kat.KatError(502, {"code": "no_call_id"})
        if call_id in _calls or data.get("status") in kat.TERMINAL:   # 새 통화가 아니라 예전 통화가 돌아왔다
            raise kat.KatError(409, {"code": "stale_call_returned"})
    except Exception as e:
        cause = e.cause if isinstance(e, kat.KatError) else f"create_call:{type(e).__name__}"
        await _leave(agent_b_id)
        return _failed(mode, cause, agent_b_id)
    status = data.get("status") if data.get("status") in ("queued", "initiated", "ringing", "in-progress") else "queued"
    _calls[call_id] = CallRecord(call_id=call_id, kind="bridge", incident_id=incident.incident_id, seq=incident.seq,
                                 agent_b_id=agent_b_id, status=status)
    start_prepare(_calls[call_id])
    log.info("call placed incident=%s call=%s to=%s recording=%s", incident.incident_id, call_id,
             kat.mask(body["To"]), data.get("recording"))
    return CallState(mode=mode, status=status, call_id=call_id, agent_b_id=agent_b_id, updated_at=now_ms())


async def place_smoke(kind: str) -> CallRecord:
    """스모크(say|echo): 인시던트 없이 allowlist 첫 번호로 1통. 실패는 KatError/ValueError."""
    if kind not in ("say", "echo"):
        raise ValueError("kind")
    body, cause = _call_body(f"?mode={kind}")
    if body is None:
        raise ValueError(cause)
    data = await kat.create_call(body, f"smoke-{kind}-{int(time.time())}")
    call_id = kat.call_id_of(data)
    if not call_id:
        raise kat.KatError(502, {"code": "no_call_id"})
    rec = _calls[call_id] = CallRecord(call_id=call_id, kind=kind, status=data.get("status") or "queued")
    return rec


async def place_fake(incident: Incident) -> CallRecord:
    """발신 없이 에이전트 B만 띄우고 가짜 통화 기록을 심는다 (가짜 전화 스트림 점검용). 한국AI통신은 부르지 않는다."""
    agent_b_id = await _agents().start_agent_b(incident)
    call_id = f"FAKE-{secrets.token_hex(6)}"
    rec = _calls[call_id] = CallRecord(call_id=call_id, kind="bridge", incident_id=incident.incident_id,
                                       seq=incident.seq, agent_b_id=agent_b_id, status="in-progress", fake=True)
    log.info("fake call registered incident=%s call=%s", incident.incident_id, call_id)
    start_prepare(rec)
    return rec


def start_prepare(rec: CallRecord) -> None:
    if PREPARE and rec.kind == "bridge" and rec.seq is not None:
        rec.prepare_task = asyncio.create_task(_prepare(rec))


async def _prepare(rec: CallRecord) -> None:
    """벨이 울리는 동안: 브리지 접속 → 고지문 speak. B의 음성은 브리지 큐에 쌓였다가 Stream이 열리면 바로 나간다."""
    try:
        manager = importlib.import_module("server.bridge.manager")
        rec.bridge = await manager.open_phone_bridge(rec.seq)
        await asyncio.sleep(PREPARE_DELAY_S)
        await _agents().speak(rec.agent_b_id, OPENING[lang()], "INTERRUPT", False)
        rec.opening_spoken = True
        log.info("call prepared (bridge open, opening queued) call=%s", rec.call_id)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # 예전 방식으로 복귀: /ws/phone이 Stream 시작 뒤 speak
        log.warning("prepare failed, falling back to in-stream opening: %s", type(e).__name__)


async def _leave(agent_b_id: str | None) -> None:
    if not agent_b_id:
        return
    try:
        await _agents().leave(agent_b_id)
    except Exception:
        log.exception("leave agent B failed")


async def finish(rec: CallRecord) -> None:
    """통화 정리 (여러 번 불러도 된다): 에이전트 B 종료."""
    if rec.finished:
        return
    rec.finished = True
    rec.token = None
    if rec.prepare_task and not rec.prepare_task.done():
        rec.prepare_task.cancel()
    if rec.sim_task and not rec.sim_task.done() and rec.sim_task is not asyncio.current_task():
        rec.sim_task.cancel()
    if rec.bridge is not None and not rec.stream_started and rec.seq is not None:
        try:   # 미리 연 브리지를 Stream 없이 끝난 통화(안 받음 등)에서 닫는다
            await importlib.import_module("server.bridge.manager").close_phone_bridge(rec.seq)
        except Exception:
            log.exception("close prepared bridge failed")
    await _leave(rec.agent_b_id)


async def note_status(rec: CallRecord, status: str) -> None:
    """StatusCallback 반영. Stream 없이 끝난 통화(안 받음 등)는 여기서 B를 내보낸다."""
    rec.status = status
    if rec.incident_id and rec.incident_id in _by_incident:
        st = _by_incident[rec.incident_id]
        if st.call_id == rec.call_id:
            st.status = status  # type: ignore[assignment]
    if status in kat.TERMINAL and not rec.stream_started:
        await finish(rec)


# ───────────── 자동 모의 수신자 (PHONE_MODE=sim) ─────────────
async def _sim_tts(text: str) -> bytes:
    """대본 한 줄 → 8k μ-law (OpenAI TTS 24k PCM을 줄임). runtime/sim_callee/ 에 캐시."""
    import audioop
    import hashlib
    from openai import AsyncOpenAI
    from server.config import ROOT
    cache = ROOT / "runtime" / "sim_callee"
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{SIM_VOICE}_{hashlib.sha1(text.encode()).hexdigest()[:10]}.ulaw"
    if f.exists():
        return f.read_bytes()
    resp = await AsyncOpenAI(api_key=settings.OPENAI_API_KEY).audio.speech.create(
        model="gpt-4o-mini-tts", voice=SIM_VOICE, input=text, response_format="pcm",
        instructions="한국어 원어민. 전화를 받은 경찰관처럼 또렷하고 차분하게.")
    pcm8, _ = audioop.ratecv(resp.content, 2, 1, 24000, 8000, None)
    ulaw = audioop.lin2ulaw(pcm8, 2)
    f.write_bytes(ulaw)
    return ulaw


class _SimPhone:
    """전화기 흉내: 20ms마다 한 프레임 보내고(말이 없으면 무음), 받은 media를 줄 세워 재생한 것처럼 시각을 잰다."""

    def __init__(self, ws):
        self.ws, self.t0 = ws, time.monotonic()
        self.tx: list[bytes] = []
        self.voices: list[float] = []      # B 유성 프레임이 '들리는' 시각
        self.play_end = 0.0
        self.done = False

    def now(self) -> float:
        return time.monotonic() - self.t0

    async def sender(self) -> None:
        import base64
        import json
        n = 0
        while not self.done:
            frame = self.tx.pop(0) if self.tx else b"\xff" * 160
            await self.ws.send(json.dumps({"event": "media", "media": {
                "track": "inbound", "chunk": n, "timestamp": n * 20, "payload": base64.b64encode(frame).decode()}}))
            n += 1
            await asyncio.sleep(max(0.0, n * 0.02 - self.now()))

    async def receiver(self) -> None:
        import audioop
        import base64
        import json
        try:
            async for raw in self.ws:
                ev = json.loads(raw)
                t = self.now()
                if ev.get("event") == "clear":
                    self.voices = [v for v in self.voices if v <= t]
                    self.play_end = t
                elif ev.get("event") == "media":
                    frame = base64.b64decode(ev["media"]["payload"])
                    start = max(t, self.play_end)
                    self.play_end = start + 0.02
                    if audioop.rms(audioop.ulaw2lin(frame, 2), 2) > 250:
                        self.voices.append(start)
        except Exception:
            pass
        self.done = True

    async def say(self, ulaw: bytes) -> float:
        """말하고, 다 보낸 시각을 돌려준다."""
        self.tx.extend(ulaw[i:i + 160].ljust(160, b"\xff") for i in range(0, len(ulaw), 160))
        while self.tx and not self.done:
            await asyncio.sleep(0.02)
        return self.now()

    async def heard_after(self, t: float, timeout: float) -> bool:
        end = self.now() + timeout
        while self.now() < end and not self.done:
            if any(v > t for v in self.voices[-50:]):
                return True
            await asyncio.sleep(0.02)
        return False

    async def quiet(self, quiet_s: float = 1.0, timeout: float = 40.0) -> None:
        """B가 말을 마치고(재생까지 끝나고) quiet_s초 조용해질 때까지."""
        end = self.now() + timeout
        while self.now() < end and not self.done:
            last = max(self.voices[-1] if self.voices else 0.0, self.play_end)
            if self.now() - last >= quiet_s:
                return
            await asyncio.sleep(0.05)


def _evidence_pending(rec: CallRecord) -> bool:
    from server.core.state import state
    inc = state.incident
    return bool(inc and inc.incident_id == rec.incident_id
                and any(e.status in ("asked_wearer", "capturing") for e in inc.evidence))


async def _sim_callee(rec: CallRecord) -> None:
    """자동 모의 수신자(경찰 역할): 벨 2초 → 받음 → 대본 4줄 → B 답 뒤 끊음."""
    import json
    flow = importlib.import_module("server.core.flow")
    lines = SIM_LINES[lang()]
    try:
        tts = asyncio.gather(*(_sim_tts(t) for t in lines))
        await asyncio.sleep(SIM_RING_S)
        audio = await tts
        token = issue_token(rec)
        import websockets
        async with websockets.connect(SIM_WS_URL, max_size=None) as ws:
            await ws.send(json.dumps({"event": "connected"}))
            await ws.send(json.dumps({"event": "start", "start": {
                "accountId": settings.KAT_ACCOUNT_ID, "callId": rec.call_id, "streamId": "SIM-STREAM", "tracks": ["inbound"],
                "customParameters": {"token": token},
                "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}}}))
            flow.incident_log("sim_callee_answered", call_id=rec.call_id, label=SIM_LABEL)
            await flow.on_call_status(rec.call_id, "in-progress", None)
            ph = _SimPhone(ws)
            tasks = [asyncio.create_task(ph.sender()), asyncio.create_task(ph.receiver())]
            try:
                if await ph.heard_after(0.0, 15):                 # 고지문
                    await ph.quiet()
                    for i, line in enumerate(lines):
                        if ph.done:
                            break
                        said = await ph.say(audio[i])
                        flow.incident_log("callee_said", call_id=rec.call_id, text=line, simulated=True, speaker=SIM_LABEL)
                        await ph.heard_after(said, 20)
                        await ph.quiet()
                        if i == SIM_EVIDENCE_LINE and _evidence_pending(rec):   # 역질의: 착용자 동의·촬영을 기다린다
                            t_wait, end = ph.now(), ph.now() + SIM_EVIDENCE_WAIT_S
                            while ph.now() < end and not ph.done and _evidence_pending(rec):
                                await asyncio.sleep(0.2)
                            await ph.heard_after(t_wait, max(1.0, min(10.0, end - ph.now())))
                            await ph.quiet()
                else:
                    flow.incident_log("sim_callee_no_opening", call_id=rec.call_id)
            finally:
                ph.done = True
                try:
                    await ws.send(json.dumps({"event": "stop"}))   # 끊음 → /ws/phone이 completed를 낸다
                except Exception:
                    pass
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        flow.incident_log("sim_callee_hung_up", call_id=rec.call_id)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        log.exception("sim callee failed")
        if not rec.stream_started:
            await finish(rec)
            await flow.on_call_status(rec.call_id, "failed", f"sim_callee:{type(e).__name__}")


def summary_for_wearer(status: str, duration_s: int | None = None, told: bool | None = None) -> str | None:
    """통화가 끝났을 때 A가 착용자에게 전할 한 문장 (상호작용 ③). 사실만 — 출동·접수를 말하지 않는다.

    told: B가 고지문 말고 실제로 상황을 전했는가 (대화 이력에 B 발화가 2개 이상). 모르면 None.
    """
    en = lang() == "en"
    secs = f"{round(duration_s / 5) * 5 or 5}" if duration_s else None
    if status == "completed":
        if told is False:
            return ("The drill call connected but ended before I could pass on your situation." if en
                    else "모의 신고 전화가 연결됐지만, 상황을 전하기 전에 끊겼어요.")
        head = (f"The drill call has ended after about {secs} seconds." if en else f"모의 신고 전화가 끝났어요. {secs}초쯤 통화했어요.") \
            if secs else ("The drill call has ended." if en else "모의 신고 전화가 끝났어요.")
        if told:
            head += " I passed on your location and what you told me." if en else " 위치와 본인이 말한 상황을 전했어요."
        return head
    if status == "no-answer":
        return "Nobody answered the drill call." if en else "상대가 모의 신고 전화를 받지 않았어요."
    if status == "busy":
        return "The line was busy." if en else "상대가 통화 중이라 연결되지 않았어요."
    if status in ("failed", "canceled", "rejected"):
        return "The drill call couldn't be connected." if en else "모의 신고 전화가 연결되지 않았어요."
    return None


# ── 통화 녹음 (시연 영상용, PHONE_RECORD_WAV=1) ─────────────────────────────────────────────────────────
# 통신사 녹음(Record)은 끈 채로 둔다. /ws/phone 을 지나는 음성만 runtime/calls/<call_id>.wav 로 남긴다.
# 스테레오 8kHz 16bit: 왼쪽 = 수신자(inbound), 오른쪽 = 에이전트 B(outbound). 빈 구간은 무음으로 채워 시간축을 맞춘다.
RECORD_DIR: "object | None" = None     # 테스트에서 바꾼다. None이면 runtime/calls
RECORD_GAP_S = 0.1                     # 이보다 벌어지면 무음을 채운다 (작은 지터는 이어 붙인다)


def record_enabled() -> bool:
    """settings → 셸 환경변수 → .env 의 PHONE_RECORD_WAV 줄. 기본 꺼짐. (config.py에 항목이 없어도 .env만으로 켜지게)"""
    v = getattr(settings, "PHONE_RECORD_WAV", None)
    if v is None:
        v = os.environ.get("PHONE_RECORD_WAV")
    if v is None:
        try:
            from server.config import ROOT
            for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
                k, sep, val = line.partition("=")
                if sep and k.strip() == "PHONE_RECORD_WAV":
                    v = val.split("#")[0].strip().strip("'\"")
        except OSError:
            v = None
    return str(v or "0").strip().lower() in ("1", "true", "yes", "on")


class CallRecorder:
    """채널별 PCM16 8k 버퍼. write(채널, 통화 시작부터의 초, μ-law)."""

    def __init__(self, call_id: str):
        self.call_id = call_id
        self.ch = [bytearray(), bytearray()]     # 0 = 수신자, 1 = B

    def write(self, channel: int, at_s: float, ulaw: bytes) -> None:
        import audioop
        buf = self.ch[channel]
        pos = int(max(0.0, at_s) * 8000) * 2
        if pos - len(buf) > RECORD_GAP_S * 16000:
            buf.extend(bytes(pos - len(buf)))
        buf.extend(audioop.ulaw2lin(ulaw, 2))

    def cut(self, channel: int, at_s: float) -> None:
        """말 끊기(clear): 통신사가 버린, 아직 재생되지 않은 부분을 지운다."""
        del self.ch[channel][int(max(0.0, at_s) * 8000) * 2:]

    def save(self) -> str | None:
        import audioop
        import wave
        from pathlib import Path
        n = max(len(self.ch[0]), len(self.ch[1]))
        if n == 0:
            return None
        if RECORD_DIR is None:
            from server.config import ROOT
            folder = ROOT / "runtime" / "calls"
        else:
            folder = Path(RECORD_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        left, right = (bytes(c) + bytes(n - len(c)) for c in self.ch)
        stereo = audioop.add(audioop.tostereo(left, 2, 1, 0), audioop.tostereo(right, 2, 0, 1), 2)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.call_id)[:80] or "call"
        path = folder / f"{safe}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(stereo)
        return str(path)
