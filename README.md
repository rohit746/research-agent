<div align="center">

# Research Agent

**Deep, multi-agent research with evidence you can check.**

Give it any question. Parallel agents examine the original sources, a fact-checker reviews the key claims, and code verifies every quotation against the page it cites.

![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/deps-uv-DE5FE9?logo=uv&logoColor=white)
![Claude Code](https://img.shields.io/badge/runs%20in-Claude%20Code-D97757)
![MCP](https://img.shields.io/badge/MCP-server-000000)
![SearXNG](https://img.shields.io/badge/search-SearXNG-3050FF)
![No API keys](https://img.shields.io/badge/API%20keys-none%20required-2EA44F)
![License: MIT](https://img.shields.io/badge/license-MIT-yellow)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Evidence checks](#evidence-you-can-check) · [Toolkit](#the-toolkit) · [Use it everywhere](#use-it-from-every-project)

</div>

---

## Highlights

| | |
|---|---|
| **Plans before it searches** | The lead agent maps the topic and splits it into sub-questions. These always include the current state, the critical view and the hard data. |
| **Parallel researchers** | 3 to 8 agents work at the same time. Each one reads original sources and follows citations upstream to the study, filing or official document. |
| **Full-text scraping** | HTML, PDFs, arXiv, YouTube transcripts, Reddit and Hacker News threads, and JavaScript apps. Bot walls fall back to a headless browser and then to the Internet Archive. |
| **Search without keys** | A local SearXNG queries Google, Bing, Yahoo and Mojeek at once. A shared cache and a cross-process rate limiter keep parallel agents from getting blocked. |
| **Quotes checked by code** | Every `"quote" [S2]` must appear in the saved source. A deterministic check finds misquotes and wrong citations with no model calls. |
| **Independent fact-check** | A fact-checker agent reviews each load-bearing claim and records a verdict: Verified, Limited, Disputed or Drop. |
| **Readable reports** | Reports use STE80, about 80% of the way to ASD-STE100 Simplified Technical English. A style check enforces it. |
| **Runs on a subscription** | It works inside Claude Code with a Claude Pro or Max plan. You do not need an API key. |

## Quick start

```bash
git clone https://github.com/rohit746/research-agent.git
cd research-agent
./setup.sh        # Python deps (uv), headless browsers, local SearXNG (Docker)
claude            # start Claude Code in this folder
```

Then ask a question:

```text
/research is nuclear fusion going to be commercially viable by 2040?
/research best mechanical keyboard for programming under $150 --depth quick
/research the history and current state of CRISPR gene therapy --depth deep
/scrape https://news.ycombinator.com/jobs  company, role, location, link  as csv
```

Then ask follow-up questions, such as "dig deeper into the cost section" or "compare it with X". Follow-ups use the same workspace.

> [!NOTE]
> **Requirements:** [Claude Code](https://docs.claude.com/en/docs/claude-code), [uv](https://docs.astral.sh/uv/) and Node.js 20+. Docker (or OrbStack) is optional, for the local SearXNG search engine. The first time, Claude Code asks you to trust the folder and approve the `playwright` MCP server.

## How it works

```mermaid
flowchart LR
    Q([Your question]) --> S[Scope and recon<br/><i>lead agent</i>]
    S --> P[Plan<br/>sub-questions]
    P --> R1[Researcher 1]
    P --> R2[Researcher 2]
    P --> R3[Researcher N]
    R1 & R2 & R3 --> G{Gaps or<br/>conflicts?}
    G -- yes --> W[Second wave<br/>targeted researchers] --> F
    G -- no --> F[Fact-checker<br/>verdict per claim]
    F --> D[Draft report<br/>STE80]
    D --> C[Code checks<br/>quotes · links · style]
    C --> OUT([report.md])
```

| Depth | What happens | Use it for |
|---|---|---|
| `quick` | One agent, about 6 to 10 sources, spot-checked | Factual questions and quick comparisons |
| `standard` *(default)* | 3 to 5 parallel researchers and a fact-check pass | Most topics |
| `deep` | 5 to 8 researchers, a second wave, 15 to 25 reviewed claims | Decisions that matter and complex fields |

Each run gets its own workspace:

```text
research/2026-12-21-glp1-long-term-weight-loss/
├── plan.md             brief, assumptions, sub-questions
├── notes/NN-*.md       one findings file per researcher, with verbatim evidence
├── sources/            every fetched page, saved as Markdown
├── verification.md     claim IDs, verdicts, origins and challenges
├── citation-check.md   automated quote and link audit
└── report.md           the final report
```

### What a standard run looks like

A test run on GLP-1 weight-loss drugs took about 20 minutes:

- 5 researchers ran in parallel. The lead agent added a fifth after it found a gap.
- They saved about 117 pages. The report cites 76 of them, mostly trials, FDA notices, drug labels and WHO guidance.
- **175 of 175** quotations matched their saved sources word for word.
- The fact-checker reviewed 17 claims and corrected one. A BMJ figure applied to all weight-loss drugs, but the draft applied it to semaglutide and tirzepatide only.

## Evidence you can check

The report must pass four checks before delivery. Three of them use code, not a model.

**1. Quotations.** Researchers back every finding with a verbatim quote and a tag: `"exact words" [S2]`. `check_citations` confirms that each quote appears in the saved page it cites. Only exact matches count, after it normalizes whitespace, typography and bold markup.

**2. Claim review.** The fact-checker records a verdict for each important claim in `verification.md`. Strict mode links each key finding in the report to its review row and evidence URLs.

**3. Figures.** Most report errors start when notes become prose: a figure is rounded wrongly, moved to the wrong source, or calculated and never logged. Strict mode checks each figure in the report prose against the sources cited on that line. A figure that is not there must be labelled *(derived)* and logged in `verification.md`.

**4. Style.** `check_style` measures the prose against ASD-STE100 rules. The agent rewrites the flagged sentences without a change to any fact, number or quotation.

<details>
<summary><b>Evidence format and strict audit</b></summary>

Use `"verbatim text" [S1]` in notes and numbered tags in the report. The first tag after each quote identifies its source. Put the source list last, under `## Sources`, with one tag and URL on each line. Omissions must keep the fragments in order.

For a workspace with a report, strict mode also checks markers against the six-column table in `verification.md`. It also flags each figure in report prose (decimals, percentages, multiples and numbers of 10 or more) that no source cited on its line contains. Tables inherit the citations in their header row. Figures under `## Methodology`, rounding (77% for 76.8%) and calculations recorded in `verification.md` pass. Keep each key finding on one line, with a quote, tags for all reviewed evidence URLs and a marker. Use the same URLs in both files, even after you renumber sources.

```markdown
| ID | Reviewed claim | Verdict | Original evidence | Challenge | Evidence URLs |
|---|---|---|---|---|---|
| C1 | The pilot lasted four weeks | Limited | Pilot log, p. 2 | No follow-up | https://example.org/log |
```

```markdown
## Key findings
1. Limited evidence. The pilot lasted "four weeks" [3]. Longer-term effects remain unknown. <!-- C1 -->

## Sources
[3] Pilot log. https://example.org/log
```

Use `Verified`, `Limited`, `Disputed` or `Drop`. Label Limited and Disputed findings explicitly. Keep dropped IDs out of the report.

```bash
tools/web.py check WORKSPACE --strict     # exits 1 on review issues and writes citation-check.md
```

Strict checks use saved pages only. A later network response cannot silently replace missing evidence. A pass shows that the text matches and the links resolve. You must still judge context, source independence, arithmetic and meaning.

</details>

<details>
<summary><b>STE80 rules</b></summary>

[ASD-STE100](https://www.asd-ste100.org/) is the controlled language for aerospace maintenance manuals. STE80 keeps its structural rules and leaves out its approved-word dictionary, because research needs domain words:

- Descriptive sentences have 25 words or fewer (rule 6.3). Instructions have 20 or fewer (rule 5.1).
- Each paragraph has one topic and six sentences or fewer (rules 6.5, 6.6).
- Use the active voice and simple verbs. Do not use semicolons or contractions.
- Verbatim quotations are exempt.

Use `--style strict` for the full rule set or `--style plain` to turn it off. The full guide is in [`writing-style.md`](.claude/skills/research/writing-style.md).

</details>

## The toolkit

Everything is in [`tools/web.py`](tools/web.py), a self-contained script. `uv` installs its dependencies on the first run. The agents use it, and you can too:

```bash
tools/web.py search 'query' -n 10 [--news] [--time d|w|m|y]      # multi-engine search, no API key
tools/web.py fetch 'URL' [--find 'question'] [--offset N]         # one page as clean Markdown
tools/web.py multi 'URL1' 'URL2' --out DIR [--find 'q'] [--no-cache]  # parallel fetch, one .md per page
tools/web.py crawl 'URL' --out DIR --max 25 --depth 2             # crawl a docs site or section
tools/web.py find 'question' DIR [--max-per-source 2]             # best passages (BM25), with file:line
tools/web.py papers 'query' --since 2023                          # OpenAlex + arXiv, with citation counts
tools/web.py discuss 'query'                                      # Hacker News + Reddit threads
tools/web.py check WORKSPACE [--strict]                           # verify quotes and review links
tools/web.py style REPORT.md [--level strict]                     # ASD-STE100 style check
```

<details>
<summary><b>How fetch gets past bot walls</b></summary>

1. **Site handlers.** YouTube gives a transcript and Reddit gives the post with its comment tree. Hacker News gives the full thread. arXiv goes to the PDF, and GitHub blobs go to the raw file. PubMed and PubMed Central come from the official NCBI API, with full text where the publisher permits it, plus retraction notices.
2. **Real browser fingerprint.** HTTP requests use a Chrome TLS fingerprint (`curl_cffi`). PyMuPDF extracts PDFs, and trafilatura extracts HTML with its tables.
3. **Headless Chromium.** A JavaScript shell or a block page gets a real render. The browser scrolls to load lazy content.
4. **Internet Archive.** A page that is still blocked comes from the latest Wayback snapshot, labelled with its date.
5. **Interactive browser.** If all of that fails, the result says `BLOCKED`, and the agent uses the Playwright browser.

Pages stay in `.cache/web` for 3 days. Use `--no-cache` for time-sensitive pages.

</details>

<details>
<summary><b>How search stays reliable</b></summary>

Free search engines block heavy traffic, and parallel researchers make a lot of it. Search uses this order:

1. A **local SearXNG** in Docker (`tools/searxng.sh start`). It queries several engines at once and pauses any engine that blocks it.
2. DuckDuckGo's HTML endpoint.
3. Bing, rendered in headless Chromium.
4. Other engines, through `ddgs`.

The toolkit removes dead links and enforces `site:` filters, because engines often ignore them.

All researchers share one search cache for a day. A cross-process rate limiter spaces out the queries.

</details>

<details>
<summary><b>Reading long pages</b></summary>

The toolkit marks pages over 12,000 characters as **LONG**. Agents read them with `find`, which returns the most relevant passages with `file:line`. A hook blocks a full read of a long saved page and gives the `find` command to use. This saves context and subscription usage.

</details>

## Use it from every project

The toolkit is also an **MCP server**, [`tools/mcp_server.py`](tools/mcp_server.py). Any agent in any project gets the same tools:

| Tool | What it does |
|---|---|
| `web_search` | Multi-engine search with news and time filters |
| `web_fetch` · `web_fetch_many` | Read pages in full, or only the passages that answer a `question` |
| `web_crawl` | Crawl a docs site or section |
| `papers_search` · `discussions_search` | OpenAlex and arXiv · Hacker News and Reddit |
| `find_passages` | The most relevant passages across saved pages |
| `check_citations` · `check_style` | Quote and review audit · ASD-STE100 style check |
| `research_workspace` · `research_library` | Create a run folder · list past reports |

Register it with any MCP client as a stdio server:

```text
command: uv
args:    run --quiet --script /path/to/research-agent/tools/mcp_server.py
```

`./setup.sh --global` links the `/research` skill into `~/.claude/skills` and `~/.codex/skills`. It also links the `researcher` and `fact-checker` agents into `~/.claude/agents`. You can then type `/research <topic>` in any project. Every report goes to this repository's `research/` folder.

## Project layout

```text
CLAUDE.md                          research standards for every session
.claude/
├── skills/research/               /research workflow, source playbooks, STE80 guide
├── skills/scrape/                 /scrape structured-data extraction
├── agents/researcher.md           sub-question investigator (Sonnet)
├── agents/fact-checker.md         claim reviewer (Sonnet)
└── settings.json                  pre-approved permissions and the read guard hook
.mcp.json                          headless Playwright browser
searxng/settings.yml               local meta-search configuration
tools/
├── web.py                         search, fetch, crawl, papers, find, check, style
├── evidence.py                    passage ranking and citation audit
├── ncbi.py                        PubMed and PubMed Central records as Markdown
├── style.py                       ASD-STE100 style check
├── mcp_server.py                  the toolkit as an MCP server
├── searxng.sh                     start or stop the local search engine
├── browser-login.sh               log in to a site once for the agents
└── hooks/read_guard.py            steer long-page reads to passage retrieval
tests/                             offline regression tests
```

## Tests

The tests use synthetic sources. Only the first dependency install needs a network.

```bash
uv run --script tests/test_research.py   # fetching, passages, evidence audit
uv run --script tests/test_style.py      # ASD-STE100 style check
```

## Limits

- **Usage.** Parallel agents use a lot of a Pro plan's allowance. A standard run is a large part of one usage window. Researchers run on Sonnet to make it last longer. With a Max plan, set `model: opus` in `.claude/agents/*.md`.
- **Hard bot walls.** Cloudflare "Just a moment" pages block every headless scraper. The agent then uses archives, other sources or the Playwright browser.
- **Paywalls and logins.** The agents' browser runs headless with a persistent profile. Run `tools/browser-login.sh <url>`, log in once in the window, and close it. Later sessions reuse that login.
- **Third parties.** The archive fallback sends page URLs to the Internet Archive. Searches go to public search engines. Your files and reports stay local.

## Optional upgrades

These services need API keys, and most have a free tier. Add them to `.mcp.json`:

- **Exa**, **Tavily** or **Brave Search** for search APIs of higher quality.
- **Firecrawl**, a managed service that scrapes difficult sites.

Paper search uses OpenAlex. Searches without a key share a small daily quota for your IP address, about 100 searches. For more, get a [free key](https://openalex.org/settings/api) and set `OPENALEX_API_KEY` in your environment.

## License

This project uses the [MIT License](LICENSE).
