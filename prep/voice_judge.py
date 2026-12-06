# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["httpx"]
# ///
"""voice_samples.py 결과를 오디오 모델에게 들려주고 자연스러움을 평가시킨다 (사람 귀의 보조 지표).

  uv run --script --env-file .env prep/voice_judge.py
결과: prep/voices/judge.json
"""
import asyncio
import base64
import json
import os
import re
import statistics
from pathlib import Path

import httpx

OUT = Path(__file__).parent / "voices"
MODELS = ["gpt-audio", "gpt-4o-audio-preview"]
ROUNDS = 2
ASK = """이 음성은 한국어 TTS 샘플이다. 한국어 원어민 청취자로서 냉정하게 평가해라.
JSON만 출력: {"native": 1-10 (한국어 원어민처럼 들리는 정도, 외국인 억양·어색한 억양이면 낮게),
"warmth": 1-10 (위급한 사람을 차분히 안심시키는 따뜻함),
"clarity": 1-10 (또렷함), "gender": "female|male|neutral", "notes": "한 줄, 어색한 부분이 있으면 구체적으로"}"""


async def judge(c: httpx.AsyncClient, model: str, path: Path, fmt: str) -> dict | None:
    audio = base64.b64encode(path.read_bytes()).decode()
    r = await c.post("https://api.openai.com/v1/chat/completions", json={
        "model": model, "modalities": ["text"], "temperature": 0.2,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": ASK},
            {"type": "input_audio", "input_audio": {"data": audio, "format": fmt}}]}]})
    if r.status_code != 200:
        return {"error": f"{r.status_code} {r.text[:100]}"}
    text = r.json()["choices"][0]["message"]["content"] or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else {"error": text[:100]}
    except json.JSONDecodeError:
        return {"error": text[:100]}


async def main() -> None:
    results = json.loads((OUT / "results.json").read_text())
    voices = [r["voice"] for r in results if "error" not in r]
    async with httpx.AsyncClient(timeout=90, headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}) as c:
        model = None
        for m in MODELS:  # 쓸 수 있는 오디오 모델 찾기
            probe = await judge(c, m, OUT / f"{voices[0]}_A.mp3", "mp3")
            if probe and "error" not in probe:
                model = m
                break
            print(m, "→", probe)
        if not model:
            raise SystemExit("오디오 평가 모델 없음")
        jobs = [(v, kind, i) for v in voices for kind in ("A", "B") for i in range(ROUNDS)]
        outs = await asyncio.gather(*(judge(c, model, OUT / (f"{v}_A.mp3" if k == "A" else f"{v}_B_phone.wav"),
                                            "mp3" if k == "A" else "wav") for v, k, _ in jobs))
    table: dict = {}
    for (v, k, _), o in zip(jobs, outs):
        table.setdefault(v, {}).setdefault(k, []).append(o)
    summary = []
    for v, kinds in table.items():
        row = {"voice": v}
        for k, lst in kinds.items():
            ok = [x for x in lst if x and "error" not in x]
            for key in ("native", "warmth", "clarity"):
                vals = [float(x[key]) for x in ok if isinstance(x.get(key), (int, float))]
                row[f"{k}_{key}"] = round(statistics.mean(vals), 1) if vals else None
            row[f"{k}_gender"] = ok[0].get("gender") if ok else None
            row[f"{k}_notes"] = [x.get("notes") for x in ok]
        summary.append(row)
    summary.sort(key=lambda r: -((r.get("A_native") or 0) + (r.get("A_warmth") or 0)))
    (OUT / "judge.json").write_text(json.dumps({"model": model, "rows": summary}, ensure_ascii=False, indent=1))
    print("judge model:", model)
    for r in summary:
        print(f"{r['voice']:8} A native {r['A_native']} warm {r['A_warmth']} | B native {r['B_native']} clear {r['B_clarity']} | {r['A_gender']} | {r['A_notes'][:1]}")


if __name__ == "__main__":
    asyncio.run(main())
