# Research agent

A deep-research setup for Claude Code. It runs on a Claude Pro subscription, so no API key is needed. Give it any topic and it:

1. scopes the question and maps the territory,
2. splits it into sub-questions and runs **parallel researcher agents** that search several engines, read sources **in full** (HTML, PDFs, papers, YouTube transcripts, Reddit and HN threads, JavaScript-heavy sites) and follow citations back to primary sources,
3. looks for gaps and contradictions and runs a second targeted wave,
4. has a **fact-checker agent** re-verify every load-bearing claim,
5. writes a cited report with confidence levels, disagreements and open questions.

## Setup

```bash
./setup.sh      # installs Python deps (via uv) and the headless browsers; safe to re-run
claude          # start Claude Code in this folder, logged in with your Pro account
```

The first time, Claude Code asks you to trust the folder and approve the `playwright` MCP server.

## Use it from every project (T3 Code, Claude Code, Codex)

The toolkit is also an **MCP server**, [`tools/mcp_server.py`](tools/mcp_server.py), so any agent in any project gets the same full-text research tools:

| tool | |
|---|---|
| `web_search` | multi-engine search with news and time filters; falls back to Bing in a headless browser when engines rate-limit |
| `web_fetch` / `web_fetch_many` | read pages in full (HTML, PDF, arXiv, YouTube, Reddit, HN, JS apps, Wayback fallback) |
| `web_crawl` | crawl a docs site or section |
| `papers_search` / `discussions_search` | OpenAlex + arXiv / Hacker News + Reddit |
| `find_passages` | most relevant passages across saved pages, with `file:line` |
| `check_citations` | verify every `"quote" [S#]` appears in its cited source |
| `research_workspace` / `research_library` | create or reuse a run folder, and list past reports, in the central library `research/` |

Register it with any MCP client as a stdio server:

```
command: uv
args:    run --quiet --script /path/to/research-agent/tools/mcp_server.py
```

In T3 Code it is registered environment-wide as `research`, so every thread in every project has it, Claude or Codex.

`./setup.sh --global` symlinks the `/research` skill into `~/.claude/skills` and `~/.codex/skills`, and the `researcher` and `fact-checker` agents into `~/.claude/agents`. You can then type `/research <topic>` in any project. Agents without subagent support work through the sub-questions one at a time. Every report lands in this repo's `research/` folder, wherever it was started.

## Use

```
/research is nuclear fusion going to be commercially viable by 2040?
/research best mechanical keyboard for programming under $150 --depth quick
/research the history and current state of CRISPR gene therapy --depth deep
/scrape https://news.ycombinator.com/jobs  company, role, location, link  as csv
```

Then keep talking: "dig deeper into the cost section", "compare with X" or "turn this into a one-page brief". Follow-ups reuse the same workspace.

| depth | what happens | use for |
|---|---|---|
| `quick` | one agent, about 6-10 sources, spot-checked | factual questions, quick comparisons |
| `standard` (default) | 3-5 parallel researchers, fact-check pass | most topics |
| `deep` | 5-8 researchers, second wave, 15-25 claims verified | decisions that matter, complex fields |

Output goes to `research/<date>-<topic>/report.md`, with the plan, each researcher's notes, the verification table and the raw sources next to it.

## What's in here

```
CLAUDE.md                         research standards every session follows
.claude/skills/research/          /research workflow + per-domain source playbooks
.claude/skills/scrape/            /scrape structured-data extraction
.claude/agents/researcher.md      parallel sub-question investigator (Sonnet)
.claude/agents/fact-checker.md    claim verifier (Sonnet)
.claude/settings.json             pre-approved permissions for the research tools
.mcp.json                         Playwright browser for clicking, scrolling and logins
tools/web.py                      the scraping toolkit (below)
tools/mcp_server.py               the same toolkit as an MCP server for any agent
```

### `tools/web.py`

A self-contained script (`uv` installs its dependencies on first run). You can use it directly too:

```bash
tools/web.py search "query" -n 10 [--news] [--time d|w|m|y]   # several engines, no API key
tools/web.py fetch URL [--offset N] [--links] [--browser]      # one page as full clean Markdown
tools/web.py multi URL1 URL2 ... --out DIR                     # parallel fetch → one .md per page
tools/web.py crawl URL --out DIR --max 25 --depth 2            # crawl a docs site or section
tools/web.py find "question" DIR|FILE|URL ...                  # most relevant passages (BM25) with file:line
tools/web.py check WORKSPACE|NOTES.md|REPORT.md                # verify every "quote" [S#] against its source
tools/web.py papers "query" --since 2023                       # OpenAlex + arXiv, with citation counts
tools/web.py discuss "query"                                   # Hacker News + Reddit threads
```

How `search` works: it queries a local **SearXNG** first (`tools/searxng.sh start`; Docker; Google, Bing, Yahoo and Mojeek at once, with blocked engines paused automatically). If that is down, it falls back to DuckDuckGo, then Bing rendered in headless Chromium, then other engines. Results are cached for a day and shared by every researcher. A cross-process rate limiter spaces out queries so parallel researchers don't get blocked.

**Evidence you can check.** Researchers back every finding with verbatim quotes, `"exact words" [S2]`. `check` then confirms each quote really appears in the cited source (exact, close or NOT FOUND) with no model calls. On an earlier test report it caught a quote cited to the wrong page and a "quote" that was really a paraphrase. A report isn't finished until it has zero NOT FOUND quotes. `find` ranks passages across saved pages, so agents read the relevant 1-2k characters instead of 100k-character pages, which saves a lot of Pro usage.

How `fetch` gets content:

1. Site-specific handlers for YouTube (transcript), Reddit (post and comment tree via JSON), HN (full comment tree), arXiv (abstract page → PDF) and GitHub blob pages (→ raw file).
2. HTTP with a real Chrome TLS fingerprint (`curl_cffi`), which gets past most basic bot filters. PDFs are extracted with PyMuPDF and HTML with trafilatura, keeping tables.
3. If the result looks like a JavaScript app shell or a block page, it renders the page in headless Chromium with scrolling to trigger lazy loading.
4. If the page is still blocked, it uses the latest Internet Archive snapshot, labelled with its date.
5. Otherwise it reports `BLOCKED`, and the agent switches to the interactive Playwright browser.

Pages are cached in `.cache/web` for 3 days.

## Limits

- **Pro usage limits.** Deep runs with many parallel agents use a lot of your allowance. Researchers run on Sonnet to stretch it. If you have Max, change `model: sonnet` to `model: opus` in `.claude/agents/*.md` for even better results.
- **Hard bot walls.** Cloudflare "Just a moment" pages (npm, some news sites) block every headless scraper. The agent falls back to archives, alternative sources or the visible Playwright browser.
- **Paywalls and logins.** The Playwright browser keeps a persistent profile in `.cache/browser-profile`. Ask Claude to open a site, log in yourself once in the window, and later sessions reuse it.
- **Third-party services.** The fallback sends page URLs (never your data) to the Internet Archive, and searches go to public search engines.

## Optional upgrades

These need API keys, which most offer on a free tier. Add them to `.mcp.json` if you want more:
- **Exa**, **Tavily** or **Brave Search** MCP for higher-quality search APIs.
- **Firecrawl** MCP for managed scraping of hard-to-scrape sites.
