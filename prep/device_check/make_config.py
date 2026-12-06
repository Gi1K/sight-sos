"""`.env`의 PUBLIC_BASE_URL·GLASSES_TOKEN으로 configuration.local.js를 만든다 (값은 출력하지 않는다).

  uv run python prep/device_check/make_config.py [--backend http://127.0.0.1:8000]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server.config import settings  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--backend", default=settings.PUBLIC_BASE_URL.rstrip("/"))
ap.add_argument("--preview", action="store_true", help="aix preview용: 카메라 단계 건너뜀 (웹 런타임은 카메라에서 멈출 수 있다)")
a = ap.parse_args()
out = Path(__file__).with_name("configuration.local.js")
out.write_text("// make_config.py가 생성 — git에 넣지 않는다\nexport default " +
               json.dumps({"backendURL": a.backend, "glassesToken": settings.GLASSES_TOKEN, "camera": not a.preview, "ws": not a.preview}, indent=2) + ";\n")
print(f"wrote {out.name} (backend={a.backend}, camera={not a.preview}, token={'set' if settings.GLASSES_TOKEN else 'EMPTY'})")
