"""G3 예비 점검 (PSTN 없이, 실발신 없음): 브라우저 모드와 같은 경로를 자동으로 돈다.

  uv run python scripts/smoke_agora_b.py            # 공유 서버 :8000 (먼저 /api/reset)

1. 가짜 안경(WS): hello → GPS(테헤란로88길 10) → 키 SOS → capture 오면 사진 업로드(initial=CU, evidence=주소판)
2. 음성 진술 재확인: 키 SOS 뒤 /tools/a/startSOS(userStatement) → 카드 user_statement 반영
3. 이 프로세스에서 start_agent_b(incident) (PHONE_MODE=browser 구성: 인사말=고지문, 도구는 공유 서버 /tools/b)
4. uid 9001로 채널에 들어가 OpenAI TTS로 질문 → B 음성 녹음 → 받아쓰기
   질문: 어디예요 / 다친 사람 / 편의점 안 / 건물번호(역질의) → (착용자 동의 대신 /tools/a/answerEvidenceRequest) → 확인됐어요
5. B history 저장 runtime/logs/ws3_b_dialog_<ts>.json, leave

주의: 서버 상태의 call.agent_b_id는 이 B를 모른다 → tell_agent_b는 B에 안 닿는다 (그래서 마지막에 B에게 "확인됐어요?"를 묻는다).
"""
import argparse
import asyncio
import io
import json
import sys
import time
import wave
from pathlib import Path

import httpx
import numpy as np
import websockets
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.config import ROOT, settings  # noqa: E402
from server.core.models import Incident  # noqa: E402

LAT, LNG = 37.50685148, 127.05979309
QUESTIONS = [
    ("where", "여보세요, 지금 어디예요?"),
    ("injury", "다친 사람 있어요?"),
    ("inside", "편의점 안에 있는 거예요?"),
    ("evidence", "건물 번호 보여요?"),
]
FOLLOW_UP = ("after_evidence", "건물 번호 확인됐어요?")
OUT = ROOT / "runtime" / "logs"


def log(step: str, **kv) -> None:
    print(json.dumps({"t": time.strftime("%H:%M:%S"), "step": step, **kv}, ensure_ascii=False), flush=True)


def jpeg(name: str) -> bytes:
    with Image.open(ROOT / "data" / "photos" / f"sign_{name}.png") as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=85)
        return buf.getvalue()


# ───────────── 가짜 안경 ─────────────
async def glasses(server: str, http: httpx.AsyncClient, stop: asyncio.Event, captures: list) -> None:
    ws_url = server.replace("http", "ws", 1) + f"/ws/glasses?token={settings.GLASSES_TOKEN}"
    async with websockets.connect(ws_url) as ws:
        await ws.send(json.dumps({"type": "hello", "device": "ws3-smoke", "app_version": "0.0.1"}))

        async def gps_loop():
            while not stop.is_set():
                await ws.send(json.dumps({"type": "gps", "lat": LAT, "lng": LNG, "accuracy_m": 8.0, "ts": int(time.time() * 1000)}))
                await asyncio.sleep(3)

        gps = asyncio.create_task(gps_loop())
        await asyncio.sleep(0.5)
        await ws.send(json.dumps({"type": "sos", "source": "key"}))
        log("glasses_sos_key")
        try:
            while not stop.is_set():
                try:
                    raw = await asyncio.wait_for(ws.recv(), 1.0)
                except asyncio.TimeoutError:
                    continue
                if isinstance(raw, bytes):
                    continue
                msg = json.loads(raw)
                if msg.get("type") == "capture":
                    rid, purpose = msg["request_id"], msg.get("purpose", "initial")
                    photo = "addr" if purpose == "evidence" else "cu"
                    r = await http.post("/api/photo", headers={"X-Glasses-Token": settings.GLASSES_TOKEN},
                                        data={"request_id": rid, "captured_at": str(int(time.time() * 1000)), "source": "rokid_camera"},
                                        files={"file": ("photo.jpg", jpeg(photo), "image/jpeg")})
                    await ws.send(json.dumps({"type": "capture_done", "request_id": rid, "ok": True, "error": None}))
                    captures.append((purpose, rid, r.status_code))
                    log("glasses_capture", purpose=purpose, photo=photo, upload=r.status_code)
                elif msg.get("type") == "hud":
                    log("hud", lines=msg.get("lines"))
        finally:
            gps.cancel()


# ───────────── 오디오 ─────────────
async def tts_pcm16k(http: httpx.AsyncClient, text: str) -> bytes:
    r = await http.post("https://api.openai.com/v1/audio/speech", timeout=30,
                        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                        json={"model": "gpt-4o-mini-tts", "voice": "ash", "input": text, "response_format": "pcm",
                              "instructions": "한국어 원어민. 전화를 받은 경찰관처럼 또렷하고 보통 속도로."})
    r.raise_for_status()
    x = np.frombuffer(r.content, dtype="<i2").astype(np.float32)  # 24kHz
    n = int(len(x) * 16000 / 24000)
    y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return y.astype("<i2").tobytes()


async def transcribe(http: httpx.AsyncClient, pcm: bytes) -> str:
    if len(pcm) < 3200:
        return ""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    r = await http.post("https://api.openai.com/v1/audio/transcriptions", timeout=60,
                        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                        data={"model": "gpt-4o-mini-transcribe", "language": "ko"},
                        files={"file": ("b.wav", buf.getvalue(), "audio/wav")})
    r.raise_for_status()
    return r.json().get("text", "")


class Caller:
    """uid 9001: 20ms마다 끊김 없이 송신(질문 아니면 무음), 2000의 음성을 RMS로 발화 단위로 모은다."""

    def __init__(self, bridge):
        self.b = bridge
        self.out = bytearray()
        self.frames: list[tuple[float, bytes]] = []

    async def sender(self):
        silence = bytes(640)
        nxt = time.monotonic()
        while True:
            if len(self.out) >= 640:
                chunk = bytes(self.out[:640])
                del self.out[:640]
            else:
                chunk = silence
            self.b.push_pcm16(chunk)
            nxt += 0.02
            await asyncio.sleep(max(0, nxt - time.monotonic()))

    async def receiver(self):
        while True:
            f = await self.b.recv_pcm16()
            self.frames.append((time.monotonic(), f))

    async def utterance(self, since: float, start_timeout: float = 15, end_silence: float = 1.6, max_s: float = 25) -> tuple[bytes, float | None]:
        """since 이후 첫 유성 프레임부터 end_silence 동안 조용할 때까지."""
        t_end = time.monotonic() + start_timeout
        first = None
        last_voiced = None
        while True:
            now = time.monotonic()
            voiced = [t for t, f in self.frames if t >= since and np.sqrt(np.mean(np.frombuffer(f, "<i2").astype(np.float32) ** 2)) > 250]
            if voiced:
                first = first or voiced[0]
                last_voiced = voiced[-1]
            if first is None and now > t_end:
                return b"", None
            if first and (now - last_voiced > end_silence or now - first > max_s):
                pcm = b"".join(f for t, f in self.frames if first - 0.1 <= t <= last_voiced + 0.1)
                return pcm, first - since
            await asyncio.sleep(0.1)


async def main(server: str) -> int:
    from server.bridge.agora_bridge import AgoraAudioBridge, get_service
    from server.services import agora_agents as aa
    from server.services.agora_token import rtc_token

    settings.PHONE_MODE = "browser"  # 이 프로세스의 B 구성만 (공유 서버 스위치는 건드리지 않음)
    H = {"X-Tool-Secret": settings.TOOL_SECRET}
    G = {"X-Glasses-Token": settings.GLASSES_TOKEN}
    result: dict = {"turns": []}
    stop = asyncio.Event()
    async with httpx.AsyncClient(base_url=server, timeout=20) as http, httpx.AsyncClient() as oai:
        log("reset", **(await http.post("/api/reset", headers=G)).json())
        captures: list = []
        gtask = asyncio.create_task(glasses(server, http, stop, captures))
        # 카드에 사진 관측이 들어올 때까지
        inc = None
        for _ in range(60):
            await asyncio.sleep(0.5)
            st = (await http.get("/api/state")).json()
            inc = st.get("incident")
            if inc and inc["card"].get("visual"):
                break
        if not inc:
            log("error", reason="no incident")
            return 1
        log("card", incident=inc["incident_id"], version=inc["card"]["session_version"],
            visual=inc["card"]["visual"] and inc["card"]["visual"].get("summary"), address=inc["card"].get("estimated_address"))
        # 키 SOS 뒤 음성 진술 반영 재확인
        r = (await http.post("/tools/a/startSOS", headers=H,
                             json={"id": "smoke", "name": "startSOS", "arguments": {"userStatement": "누가 계속 따라오는 것 같아"}})).json()
        st = (await http.get("/api/state")).json()["incident"]
        result["statement_after_key_sos"] = st["card"].get("user_statement")
        log("voice_statement_after_key", say=r["say"], user_statement=st["card"].get("user_statement"))

        incident = Incident.model_validate(st)
        await asyncio.to_thread(get_service)
        agent_id = await aa.start_agent_b(incident)
        channel = aa.b_channel(incident.seq)
        log("agent_b", agent_id=agent_id, channel=channel)
        bridge = AgoraAudioBridge(channel, "9001", await asyncio.to_thread(rtc_token, channel, "9001"), listen_uid="2000")
        caller = Caller(bridge)
        tasks = []
        try:
            t0 = time.monotonic()
            await bridge.start()
            tasks = [asyncio.create_task(caller.sender()), asyncio.create_task(caller.receiver())]
            pcm, lat = await caller.utterance(t0, start_timeout=12)
            text = await transcribe(oai, pcm)
            result["turns"].append({"q": "(join)", "a": text, "first_audio_s": lat})
            log("greeting", text=text, first_audio_s=lat and round(lat, 2))
            for key, q in QUESTIONS + [(None, None), FOLLOW_UP]:
                if key is None:  # 착용자 동의 (A 대신)
                    await asyncio.sleep(2)
                    r = (await http.post("/tools/a/answerEvidenceRequest", headers=H,
                                         json={"id": "smoke", "name": "answerEvidenceRequest", "arguments": {"consent": True}})).json()
                    log("wearer_consent", say=r["say"], ok=r["ok"])
                    for _ in range(40):
                        await asyncio.sleep(0.5)
                        if any(c[0] == "evidence" for c in captures):
                            break
                    await asyncio.sleep(4)  # VLM 판독·카드 반영
                    continue
                audio = await tts_pcm16k(oai, q)
                await asyncio.sleep(0.8)
                t_q = time.monotonic()
                caller.out.extend(audio)
                spoken_end = t_q + len(audio) / 32000
                pcm, lat = await caller.utterance(spoken_end, start_timeout=15)
                text = await transcribe(oai, pcm)
                result["turns"].append({"key": key, "q": q, "a": text, "first_audio_s": lat and round(lat, 2)})
                log("turn", key=key, q=q, a=text, first_audio_s=lat and round(lat, 2))
                await asyncio.sleep(1.0)
            result["history"] = await aa.history(agent_id)
            result["bridge"] = bridge.stats()
        finally:
            for t in tasks:
                t.cancel()
            await bridge.close()
            await aa.leave(agent_id)
            stop.set()
            await asyncio.gather(gtask, return_exceptions=True)
        st = (await http.get("/api/state")).json()["incident"]
        result["evidence"] = st.get("evidence")
        result["incident_id"] = st["incident_id"]
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"ws3_b_dialog_{time.strftime('%H%M%S')}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    log("saved", path=str(path.relative_to(ROOT)), evidence=[(e["kind"], e["status"]) for e in result["evidence"] or []])
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    sys.exit(asyncio.run(main(ap.parse_args().server)))
