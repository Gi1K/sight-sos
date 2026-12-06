#!/usr/bin/env bash
# 기본 점검에는 전화 발신이 없다. 개별 스모크 실패 후에도 나머지 결과를 모은다.
set -u
cd "$(dirname "$0")/.." || exit 1
passed=0
failed=0
skipped=0
results=()
check() {
  local name=$1
  shift
  if "$@"; then
    results+=("PASS  $name")
    passed=$((passed + 1))
  else
    results+=("FAIL  $name")
    failed=$((failed + 1))
  fi
}
skip() {
  results+=("SKIP  $1 · $2")
  skipped=$((skipped + 1))
}

check pytest uv run pytest
for path in scripts/bridge_selftest.py scripts/smoke_agora.py scripts/smoke_vlm.py scripts/smoke_tmap.py; do
  if [[ -f "$path" ]]; then
    check "$path" uv run python "$path"
  else
    skip "$path" '아직 없음'
  fi
done
skip scripts/smoke_call.py '실제 발신은 동의 후 별도 실행'
printf '\n%s\n' '점검 결과'
printf '%s\n' "${results[@]}"
printf 'PASS %d / FAIL %d / SKIP %d\n' "$passed" "$failed" "$skipped"
[[ "$failed" -eq 0 ]]
