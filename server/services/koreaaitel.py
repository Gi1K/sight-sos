"""한국AI통신(ClawOps) — 전화망만 쓴다 (docs/03_CONTRACTS.md §4.4·§7 WS6, 04_VERIFIED_FACTS B).

대시보드 AI 에이전트·AgentId·CallContext는 쓰지 않는다. 키·전화번호는 로그에 남기지 않는다(번호는 가려서).
"""
import base64
import hashlib
import hmac
import logging
import re
from urllib.parse import parse_qsl

import httpx

from server.config import settings

log = logging.getLogger("sightsos.kat")
API_BASE = "https://api.koreaaitel.com/v1"
TERMINAL = frozenset({"completed", "busy", "no-answer", "failed", "canceled", "rejected"})
_MOBILE = re.compile(r"^01[016789]\d{7,8}$")


class KatError(RuntimeError):
    def __init__(self, status: int, detail: object):
        super().__init__(f"koreaaitel http {status}")
        self.status, self.detail = status, detail

    @property
    def cause(self) -> str:
        code = self.detail.get("code") or self.detail.get("error") if isinstance(self.detail, dict) else None
        return f"http_{self.status}" + (f":{str(code)[:40]}" if code else "")


# ───────────── 번호 ─────────────
def normalize_number(number: str | None) -> str:
    """Node `koreanNumber`와 같은 규칙: 구분자 제거, +82/0082/82(10…) → 0."""
    n = re.sub(r"[^\d+]", "", number or "")
    return re.sub(r"^(?:\+82|0082|82(?=10))", "0", n)


def is_mobile(number: str) -> bool:
    """발신 대상은 휴대전화 번호 모양만 (특수번호·단축번호는 모양에서 탈락)."""
    return bool(_MOBILE.match(number))


def mask(value: object) -> str:
    return re.sub(r"(\+?\d[\d-]{2})[\d-]{3,}(\d{4})", r"\1****\2", str(value))


# ───────────── 서명 ─────────────
def parse_form(raw: bytes | str) -> dict[str, str] | None:
    """x-www-form-urlencoded → dict. 중복 키·너무 큰 본문은 None (Node `verifyForm`과 동일하게 거부)."""
    if isinstance(raw, bytes):
        if len(raw) > 8192:
            return None
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    items = parse_qsl(raw, keep_blank_values=True)
    form = dict(items)
    return form if len(form) == len(items) else None


def compute_signature(url: str, form: dict[str, str], secret: str) -> str:
    data = url + "".join(k + form[k] for k in sorted(form))
    return base64.b64encode(hmac.new(secret.encode(), data.encode(), hashlib.sha256).digest()).decode()


def verify_signature(url: str, form: dict[str, str], signature: str | None) -> bool:
    """base64(HMAC-SHA256(KAT_WEBHOOK_SECRET, URL(쿼리 포함) + 정렬된 키마다 키+값)) == X-Signature. 상수 시간 비교."""
    secret = settings.KAT_WEBHOOK_SECRET
    if not secret or not isinstance(signature, str) or not signature:
        return False
    expected = compute_signature(url, form, secret)
    return hmac.compare_digest(expected.encode(), signature.encode())


# ───────────── REST ─────────────
def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.KAT_API_KEY}"}


def _json(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        data = {"text": resp.text[:200]}
    return data if isinstance(data, dict) else {"data": data}


async def create_call(body: dict, idempotency_key: str) -> dict:
    """POST /accounts/{id}/calls → 201 {callId, status:"queued", …}. 실패는 KatError."""
    url = f"{API_BASE}/accounts/{settings.KAT_ACCOUNT_ID}/calls"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, json=body, headers={**_headers(), "Idempotency-Key": idempotency_key})
    data = _json(resp)
    if resp.status_code >= 300:
        log.warning("create_call http=%s detail=%s", resp.status_code, mask(data)[:300])
        raise KatError(resp.status_code, data)
    log.info("create_call http=%s callId=%s status=%s recording=%s", resp.status_code, call_id_of(data),
             data.get("status"), data.get("recording"))
    return data


async def get_call(call_id: str) -> dict:
    url = f"{API_BASE}/accounts/{settings.KAT_ACCOUNT_ID}/calls/{call_id}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, headers=_headers())
    data = _json(resp)
    if resp.status_code >= 300:
        raise KatError(resp.status_code, data)
    return data


def call_id_of(data: dict) -> str | None:
    return data.get("callId") or data.get("CallId") or data.get("sid")
