"""받은 media를 그대로 돌려보내는 독립 Stream WS (양방향 확인용, 본 서버와 무관).

  uv run python scripts/stream_echo.py --port 8793
  # 다른 터미널에서 프로토콜 자가 확인 (전화 없이):
  uv run python scripts/stream_echo.py --selftest

본 서버로 실통화 에코를 보려면 `scripts/smoke_call.py --mode echo`를 쓴다 (/ws/phone의 echo 경로).
이 스크립트는 /ws/phone이 의심될 때 "한국AI통신 Stream 자체는 되는가"를 가르는 용도다:
터널을 이 포트로 열고 VoiceML의 Stream url을 wss://<터널>/ 로 주면 된다.
"""
import argparse
import asyncio
import base64
import json

import websockets


async def echo(ws) -> None:
    n = 0
    async for raw in ws:
        try:
            ev = json.loads(raw)
        except (ValueError, TypeError):
            continue
        e = ev.get("event")
        if e == "start":
            print("start", {k: ev["start"].get(k) for k in ("mediaFormat", "tracks")}, flush=True)
        elif e == "media" and ev.get("media", {}).get("track", "inbound") == "inbound":
            await ws.send(json.dumps({"event": "media", "media": {"payload": ev["media"]["payload"]}}))
            n += 1
        elif e == "stop":
            break
    print(f"closed, echoed {n} frames", flush=True)


async def selftest(port: int) -> None:
    async with websockets.serve(echo, "127.0.0.1", port):
        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            payload = base64.b64encode(b"\x7f" * 160).decode()
            await ws.send(json.dumps({"event": "connected"}))
            await ws.send(json.dumps({"event": "start", "start": {
                "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}, "tracks": ["inbound"]}}))
            for _ in range(50):
                await ws.send(json.dumps({"event": "media", "media": {"track": "inbound", "payload": payload}}))
            back = [json.loads(await ws.recv()) for _ in range(50)]
            await ws.send(json.dumps({"event": "stop"}))
    assert all(b == {"event": "media", "media": {"payload": payload}} for b in back)
    print("selftest OK: 50 frames echoed")


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8793)
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    if a.selftest:
        await selftest(a.port)
        return
    async with websockets.serve(echo, "0.0.0.0", a.port):
        print(f"stream echo on :{a.port}", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
