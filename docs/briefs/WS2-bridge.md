# WS2 — 오디오 브리지 (패널 `ws2`, 제안 모델: Fable)

> **진행 방식**: 아래 시각은 예상치일 뿐 시작 신호가 아니다. 앞 작업이 끝나면 바로 다음 작업. 핵심(★)을 다 끝내면 `docs/08_TASK_QUEUE.md`의 내 레인 추가(＋) 항목, 레인이 비면 `herdr agent prompt lead "ws2: 레인 완료, 다음 일?"`. 진행 기록은 `docs/notes/WS2.md`에만.
> **먼저 읽기**: `AGENTS.md` → `docs/00_START_HERE.md` → `docs/01_PRODUCT_STORY.md`(지킬 이야기) → `docs/02_ARCHITECTURE.md`(두 에이전트 상호작용) → `docs/03_CONTRACTS.md` → `docs/04_VERIFIED_FACTS.md` → `docs/06_AGENT_B_PHONE.md`.
> **역질의는 핵심 기능이다** (G4, 마감 15:10). 체크포인트 마감: G1 14:00 / G2 14:30 / G3 14:45 / G4 15:10 / 길안내 15:20 / 동결 15:25.

안경(PCM16 16kHz)과 전화(μ-law 8kHz)의 음성을 **Agora 채널에 중계**하는 브리지를 만든다. 이 프로젝트에서 가장 어려운 부분이고, 안경 음성(G1)과 전화(G3)가 둘 다 여기에 달려 있다.

## 소유 파일
`server/bridge/codecs.py`, `server/bridge/agora_bridge.py`, `server/bridge/manager.py`, `server/routers/glasses_ws.py`, `scripts/bridge_selftest.py`, `tests/test_codecs.py`, `tests/test_glasses_ws.py`, `docs/notes/WS2.md`

## 읽을 것
- `docs/03_CONTRACTS.md` §1 (uid·채널), §5 (`/ws/glasses`), §7 WS2 시그니처
- `docs/04_VERIFIED_FACTS.md` C·D (Agora, Python 서버 SDK — 실측)
- SDK 예제 원본 (먼저 읽고 그대로 따라 한다):
  - https://raw.githubusercontent.com/AgoraIO-Extensions/Agora-Python-Server-SDK/main/agora_rtc/examples/example_audio_pcm_receive_and_send.py
  - https://raw.githubusercontent.com/AgoraIO-Extensions/Agora-Python-Server-SDK/main/agora_rtc/examples/observer/audio_frame_observer.py
  - https://raw.githubusercontent.com/AgoraIO-Extensions/Agora-Python-Server-SDK/main/agora_rtc/examples/common/example_base.py

## 구현 순서
1. **코덱** (13:00–13:15) — `audioop.ulaw2lin` → `ratecv(8000→16000)`, 반대로 `ratecv(16000→8000)` → `lin2ulaw`. 상태(state)를 호출 사이에 유지. `is_voiced_ulaw(frame, 0.16)`: μ-law 바이트 중 `(b & 0x7f) < 91` 비율 (오늘 Node 데모 `audiblePcmu`와 같은 기준, ws6 말 끊기에 사용). 테스트: 20ms μ-law 160바이트 → PCM16k 640바이트, 왕복 후 신호 보존.

> 우선순위: **전화 브리지(G3)가 먼저다.** 안경 음성은 주최 레시피의 WHIP 경로가 기본이라(`GLASSES_AUDIO=whip`) `/ws/glasses`는 제어 메시지만 처리하고, 오디오 브리지는 예비(`bridge` 모드)로만 만든다.
>
> **12/5 실측으로 검증된 브리지가 `prep/phone_test.py`의 `AgoraBridge`·`get_agora_service`에 있다** (`docs/04_VERIFIED_FACTS.md`). 반드시 지킬 것:
> - `push_audio_pcm_data`에는 **`bytearray`**만 (bytes면 TypeError), 길이는 **640바이트(20ms) 단위로 모아서** (1ms 배수가 아니면 -1002).
> - 수신 콜백에서 `str(uid) == "2000"`(에이전트)만 골라 `bytes(frame.buffer)`를 `call_soon_threadsafe`로 큐에.
> - 서버 시작 시 `get_service()`를 미리 호출 (첫 import 때 네이티브 SDK 다운로드).
> - `RTCConnConfig(auto_subscribe_audio=1, client_role_type=BROADCASTER, channel_profile=LIVE_BROADCASTING, audio_subs_options=AudioSubscriptionOptions(pcm_data_only=1, bytes_per_sample=2, number_of_channels=1, sample_rate_hz=16000))`, `RtcConnectionPublishConfig(audio_scenario=AI_SERVER, audio_publish_type=PCM)`, `connect → set_playback_audio_frame_before_mixing_parameters(1,16000) → register_audio_frame_observer(obs,0,None) → publish_audio` 순서가 실제로 동작했다.
2. **`AgoraAudioBridge`** (13:15–13:50)
   - `get_service()`: `AgoraService` 프로세스 싱글톤 (로그는 `runtime/agora_log/`).
   - `start()`: `RTCConnConfig`(자동 구독, `pcm_data_only=1`, 16k mono) + `RtcConnectionPublishConfig`(`AUDIO_PUBLISH_TYPE_PCM`, `AUDIO_SCENARIO_AI_SERVER`) → `connect(token, channel, uid)` → `set_playback_audio_frame_before_mixing_parameters(1, 16000)` → `register_audio_frame_observer(obs, 0, None)` → `publish_audio()`. 블로킹 호출은 `asyncio.to_thread`.
   - 수신: `on_playback_audio_frame_before_mixing`에서 `listen_uid`(에이전트 uid)만 골라 `bytes(audio_frame.buffer)`를 `loop.call_soon_threadsafe(queue.put_nowait, …)`. **콜백 안에서는 복사만.** 큐가 차면 오래된 것부터 버린다.
   - 송신: `push_pcm16`은 나머지 바이트를 모아 32바이트(1ms) 정수배만 `push_audio_pcm_data(data, 16000, 1)`.
   - 토큰은 WS3의 `rtc_token(channel, uid)`를 쓴다. 검증된 생성 방식은 `prep/phone_test.py`의 `agora_tokens`.
3. **셀프테스트** `scripts/bridge_selftest.py` — 같은 채널(`selftest-<랜덤>`)에 브리지 2개(uid 7001, 7002). 7001이 2초 440Hz를 20ms 단위 실시간으로 보내고 7002가 1.5초 이상 받으면 PASS.
4. **`manager.py`** — `ensure_glasses_bridge()`(sos-glasses/8001/listen 1000, 재사용), `open_phone_bridge(seq)`(sos-phone-<seq>/9001/listen 2000), `close_phone_bridge(seq)`.
5. **`/ws/glasses`** (13:50–14:00)
   - `token` 검증 → `hub.register_glasses(send_json, send_bytes)` (전송은 락으로 직렬화).
   - 텍스트 → `json.loads` → `core.flow.on_glasses_message(msg)`. `hello`면 `GLASSES_AUDIO=bridge`일 때 `ensure_glasses_bridge()`, `DEBUG_TONE=1`이면 1초 톤 전송.
   - 바이너리(마이크) → **반이중 게이트**(에이전트 음성을 보낸 지 300ms 안이면 버림) → `bridge.push_pcm16`.
   - 펌프 태스크: `bridge.recv_pcm16()` → 약 100ms(3200바이트)씩 모아 `hub.send_glasses_audio` → 마지막 송신 시각 갱신.
   - 연결이 끊기면 `unregister`만 하고 브리지는 재사용.

## 완료 기준
- [ ] `uv run pytest tests/test_codecs.py tests/test_glasses_ws.py` 통과
- [ ] `uv run python scripts/bridge_selftest.py` PASS (Mac에서)
- [ ] ws7의 `fake_glasses.py --mic`로 한국어 왕복 (에이전트 A는 ws3)
- [ ] **G1 (14:00)** 실기기 왕복 / **G3 (14:45)** ws6과 전화 왕복

## 먼저 확인할 것 → `docs/notes/WS2.md`
- macOS에서 SDK 동작 여부 (안 되면 즉시 lead에게 BLOCKED 보고)
- 콜백의 `uid` 타입(str/int), 프레임 크기, 인증서 없는 프로젝트에서 토큰 `""` 접속 여부
- 에이전트 음성이 16k로 리샘플되어 오는지

## 하지 말 것
콜백 안에서 SDK 호출·무거운 연산, 프로세스 안에 `AgoraService` 2개 만들기, 다른 WS 파일 수정.
