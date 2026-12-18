#!/usr/bin/env bash
# run_worker.sh - one worker, one job at a time, a fresh agent for every job.
#
#   ./scripts/run_worker.sh w1 9401            # worker name, Chrome debug port
#   MAX_JOBS=5 AGENT=codex ./scripts/run_worker.sh w2 9402
#
# Why a fresh agent per job: a long-lived agent that fights one broken form carries that
# confusion into the next, and one hard form can eat the whole turn budget of a batch.
# One job per process also means a crash loses one job, not ten.
#
# AGENT picks the command that runs the brief (read from stdin):
#   claude (default)  claude -p --mcp-config "$MCP_CONFIG" --dangerously-skip-permissions
#   codex             codex exec -
#   custom            set AGENT_CMD to any command that reads the brief on stdin
#
# Your agent needs a browser tool. The tested setup is the chrome-devtools MCP pointed
# at a dedicated Chrome profile started with --remote-debugging-port=$PORT (see
# scripts/start_chrome.sh). One Chrome per worker.
set -u
WORKER="${1:-w1}"
PORT="${2:-9401}"
MAX_JOBS="${MAX_JOBS:-1000}"
TURNS="${TURNS:-200}"
AGENT="${AGENT:-claude}"
MCP_CONFIG="${MCP_CONFIG:-mcp_${WORKER}.json}"
DIR="${APPLY_DIR:-.}"
LOCK="$DIR/.apply/runner_${WORKER}.lock"

mkdir -p "$DIR/.apply/runs"
if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK")" 2>/dev/null; then
  echo "[$WORKER] already running (pid $(cat "$LOCK"))"; exit 0
fi
echo $$ > "$LOCK"
trap 'apply-agent --dir "$DIR" release --worker "$WORKER" >/dev/null 2>&1; rm -f "$LOCK"' EXIT

# Pause switch: create .apply/PAUSED and every worker stops before its next job.
n=0
while [ "$n" -lt "$MAX_JOBS" ]; do
  if [ -f "$DIR/.apply/PAUSED" ]; then echo "[$WORKER] paused"; break; fi
  BRIEF="$DIR/.apply/runs/${WORKER}_$(date +%y%m%d%H%M%S)_brief.txt"
  JOB=$(apply-agent --dir "$DIR" next --worker "$WORKER" --out "$BRIEF" 2>/dev/null) || {
    echo "[$WORKER] queue empty"; break; }
  n=$((n+1))
  echo "[$WORKER] #$n $(printf '%s' "$JOB" | python -c 'import sys,json;j=json.load(sys.stdin);print(j["company"],"|",j["role"])')"
  OUT="${BRIEF%_brief.txt}_out.txt"
  # Tell the brief which browser port is this worker's.
  printf '\nYOUR BROWSER: the Chrome on debug port %s. Never touch another port.\n' "$PORT" >> "$BRIEF"

  case "$AGENT" in
    claude) claude -p --mcp-config "$MCP_CONFIG" --strict-mcp-config \
              --dangerously-skip-permissions --max-turns "$TURNS" < "$BRIEF" > "$OUT" 2>&1 ;;
    codex)  codex exec - < "$BRIEF" > "$OUT" 2>&1 ;;
    custom) bash -c "$AGENT_CMD" < "$BRIEF" > "$OUT" 2>&1 ;;
    *) echo "unknown AGENT=$AGENT"; exit 2 ;;
  esac
  echo "[$WORKER] #$n agent exited ($?), output: $OUT"
  apply-agent --dir "$DIR" release --worker "$WORKER" >/dev/null 2>&1
done
echo "[$WORKER] done after $n job(s)"
