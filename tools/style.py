"""Style check for research reports, based on ASD-STE100 (Simplified Technical English), Issue 9.

The full specification also restricts vocabulary to an approved dictionary. Research needs domain words,
so this check keeps the structural rules that make text easy to read and leaves vocabulary to the writer
("80% of the way to ASD-STE100").

Hard rules (they count against the score):
  6.3  Descriptive sentences: a maximum of 25 words.
  5.1  Instructions: a maximum of 20 words (sections such as "Implications" or "What to do").
  6.6  No paragraph has more than six sentences.
  8.1  No semicolons.
  4.2  No contractions.
Soft rules (reported; they count only at --level strict):
  3.6  Use the active voice. The passive is allowed only when the agent is unknown.
  3.5  Use the "-ing" form only in technical nouns.

Word count follows rules 8.5-8.7: text in parentheses, a number with its unit, an abbreviation and a
hyphenated word each count as one word. Verbatim quotations, citation tags, URLs, headings, tables,
code and the Sources section are not checked. Quotations must stay word-for-word for check_citations.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

DESCRIPTIVE_MAX = 25
INSTRUCTION_MAX = 20
PARAGRAPH_MAX = 6
TARGETS = {"ste": 0.80, "strict": 1.0}
INSTRUCTION_SECTIONS = re.compile(r"implication|what to do|recommendation|next step|action|how to", re.I)
STOP_SECTIONS = re.compile(r"^#{1,3}\s*(sources|references|bibliography)\b", re.I)

UNITS = set("""% %pt pp mg g kg lb lbs km m cm mm nm um ml l kwh mwh gwh twh wh kw mw gw w v a mah hz khz mhz ghz
s ms min h hr hrs d wk wks mo yr yrs x usd eur gbp rmb yuan $ € £ psi bar pa kpa mpa °c °f k gb mb tb kb
ppm ppb bp bps fold""".split())
PASSIVE = re.compile(
    r"\b(?:am|is|are|was|were|be|been|being)\s+(?:\w+ly\s+|not\s+)?"
    r"(\w+ed|known|shown|given|taken|made|done|seen|found|built|written|held|led|kept|told|paid|sold|"
    r"brought|bought|thought|caught|taught|left|lost|met|sent|spent|won|chosen|driven|drawn|grown|hidden|"
    r"risen|spoken|sworn|thrown|worn|broken|forgotten|begun|understood|withdrawn|set|put|cut|run|read)\b",
    re.I)
ING_OK = set("""during something nothing anything everything thing things bring brings string strings spring
king ring rings wing wings morning evening ceiling building buildings funding pricing training meeting
meetings setting settings opening openings lighting routing servicing missing remaining mating
following including according regarding concerning""".split())
CONTRACTION = re.compile(r"\b(?:\w+n't|\w+'(?:re|ve|ll|m|d)|(?:it|that|there|here|what|who|let|he|she)'s)\b", re.I)
ABBREV = re.compile(r"\b(?:e\.g|i\.e|vs|etc|et al|approx|incl|fig|no|vol|pp|cf|u\.s|u\.k|dr|mr|ms|st|jan|feb|mar|"
                    r"apr|jun|jul|aug|sep|sept|oct|nov|dec)\.", re.I)


@dataclass
class Sentence:
    line: int
    section: str
    text: str           # original sentence (for display)
    words: int
    limit: int
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    """Prepare prose for counting: quotes, parentheses and URLs become one token each; markup goes."""
    t = re.sub(r"<!--.*?-->", " ", text)
    t = re.sub(r"`[^`]*`", " CODE ", t)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)            # [text](url) -> text
    t = re.sub(r"https?://\S+|<https?://[^>]+>", " URL ", t)
    t = re.sub(r"\[\s*(?:S?\d+(?:\s*[,;–-]\s*S?\d+)*)\s*\]", " ", t)  # citation tags
    t = re.sub(r"[\"\u201c][^\"\u201c\u201d]*[\"\u201d]", " QUOTE ", t)  # verbatim quotes: one word, unchecked
    t = re.sub(r"\([^()]*\)", " PAREN ", t)                     # rule 8.5
    t = re.sub(r"\*\*|__|(?<!\w)[*_](?!\s)|(?<!\s)[*_](?!\w)", "", t)
    return re.sub(r"\s+", " ", t).strip()


def count_words(clean: str) -> int:
    toks = [w for w in clean.split(" ") if re.search(r"[\w$€£%]", w)]
    n, i = 0, 0
    while i < len(toks):
        n += 1
        # rule 8.6: a number together with its unit is one word (15 mg, 2.4 mg, $80/kWh, 20 %)
        if re.fullmatch(r"[~≈<>±$€£-]?[\d.,]+[%x]?", toks[i]) and i + 1 < len(toks) \
                and toks[i + 1].lower().strip(".,:") in UNITS:
            i += 1
        i += 1
    return n


def split_sentences(text: str) -> list[str]:
    protected = ABBREV.sub(lambda m: m.group(0).replace(".", "§"), text)
    protected = re.sub(r"(\d)\.(\d)", r"\1§\2", protected)       # decimals
    protected = re.sub(r"\b([A-Z])\.(?=[A-Z]\.|\s[A-Z][a-z])", r"\1§", protected)  # initials
    parts = re.split(r"(?<=[.!?])\s+(?=[\"'(\[*A-Z0-9])|(?<=[.!?][\"')\]])\s+", protected)
    return [p.replace("§", ".").strip() for p in parts if p.strip()]


def _paragraphs(md: str):
    """Yield (start_line, section, text) for each prose paragraph or list item."""
    section, buf, start, in_code = "", [], 0, False
    for i, raw in enumerate(md.splitlines(), 1):
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if STOP_SECTIONS.match(line):
            break
        if line.startswith("#"):
            if buf:
                yield start, section, " ".join(buf)
            buf, section = [], line.lstrip("# ").strip()
            continue
        item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)", line)
        if not line.strip() or line.lstrip().startswith("|") or item:
            if buf:
                yield start, section, " ".join(buf)
            buf = []
            if item:
                buf, start = [item.group(1)], i
            continue
        if line.lstrip().startswith(">"):
            line = line.lstrip("> ")
        if not buf:
            start = i
        buf.append(line.strip())
    if buf:
        yield start, section, " ".join(buf)


def analyze(md: str, level: str = "ste") -> dict:
    sentences: list[Sentence] = []
    long_paragraphs = []
    for line, section, para in _paragraphs(md):
        if re.fullmatch(r"\*[^*]+\*", para.strip()):      # italic byline such as *2026-12-21 · depth*
            continue
        limit = INSTRUCTION_MAX if INSTRUCTION_SECTIONS.search(section) else DESCRIPTIVE_MAX
        sents = split_sentences(re.sub(r"\*\*|__", "", para))   # bold leads hide the full stop
        if len(sents) > PARAGRAPH_MAX:
            long_paragraphs.append((line, section, len(sents)))
        for s in sents:
            clean = _clean(s)
            words = count_words(clean)
            if words < 3:
                continue  # labels and fragments
            st = Sentence(line, section, s, words, limit)
            if words > limit:
                st.hard.append(f"{words} words (max {limit}, rule {'5.1' if limit == INSTRUCTION_MAX else '6.3'})")
            if ";" in clean:
                st.hard.append("semicolon (rule 8.1)")
            if CONTRACTION.search(clean):
                st.hard.append("contraction (rule 4.2)")
            if m := PASSIVE.search(clean):
                st.soft.append(f"passive '{m.group(0)}' (rule 3.6)")
            ings = [w for w in re.findall(r"\b[a-z]+ing\b", clean) if w not in ING_OK]
            if ings:
                st.soft.append(f"-ing form '{ings[0]}' (rule 3.5)")
            if level == "strict":
                st.hard += st.soft
                st.soft = []
            sentences.append(st)
    ok = [s for s in sentences if not s.hard]
    return {"sentences": sentences, "ok": ok, "long_paragraphs": long_paragraphs,
            "score": len(ok) / len(sentences) if sentences else 1.0,
            "target": TARGETS.get(level, 0.8), "level": level}


def check_style(path: str, level: str = "ste", show: int = 25) -> str:
    p = Path(path).expanduser()
    if p.is_dir():
        p = p / "report.md"
    if not p.exists():
        return f"No such file: {p}"
    r = analyze(p.read_text(errors="ignore"), level)
    sents = r["sentences"]
    if not sents:
        return f"No prose sentences found in {p}."
    lengths = [s.words for s in sents]
    passed = r["score"] >= r["target"] and not r["long_paragraphs"]
    soft = [s for s in sents if s.soft]
    out = [
        f"# Style check (ASD-STE100, level {level}): {'PASS' if passed else 'REWRITE NEEDED'}",
        f"{p}",
        f"{len(r['ok'])}/{len(sents)} sentences ({r['score']:.0%}) meet every hard rule. Target: {r['target']:.0%}, "
        f"and no paragraph over {PARAGRAPH_MAX} sentences.",
        f"Sentence length: median {statistics.median(lengths):.0f} words, longest {max(lengths)}. "
        f"{sum(w <= 20 for w in lengths) / len(lengths):.0%} are 20 words or fewer, "
        f"{sum(w <= 25 for w in lengths) / len(lengths):.0%} are 25 or fewer.",
    ]
    bad = sorted((s for s in sents if s.hard), key=lambda s: -s.words)
    if bad:
        out.append(f"\n## Sentences to rewrite ({len(bad)}, longest first)")
        out.append("Split each into short sentences with one idea each. Keep quotations, numbers and citation tags unchanged.")
        for s in bad[:show]:
            txt = s.text if len(s.text) <= 260 else s.text[:257] + "…"
            out.append(f"- line {s.line} [{'; '.join(s.hard)}]: {txt}")
        if len(bad) > show:
            out.append(f"- … and {len(bad) - show} more")
    if r["long_paragraphs"]:
        out.append("\n## Paragraphs over six sentences (rule 6.6): divide each one by topic")
        out += [f"- line {ln} ({sec or 'top'}): {n} sentences" for ln, sec, n in r["long_paragraphs"]]
    if soft:
        out.append(f"\n## Advisory ({len(soft)} sentences): prefer the active voice and avoid -ing verbs")
        out += [f"- line {s.line} [{'; '.join(s.soft)}]: {s.text[:160]}" for s in soft[:8]]
    return "\n".join(out)
