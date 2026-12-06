# L — 리드·통합 (패널 `lead`, 제안 모델: Opus)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "lead: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/L.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md`(지킬 이야기) → `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용) → `docs/03_CONTRACTS.md` → `docs/04_VERIFIED_FACTS.md` → `docs/05`·`06`·`07`·`08` 전부.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

너는 SIGHT SOS의 리드다. 저장소 골격을 세우고, 계약을 지키고, 모든 모듈을 `core.flow`로 묶고, 게이트를 판정한다. **다른 에이전트가 막히지 않게 하는 것**이 최우선이다.

## 소유 파일
`pyproject.toml`, `uv.lock`, `server/__init__.py`, `server/app.py`, `server/config.py`, `server/core/**`, 빈 패키지 파일 `server/{routers,services,bridge,prompts}/__init__.py`, `tests/conftest.py`, `tests/test_flow.py`, `docs/03_CONTRACTS.md`, `docs/08_TASK_QUEUE.md`, `docs/CHANGE_REQUESTS.md`(처리란), `docs/notes/L.md`, `docs/notes/OUTDOOR.md`

## 1단계 — 부트스트랩 (13:00–13:10, 끝나면 즉시 전원에게 알림)
> **12/6 아침에 골격이 이미 만들어져 있다 (L1–L3).** `pyproject.toml`·`uv.lock`(의존성 설치 완료, Agora 네이티브 SDK도 `.venv`에 받아 둠), `server/config.py`, `server/core/{models,state,hub,flow}.py`(flow는 최소판 — 시그니처 전부 동작, `# L4`·`# L5` 주석 자리를 채우면 된다), `server/app.py`(라우터 자동 연결, `/healthz`, `/api/state`, `/api/agent-a/register`, **`/voice/*` → 레시피 서버 프록시 — 실제 세션 전체 흐름 통과**), `tests/test_skeleton.py`(8개 통과).
> 13:00에는 ① `uv sync` → `uv run pytest -q` 확인 ② `git init` 후 첫 커밋(문서·골격) ③ 서버 실행 ④ 전원 알림 ⑤ 바로 2단계로.
> **행사 규정상 사전 코드가 안 되면**: `rm -rf server tests pyproject.toml uv.lock .venv` 후 아래 1–8을 그대로 한다.
1. `git init` (없으면) 후 첫 커밋에 문서만 포함.
2. `pyproject.toml` (빌드 시스템 없이 uv 가상 프로젝트):
   - `requires-python = ">=3.12,<3.13"` (audioop 때문에 3.12 고정)
   - dependencies: `fastapi`, `uvicorn[standard]`, `httpx`, `python-multipart`, `pydantic>=2`, `pydantic-settings`, `openai`, `pillow`, `numpy`, `websockets`, `sounddevice`, `agora_python_server_sdk`
   - dev: `pytest`, `pytest-asyncio`
   - `[tool.pytest.ini_options] pythonpath = ["."]`, `asyncio_mode = "auto"`
3. `server/config.py`: pydantic-settings, `03_CONTRACTS.md` §2의 모든 키, `env_file=".env"`, `extra="ignore"`. 파생값 `allowlist: list[str]`(숫자만 남김), `public_host`.
4. `server/core/models.py`: `03_CONTRACTS.md` §3 **그대로**.
5. `core/state.py`, `core/hub.py` 구현. `core/flow.py`는 시그니처대로 **동작하는 최소 버전**(로그 + 안전한 기본값)부터 만들어 다른 WS가 바로 붙을 수 있게 한다.
6. `server/app.py`:
   - 라우터를 `server.routers.{glasses_ws,tools,photo,phone,demo}` 순으로 **있는 것만** 붙인다. import 실패 시 예외 메시지를 그대로 경고 로그로 남긴다 (의존성 누락을 숨기지 않게).
   - `GET /healthz`, `GET /api/state`, 시작 시 `runtime/photos`, `runtime/logs` 생성.
   - `POST /api/agent-a/register` (whip 모드에서 레시피 서버가 A를 알림).
   - **`/voice/*` → `RECIPE_SERVER_URL` 프록시** (httpx 스트리밍, 메서드·헤더·본문·상태 유지, 롱폴링 응답 지원). ngrok 고정 도메인이 1개라 레시피 서버도 이 주소 아래에 둔다.
   - 시작 시 ws2의 `bridge.agora_bridge.get_service()`를 미리 호출 (네이티브 SDK 다운로드를 통화 전에 끝냄). 모듈이 아직 없으면 건너뛴다.
   - 로깅: 콘솔 + `runtime/logs/server.jsonl`.
7. `uv sync` → `server` 패널에서 서버 실행:
   ```bash
   herdr pane run server "uv run uvicorn server.app:app --host 127.0.0.1 --port 8000"
   ```
   (터널은 사람이 `bash scripts/tunnel_up.sh`로 띄운다. `curl $PUBLIC_BASE_URL/healthz`로 확인)
8. 커밋 후 전원에게 알림:
   ```bash
   for a in ws1 ws2 ws3 ws4 ws5 ws6 ws7; do herdr agent prompt $a "lead: 부트스트랩 완료. uv sync 끝남, server.core 사용 가능. 계속 진행해."; done
   ```

## 2단계 — `core/flow.py` 완성 (13:10–14:00)
느린 일은 `asyncio.create_task`로 돌리고 예외는 반드시 로그로 남긴다. 인시던트 이벤트는 `runtime/logs/<incident>.jsonl`에 남긴다 (sos, capture, card, call, nav, confirm). 이 로그가 **실제 발신의 증거**다.

- **카드는 flow에서만 바꾼다.** 바꿀 때마다 `session_version += 1`, `updated_at`, `call_status`·`navigation_status`·`destination_place_id` 미러링, 인시던트 로그에 한 줄.
- `on_glasses_message`:
  - `hello` → `glasses_connected`, `hello_ack` 전송, HUD 대기 화면. 에이전트 A는 `GLASSES_AUDIO=bridge|browser`일 때만 `agora_agents.start_agent_a()`로 띄운다. **기본 `whip` 모드에서는 주최 레시피 서버가 A를 띄우고 `POST /api/agent-a/register`로 알려 준다** → `register_agent_a()`가 `state.agent_a_id`와 speak용 채널·uid를 저장.
  - `gps` → `on_gps`. `sos` → `start_sos(None, "key")`. `capture_done` 실패 → `capture_status=failed` + 안내.
- `start_sos`: 진행 중이면 그대로 반환 (중복 생성 금지). 인시던트 생성(`user_statement`, `statement_timestamp`) → HUD `["SOS 시작", "사진·위치 확인 중"]` → `capture`(`purpose=initial`) 전송. 15초 안에 사진이 없으면 시각 정보 없이 진행하고 "사진을 받지 못했어요"라고 안내.
- `on_photo`: `vlm.analyze_photo` → `card.apply_observation` → `purpose=initial`이면 `announce(card_summary_for_wearer + " 테스트 신고 전화를 걸까요?")`, `pending_question=call_consent`. `purpose=evidence`면 아래 역질의로.
- `card_view(incident_id, latest)`: 카드 + 각 정보의 경과 초(`location_age_s`, `capture_age_s`, `statement_age_s`). 에이전트 B 도구 응답에 그대로 쓰인다.
- `request_call(consent)`: 동의가 없으면 발신하지 않는다. 이미 진행 중인 통화가 있으면 그 상태를 반환. `phone_call.place_call` 실행 후, 가장 가까운 시설을 찾아 "가장 가까운 안심지킴이집은 〈이름〉, 〈거리〉예요. 안내할까요?" (`pending_question=nav_consent`).
- `on_call_status`: 상태 갱신. `in-progress` → "전화가 연결됐어요". `failed/no-answer/busy/rejected` → "전화 연결에 실패했어요" (사실 그대로). HUD 한 줄.
- `find_help_places(exclude_current)`: 현재 GPS(`current_gps`) 기준, `exclude_current`면 지금 목적지 제외.
- `start_navigation`: 길안내 중에 다시 불리면 **목적지 교체** — 진행 상태·도착 대기·`pending_question` 초기화, `destination_place_id` 갱신, HUD 즉시 교체, A에게 "○○로 바꿨어요, ○○m예요". `NAV_MODE=static`이면 `static_update`. 아니면 `tmap.route` → 실패 시 `paused(route_unavailable)` + "경로를 확인하지 못했어요. 방향 안내는 하지 않을게요."
- `on_gps`: 길안내 중이면 `progress` → `hud_lines` → `speak_line`이 있으면 `announce`. 정확도 50m 초과 → 일시정지·경고. 경로 이탈이 연속 2회면 재조회. 목적지 도착 → `pending_question=arrival_confirm` + "도착했나요? 도움을 받았는지 알려 주세요."
- `confirm_arrival(arrived, got_help)`: 착용자 응답만 기록한다. **도착을 구조 완료로 판단하지 않는다.**
- **역질의 (핵심, G4 — 12/5 결정)**. `EVIDENCE_ENABLED=0`이면 B에게 "그건 아직 확인이 안 됐어요"만 돌려준다:
  - `request_evidence(incident_id, kind)`: `EvidenceRequest(asked_wearer)` 기록 → `announce("전화 상대가 〈건물번호〉를 묻고 있어요. 안전하다면 지금 보이는 쪽을 한 번 찍어도 될까요?")`, `pending_question=evidence_consent` → 즉시 반환. 60초 응답 없으면 `expired` + `tell_agent_b("지금은 확인이 안 돼요.")`.
  - `answer_evidence_request(consent)`: 거절이면 `declined` + `tell_agent_b("본인이 지금은 확인하기 어렵대요.")`. 동의면 `capture(purpose=evidence)`.
  - 증거 사진 도착 → 카드 갱신 → `tell_agent_b("방금 찍은 사진에 〈읽힌 글자〉가 보였어요.")` (sanitize된 카드 값만, 라벨 없이 자연스럽게). 판독 불가면 "사진으로는 확인이 안 돼요."
  - **되돌아가기·위협 대상 촬영을 요구하는 문구는 쓰지 않는다.**
- `announce`: 에이전트 A `speak` (whip 모드면 등록된 agent_id·channel·agent_uid로 토큰 생성). UTF-8 512바이트를 넘지 않게 문자 단위로 자른다.
- `POST /api/agent-a/register` 라우트도 L이 `server/app.py`에 둔다.
- `current_gps`: `GPS_MODE=mock`이면 `MOCK_*` 좌표(`source=simulated_gps`).

`tests/test_flow.py`: vlm·card·nav·phone·agents를 가짜로 바꿔 SOS → 사진 → 동의 → 발신 → 길안내 → 도착 확인 경로가 통과해야 한다.

## 3단계 — 게이트와 통합 (14:00–15:25)
체크포인트는 **입력이 준비되는 즉시** 돌린다. 시각은 마감선이다. 사람이 외부에서 먼저 실기기 테스트를 해도 된다.

| 마감 | 체크포인트 | 참여 | 실패 시 |
|---|---|---|---|
| 14:00 | G1 안경 음성 (레시피 WHIP, 한국어, `startSOS`) | ws1·ws3 | `GLASSES_AUDIO=bridge` → `browser` |
| 14:30 | G2 안경 사진 → 카드 (CU/세븐일레븐/가림) | ws1·ws4 | `fake_glasses.py` 업로드 (미연동 명시) |
| 14:45 | G3 테스트 폰 ⇄ Agora B 자유 질의응답 (실서버) | ws6·ws2·ws3 | `PHONE_MODE=browser` ("PSTN 미완성" 명시) |
| 15:10 | **G4 A·B 동시 실행 + 역질의 1회** | 전원 | `EVIDENCE_ENABLED=0` |
| 15:20 | 길안내 (TMAP + HUD) | ws5·ws1 | `NAV_MODE=static` |
| 15:25 | 동결: 전체 흐름 2회, 로그 보관 | 전원 | — |

- **5분 넘게 붙잡지 않는다.** 실패하면 바로 스위치를 바꾸고 다음으로 간다.
- 사람이 남긴 워크숍·외부 테스트 결과(`docs/notes/L.md`, `docs/notes/OUTDOOR.md`)를 먼저 읽고 경로를 확정한다. 레시피 WHIP이 되면 ws2는 전화 브리지에 집중시킨다.
- 레인이 비었다고 알려 온 에이전트에게는 `08_TASK_QUEUE.md`의 공용 작업(I1–I6)이나 막힌 레인의 일을 `herdr agent prompt`로 배정한다.
- 15:25 기능 동결을 전원에게 알린다. 이후에는 버그 수정만 허락한다.

## 조정 명령
```bash
herdr agent list
herdr agent read ws2 --source recent-unwrapped --lines 80
herdr agent prompt ws4 "lead: CONTRACTS §3 SituationCard에 필드 X 추가됨. 반영해."
```
- `CHANGE_REQUESTS.md`를 15분마다 확인하고 처리한다. 계약을 바꾸면 영향받는 패널에 알린다.
- `blocked` 패널은 `read`로 보고, 사람 결정이 필요하면 사람에게 넘긴다.

## 완료 기준
`uv run pytest` 통과, `curl $PUBLIC_BASE_URL/healthz` OK, `scripts/e2e_fake.py`(ws7) PASS, G1–G4 판정 기록이 `docs/notes/L.md`에 있음.
