"""core.flow — 모든 흐름의 단일 진입점 (docs/03_CONTRACTS.md §7 L). 카드는 여기서만 바뀐다.

지금은 최소판(L3): 모든 시그니처가 동작하고 안전한 기본값과 로그를 남긴다.
완성(L4 흐름, L5 역질의)은 lead가 docs/briefs/L-lead.md 2단계대로 채운다.
다른 레인은 이 함수들만 부른다.
"""
import asyncio
import json
import logging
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


# ───────────── 안경 ─────────────
async def on_glasses_message(msg: dict) -> None:
    t = msg.get("type")
    if t == "hello":
        state.glasses_connected = True
        await hub.send_glasses_json({"type": "hello_ack", "incident_id": state.incident.incident_id if state.incident else None})
        await hub.hud(["SIGHT SOS", "대기 중", ""])
        # L4: GLASSES_AUDIO가 bridge|browser면 agora_agents.start_agent_a()
    elif t == "gps":
        try:
            await on_gps(GpsFix(lat=float(msg["lat"]), lng=float(msg["lng"]), accuracy_m=msg.get("accuracy_m"),
                                ts=int(msg.get("ts") or now_ms()), source="live_gps"))
        except (KeyError, TypeError, ValueError):
            log.warning("bad gps message")
    elif t == "sos":
        await start_sos(None, "key")
    elif t == "capture_done":
        if not msg.get("ok", True) and state.incident:
            state.incident.capture_status = "failed"
            incident_log("capture_failed", error=msg.get("error"))
    elif t == "log":
        log.info("glasses: %s", str(msg.get("msg"))[:200])


async def start_sos(statement: str | None, trigger: str) -> Incident:
    async with state.lock:
        if state.incident:  # 진행 중이면 그대로 (중복 생성 금지)
            return state.incident
        state.seq += 1
        ts = now_ms()
        iid = f"DEMO-{state.seq:03d}"
        stmt = (statement or "").strip()[:60] or None  # L4: card.sanitize 적용
        card = SituationCard(incident_id=iid, created_at=ts, updated_at=ts, location=current_gps(),
                             user_statement=stmt, statement_timestamp=ts if stmt else None)
        mode = settings.PHONE_MODE if settings.PHONE_MODE in ("agora_bridge", "browser") else "agora_bridge"
        req = uuid.uuid4().hex[:8]
        state.incident = Incident(incident_id=iid, seq=state.seq, started_at=ts,
                                  trigger=trigger if trigger in ("voice", "key", "manual") else "manual",
                                  capture_request_id=req, card=card, call=CallState(mode=mode))
    incident_log("sos", trigger=trigger, statement=stmt)
    await hub.hud(["SOS 시작", "사진·위치 확인 중", ""], "warn")
    await hub.send_glasses_json({"type": "capture", "request_id": req, "purpose": "initial"})
    # L4: 15초 안에 사진이 없으면 시각 정보 없이 진행
    return state.incident


async def on_gps(fix: GpsFix) -> None:
    state.last_gps = fix
    run = _navigation
    if run and _current_navigation(run) and run.incident.nav.status != "confirmed":
        await _advance_navigation(run, current_gps() or fix)


async def on_photo(request_id: str, path: str, captured_at: int, source: str) -> None:
    inc = state.incident
    if inc:
        inc.capture_status = "received"
    incident_log("photo", request_id=request_id, path=path, captured_at=captured_at, source=source)
    # L4: vlm.analyze_photo → card.apply_observation → _touch_card → announce("…전화 걸까요?") / purpose=evidence면 L5


# ───────────── 전화 ─────────────
async def request_call(consent: bool) -> CallState:
    inc = state.incident
    if not inc:
        return CallState(mode="agora_bridge")
    if not consent:
        return inc.call
    if inc.call.status in ("none", "failed", "busy", "no-answer", "canceled", "rejected"):
        inc.call.status = "requested"
        inc.call.updated_at = now_ms()
        _touch_card()
        incident_log("call_requested")
        # L4: phone_call.place_call(inc) + 길안내 제안
    return inc.call


async def on_call_status(call_id: str, status: str, hangup_cause: str | None = None) -> None:
    inc = state.incident
    if not inc:
        return
    allowed = {"queued", "initiated", "ringing", "in-progress", "completed", "busy", "no-answer", "failed", "canceled", "rejected"}
    if status in allowed:
        inc.call.status = status  # type: ignore[assignment]
    inc.call.call_id = inc.call.call_id or call_id
    inc.call.hangup_cause = hangup_cause
    inc.call.updated_at = now_ms()
    _touch_card()
    incident_log("call_status", call_id=call_id, status=status, hangup_cause=hangup_cause)
    # L4: in-progress → announce("전화가 연결됐어요"), 실패류 → announce("전화 연결에 실패했어요"), HUD 한 줄


# ───────────── 길안내 ─────────────
@dataclass(slots=True)
class _Navigation:
    incident: Incident
    target: Facility
    route: tmap.Route | None = None
    lookup: asyncio.Task[None] | None = None
    route_unavailable: bool = False
    off_route_fixes: int = 0
    last_guidance: NavUpdate | None = None
    arrival_declined: bool = False
    speech: set[asyncio.Task[None]] = field(default_factory=set)


_navigation: _Navigation | None = None


def _current_navigation(run: _Navigation) -> bool:
    return _navigation is run and state.incident is run.incident


def _usable_nav_fix(fix: GpsFix) -> bool:
    return (-90 <= fix.lat <= 90 and -180 <= fix.lng <= 180
            and (fix.accuracy_m is None or 0 <= fix.accuracy_m <= nav.MAX_ACCURACY_M))


def _announce_navigation(run: _Navigation, text: str, *, during_status: str | None) -> None:
    async def speak() -> None:
        status = run.incident.nav.status
        if _current_navigation(run) and status != "confirmed" and during_status in (None, status):
            await announce(text)

    task = asyncio.create_task(speak())
    run.speech.add(task)
    task.add_done_callback(run.speech.discard)


async def _publish_navigation(
    run: _Navigation, fix: GpsFix, update: NavUpdate, *, loading: bool = False, intro: str = "",
) -> None:
    if not _current_navigation(run) or run.incident.nav.status == "confirmed":
        return

    inc = run.incident
    previous = inc.nav.last
    previous_status = inc.nav.status
    lang = settings.DEMO_LANG
    en = lang == "en"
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
        speech = nav.speak_line(run.last_guidance, update, lang)
        run.last_guidance = update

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
    status = inc.nav.status
    level = "warn" if inc.nav.status == "paused" and not loading else "nav"
    await hub.hud(lines, level)
    if _current_navigation(run) and (intro or speech):
        _announce_navigation(run, " ".join(part for part in (intro, speech) if part),
                             during_status=None if intro else status)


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

    run.route = route
    run.route_unavailable = route is None
    run.last_guidance = None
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
    if not _usable_nav_fix(fix):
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
    await _publish_navigation(run, fix, update, loading=loading)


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


async def start_navigation(place_id: str | None) -> NavUpdate | None:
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
    run = _Navigation(inc, target)
    _navigation = run
    inc.nav.target = target
    inc.nav.last = None
    inc.nav.status = "paused"
    if inc.pending_question in ("nav_consent", "arrival_confirm"):
        inc.pending_question = None

    update = nav.static_update(fix, target)
    usable_fix = _usable_nav_fix(fix)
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
    await _publish_navigation(run, fix, update, loading=loading, intro=intro)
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


async def request_evidence(incident_id: str, kind: str) -> dict:
    inc = state.incident
    if not settings.EVIDENCE_ENABLED or not inc or inc.incident_id != incident_id:
        return {"ok": False, "say": "그건 아직 확인이 안 됐어요."}
    kind = kind if kind in ("building_number", "sign", "surroundings") else "surroundings"
    req = EvidenceRequest(request_id=uuid.uuid4().hex[:8], kind=kind, asked_at=now_ms(), status="asked_wearer")
    inc.evidence.append(req)
    inc.pending_question = "evidence_consent"
    incident_log("evidence_requested", kind=kind, request_id=req.request_id)
    # L5: announce("전화 상대가 …를 묻고 있어요. 안전하다면 지금 보이는 쪽을 한 번 찍어도 될까요?"), 60초 만료
    return {"ok": True, "say": "잠깐만요, 본인한테 확인해 볼게요.", "request_id": req.request_id}


async def answer_evidence_request(consent: bool) -> dict:
    inc = state.incident
    pending = next((e for e in reversed(inc.evidence) if e.status == "asked_wearer"), None) if inc else None
    if not pending:
        return {"ok": False, "say": "지금 확인할 요청이 없어요."}
    pending.status = "capturing" if consent else "declined"
    inc.pending_question = None
    incident_log("evidence_answer", consent=consent, request_id=pending.request_id)
    # L5: 동의 → capture(purpose=evidence), 거절 → tell_agent_b("본인이 지금은 확인하기 어렵대요.")
    return {"ok": True, "say": "고마워요. 지금 보이는 쪽을 찍을게요." if consent else "알겠어요. 무리하지 마세요."}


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


async def tell_agent_b(incident_id: str, text: str) -> None:
    inc = state.incident
    text = clip_utf8(text)
    incident_log("tell_agent_b", text=text)
    if not inc or inc.incident_id != incident_id or not inc.call.agent_b_id:
        log.info("tell_agent_b (B 없음): %s", text)
        return
    try:
        from server.services import agora_agents
        await agora_agents.speak(inc.call.agent_b_id, text, priority="APPEND")
    except ModuleNotFoundError:
        log.info("tell_agent_b (agora_agents 없음): %s", text)
    except Exception:
        log.exception("tell_agent_b failed")


async def register_agent_a(agent_id: str, channel: str, agent_uid: str) -> None:
    """whip 모드: 주최 레시피 서버가 띄운 에이전트 A를 등록한다."""
    state.agent_a_id, state.agent_a_channel, state.agent_a_uid = agent_id, channel, agent_uid
    incident_log("agent_a_registered", agent_id=agent_id, channel=channel)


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
    }
