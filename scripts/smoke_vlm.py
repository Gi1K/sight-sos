"""Measure the live VLM with the repository's training-sign images."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.config import ROOT, settings
from server.services.vlm import REASONING_EFFORT, analyze_photo

EXPECTED_TEXT = {"cu": "대치메트로칸점", "seven": "메트로칸점", "covered": None}


def _photo(name: str) -> Path:
    directory = ROOT / "data" / "photos"
    jpg = directory / f"{name}.jpg"
    return jpg if jpg.is_file() else directory / f"sign_{name}.png"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=REASONING_EFFORT, default=settings.VLM_MODEL)
    parser.add_argument("--evidence", action="store_true", help="also verify the building number on the address sign")
    parser.add_argument("--save", action="store_true", help="save parsed observations in data/fixtures")
    args = parser.parse_args()
    if not settings.OPENAI_API_KEY:
        parser.exit(1, "OPENAI_API_KEY is missing from the server settings.\n")
    settings.VLM_MODEL = args.model

    print(f"{args.model}\n{'image':10} {'readable':8} {'latency':>8}  summary")
    passed = True
    cases = dict(EXPECTED_TEXT)
    if args.evidence:
        cases["addr"] = "10"
    for name, expected in cases.items():
        path = _photo(name)
        purpose = "evidence" if name == "addr" else "initial"
        observed = await analyze_photo(str(path), name, path.stat().st_mtime_ns // 1_000_000, "fixture", purpose)
        print(f"{name:10} {str(observed.readable):8} {observed.latency_ms:>6}ms  {observed.summary}")
        texts = [item.text.replace(" ", "") for item in observed.texts if item.confidence != "low"]
        if name == "addr":
            found = expected in texts
        else:
            found = expected is None or any(expected in text for text in texts)
        passed = passed and observed.readable == (expected is not None) and observed.summary != "판독 실패" and found
        if args.save:
            target = ROOT / "data" / "fixtures" / f"vlm_{args.model}_{name}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(observed.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
