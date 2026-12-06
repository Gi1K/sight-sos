"""발표와 브라우저 음성 예비안에 쓰는 읽기 전용 페이지."""
from fastapi import APIRouter
from fastapi.responses import FileResponse

from server.config import ROOT

router = APIRouter()
STATIC = ROOT / "server" / "static"


@router.get("/demo", include_in_schema=False)
def demo():
    return FileResponse(STATIC / "demo.html", headers={"Cache-Control": "no-store"})


@router.get("/static/rtc_client.html", include_in_schema=False)
def rtc_client():
    return FileResponse(STATIC / "rtc_client.html", headers={"Cache-Control": "no-store"})
