# WS5 · 안심지킴이집과 도보 안내

## 작업 큐

- [완료] E1 `uv run python scripts/build_facilities.py` → 강남구청 목록의 116곳 저장. 원본 `운영여부` 값은 공란 116건이라 모두 미확인(`null`). CU 대치메트로칸점과 세븐일레븐 메트로칸점 모두 테헤란로88길 10, TMAP 건물 입구 좌표 `37.506902, 127.059673`으로 확인했다. CU 상세주소는 110호, 세븐일레븐 상세주소는 신안메트로칸이다. [강남구청 안심지킴이집 목록](https://www.gangnam.go.kr/contents/womansafe/2/view.do?mid=ID06_04162204)
- [완료] E2 근처 후보를 하버사인 거리순으로 반환한다. `find_help_places(exclude_current=True)` 통합 테스트에서 메트로칸 두 점포를 모두 제외하고 세븐일레븐 대치으뜸점이 첫 후보로 나왔다.
- [완료] E3 TMAP WGS84 GeoJSON 보행 경로 파서. 삼성역 fixture에서 안내점 7개와 도보 511m·451초 확인. 오류 응답·시간 초과·빈 경로는 `RouteUnavailable`.
- [완료] E4 `uv run pytest tests/test_nav.py tests/test_facilities.py` → 16개 통과. 선분 중간을 지나는 가상 보행에서 남은 거리가 줄고 목적지 20m 이내에서 도착 판정. 이탈 40m 이상이나 정확도 50m 초과에서는 방향 안내를 중단한다. `hub.register_glasses`로 연결한 가짜 수신기에서 출발·우측 횡단보도·정확도 경고·도착 HUD 프레임 4개를 확인했다. 각 프레임은 3줄·줄당 16자 이내이며 정적 모드는 직선거리를 표시한다.
- [완료] E5 `uv run python scripts/smoke_tmap.py` → 모의 GPS에서 CU 대치메트로칸점까지 직선 12m, TMAP 도보 9m·6초. 출발 위치가 도착 반경 안이므로 HUD 첫 상태는 도착 확인이다. 다음 안내 재현에는 `--other-building`을 사용한다. `--save`의 기본 저장 위치는 `runtime/tmap_smoke.json`이며 경로를 지정할 수 있다.
- [완료] E6 `TMAP_SEARCH_OPTION=0 uv run python scripts/smoke_tmap.py --other-building --save runtime/ws5_option0.json`과 옵션 4를 실호출. 두 응답이 바이트 단위로 같았다. 도보 408m·310초, 경로점 13개, 안내점 4개. 첫 HUD는 `→ 세븐일레븐 대치으뜸점 / 보행자도로를 따라 56m 이동 / 남은 408m`. 삼성역 옵션 0·4 준비 fixture도 동일하다. 이 두 구간의 결과로 옵션 0을 유지한다.
- [완료] E7 주최 측 등록 안내에 나온 제니스타워 4층과 외부 테스트 출발 후보인 건물 입구 주변 목록을 아래에 기록했다. TMAP 입구점과 현장 출입문 일치 여부는 실기기 대본 항목으로 남긴다.
- [완료] E8 승인에 따라 `tmap.reverse_geocode(fix)`를 추가했다. `A04` 도로명·건물명 반환, 전체 요청 제한 1.5초, 오류·빈값에서 `None`. 모의 GPS 실호출은 `서울특별시 강남구 테헤란로88길 10 신안메트로칸`을 반환했다. `uv run pytest -q tests/test_gps_replay.py tests/test_nav.py` 20개 통과. 빈 추정 주소에 `… 부근`을 붙여 카드에 넣는 연결은 lead가 맡는다. [TMAP 공식 역지오코딩 문서](https://tmap-skopenapi.readme.io/reference/reversegeocoding)

## 행사장 입구에서 본 후보

출발 후보는 제니스타워 지상 입구 `37.505071, 127.064157`이다. 주최 측 등록 안내 주소(강남구 역삼로 557)를 TMAP `fullAddrGeo`로 조회해 입구점 `newLatEntr/newLonEntr`, 일치코드 `N51`을 확인했다. 거리는 출발점에서 각 시설의 등록 입구 좌표까지의 직선거리다. [제니스타워 도로명주소](https://juso.app/b/5a77wynjess91mkh)

| 시설 | 직선 | 점포 주소와 입구 메모 |
|---|---:|---|
| 세븐일레븐 대치으뜸점 | 414m | 삼성로76길 16 · `37.504053, 127.059643` |
| CU 대치메트로칸점 | 445m | 테헤란로88길 10, 110호 · `37.506902, 127.059673` |
| 세븐일레븐 메트로칸점 | 445m | 테헤란로88길 10, 신안메트로칸 · CU와 입구 좌표 동일 |
| CU 대치예영점 | 702m | 삼성로63길 5 · `37.499899, 127.059591` |
| 세븐일레븐 대치6호점 | 745m | 삼성로85길 19, 대치빌딩 · `37.504720, 127.055726` |
| CU 대치동부점 | 790m | 테헤란로78길 8 · `37.505609, 127.055226` |

`MOCK_LAT=37.505071 MOCK_LNG=127.064157 uv run python scripts/smoke_tmap.py`로 행사장 입구 → 대치으뜸점 도보 454m·327초를 확인했다. 첫 안내는 `역삼로를 따라 399m 이동`이다. 이 좌표는 스모크에만 사용했다.

## I5 통합과 `docs/10_DEVICE_TEST.md` 대본용

- [완료] L4 길안내 `core.flow.start_navigation`, `on_gps`의 길안내 처리, `confirm_arrival`을 연결했다. 도구 응답 전에 새 목적지를 카드와 HUD에 반영하고 TMAP은 백그라운드로 조회한다. 목적지 변경 시 기존 조회와 도착 질문을 정리한다. 연속 이탈 2회에서 재조회하고 정확도 50m 초과 또는 경로 조회 실패 시 방향을 표시하지 않는다. 20m 진입 뒤 착용자 응답으로만 도착을 확정한다.
- [완료] `uv run pytest -q tests/test_nav_flow.py tests/test_nav.py tests/test_facilities.py` 21개, `uv run pytest -q` 75개 통과. 테스트용 도구·웹소켓 라우터와 `scripts/fake_glasses.py`로 CU 도착 대기 → 다른 건물 목적지 교체 → GPS 갱신 → 대치으뜸점 도착 대기 → 착용자 확인을 검증했다.
- [통과] I5 기기 없는 경로. `WS5_LIVE_TMAP=1 uv run pytest -q tests/test_nav_flow.py -k fake_glasses` 1개 통과. 같은 가짜 안경이 실호출로 받은 TMAP 경로점을 WebSocket으로 재생했다. CU 도보 9m·6초 도착 대기에서 대치으뜸점 도보 408m·310초로 전환했고, 진행 중 우회전·좌회전 안내가 바뀌었다. 새 목적지에서 GPS 도착 대기 후 `arrived=true, gotHelp=false` 응답을 기록했다. 최초 실호출 기록은 `runtime/ws5-i5-120305/DEMO-001.jsonl`이다.
- [통과] `node --test glasses/tests/sightsos.test.js glasses/tests/sight-sos-session.test.js` 15개 통과. I5 실호출 검증의 도구·웹소켓 라우터는 테스트 대역을 사용했고, `announce` 문장은 서버 로그로 확인했다. 공용 서버의 WS2·WS3 라우터, 실제 Agora A 음성, 안경 HUD 가독성과 야외 GPS는 통합 시 현장에서 확인한다.
- [완료] WS7 HUD 미러 `a3a7380`. `curl -fsS http://localhost:8000/api/state`에서 호출 전 `hud: null`, 실제 호출 후 `{lines, level, ts}`를 확인했다. WebSocket과 API의 문구가 동일하며 `ts`는 epoch ms다.
- [통과] GPS 재생기를 격리 서버의 실제 `/ws/glasses`에 연결했다. 메트로칸 CU 입구에서 대치으뜸점까지 실 TMAP 417m 경로의 GPS 4프레임으로 착용자 도착 확인까지 통과했다. 직선 경로 대역에서는 60m 옆으로 연속 이탈하는 프레임 두 개에서 재조회가 1회 발생했다. 기록은 `runtime/ws5-replay-ws-120904/DEMO-001.jsonl`에 있다.
- [확인] `uv run pytest -q tests/test_gps_replay.py tests/test_nav.py tests/test_nav_flow.py tests/test_hud_mirror.py` 31개 통과. 전체 테스트에서는 당시 110개 통과 후 네이티브 SDK 로그 종료에서 exit 134가 발생했다. `uv run pytest -q tests/test_skeleton.py tests/test_diag.py`로도 15개 통과 후 `spdlog`의 닫힌 로그 파일 오류를 재현했다.
- 안경 대여 시 대본 §4에서 제니스타워 지상 입구 기준 대치으뜸점 도보 안내를 켠다. 목적지·다음 안내·남은 거리 세 줄을 읽을 수 있는지, 안전한 보행 구간을 이동할 때 안내와 거리가 바뀌는지 본다. GPS 오차가 50m를 넘으면 방향 안내가 멈추는지 확인한다.
- 모의 GPS 테헤란로88길 10에서는 첫 목적지의 도착 확인이 바로 뜬다. “다른 데 알려줘”로 대치으뜸점을 선택해 HUD와 카드 목적지가 교체되는지 본다.
- 도착 20m 확인과 두 메트로칸 점포의 실제 출입문 구분은 외부 테스트에서 기록한다. 지상에서 GPS 정확도를 먼저 확인한다.

### 안경 대여 전 가상 보행

1. 시험 서버의 `GPS_MODE=live`, `NAV_MODE=tmap`을 확인한다. `/demo?input=training`에서 모의 GPS임을 표시한다. 가짜 안경으로 SOS를 시작하고 대치으뜸점(`f_be5ce8e4`) 안내를 켠 다음 연결을 닫는다. 제어 WebSocket은 안경 또는 재생기 한 대가 사용한다.
2. CU 대치메트로칸점(`f_dd1b6590`)에서 출발하는 TMAP 경로를 받아 GPS로 재생한다. 아래 명령은 발표용 20m/s로 재생한다. `--speed` 생략 시 1.4m/s다.

   ```bash
   uv run python scripts/gps_replay.py --from f_dd1b6590 --to f_be5ce8e4 --save runtime/ws5_walk.json --speed 20
   ```

3. HUD 다음 안내와 남은 거리가 바뀌는지 본다. 도착 20m 이내에서는 도착 확인을 물어보고, 착용자 응답 뒤에 `confirmed`가 되는지 확인한다. 같은 경로를 다시 시험할 때는 출발점에서 길안내를 새로 시작하고 같은 JSON을 사용한다. 아래 두 명령은 각각 낮은 정확도와 연속 이탈을 재현한다.

   ```bash
   uv run python scripts/gps_replay.py --save runtime/ws5_walk.json --speed 20 --accuracy 80
   uv run python scripts/gps_replay.py --save runtime/ws5_walk.json --speed 20 --jitter 60
   ```

   `--save` 파일이 있으면 TMAP을 조회하지 않고 저장된 좌표를 재생한다. `--jitter 60`은 진행 방향 기준 좌우 60m 오차를 각각 3프레임씩 유지한다. 첫 점과 끝점은 원래 좌표다. 실제 선분에서 40m 이상 벗어난 GPS 두 개가 연속으로 들어오면 `navigation_route_requested`에 `reroute=true`가 남는다.

### 발표 상황판 리허설

공유 서버에서는 회차 시작 전 `POST /api/reset`을 호출한다. CU 입구 GPS(`37.506902, 127.059673`)에서 새 인시던트를 시작하고 발신 없이 대치으뜸점을 목적지로 선택한다. `/demo?input=training`을 열고 기존 가짜 안경 연결을 닫은 뒤 재생한다.

- **대치으뜸점 정상 도착** `uv run python scripts/gps_replay.py --from f_dd1b6590 --to f_be5ce8e4 --save runtime/ws5_rehearsal.json --speed 20 --accuracy 10` → 남은 거리·다음 안내 갱신 → 도착 확인 대기 → 착용자 도착 확인.
- **보행 중 이탈·재조회** `uv run python scripts/gps_replay.py --from f_dd1b6590 --to f_be5ce8e4 --save runtime/ws5_rehearsal.json --speed 20 --accuracy 10 --jitter 60` → 연속 이탈 → 경로 재조회(`navigation_route_requested`, `reroute=true`) → 새 도보 경로 수신.

격리 루프백 서버에서 두 명령을 실제 TMAP과 안경 WebSocket으로 검증했다. 정상 보행은 재조회 0회로 도착 확인, 이탈 보행은 약 5.5초에 첫 재조회와 새 경로 수신을 확인했다. 60m 오차를 끝까지 주면 재조회가 반복되며 이번 실행은 6회였다. 로그는 `runtime/ws5-rehearsal-check-122336/`에 있다.

### 발표 상황판 지도

- `03b8f43`의 `GET /api/nav/route`는 활성 TMAP 경로의 `[lng, lat]`와 `route_id`를 반환한다. 일시정지·도착·경로 조회 중에는 빈 좌표를 반환하고 같은 목적지의 재조회로 경로가 채택되어도 ID가 바뀐다. 계약과 라우터 등록은 lead의 `029641f`에 반영됐다.
- `e2d949c`의 지도는 고정 Leaflet 1.9.4 CDN과 OpenStreetMap 래스터, 실제 TMAP 경로선, 현재 위치와 목적지 마커를 쓴다. Chrome 1920×1080 및 390px에서 화면, 이탈 시 경로 제거·복귀, CDN 장애 시 기존 패널 동작을 확인했다. 1080p 캡처는 `runtime/ws5-demo-map/1920x1080.png`에 있다. `/demo?mode=record`에서는 CDN·타일·경로 API 요청이 모두 0건이었다. [OpenStreetMap 타일 출처](https://www.openstreetmap.org/copyright)
- `uv run pytest -q tests/test_nav_route.py tests/test_nav_flow.py tests/test_hud_mirror.py` 8개 통과. G1 공유 서버는 재시작하지 않았고 WS1과 WS7에 API·화면 변경을 각각 전달했다.

### 14:10 야외 보행 · 제니스타워 지상 입구 출발

13:49 KST에 제니스타워(역삼로 557) TMAP 입구점 `37.505071, 127.064157`로 재조회했다. 공식 목록에서 대치으뜸점이 직선 **414m**, 메트로칸 두 점포가 **445m**다. 이 출발점은 1.5km 이내에 공식 지정 시설이 있어 편의점 POI 예비 목록 전환 조건에 해당하지 않는다. 등록 자료의 점포 영업 여부는 미확인이다.

1. **최초 목적지 안내와 도착** — 지상 입구에서 안경 GPS 확인 후 대치으뜸점 `f_be5ce8e4`(삼성로76길 16) 선택. TMAP 실응답 **454m · 5분 27초**. 역삼로 399m 후 `국밥집며느리 대치댁` 지점 우회전, 남은 55m 안내가 바뀌는지 본다. 목적지 20m 이내에서 도착 확인 질문, 착용자 답 뒤 `confirmed`와 점포 입구를 확인한다.
2. **다른 건물로 목적지 교체** — 같은 출발점에서 대치으뜸점 안내가 뜬 뒤 “다른 데 알려줘”로 CU 대치메트로칸점 `f_dd1b6590`(테헤란로88길 10, 110호)을 선택한다. 입구 기준 TMAP 실응답 **640m · 7분 52초**. 지도와 HUD의 목적지 교체를 확인하고, 역삼로 288m 후 `이마트24 대치휘문점` 지점 우회전 안내와 메트로칸 입구를 확인한다. 움직인 뒤 교체하면 그 GPS에서 새 경로를 계산한다.

두 회차 모두 `GPS_MODE=live`, `NAV_MODE=tmap`. GPS 오차가 설정 기준(기본 80m)을 넘으면 마지막 방향과 오차 표시를, 150m를 넘으면 안내 일시정지를 확인한다. 발신은 사람 신호가 있을 때만 한다.

### 14:09 야외 피드백 반영

- `NAV_VOICE=1`에서 새 안내 단계와 갈림길 30m 이내 첫 유효 GPS에 짧게 안내한다. 이미 30m 안에 들어온 상태에서 새 단계가 잡히면 한 문장으로 합친다. TMAP 재조회에 성공하면 “길을 다시 찾았어요”를 한 번 전한다. 통화 시작부터 연결 중에는 Agora `IGNORE` 우선순위를 쓴다. [Agora 우선순위 문서](https://docs.agora.io/en/ai/release-notes)
- `NAV_MAX_ACCURACY_M=80` 기본. 기준 초과부터 150m까지 최신 방향 대신 마지막 유효 HUD 1·2줄과 `위치 오차 큼 · ±Nm`을 표시하고 새 방향 음성·화살표·GPS 도착 판정은 멈춘다. 150m 초과 시 전체 위치 안내를 일시정지한다. 이탈 조건은 거리 > max(40m, 정확도)다.
- 다음 TMAP 갈림길 60m 이내에는 HUD WS와 `/api/state.hud`가 같은 `turn={dir,dist_m}`을 반환한다. 10시·2시 회전은 완만한 좌·우로 표시한다. 정상 경로 밖 상태나 기준 초과 오차에서는 `turn=null`. WS1·WS7과 규격을 공유했다. [TMAP 회전 코드](https://tmap-skopenapi.readme.io/reference/%EA%B2%BD%EB%A1%9C%EC%95%88%EB%82%B4-%EC%83%98%ED%94%8C%EC%98%88%EC%A0%9C)
- 격리 서버의 실제 안경 WebSocket에서 `gps_replay --accuracy 80`으로 GPS 16프레임을 전송했다. 새 우회전 안내 1회, 25m 앞 우회전 예고 1회, 새 좌회전과 21m 예고 각 1회, 도착을 확인했다. A 음성 전달 대역은 모두 `IGNORE`를 받았다. 공유 서버는 재시작하지 않았다.
