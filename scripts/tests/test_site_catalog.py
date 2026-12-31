import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_docs_catalog", REPO / "docs" / "site" / "build_docs.py")
bd = importlib.util.module_from_spec(spec)
sys.modules["build_docs_catalog"] = bd
spec.loader.exec_module(bd)

ENTRIES = bd.catalog_entries()
SKILL = REPO / "skills" / "rust-engineering"


class CatalogContent(unittest.TestCase):
    def names(self, kind: str) -> list[str]:
        return [e["name"] for e in ENTRIES if e["kind"] == kind]

    def test_every_tool_pattern_and_reference_is_listed_exactly_once(self):
        self.assertEqual(sorted(self.names("tool")), sorted(p.stem for p in (SKILL / "scripts").glob("*.py")))
        self.assertEqual(sorted(self.names("pattern")), sorted(p.stem for p in (SKILL / "references/patterns").glob("*.md")))
        self.assertEqual(len(self.names("reference")), len(list((SKILL / "references").glob("*.md"))))

    def test_every_entry_has_a_summary_and_a_link(self):
        for e in ENTRIES:
            self.assertTrue(e["summary"].strip(), e["name"])
            self.assertTrue(e["link"].startswith("/"), e["name"])

    def test_patterns_carry_their_constraint_and_scope_as_tags(self):
        for e in ENTRIES:
            if e["kind"] == "pattern":
                self.assertIn(" · ", e["tags"], e["name"])

    def test_every_link_is_a_page_that_gets_published(self):
        with tempfile.TemporaryDirectory() as d:
            old, bd.OUT = bd.OUT, Path(d) / "out"
            try:
                written = set(bd.stage())
            finally:
                bd.OUT = old
        for e in ENTRIES:
            self.assertIn(e["link"].lstrip("/") + ".md", written, e["name"])
        self.assertIn("catalog.md", written)
        self.assertIn("zh-TW/catalog.md", written)
        self.assertNotIn("zh-TW/catalog.json", written)


class CatalogParts(unittest.TestCase):
    def test_first_paragraph_skips_headings_quotes_and_code_and_cuts_on_a_word(self):
        text = "# Title\n\n> note\n\n```\ncode here\n```\n\n" + "word " * 100 + "\n\nlater"
        out = bd.first_paragraph(text, 40)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(len(out), 41)
        self.assertNotIn("code", out)
        self.assertNotIn("Title", out)

    def test_the_page_has_labelled_controls_and_a_live_count(self):
        for part in ("<label>Filter", "<label>Kind", 'aria-live="polite"', "v-for"):
            self.assertIn(part, bd.CATALOG_PAGE)

    def test_the_data_file_is_valid_json_with_the_same_entries(self):
        with tempfile.TemporaryDirectory() as d:
            old, bd.OUT = bd.OUT, Path(d) / "out"
            try:
                bd.stage()
                data = json.loads((bd.OUT / "catalog.json").read_text())
            finally:
                bd.OUT = old
        self.assertEqual(data, ENTRIES)


if __name__ == "__main__":
    unittest.main()
