"""PubMed and PubMed Central records as Markdown, from NCBI's E-utilities XML.

PMC and PubMed show bots a cookie or reCAPTCHA wall, but NCBI publishes the same records through an
official API. This module only maps URLs and parses XML. web.py does the fetching.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

# Only pages that show the article itself. Supplements, figures and versioned IDs (PMC123.2) take the normal route.
_PMC_URL = re.compile(r"https?://(?:pmc\.ncbi\.nlm\.nih\.gov/articles|(?:www\.)?ncbi\.nlm\.nih\.gov/pmc/articles|"
                      r"europepmc\.org/articles?(?:/pmc)?)/PMC(\d+)(?:/pdf(?:/[^/?#]*)?)?/?(?:[?#].*)?$", re.I)
_PUBMED_URL = re.compile(r"https?://(?:pubmed\.ncbi\.nlm\.nih\.gov|(?:www\.)?ncbi\.nlm\.nih\.gov/pubmed|"
                         r"europepmc\.org/article/med)/(\d+)/?(?:[?#].*)?$", re.I)

_BLOCKS = {"p", "sec", "title", "list", "table-wrap", "table-wrap-group", "fig", "fig-group", "boxed-text",
           "disp-quote", "disp-formula", "def-list", "fn-group", "fn", "ack", "app", "app-group", "notes", "glossary"}
_NOTICES = {"RetractionIn": "RETRACTED, see", "PartialRetractionIn": "PARTLY RETRACTED, see",
            "ExpressionOfConcernIn": "EXPRESSION OF CONCERN, see", "ErratumIn": "Erratum in",
            "CorrectedandRepublishedIn": "Corrected and republished in", "UpdateIn": "Updated in",
            "RetractionOf": "This is a retraction notice for"}


def record_id(url: str) -> tuple[str, str] | None:
    """('pmc' | 'pubmed', id) when the URL is an article page that the API can serve."""
    if m := _PMC_URL.match(url):
        return "pmc", m[1]
    if m := _PUBMED_URL.match(url):
        return "pubmed", m[1]
    return None


# ---------------------------------------------------------------- inline text


def _raw(el: ET.Element) -> str:
    out = [el.text or ""]
    for child in el:
        out += [_inline(child), child.tail or ""]
    return "".join(out)


def _inline(el: ET.Element) -> str:
    tag = el.tag.rsplit("}", 1)[-1]
    if tag == "xref" and el.get("ref-type") == "bibr":
        # Reference numbers must not merge into the text: "in 2020" + "12" is not "in 202012".
        label = " ".join(_raw(el).replace("^", "").split()).strip("[]() ")
        return f"[{label}]" if label else ""
    if tag == "sup":
        text = _raw(el).strip()
        # Keep exponents apart from their base (10^6), but leave [12] and footnote letters alone.
        return "^" + text if re.fullmatch(r"[-−+]?\d+", text) else text
    if tag == "alternatives":  # the same formula in several encodings
        best = next((c for c in el if c.tag.endswith("}math")), el[0] if len(el) else None)
        return _inline(best) if best is not None else ""
    if tag == "tex-math":
        return re.sub(r".*\\begin\{document\}|\\end\{document\}.*", "", el.text or "", flags=re.S)
    if tag == "break":
        return " "
    if tag in ("name", "string-name"):  # often no space between surname and initials
        return " ".join(" ".join(el.itertext()).replace(" ,", ",").split())
    return _raw(el)


def _text(el: ET.Element | None) -> str:
    return " ".join(_inline(el).split()) if el is not None else ""


# ---------------------------------------------------------------- PMC full text (JATS)


def _table(table: ET.Element) -> list[str]:
    """Lay cells out on a grid, so that merged cells do not shift values under the wrong column."""
    grid: dict[tuple[int, int], str] = {}
    rows = list(table.iter("tr"))
    for r, tr in enumerate(rows):
        c = 0
        for cell in tr:
            if cell.tag not in ("td", "th"):
                continue
            while (r, c) in grid:
                c += 1
            text = _text(cell).replace("|", "\\|")
            across, down = (int(cell.get(k) or 1) if (cell.get(k) or "1").isdigit() else 1
                            for k in ("colspan", "rowspan"))
            for dr in range(max(down, 1)):
                for dc in range(max(across, 1)):
                    # Repeat a group heading over its columns. A merged data cell appears once in its row.
                    grid.setdefault((r + dr, c + dc), text if dc == 0 or cell.tag == "th" else "")
            c += max(across, 1)
    if not grid:
        return []
    width = max(c for _, c in grid) + 1
    lines = []
    for r in range(len(rows)):
        cells = [grid.get((r, c), "") for c in range(width)]
        if width > 1 and len(set(cells)) == 1:
            cells[1:] = [""] * (width - 1)  # a heading over the full width
        lines.append("| " + " | ".join(cells) + " |")
        if r == 0:
            lines.append("|" + "---|" * width)
    return lines


def _captioned(el: ET.Element) -> str:
    label = _text(el.find("label")).rstrip(".: ")
    caption = " ".join(_text(c) for c in el.findall("caption/*"))
    return (f"**{label}.** " if label else "") + caption


def _blocks(el: ET.Element, level: int) -> list[str]:
    tag = el.tag
    if tag == "title":
        text = _text(el)
        return [f"{'#' * min(level, 6)} {text}"] if text else []
    if tag == "table-wrap":
        out = [_captioned(el)]
        for table in el.iter("table"):
            out.append("\n".join(_table(table)))
        out += [_text(f) for f in el.findall("table-wrap-foot")]
        return out
    if tag == "fig":
        return [_captioned(el)]
    if tag == "list":
        return ["\n".join(f"- {_text(item)}" for item in el.findall("list-item"))]
    if tag == "p" and any(child.tag in _BLOCKS for child in el):
        # Some publishers nest tables and lists inside a paragraph.
        out, run = [], el.text or ""
        for child in el:
            if child.tag in _BLOCKS:
                out += [run, *_blocks(child, level)]
                run = child.tail or ""
            else:
                run += _inline(child) + (child.tail or "")
        return [b if "\n" in b and b.lstrip().startswith(("|", "- ")) else " ".join(b.split()) for b in [*out, run]]
    if tag in ("p", "disp-formula") or not any(child.tag in _BLOCKS for child in el):
        return [_text(el)]
    out = []
    for child in el:
        if child.tag == "label":
            continue
        out += _blocks(child, level + 1 if child.tag == "sec" else level)
    return out


def _reference(ref: ET.Element) -> str:
    links = []
    for pid in ref.iter("pub-id"):
        value, kind = _text(pid), pid.get("pub-id-type")
        if kind == "doi":
            links.append(f"https://doi.org/{value}")
        elif kind == "pmid":
            links.append(f"https://pubmed.ncbi.nlm.nih.gov/{value}/")
    cites = [c for c in ref.iter() if c.tag in ("mixed-citation", "element-citation")]
    texts = []
    for cite in cites:
        for parent in list(cite.iter()):
            for pid in parent.findall("pub-id"):
                pid.text = ""
        # element-citation has no punctuation of its own
        texts.append(_text(cite) if cite.tag == "mixed-citation" else
                     ", ".join(t for t in (" ".join(" ".join(c.itertext()).split()) for c in cite) if t))
    return " ".join([f"[{_text(ref.find('label')).strip('[]. ') or '-'}]", *texts, *links])


def _pmc_date(meta: ET.Element) -> str:
    dates = {d.get("pub-type") or d.get("date-type") or "": d for d in meta.findall("pub-date")}
    best = next((dates[k] for k in ("epub", "pub", *dates) if k in dates), None)
    if best is None:
        return ""
    parts = [best.findtext(k, "") for k in ("year", "month", "day")]
    return "-".join(p.zfill(2) for p in parts if p.isdigit())


def parse_pmc(xml: bytes) -> dict | None:
    """Full text of one article, or None when the publisher does not share it through the API."""
    article = ET.fromstring(xml).find(".//article")
    if article is None or article.find("body") is None:
        return None
    meta = article.find("front/article-meta")
    if meta is None:
        return None
    ids = {i.get("pub-id-type"): _text(i) for i in meta.findall("article-id")}
    out = []
    for rel in meta.findall("related-article"):
        kind = (rel.get("related-article-type") or "").replace("-", " ")
        if re.search(r"retract|concern|correct|errat", kind):
            href = next((v for k, v in rel.attrib.items() if k.endswith("href")), "")
            out.append(f"**Notice: {kind}** {href}".strip())
    if "retract" in (article.get("article-type") or ""):
        out.append(f"**Notice: this record is a {article.get('article-type')}**")
    if ids.get("doi"):
        out.append(f"DOI: https://doi.org/{ids['doi']}")
    for abstract in meta.findall("abstract"):
        if abstract.find("title") is None:
            out.append("## Abstract")
        out += _blocks(abstract, 2)
    for child in article.find("body"):
        out += _blocks(child, 2)
    for floats in article.findall("floats-group"):
        for child in floats:
            out += _blocks(child, 2)
    disclosures = [t for t in map(_text, meta.findall("author-notes/fn")) if t]
    if disclosures:
        out += ["## Author notes and disclosures", *disclosures]
    back = article.find("back")
    refs = []
    for child in back if back is not None else []:
        if child.tag == "ref-list":
            refs += [_reference(r) for r in child.iter("ref")]
        else:
            if child.tag in ("ack", "fn-group", "glossary") and child.find("title") is None:
                out.append({"ack": "## Acknowledgements", "fn-group": "## Notes", "glossary": "## Glossary"}[child.tag])
            out += _blocks(child, 2)
    if refs:
        out += ["## References", "\n".join(refs)]
    authors = [" ".join(filter(None, (c.findtext("name/given-names"), c.findtext("name/surname"))))
               or _text(c.find("collab"))
               for c in meta.findall("contrib-group/contrib") if c.get("contrib-type") in (None, "author")]
    return {"title": _text(meta.find("title-group/article-title")), "author": "; ".join(filter(None, authors)),
            "date": _pmc_date(meta), "site": _text(article.find("front/journal-meta//journal-title")),
            "text": "\n\n".join(b.strip() for b in out if b.strip())}


# ---------------------------------------------------------------- PubMed abstracts


def parse_pubmed(xml: bytes) -> dict | None:
    """Abstract, identifiers and any retraction or correction notices, or None when there is no abstract."""
    record = ET.fromstring(xml).find("PubmedArticle")
    article = record.find("MedlineCitation/Article") if record is not None else None
    if article is None or article.find("Abstract/AbstractText") is None:
        return None
    out = []
    for note in record.findall("MedlineCitation/CommentsCorrectionsList/CommentsCorrections"):
        if label := _NOTICES.get(note.get("RefType")):
            pmid = note.findtext("PMID")
            link = f" https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else ""
            out.append(f"**{label}:** {_text(note.find('RefSource'))}{link}")
    # Only this record's own IDs: the reference list also holds ArticleId elements.
    ids = {i.get("IdType"): _text(i) for i in record.findall("PubmedData/ArticleIdList/ArticleId")}
    if ids.get("doi"):
        out.append(f"DOI: https://doi.org/{ids['doi']}")
    if ids.get("pmc"):
        out.append(f"Full text: https://pmc.ncbi.nlm.nih.gov/articles/{ids['pmc']}/")
    kinds = [_text(t) for t in article.findall("PublicationTypeList/PublicationType")]
    if kinds:
        out.append("Publication type: " + ", ".join(kinds))
    out.append("## Abstract")
    for part in article.findall("Abstract/AbstractText"):
        label = part.get("Label")
        out.append((f"**{label}:** " if label else "") + _text(part))
    authors = [" ".join(filter(None, (a.findtext("ForeName"), a.findtext("LastName")))) or a.findtext("CollectiveName", "")
               for a in article.findall("AuthorList/Author")]
    # ArticleDate is the electronic publication date. The journal issue can be months later.
    date = article.find("ArticleDate")
    if date is None:
        date = article.find("Journal/JournalIssue/PubDate")
    parts = [date.findtext(k, "") for k in ("Year", "Month", "Day")] if date is not None else []
    months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
    parts = [str(months.index(p.lower()) + 1) if p.lower() in months else p for p in parts]
    return {"title": _text(article.find("ArticleTitle")), "author": "; ".join(filter(None, authors)),
            "date": "-".join(p.zfill(2) for p in parts if p), "site": _text(article.find("Journal/Title")),
            "text": "\n\n".join(b for b in out if b.strip())}
