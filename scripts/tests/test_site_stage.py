import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_docs", ROOT / "docs" / "site" / "build_docs.py")
bd = importlib.util.module_from_spec(spec)
sys.modules["build_docs"] = bd
spec.loader.exec_module(bd)


class RewriteLinks(unittest.TestCase):
    def test_link_to_a_published_page_is_made_relative_to_the_destination(self):
        out = bd.rewrite_links("see [t](troubleshooting.md#x)", "docs/quickstart.md", "getting-started/quickstart.md")
        self.assertEqual(out, "see [t](../troubleshooting.md#x)")

    def test_link_to_an_unpublished_repository_file_becomes_plain_text(self):
        out = bd.rewrite_links("see [the audit](publication-audit.md) now", "docs/quickstart.md", "getting-started/quickstart.md")
        self.assertEqual(out, "see the audit now")

    def test_external_and_anchor_links_are_kept(self):
        text = "[a](https://example.com/x) and [b](#top)"
        self.assertEqual(bd.rewrite_links(text, "docs/quickstart.md", "getting-started/quickstart.md"), text)

    def test_fenced_code_is_left_alone(self):
        text = "```\n[a](missing.md)\n```"
        self.assertEqual(bd.rewrite_links(text, "docs/quickstart.md", "getting-started/quickstart.md"), text)


class Allowlist(unittest.TestCase):
    def test_every_source_exists_and_nothing_private_is_listed(self):
        for src in bd.PAGES:
            self.assertTrue((ROOT / src).is_file(), src)
        banned = ("publication-audit", "history-audit", "publication-tree", "docs/evaluation", "docs/adr", "docs/research", "owner-")
        for src in bd.PAGES:
            self.assertFalse(any(b in src for b in banned), src)

    def test_every_tool_script_has_a_header_to_publish(self):
        for tool in bd.TOOLS:
            page = bd.tool_page(tool)
            self.assertNotIn("No documentation string", page, tool.name)


class PrivatePattern(unittest.TestCase):
    def test_pattern_flags_home_paths_keys_and_addresses(self):
        for bad in ("/Us" + "ers/someone/x", "/Vol" + "umes/disk", "a@b.example", "HOR" + "O-1234", "-----BEGIN " + "PRIVATE KEY-----"):
            self.assertIsNotNone(bd.PRIVATE.search(bad), bad)
        self.assertIsNone(bd.PRIVATE.search("agentic-rust-engineering@agentic-rust-engineering"))

    def test_staging_refuses_a_private_looking_page(self):
        with tempfile.TemporaryDirectory() as d:
            old = bd.OUT
            bd.OUT = Path(d) / "out"
            try:
                bd.PAGES_BACKUP = dict(bd.PAGES)
                with self.assertRaises(SystemExit):
                    # exercise the guard directly through a throwaway page
                    bad = Path(d) / "bad.md"
                    bad.write_text("path /Us" + "ers/x/y")
                    bd.PAGES.clear()
                    bd.ROOT_BACKUP = bd.ROOT
                    bd.ROOT = Path(d)
                    bd.PAGES["bad.md"] = "bad.md"
                    bd.stage()
            finally:
                bd.PAGES.clear()
                bd.PAGES.update(bd.PAGES_BACKUP)
                bd.ROOT = bd.ROOT_BACKUP
                bd.OUT = old


if __name__ == "__main__":
    unittest.main()


class LanguageSwitcher(unittest.TestCase):
    def test_every_english_page_has_a_zh_tw_counterpart(self):
        with tempfile.TemporaryDirectory() as d:
            old = bd.OUT
            bd.OUT = Path(d) / "out"
            try:
                written = set(bd.stage())
                for rel in written:
                    if rel.endswith(".md") and not rel.startswith("zh-TW/"):
                        self.assertIn(f"zh-TW/{rel}", written, rel)
                stub = (bd.OUT / "zh-TW" / "tools" / "index.md").read_text()
                self.assertIn("](/tools/)", stub)
            finally:
                bd.OUT = old
