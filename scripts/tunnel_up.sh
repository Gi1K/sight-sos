#!/usr/bin/env bash
# SIGHT SOS — ngrok 고정 도메인으로 FastAPI(:8000)를 외부에 연다.
#
# 처음 한 번 (사람이 직접, 토큰은 ngrok 대시보드 "Your Authtoken"):
#   ngrok config add-authtoken <토큰>
# 실행 (Herdr의 별도 패널이나 터미널에서 켜 둔다, Ctrl+C로 종료):
#   bash scripts/tunnel_up.sh            # 포트 8000
#   NGROK_DOMAIN=xxx.ngrok-free.app bash scripts/tunnel_up.sh   # 대시보드 Domains의 고정 도메인 지정
#
# 하는 일: ngrok을 띄우고 공개 주소를 확인해 .env의 PUBLIC_BASE_URL을 그 주소로 바꾼다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${1:-8000}"
LOG="$ROOT/runtime/ngrok.log"
mkdir -p "$ROOT/runtime"

command -v ngrok >/dev/null || { echo "ngrok이 설치돼 있지 않습니다."; exit 1; }
if ! ngrok config check >/dev/null 2>&1; then
  echo "ngrok 인증 토큰이 없습니다. 먼저 직접 실행하세요:  ngrok config add-authtoken <대시보드 토큰>"
  exit 1
fi

if [ -n "${NGROK_DOMAIN:-}" ]; then
  ngrok http "$PORT" --url "https://${NGROK_DOMAIN#https://}" --log stdout --log-format logfmt > "$LOG" 2>&1 &
else
  # 무료 계정은 대시보드의 개발 도메인이 기본으로 붙는다 (확인 후 NGROK_DOMAIN으로 고정 권장)
  ngrok http "$PORT" --log stdout --log-format logfmt > "$LOG" 2>&1 &
fi
NGROK_PID=$!
trap 'kill $NGROK_PID 2>/dev/null || true' EXIT INT TERM

URL=""
for _ in $(seq 1 40); do
  URL=$(curl -s http://127.0.0.1:4040/api/tunnels 2>/dev/null \
        | python3 -c 'import json,sys
try:
    d=json.load(sys.stdin); print(next((t["public_url"] for t in d.get("tunnels",[]) if t.get("public_url","").startswith("https://")), ""))
except Exception: print("")' 2>/dev/null || true)
  [ -n "$URL" ] && break
  if ! kill -0 "$NGROK_PID" 2>/dev/null; then echo "ngrok이 종료됐습니다. 로그: $LOG"; tail -5 "$LOG"; exit 1; fi
  sleep 0.5
done
[ -n "$URL" ] || { echo "공개 주소를 확인하지 못했습니다. 로그: $LOG"; tail -5 "$LOG"; exit 1; }

echo "공개 주소: $URL"
if [ -f "$ROOT/.env" ]; then
  if grep -q '^PUBLIC_BASE_URL=' "$ROOT/.env"; then
    sed -i '' "s#^PUBLIC_BASE_URL=.*#PUBLIC_BASE_URL=${URL}#" "$ROOT/.env"
  else
    printf 'PUBLIC_BASE_URL=%s\n' "$URL" >> "$ROOT/.env"
  fi
  echo ".env의 PUBLIC_BASE_URL을 갱신했습니다. 서버를 재시작하세요."
else
  echo ".env가 없습니다. cp .env.example .env 후 PUBLIC_BASE_URL=${URL} 로 넣으세요."
fi
echo "레시피 서버(.env의 VOICE_TOOLS_PUBLIC_URL)와 안경 앱 backendURL도 같은 주소를 씁니다 (ws1)."
echo "확인: curl ${URL}/healthz"
wait "$NGROK_PID"
