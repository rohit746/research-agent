#!/usr/bin/env bash
# One-time setup for the research agent. Safe to re-run.
# ./setup.sh --global also installs /research for every project (Claude Code and Codex).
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

if command -v docker >/dev/null && docker info >/dev/null 2>&1; then
  echo "→ Starting local SearXNG search engine (Docker, 127.0.0.1:8888)"
  tools/searxng.sh start
else
  echo "(optional) Install Docker or OrbStack, then run tools/searxng.sh start, for the most reliable search."
fi

echo "→ Smoke test"
tools/web.py fetch https://example.com --max-chars 200 --no-cache | head -5

command -v pdftotext >/dev/null || echo "(optional) brew install poppler   # pdftotext"
command -v yt-dlp    >/dev/null || echo "(optional) brew install yt-dlp    # video metadata"
command -v gh        >/dev/null || echo "(optional) brew install gh        # GitHub research"

if [[ "${1:-}" == "--global" ]]; then
  echo "→ Installing /research for every project (symlinks, so edits here apply everywhere)"
  root="$(pwd)"
  link() {  # link <target> <path>: create, or leave alone if it already points at us
    if [[ -L "$2" && "$(readlink "$2")" == "$1" ]]; then return; fi
    if [[ -e "$2" || -L "$2" ]]; then echo "   skipped $2 (already exists)"; return; fi
    mkdir -p "$(dirname "$2")" && ln -s "$1" "$2" && echo "   linked $2"
  }
  link "$root/.claude/skills/research"        "$HOME/.claude/skills/research"
  link "$root/.claude/agents/researcher.md"   "$HOME/.claude/agents/researcher.md"
  link "$root/.claude/agents/fact-checker.md" "$HOME/.claude/agents/fact-checker.md"
  [[ -d "$HOME/.codex" ]] && link "$root/.claude/skills/research" "$HOME/.codex/skills/research"
  echo
  echo "   MCP server for other agents (stdio):"
  echo "   $(command -v uv) run --quiet --script $root/tools/mcp_server.py"
fi

echo
echo "Ready. Start with:  claude   then   /research <your topic>"
