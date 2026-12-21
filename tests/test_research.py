# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["mcp==2.4.0", "rapidfuzz>=3.10"]
# ///
"""Offline regression tests for fetching, passage retrieval and evidence review."""

import asyncio
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import evidence
import mcp_server
import web


URL = "https://example.org/study(1)?id=Ab"
FINAL = "https://example.org/Paper"
OTHER = "https://example.org/other"
TEXT = "The response rate in the study group was 15% after four weeks."
REPORT = f"""# Findings
## Key findings
- Limited to the study group. "{TEXT}" [3] <!-- C1 -->
## Sources
[3] Study. <{URL}>
"""
REVIEW = f"""# Verification
| ID | Claim | Verdict | Origins | Challenge | Evidence |
|---|---|---|---|---|---|
| C1 | Four-week response | Limited | Trial A | No replication | {URL} |
| C2 | Long-term effect | Drop | Trial A | Too short | none |
"""


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ws = Path(temp.name)
        self.sources = self.ws / "sources"
        self.notes = self.ws / "notes" / "01.md"
        self.notes.parent.mkdir()
        self.report = self.ws / "report.md"
        self.review = self.ws / "verification.md"
        self.report.write_text(REPORT)
        self.review.write_text(REVIEW)
        self.save(web.Page(URL, final_url=FINAL, text=TEXT, title="Study"),
                  web.Page(OTHER, text="Independent study", title="Study"))
        self.note(f'“{TEXT}” [S1]')

    def save(self, *pages):
        return web.run_captured(lambda _: web.save_pages(pages, self.sources, 100))

    def note(self, line, url=FINAL):
        self.notes.write_text(f"{line}\n## Sources\n- [S1] Study | {url}\n")

    def audit(self, target=None):
        return evidence.audit(str(target or self.ws), strict=True, write=False)

    def test_saved_pages_keep_redirects_and_distinguish_identical_titles(self):
        self.assertEqual(len(list(self.sources.glob("*.md"))), 2)
        self.assertIn("Retrieved UTC:", next(self.sources.glob("*study*.md")).read_text())
        with patch.object(web, "cache_get", side_effect=AssertionError), patch.object(web, "fetch", side_effect=AssertionError):
            report, ok = self.audit()
        self.assertTrue(ok, report)
        self.assertIn("2 exact", report)

    def test_versioned_arxiv_is_preserved(self):
        self.assertEqual(web.rewrite_url("https://arxiv.org/abs/2101.12345v2"), "https://arxiv.org/pdf/2101.12345v2")

    def test_partial_errors_and_legacy_warning_pages_are_not_evidence(self):
        failure = web.Page("https://example.org/error", error="BLOCKED", text=TEXT)
        self.assertIn("FAILED", self.save(failure))
        (self.sources / "legacy.md").write_text(web.render(failure, 0))
        self.note(f'"{TEXT}" [S1]', failure.url)
        self.assertIn("source unavailable", self.audit(self.notes)[0])
        self.assertEqual(len(evidence.load_targets([str(self.sources)])), 2)

    def test_cookie_walls_are_blocked_not_evidence(self):
        wall = web.Page("https://pubmed.ncbi.nlm.nih.gov/1/", title="Cookies must be enabled",
                        text="Cookies must be enabled Enable cookies for pubmed.ncbi.nlm.nih.gov and reload this page to continue.")
        self.assertTrue(web.needs_browser(wall))
        self.assertIn("BLOCKED", web.mark_blocked(wall).error)

    def test_no_cache_and_live_browser_before_archive(self):
        blocked = web.Page(URL, status=403, text="denied " * 100, error="forbidden")
        with (patch.object(web, "fetch_http", return_value=blocked),
              patch.object(web, "cache_get", side_effect=AssertionError),
              patch.object(web, "cache_put"),
              patch.object(web.Browser, "fetch", return_value=web.Page(URL, text=TEXT)),
              patch.object(web, "try_wayback", side_effect=AssertionError)):
            result = asyncio.run(mcp_server.web_fetch_many([URL], str(self.ws / "fresh"), refresh=True))
        self.assertIn(TEXT, result)

    def test_mismatched_values_and_near_matches_fail(self):
        for quote in [TEXT.replace("15%", "16%"), "5%", "15.0%", "not " + TEXT, "...", "15% ... study group",
                      "The response ... no ... four weeks", "study group ... study group"]:
            with self.subTest(quote=quote):
                self.note(f'"{quote}" [S1]')
                self.assertFalse(self.audit()[1])
        self.note(f'"{TEXT.replace("15%", "16%")}" [S1]')
        self.assertIn("**close**", self.audit()[0])

    def test_numeric_context_and_units(self):
        for source, quote in [("-5%", "5%"), ("0.5%", "5%"), (">5%", "5%"), ("5 mW", "5 MW"),
                              ("m²", "m2"), ("1.23", "1.2"), ("12,345", "345")]:
            with self.subTest(source=source):
                self.assertLess(evidence._quote_score(quote, evidence._quote_text(source)), 100)

    def test_ordered_omissions_and_typography(self):
        self.note('“The  **response** […] 15% ... four weeks” [S1]')
        self.assertTrue(self.audit()[1], self.audit()[0])

    def test_unattached_quotes_do_not_borrow_next_citation(self):
        self.note('"15%" unrelated sentence [S1]. "study group"\n- Next item [S1]')
        self.assertIn("2 uncited", self.audit()[0])

    def test_missing_duplicate_and_unavailable_sources(self):
        for extra in ["[S9]", "[S2]\n## Sources\n[S2] https://example.org/paper",
                      "[S1]\n## Sources\n[S1] https://example.org/paper"]:
            with self.subTest(extra=extra):
                self.note(f'"{TEXT}" [S1] {extra}')
                self.assertFalse(self.audit()[1])

    def test_strict_does_not_use_cache_for_paraphrases_or_ignore_ambiguous_snapshots(self):
        self.note(f'"{TEXT}" [S1]. Paraphrase [S2]')
        self.notes.write_text(self.notes.read_text() + f"[S2] {URL.lower()}\n")
        with patch.object(web, "cache_get", side_effect=AssertionError):
            self.assertIn("no saved snapshot", self.audit()[0])
        self.save(web.Page(FINAL, title="New edition", text="Different result"))
        self.assertIn("conflicting snapshots", self.audit()[0])

    def test_report_mapping_after_renumbering(self):
        for edit, expected in [("<!-- C2 -->", "dropped"), ("<!-- C8 -->", "unknown"), ("", "verification ID")]:
            self.report.write_text(REPORT.replace("<!-- C1 -->", edit))
            self.assertIn(expected, self.audit()[0])
        self.report.write_text(REPORT.replace("Limited", "Applies"))
        self.assertIn("must label", self.audit()[0])
        self.report.write_text(REPORT)
        self.review.write_text(REVIEW.replace(URL, OTHER))
        self.assertIn("lacks reviewed evidence", self.audit()[0])

    def test_unrelated_quote_with_reviewed_tag_elsewhere_on_line(self):
        self.report.write_text(REPORT.replace(f'"{TEXT}" [3]', '"Independent study" [4] [3]')
                               + f"[4] Second source {OTHER}\n")
        self.assertIn("quote from the reviewed evidence", self.audit()[0])

    def test_reference_numbers_inside_quotes_belong_to_original_author(self):
        self.save(web.Page("https://example.org/third", text="See reference [54] for details."))
        self.note('"See reference [54] for details." [S1]', "https://example.org/third")
        self.assertTrue(self.audit()[1])

    def test_disputed_claim_requires_both_reviewed_sources(self):
        self.review.write_text(REVIEW.replace("Limited", "Disputed").replace(URL, f"{URL} {OTHER}"))
        self.report.write_text(REPORT.replace("Limited", "Disputed") + f"[4] Second source {OTHER}\n")
        self.assertIn("lacks reviewed evidence", self.audit()[0])
        self.report.write_text(self.report.read_text().replace("[3] <!--", "[3][4] <!--"))
        self.assertTrue(self.audit()[1], self.audit()[0])

    def test_report_figures_must_come_from_cited_sources_or_review(self):
        self.save(web.Page("https://example.org/lancet", text="Weight fell by 12·8% among 743,153 adults."))
        sources = f"[3] Study. <{URL}>\n[5] Lancet. https://example.org/lancet\n"
        for body, ok in [("The rate was 15% after four weeks [3].", True),
                         ("The rate was 16% after four weeks [3].", False),
                         ("The rate was 15.0% [3].", True),
                         ("Weight fell 12.8% in 743,000 adults [5].", True),
                         ("Weight fell 12.8% in 744,000 adults [5].", False),
                         ("Weight fell 13% [5].", True),
                         ("It fell 12.8% [3].", False),
                         ("The rate was 15% [3]. That is 1.07 times the control (derived).", True),
                         ("The rate was 15% [3]. That is 1.07 times the control.", False),
                         ("| Rate [3] | Weeks |\n|---|---|\n| 15% | four |", True),
                         ("| Rate [3] | Weeks |\n|---|---|\n| 17% | four |", False),
                         ("See note 01, finding 12, and table 14 [3].", True),
                         ("Twenty-two of 40 sites responded.", False)]:
            with self.subTest(body=body):
                self.report.write_text(REPORT.replace("## Sources\n", f"## Detail\n{body}\n## Sources\n")
                                       .replace(f"[3] Study. <{URL}>\n", sources))
                report, passed = self.audit()
                self.assertEqual(passed, ok, report)
        # A calculation logged by the reviewer passes without a label.
        self.report.write_text(REPORT.replace("## Sources\n", "## Detail\nThat is 1.07 times the control [3].\n"
                                                             "## Sources\n"))
        self.assertFalse(self.audit()[1])
        self.review.write_text(REVIEW + "\n## Corrections and calculations\n- 1.07 = 16 / 15\n")
        self.assertTrue(self.audit()[1], self.audit()[0])
        self.report.write_text(REPORT.replace("## Sources\n", "## Methodology\nWe read 40 sources.\n## Sources\n"))
        self.assertTrue(self.audit()[1], self.audit()[0])

    def test_review_missing_duplicate_pending_or_unused(self):
        for review in ["", REVIEW + REVIEW, REVIEW.replace("Drop", "Pending"),
                       REVIEW.replace("Drop", "Verified").replace("none", URL)]:
            self.review.write_text(review)
            self.assertFalse(self.audit()[1])
        self.review.unlink()
        self.assertIn("Missing verification.md", self.audit()[0])

    def test_each_note_finding_needs_its_own_evidence(self):
        self.note(f'## Findings\n### First\n"{TEXT}" [S1]\n### Second\nUnquoted [S1]\n'
                  f'## Conflicts\n"{TEXT}" [S1]')
        self.assertIn("Finding on line 4 needs its own quoted evidence", self.audit()[0])

    def test_notes_only_and_empty_runs(self):
        self.report.unlink()
        self.review.unlink()
        self.assertTrue(self.audit()[1])
        self.note("A finding [S1]")
        self.assertFalse(self.audit()[1])
        self.notes.unlink()
        self.assertFalse(self.audit()[1])

    def test_cli_and_mcp_agree(self):
        for expected in (0, 1):
            if expected:
                self.note('"false" [S1]')
            cli = subprocess.run([sys.executable, str(TOOLS / "web.py"), "check", str(self.ws), "--strict"],
                                 text=True, capture_output=True)
            self.assertEqual(cli.returncode, expected, cli.stderr)
            mcp = asyncio.run(mcp_server.check_citations(str(self.ws), strict=True))
            self.assertEqual(cli.stdout.strip(), mcp.strip())
            self.assertTrue(mcp.startswith((self.ws / "citation-check.md").read_text()))


class Retrieval(unittest.TestCase):
    def test_long_line_tail_and_real_line_numbers(self):
        doc = evidence.Doc("Paper", "", "a.md", "First\n\n\n\n" + "word " * 1200 + "résumé", 6)
        output = evidence.find_passages("résumé", [], docs=[doc])
        self.assertIn("a.md:10-10", output)
        self.assertIn("résumé", output)

    def test_broad_search_limits_repeated_urls(self):
        docs = [evidence.Doc("A", URL, "a.md", "effect " * 600, 1),
                evidence.Doc("A copy", URL, "b.md", "effect " * 400, 1),
                evidence.Doc("B", OTHER, "c.md", "small effect", 1)]
        result = evidence.find_passages("effect", [], k=2, docs=docs, max_per_source=1)
        self.assertIn("c.md", result)
        self.assertEqual(result.count(URL), 1)


if __name__ == "__main__":
    unittest.main()
