"""lead 골격(L1–L3) 확인: 앱 기동, 상태, 에이전트 A 등록, 레시피 프록시, 최소 흐름."""
import json

from fastapi.testclient import TestClient

from server import app as app_mod
from server.config import settings
from server.core import flow
from server.core.state import state


def client() -> TestClient:
    return TestClient(app_mod.app, client=("127.0.0.1", 50000))  # 로컬 상황판과 같은 위치


def test_healthz_and_state_have_no_secrets():
    with client() as c:
        assert c.get("/healthz").json() == {"ok": True}
        body = c.get("/api/state").text
    for secret in (settings.OPENAI_API_KEY, settings.AGORA_APP_CERTIFICATE, settings.KAT_API_KEY, settings.TOOL_SECRET):
        if secret:
            assert secret not in body


def test_register_agent_a_checks_token(monkeypatch):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "t0k")
    with client() as c:
        bad = c.post("/api/agent-a/register", json={"agent_id": "A1", "channel": "ch", "agent_uid": "agent-x"})
        assert bad.status_code == 401
        ok = c.post("/api/agent-a/register", headers={"X-Glasses-Token": "t0k"},
                    json={"agent_id": "A1", "channel": "ch", "agent_uid": "agent-x"})
        assert ok.json() == {"ok": True}
    assert (state.agent_a_id, state.agent_a_channel, state.agent_a_uid) == ("A1", "ch", "agent-x")


def test_voice_proxy_502_when_recipe_down(monkeypatch):
    monkeypatch.setattr(settings, "RECIPE_SERVER_URL", "http://127.0.0.1:9")
    with client() as c:
        r = c.post("/voice/sessions")
    assert r.status_code == 502 and r.json()["error"] == "RECIPE_SERVER_UNAVAILABLE"


async def test_sos_creates_one_incident_and_mock_gps(monkeypatch):
    monkeypatch.setattr(settings, "GPS_MODE", "mock")
    monkeypatch.setattr(settings, "MOCK_LAT", 37.50685148)
    monkeypatch.setattr(settings, "MOCK_LNG", 127.05979309)
    inc = await flow.start_sos("누가 따라오는 것 같아요", "voice")
    again = await flow.start_sos("다시", "voice")
    assert inc.incident_id == "DEMO-001" and again is inc
    assert inc.card.location.source == "simulated_gps"
    assert inc.card.injury_status == inc.card.inside_store == inc.card.threat_verified == "미확인"


async def test_call_needs_consent_and_status_mirrors_card():
    await flow.start_sos(None, "key")
    assert (await flow.request_call(False)).status == "none"
    assert (await flow.request_call(True)).status == "requested"
    v = state.incident.card.session_version
    await flow.on_call_status("CA1", "in-progress")
    assert state.incident.card.call_status == "in-progress" and state.incident.card.session_version == v + 1


async def test_evidence_loop_minimal():
    inc = await flow.start_sos(None, "key")
    r = await flow.request_evidence(inc.incident_id, "building_number")
    assert r["ok"] and state.incident.pending_question == "evidence_consent"
    a = await flow.answer_evidence_request(True)
    assert a["ok"] and state.incident.evidence[-1].status == "capturing"


def test_card_view_has_ages():
    import asyncio
    inc = asyncio.run(flow.start_sos("테스트", "voice"))
    view = flow.card_view(inc.incident_id)
    assert view["card"]["incident_id"] == inc.incident_id and "statement_age_s" in view["ages"]
    assert flow.card_view("DEMO-999") == {}


def test_announce_clips_to_512_bytes():
    assert len(flow.clip_utf8("가" * 400).encode()) <= 512
    json.dumps(flow.status_summary(), ensure_ascii=False)


def test_tts_voice_and_instructions_per_role(monkeypatch):
    assert settings.tts_voice("a") == settings.AGENT_A_TTS_VOICE and settings.tts_voice("b") == settings.AGENT_B_TTS_VOICE
    monkeypatch.setattr(settings, "DEMO_LANG", "ko")
    assert "한국어" in settings.tts_instructions("a") and "전화" in settings.tts_instructions("b")
    monkeypatch.setattr(settings, "DEMO_LANG", "en")
    assert "phone" in settings.tts_instructions("b") and "한국어" not in settings.tts_instructions("a")


async def test_find_help_places_excludes_same_building(monkeypatch):
    import sys, types
    from server.core.models import Facility
    fac = lambda i, name, addr, lat: Facility(id=i, name=name, road_address=addr, lat=lat, lng=127.0598, source="t")
    cu = fac("cu", "CU 대치메트로칸점", "서울특별시 강남구 테헤란로88길 10, 110호", 37.5069)
    seven = fac("7", "세븐일레븐 메트로칸점", "서울특별시 강남구 테헤란로88길 10, 신안메트로칸", 37.5069)
    other = fac("o", "세븐일레븐 대치으뜸점", "서울특별시 강남구 삼성로76길 16", 37.5095)
    mod = types.ModuleType("server.services.facilities")
    mod.nearest = lambda lat, lng, k=3: [(cu, 12.0), (seven, 12.0), (other, 311.0)]
    monkeypatch.setitem(sys.modules, "server.services.facilities", mod)
    monkeypatch.setattr(settings, "GPS_MODE", "mock")
    monkeypatch.setattr(settings, "MOCK_LAT", 37.50685148)
    monkeypatch.setattr(settings, "MOCK_LNG", 127.05979309)
    inc = await flow.start_sos(None, "key")
    inc.nav.target = cu
    assert [f.id for f, _ in await flow.find_help_places(True)] == ["o"]
    assert [f.id for f, _ in await flow.find_help_places(False)] == ["cu", "7", "o"]
