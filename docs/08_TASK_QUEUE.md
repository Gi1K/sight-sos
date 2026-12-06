# 08 · TASK QUEUE — 끝나면 바로 다음 일을 가져간다

> 규칙
> - 시간표를 기다리지 않는다. **내 레인의 위에서부터** 하나 끝나면(완료 기준 통과) 바로 다음 줄.
> - 핵심(★)을 모두 끝내면 같은 레인의 추가(＋) 항목으로. 내 레인이 다 끝나면 `herdr agent prompt lead "wsN: 레인 완료, 다음 일?"`로 lead에게 공용 항목을 받는다.
> - 진행 기록은 **내 `docs/notes/<레인>.md`에만** 쓴다 (`- [완료] A3 …`, `- [진행] A4 …`). 이 파일은 lead만 고친다 (동시 편집 충돌 방지).
> - 다른 레인 결과가 필요하면 계약(`03_CONTRACTS.md`)대로 가짜를 만들어 먼저 진행한다. 기다리지 않는다.

## 14:05 현황 (레인 노트·커밋 기준 요약 — 항목별 세부는 각 `docs/notes/<레인>.md`)
| 레인 | 끝난 것 | 남은 것 / 진행 중 |
|---|---|---|
| lead | L1–L6, L8(`scripts/metrics.py`), 자동 신고 카운트다운(`AUTO_CALL`), `NAV_VOICE`, 14:05 출발 점검표 | L7 G1 최종 판정, L9 야외 결과 `OUTDOOR.md`(비어 있음), 통화 요약·출동 전달(`DISPATCH_RELAY`, 14:1x 작업 중) |
| ws1 | A1–A7, A9 HUD 녹색 미니맵, 촬영 복귀 재시도, (0,0) GPS 차단, 13:53 동결 빌드 | 실안경 야외 가독성·재촬영 확인 |
| ws2 | B1–B6 (실서버 브리지 부하·지연 측정), `/ws/glasses` 자리 규칙 | 전화 음질(16k→8k 필터, 14:0x 커밋) 실통화 확인 |
| ws3 | C1–C9, `cancelAutoCall`·카운트다운 규칙, '도와줘' 첫 응답 대피 우선 | B 음질 지시문 실통화 확인, C10 영어 |
| ws4 | D1–D9, 실안경 첫 사진 판독 | 야외 실제 간판 판독 |
| ws5 | E1–E8, 활성 경로 API `/api/nav/route`, 상황판 지도 | 야외 실보행 두 경로 |
| ws6 | F1–F8 (`Record:false`), 실통화 2통, 벨 울리는 동안 미리 준비, 재시작 뒤 예전 통화로 돌아가던 발신 키 버그 수정 | 미리 준비의 실전화망 첫 음성 실측 |
| ws7 | G1–G7, 무발신 전체 E2E, 1920×1080 상황판, OBS 녹화 화면·A4, 14:05 출발 판정 | 녹화 회차 보관, 리허설 |

## lead — 통합·흐름·공유 카드
- ✅(12/6 아침 준비됨, 규정 확인 후 사용) L1 부트스트랩: `pyproject.toml`(Python 3.12, deps), `server/config.py`, `server/core/models.py`(계약 §3 그대로), `core/state.py`, `core/hub.py`, `server/app.py`(라우터 있는 것만 붙임, `/healthz`, `/api/state`) → 전원에게 알림
- ✅(준비됨) L2 `app.py`: `/api/agent-a/register`, **`/voice/*` → 레시피 서버(:8787) 프록시**(`RECIPE_SERVER_URL`), 서버 시작 시 Agora 서비스 미리 초기화(ws2 `get_service`)
- ✅(준비됨) L3 `core/flow.py` 최소판(모든 시그니처가 동작) → 다른 레인이 붙을 수 있게
- ★ L4 flow 완성: SOS → 촬영 명령·15초 타임아웃 → `on_photo` → 카드 → "전화 걸까요?" → `request_call` → 통화 상태 알림(③) → 길안내 제안·진행·도착 확인
- ★ L5 **역질의(④)**: `request_evidence` → `announce` → `answer_evidence_request` → `capture(purpose=evidence)` → 카드 → `tell_agent_b`, 60초 만료, 거절 처리
- ★ L6 인시던트 로그 `runtime/logs/<incident>.jsonl` + 통화 종료 시 B history 저장
- ★ L7 체크포인트 G1–G4 판정·기록 (`docs/notes/L.md`), 예비안 스위치 결정
- ＋ L8 발표용 지표 로그: SOS→첫 카드, SOS→발신, 역질의 왕복 시간
- ＋ L9 외부 테스트 결과 정리 `docs/notes/OUTDOOR.md`

## ws1 — 에이전트 A (주최 레시피 + 안경 앱) · `05_AGENT_A_RECIPE.md`
- ★ A1 레시피 사본 `glasses/` + 그대로 실행 → 안경에서 영어 인사 (WHIP 확인). 실패 시 즉시 lead 보고
- ★ A2 에이전트 시작을 `/api/agent-a-config`로 (한국어 BYOK, 우리 도구 합치기) + `/api/agent-a/register`
- ★ A3 안경 앱 `/ws/glasses` 제어 채널: `hello`, `gps`, `sos`(템플 버튼), `capture` 수신 — **모듈 준비됨 `lib/sightsos/` (테스트 통과) → 통화 페이지에 붙이기만** (`index.js` 맨 위 주석)
- ★ A4 사진: 레시피 촬영 경로 유지 + `/api/photo`로도 전달, `capture` 명령 시 자동 촬영 (`purpose` 표시)
- ★ A5 HUD 3줄 영역 (`hud.lines`), `ngrok-skip-browser-warning` 헤더 — 시안 `prep/hud_mock/` 스타일 그대로. 기기는 `10_DEVICE_TEST.md` 대본으로만 (안경 수량 부족)
- ＋ A6 캡션·인사말 한국어, HUD에 통화 상태·역질의 안내 줄
- ＋ A7 (WHIP 실패 시에만) bridge 모드용 마이크 스트림·PCM 재생
- ＋ A8 외부 테스트 지원: 안경 설치·동기화 절차를 `docs/notes/WS1.md`에 한 장으로
- ＋ A9 (여유 있으면) `<map>` + `<map-gpx>`로 우리 TMAP 경로를 HUD 지도에 그리기 — MVT 타일 주소가 필요해서 마지막 순위. (Rokid 내장 내비는 한국 미지원이라 하지 않는다)

## ws2 — 오디오 브리지 · `06_AGENT_B_PHONE.md`, `04_VERIFIED_FACTS.md` D
- ★ B1 `bridge/codecs.py` + 테스트 (μ-law↔PCM16, 8k↔16k, `is_voiced_ulaw`)
- ★ B2 `AgoraAudioBridge` (`prep/phone_test.py` 방식: bytearray·640바이트·uid 필터) + `scripts/bridge_selftest.py`
- ★ B3 `bridge/manager.py` (`open_phone_bridge`/`close_phone_bridge`, `ensure_glasses_bridge`)
- ★ B4 `/ws/glasses` 라우터: 제어 메시지 → `flow.on_glasses_message`, hub 등록. 오디오는 `GLASSES_AUDIO=bridge`일 때만
- ＋ B5 브리지 지표(프레임 간격 최대값)를 인시던트 로그로
- ＋ B6 한 프로세스에서 브리지 2개 동시(전화 + 안경 예비) 부하 확인
- ＋ B7 bridge 모드 안경 오디오 경로 완성 (반이중 게이트, `DEBUG_TONE`)

## ws3 — Agora 에이전트 A·B 설정·도구·프롬프트
- ★ C1 토큰(`agora-token` Node 한 줄 호출) + REST(`join/speak/history/leave`, `agora token=` 인증) + `scripts/smoke_agora.py`
- ★ C2 프롬프트 — **초안 시험 통과(12/6 오전): `prep/prompts/` → `server/prompts/`로 복사** + 카드 블록 연결. 원래 요구: `server/prompts/agent_a.ko.md`, `agent_b.ko.md` (**자연스러운 말투, 라벨 읽지 않기**, 좋은 답 예시, **A: 말로 목적지 바꾸기·"숨을 곳" 요청은 안심지킴이집 안내로**)
- ★ C3 `tool_definitions("a"|"b")` (레시피 본문 형식 `{id, name, arguments}`)
- ★ C4 `/tools/a/*`, `/tools/b/*?incident=` 라우터 (GET·POST 둘 다, 1.8초 예산, 자연스러운 `say`)
- ★ C5 `/api/agent-a-config` (ws1이 사용)
- ★ C6 `start_agent_b(incident)` (카드 프롬프트 블록 + B 도구 3개)
- ＋ C7 `/api/rtc-config` + 브라우저 예비 모드
- ＋ C8 `speak`가 대화 이력에 남는지, `think` 확인 → `docs/notes/WS3.md`
- ＋ C9 실제 통화 history를 보고 프롬프트 다듬기 (어색한 답 3개 고치기)
- ＋ C10 영어 프롬프트 (`DEMO_LANG=en`)

## ws4 — 사진 판독·상황 카드
- ★ D1 `sanitize` + 테스트
- ★ D2 `analyze_photo` (축소·구조화 출력·`purpose=evidence`면 건물번호 우선)
- ★ D3 `match_registry`, `estimate_address`
- ★ D4 `apply_observation` (visual_history, 미확인 항목 유지)
- ★ D5 `card_to_prompt_block`(경과 시간, 자연스러운 표현), `card_summary_for_wearer`
- ★ D6 `/api/photo`
- ＋ D7 `scripts/smoke_vlm.py`로 `gpt-6-luna` vs `gpt-6.2-sol` 비교 (CU/세븐일레븐/가림) → 기본값 제안
- ＋ D8 건물번호 사진 fixture 추가·정확도 확인 (역질의 품질)
- ＋ D9 sanitize 공격 문구 테스트 늘리기

## ws5 — 안심지킴이집·TMAP 길안내
- ★ E1 `scripts/build_facilities.py` → `data/facilities.json` (두 점포 존재 확인) — **입력 데이터 준비됨: `data/raw/safety_houses_gangnam.csv`**
- ★ E2 `facilities.load_facilities`, `nearest`
- ★ E3 `tmap.route` + 파서 (실제 응답 샘플 `data/fixtures/tmap_sample.json`이 이미 있음 — 12/6 새벽)
- ★ E4 `nav.progress`, `static_update`, `hud_lines`, `speak_line` + 테스트(가상 보행)
- ★ E5 `scripts/smoke_tmap.py`
- ＋ E6 `searchOption` 0 vs 4 비교
- ＋ E7 행사장·외부 테스트 장소 주변 시설 목록과 입구 메모 → `docs/notes/WS5.md`
- ＋ E8 (문서로 확인되면) TMAP 역지오코딩으로 추정 주소 보강

## ws6 — 전화망 · `06_AGENT_B_PHONE.md`
- ★ F1 `koreaaitel.py`: `create_call`, `get_call`, `verify_signature`(Node 데모와 같은 결과 테스트)
- ★ F2 `phone_call.place_call` (allowlist·중복 방지·`PHONE_MODE`)
- ★ F3 `/phone/voiceml`, `/phone/status`
- ★ F4 `/ws/phone` (`prep/phone_test.py`의 `stream_agora` 방식: 160바이트 송신, 지터 버퍼, 640바이트 push)
- ★ F5 `scripts/smoke_call.py --mode say|echo|bridge` (실서버로 1통씩)
- ＋ F6 말 끊기(`clear`) 적용·확인
- ＋ F7 녹음 끄는 옵션 확인 (`Record` 등) → 문서 반영
- ＋ F8 통화 종료 요약을 A에게 알리는 문장 (상호작용 ③)

## ws7 — QA·도구·데모
- ★ G1 `scripts/fake_glasses.py` (제어 WS, GPS, 사진 업로드, 키 입력 s/p/w/q)
- ★ G2 `server/static/rtc_client.html` (role a/b, 브라우저 예비)
- ★ G3 `scripts/e2e_fake.py` — SOS → 카드 → B 도구 → **역질의 경로(B `requestEvidence` → A `answerEvidenceRequest` → 사진 → 카드 v+1)** → 길안내 → **도중에 목적지 바꾸기(`findHelpPlace?excludeCurrent=true` → `startNavigation` 새 placeId → HUD 목적지 교체 확인)** → 도착
- ★ G4 `docs/RUNBOOK.md` (기동 순서, 스위치 전환, 장애 대응, 증거 수집)
- ＋ G5 `/demo` 페이지 (카드·통화 상태·역질의 타임라인·HUD 미러, 프로젝터용)
- ＋ G6 `scripts/check_all.sh`
- ＋ G7 녹화 체크리스트 → `docs/notes/WS7.md` (발표 슬라이드 6장은 12/6 아침에 이미 만들어 둠 — `docs/09_PITCH.md` 상단 링크. 슬라이드·숫자는 건드리지 않는다)

## 공용 통합 작업 (lead가 배정)
| ID | 작업 | 참여 | 시작 조건 |
|---|---|---|---|
| I1 | G1 착용자 음성 | ws1·ws3·lead | A2 + C5 |
| I2 | G2 관측 → 카드 | ws1·ws4·lead | A4 + D6 |
| I3 | G3 전화 대화 (실서버) | ws6·ws2·ws3 | F4 + B2 + C6 |
| I4 | **G4 동시 실행 + 역질의** | 전원 | I1 + I3 + L5 |
| I5 | 길안내 E2E (외부 테스트 포함) | ws5·ws1·lead | E4 + A5 |
| I6 | 전체 흐름 녹화 2회 | 사람·ws7 | I4 |
