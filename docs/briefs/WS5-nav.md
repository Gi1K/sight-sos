# WS5 — 안심시설 검색·도보 안내 (패널 `ws5`, 제안 모델: Sol)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "ws5: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/WS5.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md`(지킬 이야기) → `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용) → `docs/03_CONTRACTS.md` → `docs/04_VERIFIED_FACTS.md` → `docs/07_SAFETY_DEMO_FALLBACKS.md` §4 외부 테스트.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

공식 안심지킴이집 좌표 DB를 만들고, 가장 가까운 시설까지 TMAP 보행자 경로를 받아 **GPS 갱신마다 코드로** 다음 안내를 계산한다. LLM은 쓰지 않는다.

## 소유 파일
`scripts/build_facilities.py`, `data/facilities.json`, `server/services/facilities.py`, `server/services/tmap.py`, `server/services/nav.py`, `scripts/smoke_tmap.py`, `tests/test_facilities.py`, `tests/test_nav.py`, `docs/notes/WS5.md`

## 읽을 것
- `docs/03_CONTRACTS.md` §3 (`Facility`, `NavUpdate`), §7 WS5
- `docs/04_VERIFIED_FACTS.md` H
- fixture: **`data/raw/safety_houses_gangnam.csv` (12/6 오전 준비됨 — 강남구청 공식 목록 116곳 + TMAP 입구 좌표, 표준데이터와 같은 열 이름)**. 전국 표준데이터 `data/raw/safety_houses.csv`를 받으면 그쪽을 우선하고 없으면 강남 파일을 읽는다. **`data/fixtures/tmap_sample.json`·`tmap_sample_opt4.json` (12/6 새벽 실제 응답, 테헤란로88길 10 → 삼성역 511m — 파서는 이걸 기준으로)**. 응답 구조는 `docs/04_VERIFIED_FACTS.md` H

## 구현 순서
1. **시설 DB** (13:00–13:20) `scripts/build_facilities.py`
   - CSV 인코딩 `utf-8-sig` → 실패하면 `cp949`. 컬럼: `점포명, 시도명, 시군구명, 소재지도로명주소, 위도, 경도, 여성안심지킴이집전화번호, 관할경찰서명, 운영여부`.
   - 서울특별시만, 좌표 없는 행 제외. `운영여부` 실제 값을 먼저 출력해 보고 `operating`으로 변환 (모르는 값은 `None`).
   - `id = "f_" + sha1(점포명+도로명주소)[:8]`. `data/facilities.json` 저장, 개수 출력.
   - **확인:** "CU 대치메트로칸점", "세븐일레븐 메트로칸점"(테헤란로88길 10)이 있는지 출력. 없으면 `docs/notes/WS5.md`와 보고에 적는다.
2. **`facilities.py`** — `load_facilities()`(캐시), `nearest()` 하버사인, `operating is False` 제외, 거리순. `find_help_places(exclude_current=True)`는 현재 목적지와 **같은 건물(도로명주소 쉼표 앞)**도 뺀다 — 모의 위치에 CU·세븐일레븐이 같은 건물(12m)이라 안 빼면 "다른 데"가 옆 가게가 된다.
3. **`tmap.py`** (13:20–13:45)
   - `POST https://apis.openapi.sk.com/tmap/routes/pedestrian?version=1`, 헤더 `appKey`, JSON. `startX/endX`=경도, `startY/endY`=위도, `startName/endName`=`urllib.parse.quote(...)`, `reqCoordType/resCoordType="WGS84GEO"`, `searchOption=settings.TMAP_SEARCH_OPTION`. 타임아웃 5초.
   - **파서는 `tmap_sample.json`을 기준으로** 만든다: LineString 좌표를 이어 경로 점 목록, Point 피처에서 안내 지점(`description`, `turnType`, 좌표), 총거리·시간.
   - 오류·타임아웃·빈 응답 → `RouteUnavailable`.
4. **`nav.py`** (13:45–14:15)
   - `progress()`: 경로 선분에 투영해 현재 위치 인덱스 → 남은 거리(경로 따라) → 다음 안내 지점과 거리.
   - 안내 문구는 TMAP `description`을 우선 쓴다. `turnType` 코드표는 fixture로 확인된 값만 쓰고, 모르는 코드는 `description` 그대로.
   - 목적지 20m 이내 `arrived`. 경로에서 40m 이상 벗어나면 `off_route`. 정확도 50m 초과면 `paused_reason="low_accuracy"` (방향 안내 중단).
   - `static_update()`: 직선거리만, `next_instruction=None`, `paused_reason="static_mode"`.
   - `hud_lines()`: `["→ 〈시설명〉", "〈다음 안내〉", "남은 〈n〉m"]`, 줄당 16자. 일시정지면 경고 문구.
   - `speak_line(prev, cur)`: 다음 안내 지점이 바뀌었거나 도착했을 때만 문장, 아니면 `None`.
5. **스모크** `scripts/smoke_tmap.py` — 모의 좌표 → 가장 가까운 시설 → 경로 요약 출력, `--save`면 fixture 갱신.

## 완료 기준
- [ ] `data/facilities.json` 생성 + 두 점포 확인 결과 기록
- [ ] `uv run pytest tests/test_nav.py tests/test_facilities.py` — fixture 경로를 따라 가상 보행 시 남은 거리 감소, 끝에서 도착, 옆길 40m 이탈 감지, 정확도 80m면 일시정지
- [ ] `uv run python scripts/smoke_tmap.py` 실호출 성공
- [ ] G3 이후 lead와 통합: HUD에 다음 안내가 나옴

## 하지 말 것
방향을 추측해서 말하기(경로 없으면 방향 없음), GPS마다 TMAP 재호출(이탈 연속 2회일 때만), "안전한 길"이라고 표현하기.
