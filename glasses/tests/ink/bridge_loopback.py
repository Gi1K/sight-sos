"""Run the real Ink capture/player with the WS2 router on a private loopback port.

INK_WEB_DIST=<Ink Web dist> uv run python glasses/tests/ink/bridge_loopback.py
"""

import asyncio
import os
import socket
import struct
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
import uvicorn

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from server.config import settings
from server.core.state import state
from server.routers import glasses_ws


async def main():
    frames = []

    class LocalAudioSink:
        def clear_inbound(self):
            pass

        def push_pcm16(self, pcm):
            frames.append(pcm)

        async def recv_pcm16(self):
            await asyncio.Future()

    async def ensure_bridge():
        return LocalAudioSink()

    app = FastAPI()
    app.include_router(glasses_ws.router)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(5)
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        with (
            patch.object(settings, "GLASSES_TOKEN", "ws1-loopback"),
            patch.object(settings, "GLASSES_AUDIO", "bridge"),
            patch.object(settings, "DEBUG_TONE", True),
            patch.object(state, "agent_a_id", "loopback"),
            patch.object(glasses_ws.manager, "ensure_glasses_bridge", ensure_bridge),
        ):
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error"))
            server_task = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                while not server.started:
                    await asyncio.sleep(0.01)
                proc = await asyncio.create_subprocess_exec(
                    "node", "scripts/test-ink.js", cwd=ROOT / "glasses",
                    env={**os.environ, "INK_BRIDGE_URL": url},
                )
                if await proc.wait():
                    raise RuntimeError("Ink playback check failed")
            finally:
                server.should_exit = True
                await server_task
    assert frames and all(len(frame) == 3200 for frame in frames), "Invalid uplink frame length"
    pcm = [s for (s,) in struct.iter_unpack("<h", b"".join(frames))]
    crossings = sum(a <= 0 < b for a, b in zip(pcm, pcm[1:]))
    hz = crossings * 16000 / len(pcm)
    print(f"WS2 received {len(frames)} x 3200 bytes after its half-duplex gate, {hz:.1f} Hz")
    assert abs(hz - 640) < 5, "Input playback speed differs from 16 kHz"


if __name__ == "__main__":
    asyncio.run(main())
