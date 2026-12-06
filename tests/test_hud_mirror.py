import httpx

from server.app import app
from server.core import hub, state


async def test_state_mirrors_last_normalized_hud(monkeypatch):
    monkeypatch.setattr(hub, "last_hud", None)
    monkeypatch.setattr(state, "now_ms", lambda: 1765000000000)
    frames = []

    async def send_json(frame):
        frames.append(frame)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/state")).raise_for_status().json()["hud"] is None

        hub.register_glasses(send_json, None)
        try:
            await hub.hud(["가" * 20, "다음 안내", "남은 311m", "네 번째"], "nav", turn={"dir": "right", "dist_m": 30})
        finally:
            hub.unregister_glasses()

        mirror = (await client.get("/api/state")).raise_for_status().json()["hud"]
        assert mirror == {
            "lines": ["가" * 16, "다음 안내", "남은 311m"], "level": "nav", "ts": 1765000000000,
            "turn": {"dir": "right", "dist_m": 30},
        }
        assert frames == [{"type": "hud", "lines": mirror["lines"], "level": mirror["level"], "turn": mirror["turn"]}]

        monkeypatch.setattr(state, "now_ms", lambda: 1765000000100)
        await hub.hud(["위치 정확도 낮음"], "warn")
        assert (await client.get("/api/state")).raise_for_status().json()["hud"] == {
            "lines": ["위치 정확도 낮음", "", ""], "level": "warn", "ts": 1765000000100, "turn": None,
        }
        assert len(frames) == 1
