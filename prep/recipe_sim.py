# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["aiortc", "httpx"]
# ///
"""주최 레시피(Seoul Guide) 서버를 안경 없이 끝까지 돌려 본다. Mac의 aiortc가 안경 역할.

순서(레시피 클라이언트와 같음): POST /voice/sessions(예약) → WHIP 연결 → POST /voice/sessions/:id/start
→ 대화(영어 질문 1회) → POST /voice/sessions/:id/transcripts → POST /voice/sessions/:id/stop

  (레시피 서버 실행 중) uv run --script --env-file glasses/examples/server/.env --env-file <OPENAI 키 파일> prep/recipe_sim.py
"""
import asyncio
import audioop
import json
import os
import time
import wave
from pathlib import Path

import httpx
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer, MediaRecorder

HERE = Path(__file__).parent
BASE = os.environ.get("RECIPE_URL", "http://127.0.0.1:8787")
AUTH = {"Authorization": f"Bearer {os.environ['BACKEND_API_TOKEN']}"}  # 레시피는 본문 없는 POST를 기대한다 ({}는 400)


def question_wav(path: Path, text: str) -> None:
    r = httpx.post("https://api.openai.com/v1/audio/speech", timeout=30,
                   headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                   json={"model": "gpt-4o-mini-tts", "voice": "alloy", "response_format": "pcm", "input": text})
    r.raise_for_status()
    speech, _ = audioop.ratecv(r.content, 2, 1, 24000, 16000, None)
    silence = lambda s: b"\x00\x00" * 16000 * s
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(silence(8) + speech + silence(14))


async def main() -> None:
    report: dict = {}
    q = HERE / "recipe_question.wav"
    question_wav(q, "Hi! What is one good place to visit in Seoul tonight?")
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{BASE}/voice/sessions", headers=AUTH)
        report["reserve"] = r.status_code
        if r.status_code >= 300:
            report["reserve_body"] = r.text[:300]; print(json.dumps(report, indent=1)); return
        s = r.json(); sid = s["id"]; whip = s["whip"]
        report["session"] = {"channel_len": len(whip["channel"]), "uid_prefix": whip["uid"][:5], "whip_base": whip["baseURL"]}

        pc = RTCPeerConnection(RTCConfiguration())
        pc.addTrack(MediaPlayer(str(q)).audio)
        received = HERE / "recipe_received.wav"; received.unlink(missing_ok=True)
        rec = MediaRecorder(str(received)); got = asyncio.Event()

        @pc.on("track")
        def on_track(t):
            if t.kind == "audio":
                rec.addTrack(t); got.set()

        await pc.setLocalDescription(await pc.createOffer())
        url = f"{whip['baseURL']}/pub/{whip['channel']}?stringuid={whip['uid']}&duplex=true"
        w = await c.post(url, content=pc.localDescription.sdp,
                         headers={"Authorization": f"Bearer {whip['token']}", "Content-Type": "application/sdp"})
        report["whip"] = w.status_code
        await pc.setRemoteDescription(RTCSessionDescription(sdp=w.text, type="answer"))
        t0 = time.monotonic()
        while pc.connectionState not in ("connected", "failed") and time.monotonic() - t0 < 20:
            await asyncio.sleep(0.2)
        report["peer"] = pc.connectionState

        st = await c.post(f"{BASE}/voice/sessions/{sid}/start", headers=AUTH)
        report["start"] = {"http": st.status_code, "body": st.text[:120]}
        try:
            await asyncio.wait_for(got.wait(), 10)
        except asyncio.TimeoutError:
            pass
        await rec.start()
        await asyncio.sleep(30)
        await rec.stop()
        if received.exists():
            with wave.open(str(received)) as f:
                fr = f.readframes(f.getnframes()); report["received_audio"] = {"secs": round(f.getnframes() / f.getframerate(), 1), "rms": audioop.rms(fr, f.getsampwidth())}
        tr = await c.post(f"{BASE}/voice/sessions/{sid}/transcripts", headers=AUTH)
        try:
            body = tr.json()
            items = body.get("transcripts") or body.get("items") or body
            report["transcripts"] = items if isinstance(items, list) else str(items)[:600]
        except Exception:
            report["transcripts"] = {"http": tr.status_code, "text": tr.text[:300]}
        sp = await c.post(f"{BASE}/voice/sessions/{sid}/stop", headers=AUTH)
        report["stop"] = sp.status_code
        await pc.close()
    print(json.dumps(report, ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    asyncio.run(main())
