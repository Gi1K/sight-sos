"""전화(G.711 μ-law 8kHz) ⇄ Agora(PCM16LE 16kHz) 변환 (docs/03_CONTRACTS.md §7 WS2).

state는 변환기 상태다. 통화(방향)마다 None으로 시작해서 돌려받은 값을 다음 호출에 그대로 넘긴다 (내용은 보지 않는다).
20ms μ-law 160바이트 → PCM16k 640바이트 (첫 프레임만 리샘플러 시작 때문에 638바이트).

16k → 8k (에이전트 B 음성 → 전화):
1. 하프밴드 저역통과 FIR(63탭, 통과 ~3.4kHz / 차단 ~4.6kHz, 약 -60dB) 뒤 2:1로 줄인다. 필터 없이 줄이면
   4–8kHz('ㅅ·ㅊ' 같은 마찰음)가 0–4kHz로 접혀 들어와 자음이 뭉개진다. 지연 31샘플(1.9ms).
   앞 프레임의 마지막 62샘플을 state에 들고 있어 프레임 경계가 이어진다. 정수 연산이라 어떻게 잘라 넣어도 결과가 같다.
2. 작은 음성은 최대 +6dB까지 천천히 키우고(피크 -9dBFS 목표), 피크는 -3dBFS를 넘지 않게 누른다.
"""
import math
import warnings

import numpy as np

with warnings.catch_warnings():  # audioop는 3.13에서 빠진다. 이 저장소는 3.12 고정 (pyproject.toml)
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

ULAW_FRAME = 160   # 20ms @ 8kHz μ-law
PCM16K_FRAME = 640  # 20ms @ 16kHz PCM16 mono


def ulaw8k_to_pcm16k(data: bytes, state) -> tuple[bytes, object]:
    pcm8 = audioop.ulaw2lin(data, 2)
    return audioop.ratecv(pcm8, 2, 1, 8000, 16000, state)


def _halfband(taps: int = 63, beta: float = 6.0) -> np.ndarray:
    n = np.arange(taps) - (taps - 1) / 2
    h = 0.5 * np.sinc(n / 2) * np.kaiser(taps, beta)   # 차단 fs/4 = 4kHz
    return np.round(h / h.sum() * (1 << 15)).astype(np.int64)


_H = _halfband()
_HIST = len(_H) - 1
DECIM_DELAY_MS = (_HIST / 2) / 16.0          # 1.94ms

CEILING = 32768 * 10 ** (-3 / 20)            # 피크 한도 -3dBFS
NORM_PEAK = 32768 * 10 ** (-9 / 20)          # 이보다 작은 음성은 여기까지 키운다
MAX_GAIN = 2.0                               # +6dB
NOISE_FLOOR = 32768 * 10 ** (-40 / 20)       # 이보다 작으면(무음·잡음) 이득을 건드리지 않는다
_ENV_DECAY = math.exp(-1 / (0.4 * 8000))     # 피크 추적이 내려오는 속도 (0.4초)
_GAIN_UP = 1 - math.exp(-1 / (0.25 * 8000))  # 이득을 올릴 때 (0.25초)
_GAIN_DOWN = 1 - math.exp(-1 / (0.005 * 8000))


def _level(x: np.ndarray, env: float, gain: float) -> tuple[np.ndarray, float, float]:
    """샘플 단위 이득: 느린 정규화 + 즉시 듣는 피크 한도. env ≥ |x| 이므로 출력 피크 ≤ CEILING."""
    out = np.empty(len(x))
    for i, v in enumerate(x.tolist()):
        a = abs(v)
        env = a if a > env else env * _ENV_DECAY
        if a > NOISE_FLOOR:               # 말소리가 있는 샘플에서만 이득을 움직인다 (쉬는 동안 잡음을 키우지 않게)
            want = min(MAX_GAIN, max(1.0, NORM_PEAK / env))
            gain += (want - gain) * (_GAIN_UP if want > gain else _GAIN_DOWN)
        g = min(gain, CEILING / env) if env > CEILING else gain
        out[i] = v * g
    return out, env, gain


def pcm16k_to_ulaw8k(data: bytes, state) -> tuple[bytes, object]:
    data = data[:len(data) & ~1]  # 홀수 바이트는 버린다
    hist, phase, env, gain = state or (np.zeros(_HIST, dtype=np.int64), 0, NORM_PEAK, 1.0)
    x = np.concatenate((hist, np.frombuffer(data, dtype="<i2").astype(np.int64)))
    n = len(x) - _HIST
    if n == 0:
        return b"", (hist, phase, env, gain)
    y = np.convolve(x, _H, "valid")[phase::2]          # 짝수 번째(통화 전체 기준) 샘플만
    out, env, gain = _level(y / 32768.0, env, gain)
    pcm8 = np.clip(np.rint(out), -32768, 32767).astype("<i2").tobytes()
    return audioop.lin2ulaw(pcm8, 2), (x[-_HIST:], (phase + n) % 2, env, gain)


def is_voiced_ulaw(frame: bytes, share: float = 0.16) -> bool:
    """유성 판정: μ-law 바이트 중 (b & 0x7f) < 91 (큰 진폭) 비율이 share 이상 (계약 §6, Node 데모 audiblePcmu와 같은 기준)."""
    if not frame:
        return False
    loud = sum(1 for b in frame if (b & 0x7F) < 91)
    return loud / len(frame) >= share
