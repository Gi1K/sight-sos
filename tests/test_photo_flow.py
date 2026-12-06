from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from server.core import flow
from server.core.models import CallState, EvidenceRequest, Facility, GpsFix, Incident, SituationCard, VisualObservation
from server.services import vlm

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures"
OUTDOOR_SPEED_LIMIT_PHOTO = "dad14938-1029-4e69-88b8-6daf0cdcbf07"


@pytest.fixture
def photo_flow(monkeypatch):
    ts = 1_767_225_600_000
    fix = GpsFix(lat=37.50685148, lng=127.05979309, accuracy_m=10, ts=ts, source="simulated_gps")
    place = Facility(id="f_cu", name="CU 대치메트로칸점", road_address="서울 강남구 테헤란로88길 10",
                     lat=fix.lat, lng=fix.lng, source="fixture")
    inc = Incident(incident_id="DEMO-001", seq=1, trigger="manual", started_at=ts, capture_request_id="first",
                   card=SituationCard(incident_id="DEMO-001", created_at=ts, updated_at=ts),
                   call=CallState(mode="browser"))
    flow.state.incident = inc
    monkeypatch.setattr(flow.settings, "DEMO_LANG", "ko")
    monkeypatch.setattr(flow, "current_gps", lambda: fix)
    monkeypatch.setattr(flow, "_facilities", lambda: [place])
    monkeypatch.setattr(flow, "incident_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(flow.hub, "hud", AsyncMock())
    monkeypatch.setattr(flow, "announce", AsyncMock())
    monkeypatch.setattr(flow, "tell_agent_b", AsyncMock(return_value=True))

    async def analyze(path, request_id, captured_at, source, purpose):
        assert path == "test.jpg"
        if request_id in ("addr_oblique", "addr_number_hidden"):
            fixed = VisualObservation.model_validate_json(
                (FIXTURES / f"vlm_gpt-6-luna_{request_id}.json").read_text(encoding="utf-8")
            )
            return fixed.model_copy(update={"captured_at": captured_at, "source": source, "purpose": purpose})
        labels = {
            "first": ["CU", "대치메트로칸점"],
            "manual": ["세븐일레븐", "메트로광장점"],
            "road_plus_unclassified_number": ["테헤란로88길", "88"],
            OUTDOOR_SPEED_LIMIT_PHOTO: ["50", "SLEEMARK SPORTS GROUP"],
        }.get(request_id, [])
        return VisualObservation(
            request_id=request_id, captured_at=captured_at, source=source, purpose=purpose,
            texts=[{"text": label, "confidence": "high"} for label in labels],
            summary=" ".join(labels) or "판독 불가", readable=bool(labels), model="fixture", latency_ms=1,
        )

    monkeypatch.setattr(vlm, "analyze_photo", AsyncMock(side_effect=analyze))
    return inc, fix


async def test_initial_photo_answers_once_and_manual_photo_keeps_only_brand(photo_flow):
    inc, fix = photo_flow
    await flow.on_photo("first", "test.jpg", fix.ts + 1, "rokid_camera")
    await flow.on_photo("first", "test.jpg", fix.ts + 1, "rokid_camera")
    assert inc.card.session_version == 2
    assert inc.card.visual.captured_at == fix.ts + 1
    assert inc.card.location == fix
    assert inc.capture_status == "analyzed" and inc.pending_question == "call_consent"
    assert inc.card.official_registry_match.name == "CU 대치메트로칸점"
    flow.announce.assert_awaited_once()
    assert "테스트 신고 전화를 걸까요?" in flow.announce.await_args.args[0]

    inc.pending_question = None
    await flow.on_photo("manual", "test.jpg", fix.ts + 2, "phone_camera")
    assert inc.card.session_version == 3 and inc.pending_question is None
    assert inc.card.official_registry_match is None
    assert [item.text for item in inc.card.visual.texts] == ["세븐일레븐"]
    assert "광장점" not in flow.announce.await_args.args[0]
    assert "전화를 걸까요" not in flow.announce.await_args.args[0]
    assert vlm.analyze_photo.await_count == 2


async def test_late_initial_photo_does_not_repeat_existing_consent_question(photo_flow):
    inc, fix = photo_flow
    inc.capture_status = "failed"
    inc.pending_question = "call_consent"
    await flow.on_photo("first", "test.jpg", fix.ts + 16_000, "rokid_camera")
    assert inc.capture_status == "analyzed" and inc.pending_question == "call_consent"
    assert "CU 대치메트로칸점" in flow.announce.await_args.args[0]
    assert "전화를 걸까요" not in flow.announce.await_args.args[0]


@pytest.mark.parametrize("photo_id, outcome, expected_text", [
    ("addr_oblique", "answered", "건물번호 10"),
    ("addr_number_hidden", "failed", "건물번호를 확인할 수 없어요"),
    ("road_plus_unclassified_number", "failed", "건물번호를 확인할 수 없어요"),
    ("unreadable", "failed", "건물번호를 확인할 수 없어요"),
])
async def test_evidence_reports_only_the_associated_photo(photo_flow, photo_id, outcome, expected_text):
    inc, fix = photo_flow
    evidence = EvidenceRequest(request_id="question", kind="building_number", asked_at=fix.ts,
                               status="capturing", observation_request_id=photo_id)
    inc.evidence.append(evidence)
    await flow.on_photo("manual", "test.jpg", fix.ts + 1, "phone_camera")
    assert evidence.status == "capturing"
    flow.tell_agent_b.assert_not_awaited()

    await flow.on_photo(photo_id, "test.jpg", fix.ts + 2, "rokid_camera")
    await flow.on_photo(photo_id, "test.jpg", fix.ts + 2, "rokid_camera")
    assert inc.card.session_version == 3 and inc.capture_status == "pending"
    assert inc.card.visual.request_id == photo_id and inc.card.visual.purpose == "evidence"
    if photo_id == "addr_number_hidden":
        assert inc.card.visual.readable and inc.card.visual.texts[0].text == "테헤란로88길"
    assert evidence.status == outcome
    assert evidence.card_version == inc.card.session_version
    flow.tell_agent_b.assert_awaited_once()
    incident_id, sentence = flow.tell_agent_b.await_args.args
    assert incident_id == inc.incident_id and "세븐일레븐" not in sentence
    assert expected_text in sentence
    assert "88" not in sentence
    assert evidence.reply_text == sentence and evidence.reply_sent_at is not None


async def test_expired_evidence_upload_does_not_update_card(photo_flow):
    inc, fix = photo_flow
    inc.evidence.append(EvidenceRequest(request_id="question", kind="sign", asked_at=fix.ts,
                                        status="expired", observation_request_id="fresh"))
    await flow.on_photo("fresh", "test.jpg", fix.ts + 1, "rokid_camera")
    assert inc.card.session_version == 1
    vlm.analyze_photo.assert_not_awaited()
    flow.tell_agent_b.assert_not_awaited()


async def test_adopted_outdoor_speed_limit_photo_is_not_a_building_number(photo_flow):
    inc, fix = photo_flow
    evidence = EvidenceRequest(request_id="question", kind="building_number", asked_at=fix.ts, status="asked_wearer")
    inc.evidence.append(evidence)
    inc.pending_question = "evidence_consent"

    await flow.on_photo(OUTDOOR_SPEED_LIMIT_PHOTO, "test.jpg", fix.ts + 1, "rokid_camera")

    assert evidence.observation_request_id == OUTDOOR_SPEED_LIMIT_PHOTO
    assert evidence.status == "failed" and evidence.card_version == inc.card.session_version
    assert inc.pending_question is None and inc.card.visual.readable
    flow.tell_agent_b.assert_awaited_once_with(inc.incident_id, "사진으로는 건물번호를 확인할 수 없어요.")
