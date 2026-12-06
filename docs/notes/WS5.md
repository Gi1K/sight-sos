# WS5 · 안심지킴이집과 도보 안내

## 작업 큐

- [완료] E1 `uv run python scripts/build_facilities.py` → 강남구청 목록의 116곳 저장. 원본 `운영여부` 값은 공란 116건이라 모두 미확인(`null`). CU 대치메트로칸점과 세븐일레븐 메트로칸점 모두 테헤란로88길 10, TMAP 건물 입구 좌표 `37.506902, 127.059673`으로 확인했다. CU 상세주소는 110호, 세븐일레븐 상세주소는 신안메트로칸이다. [강남구청 안심지킴이집 목록](https://www.gangnam.go.kr/contents/womansafe/2/view.do?mid=ID06_04162204)
- [완료] E2 근처 후보를 하버사인 거리순으로 반환한다. `find_help_places(exclude_current=True)` 통합 테스트에서 메트로칸 두 점포를 모두 제외하고 세븐일레븐 대치으뜸점이 첫 후보로 나왔다.
- [완료] E3 TMAP WGS84 GeoJSON 보행 경로 파서. 삼성역 fixture에서 안내점 7개와 도보 511m·451초 확인. 오류 응답·시간 초과·빈 경로는 `RouteUnavailable`.
- [완료] E4 `uv run pytest tests/test_nav.py tests/test_facilities.py` → 16개 통과. 선분 중간을 지나는 가상 보행에서 남은 거리가 줄고 목적지 20m 이내에서 도착 판정. 이탈 40m 이상이나 정확도 50m 초과에서는 방향 안내를 중단한다. `hub.register_glasses`로 연결한 가짜 수신기에서 출발·우측 횡단보도·정확도 경고·도착 HUD 프레임 4개를 확인했다. 각 프레임은 3줄·줄당 16자 이내이며 정적 모드는 직선거리를 표시한다.
- [완료] E5 `uv run python scripts/smoke_tmap.py` → 모의 GPS에서 CU 대치메트로칸점까지 직선 12m, TMAP 도보 9m·6초. 출발 위치가 도착 반경 안이므로 HUD 첫 상태는 도착 확인이다. 다음 안내 재현에는 `--other-building`을 사용한다. `--save`의 기본 저장 위치는 `runtime/tmap_smoke.json`이며 경로를 지정할 수 있다.
- [완료] E6 `TMAP_SEARCH_OPTION=0 uv run python scripts/smoke_tmap.py --other-building --save runtime/ws5_option0.json`과 옵션 4를 실호출. 두 응답이 바이트 단위로 같았다. 도보 408m·310초, 경로점 13개, 안내점 4개. 첫 HUD는 `→ 세븐일레븐 대치으뜸점 / 보행자도로를 따라 56m 이동 / 남은 408m`. 삼성역 옵션 0·4 준비 fixture도 동일하다. 이 두 구간의 결과로 옵션 0을 유지한다.
- [완료] E7 주최 측 등록 안내에 나온 제니스타워 4층과 외부 테스트 출발 후보인 건물 입구 주변 목록을 아래에 기록했다. TMAP 입구점과 현장 출입문 일치 여부는 실기기 대본 항목으로 남긴다.
- [검증 완료·연결 대기] E8 [TMAP 공식 역지오코딩 문서](https://tmap-skopenapi.readme.io/reference/reversegeocoding)와 [응답 필드 문서](https://tmap-skopenapi.readme.io/reference/%EC%A7%80%EC%98%A4%EC%BD%94%EB%94%A9-%EC%83%98%ED%94%8C%EC%98%88%EC%A0%9C)에 따라 모의 GPS로 `GET /tmap/geo/reversegeocoding`을 실호출했다. `version=1`, `coordType=WGS84GEO`, `newAddressExtend=N`, `appKey` 헤더로 HTTP 200. `A03`은 `테헤란로88길`과 빈 `buildingIndex`를 반환했고, `A04`는 `서울특별시 강남구 테헤란로88길 10 신안메트로칸`, `buildingIndex=10`, `mappingDistance=29.11`을 반환했다. `A10`의 `fullAddress`에는 행정동·지번·도로명 주소가 함께 들어갔다. 현재 카드 계약의 주소 근거는 시설 주소다. 시설 주소 추정이 없을 때 `A04` 결과를 `부근`으로 보강하는 변경 요청을 남겼다.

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
- 안경 대여 시 대본 §4에서 제니스타워 지상 입구 기준 대치으뜸점 도보 안내를 켠다. 목적지·다음 안내·남은 거리 세 줄을 읽을 수 있는지, 안전한 보행 구간을 이동할 때 안내와 거리가 바뀌는지 본다. GPS 오차가 50m를 넘으면 방향 안내가 멈추는지 확인한다.
- 모의 GPS 테헤란로88길 10으로 전환했다면 첫 목적지에서 도착 확인이 바로 뜬다. “다른 데 알려줘”로 대치으뜸점을 선택해 HUD와 카드 목적지가 교체되는지 본다. 현재 모의 GPS가 고정된 동안에는 보행 진척 확인에 별도의 GPS 재생 입력이 필요하다.
- 도착 20m 확인과 두 메트로칸 점포의 실제 출입문 구분은 외부 테스트에서 기록한다. 지상에서 GPS 정확도를 먼저 확인한다.
