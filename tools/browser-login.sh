#!/usr/bin/env bash
# Log in to a site once, for the research agents.
#
# The agents' Playwright browser runs headless with a persistent profile (.cache/browser-profile).
# This opens that same profile in a visible window: log in, then close the window. Later agent
# sessions reuse the cookies, still headless.
#
#   tools/browser-login.sh https://www.example.com/login
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE="$ROOT/.cache/browser-profile"
URL="${1:-about:blank}"

# Chromium locks a profile while a browser is using it, so an agent's browser must be closed first.
if pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1; then
  echo "An agent's browser is using the profile right now. Wait for it to finish (or end that session), then retry."
  exit 1
fi
mkdir -p "$PROFILE"
echo "Opening $URL. Log in, then close the window to save the session."
# Same Playwright build as the MCP server (.mcp.json), so the profile stays compatible.
exec npx -y -p @playwright/mcp@0.0.88 playwright open -b chromium --user-data-dir "$PROFILE" "$URL"
