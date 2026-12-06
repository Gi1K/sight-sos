"""lead L4/L5: SOS(15초 타임아웃)·전화(place_call·상태 알림)·역질의(동의/거절/60초 만료)."""
import asyncio
import sys
import types

import pytest

import server.services

from server.config import settings
from server.core import flow, hub
from server.core.models import CallState
from server.core.state import state


@pytest.fixture
def env(monkeypatch, tmp_path):
    said, told, sent, huds = [], [], [], []

    async def announce(text, priority="APPEND"):
        said.append(text)

    async def tell_b(incident_id, text):
        told.append(text)

    async def send(msg):
        sent.append(msg)
        return True

    async def hud(lines, level="info"):
        huds.append(lines)

    monkeypatch.setattr(flow, "announce", announce)
    monkeypatch.setattr(flow, "tell_agent_b", tell_b)
    monkeypatch.setattr(hub, "send_glasses_json", send)
    monkeypatch.setattr(hub, "hud", hud)
    monkeypatch.setattr(flow, "LOG_DIR", tmp_path)
    monkeypatch.setattr(flow, "_navigation", None)
    monkeypatch.setattr(settings, "GPS_MODE", "mock")
    monkeypatch.setattr(settings, "MOCK_LAT", 37.50685148)
    monkeypatch.setattr(settings, "MOCK_LNG", 127.05979309)
    monkeypatch.setattr(settings, "DEMO_LANG", "ko")
    monkeypatch.setattr(settings, "EVIDENCE_ENABLED", True)
    monkeypatch.setattr(settings, "AUTO_CALL", False)  # .env 값과 무관하게
    monkeypatch.setattr(flow.tmap, "reverse_geocode", None, raising=False)
    monkeypatch.setattr(state, "incident", None)
    yield types.SimpleNamespace(said=said, told=told, sent=sent, huds=huds, tmp=tmp_path)
    for t in list(flow._tasks):
        t.cancel()


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def test_sos_sends_capture_and_times_out_without_photo(env, monkeypatch):
    monkeypatch.setattr(flow, "CAPTURE_TIMEOUT_S", 0.01)
    inc = await flow.start_sos("누가 {따라와} <요>", "voice")
    assert inc.card.user_statement == "누가 따라와 요"
    assert inc.card.estimated_address and inc.card.estimated_address.endswith("부근")
    assert env.sent[0] == {"type": "capture", "request_id": inc.capture_request_id, "purpose": "initial"}
    assert (await flow.start_sos(None, "key")) is inc  # 중복 생성 금지
    await asyncio.sleep(0.05)
    assert inc.capture_status == "failed"
    assert inc.pending_question == "call_consent"
    assert "사진을 받지 못했어요" in env.said[-1]
    assert (env.tmp / f"{inc.incident_id}.jsonl").exists()


async def test_call_needs_consent_then_places_and_offers_nav(env, monkeypatch):
    placed = []

    async def place_call(incident):
        placed.append(incident.incident_id)
        return CallState(mode="agora_bridge", status="queued", call_id="c1", agent_b_id="b1")

    fake = types.SimpleNamespace(place_call=place_call)
    monkeypatch.setitem(sys.modules, "server.services.phone_call", fake)
    monkeypatch.setattr(server.services, "phone_call", fake, raising=False)
    inc = await flow.start_sos(None, "key")
    assert (await flow.request_call(False)).status == "none" and not placed
    call = await flow.request_call(True)
    assert call.status == "requested"
    await _settle()
    assert placed == [inc.incident_id]
    assert inc.call.call_id == "c1" and inc.call.agent_b_id == "b1" and inc.call.status == "queued"
    assert inc.nav.status == "candidates" and inc.pending_question == "nav_consent"
    assert any("안내할까요" in s for s in env.said)
    v = inc.card.session_version
    await flow.request_call(True)  # 진행 중이면 다시 걸지 않는다
    await _settle()
    assert placed == [inc.incident_id]

    await flow.on_call_status("c1", "in-progress")
    assert env.said[-1].startswith("전화가 연결됐어요")
    assert inc.card.call_status == "in-progress" and inc.card.session_version > v
    await flow.on_call_status("c1", "in-progress")  # 같은 상태는 다시 말하지 않음
    assert env.said[-1].startswith("전화가 연결됐어요") and env.said.count(env.said[-1]) == 1
    await flow.on_call_status("c1", "no-answer")
    assert env.said[-1] in ("전화 연결에 실패했어요.", "상대가 모의 신고 전화를 받지 않았어요.")


async def test_call_without_phone_module_fails_honestly(env, monkeypatch):
    monkeypatch.setitem(sys.modules, "server.services.phone_call", None)  # import → ModuleNotFoundError
    monkeypatch.delattr(server.services, "phone_call", raising=False)
    inc = await flow.start_sos(None, "key")
    await flow.request_call(True)
    await _settle()
    assert inc.call.status == "failed" and inc.call.hangup_cause == "phone_module_missing"
    assert "전화 연결에 실패했어요." in env.said


async def test_evidence_consent_sends_capture(env):
    inc = await flow.start_sos(None, "key")
    r = await flow.request_evidence(inc.incident_id, "building_number")
    assert r["ok"] and r["say"] == "잠깐만요, 본인한테 확인해 볼게요."
    await _settle()
    assert "건물번호" in env.said[-1] and "안전하다면" in env.said[-1]
    assert inc.pending_question == "evidence_consent"
    again = await flow.request_evidence(inc.incident_id, "sign")
    assert again["request_id"] == r["request_id"]  # 열린 요청이 있으면 새로 만들지 않음

    ans = await flow.answer_evidence_request(True)
    assert ans["ok"]
    ev = inc.evidence[-1]
    assert ev.status == "capturing" and ev.observation_request_id
    assert env.sent[-1] == {"type": "capture", "request_id": ev.observation_request_id, "purpose": "evidence"}
    assert inc.pending_question is None

    # 사진 판독 결과 → B에게 자연스러운 문장 (ws4 on_photo가 부르는 도우미)
    from server.core.models import OcrText, VisualObservation
    obs = VisualObservation(request_id=ev.observation_request_id, captured_at=1, source="fixture", purpose="evidence",
                            texts=[OcrText(text="테헤란로88길 10", confidence="high")], summary="건물번호",
                            readable=True, model="fake", latency_ms=1)
    await flow._finish_evidence(inc, ev, obs)
    assert ev.status == "answered"
    assert env.told[-1] == "방금 찍은 사진에 테헤란로88길 10 글자가 보였어요."
    assert ev.card_version == inc.card.session_version
    assert ev.reply_text == env.told[-1] and ev.reply_sent_at is None  # 가짜 tell_agent_b는 송신 실패(None)


async def test_evidence_decline_and_expire_and_disabled(env, monkeypatch):
    inc = await flow.start_sos(None, "key")
    await flow.request_evidence(inc.incident_id, "sign")
    await flow.answer_evidence_request(False)
    await _settle()
    assert inc.evidence[-1].status == "declined"
    assert env.told[-1] == "본인이 지금은 확인하기 어렵대요."
    assert inc.evidence[-1].reply_text == "본인이 지금은 확인하기 어렵대요."
    assert (await flow.answer_evidence_request(True))["ok"] is False

    monkeypatch.setattr(flow, "EVIDENCE_TIMEOUT_S", 0.01)
    await flow.request_evidence(inc.incident_id, "surroundings")
    await asyncio.sleep(0.05)
    assert inc.evidence[-1].status == "expired" and inc.pending_question is None
    assert env.told[-1] == "지금은 확인이 안 돼요."

    assert (await flow.request_evidence("DEMO-999", "sign"))["ok"] is False
    monkeypatch.setattr(settings, "EVIDENCE_ENABLED", False)
    r = await flow.request_evidence(inc.incident_id, "sign")
    assert r == {"ok": False, "say": "그건 아직 확인이 안 됐어요."}


async def test_evidence_capture_failure_tells_b(env):
    inc = await flow.start_sos(None, "key")
    await flow.request_evidence(inc.incident_id, "building_number")
    await flow.answer_evidence_request(True)
    ev = inc.evidence[-1]
    await flow.on_glasses_message({"type": "capture_done", "request_id": ev.observation_request_id, "ok": False,
                                   "error": "camera busy"})
    assert ev.status == "failed"
    assert env.told[-1] == "사진으로는 확인이 안 돼요."


async def test_voice_statement_after_key_sos_updates_card(env):
    inc = await flow.start_sos(None, "key")
    v = inc.card.session_version
    assert inc.card.user_statement is None
    again = await flow.start_sos("누가 계속 따라와요", "voice")
    assert again is inc
    assert inc.card.user_statement == "누가 계속 따라와요" and inc.card.statement_timestamp
    assert inc.card.session_version == v + 1
    await flow.start_sos("누가 계속 따라와요", "voice")  # 같은 진술은 버전을 올리지 않음
    assert inc.card.session_version == v + 1
    assert len(env.sent) == 1  # capture는 한 번만


async def test_evidence_reply_sent_at_only_when_speak_succeeds(env, monkeypatch):
    async def tell_ok(incident_id, text):
        env.told.append(text)
        return True

    monkeypatch.setattr(flow, "tell_agent_b", tell_ok)
    inc = await flow.start_sos(None, "key")
    await flow.request_evidence(inc.incident_id, "sign")
    await flow.answer_evidence_request(False)
    await _settle()
    ev = inc.evidence[-1]
    assert ev.reply_text == "본인이 지금은 확인하기 어렵대요." and ev.reply_sent_at


async def test_zero_gps_is_ignored(env):
    await flow.on_glasses_message({"type": "gps", "lat": 0, "lng": 0, "accuracy_m": 5, "ts": 1})
    assert flow.state.last_gps is None
    await flow.on_glasses_message({"type": "gps", "lat": 37.5, "lng": 127.06, "accuracy_m": 5, "ts": 1})
    assert flow.state.last_gps.lat == 37.5


async def test_auto_call_countdown_fires_once_and_can_be_cancelled(env, monkeypatch):
    calls = []

    async def place_call(incident):
        calls.append(incident.incident_id)
        return CallState(mode="agora_bridge", status="queued", call_id="c9")

    fake = types.SimpleNamespace(place_call=place_call)
    monkeypatch.setitem(sys.modules, "server.services.phone_call", fake)
    monkeypatch.setattr(server.services, "phone_call", fake, raising=False)
    monkeypatch.setattr(settings, "AUTO_CALL", True)
    monkeypatch.setattr(settings, "AUTO_CALL_DELAY_S", 2)
    monkeypatch.setattr(flow, "CAPTURE_TIMEOUT_S", 60)

    inc = await flow.start_sos("누가 따라와요", "voice")
    await _settle()
    assert inc.pending_question == "call_consent"
    assert not any("신고 전화를 걸게요" in t for t in env.said)  # 음성으로 끊지 않음
    assert flow.status_summary()["auto_call"]["state"] == "counting"
    assert ["신고 전화 2초 · 취소", "", ""] in env.huds
    await asyncio.sleep(2.3)
    assert calls == [inc.incident_id] and flow._auto_status()["state"] == "fired"
    await flow.request_call(True)  # 음성 동의가 겹쳐도 다시 걸지 않음
    await _settle()
    assert calls == [inc.incident_id]

    await flow.reset_incident()
    inc2 = await flow.start_sos(None, "key")
    await _settle()
    r = await flow.cancel_auto_call()
    assert r["ok"] and inc2.pending_question is None
    assert any("자동 신고 취소됨" in h for h in env.huds)  # 길안내 중이면 3번째 줄
    await asyncio.sleep(2.3)
    assert calls == [inc.incident_id]  # 취소 뒤 발신 없음
    assert (await flow.cancel_auto_call())["ok"] is False


async def test_status_hud_keeps_nav_lines(env, monkeypatch):
    from server.core.models import Facility
    inc = await flow.start_sos(None, "key")
    inc.nav.target = Facility(id="f_00000000", name="세븐일레븐 대치으뜸점", road_address="x", lat=37.5, lng=127.0,
                              source="t")
    inc.nav.status = "active"
    monkeypatch.setattr(hub, "last_hud", {"lines": ["→ 세븐일레븐", "56m 직진", "남은 408m"], "level": "nav"})
    await flow._status_hud(inc, "신고 전화 3초 · 취소")
    assert env.huds[-1] == ["→ 세븐일레븐", "56m 직진", "신고 전화 3초 · 취소"]


async def test_auto_call_wearer_says_now_or_no(env, monkeypatch):
    calls = []

    async def place_call(incident):
        calls.append(1)
        return CallState(mode="agora_bridge", status="queued", call_id="c8")

    fake = types.SimpleNamespace(place_call=place_call)
    monkeypatch.setitem(sys.modules, "server.services.phone_call", fake)
    monkeypatch.setattr(server.services, "phone_call", fake, raising=False)
    monkeypatch.setattr(settings, "AUTO_CALL", True)
    monkeypatch.setattr(settings, "AUTO_CALL_DELAY_S", 2)
    inc = await flow.start_sos(None, "key")
    await flow.request_call(True)  # '지금 걸어'
    await asyncio.sleep(2.3)
    assert calls == [1]
    await flow.reset_incident()
    await flow.start_sos(None, "key")
    await flow.request_call(False)  # '하지 마' = 취소
    await asyncio.sleep(2.3)
    assert calls == [1]


async def test_auto_call_off_keeps_consent_flow(env):
    inc = await flow.start_sos(None, "key")
    await _settle()
    assert flow._auto_status()["state"] is None and inc.pending_question is None


async def test_dispatch_relay_only_from_callee_and_only_when_on(env, monkeypatch):
    turns = [{"role": "assistant", "content": "경찰 출동은 제가 말할 수 없어요."},
             {"role": "user", "content": "출동 못 해요"},
             {"role": "user", "content": "네, 지금 순찰차 보낼게요"}]
    assert flow._dispatch_in(turns[:2]) is None  # B 자신의 말·부정문 제외
    assert flow._dispatch_in(turns) == "네, 지금 순찰차 보낼게요"

    inc = await flow.start_sos(None, "manual")
    monkeypatch.setattr(settings, "DISPATCH_RELAY", False)
    assert (await flow.report_dispatch(inc.incident_id, "출동할게요"))["ok"] is False
    assert inc.call.dispatch_ack_at is None

    monkeypatch.setattr(settings, "DISPATCH_RELAY", True)
    r = await flow.report_dispatch(inc.incident_id, "출동할게요", source="agent_b")
    await _settle()
    assert r["ok"] and inc.call.dispatch_ack_at and inc.call.dispatch_source == "agent_b"
    assert settings.DISPATCH_SAY in env.said
    assert "경찰 출동 중" in env.huds[-1]
    n = len(env.said)
    await flow.report_dispatch(inc.incident_id, "또 출동", source="transcript")  # 한 번만
    await _settle()
    assert len(env.said) == n and inc.call.dispatch_source == "agent_b"
    assert flow.status_summary()["dispatch"] is True


async def test_call_watch_summarizes_and_detects(env, monkeypatch):
    import server.services.agora_agents as aa
    turns = [{"role": "assistant", "content": "해커톤 모의 신고입니다."},
             {"role": "user", "content": "위치가 어디예요?"},
             {"role": "assistant", "content": "테헤란로 88길 10 근처로 보여요."},
             {"role": "user", "content": "알겠습니다 지금 출동할게요"}]

    async def history(agent_id):
        return turns

    monkeypatch.setattr(aa, "history", history)
    monkeypatch.setattr(settings, "DISPATCH_RELAY", True)
    monkeypatch.setattr(flow, "CALL_WATCH_S", 0.01)
    inc = await flow.start_sos(None, "key")
    inc.call.agent_b_id = "b1"
    await flow.on_call_status("c1", "in-progress")
    await asyncio.sleep(0.1)
    assert inc.call.dispatch_source == "transcript" and "출동" in inc.call.dispatch_note
    await flow.on_call_status("c1", "completed")


async def test_evidence_reask_once_after_10s(env, monkeypatch):
    monkeypatch.setattr(flow, "EVIDENCE_REASK_S", 0.01)
    inc = await flow.start_sos(None, "key")
    await flow.request_evidence(inc.incident_id, "building_number")
    await asyncio.sleep(0.05)
    assert env.said.count("찍어도 되면 '응'이라고 말해 주세요.") == 1


async def test_photo_during_evidence_wait_is_used_as_answer(env, monkeypatch):
    from server.core.models import OcrText, VisualObservation
    import server.services.vlm as vlm

    async def analyze(path, request_id, captured_at, source, purpose="initial"):
        return VisualObservation(request_id=request_id, captured_at=captured_at, source="rokid_camera", purpose=purpose,
                                 texts=[OcrText(text="50", confidence="high"),
                                        OcrText(text="테헤란로88길 50", confidence="high")], summary="건물번호 50",
                                 readable=True, model="fake", latency_ms=1)

    monkeypatch.setattr(vlm, "analyze_photo", analyze)
    inc = await flow.start_sos(None, "key")
    inc.capture_status = "analyzed"
    await flow.request_evidence(inc.incident_id, "building_number")
    await flow.on_photo("manual01", "x.jpg", 5, "rokid_camera")
    ev = inc.evidence[-1]
    assert ev.observation_request_id == "manual01" and ev.status == "answered"
    assert inc.pending_question is None
    assert "50" in env.told[-1]


async def test_nav_voice_held_while_waiting_for_answer(env, monkeypatch):
    from server.core.models import Facility
    inc = await flow.start_sos(None, "key")
    inc.pending_question = "evidence_consent"
    target = Facility(id="f_00000000", name="x", road_address="y", lat=37.5, lng=127.0, source="t")
    run = flow._Navigation(inc, target)
    monkeypatch.setattr(flow, "_navigation", run)
    inc.nav.status = "active"
    flow._announce_navigation(run, "다음은 오른쪽이에요", during_status="active", route_id=None)
    await _settle()
    assert "다음은 오른쪽이에요" not in env.said


async def test_key_sos_starts_evacuation_like_voice(env, monkeypatch):
    started = []

    async def start_nav(place_id, announce_intro=True):
        started.append((place_id, announce_intro))

    monkeypatch.setattr(flow, "start_navigation", start_nav)
    inc = await flow.start_sos(None, "key")
    await _settle()
    assert started and started[0][1] is False
    assert any(t.startswith("같이 있을게요. 가장 가까운 안심지킴이집은") for t in env.said)
    started.clear()
    await flow.reset_incident()
    await flow.start_sos("도와줘", "voice")  # 음성 경로는 ws3 도구가 맡는다 (중복 없음)
    await _settle()
    assert not started


async def test_demo_gps_override_say_and_photo(env, monkeypatch):
    seen = []

    async def on_photo(request_id, path, captured_at, source):
        seen.append((request_id, path.endswith("sign_addr.png"), source))

    monkeypatch.setattr(flow, "on_photo", on_photo)
    r = await flow.demo_gps(37.505071, 127.064157, 8)
    assert r["ok"] and flow.state.last_gps.source == "simulated_gps"
    await flow.on_glasses_message({"type": "gps", "lat": 37.6, "lng": 127.1, "accuracy_m": 5, "ts": 1})
    assert flow.state.last_gps.lat == 37.505071  # 실제 GPS 무시
    assert (await flow.demo_gps(0, 0, 5))["ok"] is False
    assert (await flow.demo_say("  다음 모퉁이에서 오른쪽이에요  "))["ok"] and env.said[-1] == "다음 모퉁이에서 오른쪽이에요"
    assert flow.demo_photo("r1", "addr")["ok"] and flow.demo_photo("r2", "x")["ok"] is False
    await _settle()
    assert seen == [("r1", True, "fixture")]
    await flow.reset_incident()
    await flow.on_glasses_message({"type": "gps", "lat": 37.6, "lng": 127.1, "accuracy_m": 5, "ts": 1})
    assert flow.state.last_gps.lat == 37.6  # reset 뒤 실제 GPS 다시 받음


async def test_demo_mode_suppresses_real_capture_until_stop(env, monkeypatch):
    monkeypatch.setattr(flow, "CAPTURE_TIMEOUT_S", 60)
    await flow.demo_gps(37.505071, 127.064157, 8)
    inc = await flow.start_sos(None, "manual")
    assert not any(m.get("type") == "capture" for m in env.sent)  # 실카메라 안 부름
    assert inc.capture_request_id
    await flow.on_glasses_message({"type": "capture_done", "request_id": inc.capture_request_id, "ok": False})
    assert inc.capture_status == "pending"  # 실카메라 실패는 무시
    assert (await flow.demo_stop())["was_on"] is True
    await flow.on_glasses_message({"type": "gps", "lat": 37.6, "lng": 127.1, "accuracy_m": 5, "ts": 1})
    assert flow.state.last_gps.lat == 37.6
    assert flow.state.incident is inc  # 상태 유지
