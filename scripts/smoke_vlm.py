"""Measure the live VLM with the repository's training-sign images."""

import argparse
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.config import ROOT, settings
from server.services.card import evidence_building_number
from server.services.vlm import REASONING_EFFORT, analyze_photo

EXPECTED_TEXT = {"cu": "대치메트로칸점", "seven": "메트로칸점", "covered": None}
EXPECTED_NUMBERS = {"addr": "10", "addr_oblique": "10", "addr_number_hidden": None}
ADDRESS_LABELS = ("테헤란로88길", "teheran-ro88-gil")


def _photo(name: str) -> Path:
    directory = ROOT / "data" / "photos"
    jpg = directory / f"{name}.jpg"
    return jpg if jpg.is_file() else directory / f"sign_{name}.png"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=REASONING_EFFORT, default=settings.VLM_MODEL)
    parser.add_argument("--evidence", action="store_true", help="also check the visible and obscured address signs")
    parser.add_argument("--save", action="store_true", help="save parsed observations in data/fixtures")
    args = parser.parse_args()
    if not settings.OPENAI_API_KEY:
        parser.exit(1, "OPENAI_API_KEY is missing from the server settings.\n")
    settings.VLM_MODEL = args.model

    print(f"{args.model}\n{'image':18} {'readable':8} {'latency':>8}  summary")
    passed = True
    cases = dict(EXPECTED_TEXT)
    if args.evidence:
        cases.update(dict.fromkeys(EXPECTED_NUMBERS, "테헤란로88길"))
    for name, expected in cases.items():
        path = _photo(name)
        evidence = name in EXPECTED_NUMBERS
        purpose = "evidence" if evidence else "initial"
        observed = await analyze_photo(str(path), name, path.stat().st_mtime_ns // 1_000_000, "fixture", purpose)
        texts = [item.text.replace(" ", "") for item in observed.texts if item.confidence != "low"]
        found = expected is None or any(expected in text for text in texts)
        result = observed.summary
        if evidence:
            number = evidence_building_number(observed)
            expected_number = EXPECTED_NUMBERS[name]
            numbers = {text for text in texts if re.fullmatch(r"[0-9]+(?:-[0-9]+)?", text)}
            expected_tokens = {expected_number} if expected_number else set()
            road_found = any(label in text.casefold() for label in ADDRESS_LABELS for text in texts)
            found = road_found and number == expected_number and numbers == expected_tokens
            result += f"  [building number: {number or '-'}]"
        case_passed = observed.readable == (expected is not None) and observed.summary != "판독 실패" and found
        if not case_passed:
            result += f"  [FAIL OCR: {[(item.text, item.confidence) for item in observed.texts]}]"
        print(f"{name:18} {str(observed.readable):8} {observed.latency_ms:>6}ms  {result}")
        passed = passed and case_passed
        if args.save:
            target = ROOT / "data" / "fixtures" / f"vlm_{args.model}_{name}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(observed.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
