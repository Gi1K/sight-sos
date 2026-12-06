"""고른 목소리가 Agora(OpenAI TTS BYOK)를 거쳐서도 그대로 나오는지 실측한다.

각 목소리로 에이전트를 띄워 인사말(greeting_message)을 말하게 하고, 채널에서 받은 소리를
prep/voices/agora_<voice>.wav 로 저장한 뒤 받아쓰기로 확인한다. 전화는 걸지 않는다.

  uv run --env-file .env python prep/voice_agora_check.py marin:A ash:B
"""
import asyncio
import difflib
import io
import json
import os
import re
import sys
import time
import wave
from pathlib import Path

import httpx

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import phone_test as pt  # noqa: E402  (검증된 브리지·토큰·에이전트 설정 재사용)

pt.RECIPE_SERVER_DIR = str(HERE.parent / "glasses" / "examples" / "server")
OUT = HERE / "voices"
TEXT = {
    "A": "괜찮아요, 제가 같이 있을게요. 사진을 찍었고 가까운 안심지킴이집을 찾았어요. 오른쪽으로 오십 미터 가면 CU 대치메트로칸점이에요.",
    "B": "안녕하세요. 해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. 지금 위치는 테헤란로 88길 10 근처로 보여요. 다쳤는지는 아직 모르겠어요.",
}
INSTR = {
    "A": "한국어 원어민. 바로 옆에서 침착하게 안심시키는 친구처럼, 부드럽고 따뜻하게. 속삭이지 말고 또렷하게, 보통 속도로.",
    "B": "한국어 원어민. 전화로 상황을 차분하고 또렷하게 전하는 사람처럼. 과장 없이 자연스러운 구어체, 보통 속도.",
}


def norm(s: str) -> str:
    return re.sub(r"[^가-힣A-Za-z0-9]", "", s)


async def check(client: httpx.AsyncClient, voice: str, role: str) -> dict:
    loop = asyncio.get_running_loop()
    channel = f"voicechk-{voice}-{int(time.time())}"
    tok = await asyncio.to_thread(pt.agora_tokens, channel)
    bridge = pt.AgoraBridge(loop, channel, tok["bridge"])
    await asyncio.to_thread(bridge.start)
    body = pt.agent_b_body(channel, tok["agent"])
    body["properties"]["tts"]["params"].update(voice=voice, instructions=INSTR[role])
    body["properties"]["llm"]["greeting_message"] = TEXT[role]
    status, data = await pt.agora_rest(client, "POST", "/join", tok["agent"], body)
    res: dict = {"voice": voice, "role": role, "join": status}
    if status != 200:
        res["error"] = str(data)[:200]
        bridge.close()
        return res
    agent_id = data.get("agent_id")
    pcm = bytearray()
    t0 = time.monotonic()
    last_voice = None
    try:
        while time.monotonic() - t0 < 25:
            try:
                chunk = await asyncio.wait_for(bridge.queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                chunk = b""
            if chunk:
                pcm.extend(chunk)
                samples = memoryview(chunk).cast("h")
                if max((abs(s) for s in samples), default=0) > 500:
                    last_voice = time.monotonic()
            if last_voice and time.monotonic() - last_voice > 2.0:
                break  # 인사말이 끝나고 2초 조용
    finally:
        await pt.agora_rest(client, "POST", f"/agents/{agent_id}/leave", tok["agent"])
        bridge.close()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(pcm))
    wav = buf.getvalue()
    (OUT / f"agora_{voice}_{role}.wav").write_bytes(wav)
    r = await client.post("https://api.openai.com/v1/audio/transcriptions",
                          headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                          data={"model": "gpt-4o-mini-transcribe", "language": "ko"},
                          files={"file": ("a.wav", wav, "audio/wav")}, timeout=60)
    heard = r.json().get("text", "") if r.status_code == 200 else f"HTTP {r.status_code}"
    res.update(secs=round(len(pcm) / 32000, 1), frames=bridge.frames_from_agent, heard=heard,
               match=round(difflib.SequenceMatcher(None, norm(TEXT[role]), norm(heard)).ratio() * 100, 1))
    return res


async def main() -> None:
    OUT.mkdir(exist_ok=True)
    pairs = [a.split(":") for a in sys.argv[1:]] or [["marin", "A"], ["ash", "B"]]
    async with httpx.AsyncClient() as client:
        results = [await check(client, v, r) for v, r in pairs]  # 한 번에 하나씩 (SDK 서비스 1개)
    (OUT / "agora_check.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    for r in results:
        print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
