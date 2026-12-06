"""Agora 토큰 (WS3). 12/5 실측 방식 그대로: npm `agora-token`(glasses/node_modules)을 Node 한 줄로 부른다.

- `convoai_token(channel, uid)` — ConvoAITokenBuilder.buildToken: 에이전트 `properties.token` + REST `Authorization: agora token=` 겸용
- `rtc_token(channel, uid)` — RtcTokenBuilder PUBLISHER: 브리지(9001)·브라우저 클라이언트(8001/9001)용
인증서는 subprocess 환경변수로만 넘긴다 (명령줄·로그에 남기지 않음). 50분 캐시 (토큰 수명 1시간).
"""
import json
import logging
import os
import subprocess
import time

from server.config import ROOT, settings

log = logging.getLogger("sightsos.agora_token")
NODE_DIR = ROOT / "glasses"  # agora-token 패키지가 설치된 곳 (주최 레시피 사본)
TTL_S = 3600
_CACHE_S = 3000
_cache: dict[tuple[str, str, str], tuple[float, str]] = {}

_JS = (
    "const t=require('agora-token');"
    "const a=process.env.AGORA_APP_ID,c=process.env.AGORA_APP_CERTIFICATE;"
    "const [kind,ch,uid,ttl]=process.argv.slice(1);const n=Number(ttl);let tok;"
    "if(kind==='convoai'){tok=t.ConvoAITokenBuilder.buildToken(a,c,ch,uid,n,n);}"
    "else if(/^\\d+$/.test(uid)){tok=t.RtcTokenBuilder.buildTokenWithUid(a,c,ch,Number(uid),t.RtcRole.PUBLISHER,n,n);}"
    "else{tok=t.RtcTokenBuilder.buildTokenWithUserAccount(a,c,ch,uid,t.RtcRole.PUBLISHER,n,n);}"
    "process.stdout.write(tok);"
)


class TokenError(RuntimeError):
    pass


def _build(kind: str, channel: str, uid: str) -> str:
    key = (kind, channel, str(uid))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < _CACHE_S:
        return hit[1]
    if not settings.AGORA_APP_ID:
        raise TokenError("AGORA_APP_ID missing")
    if not settings.AGORA_APP_CERTIFICATE:  # 인증서 없는 프로젝트는 App ID를 토큰 자리에 쓴다
        return settings.AGORA_APP_ID
    env = {**os.environ, "AGORA_APP_ID": settings.AGORA_APP_ID, "AGORA_APP_CERTIFICATE": settings.AGORA_APP_CERTIFICATE}
    try:
        out = subprocess.run(["node", "-e", _JS, kind, channel, str(uid), str(TTL_S)], cwd=NODE_DIR, env=env,
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TokenError(f"node failed: {type(e).__name__}") from None
    tok = out.stdout.strip()
    if out.returncode != 0 or not tok:
        log.warning("token build failed rc=%s", out.returncode)
        raise TokenError("token generation failed")
    _cache[key] = (time.time(), tok)
    return tok


def convoai_token(channel: str, uid: str) -> str:
    return _build("convoai", channel, str(uid))


def rtc_token(channel: str, uid: str) -> str:
    return _build("rtc", channel, str(uid))


def _selftest() -> None:  # uv run python -m server.services.agora_token
    for kind, fn in (("convoai", convoai_token), ("rtc", rtc_token)):
        tok = fn("sos-selftest", "1000")
        print(kind, "ok", len(tok), tok[:6] + "…")
    print(json.dumps({"cached": len(_cache)}))


if __name__ == "__main__":
    _selftest()
