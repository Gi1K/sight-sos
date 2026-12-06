# 02 · ARCHITECTURE — 두 에이전트가 따로 돌며 협업하는 구조

## 한눈에

```
 착용자(Rokid 안경)                                                  경찰 역할(동의된 테스트 폰)
   │ 음성: Rokid 내장 WHIP                                                 │ 070 → 010 발신 (한국AI통신)
   ▼                                                                       ▼
 Agora 채널 sos-glasses                                       한국AI통신 VoiceML <Connect><Stream>
   에이전트 A (uid 1000)                                                    │ μ-law 8k, 20ms
   │  ▲ 레시피 Node 세션 서버(:8787)가 시작                                  ▼
   │  │ /api/agent-a-config 로 설정 받음               FastAPI /ws/phone ⇄ 코덱 ⇄ 브리지(uid 9001)
   │  │                                                                    ║ Agora Python 서버 SDK
   │  │                                                                    ▼
   │  │                                                    Agora 채널 sos-phone-<seq>
   │  │                                                      에이전트 B (uid 2000)
   │  │                                                                    │
   │ 도구 /tools/a/*        ┌──────────── FastAPI (:8000, 워커 1) ───────────┐   도구 /tools/b/*?incident=<id>
   └───────────────────────▶│  core.flow  ─ 공유 상황 카드 (incident_id)      │◀──────────────────────────┘
      speak (서버 → A) ◀────│  vlm · card · facilities · tmap · nav          │────▶ speak (서버 → B)
                            │  phone_call · agora_agents · bridge             │
   안경 앱 /ws/glasses ────▶│  (제어: GPS·SOS·촬영·HUD)  /api/photo ◀── 사진  │
                            └─────────────────────────────────────────────────┘
                                  ▲ ngrok 고정 도메인 (PUBLIC_BASE_URL)
```

- **에이전트는 2개다.** 둘 다 Agora Conversational AI이고, **채널·프롬프트·도구가 따로**다. 서로 직접 말하지 않는다 (음성이 섞이지 않게 — 기획 v3 요구).
- **협업은 FastAPI의 공유 카드와 서버의 `speak` 중계로만** 한다. 카드를 바꾸는 곳은 `core.flow` 하나다.
- 프로세스: FastAPI(:8000, Python) + 주최 레시피 Node 세션 서버(:8787) + ngrok. 브리지 2개(전화, 예비 안경)는 FastAPI 프로세스 안에서 Agora 서비스 1개를 공유한다.

## 두 에이전트의 상호작용 4가지

| # | 방향 | 무슨 일 | 구현 지점 |
|---|---|---|---|
| ① | A → B | 착용자의 "도와줘"·사진·GPS가 카드에 쌓이고, B가 그 카드로 답한다 | A `startSOS` → flow → 카드 / B `getSituation`, `getLatestSituation` |
| ② | A → B | 착용자 동의 → A `requestTestCall(consent=true)` → 서버가 B를 시작하고 발신. **`AUTO_CALL=1`이면** `startSOS` 뒤 `AUTO_CALL_DELAY_S`초 카운트다운 끝에 자동 발신, 착용자가 “취소”하면 A `cancelAutoCall` | `flow.request_call` → `phone_call.place_call` / `flow.cancel_auto_call` |
| ③ | B → A | 통화 연결·실패를 서버가 A로 알린다 ("전화 연결됐어요") | `/phone/status` → `flow.on_call_status` → `announce` |
| ④ | B → A → B | **역질의 (핵심)**: 상대 "건물번호 보여요?" → B → A → 착용자 → 새 사진 → B가 답 | B `requestEvidence` → `flow.request_evidence` → `announce` → A `answerEvidenceRequest` → 촬영 → 카드 → `tell_agent_b` |

## 시퀀스

**SOS → 관측 → 발신**
```
착용자 "도와줘" ─▶ A ─(startSOS)─▶ flow: 인시던트 생성, 안경에 capture, 가장 가까운 안심지킴이집 길안내 시작
   ─▶ 즉시 A: "같이 있을게요. 가장 가까운 안심지킴이집은 ○○, ○○미터예요. <첫 방향> 신고 전화는 제가 따로 걸게요. 원치 않으면 취소라고 하세요."
   ─▶ HUD: [→ 목적지, 첫 방향, "신고 전화 N초 · 취소"]          (12/6 13:5x 변경: 대피 안내가 먼저)
안경 촬영 ─▶ /api/photo ─▶ flow.on_photo ─▶ vlm ─▶ card.apply_observation ─▶ 카드 v2
AUTO_CALL=1: 카운트다운 끝 ─▶ request_call(True)  /  "취소" ─▶ A cancelAutoCall ─▶ HUD "자동 신고 취소됨"
AUTO_CALL=0: flow ─(speak)─▶ A: "CU 대치메트로칸점 간판이 보여요. 테스트 신고 전화 걸까요?" ─▶ 착용자 "응" ─▶ A requestTestCall(consent=true)
flow ─▶ 에이전트 B 시작 ─▶ createCall(Url) (벨이 울리는 동안 브리지·고지문 미리 준비)
상대가 받음 ─▶ /phone/voiceml(서명) ─▶ <Connect><Stream> ─▶ /ws/phone start ─▶ 브리지 9001 ─▶ speak(B, 고지문)
상대 질문 ⇄ B (카드 기반 답)
```

**길안내 (A 단독, 코드 계산)**
```
startSOS가 가장 가까운 안심지킴이집으로 바로 시작 (따로 묻지 않음, 12/6 13:5x 변경) — 예전: "안내할까요?" ─▶ A startNavigation
TMAP 경로 ─▶ GPS마다 nav.progress ─▶ HUD 갱신, 안내 지점이 바뀔 때만 speak
20m 이내 ─▶ "도착했나요? 도움 받았는지 알려 주세요" ─▶ A confirmArrival (착용자 응답만 기록)
가는 도중 "다른 데 알려줘" ─▶ A findHelpPlace(excludeCurrent) ─▶ 현재 GPS 기준 후보 ─▶ 고르면 A startNavigation(새 placeId) ─▶ TMAP 재조회 ─▶ HUD 목적지·안내 즉시 교체
```

**역질의 (핵심, G4)**
```
상대 "건물번호 보여요?" ─▶ B ─(requestEvidence kind=building_number)─▶ flow ─▶ 즉시 B: "잠깐만요, 본인한테 확인해 볼게요."
flow ─(speak)─▶ A: "전화 상대가 건물번호를 묻고 있어요. 안전하다면 지금 보이는 쪽을 한 번 찍어도 될까요?"
착용자 "응" ─▶ A ─(answerEvidenceRequest consent=true)─▶ flow ─▶ 안경 capture(purpose=evidence)
사진 ─▶ vlm(건물번호 우선) ─▶ 카드 갱신 ─▶ flow ─(speak)─▶ B: "방금 찍은 사진에 건물번호 10이 보였어요."
거절·60초 무응답·판독 불가 ─▶ B: "지금은 확인이 안 돼요."
```
- 되돌아가기·위협 대상 촬영을 요구하는 문구는 쓰지 않는다.
- `speak` 문장은 카드의 sanitize된 값으로만 만든다.

## 상태 (요약, 정의는 `03_CONTRACTS.md` §3)
- 인시던트 1개(단일 사용자 데모), `seq`로 채널 이름 생성.
- 카드: `session_version`이 바뀔 때마다 +1. `call_status`·`navigation_status`·`destination_place_id`를 미러링.
- 통화 상태: `requested → queued → ringing → in-progress → completed|failed…` — "발신 요청", "통화 연결", "구조 접수"는 서로 다른 상태이고 마지막은 우리 시스템에 없다.

## 소유 지도 (누가 어디를 만드나)

| 영역 | 경로 | 레인 |
|---|---|---|
| 앱 골격·설정·카드·흐름 | `pyproject.toml`, `server/app.py`, `server/config.py`, `server/core/*` | lead |
| 주최 레시피 사본(Node 서버 + 안경 앱) | `glasses/**` | ws1 |
| 오디오 브리지·코덱·`/ws/glasses` | `server/bridge/*`, `server/routers/glasses_ws.py` | ws2 |
| Agora REST·토큰·프롬프트·도구 라우터·`/api/agent-a-config` | `server/services/agora_*.py`, `server/prompts/*`, `server/routers/tools.py` | ws3 |
| VLM·카드 함수·`/api/photo` | `server/services/vlm.py`, `card.py`, `server/routers/photo.py` | ws4 |
| 시설·TMAP·길안내 | `server/services/facilities.py`, `tmap.py`, `nav.py`, `scripts/build_facilities.py` | ws5 |
| 한국AI통신·VoiceML·`/ws/phone` | `server/services/koreaaitel.py`, `phone_call.py`, `server/routers/phone.py` | ws6 |
| 가짜 안경·브라우저 클라이언트·E2E·런북·`/demo` | `scripts/fake_glasses.py`, `scripts/e2e_*.py`, `server/static/*`, `server/routers/demo.py`, `docs/RUNBOOK.md` | ws7 |
