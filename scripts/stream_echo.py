"""받은 media를 그대로 돌려보내는 독립 Stream WS (양방향 확인용, 본 서버와 무관).

  uv run python scripts/stream_echo.py --port 8793
  # 다른 터미널에서 프로토콜 자가 확인 (전화 없이):
  uv run python scripts/stream_echo.py --selftest
  # 가짜 전화: 발신 없이 실서버 /ws/phone ⇄ Agora 에이전트 B 왕복·첫 음성 지연·말 끊기(clear) 측정
  uv run python scripts/stream_echo.py --fake-phone

본 서버로 실통화 에코를 보려면 `scripts/smoke_call.py --mode echo`를 쓴다 (/ws/phone의 echo 경로).
이 스크립트는 /ws/phone이 의심될 때 "한국AI통신 Stream 자체는 되는가"를 가르는 용도다:
터널을 이 포트로 열고 VoiceML의 Stream url을 wss://<터널>/ 로 주면 된다.
"""
import argparse
import asyncio
import base64
import hashlib
import json
import sys
import time
import wave
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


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


# ───────────── 가짜 전화 (실서버 /ws/phone 에 붙는 클라이언트) ─────────────
G = "\033[92m"; D = "\033[2m"; Y = "\033[93m"; R = "\033[91m"; B = "\033[1m"; X = "\033[0m"
SILENCE = b"\xff" * 160
QUESTIONS = ["어디예요?", "다친 사람 있어요?", "편의점 안이에요?"]
LONG_QUESTION = "지금 어떤 상황인지 아는 대로 전부 말해 주세요."
BARGE = "잠깐만요, 잠깐만요."           # 약 1초
LAST: dict = {}                          # 마지막 실행 결과 (--repeat 요약용)


def say(mark: str, text: str) -> None:
    print(f"  {mark} {text}{X}", flush=True)


async def tts_ulaw(text: str, cache: Path) -> bytes:
    """질문 음성(OpenAI TTS 24k PCM) → 8k μ-law. runtime/ 에 캐시."""
    import audioop
    from openai import AsyncOpenAI
    from server.config import settings
    f = cache / f"q_{hashlib.sha1(text.encode()).hexdigest()[:10]}.ulaw"
    if f.exists():
        return f.read_bytes()
    resp = await AsyncOpenAI(api_key=settings.OPENAI_API_KEY).audio.speech.create(
        model="gpt-4o-mini-tts", voice="alloy", input=text, response_format="pcm",
        instructions="한국어 원어민. 전화로 또렷하게 묻는 사람처럼.")
    pcm8, _ = audioop.ratecv(resp.content, 2, 1, 24000, 8000, None)
    ulaw = audioop.lin2ulaw(pcm8, 2)
    f.write_bytes(ulaw)
    return ulaw


def voiced(frame: bytes) -> bool:
    """에너지 기준 (RMS). μ-law 큰 진폭 비율보다 조용한 말소리를 잘 잡는다."""
    import audioop
    return audioop.rms(audioop.ulaw2lin(frame, 2), 2) > 250


class FakePhone:
    """통신사처럼 동작한다: 받은 media를 줄 세워 20ms씩 재생하고(clear면 비움), 그 재생 시각으로 잰다."""

    def __init__(self, ws):
        self.ws, self.t0 = ws, time.monotonic()
        self.tx: list[bytes] = []          # 보낼 음성 프레임 (없으면 무음)
        self.rx = bytearray()              # 받은 μ-law 전부
        self.rx_frames = self.bad_len = self.clears = 0
        self.last_voice = self.first_voice = self.last_clear = 0.0   # 재생 시각 기준 (사람 귀에 들리는 때)
        self.play_end = 0.0                # 줄 선 음성이 다 재생되는 시각
        self.backlog_max = 0.0             # 재생 대기열 최대 길이(초) — 실시간보다 빨리 온 정도
        self.underruns = 0                 # 말하는 도중 대기열이 비어 끊긴 횟수 (40ms 이상)
        self.voices: list[float] = []      # 유성 프레임의 재생 시각
        self.done = False

    def now(self) -> float:
        return time.monotonic() - self.t0

    async def sender(self) -> None:
        """실제 전화처럼 20ms마다 정확히 한 프레임 (말이 없으면 무음)."""
        n = 0
        while not self.done:
            frame = self.tx.pop(0) if self.tx else SILENCE
            await self.ws.send(json.dumps({"event": "media", "media": {
                "track": "inbound", "chunk": n, "timestamp": n * 20, "payload": base64.b64encode(frame).decode()}}))
            n += 1
            await asyncio.sleep(max(0.0, n * 0.02 - self.now()))

    async def receiver(self) -> None:
        try:
            async for raw in self.ws:
                ev = json.loads(raw)
                t = self.now()
                if ev.get("event") == "clear":
                    self.clears += 1
                    self.last_clear = t
                    self.voices = [v for v in self.voices if v <= t]   # 아직 재생 안 된 음성은 버려진다
                    self.last_voice = max(self.voices, default=0.0)
                    self.play_end = t
                elif ev.get("event") == "media":
                    frame = base64.b64decode(ev["media"]["payload"])
                    self.rx_frames += 1
                    self.bad_len += len(frame) != 160
                    self.rx.extend(frame)
                    gap = t - self.play_end
                    if 0.04 < gap < 0.3 and self.play_end:
                        self.underruns += 1
                    start = max(t, self.play_end)
                    self.play_end = start + 0.02
                    self.backlog_max = max(self.backlog_max, self.play_end - t)
                    if voiced(frame):
                        self.voices.append(start)
                        self.last_voice = start
                        self.first_voice = self.first_voice or start
        except websockets.ConnectionClosed:
            pass
        self.done = True

    def speak(self, ulaw: bytes) -> float:
        frames = [ulaw[i:i + 160].ljust(160, b"\xff") for i in range(0, len(ulaw), 160)]
        self.tx.extend(frames)
        return len(frames) * 0.02

    async def wait_voice_after(self, t: float, timeout: float) -> float | None:
        """t 이후에 재생되는 첫 유성 프레임의 재생 시각."""
        end = self.now() + timeout
        while self.now() < end and not self.done:
            hit = next((v for v in self.voices if v > t), None)
            if hit is not None:
                return hit
            await asyncio.sleep(0.01)
        return None

    async def wait_quiet(self, quiet: float = 1.5, timeout: float = 40.0) -> None:
        """재생이 끝나고 quiet초 동안 새 음성이 없을 때까지."""
        end = self.now() + timeout
        while self.now() < end and not self.done and self.now() - max(self.last_voice, self.play_end) < quiet:
            await asyncio.sleep(0.05)


async def transcribe_ulaw(ulaw: bytes, path: Path) -> str:
    """받은 B 음성을 받아쓴다 (고지문이 잘리지 않았는지 확인용)."""
    import audioop
    from openai import AsyncOpenAI
    from server.config import settings
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(audioop.ulaw2lin(ulaw, 2))
    with path.open("rb") as f:
        r = await AsyncOpenAI(api_key=settings.OPENAI_API_KEY).audio.transcriptions.create(
            model="gpt-4o-mini-transcribe", file=f, language="ko")
    return r.text.strip()


async def fake_phone(server: str, barge: bool, opening_only: bool = False, ring_s: float = 0.0) -> int:
    import audioop
    import httpx
    from server.config import ROOT, settings
    out = ROOT / "runtime" / "fake_phone"
    out.mkdir(parents=True, exist_ok=True)
    print(f"\n{G}{B}  SIGHT SOS · 가짜 전화 ⇄ /ws/phone ⇄ 에이전트 B  {D}(발신 없음){X}")
    texts = [] if opening_only else QUESTIONS + ([LONG_QUESTION, BARGE] if barge else [])
    audio = dict(zip(texts, await asyncio.gather(*(tts_ulaw(t, out) for t in texts))))
    glasses = {"X-Glasses-Token": settings.GLASSES_TOKEN}
    async with httpx.AsyncClient(timeout=30) as http:
        await http.post(f"{server}/api/reset", headers=glasses)
        r = await http.post(f"{server}/phone/smoke", params={"mode": "fake"}, headers={"X-Tool-Secret": settings.TOOL_SECRET})
        data = r.json() if r.status_code == 200 else {}
        if not data.get("ok"):
            say(f"{R}✗", f"/phone/smoke?mode=fake 실패: http {r.status_code} {data.get('error', '')} (서버 재시작 필요?)")
            return 1
        say(f"{G}✓", f"가짜 통화 기록 {data['call_id']} · {data['incident_id']} · 에이전트 B 시작")
        results: dict = {"incident": data["incident_id"], "answers": []}
        if ring_s:
            say(f"{D}·", f"벨 울리는 시간 {ring_s:.0f}초 흉내")
            await asyncio.sleep(ring_s)
        ws_url = server.replace("http", "ws", 1) + "/ws/phone"
        async with websockets.connect(ws_url, max_size=None) as ws:
            await ws.send(json.dumps({"event": "connected"}))
            await ws.send(json.dumps({"event": "start", "start": {
                "accountId": data["account_id"], "callId": data["call_id"], "streamId": "FAKE-STREAM", "tracks": ["inbound"],
                "customParameters": {"token": data["token"]},
                "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}}}))
            ph = FakePhone(ws)
            tasks = [asyncio.create_task(ph.sender()), asyncio.create_task(ph.receiver())]
            first = await ph.wait_voice_after(0.0, 15)
            if first is None:
                say(f"{R}✗", "15초 안에 B 음성이 없습니다 (고지문 미수신)")
                ph.done = True
                await asyncio.gather(*tasks, return_exceptions=True)
                return 1
            results["opening_first_audio_s"] = round(first, 2)
            say(f"{G}✓", f"고지문 첫 음성 {B}{first:.2f}s{X}{D} (start 기준)")
            await ph.wait_quiet()
            results["opening_len_s"] = round(ph.last_voice - first, 1)
            if opening_only:
                heard = await transcribe_ulaw(bytes(ph.rx), out / f"{data['incident_id']}_opening.wav")
                results["opening_heard"] = heard
                flat = heard.replace(" ", "")   # 잘림 확인: 첫 낱말과 마지막 문장이 모두 있어야 한다 (8k 받아쓰기는 낱말을 가끔 틀린다)
                whole = flat.startswith("안녕하세요") and "실제긴급상황이아닙니다" in flat and "말씀드릴게요" in flat[-12:]
                results["opening_complete"] = whole
                results["singo_ok"] = "모의신고" in flat
                say(f"{G}✓" if whole else f"{R}✗", f"고지문 받아쓰기({results['opening_len_s']}s): {heard}")
                barge = False
            for q in ([] if opening_only else QUESTIONS):
                asked = ph.now() + ph.speak(audio[q])
                while ph.tx:
                    await asyncio.sleep(0.02)
                got = await ph.wait_voice_after(asked, 20)
                lat = round(got - asked, 2) if got else None
                await ph.wait_quiet()
                results["answers"].append({"q": q, "latency_s": lat, "answer_len_s": round(ph.last_voice - got, 1) if got else None})
                say(f"{G}✓" if got else f"{R}✗", f"“{q}” → 첫 음성 {B}{lat}s{X}{D} (질문 끝 기준)")
            results["barge"] = []
            for after in ((1.2, 4.0) if barge else ()):       # B가 말하기 시작한 지 after초 뒤에 약 1초 끼어든다
                asked = ph.now() + ph.speak(audio[LONG_QUESTION])
                while ph.tx:
                    await asyncio.sleep(0.02)
                got = await ph.wait_voice_after(asked, 20)
                if not got:
                    say(f"{Y}!", "긴 질문에 답이 없어 말 끊기를 재지 못함")
                    continue
                await asyncio.sleep(max(0.0, got + after - ph.now()))
                playing = ph.play_end > ph.now()               # 끼어드는 순간 B가 아직 들리고 있었는가
                t_barge, before = ph.now(), ph.clears
                ph.speak(audio[BARGE])
                while ph.clears == before and ph.now() - t_barge < 4 and not ph.done:
                    await asyncio.sleep(0.005)
                row = {"after_s": after, "b_playing": playing, "clear_ms": None, "b_heard_after_clear_ms": None}
                if ph.clears > before:
                    t_clear = ph.last_clear
                    await asyncio.sleep(3.0)
                    heard = sum(1 for v in ph.voices if t_clear < v <= t_clear + 3.0) * 20   # clear 뒤 3초 동안 들린 B 음성
                    row.update(clear_ms=round((t_clear - t_barge) * 1000), b_heard_after_clear_ms=heard)
                    say(f"{G}✓", f"말 끊기(+{after}s): {B}{row['clear_ms']}ms{X}{D} 뒤 clear, 그 뒤 3초 동안 B 음성 {heard}ms 들림")
                else:
                    say(f"{R}✗" if playing else f"{Y}!", f"말 끊기(+{after}s): clear 없음 (끼어들 때 B 재생 중: {playing})")
                results["barge"].append(row)
                ph.tx.clear()
                await ph.wait_quiet(2.0, 25)
            ph.done = True
            await ws.send(json.dumps({"event": "stop"}))
            await asyncio.gather(*tasks, return_exceptions=True)
        results.update(rx_frames=ph.rx_frames, bad_len_frames=ph.bad_len, backlog_max_s=round(ph.backlog_max, 2),
                       underruns=ph.underruns, clears=ph.clears, secs=round(ph.now(), 1))
        wav = out / f"{data['incident_id']}_from_b.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
            w.writeframes(audioop.ulaw2lin(bytes(ph.rx), 2))
        say(f"{D}·", f"받은 프레임 {ph.rx_frames} (160바이트 아님 {ph.bad_len}) · 재생 대기열 최대 {results['backlog_max_s']}s "
            f"· 발화 중 끊김 {ph.underruns}회 · clear {ph.clears}회")
        await asyncio.sleep(1.5)
        log = ROOT / "runtime" / "logs" / f"{data['incident_id']}.jsonl"
        for raw in (log.read_text().splitlines() if log.exists() else []):
            rec = json.loads(raw)
            if rec.get("event") == "phone_stream_end":
                results["server"] = {k: rec.get(k) for k in ("frames_in", "frames_out", "clears", "first_out_s", "opened", "secs")}
            if rec.get("event") == "agent_b_history":
                results["history"] = rec["turns"]
                for t in rec["turns"]:
                    print(f"      {G + 'B ' if t['role'] == 'assistant' else X + '상대'}{X} {t['content']}")
        (out / f"{data['incident_id']}_result.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
        say(f"{D}·", f"B 음성 녹음 {wav}")
        await http.post(f"{server}/api/reset", headers=glasses)
    LAST.clear()
    LAST.update(results)
    print()
    return 0


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8793)
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--fake-phone", action="store_true", help="발신 없이 실서버 /ws/phone ⇄ 에이전트 B 점검")
    p.add_argument("--server", default="http://127.0.0.1:8000")
    p.add_argument("--no-barge", action="store_true")
    p.add_argument("--opening-only", action="store_true", help="고지문만 받고 받아쓰기로 잘림 여부 확인")
    p.add_argument("--repeat", type=int, default=1, help="N번 되풀이하고 요약 (음질 비교용)")
    p.add_argument("--ring", type=float, default=0.0, help="받기 전 벨 울리는 시간(초) 흉내")
    a = p.parse_args()
    if a.fake_phone:
        runs, rc = [], 0
        for _ in range(a.repeat):
            LAST.clear()
            rc |= await fake_phone(a.server, not a.no_barge, a.opening_only, a.ring)
            if LAST:
                runs.append(dict(LAST))
        if a.repeat > 1 and runs:
            first = [r["opening_first_audio_s"] for r in runs]
            line = (f"N={len(runs)} · 첫 음성 평균 {sum(first) / len(first):.2f}s (최소 {min(first):.2f} / 최대 {max(first):.2f}) "
                    f"· 재생 대기열 최대 {max(r['backlog_max_s'] for r in runs):.2f}s · 발화 중 끊김 합 {sum(r['underruns'] for r in runs)}")
            if a.opening_only:
                line += (f" · '모의 신고' 정확 {sum(bool(r.get('singo_ok')) for r in runs)}/{len(runs)}"
                         f" · 고지문 전체 {sum(bool(r.get('opening_complete')) for r in runs)}/{len(runs)}")
            print(f"  {G}{B}요약{X} {line}\n")
        sys.exit(rc)
    if a.selftest:
        await selftest(a.port)
        return
    async with websockets.serve(echo, "0.0.0.0", a.port):
        print(f"stream echo on :{a.port}", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
