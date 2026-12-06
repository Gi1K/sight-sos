"""Agora 에이전트 스모크 (WS3): 테스트 채널에 도구 없는 에이전트 join → speak → history → leave.

  uv run python scripts/smoke_agora.py            # 한국어 B 구성 (cedar)
  uv run python scripts/smoke_agora.py --role a   # A 구성 (marin, 인사말 있음)

키는 .env에서만 읽고 출력하지 않는다. 결과 한 줄씩: 단계, HTTP 결과, 걸린 시간.
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.services import agora_agents as aa  # noqa: E402
from server.services.agora_token import convoai_token  # noqa: E402


def step(name: str, t0: float, **kv) -> None:
    print(json.dumps({"step": name, "ms": int((time.perf_counter() - t0) * 1000), **kv}, ensure_ascii=False), flush=True)


async def main(role: str, wait: float) -> int:
    channel, uid, remote = f"sos-smoke-{int(time.time()) % 100000}", "3000", "3001"
    t0 = time.perf_counter()
    token = await asyncio.to_thread(convoai_token, channel, uid)
    step("token", t0, ok=bool(token))
    system = "너는 테스트 에이전트다. 한 문장으로 짧게 답한다." if role == "b" else aa.load_prompt("a")
    props = aa._properties(channel, uid, remote, 60, role, system, "스모크 테스트 인사입니다." if role == "a" else None, [], token)
    agent_id = None
    try:
        t = time.perf_counter()
        agent_id = await aa.join(f"sightsos-smoke-{int(time.time())}", props)
        step("join", t, agent_id=agent_id)
        await asyncio.sleep(2)
        t = time.perf_counter()
        st = await aa.status(agent_id)
        step("status", t, status=st)
        t = time.perf_counter()
        await aa.speak(agent_id, "테스트입니다. 스모크 테스트 문장이에요.", priority="INTERRUPT", interruptable=False)
        step("speak", t, ok=True)
        await asyncio.sleep(wait)
        t = time.perf_counter()
        hist = await aa.history(agent_id)
        step("history", t, n=len(hist), contents=[{"role": h.get("role"), "content": str(h.get("content"))[:80]} for h in hist])
    except Exception as e:  # noqa: BLE001
        step("error", t0, error=str(e)[:300])
        return 1
    finally:
        if agent_id:
            t = time.perf_counter()
            await aa.leave(agent_id)
            step("leave", t, ok=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["a", "b"], default="b")
    ap.add_argument("--wait", type=float, default=6.0, help="speak 후 history까지 대기 초")
    a = ap.parse_args()
    sys.exit(asyncio.run(main(a.role, a.wait)))
