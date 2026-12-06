"""브리지 셀프테스트 — 에이전트 없이 Agora 왕복만 확인한다 (키는 .env, 출력하지 않음).

  uv run python scripts/bridge_selftest.py            # 브리지 2개: 7001이 440Hz 2초 송신 → 7002가 1.5초 이상 수신하면 PASS
  uv run python scripts/bridge_selftest.py --load     # B6: 한 프로세스에 통화 2쌍(브리지 4개) 동시, 10초

같은 프로세스·같은 AgoraService에서 연결을 여러 개 만든다 (서버와 같은 조건).
"""
import argparse
import asyncio
import math
import struct
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.bridge.agora_bridge import AgoraAudioBridge, get_service, release_service  # noqa: E402
from server.bridge.manager import bridge_token  # noqa: E402

FRAME = 640  # 20ms


def tone(seconds: float, hz: float = 440.0, amp: int = 9000) -> bytes:
    n = int(16000 * seconds)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * hz * i / 16000)) for i in range(n)))


def dominant_hz(pcm: bytes) -> float:
    """영점 교차로 대략의 주파수 (톤이 맞게 왔는지 확인)."""
    s = struct.unpack(f"<{len(pcm) // 2}h", pcm[:len(pcm) & ~1])
    loud = [v for v in s if abs(v) > 300]
    if len(loud) < 1600:
        return 0.0
    crossings = sum(1 for a, b in zip(s, s[1:]) if a < 0 <= b)
    return crossings / (len(s) / 16000)


async def send_realtime(bridge: AgoraAudioBridge, pcm: bytes) -> None:
    t0 = time.monotonic()
    for i in range(0, len(pcm) - FRAME + 1, FRAME):
        bridge.push_pcm16(pcm[i:i + FRAME])
        await asyncio.sleep(max(0.0, t0 + (i // FRAME + 1) * 0.02 - time.monotonic()))


async def collect(bridge: AgoraAudioBridge, seconds: float) -> bytes:
    out = bytearray()
    try:
        async with asyncio.timeout(seconds):
            while True:
                out.extend(await bridge.recv_pcm16())
    except TimeoutError:
        pass
    return bytes(out)


async def pair(channel: str, tx_uid: str, rx_uid: str, seconds: float, hz: float) -> dict:
    t0 = time.monotonic()
    tok_tx, tok_rx = await asyncio.gather(asyncio.to_thread(bridge_token, channel, tx_uid),
                                          asyncio.to_thread(bridge_token, channel, rx_uid))
    tx = AgoraAudioBridge(channel, tx_uid, tok_tx, listen_uid=rx_uid)
    rx = AgoraAudioBridge(channel, rx_uid, tok_rx, listen_uid=tx_uid)
    try:
        await asyncio.gather(tx.start(), rx.start())
        joined = time.monotonic() - t0
        await asyncio.sleep(0.5)  # 서로의 구독이 자리 잡을 시간
        rx.clear_inbound()
        recv_task = asyncio.create_task(collect(rx, seconds + 1.5))
        await send_realtime(tx, tone(seconds, hz))
        got = await recv_task
        voiced = dominant_hz(got)
        return {"channel": channel, "join_s": round(joined, 2), "sent_s": seconds, "recv_s": round(len(got) / 32000, 2),
                "recv_hz": round(voiced), "expect_hz": hz, "rx": rx.stats(), "tx": tx.stats()}
    finally:
        await asyncio.gather(tx.close(), rx.close(), return_exceptions=True)


def verdict(r: dict, need_s: float) -> bool:
    ok = r["recv_s"] >= need_s and abs(r["recv_hz"] - r["expect_hz"]) < 40
    first = r["rx"]["first_frame"] or {}
    print(f"{'PASS' if ok else 'FAIL'} {r['channel']}: 접속 {r['join_s']}s, 송신 {r['sent_s']}s → 수신 {r['recv_s']}s, "
          f"주파수 {r['recv_hz']}Hz(기대 {r['expect_hz']:.0f}), 수신 최대 간격 {r['rx']['in_gap_max_ms']}ms, "
          f"송신 최대 간격 {r['tx']['out_gap_max_ms']}ms, 프레임 {first.get('bytes')}B@{first.get('rate')}Hz "
          f"uid형 {first.get('uid_type')}, 버림 {r['rx']['dropped_in']}")
    return ok


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--load", action="store_true", help="통화 2쌍 동시 (브리지 4개) 10초")
    a = p.parse_args()
    t0 = time.monotonic()
    await asyncio.to_thread(get_service)
    print(f"agora service ready in {time.monotonic() - t0:.1f}s")
    run = uuid.uuid4().hex[:6]
    if a.load:
        results = await asyncio.gather(pair(f"selftest-{run}-a", "7001", "7002", 10.0, 440.0),
                                       pair(f"selftest-{run}-b", "7003", "7004", 10.0, 880.0), return_exceptions=True)
        need = 9.0
    else:
        results = [await pair(f"selftest-{run}", "7001", "7002", 2.0, 440.0)]
        need = 1.5
    ok = True
    for r in results:
        if isinstance(r, Exception):
            print(f"FAIL {type(r).__name__}: {r}")
            ok = False
        else:
            ok = verdict(r, need) and ok
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        code = asyncio.run(main())
    finally:
        release_service()  # release 없이 끝나면 네이티브 SDK가 abort한다
    sys.exit(code)
