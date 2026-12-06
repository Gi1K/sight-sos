#!/usr/bin/env bash
# SIGHT SOS — Herdr 패널 배치 + 코딩 에이전트 8개 기동
#
# 저장소 루트의 Herdr 셸 패널에서 실행:
#   bash scripts/herdr_up.sh               # 패널 만들기 + 에이전트 기동 + 브리프 전송
#   bash scripts/herdr_up.sh --no-prompt   # 패널 만들기 + 에이전트 기동만 (12:30 권장)
#   bash scripts/herdr_up.sh --prompt-only # 이미 떠 있는 에이전트에 브리프만 전송 (13:00)
#
# 결과: 탭 core(lead | server / ws7), audio(ws1 | ws2 / ws3 | ws6), data(ws4 | ws5)
set -euo pipefail

[ "${HERDR_ENV:-}" = 1 ] || { echo "Herdr 패널 안에서 실행하세요 (HERDR_ENV=1 아님)"; exit 1; }
command -v jq >/dev/null || { echo "jq가 필요합니다"; exit 1; }

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-all}"

# ── 모델 (필요하면 바꾸기) ─────────────────────────────────────────────
OPUS="claude-opus-5-5"
FABLE="claude-fable-5-2"
ASTRA="gpt-6.2-astra"
SOL="gpt-6.2-sol"

# ── 권한 옵션 (본인이 정하기. 오늘 밤 한 번 실행해서 확인) ─────────────────
# Claude: acceptEdits는 파일 편집만 자동 승인하고 셸 명령은 물어본다 → 패널이 자주 blocked 될 수 있음.
#         다른 선택지: --permission-mode auto | bypassPermissions
CLAUDE_FLAGS=(--permission-mode acceptEdits)
# Codex(0.174): 비워 두면 ~/.codex/config.toml 설정을 그대로 쓴다.
#         예) 샌드박스 + 자동 검토: (-s workspace-write --approve-for-me)
#         예) 추론 강도 낮춰 속도 우선: (-c model_reasoning_effort="high")
CODEX_FLAGS=()

# 이름:브리프 파일
BRIEFS=(
  "lead:L-lead"
  "ws1:WS1-glasses"
  "ws2:WS2-bridge"
  "ws3:WS3-agora"
  "ws4:WS4-situation"
  "ws5:WS5-nav"
  "ws6:WS6-phone"
  "ws7:WS7-qa"
)

new_tab() { herdr tab create --cwd "$ROOT" --label "$1" --no-focus | jq -r '.result.root_pane.pane_id'; }
split()   { herdr pane split "$1" --direction "$2" --cwd "$ROOT" --no-focus | jq -r '.result.pane.pane_id'; }

start_claude() { # 이름 패널 모델
  herdr agent start "$1" --kind claude --pane "$2" --timeout 90000 -- --model "$3" ${CLAUDE_FLAGS[@]+"${CLAUDE_FLAGS[@]}"} >/dev/null \
    && echo "started $1 ($3)" || echo "!! $1 시작 확인 필요: herdr agent read $1"
}
start_codex() { # 이름 패널 모델
  herdr agent start "$1" --kind codex --pane "$2" --timeout 90000 -- -m "$3" ${CODEX_FLAGS[@]+"${CODEX_FLAGS[@]}"} >/dev/null \
    && echo "started $1 ($3)" || echo "!! $1 시작 확인 필요: herdr agent read $1"
}

layout_and_start() {
  # 탭 core: lead | server / ws7
  local core server qa a1 a2 a3 a4 d1 d2
  core=$(new_tab core);   server=$(split "$core" right); qa=$(split "$server" down)
  # 탭 audio: ws1 | ws2 / ws3 | ws6
  a1=$(new_tab audio);    a2=$(split "$a1" right); a3=$(split "$a1" down); a4=$(split "$a2" down)
  # 탭 data: ws4 | ws5
  d1=$(new_tab data);     d2=$(split "$d1" right)

  herdr pane rename "$server" server >/dev/null
  echo "server 패널: $server  (lead가 herdr pane run server ... 로 uvicorn 실행)"

  start_claude lead "$core" "$OPUS"
  start_codex  ws1  "$a1"   "$ASTRA"
  start_claude ws2  "$a2"   "$FABLE"
  start_claude ws3  "$a3"   "$OPUS"
  start_claude ws6  "$a4"   "$FABLE"
  start_codex  ws4  "$d1"   "$SOL"
  start_codex  ws5  "$d2"   "$SOL"
  start_codex  ws7  "$qa"   "$ASTRA"
}

send_briefs() {
  local pair name brief
  for pair in "${BRIEFS[@]}"; do
    name="${pair%%:*}"; brief="${pair#*:}"
    herdr agent prompt "$name" \
      "AGENTS.md, docs/00_START_HERE.md, docs/briefs/${brief}.md 순서로 읽고 브리프대로 시작해. 인터페이스는 docs/03_CONTRACTS.md가 기준이야. 시간표를 기다리지 말고 완료 기준을 통과하면 바로 다음 작업(docs/08_TASK_QUEUE.md의 내 레인)으로 넘어가. lead의 부트스트랩 알림 전에는 server/core가 없을 수 있으니 계약대로 가짜를 만들어 진행해." \
      >/dev/null && echo "prompted $name" || echo "!! $name 프롬프트 실패: herdr agent get $name"
  done
}

case "$MODE" in
  all)           layout_and_start; send_briefs ;;
  --no-prompt)   layout_and_start ;;
  --prompt-only) send_briefs ;;
  *) echo "사용법: bash scripts/herdr_up.sh [--no-prompt|--prompt-only]"; exit 2 ;;
esac

herdr agent list
