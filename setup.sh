#!/usr/bin/env bash
# One-time setup for the research agent. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null || { echo "Missing: $1. $2"; exit 1; }; }
need claude "Install Claude Code: https://docs.claude.com/en/docs/claude-code"
need uv     "Install uv: curl -LsSf https://astral.sh/uv/install.sh | sh"
need node   "Install Node.js 20+ (e.g. brew install node)"

echo "→ Installing Python dependencies for tools/web.py"
uv run --script tools/web.py --help >/dev/null

echo "→ Installing headless Chromium for tools/web.py"
"$(uv python find --script tools/web.py)" -m playwright install chromium

echo "→ Installing browser for the Playwright MCP server"
npx -y @playwright/mcp@0.0.88 install-browser chrome-for-testing

echo "→ Smoke test"
tools/web.py fetch https://example.com --max-chars 200 --no-cache | head -5

command -v pdftotext >/dev/null || echo "(optional) brew install poppler   # pdftotext"
command -v yt-dlp    >/dev/null || echo "(optional) brew install yt-dlp    # video metadata"
command -v gh        >/dev/null || echo "(optional) brew install gh        # GitHub research"

echo
echo "Ready. Start with:  claude   then   /research <your topic>"
