# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["httpx"]
# ///
"""에이전트 목소리 고르기: OpenAI gpt-4o-mini-tts 목소리별로 같은 문장을 만들어 비교한다.

- A(착용자, 안경 스피커): 원음 mp3
- B(전화): 실제로 들리는 전화 음질(8kHz μ-law 왕복)로 바꾼 wav + 음성 인식으로 또렷함 점수

  uv run --script --env-file .env prep/voice_samples.py
결과: prep/voices/ (mp3·wav·results.json·index.html)
"""
import asyncio
import audioop
import base64
import difflib
import io
import json
import os
import re
import wave
from pathlib import Path

import httpx

OUT = Path(__file__).parent / "voices"
VOICES = ["marin", "cedar", "coral", "sage", "nova", "shimmer", "alloy", "ash", "ballad", "verse"]
A_TEXT = "괜찮아요, 제가 같이 있을게요. 사진을 찍었고 가까운 안심지킴이집을 찾았어요. 오른쪽으로 오십 미터 가면 CU 대치메트로칸점이에요."
A_INSTR = "한국어 원어민. 바로 옆에서 침착하게 안심시키는 친구처럼, 부드럽고 따뜻하게. 속삭이지 말고 또렷하게, 보통 속도로."
B_TEXT = "안녕하세요. 해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. 지금 위치는 테헤란로 88길 10 근처로 보여요. 다쳤는지는 아직 모르겠어요."
B_INSTR = "한국어 원어민. 전화로 상황을 차분하고 또렷하게 전하는 사람처럼. 과장 없이 자연스러운 구어체, 보통 속도."
API = "https://api.openai.com/v1"


def norm(s: str) -> str:
    return re.sub(r"[^가-힣A-Za-z0-9]", "", s)


def phone_wav(pcm24k: bytes) -> bytes:
    """24kHz PCM → 8kHz → μ-law → PCM (전화 왕복과 같은 손실) → 8kHz wav."""
    pcm8, _ = audioop.ratecv(pcm24k, 2, 1, 24000, 8000, None)
    back = audioop.ulaw2lin(audioop.lin2ulaw(pcm8, 2), 2)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(back)
    return buf.getvalue()


async def tts(c: httpx.AsyncClient, voice: str, text: str, instr: str, fmt: str) -> bytes | str:
    r = await c.post(f"{API}/audio/speech", json={"model": "gpt-4o-mini-tts", "voice": voice, "input": text,
                                                   "instructions": instr, "response_format": fmt})
    return r.content if r.status_code == 200 else f"HTTP {r.status_code}: {r.text[:120]}"


async def transcribe(c: httpx.AsyncClient, wav: bytes) -> str:
    r = await c.post(f"{API}/audio/transcriptions", data={"model": "gpt-4o-mini-transcribe", "language": "ko"},
                     files={"file": ("b.wav", wav, "audio/wav")})
    return r.json().get("text", "") if r.status_code == 200 else f"HTTP {r.status_code}"


async def one(c: httpx.AsyncClient, voice: str) -> dict:
    a, b = await asyncio.gather(tts(c, voice, A_TEXT, A_INSTR, "mp3"), tts(c, voice, B_TEXT, B_INSTR, "pcm"))
    res: dict = {"voice": voice}
    if isinstance(a, str) or isinstance(b, str):
        res["error"] = a if isinstance(a, str) else b
        return res
    (OUT / f"{voice}_A.mp3").write_bytes(a)
    pw = phone_wav(b)
    (OUT / f"{voice}_B_phone.wav").write_bytes(pw)
    heard = await transcribe(c, pw)
    res["B_heard"] = heard
    res["B_clarity"] = round(difflib.SequenceMatcher(None, norm(B_TEXT), norm(heard)).ratio() * 100, 1)
    res["B_secs"] = round(len(b) / 2 / 24000, 1)
    return res


def page(results: list[dict]) -> str:
    rows = []
    for r in results:
        if "error" in r:
            rows.append(f"<tr><td>{r['voice']}</td><td colspan=3>지원 안 함: {r['error'][:80]}</td></tr>")
            continue
        a = base64.b64encode((OUT / f"{r['voice']}_A.mp3").read_bytes()).decode()
        b = base64.b64encode((OUT / f"{r['voice']}_B_phone.wav").read_bytes()).decode()
        rows.append(f"<tr><td><b>{r['voice']}</b></td><td><audio controls preload=none src='data:audio/mpeg;base64,{a}'></audio></td>"
                    f"<td><audio controls preload=none src='data:audio/wav;base64,{b}'></audio></td><td>{r['B_clarity']}%</td></tr>")
    return f"""<!doctype html><html lang=ko><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>목소리 비교</title><style>body{{font-family:system-ui,sans-serif;margin:16px;max-width:900px}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #ddd;padding:8px;text-align:left;vertical-align:middle}}audio{{width:100%;min-width:180px}}p{{color:#444}}</style>
<h2>SIGHT SOS 목소리 비교</h2>
<p><b>A 착용자(안경, 원음)</b>: {A_TEXT}<br><b>B 전화(8kHz 전화 음질로 변환)</b>: {B_TEXT}<br>또렷함 = 전화 음질 B를 음성 인식했을 때 원문과 일치한 정도</p>
<table><tr><th>목소리</th><th>A 착용자</th><th>B 전화 음질</th><th>B 또렷함</th></tr>{''.join(rows)}</table></html>"""


async def main() -> None:
    OUT.mkdir(exist_ok=True)
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}) as c:
        results = list(await asyncio.gather(*(one(c, v) for v in VOICES)))
    results.sort(key=lambda r: -r.get("B_clarity", -1))
    (OUT / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    (OUT / "index.html").write_text(page(results))
    for r in results:
        print(f"{r['voice']:8} " + (f"B clarity {r['B_clarity']:5}%  heard: {r['B_heard']}" if "error" not in r else r["error"][:100]))


if __name__ == "__main__":
    asyncio.run(main())
