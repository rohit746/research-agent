# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["mcp==2.4.0", "rapidfuzz>=3.10"]
# ///
"""Offline tests for the ASD-STE100 (STE80) style check."""

import asyncio
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import style


def words(n: int, start: str = "Word") -> str:
    return " ".join([start] + ["word"] * (n - 1)) + "."


class WordCount(unittest.TestCase):
    def count(self, text):
        return style.count_words(style._clean(text))

    def test_number_with_unit_is_one_word(self):  # rule 8.6
        self.assertEqual(self.count("They took 2.4 mg each week"), 5)
        self.assertEqual(self.count("Loss was 15 % on average"), 5)

    def test_parentheses_quote_and_hyphen_are_one_word(self):  # rules 8.5, 8.7
        self.assertEqual(self.count("The drug (Wegovy, a brand of semaglutide) works"), 4)
        self.assertEqual(self.count('The label says "6.8% of patients permanently discontinued" here'), 5)
        self.assertEqual(self.count("A placebo-controlled trial"), 3)

    def test_citation_tags_and_urls_do_not_count(self):
        self.assertEqual(self.count("Prices fell [1][S2] in 2026 [3]"), 4)


class Sentences(unittest.TestCase):
    def test_split_keeps_decimals_and_abbreviations(self):
        parts = style.split_sentences("Doses were 2.4 mg, e.g. in STEP 1. The trial ran 68 weeks.")
        self.assertEqual(len(parts), 2)

    def test_bold_lead_is_its_own_sentence(self):
        # Without the bold-marker fix these merge into one 24-word sentence.
        r = style.analyze("- **They work well today.** " + words(20))
        self.assertEqual([s.words for s in r["sentences"]], [4, 20])
        self.assertFalse(any(s.hard for s in r["sentences"]))


class HardRules(unittest.TestCase):
    def test_descriptive_limit_is_25(self):
        ok = style.analyze(words(25))["sentences"][0]
        bad = style.analyze(words(26))["sentences"][0]
        self.assertEqual(ok.hard, [])
        self.assertIn("rule 6.3", bad.hard[0])

    def test_instruction_sections_limit_is_20(self):
        s = style.analyze("## Implications\n\n" + words(21, "Check"))["sentences"][0]
        self.assertIn("rule 5.1", s.hard[0])

    def test_semicolon_and_contraction(self):
        s = style.analyze("The price fell; demand rose in China this year.")["sentences"][0]
        self.assertTrue(any("8.1" in h for h in s.hard))
        s = style.analyze("The drug isn't cheap for most people today.")["sentences"][0]
        self.assertTrue(any("4.2" in h for h in s.hard))
        s = style.analyze("Lilly's drug is the strongest option in the trial.")["sentences"][0]
        self.assertEqual(s.hard, [])  # a possessive is not a contraction

    def test_long_paragraph(self):
        para = " ".join(["The trial ran for many weeks."] * 7)
        self.assertEqual(len(style.analyze(para)["long_paragraphs"]), 1)
        self.assertEqual(style.analyze(" ".join(["The trial ran for many weeks."] * 6))["long_paragraphs"], [])


class Exemptions(unittest.TestCase):
    def test_long_verbatim_quote_is_exempt(self):
        quote = '"' + " ".join(["word"] * 40) + '"'
        s = style.analyze(f"The label says {quote} [3].")["sentences"][0]
        self.assertEqual(s.hard, [])

    def test_tables_headings_code_and_sources_are_ignored(self):
        md = "\n".join([
            "# " + " ".join(["Title"] * 40),
            "| " + " ".join(["cell"] * 40) + " |",
            "```", " ".join(["code"] * 40) + ".", "```",
            "The result is clear and short.",
            "## Sources",
            "[1] " + " ".join(["source"] * 40) + ".",
        ])
        r = style.analyze(md)
        self.assertEqual([s.text for s in r["sentences"]], ["The result is clear and short."])


class Levels(unittest.TestCase):
    def test_passive_is_advisory_in_ste_and_hard_in_strict(self):
        text = "The warning was removed by the agency in 2026."
        self.assertEqual(style.analyze(text, "ste")["sentences"][0].hard, [])
        self.assertTrue(style.analyze(text, "ste")["sentences"][0].soft)
        self.assertTrue(style.analyze(text, "strict")["sentences"][0].hard)

    def test_pass_threshold(self):
        good = "\n\n".join(["The drug works while people take it."] * 4)
        mixed = good + "\n\n" + words(30)
        with TemporaryDirectory() as d:
            p = Path(d) / "report.md"
            p.write_text(mixed)
            self.assertIn("PASS", style.check_style(str(p)))            # 4/5 = 80%
            self.assertIn("REWRITE NEEDED", style.check_style(str(p), "strict"))
            self.assertIn("PASS", style.check_style(d))                  # folder -> report.md


class McpTool(unittest.TestCase):
    def test_check_style_tool(self):
        import mcp_server

        with TemporaryDirectory() as d:
            p = Path(d) / "report.md"
            p.write_text(words(30))
            out = asyncio.run(mcp_server.check_style(str(p)))
            self.assertIn("REWRITE NEEDED", out)
            self.assertIn("rule 6.3", out)
            self.assertIn("must be", asyncio.run(mcp_server.check_style(str(p), level="loose")))


if __name__ == "__main__":
    unittest.main(verbosity=1)
