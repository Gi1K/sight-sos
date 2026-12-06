# 00 · START HERE — SIGHT SOS 해커톤 실행 문서 (12/6)

> 하나의 AI는 나와 함께 걷고, 다른 AI는 나를 대신해 도움을 요청한다.
> Agora는 두 대화를 담당하고, Rokid는 관측하고, 지도는 경로를 계산하고, ClawOps는 전화망을 연결한다.

이 저장소는 **Herdr 패널 8개에서 코딩 에이전트들이 동시에** 구현한다. 사람(나)은 실기기·외부 테스트·판단을 맡는다.

## 지금 상태 — 12/6 14:05 (lead 노트 `docs/notes/L.md`·커밋 기준, 계속 갱신)

- **체크포인트:** G2 ✅ (기기 없이 PASS + 13:54 실안경 첫 사진 → 카드 경로 PASS) · **G3 ✅ 실통화** 12:54–12:57 (통신사 녹음 끔) · **G4 ✅ 실통화 중 역질의** (B 요청 → B 답 송신 3.8초, 착용자 동의는 도구 호출로 대신) · 길안내 ✅ (실 TMAP·가짜 GPS) · G1 🔄 실기기 진행 중 (제어 채널·SOS·촬영 OK, 13:55 실안경 음성 SOS 기록 있음 — lead 판정 대기).
- **최종 코드 무발신 전체 E2E 5.34초 PASS** (ws7, SOS → 카드 → 역질의 → 목적지 변경 → 도착 확인). pytest 218개, 안경 테스트 171개.
- **13:00 이후 바뀐 흐름:** '도와줘' → `startSOS` 한 번에 **가장 가까운 안심지킴이집 길안내가 바로 시작**(대피 먼저). 신고 전화는 A가 "제가 따로 걸게요. 원치 않으면 취소라고 하세요"라고 알리고, `AUTO_CALL=1`이면 카운트다운 뒤 자동 발신(“취소” → `cancelAutoCall`). 벨이 울리는 동안 B·고지문 미리 준비. HUD 녹색 미니맵, 상황판 실시간 지도, OBS 녹화 화면 `/demo?mode=record`. 통화 녹음은 끔(`Record:false`).
- **서버 실제 스위치 (14:01 재시작):** `GPS_MODE=live` · `NAV_MODE=tmap` · `PHONE_MODE=agora_bridge` · `GLASSES_AUDIO=whip` · `EVIDENCE_ENABLED=1` · **`AUTO_CALL=1`, `AUTO_CALL_DELAY_S=5` → SOS마다 5초 뒤 허용 목록 폰으로 실제 발신** (걸지 않을 회차는 “취소” 또는 `AUTO_CALL=0` + 재시작).
- **안경 빌드 동결:** 13:53 `glasses/sight-sos-17ceaa9.aix`. 서버 코드는 계속 고친다 (재시작은 lead만).
- **지금 할 일:** 14:10 야외 테스트·OBS 한 장 → `docs/RUNBOOK.md` 맨 위. 결과는 `docs/notes/OUTDOOR.md`.
- **사람이 남긴 일:** 훈련 표지 출력, 사전 코드 허용 범위(Discord) 확인, 수신 역할자의 현장 녹화 동의.

## 문서 지도 (이 순서로 읽는다)

| 문서 | 내용 | 누가 꼭 읽나 |
|---|---|---|
| `AGENTS.md` | 공통 규칙: 파일 소유권, git, 비밀값, 보고 형식 | 전원 |
| `docs/00_START_HERE.md` | 이 문서: 진행 방식, 체크포인트, 실행 명령 | 전원 |
| `docs/01_PRODUCT_STORY.md` | 보여줄 것·혁신성·데모 대본 — **기능을 만들 때 이 이야기를 지킨다** | 전원 |
| `docs/02_ARCHITECTURE.md` | 두 에이전트 구조와 상호작용 4가지, 흐름 시퀀스 | 전원 |
| `docs/03_CONTRACTS.md` | 인터페이스의 유일한 기준 (모델·API·WS·시그니처·프롬프트 규칙) | 전원 |
| `docs/04_VERIFIED_FACTS.md` | 12/5 밤 실측과 공식 문서로 확인된 사실만 | 전원 (특히 ws2·ws3·ws6) |
| `docs/05_AGENT_A_RECIPE.md` | 에이전트 A = 주최 레시피(Rokid WHIP) + 우리 도구 | lead·ws1·ws3 |
| `docs/06_AGENT_B_PHONE.md` | 에이전트 B = 한국AI통신 ⇄ 브리지 ⇄ Agora | lead·ws2·ws3·ws6 |
| `docs/07_SAFETY_DEMO_FALLBACKS.md` | 안전 규칙, 예비안 스위치, 데모 운영, 외부 테스트 | 전원 |
| `docs/08_TASK_QUEUE.md` | **작업 큐 — 내 일이 끝나면 여기서 다음 일을 바로 가져간다** | 전원 |
| `docs/10_DEVICE_TEST.md` | **안경 수량 부족 대비: 기기를 잠깐 빌렸을 때 10분 대본** (자가진단 앱 → HUD 시안 → 음성 G1) | ws1·lead·ws7 |
| `docs/RUNBOOK.md` | **시연 런북: 14:10 야외 한 장, 기동, 예비안 전환, 리허설 초기화, 장애 대응, 녹화 보관** | lead·ws7·현장 사람 |
| `docs/09_PITCH.md` | 쇼케이스 발표 흐름·라이브 장면·숫자 출처 (원문 확인됨) + 오늘 잰 숫자 §6-2 | lead·ws7 (사람) |
| `docs/briefs/*.md` | 패널별 지시서 (소유 파일·핵심 작업·완료 기준) | 각자 |

## 진행 원칙: 시간이 아니라 완료 기준으로 움직인다

- **시각은 "늦어도 이때까지"인 마감선이다. 시작 신호가 아니다.** 앞 작업이 끝나면 기다리지 말고 바로 다음 작업을 한다.
- 내 브리프의 핵심 작업이 완료 기준을 통과하면 → `docs/08_TASK_QUEUE.md`의 **내 레인 다음 항목**을 바로 시작한다. 레인이 비면 `herdr agent prompt lead "wsN: 레인 완료, 다음 일?"`로 공용 작업을 받는다. 진행 기록은 내 `docs/notes/<레인>.md`에만 쓴다 (공용 파일 동시 편집 금지).
- 체크포인트(G1–G4)는 **입력이 준비되는 즉시** 실행한다. 사람이 외부에서 실기기 테스트를 먼저 해도 된다. 결과는 `docs/notes/L.md`에 lead가 적는다.
- 막히면 5분 안에 보고하고(`BLOCKED`), 예비안 스위치로 우회한다. 한 문제에 매달리지 않는다.

## 체크포인트 (입력 준비 즉시 / 늦어도 마감선) — 실제 결과는 위 '지금 상태'

| 체크포인트 | 통과 기준 | 마감선 | 실패 시 |
|---|---|---|---|
| G1 착용자 음성 | 안경에서 "도와줘" → 에이전트 A가 한국어로 답하고 서버 로그에 `startSOS` | 14:00 | `GLASSES_AUDIO=bridge` → `browser` |
| G2 관측 → 카드 | 안경 사진 3장(CU / 세븐일레븐 / 가림) → 카드가 셋을 구분 | 14:30 | `fake_glasses.py`로 폰 사진 (실기기 카메라 미연동 명시) |
| G3 전화 대화 | 테스트 폰에서 B의 고지문 + 자유 질문 3개에 카드 사실로 답 (12/5 밤에 이미 통과한 경로) | 14:45 | `PHONE_MODE=browser` ("PSTN 미완성" 명시) |
| **G4 두 에이전트 상호작용 (핵심)** | 같은 인시던트로 A와 B가 동시에 동작 + **역질의 1회**: 상대 "건물번호 보여요?" → B `requestEvidence` → A가 착용자에게 묻고 → 촬영 → B가 새 관측으로 답 | 15:10 | `EVIDENCE_ENABLED=0` (최신 카드 읽기만) |
| 길안내 | TMAP 경로 + HUD 다음 안내 | 15:20 | `NAV_MODE=static` |
| 기능 동결 | 전체 흐름 2회 성공, 로그 보관 | 15:25 | — |

15:25 이후는 버그 수정만. 15:25–16:00 녹화, 16:00–16:25 리허설, 16:30 쇼케이스. (실제: 안경 빌드는 13:53에 먼저 동결, 14:10 야외 회차가 첫 녹화 후보.)

## 아침 준비 (사람, 13:00 전)

ngrok 토큰은 12/6 새벽에 등록됨. 고정 도메인은 `https://laptop-struggle-crafter.ngrok-free.dev` (실통화로 확인). 서버(:8000)를 띄우기 전에 별도 패널에서:
```bash
NGROK_DOMAIN=laptop-struggle-crafter.ngrok-free.dev bash scripts/tunnel_up.sh
```
```bash
caffeinate -dimsu
```
- `tunnel_up.sh`는 기본 포트 8000으로 열고 `.env`의 `PUBLIC_BASE_URL`을 맞춘다. 무료 계정은 터널 1개만 — 다른 곳에서 ngrok을 켜 두지 않는다.
- `.env`는 12/6 새벽에 채워 둠 (Agora, OpenAI, 한국AI통신 발신 키·계정·070·서명 비밀값, 수신 allowlist, 도구·안경 토큰). TMAP 앱키(Free 상품 신청 완료)와 모의 GPS(테헤란로88길 10)까지 채워서 **빈 칸 없음**.
- 그 밖에 할 일: Discord에서 사전 코드 허용 범위 확인, 경찰 역할 수신자에게 녹음 고지.
- **12/6 아침에 미리 준비된 것:** `aix` CLI·`adb` 설치 / 주최 레시피 `glasses/` 설정·**AIX 빌드 완료**(`glasses/seoul-guide.aix` → AIUI Studio Global에 올리고 Hi Rokid로 동기화만 하면 됨) / 레시피 세션 전체 흐름 Mac 시뮬레이션 통과 / VLM 기본 모델 확정(`gpt-6-luna`) / **훈련용 표지 인쇄 파일 `data/print/training_signs.pdf`**(CU·세븐일레븐·주소판·가림 연습 4장, A4 가로 — 출력하거나 태블릿 화면으로) / **lead 골격(L1–L3)** — `server/` + 테스트 8개 통과 + FastAPI `/voice` 프록시로 레시피 세션 전체 흐름 통과 (사전 코드 규정이 안 되면 지우고 13:00에 다시). **12/6 오전 추가:** 목소리 확정(A `marin`, B `cedar`, Agora 경유 실측) / 대화 모델 `gpt-4.1` + 시험 통과한 A·B 프롬프트 초안 `prep/prompts/` / 강남구 안심지킴이집 116곳 + 좌표 `data/raw/safety_houses_gangnam.csv` / 행사장 네트워크에서 ngrok 외부 접속·Agora 음성 확인 / **안경 HUD 시안 `prep/hud_mock/`** (공식 녹색 가이드, 7개 상태, 캡처 `prep/hud_shots/sheet.png`) / **기기 자가진단 앱 `prep/device_check/` → `runtime/device-check.aix`** + 서버 `server/routers/diag.py` / **안경 쪽 모듈 `glasses/examples/agent/lib/sightsos/`**(제어 채널·GPS·SOS·촬영·업로드·HUD, Node 테스트 7개) — 안경 수량이 부족하니 **기기 없이 끝낼 수 있는 건 다 끝내고, 기기는 `10_DEVICE_TEST.md` 대본대로 확인에만 쓴다.** (**duplex WHIP은 12/6 새벽 Mac 시험으로 켜져 있음을 확인** — 주최 측에 물을 필요 없음)

## Herdr 실행

```bash
bash scripts/herdr_up.sh --no-prompt
```
```bash
bash scripts/herdr_up.sh --prompt-only
```
첫 줄은 탭 3개·패널 9개·에이전트 8개를 띄운다. 둘째 줄은 개발 시작 시점에 각 패널에 브리프를 보낸다.

```bash
herdr agent list
```
```bash
herdr agent read ws4 --source recent-unwrapped --lines 80
```

## 패널 배치

| 패널 | 모델 | 레인 |
|---|---|---|
| `lead` | Opus | 통합·흐름·공유 카드·체크포인트 판정 |
| `ws1` | Astra | 에이전트 A: 주최 레시피 + 안경 앱 |
| `ws2` | Fable | 오디오 브리지 (전화 우선) |
| `ws3` | Opus | Agora 에이전트 A·B 설정, 도구, 프롬프트 |
| `ws4` | Sol | 사진 판독(VLM)·상황 카드 |
| `ws5` | Sol | 안심지킴이집·TMAP 길안내 |
| `ws6` | Fable | 전화망(한국AI통신)·`/ws/phone` |
| `ws7` | Astra | QA·가짜 안경·브라우저 클라이언트·런북·데모 화면 |
| `server` | 셸 | uvicorn (+ 필요하면 레시피 Node 서버) |
