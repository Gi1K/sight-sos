"""안경 연결 1개를 들고 있는 우체통 (docs/03_CONTRACTS.md §7 L). ws2의 /ws/glasses가 등록한다."""
import logging
from collections.abc import Awaitable, Callable

log = logging.getLogger("sightsos.hub")

_send_json: Callable[[dict], Awaitable[None]] | None = None
_send_bytes: Callable[[bytes], Awaitable[None]] | None = None
last_hud: dict | None = None  # 마지막으로 안경에 보낸(보내려던) HUD — /api/state 미러 (CR 11:49)


def register_glasses(send_json, send_bytes) -> None:
    global _send_json, _send_bytes
    _send_json, _send_bytes = send_json, send_bytes
    log.info("glasses registered")


def unregister_glasses() -> None:
    global _send_json, _send_bytes
    _send_json = _send_bytes = None
    log.info("glasses unregistered")


async def send_glasses_json(msg: dict) -> bool:
    if not _send_json:
        log.info("glasses not connected; drop %s", msg.get("type"))
        return False
    try:
        await _send_json(msg)
        return True
    except Exception:
        log.exception("send_glasses_json failed")
        return False


async def send_glasses_audio(pcm16k: bytes) -> bool:
    if not _send_bytes:
        return False
    try:
        await _send_bytes(pcm16k)
        return True
    except Exception:
        log.exception("send_glasses_audio failed")
        return False


async def hud(lines: list[str], level: str = "info", *, turn: dict | None = None) -> None:
    """HUD 3줄, 줄당 한글 16자 (계약 §5)."""
    from server.core.state import now_ms

    global last_hud
    lines = [(l or "")[:16] for l in (lines + ["", "", ""])[:3]]
    payload = {"lines": lines, "level": level, "turn": turn if level == "nav" else None}
    last_hud = {**payload, "ts": now_ms()}
    await send_glasses_json({"type": "hud", **payload})
