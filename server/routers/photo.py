"""Receive a JPEG and queue it for the incident flow."""

import hmac
import os
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, File, Form, Header, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from server.config import ROOT, settings
from server.core import flow
from server.core.state import state

router = APIRouter()
PHOTO_DIR = ROOT / "runtime" / "photos"
MAX_PHOTO_BYTES = 8 * 1024 * 1024


def _save_once(path: Path, data: bytes) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Publish the full file atomically, preserving the first copy if the client retries.
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(data)
        temp.flush()
        try:
            os.link(temp.name, path)
        except FileExistsError:
            return False
    return True


@router.post("/api/photo")
async def upload_photo(
    background: BackgroundTasks,
    request_id: Annotated[str, Form(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
    captured_at: Annotated[int, Form(ge=0)],
    file: Annotated[UploadFile, File()],
    source: Annotated[Literal["rokid_camera", "phone_camera"], Form()] = "rokid_camera",
    x_glasses_token: Annotated[str | None, Header()] = None,
) -> dict:
    token = settings.GLASSES_TOKEN
    if not token or not hmac.compare_digest(token.encode(), (x_glasses_token or "").encode()):
        raise HTTPException(status_code=401, detail="bad token")
    if file.content_type != "image/jpeg":
        raise HTTPException(status_code=415, detail="JPEG required")

    inc = state.incident
    incident_id = inc.incident_id if inc is not None else "no-incident"
    data = await file.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="photo too large")
    if not data.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=415, detail="JPEG required")
    path = PHOTO_DIR / f"{incident_id}_{request_id}.jpg"
    if await run_in_threadpool(_save_once, path, data):
        background.add_task(flow.on_photo, request_id, str(path), captured_at, source)
    return {"ok": True}
