"""기기 자가진단 창구 (prep/device_check 안경 앱이 호출). 기기가 부족할 때 짧은 대여 시간에 결과를 자동으로 남긴다.

- POST /api/device-report           JSON 보고서 저장 → runtime/diag/report_<ts>.json
- GET  /api/device-report/latest    마지막 보고서
- POST /api/device-report/photo     /api/photo와 같은 multipart 모양 (request_id, captured_at, source, file)
- WS   /ws/diag?token=…             ping → pong (왕복 시간 측정)
모두 X-Glasses-Token(WS는 token 쿼리) 확인.
"""
import json
import logging
import time

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect

from server.config import ROOT, settings
from server.core.state import now_ms

router = APIRouter()
log = logging.getLogger("sightsos.diag")
DIAG_DIR = ROOT / "runtime" / "diag"
MAX_PHOTO = 8 * 1024 * 1024


def _check(token: str | None) -> None:
    if settings.GLASSES_TOKEN and token != settings.GLASSES_TOKEN:
        raise HTTPException(status_code=401, detail="bad token")


def _stamp() -> str:
    return time.strftime("%H%M%S") + f"_{now_ms() % 1000:03d}"


@router.post("/api/device-report")
async def device_report(report: dict, x_glasses_token: str | None = Header(default=None)) -> dict:
    _check(x_glasses_token)
    DIAG_DIR.mkdir(parents=True, exist_ok=True)
    report["received_at"] = now_ms()
    path = DIAG_DIR / f"report_{_stamp()}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    checks = report.get("checks") or []
    summary = " ".join(f"{c.get('id')}={c.get('status')}" for c in checks if isinstance(c, dict))
    log.info("device report %s: %s keys=%s", path.name, summary, report.get("keys"))
    return {"ok": True, "saved": path.name}


@router.get("/api/device-report/latest")
async def device_report_latest() -> dict:
    files = sorted(DIAG_DIR.glob("report_*.json")) if DIAG_DIR.exists() else []
    return json.loads(files[-1].read_text()) if files else {}


@router.post("/api/device-report/photo")
async def device_photo(file: UploadFile = File(...), request_id: str = Form("diag"), captured_at: int = Form(0),
                       source: str = Form("rokid_camera"), x_glasses_token: str | None = Header(default=None)) -> dict:
    _check(x_glasses_token)
    data = await file.read(MAX_PHOTO + 1)
    if not data or len(data) > MAX_PHOTO:
        raise HTTPException(status_code=413 if data else 400, detail="bad size")
    fmt = "jpeg" if data[:3] == b"\xff\xd8\xff" else "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "unknown"
    DIAG_DIR.mkdir(parents=True, exist_ok=True)
    name = f"photo_{_stamp()}.{'jpg' if fmt == 'jpeg' else 'png' if fmt == 'png' else 'bin'}"
    (DIAG_DIR / name).write_bytes(data)
    lag = now_ms() - captured_at if captured_at else None
    log.info("device photo %s %d bytes %s source=%s lag_ms=%s", name, len(data), fmt, source, lag)
    return {"ok": True, "bytes": len(data), "format": fmt, "saved": name, "upload_lag_ms": lag}


@router.websocket("/ws/diag")
async def ws_diag(ws: WebSocket) -> None:
    if settings.GLASSES_TOKEN and ws.query_params.get("token") != settings.GLASSES_TOKEN:
        await ws.close(code=4401)
        return
    await ws.accept()
    try:
        while True:
            msg = await ws.receive_text()
            await ws.send_text(json.dumps({"type": "pong", "t": now_ms(), "echo": msg[:200]}))
    except WebSocketDisconnect:
        pass
