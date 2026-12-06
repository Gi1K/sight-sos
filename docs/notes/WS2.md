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

## 기기 확인용 (`10_DEVICE_TEST.md` 대본에 넣을 후보 — lead에게 요청)
기본 모드(whip)에서 안경을 빌렸을 때 1분:
1. 앱을 열면 서버 로그에 `glasses registered` → HUD에 "SIGHT SOS / 대기 중".
2. 템플 버튼 → 서버 로그 `sos` → HUD "SOS 시작".
3. 30초 가만히 둔 뒤에도 연결 유지(15초 ping). 끊겼다면 서버 로그 `glasses disconnected`.
4. Wi-Fi를 껐다 켜서 재접속 → `glasses reconnected` 없이 새 `glasses registered`, HUD 다시 표시.

WHIP이 실기기에서 실패했을 때만(bridge 예비):
5. `.env`에 `GLASSES_AUDIO=bridge`, `DEBUG_TONE=1` → 앱을 열면 **1초 "삐" 소리**가 안경 스피커에서 나는지(서버→안경 PCM 재생 확인).
6. 말했을 때 서버 로그 종료 줄의 `mic_frames`가 늘어나는지, 에이전트가 말하는 동안 `mic_dropped`가 늘어나는지(반이중).
