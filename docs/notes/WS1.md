# WS1 · 안경 설치와 현장 확인

## 야외 보행 미니맵 · 최신 Studio 업로드

**전체 업로드 파일은 `glasses/sight-sos-4df69a4.aix`다.** 안경의 위치 정확도가 50m 이하이면 지도 중앙에 밝은 녹색 점을 표시한다. 직전 표시 위치에서 10m 이상 이동하거나 5초가 지난 뒤 새 좌표가 있으면 지도가 따라간다. 지나온 경로는 흐리게 표시한다. GPS 정확도가 떨어지거나 타일 조회에 실패하면 마지막으로 표시한 지도를 유지한다.

격리된 Ink 미리보기에서 같은 경로를 정확도 4m로 64m 이동시켰다. 지도 중심과 경로 색상이 바뀌었고, 같은 타일 안에서 추가 요청은 0회였다. 작은 GPS 흔들림, 정확도 65m, 새 타일 HTTP 503에서 지도 영역이 직전 화면과 픽셀 단위로 일치했다. `npm --prefix glasses run check` 테스트 174개·타입·포맷 통과. `aix check` 오류 0개, 기존 마이크 경고 1개. 공유 서버 호출 없이 검증했다. SHA-256은 `406bccee99f7502bc0d8a46d59a9641a8b05e40a76740fe634876eb08725d7df`다.

## 이전 동결본 · 야외 갈림길 HUD

**업로드 파일은 `glasses/sight-sos-4fa403a.aix`다.** 커밋 `4fa403a`에서 빌드한 481,491바이트 패키지다. SHA-256은 `a808a34a5b99ae25182252e64b3e1cd1dc4b03397f39c28ba60aac547edbe32a`. 앱 이름은 SIGHT SOS, provider는 `sight-sos`다.

### Studio 붙여넣기용 변경 파일 목록

현재 Studio 판 `runtime/SIGHT-SOS.aix`와 새 AIX를 각각 풀어 모든 파일의 내용을 비교했다. 기준 파일의 SHA-256은 `2daa0abc30cba80faa2d31441f98e636759f531d2b03f4f0978e74b78bb02138`. Studio 편집기에서는 아래 경로의 전체 소스를 붙여넣는다. 각 링크는 커밋 소스이며 경로는 Studio 프로젝트 루트 기준이다.

| 작업 | Studio 경로 |
|---|---|
| 교체 | [lib/sightsos/control.js](../../glasses/examples/agent/lib/sightsos/control.js) |
| 교체 | [lib/sightsos/hud.js](../../glasses/examples/agent/lib/sightsos/hud.js) |
| 교체 | [lib/sightsos/index.js](../../glasses/examples/agent/lib/sightsos/index.js) |
| 신규 | [lib/sightsos/route-map.js](../../glasses/examples/agent/lib/sightsos/route-map.js) |
| 신규 | [lib/sightsos/turn.js](../../glasses/examples/agent/lib/sightsos/turn.js) |
| 교체 | [pages/call/index.ink](../../glasses/examples/agent/pages/call/index.ink) |

패키지 비교에서는 위 여섯 파일에 더해 `META-INF/aix/manifest.json`과 `VERSION` 두 파일의 내용이 달라졌다. 두 파일은 AIX가 빌드할 때 생성한다. 삭제된 파일은 0개다.

### 야외에서 확인할 화면

- WS5가 `level=nav` 및 `turn={dir, dist_m}`를 보내면 미니맵 아래 오른쪽에 전용 칸을 둔다. 480×352 화면 기준으로 110px 영역에 100% 녹색 도형을 그리고, 바로 밑에 거리를 표시한다. 15m부터 0m까지는 도형 밝기가 0.5초마다 바뀌고 거리 숫자는 계속 밝다. 도착 확인 대기는 깃발과 0m, 확정된 info 프레임은 도형을 지운다.
- `turn`이 없거나 null, 경고, 60m 초과이면 도형을 숨긴다. GPS 오차·이탈·재조회 판정은 WS5가 담당한다. [실제 Ink 미니맵과 우회전 23m](../../glasses/tests/hud-shots/junction.png) · [좌·우·직진·유턴 / 완만한 좌·우·횡단보도·도착](../../glasses/tests/hud-shots/junction-signs.png)
- **검증**은 `npm --prefix glasses run check` 172개·타입·포맷 통과, `aix check glasses/examples/agent` 오류 0개, 기존 마이크 정적 분석 경고 1개. 격리 `aix preview`에서 실제 지도 타일과 여덟 도형을 확인했고, 15m 연속 캡처에서 화살표 녹색값 255→61→255, 거리 255 유지를 확인했다. 448×170에서도 거리·안내 세 줄·하단 조작이 읽혔다. 야외 렌즈 시인성은 Studio 동기화 후 착용자가 확인한다.

- **WS5 서버 연동**은 커밋 `08c1d5a`의 GPS 회귀 시험을 격리 실행하고 실제 허브 HUD 12프레임을 안경의 `presentHud`에 전달해 모두 통과했다. 우회전·좌회전·도착 0m, GPS 오차에 따른 화살표 해제를 확인했다. 현장 사용은 이 서버 커밋 적용과 Studio 동기화가 필요하다.

## 이전 동결본 · 14:00

**14:00 동결본은 `glasses/sight-sos-17ceaa9.aix`다.** 13:53에 커밋 `17ceaa9`의 소스로 패키징해 lead에게 전달했다. 같은 계정의 Studio에 이 파일을 올린 뒤 Hi Rokid에서 동기화한다. 앱 ID, 이름 `SIGHT SOS`, 한국어 설명, provider `sight-sos`를 확인했다. 안경용 데모 토큰이 포함된 팀 비공개 빌드다.

## 야외 시험 인계

| 항목 | 동결본에서 확인한 동작 | 실안경 확인 |
|---|---|---|
| 촬영과 GPS | 앱이 배경이면 “화면을 열어 주세요”. 요청 기한 안에 복귀하면 같은 ID로 한 번 재시도한다. GPS (0,0)은 보내지 않는다. | 앱을 앞으로 가져오고 같은 ID의 사진 한 장과 첫 유효 GPS를 확인한다. |
| 자동 신고 HUD | 서버가 보낸 “자동 신고 10초”부터 “자동 신고 1초”까지와 “취소: '취소'라고 말하기”를 표시한다. 다음 프레임이 “자동 신고 취소됨” 또는 “테스트 신고 발신”이면 그 문구로 바뀐다. 타이머·발신은 서버가 담당한다. 기본 `AUTO_CALL=0`이면 카운트다운이 오지 않는다. | 켜진 시험에서 초 수와 취소 문장의 작은따옴표가 야외에서 읽히는지 확인한다. |
| 통화와 역질의 | 연결 중·연결됨·실패·종료를 표시한다. 역질의는 “전화 상대 질문 / 건물번호 확인 / 찍어도 될까요?” 세 줄이다. | 질문과 통화 상태가 한눈에 보이는지 확인한다. |
| 길안내 미니맵 | WS5 `03b8f43`의 실제 `GET /api/nav/route`를 격리 서버에 붙였다. 활성 TMAP 경로 13개 좌표를 GPX로 겹치고 도보 안내 세 줄 위에 작게 그린다. 일시정지·도착 확인·빈 경로·타일 조회 실패·세로 공간 부족 시 텍스트 안내를 유지한다. | 핫스팟에서 경로선, 화살표, 16번째 글자 “동”, 남은 거리를 읽는다. |

- [카운트다운 화면](../../glasses/tests/hud-shots/countdown.png) · [통화 중 역질의 화면](../../glasses/tests/hud-shots/evidence.png) · [동결본의 408m 미니맵](../../glasses/tests/hud-shots/minimap.png)
- **검증**은 `npm --prefix glasses run check` 테스트 171개, 타입·포맷 통과. `aix check glasses/examples/agent` 오류 0개, 기존 마이크 정적 분석 경고 1개. 격리된 `aix preview`에서 배경 타일 4개의 HTTP 200을 먼저 확인했고, 최종 앱 화면에서도 경로 API와 실제로 그리는 MVT 타일 2개가 HTTP 200이었다. 도보 → 일시정지 → 도착 확인 → 도보 전환을 확인했다. 통화와 촬영 시험은 공용 서버에 보내지 않았다.
- **빌드**는 480,137바이트, SHA-256 `39d669299e063bc8c8cec395b0376bafd8036a5195fb6f1d8cecef748624f327`. 미니맵은 `5fb1f3b`, 카운트다운은 `17ceaa9`, 촬영·GPS는 `55f30b8`·`a623fb9`다.

**13:54 실안경 첫 업로드** — 요청 `71f2c46a`. 13:54:47에 실안경 Ink 0.21.0-rc의 `POST /api/photo`가 HTTP 200을 받았고, 같은 ID로 `capture` → `photo` (`rokid_camera`) → `card`가 기록됐다. WS4에 요청 ID를 전달했다. 이 기록에서 설치 빌드와 비활성 화면 복귀에 따른 재시도 여부는 확인되지 않았다.

## 기기를 받기 전

저장소 루트에서 실행한다. FastAPI와 ngrok은 lead가 관리한다. Node 22 이상과 Chrome이 필요하다. Chrome은 레시피의 RTM 자막·사진 중계에 쓰인다.

```sh
npm --prefix glasses run example:pack
npm --prefix glasses run example:server
```

- 세션 서버는 기본 포트 `8787`에서 요청을 받는다. 안경은 `PUBLIC_BASE_URL`의 `/voice/*` 프록시와 `/ws/glasses`에 연결된다. 빌드와 서버가 저장소의 `server.config.settings`에서 각각 필요한 값을 읽는다. 데모 토큰이나 공개 도메인을 바꾸면 AIX를 다시 빌드한다.
- 정상 빌드에 `lib/sightsos/`, `pages/call/index.ink`, 위치·마이크·카메라·인터넷 권한이 들어간다. 패키지 내용을 확인할 때는 `aix list glasses/seoul-guide.aix`를 쓴다.
- 동기화는 같은 Global 계정으로 진행한다. AIX를 Studio의 해당 에이전트에 올려 테스트 버전을 빌드하고, Android Hi Rokid에서 페어링된 안경으로 동기화한다. USB 개발 모드에서는 `aix install glasses/seoul-guide.aix`로 같은 파일을 설치할 수 있다. [Rokid AIUI Studio Global](https://aiui-global.rokid.com/)

## 기기를 받으면

1. [기기 10분 대본](../10_DEVICE_TEST.md) 순서대로 ADB 연결과 로그 수집을 먼저 시작하고 자가진단을 실행한다. 권한 프롬프트를 확인하고 템플 버튼을 짧게·길게 눌러 이벤트를 기록한다.
2. HUD 시안에서 한글, 화살표, 경고 기호와 세 번째 줄을 실내·창가에서 읽어 본다. SIGHT SOS를 열어 **안경 연결** 표시를 확인한다.
3. **대화 시작**을 누르고 마이크를 허용한다. 한국어 인사를 듣고 “누가 따라오는 것 같아. 도와줘.”라고 말한다. lead는 `/api/state`의 A 등록, `startSOS` 인자와 최신 GPS를 확인한다. 같은 세션에 `announce("테스트예요")`를 보내 안경으로 들리는지도 확인한다.
4. CU·세븐일레븐·가림 표지를 차례로 확인한다. 새 촬영마다 요청 ID·셔터 시각·저장 파일·카드 결과를 맞춘다. 소리가 연결된 상태에서 **사진 찍기**로 수동 촬영도 한 번 확인한다.
5. 전화 상대가 건물번호를 요청하면 착용자가 동의한 뒤 **추가 확인 촬영**이 표시되는지, 새 사진으로 B가 답하는지 확인한다. 거절했을 때 촬영이 없어야 한다. 대화 중 스와이프로 **자막** 또는 **종료**를 선택하고 탭한다.

## Mac 검증 기록 · 12월 6일

| 확인 항목 | 결과 |
|---|---|
| 한국어 음성 | 격리된 FastAPI 프록시·실제 A 등록 라우트·레시피·실제 Agora에 Mac aiortc로 접속했다. WS3 설정 응답은 계약형 한국어 대역을 사용했다. 예약 201, WHIP 201, A 시작 200, 등록 확인, 한국어 양측 이력과 수신 음성(최대 프레임 RMS 5365), 종료 200. 시험 발화는 위치 질문이다. `glasses/tests/whip_smoke.py`로 공용 서버에서도 같은 검사를 실행할 수 있다. |
| 서버에서 보내는 음성 | 같은 등록 경로로 얻은 A에 실제 Agora `speak("테스트예요.")`를 보냈다. 마이크 입력은 무음, 요청은 HTTP 200, Mac 수신 음성의 전사에서 “테스트”를 확인했다. lead의 `announce` → WS3 서비스 → 안경 스피커 경로는 공동 확인 대상이다. |
| 자막·사진 중계 | 앱과 같은 `captionMode=relay`로 다시 접속했다. Chrome RTM 연결, 실제 자막 수신, 한국어 양측 이력, 음성 수신(RMS 5807), 종료 200. 수동 사진 경로로 보낸 훈련 이미지 한 장은 RTM 수신 확인 200, 실제 WS4 업로드 파일과 전송 바이트 일치. |
| 시작 계약 | Node 시험에서 설정 조회 → Agora SDK가 직렬화한 BYOK 속성·이미지 입력·로컬 도구 뒤 서버 도구 → `sos-glasses` / `1000` 등록을 확인했다. 중복 시작은 한 번만 실행하고 등록 실패 시 생성된 A를 종료한다. |
| 촬영과 제어 | 제어 채널 재접속은 1→2→5초, 새 GPS 전달은 최대 1Hz다. 자동 촬영은 서버 요청 ID를 유지하고 카드 업로드 성공 뒤 `capture_done`을 보낸다. 음성 세션이 있으면 같은 노출을 RTM에도 보낸다. 수동 촬영은 `examples/server/http.js`의 `/voice/sessions/:id/photo` → `sessions.js`의 `sendPhoto`에서 같은 이미지와 기기 셔터 시각을 카드 서버로 전달한다. |
| 자동 촬영 통합 시험 | 격리된 서버에서 시험 WS와 모의 GPS·카메라를 실제 안경 제어 모듈에 붙였다. 실제 WS4 `/api/photo`에 JPEG 4장이 원본 그대로 저장됐고, 요청별 `capture_done` 4회, GPS 갱신과 마지막 HUD 수신을 확인했다. 저장본으로 실제 VLM·카드 함수를 별도 실행한 결과 CU 일치, 가림 판독 불가, 주소판 10 판독. 세븐일레븐은 한 번 “메트로광장점”으로 오독해 공식 시설 미일치였다. G2 기기 판정은 3개 표지로 다시 확인한다. |
| HUD | Ink 0.21.1에서 480×352 도보 안내 3줄과 448×170 대기 화면을 렌더링했다. 실제 녹색 미리보기 픽셀로 스와이프 후에도 버튼 글자가 보이는지, 뒤로가기가 세션 정리 후 화면을 닫는지 확인했다. 통화 상태·추가 질문 문구는 서버의 `hud.lines`를 표시한다. |
| 검증 명령 | `npm --prefix glasses test` 154개 통과. `npm --prefix glasses run check`에서 타입·포맷 검사도 통과. `aix check glasses/examples/agent` 오류 0개. 레시피 SDK의 동적 마이크 제약에 정적 분석 경고 1개가 있으며 마이크 권한은 선언돼 있다. |

**실기기 판정 대기** — Hi Rokid 동기화, WHIP 인사·음질·말 끊기, 서버 알림 청취, 도메인 등록 필요 여부, GPS 첫 측정, 셔터 지연, 한글·기호와 야외 밝기, 템플 키 코드. 긴 누름은 같은 `GlobalHook`의 누름과 뗌 사이 800ms로 구현했다. 기기에서 두 이벤트가 모두 오는지 대본에 따라 확인한다.

**예비 작업** — A7 bridge 예비 음성은 아래 별도 빌드에서 기기 대기 중이다. A9 활성 경로의 배포와 검증 결과는 위 야외 시험 인계에 기록했다. A8 설치·동기화 절차는 이 문서 앞부분에 있다.

**인계** — 레시피 서버는 포트 `8787`에서 실행 중이다. 마지막 확인 시 공용 `/ws/glasses`와 `/api/agent-a-config` 라우터, L5 동의 후 촬영 흐름은 통합 대기였다. Herdr로 lead에 완료 범위와 세븐일레븐 오독 사례를 전달하고 다음 공용 작업 배정을 요청했다.

## I5 · WS5 경로 프레임과 실제 안경 HUD

WS5가 저장한 TMAP 보행자 응답 `runtime/ws5_option0.json`을 `tmap.parse_route`로 읽고 출발점, 같은 지점에서 GPS 정확도 80m, 목적지 좌표를 차례로 `nav.progress`에 넣었다. 각 `nav.hud_lines` 결과를 실제 통화 페이지에 전달해 Ink 0.21.1의 480×352 녹색 화면으로 렌더링했다. 아래 그림은 왼쪽부터 보행, 일시정지, 도착 확인 화면이다. [세 화면 원본](../../glasses/tests/hud-shots/i5.png)

| 상태 | 첫 줄 | 둘째 줄 | 셋째 줄 |
|---|---|---|---|
| 도보 안내 · nav | → 세븐일레븐 대치으뜸점 | 보행자도로를 따라 56m 이동 | 남은 408m |
| 위치 오차 80m · warn | 세븐일레븐 대치으뜸점 | 위치 정확도 낮음 | 안내를 잠시 멈출게요 |
| 도착 확인 · nav | 세븐일레븐 대치으뜸점 | 도착했나요? | 도움을 받았나요? |

- 보행 프레임은 공백을 포함해 **13·16·7자**다. 미리보기에서 첫 줄의 화살표, 둘째 줄 마지막 “이동”, 셋째 줄 “남은 408m”가 모두 보였다. 일시정지 화면에는 경고 기호와 점선이 생기고 이전 보행 지시가 사라졌다. 도착 화면은 착용자에게 두 가지를 묻는다.
- **기기 대본 §4에 이어 확인할 항목** — 같은 408m 경로를 켜고 안경 렌즈에서 `→`와 16번째 글자 `동`을 읽는다. 창가에서 셋째 줄이 보이는지 확인한다. GPS 오차 50m 초과 시 이전 방향 대신 일시정지가 표시되는지, 목적지 20m 안에서 도착 확인 문장이 나오는지 확인한다.
- 재현은 `uv run python glasses/tests/i5/preview.py runtime/ws5_option0.json /tmp/ws1-i5`로 프레임을 만들고 `INK_WEB_DIST=<Ink 0.21.1 경로> INK_HUD_FRAME=/tmp/ws1-i5/walk.json INK_HUD_SCREENSHOT=/tmp/ws1-i5/walk.png npm --prefix glasses run test:ink`를 실행한다. 다른 두 상태는 `pause.json`, `arrival.json`이다.

## A9 · 저장된 TMAP 경로를 지도에 그린 결과

**TMAP 자체의 공개 MVT 직접 주소는 미확인.** TMAP 개발자 가이드는 Vector Map SDK와 REST API를 제공한다. Rokid의 지도 컴포넌트는 `{z}/{x}/{y}` 타일과 GPX 오버레이를 지원한다. [TMAP 개발자 가이드](https://tmapapi.tmapmobility.com/) · [Rokid 지도 문서](https://open.rokid.com/aiui/components/location-components/map?lang=en-US&version=0.20.0)

**대체 배경지도 주소는 OpenFreeMap 공식 배포 자료에서 확인했다.** 공식 가이드의 Liberty 스타일 → 벡터 소스 → TileJSON의 `tiles[0]` 순으로 찾았다. 점검 당시 템플릿은 `https://tiles.openfreemap.org/planet/20261122_124456_pt/{z}/{x}/{y}.pbf`였고, 강남구 타일의 HTTP 200과 `application/vnd.mapbox-vector-tile` 응답을 확인했다. 재현 도구는 실행할 때 TileJSON에서 현재 버전을 읽는다. [공식 시작 가이드](https://openfreemap.org/quick_start/) · [스타일](https://tiles.openfreemap.org/styles/liberty) · [벡터 TileJSON](https://tiles.openfreemap.org/planet)

실제 TMAP 408m 경로의 13개 점을 GPX 트랙으로 변환했다. `aix check /tmp/ws1-i5/map` 진단 0건, `aix preview /tmp/ws1-i5/map`에서 네 개 타일 HTTP 200과 검정·녹색 지도 위 밝은 경로선·양 끝점을 확인했다. 화면 하단에 “TMAP 경로 재생”과 배경지도 출처를 표시했다. 이 시점에는 저장 경로 재생용 시험 프로젝트로 확인했다. 이후 WS5 경로 API를 연결해 야외 시험용 동결본에 반영했다. [경로 화면 원본](../../glasses/tests/hud-shots/route.png) · [lead 결정](../CHANGE_REQUESTS.md)

## 공용 :8000 · WS2 실라우터 인계

WS2 커밋 `2ef4440` 이후 공용 `127.0.0.1:8000`에서 `uv run python glasses/scripts/sight_sos.py control-smoke`를 실행했다. Mac Node에서 **배포 앱의 `createSightSos`와 `createControlChannel`**을 로드해 기본 WebSocket·HTTP를 사용했다. 실제 안경 카메라에 해당하는 호스트 API는 Mac에 없다.

- 초기 접속에서는 다른 레인이 판독을 마친 인시던트가 있어 새 SOS 전송을 보류했다. 이후 새 상태에서 `DEMO-001` / `0ac72f67`로 제어 경로를 먼저 확인했다.
- **lead 지정 슬롯 `DEMO-002`** — 제어 채널에서 `hello_ack`를 받은 뒤 키 SOS를 한 번 보냈다. 실제 `capture(purpose=initial, request_id=97ffa0dd)`를 받았고, 같은 요청 ID가 서버 인시던트에 기록됐다. HUD는 “SIGHT SOS / 대기 중” → “SOS 시작 / 사진·위치 확인 중” → “사진 못 받음 / 위치로 계속” 순서였다. 마지막 경고는 서버의 `/api/state.hud`와 일치했다.
- 기기 카메라가 없어 앱이 `capture_done(ok=false)`를 반환하고 서버가 `capture_status=failed`를 기록했다. 이번 스모크의 통과 범위는 제어·촬영 명령·실패 응답·HUD다. 연결을 닫은 뒤 `glasses_connected=false`를 확인하고, WS7과 lead에 차례를 넘겼다.

## A6 · 통화 상태, 역질의, 한국어 캡션

격리된 프로세스에서 `flow.on_call_status`와 `_evidence_flow_ask`가 보낸 실제 HUD 프레임을 수집해 통화 페이지로 전달했다. 통화 상태는 “신고 전화 연결 중” → “신고 전화 연결됨”, 실패 시 “전화 연결 실패”, 종료 시 “신고 전화 종료”로 표시한다. 길안내·자막·질문 화면으로 바뀌면 머리글에 마지막 통화 상태가 남는다. 건물번호 역질의는 “전화 상대 질문 / 건물번호 확인 / 찍어도 될까요?” 세 줄을 강조한다. 동의 대기 중 새 길안내가 들어오면 질문을 머리글에 남기고 새 안내 세 줄을 보여 준다.

WS3의 한국어 설정에서 ASR `ko-KR`과 인사말 “안녕하세요, 곁에 있을게요. 무슨 일 있으면 바로 말해 주세요.”를 확인했다. 이 문장을 자막 프레임으로 넣어 실제 Ink 480×352 화면에서 화자 라벨 “동행 안내”와 한글 줄바꿈을 확인했다. 아래 오른쪽은 인사말이 표시되는 중간 프레임이다. [통화 상태·질문·인사말 화면](../../glasses/tests/hud-shots/call-evidence.png)

## A7 · bridge 예비 음성

- 앱은 `/api/state.settings.glasses_audio`로 모드를 확인한다. `bridge`이면 서버 PCM을 재생하고 템플 확인 또는 탭으로 **마이크 켜기/끄기**를 조작한다. 마이크 사용은 녹음 권한이 있는 사용자 입력에서 시작한다. 화면을 숨기거나 닫을 때, 연결이 끊기거나 모드가 바뀔 때 녹음 트랙과 재생 자원을 정리한다. `audio_reset`은 재생 대기분을 지운다.
- Ink 0.21.1 가상 마이크에서 16kHz를 요청했지만 WAV 헤더의 실제 값은 48kHz였다. wx 녹음 콜백은 이 헤더를 제거한다. 앱은 Web `MediaRecorder(audio/wav)` 출력의 샘플레이트와 채널 수를 읽고 모노 16kHz로 변환한다. 매번 **100ms = 3,200바이트**, 부호 있는 PCM16LE 바이너리로 보낸다. 소켓이 밀리거나 끊어지면 이전 음성은 보내지 않는다. [Rokid 미디어 캡처](https://open.rokid.com/aiui/api/media/media-capture?lang=en-US)
- 같은 미리보기에서 `AudioPlayer({format:'pcm'})`은 16kHz·1채널을 보고했지만 실제 스트림에서는 오류가 나고 재생 시각이 0에 머물렀다. 패키지는 Web Audio의 16kHz 단일 채널 버퍼로 각 프레임과 짧은 끝 프레임을 오디오 시계에 순서대로 예약한다. 반이중 억제는 WS2가 담당한다. [Rokid Web Audio](https://open.rokid.com/aiui/api/media/web-audio?lang=en-US)
- **양방향 확인** — `INK_WEB_DIST=<Ink 0.21.1 경로> uv run python glasses/tests/ink/bridge_loopback.py`. 임시 루프백 포트에 실제 WS2 라우터를 띄우고 Agora 쪽만 메모리 수신기로 교체했다. 브라우저 48kHz·640Hz 입력을 보냈을 때 서버가 반이중 게이트 이후 3,200바이트 프레임에서 640Hz를 측정했다. 반대 방향으로 DEBUG_TONE 16,000샘플의 440주기를 수신했고, 스피커 출력 직전 분석기의 최대 주파수 대역은 약 445Hz였다. 기기 렌즈·스피커·마이크의 체감은 아래 대본에서 확인한다.
- `npm --prefix glasses run check` 160개 테스트, 타입·포맷 확인. `aix check glasses/examples/agent` 오류 0개, 기존 레시피의 동적 마이크 제약에 AIX028 경고 1개. `npm --prefix glasses run example:pack -- sight-sos-a6-a7.aix`로 같은 앱 ID의 **별도 설치 파일**을 생성했다. WS1의 이 변경은 안경에만 배포한다.

### 기기 10분 대본 §4 추가 항목 · lead 시작 신호 후

1. **WHIP G1**은 진행 중인 동기화 빌드에서 먼저 판정한다. A6/A7을 확인할 순서가 되면 `glasses/sight-sos-a6-a7.aix`로 업데이트한다. WHIP에서 한국어 인사말과 자막 화자 “동행 안내 / 내가 한 말”을 확인한다.
2. **A6**는 모의 상태 프레임으로 연결 중·연결됨·실패·종료 각 문구를 읽는다. 역질의에서 “건물번호 확인 / 찍어도 될까요?”를 읽고, 거절 뒤 질문이 사라지는지 확인한다. 실제 훈련 통화가 필요한 G4는 사람의 실통화 시작 신호에 따른다.
3. **A7**은 lead가 `GLASSES_AUDIO=bridge`, `DEBUG_TONE=1`을 적용한 차례에 확인한다. 앱을 열어 1초 시험음을 듣고 **마이크 켜기**를 누른 뒤 “지금 들려요?”라고 묻는다. 서버의 `mic_frames`·`mic_dropped`와 착용자의 답변 청취, 말끝·메아리·지연을 기록한다. 마이크를 끄고 다시 켠 뒤, 앱을 닫고 녹음·재생이 함께 끝나는지 확인한다. 공용 서버 리셋 및 모드 복원은 lead의 지정 순서를 따른다.

**Studio 업로드용 A6/A7 빌드** — `99b7d8f`의 Git 아카이브에서 `glasses/sight-sos-a6-a7.aix`를 패키징했다. `aix show`에서 `agentName=SIGHT SOS`와 한국어 `agentDesc`를 확인했다. 패키지 안의 설정과 문구 모듈을 함께 실행해 `provider=sight-sos`, 화면 이름 `SIGHT SOS`, 시작 버튼 `대화 시작`을 확인했다. 파일은 477,296바이트, SHA-256은 `f1f1e71552517bce55ea4cfe5dc2858aa87492dee29cc9aeaf598139b66d327d`이다. 실기기에는 같은 계정의 Studio에서 이 파일을 올린 뒤 Hi Rokid 앱 탭에서 동기화한다.

## 실기기 첫 연결 후 수정 · 13:30

- **실기기에서 보고된 현상:** 안경이 제어 소켓에 연결되고 서버 촬영 요청을 받았다. 실패 사유는 `CameraContext.takePhoto() is unavailable while InkView is non-interactive`였다. GPS에서는 `(0, 0)`과 정확도 1m가 함께 보고됐다. 실내 미측위 여부는 확인 대기다.
- **카메라:** 숨은 페이지의 요청은 셔터를 열기 전에 보류한다. 보이는 페이지에서도 같은 InkView 오류가 오면 “화면을 열어 주세요”를 표시하고, 페이지가 다시 보이거나 착용자가 **촬영 계속**을 누르면 같은 `request_id`로 한 번 더 시도한다. 두 번째 실패는 서버로 전달한다. 서버의 요청 기한(초기 15초, 추가 확인 25초)은 최초 수신부터 센다. 기한이 지나거나 앱이 닫히면 이전 요청으로 촬영하지 않는다. 이미 셔터가 성공한 사진은 화면 전환 중에도 같은 파일의 업로드를 마친다. [촬영 대기 HUD](../../glasses/tests/hud-shots/foreground-capture.png)
- **GPS:** 위도·경도가 모두 0이면 정확도 값에 관계없이 캐시에서 지우고 보내지 않는다. 다음 정상 측정부터 전송을 재개한다. 위도나 경도 하나만 0인 좌표는 유효하다.
- **확인:** `npm --prefix glasses run check`로 테스트 167개와 타입·포맷 검사를 통과했다. 격리된 Ink 0.21.1 미리보기에서 실측 오류를 주입해 대기 HUD를 확인했다. 커밋은 GPS `a623fb9`, 카메라 `55f30b8`이다. 후자 커밋의 Git 아카이브로 만든 Studio 파일은 477,770바이트, SHA-256은 `fe31b9d2ff2a756d281b174f87227b6988f0dc61b284504fcd3341a29397d61c`이다. 패키지에 `agentName=SIGHT SOS`, 한국어 설명, `provider=sight-sos`가 들어 있음을 확인했다.
- **재확인 대본:** 같은 계정의 Studio에 최신 파일을 올리고 Hi Rokid 탭에서 동기화한다. 안경 앱을 배경으로 보낸 상태에서 초기 촬영을 요청하고 15초 안에 앱 화면을 연다. 서버에서 같은 요청 ID로 `capture_done(ok=true)`와 사진 한 장이 도착하는지 확인한다. 새 GPS 전송에는 0,0이 없는지도 확인한다. 빌드 경로와 재확인 순서를 lead에 전달했다.
