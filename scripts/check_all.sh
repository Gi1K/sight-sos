#!/usr/bin/env bash
# 기본 점검에는 전화 발신이 없다. 개별 스모크 실패 후에도 나머지 결과를 모은다.
set -u
cd "$(dirname "$0")/.." || exit 1
passed=0
failed=0
skipped=0
results=()
check() {
  local name=$1 started=$SECONDS rc
  shift
  printf '\n[점검] %s\n' "$name"
  if "$@"; then
    results+=("PASS  $name · $((SECONDS - started))초")
    passed=$((passed + 1))
  else
    rc=$?
    results+=("FAIL  $name · 종료 코드 $rc · $((SECONDS - started))초")
    failed=$((failed + 1))
  fi
}
skip() {
  results+=("SKIP  $1 · $2")
  skipped=$((skipped + 1))
}

check pytest uv run --frozen pytest -q
for path in scripts/bridge_selftest.py scripts/smoke_agora.py scripts/smoke_vlm.py scripts/smoke_tmap.py; do
  if [[ -f "$path" ]]; then
    check "$path" uv run --frozen python "$path"
  else
    skip "$path" '아직 없음'
  fi
done
skip scripts/smoke_call.py '실통화 시작 신호 뒤 별도 진행'
printf '\n%s\n' '점검 결과'
printf '%s\n' "${results[@]}"
printf 'PASS %d / FAIL %d / SKIP %d\n' "$passed" "$failed" "$skipped"
[[ "$failed" -eq 0 ]]
