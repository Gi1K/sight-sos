# SIGHT SOS 시연 런북

**실안경 자동 시연** — 안경에서 SIGHT SOS를 열고 A 음성 세션이 연결되면 저장소 루트에서 `uv run python scripts/auto_demo.py --glasses`를 실행한다. 안경에서 HUD와 A 음성이 나오고, Mac 상황판에는 네 역할의 자막과 착용자·B·모의 수신자의 음성이 나온다. 제니스타워 입구에서 세븐일레븐 대치으뜸점까지의 보행 GPS와 CU·주소판 사진은 훈련용 입력이다.

**안경 배터리가 없을 때** — `uv run python scripts/auto_demo.py`로 가짜 안경·모의 수신자·녹화 화면을 함께 시작한다. 네 역할 모두 Mac에서 말하고 같은 경로를 약 2~3분간 걷는다.

서버 설정은 `PHONE_MODE=sim`, `AUTO_CALL=1`, `EVIDENCE_ENABLED=1`, `DISPATCH_RELAY=1`, `GPS_MODE=live`, `NAV_MODE=tmap`을 사용한다. 구동기가 설정과 안경 연결 상태를 확인한 뒤 인증된 초기화를 한다. OBS로 소리를 받을 때는 [로컬 유음 녹화 화면](http://127.0.0.1:8000/demo?mode=record&voice=1&input=training)을 브라우저 소스 하나에 새로 열고 같은 명령 뒤에 `--use-open-screen`을 붙인다. 자동 재생이 차단된 화면에서는 **소리 켜기**를 누른다.

> **발표 예비안 — 안경 배터리 부족**　실안경 연결을 닫고 아래 3번에서 한 경로만 고른다. 두 경로 모두 서버 설정은 `PHONE_MODE=sim`이다.
> 1. **회차 준비(lead).** 앞 회차의 통화와 안경 연결을 먼저 종료한다. 선택한 경로의 설정을 바꿨으면 서버를 재시작한다. `/api/state`의 `settings.phone_mode`와 `settings.auto_call`을 확인하고 [인증 초기화 명령](#3-점검과-리허설)으로 빈 인시던트를 준비한다.
> 2. **화면.** 지도·카드·모의 GPS는 [훈련 상황판](http://127.0.0.1:8000/demo?input=training), OBS 카메라 합성·HUD·말풍선은 [훈련 녹화 화면](http://127.0.0.1:8000/demo?mode=record&input=training)을 연다.
> 3. **모의 통화 시연**은 `AUTO_CALL=1`에서 `uv run python scripts/fake_glasses.py --gps mock --photo cu --no-audio`를 실행한다. `s`는 SOS, `p`는 다음 촬영에 쓸 표지 교체(CU → 세븐일레븐 → 가림), `w`는 목적지로 10m 이동, `q`는 종료다. 서버의 카운트다운 뒤 모의 수신자가 연결된다. **전화 없는 자동 E2E**는 `AUTO_CALL=0`, `EVIDENCE_ENABLED=1`, `GPS_MODE=live`, `NAV_MODE=tmap`에서 `uv run python scripts/e2e_fake.py`만 실행한다. 자체 가짜 안경으로 CU → 주소판 역질의 → 목적지 교체 → 도착 확인까지 진행한다.

모든 명령은 저장소 루트에서 실행한다. 서버는 한 번에 안경 한 대와 인시던트 한 건을 다룬다. 운영자는 노트북에 상황판을 열고, 착용자와 테스트 폰 수신자는 각각 자신의 음성 채널을 사용한다.

## 14:10 야외 테스트 · 현장 한 장

**목표**　안경과 휴대폰만 들고 걸으면서 새 사진, 실제 GPS, 두 대화, 도착 확인이 같은 인시던트에 남는지 본다. 실발신은 사람이 ‘실통화 시작’을 준 회차에서만 허용 목록 테스트 폰으로 진행한다.

| 순서 | 현장 담당자가 할 일 | 통과 기준 / 실패 시 전환 |
|---|---|---|
| 출발 전 · Mac | lead가 14:00 동결 빌드와 14:05 점검표를 확인한다. 서버·터널·레시피는 Mac에 그대로 두고 절전을 막는다. **14:01 재시작 서버의 실제 값은 `GPS_MODE=live`, `AUTO_CALL=1`, `AUTO_CALL_DELAY_S=5`** — SOS를 시작하면 5초 뒤 허용 목록 테스트 폰으로 **실제 발신**된다. 걸지 않을 회차는 착용자가 카운트다운 안에 “취소”라고 말하거나, 출발 전에 lead가 `AUTO_CALL=0`으로 바꿔 재시작한다. | 로컬과 공개 `/healthz` 모두 정상. 재시작은 lead가 루프백 단일 워커로만 한다. 수신 폰을 든 사람이 SOS 시점에 대기 중인지 먼저 확인. |
| ① 핫스팟 | 휴대폰 셀룰러 데이터와 개인용 핫스팟을 켠다. 안경 Wi-Fi를 그 핫스팟에 연결한다. 폰에서 아래 공개 상태·상황판을 열고, 안경에서는 SIGHT SOS를 앞 화면에 둔다. | 공개 상태가 `{"ok":true}`, 상황판에 ‘안경 제어 채널 연결’. 실패하면 폰 데이터 → 안경 Wi-Fi → 터널 순으로 확인한다. |
| ② 위치·음성 | 밖에서 잠시 멈춰 GPS 시각·좌표·정확도를 확인한다. 착용자가 “지금 들려요?”라고 말해 A의 한국어 응답을 듣는다. | (0,0)·오래된 좌표·오차 50m 초과면 방향 안내를 멈춘다. 음성 실패는 브라우저 A로 전환한다. |
| ③ SOS·촬영 | “도와줘” 또는 템플 키로 한 번 시작하고 눈앞의 동의된 표지를 촬영한다. 인시던트 ID를 적는다. | 새 사진 시각·출처·판독과 카드 버전 확인. 촬영 실패는 앱을 앞으로 가져온 뒤 재시도하고, 계속 실패하면 폰 사진 사용을 화면에 표시한다. |
| ④ 전화·역질의 | 사람 신호와 착용자 동의가 모두 있으면 테스트 폰 수신자가 첫 모의 고지를 듣고 “건물번호 보여요?”라고 묻는다. 착용자는 안전하게 보이는 주소판만 새로 찍는다. | B 요청 → A 동의 → 새 관측·카드 버전 → B 답변을 들은 번호와 대조한다. 신호가 없으면 무발신으로 진행한다. 연결 실패는 lead와 브라우저 B로 전환한다. |
| ⑤ 길안내·종료 | 지정 시설을 고르고 걸으며 다음 안내와 거리를 본다. “다른 데 알려줘” 후 새 목적지를 확인한다. 실제 도착하면 착용자가 직접 답한다. | 경로 실패는 시설명·직선거리만 표시한다. 테스트 폰 종료 → 안경 연결 종료 → 회차 ID·KST 시각·결과를 lead에게 전달한다. 로그는 `runtime/logs/<인시던트>.jsonl`. |

**출발 전 폰에 저장**　[인쇄용 A4 한 장](../runtime/ws7-outdoor-check/outdoor-A4.pdf)

**폰에서 열기**　[공개 상태 확인](https://laptop-struggle-crafter.ngrok-free.dev/healthz) · [실기기 상황판](https://laptop-struggle-crafter.ngrok-free.dev/demo). ngrok의 첫 방문 안내가 뜨면 사이트 방문을 선택한다. 안경에는 공개 HTTPS 주소를 사용한다.


## 1. 기동

1. 별도 터미널에서 터널을 연 채로 둔다. 스크립트가 루트 `.env`의 `PUBLIC_BASE_URL`을 갱신한다. 이미 이 도메인으로 터널이 열려 있으면 그대로 쓴다.

   ```bash
   NGROK_DOMAIN=laptop-struggle-crafter.ngrok-free.dev bash scripts/tunnel_up.sh
   ```

2. WHIP를 쓰면 레시피 패널에서 Node 서버를 켠다. lead는 `server` 패널에서 FastAPI 한 프로세스를 켠다.

   ```bash
   (cd glasses && npm run example:server)
   ```

   ```bash
   uv run uvicorn server.app:app --host 127.0.0.1 --port 8000
   ```

3. 실기기는 빌드된 앱을 AIUI Studio Global에 올리고 Hi Rokid로 동기화해 실행한다. USB 개발 기기를 잠시 빌리면 자가진단 → HUD → 음성 순으로 10분 대본을 쓴다. 안경 없이 시연할 때는 아래 가짜 안경 하나를 실행한다. [기기 확인 대본](10_DEVICE_TEST.md)

   ```bash
   uv run python scripts/fake_glasses.py --photo cu --gps mock --no-audio
   ```

4. 로컬과 공개 주소에서 모두 `{"ok":true}`인지 확인한다. 상황판의 제어 채널 연결 표시도 확인한다.

   ```bash
   curl -fsS http://127.0.0.1:8000/healthz
   curl -fsS -H 'ngrok-skip-browser-warning: 1' https://laptop-struggle-crafter.ngrok-free.dev/healthz
   ```

| 시연 입력 | 노트북 발표 화면 |
|---|---|
| 안경 GPS·카메라 | [실기기 상황판](http://127.0.0.1:8000/demo) |
| 가짜 안경 + 내장 훈련 표지 | [훈련 표지·모의 GPS 상황판](http://127.0.0.1:8000/demo?input=training) |
| 가짜 안경 + 폰으로 찍은 파일 | [폰 사진·모의 GPS 상황판](http://127.0.0.1:8000/demo?input=phone) |

`s`는 SOS, `p`는 CU → 세븐일레븐 → 가림 순으로 **다음 촬영 입력**을 바꾼다. `w`는 현재 안내 목적지를 향해 가상 GPS를 10m 이동시키고 `q`는 연결을 종료한다. 실제 폰 사진은 `--photo /경로/사진.jpg`로 지정한다. §4.2의 대체 입력은 모두 `source=phone_camera`로 업로드되므로 내장 표지는 반드시 훈련 표지 상황판으로 보여 준다. 서버가 보내는 촬영 요청 한 건마다 사진 한 장을 업로드한다.

## 2. 예비안 전환

lead가 루트 `.env`의 **기존 설정 줄을 교체**한다. 활성 시연을 끝낸 뒤 `server` 패널에서 Ctrl+C로 서버를 내리고 아래 명령으로 다시 띄운다. 재시작하면 메모리의 인시던트가 비워진다. 기록을 먼저 보관한다.

```bash
uv run uvicorn server.app:app --host 127.0.0.1 --port 8000
```

| 증상 | 복사할 설정 줄 | 재시작 뒤 할 일 |
|---|---|---|
| WHIP 음성 실패 | `GLASSES_AUDIO=bridge` | 헤드폰 연결 → `uv run python scripts/fake_glasses.py --mic` → 한국어 질문과 답 확인. 단방향 입력 파일은 `--wav /경로/voice.wav` (16 kHz, mono, PCM16) |
| 안경·Mac 브리지 음성 실패 | `GLASSES_AUDIO=browser` | 가짜 안경은 `--no-audio`로 두고 HTTPS 브라우저에서 역할 A를 연결. 발표 화면에 착용자 브라우저 음성 표시 |
| 실기기 카메라 실패 | 가짜 안경에 `--photo /경로/사진.jpg` | 기존 안경 제어 WS를 닫고 폰 사진 상황판을 사용 |
| 전화망 실패 | `PHONE_MODE=browser` | SOS → 통화 동의로 B를 시작하고 역할 B 브라우저 연결. 발표 화면에 PSTN 발신 미완성 표시 |
| 실내 GPS 불량 | `GPS_MODE=mock` | 기존 `MOCK_LAT`, `MOCK_LNG` 좌표 확인. 화면에 모의 GPS 표시 |
| 가상 보행 시험 | `GPS_MODE=live` | 가짜 안경이 보낸 이동 좌표를 서버가 사용. 훈련 표지 또는 폰 사진 상황판에서 모의 GPS 표기 확인 |
| TMAP 실패 | `NAV_MODE=static` | 지정 시설 이름과 직선거리만 안내 |
| 역질의 실패 | `EVIDENCE_ENABLED=0` | 상황판의 ‘역질의 꺼짐’을 확인하고 B는 최신 카드로 질의응답 |
| VLM 판독 실패·지연 | `VLM_MODEL=gpt-6.2-sol` | 새 표지로 다시 촬영해 카드 갱신 확인 |
| 영어 발표 | `DEMO_LANG=en` | 영어 음성·모의 고지 확인 |

기본 설정으로 복귀할 때 해당 줄만 되돌리고 같은 명령으로 서버를 재시작한다.

```dotenv
GLASSES_AUDIO=whip
PHONE_MODE=agora_bridge
GPS_MODE=live
NAV_MODE=tmap
EVIDENCE_ENABLED=1
VLM_MODEL=gpt-6-luna
DEMO_LANG=ko
```

브라우저에서는 [역할 A · 착용자](https://laptop-struggle-crafter.ngrok-free.dev/static/rtc_client.html?role=a) 또는 [역할 B · 전화 상대](https://laptop-struggle-crafter.ngrok-free.dev/static/rtc_client.html?role=b)를 열고 운영자에게 받은 **안경 연결 토큰**을 입력한다. ‘음성 연결’을 누르고 마이크 권한을 허용한다. 채널 이름과 ‘연결됨’이 뜨면 말한다. 자동 재생이 막히면 ‘상대 음성 재생’을 누른다. 같은 역할은 한 기기에서만 연결한다. 종료할 때 ‘연결 종료’를 누른다.

## 3. 점검과 리허설

```bash
uv run pytest -q tests/test_fake_glasses_protocol.py
bash scripts/check_all.sh
```

첫 명령은 로컬 계약 서버로 실행한다. 두 번째 명령은 전체 pytest와 현재 존재하는 Agora·VLM·TMAP·브리지 스모크를 실행하고 개별 결과를 요약한다. 이들 스모크는 외부 서비스를 사용할 수 있다.

회차 사이에는 이전 담당자의 종료 신호를 받고 통화·안경 연결을 닫은 뒤, `X-Glasses-Token` 헤더로 `POST /api/reset`을 한 번 호출한다. 서버는 인시던트 순번을 유지하고 응답의 `closed`와 `next_seq`로 인계 결과를 알려 준다.

```bash
uv run python -c 'import httpx; from server.config import settings; r = httpx.post("http://127.0.0.1:8000/api/reset", headers={"X-Glasses-Token": settings.GLASSES_TOKEN}); print(r.raise_for_status().json())'
```

무발신 통합 시나리오는 `EVIDENCE_ENABLED=1`, `NAV_MODE=tmap`, `GPS_MODE=live`를 사용한다. 가짜 안경 터미널을 `q`로 닫고 새 인시던트를 시작할 수 있는 상태에서 실행한다. E2E가 자신의 가짜 안경을 직접 연결한다.

```bash
uv run python scripts/e2e_fake.py
```

첫 사진은 CU, B의 건물번호 요청에 착용자가 동의하면 새 사진은 주소판이다. 같은 인시던트에서 B의 두 번째 카드, 새 목적지의 HUD, 도착 확인까지 PASS가 나오는지 본다. 이 실행에서 두 사람이 실제로 대화했는지는 별도로 음성과 세션 로그로 확인한다.

G3 실통화는 사람이 **‘실통화 시작’** 신호를 준 뒤, 수신과 현장 녹화 범위에 동의한 역할자와 서버의 허용 목록 번호로 진행한다. 통신사 통화 녹음은 꺼져 있다(`Record:false`). 수신자는 모의 고지를 첫 문장으로 들은 뒤 ‘어디예요?’, ‘다친 사람이 있나요?’, ‘가게 안인가요?’를 묻는다. 발신을 포함할 리허설에서만 다음 명령을 사용한다. 이 옵션의 PASS는 통화 요청을 서버가 받았다는 뜻이다.

```bash
uv run python scripts/e2e_fake.py --call
```

## 4. 장애 대응

| 관측 | 조치와 확인 |
|---|---|
| A가 응답하지 않음 | WHIP이면 레시피 서버를 확인하고 상황판의 제어 채널, `/api/state`의 `agent_a.id`와 녹음 권한을 확인한다. bridge는 헤드폰·Mac 입출력 장치와 서버 모드를 확인한다. 복구가 늦으면 역할 A 브라우저로 전환한다. |
| B의 음성이 들리지 않음 | 카드의 통화 상태가 ‘통화 연결’인지 확인한다. 브라우저 모드에서는 해당 SOS의 역할 B 채널과 마이크·자동 재생 상태를 확인한다. PSTN 문제는 WS6에 인시던트 ID와 상태를 전달한다. |
| 통화가 끊기지 않음 | 역할자 폰에서 직접 통화를 종료한다. 브라우저는 ‘연결 종료’를 누른다. 운영자는 ‘통화 종료’ 상태와 서버 로그의 종료 이벤트를 확인한다. 상태가 계속 진행 중이면 추가 발신 없이 WS6·lead가 해당 통화·B 세션을 확인한다. |
| 안경 WS 재접속 | 해당 앱이나 가짜 안경을 종료한다. 기존 제어 채널이 끊기면 같은 주소·토큰으로 한 대만 다시 연결한다. `hello_ack`, GPS 시각, HUD 수신 순으로 확인한다. |
| 사진 실패 | `capture_done.ok`, 사진 업로드 HTTP 상태, 같은 요청 ID의 `runtime/photos/` 파일을 확인한다. 인증 오류는 안경 토큰, 파일 오류는 사진 읽기·JPEG 변환, 판독 지연은 WS4 로그를 확인한다. 다음 촬영 요청으로 재시험한다. |
| 첫 HUD 대기가 계속됨 | 안경 제어 연결과 `/api/state.hud`를 확인한다. 첫 HUD가 오면 A 영역에 `lines` 세 줄과 `ts`의 시각이 표시된다. 제어 채널이 끊긴 뒤에는 마지막 값이 남으므로 시각과 연결 상태를 함께 본다. |
| 진행 중 세션에서 E2E 시작 실패 | 공유 기기의 시험을 마친 뒤 lead가 로그를 보관하고 새 시험 세션을 준비한다. 공개 리허설을 임의로 재시작하지 않는다. |

## 5. 발표 60초와 증거 보관

| 시간 | 화면과 대사 |
|---|---|
| 0–8초 | 착용자 ‘누가 따라오는 것 같아. 도와줘.’ 폰은 주머니에 둔다. |
| 8–18초 | 새 사진·위치·본인 진술이 카드에 들어가는 장면. A가 테스트 전화 동의를 묻는다. |
| 18–38초 | A의 안내와 B 통화를 분할 화면으로 보여 준다. B의 첫 발화는 ‘해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다.’ 수신자가 ‘건물번호 보여요?’ → 착용자 동의 → 주소판 새 관측 → B 답. |
| 38–48초 | 착용자가 지정 시설에 도착해 직접 도움을 요청한다. 도착 여부와 도움 여부는 본인이 답한다. |
| 48–55초 | 같은 모의 GPS에서 훈련용 표지를 교체해 새 촬영·카드의 변화를 보여 준다. 가림 표지에서는 점포를 미확인으로 둔다. |
| 55–60초 | “One AI walks with you. The other speaks for you.” 모의 신고와 사용한 예비안을 화면에 표시한다. |

G3 뒤 두 번 리허설한다. **시작 전** 초기화 응답의 `next_seq`에 맞춰 로그 파일을 고르고 첫 줄 번호를 기록한다. 아래는 다음 순번이 3인 예다. 두 번째 회차는 `take-2`와 그 회차의 순번을 사용한다.

```bash
take_dir=runtime/recordings/take-1
incident_log=runtime/logs/DEMO-003.jsonl
mkdir -p "$take_dir"
first_line=1
if [ -f "$incident_log" ]; then first_line=$((1 + $(wc -l < "$incident_log"))); fi
```

**회차 종료 후** 같은 터미널에서 이번 실행에 해당하는 줄만 저장한다.

```bash
tail -n "+$first_line" "$incident_log" > "$take_dir/incident.jsonl"
```

녹화 프로그램의 저장 위치를 해당 폴더로 지정한다. `wearer.mov`(HUD·A 음성), `receiver.mov`(동의받은 수신자·B 음성), `demo.mov`(상황판)를 같은 회차에 둔다. GPS·OCR·진술이 있는 원본은 로컬에 보관한다. 영상이 녹화본이면 ‘녹화본’, 서로 다른 실행을 합친 경우 ‘각 기능 시연’을 표시한다. 두 Agora 대화의 동시 실행은 같은 인시던트에서 두 세션의 활동 시각이 겹친 경우에만 기록한다. [녹화 체크리스트](notes/WS7.md)
