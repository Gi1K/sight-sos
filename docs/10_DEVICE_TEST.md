# 10 · DEVICE TEST — 안경을 잠깐 빌렸을 때 10분 대본

> 안경 수량이 부족하다. **기기 시간은 "확인"에만 쓴다.** 빌드·설정·패키징은 전부 미리 끝내 두고, 기기를 받으면 아래 순서대로 명령만 친다.
> 결과는 자동으로 서버에 남는다(`runtime/diag/`). 사람은 화면을 보고 OK/FAIL만 판단한다.

## 0. 기기 받기 전 (Mac, 미리)

```bash
NGROK_DOMAIN=laptop-struggle-crafter.ngrok-free.dev bash scripts/tunnel_up.sh
```
```bash
uv run uvicorn server.app:app --host 127.0.0.1 --port 8000
```
```bash
uv run python prep/device_check/make_config.py && bash prep/device_check/build.sh pack
```
- 준비물 확인: `runtime/device-check.aix`(자가진단), `prep/hud_mock/`(HUD 시안), `glasses/seoul-guide.aix`(주최 레시피 음성), 레시피 Node 서버(`glasses/examples/server`, :8787) 켜짐, USB-C 케이블, 훈련용 표지 4장.
- `curl -s https://laptop-struggle-crafter.ngrok-free.dev/healthz -H 'ngrok-skip-browser-warning: 1'` → `{"ok":true}`

## 1. 연결 + 로그 (0:00–0:30)

```bash
adb devices -l
```
```bash
aix device
```
- `unauthorized`면 안경에서 USB 디버깅 허용. 개발 모드가 꺼져 있으면 `aix device set-dev`.
- **로그부터 켠다** (별도 패널, 끝날 때 Ctrl+C):
```bash
adb logcat -b all -v threadtime '*:V' > runtime/logs/device_$(date +%H%M).log
```
로그 버퍼를 지우지 않는다. 문서로 옮길 때 토큰·기기 일련번호를 가린다 (`aiui-debug` skill).

## 2. 자가진단 (0:30–3:00) — 한 번에 7가지

```bash
bash prep/device_check/build.sh install
```
안경 화면에 `기기 점검` 표가 뜨고 자동으로 돈다 (약 30–60초). 끝나면 **템플 버튼 누르기, 앞뒤 스와이프, 누르기, 길게 누르기**를 차례로 해서 키 코드를 남긴다 (화면 아래 `키 …`). 누르기(Enter) = 다시 검사.

결과 확인 (Mac):
```bash
curl -s https://laptop-struggle-crafter.ngrok-free.dev/api/device-report/latest -H 'ngrok-skip-browser-warning: 1' | python3 -m json.tool
```

| 줄 | 통과 기준 | FAIL이면 (예비안 — 코드 수정 없이) |
|---|---|---|
| 한글·기호 | `가나다 → ✓ △ ● ·`가 모두 보임 | 한글이 깨짐 → `app.json` `fonts`에 한글 글꼴 번들 (`wxss.md` Bundled Fonts) / 기호만 깨짐 → HUD 기호를 `view` 도형·글자로 (ws1) |
| HTTP | OK, 1초 안 | 안경 Wi-Fi·폰 블루투스 중계 확인, ngrok 헤더 확인. 계속 안 되면 `GLASSES_AUDIO=browser` + `fake_glasses.py` |
| 웹소켓 | OK, 왕복 1초 안 | HTTP는 되는데 WS만 FAIL → 제어 채널을 HTTP 폴링으로 (ws1·ws2 CHANGE_REQUEST) |
| GPS | OK, 정확도 50m 이하 | 실내면 정상적으로 약함 → `GPS_MODE=mock` (발표에서 "모의 GPS" 명시) |
| 카메라 | OK, jpeg 수십~수백 KB | 레시피 카메라 경로로 다시 확인. 안 되면 G2 예비안: 폰 사진 (`fake_glasses.py`, "실기기 카메라 미연동" 명시) |
| 사진 업로드 | OK (카메라 FAIL이면 "시험이미지"로라도 OK) | 토큰·HTTPS·크기 확인 |
| 권한 | mic·cam·gps 모두 granted | 안경 설정에서 권한 허용 |
| 키 | 템플 버튼 코드 확인 (`GlobalHook` 예상) | 다른 코드면 ws1이 SOS 키 매핑을 그 코드로 |

## 3. HUD 시안 (3:00–4:30)

```bash
aix launch-page prep/hud_mock pages/sos/index.ink
```
- 스와이프로 7개 화면을 넘기며 **실내·창가·밖**에서 글자가 읽히는지. 폰으로 렌즈 너머를 찍어 남긴다 (발표 자료).
- 48% 밝기 줄(3번째 줄)이 밖에서 안 보이면 ws1이 72%로 올린다.

## 4. 음성 G1 (4:30–8:00)

```bash
aix install glasses/seoul-guide.aix
```
- 레시피 앱 실행 → 시작 → **"도와줘"** (한국어 설정 A2가 들어간 빌드면 한국어 답, 아직이면 영어 인사만 확인 = WHIP 연결 확인).
- 확인: 레시피 서버 로그 `agent.started`, FastAPI `/api/state`의 `agent_a.id`, 말 끊기·소리 크기·지연(체감 초).
- 같은 세션에서 **사진 찍기**로 훈련용 표지(CU) 한 장 → 서버 `runtime/photos/` 또는 레시피 로그 (G2 미리보기).
- **추가 항목 (ws1 A6·A7, lead 시작 신호 후)**: 통화 4상태·역질의 HUD 줄·한국어 인사 자막, bridge 예비 음성 → [`docs/notes/WS1.md` · 기기 10분 대본 §4 추가 항목](notes/WS1.md#기기-10분-대본-4-추가-항목--lead-시작-신호-후). 빌드는 `glasses/sight-sos-a6-a7.aix` (Hi Rokid 동기화용 `seoul-guide.aix`와 구분).

## 5. 반납 전 (8:00–10:00)

- logcat 패널 Ctrl+C. `runtime/diag/report_*.json`, `runtime/logs/device_*.log`가 있는지.
- `docs/notes/WS1.md`에 한 줄씩: 한글·기호 / HTTP·WS 지연 / GPS 정확도·첫 위치 시간 / 카메라 크기·시간 / 키 코드 / 음성 체감 / HUD 가독성.
- 앱을 지우지 않는다 (다음 대여 때 재설치 시간 절약). 지워야 하면 `aix uninstall runtime/device-check.aix`.

## 기기 없이 이미 확인된 것 (기기 시간에 다시 하지 않는다)

| 항목 | 어디서 | 결과 |
|---|---|---|
| duplex WHIP ⇄ 한국어 에이전트 | Mac (`prep/whip_test.py`) | ✅ 12/6 새벽 |
| 레시피 세션 전체 흐름 + FastAPI `/voice` 프록시 | Mac (`prep/recipe_sim.py`) | ✅ |
| 목소리 A marin / B cedar (Agora 경유) | Mac | ✅ |
| HUD 시안 7개 화면 렌더링 | `aix preview` (Ink 0.21.1) | ✅ (기기 글꼴은 위 2번) |
| 자가진단 앱: HTTP·웹소켓·권한·보고서 전송 | `aix preview` | ✅ 1회 끝까지 통과. 미리보기 웹 런타임은 `time not implemented` 패닉으로 중간에 멈추는 일이 잦다 → 미리보기 빌드(`make_config.py --preview`)는 카메라·웹소켓을 건너뛴다. **기기 빌드는 전부 켠다** |
| 서버 진단 창구 (보고서·사진·WS·토큰·로그 토큰 가림) | `uv run pytest tests/test_diag.py` | ✅ |

## 네트워크 (시연 포함)

- 안경은 **직접 인터넷**이 필요하다: 음성(Agora WebRTC)·사진·GPS·HUD(ngrok 서버). Mac과 같은 네트워크일 필요는 없다 (둘 다 클라우드·ngrok 경유).
- 실내 = 행사장 Wi-Fi (Mac에서 Agora 음성 실측 OK). **야외 길안내 = 휴대폰 핫스팟(LTE/5G)** — 탭이 Wi-Fi 전용이면 폰으로.
- 블루투스 중계(안경 → 폰 → 인터넷)는 HTTPS만 문서로 확인됨. **WebRTC 음성은 미확인 → 시연에 쓰지 않는다.**
- 시연 전 자가진단 앱의 `device.conn`(type·transport)과 HTTP·웹소켓 지연으로 확인.

## 예비안 요약 (기기를 끝내 못 받으면)

- 음성: `GLASSES_AUDIO=browser` (노트북 브라우저가 안경 역할, uid 8001).
- 사진·GPS·SOS: `fake_glasses.py`(ws7)가 `/ws/glasses`에 붙어 폰 사진·모의 GPS를 보낸다.
- HUD: 데모 화면에 HUD 시안을 같은 문구로 띄운다.
- 발표에서 **"실기기 미연동 부분"을 정확히 말한다** (`07_SAFETY_DEMO_FALLBACKS.md`).
