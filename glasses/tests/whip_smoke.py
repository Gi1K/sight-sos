"""Mac WHIP smoke with the existing Korean location question. Run with the project server up.

uv run --with aiortc python glasses/tests/whip_smoke.py
"""
import asyncio
import audioop
import json
import sys
import time
from pathlib import Path

import httpx
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from server.config import settings

async def run(base_url="http://127.0.0.1:8000"):
    headers = {"Authorization": f"Bearer {settings.GLASSES_TOKEN}", "ngrok-skip-browser-warning": "1"}
    question = ROOT / "prep/whip_question.wav"
    if not question.is_file():
        raise SystemExit("The prepared Korean audio fixture prep/whip_question.wav is required.")
    pc = RTCPeerConnection(RTCConfiguration())
    player = MediaPlayer(str(question))
    pc.addTrack(player.audio)
    result = {"audio_peak_rms": 0, "korean_user": False, "korean_agent": False}
    readers = []

    async def count_audio(track):
        while True:
            frame = await track.recv()
            rms = audioop.rms(frame.to_ndarray().tobytes(), 2)
            result["audio_peak_rms"] = max(result["audio_peak_rms"], rms)

    @pc.on("track")
    def on_track(track):
        if track.kind == "audio":
            readers.append(asyncio.create_task(count_audio(track)))

    voice = base_url + "/voice/sessions"
    session_url = None
    async with httpx.AsyncClient(timeout=25) as client:
        try:
            reserved = await client.post(voice, headers=headers, json={"captionMode": "relay"})
            result["reserve"] = reserved.status_code
            reserved.raise_for_status()
            session = reserved.json()
            session_url = voice + "/" + session["id"]
            whip = session["whip"]
            result["identities_match"] = (whip["channel"], whip["uid"], session["rtm"]["agentUserId"]) == (
                "sos-glasses", "8001", "1000")
            await pc.setLocalDescription(await pc.createOffer())
            reply = await client.post(
                f"{whip['baseURL']}/pub/{whip['channel']}?stringuid={whip['uid']}&duplex=true",
                content=pc.localDescription.sdp,
                headers={"Authorization": "Bearer " + whip["token"], "Content-Type": "application/sdp"},
            )
            result["whip"] = reply.status_code
            reply.raise_for_status()
            await pc.setRemoteDescription(RTCSessionDescription(sdp=reply.text, type="answer"))
            async with asyncio.timeout(20):
                while pc.connectionState != "connected":
                    if pc.connectionState == "failed":
                        raise RuntimeError("WebRTC connection failed")
                    await asyncio.sleep(0.1)
            started = await client.post(session_url + "/start", headers=headers)
            result["start"] = started.status_code
            started.raise_for_status()
            state = (await client.get(base_url + "/api/state")).json()["agent_a"]
            result["registered"] = bool(state["id"] and state["channel"] == whip["channel"] and state["uid"] == "1000")
            result["live_captions"] = False
            revision = 0
            deadline = time.monotonic() + 32
            while time.monotonic() < deadline:
                await asyncio.sleep(2)
                history = await client.post(session_url + "/transcripts", headers=headers)
                history.raise_for_status()
                if session.get("captionMode") == "relay" and not result["live_captions"]:
                    captions = await client.post(session_url + f"/captions?after={revision}", headers=headers)
                    if captions.is_success:
                        frame = captions.json()
                        revision = frame["revision"]
                        result["live_captions"] = frame["status"] == "connected" and bool(frame["messages"])
                for turn in history.json()["transcripts"]:
                    if any("가" <= c <= "힣" for c in turn["text"]):
                        result["korean_" + ("agent" if turn["role"] == "assistant" else "user")] = True
                if result["korean_user"] and result["korean_agent"] and result["live_captions"] and result["audio_peak_rms"] > 40:
                    break
        finally:
            try:
                if session_url:
                    result["stop"] = (await client.post(session_url + "/stop", headers=headers)).status_code
            finally:
                for task in readers:
                    task.cancel()
                await asyncio.gather(*readers, return_exceptions=True)
                await pc.close()
                player.audio.stop()
                print(json.dumps(result, ensure_ascii=False))
    return (result["identities_match"] and result["registered"] and result["korean_user"] and
            result["korean_agent"] and result["live_captions"] and result["audio_peak_rms"] > 40 and result["stop"] == 200)

if __name__ == "__main__":
    try:
        passed = asyncio.run(run())
    except Exception as exc:
        sys.exit(f"WHIP smoke failed ({type(exc).__name__}).")
    sys.exit(0 if passed else 1)
