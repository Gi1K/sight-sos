"""전화 (docs/03_CONTRACTS.md §4.4·§6, 06_AGENT_B_PHONE.md): 한국AI통신 ⇄ ws2 브리지 ⇄ Agora 에이전트 B.

  POST /phone/voiceml   서명 검증 → 즉시 <Connect><Stream> XML (?mode=say 는 고지문 <Say> + <Hangup/>)
  POST /phone/status    form·JSON, 서명 있으면 검증 → core.flow.on_call_status
  WS   /ws/phone        start 검증 → 브리지 → 고지문 speak → 양방향 음성 (160바이트 송신, 지터 버퍼, 말 끊기)
  POST /phone/smoke     스모크 발신 (X-Tool-Secret, scripts/smoke_call.py 전용)
"""
import asyncio
import base64
import binascii
import hmac
import importlib
import json
import logging
import time
from xml.sax.saxutils import quoteattr

from fastapi import APIRouter, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from server.config import settings
from server.core import flow
from server.core.state import state
from server.services import koreaaitel as kat
from server.services import phone_call

log = logging.getLogger("sightsos.phone")
router = APIRouter()

MEDIA_FORMAT = {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}
ULAW_FRAME = 160            # 20ms. media 메시지 하나 = 재생 칸 하나 → 정확히 이 크기로 보낸다
PRIME_FRAMES = 8            # 발화 시작 때 160ms 모았다가 보낸다 (지터 버퍼)
UTTERANCE_GAP_S = 0.3
START_TIMEOUT_S = 5.0
MAX_CALL_S = 120.0
MAX_STREAMS = 2
MAX_PAYLOAD_B64 = 512
BARGE_IN_FRAMES = 12        # 240ms 연속 유성
BARGE_IN_WINDOW_S = 0.45    # 우리 음성이 재생 중이거나 끝난 지 이 시간 안일 때만 끊는다
MAX_LEAD_S = 1.0            # 통신사 재생보다 이만큼만 앞서 보낸다 (나머지는 우리 쪽 대기열)
BARGE_MUTE_S = 0.6          # 말 끊은 뒤 이 시간 동안 오는 B 음성은 버린다 (B가 멈추기 전의 꼬리)
OPENING_DELAY_S = 0.5       # 브리지 접속 뒤 고지문 speak까지 (1.5 → 0.5: 가짜 전화 실측에서 잘림 없이 첫 음성 약 0.8초 빨라짐)
OPENING_RETRY_S = 1.5       # speak 실패 시 재시도 간격
OPENING_RETRIES = 3
OPENING_GUARD_S = 7.0       # 고지문이 나가는 동안은 말 끊기를 하지 않는다

_streams = 0


def _xml(body: str) -> Response:
    return Response(f'<?xml version="1.0" encoding="UTF-8"?>\n<Response>{body}</Response>',
                    media_type="application/xml", headers={"Cache-Control": "no-store"})


def _request_url(request: Request) -> str:
    """서명에 쓰인 URL = 공개 주소 + 경로 + 쿼리 (쿼리 포함 정확히)."""
    url = settings.PUBLIC_BASE_URL.rstrip("/") + request.url.path
    return url + (f"?{request.url.query}" if request.url.query else "")


# ───────────── VoiceML ─────────────
@router.post("/phone/voiceml")
async def voiceml(request: Request) -> Response:
    form = kat.parse_form(await request.body())
    if form is None or not kat.verify_signature(_request_url(request), form, request.headers.get("x-signature")):
        log.warning("voiceml rejected: bad signature or form")
        raise HTTPException(status_code=403)
    if form.get("AccountId") != settings.KAT_ACCOUNT_ID:
        raise HTTPException(status_code=403)
    rec = phone_call.record(form.get("CallId"))
    log.info("voiceml call=%s known=%s direction=%s status=%s", form.get("CallId"), bool(rec),
             form.get("Direction"), form.get("CallStatus"))  # Direction은 걸러내지 않고 기록만
    if rec is None:
        return _xml("<Hangup/>")
    lang = phone_call.lang()
    disclaimer = phone_call.DISCLAIMER[lang]
    if rec.kind == "say" or request.query_params.get("mode") == "say":
        tail = "Outbound path check complete. Hanging up." if lang == "en" else "발신 경로 확인이 끝났습니다. 전화를 끊습니다."
        return _xml(f"<Say>{disclaimer} {tail}</Say><Hangup/>")
    token = phone_call.issue_token(rec)
    if token is None:            # 이미 Stream을 쓴 통화의 재요청
        return _xml("<Hangup/>")
    say = ""
    if rec.kind == "echo":
        tail = "Speak now and you will hear yourself." if lang == "en" else "지금부터 말씀하시면 그대로 다시 들립니다."
        say = f"<Say>{disclaimer} {tail}</Say>"
    stream_url = f"wss://{settings.public_host}/ws/phone"
    return _xml(f"{say}<Connect><Stream url={quoteattr(stream_url)}>"
                f'<Parameter name="token" value={quoteattr(token)}/></Stream></Connect><Hangup/>')


# ───────────── StatusCallback ─────────────
@router.post("/phone/status")
async def status_callback(request: Request) -> dict:
    raw = await request.body()
    if "json" in request.headers.get("content-type", ""):
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        form = {str(k): v if isinstance(v, str) else json.dumps(v) for k, v in data.items()} if isinstance(data, dict) else None
    else:
        form = kat.parse_form(raw)
    if form is None:
        raise HTTPException(status_code=400)
    signature = request.headers.get("x-signature")
    if signature is not None and not kat.verify_signature(_request_url(request), form, signature):
        log.warning("status rejected: bad signature")
        raise HTTPException(status_code=403)
    call_id = form.get("CallId") or form.get("callId")
    status = (form.get("CallStatus") or form.get("status") or "").lower()
    cause = form.get("HangupCause") or form.get("hangupCause")
    rec = phone_call.record(call_id)
    if rec is None:               # 우리가 건 통화가 아니다 — 받기만 하고 아무것도 바꾸지 않는다
        log.info("status for unknown call ignored")
        return {"ok": True}
    log.info("status call=%s status=%s cause=%s signed=%s", call_id, status, cause, signature is not None)
    await phone_call.note_status(rec, status)
    if rec.incident_id and state.incident and state.incident.incident_id == rec.incident_id:
        await flow.on_call_status(rec.call_id, status, cause)
    return {"ok": True}


# ───────────── 스모크 발신 ─────────────
@router.post("/phone/smoke")
async def smoke(mode: str = "say", x_tool_secret: str | None = Header(default=None)) -> dict:
    """scripts/smoke_call.py 전용. 수신은 allowlist 첫 번호뿐. bridge는 실제 인시던트로 건다."""
    if not settings.TOOL_SECRET or not x_tool_secret or not hmac.compare_digest(x_tool_secret, settings.TOOL_SECRET):
        raise HTTPException(status_code=401)
    if mode in ("say", "echo"):
        try:
            rec = await phone_call.place_smoke(mode)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except kat.KatError as e:
            return {"ok": False, "error": e.cause}
        return {"ok": True, "mode": mode, "call_id": rec.call_id, "status": rec.status}
    if mode not in ("bridge", "fake"):
        raise HTTPException(status_code=400)
    inc = state.incident or await flow.start_sos("누가 따라오는 것 같아요", "manual")
    if mode == "fake":            # 발신 없음: B만 띄우고 가짜 통화 기록을 심는다
        try:
            rec = await phone_call.place_fake(inc)
        except Exception as e:
            log.exception("place_fake failed")
            return {"ok": False, "error": f"agent_b_start_failed:{type(e).__name__}"}
        await flow.on_call_status(rec.call_id, "in-progress", None)
        return {"ok": True, "mode": "fake", "incident_id": inc.incident_id, "call_id": rec.call_id,
                "token": phone_call.issue_token(rec), "account_id": settings.KAT_ACCOUNT_ID}
    result = await phone_call.place_call(inc)
    if result.call_id or result.status == "failed":
        await flow.on_call_status(result.call_id or "none", result.status, result.hangup_cause)
    return {"ok": result.status != "failed", "mode": result.mode, "incident_id": inc.incident_id,
            "call_id": result.call_id, "status": result.status, "error": result.hangup_cause}


# ───────────── Stream ─────────────
async def _await_start(ws: WebSocket) -> phone_call.CallRecord | None:
    """connected → start. 검증(§6)을 모두 통과한 통화 기록만 돌려준다."""
    while True:
        ev = json.loads(await ws.receive_text())
        if not isinstance(ev, dict):
            return None
        if ev.get("event") == "connected":
            continue
        if ev.get("event") != "start" or not isinstance(ev.get("start"), dict):
            return None
        st = ev["start"]
        rec = phone_call.record(st.get("callId")) if isinstance(st.get("callId"), str) else None
        params = st.get("customParameters")
        if (rec is None or rec.finished or st.get("accountId") != settings.KAT_ACCOUNT_ID
                or st.get("mediaFormat") != MEDIA_FORMAT or not isinstance(params, dict)
                or not phone_call.consume_token(rec, params.get("token"))):
            return None
        return rec


def _inbound_ulaw(ev: dict) -> bytes | None:
    m = ev.get("media")
    if not isinstance(m, dict) or m.get("track", "inbound") != "inbound":
        return None
    payload = m.get("payload")
    if not isinstance(payload, str) or not payload or len(payload) > MAX_PAYLOAD_B64:
        return None
    try:
        return base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None


async def _send_media(ws: WebSocket, ulaw: bytes) -> None:
    await ws.send_text(json.dumps({"event": "media", "media": {"payload": base64.b64encode(ulaw).decode()}}))


@router.websocket("/ws/phone")
async def ws_phone(ws: WebSocket) -> None:
    global _streams
    await ws.accept()
    if _streams >= MAX_STREAMS:
        await ws.close(code=1008)
        return
    _streams += 1
    try:
        try:
            rec = await asyncio.wait_for(_await_start(ws), START_TIMEOUT_S)
        except WebSocketDisconnect:
            return
        except Exception:        # 5초 초과, JSON 아님, 바이너리 프레임 등
            rec = None
        if rec is None:
            log.warning("stream start rejected")
            await _close(ws, 1008)
            return
        if rec.kind == "echo":
            await _run_echo(ws, rec)
        else:
            await _run_bridge(ws, rec)
    finally:
        _streams -= 1


async def _close(ws: WebSocket, code: int = 1000) -> None:
    try:
        await ws.close(code=code)
    except Exception:
        pass


async def _events(ws: WebSocket, t0: float, abort: asyncio.Event | None = None):
    """stop·끊김·120초 초과·abort까지 이벤트를 낸다."""
    stopper = asyncio.ensure_future(abort.wait()) if abort else None
    try:
        while True:
            remain = MAX_CALL_S - (time.monotonic() - t0)
            if remain <= 0:
                log.info("stream time limit")
                return
            recv = asyncio.ensure_future(ws.receive_text())
            done, _ = await asyncio.wait({recv, stopper} if stopper else {recv}, timeout=remain,
                                         return_when=asyncio.FIRST_COMPLETED)
            if recv not in done:          # 시간 초과 또는 abort
                recv.cancel()
                return
            try:
                ev = json.loads(recv.result())
            except (KeyError, ValueError):  # 바이너리 프레임, JSON 아님
                continue
            except Exception:             # 끊김
                return
            if isinstance(ev, dict):
                if ev.get("event") == "stop":
                    return
                yield ev
    finally:
        if stopper:
            stopper.cancel()


async def _run_echo(ws: WebSocket, rec: phone_call.CallRecord) -> None:
    t0, n = time.monotonic(), 0
    try:
        async for ev in _events(ws, t0):
            ulaw = _inbound_ulaw(ev) if ev.get("event") == "media" else None
            if ulaw:
                await _send_media(ws, ulaw)
                n += 1
    finally:
        log.info("echo stream end call=%s frames=%d secs=%.1f", rec.call_id, n, time.monotonic() - t0)
        await phone_call.finish(rec)
        await _close(ws)


async def _run_bridge(ws: WebSocket, rec: phone_call.CallRecord) -> None:
    codecs = importlib.import_module("server.bridge.codecs")
    manager = importlib.import_module("server.bridge.manager")
    agents = importlib.import_module("server.services.agora_agents")
    t0 = time.monotonic()
    s = {"in": 0, "out": 0, "clears": 0, "opened": False, "guard_until": float("inf"), "play_until": 0.0, "backlog_max": 0.0,
         "held_max": 0.0, "mute_until": 0.0, "last_rx": 0.0,
         "first_out_s": None}
    out = bytearray()             # 아직 보내지 않은 μ-law
    flags = {"priming": True}
    tasks: list[asyncio.Task] = []
    abort = asyncio.Event()
    wake = asyncio.Event()
    bridge = None
    recorder = phone_call.CallRecorder(rec.call_id) if phone_call.record_enabled() else None
    try:
        task = rec.prepare_task
        if task is not None and not task.done():      # 받자마자 Stream이 열렸다 — 준비가 끝나길 잠깐 기다린다
            await asyncio.wait({task}, timeout=4.0)
            if not task.done():
                task.cancel()
        bridge = rec.bridge if rec.bridge is not None and not getattr(rec.bridge, "_closed", False) else None
        if bridge is None:
            rec.opening_spoken = False
            bridge = await manager.open_phone_bridge(rec.seq)
    except Exception:
        log.exception("open_phone_bridge failed")
        await phone_call.finish(rec)
        await _close(ws, 1011)
        return

    async def pump() -> None:
        """에이전트 B 음성 → 우리 쪽 대기열(out). Agora는 TTS를 실시간보다 훨씬 빨리 준다."""
        down, last = None, 0.0
        while True:
            pcm = await bridge.recv_pcm16()
            now = time.monotonic()
            if now < s["mute_until"]:     # 말 끊은 직후: B가 아직 멈추기 전에 보내는 꼬리 음성은 버린다
                continue
            if now - last > UTTERANCE_GAP_S:
                flags["priming"] = True
            last = s["last_rx"] = now
            ulaw, down = codecs.pcm16k_to_ulaw8k(pcm, down)
            out.extend(ulaw)
            s["held_max"] = max(s["held_max"], len(out) / 8000)
            wake.set()

    async def sender() -> None:
        """대기열 → 전화. 정확히 160바이트씩, 발화 시작 때 160ms 모으고, 통신사 재생보다 MAX_LEAD_S 이상 앞서지 않는다.

        통신사는 받은 media를 줄 세워 20ms씩 재생한다. 한꺼번에 다 보내면 10초 분량이 통신사에 쌓여 말 끊기가 늦고
        `clear`에만 기대게 된다 → 남은 음성은 우리 쪽에 두고 재생 시계(play_until)보다 조금만 앞서 보낸다.
        """
        while True:
            now = time.monotonic()
            if len(out) < ULAW_FRAME:
                wake.clear()
                try:
                    await asyncio.wait_for(wake.wait(), 0.05)
                except asyncio.TimeoutError:
                    pass
                continue
            if flags["priming"]:
                if len(out) < ULAW_FRAME * PRIME_FRAMES and now - s["last_rx"] < 0.1:
                    await asyncio.sleep(0.01)
                    continue
                flags["priming"] = False
            lead = s["play_until"] - now
            if lead >= MAX_LEAD_S:
                await asyncio.sleep(min(0.02, lead - MAX_LEAD_S + 0.005))
                continue
            frame = bytes(out[:ULAW_FRAME])
            del out[:ULAW_FRAME]
            await _send_media(ws, frame)
            s["out"] += 1
            if s["first_out_s"] is None:
                s["first_out_s"] = round(time.monotonic() - t0, 2)
            sent = time.monotonic()
            if recorder is not None:      # 통신사가 실제로 틀 시각에 맞춰 적는다
                recorder.write(1, max(sent, s["play_until"]) - t0, frame)
            s["play_until"] = max(sent, s["play_until"]) + 0.02
            s["backlog_max"] = max(s["backlog_max"], s["play_until"] - sent)

    async def opening() -> None:
        """모든 통화의 첫 문장은 모의 신고 고지. 끝내 못 하면 통화를 끊는다."""
        await asyncio.sleep(OPENING_DELAY_S)
        for attempt in range(1, OPENING_RETRIES + 1):
            try:
                await agents.speak(rec.agent_b_id, phone_call.OPENING[phone_call.lang()], "INTERRUPT", False)
                s["opened"] = True
                s["guard_until"] = time.monotonic() + OPENING_GUARD_S
                flow.incident_log("phone_opening_spoken", call_id=rec.call_id, attempt=attempt)
                return
            except Exception as e:
                log.warning("opening speak failed attempt=%d %s", attempt, type(e).__name__)
                await asyncio.sleep(OPENING_RETRY_S)
        flow.incident_log("phone_opening_failed", call_id=rec.call_id)
        abort.set()               # 고지 없이 대화하지 않는다 → 소켓을 닫으면 VoiceML이 <Hangup/>으로 넘어간다

    try:
        tasks = [asyncio.create_task(pump()), asyncio.create_task(sender())]
        if rec.opening_spoken:        # 벨이 울리는 동안 이미 말해 둠 → 큐에 쌓인 고지문이 바로 나간다
            s["opened"] = True
            s["guard_until"] = time.monotonic() + OPENING_GUARD_S
            flow.incident_log("phone_opening_spoken", call_id=rec.call_id, attempt=0, prepared=True)
        else:
            tasks.append(asyncio.create_task(opening()))
        flow.incident_log("phone_stream_start", call_id=rec.call_id)
        up, voiced = None, 0
        async for ev in _events(ws, t0, abort):
            if ev.get("event") != "media":
                continue
            ulaw = _inbound_ulaw(ev)
            if not ulaw:
                continue
            s["in"] += 1
            if recorder is not None:
                recorder.write(0, time.monotonic() - t0, ulaw)
            if not s["opened"]:   # 고지 전에는 상대 음성을 B에게 넘기지 않는다 (B가 고지보다 먼저 답하지 않게)
                continue
            pcm, up = codecs.ulaw8k_to_pcm16k(ulaw, up)
            bridge.push_pcm16(pcm)
            voiced = voiced + 1 if codecs.is_voiced_ulaw(ulaw) else 0
            now = time.monotonic()
            if (voiced == BARGE_IN_FRAMES and now >= s["guard_until"]
                    and (len(out) >= ULAW_FRAME or now < s["play_until"] + BARGE_IN_WINDOW_S)):
                await ws.send_text(json.dumps({"event": "clear"}))
                bridge.clear_inbound()
                out.clear()
                if recorder is not None:
                    recorder.cut(1, now - t0)
                flags["priming"] = True
                s["play_until"] = 0.0
                s["mute_until"] = now + BARGE_MUTE_S
                s["clears"] += 1
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        stats = {"call_id": rec.call_id, "frames_in": s["in"], "frames_out": s["out"], "clears": s["clears"],
                 "first_out_s": s["first_out_s"], "opened": s["opened"], "prepared": rec.opening_spoken,
                 "backlog_max_s": round(s["backlog_max"], 2), "held_max_s": round(s["held_max"], 2), "secs": round(time.monotonic() - t0, 1)}
        log.info("phone stream end %s", stats)
        try:
            flow.incident_log("phone_stream_end", **stats)
            await manager.close_phone_bridge(rec.seq)
        except Exception:
            log.exception("close_phone_bridge failed")
        if recorder is not None:
            try:
                path = await asyncio.to_thread(recorder.save)
                flow.incident_log("phone_recording_saved", call_id=rec.call_id, path=path)
            except Exception:
                log.exception("call recording save failed")
        await _save_history(agents, rec)
        await phone_call.finish(rec)
        await _close(ws)
        if rec.fake and state.incident and state.incident.incident_id == rec.incident_id:
            await flow.on_call_status(rec.call_id, "completed",       # 실통화는 StatusCallback이 한다
                                      "normal_clearing" if rec.sim else "fake_stream_end")


async def _save_history(agents, rec: phone_call.CallRecord) -> None:
    """발표 증거: B와의 대화 이력을 인시던트 로그에 (leave 전에)."""
    hist = getattr(agents, "history", None)
    if hist is None or not rec.agent_b_id:
        return
    try:
        turns = await hist(rec.agent_b_id)
        flow.incident_log("agent_b_history", call_id=rec.call_id,
                          turns=[{"role": t.get("role"), "content": str(t.get("content") or "")[:300]}
                                 for t in turns if isinstance(t, dict)][-30:])
    except Exception as e:
        log.warning("agent B history failed: %s", type(e).__name__)
