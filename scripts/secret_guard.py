"""git pre-commit: 스테이징된 내용에 .env 비밀값이 들어 있으면 커밋을 막는다 (값은 출력하지 않는다).

설치: ln -sf ../../scripts/secret_guard.py .git/hooks/pre-commit  (scripts/git_sync.sh가 해 준다)
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILES = [".env", "glasses/examples/server/.env", "prep/agora.env"]
NOT_SECRET = {"PHONE_MODE", "GPS_MODE", "NAV_MODE", "GLASSES_AUDIO", "VLM_MODEL", "AGENT_LLM_MODEL", "DEMO_LANG",
              "AGENT_A_TTS_VOICE", "AGENT_B_TTS_VOICE", "MOCK_LAT", "MOCK_LNG", "MOCK_ACCURACY_M", "CALL_ALLOWLIST",
              "AGORA_AREA", "HOST", "PORT", "TMAP_SEARCH_OPTION", "EVIDENCE_ENABLED", "DEBUG_TONE"}


def secrets() -> dict[str, str]:
    out = {}
    for f in ENV_FILES:
        p = ROOT / f
        if not p.exists():
            continue
        for line in p.read_text().splitlines():
            m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.+?)\s*$", line)
            if not m or m.group(1) in NOT_SECRET:
                continue
            v = m.group(2).strip("'\"")
            if len(v) >= 12 and not v.startswith("http"):
                out[f"{f}:{m.group(1)}"] = v
    return out


def main() -> int:
    names = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"], cwd=ROOT,
                           capture_output=True, text=True).stdout.split("\n")
    sec = secrets()
    bad = []
    for name in filter(None, names):
        if re.search(r"(^|/)\.env($|\.)(?!example)|configuration\.local\.js$|\.aix$", name):
            bad.append((name, "secret-bearing file type"))
            continue
        blob = subprocess.run(["git", "show", f":{name}"], cwd=ROOT, capture_output=True).stdout.decode("utf-8", "ignore")
        for key, val in sec.items():
            if val in blob:
                bad.append((name, key))
        if re.search(r"sk-(proj-)?[A-Za-z0-9_-]{20,}", blob):
            bad.append((name, "openai-key-pattern"))
    if bad:
        print("커밋 차단 — 비밀값이 들어 있음 (값은 표시하지 않음):", file=sys.stderr)
        for name, key in bad:
            print(f"  {name}: {key}", file=sys.stderr)
        print("해당 파일을 git restore --staged <파일> 하고 비밀값은 .env에서만 읽으세요.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
