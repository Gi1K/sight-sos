"""기기 자가진단 창구: 보고서·사진·웹소켓, 토큰 확인, 미리보기 CORS."""
import json

from fastapi.testclient import TestClient

from server import app as app_mod
from server.config import settings
from server.routers import diag

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def test_report_and_latest(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "t0k")
    monkeypatch.setattr(diag, "DIAG_DIR", tmp_path)
    with TestClient(app_mod.app) as c:
        assert c.post("/api/device-report", json={"checks": []}).status_code == 401
        r = c.post("/api/device-report", headers={"X-Glasses-Token": "t0k"},
                   json={"checks": [{"id": "gps", "status": "ok"}], "keys": ["GlobalHook"]})
        assert r.json()["ok"]
        assert c.get("/api/device-report/latest").status_code == 401  # 외부(testclient)는 토큰 필요
        assert c.get("/api/device-report/latest", headers={"X-Glasses-Token": "t0k"}).json()["keys"] == ["GlobalHook"]


def test_photo_same_shape_as_api_photo(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "t0k")
    monkeypatch.setattr(diag, "DIAG_DIR", tmp_path)
    with TestClient(app_mod.app) as c:
        r = c.post("/api/device-report/photo", headers={"X-Glasses-Token": "t0k"},
                   data={"request_id": "r1", "captured_at": "0", "source": "rokid_camera"},
                   files={"file": ("p.jpg", JPEG, "image/jpeg")})
    assert r.json()["format"] == "jpeg" and r.json()["bytes"] == len(JPEG)
    assert list(tmp_path.glob("photo_*.jpg"))


def test_ws_ping_pong(monkeypatch):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "t0k")
    with TestClient(app_mod.app) as c, c.websocket_connect("/ws/diag?token=t0k") as ws:
        ws.send_text("ping")
        assert json.loads(ws.receive_text())["type"] == "pong"


def test_cors_only_for_local_preview():
    with TestClient(app_mod.app) as c:
        ok = c.options("/api/device-report", headers={"Origin": "http://127.0.0.1:62168", "Access-Control-Request-Method": "POST"})
        bad = c.options("/api/device-report", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:62168"
    assert "access-control-allow-origin" not in bad.headers


def test_token_redacted_in_logs():
    import logging
    from server.app import _RedactTokens
    rec = logging.LogRecord("uvicorn.error", logging.INFO, "", 0, '%s - "WebSocket %s" [accepted]',
                            ("127.0.0.1:1", "/ws/diag?token=abc123&x=1"), None)
    _RedactTokens().filter(rec)
    assert "abc123" not in rec.getMessage() and "token=***" in rec.getMessage()
