"""SIGHT SOS 데이터 모델 — docs/03_CONTRACTS.md §3을 그대로 옮긴 것. 바꾸려면 계약부터 (lead)."""
from typing import Literal
from pydantic import BaseModel

class GpsFix(BaseModel):
    lat: float
    lng: float
    accuracy_m: float | None = None
    ts: int                                   # epoch ms (기기 측정 시각)
    source: Literal["live_gps", "simulated_gps"]

class OcrText(BaseModel):
    text: str                                 # 실제로 읽힌 글자 (sanitize 후)
    confidence: Literal["high", "medium", "low"]

class VisualObservation(BaseModel):
    request_id: str
    captured_at: int                          # epoch ms (촬영 직후 기기 시각)
    source: Literal["rokid_camera", "phone_camera", "fixture"]
    purpose: Literal["initial", "evidence"] = "initial"
    texts: list[OcrText] = []                 # 최대 5개
    summary: str                              # "CU 대치메트로칸점 표지" / "판독 불가"
    readable: bool
    model: str
    latency_ms: int

class Facility(BaseModel):
    id: str                                   # "f_" + sha1(점포명+도로명주소)[:8]
    name: str
    road_address: str
    lat: float
    lng: float
    phone: str | None = None
    police: str | None = None
    operating: bool | None = None             # 표준데이터 '운영여부'
    source: str                               # "data.go.kr/15034535"

class RegistryMatch(BaseModel):
    facility_id: str
    name: str
    address: str
    distance_m: float

CallStatus = Literal["none", "requested", "queued", "initiated", "ringing", "in-progress",
                     "completed", "busy", "no-answer", "failed", "canceled", "rejected"]
NavStatus = Literal["none", "candidates", "active", "paused", "arrived_pending_confirm", "confirmed"]

class SituationCard(BaseModel):
    incident_id: str
    demo_mode: bool = True
    session_version: int = 1                  # 카드가 바뀔 때마다 +1
    created_at: int
    updated_at: int
    location: GpsFix | None = None            # 최신 GPS (latitude/longitude/accuracy/timestamp/source)
    estimated_address: str | None = None      # "서울 강남구 테헤란로88길 10 부근" — 근거는 시설 주소
    visual: VisualObservation | None = None   # 가장 최근 관측
    visual_history: list[VisualObservation] = []  # 역질의 추가 관측 포함, 최대 5
    official_registry_match: RegistryMatch | None = None
    user_statement: str | None = None
    statement_timestamp: int | None = None
    injury_status: str = "미확인"
    inside_store: str = "미확인"
    threat_verified: str = "미확인"           # 사용자 진술을 사실로 확정하지 않는다
    store_open_status: str = "미확인"
    destination_place_id: str | None = None
    navigation_status: NavStatus = "none"
    call_status: CallStatus = "none"

class CallState(BaseModel):
    mode: Literal["agora_bridge", "browser"]
    status: CallStatus = "none"
    call_id: str | None = None
    agent_b_id: str | None = None
    hangup_cause: str | None = None
    updated_at: int = 0
    summary: list[str] = []                   # 통화 요약 3줄 (통화 중·종료 때 갱신)
    dispatch_ack_at: int | None = None        # 수신자가 출동을 말한 시각 (DISPATCH_RELAY=1일 때만)
    dispatch_note: str | None = None          # 수신자 말 (정제)
    dispatch_source: Literal["agent_b", "transcript"] | None = None

class NavUpdate(BaseModel):
    facility: Facility
    next_instruction: str | None = None       # TMAP description 기반
    distance_to_next_m: float | None = None
    remaining_m: float
    arrived: bool = False
    off_route: bool = False
    paused_reason: Literal["low_accuracy", "route_unavailable", "static_mode"] | None = None

class NavState(BaseModel):
    status: NavStatus = "none"
    candidates: list[Facility] = []
    target: Facility | None = None
    last: NavUpdate | None = None

class EvidenceRequest(BaseModel):              # 역질의 (핵심)
    request_id: str
    kind: Literal["building_number", "sign", "surroundings"]
    asked_at: int
    status: Literal["asked_wearer", "declined", "capturing", "answered", "failed", "expired"]
    observation_request_id: str | None = None
    card_version: int | None = None           # 이 관측이 카드에 반영된 직후 session_version (CR 12:3x WS7)
    reply_text: str | None = None             # B에게 전한 문장 (정제됨)
    reply_sent_at: int | None = None          # Agora speak 성공 직후 epoch ms, 미송신이면 None

class Incident(BaseModel):
    incident_id: str
    seq: int
    started_at: int
    trigger: Literal["voice", "key", "manual"]
    capture_status: Literal["pending", "received", "analyzed", "failed"] = "pending"
    capture_request_id: str | None = None
    card: SituationCard
    call: CallState
    nav: NavState = NavState()
    evidence: list[EvidenceRequest] = []
    pending_question: Literal["call_consent", "nav_consent", "arrival_confirm", "evidence_consent"] | None = None
