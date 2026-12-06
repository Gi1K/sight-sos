"""브리지 셀프테스트 — 에이전트 없이 Agora 왕복만 확인한다 (키는 .env, 출력하지 않음).

  uv run python scripts/bridge_selftest.py            # 브리지 2개: 7001이 440Hz 2초 송신 → 7002가 1.5초 이상 수신하면 PASS
  uv run python scripts/bridge_selftest.py --load     # B6: 한 프로세스에 통화 2쌍(브리지 4개) 동시, 10초
  uv run python scripts/bridge_selftest.py --server http://127.0.0.1:8000 [--seconds 10]
      # B6 실서버: 서버 프로세스가 시험 채널 2개(전화 경로·안경 경로)에서 되돌려 주고, 이 스크립트가 에이전트 역(uid 2000·1000)으로
      # 톤을 보내 왕복 지연·수신 간격을 잰다. 발신·에이전트·OpenAI 호출 없음. 실제 채널(sos-*)은 건드리지 않는다.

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


async def collect(bridge: AgoraAudioBridge, seconds: float, mark: dict | None = None) -> bytes:
    """seconds 동안 받는다. mark가 있으면 소리가 처음 들린 시각을 mark["first_loud"]에 적는다."""
    out = bytearray()
    try:
        async with asyncio.timeout(seconds):
            while True:
                frame = await bridge.recv_pcm16()
                if mark is not None and "first_loud" not in mark and frame and \
                        max(abs(v) for v in struct.unpack(f"<{len(frame) // 2}h", frame[:len(frame) & ~1])) > 1000:
                    mark["first_loud"] = time.monotonic()
                out.extend(frame)
    except TimeoutError:
        pass
    return bytes(out)


def loud_seconds(pcm: bytes) -> float:
    """소리가 실린 10ms 프레임만 센 길이 (되돌아온 톤의 실제 길이)."""
    n = 0
    for i in range(0, len(pcm) - 319, 320):
        if max(abs(v) for v in struct.unpack("<160h", pcm[i:i + 320])) > 1000:
            n += 1
    return n / 100


async def echo_client(name: str, channel: str, my_uid: str, peer_uid: str, seconds: float, hz: float) -> dict:
    """서버 브리지(peer_uid)가 되돌려 주는 채널에서 에이전트 역(my_uid)을 맡아 왕복을 잰다."""
    token = await asyncio.to_thread(bridge_token, channel, my_uid)
    b = AgoraAudioBridge(channel, my_uid, token, listen_uid=peer_uid)
    try:
        await b.start()
        await asyncio.sleep(0.7)
        b.clear_inbound()
        mark: dict = {}
        recv_task = asyncio.create_task(collect(b, seconds + 2.0, mark))
        t_send = time.monotonic()
        await send_realtime(b, tone(seconds, hz))
        got = await recv_task
        rt = round((mark["first_loud"] - t_send) * 1000) if "first_loud" in mark else None
        return {"name": name, "channel": channel, "sent_s": seconds, "echo_s": loud_seconds(got),
                "recv_hz": round(dominant_hz(got)), "expect_hz": hz, "round_trip_ms": rt, "client": b.stats()}
    finally:
        await b.close()


async def server_load(server: str, seconds: float) -> bool:
    import httpx
    from server.config import settings
    headers = {"X-Glasses-Token": settings.GLASSES_TOKEN}
    async with httpx.AsyncClient(base_url=server.rstrip("/"), headers=headers, timeout=30) as http:
        r = await http.post("/api/bridge/loadtest", params={"seconds": seconds + 6})
        r.raise_for_status()
        info = r.json()
        if not info.get("ok"):
            print(f"FAIL 서버가 부하 시험을 시작하지 못함: {info.get('error') or info.get('status')}")
            return False
        ch = info["channels"]
        results = await asyncio.gather(
            echo_client("전화 경로", ch["phone"]["channel"], ch["phone"]["agent_uid"], ch["phone"]["bridge_uid"], seconds, 440.0),
            echo_client("안경 경로", ch["glasses"]["channel"], ch["glasses"]["agent_uid"], ch["glasses"]["bridge_uid"], seconds, 880.0),
            return_exceptions=True)
        srv = None
        for _ in range(40):  # 서버 쪽 실행이 끝나 지표가 채워질 때까지
            srv = (await http.get("/api/bridge/stats")).json().get("loadtest") or {}
            if srv.get("run") == info["run"] and srv.get("status") != "running":
                break
            await asyncio.sleep(0.5)
    ok = True
    for r in results:
        if isinstance(r, Exception):
            print(f"FAIL {type(r).__name__}: {r}")
            ok = False
            continue
        side = srv.get("phone" if r["name"] == "전화 경로" else "glasses") or {}
        good = r["echo_s"] >= seconds * 0.9 and abs(r["recv_hz"] - r["expect_hz"]) < 40 and r["round_trip_ms"] is not None
        ok = ok and good
        print(f"{'PASS' if good else 'FAIL'} {r['name']} {r['channel']}: 송신 {r['sent_s']}s → 되돌아온 소리 {r['echo_s']}s, "
              f"{r['recv_hz']}Hz(기대 {r['expect_hz']:.0f}), 왕복 지연 {r['round_trip_ms']}ms (편도 약 {round((r['round_trip_ms'] or 0) / 2)}ms)")
        print(f"     서버 브리지: 수신 {side.get('seconds_in')}s, 수신 최대 간격 {side.get('in_gap_max_ms')}ms, "
              f"송신 최대 간격 {side.get('out_gap_max_ms')}ms, 브리지 안 대기 최대 {side.get('queue_wait_max_ms')}ms"
              f"(평균 {side.get('queue_wait_avg_ms')}ms), 버림 {side.get('dropped_in')}")
    print(f"     서버 이벤트 루프 최대 지연 {srv.get('loop_lag_max_ms')}ms, 서버 쪽 상태 {srv.get('status')}")
    return ok and srv.get("status") == "done"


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
        mark: dict = {}
        recv_task = asyncio.create_task(collect(rx, seconds + 1.5, mark))
        t_send = time.monotonic()
        await send_realtime(tx, tone(seconds, hz))
        got = await recv_task
        voiced = dominant_hz(got)
        return {"channel": channel, "join_s": round(joined, 2), "sent_s": seconds, "recv_s": round(len(got) / 32000, 2),
                "one_way_ms": round((mark["first_loud"] - t_send) * 1000) if "first_loud" in mark else None,
                "recv_hz": round(voiced), "expect_hz": hz, "rx": rx.stats(), "tx": tx.stats()}
    finally:
        await asyncio.gather(tx.close(), rx.close(), return_exceptions=True)


def verdict(r: dict, need_s: float) -> bool:
    ok = r["recv_s"] >= need_s and abs(r["recv_hz"] - r["expect_hz"]) < 40
    first = r["rx"]["first_frame"] or {}
    print(f"{'PASS' if ok else 'FAIL'} {r['channel']}: 접속 {r['join_s']}s, 송신 {r['sent_s']}s → 수신 {r['recv_s']}s, "
          f"주파수 {r['recv_hz']}Hz(기대 {r['expect_hz']:.0f}), 편도 지연 {r['one_way_ms']}ms, 수신 최대 간격 {r['rx']['in_gap_max_ms']}ms, "
          f"송신 최대 간격 {r['tx']['out_gap_max_ms']}ms, 프레임 {first.get('bytes')}B@{first.get('rate')}Hz "
          f"uid형 {first.get('uid_type')}, 버림 {r['rx']['dropped_in']}")
    return ok


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--load", action="store_true", help="통화 2쌍 동시 (브리지 4개) 10초")
    p.add_argument("--server", help="실서버 프로세스 부하 시험 (예: http://127.0.0.1:8000)")
    p.add_argument("--seconds", type=float, default=10.0)
    a = p.parse_args()
    t0 = time.monotonic()
    await asyncio.to_thread(get_service)
    print(f"agora service ready in {time.monotonic() - t0:.1f}s")
    if a.server:
        ok = await server_load(a.server, min(a.seconds, 20.0))
        print("PASS" if ok else "FAIL")
        return 0 if ok else 1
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
