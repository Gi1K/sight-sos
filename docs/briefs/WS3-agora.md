# WS3 — Agora 에이전트 A·B와 도구 (패널 `ws3`, 제안 모델: Opus)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "ws3: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/WS3.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md`(지킬 이야기) → `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용) → `docs/03_CONTRACTS.md` → `docs/04_VERIFIED_FACTS.md` → `docs/05_AGENT_A_RECIPE.md`·`docs/06_AGENT_B_PHONE.md`.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

v3에서 **두 대화를 모두 Agora가 담당**한다. 에이전트 A(착용자 동행)와 B(전화 대리 신고)를 REST로 띄우고, 두 에이전트가 부르는 도구를 서버에 만든다.

## 소유 파일
`server/services/agora_agents.py`, `server/services/agora_token.py`, `server/prompts/**` (`agent_a.ko.md`, `agent_a.en.md`, `agent_b.ko.md`, `agent_b.en.md`), `server/routers/tools.py` (`/tools/a/*`, `/tools/b/*`, `/api/rtc-config`), `scripts/smoke_agora.py`, `tests/test_tools.py`, `docs/notes/WS3.md`

## 읽을 것
- `docs/03_CONTRACTS.md` §1, §4.1 (도구 표), §4.3, §7 WS3, §9 (프롬프트 규칙)
- 공식 문서 (필드 이름은 여기서 최종 확인):
  - join https://docs.agora.io/en/api-reference/api-ref/conversational-ai/join
  - speak https://docs.agora.io/en/api-reference/api-ref/conversational-ai/speak
  - custom tools https://docs.agora.io/en/ai/build/tools/custom-tools
  - OpenAI ASR/LLM/TTS https://docs.agora.io/en/ai/models/asr/openai , https://docs.agora.io/en/ai/models/llm/openai , https://docs.agora.io/en/ai/models/tts/openai
  - 토큰 빌더(공식 코드) https://github.com/AgoraIO/Tools/tree/master/DynamicKey/AgoraDynamicKey/python3/src

## 구현 순서
> **12/5 실측으로 검증된 구현이 `prep/phone_test.py`에 있다** (`agora_tokens`, `agora_rest`, `agent_b_body`). 결과 요약은 `docs/04_VERIFIED_FACTS.md`. 그대로 옮겨 오되 아래 수정 사항을 반영한다.

1. **토큰** (13:00–13:10) — 실측 방식 그대로: npm `agora-token`의 `ConvoAITokenBuilder.buildToken(appId, cert, channel, agentUid, ttl, ttl)`(에이전트·REST 인증 겸용)과 `RtcTokenBuilder.buildTokenWithUid(..., 9001, PUBLISHER, ...)`(브리지). Node 한 줄 스크립트를 subprocess로 부르고, 인증서는 환경변수로만 넘긴다. Python 이식은 시간이 남을 때만.
2. **REST 클라이언트** (13:10–13:35)
   - 베이스 `https://api.agora.io/api/conversational-ai-agent/v2/projects/{APP_ID}`, **`Authorization: agora token=<에이전트 토큰>`** (Customer Secret 불필요, 실측), 타임아웃 15초. `/join` → `RUNNING`, `/agents/{id}/speak`, `/agents/{id}/history`(대화 기록 → 인시던트 로그에 저장), `/agents/{id}/leave`.
   - 공통 설정: ASR `vendor:"openai"` + `input_audio_transcription{model:"gpt-4o-mini-transcribe", language: ko|en, prompt}`, LLM `url: https://api.openai.com/v1/chat/completions` + `api_key` + `params.model=AGENT_LLM_MODEL` + `max_history`, TTS `vendor:"openai"` + `params{url:"https://api.openai.com/v1/audio/speech", api_key, model:"gpt-4o-mini-tts", voice: settings.tts_voice(role), instructions: settings.tts_instructions(role)}` (role `a`=marin, `b`=cedar — 바꾸려면 `.env`만)`, `advanced_features.enable_tools=true`.
   - **ASR `prompt`는 지시문이 아니라 단어 목록으로** 쓴다 (예: `"편의점, 안심지킴이집, 테헤란로, 대치동, 다쳤어요, 위치"`). 실측에서 "한국어 전화 통화를 그대로 받아 적으세요." 같은 지시문이 사용자 발화 텍스트에 그대로 섞여 들어갔다.
   - TTS `instructions`: 직접 쓰지 말고 `settings.tts_instructions(role)` (A는 "곁에서 안심시키는 친구", B는 "전화로 차분히 전하는 사람", DEMO_LANG별). 목소리·문장은 12/6에 실제 Agora를 거쳐 들어 보고 고른 것이다 — 임의로 바꾸지 않는다.
   - `start_agent_a()`: 채널 `sos-glasses`, uid `1000`, `remote_rtc_uids=["8001"]`, `idle_timeout` 600, 도구 `tool_definitions("a")`. 이미 있으면 재사용.
   - `start_agent_b(incident)`: 채널 `sos-phone-<seq 3자리>`, uid `2000`, `remote_rtc_uids=["9001"]`, `idle_timeout` 120, 시스템 프롬프트 = `agent_b.<lang>.md` + WS4 `card_to_prompt_block(card, lang, now)`, 도구 `tool_definitions("b", incident_id)`. **인사말 없음** (고지문은 ws6이 `speak`로 강제).
   - `speak()`: UTF-8 512바이트 이하로 자르기, `priority`/`interruptable`. `leave()`.
3. **도구 정의** `tool_definitions(role, incident_id)`
   - A: `startSOS`, `getSituation`, `findHelpPlace`, `startNavigation`, `requestTestCall`, `confirmArrival`, `getStatus`, `answerEvidenceRequest`. URL `{PUBLIC}/tools/a/<name>`.
   - B: `getSituation`, `getLatestSituation`, `requestEvidence`(역질의 — 핵심). URL `{PUBLIC}/tools/b/<name>?incident=<id>`. 본문 형식은 레시피와 같은 `{"id":"{{tool_call_id}}","name":…,"arguments":{…}}`.
   - 헤더 `X-Tool-Secret`, `execution.mode:"sync"`, `timeout_ms` 8000. 인자는 문서 예제로 검증된 **GET + URL 템플릿** `{{args.x}}`부터. 한국어가 깨지면 문서의 POST body 템플릿으로 바꾼다 (서버는 둘 다 받음).
   - description은 영어로 짧고 정확하게.
4. **도구 라우터** — `X-Tool-Secret` 검사 → `core.flow` 호출 → `{"ok","say","data"}`. `asyncio.wait_for(…, 1.8)`, 넘으면 "확인 중이에요. 잠시 뒤 다시 물어봐 주세요." 받은 인자를 로그에 남긴다 (한국어 전달 확인). B 도구는 `incident` 쿼리의 인시던트만 읽는다.
   - B 도구 응답의 `say`는 **사람이 말하듯** 쓴다. 라벨·괄호 없이 말투로 구분: "지금 테헤란로 88길 10 근처로 보여요. 1분쯤 전 기준이에요." (`data`에는 정확도·경과 초 같은 수치를 그대로 둔다.)
5. **`GET /api/agent-a-config`** — whip 모드에서 주최 레시피 서버가 에이전트 A를 띄울 때 쓸 `asr`·`llm`(`system_messages`·`greeting_message`·`params`·`input_modalities:["text","image"]`)·`tts`(한국어 BYOK OpenAI)·`tools`(`tool_definitions("a")`) — `03_CONTRACTS.md` §4.3 모양 그대로. `start_agent_a()`는 `bridge|browser` 모드에서만 쓴다.
6. **`/api/rtc-config?role=a|b`** — `X-Glasses-Token` 검사 → `{appId, channel, uid, token}` (A: sos-glasses/8001, B: 현재 인시던트 sos-phone-<seq>/9001). ws7의 브라우저 클라이언트가 쓴다.
7. **프롬프트** — **시험을 통과한 초안이 있다: `prep/prompts/agent_a.ko.md`, `agent_b.ko.md`** (`gpt-4.1`로 80/80, `04_VERIFIED_FACTS.md` K). `server/prompts/`로 복사해서 쓰고, 고치면 `uv run python prep/prompt_eval.py --model gpt-4.1` 재실행. B에는 뒤에 WS4 카드 블록을 붙인다. `03_CONTRACTS.md` §9 그대로 (특히 "공통 말투": 출처 라벨을 읽지 않고 진짜 사람처럼). 실측에서 B가 "(출처: GPS 추정)"을 소리 내어 읽었다 → 프롬프트에 "괄호·라벨을 읽지 말 것"과 좋은 답 예시 3개를 넣는다. 영어판도 같은 규칙.
8. **스모크** `scripts/smoke_agora.py` — 테스트 채널에 에이전트(도구 없이) join → `agent_id` → `speak("테스트입니다")` → leave.

## 완료 기준
- [ ] `uv run python scripts/smoke_agora.py` 성공 (join·speak·leave 200)
- [ ] `uv run pytest tests/test_tools.py` (시크릿, GET/POST, 1.8초 타임아웃, B는 다른 인시던트 접근 불가)
- [ ] ws7 `fake_glasses.py --mic`로 "누가 따라오는 것 같아. 도와줘" → 로그에 `startSOS` + 한국어 인자 정상
- [ ] **G3 전 점검** 브라우저 클라이언트로 B에게 "어디예요? / 다친 사람 있어요? / 편의점 안이에요?" → 카드 사실·출처·미확인으로 답
- [ ] G1(14:00)·G3(14:45)·**G4(15:10) 역질의**: 브라우저 또는 실통화로 B에게 "건물번호 보여요?" → B가 `requestEvidence`를 부르고 "잠깐만요, 본인한테 확인해 볼게요"라고 말함

## 먼저 확인할 것 → `docs/notes/WS3.md`
- join 응답의 `agent_id` 필드명, 인증서 없는 프로젝트의 `token`
- 도구 인자 템플릿의 한국어 인코딩
- `speak`로 한 말이 대화 이력에 남는지 (안 남으면 `getStatus`의 `pending_question`으로 맥락 전달)
- REST 목록의 `think`가 무엇을 하는지 (역질의 답을 B가 자연스럽게 말하게 할 수 있는지)
- ASR `language: "ko"` 동작, TTS 한국어 품질

## 하지 말 것
MLLM(gpt-realtime)으로 바꾸기(`speak` 지원 불확실), Custom LLM으로 바꾸기(도구 불가), sanitize 안 된 사용자·사진 텍스트를 프롬프트에 넣기, B에게 A 도구 주기.
