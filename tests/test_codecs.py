"""WS2 코덱: μ-law 8k ⇄ PCM16 16k, 유성 판정."""
import math
import struct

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
