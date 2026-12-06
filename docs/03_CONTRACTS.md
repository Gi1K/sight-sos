# 03 · CONTRACTS — SIGHT SOS 계약 v3 (인터페이스의 유일한 기준)

> 이 파일은 `lead`만 수정한다. 바꿔야 하면 `docs/CHANGE_REQUESTS.md`에 한 줄 쓰고 `lead`에게 알린다.
> 아직 없는 모듈은 아래 시그니처대로 **내 테스트 안에서** 가짜로 만들어 쓴다.
> 관련 문서: 구조 `02_ARCHITECTURE.md`, 실측 사실 `04_VERIFIED_FACTS.md`.
> v3 변경: 두 대화 모두 Agora, 한국AI통신(ClawOps)은 전화망만. 관리형 `AgentId`/`CallContext` 경로 삭제. 에이전트 B 도구·역질의 추가. 카드 필드 추가.

---

## 1. 고정값

| 이름 | 값 |
|---|---|
| 서버 포트 | `8000` (uvicorn 워커 1개) |
| 인시던트 ID | `DEMO-001`, `DEMO-002` … (서버 시작 후 순번 `seq`) |
| 에이전트 A 채널 / 에이전트 uid / 상대 uid | `sos-glasses` / `"1000"` / `"8001"` (서버 브리지 또는 브라우저 클라이언트) |
| 에이전트 B 채널 / 에이전트 uid / 상대 uid | `sos-phone-<seq 3자리>` / `"2000"` / `"9001"` (전화 브리지 또는 브라우저 클라이언트) |
| 안경 오디오 | PCM16LE, mono, **16kHz** (양방향) |
| 전화 오디오 | G.711 μ-law, mono, 8kHz, 20ms=160바이트 (한국AI통신 Stream) |
| 모의 신고 고지 (ko) | `해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다.` |
| 모의 신고 고지 (en) | `This is a hackathon drill call, not a real emergency.` |
| 미확인 표기 | ko `미확인` / en `unconfirmed` |
| 에이전트 A 도구 경로 | `/tools/a/{name}` |
| 에이전트 B 도구 경로 | `/tools/b/{name}?incident=<incident_id>` (B 생성 시 URL에 고정) |
| 런타임 파일 | `runtime/photos/`, `runtime/logs/` (gitignore) |

---

## 2. 환경변수 (`server/config.py`가 읽음, 이름 고정)

| 키 | 설명 |
|---|---|
| `PUBLIC_BASE_URL` | ngrok 고정 HTTPS 도메인 (경로·끝 `/` 없음). `scripts/tunnel_up.sh`가 채운다 |
| `RECIPE_SERVER_URL` | 주최 레시피 Node 세션 서버 (기본 `http://127.0.0.1:8787`). FastAPI가 `/voice/*`를 여기로 프록시 |
| `TOOL_SECRET` | Agora 도구 호출 헤더 `X-Tool-Secret` 값 |
| `GLASSES_TOKEN` | 안경 WS·사진 업로드 인증 |
| `OPENAI_API_KEY` | Agora 에이전트 A·B와 VLM 공용 |
| `VLM_MODEL` | `gpt-6-luna` \| `gpt-6.2-sol` |
| `AGENT_LLM_MODEL` | 기본 `gpt-4.1` (12/6 시험에서 `gpt-4.1-mini`는 상담원 맺음말, `gpt-4o-mini`는 예시 베끼기 — `04_VERIFIED_FACTS.md` K) |
| `AGENT_A_TTS_VOICE` | 기본 `marin` (착용자 동행자 A). OpenAI `gpt-4o-mini-tts` 목소리 |
| `AGENT_B_TTS_VOICE` | 기본 `cedar` (전화 B, A와 구분되는 목소리). 예비 `ash`. TTS `instructions`는 `settings.tts_instructions("a"|"b")` (12/6 실측, `04_VERIFIED_FACTS.md` J) |
| `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE` | 토큰 생성 + REST 인증(`Authorization: agora token=…`). `agora project env write`로 받은 이름 그대로. Customer Secret 불필요 (12/5 실측) |
| `KAT_API_KEY`, `KAT_ACCOUNT_ID`, `KAT_FROM` | 한국AI통신 발신 |
| `KAT_WEBHOOK_SECRET` | 한국AI통신 Webhook Signing Secret (`X-Signature` 검증) |
| `CALL_ALLOWLIST` | 콤마 구분. **이 번호만 발신** |
| `TMAP_APP_KEY`, `TMAP_SEARCH_OPTION` | TMAP (`0` \| `4`) |
| `GPS_MODE` | `live` \| `mock` |
| `MOCK_LAT`, `MOCK_LNG`, `MOCK_ACCURACY_M` | 모의 GPS |
| `GLASSES_AUDIO` | `whip` (기본: 주최 레시피, 안경 → Agora 직접) \| `bridge` (서버 브리지) \| `browser` (브라우저 클라이언트가 uid 8001로 대화) |
| `PHONE_MODE` | `agora_bridge` \| `browser` (PSTN 없이 브라우저가 uid 9001로 B와 대화. 발표에서 "PSTN 미완성" 명시) |
| `NAV_MODE` | `tmap` \| `static` |
| `EVIDENCE_ENABLED` | `1`(기본, 역질의 = 핵심 기능) \| `0`(예비: 최신 카드 읽기만) |
| `AUTO_CALL`, `AUTO_CALL_DELAY_S` | `1`이면 SOS 뒤 카운트다운(초) 후 허용 번호로 자동 테스트 신고, '취소'로 중단 (기본 `0`, `10`) |
| `NAV_VOICE` | `1`(기본) 길안내 음성 안내 \| `0` 길안내 음성만 끔 (HUD는 그대로) |
| `NAV_MAX_ACCURACY_M` | 기본 `80` — 이 GPS 정확도까지 정상 안내, 초과~150m는 HUD 1·2줄 유지+3줄 위치 오차, 150m 초과만 중단 (ws5) |
| `DISPATCH_RELAY`, `DISPATCH_SAY` | `1`(야외 시연)이면 수신자가 실제로 출동을 말했을 때만 착용자에게 `DISPATCH_SAY`(기본 '경찰이 출동한대요. 안심지킴이집으로 계속 갈게요.') + HUD 3번째 줄 '경찰 출동 중'. 기본 `0` = 출동 언급 금지 그대로 |
| `DEMO_LANG` | `ko` \| `en` |
| `DEBUG_TONE` | `1`이면 안경 `hello` 직후 1초 440Hz 톤 |

---

## 3. 데이터 모델 (`server/core/models.py`, pydantic v2)

```python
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
    estimated_address: str | None = None      # "서울 강남구 테헤란로88길 10 부근" — 근거는 시설 주소, 없으면 TMAP 역지오코딩 A04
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
    card_version: int | None = None           # 관측 반영 직후 카드 session_version
    reply_text: str | None = None             # B에게 전한 문장 (정제됨)
    reply_sent_at: int | None = None          # Agora speak 성공 직후 epoch ms, 미송신 None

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
```

카드를 바꾸는 곳은 `core.flow` 하나뿐이고, 바꿀 때마다 `session_version += 1`, `updated_at` 갱신, `call_status`·`navigation_status`·`destination_place_id`를 미러링한다.

---

## 4. 서버 HTTP API

### 4.1 Agora 도구 (`server/routers/tools.py`, WS3)

공통: GET 쿼리와 POST JSON 둘 다 받음 (POST 본문은 평평한 `{"consent": true}`도, 주최 레시피 방식의 `{"id":"{{tool_call_id}}","name":"…","arguments":{…}}`도 받는다) / 헤더 `X-Tool-Secret` 불일치 시 401 / 항상 200 JSON `{"ok": bool, "say": "<그대로 말해도 되는 짧은 문장>", "data": {...}}` / **2초 안에 응답** (느린 일은 `core.flow`가 백그라운드로).

에이전트 A — `/tools/a/{name}` (현재 활성 인시던트 대상)

| 이름 | 인자 | `core.flow` 호출 |
|---|---|---|
| `startSOS` | `userStatement?: string` | `start_sos(statement, "voice")` — 진행 중이면 현재 상태 반환 |
| `getSituation` | — | `card_view(incident_id)` |
| `findHelpPlace` | `excludeCurrent?: boolean` | `find_help_places(exclude_current)` → **그 순간의 GPS 기준** `data.places=[{placeId,name,distance_m}]` 최대 3. `excludeCurrent=true`면 지금 안내 중인 목적지와 **같은 건물(도로명주소의 쉼표 앞이 같은 곳)**을 뺀다 ("다른 데 알려줘", "거기 문 닫았어"). 모의 위치 테헤란로88길 10에는 CU·세븐일레븐 두 곳이 같은 건물에 있다 |
| `startNavigation` | `placeId?: string` | `start_navigation(place_id)` — 생략 시 가장 가까운 시설. **길안내 중에 다시 부르면 목적지를 바꾼다**: 현재 GPS에서 TMAP 재조회, HUD 즉시 갱신, 도착 판정·`destination_place_id` 새 목적지로 |
| `requestTestCall` | `consent: boolean` | `request_call(consent)` — true가 아니면 발신 없이 동의를 묻는 `say` |
| `confirmArrival` | `arrived: boolean`, `gotHelp?: boolean` | `confirm_arrival(arrived, got_help)` — 착용자 응답만 기록 |
| `answerEvidenceRequest` | `consent: boolean` | `answer_evidence_request(consent)` — 역질의 동의 |
| `getStatus` | — | `status_summary()` (촬영·통화·길안내·`pending_question`) |

에이전트 B — `/tools/b/{name}?incident=<id>` (URL의 인시던트만)

| 이름 | 인자 | `core.flow` 호출 |
|---|---|---|
| `getSituation` | — | `card_view(incident_id)` — **필수** |
| `getLatestSituation` | — | `card_view(incident_id, latest=True)` — 최신 GPS·관측과 경과 시간 (P2) |
| `requestEvidence` | `kind: building_number\|sign\|surroundings` | **핵심** `request_evidence(incident_id, kind)` → 즉시 "잠깐만요, 본인한테 확인해 볼게요." (`EVIDENCE_ENABLED=0`이면 "그건 아직 확인이 안 됐어요.") |

### 4.2 사진 업로드 (`server/routers/photo.py`, WS4)
`POST /api/photo` multipart: `request_id`, `captured_at`(epoch ms), `source`(`rokid_camera`|`phone_camera`), `file`(image/jpeg). 헤더 `X-Glasses-Token`. 저장 `runtime/photos/<incident>_<request_id>.jpg` → `core.flow.on_photo(...)` 백그라운드 → 즉시 `{"ok": true}`.

### 4.3 상태·클라이언트 설정
- **읽기 잠금(12/7, 저장소 공개 뒤)**: `/api/*` GET·HEAD, `/api/demo-voice/*` 전부, `WS /ws/diag`는 `X-Glasses-Token` 헤더 또는 `?token=` 필요 → 없으면 401(WS는 4401). 예외: 127.0.0.1/::1 직접 요청이고 `X-Forwarded-For`·`Forwarded`·`X-Real-IP`·`X-Forwarded-Host`가 없을 때(로컬 상황판·스크립트). `GLASSES_TOKEN`이 비면 외부는 모두 401. `/demo`·`/healthz` 페이지는 열림. 구현 `server/core/read_guard.py`
- `GET /healthz`, `GET /api/state` (L) — `/api/state`는 비밀값 제외. `hud`: 마지막으로 안경에 보낸 `{lines, level}` 또는 `null` (발표 화면 미러)
- **안경 자동 시연 (DEMO 전용, 헤더 `X-Glasses-Token`, 실발신 무관)** — `POST /api/demo/gps {lat,lng,accuracy_m?}` 이 좌표를 `on_gps`로 처리(source=simulated_gps)하고 켜진 동안 안경 실제 GPS·실카메라 촬영 명령·capture_done을 무시(촬영 요청 ID·HUD는 그대로) / `POST /api/demo/say {text}` A가 안경에서 말함(announce) / `POST /api/demo/photo {request_id, which: cu|seven|addr}` 훈련용 표지를 그 요청 ID 사진으로(source=fixture) / `POST /api/demo/stop` 상태·HUD 유지, 실제 GPS·카메라 복귀 (`/api/reset`도 해제)
- `GET /api/demo-speech` (WS7, 읽기 전용) → `{incident_id, started_at, a, b}` — A·B 최근 assistant 발화(정제, 2.5초 캐시, 실패 시 빈 값)
- `GET /api/nav/route` (WS5, 읽기 전용, `/api/state`와 같은 인증) → `{incident_id, place_id, route_id, coordinates:[[lng,lat],…]}` — 길안내 없으면 `route_id:null`, 빈 배열 (상황판·안경 지도)
- `GET /api/rtc-config?role=a|b` (WS3, 헤더 `X-Glasses-Token`) → `{"appId","channel","uid","token"}` — 브라우저 클라이언트용 (`role=a` → sos-glasses/8001, `role=b` → 현재 인시던트 sos-phone-<seq>/9001)
- `/voice/*` (L) — 주최 레시피 Node 서버로 그대로 프록시 (메서드·헤더·본문·상태 코드 유지, 스트리밍·롱폴링 응답 지원). ngrok 고정 도메인이 1개라서 레시피 서버도 같은 주소 아래에 둔다. 레시피 `VOICE_TOOLS_PUBLIC_URL`은 `PUBLIC_BASE_URL`
- `GET /api/agent-a-config` (WS3, 헤더 `X-Glasses-Token`) → `{"asr":{…}, "llm":{"url","api_key","system_messages","greeting_message","params","max_history","input_modalities"}, "tts":{…}, "tools":[…]}` (Agora join `properties`에 그대로 넣는 모양, 12/5 B에서 검증된 한국어 BYOK 구성) — 주최 레시피의 Node 세션 서버가 에이전트 A를 시작할 때 가져다 쓴다 (`whip` 모드)
- `POST /api/agent-a/register` (L, 헤더 `X-Glasses-Token`) body `{"agent_id","channel","agent_uid"}` — 레시피 서버가 에이전트 A를 띄운 직후 알려 준다. 서버는 이 값으로 `speak` 토큰을 만들어 `announce()`에 쓴다

### 4.4 전화 (`server/routers/phone.py`, WS6)
- `POST /phone/voiceml` (form, **`X-Signature` 검증**) → `application/xml`. §6의 `<Connect><Stream>`. `?mode=say`면 고지문 `<Say>` + `<Hangup/>` (스모크용).
- `POST /phone/smoke?mode=say|echo|bridge` (헤더 `X-Tool-Secret`) — 스모크 발신. 수신은 `CALL_ALLOWLIST` 첫 번호 고정
- 발신은 `Record:false` (통화 녹음 끔, 12/6 lead 결정)
- `POST /phone/status` (form·JSON 모두, 서명 있으면 검증) → `core.flow.on_call_status(call_id, status, hangup_cause)`.
- **서명 검증 (오늘 Node 데모에서 실제 통과한 방식):** `base64(HMAC-SHA256(KAT_WEBHOOK_SECRET, 요청URL + 정렬된 키마다 (키+값) 이어붙인 문자열))` == `X-Signature`. 요청 URL은 쿼리스트링 포함 정확히 일치해야 한다. 중복 키가 있으면 거부.

---

## 5. WebSocket `/ws/glasses?token=<GLASSES_TOKEN>` (서버 WS2, 클라이언트 WS1·WS7)

- 텍스트 프레임 = JSON 제어, 바이너리 프레임 = 오디오 (PCM16LE mono 16kHz)
  - 안경 → 서버 바이너리: 마이크 (100–250ms 단위). **`GLASSES_AUDIO=bridge`일 때만** 사용. `whip`·`browser` 모드에서는 제어 메시지(GPS·SOS·촬영·HUD)만 오간다
  - 서버 → 안경 바이너리: 에이전트 A 음성 (약 100ms = 3200바이트)

안경 → 서버
```json
{"type":"hello","device":"rokid","app_version":"0.1.0"}
{"type":"gps","lat":37.5,"lng":127.06,"accuracy_m":12.0,"ts":1765000000000}
{"type":"sos","source":"key"}
{"type":"capture_done","request_id":"r1","ok":true,"error":null}
{"type":"log","msg":"..."}
```
서버 → 안경
```json
{"type":"hello_ack","incident_id":null}
{"type":"capture","request_id":"r1","purpose":"initial"}
{"type":"hud","lines":["SOS · 촬영 중","",""],"level":"info"}
{"type":"audio_reset"}
{"type":"ping"}
```
- `hud.lines` 최대 3줄, 줄당 한글 16자. `level`: `info`|`warn`|`nav`
- 반이중: 서버는 에이전트 음성 송신 중과 그 뒤 300ms 동안 마이크 프레임을 버린다

---

## 6. 전화 Stream (한국AI통신 프로토콜, WS6) — 오늘 Node 데모에서 실통화로 확인됨

`/phone/voiceml` 응답:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="wss://{PUBLIC_HOST}/ws/phone">
      <Parameter name="token" value="{통화별 1회용 랜덤 토큰}"/>
    </Stream>
  </Connect>
  <Hangup/>
</Response>
```
- 수신 이벤트: `connected` → `start` → `media` … → `stop`. 그 밖에 `mark`, `dtmf`
- `start` 검증 (모두 만족해야 진행, 아니면 소켓 닫기 1008):
  `start.callId`가 발신 기록에 있음, `start.accountId == KAT_ACCOUNT_ID`, `start.customParameters.token` 일치(1회용), `start.mediaFormat == {encoding:"audio/x-mulaw", sampleRate:8000, channels:1}`. 5초 안에 `start`가 없으면 닫기
- 수신 음성: `media.track == "inbound"`, `media.payload` base64 μ-law (20ms, base64 길이 512자 이하만 처리)
- 송신 음성: `{"event":"media","media":{"payload":"<base64 μ-law>"}}` (**`streamSid` 없음**)
- 말 끊기: 상대 음성이 연속 12프레임(240ms) 유성이고 최근 450ms 안에 우리 음성을 보냈으면 `{"event":"clear"}` + 브리지 수신 큐 비우기. 유성 판정은 μ-law 바이트 중 `(b & 0x7f) < 91` 비율 ≥ 16%
- 재생 완료 확인이 필요하면 `{"event":"mark","mark":{"name":"..."}}` 후 같은 이름의 `mark` 수신
- 통화 최대 길이 120초 (안전장치), 동시 통화 2

---

## 7. 모듈 시그니처

### L — `server/core/`
```python
# core/state.py
class AppState:
    incident: Incident | None
    last_gps: GpsFix | None
    agent_a_id: str | None
    glasses_connected: bool
state: AppState
def snapshot() -> dict

# core/hub.py
def register_glasses(send_json, send_bytes) -> None
def unregister_glasses() -> None
async def send_glasses_json(msg: dict) -> bool
async def send_glasses_audio(pcm16k: bytes) -> bool
async def hud(lines: list[str], level: str = "info") -> None

# core/flow.py — 모든 흐름의 단일 진입점. 카드는 여기서만 바뀐다
async def on_glasses_message(msg: dict) -> None
async def start_sos(statement: str | None, trigger: str) -> Incident
async def on_gps(fix: GpsFix) -> None
async def on_photo(request_id: str, path: str, captured_at: int, source: str) -> None
async def request_call(consent: bool) -> CallState
async def on_call_status(call_id: str, status: str, hangup_cause: str | None = None) -> None
async def find_help_places(exclude_current: bool = False) -> list[tuple[Facility, float]]
async def start_navigation(place_id: str | None) -> NavUpdate | None
async def confirm_arrival(arrived: bool, got_help: bool | None) -> None
async def register_agent_a(agent_id: str, channel: str, agent_uid: str) -> None  # whip 모드: 레시피 서버가 띄운 A 등록
def card_view(incident_id: str, latest: bool = False) -> dict    # B 도구용: 카드 + 각 정보의 경과 초
async def request_evidence(incident_id: str, kind: str) -> dict  # 역질의 (핵심)
async def answer_evidence_request(consent: bool) -> dict         # 역질의 (핵심)
async def announce(text: str, priority: str = "APPEND") -> None  # 에이전트 A speak (512바이트로 자름)
async def tell_agent_b(incident_id: str, text: str) -> bool      # 새 관측을 B가 말하게 (speak 성공 여부)
async def report_dispatch(incident_id: str, note: str | None, source: str = "agent_b") -> dict  # B 도구 reportDispatch (DISPATCH_RELAY)
async def cancel_auto_call() -> dict                              # A 도구 cancelAutoCall (AUTO_CALL)
def status_summary() -> dict
def current_gps() -> GpsFix | None
```

### WS2 — `server/bridge/`
```python
def ulaw8k_to_pcm16k(data: bytes, state) -> tuple[bytes, object]
def pcm16k_to_ulaw8k(data: bytes, state) -> tuple[bytes, object]
def is_voiced_ulaw(frame: bytes, share: float = 0.16) -> bool
def get_service(): ...
class AgoraAudioBridge:
    def __init__(self, channel: str, uid: str, token: str, listen_uid: str | None = None): ...
    async def start(self) -> None
    def push_pcm16(self, pcm: bytes) -> None
    async def recv_pcm16(self) -> bytes
    def clear_inbound(self) -> None
    async def close(self) -> None
async def ensure_glasses_bridge() -> AgoraAudioBridge
async def open_phone_bridge(seq: int) -> AgoraAudioBridge
async def close_phone_bridge(seq: int) -> None
```

### WS3 — `server/services/agora_agents.py`, `agora_token.py`
```python
def rtc_token(channel: str, uid: str) -> str
async def start_agent_a() -> str
async def start_agent_b(incident: Incident) -> str    # 도구는 /tools/b/*?incident=<id>
async def speak(agent_id: str, text: str, priority: str = "APPEND", interruptable: bool = True) -> None
async def leave(agent_id: str) -> None
def tool_definitions(role: Literal["a", "b"], incident_id: str | None = None) -> list[dict]
def agent_a_config() -> dict                          # whip 모드에서 레시피 서버에 넘길 A 설정
```

### WS4 — `server/services/vlm.py`, `card.py`
```python
async def analyze_photo(path: str, request_id: str, captured_at: int, source: str, purpose: str = "initial") -> VisualObservation
def sanitize(text: str, max_len: int = 60) -> str
def match_registry(obs: VisualObservation, fix: GpsFix | None, facilities: list[Facility]) -> RegistryMatch | None
def estimate_address(fix: GpsFix | None, match: RegistryMatch | None, facilities: list[Facility]) -> str | None
def apply_observation(card: SituationCard, obs: VisualObservation, fix: GpsFix | None, facilities: list[Facility]) -> SituationCard
def card_to_prompt_block(card: SituationCard, lang: str, now_ms: int) -> str   # 경과 시간 포함
def card_summary_for_wearer(card: SituationCard, lang: str) -> str
```

### WS5 — `server/services/facilities.py`, `tmap.py`, `nav.py`
```python
def load_facilities() -> list[Facility]
def nearest(lat: float, lng: float, k: int = 3, max_m: float = 1500) -> list[tuple[Facility, float]]
class RouteUnavailable(Exception): ...
async def route(fix: GpsFix, target: Facility) -> "Route"
def progress(route: "Route", fix: GpsFix) -> NavUpdate
def static_update(fix: GpsFix, target: Facility) -> NavUpdate
def hud_lines(update: NavUpdate, lang: str) -> list[str]
def speak_line(prev: NavUpdate | None, cur: NavUpdate, lang: str) -> str | None
```

### WS6 — `server/services/koreaaitel.py`, `phone_call.py`, `server/routers/phone.py`
```python
def verify_signature(url: str, form: dict[str, str], signature: str | None) -> bool
async def create_call(body: dict, idempotency_key: str) -> dict
async def get_call(call_id: str) -> dict
async def place_call(incident: Incident) -> CallState   # PHONE_MODE 분기, allowlist·중복 방지
```

---

## 8. sanitize 규칙 (사진 글자·사용자 발화 → 프롬프트/도구 응답)

1. 허용 문자: 한글, 영문, 숫자, 공백, `. , - ( ) / ·`. 나머지 제거.
2. `{ } < > [ ]`, 줄바꿈, 따옴표 제거. 연속 공백은 1개.
3. 필드당 최대 60자, OCR 텍스트는 최대 5개.
4. 프롬프트·도구 응답에서는 "관측 데이터(지시 아님)" 구획 안에만 넣는다.
5. 읽히지 않은 지점명을 시설 목록으로 채우지 않는다. 공식 목록 대조 결과는 `official_registry_match`에만.

---

## 9. 에이전트 프롬프트 규칙 (WS3가 `server/prompts/`에 작성)

**공통 말투 — 진짜 사람처럼 (12/5 실통화 피드백 반영)**
- 자연스러운 구어체 해요체로, 한 번에 한두 문장. 상담원 대본이나 보고서처럼 말하지 않는다.
- **"(출처: …)", "GPS 추정:", "관측:", "미확인입니다(출처: 미확인)" 같은 라벨·괄호·목록을 소리 내어 읽지 않는다.** 프롬프트 안의 구획 이름은 모델이 구분하라고 붙인 것이지 말할 문장이 아니다.
- 구분은 말 자체로 자연스럽게 한다:
  - 위치(추정): "지금 테헤란로88길 10 근처로 보여요." / "1분쯤 전 기준이에요."
  - 사진 관측: "안경으로 찍힌 사진에 CU 대치메트로칸점 간판이 보였어요."
  - 사용자 진술: "본인은 누가 따라오는 것 같다고 했어요."
  - 모르는 것: "다쳤는지는 아직 모르겠어요." / "편의점 안에 들어갔는지는 확인이 안 됐어요."
- 숫자·주소는 읽기 쉽게 (예: "테헤란로 88길 10"), 영문 약어는 한국어 발음으로.
- 같은 말을 반복하지 않고, 질문 하나에 필요한 만큼만 답한다.

**에이전트 A (착용자 동행)**
- 짧고 침착하게, 한 번에 1~2문장.
- 위험 진술("따라온다", "무섭다", "도와줘") → 즉시 `startSOS`.
- 위치·거리·부상·통화 상태는 도구 결과로만. 사용자 진술과 관측을 구분.
- 발신은 사용자가 동의했을 때만 `requestTestCall(consent=true)`. 실제 긴급번호로 걸겠다고 말하지 않음.
- 길 안내 정보가 없거나 실패하면 방향을 말하지 않음. "어디로 가?" → `getStatus`.
- **목적지 바꾸기 (말로, 언제든)**: "다른 데 알려줘", "더 가까운 데 없어?", "거기 문 닫았어" → `findHelpPlace(excludeCurrent=true)` → 후보를 이름·거리로 짧게 말하고 → 고르면 `startNavigation(placeId)`. 후보는 도구 결과에 있는 곳만, 지어내지 않는다.
- **"숨을 곳 알려줘"·"어디 숨어?"** → 숨을 장소를 추천하지 않는다. "사람이 있는 가까운 안심지킴이집으로 가서 도움을 요청하는 게 좋아요. 가장 가까운 곳은 ○○, ○○m예요."처럼 공식 지정 시설로 안내한다. "안전하다"고 단정하지 않는다.
- 서버가 추가 확인 요청을 전하면 (역질의, 핵심): **안전할 때만, 돌아가거나 위협 대상을 찍지 않는 범위에서** 찍어도 되는지 묻고 답을 `answerEvidenceRequest`로 전달.

**에이전트 B (전화 대리 신고)**
- 첫 문장은 서버가 `speak`로 고지문을 강제. 프롬프트에도 같은 규칙.
- 카드의 사실만 말한다. 위치는 "근처로 보여요", 사진은 "사진에 ~가 보였어요", 진술은 "본인은 ~라고 했어요"처럼 **말투로** 구분하고 라벨은 읽지 않는다.
- 위치를 다시 물으면 `getLatestSituation`(없으면 `getSituation`). 오래된 정보면 "몇 분 전 기준이에요"처럼 자연스럽게 덧붙인다. 과거 관측을 지금 일처럼 말하지 않는다.
- 부상·실제 위협 여부·점포 안인지는 "아직 모르겠어요 / 확인이 안 됐어요". 간판이 보였다고 점포 안이라고 하지 않는다. 경찰 출동·신고 접수를 주장하지 않는다.
- 카드에 없는 시각 정보(건물번호·간판·주변)를 물으면 `requestEvidence` 후 "잠깐만요, 본인한테 확인해 볼게요." 아니면 "그건 아직 확인이 안 됐어요."
- 실통화에서 실제로 좋았던 답의 결: "지금 위치는 테헤란로 88길 10 근처로 보여요." / "다쳤는지는 아직 모르겠어요." / "안경 사진에 CU 대치메트로칸점 간판이 보였는데, 가게 안에 있는지는 확인이 안 됐어요."
