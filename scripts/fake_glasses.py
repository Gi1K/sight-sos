"""안경 없이 제어 채널·촬영·선택적 PCM 오디오를 실행한다."""

import argparse
import asyncio
from collections import deque
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager, contextmanager
from io import BytesIO
import json
import math
import os
from pathlib import Path
import sys
from threading import Lock
import termios
import time
import tty
from urllib.parse import urlencode, urlsplit, urlunsplit
import wave

import httpx
from PIL import Image, ImageOps
import websockets

# uv run python scripts/fake_glasses.py 로도 프로젝트의 설정을 읽는다.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.config import ROOT, settings

PHOTO_DIR = ROOT / "data" / "photos"
SIGNS = ("cu", "seven", "covered")
LOCAL_SERVER = "http://127.0.0.1:8000"
HEADERS = {"ngrok-skip-browser-warning": "1"}
RATE = 16000
SAMPLES = 1600  # PCM16LE mono, 100 ms


def ws_address(server, token):
    url = urlsplit(server)
    if url.scheme not in ("http", "https") or not url.netloc or url.query or url.fragment or url.username:
        raise ValueError("--server에는 HTTP(S) 서버 주소를 입력하세요.")
    scheme = "wss" if url.scheme == "https" else "ws"
    return urlunsplit((scheme, url.netloc, url.path.rstrip("/") + "/ws/glasses", urlencode({"token": token}), ""))


def photo_jpeg(photo):
    path = PHOTO_DIR / f"sign_{photo}.png" if photo in (*SIGNS, "addr") else Path(photo)
    with Image.open(path) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        rgb.thumbnail((1920, 1920))
        out = BytesIO()
        rgb.save(out, "JPEG", quality=90)
        return out.getvalue()


def step_toward(lat, lng, target, meters=10):
    """현재 위도에서 미터 단위로 보간하고 목적지를 지나치지 않는다."""
    north = math.radians(target["lat"] - lat) * 6371000
    east = math.radians(target["lng"] - lng) * 6371000 * math.cos(math.radians(lat))
    distance = math.hypot(north, east)
    ratio = min(1, meters / distance) if distance else 1
    return lat + (target["lat"] - lat) * ratio, lng + (target["lng"] - lng) * ratio


class Audio:
    """오디오 장치 콜백은 고정 길이 버퍼만 다룬다."""

    def __init__(self):
        self.playback = bytearray()
        self.lock = Lock()
        self.input = asyncio.Queue(maxsize=5)

    def render(self, outdata, frames, timing, status):
        with self.lock:
            size = min(len(outdata), len(self.playback))
            outdata[:size] = self.playback[:size]
            outdata[size:] = bytes(len(outdata) - size)
            del self.playback[:size]

    def play(self, pcm):
        with self.lock:
            self.playback.extend(pcm)
            del self.playback[:-RATE * 2]  # 밀린 재생은 최대 1초

    def reset(self):
        with self.lock:
            self.playback.clear()

    def enqueue_mic(self, pcm):
        if self.input.full():
            self.input.get_nowait()
        self.input.put_nowait(pcm)

    @contextmanager
    def devices(self, mic):
        import sounddevice as sd

        loop = asyncio.get_running_loop()

        def record(data, frames, timing, status):
            loop.call_soon_threadsafe(self.enqueue_mic, bytes(data))

        fmt = dict(samplerate=RATE, blocksize=SAMPLES, channels=1, dtype="int16")
        with ExitStack() as stack:
            stack.enter_context(sd.RawOutputStream(callback=self.render, **fmt))
            if mic:
                stack.enter_context(sd.RawInputStream(callback=record, **fmt))
            yield

    async def send_mic(self, ws):
        while True:
            await ws.send(await self.input.get())


async def send_wav(ws, path):
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) != (1, RATE, 2):
            raise ValueError("WAV는 PCM16LE mono 16 kHz로 준비하세요.")
        while chunk := wav.readframes(SAMPLES):
            await ws.send(chunk.ljust(SAMPLES * 2, b"\0"))
            await asyncio.sleep(SAMPLES / RATE)
    # WAV 끝에서도 응답을 받을 때까지 연결 유지
    await asyncio.Future()


def hud_box(lines, level):
    import unicodedata

    rows = []
    for line in (lines + ["", "", ""])[:3]:
        line = "".join(c for c in str(line) if c.isprintable())[:16]
        width = sum(2 if unicodedata.east_asian_width(c) in ("F", "W") else 1 for c in line)
        rows.append("│ " + line + " " * max(0, 32 - width) + " │")
    return "\n".join(["HUD " + level, "┌" + "─" * 34 + "┐", *rows, "└" + "─" * 34 + "┘"])


class FakeGlasses:
    def __init__(self, ws, http, token, photo="cu", gps="mock", audio=None, display=True):
        self.ws, self.http, self.token = ws, http, token
        self.photo, self.gps, self.audio, self.display = photo, gps, audio, display
        self.lat = settings.MOCK_LAT if settings.MOCK_LAT is not None else 37.50685148
        self.lng = settings.MOCK_LNG if settings.MOCK_LNG is not None else 127.05979309
        self.ack = asyncio.Event()
        self.captures = {}  # request_id → (purpose, ok)
        self.pending_captures = asyncio.Queue(maxsize=4)
        self.huds = deque(maxlen=128)
        self.hud_seq = 0

    async def send(self, message):
        await self.ws.send(json.dumps(message, ensure_ascii=False))

    async def send_fix(self):
        # 두 모드 모두 가상 좌표다. live-ish는 측정 정확도에 작은 변화를 준다.
        accuracy = settings.MOCK_ACCURACY_M if self.gps == "mock" else 8 + 2 * math.sin(time.monotonic())
        await self.send({"type": "gps", "lat": self.lat, "lng": self.lng,
                         "accuracy_m": round(accuracy, 1), "ts": time.time_ns() // 1_000_000})

    async def gps_loop(self):
        while True:
            await self.send_fix()
            await asyncio.sleep(1)

    async def walk(self, target):
        self.lat, self.lng = step_toward(self.lat, self.lng, target)
        await self.send_fix()

    async def capture_loop(self):
        # 사진 전송 중에도 HUD·audio_reset과 상대 음성을 바로 처리한다.
        while True:
            command, photo = await self.pending_captures.get()
            await self.capture(command, photo)

    async def capture(self, command, photo=None):
        request_id = command["request_id"]
        captured_at = time.time_ns() // 1_000_000
        error = None
        try:
            jpeg = await asyncio.to_thread(photo_jpeg, photo if photo is not None else self.photo)
            # §4.2 업로드가 허용하는 대체 카메라 값. 훈련 사진은 /demo?input=training 으로 표시.
            resp = await self.http.post("/api/photo", headers={"X-Glasses-Token": self.token},
                                        data={"request_id": request_id, "captured_at": str(captured_at),
                                              "source": "phone_camera"},
                                        files={"file": ("photo.jpg", jpeg, "image/jpeg")})
            result = resp.json() if resp.is_success else {}
            if not isinstance(result, dict) or result.get("ok") is not True:
                error = f"photo upload HTTP {resp.status_code}"
        except (httpx.HTTPError, OSError, ValueError) as exc:
            error = f"photo upload {type(exc).__name__}"
        self.captures[request_id] = (command.get("purpose"), error is None)
        await self.send({"type": "capture_done", "request_id": request_id, "ok": error is None, "error": error})
        if error:
            print(error, file=sys.stderr)

    async def receive(self):
        async for frame in self.ws:
            if isinstance(frame, bytes):
                if self.audio:
                    self.audio.play(frame)
                continue
            msg = json.loads(frame)
            kind = msg.get("type")
            if kind == "hello_ack":
                self.ack.set()
            elif kind == "capture":
                await self.pending_captures.put((msg, self.photo))
            elif kind == "hud":
                lines = msg["lines"][:3]
                self.hud_seq += 1
                self.huds.append((self.hud_seq, lines, msg.get("level", "info")))
                if self.display:
                    print(hud_box(lines, msg.get("level", "info")), flush=True)
            elif kind == "audio_reset" and self.audio:
                self.audio.reset()
        raise ConnectionError("안경 WS 연결이 종료됐습니다.")

    async def keyboard(self):
        loop = asyncio.get_running_loop()
        keys = asyncio.Queue()
        fd = sys.stdin.fileno()
        original = termios.tcgetattr(fd) if sys.stdin.isatty() else None
        try:
            if original:
                tty.setcbreak(fd)
            loop.add_reader(fd, lambda: keys.put_nowait(os.read(fd, 1).decode("ascii", errors="replace")))
            while key := await keys.get():
                if key.lower() == "q":
                    return
                if key.lower() == "s":
                    await self.send({"type": "sos", "source": "key"})
                if key.lower() == "p":
                    i = SIGNS.index(self.photo) + 1 if self.photo in SIGNS else 0
                    self.photo = SIGNS[i % len(SIGNS)]
                    print(f"다음 사진 {self.photo}", flush=True)
                if key.lower() == "w":
                    state = (await self.http.get("/api/state")).raise_for_status().json()
                    target = (state.get("incident") or {}).get("nav", {}).get("target")
                    if target:
                        await self.walk(target)
                    else:
                        print("안내할 목적지를 기다립니다.", flush=True)
        finally:
            loop.remove_reader(fd)
            if original:
                termios.tcsetattr(fd, termios.TCSADRAIN, original)


@asynccontextmanager
async def connected(server, token, http, **options):
    """실제 연결과 GPS/수신 작업의 수명을 함께 관리한다."""
    async with websockets.connect(ws_address(server, token), additional_headers=HEADERS, close_timeout=2) as ws:
        glasses = FakeGlasses(ws, http, token, **options)
        await glasses.send({"type": "hello", "device": "fake_glasses", "app_version": "0.1.0"})
        receiver = asyncio.create_task(glasses.receive())
        gps = asyncio.create_task(glasses.gps_loop())
        camera = asyncio.create_task(glasses.capture_loop())
        workers = (receiver, gps, camera)
        try:
            yield glasses, workers
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)


async def monitored(action, workers):
    """연결 끊김을 후속 단계의 시간 초과로 숨기지 않는다."""
    action = asyncio.create_task(action)
    try:
        await asyncio.wait([action, *workers], return_when=asyncio.FIRST_COMPLETED)
        for worker in workers:
            if worker.done():
                worker.result()
        return await action
    finally:
        action.cancel()
        await asyncio.gather(action, return_exceptions=True)


async def interactive(args):
    async with AsyncExitStack() as stack:
        http = await stack.enter_async_context(httpx.AsyncClient(base_url=args.server, headers=HEADERS, timeout=10))
        audio = Audio() if args.mic or args.wav else None
        if audio:
            state = (await http.get("/api/state")).raise_for_status().json()
            if state["settings"]["glasses_audio"] != "bridge":
                raise ValueError("음성 시험은 서버를 GLASSES_AUDIO=bridge로 기동한 뒤 실행하세요.")
            stack.enter_context(audio.devices(args.mic))
            print("에코를 줄이려면 헤드폰을 착용하세요.")
        glasses, workers = await stack.enter_async_context(connected(
            args.server, args.token, http, photo=args.photo, gps=args.gps, audio=audio))
        await monitored(asyncio.wait_for(glasses.ack.wait(), 5), workers)
        print("가짜 안경 연결 · 모의 GPS · s SOS / p 사진 변경 / w 목적지로 10m / q 종료", flush=True)
        if audio:
            sender = asyncio.create_task(audio.send_mic(glasses.ws) if args.mic else send_wav(glasses.ws, args.wav))
            workers = (*workers, sender)
        try:
            await monitored(glasses.keyboard(), workers)
        finally:
            if audio:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default=LOCAL_SERVER)
    parser.add_argument("--token", default=settings.GLASSES_TOKEN, help="기본값은 서버 .env의 GLASSES_TOKEN")
    parser.add_argument("--photo", default="cu", help="cu, seven, covered, addr 또는 사진 파일 경로")
    parser.add_argument("--gps", choices=("mock", "live-ish"), default="mock")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mic", action="store_true")
    mode.add_argument("--wav", type=Path)
    mode.add_argument("--no-audio", action="store_true", help="제어 채널만 연결 (기본)")
    try:
        asyncio.run(interactive(parser.parse_args()))
    except ValueError as exc:
        # 외부 라이브러리 오류에는 요청 URL/토큰이 들어갈 수 있다.
        print(str(exc) if str(exc).startswith(("--server", "음성 시험", "WAV는")) else type(exc).__name__, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"가짜 안경 실행 실패 ({type(exc).__name__}). 서버·토큰·오디오 장치를 확인하세요.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
