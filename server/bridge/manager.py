"""브리지 수명 관리 (docs/03_CONTRACTS.md §1 고정값, §7 WS2).

- 안경 예비 경로(GLASSES_AUDIO=bridge): 채널 sos-glasses, 우리 uid 8001, 에이전트 A uid 1000 — 하나를 계속 재사용
- 전화: 채널 sos-phone-<seq 3자리>, 우리 uid 9001, 에이전트 B uid 2000 — 통화마다 열고 닫는다
"""
import asyncio
import json
import logging
import os
import subprocess

from server.bridge.agora_bridge import AgoraAudioBridge
from server.config import ROOT, settings

log = logging.getLogger("sightsos.bridge")

GLASSES_CHANNEL, GLASSES_UID, AGENT_A_UID = "sos-glasses", "8001", "1000"
PHONE_UID, AGENT_B_UID = "9001", "2000"

_glasses: AgoraAudioBridge | None = None
_phones: dict[int, AgoraAudioBridge] = {}
_lock = asyncio.Lock()


def phone_channel(seq: int) -> str:
    return f"sos-phone-{seq:03d}"


def _node_token(channel: str, uid: str) -> str:
    """ws3의 rtc_token이 아직 없을 때만 쓰는 예비: 주최 레시피에 설치된 공식 agora-token (12/5 검증 방식).
    인증서는 환경변수로만 넘기고 출력하지 않는다."""
    js = ("const t=require('agora-token');const e=process.env;"
          "process.stdout.write(JSON.stringify({token:t.RtcTokenBuilder.buildTokenWithUid("
          "e.AGORA_APP_ID,e.AGORA_APP_CERTIFICATE,process.argv[1],Number(process.argv[2]),t.RtcRole.PUBLISHER,3600,3600)}))")
    env = {**os.environ, "AGORA_APP_ID": settings.AGORA_APP_ID, "AGORA_APP_CERTIFICATE": settings.AGORA_APP_CERTIFICATE}
    out = subprocess.run(["node", "-e", js, channel, uid], cwd=ROOT / "glasses", env=env,
                         capture_output=True, text=True, timeout=20)
    if out.returncode != 0:
        raise RuntimeError("agora token generation failed (node agora-token)")
    return json.loads(out.stdout)["token"]


def bridge_token(channel: str, uid: str) -> str:
    """브리지용 RTC 토큰 (블로킹). 인증서가 없는 프로젝트면 빈 문자열."""
    if not settings.AGORA_APP_CERTIFICATE:
        return ""
    try:
        from server.services.agora_token import rtc_token
    except ModuleNotFoundError as e:
        if e.name != "server.services.agora_token":
            raise
        return _node_token(channel, uid)
    return rtc_token(channel, uid)


async def _open(channel: str, uid: str, listen_uid: str) -> AgoraAudioBridge:
    token = await asyncio.to_thread(bridge_token, channel, uid)
    bridge = AgoraAudioBridge(channel, uid, token, listen_uid=listen_uid)
    await bridge.start()
    return bridge


async def ensure_glasses_bridge() -> AgoraAudioBridge:
    global _glasses
    async with _lock:
        if _glasses is None or _glasses._closed:
            _glasses = await _open(GLASSES_CHANNEL, GLASSES_UID, AGENT_A_UID)
        return _glasses


async def open_phone_bridge(seq: int) -> AgoraAudioBridge:
    async with _lock:
        old = _phones.pop(seq, None)
    if old:  # 같은 인시던트로 다시 걸렸다 — 채널에 같은 uid 둘이 생기지 않게 먼저 닫는다
        await old.close()
    bridge = await _open(phone_channel(seq), PHONE_UID, AGENT_B_UID)
    async with _lock:
        _phones[seq] = bridge
    return bridge


async def close_phone_bridge(seq: int) -> None:
    async with _lock:
        bridge = _phones.pop(seq, None)
    if bridge:
        _log_metrics("phone_bridge_closed", bridge)
        await bridge.close()


async def close_all() -> None:
    """서버 종료·테스트 정리용."""
    global _glasses
    async with _lock:
        bridges = list(_phones.values()) + ([_glasses] if _glasses else [])
        _phones.clear()
        _glasses = None
    for b in bridges:
        await b.close()


def stats() -> dict:
    """브리지 지표 (프레임 수·최대 간격). 상황판·로그용, 비밀값 없음."""
    return {"glasses": _glasses.stats() if _glasses else None,
            "phones": {seq: b.stats() for seq, b in _phones.items()}}


def _log_metrics(event: str, bridge: AgoraAudioBridge) -> None:
    """B5: 브리지 지표를 인시던트 로그에 남긴다 (발표 증거)."""
    try:
        from server.core.flow import incident_log
        incident_log(event, **bridge.stats())
    except Exception:
        log.exception("bridge metrics log failed")
