"""발표와 브라우저 음성 예비안에 쓰는 읽기 전용 페이지."""
import asyncio
import hashlib
import json
import os
import tempfile
import logging
import time

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse

from server.config import ROOT, settings
from server.core.state import state
from server.services import agora_agents
from server.services.card import sanitize

log = logging.getLogger("sightsos.demo")

router = APIRouter()
STATIC = ROOT / "server" / "static"


@router.get("/demo", include_in_schema=False)
def demo():
    return FileResponse(STATIC / "demo.html", headers={"Cache-Control": "no-store"})


@router.get("/static/rtc_client.html", include_in_schema=False)
def rtc_client():
    return FileResponse(STATIC / "rtc_client.html", headers={"Cache-Control": "no-store"})


# A/B는 같은 인시던트를 공유하지만 Agora 채널과 history는 별도다.
# 공개 화면에는 현재 에이전트 각각의 마지막 assistant 문장만 보낸다.
def _speech_context():
    incident = state.incident
    call = incident.call if incident else None
    active_b = call and call.status in {"requested", "queued", "initiated", "ringing", "in-progress"}
    return (incident.incident_id if incident else None, incident.started_at if incident else None,
            state.agent_a_id, call.agent_b_id if active_b else None)


async def _last_line(agent_id: str | None) -> str:
    if not agent_id:
        return ""
    try:
        async with asyncio.timeout(1.5):
            turns = await agora_agents.history(agent_id)
        for turn in reversed(turns):
            if isinstance(turn, dict) and turn.get("role") == "assistant":
                content = turn.get("content")
                if isinstance(content, str) and (text := sanitize(content)):
                    return text
    except Exception as exc:
        log.debug("demo speech unavailable: %s", type(exc).__name__)
    return ""


_speech_lock = asyncio.Lock()
_cached_context = None
_cached_until = 0.0
_cached_lines = ("", "")


@router.get("/api/demo-speech")
async def demo_speech(response: Response) -> dict:
    global _cached_context, _cached_until, _cached_lines
    response.headers["Cache-Control"] = "no-store"
    async with _speech_lock:
        context = _speech_context()
        if context != _cached_context or time.monotonic() >= _cached_until:
            a, b = await asyncio.gather(_last_line(context[2]), _last_line(context[3]))
            current = _speech_context()
            if current != context:
                return {"incident_id": current[0], "started_at": current[1], "a": "", "b": ""}
            _cached_context, _cached_lines = context, (a, b)
            _cached_until = time.monotonic() + 2.5
        return {"incident_id": context[0], "started_at": context[1], "a": _cached_lines[0], "b": _cached_lines[1]}


# Only the local driver writes the script. The audio endpoint accepts an event ID, never arbitrary text.
VOICE_DIR = ROOT / "runtime" / "auto_demo"
VOICES = {"wearer": "nova", "a": "marin", "b": "cedar", "callee": "alloy"}
TTS_MODEL = "gpt-4o-mini-tts"
TTS_INSTRUCTION = "한국어로 분명하고 자연스럽게, 발표장에서 알아듣기 좋은 속도로 읽어 주세요."
_tts_lock = asyncio.Lock()


def _voice_run():
    try:
        return json.loads((VOICE_DIR / "current.json").read_bytes())
    except FileNotFoundError:
        return {"run": "", "active": False, "events": []}


def _played(run):
    try:
        return int((VOICE_DIR / f"{run}.played").read_text())
    except (FileNotFoundError, ValueError):
        return 0


@router.get("/api/demo-voice")
async def demo_voice_feed(response: Response, run: str = "", after: int = 0):
    current = _voice_run()
    response.headers["Cache-Control"] = "no-store"
    key = current["run"]
    played = _played(key) if key else 0
    offset = max(0, after) if run == key else played
    return {"run": key, "active": current["active"], "played": played, "events": current["events"][offset:]}


def _voice_event(run, seq):
    current = _voice_run()
    if current["run"] != run or not 1 <= seq <= len(current["events"]):
        raise HTTPException(404)
    return current["events"][seq-1]


@router.get("/api/demo-voice/{run}/{seq}/audio")
async def demo_voice_audio(run: str, seq: int):
    from openai import AsyncOpenAI

    event = _voice_event(run, seq)
    voice = VOICES[event["role"]]
    text = event["text"]
    key = hashlib.sha256(json.dumps([TTS_MODEL, voice, TTS_INSTRUCTION, text], ensure_ascii=False).encode()).hexdigest()
    cache = VOICE_DIR / "audio" / f"{key}.mp3"
    async with _tts_lock:
        if not cache.is_file():
            try:
                async with AsyncOpenAI(api_key=settings.OPENAI_API_KEY, timeout=8, max_retries=1) as client:
                    audio = await client.audio.speech.create(model=TTS_MODEL, voice=voice, input=text,
                                                            instructions=TTS_INSTRUCTION, response_format="mp3")
                if not audio.content:
                    raise ValueError("empty audio")
            except Exception as exc:
                log.warning("demo TTS unavailable: %s", type(exc).__name__)
                raise HTTPException(503, "음성을 생성할 수 없습니다.") from None
            cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as tmp:
                tmp.write(audio.content)
            os.replace(tmp.name, cache)
    return FileResponse(cache, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/api/demo-voice/{run}/{seq}/played")
async def demo_voice_played(run: str, seq: int, request: Request):
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"} or "x-forwarded-for" in request.headers
            or request.headers.get("X-Demo-Playback") != "ended"):
        raise HTTPException(403)
    _voice_event(run, seq)
    previous = _played(run)
    if seq > previous + 1:
        raise HTTPException(409, "앞 음성이 아직 재생 중입니다.")
    if seq == previous + 1:
        mark = VOICE_DIR / f"{run}.played"
        with tempfile.NamedTemporaryFile(dir=VOICE_DIR, mode="w", delete=False) as tmp:
            tmp.write(str(seq))
        os.replace(tmp.name, mark)
    return {"ok": True}
