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
import urllib.parse as up
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import web

# ---------------------------------------------------------------- text normalisation

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
                         "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
                         "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00a0": " ", "\u2009": " ", "\u202f": " ",
                         # PDF ligatures: a quote typed as "efficacy" must match "e\ufb03cacy"
                         "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"})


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
    for w in re.findall(r"[^\W_]+(?:[-.][^\W_]+)*", normalize(text)):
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
    requested_url: str = ""
    warning: str = ""


def parse_saved(path: Path) -> Doc:
    """Read a page saved by web.py (header: '# title', 'URL: ...', metadata lines, blank, body)."""
    raw = path.read_text(errors="ignore")
    lines = raw.splitlines()
    title = lines[0].lstrip("# ").strip() if lines else path.stem
    start = 0
    header = {}
    offset = 1 if lines and lines[0].startswith("#") else 0
    if len(lines) > offset and lines[offset].startswith("URL: "):
        for i, line in enumerate(lines[offset:12], offset):
            if not line.strip():
                start = i + 1
                break
            key, _, value = line.partition(": ")
            header.setdefault(key, value.strip())
    if not start:
        header.clear()
    return Doc(title, header.get("URL", ""), str(path), "\n".join(lines[start:]), start + 1,
               header.get("Requested URL", ""), header.get("Warning", ""))


def load_targets(targets: list[str]) -> list[Doc]:
    docs: list[Doc] = []
    for t in targets:
        if re.match(r"https?://", t):
            page = web.fetch(t)
            if page.readable:
                docs.append(Doc(page.title, page.final_url or t, t, page.text, 1))
            continue
        p = Path(t).expanduser()
        files = sorted(p.rglob("*.md")) + sorted(p.rglob("*.txt")) if p.is_dir() else [p]
        for f in files:
            if f.is_file():
                doc = parse_saved(f)
                if not doc.warning:
                    docs.append(doc)
    return docs


# ---------------------------------------------------------------- passage retrieval (BM25)


@dataclass
class Passage:
    doc: Doc
    text: str
    line_from: int
    line_to: int


def chunk(doc: Doc, size: int = 1100) -> list[Passage]:
    """Line-aligned chunks of about `size` chars, overlapping by one line when space permits."""
    out, cur = [], []
    length = 0
    # Preserve actual line numbers even with runs of blank lines, tables and long PDFs.
    for line, raw in enumerate(doc.text.splitlines(), doc.body_start):
        rest = raw.strip()
        while rest:
            cut = len(rest)
            if cut > size:
                cut = rest.rfind(" ", size // 2, size)
                if cut < 0:
                    cut = size
            piece, rest = rest[:cut], rest[cut:].lstrip()
            if cur and length + len(piece) > size:
                out.append(Passage(doc, "\n".join(t for _, t in cur), cur[0][0], cur[-1][0]))
                last = cur[-1]
                cur = [last] if len(cur) > 1 and len(last[1]) + len(piece) <= size else []
                length = sum(len(t) + 1 for _, t in cur)
            cur.append((line, piece))
            length += len(piece) + 1
    if cur:
        out.append(Passage(doc, "\n".join(t for _, t in cur), cur[0][0], cur[-1][0]))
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
    anchor = max(0, hits[best_i][0] - min(150, max_chars // 4))
    starts = [0] + [m.end() for m in re.finditer(r"(?<=[.!?:])\s+|\n+", text) if m.end() <= anchor]
    start = starts[-1] if hits[best_i][0] + span <= starts[-1] + max_chars else anchor
    window = text[start: start + max_chars].strip()
    return ("… " if start > 0 else "") + window + (" …" if start + max_chars < len(text) else "")


def find_passages(query: str, targets: list[str], k: int = 8, max_chars: int = 1400,
                  docs: list[Doc] | None = None, max_per_source: int = 0) -> str:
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
    if max_per_source > 0:
        counts = Counter()
        selected = []
        for score, passage in scored:
            key = _url_key(passage.doc.url) if passage.doc.url else passage.doc.path
            if counts[key] < max_per_source:
                counts[key] += 1
                selected.append((score, passage))
        scored = selected
    out = [f"Top {min(k, len(scored))} of {N} passages from {len(docs)} pages for: {query}\n"]
    for i, (s, p) in enumerate(scored[:k], 1):
        loc = f"{p.doc.path}:{p.line_from}-{p.line_to}" if not p.doc.path.startswith("http") else p.doc.path
        text = best_window(p.text, qset, max_chars)
        out.append(f"### {i}. {p.doc.title}  (score {s:.1f})\n{loc}" + (f" · {p.doc.url}" if p.doc.url and p.doc.url != p.doc.path else "")
                   + f"\n\n{text}\n")
    return "\n".join(out)


# ---------------------------------------------------------------- citation checking

SOURCE_LINE = re.compile(r"^\s*[-*]?\s*\[(S?\d+)\][:.]?\s*(.+)$")
URL_RE = re.compile(r"""https?://[^\s|>\]`"']+""")
QUOTE_RE = re.compile(r'["“]([^"“”\n]*)["”]')
TAGS_RE = re.compile(r"\[\s*(S?\d+(?:\s*[,;]\s*S?\d+)*)\s*\]")
TAG_RE = re.compile(r"S?\d+")
CITATION_PREFIX = re.compile(r"[ \t*_.,:;()\-–—<>]*")


def _urls(text: str) -> list[str]:
    urls = []
    for url in URL_RE.findall(text):
        url = url.rstrip(".,;")
        while url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        try:
            if up.urlsplit(url).hostname:
                urls.append(url)
        except ValueError:
            continue
    return urls


def _url_key(url: str) -> str:
    # Paths, query strings and version IDs can be case sensitive.
    u = up.urlsplit(url)
    return up.urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", u.query, ""))


def _sources_index(ws: Path) -> dict[str, list[Path]]:
    idx: dict[str, list[Path]] = {}
    for path in sorted((ws / "sources").rglob("*.md")):
        doc = parse_saved(path)
        if doc.warning or not doc.text.strip():
            continue
        for key in {_url_key(u) for u in (doc.url, doc.requested_url) if u}:
            idx.setdefault(key, []).append(path)
    return idx


def _source_text(url: str, saved: dict[str, list[Path]], allow_fetch: bool, strict: bool) -> tuple[str, str]:
    paths = saved.get(_url_key(url), [])
    if paths:
        text = parse_saved(paths[0]).text
        if strict and any(parse_saved(p).text != text for p in paths[1:]):
            return "", "conflicting snapshots: " + ", ".join(map(str, paths))
        return text, str(paths[0])
    if strict:
        return "", "no saved snapshot"
    for variant in (url, url + "#browser"):
        hit = web.cache_get(variant)
        if hit and hit.readable:
            return hit.text, "cache"
    if allow_fetch:
        page = web.fetch(url)
        if page.readable:
            return page.text, "fetched"
    return "", "unavailable"


def _quote_text(text: str) -> str:
    # Keep case, signs, inequalities, exponents and unit symbols. The more aggressive
    # normalization used for search can turn different quantities into identical ones.
    text = unicodedata.normalize("NFC", text).translate(_QUOTES)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return " ".join(text.split())


def _quote_score(quote: str, source: str) -> int:
    from rapidfuzz import fuzz

    parts = [_quote_text(part) for part in re.split(r"\[(?:\.\.\.|…)\]|\.\.\.|…", quote) if part.strip()]
    if not parts:
        return 0
    pos = 0
    for part in parts:
        # A short quote like '5%' must not match '15%', '-5%' or '0.5%'.
        left = r"(?<!\w)" if part[0].isalnum() else ""
        if part[0].isdigit():
            left += r"(?<![+\-<>≤≥])(?<!\d[.,])"
        right = r"(?!\w)" if part[-1].isalnum() else ""
        if part[-1].isdigit():
            right += r"(?![.,]\d)"
        match = re.compile(left + re.escape(part) + right).search(source, pos)
        if not match:
            # Similarity is a diagnostic only. Even a 99% match may invert a conclusion.
            return min(99, int(fuzz.partial_ratio(_quote_text(quote), source)))
        pos = match.end()
    return 100


def _tags(text: str) -> list[str]:
    return [tag for group in TAGS_RE.finditer(text) for tag in TAG_RE.findall(group[1])]


# Figures in report prose. Synthesis is where most report errors start: a number is
# rounded wrongly, mixed up between sources, or computed and never logged, while the
# original citation stays on the sentence. Quote checks cannot see this.
_SEP = r"[,\u00a0\u202f ]"
# Some journals print decimals with a middle dot (12·8).
SOURCE_NUM_RE = re.compile(rf"(?<![\w.·])(\d{{1,3}}(?:{_SEP}\d{{3}})+|\d+)([.·]\d+)?(?:\s?([kK])\b)?")
FIGURE_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s?(?:%|×|x\b|percent\b|pp\b|points?\b|[kK]\b))?")
FIGURE_REF_RE = re.compile(r"\b(?:notes?|findings?|lines?|tables?|figures?|fig\.|sections?|rows?|pages?|steps?|"
                           r"phases?|waves?|rules?|chapters?|appendix|version|v)\s*\d+(?:\s*(?:[-–,]|and|to)\s*\d+)*",
                           re.I)
DERIVED_RE = re.compile(r"\b(?:derived|calculated|computed|my arithmetic|my calculation|recomputed)\b", re.I)
SKIP_SECTIONS = ("methodology", "sources", "references")


def _numbers(text: str) -> set[float]:
    out = set()
    for whole, frac, kilo in SOURCE_NUM_RE.findall(text):
        try:
            value = float(re.sub(_SEP, "", whole) + frac.replace("·", "."))
        except ValueError:
            continue
        out.add(value)
        if kilo:
            out.add(value * 1000)
    return out


def _figures(prose: str) -> list[tuple[str, float, int]]:
    """Return (text, value, decimals) for each figure worth checking in a piece of prose."""
    prose = re.sub(r"<!--.*?-->", " ", prose)
    prose = URL_RE.sub(" ", prose)
    prose = TAGS_RE.sub(" ", prose)
    prose = FIGURE_REF_RE.sub(" ", prose)
    prose = re.sub(r"\b\d{4}-\d{2}(?:-\d{2})?\b", " ", prose)
    prose = re.sub(r"^\s*(?:\d+[.)]|[-*])\s", " ", prose)
    out = []
    for m in FIGURE_RE.finditer(prose):
        whole, frac, unit = m[1], m[2] or "", (m[3] or "").strip()
        value = float(whole.replace(",", "") + frac)
        if unit.lower() == "k":
            value *= 1000
        plain = not unit and not frac
        if plain and (value < 10 or 1900 <= value <= 2100):
            continue  # small counts and years are too ambiguous to check
        if frac:
            decimals = len(frac) - 1
        else:
            # 743,000 may round 743,284: trailing zeros mark the precision.
            digits = whole.replace(",", "")
            decimals = -min(len(digits) - len(digits.rstrip("0")), len(digits) - 1)
        out.append((m[0].strip(), value, decimals))
    return out


def _figure_matches(value: float, decimals: int, numbers: set[float]) -> bool:
    # A figure may round a more precise source value: 77% for 76.8, 6.4x for 6.42.
    return any(abs(round(n, decimals) - value) < 1e-9 for n in numbers)


def _figure_issues(body: str, sources: dict[str, str], lookup, recorded: set[float]) -> list[str]:
    issues = []
    section = ""
    table_tags: list[str] = []
    numbers: dict[str, set[float]] = {}

    def nums(tag):
        if tag not in numbers:
            numbers[tag] = _numbers(lookup(sources[tag])[0])
        return numbers[tag]

    for n, line in enumerate(body.splitlines(), 1):
        if re.match(r"^#{1,6}\s", line):
            # The title and the metadata line under it are not checked.
            section = line.lstrip("#").strip().lower() if line.startswith("##") else ""
            continue
        if not section or section.startswith(SKIP_SECTIONS):
            continue
        prose = QUOTE_RE.sub(" ", line)
        tags = [t for t in _tags(prose) if t in sources]
        if line.lstrip().startswith("|"):
            # Data rows inherit citations from the table's header row.
            if not table_tags and tags:
                table_tags = tags
            tags = tags or table_tags
        else:
            table_tags = []
        have = set().union(*(nums(t) for t in tags)) if tags else set()
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\[(\"“*])", prose):
            if DERIVED_RE.search(sentence):
                continue
            for text, value, decimals in _figures(sentence):
                if _figure_matches(value, decimals, have) or _figure_matches(value, decimals, recorded):
                    continue
                where = f"the sources cited on this line ({', '.join(f'[{t}]' for t in dict.fromkeys(tags))})" \
                    if tags else "any source, because the line has no citation"
                issues.append(f"Line {n}: figure {text} is not in {where}. Cite the source that states it, "
                              "or label the calculation (derived) and log it in verification.md")
    return issues


def check_file(md: Path, saved: dict[str, list[Path]], allow_fetch: bool, cache: dict,
               strict: bool = False) -> dict:
    text = md.read_text(errors="ignore")
    head = re.search(r"^#{1,3}[ \t]*(?:Sources|References)[ \t]*:?\s*$", text, re.M | re.I)
    body = text[:head.start()] if head else text
    src_section = text[head.end():] if head else text
    sources, issues = {}, []
    for line in src_section.splitlines():
        m = SOURCE_LINE.match(line)
        if m and (urls := _urls(m[2])):
            if m[1] in sources:
                issues.append(f"Duplicate source tag [{m[1]}]")
            sources[m[1]] = urls[0]
    # Reference numbers printed in the original passage belong to the original author.
    used = set(_tags(QUOTE_RE.sub("", body)))
    for tag in sorted(used - sources.keys()):
        issues.append(f"Missing source URL for [{tag}]")

    def lookup(url):
        if url not in cache:
            txt, origin = _source_text(url, saved, allow_fetch, strict)
            cache[url] = (_quote_text(txt), origin)
        return cache[url]

    if strict:
        for tag in sorted(used & sources.keys()):
            hay, origin = lookup(sources[tag])
            if not hay:
                issues.append(f"[{tag}] {origin} for {sources[tag]}")

    rows = []
    for number, line in enumerate(body.splitlines(), 1):
        if re.search(r'["“”]', QUOTE_RE.sub("", line)):
            issues.append(f"Line {number} has unmatched quotation marks. Keep each quote on one line.")
        for m in QUOTE_RE.finditer(line):
            quote = m[1].strip()
            rest = line[CITATION_PREFIX.match(line, m.end()).end():]
            group = TAGS_RE.match(rest)
            if group:
                tag = TAG_RE.search(group[1])[0]
                url = sources.get(tag)
            elif URL_RE.match(rest):
                url = next(iter(_urls(rest)), None)
                tag = url
            else:
                tag = url = None
            hay, origin = lookup(url) if url else ("", "missing citation or URL")
            score = _quote_score(quote, hay) if hay else -1
            status = ("uncited" if not tag else "source unavailable" if not hay else
                      "exact" if score == 100 else "close" if score >= 92 else "NOT FOUND")
            rows.append(dict(line=number, quote=quote, tag=tag, url=url, status=status, score=score, origin=origin))
    if not rows:
        issues.append('No checkable quotes. Include "exact words" [S1] for key evidence.')
    if strict and md.parent.name == "notes":
        # A quote in the first finding must not cover all the other findings.
        in_findings = False
        pending = set()
        finding = None
        quoted = {row["line"] for row in rows}
        for n, line in enumerate(body.splitlines(), 1):
            if re.match(r"^#{1,3}\s", line):
                if not line.startswith("### "):
                    in_findings = line.strip().lower() == "## findings"
                    finding = None
                elif in_findings:
                    finding = n
                    pending.add(n)
            elif n in quoted:
                pending.discard(finding)
        for n in sorted(pending):
            issues.append(f"Finding on line {n} needs its own quoted evidence")
    if strict and md.name == "report.md":
        verification = md.parent / "verification.md"
        recorded = _numbers(verification.read_text(errors="ignore")) if verification.is_file() else set()
        issues.extend(_figure_issues(body, sources, lookup, recorded))
    return dict(file=md, body=body, sources=sources, issues=issues, rows=rows)


def _claim_issues(ws: Path, report: dict) -> list[str]:
    """Cross-check the review table and report by URL, independent of local source numbering."""
    verification = ws / "verification.md"
    if not verification.is_file():
        return ["Missing verification.md"]
    claims, issues = {}, []
    for n, line in enumerate(verification.read_text().splitlines(), 1):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        cid = cells[0]
        if not re.fullmatch(r"C\d+", cid):
            continue
        if len(cells) != 6 or not all(cells):
            issues.append(f"verification.md line {n} needs ID, claim, verdict, origins, challenge and evidence")
            continue
        _, _, verdict, _, _, evidence = cells
        if cid in claims:
            issues.append(f"Duplicate verification ID {cid}")
        if verdict not in {"Verified", "Limited", "Disputed", "Drop"}:
            issues.append(f"{cid} has unresolved verdict {verdict}")
        urls = {_url_key(u) for u in _urls(evidence)}
        if verdict != "Drop" and not urls:
            issues.append(f"{cid} needs a primary evidence URL in the last column")
        claims[cid] = (verdict, urls)
    if not claims:
        issues.append("No verification rows found (expected | C1 | claim | verdict | origins | challenge | URLs |)")

    in_findings = False
    findings = 0
    seen = set()
    quote_urls = {}
    for row in report["rows"]:
        if row["url"]:
            quote_urls.setdefault(row["line"], set()).add(_url_key(row["url"]))
    for n, line in enumerate(report["body"].splitlines(), 1):
        if re.match(r"^#{1,2}\s+", line):
            in_findings = line.strip().lower() == "## key findings"
            continue
        ids = re.findall(r"<!--\s*(C\d+)\s*-->", line)
        if in_findings and line.strip():
            findings += 1
            if n not in quote_urls:
                issues.append(f"Line {n} needs a verbatim quote with its source tag")
            elif ids and not any(quote_urls[n] & claims[cid][1] for cid in ids if cid in claims):
                issues.append(f"Line {n} needs a quote from the reviewed evidence")
            if not ids:
                issues.append(f"Line {n} needs a verification ID such as <!-- C1 -->")
        if not ids:
            continue
        prose = QUOTE_RE.sub("", line)
        cited = {_url_key(report["sources"][t]) for t in _tags(prose) if t in report["sources"]}
        for cid in ids:
            seen.add(cid)
            if cid not in claims or claims[cid][0] == "Drop":
                issues.append(f"Line {n} uses unknown or dropped claim {cid}")
                continue
            missing = claims[cid][1] - cited
            if missing:
                issues.append(f"Line {n} lacks reviewed evidence for {cid}: {', '.join(sorted(missing))}")
            if claims[cid][0] in {"Limited", "Disputed"} and not re.search(
                    rf"\b{claims[cid][0]}\b", prose, re.I):
                issues.append(f"Line {n} must label {cid} as {claims[cid][0]}")
    if not findings:
        issues.append("Missing or empty ## Key findings section")
    for cid, (verdict, _) in claims.items():
        if verdict != "Drop" and cid not in seen:
            issues.append(f"{cid} missing from report. Link the finding or record Drop in verification.md.")
    return issues


def audit(target: str, allow_fetch: bool = True, write: bool = True, strict: bool = False) -> tuple[str, bool]:
    p = Path(target).expanduser().resolve()
    if p.is_dir():
        ws = p
        files = sorted((p / "notes").glob("*.md"))
        if (p / "report.md").is_file():
            files.append(p / "report.md")
    else:
        ws = p.parent.parent if p.parent.name == "notes" else p.parent
        files = [p] if p.is_file() else []
    if not files:
        return f"FAIL — No notes or report found in {p}", False
    saved, cache = _sources_index(ws), {}
    results = [check_file(f, saved, allow_fetch, cache, strict) for f in files]
    if strict and p.is_dir() and files[-1] == ws / "report.md":
        results[-1]["issues"].extend(_claim_issues(ws, results[-1]))
    tally = Counter(r["status"] for res in results for r in res["rows"])
    total = sum(tally.values())
    passed = total == tally["exact"] and not any(res["issues"] for res in results)
    status = "PASS" if passed else "REVIEW REQUIRED"
    mode = "strict, saved sources only" if strict else "quote check"
    out = [f"# Citation check — {status} ({mode})\n",
           f"{total} quotes checked across {len(files)} file(s): "
           f"{tally['exact']} exact, {tally['close']} close, {tally['NOT FOUND']} not found, "
           f"{tally['source unavailable']} source unavailable, {tally['uncited']} uncited.\n",
           "Only exact matches count. Check context, omissions, independence and claim accuracy separately.\n"]
    for res in results:
        rows = res["rows"]
        exact = sum(r["status"] == "exact" for r in rows)
        out.append(f"## {res['file'].relative_to(ws)}: {exact}/{len(rows)} exact")
        out.extend(f"- {issue}" for issue in res["issues"])
        for r in rows:
            if r["status"] == "exact":
                continue
            score = f", similarity {r['score']}%" if r["score"] >= 0 else ""
            out.append(f"- Line {r['line']} **{r['status']}**{score} [{r['tag'] or '?'}] "
                       f"({r['origin']}): {r['quote'][:160]}")
        out.append("")
    report = "\n".join(out)
    if write and p.is_dir():
        (ws / "citation-check.md").write_text(report)
        report += f"\n(written to {ws / 'citation-check.md'})"
    return report, passed


def check_citations(target: str, allow_fetch: bool = True, write: bool = True, strict: bool = False) -> str:
    return audit(target, allow_fetch, write, strict)[0]
