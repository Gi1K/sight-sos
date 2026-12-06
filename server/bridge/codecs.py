"""전화(G.711 μ-law 8kHz) ⇄ Agora(PCM16LE 16kHz) 변환 (docs/03_CONTRACTS.md §7 WS2).

state는 리샘플러 상태다. 통화(방향)마다 None으로 시작해서 돌려받은 값을 다음 호출에 그대로 넘긴다.
20ms μ-law 160바이트 → PCM16k 640바이트 (첫 프레임만 리샘플러 시작 때문에 638바이트).
"""
import warnings

with warnings.catch_warnings():  # audioop는 3.13에서 빠진다. 이 저장소는 3.12 고정 (pyproject.toml)
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

ULAW_FRAME = 160   # 20ms @ 8kHz μ-law
PCM16K_FRAME = 640  # 20ms @ 16kHz PCM16 mono


def ulaw8k_to_pcm16k(data: bytes, state) -> tuple[bytes, object]:
    pcm8 = audioop.ulaw2lin(data, 2)
    return audioop.ratecv(pcm8, 2, 1, 8000, 16000, state)


def pcm16k_to_ulaw8k(data: bytes, state) -> tuple[bytes, object]:
    data = data[:len(data) & ~1]  # 홀수 바이트가 오면 audioop가 예외를 낸다
    pcm8, state = audioop.ratecv(data, 2, 1, 16000, 8000, state)
    return audioop.lin2ulaw(pcm8, 2), state


def is_voiced_ulaw(frame: bytes, share: float = 0.16) -> bool:
    """유성 판정: μ-law 바이트 중 (b & 0x7f) < 91 (큰 진폭) 비율이 share 이상 (계약 §6, Node 데모 audiblePcmu와 같은 기준)."""
    if not frame:
        return False
    loud = sum(1 for b in frame if (b & 0x7F) < 91)
    return loud / len(frame) >= share
