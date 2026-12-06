# WS1 · 안경 설치와 현장 확인

**설치 파일은 `glasses/seoul-guide.aix`이다.** 주최 레시피의 앱 ID를 유지한 SIGHT SOS 한국어 빌드다. 패키지에는 안경용 데모 토큰이 들어 있으므로 팀의 비공개 테스트 버전으로 사용한다.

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
| 시작 계약 | Node 시험에서 설정 조회 → Agora SDK가 직렬화한 BYOK 속성·이미지 입력·로컬 도구 뒤 서버 도구 → `sos-glasses` / `1000` 등록을 확인했다. 중복 시작은 한 번만 실행하고 등록 실패 시 생성된 A를 종료한다. |
| 촬영과 제어 | 제어 채널 재접속은 1→2→5초, 새 GPS 전달은 최대 1Hz다. 자동 촬영은 서버 요청 ID를 유지하고 카드 업로드 성공 뒤 `capture_done`을 보낸다. 음성 세션이 있으면 같은 노출을 RTM에도 보낸다. 수동 촬영은 `examples/server/http.js`의 `/voice/sessions/:id/photo` → `sessions.js`의 `sendPhoto`에서 같은 이미지와 기기 셔터 시각을 카드 서버로 전달한다. |
| HUD | Ink 0.21.1에서 480×352 도보 안내 3줄과 448×170 대기 화면을 렌더링했다. 실제 녹색 미리보기 픽셀로 스와이프 후에도 버튼 글자가 보이는지, 뒤로가기가 세션 정리 후 화면을 닫는지 확인했다. 통화 상태·추가 질문 문구는 서버의 `hud.lines`를 표시한다. |
| 검증 명령 | `npm --prefix glasses test` 153개 통과. `npm --prefix glasses run typecheck` 통과. `aix check glasses/examples/agent` 오류 0개. 레시피 SDK의 동적 마이크 제약에 정적 분석 경고 1개가 있으며 마이크 권한은 선언돼 있다. |

**실기기 판정 대기** — Hi Rokid 동기화, WHIP 인사·음질·말 끊기, 서버 알림 청취, 도메인 등록 필요 여부, GPS 첫 측정, 셔터 지연, 한글·기호와 야외 밝기, 템플 키 코드. 긴 누름은 같은 `GlobalHook`의 누름과 뗌 사이 800ms로 구현했다. 기기에서 두 이벤트가 모두 오는지 대본에 따라 확인한다.

**예비 작업** — A7은 실기기 WHIP 실패 시 시작한다. A9 지도 오버레이에는 경로 좌표열과 MVT 타일 주소가 필요하다. 현 계약은 안경에 HUD 문구를 전송한다. A8 설치·동기화 절차는 이 문서 앞부분에 있다.
