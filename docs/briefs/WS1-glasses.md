# WS1 — 에이전트 A: 주최 레시피 + 안경 앱 (패널 `ws1`, 제안 모델: Astra)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "ws1: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/WS1.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md` → `docs/02_ARCHITECTURE.md` → `docs/03_CONTRACTS.md` §4.3·§5 → `docs/04_VERIFIED_FACTS.md` F·G → **`docs/05_AGENT_A_RECIPE.md`(이 레인의 설계서)**.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

착용자 쪽 전부를 맡는다: 주최 측 Seoul Guide 레시피로 안경 음성을 Agora 에이전트 A에 붙이고, 한국어 SIGHT SOS 에이전트로 바꾸고, 사진·SOS·HUD를 우리 서버에 잇는다. **아직 아무도 돌려보지 않은 경로라 오늘 가장 먼저 확인한다.**

## 소유 파일
`glasses/**` (레시피 사본: Node 세션 서버 + 안경 앱), `docs/notes/WS1.md`

## 핵심 작업 (★, 순서대로)
1. **A1 레시피 그대로 실행** — `05_AGENT_A_RECIPE.md` 1단계. **복사·`npm ci`·`.env`·`configuration.local.js`·AIX 빌드(`glasses/seoul-guide.aix`)는 12/6 아침에 끝나 있고, Mac 시뮬레이션(`prep/recipe_sim.py`)도 통과했다.** 남은 것: `npm run example:server` → AIUI Studio Global 업로드 → Hi Rokid 동기화 → 안경에서 영어 인사. duplex WHIP은 12/6 새벽 Mac 시험으로 켜져 있음이 확인됐다(`04_VERIFIED_FACTS.md` C, `prep/whip_test.py`). **그래도 안경에서 안 붙으면 즉시 lead에게 BLOCKED 보고**하고, 30분 안에 안 풀리면 A7(예비)로.
2. **A2 한국어 SIGHT SOS로** — 에이전트 시작 직전 `GET /api/agent-a-config`(ws3)로 `asr`·`llm`·`tts`·`tools`를 받아 `properties`에 넣는다 (영어 preset 대신). 레시피 로컬 도구 정의 뒤에 우리 도구를 이어 붙인다. 시작 직후 `POST /api/agent-a/register` `{agent_id, channel, agent_uid}`.
   - ws3 엔드포인트가 아직 없으면 `03_CONTRACTS.md` §4.3 모양의 가짜 JSON을 내 쪽에 두고 먼저 진행.
   - 레시피 서버는 FastAPI가 `/voice/*`로 프록시한다 (lead). `configuration.local.js`의 `backendURL`은 `PUBLIC_BASE_URL`, 레시피 `.env`의 `VOICE_TOOLS_PUBLIC_URL`도 `PUBLIC_BASE_URL`.
0. **안경이 부족하다 — 기기 없이 끝낼 수 있는 건 먼저 끝내고, 기기는 `docs/10_DEVICE_TEST.md` 대본대로 확인에만 쓴다.** 준비돼 있는 것: `glasses/examples/agent/lib/sightsos/`(제어 채널·GPS 1초·SOS 큐·1→2→5초 재접속·`capture`→촬영→`/api/photo`→`capture_done`·HUD 3줄, `node --test glasses/tests/sightsos.test.js` 7개 통과) — 통화 페이지(`pages/call/index.ink`)에 `index.js` 맨 위 주석대로 붙이면 A3·A4(자동 촬영)·A5가 된다. 레시피 카메라와 겹치지 않게 `sosCameraOpen`을 따로 쓴다. 자가진단 앱 `prep/device_check/`(`build.sh install`).
3. **A3 `/ws/glasses` 제어 채널** — 안경 앱이 `wss://…/ws/glasses?token=…`를 연다 (오디오 없음): `hello`, 1초마다 `gps`(`navigator.geolocation.watchPosition`), 템플 버튼 길게 → `sos`, `capture_done`. 서버에서 `capture`, `hud`, `hello_ack` 수신. 끊기면 1→2→5초 재접속.
4. **A4 사진** — 레시피의 촬영 경로(네이티브 카메라 → 레시피 서버 → RTM)는 유지하고, 레시피 서버가 사진을 받는 곳에서 같은 이미지를 `POST /api/photo`(`request_id`, `captured_at`=셔터 직후 시각, `source=rokid_camera`)로도 보낸다. 서버 `capture` 명령이 오면 앱이 촬영을 자동 실행하고, `purpose`(`initial`|`evidence`)에 따라 HUD 문구를 다르게 ("SOS · 촬영 중" / "추가 확인 촬영").
5. **A5 HUD** — 레시피 화면에 3줄 영역을 넣고 `hud.lines`를 그대로 그린다 (녹색 단색, 줄당 한글 16자). **시안이 준비돼 있다: `prep/hud_mock/` (`aix check` 통과, 7개 상태, 캡처 `prep/hud_shots/sheet.png`)** — 마크업·스타일을 가져다 쓴다. AIUI 작성 규칙은 `glasses/.agents/skills/aiui-dev/SKILL.md`부터 (지원 CSS가 제한적이니 `references/wxss.md`에 없는 속성은 쓰지 않는다). **안경을 처음 연결하면 `aix launch-page prep/hud_mock pages/sos/index.ink`로 한글·기호가 보이는지부터 확인.** 실기기에서 막히면 `aiui-debug` skill(`.agents/skills/aiui-debug/`)대로: 재현 전에 `adb logcat -b all -v threadtime '*:V' > runtime/logs/aiui-repro.log`를 켜고 재현 → 가장 이른 실패 지점을 찾는다. 로그 버퍼를 지우지 않고, 로그를 문서에 옮길 때 토큰·기기 식별자를 가린다. 모든 HTTP 요청에 `ngrok-skip-browser-warning: 1` 헤더.

## 완료 기준
- [ ] A1: 안경에서 레시피 인사가 들림 (영어여도 됨)
- [ ] **G1 (14:00)**: 안경에서 "누가 따라오는 것 같아. 도와줘." → A가 한국어로 답하고 서버 로그에 `startSOS`(한국어 인자 정상)
- [ ] 서버 `announce("테스트예요")` → 안경에서 들림 (register + speak 동작)
- [ ] **G2 (14:30)**: `capture` → 사진이 `runtime/photos/`에, 카드 갱신 (CU/세븐일레븐/가림 3장)
- [ ] HUD에 서버 문구가 보임, `/api/state`의 `last_gps`가 갱신됨
- [ ] **G4 (15:10)**: 역질의 요청 → A가 착용자에게 묻고 "응" → `answerEvidenceRequest(true)` → 증거 사진 도착

## 끝나면 (＋)
A6 캡션·인사말 한국어, HUD에 통화 상태·역질의 줄 → A7 (WHIP 실패 시에만) bridge 모드 앱: `wx.media.getRecorderManager()`로 PCM16 16k 마이크를 `/ws/glasses` 바이너리로, `new AudioPlayer({format:'pcm'})`로 재생 (`04_VERIFIED_FACTS.md` G) → A8 외부 테스트용 설치·동기화 절차 한 장.

## 먼저 확인할 것 → `docs/notes/WS1.md`
실기기 `WHIPSession` 연결, 레시피를 한국어 BYOK로 바꿨을 때 실기기 음성 품질, HUD 한글 폰트, 개발 모드 도메인 등록 필요 여부, 레시피의 photo 수신 지점(파일·함수 이름).

## 하지 말 것
안경 앱에 OpenAI·Agora 인증서·한국AI통신 키 넣기 (데모 토큰만), 레시피 서버에서 우리 도구 로직 구현 (도구는 FastAPI), 서버 판단 로직을 안경에 복제.
