"""앱 상태 싱글톤 (단일 사용자 데모). 카드를 바꾸는 곳은 core.flow 하나뿐."""
import asyncio
import time

from server.config import settings
from server.core.models import GpsFix, Incident


class AppState:
    def __init__(self) -> None:
        self.incident: Incident | None = None
        self.last_gps: GpsFix | None = None
        self.agent_a_id: str | None = None
        self.agent_a_channel: str | None = None
        self.agent_a_uid: str | None = None
        self.glasses_connected: bool = False
        self.seq: int = 0
        self.lock = asyncio.Lock()


state = AppState()


def now_ms() -> int:
    return int(time.time() * 1000)


def _last_hud() -> dict | None:
    from server.core import hub  # 순환 import 방지
    return hub.last_hud


def _auto_call() -> dict:
    from server.core import flow  # 순환 import 방지
    return flow._auto_status()


def snapshot() -> dict:
    """GET /api/state — 비밀값 없음."""
    inc = state.incident
    return {
        "time": now_ms(),
        "incident": inc.model_dump(mode="json") if inc else None,
        "last_gps": state.last_gps.model_dump(mode="json") if state.last_gps else None,
        "agent_a": {"id": state.agent_a_id, "channel": state.agent_a_channel, "uid": state.agent_a_uid},
        "glasses_connected": state.glasses_connected,
        "hud": _last_hud(),
        "auto_call": _auto_call(),
        "settings": settings.public_view(),
    }
