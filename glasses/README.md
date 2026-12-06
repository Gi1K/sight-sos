# SIGHT SOS · Rokid 안경 앱

착용자는 **대화 시작**을 누른 뒤 “도와줘”라고 말한다. 음성은 Rokid WHIP으로 Agora 에이전트 A에 연결된다. 서버는 별도 웹소켓으로 촬영을 요청하고 HUD에 도보 안내, 통화 상태, 추가 확인 요청을 보낸다.

저장소 루트에서 다음 명령으로 세션 서버를 시작한다. FastAPI와 터널은 lead가 관리한다.

```sh
npm --prefix glasses run example:server
```

기기 패키지는 아래 명령으로 만든다. 세션 서버와 빌드가 프로젝트의 `.env` 설정을 읽는다. 패키지에는 안경용 데모 토큰이 포함되므로 비공개 테스트 버전으로 배포한다.

```sh
npm --prefix glasses run example:pack
```

설치와 현장 확인 순서는 [WS1 설치 안내](../docs/notes/WS1.md)와 [기기 10분 대본](../docs/10_DEVICE_TEST.md)에 있다. 주최 측 Seoul Guide 레시피의 SDK 및 원래 영어 예제 설명은 [레시피 문서](docs/README.md)에 있다.
