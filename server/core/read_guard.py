"""읽기 주소 잠금 — 위치·사진·통화 내용이 보이는 GET/WS를 GLASSES_TOKEN으로 막는다.

- 대상: `/api/*`의 GET/HEAD, `/api/demo-voice/*`의 모든 메서드, `/ws/diag`.
  (`/ws/glasses`·`/ws/phone`·POST 도구·데모 API는 각자 인증이 있다. `/demo`·`/healthz`는 열어 둔다.)
- 토큰: 헤더 `X-Glasses-Token` 또는 쿼리 `?token=`.
- 로컬 예외: 127.0.0.1/::1에서 왔고 프록시 헤더(X-Forwarded-For 등)가 없으면 토큰 없이 허용.
  ngrok은 127.0.0.1로 들어오지만 X-Forwarded-For를 붙이므로 외부로 본다.
- GLASSES_TOKEN이 비어 있으면 외부 요청은 전부 401 (닫힌 쪽으로 실패).
"""
import hmac
from urllib.parse import parse_qs

from server.config import settings

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
PROXY_HEADERS = {b"x-forwarded-for", b"forwarded", b"x-real-ip", b"x-forwarded-host"}
WS_GUARDED = {"/ws/diag"}


def guarded(scope: dict) -> bool:
    path = scope.get("path", "")
    if scope["type"] == "websocket":
        return path in WS_GUARDED
    if scope["type"] != "http":
        return False
    if path.startswith("/api/demo-voice"):
        return True
    return path.startswith("/api/") and scope.get("method") in {"GET", "HEAD"}


def is_local(scope: dict) -> bool:
    client = scope.get("client")
    if not client or client[0] not in LOOPBACK:
        return False
    return not any(k.lower() in PROXY_HEADERS for k, _ in scope.get("headers", []))


def token_ok(scope: dict) -> bool:
    want = settings.GLASSES_TOKEN
    if not want:
        return False
    got = ""
    for k, v in scope.get("headers", []):
        if k.lower() == b"x-glasses-token":
            got = v.decode("latin-1")
            break
    if not got:
        got = (parse_qs(scope.get("query_string", b"").decode("latin-1")).get("token") or [""])[0]
    return bool(got) and hmac.compare_digest(got.encode(), want.encode())


class ReadGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and guarded(scope) and not is_local(scope) and not token_ok(scope):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 4401})
                return
            body = b'{"detail":"bad token"}'
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(body)).encode()),
                                    (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
