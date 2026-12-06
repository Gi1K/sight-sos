# WS2 노트 — 오디오 브리지

## 상태 (12/6)
- ✅ B1 `server/bridge/codecs.py` + `tests/test_codecs.py`
- ✅ B2 `server/bridge/agora_bridge.py` + `scripts/bridge_selftest.py` (Mac 실측 PASS)
- ✅ B3 `server/bridge/manager.py`
- ✅ B4 `server/routers/glasses_ws.py` + `tests/test_glasses_ws.py`
- ✅ B5 지표: `bridge.stats()` / `manager.stats()`, 전화 브리지를 닫을 때 인시던트 로그 `phone_bridge_closed`
- ✅ B6 한 프로세스 브리지 4개(통화 2쌍) 동시 10초 PASS
- ✅ B7 bridge 모드 안경 오디오(반이중 게이트, `DEBUG_TONE`) — 가짜 브리지로 단위 시험까지. 실제 에이전트 A 왕복은 미확인(아래)

확인: `uv run pytest tests/test_codecs.py tests/test_glasses_ws.py` 15개 통과, 전체 110개 통과.

## 실측 (Mac, `scripts/bridge_selftest.py`)
| 항목 | 결과 |
|---|---|
| macOS에서 SDK 2.4.11 | 동작. 서비스 초기화 0.3초(네이티브 SDK가 이미 받아져 있을 때) |
| 채널 접속 (`connect` → `on_connected`) | 0.24–0.55초 |
| 기본 시험: 7001이 440Hz 2초 송신 → 7002 수신 | 2.0초 수신, 439Hz, 버림 0 — PASS |
| 부하 `--load`: 2쌍 동시 10초 (440/880Hz) | 둘 다 10.0초 수신, 주파수 일치, 버림 0 — PASS |
| 콜백 `uid` 타입 | **str** (`"7001"`). 코드는 `str(uid)`로 비교 |
| 수신 프레임 | **320바이트 = 10ms, 16000Hz mono** (요청한 대로 16k로 리샘플되어 옴) |
| 수신 프레임 최대 간격 | 기본 81ms, 부하 163–170ms (이벤트 루프가 아니라 SDK 콜백 시각 기준) → ws6 지터 버퍼 160ms는 유지할 것 |
| 송신 `push` 최대 간격 | 32–47ms (asyncio sleep 흔들림) |

- 토큰: 이 프로젝트는 인증서가 있어서 토큰 `""` 접속은 시험하지 않았다(❓). `AGORA_APP_CERTIFICATE`가 비면 `""`로 접속하게만 해 둠.
- `ratecv` 8k→16k는 **첫 프레임만 638바이트**, 이후 640. 그래서 `push_pcm16`이 640바이트로 다시 묶는다.
- 프로세스가 끝날 때 SDK가 `spdlog fatal error: Cannot use size() on closed file …agorasdk.log`를 찍는다. 종료 순서 문제일 뿐 동작과 무관(pytest·셀프테스트 끝에 보임).
- SDK가 stdout에 `update audio scenario to False…`, `SESS_CTRL: version…`을 찍는다. 무해.

## 다른 레인이 알아야 할 것
**ws6 (`/ws/phone`)**
```python
from server.bridge import manager
from server.bridge.codecs import ulaw8k_to_pcm16k, pcm16k_to_ulaw8k, is_voiced_ulaw
bridge = await manager.open_phone_bridge(seq)   # sos-phone-<seq 3자리>, uid 9001, 에이전트 2000만 수신. 접속 실패면 ConnectionError(8초)
pcm, up = ulaw8k_to_pcm16k(ulaw160, up); bridge.push_pcm16(pcm)      # 길이 상관없음, 안에서 640바이트 bytearray로 묶음
pcm = await bridge.recv_pcm16()                 # 10ms(320바이트) 단위 → pcm16k_to_ulaw8k(pcm, down) → 160바이트씩 모아 송신
bridge.clear_inbound()                          # 말 끊기
await manager.close_phone_bridge(seq)           # 지표를 인시던트 로그에 남기고 닫음
```
- `open_phone_bridge`는 같은 seq가 열려 있으면 먼저 닫고 새로 연다.
- 에이전트 B가 **채널에 들어오기 전에 브리지를 열어도 된다** (자동 구독).

**ws3**: `server/services/agora_token.py`의 `rtc_token(channel, uid)`가 생기면 자동으로 그것을 쓴다. 없는 동안은 `glasses/node_modules/agora-token`을 Node로 불러 만든다(12/5 검증 방식, `manager._node_token`).

**lead**
- `GLASSES_AUDIO=bridge`에서 안경이 `hello`를 보내면 브리지(sos-glasses/8001, 1000 수신)만 연다. **에이전트 A 시작(`start_agent_a`)은 flow 몫**이다.
- 연결이 끊기면 `state.glasses_connected = False`를 이 라우터가 내린다(올리는 건 flow의 hello 처리).
- 브리지 지표를 상황판에 보이려면 `server.bridge.manager.stats()`를 `/api/state`에 붙이면 된다(비밀값 없음).
- 서버 종료 때 `await manager.close_all()`을 lifespan에서 불러 주면 채널에 유령 uid가 남지 않는다(없어도 Agora가 시간 초과로 정리).

## `/ws/glasses` 동작 요약
- 토큰 불일치 → 수락 전에 1008로 닫음. `GLASSES_TOKEN`이 비어 있으면 통과(다른 창구와 같은 규칙).
- 안경은 1대: 새 연결이 오면 옛 소켓을 닫고 hub 등록을 새 것으로 바꾼다.
- JSON이 아니거나 객체가 아닌 텍스트, 4KB 넘는 텍스트는 무시. flow 예외는 로그만 남기고 소켓 유지.
- 15초마다 `{"type":"ping"}` (ngrok·모바일 중계 유휴 끊김 방지).
- 반이중: 에이전트 음성을 보낸 시각 + 그 길이 + 300ms 동안 마이크 프레임을 버린다.
- 에이전트 음성은 3200바이트(100ms)씩, 발화 끝 자투리는 60ms 뒤에 내보낸다.

## 아직 못 한 것 (기기·다른 레인 필요)
- `fake_glasses.py --mic`로 에이전트 A와 한국어 왕복: `GLASSES_AUDIO=bridge` + ws3 `start_agent_a` + flow 연결이 있어야 한다.
- G3 실서버 전화 왕복: ws6 `/ws/phone` + ws3 `start_agent_b`가 있어야 한다. 브리지 쪽은 12/5와 같은 호출 순서 + 셀프테스트로 확인됨.

## 한 장: 안경 음성 예비안 `GLASSES_AUDIO=bridge` 전환 (코드 수정 없음)
**언제**: 실기기에서 레시피 WHIP이 안 붙을 때만 (G1 실패). 기본은 `whip` 그대로 둔다.

**음성 경로**: 안경 마이크 → `/ws/glasses` 바이너리(PCM16 16k) → 서버 브리지(uid 8001) → Agora `sos-glasses` → 에이전트 A(uid 1000) → 브리지 → `/ws/glasses` 바이너리 → 안경 스피커. 제어 메시지(GPS·SOS·촬영·HUD)는 모드와 상관없이 같은 소켓.

**전환 (1분)**
1. `.env`에서 `GLASSES_AUDIO=bridge` (스피커 확인까지 하려면 `DEBUG_TONE=1`도).
2. `server` 패널에서 서버 재시작 (`.env`는 `--reload`로 다시 읽히지 않는다).
3. 안경 앱을 다시 연다 → `hello` 때 서버가 브리지를 열고(flow가 에이전트 A를 시작) 음성이 이 경로로 흐른다.
   - 안경 앱이 마이크 PCM을 보내고 받은 PCM을 재생해야 한다 = ws1 A7. 그게 없으면 이 모드는 **가짜 안경으로만** 동작한다.

**기기 없이 먼저 확인 (Mac)**
```bash
uv run python scripts/bridge_selftest.py            # Agora 왕복 자체: PASS
uv run python scripts/fake_glasses.py --mic         # 서버가 bridge 모드일 때: Mac 마이크·스피커로 에이전트 A와 한국어 왕복
```

**정상일 때 서버 로그** (`runtime/logs/server.jsonl`)
- `glasses registered` → `bridge start channel=sos-glasses uid=8001 listen=1000 …` → `bridge connected … in 0.3s` → `glasses audio bridge attached`
- 끊길 때 `glasses disconnected mic_frames=N mic_dropped=M agent_chunks=K` — N>0이면 마이크가 올라온 것, K>0이면 에이전트 음성이 내려간 것, M>0이면 반이중 게이트가 동작한 것.

**증상별**
| 증상 | 볼 곳 |
|---|---|
| HUD에 "음성 연결 실패 / 버튼으로 SOS" | 브리지 접속 실패. 로그의 `glasses bridge unavailable: …` (토큰·네트워크). SOS 버튼·촬영·HUD는 계속 된다 |
| `DEBUG_TONE=1`인데 "삐" 소리가 안 남 | 안경 쪽 PCM 재생 문제(서버는 보냄: `agent_chunks`≥10) |
| `mic_frames=0` | 안경이 마이크 바이너리를 안 보냄 (앱·권한 `RECORD_AUDIO`) |
| 에이전트가 자기 말을 듣고 다시 답함 | 반이중 꼬리 300ms가 짧음 → `glasses_ws.HALF_DUPLEX_TAIL_S` (코드 상수, ws2에게) |
| 에이전트가 답이 없음 | `agent_a_started` 인시던트 로그·`/api/state`의 `agent_a.id` 확인 (ws3·lead) |

**그래도 안 되면**: `GLASSES_AUDIO=browser` (폰 브라우저가 uid 8001로 대화, 발표에서 "착용자 음성은 폰 브라우저로 시연" 명시 — `07_SAFETY_DEMO_FALLBACKS.md`).
**되돌리기**: `GLASSES_AUDIO=whip`, `DEBUG_TONE=0`, 서버 재시작.

## 기기를 빌렸을 때 (`10_DEVICE_TEST.md` 대본 후보 — lead에게 요청)
기본 모드(whip) 1분:
1. 앱을 열면 서버 로그 `glasses registered` → HUD "SIGHT SOS / 대기 중".
2. 템플 버튼 → 인시던트 로그 `sos` → HUD "SOS 시작".
3. 30초 가만히 둔 뒤에도 연결 유지(15초 ping).
4. Wi-Fi를 껐다 켜서 재접속 → 새 `glasses registered`, HUD 다시 표시.

bridge 예비(WHIP 실패 때만): 위 "전환" 1–3 → "삐" 소리 → 한마디 하고 앱을 닫아 `mic_frames`·`agent_chunks` 확인.

## 12:10 충돌 창 수정 (libAgoraRtcKit abort)
- 원인: `AgoraService`를 initialize만 하고 release 없이 프로세스가 끝나면 libAgoraRtcKit이 종료 때 `abort()` → macOS "Python이 예기치 않게 종료됨" 창 + `~/Library/Logs/DiagnosticReports/Python-*.ips`.
- 수정: `agora_bridge.release_service()`(열린 연결 disconnect·release → `svc.release()`, 여러 번 호출 가능) + `get_service()`가 `atexit.register(release_service)`. 셀프테스트는 끝에 직접 release.
- pytest 중에는 `get_service()`가 `RuntimeError`를 낸다(`PYTEST_CURRENT_TEST`). 실제 SDK 확인은 `scripts/bridge_selftest.py`로만. 굳이 테스트에서 띄우려면 `SIGHTSOS_AGORA_IN_TESTS=1`.
- 확인(각각 실행 후 .ips 개수 14 → 14 그대로): `python -c get_service()` 뒤 정상 종료 / release 뒤 `os._exit` / release 뒤 정상 종료 / 셀프테스트 / `--load` / 전체 pytest.
- release 뒤에도 종료 때 `spdlog fatal error: Cannot use size() on closed file`이 stderr에 찍히지만 충돌 보고서는 생기지 않는다(무해).
- `uvicorn --reload`는 자식 프로세스를 SIGTERM으로 내리고 uvicorn이 정상 종료 절차를 밟으므로 atexit이 돈다. 그래도 lifespan 종료에서 `await asyncio.to_thread(release_service)`를 부르는 게 확실하다(lead에게 요청).

## 지표 스크립트 `scripts/metrics.py` (L8)
- `uv run python scripts/metrics.py [DEMO-003 …] [--last] [--json]` — `sos`마다 실행 1건으로 나눠 SOS→첫 카드 / SOS→발신 요청 / 요청→연결 / 역질의 왕복 / 브리지 간격을 표로.
- 주의: 다른 레인의 pytest가 `runtime/logs/DEMO-001.jsonl`에 가짜 실행을 많이 쌓는다(12:10 기준 173건, 통화 연결 0.0초 같은 값). 발표 숫자는 `--last`나 특정 인시던트로 뽑을 것. 테스트가 로그를 임시 폴더에 쓰게 하는 건 lead `tests/conftest.py` 몫.

## B6 실서버 프로세스 부하 + 왕복 지연 (전화·에이전트 없이)
- 서버: `POST /api/bridge/loadtest?seconds=N`(헤더 `X-Glasses-Token`) → 서버 프로세스가 시험 채널 2개에 실제 uid로 들어가 되돌려 준다. 안경 경로 `loadtest-<run>-g`(8001, 1000만 수신, 그대로), 전화 경로 `loadtest-<run>-p`(9001, 2000만 수신, **μ-law 8k 160바이트 왕복 뒤** 되돌림). `GET /api/bridge/stats`로 결과·브리지 지표. 실제 채널·manager 브리지·인시던트는 건드리지 않는다.
- 상대역: `uv run python scripts/bridge_selftest.py --server http://127.0.0.1:8000 --seconds 10` (uid 2000·1000으로 톤 송신, 왕복 지연 측정).
- 12:3x 내 임시 서버(:8011, 같은 `server.app`)에서: 전화 경로 왕복 134ms(편도 약 67ms), 안경 경로 왕복 106ms(편도 약 53ms), 10초 송신 → 9.97s/9.99s 되돌아옴, 서버 브리지 수신 최대 간격 133ms, **브리지 안 대기 최대 3ms(평균 0.1ms)**, 이벤트 루프 최대 지연 2ms, 버림 0 — PASS. 공유 서버(:8000) 결과는 아래 "실서버 1회"에.
- 한 프로세스 안 브리지끼리(셀프테스트 기본) 편도 지연 109ms.
- 새 지표 `queue_wait_max_ms`/`queue_wait_avg_ms`: Agora 콜백에서 받은 프레임이 `recv_pcm16`으로 나갈 때까지 브리지 안에서 머문 시간. `phone_bridge_closed` 인시던트 로그에 같이 남고 `scripts/metrics.py`가 "브리지 대기" 열로 보여 준다. `metrics.py`는 ws6의 `phone_stream_end`(B 첫 음성 `first_out_s`, 프레임 수, `clears`)도 읽는다.

## A7 (bridge 모드 안경 오디오) 프레임 형식 — ws1과 맞출 것
| | 값 |
|---|---|
| 소켓 | `/ws/glasses`의 **바이너리 프레임** (제어 JSON과 같은 소켓, 텍스트 프레임과 섞여 온다) |
| 형식 | PCM16LE, mono, 16000Hz, 헤더 없음 (WAV 헤더 넣지 말 것) |
| 안경 → 서버 | 100–250ms씩 = **3200–8000바이트**, 짝수 길이. 1초(32000바이트) 넘는 프레임은 버린다. 더 잘게(20ms=640바이트) 보내도 된다 |
| 서버 → 안경 | **3200바이트(100ms)** 단위, 발화 끝 자투리는 더 짧게(짝수) 60ms 뒤에 온다. 도착한 순서대로 이어 붙여 재생 |
| 반이중 | 서버가 에이전트 음성을 보낸 시각 + 그 길이 + **300ms** 동안 온 마이크 프레임은 서버가 버린다. 안경은 계속 보내도 된다(끊지 않아도 됨). 에이전트 말 도중 끼어들기는 안 된다 |
| 재생 버퍼 | 안경은 도착한 PCM을 바로 큐에 넣어 재생. 100ms 넘게 미리 모으지 말 것(반이중 창이 어긋난다) |
| `audio_reset` | 받으면 재생 큐를 비운다 (지금 서버는 보내지 않지만 계약에 있으니 처리) |
| 확인 | `.env` `DEBUG_TONE=1` → `hello` 직후 3200바이트 × 10 = 1초 440Hz. `scripts/fake_glasses.py --mic`가 같은 형식의 기준 구현 |
- Rokid AIUI에서 마이크 PCM이 16k가 아니면(예: 48k·44.1k) 안경에서 16k로 내려서 보낸다. 서버는 리샘플하지 않는다.

### 실서버 1회 (공유 :8000, 12/6 오후)
- `uv run python scripts/bridge_selftest.py --server http://127.0.0.1:8000 --seconds 10` → **PASS**
  - 전화 경로: 10.0s 송신 → 9.97s 되돌아옴, 왕복 158ms(편도 약 79ms), 서버 브리지 수신 최대 간격 91ms, 브리지 안 대기 최대 0ms, 버림 0
  - 안경 경로: 9.99s 되돌아옴, 왕복 128ms(편도 약 64ms), 수신 최대 간격 101ms, 대기 최대 1ms, 버림 0
  - 서버 이벤트 루프 최대 지연 3ms. 충돌 보고서 새로 없음(14 → 14).
- 주의: 엔드포인트가 이미 살아 있어서(lead가 12:24에 수동 재시작할 때 작업 트리의 내 파일이 같이 올라감 — 서버는 `--reload` 없이 돈다) lead의 "재시작 뒤에" 답을 보기 전에 돌렸다. 그 시각 공유 서버에서는 ws6의 가짜 통화(DEMO-004)가 진행 중이었다 → 결과적으로 **다른 통화와 겹친 상태의 부하**다. 시험은 `loadtest-*` 채널만 썼고 인시던트(DEMO-004)·안경 연결은 시험 뒤에도 그대로였다. ws6 쪽 통화 품질에 영향이 있었는지는 ws6 확인 필요. lead가 이 1회를 B6 실서버 PASS로 기록, 재실행 없음.

## 수신 큐 한도 5초 → 30초 (ws6 가짜 전화 실측 반영)
- ws6 실측: Agora가 B의 TTS 음성을 실시간보다 훨씬 빨리(답 하나를 거의 한꺼번에) 준다. 통신사 쪽 재생 대기열이 최대 7.6초.
- 브리지 수신 큐는 넘치면 오래된 프레임부터 버리므로 한도가 답 하나보다 짧으면 **답 앞부분이 잘린다**. `MAX_QUEUE_FRAMES` 500(5초) → **3000(30초, 약 1MB)**.
- ws6 펌프가 큐를 바로바로 꺼내 가는 동안에는 큐가 쌓이지 않는다(실서버 부하 시험에서 브리지 안 대기 ≤1ms). 한도는 펌프가 멈춘 경우의 안전장치다. 버려진 수는 `phone_bridge_closed.dropped_in`으로 확인 — 0이어야 정상.
- `scripts/metrics.py`에 ws6 `phone_stream_end.backlog_max_s`를 "전화 대기열" 열로 추가.
- 반영에는 서버 재시작이 필요하다(재시작 전 서버는 한도 5초).

## /ws/glasses 자리 규칙 (13:5x, 재접속이 서로 끊는 루프 방지)
전에는 새 연결이 무조건 옛 연결을 닫아서, 클라이언트 2개(실기기 + 시뮬레이터/테스트)가 1초마다 서로 끊었다.
- 빈자리면 바로 연결. 이미 연결이 있으면 새 연결은 `hello`까지 대기(5초 안에 없으면 4408).
- 같은 클라이언트(= 같은 User-Agent + 같은 IP(`X-Forwarded-For`), 또는 hello의 `client_id`가 같음) → 옛 소켓을 닫고 교체.
- 다른 클라이언트 → 한 번만 교체하고, 밀려난 쪽의 재접속은 이긴 연결이 살아 있는 동안 **4409로 거절**.
- 현재 연결이 `device=rokid`면 `rokid`가 아닌 클라이언트(`fake_glasses` 등)는 항상 4409.
- `/api/bridge/stats`에 `glasses_session.device`, `glasses_rejected`(거절 횟수).
- 한계: 실기기와 안경 시뮬레이터가 UA·IP까지 같으면 구별 못 한다(예전처럼 서로 교체). 앱이 hello에 기기별 `client_id`를 넣으면 해결(선택, 계약 변경 아님 — 없는 필드는 무시).
- 한계: 시뮬레이터(`device=rokid`로 보내는 것)를 실기기보다 **나중에** 켜면 실기기가 밀려나고 시뮬레이터를 닫을 때까지 못 돌아온다. 야외 테스트 중에는 노트북의 안경 시뮬레이터를 켜지 말 것.
- 기기가 전파를 잃어 옛 소켓이 남아 있어도 같은 클라이언트라 바로 교체된다.

## 통화 음질: 16k→8k 저역통과 + 레벨 (codecs.pcm16k_to_ulaw8k)
원인 후보: 예전에는 `audioop.ratecv`만으로 줄여서 4–8kHz가 0–4kHz로 접혔다 (16k 5kHz 사인 → 8k에서 3kHz로 크게 남음, 테스트로 재현).
- 63탭 하프밴드 FIR(카이저 β=6, 차단 4kHz, 통과 ~3.4k / 저지 ~4.6k) → 2:1. 정수(Q15) 연산이라 프레임을 어떻게 잘라도 결과가 같다. 지연 1.94ms.
- 레벨: 말소리 피크가 -9dBFS보다 작으면 최대 +6dB까지 0.25초 시정수로 키움, 피크 -3dBFS 한도(즉시), -40dBFS 아래 샘플에서는 이득 고정.
- 시그니처·state 사용법 그대로(state 내용만 달라짐: 불투명). 640바이트 → 160바이트 그대로. 10ms 프레임당 약 24µs.
- 테스트 값: 5kHz 접힘 성분 30dB 넘게 감소, 300/1000/3000Hz ±1dB, 임펄스 지연 <5ms, 조각 크기(10ms·20ms·홀수 섞임)와 무관하게 바이트 동일.
- 아직 안 한 것: 실제 B 음성으로 '신고' 인식률 비교(ws6에 요청). 8k→16k 방향(전화 → B)은 그대로 `audioop.ratecv`.
- 실행 중 서버에는 재시작 전까지 반영 안 됨 (사람이 밖에서 시험 중 — 재시작은 lead가 나중에).
- ws6 비교 결과(같은 B 음성 고지문 12개, 서버 밖 변환 → 받아쓰기, 표는 `docs/notes/WS6.md`): '모의 신고' 정확 예전 4/12 → 새 5/12, 글자 일치 0.975·0.982 → 0.975·0.986, 음량 약 +1dB, 유성 프레임 비율 그대로. 해로운 점 없음, 이득 값 조정 불필요.
  **'신고→신보'는 코덱 탓이 아니다**: 8k로 줄이기 전 16k 원본에서도 1–2/6으로 나온다 (B 음성 합성 또는 받아쓰기 쪽 문제). 새 변환은 유지.
