#!/usr/bin/env bash
# 자가진단 앱 스테이징: configuration.local.js를 configuration.js 자리에 넣고 검사한다.
#   bash prep/device_check/build.sh check     # aix check
#   bash prep/device_check/build.sh preview   # 브라우저 미리보기 (--dev)
#   bash prep/device_check/build.sh pack      # runtime/device-check.aix
#   bash prep/device_check/build.sh install   # 안경에 설치 (adb 연결 필요) + 실행
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
STAGE="$ROOT/runtime/device_check_stage"
[ -f "$HERE/configuration.local.js" ] || { echo "먼저: uv run python prep/device_check/make_config.py"; exit 1; }
rm -rf "$STAGE" && mkdir -p "$STAGE"
cp -R "$HERE/app.json" "$HERE/app.js" "$HERE/package.json" "$HERE/AGENTS.md" "$HERE/pages" "$STAGE/"
cp "$HERE/configuration.local.js" "$STAGE/configuration.js"
case "${1:-check}" in
  check)   aix check "$STAGE" ;;
  preview) aix preview "$STAGE" --dev ;;
  pack)    aix pack "$STAGE" -o "$ROOT/runtime/device-check.aix" && echo "→ runtime/device-check.aix" ;;
  install) aix install "$STAGE" && aix launch-page "$STAGE" pages/check/index ;;
  *) echo "check|preview|pack|install"; exit 1 ;;
esac
