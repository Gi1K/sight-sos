# 05 · AGENT A — 착용자 에이전트 (주최 레시피 + 우리 도구)

> 담당: **ws1**(레시피·안경 앱), **ws3**(A의 프롬프트·도구 정의·`/api/agent-a-config`), **lead**(`/api/agent-a/register`, `announce`).
> 기본 모드 `GLASSES_AUDIO=whip`. **12/6 새벽 Mac 시험(`prep/whip_test.py`)으로 우리 Agora 프로젝트에서 duplex WHIP ⇄ 한국어 에이전트 양방향이 동작함을 확인했다.** 남은 건 실제 안경의 `WHIPSession`이 붙는지 — 오늘 가장 먼저 검증한다.

## 목표
안경에서 "누가 따라오는 것 같아. 도와줘."라고 말하면, 주최 레시피의 WHIP 음성으로 연결된 Agora 에이전트 A가 **한국어로** 답하고, 우리 서버 도구(`startSOS` 등)를 부른다. 서버는 A에게 `speak`로 말을 시킬 수 있어야 한다 (역질의·통화 상태·길안내).

## 1단계 — 레시피를 그대로 띄운다 (먼저 "됨"을 확인)
> **12/6 아침에 대부분 준비됨:** `glasses/`에 레시피 복사, `npm ci`(루트·`examples/agent`), `examples/server/.env`(Agora 값·`BACKEND_API_TOKEN`·`VOICE_TOOLS_PUBLIC_URL`=ngrok 도메인), `examples/agent/configuration.local.js`(`backendURL`=ngrok 도메인, 같은 토큰), **`glasses/seoul-guide.aix` 빌드 완료**. Mac이 안경 역할로 세션 전체 흐름 통과(`prep/recipe_sim.py`). 남은 것: AIUI Studio Global에 AIX 업로드 → Hi Rokid 동기화 → 안경에서 실행.
> FastAPI 프록시(`/voice/*`)가 생기기 전에 레시피만 안경으로 시험하려면 터널을 레시피 서버로 바로 연다: `NGROK_DOMAIN=laptop-struggle-crafter.ngrok-free.dev bash scripts/tunnel_up.sh 8787` (+ `cd glasses && npm run example:server`). 프록시가 생기면 터널을 8000으로 바꾼다 — 도메인이 같아서 안경 설정은 그대로.
1. 복사: `cp -R /Users/gwk/Documents/Codex/2026-12-05/new-chat-4/outputs/rokid-agora-seoul-guide glasses` (`.git`, `node_modules`는 빼고 복사 후 `npm ci`).
2. `glasses/examples/server/.env`: `AGORA_APP_ID`·`AGORA_APP_CERTIFICATE`는 `prep/agora.env` 값, `AGORA_AREA=AP`, `BACKEND_API_TOKEN=$(openssl rand -hex 24)`, `PORT=8787`.
3. `glasses/examples/agent/configuration.local.js`: `backendURL`을 레시피 서버의 외부 주소로, `authorization()`에 같은 토큰.
   - 레시피 서버도 외부에서 닿아야 한다. ngrok 무료는 고정 도메인이 1개라서 **FastAPI(:8000)가 `/voice/*`를 레시피 서버(:8787)로 프록시**한다. 이 프록시는 lead가 `server/app.py`에 둔다 (`/voice/` 경로 전체를 그대로 전달).
4. `npm run example:server` → `npm run example:pack` → AIUI Studio Global 업로드 → Hi Rokid 동기화 → 안경에서 Seoul Guide 실행 → 영어 인사가 들리면 1단계 통과.
5. 안 되면 원인을 `docs/notes/WS1.md`에 적고 즉시 lead에게 보고. WHIP 기능 자체는 켜져 있으므로(04 C) 안경 쪽(SDK 동기화·권한·네트워크) 문제부터 본다. 30분 안에 안 풀리면 `GLASSES_AUDIO=bridge`(ws2 브리지) 예비안으로.

## 2단계 — 한국어 SIGHT SOS 에이전트로 바꾼다
레시피 서버가 에이전트를 시작하는 곳(`examples/server/agora.js`의 `client.agents.start`, `examples/server/sessions.js`의 `createAgent`)을 다음처럼 바꾼다.
1. 시작 직전에 `GET {FASTAPI}/api/agent-a-config`(헤더 `X-Glasses-Token`)를 받아서 (이 구성 — `enable_string_uid:true` + 한국어 BYOK OpenAI — 은 WHIP으로 동작 확인됨):
   - `preset`(영어 deepgram/minimax)을 쓰지 않고, 받은 `asr`·`llm`(`system_messages`, `params`, `greeting_message`)·`tts`로 `properties`를 채운다. 한국어 BYOK OpenAI 구성은 12/5에 B로 검증됐다 (`04_VERIFIED_FACTS.md` C).
   - `tools`: 레시피의 로컬 도구(`record.tools?.cloudTools`)에 **우리 서버 도구 정의를 이어 붙인다** (`agent_a_config().tools`, URL `{PUBLIC_BASE_URL}/tools/a/<name>`, 헤더 `X-Tool-Secret`, 본문 `{"id":"{{tool_call_id}}","name":"…","arguments":{…"{{args.x}}"}}`). `advanced_features.enable_tools=true`.
   - 사진을 A가 직접 볼 수 있게 레시피의 `input_modalities: ['text','image']`는 유지한다.
2. `record.agent.start()` 성공 직후 `POST {FASTAPI}/api/agent-a/register` `{agent_id, channel, agent_uid}`. 서버는 이것으로 `speak` 토큰을 만든다 (`ConvoAITokenBuilder.buildToken(appId, cert, channel, agent_uid, …)` — 레시피는 `enable_string_uid:true`이므로 agent_uid는 레시피가 쓴 문자열 그대로).
3. 캡션·인사말을 한국어로. 레시피 안내 문구(Seoul Guide, English)를 SIGHT SOS 한국어로.

## 3단계 — 사진·SOS·HUD
- **사진**: 레시피의 "Take photo" 경로(네이티브 카메라 → 레시피 서버 → RTM)는 유지하고, 레시피 서버가 사진을 받는 곳에서 **같은 이미지를 `POST {FASTAPI}/api/photo`(`source=rokid_camera`)로도 보낸다**. 서버가 `capture` 명령을 보냈을 때는 앱이 같은 촬영 루틴을 자동 실행한다.
- **`/ws/glasses` 제어 채널**: 안경 앱이 우리 서버에 WebSocket을 하나 더 연다 (`03_CONTRACTS.md` §5, 오디오 없이 제어 메시지만). `hello`, 1초마다 `gps`, `sos`(템플 버튼), `capture_done`. 서버에서 `capture`, `hud`를 받는다.
- **HUD**: 레시피 화면에 3줄 영역을 추가해 서버의 `hud.lines`를 그대로 그린다 (목적지·남은 거리·다음 방향·통화 상태). 녹색 단색, 줄당 한글 16자.
- **SOS 트리거**: 음성("도와줘" → A가 `startSOS`)이 기본. 템플 버튼 길게 누르기 → `{"type":"sos","source":"key"}`도 둔다.
- ngrok 경고 페이지 방지: 안경 앱의 모든 HTTP 요청에 헤더 `ngrok-skip-browser-warning: 1`.

## Rokid 시스템 내비는 쓰지 않는다 (12/6 새벽 확인)
AIUI에 Rokid 내장 길안내 API(`navigator.maps`)가 있지만, **Rokid 공식 안내상 내장 내비(Google 지도 기반)는 한국에서 작동하지 않는다** (`04_VERIFIED_FACTS.md` G). 시간을 쓰지 않는다. 길안내는 TMAP 경로 + 우리 HUD 3줄 + 에이전트 A 음성으로 한다.

## A의 도구 (정의는 ws3 `tool_definitions("a")`)
`startSOS(userStatement)`, `getSituation()`, `findHelpPlace()`, `startNavigation(placeId?)`, `requestTestCall(consent)`, `confirmArrival(arrived, gotHelp?)`, `answerEvidenceRequest(consent)`, `getStatus()`.

## A의 말투 (`03_CONTRACTS.md` §9)
짧고 침착한 해요체, 한 번에 1~2문장. 위치·거리·통화 상태는 도구 결과로만. 동의 없이 전화하지 않음. 역질의 요청을 전할 때 "안전하다면, 돌아가지 말고 지금 보이는 쪽만" 찍도록 묻는다.

## 검증 (G1, G4의 A 쪽)
- [ ] 안경에서 한국어 인사가 들린다.
- [ ] "누가 따라오는 것 같아. 도와줘." → 서버 로그에 `startSOS`(한국어 인자 정상) → 안경 HUD "SOS · 촬영 중".
- [ ] 서버 `announce("테스트예요")` → 안경에서 들린다 (`/api/agent-a/register` + `speak` 동작).
- [ ] 역질의: 서버가 A에게 확인을 요청 → 착용자 "응" → `answerEvidenceRequest(true)` → 사진이 `/api/photo`에 도착.

## 예비안
| 상황 | 전환 |
|---|---|
| 실기기 WHIP 연결·레시피 실패 | `GLASSES_AUDIO=bridge`: 안경 AIUI 앱이 마이크 PCM을 `/ws/glasses`로 보내고 ws2 브리지가 A와 연결 (`03_CONTRACTS.md` §5) |
| 안경 음성 전체 실패 | `GLASSES_AUDIO=browser`: 폰 브라우저(`/static/rtc_client.html`, ws7)가 A와 대화, 안경은 촬영·GPS·HUD만 |
| 안경 카메라 실패 | `fake_glasses.py`로 폰 사진 업로드, "실기기 카메라 미연동" 표시 |
