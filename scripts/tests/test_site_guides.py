import importlib.util
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_docs_guides", REPO / "docs" / "site" / "build_docs.py")
bd = importlib.util.module_from_spec(spec)
sys.modules["build_docs_guides"] = bd
spec.loader.exec_module(bd)

SKILL = (REPO / "skills/rust-engineering/SKILL.md").read_text()
HOW = (REPO / "docs/site/content/skill/how-it-works.md").read_text()
USE = (REPO / "docs/site/content/guides/use-cases.md").read_text()
SVG = re.search(r"<svg.*?</svg>", HOW, re.S).group(0)


class HowItWorks(unittest.TestCase):
    def test_every_state_and_reason_code_in_the_page_is_in_the_skill(self):
        tokens = set(re.findall(r"\b[A-Z][A-Z_]{3,}\b", HOW)) | set(
            re.findall(r"\b(?:insufficient_evidence|conflicting_policy|missing_tool|unsafe_scope)\b", HOW))
        for token in sorted(tokens):
            self.assertIn(token, SKILL, f"{token} is not in SKILL.md")

    def test_all_six_states_and_four_reason_codes_are_shown(self):
        for word in ("PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR",
                     "insufficient_evidence", "conflicting_policy", "missing_tool", "unsafe_scope"):
            self.assertIn(word, HOW)

    def test_the_diagram_has_a_text_alternative_and_does_not_rely_on_colour(self):
        self.assertIn('role="img"', SVG)
        self.assertIn("<title", SVG)
        self.assertIn("<desc", SVG)
        for attr in re.findall(r'\b(?:fill|stroke)="([^"]*)"', SVG):
            self.assertIn(attr, {"none", "currentColor"}, f"hard-coded colour {attr}")
        for style in re.findall(r'style="([^"]*)"', SVG):
            self.assertNotRegex(style, r"color|fill|stroke", "colour set through style")

    def test_the_diagram_shows_exactly_the_six_states_of_the_completion_gate(self):
        line = re.search(r"States: ([^<]+)<", SVG).group(1)
        shown = {s.strip() for s in line.split(",")}
        self.assertEqual(shown, {"PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR"})
        gate = SKILL.split("## Completion gate", 1)[1].split("\n- ", 1)[0]
        for state in shown:
            self.assertIn(state, gate)

    def test_the_stop_path_starts_from_every_step_because_the_rule_is_general(self):
        self.assertEqual(SVG.count('stroke-dasharray="5 4" marker-end'), 5)
        self.assertIn("reading aid", HOW)

    def test_the_text_list_has_the_same_steps_as_the_diagram(self):
        for step in ("Discover", "Constraints", "Smallest change", "Verify", "Report"):
            self.assertIn(f"**{step}.**", HOW)
            self.assertIn(step, SVG)

    def test_the_operating_rules_it_summarizes_still_exist(self):
        for phrase in ("Discover before advising", "constraints, never trade-offs", "smallest change", "EMPTY_SELECTION, not\n  PASS"):
            self.assertIn(phrase, SKILL)


class UseCases(unittest.TestCase):
    def test_every_recipe_is_linked_and_every_link_is_a_recipe(self):
        recipes = {p.stem for p in (REPO / "docs/examples").glob("*.md") if p.name != "README.md"}
        linked = set(re.findall(r"\(/recipes/([\w-]+)\)", USE))
        self.assertEqual(linked, recipes)

    def test_every_link_is_a_published_page(self):
        with tempfile.TemporaryDirectory() as d:
            old, bd.OUT = bd.OUT, Path(d) / "out"
            try:
                written = set(bd.stage())
            finally:
                bd.OUT = old
        for link in re.findall(r"\]\((/[^)#\s]+)\)", USE + HOW):
            page = link.strip("/") + "/index.md" if link.endswith("/") else link.strip("/") + ".md"
            self.assertIn(page, written, link)

    def test_it_says_the_cases_are_synthetic_and_not_field_reports(self):
        self.assertIn("synthetic", USE)
        self.assertIn("not field reports", USE)
        self.assertIn("no production case", USE)


if __name__ == "__main__":
    unittest.main()
