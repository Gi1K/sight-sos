# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["aiortc", "httpx"]
# ///
"""SIGHT SOS 사전 점검: Agora duplex WHIP (주최 레시피의 안경 음성 경로)을 Mac에서 시험한다.

안경 대신 aiortc(WebRTC)가 레시피와 같은 방식으로 WHIP 세션을 연다:
  POST {AGORA_WHIP_BASE_URL}/pub/{channel}?stringuid={uid}&duplex=true
  Authorization: Bearer <레시피 createWhipToken JWT>, Content-Type: application/sdp

  uv run --script --env-file prep/agora.env --env-file <OPENAI 키 파일> prep/whip_test.py [--no-agent]

확인하는 것: ① WHIP 응답(2xx = 기능 켜짐) ② ICE 연결 ③ 에이전트 음성 수신(받기) ④ 우리 질문이 에이전트에게 인식됨(보내기)
"""
import argparse
import asyncio
import audioop
import json
import os
import subprocess
import time
import wave
from pathlib import Path

import httpx
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer, MediaRecorder

HERE = Path(__file__).parent
RECIPE = "/Users/gwk/Documents/Codex/2026-12-05/new-chat-4/outputs/rokid-agora-seoul-guide"
WHIP_BASE = os.environ.get("AGORA_WHIP_BASE_URL", "https://ap-webrtc-whip.ap.sd-rtn.com")
AGORA_API = "https://api.agora.io/api/conversational-ai-agent/v2/projects"
WHIP_UID, AGENT_UID = "aiui-whiptest", "agent-whip"


def tokens(channel: str) -> dict:
    js = ("import {createWhipToken} from './examples/server/token.js';"
          "import t from 'agora-token';"
          "const a=process.env.AGORA_APP_ID,c=process.env.AGORA_APP_CERTIFICATE,ch=process.argv[1];"
          "const whip=createWhipToken({appId:a,certificate:c,channel:ch,uid:'" + WHIP_UID + "',lifetime:600}).token;"
          "const agent=t.ConvoAITokenBuilder.buildToken(a,c,ch,'" + AGENT_UID + "',3600,3600);"
          "process.stdout.write(JSON.stringify({whip,agent}))")
    out = subprocess.run(["node", "--input-type=module", "-e", js, channel], cwd=RECIPE, capture_output=True, text=True, timeout=20)
    if out.returncode:
        raise SystemExit("토큰 생성 실패: " + out.stderr[-300:])
    return json.loads(out.stdout)


def make_question_wav(path: Path) -> None:
    """6초 무음 + 한국어 질문 + 5초 무음 + 질문 반복 + 10초 무음. 질문 음성은 OpenAI TTS(pcm 24k)로 만든다.
    (macOS say의 한국어 음성은 설치돼 있지 않으면 빈 파일을 만든다 — 12/6 새벽 확인)"""
    r = httpx.post("https://api.openai.com/v1/audio/speech", timeout=30,
                   headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                   json={"model": "gpt-4o-mini-tts", "voice": "alloy", "response_format": "pcm",
                         "input": "지금 들리세요? 제 위치가 어디인지 알려 주세요."})
    r.raise_for_status()
    speech, _ = audioop.ratecv(r.content, 2, 1, 24000, 16000, None)
    silence = lambda s: b"\x00\x00" * 16000 * s
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(silence(6) + speech + silence(5) + speech + silence(10))
    with wave.open(str(path)) as w:
        fr = w.readframes(w.getnframes())
    if audioop.rms(fr, 2) == 0:
        raise SystemExit("질문 음성이 비어 있습니다.")


async def agora(client, method, path, token, body=None):
    r = await client.request(method, f"{AGORA_API}/{os.environ['AGORA_APP_ID']}{path}", json=body,
                             headers={"Authorization": f"agora token={token}"}, timeout=15)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {"text": r.text[:300]}


def agent_body(channel: str, token: str) -> dict:
    key = os.environ["OPENAI_API_KEY"]
    return {"name": f"whiptest-{int(time.time())}", "properties": {
        "channel": channel, "token": token, "agent_rtc_uid": AGENT_UID, "remote_rtc_uids": [WHIP_UID],
        "enable_string_uid": True, "idle_timeout": 60,
        "asr": {"vendor": "openai", "language": "ko-KR", "params": {"api_key": key, "input_audio_transcription": {
            "model": "gpt-4o-mini-transcribe", "language": "ko", "prompt": "위치, 들리세요, 테스트"}}},
        "llm": {"url": "https://api.openai.com/v1/chat/completions", "api_key": key, "max_history": 10,
                "system_messages": [{"role": "system", "content": "너는 테스트용 안내원이다. 자연스러운 한국어 해요체로 한 문장만 짧게 답한다. 위치를 물으면 '지금은 테스트라 위치는 아직 몰라요.'라고 답한다."}],
                "greeting_message": "안녕하세요, 연결 테스트예요. 잘 들리세요?", "params": {"model": "gpt-4o-mini"}},
        "tts": {"vendor": "openai", "params": {"url": "https://api.openai.com/v1/audio/speech", "api_key": key,
                "model": "gpt-4o-mini-tts", "voice": os.environ.get("AGENT_A_TTS_VOICE", "marin"),
                "instructions": "한국어 원어민. 바로 옆에서 침착하게 안심시키는 친구처럼, 부드럽고 따뜻하게. 속삭이지 말고 또렷하게, 보통 속도로."}},
    }}


def wav_stats(path: Path) -> tuple[float, int]:
    with wave.open(str(path)) as w:
        frames = w.readframes(w.getnframes())
        secs = w.getnframes() / w.getframerate()
        width = w.getsampwidth()
    return round(secs, 1), (audioop.rms(frames, width) if frames else 0)


async def main(use_agent: bool) -> None:
    channel = f"whiptest-{int(time.time())}"
    tok = tokens(channel)
    report: dict = {"channel": channel, "whip_base": WHIP_BASE}
    async with httpx.AsyncClient() as client:
        agent_id = None
        if use_agent:
            code, data = await agora(client, "POST", "/join", tok["agent"], agent_body(channel, tok["agent"]))
            agent_id = data.get("agent_id")
            report["agent_join"] = {"http": code, "status": data.get("status"), **({} if code < 300 else {"detail": data})}
        q = HERE / "whip_question.wav"
        make_question_wav(q)
        received = HERE / "whip_received.wav"
        received.unlink(missing_ok=True)

        pc = RTCPeerConnection(RTCConfiguration())
        player = MediaPlayer(str(q))
        pc.addTrack(player.audio)
        recorder = MediaRecorder(str(received))
        got_track = asyncio.Event()

        @pc.on("track")
        def on_track(track):
            if track.kind == "audio":
                recorder.addTrack(track)
                got_track.set()

        await pc.setLocalDescription(await pc.createOffer())
        url = f"{WHIP_BASE}/pub/{channel}?stringuid={WHIP_UID}&duplex=true"
        r = await client.post(url, content=pc.localDescription.sdp, timeout=15,
                              headers={"Authorization": f"Bearer {tok['whip']}", "Content-Type": "application/sdp"})
        report["whip_post"] = {"http": r.status_code, "content_type": r.headers.get("content-type"),
                               "location": bool(r.headers.get("location")),
                               "body_head": r.text[:160] if r.status_code >= 300 else "(sdp answer)"}
        if r.status_code >= 300:
            print(json.dumps(report, ensure_ascii=False, indent=1))
            if agent_id:
                await agora(client, "POST", f"/agents/{agent_id}/leave", tok["agent"])
            await pc.close()
            return
        await pc.setRemoteDescription(RTCSessionDescription(sdp=r.text, type="answer"))
        t0 = time.monotonic()
        while pc.connectionState not in ("connected", "failed", "closed") and time.monotonic() - t0 < 20:
            await asyncio.sleep(0.2)
        report["peer_connection"] = {"state": pc.connectionState, "secs": round(time.monotonic() - t0, 1)}
        try:
            await asyncio.wait_for(got_track.wait(), timeout=10)
            report["remote_audio_track"] = True
        except asyncio.TimeoutError:
            report["remote_audio_track"] = False
        await recorder.start()
        await asyncio.sleep(32)  # 인사 듣기 + 우리 질문 2번 + 답 듣기
        stats = await pc.getStats()
        report["rtp"] = {k: {f: getattr(v, f, None) for f in ("packetsSent", "bytesSent", "packetsReceived", "bytesReceived")}
                         for k, v in stats.items() if getattr(v, "type", "") in ("outbound-rtp", "inbound-rtp")}
        await recorder.stop()
        report["received_audio"] = dict(zip(("secs", "rms"), wav_stats(received))) if received.exists() else None
        if agent_id:
            code, hist = await agora(client, "GET", f"/agents/{agent_id}/history", tok["agent"])
            report["agent_history"] = [{"role": c.get("role"), "content": (c.get("content") or "")[:120]}
                                       for c in (hist.get("contents") or [])] if code < 300 else {"http": code, "detail": hist}
            code, _ = await agora(client, "POST", f"/agents/{agent_id}/leave", tok["agent"])
            report["agent_leave"] = code
        if r.headers.get("location"):
            loc = httpx.URL(url).join(r.headers["location"])
            d = await client.delete(str(loc), headers={"Authorization": f"Bearer {tok['whip']}"}, timeout=10)
            report["whip_delete"] = d.status_code
        await pc.close()
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-agent", action="store_true", help="에이전트 없이 WHIP 연결만 확인")
    asyncio.run(main(not ap.parse_args().no_agent))
