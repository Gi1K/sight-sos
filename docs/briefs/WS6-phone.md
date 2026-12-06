# WS6 — 전화망: 한국AI통신 ⇄ Agora 에이전트 B (패널 `ws6`, 제안 모델: Fable)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "ws6: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/WS6.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md`(지킬 이야기) → `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용) → `docs/03_CONTRACTS.md` → `docs/04_VERIFIED_FACTS.md` → `docs/06_AGENT_B_PHONE.md`.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

동의된 테스트 번호로 발신하고, 통화 음성을 VoiceML `<Connect><Stream>`으로 받아 **ws2 브리지로 Agora 에이전트 B에 연결**한다. 한국AI통신은 **전화망만** 쓴다 (대시보드 AI 에이전트·`AgentId`·`CallContext` 사용 금지).

## 출발점 1: 12/5 밤 실통화로 검증된 Python 구현 (최우선 참고)
`prep/phone_test.py` — 발신 → VoiceML → Stream → Agora 브리지 → 에이전트 B 한국어 질의응답이 82초 안정적으로 동작했다 (`docs/04_VERIFIED_FACTS.md`). 반드시 지킬 것:
- 송신 media는 **정확히 160바이트(20ms μ-law)씩** (10ms씩 보내면 늘어짐).
- 에이전트 발화 시작(직전 프레임과 300ms 이상 간격) 때 **160ms 모았다가** 보내는 지터 버퍼.
- 발신 권한 있는 API 키 (문자 전용 키는 403 `api_key_scope_denied`). `To`는 `010…` 그대로.
- 서명은 **쿼리 포함 전체 URL**로 검증. 발신 Url 요청은 `Direction=outbound`, `CallStatus=in-progress`.
- StatusCallback은 form + 서명.
- 계정 기본값이 통화 녹음(`recording: true`)이다 → 수신자에게 고지하거나 끄는 옵션 확인.
- 터널은 대역폭 제한 없는 고정 터널이어야 한다 (localhost.run 무료는 끊김).

## 출발점 2: 오늘 낮에 동작한 Node 코드
`/Users/gwk/Documents/Codex/2026-12-05/new-chat-2/outputs/clawops-core-demo/` — 070 착신 → 서명 검증 → `<Connect><Stream>` → μ-law 양방향 → GPT-Live가 실통화로 동작했다. **한국AI통신 쪽 처리는 이 코드를 Python으로 옮긴다.** AI 쪽(GPT-Live)만 Agora 브리지로 바꾼다.
- `voice.mjs`: `verifyForm`(서명), `respondVoice`(XML), `upgrade` 처리와 `start` 검증
- `live-keypad.mjs`: `carrierEvent`(수신 media·mark·stop), `audiblePcmu`와 말 끊기(`BARGE_IN_SPEECH_FRAMES=12`, `BARGE_IN_ACTIVE_SHARE=0.16`, 450ms)
- 버스 예매·카카오·키패드 로직은 가져오지 않는다.

## 소유 파일
`server/services/koreaaitel.py`, `server/services/phone_call.py`, `server/routers/phone.py`, `scripts/smoke_call.py`, `scripts/stream_echo.py`, `tests/test_phone.py`, `docs/notes/WS6.md`

## 읽을 것
- `docs/03_CONTRACTS.md` §1, §4.4, §6, §7 WS6
- `docs/04_VERIFIED_FACTS.md` A·B (12/5 실통화), `docs/06_AGENT_B_PHONE.md`
- 공식 문서: https://platform.koreaaitel.com/docs/api/calls/createCall , https://platform.koreaaitel.com/docs/build/stream , https://platform.koreaaitel.com/docs/voiceml-stream-protocol

## 구현 순서
1. **클라이언트·서명** (13:00–13:15) `koreaaitel.py`
   - `verify_signature(url, form, signature)`: Node `verifyForm`과 동일 (정렬된 키+값, HMAC-SHA256, base64, 상수 시간 비교, 중복 키 거부). Node 코드와 같은 입력으로 같은 결과가 나오는 테스트를 만든다.
   - `create_call`: `POST https://api.koreaaitel.com/v1/accounts/{KAT_ACCOUNT_ID}/calls`, Bearer, `Idempotency-Key`. `get_call`.
2. **`place_call(incident)`** (13:15–13:30)
   - 수신 번호는 `settings.allowlist[0]`만 (Node `koreanNumber`처럼 `+82`/`0082` 정규화 후 비교). 인시던트당 통화 1개, `Idempotency-Key=incident_id`.
   - `PHONE_MODE=agora_bridge`: `agora_agents.start_agent_b(incident)` → 1회용 토큰 생성·보관 → `create_call({To, From: KAT_FROM, Url: PUBLIC/phone/voiceml, Method:"POST", StatusCallback: PUBLIC/phone/status, StatusCallbackEvent:"initiated ringing answered completed", Timeout:30})`.
   - `PHONE_MODE=browser`: 발신 없이 `start_agent_b`만 하고 `CallState(mode="browser")`. 브라우저 클라이언트(ws7)가 uid 9001로 들어온다.
   - 오류면 `status=failed`와 원인 기록. `call_id → (incident, seq, agent_b_id, token)` 매핑 보관.
3. **라우터** (13:30–14:15) `phone.py`
   - `POST /phone/voiceml`: 서명 검증(URL은 쿼리 포함 정확히) → `CallId`가 발신 기록에 있는지 → **즉시** `03_CONTRACTS.md` §6 XML. `Direction`은 발신 값이 확인될 때까지 걸러내지 말고 로그만 남긴다. `?mode=say`면 고지문 `<Say>` + `<Hangup/>`.
   - `POST /phone/status`: form·JSON 둘 다, 서명이 있으면 검증 → `core.flow.on_call_status`.
   - `WS /ws/phone`:
     - `start` 검증 (§6: callId·accountId·1회용 token·mediaFormat, 5초 제한) → `manager.open_phone_bridge(seq)` → `agora_agents.speak(agent_b_id, 고지문, "INTERRUPT")` → 펌프 시작.
     - `media`(track inbound, base64 512자 이하) → `ulaw8k_to_pcm16k` → `bridge.push_pcm16`. 말 끊기: `is_voiced_ulaw` 12프레임 연속 + 최근 450ms 송신 → `{"event":"clear"}` + `bridge.clear_inbound()`.
     - 펌프: `bridge.recv_pcm16()` → `pcm16k_to_ulaw8k` → `{"event":"media","media":{"payload":…}}` (20–100ms 단위).
     - `stop`·끊김·120초 초과: `close_phone_bridge(seq)`, `agora_agents.leave(agent_b_id)`, 정리.
4. **도구 스크립트**
   - `scripts/stream_echo.py`: 받은 media를 그대로 돌려보내는 독립 WS (양방향 확인용).
   - `scripts/smoke_call.py --mode say|echo|bridge` — 발신 → `callId` → 종료 상태까지 폴링.

## 완료 기준
- [ ] `uv run pytest tests/test_phone.py` — 서명(Node와 동일 결과), XML, allowlist 밖 거부, 중복 발신 방지, `start` 검증 실패 시 종료, status form/JSON
- [ ] `smoke_call.py --mode say` → 동의 번호에서 고지문이 들림 (발신 경로 확인)
- [ ] `smoke_call.py --mode echo` → 내 목소리가 되들림
- [ ] **G3 (14:45)** `--mode bridge` → 테스트 폰에서 B의 고지문 후 자유 질문 3개("어디예요? / 다친 사람 있어요? / 편의점 안이에요?")에 카드 사실·미확인으로 답. **벨이 울리거나 음성이 재생되는 것만으로는 통과가 아니다.**

- [ ] **G4 (15:10)** 같은 인시던트에서 A와 동시에 통화 + 역질의: 상대 "건물번호 보여요?" → B 즉답 "잠깐만요…" → 서버 `tell_agent_b`의 새 관측 문장이 전화로 들림

## 먼저 확인할 것 → `docs/notes/WS6.md`
12/5에 대부분 확인됨 (위 출발점 1). 남은 것: 녹음 끄는 옵션, 말 끊기(`clear`)가 에이전트 B 끼어들기와 잘 맞는지.

## 하지 말 것
allowlist 우회, 실제 긴급번호 문자열 작성, 한국AI통신 대시보드 에이전트 사용, 고지문 생략, 서명 검증 끄기.
