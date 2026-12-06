"""발표와 브라우저 음성 예비안에 쓰는 읽기 전용 페이지."""
import asyncio
import logging
import time

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse

from server.config import ROOT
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
