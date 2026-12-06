"""실서버로 스모크 발신 1통 → 종료 상태까지 폴링.

  uv run python scripts/smoke_call.py --mode say      # 고지문만 듣고 끊김 (발신 경로)
  uv run python scripts/smoke_call.py --mode echo     # 내 목소리가 되들림 (Stream 양방향)
  uv run python scripts/smoke_call.py --mode bridge   # 에이전트 B와 대화 (G3). 인시던트가 없으면 서버가 하나 만든다

수신은 서버가 CALL_ALLOWLIST 첫 번호로만 건다 (이 스크립트는 번호를 받지 않는다).
서버(:8000)와 ngrok 터널이 떠 있어야 한다. 키·번호는 출력하지 않는다(번호는 가려서).
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from server.config import ROOT, settings  # noqa: E402
from server.services import koreaaitel as kat  # noqa: E402

G = "\033[92m"; D = "\033[2m"; Y = "\033[93m"; R = "\033[91m"; B = "\033[1m"; X = "\033[0m"
HINT = {
    "say": "전화를 받으면 고지문이 들리고 끊깁니다.",
    "echo": "고지문 뒤에 말하면 내 목소리가 그대로 되들립니다.",
    "bridge": "고지문 뒤에 물어보세요: 어디예요? / 다친 사람 있어요? / 편의점 안이에요? (+ 건물번호 보여요?)",
}


def line(mark: str, text: str) -> None:
    print(f"  {mark} {text}{X}", flush=True)


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["say", "echo", "bridge"], default="say")
    p.add_argument("--server", default="http://127.0.0.1:8000")
    p.add_argument("--timeout", type=int, default=200)
    a = p.parse_args()

    print(f"\n{G}{B}  SIGHT SOS · 스모크 발신 [{a.mode}]{X}")
    if not settings.allowlist:
        line(f"{R}✗", "CALL_ALLOWLIST가 비어 있습니다. 발신하지 않습니다.")
        return 2
    line(f"{D}·", f"수신 {kat.mask(settings.allowlist[0])} (allowlist 첫 번호) · 공개 주소 {settings.PUBLIC_BASE_URL}")
    line(f"{D}·", HINT[a.mode])

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            pub = await client.get(f"{settings.PUBLIC_BASE_URL}/healthz", headers={"ngrok-skip-browser-warning": "1"})
            if pub.status_code != 200:
                raise httpx.HTTPError(f"http {pub.status_code}")
        except httpx.HTTPError as e:
            line(f"{R}✗", f"공개 주소로 서버에 닿지 않습니다 ({type(e).__name__}). 터널·서버를 확인하세요.")
            return 1
        r = await client.post(f"{a.server}/phone/smoke", params={"mode": a.mode},
                              headers={"X-Tool-Secret": settings.TOOL_SECRET})
        if r.status_code != 200:
            line(f"{R}✗", f"/phone/smoke http {r.status_code} (서버 재시작이 필요할 수 있음)")
            return 1
        data = r.json()
        if not data.get("ok") or not data.get("call_id"):
            line(f"{R}✗", f"발신 실패: {data.get('error') or data.get('status')}")
            return 1
        call_id = data["call_id"]
        line(f"{G}✓", f"발신 접수 callId={call_id} status={data.get('status')}"
             + (f" incident={data['incident_id']}" if data.get("incident_id") else ""))

    t0, last, info = time.time(), None, {}
    while time.time() - t0 < a.timeout:
        await asyncio.sleep(2)
        try:
            info = await kat.get_call(call_id)
        except Exception as e:
            line(f"{Y}!", f"상태 조회 실패 {type(e).__name__}")
            continue
        st = info.get("status") or info.get("CallStatus")
        if st != last:
            line(f"{G}→", f"{B}{st}{X}{D}  +{time.time() - t0:.0f}s")
            last = st
        if st in kat.TERMINAL:
            break
    cause = info.get("hangupCause") or info.get("HangupCause")
    ok = last == "completed"
    line(f"{G}✓" if ok else f"{R}✗", f"종료 {last} · {info.get('duration', '?')}초 · {cause or '-'} · 녹음 {info.get('recording', '?')}")

    if a.mode == "bridge" and data.get("incident_id"):
        log = ROOT / "runtime" / "logs" / f"{data['incident_id']}.jsonl"
        if log.exists():
            for raw in log.read_text().splitlines():
                rec = json.loads(raw)
                if rec.get("event") == "phone_stream_end" and rec.get("call_id") == call_id:
                    line(f"{D}·", f"Stream 수신 {rec['frames_in']} / 송신 {rec['frames_out']} 프레임 · 말 끊기 {rec['clears']}회 "
                         f"· 첫 음성 {rec['first_out_s']}s · 고지 {'OK' if rec['opened'] else '실패'}")
                if rec.get("event") == "agent_b_history" and rec.get("call_id") == call_id:
                    for t in rec["turns"]:
                        who = f"{G}B " if t["role"] == "assistant" else f"{X}상대"
                        print(f"      {who}{X} {t['content']}")
    print()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
