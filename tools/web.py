#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = [
#   "curl_cffi>=0.17",
#   "trafilatura>=2.4",
#   "ddgs>=9.16",
#   "pymupdf>=1.26",
#   "playwright>=1.55",
#   "youtube-transcript-api>=1.2",
#   "rapidfuzz>=3.10",
# ]
# ///
"""Web research toolkit: search, fetch full page text, crawl, papers, discussions.

Every command prints LLM-friendly Markdown to stdout. Fetched pages are cached
under .cache/web so repeated reads are free.

  web.py search "query" [-n 10] [--news] [--time d|w|m|y]
  web.py fetch URL [--find "question"] [--browser] [--max-chars 40000] [--offset 0] [--links]
  web.py multi URL [URL ...] --out DIR [--find "question"]  # parallel fetch, one .md per page
  web.py crawl URL [--max 25] [--depth 2] [--match SUBSTR] --out DIR
  web.py papers "query" [-n 10] [--since 2022]    # OpenAlex + arXiv
  web.py discuss "query" [-n 10]                  # Hacker News + Reddit threads
  web.py find "question" DIR|FILE|URL ... [-k 8] [--max-per-source N]  # rank passages
  web.py check WORKSPACE|NOTES.md|REPORT.md [--strict]  # check quotes and reviewed claims
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import html as html_lib
import json
import os
import re
import sys
import threading
import time
import warnings
import urllib.parse as up
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "web"
CACHE_TTL = 60 * 60 * 24 * 3  # 3 days
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)
MIN_GOOD_CHARS = 600  # below this, an HTTP extraction is probably a JS shell or a block page
BLOCK_MARKERS = (
    "enable javascript",
    "checking your browser",
    "just a moment",
    "access denied",
    "are you a robot",
    "verify you are human",
    "captcha",
    "please turn javascript on",
    "security verification",
    "attention required",
    "enable javascript and cookies",
    "cookies must be enabled",
    "enable cookies",
    "preparing to download",
)


@dataclass
class Page:
    url: str
    final_url: str = ""
    title: str = ""
    author: str = ""
    date: str = ""
    site: str = ""
    method: str = ""
    status: int = 0
    text: str = ""
    links: list[str] = field(default_factory=list)
    error: str = ""
    js_app: bool = False  # HTML looks like a client-rendered app shell
    fetched_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    @property
    def readable(self) -> bool:
        return not self.error and self.status < 400 and bool(self.text.strip())

    def header(self) -> str:
        title = " ".join(self.title.split()) or "(untitled)"
        meta = [f"# {title}", f"URL: {self.final_url or self.url}"]
        if self.final_url and self.final_url != self.url:
            meta.append(f"Requested URL: {self.url}")
        for label, val in (("Site", self.site), ("Author", self.author), ("Date", self.date),
                           ("Retrieved UTC", self.fetched_at)):
            if val:
                meta.append(f"{label}: {' '.join(val.split())}")
        meta.append(f"Fetched via: {self.method} · {len(self.text):,} chars")
        return "\n".join(meta)


# ---------------------------------------------------------------- utilities


def log(msg: str) -> None:
    print(f"[web] {msg}", file=sys.stderr)


def cache_path(key: str) -> Path:
    return CACHE / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")


def cache_get(key: str) -> Page | None:
    p = cache_path(key)
    if p.exists() and time.time() - p.stat().st_mtime < CACHE_TTL:
        try:
            data = json.loads(p.read_text())
            data.setdefault("fetched_at", "")  # legacy entries have no retrieval timestamp
            page = Page(**data)
            # Block markers grow over time: an entry saved before a marker existed may be a wall.
            return page if page.readable and not looks_blocked(page.text) and not needs_browser(page) else None
        except Exception:
            return None
    return None


def cache_put(key: str, page: Page) -> None:
    if not page.readable:
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_path(key).write_text(json.dumps(asdict(page)))


def slugify(s: str, n: int = 60) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:n] or "page"


def http_get(url: str, timeout: int = 25, **kw):
    from curl_cffi import requests as creq

    opts = dict(impersonate="chrome", timeout=timeout, allow_redirects=True,
                headers={"Accept-Language": "en-US,en;q=0.9"}, **kw)
    try:
        return creq.get(url, **opts)
    except creq.exceptions.CertificateVerifyError:
        # Usually a server that omits an intermediate cert (browsers fetch it, libcurl doesn't).
        # Read-only fetch of public content, so retry without verification and say so.
        log(f"TLS chain incomplete, retrying unverified: {url}")
        return creq.get(url, verify=False, **opts)


def looks_blocked(text: str) -> bool:
    head = text[:2000].lower()
    return len(text) < MIN_GOOD_CHARS * 3 and any(m in head for m in BLOCK_MARKERS)


# ---------------------------------------------------------------- extraction


def extract_html(html: str, url: str) -> tuple[str, dict, list[str]]:
    import trafilatura

    text = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_tables=True,
        include_links=False,
        include_images=False,
        include_comments=False,
        favor_recall=True,
        deduplicate=True,
    ) or ""
    if len(text) < MIN_GOOD_CHARS:
        # trafilatura can be too aggressive on docs/forums: fall back to full visible text
        alt = trafilatura.html2txt(html) or ""
        if len(alt) > len(text) * 2:
            text = alt
    meta = {}
    try:
        m = trafilatura.extract_metadata(html, default_url=url)
        if m:
            meta = {"title": m.title or "", "author": m.author or "", "date": m.date or "", "site": m.sitename or ""}
    except Exception:
        pass
    links = sorted({up.urljoin(url, h) for h in re.findall(r'href=["\']([^"\'#]+)', html) if not h.startswith(("javascript:", "mailto:"))})
    return text.strip(), meta, links


def extract_pdf(data: bytes) -> tuple[str, dict]:
    import pymupdf

    doc = pymupdf.open(stream=data, filetype="pdf")
    parts = []
    for i, page in enumerate(doc):
        parts.append(f"\n\n<!-- page {i + 1} -->\n" + page.get_text("text"))
    md = doc.metadata or {}
    return "".join(parts).strip(), {"title": md.get("title") or "", "author": md.get("author") or "", "date": md.get("creationDate") or ""}


# ---------------------------------------------------------------- special sites


def youtube_id(url: str) -> str | None:
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|shorts/|embed/|live/)|youtu\.be/)([\w-]{11})", url)
    return m.group(1) if m else None


def fetch_youtube(url: str, vid: str) -> Page:
    page = Page(url=url, final_url=f"https://www.youtube.com/watch?v={vid}", method="youtube-transcript", site="YouTube")
    try:
        r = http_get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json")
        if r.status_code == 200:
            j = r.json()
            page.title, page.author = j.get("title", ""), j.get("author_name", "")
    except Exception:
        pass
    try:
        from youtube_transcript_api import YouTubeTranscriptApi

        api = YouTubeTranscriptApi()
        try:
            tr = api.fetch(vid, languages=["en", "en-US", "en-GB"])
        except Exception:
            tr = next(iter(api.list(vid))).fetch()  # any language available
        lines, buf, start = [], [], 0.0
        for s in tr:
            if not buf:
                start = s.start
            buf.append(s.text.replace("\n", " "))
            if s.start - start > 60:
                lines.append(f"[{int(start // 60)}:{int(start % 60):02d}] " + " ".join(buf))
                buf = []
        if buf:
            lines.append(f"[{int(start // 60)}:{int(start % 60):02d}] " + " ".join(buf))
        page.text = "\n\n".join(lines)
    except Exception as e:
        page.error = f"no transcript available ({type(e).__name__})"
    return page


def fetch_reddit(url: str) -> Page | None:
    parsed = up.urlparse(url)
    if "/comments/" not in parsed.path:
        return None
    for host in ("www.reddit.com", "old.reddit.com"):
        api = f"https://{host}{parsed.path.rstrip('/')}.json?limit=200&sort=top&raw_json=1"
        try:
            r = http_get(api)
            if r.status_code != 200:
                continue
            post, comments = r.json()[0]["data"]["children"][0]["data"], r.json()[1]["data"]["children"]
        except Exception:
            continue
        out = [post.get("selftext", "") or post.get("url", "")]
        out.append(f"\n---\nScore {post.get('score')} · {post.get('num_comments')} comments\n\n## Top comments\n")

        def walk(nodes, depth=0):
            for c in nodes:
                d = c.get("data", {})
                if c.get("kind") != "t1" or not d.get("body"):
                    continue
                if depth > 3 or d.get("score", 0) < 2 and depth > 0:
                    continue
                body = d["body"].replace("\n", "\n" + "  " * depth + "> ")
                out.append(f"{'  ' * depth}- **{d.get('author')}** ({d.get('score')} pts): {body}")
                if isinstance(d.get("replies"), dict):
                    walk(d["replies"]["data"]["children"], depth + 1)

        walk(comments)
        return Page(url=url, final_url=url, title=post.get("title", ""), author=post.get("author", ""),
                    site=f"r/{post.get('subreddit')}", method=f"reddit-json ({host})", status=200, text="\n".join(out))
    return None


def fetch_hn(url: str) -> Page | None:
    m = re.search(r"news\.ycombinator\.com/item\?id=(\d+)", url)
    if not m:
        return None
    r = http_get(f"https://hn.algolia.com/api/v1/items/{m.group(1)}")
    if r.status_code != 200:
        return None
    item = r.json()
    out = [html_lib.unescape(re.sub(r"<[^>]+>", " ", item.get("text") or "")) or item.get("url") or "", "\n## Comments\n"]

    def walk(nodes, depth=0):
        for c in nodes:
            if c.get("text") and depth <= 4:
                txt = html_lib.unescape(re.sub(r"<p>", "\n", c["text"]))
                txt = re.sub(r"<[^>]+>", "", txt)
                out.append(f"{'  ' * depth}- **{c.get('author')}**: {txt.strip()}")
            walk(c.get("children", []), depth + 1)

    walk(item.get("children", []))
    return Page(url=url, final_url=url, title=item.get("title", ""), author=item.get("author", ""),
                site="Hacker News", method="hn-algolia", status=200, text="\n".join(out))


def fetch_ncbi(url: str) -> Page | None:
    """PMC full text or a PubMed abstract from NCBI's API. None (the normal route) if it has no text for us."""
    import ncbi

    if not (rec := ncbi.record_id(url)):
        return None
    db, uid = rec
    try:
        for _ in range(4):
            rate_slot("ncbi", 0.5)  # NCBI allows 3 requests a second without a key, counted on arrival
            r = http_get(ncbi.EFETCH + "?" + up.urlencode({"db": db, "id": uid, "retmode": "xml"}))
            if r.status_code != 429:
                break
            time.sleep(2)
        if r.status_code != 200:
            log(f"NCBI API returned HTTP {r.status_code}, using the web page")
        data = (ncbi.parse_pmc if db == "pmc" else ncbi.parse_pubmed)(r.content) if r.status_code == 200 else None
    except Exception as e:
        log(f"NCBI API failed, using the web page: {type(e).__name__}: {str(e)[:120]}")
        return None
    if not data or not data["text"]:
        return None
    return Page(url=url, final_url=url, status=200,
                method="ncbi-api (full text)" if db == "pmc" else "ncbi-api (abstract only)", **data)


def rewrite_url(url: str) -> str:
    # arXiv abstract pages are thin; the PDF has the content. Prefer the HTML render when present.
    m = re.match(r"https?://arxiv\.org/(?:abs|pdf)/([\w.\-/]+?)(?:\.pdf)?$", url)
    if m:
        return f"https://arxiv.org/pdf/{m.group(1)}"
    if "github.com" in url and "/blob/" in url:
        return url.replace("github.com", "raw.githubusercontent.com").replace("/blob/", "/")
    return url


# ---------------------------------------------------------------- fetching


def fetch_http(url: str) -> Page:
    page = Page(url=url, method="http")
    try:
        r = http_get(url)
    except Exception as e:
        page.error = f"http error: {type(e).__name__}: {e}"[:300]
        return page
    page.status, page.final_url = r.status_code, str(r.url)
    ctype = r.headers.get("content-type", "").lower()
    if r.status_code >= 400:
        page.error = f"HTTP {r.status_code}"
        if "html" in ctype:  # some sites still serve content on 4xx; let the caller decide
            page.text, meta, page.links = extract_html(r.text, page.final_url)
        return page
    if "pdf" in ctype or r.content[:5] == b"%PDF-":
        page.method = "http+pdf"
        page.text, meta = extract_pdf(r.content)
        if not meta.get("title"):
            first = next((ln.strip() for ln in page.text.splitlines()[:40] if 15 < len(ln.strip()) < 150 and not ln.startswith("<!--")), "")
            meta["title"] = first
        if re.match(r"D:\d{8}", meta.get("date", "")):
            d = meta["date"][2:10]
            meta["date"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    elif "html" in ctype or "xml" in ctype or not ctype:
        page.text, meta, page.links = extract_html(r.text, page.final_url)
        # Almost no text plus any script is a shell too: the scripts write the content.
        page.js_app = looks_js_app(r.text) or len(page.text) < 200 and "<script" in r.text.lower()
    elif ctype.startswith("text/") or "json" in ctype:
        page.text, meta = r.text, {}
    else:
        page.error = f"unsupported content-type {ctype}"
        return page
    for k, v in meta.items():
        setattr(page, k, v)
    return page


class Browser:
    """Lazy headless Chromium, shared across fetches in one process."""

    def __init__(self):
        self._pw = self._browser = None

    def _start(self):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(
                headless=True, channel="chromium", args=["--disable-blink-features=AutomationControlled"])
        except Exception as e:
            raise RuntimeError(f"Chromium not available ({e}). Run ./setup.sh") from e

    def fetch(self, url: str) -> Page:
        page = Page(url=url, method="browser")
        log(f"rendering in browser: {url}")
        try:
            if not self._browser:
                self._start()
            ctx = self._browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1366, "height": 900})
            ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
            p = ctx.new_page()
            resp = p.goto(url, wait_until="domcontentloaded", timeout=40000)
            try:
                p.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            for _ in range(8):  # give interstitial bot checks a few seconds to clear themselves
                if not looks_blocked(p.inner_text("body")[:3000]):
                    break
                p.wait_for_timeout(1000)
            for _ in range(4):  # trigger lazy-loaded content
                p.mouse.wheel(0, 2500)
                p.wait_for_timeout(400)
            page.status = resp.status if resp else 0
            if page.status >= 400:
                page.error = f"HTTP {page.status}"
            page.final_url = p.url
            html = p.content()
            page.text, meta, page.links = extract_html(html, p.url)
            if not page.text.strip():
                page.text = p.inner_text("body")
            for k, v in meta.items():
                setattr(page, k, v)
            page.title = page.title or p.title()
            ctx.close()
        except Exception as e:
            page.error = f"browser error: {type(e).__name__}: {str(e)[:250]}"
        return page

    def close(self):
        try:
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass


def looks_js_app(html: str) -> bool:
    h = html[:200000].lower()
    return (h.count("<script") >= 3 or any(m in h for m in ('id="root"', 'id="__next"', 'id="app"', "data-reactroot", "ng-version"))
            or "<noscript>" in h and "javascript" in h)


def needs_browser(page: Page) -> bool:
    if page.method.endswith("pdf") or page.method.startswith("wayback"):
        return False
    if page.error or looks_blocked(page.text):
        return True
    # short text is fine for genuinely short static pages; only re-render likely JS apps
    return len(page.text) < MIN_GOOD_CHARS and (page.js_app or not page.text.strip())


def try_wayback(url: str) -> Page | None:
    """Latest Internet Archive snapshot (raw HTML via the id_ flag). Slow-ish, so only used as a fallback."""
    try:
        page = fetch_http(f"https://web.archive.org/web/{time.strftime('%Y')}id_/{url}")
        m = re.search(r"/web/(\d{8})", page.final_url or "")
        if not m or needs_browser(page):
            return None
        ts = m.group(1)
        log(f"live page blocked/empty; using Wayback snapshot from {ts}")
        page.url, page.final_url = url, url
        page.method = f"wayback snapshot {ts[:4]}-{ts[4:6]}-{ts[6:8]} (may be outdated)"
        return page
    except Exception:
        return None


def mark_blocked(page: Page) -> Page:
    if looks_blocked(page.text) or len(page.text) < MIN_GOOD_CHARS:
        page.error = (page.error + "; " if page.error else "") + (
            "BLOCKED or empty: bot protection / JS app. Use the Playwright MCP browser (browser_navigate) "
            "or find another source for this content")
    return page


def fetch_special(url: str) -> Page | None:
    if vid := youtube_id(url):
        return fetch_youtube(url, vid)
    if "reddit.com" in url:
        return fetch_reddit(url)
    if "news.ycombinator.com/item" in url:
        return fetch_hn(url)
    return fetch_ncbi(url)


def render_fallback(page: Page, browser: Browser) -> Page:
    """The live page in a real browser, then the Internet Archive, then an explicit BLOCKED."""
    bp = browser.fetch(rewrite_url(page.url))
    if bp.readable and (not needs_browser(bp) or len(bp.text) > len(page.text)):
        bp.url = page.url
        page = bp
    if needs_browser(page):
        page = try_wayback(page.url) or mark_blocked(page)
    return page


def fetch(url: str, force_browser: bool = False, browser: Browser | None = None, use_cache: bool = True,
          defer_browser: bool = False) -> Page:
    url = url.strip()
    if not re.match(r"https?://", url):
        url = "https://" + url
    key = url + ("#browser" if force_browser else "")
    if use_cache and (hit := cache_get(key)):
        hit.method += " (cached)"
        return hit
    page = None if force_browser else fetch_special(url)
    if page is None:
        page = Page(url=url, error="skipped") if force_browser else fetch_http(rewrite_url(url))
        page.url = url
        if needs_browser(page):
            if defer_browser:
                return page  # fetch_all renders these one at a time in a shared browser
            b = browser or Browser()
            page = render_fallback(page, b)
            if browser is None:
                b.close()
    if not needs_browser(page) or force_browser:
        cache_put(key, page)
    return page


def fetch_all(urls: list[str], browser: Browser, use_cache: bool = True) -> list[Page]:
    """Fetch in parallel over HTTP, then render the pages that need it one at a time: Playwright's sync
    API is tied to one thread."""
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        pages = list(ex.map(lambda u: fetch(u, defer_browser=True, use_cache=use_cache), urls))
    for i, p in enumerate(pages):
        # A special handler's error (no transcript, for example) is final.
        if needs_browser(p) and not p.method.startswith(("youtube", "reddit", "hn")):
            pages[i] = render_fallback(p, browser)
            if not needs_browser(pages[i]):
                cache_put(p.url, pages[i])
    return pages


def render(page: Page, max_chars: int, offset: int = 0, show_links: bool = False) -> str:
    if page.error and not page.text:
        return f"# FAILED: {page.url}\nError: {page.error}\nTip: retry with --browser, try an archived copy (https://web.archive.org/web/{time.strftime('%Y')}/{page.url}), or use the Playwright MCP browser."
    body = page.text[offset: offset + max_chars] if max_chars else page.text[offset:]
    out = [page.header()]
    if page.error:
        out.append(f"Warning: {page.error} (content may be partial or a block page)")
    out += ["", body]
    end = offset + len(body)
    if end < len(page.text):
        out.append(f"\n[... truncated: showing chars {offset:,}-{end:,} of {len(page.text):,}. Continue with --offset {end}, "
                   f"or jump straight to what you need: fetch --find \"<your question>\" (MCP: web_fetch question=...)]")
    if show_links and page.links:
        out.append("\n## Links on page\n" + "\n".join(page.links[:300]))
    return "\n".join(out)


# ---------------------------------------------------------------- commands
#
# Commands write through say() so the MCP server (tools/mcp_server.py) can capture
# each call's output per thread while the CLI keeps printing to stdout.

_tls = threading.local()


def say(*parts, end: str = "\n") -> None:
    text = " ".join(str(p) for p in parts) + end
    buf = getattr(_tls, "buf", None)
    if buf is not None:
        buf.append(text)
    else:
        sys.stdout.write(text)


def run_captured(fn, **kwargs) -> str:
    """Run a cmd_* function with argparse-style kwargs and return its output as a string."""
    _tls.buf = []
    try:
        fn(argparse.Namespace(**kwargs))
        return "".join(_tls.buf)
    finally:
        _tls.buf = None


SEARCH_BACKENDS = ["yahoo", "duckduckgo", "startpage", "mojeek", "brave"]


def ddg_html_search(query: str, n: int, timelimit: str | None = None) -> list[dict]:
    """DuckDuckGo's no-JS HTML endpoint, fetched with a real Chrome TLS fingerprint. The most dependable free engine."""
    params = {"q": query, "kl": "us-en"}
    if timelimit:
        params["df"] = timelimit
    out, page = [], 0
    while len(out) < n and page < 3:
        rate_slot("duckduckgo", 2.0)
        r = http_get("https://html.duckduckgo.com/html/?" + up.urlencode(params), timeout=20)
        if r.status_code != 200 or "anomaly" in r.text[:20000].lower():
            log("duckduckgo-html: rate-limited (bot challenge)")
            break
        blocks = re.split(r'<div class="result results_links', r.text)[1:]
        if not blocks:
            break
        for blk in blocks:
            m = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
            if not m or "ad_domain" in blk[:300]:
                continue
            href = html_lib.unescape(m.group(1))
            if "uddg=" in href:
                href = up.unquote(up.parse_qs(up.urlparse(href).query).get("uddg", [""])[0])
            if "duckduckgo.com/y.js" in href:  # sponsored
                continue
            sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', blk, re.S)
            clean = lambda t: html_lib.unescape(re.sub(r"<[^>]+>", "", t)).strip()
            out.append({"title": clean(m.group(2)), "href": href, "body": clean(sn.group(1)) if sn else ""})
        nxt = re.search(r'<input type="hidden" name="s" value="(\d+)"', r.text)
        if not nxt:
            break
        params["s"], page = nxt.group(1), page + 1
    return out


def _bing_target(href: str) -> str:
    """Bing wraps results in /ck/a?...&u=a1<base64url(target)>; unwrap to the real URL."""
    import base64

    if "bing.com/ck/a" not in href:
        return href
    u = up.parse_qs(up.urlparse(href).query).get("u", [""])[0]
    if u.startswith("a1"):
        b64 = u[2:] + "=" * (-len(u[2:]) % 4)
        try:
            return base64.urlsafe_b64decode(b64).decode("utf-8", "ignore")
        except Exception:
            pass
    return href


def browser_bing_search(query: str, n: int, timelimit: str | None = None) -> list[dict]:
    """Bing results page rendered in headless Chromium: slower, but rarely rate-limited."""
    from playwright.sync_api import sync_playwright

    params = {"q": query, "setlang": "en-US", "cc": "US", "count": min(max(n, 10), 30)}
    if timelimit in ("d", "w", "m"):
        params["filters"] = f'ex1:"ez{"dwm".index(timelimit) + 1}"'
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, channel="chromium", args=["--disable-blink-features=AutomationControlled"])
        try:
            p = b.new_context(user_agent=UA, locale="en-US").new_page()
            p.goto("https://www.bing.com/search?" + up.urlencode(params), wait_until="domcontentloaded", timeout=30000)
            p.wait_for_timeout(800)
            rows = p.eval_on_selector_all("li.b_algo", """els => els.map(e => {
                const a = e.querySelector('h2 a'); const s = e.querySelector('.b_caption p, p');
                return {title: a ? a.innerText : '', href: a ? a.href : '', body: s ? s.innerText : ''}; })""")
        finally:
            b.close()
    return [dict(r, href=_bing_target(r["href"])) for r in rows if r.get("href")]


SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://127.0.0.1:8888").rstrip("/")
SEARCH_CACHE = ROOT / ".cache" / "search"
SEARCH_TTL = 60 * 60 * 24  # 1 day: shared by every researcher, process and the MCP server
_searxng_ok: bool | None = None


def url_filter(query: str):
    """Predicate for usable results. Engines return hostless redirects (http:///go/v1/...) at times and
    treat site: as a hint, so both are enforced here."""
    include, exclude = [], []
    for minus, site in re.findall(r"(?<!\S)\(?(-?)site:([^\s()\"']+)", query, re.I):
        host, _, path = re.sub(r"^https?://", "", site.lower()).partition("/")
        (exclude if minus else include).append((host.lstrip("*").strip("."), "/" + path if path else ""))

    def within(u, rules):
        host = (u.hostname or "").removeprefix("www.")
        return any((host == h.removeprefix("www.") or host.endswith("." + h)) and u.path.lower().startswith(path)
                   for h, path in rules)

    def ok(url: str) -> bool:
        try:
            u = up.urlsplit(url)
            if u.scheme not in ("http", "https") or not u.hostname:
                return False
        except ValueError:
            return False
        return (not include or within(u, include)) and not within(u, exclude)

    return ok


def rate_slot(name: str, min_interval: float) -> None:
    """Cross-process rate limiter. Reserves the next free time slot under a file lock, then sleeps
    until it, so parallel researchers space out their queries instead of tripping engine blocks."""
    import fcntl

    path = ROOT / ".cache" / f"rate-{name}"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0)
            last = float(f.read().strip() or 0)
            slot = max(time.time(), last + min_interval)
            f.seek(0)
            f.truncate()
            f.write(f"{slot:.3f}")
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    if (wait := slot - time.time()) > 0:
        time.sleep(wait)


def searxng_available() -> bool:
    global _searxng_ok
    if _searxng_ok is None:
        try:
            from curl_cffi import requests as creq

            _searxng_ok = creq.get(f"{SEARXNG_URL}/healthz", timeout=2).status_code == 200
        except Exception:
            _searxng_ok = False
        if not _searxng_ok:
            log("SearXNG not running (start it with tools/searxng.sh start); using fallback engines")
    return _searxng_ok


def searxng_search(query: str, n: int, news: bool = False, timelimit: str | None = None) -> list[dict]:
    """Local SearXNG meta-search (Google, Bing, Yahoo, Mojeek… at once). It pauses engines that block it."""
    from curl_cffi import requests as creq

    ok = url_filter(query)
    out, page = [], 1
    while len(out) < n and page <= 3:
        params = {"q": query, "format": "json", "language": "en", "pageno": page,
                  "categories": "news" if news else "general"}
        if timelimit:
            params["time_range"] = {"d": "day", "w": "week", "m": "month", "y": "year"}[timelimit]
        rate_slot("searxng", 1.0)
        r = creq.get(f"{SEARXNG_URL}/search?" + up.urlencode(params), timeout=20)
        results = r.json().get("results", []) if r.status_code == 200 else []
        if not results:
            break
        for x in filter(lambda x: ok(x.get("url") or ""), results):
            out.append({"title": x.get("title", ""), "href": x.get("url", ""), "body": x.get("content", ""),
                        "date": x.get("publishedDate") or "", "source": ", ".join(x.get("engines", [])[:3])})
        page += 1
    return out


def run_search(query: str, n: int, news: bool = False, timelimit: str | None = None, backend: str = "auto") -> list[dict]:
    """Cached search. Results are shared across processes for a day, so parallel researchers
    asking the same thing cost one query."""
    key = json.dumps([query.strip().lower(), n, news, timelimit, backend])
    path = SEARCH_CACHE / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")
    if path.exists() and time.time() - path.stat().st_mtime < SEARCH_TTL:
        try:
            ok = url_filter(query)
            if hits := [r for r in json.loads(path.read_text()) if ok(r["_url"])]:
                return hits
        except Exception:
            pass
    res = _search_live(query, n, news, timelimit, backend)
    if res:
        SEARCH_CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res))
    return res


def _search_live(query: str, n: int, news: bool = False, timelimit: str | None = None, backend: str = "auto") -> list[dict]:
    """SearXNG first; then DuckDuckGo HTML, Bing in a headless browser and other engines (via ddgs)
    until we have n results with real absolute URLs."""
    from ddgs import DDGS

    backends = SEARCH_BACKENDS if backend == "auto" else backend.split(",")
    seen, out, ok = set(), [], url_filter(query)

    def add(rows, engine):
        for r in rows or []:
            url = r.get("href") or r.get("url") or ""
            key = url.split("#")[0].rstrip("/")
            if ok(url) and key not in seen:
                seen.add(key)
                r["_url"], r["_engine"] = url, engine
                out.append(r)

    if backend in ("auto", "searxng") and searxng_available():
        try:
            add(searxng_search(query, n, news, timelimit), "searxng")
        except Exception as e:
            log(f"searxng failed: {type(e).__name__}: {str(e)[:120]}")
        if len(out) >= n or backend == "searxng":
            return out[:n]
    if not news and backend == "auto":
        try:
            add(ddg_html_search(query, n, timelimit), "duckduckgo-html")
        except Exception as e:
            log(f"duckduckgo-html failed: {type(e).__name__}")
        if len(out) < max(3, n // 2):  # DuckDuckGo rate-limited or thin: render Bing in the browser
            try:
                log("search: falling back to Bing in headless browser")
                add([r for r in browser_bing_search(query, n, timelimit) if "bing.com" not in r["href"]],
                    "bing-browser")
            except Exception as e:
                log(f"bing-browser failed: {type(e).__name__}: {str(e)[:120]}")
        if len(out) >= n:
            return out[:n]
    with DDGS() as d:
        for be in backends:
            try:
                res = (d.news(query, max_results=n, timelimit=timelimit, backend=be) if news
                       else d.text(query, max_results=n, timelimit=timelimit, backend=be))
            except Exception:
                continue
            add(res, be)
            if len(out) >= n:
                break
    return out[:n]


def cmd_search(a):
    res = run_search(a.query, a.n, a.news, a.time, a.backend)
    if not res:
        say("No results: every search engine returned nothing or is rate-limiting right now. Try different "
            "wording, wait a minute, or use your built-in web search tool.")
        return
    for i, r in enumerate(res, 1):
        date = f" ({r['date'][:10]})" if r.get("date") else ""
        src = f" — {r['source']}" if r.get("source") and r.get("_engine") != "searxng" else ""
        say(f"{i}. {r.get('title', '').strip()}{date}{src}\n   {r['_url']}\n   {(r.get('body') or '').strip()[:300]}\n")


def cmd_fetch(a):
    page = fetch(a.url, force_browser=a.browser, use_cache=not a.no_cache)
    if getattr(a, "find", None) and page.readable:
        import evidence

        doc = evidence.Doc(page.title, page.final_url or page.url, page.final_url or page.url, page.text, 1)
        say(page.header())
        say(f"Showing the passages most relevant to: {a.find}  (use --offset or no --find for the full text)\n")
        say(evidence.find_passages(a.find, [], getattr(a, "k", 6), docs=[doc]))
        return
    say(render(page, a.max_chars, a.offset, a.links))


LONG_PAGE = 12000  # chars; above this, read with find instead of end to end


def save_pages(pages: list[Page], out: Path, preview: int) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    say(f"Saved to {out}/\n")
    for i, p in enumerate(pages, 1):
        if not p.readable:
            say(f"{i}. FAILED {p.url} — {p.error or 'empty or unavailable'}")
            continue
        key = hashlib.sha256(p.url.encode()).hexdigest()[:12]
        host = slugify(up.urlparse(p.final_url or p.url).netloc.removeprefix("www."), 30)
        name = f"{host}--{slugify(p.title or p.url, 50)}--{key}.md"
        (out / name).write_text(render(p, 0))
        saved.append(out / name)
        snippet = re.sub(r"\s+", " ", p.text[:preview]).strip()
        long = " · LONG: read with find, not end to end" if len(p.text) > LONG_PAGE else ""
        say(f"{i}. {p.title or '(untitled)'}\n   {p.url}\n   file: {out / name} · {len(p.text):,} chars · {p.method}{long}\n   {snippet}\n")
    if any(len(p.text) > LONG_PAGE for p in pages):
        say(f'Tip: get the relevant passages across all of these at once: find "<your question>" {out}')
    return saved


def cmd_multi(a):
    urls = list(dict.fromkeys(a.urls))
    b = Browser()  # starts only if a page needs it
    pages = fetch_all(urls, b, use_cache=not a.no_cache)
    b.close()
    saved = save_pages(pages, Path(a.out), a.preview)
    if getattr(a, "find", None) and saved:
        import evidence

        say(f"\n## Passages most relevant to: {a.find}\n")
        say(evidence.find_passages(a.find, [str(p) for p in saved], getattr(a, "k", 8), max_per_source=2))


def cmd_crawl(a):
    start = a.url if re.match(r"https?://", a.url) else "https://" + a.url
    host = up.urlparse(start).netloc
    prefix = a.prefix or (start.rstrip("/") if start.endswith("/") else start.rsplit("/", 1)[0])
    start = start.split("#")[0].rstrip("/")
    seen, queue, pages = {start}, [(start, 0)], []
    b = Browser()
    while queue and len(pages) < a.max:
        batch = queue[: min(8, a.max - len(pages))]
        queue = queue[len(batch):]
        urls = [u for u, _ in batch]
        got = [fetch(u, force_browser=True, browser=b) for u in urls] if a.browser else fetch_all(urls, b)
        for p, (_, depth) in zip(got, batch):
            pages.append(p)
            if depth >= a.depth:
                continue
            for link in p.links:
                link = link.split("#")[0].rstrip("/")
                if (up.urlparse(link).netloc == host and link.startswith(prefix) and link not in seen
                        and not re.search(r"\.(png|jpe?g|gif|svg|css|js|ico|zip|woff2?)(\?|$)", link)
                        and (not a.match or a.match in link)):
                    seen.add(link)
                    queue.append((link, depth + 1))
    b.close()
    save_pages(pages, Path(a.out), a.preview)
    if queue:
        say(f"(stopped at --max {a.max}; {len(queue)} more links queued)")


def cmd_papers(a):
    rows = []
    try:
        # By default OpenAlex silently leaves retracted works out. Ask for both, so that they show up flagged.
        params = {"search": a.query, "per-page": a.n, "sort": "relevance_score:desc", "filter": "is_retracted:true|false",
                  "select": "title,publication_year,is_retracted,cited_by_count,doi,primary_location,open_access,authorships,id"}
        if a.since:
            params["filter"] += f",from_publication_date:{a.since}-01-01"
        if key := os.environ.get("OPENALEX_API_KEY"):
            params["api_key"] = key
        r = http_get("https://api.openalex.org/works?" + up.urlencode(params))
        if r.status_code != 200:
            hint = "" if key else (" Searches without a key share a small daily quota for your IP address. "
                                   "Set OPENALEX_API_KEY to raise it.") if r.status_code == 429 else ""
            raise RuntimeError(f"HTTP {r.status_code}.{hint} This is not evidence that no papers exist")
        for w in r.json().get("results", []):
            loc = (w.get("primary_location") or {}).get("source") or {}
            authors = ", ".join(x["author"]["display_name"] for x in (w.get("authorships") or [])[:3])
            rows.append(f"- {'[RETRACTED] ' if w.get('is_retracted') else ''}**{w.get('title')}** ({w.get('publication_year')}) — {authors}\n"
                        f"  {loc.get('display_name') or ''} · cited {w.get('cited_by_count')} · "
                        f"{w.get('doi') or w.get('id')}"
                        + (f"\n  open access: {w['open_access']['oa_url']}" if (w.get('open_access') or {}).get('oa_url') else ""))
    except Exception as e:
        rows.append(f"(OpenAlex failed: {e})")
    say(f"## OpenAlex (peer-reviewed + preprints, sorted by relevance)\n" + "\n".join(rows))

    try:
        import evidence

        # Every term must match, so question words ("what are the limits of ...") would exclude everything.
        words = re.findall(r"[\w\-]+", a.query)
        terms = " AND ".join(f"all:{t}" for t in [w for w in words if w.lower() not in evidence.STOP] or words)
        if a.since:
            terms += f" AND submittedDate:[{a.since}01010000 TO 299912312359]"
        q = up.urlencode({"search_query": terms, "max_results": a.n, "sortBy": "relevance"})
        r = http_get(f"https://export.arxiv.org/api/query?{q}")
        ns = {"a": "http://www.w3.org/2005/Atom"}
        say("\n## arXiv (preprints)")
        entries = ET.fromstring(r.content).findall("a:entry", ns)
        if not entries:
            say("(no preprint matches every term; try fewer or broader words)")
        for e in entries:
            year = e.findtext("a:published", "", ns)[:10]
            title = re.sub(r"\s+", " ", e.findtext("a:title", "", ns))
            summ = re.sub(r"\s+", " ", e.findtext("a:summary", "", ns))[:280]
            say(f"- **{title}** ({year})\n  {e.findtext('a:id', '', ns)}\n  {summ}…")
    except Exception as e:
        say(f"(arXiv failed: {e})")


def cmd_discuss(a):
    say("## Hacker News")
    try:
        r = http_get("https://hn.algolia.com/api/v1/search?" + up.urlencode({"query": a.query, "tags": "story", "hitsPerPage": a.n}))
        for h in r.json().get("hits", []):
            say(f"- **{h.get('title')}** ({h.get('created_at', '')[:10]}) · {h.get('points')} pts · {h.get('num_comments')} comments\n"
                  f"  thread: https://news.ycombinator.com/item?id={h.get('objectID')}" + (f"\n  link: {h['url']}" if h.get("url") else ""))
    except Exception as e:
        say(f"(HN search failed: {e})")
    say("\n## Reddit")
    try:
        r = http_get("https://www.reddit.com/search.json?" + up.urlencode({"q": a.query, "limit": a.n, "sort": "relevance", "t": "all"}))
        kids = r.json()["data"]["children"]
        for c in kids:
            d = c["data"]
            say(f"- **{d.get('title')}** (r/{d.get('subreddit')}) · {d.get('score')} pts · {d.get('num_comments')} comments\n"
                  f"  https://www.reddit.com{d.get('permalink')}")
    except Exception:
        # Reddit often blocks anonymous API search; fall back to web search scoped to reddit
        try:
            for x in run_search(f"{a.query} site:reddit.com", a.n):
                say(f"- **{x.get('title')}**\n  {x['_url']}")
        except Exception as e:
            say(f"(Reddit search failed: {e})")
    say("\nRead a thread in full with: web.py fetch <thread url>")


def cmd_find(a):
    import evidence

    say(evidence.find_passages(a.query, a.targets, a.k, max_per_source=a.max_per_source))


def cmd_style(a):
    import style

    say(style.check_style(a.target, level=a.level))


def cmd_check(a):
    import evidence

    report, passed = evidence.audit(a.target, allow_fetch=not a.offline, strict=a.strict)
    say(report)
    if a.strict and not passed:
        raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="web search (DuckDuckGo/Bing/Brave… via ddgs, no API key)")
    s.add_argument("query")
    s.add_argument("-n", type=int, default=10)
    s.add_argument("--news", action="store_true")
    s.add_argument("--time", choices=["d", "w", "m", "y"], default=None, help="limit to past day/week/month/year")
    s.add_argument("--backend", default="auto")
    s.set_defaults(fn=cmd_search)

    f = sub.add_parser("fetch", help="fetch one URL as clean Markdown (HTML, PDF, YouTube, Reddit, HN)")
    f.add_argument("url")
    f.add_argument("--browser", action="store_true", help="force headless-browser rendering")
    f.add_argument("--max-chars", type=int, default=40000)
    f.add_argument("--offset", type=int, default=0)
    f.add_argument("--links", action="store_true", help="also list links on the page")
    f.add_argument("--no-cache", action="store_true")
    f.add_argument("--find", metavar="QUESTION", help="return only the passages most relevant to this question")
    f.add_argument("-k", "-n", type=int, default=6, help="passages to return with --find")
    f.set_defaults(fn=cmd_fetch)

    m = sub.add_parser("multi", help="fetch many URLs in parallel and save each as a Markdown file")
    m.add_argument("urls", nargs="+")
    m.add_argument("--out", required=True)
    m.add_argument("--no-cache", action="store_true", help="refresh saved pages for time-sensitive research")
    m.add_argument("--preview", type=int, default=400)
    m.add_argument("--find", metavar="QUESTION", help="after saving, also return the most relevant passages across all pages")
    m.add_argument("-k", "-n", type=int, default=8, help="passages to return with --find")
    m.set_defaults(fn=cmd_multi)

    c = sub.add_parser("crawl", help="crawl a site section (docs, blogs) and save pages")
    c.add_argument("url")
    c.add_argument("--out", required=True)
    c.add_argument("--max", type=int, default=25)
    c.add_argument("--depth", type=int, default=2)
    c.add_argument("--prefix", default=None, help="only follow links starting with this (default: start URL's folder)")
    c.add_argument("--match", default=None, help="only follow links containing this substring")
    c.add_argument("--browser", action="store_true")
    c.add_argument("--preview", type=int, default=200)
    c.set_defaults(fn=cmd_crawl)

    p = sub.add_parser("papers", help="academic search: OpenAlex + arXiv")
    p.add_argument("query")
    p.add_argument("-n", type=int, default=10)
    p.add_argument("--since", type=int, default=None)
    p.set_defaults(fn=cmd_papers)

    d = sub.add_parser("discuss", help="find discussion threads: Hacker News + Reddit")
    d.add_argument("query")
    d.add_argument("-n", type=int, default=10)
    d.set_defaults(fn=cmd_discuss)

    fd = sub.add_parser("find", help="rank the most relevant passages across saved pages, folders or URLs (BM25)")
    fd.add_argument("query")
    fd.add_argument("targets", nargs="+", help="folders of saved pages, .md files, or URLs")
    fd.add_argument("-k", "-n", type=int, default=8, help="number of passages")
    fd.add_argument("--max-per-source", type=int, default=0, help="cap hits per source (0 for unlimited)")
    fd.set_defaults(fn=cmd_find)

    ck = sub.add_parser("check", help='verify every "quote" [S#] in notes/report against the cited source')
    ck.add_argument("target", help="a research workspace folder, a notes file or a report")
    ck.add_argument("--offline", action="store_true", help="only use saved/cached pages, never fetch")
    ck.add_argument("--strict", action="store_true", help="require saved evidence and exact quotes, audit workspace report against verification.md, exit 1 on issues")
    ck.set_defaults(fn=cmd_check)

    sy = sub.add_parser("style", help="check a report against ASD-STE100 writing rules (STE80: sentence and paragraph length, voice)")
    sy.add_argument("target", help="a report.md, any Markdown file, or a workspace folder")
    sy.add_argument("--level", choices=["ste", "strict"], default="ste",
                    help="ste: 80%% of sentences meet the hard rules; strict: 100%%, and passive/-ing count too")
    sy.set_defaults(fn=cmd_style)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
