"""SIGHT SOS FastAPI 앱 (단일 프로세스, 워커 1).

  uv run uvicorn server.app:app --host 127.0.0.1 --port 8000

- 라우터는 server.routers.{glasses_ws,tools,photo,phone,demo} 중 **있는 것만** 붙인다.
- /voice/* 는 주최 레시피 Node 서버(RECIPE_SERVER_URL)로 그대로 프록시한다 (ngrok 도메인 1개).
"""
import asyncio
import importlib
import json
import logging
import re
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from server.config import ROOT, settings
from server.core import flow
from server.core.read_guard import ReadGuard
from server.core.state import snapshot

RUNTIME = ROOT / "runtime"
ROUTERS = ["glasses_ws", "tools", "photo", "phone", "demo", "diag", "nav"]
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
              "transfer-encoding", "upgrade", "host", "content-length"}


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"t": self.formatTime(record), "level": record.levelname, "logger": record.name,
                           "msg": record.getMessage()}, ensure_ascii=False)


class _RedactTokens(logging.Filter):
    """로그에 남는 URL의 token= 값을 가린다 (/ws/glasses·/ws/diag는 토큰을 쿼리로 받는다)."""
    _pat = re.compile(r"((?:token|secret|key)=)[^&\s\"']+", re.I)

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.args = tuple(self._pat.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args) \
                if isinstance(record.args, tuple) else record.args
        if isinstance(record.msg, str):
            record.msg = self._pat.sub(r"\1***", record.msg)
        return True


def _setup_logging() -> None:
    for name in ("uvicorn.access", "uvicorn.error", "uvicorn"):
        lg = logging.getLogger(name)
        if not any(isinstance(f, _RedactTokens) for f in lg.filters):
            lg.addFilter(_RedactTokens())
    (RUNTIME / "logs").mkdir(parents=True, exist_ok=True)
    (RUNTIME / "photos").mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("sightsos")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    file = logging.FileHandler(RUNTIME / "logs" / "server.jsonl")
    file.setFormatter(_JsonFormatter())
    root.addHandler(console)
    root.addHandler(file)


_setup_logging()
log = logging.getLogger("sightsos.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Agora 네이티브 SDK는 첫 import 때 내려받는다 → 통화 전에 미리 (ws2 모듈이 있으면)
    try:
        from server.bridge.agora_bridge import get_service
        await asyncio.to_thread(get_service)
        log.info("agora service ready")
    except ModuleNotFoundError:
        log.info("bridge module not yet available")
    except RuntimeError as e:  # pytest 중에는 SDK를 띄우지 않는다 (ws2)
        log.info("agora service not started: %s", e)
    except Exception:
        log.exception("agora service preload failed")
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0))
    yield
    await app.state.http.aclose()
    # Agora SDK를 정상 해제 (재시작 때 네이티브 abort 방지) — ws2 release_service()가 있으면
    try:
        from server.bridge import agora_bridge
        release = getattr(agora_bridge, "release_service", None)
        if release:
            await asyncio.to_thread(release)
            log.info("agora service released")
    except ModuleNotFoundError:
        pass
    except Exception:
        log.exception("agora service release failed")


app = FastAPI(title="SIGHT SOS", lifespan=lifespan)
# aix preview(브라우저, 127.0.0.1:임의 포트)에서 안경 앱을 시험할 때만 필요한 CORS. 실기기는 CORS를 쓰지 않는다.
app.add_middleware(CORSMiddleware, allow_origin_regex=r"^http://(127\.0\.0\.1|localhost)(:\d+)?$",
                   allow_methods=["*"], allow_headers=["*"])
# 위치·사진·통화 내용이 보이는 읽기 주소는 토큰 필요 (127.0.0.1 직접 요청만 예외). server/core/read_guard.py
app.add_middleware(ReadGuard)

for _name in ROUTERS:
    try:
        _mod = importlib.import_module(f"server.routers.{_name}")
        app.include_router(_mod.router)
        log.info("router loaded: %s", _name)
    except ModuleNotFoundError as e:
        if e.name == f"server.routers.{_name}":
            log.info("router not yet: %s", _name)
        else:  # 라우터는 있는데 의존성이 없다 — 숨기지 않는다
            log.warning("router %s import failed: %s", _name, e)
    except Exception as e:
        log.warning("router %s failed: %r", _name, e)


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.get("/api/state")
async def api_state() -> dict:
    return snapshot()


class AgentARegistration(BaseModel):
    agent_id: str
    channel: str
    agent_uid: str


@app.post("/api/agent-a/register")
async def register_agent_a(body: AgentARegistration, x_glasses_token: str | None = Header(default=None)) -> dict:
    if settings.GLASSES_TOKEN and x_glasses_token != settings.GLASSES_TOKEN:
        raise HTTPException(status_code=401, detail="bad token")
    await flow.register_agent_a(body.agent_id, body.channel, body.agent_uid)
    return {"ok": True}


class DemoGps(BaseModel):
    lat: float
    lng: float
    accuracy_m: float | None = 8.0


class DemoSay(BaseModel):
    text: str


class DemoPhoto(BaseModel):
    request_id: str
    which: str


def _demo_auth(token: str | None) -> None:
    if not settings.GLASSES_TOKEN or token != settings.GLASSES_TOKEN:
        raise HTTPException(status_code=401, detail="bad token")


@app.post("/api/demo/gps")
async def demo_gps(body: DemoGps, x_glasses_token: str | None = Header(default=None)) -> dict:
    """안경 자동 시연: 이 좌표를 GPS로 처리하고, 켜진 동안 안경의 실제 GPS는 무시 (reset 때 꺼짐)."""
    _demo_auth(x_glasses_token)
    return await flow.demo_gps(body.lat, body.lng, body.accuracy_m)


@app.post("/api/demo/say")
async def demo_say(body: DemoSay, x_glasses_token: str | None = Header(default=None)) -> dict:
    """안경 자동 시연: 에이전트 A가 안경에서 말한다 (announce, 512바이트)."""
    _demo_auth(x_glasses_token)
    return await flow.demo_say(body.text)


@app.post("/api/demo/photo")
async def demo_photo(body: DemoPhoto, x_glasses_token: str | None = Header(default=None)) -> dict:
    """안경 자동 시연: 훈련용 표지(cu|seven|addr)를 그 request_id 사진으로 넣는다 (출처 fixture)."""
    _demo_auth(x_glasses_token)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", body.request_id):
        raise HTTPException(status_code=422, detail="bad request_id")
    return flow.demo_photo(body.request_id, body.which)


@app.post("/api/demo/stop")
async def demo_stop(x_glasses_token: str | None = Header(default=None)) -> dict:
    """안경 자동 시연 끝: 상태·HUD 유지, 실제 GPS·실카메라 복귀 (reset도 같은 효과 + 인시던트 닫기)."""
    _demo_auth(x_glasses_token)
    return await flow.demo_stop()


@app.post("/api/reset")
async def reset_incident(x_glasses_token: str | None = Header(default=None)) -> dict:
    """리허설용: 진행 중 인시던트를 닫고 새 SOS를 받을 수 있게 한다 (통화는 끊지 않음 — 로그에 남김)."""
    if not settings.GLASSES_TOKEN or x_glasses_token != settings.GLASSES_TOKEN:
        raise HTTPException(status_code=401, detail="bad token")
    return await flow.reset_incident()


@app.api_route("/voice/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def voice_proxy(path: str, request: Request):
    """주최 레시피 서버로 그대로 전달 (메서드·헤더·본문·상태, 롱폴링 스트리밍)."""
    url = f"{settings.RECIPE_SERVER_URL.rstrip('/')}/voice/{path}"
    if request.url.query:
        url += "?" + request.url.query
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
    body = await request.body()
    client: httpx.AsyncClient = request.app.state.http
    try:
        upstream = await client.send(client.build_request(request.method, url, headers=headers, content=body or None), stream=True)
    except httpx.HTTPError as e:
        log.warning("recipe proxy failed: %s", type(e).__name__)
        return JSONResponse({"error": "RECIPE_SERVER_UNAVAILABLE"}, status_code=502)
    out_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in HOP_BY_HOP | {"content-encoding"}}
    return StreamingResponse(upstream.aiter_bytes(), status_code=upstream.status_code, headers=out_headers,
                             background=BackgroundTask(upstream.aclose))
