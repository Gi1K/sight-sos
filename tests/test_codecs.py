"""WS2 코덱: μ-law 8k ⇄ PCM16 16k, 유성 판정."""
import math
import struct

import audioop

import numpy as np

from server.bridge import codecs
from server.bridge.codecs import is_voiced_ulaw, pcm16k_to_ulaw8k, ulaw8k_to_pcm16k


def sine16k(seconds: float, hz: float = 440.0, amp: int = 12000) -> bytes:
    n = int(16000 * seconds)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * hz * i / 16000)) for i in range(n)))


def rms(pcm: bytes) -> float:
    s = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    return math.sqrt(sum(v * v for v in s) / len(s))


def crossings_hz(pcm: bytes, rate: int) -> float:
    s = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    return sum(1 for a, b in zip(s, s[1:]) if a < 0 <= b) / (len(s) / rate)


def test_ulaw_frame_becomes_20ms_pcm16k():
    state = None
    sizes = []
    for _ in range(50):
        out, state = ulaw8k_to_pcm16k(b"\xff" * 160, state)
        sizes.append(len(out))
    assert sizes[0] in (638, 640)            # 리샘플러 첫 프레임만 1샘플 짧을 수 있다
    assert set(sizes[1:]) == {640}           # 이후 20ms = 640바이트
    assert all(n % 2 == 0 for n in sizes)


def test_pcm16k_frame_becomes_160_ulaw_bytes():
    state = None
    for _ in range(50):
        out, state = pcm16k_to_ulaw8k(bytes(640), state)
        assert len(out) == 160
    out, _ = pcm16k_to_ulaw8k(bytes(641), None)  # 홀수 바이트도 예외 없이
    assert len(out) == 160


def test_roundtrip_keeps_signal():
    src = sine16k(1.0)
    down = up = None
    back = bytearray()
    for i in range(0, len(src), 640):
        ulaw, down = pcm16k_to_ulaw8k(src[i:i + 640], down)
        pcm, up = ulaw8k_to_pcm16k(ulaw, up)
        back.extend(pcm)
    back = bytes(back)
    assert abs(len(back) - len(src)) <= 4
    body = back[3200:-3200]
    assert 0.7 < rms(body) / rms(src) < 1.3                # 크기 보존
    assert abs(crossings_hz(body, 16000) - 440) < 15       # 주파수 보존


def test_state_carries_between_calls():
    """상태를 넘기면 프레임 경계에서 끊김(큰 튐)이 없다."""
    src = sine16k(0.2)
    state = None
    out = bytearray()
    for i in range(0, len(src), 640):
        ulaw, state = pcm16k_to_ulaw8k(src[i:i + 640], state)
        out.extend(ulaw)
    whole, _ = pcm16k_to_ulaw8k(src, None)
    assert bytes(out) == whole


def decode(ulaw: bytes) -> np.ndarray:
    return np.frombuffer(audioop.ulaw2lin(ulaw, 2), dtype="<i2").astype(float)


def tone_level(x: np.ndarray, hz: float, rate: int = 8000) -> float:
    """hz 성분의 진폭 (창 없이 정수 주기 구간에서)."""
    t = np.arange(len(x)) / rate
    return 2 * abs(np.sum(x * np.exp(-2j * np.pi * hz * t))) / len(x)


def test_5khz_does_not_fold_into_voice_band():
    """16k의 5kHz는 필터 없이 줄이면 8k에서 3kHz로 접힌다. 예전 방식(audioop.ratecv)보다 30dB 넘게 작아야 한다."""
    src = sine16k(1.0, hz=5000)
    old = decode(audioop.lin2ulaw(audioop.ratecv(src, 2, 1, 16000, 8000, None)[0], 2))[800:]
    new = decode(pcm16k_to_ulaw8k(src, None)[0])[800:]
    assert tone_level(old, 3000) > 3000                       # 예전: 접힌 성분이 크게 남는다
    assert 20 * math.log10(tone_level(old, 3000) / max(tone_level(new, 3000), 1e-9)) > 30
    for hz in (300, 1000, 3000):                              # 음성 대역은 그대로 (±1dB)
        out = decode(pcm16k_to_ulaw8k(sine16k(1.0, hz=hz), None)[0])[800:]
        assert abs(20 * math.log10(tone_level(out, hz) / 12000)) < 1.0, hz


def test_frames_join_without_clicks_for_any_chunking():
    src = sine16k(0.5, hz=440, amp=6000) + sine16k(0.5, hz=1300, amp=20000)
    whole, _ = pcm16k_to_ulaw8k(src, None)
    for sizes in ([320], [640], [2, 318, 6, 1000, 14]):       # 10ms, 20ms, 홀수 샘플 수가 섞인 조각
        state, out, i, k = None, bytearray(), 0, 0
        while i < len(src):
            n = sizes[k % len(sizes)]
            ulaw, state = pcm16k_to_ulaw8k(src[i:i + n], state)
            out.extend(ulaw)
            i, k = i + n, k + 1
        assert bytes(out) == whole, sizes
    x = decode(pcm16k_to_ulaw8k(sine16k(0.5, hz=440), None)[0])[400:]
    step = 12000 * 2 * math.pi * 440 / 8000                   # 사인파의 최대 기울기
    assert np.max(np.abs(np.diff(x))) < step * 1.25           # 경계에서 튀는 샘플이 없다


def test_decimator_delay_under_5ms():
    assert codecs.DECIM_DELAY_MS < 5
    click = bytearray(3200)
    click[1600:1602] = struct.pack("<h", 20000)               # 16k 샘플 800 = 50.0ms
    out = decode(pcm16k_to_ulaw8k(bytes(click), None)[0])
    delay_ms = int(np.argmax(np.abs(out))) / 8 - 50.0
    assert 0 <= delay_ms < 5


def test_limiter_and_gentle_normalization():
    loud = decode(pcm16k_to_ulaw8k(sine16k(1.0, hz=1000, amp=32000), None)[0])
    assert np.max(np.abs(loud)) <= codecs.CEILING * 1.03      # 피크 -3dBFS (μ-law 양자화 여유)
    assert np.max(np.abs(loud[4000:])) > codecs.CEILING * 0.9  # 눌렀을 뿐 줄이지는 않는다
    quiet = decode(pcm16k_to_ulaw8k(sine16k(2.0, hz=1000, amp=3000), None)[0])
    assert 1.8 < tone_level(quiet[8000:], 1000) / 3000 <= 2.05   # 작은 음성은 최대 +6dB
    assert tone_level(quiet[:400], 1000) / 3000 < 1.3            # 갑자기가 아니라 천천히
    mid = decode(pcm16k_to_ulaw8k(sine16k(1.0, hz=1000, amp=14000), None)[0])
    assert abs(tone_level(mid[4000:], 1000) / 14000 - 1) < 0.05  # 보통 크기는 그대로
    hiss = decode(pcm16k_to_ulaw8k(sine16k(1.0, hz=1000, amp=100), None)[0])
    assert tone_level(hiss[4000:], 1000) < 130                   # 잡음 수준은 키우지 않는다


def test_is_voiced_ulaw():
    silence = b"\xff" * 160
    assert not is_voiced_ulaw(silence)
    assert not is_voiced_ulaw(b"")
    loud, _ = pcm16k_to_ulaw8k(sine16k(0.02, amp=12000), None)
    assert is_voiced_ulaw(loud)
    quiet, _ = pcm16k_to_ulaw8k(sine16k(0.02, amp=60), None)
    assert not is_voiced_ulaw(quiet)
    # 기준: (b & 0x7f) < 91 인 바이트 비율 ≥ share
    frame = bytes([0x10] * 25 + [0xFF] * 135)   # 15.6% < 16%
    assert not is_voiced_ulaw(frame)
    frame = bytes([0x10] * 26 + [0xFF] * 134)   # 16.25%
    assert is_voiced_ulaw(frame)
    assert is_voiced_ulaw(bytes([0x90] * 26 + [0xFF] * 134))  # 부호 비트는 무시
