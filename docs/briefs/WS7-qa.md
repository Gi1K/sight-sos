# WS7 — QA·가짜 안경·런북 (패널 `ws7`, 제안 모델: Astra)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "ws7: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/WS7.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md`(지킬 이야기) → `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용) → `docs/03_CONTRACTS.md` → `docs/04_VERIFIED_FACTS.md` → `docs/07_SAFETY_DEMO_FALLBACKS.md`.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

안경 없이도 서버 전체를 돌려 볼 수 있는 **가짜 안경**과 E2E 스크립트를 가장 먼저 만든다. 다른 모든 WS가 이걸로 테스트하고, 안경이 실패하면 데모 예비안도 이것이다.

## 소유 파일
`scripts/fake_glasses.py`, `scripts/e2e_fake.py`, `scripts/check_all.sh`, `docs/RUNBOOK.md`, `server/routers/demo.py`, `server/static/demo.html`, `server/static/rtc_client.html`, `tests/test_fake_glasses_protocol.py`, `docs/notes/WS7.md`

## 읽을 것
`docs/03_CONTRACTS.md` §4, §5 (가장 중요), `docs/02_ARCHITECTURE.md`(시퀀스), `docs/07_SAFETY_DEMO_FALLBACKS.md`(스위치·외부 테스트)

## 구현 순서
1. **`fake_glasses.py`** (13:00–13:45, 최우선)
   - `websockets` + `httpx` + `sounddevice`. 인자 `--server`, `--token`, `--photo cu|seven|covered|<경로>`, `--gps mock|live-ish`, `--mic`(맥 마이크 16k mono 100ms) | `--wav <파일>` | `--no-audio`.
   - `/ws/glasses` 접속 → `hello` → 1초마다 `gps`.
   - `capture` 수신 → 선택한 사진을 `/api/photo`로 업로드 → `capture_done`.
   - 바이너리 수신 → 스피커 재생. `hud` → 터미널에 3줄 박스로 출력. `audio_reset` → 재생 버퍼 비움.
   - 키 입력: `s` SOS, `p` 사진 바꾸기(cu→seven→covered), `w` 목적지 쪽으로 10m 이동(`/api/state`의 길안내 목적지 사용), `q` 종료.
   - 에코 방지: 헤드폰 권장 문구 출력.
2. **브라우저 RTC 클라이언트** `server/static/rtc_client.html` (G3 전 점검에 필요 — 가짜 안경 다음 바로)
   - `GLASSES_AUDIO=browser`와 `PHONE_MODE=browser` 예비안의 클라이언트이자, 전화 없이 에이전트 B를 시험하는 도구.
   - `agora-rtc-sdk-ng`(CDN) 한 장짜리. 화면에서 토큰 입력 + `role=a|b` 선택 → `GET /api/rtc-config?role=…`(헤더 `X-Glasses-Token`) → `join(appId, channel, token, uid)` → 마이크 publish → 원격 오디오 재생.
   - 큰 글씨로 "역할 A(착용자) / 역할 B(전화 상대) · 채널 · 연결 상태"를 보여 준다. 폰 브라우저에서도 동작해야 한다 (HTTPS 도메인으로 접속).
3. **`e2e_fake.py`** (14:10–14:30) — 비대화형 시나리오, 단계별 PASS/FAIL과 소요 시간:
   가짜 안경 접속(오디오 없음) → `/tools/a/startSOS` → `/api/state`에서 `capture_status=analyzed` (20초 이내) → `/tools/b/getSituation?incident=<id>`가 카드를 돌려주는지 → **역질의 경로: `/tools/b/requestEvidence?incident=<id>&kind=building_number` → `/tools/a/answerEvidenceRequest?consent=true` → 가짜 안경이 사진 업로드 → 카드 `session_version` +1** → (`--call`일 때만) `/tools/a/requestTestCall?consent=true` → `/tools/a/startNavigation` → 가상 보행 → **`/tools/a/findHelpPlace?excludeCurrent=true` → `/tools/a/startNavigation?placeId=<두 번째>` → `/api/state`의 `nav.target`·HUD가 바뀌었는지** → 가상 보행 → `arrived_pending_confirm` → `/tools/a/confirmArrival?arrived=true`. 모든 요청에 `X-Tool-Secret`.
4. **`check_all.sh`** — `uv run pytest` + 있는 스모크 스크립트만 실행하고 요약.
5. **`docs/RUNBOOK.md`** (14:15–14:45)
   - 기동 순서: 터널 → 서버 → 안경 앱 → `healthz`
   - 예비안 전환표: `.env` 수정 줄과 재시작 명령을 그대로 복사할 수 있게
   - 장애 대응: 에이전트 응답 없음, 통화가 안 끊김, 안경 WS 재접속, 사진 업로드 실패
   - 증거 수집: `runtime/logs/<incident>.jsonl`, 녹화 파일 위치
   - 쇼케이스 대본 (`docs/01_PRODUCT_STORY.md` 콘티 기준, 영어 문장 포함)
6. **(P2) `/demo`** — 정적 HTML 한 장, 1초마다 `/api/state` 폴링: 상황 카드(출처 라벨), 통화 상태, HUD 미러, 길안내. 프로젝터용 큰 글씨, 라벨은 영어·값은 한국어.

## 완료 기준
- [ ] `fake_glasses.py --mic`로 에이전트 A와 한국어 대화 (ws2·ws3 준비 후)
- [ ] `e2e_fake.py` (통화 제외) PASS
- [ ] `RUNBOOK.md`만 보고 사람이 예비안 전환 가능
- [ ] G3 이후 lead와 전체 흐름 2회 실행, 결과를 `docs/notes/WS7.md`에

## 하지 말 것
서버 코드 수정(버그는 해당 WS에 보고), 발신 테스트를 `--call` 없이 실행, 실제 긴급번호 사용.
