"""Run the recipe with SIGHT SOS settings or write its private device configuration."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from server.config import settings

if not settings.GLASSES_TOKEN or not settings.PUBLIC_BASE_URL:
    raise SystemExit("Set GLASSES_TOKEN and PUBLIC_BASE_URL in the project .env.")

if sys.argv[1] == "server":
    os.chdir(ROOT / "glasses")
    environment = {
        **os.environ,
        "AGORA_AGENT_PROFILE": "sight-sos",
        "AGORA_APP_ID": settings.AGORA_APP_ID,
        "AGORA_APP_CERTIFICATE": settings.AGORA_APP_CERTIFICATE,
        "BACKEND_API_TOKEN": settings.GLASSES_TOKEN,
        "VOICE_TOOLS_PUBLIC_URL": settings.PUBLIC_BASE_URL,
        "GLASSES_AUDIO": settings.GLASSES_AUDIO,
    }
    os.execvpe("node", ["node", "--env-file-if-exists=examples/server/.env", "examples/server/main.js"], environment)
elif sys.argv[1] == "control-smoke":
    os.chdir(ROOT / "glasses")
    os.execvpe("node", ["node", "tests/live-control.mjs"], {**os.environ, "GLASSES_TOKEN": settings.GLASSES_TOKEN})
elif sys.argv[1] == "pack":
    target = Path(sys.argv[2])
    config = {
        "backendURL": settings.PUBLIC_BASE_URL.rstrip("/"),
        "glassesToken": settings.GLASSES_TOKEN,
        "provider": "sight-sos",  # 화면 문구: 한국어 SIGHT SOS (copy.js getCallCopy)
        "microphoneMode": "full-duplex",
        "cameraCapture": "ink-camera",
        "localTools": True,
    }
    target.write_text("const config = " + json.dumps(config) + ";\n"
                      "export default { ...config, authorization: () => 'Bearer ' + config.glassesToken };\n")
else:
    raise SystemExit("Expected server, pack, or control-smoke.")
