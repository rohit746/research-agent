"""Evidence tools: passage retrieval over saved sources, and quote-level citation checking.

find_passages(): BM25 ranking of ~1k-char passages across saved pages, files or URLs, so an agent
can read the few relevant passages instead of whole 100k-char pages.

check_citations(): every "verbatim quote" [S3] in a notes file or report must actually appear in
the cited source. A deterministic check that needs no model calls.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import web

# ---------------------------------------------------------------- text normalisation

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
                         "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
                         "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00a0": " ", "\u2009": " ", "\u202f": " "})


def normalize(text: str) -> str:
    """Lowercase plain text with markdown, citation markers and typography differences removed."""
    t = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    t = re.sub(r"<sup>.*?</sup>", " ", t)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)          # [text](url) -> text
    t = re.sub(r"\\?\[\s*(?:\d+|S\d+|citation needed|[a-z])\s*\\?\]", " ", t)  # [1] [S2] \[3\]
    t = re.sub(r"[*_`#>|\\]+", " ", t)                          # emphasis, headings, tables, escapes
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


STOP = set("""a an and are as at be but by for from has have how i in is it its of on or that the this
to was were what when where which who why will with you your does do did can could should would
there their they them than then so not no yes about into over under more most""".split())


def tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9\-\.]*[a-z0-9]|[a-z0-9]", normalize(text)):
        if w in STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
        if "-" in w:  # "free-threaded" also matches "free threaded"
            out.extend(part for part in w.split("-") if part and part not in STOP)
    return out


# ---------------------------------------------------------------- loading sources


@dataclass
class Doc:
    title: str
    url: str
    path: str          # file path, or URL when the doc came straight from the web
    text: str
    body_start: int    # line number (1-based) where the body starts in the file


def parse_saved(path: Path) -> Doc:
    """Read a page saved by web.py (header: '# title', 'URL: ...', metadata lines, blank, body)."""
    raw = path.read_text(errors="ignore")
    lines = raw.splitlines()
    title = lines[0].lstrip("# ").strip() if lines else path.stem
    url = next((ln[5:].strip() for ln in lines[:8] if ln.startswith("URL: ")), "")
    start = 0
    if url:  # skip the metadata header up to the first blank line
        for i, ln in enumerate(lines[:12]):
            if not ln.strip():
                start = i + 1
                break
    return Doc(title, url, str(path), "\n".join(lines[start:]), start + 1)


def load_targets(targets: list[str]) -> list[Doc]:
    docs: list[Doc] = []
    for t in targets:
        if re.match(r"https?://", t):
            page = web.fetch(t)
            if page.text:
                docs.append(Doc(page.title, page.final_url or t, t, page.text, 1))
            continue
        p = Path(t).expanduser()
        files = sorted(p.rglob("*.md")) + sorted(p.rglob("*.txt")) if p.is_dir() else [p]
        for f in files:
            if f.is_file():
                docs.append(parse_saved(f))
    return docs


# ---------------------------------------------------------------- passage retrieval (BM25)


@dataclass
class Passage:
    doc: Doc
    text: str
    line_from: int
    line_to: int


def chunk(doc: Doc, size: int = 1100) -> list[Passage]:
    """Paragraph-aligned chunks of about `size` chars, overlapping by one paragraph."""
    paras, line = [], doc.body_start
    for block in re.split(r"\n\s*\n", doc.text):
        n = block.count("\n") + 1
        text = block.strip()
        if len(text) > size * 1.5:
            # Oversized "paragraph" (some extractors put a whole article on one line): split on sentences.
            piece = ""
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", text):
                if piece and len(piece) + len(sent) > size:
                    paras.append((piece, line, line + n - 1))
                    piece = ""
                piece = f"{piece} {sent}".strip()
            if piece:
                paras.append((piece, line, line + n - 1))
        elif text:
            paras.append((text, line, line + n - 1))
        line += n + 1
    out, cur = [], []
    for para in paras:
        cur.append(para)
        if sum(len(p[0]) for p in cur) >= size:
            out.append(Passage(doc, "\n\n".join(p[0] for p in cur), cur[0][1], cur[-1][2]))
            cur = cur[-1:] if len(cur) > 1 and len(cur[-1][0]) < size // 2 else []
    if cur and (not out or cur[-1][2] > out[-1].line_to):
        out.append(Passage(doc, "\n\n".join(p[0] for p in cur), cur[0][1], cur[-1][2]))
    return out


def best_window(text: str, qset: set[str], max_chars: int) -> str:
    """The max_chars window of a passage around its densest cluster of query terms, starting at a sentence."""
    if len(text) <= max_chars:
        return text
    low = text.lower()
    hits = sorted((m.start(), w) for w in qset for m in re.finditer(re.escape(w), low))
    if not hits:
        return text[:max_chars] + " …"
    span = int(max_chars * 0.7)
    best_i, best_key = 0, (-1, -1)
    for i, (pos, _) in enumerate(hits):
        inside = [w for p, w in hits[i:] if p - pos <= span]
        key = (len(set(inside)), len(inside))
        if key > best_key:
            best_i, best_key = i, key
    anchor = max(0, hits[best_i][0] - 150)
    starts = [0] + [m.end() for m in re.finditer(r"(?<=[.!?:])\s+|\n+", text) if m.end() <= anchor]
    start = starts[-1]
    window = text[start: start + max_chars].strip()
    return ("… " if start > 0 else "") + window + (" …" if start + max_chars < len(text) else "")


def find_passages(query: str, targets: list[str], k: int = 8, max_chars: int = 1400,
                  docs: list[Doc] | None = None) -> str:
    docs = docs if docs is not None else load_targets(targets)
    passages = [p for d in docs for p in chunk(d)]
    if not passages:
        return f"No readable pages found in: {', '.join(targets)}"
    q = tokens(query)
    q_bigrams = {" ".join(b) for b in zip(q, q[1:])}
    toks = [tokens(p.text) for p in passages]
    N = len(passages)
    avg = sum(map(len, toks)) / N or 1
    df = Counter(w for t in toks for w in set(t))
    k1, b = 1.5, 0.75
    scored = []
    qset = set(q)
    for p, t in zip(passages, toks):
        tf = Counter(t)
        s = 0.0
        for w in qset:
            if tf[w]:
                idf = math.log(1 + (N - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(t) / avg))
        # Coverage: a passage with every query term beats one that repeats a single common term.
        s *= (sum(1 for w in qset if tf[w]) / len(qset)) ** 2 if qset else 1
        if q_bigrams:  # reward passages that keep query words together
            s *= 1 + 0.15 * len(q_bigrams & {" ".join(x) for x in zip(t, t[1:])})
        if s > 0:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return f"No passages mention the query terms ({', '.join(q)}) across {len(docs)} pages."
    out = [f"Top {min(k, len(scored))} of {N} passages from {len(docs)} pages for: {query}\n"]
    for i, (s, p) in enumerate(scored[:k], 1):
        loc = f"{p.doc.path}:{p.line_from}-{p.line_to}" if not p.doc.path.startswith("http") else p.doc.path
        text = best_window(p.text, qset, max_chars)
        out.append(f"### {i}. {p.doc.title}  (score {s:.1f})\n{loc}" + (f" · {p.doc.url}" if p.doc.url and p.doc.url != p.doc.path else "")
                   + f"\n\n{text}\n")
    return "\n".join(out)


# ---------------------------------------------------------------- citation checking

SOURCE_LINE = re.compile(r"^\s*[-*]?\s*\[(S?\d+)\][:.]?\s*(.+)$")
URL_RE = re.compile(r"https?://[^\s|)>\]`\"']+")
QUOTE_RE = re.compile(r"[\"\u201c]([^\"\u201c\u201d\n]{15,600})[\"\u201d]")
TAGS_RE = re.compile(r"\[\s*(S?\d+(?:\s*[,;]\s*S?\d+)*)\s*\]")
TAG_RE = re.compile(r"S?\d+")


def _url_key(url: str) -> str:
    u = re.sub(r"^https?://(www\.)?", "", url.strip().rstrip("/.,;"))
    return u.split("#")[0].rstrip("/").lower()


def _sources_index(ws: Path | None) -> dict[str, Path]:
    idx: dict[str, Path] = {}
    if ws and (ws / "sources").is_dir():
        for f in (ws / "sources").rglob("*.md"):
            head = f.read_text(errors="ignore")[:1500]
            m = re.search(r"^URL: (\S+)", head, re.M)
            if m:
                idx.setdefault(_url_key(m.group(1)), f)
    return idx


def _source_text(url: str, saved: dict[str, Path], allow_fetch: bool) -> tuple[str, str]:
    key = _url_key(url)
    if key in saved:
        return parse_saved(saved[key]).text, "saved"
    for variant in (url, url.rstrip("/"), url + "/", url + "#browser"):
        hit = web.cache_get(variant)
        if hit and hit.text:
            return hit.text, "cache"
    if allow_fetch:
        page = web.fetch(url)
        if page.text:
            return page.text, "fetched"
    return "", "unavailable"


def _fragment_score(fragment: str, haystack: str) -> int:
    from rapidfuzz import fuzz

    if fragment in haystack:
        return 100
    return int(fuzz.partial_ratio(fragment, haystack))


def check_file(md: Path, saved: dict[str, Path], allow_fetch: bool, cache: dict) -> dict:
    text = md.read_text(errors="ignore")
    head = re.search(r"^#{1,3}\s*(?:Sources|References)\b.*$", text, re.M | re.I)
    body = text[: head.start()] if head else text
    src_section = text[head.end():] if head else text
    sources: dict[str, str] = {}
    for line in src_section.splitlines():
        m = SOURCE_LINE.match(line)
        if m and (u := URL_RE.search(m.group(2))):
            sources[m.group(1)] = u.group(0)
    used = {t for m in re.finditer(r"\[\s*(S?\d+(?:\s*[,;]\s*S?\d+)*)\s*\]", body) for t in TAG_RE.findall(m.group(1))}
    rows = []
    for m in QUOTE_RE.finditer(body):
        quote = m.group(1).strip()
        if len(quote.split()) < 4:
            continue  # a quoted term, not a quotation
        # The citation is the first tag group or URL after the quote, within the same paragraph or bullet.
        rest = body[m.end(): m.end() + 600]
        rest = re.split(r"\n\s*\n|\n\s*[-*] |\n#", rest, maxsplit=1)[0]
        tm, um = TAGS_RE.search(rest), URL_RE.search(rest)
        tags: list[str] = []
        if tm and (not um or tm.start() < um.start()):
            tags = TAG_RE.findall(tm.group(1))
        elif um:
            tags = [um.group(0)]
            sources.setdefault(um.group(0), um.group(0))
        if not tags:
            rows.append({"quote": quote, "tags": [], "status": "uncited", "score": -1, "where": "no citation"})
            continue
        frags = [normalize(f) for f in re.split(r"\.\.\.|\u2026|\[\.\.\.\]", quote)]
        frags = [f for f in frags if len(f.split()) >= 3] or [normalize(quote)]
        best, where = -1, "unavailable"
        for tag in tags:
            url = sources.get(tag)
            if not url:
                continue
            if url not in cache:
                txt, origin = _source_text(url, saved, allow_fetch)
                cache[url] = (normalize(txt), origin)
            hay, origin = cache[url]
            if not hay:
                continue
            score = min(_fragment_score(f, hay) for f in frags)
            if score > best:
                best, where = score, f"[{tag}] ({origin})"
        status = ("exact" if best == 100 else "close" if best >= 92 else
                  "NOT FOUND" if best >= 0 else "source unavailable")
        tags = [t if not t.startswith("http") else t[:80] for t in tags]
        rows.append({"quote": quote, "tags": tags, "status": status, "score": best, "where": where})
    return {"file": str(md), "sources": sources, "missing_tags": sorted(used - set(sources), key=lambda x: (len(x), x)),
            "rows": rows}


def check_citations(target: str, allow_fetch: bool = True, write: bool = True) -> str:
    p = Path(target).expanduser().resolve()
    if p.is_dir():
        ws = p
        files = sorted((p / "notes").glob("*.md")) + [f for f in (p / "report.md",) if f.exists()]
    else:
        ws = p.parent.parent if p.parent.name == "notes" else p.parent
        files = [p]
    if not files:
        return f"No notes or report found in {p}"
    saved, cache = _sources_index(ws), {}
    results = [check_file(f, saved, allow_fetch, cache) for f in files]
    tally = Counter(r["status"] for res in results for r in res["rows"])
    total = sum(tally.values())
    out = [f"# Citation check\n",
           f"{total} quotes checked across {len(files)} file(s): "
           f"{tally['exact']} exact, {tally['close']} close, **{tally['NOT FOUND']} not found**, "
           f"{tally['source unavailable']} source unavailable, {tally['uncited']} uncited.\n",
           "Exact and close mean the quote is in the cited source. Fix every NOT FOUND: re-read the source and "
           "correct the quote, cite the right source, or drop the claim.\n"]
    for res in results:
        problems = [r for r in res["rows"] if r["status"] not in ("exact", "close")]
        rel = Path(res["file"]).relative_to(ws) if Path(res["file"]).is_relative_to(ws) else res["file"]
        n_ok = sum(r["status"] in ("exact", "close") for r in res["rows"])
        out.append(f"## {rel}: {n_ok}/{len(res['rows'])} quotes verified")
        if not res["rows"]:
            out.append("- No checkable quotes. Key claims should carry a verbatim quote: \"exact words\" [S1]")
        if res["missing_tags"]:
            out.append(f"- Tags used but missing from Sources (or without a URL): {', '.join(res['missing_tags'])}")
        for r in problems:
            q = r["quote"] if len(r["quote"]) <= 160 else r["quote"][:157] + "…"
            score = f", best match {r['score']}%" if r["score"] >= 0 else ""
            where = r["where"] if r["score"] >= 0 else (", ".join(r["tags"]) or "no citation")
            out.append(f"- **{r['status']}**{score} in {where}: \"{q}\"")
        out.append("")
    report = "\n".join(out)
    if write and p.is_dir():
        (ws / "citation-check.md").write_text(report)
        report += f"\n(written to {ws / 'citation-check.md'})"
    return report
