"""core.flow — 모든 흐름의 단일 진입점 (docs/03_CONTRACTS.md §7 L). 카드는 여기서만 바뀐다.

L4 흐름(SOS·사진·전화)과 L5 역질의는 lead, 길안내 함수(start_navigation·on_gps 진행·confirm_arrival)는 ws5 소유.
다른 레인은 이 함수들만 부른다.
"""
import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass, field

from server.config import ROOT, settings
from server.core import hub
from server.core.models import CallState, EvidenceRequest, GpsFix, Incident, NavUpdate, Facility, SituationCard
from server.core.state import now_ms, state
from server.services import nav, tmap

log = logging.getLogger("sightsos.flow")
LOG_DIR = ROOT / "runtime" / "logs"


# ───────────── 공통 도우미 ─────────────
def incident_log(event: str, **data) -> None:
    """runtime/logs/<incident>.jsonl — 발표 때 '실제로 동작했다'는 증거."""
    inc = state.incident
    name = inc.incident_id if inc else "no-incident"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"t": now_ms(), "event": event, **data}
    with (LOG_DIR / f"{name}.jsonl").open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def clip_utf8(text: str, limit: int = 512) -> str:
    b = text.encode("utf-8")
    return text if len(b) <= limit else b[:limit].decode("utf-8", "ignore")


def _touch_card() -> None:
    """카드가 바뀔 때마다: 버전 +1, updated_at, 상태 미러링 (계약 §3)."""
    inc = state.incident
    if not inc:
        return
    c = inc.card
    c.session_version += 1
    c.updated_at = now_ms()
    c.call_status = inc.call.status
    c.navigation_status = inc.nav.status
    c.destination_place_id = inc.nav.target.id if inc.nav.target else None


def current_gps() -> GpsFix | None:
    if settings.GPS_MODE == "mock" and settings.MOCK_LAT is not None and settings.MOCK_LNG is not None:
        return GpsFix(lat=settings.MOCK_LAT, lng=settings.MOCK_LNG, accuracy_m=settings.MOCK_ACCURACY_M,
                      ts=now_ms(), source="simulated_gps")
    return state.last_gps


# ───────────── 백그라운드 작업 ─────────────
CAPTURE_TIMEOUT_S = 15.0
EVIDENCE_TIMEOUT_S = 60.0
EVIDENCE_CAPTURE_TIMEOUT_S = 25.0
_tasks: set[asyncio.Task] = set()
_CALL_FAILED = ("failed", "busy", "no-answer", "canceled", "rejected")


def _spawn(coro, name: str) -> asyncio.Task:
    """느린 일은 백그라운드로. 예외는 삼키지 않고 로그로 남긴다."""
    task = asyncio.create_task(coro, name=name)
    _tasks.add(task)

    def _done(t: asyncio.Task) -> None:
        _tasks.discard(t)
        if not t.cancelled() and t.exception():
            log.error("background task %s failed", name, exc_info=t.exception())
            incident_log("task_failed", task=name, error=type(t.exception()).__name__)
    task.add_done_callback(_done)
    return task


def _en() -> bool:
    return settings.DEMO_LANG == "en"


def _sanitize(text: str | None) -> str | None:
    if not text:
        return None
    try:
        from server.services.card import sanitize
        out = sanitize(text)
    except ModuleNotFoundError:
        out = " ".join(text.split())[:60]
    return out or None


def _facilities() -> list[Facility]:
    try:
        from server.services.facilities import load_facilities
        return load_facilities()
    except Exception:
        log.exception("load_facilities failed")
        return []


async def _fill_address_fallback(inc: Incident) -> None:
    """시설 주소 추정이 없을 때 TMAP 역지오코딩(A04)으로 '… 부근' (CR 11:53, 승인)."""
    rg = getattr(tmap, "reverse_geocode", None)
    fix = inc.card.location
    if rg is None or fix is None or inc.card.estimated_address:
        return
    try:
        addr = await rg(fix)
    except Exception:
        log.exception("reverse_geocode failed")
        return
    addr = _sanitize(addr)
    if addr and state.incident is inc and not inc.card.estimated_address:
        inc.card.estimated_address = f"{addr} 부근"
        _touch_card()
        incident_log("card", version=inc.card.session_version, estimated_address=inc.card.estimated_address,
                     basis="tmap_reverse_geocode")


# ───────────── 안경 ─────────────
async def on_glasses_message(msg: dict) -> None:
    t = msg.get("type")
    if t == "hello":
        state.glasses_connected = True
        await hub.send_glasses_json({"type": "hello_ack", "incident_id": state.incident.incident_id if state.incident else None})
        await hub.hud(["SIGHT SOS", "Standing by" if _en() else "대기 중", ""])
        if settings.GLASSES_AUDIO in ("bridge", "browser") and not state.agent_a_id:
            _spawn(_start_agent_a(), "start_agent_a")
    elif t == "gps":
        if demo["gps_override"]:  # 안경 자동 시연 중: 실제 GPS 무시 (/api/demo/gps가 넣는 좌표만)
            return
        try:
            lat, lng = float(msg["lat"]), float(msg["lng"])
            if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (abs(lat) < 1e-6 and abs(lng) < 1e-6):
                _note_bad_gps(lat, lng)  # (0,0) = 위치 미확정(실안경 13:30). 카드·길안내에 넣지 않는다
                return
            await on_gps(GpsFix(lat=float(msg["lat"]), lng=float(msg["lng"]), accuracy_m=msg.get("accuracy_m"),
                                ts=int(msg.get("ts") or now_ms()), source="live_gps"))
        except (KeyError, TypeError, ValueError):
            log.warning("bad gps message")
    elif t == "sos":
        await start_sos(None, "key")
    elif t == "capture_done":
        if demo["gps_override"]:  # 안경 자동 시연 중엔 실카메라 결과를 쓰지 않는다 (fixture만)
            return
        if not msg.get("ok", True):
            await _on_capture_failed(str(msg.get("request_id") or ""), str(msg.get("error") or "")[:80])
    elif t == "log":
        log.info("glasses: %s", str(msg.get("msg"))[:200])


_bad_gps_count = 0


def _note_bad_gps(lat: float, lng: float) -> None:
    global _bad_gps_count
    _bad_gps_count += 1
    if _bad_gps_count in (1, 10) or _bad_gps_count % 100 == 0:  # 로그 폭주 방지
        log.warning("invalid gps ignored (%s, %s) x%d", lat, lng, _bad_gps_count)
        incident_log("gps_invalid", lat=lat, lng=lng, count=_bad_gps_count)


# ───────────── 안경 자동 시연 (DEMO 전용, /api/demo/*) ─────────────
demo: dict = {"gps_override": False}
DEMO_PHOTOS = {"cu": "sign_cu.png", "seven": "sign_seven.png", "addr": "sign_addr.png"}


async def demo_gps(lat: float, lng: float, accuracy_m: float | None) -> dict:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (abs(lat) < 1e-6 and abs(lng) < 1e-6):
        return {"ok": False, "error": "bad_coordinates"}
    if not demo["gps_override"]:
        demo["gps_override"] = True
        incident_log("demo_gps_override", on=True)
    await on_gps(GpsFix(lat=lat, lng=lng, accuracy_m=accuracy_m, ts=now_ms(), source="simulated_gps"))
    return {"ok": True, "override": True}


async def demo_say(text: str) -> dict:
    text = clip_utf8(" ".join((text or "").split()))
    if not text:
        return {"ok": False, "error": "empty"}
    incident_log("demo_say", text=text)
    await announce(text)
    return {"ok": True, "agent_a": bool(state.agent_a_id)}


async def _send_capture(msg: dict) -> bool:
    """안경 자동 시연 중엔 실카메라 촬영을 보내지 않는다 (요청 ID·HUD는 그대로, 사진은 /api/demo/photo)."""
    if demo["gps_override"]:
        incident_log("capture_suppressed", request_id=msg.get("request_id"), purpose=msg.get("purpose"))
        return False
    return await hub.send_glasses_json(msg)


async def demo_stop() -> dict:
    """자동 시연 끝: 상태·HUD는 그대로 두고 실제 GPS·실카메라로 복귀."""
    was = demo["gps_override"]
    demo["gps_override"] = False
    incident_log("demo_gps_override", on=False)
    return {"ok": True, "was_on": was}


def demo_photo(request_id: str, which: str) -> dict:
    name = DEMO_PHOTOS.get(which)
    if not name:
        return {"ok": False, "error": "which must be cu|seven|addr"}
    path = ROOT / "data" / "photos" / name
    incident_log("demo_photo", request_id=request_id, which=which)
    _spawn(on_photo(request_id, str(path), now_ms(), "fixture"), "demo_photo")  # 출처는 정직하게 fixture
    return {"ok": True, "request_id": request_id, "source": "fixture"}


async def _start_agent_a() -> None:
    try:
        from server.services import agora_agents
    except ModuleNotFoundError:
        log.warning("agora_agents 없음: 에이전트 A를 띄우지 못함")
        return
    agent_id = await agora_agents.start_agent_a()
    state.agent_a_id = agent_id
    incident_log("agent_a_started", agent_id=agent_id, mode=settings.GLASSES_AUDIO)


async def _on_capture_failed(request_id: str, error: str) -> None:
    inc = state.incident
    if not inc:
        return
    ev = next((e for e in inc.evidence if e.observation_request_id == request_id), None)
    if ev:
        if ev.status == "capturing":
            ev.status = "failed"
            incident_log("evidence_failed", request_id=ev.request_id, error=error)
            await _reply_evidence(inc, ev, "Couldn't confirm it from a photo." if _en() else "사진으로는 확인이 안 돼요.")
        return
    if request_id in ("", inc.capture_request_id) and inc.capture_status == "pending":
        await _proceed_without_photo(inc, reason=error or "capture_failed")


async def _proceed_without_photo(inc: Incident, reason: str) -> None:
    """사진이 없으면 시각 정보 없이 진행 (L4). 사실 그대로 말한다."""
    if state.incident is not inc or inc.capture_status != "pending":
        return
    inc.capture_status = "failed"
    incident_log("capture_failed", reason=reason)
    await hub.hud(["Photo not received" if _en() else "사진 못 받음", "Location only" if _en() else "위치로 계속", ""], "warn")
    if inc.call.status == "none" and inc.pending_question is None:
        inc.pending_question = "call_consent"
        await announce("I couldn't get the photo, so I'll go on with your location. Shall I place the test report call?"
                       if _en() else "사진을 받지 못했어요. 위치 정보로 계속할게요. 테스트 신고 전화를 걸까요?")


async def _capture_timeout(inc: Incident) -> None:
    await asyncio.sleep(CAPTURE_TIMEOUT_S)
    await _proceed_without_photo(inc, reason="timeout")


async def start_sos(statement: str | None, trigger: str) -> Incident:
    async with state.lock:
        if state.incident:  # 진행 중이면 그대로 (중복 생성 금지) — 단, 새 진술은 카드에 반영
            inc = state.incident
            stmt = _sanitize(statement)
            if stmt and stmt != inc.card.user_statement:
                inc.card.user_statement = stmt
                inc.card.statement_timestamp = now_ms()
                _touch_card()
                incident_log("card", version=inc.card.session_version, user_statement=stmt, trigger=trigger)
            return inc
        state.seq += 1
        ts = now_ms()
        iid = f"DEMO-{state.seq:03d}"
        stmt = _sanitize(statement)
        fix = current_gps()
        address = None
        if fix:
            try:
                from server.services.card import estimate_address
                address = estimate_address(fix, None, _facilities())
            except ModuleNotFoundError:
                pass
        card = SituationCard(incident_id=iid, created_at=ts, updated_at=ts, location=fix, estimated_address=address,
                             user_statement=stmt, statement_timestamp=ts if stmt else None)
        mode = settings.PHONE_MODE if settings.PHONE_MODE in ("agora_bridge", "browser") else "agora_bridge"
        req = uuid.uuid4().hex[:8]
        inc = Incident(incident_id=iid, seq=state.seq, started_at=ts,
                       trigger=trigger if trigger in ("voice", "key", "manual") else "manual",
                       capture_request_id=req, card=card, call=CallState(mode=mode))
        state.incident = inc
    incident_log("sos", trigger=trigger, statement=stmt, location=fix.model_dump() if fix else None)
    incident_log("card", version=card.session_version, estimated_address=address)
    await hub.hud(["SOS started" if _en() else "SOS 시작", "Checking photo" if _en() else "사진·위치 확인 중", ""], "warn")
    sent = await _send_capture({"type": "capture", "request_id": req, "purpose": "initial"})
    incident_log("capture", request_id=req, purpose="initial", sent=sent)
    _spawn(_capture_timeout(inc), "capture_timeout")
    if settings.AUTO_CALL:
        _start_auto_call(inc)
    if trigger == "key":  # 음성 startSOS(ws3)와 같게: 가장 가까운 안심지킴이집으로 바로 대피 길안내 + 대피 문장
        _spawn(_key_evacuate(inc), "key_evacuate")
    if not address:
        _spawn(_fill_address_fallback(inc), "address_fallback")
    return inc


async def _key_evacuate(inc: Incident) -> None:
    places = await find_help_places()
    if not places or state.incident is not inc or inc.nav.status != "none":
        if not places:
            await announce("I'm with you. I'll guide you as soon as your location is confirmed." if _en()
                           else "같이 있을게요. 위치가 확인되면 바로 안내할게요.")
        return
    f, d = places[0]
    await start_navigation(f.id, announce_intro=False)
    tail = (" I'll call the test line separately. Say cancel if you don't want it." if _en()
            else " 신고 전화는 제가 따로 걸게요. 원치 않으면 취소라고 하세요.") if settings.AUTO_CALL else ""
    await announce((f"I'm with you. The nearest safe place is {f.name}, about {round(d)} meters away." if _en()
                    else f"같이 있을게요. 가장 가까운 안심지킴이집은 {f.name}, {round(d)}미터예요.") + tail)


async def on_gps(fix: GpsFix) -> None:
    state.last_gps = fix
    run = _navigation
    if run and _current_navigation(run) and run.incident.nav.status != "confirmed":
        await _advance_navigation(run, current_gps() or fix)


async def on_photo(request_id: str, path: str, captured_at: int, source: str) -> None:
    from server.services import card, vlm

    async with state.lock:
        inc = state.incident
        if inc is None or any(item.request_id == request_id for item in inc.card.visual_history):
            return
        evidence = next((item for item in inc.evidence if item.observation_request_id == request_id), None)
        if evidence is None and not (request_id == inc.capture_request_id
                                     and inc.capture_status not in ("received", "analyzed")):
            # 역질의를 기다리는 중에 다른 요청 ID로 사진이 오면(수동 촬영 등) 그 사진을 역질의 답으로 쓴다 (야외 1회차)
            # 단, 이미 특정 촬영을 요청한(capturing) 경우엔 그 사진만 기다린다 — 동의 전(asked_wearer)일 때만 채택
            open_ev = next((e for e in reversed(inc.evidence) if e.status == "asked_wearer"), None)
            if open_ev is not None:
                open_ev.status = "capturing"
                open_ev.observation_request_id = request_id
                if inc.pending_question == "evidence_consent":
                    inc.pending_question = None
                incident_log("evidence_photo_adopted", request_id=open_ev.request_id, photo=request_id)
                evidence = open_ev
        if evidence is not None and evidence.status != "capturing":
            return
        first_capture = evidence is None and inc.capture_request_id == request_id
        if first_capture:
            if inc.capture_status in ("received", "analyzed"):
                return
            inc.capture_status = "received"
        purpose = "evidence" if evidence is not None else "initial"
        incident_log("photo", request_id=request_id, path=path, captured_at=captured_at, source=source, purpose=purpose)

    obs = await vlm.analyze_photo(path, request_id, captured_at, source, purpose)

    async with state.lock:
        if state.incident is not inc or any(item.request_id == request_id for item in inc.card.visual_history):
            return
        if evidence is not None and evidence.status != "capturing":
            return
        fix = current_gps() or inc.card.location
        inc.card = card.apply_observation(inc.card, obs, fix, _facilities())
        fresh = next((item for item in inc.card.visual_history if item.request_id == request_id), None)
        if first_capture:
            inc.capture_status = "failed" if obs.summary == "판독 실패" else "analyzed"
        building_number = None
        if evidence is not None:
            if evidence.kind == "building_number":
                building_number = card.evidence_building_number(fresh)
                evidence.status = "answered" if building_number else "failed"
            else:
                evidence.status = "answered" if fresh and fresh.readable and fresh.texts else "failed"
        _touch_card()
        if evidence is not None:
            evidence.card_version = inc.card.session_version

        match = inc.card.official_registry_match
        incident_log("card", request_id=request_id, version=inc.card.session_version, purpose=purpose,
                     readable=fresh.readable if fresh else False, summary=fresh.summary if fresh else None,
                     latency_ms=obs.latency_ms, registry=match.name if match else None,
                     estimated_address=inc.card.estimated_address)
        if not inc.card.estimated_address:
            _spawn(_fill_address_fallback(inc), "address_fallback")

        if evidence is not None:
            if evidence.kind == "building_number":
                if building_number:
                    sentence = (f"The new photo shows building number {building_number}." if _en()
                                else f"방금 찍은 사진에 건물번호 {building_number}이라고 적혀 있어요.")
                else:
                    sentence = ("I couldn't confirm the building number from the photo." if _en()
                                else "사진으로는 건물번호를 확인할 수 없어요.")
            else:
                sentence = _observed_sentence(fresh) if fresh is not None else (
                    "Couldn't confirm it from the photo." if _en() else "사진으로는 확인이 안 돼요."
                )
            incident_log("evidence_done", request_id=evidence.request_id, status=evidence.status, said=sentence,
                         round_trip_ms=now_ms() - evidence.asked_at)
        else:
            if inc.card.visual is None or inc.card.visual.request_id != request_id:
                return
            sentence = card.card_summary_for_wearer(inc.card, settings.DEMO_LANG)
            offer_call = first_capture and inc.call.status == "none" and inc.pending_question is None
            if offer_call:
                inc.pending_question = "call_consent"
                sentence += " Shall I place the test report call?" if _en() else " 테스트 신고 전화를 걸까요?"

    if evidence is not None:
        await _reply_evidence(inc, evidence, sentence)
        return
    if offer_call:
        await hub.hud(["Photo checked" if _en() else "사진 확인됨", "Call test line?" if _en() else "신고 전화 걸까요?", ""], "info")
    await announce(sentence)


def _observed_sentence(obs) -> str:
    texts = [t.text for t in obs.texts if t.confidence != "low"][:3]
    seen = _sanitize(", ".join(texts)) if texts else None
    if not obs.readable or not seen:
        return "Couldn't confirm it from the photo." if _en() else "사진으로는 확인이 안 돼요."
    return f"The photo just taken shows {seen}." if _en() else f"방금 찍은 사진에 {seen} 글자가 보였어요."


# ───────────── 자동 신고 카운트다운 (AUTO_CALL=1) ─────────────
_auto: dict = {"incident": None, "task": None, "state": None, "deadline": None}


def _start_auto_call(inc: Incident) -> None:
    _auto.update(incident=inc.incident_id, state="counting", deadline=now_ms() + settings.AUTO_CALL_DELAY_S * 1000)
    inc.pending_question = "call_consent"  # '지금 걸어' = requestTestCall(true), '취소' = cancelAutoCall
    incident_log("auto_call_countdown", seconds=settings.AUTO_CALL_DELAY_S)
    _auto["task"] = _spawn(_auto_call_countdown(inc), "auto_call")


def _auto_active(inc: Incident | None) -> bool:
    return bool(inc and _auto["incident"] == inc.incident_id and _auto["state"] == "counting")


async def _status_hud(inc: Incident, text: str, level: str = "warn") -> None:
    """길안내 중이면 1·2줄(목적지·다음 안내)은 그대로 두고 3번째 줄만 바꾼다 (사람 요청 14:0x)."""
    last = hub.last_hud
    if inc.nav.target is not None and inc.nav.status != "confirmed" and last and last.get("lines"):
        lines = list(last["lines"])[:2]
        await hub.hud(lines + [text], "nav" if inc.nav.status == "active" else level)
    else:
        await hub.hud([text, "", ""], level)


async def _auto_call_countdown(inc: Incident) -> None:
    # 음성 안내는 하지 않는다 — A의 대피 안내(startSOS say)를 끊지 않게. HUD 3번째 줄만.
    n = settings.AUTO_CALL_DELAY_S
    en = _en()
    for left in range(n, 0, -1):
        if not _auto_active(inc) or state.incident is not inc:
            return
        await _status_hud(inc, f"Calling in {left}s · cancel" if en else f"신고 전화 {left}초 · 취소")
        await asyncio.sleep(max(0.0, (_auto["deadline"] - (left - 1) * 1000 - now_ms()) / 1000))
    if not _auto_active(inc) or state.incident is not inc:
        return
    _auto["state"] = "fired"
    incident_log("auto_call_fired")
    if inc.call.status in ("none",) + _CALL_FAILED:
        await request_call(True)


async def cancel_auto_call() -> dict:
    inc = state.incident
    en = _en()
    if not _auto_active(inc):
        return {"ok": False, "say": "There's no automatic call counting down." if en else "지금 자동 신고는 진행 중이 아니에요."}
    _auto["state"] = "cancelled"
    t = _auto.get("task")
    if t and t is not asyncio.current_task():
        t.cancel()
    if inc.pending_question == "call_consent":
        inc.pending_question = None
    incident_log("auto_call_cancelled")
    await _status_hud(inc, "Auto call cancelled" if en else "자동 신고 취소됨", "info")
    return {"ok": True, "say": "I cancelled the automatic call. Tell me if you want to call." if en
            else "자동 신고를 취소했어요. 필요하면 전화 걸어 달라고 말해 주세요."}


def _auto_status() -> dict:
    inc = state.incident
    if not inc or _auto["incident"] != inc.incident_id:
        return {"state": None, "seconds_left": None}
    left = max(0, round((_auto["deadline"] - now_ms()) / 1000)) if _auto["state"] == "counting" else None
    return {"state": _auto["state"], "seconds_left": left}


# ───────────── 전화 ─────────────
async def request_call(consent: bool) -> CallState:
    inc = state.incident
    if not inc:
        return CallState(mode="agora_bridge")
    if _auto_active(inc):  # 명시적 답이 오면 카운트다운은 끝 (거절=취소, 동의=지금 발신)
        if not consent:
            await cancel_auto_call()
            return inc.call
        _auto["state"] = "fired"
        t = _auto.get("task")
        if t and t is not asyncio.current_task():
            t.cancel()
        incident_log("auto_call_fired", reason="wearer_consent")
    if not consent:
        if inc.pending_question == "call_consent":
            inc.pending_question = None
        incident_log("call_declined")
        return inc.call
    if inc.pending_question == "call_consent":
        inc.pending_question = None
    if inc.call.status in ("none",) + _CALL_FAILED:
        inc.call.status = "requested"
        inc.call.hangup_cause = None
        inc.call.updated_at = now_ms()
        _touch_card()
        incident_log("call_requested", mode=inc.call.mode)
        await _status_hud(inc, "Calling test line" if _en() else "테스트 신고 발신")
        _spawn(_place_call(inc), "place_call")
        await _offer_navigation(inc)
    return inc.call


async def _place_call(inc: Incident) -> None:
    try:
        from server.services import phone_call
    except ModuleNotFoundError:
        log.warning("phone_call 없음: 발신하지 못함")
        await on_call_status(inc.call.call_id or "none", "failed", "phone_module_missing")
        return
    try:
        result = await phone_call.place_call(inc)
    except Exception as e:
        log.exception("place_call failed")
        await on_call_status(inc.call.call_id or "none", "failed", type(e).__name__)
        return
    if state.incident is not inc:
        return
    inc.call.call_id = result.call_id or inc.call.call_id
    inc.call.agent_b_id = result.agent_b_id or inc.call.agent_b_id
    inc.call.mode = result.mode
    incident_log("call_placed", call_id=inc.call.call_id, agent_b_id=inc.call.agent_b_id, status=result.status)
    if inc.call.status == "requested" and result.status != "requested":
        await on_call_status(inc.call.call_id or "none", result.status, result.hangup_cause)


async def _offer_navigation(inc: Incident) -> None:
    if inc.nav.status != "none":
        return
    places = await find_help_places()
    if not places:
        return
    inc.nav.candidates = [f for f, _ in places]
    inc.nav.status = "candidates"
    _touch_card()
    f, d = places[0]
    if inc.pending_question is None:
        inc.pending_question = "nav_consent"
    incident_log("nav_offer", candidates=[(c.id, c.name, round(m)) for c, m in places])
    await announce(f"I'm placing the call. The nearest safe place is {f.name}, about {round(d)} meters away. Shall I guide you?"
                   if _en() else f"전화를 걸고 있어요. 가장 가까운 안심지킴이집은 {f.name}, {round(d)}미터예요. 안내할까요?")


_call_started: dict[str, int] = {}


def _call_summary(inc: Incident, status: str) -> str | None:
    """통화 종료를 착용자에게 (상호작용 ③, ws6 F8 문장). 사실만 — 출동·접수 주장 없음."""
    try:
        from server.services.phone_call import summary_for_wearer
    except (ModuleNotFoundError, ImportError):
        return None
    started = _call_started.pop(inc.incident_id, None)
    duration = round((now_ms() - started) / 1000) if started else None
    try:
        return summary_for_wearer(status, duration, None)
    except Exception:
        log.exception("summary_for_wearer failed")
        return None


# ───────────── 통화 요약·출동 전달 (사람 요청 14:1x, DISPATCH_RELAY) ─────────────
CALL_WATCH_S = 3.0
_DISPATCH_RE = re.compile(r"출동|보내\s?드릴|보낼게|보내겠|가겠습니다|가고\s?있|갈게요|가는\s?중")
_DISPATCH_NEG = re.compile(r"못\s|못해|안\s?돼|어렵|없어요|안\s?가|불가")
_last_turns: dict[str, int] = {}


async def _b_history(inc: Incident) -> list[dict]:
    if not inc.call.agent_b_id:
        return []
    try:
        from server.services import agora_agents
        hist = getattr(agora_agents, "history", None)
        if hist is None:
            return []
        async with asyncio.timeout(2.0):
            turns = await hist(inc.call.agent_b_id)
        return [t for t in turns if isinstance(t, dict)]
    except Exception as e:
        log.info("B history unavailable: %s", type(e).__name__)
        return []


def _dispatch_in(turns: list[dict]) -> str | None:
    """수신자(role=user) 발화에서만 출동 표현을 찾는다. B 자신의 말·부정문은 제외."""
    for t in turns:
        text = t.get("content")
        if t.get("role") != "user" or not isinstance(text, str):
            continue
        if _DISPATCH_RE.search(text) and not _DISPATCH_NEG.search(text):
            return text
    return None


async def _refresh_call_summary(inc: Incident, turns: list[dict] | None = None) -> None:
    if turns is None:
        turns = await _b_history(inc)
    if not turns:
        return
    try:
        from server.services.call_summary import summarize_call
        lines = summarize_call(turns, inc.call.dispatch_note, settings.DEMO_LANG)
    except (ModuleNotFoundError, ImportError):
        return
    except Exception:
        log.exception("summarize_call failed")
        return
    lines = [(_sanitize(l) or "") for l in (list(lines) + ["", "", ""])[:3]]
    if lines != inc.call.summary:
        inc.call.summary = lines
        incident_log("call_summary", lines=lines)


async def _call_watch(inc: Incident) -> None:
    """통화 중 B history를 3초마다 읽어 요약 갱신 + (DISPATCH_RELAY) 수신자 출동 발화 감지."""
    while state.incident is inc and inc.call.status == "in-progress":
        turns = await _b_history(inc)
        if turns and len(turns) != _last_turns.get(inc.incident_id):
            _last_turns[inc.incident_id] = len(turns)
            if settings.DISPATCH_RELAY and inc.call.dispatch_ack_at is None:
                said = _dispatch_in(turns)
                if said:
                    await report_dispatch(inc.incident_id, said, source="transcript")
            await _refresh_call_summary(inc, turns)
        await asyncio.sleep(CALL_WATCH_S)


async def report_dispatch(incident_id: str, note: str | None, source: str = "agent_b") -> dict:
    """수신자가 출동을 말했다 → 한 번만 표시·A 안내·HUD 3번째 줄. DISPATCH_RELAY=0이면 아무것도 안 함."""
    inc = state.incident
    if not settings.DISPATCH_RELAY or not inc or inc.incident_id != incident_id:
        return {"ok": False, "say": "네."}
    if inc.call.dispatch_ack_at is not None:
        return {"ok": True, "say": "네, 전달했어요."}
    inc.call.dispatch_ack_at = now_ms()
    inc.call.dispatch_note = _sanitize(note)
    inc.call.dispatch_source = "transcript" if source == "transcript" else "agent_b"
    _touch_card()
    incident_log("dispatch_ack", source=inc.call.dispatch_source, note=inc.call.dispatch_note)
    await _status_hud(inc, "Police on the way" if _en() else "경찰 출동 중", "info")
    _spawn(announce(settings.DISPATCH_SAY), "dispatch_say")
    return {"ok": True, "say": "네, 전달할게요."}


def _call_one_liner(inc: Incident) -> str | None:
    c = inc.call
    if c.status == "none":
        return None
    if c.dispatch_ack_at:
        return "Police said they're on the way." if _en() else "경찰이 출동한다고 했어요."
    if c.summary and c.summary[0]:
        return c.summary[0]
    return {"in-progress": "통화 중이에요.", "completed": "신고 전화가 끝났어요."}.get(c.status)


async def on_call_status(call_id: str, status: str, hangup_cause: str | None = None) -> None:
    inc = state.incident
    if not inc:
        return
    allowed = {"queued", "initiated", "ringing", "in-progress", "completed", "busy", "no-answer", "failed", "canceled", "rejected"}
    prev = inc.call.status
    if status in allowed:
        inc.call.status = status  # type: ignore[assignment]
    if call_id and call_id != "none":
        inc.call.call_id = inc.call.call_id or call_id
    inc.call.hangup_cause = hangup_cause
    inc.call.updated_at = now_ms()
    _touch_card()
    incident_log("call_status", call_id=call_id, status=status, hangup_cause=hangup_cause)
    if status == prev:
        return
    en = _en()
    if status == "in-progress":
        _call_started[inc.incident_id] = now_ms()
        if inc.call.agent_b_id:
            _spawn(_call_watch(inc), "call_watch")
        if inc.pending_question == "call_consent":  # 다른 경로(스모크 등)로 이미 걸렸으면 동의 질문은 끝난 것
            inc.pending_question = None
    if status == "ringing":
        await _status_hud(inc, "Test call ringing" if en else "신고 전화 연결 중")
    elif status == "in-progress":
        await _status_hud(inc, "Test call connected" if en else "신고 전화 연결됨", "info")
        await announce("The call is connected. I'm passing on your situation." if en
                       else "전화가 연결됐어요. 상황을 전하고 있어요.")
    elif status in _CALL_FAILED:
        await _status_hud(inc, "Call failed" if en else "전화 연결 실패")
        await announce(_call_summary(inc, status) or ("The call couldn't be connected." if en else "전화 연결에 실패했어요."))
    elif status == "completed":
        await _refresh_call_summary(inc)
        await _status_hud(inc, "Call ended" if en else "신고 전화 종료", "info")
        await announce(_call_summary(inc, status) or ("The test call has ended." if en else "신고 전화가 끝났어요."))
        # B history는 ws6 /ws/phone이 종료 때 인시던트 로그에 남기고 leave한다 (중복 저장 안 함)


# ───────────── 길안내 ─────────────
@dataclass(slots=True)
class _Navigation:
    incident: Incident
    target: Facility
    route: tmap.Route | None = None
    route_id: str | None = None
    lookup: asyncio.Task[None] | None = None
    route_unavailable: bool = False
    off_route_fixes: int = 0
    last_guidance: NavUpdate | None = None
    voice_cues: set[tuple[int, str]] = field(default_factory=set)
    skip_first_voice_step: bool = False
    reroute_voice_pending: bool = False
    arrival_declined: bool = False
    direction: nav.DirectionCheck | None = None
    speech: set[asyncio.Task[None]] = field(default_factory=set)


_navigation: _Navigation | None = None


def _current_navigation(run: _Navigation) -> bool:
    return _navigation is run and state.incident is run.incident


def nav_route_view() -> dict:
    """Only expose the current incident's usable route to read-only maps."""
    inc = state.incident
    target = inc.nav.target if inc else None
    run = _navigation
    view = {
        "incident_id": inc.incident_id if inc else None,
        "place_id": target.id if target else None,
        "route_id": None,
        "coordinates": [],
    }
    if (inc and target and inc.nav.status == "active" and settings.NAV_MODE != "static"
            and run and _current_navigation(run) and run.target.id == target.id
            and run.lookup is None and run.route is not None):
        view.update(route_id=run.route_id, coordinates=run.route.points)
    return view


def _announce_navigation(run: _Navigation, text: str, *, during_status: str | None, route_id: str | None) -> None:
    if not settings.NAV_VOICE:
        return

    async def speak() -> None:
        status = run.incident.nav.status
        if not _current_navigation(run) or status == "confirmed":
            return
        if during_status is not None and (during_status != status or route_id != run.route_id):
            return
        if during_status is not None and run.incident.pending_question in ("evidence_consent", "call_consent"):
            # 착용자 답을 기다리는 동안 일상 길안내 음성은 보류(목적지 변경 안내 등 intro는 그대로) (반이중 마이크 차단으로 '응'이 버려짐, 야외 1회차). HUD는 유지
            incident_log("nav_voice_held", pending=run.incident.pending_question, text=text)
            return
        call = run.incident.call.status
        priority = "IGNORE" if call in ("requested", "queued", "initiated", "ringing", "in-progress") else "APPEND"
        await announce(text, priority=priority)

    task = asyncio.create_task(speak())
    run.speech.add(task)
    task.add_done_callback(run.speech.discard)


async def _publish_navigation(
    run: _Navigation, fix: GpsFix, update: NavUpdate, *, loading: bool = False, intro: str = "",
    correction: str | None = None,
) -> None:
    if not _current_navigation(run) or run.incident.nav.status == "confirmed":
        return

    inc = run.incident
    previous = inc.nav.last
    previous_status = inc.nav.status
    lang = settings.DEMO_LANG
    en = lang == "en"
    degraded = nav.degraded_accuracy(fix)
    wrong_way = bool(settings.NAV_WRONG_WAY and run.direction and run.direction.wrong_way and not loading
                     and not update.paused_reason and not update.arrived)
    speech = None
    if loading or update.paused_reason or update.off_route:
        inc.nav.status = "paused"
        if update.paused_reason == "low_accuracy" and (not previous or previous.paused_reason != "low_accuracy"):
            speech = "GPS accuracy is low. Guidance is paused." if en else "위치 정확도가 낮아서 잠시 안내를 멈출게요."
        elif update.paused_reason == "route_unavailable" and (not previous or previous.paused_reason != "route_unavailable"):
            speech = ("I couldn't get a walking route. Guidance is paused." if en
                      else "경로를 확인하지 못했어요. 방향 안내는 하지 않을게요.")
    elif update.arrived:
        inc.nav.status = "arrived_pending_confirm"
        if inc.pending_question in (None, "nav_consent"):
            inc.pending_question = "arrival_confirm"
            speech = nav.speak_line(None, update, lang)
    else:
        inc.nav.status = "active"
        if degraded:
            trusted = run.last_guidance
            update = update.model_copy(update={
                "next_instruction": trusted.next_instruction if trusted else None,
                "distance_to_next_m": trusted.distance_to_next_m if trusted else None,
                "remaining_m": trusted.remaining_m if trusted else update.remaining_m,
            })
        else:
            run.last_guidance = update
            if settings.NAV_VOICE and not wrong_way and correction is None:
                speech = nav.guide_voice_line(update, run.voice_cues, lang, announce_new=not run.skip_first_voice_step)
                if run.voice_cues:
                    run.skip_first_voice_step = False
    if correction == "wrong":
        speech = "You're going the opposite way. Turn back." if en else nav.WRONG_WAY_KO
    elif correction == "corrected":
        speech = "That's right, this way." if en else nav.CORRECTED_KO

    if run.reroute_voice_pending and not degraded and inc.nav.status in ("active", "arrived_pending_confirm"):
        run.reroute_voice_pending = False
        found = "I found a new route." if en else "길을 다시 찾았어요."
        speech = f"{found} {speech}" if speech else found

    inc.nav.last = update
    location_changed = (-90 <= fix.lat <= 90 and -180 <= fix.lng <= 180 and inc.card.location != fix)
    if location_changed:
        inc.card.location = fix
    if (location_changed or inc.card.navigation_status != inc.nav.status
            or inc.card.destination_place_id != run.target.id):
        _touch_card()
    if previous_status != inc.nav.status:
        incident_log("navigation_status", place_id=run.target.id, status=inc.nav.status,
                     paused_reason=update.paused_reason, off_route=update.off_route)

    if loading:
        lines = [run.target.name, "Finding route" if en else "도보 경로 확인 중", ""]
    elif run.arrival_declined and update.paused_reason == "static_mode":
        lines = [run.target.name, "Arrival unconfirmed" if en else "도착 미확인", ""]
    else:
        lines = nav.hud_lines(update, lang)
    if wrong_way:
        lines = [run.target.name, "Wrong direction" if en else "반대 방향이에요",
                 "Turn back" if en else "뒤로 돌아서 가세요"]
    elif correction == "corrected":
        lines[1] = "This way" if en else "맞아요, 이쪽이에요"
    if degraded and not update.arrived:
        if run.last_guidance is not None and not wrong_way:
            lines[:2] = nav.hud_lines(run.last_guidance, lang)[:2]
        accuracy_m = round(fix.accuracy_m)
        lines[2] = f"GPS ±{accuracy_m}m" if en else f"위치 오차 큼 · ±{accuracy_m}m"
    status = inc.nav.status
    route_id = run.route_id
    level = "warn" if wrong_way or (status == "paused" and not loading) else "nav"
    turn = nav.hud_turn(update) if level == "nav" and nav.usable_fix(fix) and not degraded else None
    if turn is None:
        await hub.hud(lines, level)
    else:
        await hub.hud(lines, level, turn=turn)
    if _current_navigation(run) and (intro or speech):
        _announce_navigation(run, " ".join(part for part in (intro, speech) if part),
                             during_status=None if intro else status, route_id=route_id)


def _request_navigation_route(run: _Navigation, fix: GpsFix) -> None:
    if run.lookup is not None:
        return
    run.off_route_fixes = 0
    incident_log("navigation_route_requested", place_id=run.target.id, reroute=run.route is not None)
    run.lookup = asyncio.create_task(_fetch_navigation_route(run, fix))


async def _fetch_navigation_route(run: _Navigation, fix: GpsFix) -> None:
    try:
        route = await tmap.route(fix, run.target)
    except tmap.RouteUnavailable:
        route = None
    finally:
        run.lookup = None
    if not _current_navigation(run) or run.incident.nav.status == "confirmed":
        return

    run.reroute_voice_pending = run.route is not None and route is not None
    run.route = route
    run.route_id = uuid.uuid4().hex if route else None
    run.route_unavailable = route is None
    if not settings.NAV_WRONG_WAY:
        run.direction = None
    elif route is not None:
        run.direction = nav.DirectionCheck.start(route, fix, warned=bool(run.direction and run.direction.warned))
    run.voice_cues.clear()
    if run.reroute_voice_pending:
        run.skip_first_voice_step = False
    incident_log("navigation_route_ready" if route else "navigation_route_unavailable",
                 place_id=run.target.id, distance_m=route.total_distance_m if route else None)
    # GPS frames can arrive while TMAP is serving the request.
    await _advance_navigation(run, current_gps() or fix, count_off_route=False)


async def _advance_navigation(run: _Navigation, fix: GpsFix, *, count_off_route: bool = True) -> None:
    inc = run.incident
    if inc.nav.status == "arrived_pending_confirm":
        if inc.nav.last is not None:
            await _publish_navigation(run, fix, inc.nav.last)
        return

    loading = False
    if not nav.usable_fix(fix):
        previous = inc.nav.last
        distance = previous.remaining_m if previous else nav.static_update(fix, run.target).remaining_m
        update = NavUpdate(facility=run.target, remaining_m=distance, paused_reason="low_accuracy")
    elif settings.NAV_MODE == "static":
        update = nav.static_update(fix, run.target)
    elif run.route_unavailable:
        update = nav.static_update(fix, run.target).model_copy(update={"paused_reason": "route_unavailable"})
    elif run.route is None or run.lookup is not None:
        _request_navigation_route(run, fix)
        update = nav.static_update(fix, run.target).model_copy(update={"paused_reason": None})
        loading = True
    else:
        update = nav.progress(run.route, fix)
        if run.arrival_declined:
            if update.arrived:
                update = nav.static_update(fix, run.target)
            else:
                run.arrival_declined = False
        if update.off_route and count_off_route:
            run.off_route_fixes += 1
            if run.off_route_fixes >= 2:
                _request_navigation_route(run, fix)
                loading = True

    if loading or not update.off_route:
        run.off_route_fixes = 0
    correction = None
    if settings.NAV_WRONG_WAY and run.direction:
        if loading or update.paused_reason or update.arrived or nav.degraded_accuracy(fix):
            run.direction.pause()
        else:
            correction = run.direction.update(fix, None if update.off_route else update.remaining_m)
            if correction:
                incident_log("navigation_direction", place_id=run.target.id, direction=correction)
    await _publish_navigation(run, fix, update, loading=loading, correction=correction)


async def find_help_places(exclude_current: bool = False) -> list[tuple[Facility, float]]:
    fix = current_gps()
    if not fix:
        return []
    try:
        from server.services.facilities import nearest
    except ModuleNotFoundError:
        return []
    found = nearest(fix.lat, fix.lng, k=6)
    if exclude_current and state.incident and state.incident.nav.target:
        cur = state.incident.nav.target
        building = _building(cur.road_address)  # 같은 건물의 다른 가게도 뺀다 (모의 위치: CU·세븐일레븐이 같은 건물)
        found = [(f, d) for f, d in found if f.id != cur.id and _building(f.road_address) != building]
    return found[:3]


def _building(road_address: str) -> str:
    return road_address.split(",")[0].strip()


async def start_navigation(place_id: str | None, announce_intro: bool = True) -> NavUpdate | None:
    global _navigation
    from server.services.facilities import load_facilities, nearest

    incident_log("navigation_requested", place_id=place_id)
    inc = state.incident
    fix = current_gps()
    if inc is None or fix is None:
        return None
    if place_id is None:
        places = nearest(fix.lat, fix.lng, k=1)
        target = places[0][0] if places else None
    else:
        target = next((facility for facility in load_facilities()
                       if facility.id == place_id and facility.operating is not False), None)
    if target is None:
        return None

    old_run = _navigation
    if old_run and _current_navigation(old_run):
        if old_run.lookup:
            old_run.lookup.cancel()
        for speech in old_run.speech:
            speech.cancel()

    switching = inc.nav.target is not None and inc.nav.target.id != target.id
    run = _Navigation(inc, target, skip_first_voice_step=not announce_intro)
    _navigation = run
    inc.nav.target = target
    inc.nav.last = None
    inc.nav.status = "paused"
    if inc.pending_question in ("nav_consent", "arrival_confirm"):
        inc.pending_question = None

    update = nav.static_update(fix, target)
    usable_fix = nav.usable_fix(fix)
    loading = usable_fix and settings.NAV_MODE != "static"
    if not usable_fix:
        update.paused_reason = "low_accuracy"
    elif loading:
        update.paused_reason = None
        _request_navigation_route(run, fix)

    if settings.DEMO_LANG == "en":
        intro = f"I switched your destination to {target.name}." if switching else f"Your destination is {target.name}."
        if usable_fix:
            intro += f" It's about {round(update.remaining_m)} meters away in a straight line."
    else:
        intro = f"새 목적지는 {target.name}이에요." if switching else f"목적지는 {target.name}이에요."
        if usable_fix:
            intro += f" 직선거리로 약 {round(update.remaining_m)}미터예요."
    await _publish_navigation(run, fix, update, loading=loading, intro=intro if announce_intro else "")
    return update


async def confirm_arrival(arrived: bool, got_help: bool | None) -> None:
    inc = state.incident
    run = _navigation
    if not inc or not run or not _current_navigation(run) or inc.nav.status != "arrived_pending_confirm":
        return
    if inc.pending_question == "arrival_confirm":
        inc.pending_question = None
    incident_log("arrival_confirm", place_id=run.target.id, arrived=arrived, got_help=got_help)
    if arrived:
        inc.nav.status = "confirmed"
        _touch_card()
        message = "Arrival confirmed" if settings.DEMO_LANG == "en" else "도착을 확인했어요"
        await hub.hud([run.target.name, message, ""], "info")
    else:
        run.arrival_declined = True
        fix = current_gps()
        if fix:
            await _publish_navigation(run, fix, nav.static_update(fix, run.target))


# ───────────── 카드·역질의 ─────────────
def card_view(incident_id: str, latest: bool = False) -> dict:
    inc = state.incident
    if not inc or inc.incident_id != incident_id:
        return {}
    now = now_ms()
    card = inc.card.model_dump(mode="json")
    loc = current_gps() if latest else inc.card.location
    ages = {
        "location_age_s": round((now - loc.ts) / 1000) if loc else None,
        "capture_age_s": round((now - inc.card.visual.captured_at) / 1000) if inc.card.visual else None,
        "statement_age_s": round((now - inc.card.statement_timestamp) / 1000) if inc.card.statement_timestamp else None,
    }
    if latest and loc:
        card["location"] = loc.model_dump(mode="json")
    return {"card": card, "ages": ages}


_EVIDENCE_KIND_KO = {"building_number": "건물번호", "sign": "간판", "surroundings": "주변 모습"}
_EVIDENCE_KIND_EN = {"building_number": "the building number", "sign": "the sign", "surroundings": "the surroundings"}


async def request_evidence(incident_id: str, kind: str) -> dict:
    inc = state.incident
    if not settings.EVIDENCE_ENABLED or not inc or inc.incident_id != incident_id:
        return {"ok": False, "say": "That hasn't been confirmed yet." if _en() else "그건 아직 확인이 안 됐어요."}
    open_req = next((e for e in inc.evidence if e.status in ("asked_wearer", "capturing")), None)
    if open_req:
        return {"ok": True, "say": "I'm already checking with them." if _en() else "지금 본인한테 확인하고 있어요.",
                "request_id": open_req.request_id}
    kind = kind if kind in ("building_number", "sign", "surroundings") else "surroundings"
    req = EvidenceRequest(request_id=uuid.uuid4().hex[:8], kind=kind, asked_at=now_ms(), status="asked_wearer")
    inc.evidence.append(req)
    inc.pending_question = "evidence_consent"
    incident_log("evidence_requested", kind=kind, request_id=req.request_id)
    _spawn(_evidence_flow_ask(inc, req), "evidence_ask")
    _spawn(_evidence_expire(inc, req), "evidence_expire")
    return {"ok": True, "say": "Hold on, I'll check with them." if _en() else "잠깐만요, 본인한테 확인해 볼게요.",
            "request_id": req.request_id}


async def _evidence_flow_ask(inc: Incident, req: EvidenceRequest) -> None:
    en = _en()
    what = (_EVIDENCE_KIND_EN if en else _EVIDENCE_KIND_KO)[req.kind]
    await hub.hud(["Caller asks" if en else "전화 상대 질문", f"{what} 확인" if not en else f"About {what}"[:16],
                   "OK to take photo?" if en else "찍어도 될까요?"], "warn")
    # 되돌아가기·위협 대상 촬영 요구 금지
    _spawn(_evidence_reask(inc, req), "evidence_reask")
    await announce(f"The person on the call is asking about {what}. If it's safe, may I take one photo of what you see now?"
                   if en else f"전화 상대가 {what}를 묻고 있어요. 안전하다면 지금 보이는 쪽을 한 번 찍어도 될까요?",
                   priority="INTERRUPT")


EVIDENCE_REASK_S = 10.0


async def _evidence_reask(inc: Incident, req: EvidenceRequest) -> None:
    await asyncio.sleep(EVIDENCE_REASK_S)
    if state.incident is inc and req.status == "asked_wearer":
        incident_log("evidence_reask", request_id=req.request_id)
        await announce("If it's okay to take the photo, please say yes." if _en()
                       else "찍어도 되면 '응'이라고 말해 주세요.")


async def _evidence_expire(inc: Incident, req: EvidenceRequest) -> None:
    await asyncio.sleep(EVIDENCE_TIMEOUT_S)
    if state.incident is not inc or req.status != "asked_wearer":
        return
    req.status = "expired"
    if inc.pending_question == "evidence_consent":
        inc.pending_question = None
    incident_log("evidence_expired", request_id=req.request_id)
    await _reply_evidence(inc, req, "It can't be confirmed right now." if _en() else "지금은 확인이 안 돼요.")


async def answer_evidence_request(consent: bool) -> dict:
    inc = state.incident
    pending = next((e for e in reversed(inc.evidence) if e.status == "asked_wearer"), None) if inc else None
    if not pending:
        return {"ok": False, "say": "There's nothing to check right now." if _en() else "지금 확인할 요청이 없어요."}
    if inc.pending_question == "evidence_consent":
        inc.pending_question = None
    incident_log("evidence_answer", consent=consent, request_id=pending.request_id)
    if not consent:
        pending.status = "declined"
        await hub.hud(["", "", ""], "info")
        _spawn(_reply_evidence(inc, pending, "They said it's hard to check right now." if _en()
                               else "본인이 지금은 확인하기 어렵대요."), "evidence_declined")
        return {"ok": True, "say": "Okay, don't push yourself." if _en() else "알겠어요. 무리하지 마세요."}
    pending.status = "capturing"
    pending.observation_request_id = uuid.uuid4().hex[:8]
    sent = await _send_capture({"type": "capture", "request_id": pending.observation_request_id,
                                        "purpose": "evidence"})
    incident_log("capture", request_id=pending.observation_request_id, purpose="evidence", sent=sent)
    await hub.hud(["Taking photo" if _en() else "촬영 중", "", ""], "info")
    _spawn(_evidence_capture_timeout(inc, pending), "evidence_capture_timeout")
    return {"ok": True, "say": "Thanks. I'll take a photo of what's in front of you." if _en()
            else "고마워요. 지금 보이는 쪽을 찍을게요."}


async def _evidence_capture_timeout(inc: Incident, req: EvidenceRequest) -> None:
    await asyncio.sleep(EVIDENCE_CAPTURE_TIMEOUT_S)
    if state.incident is inc and req.status == "capturing":
        await _on_capture_failed(req.observation_request_id or "", "timeout")


async def _finish_evidence(inc: Incident, req: EvidenceRequest, obs) -> None:
    if req.status != "capturing":
        return
    sentence = _observed_sentence(obs)
    req.status = "answered" if obs.readable and obs.texts else "failed"
    incident_log("evidence_done", request_id=req.request_id, status=req.status, said=sentence,
                 round_trip_ms=now_ms() - req.asked_at)
    req.card_version = inc.card.session_version
    await _reply_evidence(inc, req, sentence)
    await announce("Thanks. I passed it on to the call." if _en() else "고마워요. 전화 상대에게 전했어요.")


async def _reply_evidence(inc: Incident, req: EvidenceRequest, text: str) -> None:
    """역질의 결과를 B에게 전하고, 무엇을 언제 실제로 전했는지 기록한다 (상황판이 정직하게 표시)."""
    req.reply_text = clip_utf8(text)
    sent = await tell_agent_b(inc.incident_id, req.reply_text)
    if sent:
        req.reply_sent_at = now_ms()
    incident_log("evidence_reply", request_id=req.request_id, text=req.reply_text, sent=bool(sent),
                 card_version=req.card_version)


# ───────────── 말하기 ─────────────
async def announce(text: str, priority: str = "APPEND") -> None:
    """에이전트 A에게 말하게 한다 (speak, 512바이트)."""
    text = clip_utf8(text)
    incident_log("announce", text=text)
    if not state.agent_a_id:
        log.info("announce (A 없음): %s", text)
        return
    try:
        from server.services import agora_agents
        await agora_agents.speak(state.agent_a_id, text, priority=priority)
    except ModuleNotFoundError:
        log.info("announce (agora_agents 없음): %s", text)
    except Exception:
        log.exception("announce failed")


async def tell_agent_b(incident_id: str, text: str) -> bool:
    inc = state.incident
    text = clip_utf8(text)
    incident_log("tell_agent_b", text=text)
    if not inc or inc.incident_id != incident_id or not inc.call.agent_b_id:
        log.info("tell_agent_b (B 없음): %s", text)
        return False
    try:
        from server.services import agora_agents
        await agora_agents.speak(inc.call.agent_b_id, text, priority="APPEND")
        return True
    except ModuleNotFoundError:
        log.info("tell_agent_b (agora_agents 없음): %s", text)
    except Exception:
        log.exception("tell_agent_b failed")
    return False


async def register_agent_a(agent_id: str, channel: str, agent_uid: str) -> None:
    """whip 모드: 주최 레시피 서버가 띄운 에이전트 A를 등록한다."""
    state.agent_a_id, state.agent_a_channel, state.agent_a_uid = agent_id, channel, agent_uid
    incident_log("agent_a_registered", agent_id=agent_id, channel=channel)


async def reset_incident() -> dict:
    """리허설용 초기화 (POST /api/reset). 인시던트 순번(seq)은 유지 → 다음은 DEMO-00(n+1)."""
    global _navigation
    inc = state.incident
    for t in list(_tasks):
        t.cancel()
    run = _navigation
    if run:
        if run.lookup:
            run.lookup.cancel()
        for t in list(run.speech):
            t.cancel()
    _navigation = None
    _auto.update(incident=None, task=None, state=None, deadline=None)
    demo["gps_override"] = False
    if inc:
        incident_log("reset", call_status=inc.call.status, nav=inc.nav.status)
    state.incident = None
    await hub.hud(["SIGHT SOS", "Standing by" if _en() else "대기 중", ""])
    return {"ok": True, "closed": inc.incident_id if inc else None, "next_seq": state.seq + 1}


def status_summary() -> dict:
    inc = state.incident
    if not inc:
        return {"incident": None, "say": "아직 SOS가 시작되지 않았어요."}
    last = inc.nav.last
    return {
        "incident": inc.incident_id,
        "capture": inc.capture_status,
        "call": inc.call.status,
        "nav": inc.nav.status,
        "next_instruction": last.next_instruction if last else None,
        "remaining_m": last.remaining_m if last else None,
        "destination": inc.nav.target.name if inc.nav.target else None,
        "pending_question": inc.pending_question,
        "auto_call": _auto_status(),
        "call_summary": _call_one_liner(inc),
        "dispatch": bool(inc.call.dispatch_ack_at),
    }
