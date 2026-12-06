"""읽기 주소 잠금: 외부(ngrok=X-Forwarded-For)·비로컬은 토큰 필요, 127.0.0.1 직접 요청은 허용."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server import app as app_mod
from server.config import settings

LOCAL = ("127.0.0.1", 50000)
NGROK = {"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Host": "example.ngrok.app"}
READS = ["/api/state", "/api/nav/route", "/api/device-report/latest", "/api/demo-speech", "/api/demo-voice"]


@pytest.fixture
def tok(monkeypatch):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "gt")


@pytest.mark.parametrize("path", READS)
def test_external_needs_token(tok, path):
    with TestClient(app_mod.app, client=LOCAL) as c:
        assert c.get(path, headers=NGROK).status_code == 401
        assert c.get(path, headers={**NGROK, "X-Glasses-Token": "bad"}).status_code == 401
        assert c.get(path, headers={**NGROK, "X-Glasses-Token": "gt"}).status_code != 401
        assert c.get(path + "?token=gt", headers=NGROK).status_code != 401


@pytest.mark.parametrize("path", READS)
def test_local_without_token_ok(tok, path):
    with TestClient(app_mod.app, client=LOCAL) as c:
        assert c.get(path).status_code != 401


def test_non_loopback_client_needs_token(tok):
    with TestClient(app_mod.app, client=("198.51.100.2", 1)) as c:
        assert c.get("/api/state").status_code == 401
        assert c.get("/api/demo-voice/x/1/audio").status_code == 401
        assert c.post("/api/demo-voice/x/1/played").status_code == 401


def test_empty_token_setting_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "GLASSES_TOKEN", "")
    with TestClient(app_mod.app, client=LOCAL) as c:
        assert c.get("/api/state", headers=NGROK).status_code == 401
        assert c.get("/api/state").status_code == 200


def test_open_pages_stay_open(tok):
    with TestClient(app_mod.app, client=LOCAL) as c:
        assert c.get("/demo", headers=NGROK).status_code == 200
        assert c.get("/healthz", headers=NGROK).status_code == 200


def test_ws_diag_external_needs_token(tok):
    with TestClient(app_mod.app, client=LOCAL) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/diag", headers=NGROK) as ws:
                ws.receive_text()
        with c.websocket_connect("/ws/diag?token=gt", headers=NGROK) as ws:
            ws.send_text("ping")
            assert "pong" in ws.receive_text()
