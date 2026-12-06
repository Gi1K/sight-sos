"""Agora 채널 ⇄ 서버 오디오 브리지 (PCM16LE mono 16kHz). docs/03_CONTRACTS.md §7 WS2.

12/5 실통화로 검증된 `prep/phone_test.py`의 AgoraBridge와 같은 호출 순서다 (docs/04_VERIFIED_FACTS.md D):
  connect → set_playback_audio_frame_before_mixing_parameters(1, 16000) → register_audio_frame_observer → publish_audio
- push는 bytearray, 640바이트(20ms) 단위로만 (bytes면 TypeError, 1ms 배수가 아니면 -1002).
- 수신 콜백(SDK 스레드)에서는 복사만 하고 이벤트 루프로 넘긴다.
- AgoraService는 프로세스에 1개 (uvicorn 워커 1개).
"""
import asyncio
import atexit
import logging
import os
import threading
import time

from server.config import ROOT, settings

log = logging.getLogger("sightsos.bridge")

FRAME_BYTES = 640            # 20ms @ 16kHz mono PCM16
# 수신 큐 상한 (SDK는 10ms 프레임 → 30초). 넘치면 오래된 것부터 버린다.
# Agora는 에이전트 TTS를 실시간보다 빨리 한꺼번에 주기도 한다 (ws6 가짜 전화 실측: 재생 대기열 최대 7.6초) → 답 하나가 통째로 들어갈 만큼 넉넉하게.
MAX_QUEUE_FRAMES = 3000
UTTERANCE_GAP_S = 0.3        # 이보다 긴 간격은 발화 사이 침묵으로 보고 지표에서 뺀다
CONNECT_TIMEOUT_S = 8.0
LOG_DIR = ROOT / "runtime" / "agora_log"

_service = None
_service_lock = threading.RLock()
_open_conns: set = set()     # 아직 release하지 않은 RTC 연결 (서비스보다 먼저 닫아야 한다)
_atexit_registered = False


def get_service():
    """AgoraService 프로세스 싱글톤. 첫 호출 때 네이티브 SDK를 내려받으므로 서버 시작 시 미리 부른다 (블로킹)."""
    global _service
    with _service_lock:
        if _service is None:
            if "PYTEST_CURRENT_TEST" in os.environ and os.environ.get("SIGHTSOS_AGORA_IN_TESTS") != "1":
                # 테스트는 네이티브 SDK를 띄우지 않는다 (가짜 브리지를 쓴다). 실제 확인은 scripts/bridge_selftest.py
                raise RuntimeError("AgoraService is disabled under pytest")
            if not settings.AGORA_APP_ID:
                raise RuntimeError("AGORA_APP_ID가 비어 있습니다 (.env)")
            from agora.rtc.agora_service import AgoraService, AgoraServiceConfig
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            cfg = AgoraServiceConfig()
            cfg.appid = settings.AGORA_APP_ID
            cfg.log_path = str(LOG_DIR / "agorasdk.log")
            cfg.log_file_size_kb = 1024
            cfg.data_dir = cfg.config_dir = str(LOG_DIR)
            svc = AgoraService()
            rc = svc.initialize(cfg)
            log.info("agora service initialize rc=%s", rc)
            _service = svc
            global _atexit_registered
            if not _atexit_registered:  # release 없이 프로세스가 끝나면 libAgoraRtcKit이 abort한다 (macOS 충돌 창)
                atexit.register(release_service)
                _atexit_registered = True
        return _service


def release_service() -> None:
    """프로세스 종료 전에 부른다 (블로킹, 여러 번 불러도 됨): 열린 연결을 모두 닫고 AgoraService를 release."""
    global _service
    with _service_lock:
        for conn in list(_open_conns):
            _release_conn(conn)
        svc, _service = _service, None
        if svc is not None:
            try:
                svc.release()
                log.info("agora service released")
            except Exception:
                log.exception("agora service release failed")


def _release_conn(conn) -> None:
    with _service_lock:
        if conn not in _open_conns:
            return
        _open_conns.discard(conn)
        try:
            conn.disconnect()
            conn.release()
        except Exception:
            log.exception("agora connection release failed")


class AgoraAudioBridge:
    """채널에 uid로 들어가 PCM16 16k를 publish하고, listen_uid(없으면 전원)의 음성을 PCM16 16k로 받는다."""

    def __init__(self, channel: str, uid: str, token: str, listen_uid: str | None = None):
        self.channel, self.uid, self.token = channel, str(uid), token
        self.listen_uid = str(listen_uid) if listen_uid is not None else None
        self._conn = None
        self._obs = self._conn_obs = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()  # (SDK 콜백 시각, PCM)
        self._up = bytearray()
        self._connected = threading.Event()
        self._fail_reason: str | None = None
        self._closed = False
        self._push_warned = False
        # 지표 (B5): SDK 스레드에서 정수·실수만 갱신한다
        self.frames_in = 0
        self.bytes_in = 0
        self.frames_out = 0
        self.dropped_in = 0
        self.in_gap_max_s = 0.0
        self.out_gap_max_s = 0.0
        self.queue_wait_max_s = 0.0   # 콜백에서 받은 뒤 recv_pcm16으로 꺼낼 때까지 (브리지 안에서 머문 시간)
        self._queue_wait_sum = 0.0
        self._queue_wait_n = 0
        self._in_last = 0.0
        self._out_last = 0.0
        self.remote_uids: set[str] = set()
        self.first_frame_info: dict | None = None
        self.started_at = 0.0

    # ── 시작 ──
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        await asyncio.to_thread(self._start_blocking)

    def _start_blocking(self) -> None:
        from agora.rtc.agora_base import (AudioProfileType, AudioPublishType, AudioScenarioType, AudioSubscriptionOptions,
                                          ChannelProfileType, ClientRoleType, RTCConnConfig, RtcConnectionPublishConfig)
        from agora.rtc.audio_frame_observer import IAudioFrameObserver
        from agora.rtc.rtc_connection_observer import IRTCConnectionObserver
        bridge = self

        class Obs(IAudioFrameObserver):
            def on_playback_audio_frame_before_mixing(self, agora_local_user, channelId, uid, frame,
                                                      vad_result_state, vad_result_bytearray):
                # SDK 스레드. 복사와 숫자 갱신만 한다.
                if bridge.listen_uid is None or str(uid) == bridge.listen_uid:
                    now = time.monotonic()
                    if bridge._in_last:
                        gap = now - bridge._in_last
                        if bridge.in_gap_max_s < gap < UTTERANCE_GAP_S:
                            bridge.in_gap_max_s = gap
                    bridge._in_last = now
                    if bridge.first_frame_info is None:
                        bridge.first_frame_info = {"uid_type": type(uid).__name__, "bytes": len(frame.buffer),
                                                   "rate": frame.samples_per_sec, "channels": frame.channels}
                    bridge._loop.call_soon_threadsafe(bridge._enqueue, bytes(frame.buffer), now)
                return 1

        class ConnObs(IRTCConnectionObserver):
            def on_connected(self, agora_rtc_conn, conn_info, reason):
                bridge._connected.set()

            def on_reconnected(self, agora_rtc_conn, conn_info, reason):
                bridge._connected.set()

            def on_connection_failure(self, agora_rtc_conn, info, reason):
                bridge._fail_reason = f"connection_failure reason={reason}"

            def on_user_joined(self, agora_rtc_conn, user_id):
                bridge.remote_uids.add(str(user_id))

            def on_user_left(self, agora_rtc_conn, user_id, reason):
                bridge.remote_uids.discard(str(user_id))

        conn_cfg = RTCConnConfig(
            auto_subscribe_audio=1, auto_subscribe_video=0,
            client_role_type=ClientRoleType.CLIENT_ROLE_BROADCASTER,
            channel_profile=ChannelProfileType.CHANNEL_PROFILE_LIVE_BROADCASTING,
            audio_subs_options=AudioSubscriptionOptions(packet_only=0, pcm_data_only=1, bytes_per_sample=2,
                                                        number_of_channels=1, sample_rate_hz=16000))
        pub = RtcConnectionPublishConfig(
            audio_profile=AudioProfileType.AUDIO_PROFILE_DEFAULT, audio_scenario=AudioScenarioType.AUDIO_SCENARIO_AI_SERVER,
            is_publish_audio=True, is_publish_video=False, audio_publish_type=AudioPublishType.AUDIO_PUBLISH_TYPE_PCM)
        with _service_lock:
            conn = get_service().create_rtc_connection(conn_cfg, pub)
            _open_conns.add(conn)
        self._conn = conn  # 접속 실패로 빠져나가도 _release가 닫을 수 있게 먼저 잡아 둔다
        self._conn_obs = ConnObs()
        rc_reg = conn.register_observer(self._conn_obs)
        rc_connect = conn.connect(self.token, self.channel, self.uid)
        rc_params = conn.get_local_user().set_playback_audio_frame_before_mixing_parameters(1, 16000)
        self._obs = Obs()
        rc_obs = conn.register_audio_frame_observer(self._obs, 0, None)
        rc_pub = conn.publish_audio()
        self.started_at = time.monotonic()
        log.info("bridge start channel=%s uid=%s listen=%s rc: observer=%s connect=%s params=%s audio_obs=%s publish=%s",
                 self.channel, self.uid, self.listen_uid, rc_reg, rc_connect, rc_params, rc_obs, rc_pub)
        if rc_connect not in (0, None):
            self._release()
            raise ConnectionError(f"agora connect rc={rc_connect} channel={self.channel}")
        if not self._connected.wait(CONNECT_TIMEOUT_S):
            reason = self._fail_reason or "timeout"
            self._release()
            raise ConnectionError(f"agora channel join failed ({reason}) channel={self.channel} uid={self.uid}")
        log.info("bridge connected channel=%s uid=%s in %.2fs", self.channel, self.uid, time.monotonic() - self.started_at)

    # ── 수신 (채널 → 서버) ──
    def _enqueue(self, pcm: bytes, ts: float | None = None) -> None:
        if self._closed:
            return
        while self._queue.qsize() >= MAX_QUEUE_FRAMES:  # 받는 쪽이 없으면 오래된 것부터 버린다
            self._queue.get_nowait()
            self.dropped_in += 1
        self._queue.put_nowait((ts if ts is not None else time.monotonic(), pcm))
        self.frames_in += 1
        self.bytes_in += len(pcm)

    async def recv_pcm16(self) -> bytes:
        """listen_uid의 다음 음성 프레임 (SDK가 주는 10ms = 320바이트 단위)."""
        ts, pcm = await self._queue.get()
        wait = time.monotonic() - ts
        self._queue_wait_sum += wait
        self._queue_wait_n += 1
        if wait > self.queue_wait_max_s:
            self.queue_wait_max_s = wait
        return pcm

    def clear_inbound(self) -> None:
        """말 끊기: 아직 보내지 않은 에이전트 음성을 버린다."""
        while not self._queue.empty():
            self._queue.get_nowait()

    # ── 송신 (서버 → 채널) ──
    def push_pcm16(self, pcm: bytes) -> None:
        """PCM16 16k mono. 길이는 아무렇게나 줘도 되고, 640바이트(20ms)가 찰 때마다 보낸다."""
        conn = self._conn
        if conn is None or self._closed:
            return
        self._up.extend(pcm)
        while len(self._up) >= FRAME_BYTES:
            rc = conn.push_audio_pcm_data(bytearray(self._up[:FRAME_BYTES]), 16000, 1)
            del self._up[:FRAME_BYTES]
            now = time.monotonic()
            if self._out_last:
                gap = now - self._out_last
                if self.out_gap_max_s < gap < UTTERANCE_GAP_S:
                    self.out_gap_max_s = gap
            self._out_last = now
            self.frames_out += 1
            if rc not in (0, None) and not self._push_warned:
                self._push_warned = True
                log.warning("push_audio_pcm_data rc=%s channel=%s", rc, self.channel)

    # ── 지표·종료 ──
    def stats(self) -> dict:
        return {"channel": self.channel, "uid": self.uid, "listen_uid": self.listen_uid,
                "connected": self._connected.is_set() and not self._closed,
                "frames_in": self.frames_in, "seconds_in": round(self.bytes_in / 32000, 2),
                "frames_out": self.frames_out, "seconds_out": round(self.frames_out * 0.02, 2),
                "in_gap_max_ms": round(self.in_gap_max_s * 1000), "out_gap_max_ms": round(self.out_gap_max_s * 1000),
                "queue_wait_max_ms": round(self.queue_wait_max_s * 1000),
                "queue_wait_avg_ms": round(self._queue_wait_sum / self._queue_wait_n * 1000, 1) if self._queue_wait_n else None,
                "dropped_in": self.dropped_in, "queued": self._queue.qsize(),
                "remote_uids": sorted(self.remote_uids), "first_frame": self.first_frame_info}

    def _release(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            _release_conn(conn)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        log.info("bridge close %s", self.stats())
        await asyncio.to_thread(self._release)
        self.clear_inbound()
