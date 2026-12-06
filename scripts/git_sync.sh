#!/usr/bin/env bash
# GitHub 자동 업로드 — 에이전트는 커밋만, push는 이 패널만 한다 (동시 push 충돌 방지).
#   bash scripts/git_sync.sh            # 2분마다
#   INTERVAL=60 bash scripts/git_sync.sh
# 커밋 때는 .git/hooks/pre-commit(scripts/secret_guard.py)이 .env 비밀값을 막는다.
set -uo pipefail
cd "$(dirname "$0")/.."
printf '#!/bin/sh\nexec python3 "$(git rev-parse --show-toplevel)/scripts/secret_guard.py"\n' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
echo "git-sync: $(git remote get-url origin) main, ${INTERVAL:-120}초마다"
while true; do
  git fetch -q origin main 2>/dev/null
  ahead=$(git rev-list --count origin/main..main 2>/dev/null || echo 0)
  behind=$(git rev-list --count main..origin/main 2>/dev/null || echo 0)
  if [ "$behind" -gt 0 ]; then
    echo "$(date +%H:%M:%S) !! GitHub에 이 컴퓨터에 없는 커밋 ${behind}개 — 자동 push 멈춤. lead가 확인할 것"
  elif [ "$ahead" -gt 0 ]; then
    if git push -q origin main 2>/dev/null; then echo "$(date +%H:%M:%S) pushed ${ahead}: $(git log -1 --format=%s | cut -c1-60)"
    else echo "$(date +%H:%M:%S) !! push 실패"; fi
  fi
  sleep "${INTERVAL:-120}"
done
