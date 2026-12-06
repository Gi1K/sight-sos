"""B6: 실서버 프로세스 안에서 전화 + 안경 브리지를 동시에 돌려 보는 부하 시험 (에이전트·전화 없이).

서버가 시험 전용 채널 두 개에 실제 uid로 들어가 받은 음성을 되돌려 준다:
- 안경 경로: loadtest-<run>-g, uid 8001, 1000의 음성을 그대로 되돌림
- 전화 경로: loadtest-<run>-p, uid 9001, 2000의 음성을 μ-law 8k 160바이트 프레임으로 바꿨다가 다시 PCM16k로 (실통화와 같은 코덱 부하)
상대역(uid 1000·2000)은 `scripts/bridge_selftest.py --server …`가 맡아 톤을 보내고 왕복 지연을 잰다.
실제 채널(sos-glasses, sos-phone-*)과 manager의 브리지는 건드리지 않는다.
"""
import asyncio
import logging
import time
import uuid

from server.bridge import manager
from server.bridge.agora_bridge import AgoraAudioBridge
from server.bridge.codecs import ULAW_FRAME, pcm16k_to_ulaw8k, ulaw8k_to_pcm16k

log = logging.getLogger("sightsos.bridge")
MAX_SECONDS = 30.0

_task: asyncio.Task | None = None
last: dict | None = None


def running() -> bool:
    return _task is not None and not _task.done()


async def _echo_plain(bridge: AgoraAudioBridge) -> None:
    while True:
        bridge.push_pcm16(await bridge.recv_pcm16())


async def _echo_phone(bridge: AgoraAudioBridge) -> None:
    down = up = None
    ulaw = bytearray()
    while True:
        chunk, down = pcm16k_to_ulaw8k(await bridge.recv_pcm16(), down)
        ulaw.extend(chunk)
        while len(ulaw) >= ULAW_FRAME:
            pcm, up = ulaw8k_to_pcm16k(bytes(ulaw[:ULAW_FRAME]), up)
            del ulaw[:ULAW_FRAME]
            bridge.push_pcm16(pcm)


async def _loop_lag(out: dict) -> None:
    """이벤트 루프가 얼마나 밀리는지 (서버의 다른 일과 섞였을 때)."""
    while True:
        t = time.monotonic()
        await asyncio.sleep(0.01)
        out["loop_lag_max_ms"] = max(out["loop_lag_max_ms"], round((time.monotonic() - t - 0.01) * 1000))


async def _run(run: str, seconds: float, ready: asyncio.Future) -> None:
    global last
    result = {"run": run, "seconds": seconds, "status": "running", "loop_lag_max_ms": 0, "started_at": time.time()}
    last = result
    bridges: list[AgoraAudioBridge] = []
    tasks: list[asyncio.Task] = []
    try:
        specs = [(f"loadtest-{run}-g", manager.GLASSES_UID, manager.AGENT_A_UID),
                 (f"loadtest-{run}-p", manager.PHONE_UID, manager.AGENT_B_UID)]
        for channel, uid, listen in specs:
            token = await asyncio.to_thread(manager.bridge_token, channel, uid)
            bridges.append(AgoraAudioBridge(channel, uid, token, listen_uid=listen))
        await asyncio.gather(*(b.start() for b in bridges))
        tasks = [asyncio.create_task(_echo_plain(bridges[0])), asyncio.create_task(_echo_phone(bridges[1])),
                 asyncio.create_task(_loop_lag(result))]
        ready.set_result(None)
        await asyncio.sleep(seconds)
        result["status"] = "done"
    except Exception as e:
        result["status"] = f"failed: {type(e).__name__}"
        log.exception("bridge loadtest failed")
        if not ready.done():
            ready.set_result(None)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        result["glasses"], result["phone"] = (bridges[i].stats() if len(bridges) > i else None for i in (0, 1))
        await asyncio.gather(*(b.close() for b in bridges), return_exceptions=True)
        log.info("bridge loadtest %s", result)


async def start(seconds: float) -> dict:
    """브리지 둘이 채널에 들어간 뒤 돌아온다. 이미 돌고 있으면 그 실행을 알려 준다."""
    global _task
    if running():
        return {"ok": False, "error": "already_running", "run": last and last["run"]}
    seconds = max(1.0, min(float(seconds), MAX_SECONDS))
    run = uuid.uuid4().hex[:6]
    ready: asyncio.Future = asyncio.get_running_loop().create_future()
    _task = asyncio.create_task(_run(run, seconds, ready))
    await ready
    ok = bool(last) and last["status"] == "running"
    return {"ok": ok, "run": run, "seconds": seconds, "status": last["status"] if last else None,
            "channels": {"glasses": {"channel": f"loadtest-{run}-g", "agent_uid": manager.AGENT_A_UID, "bridge_uid": manager.GLASSES_UID},
                         "phone": {"channel": f"loadtest-{run}-p", "agent_uid": manager.AGENT_B_UID, "bridge_uid": manager.PHONE_UID}}}
