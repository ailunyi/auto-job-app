#!/usr/bin/env bash
# start_chrome.sh - a dedicated Chrome for one worker, with remote debugging on.
#
#   ./scripts/start_chrome.sh 9401
#
# Each worker gets its own profile folder, so its job-site logins stay separate from
# your everyday browser. Sign in to job sites INSIDE this window when a worker reports
# BLOCKED-CAPTCHA or BLOCKED-EXISTING-ACCOUNT: the worker reuses that session.
set -eu
PORT="${1:-9401}"
PROFILE_DIR="${CHROME_PROFILE_ROOT:-$HOME/.apply-agent/chrome}/$PORT"
mkdir -p "$PROFILE_DIR"

for c in "${CHROME:-}" \
         "/c/Program Files/Google/Chrome/Application/chrome.exe" \
         "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
         "$(command -v google-chrome 2>/dev/null || true)" \
         "$(command -v chromium 2>/dev/null || true)"; do
  if [ -n "$c" ] && [ -x "$c" ]; then CHROME_BIN="$c"; break; fi
done
: "${CHROME_BIN:?Chrome not found - set CHROME=/path/to/chrome}"

if curl -s "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
  echo "Chrome already listening on $PORT"; exit 0
fi
"$CHROME_BIN" --remote-debugging-port="$PORT" --user-data-dir="$PROFILE_DIR" \
  --no-first-run --no-default-browser-check about:blank >/dev/null 2>&1 &
echo "Chrome for port $PORT started (profile: $PROFILE_DIR)"
