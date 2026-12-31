import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_docs_meta", REPO / "docs" / "site" / "build_docs.py")
bd = importlib.util.module_from_spec(spec)
sys.modules["build_docs_meta"] = bd
spec.loader.exec_module(bd)


def run(cwd: Path, *args: str, date: str | None = None) -> None:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
           "HOME": str(cwd)}
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"{date}T12:00:00+0000"
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


class FakeRepo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        run(self.root, "init", "-q", "-b", "main")
        (self.root / "old.md").write_text("one\n" * 20)
        run(self.root, "add", "."); run(self.root, "commit", "-qm", "a", date="2026-01-02")
        run(self.root, "mv", "old.md", "new.md"); run(self.root, "commit", "-qm", "b", date="2026-02-03")
        (self.root / "new.md").write_text("one\n" * 20 + "two\n")
        run(self.root, "commit", "-qam", "c", date="2026-03-04")
        self.saved = bd.ROOT
        bd.ROOT = self.root
        self.addCleanup(lambda: setattr(bd, "ROOT", self.saved))


class PageDates(FakeRepo):
    def test_created_is_the_first_commit_even_after_a_rename(self):
        self.assertEqual(bd.page_dates("new.md"), ("2026-01-02", "2026-03-04"))

    def test_a_shallow_clone_gives_no_dates_instead_of_wrong_ones(self):
        clone = Path(self.tmp.name) / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.root}", str(clone)], check=True, capture_output=True)
        bd.ROOT = clone
        self.assertIsNone(bd.page_dates("new.md"))

    def test_override_wins_over_history(self):
        line = bd.meta_line("new.md", "a.md", overrides={"a.md": {"created": "2020-01-01", "updated": "2020-02-02"}}, table={})
        self.assertIn("Created 2020-01-01 · Updated 2020-02-02", line)

    def test_links_point_at_the_source_file_and_the_page_is_named_in_the_issue(self):
        line = bd.meta_line("new.md", "guides/x.md", overrides={}, table={})
        for part in ("/edit/main/new.md", "/commits/main/new.md", "issues/new?title=Docs%3A+guides/x"):
            self.assertIn(part, line)

    def test_chinese_pages_get_chinese_labels(self):
        line = bd.meta_line("new.md", "zh-TW/x.md", overrides={}, table={})
        self.assertIn("建立 2026-01-02", line)
        self.assertIn("回報問題", line)


class LastVerified(FakeRepo):
    def entry(self, **kw):
        base = {"evidence": "evidence.md", "date": "2026-02-10", "revision": self.rev}
        return {**base, **kw}

    def setUp(self):
        super().setUp()
        (self.root / "evidence.md").write_text("record\n")
        self.rev = subprocess.run(["git", "rev-parse", "--short", "HEAD~1"], cwd=self.root, capture_output=True, text=True).stdout.strip()

    def test_a_page_without_a_record_never_claims_verification(self):
        self.assertNotIn("verified", bd.meta_line("new.md", "a.md", overrides={}, table={}))

    def test_a_record_links_its_evidence_and_counts_changes_since(self):
        line = bd.meta_line("new.md", "a.md", overrides={}, table={"a.md": self.entry()})
        self.assertIn("Last verified 2026-02-10 at revision", line)
        self.assertIn("/blob/main/evidence.md", line)
        self.assertIn("changed 1 time(s) since", line)

    def test_a_scope_is_shown_in_the_pages_language(self):
        scope = {"en": "scope: utility commands only", "zh": "範圍：僅限工具指令"}
        self.assertIn("scope: utility commands only", bd.meta_line("new.md", "a.md", overrides={}, table={"a.md": self.entry(scope=scope)}))
        self.assertIn("範圍：僅限工具指令", bd.meta_line("new.md", "zh-TW/a.md", overrides={}, table={"zh-TW/a.md": self.entry(scope=scope)}))

    def test_an_entry_whose_evidence_file_is_missing_fails_the_build(self):
        with self.assertRaises(SystemExit):
            bd.meta_line("new.md", "a.md", overrides={}, table={"a.md": self.entry(evidence="missing.md")})

    def test_an_entry_with_a_malformed_date_fails_the_build(self):
        with self.assertRaises(SystemExit):
            bd.meta_line("new.md", "a.md", overrides={}, table={"a.md": self.entry(date="yesterday")})


class ReadingTime(unittest.TestCase):
    def test_short_text_is_one_minute_and_long_text_scales(self):
        self.assertEqual(bd.reading_minutes(""), 1)
        self.assertEqual(bd.reading_minutes("word " * 400), 2)
        self.assertEqual(bd.reading_minutes("word " * 1000), 5)

    def test_cjk_characters_count_at_four_hundred_a_minute(self):
        self.assertEqual(bd.reading_minutes("字" * 800), 2)

    def test_fenced_code_is_not_read(self):
        self.assertEqual(bd.reading_minutes("```\n" + "word " * 2000 + "\n```\nshort"), 1)

    def test_the_line_shows_it_in_the_pages_language(self):
        self.assertIn("2 min read", bd.meta_line("new.md", "a.md", overrides={}, table={}, body="word " * 400))
        self.assertIn("約 2 分鐘閱讀", bd.meta_line("new.md", "zh-TW/a.md", overrides={}, table={}, body="字" * 800))


class TranslationFreshness(FakeRepo):
    def test_note_says_stale_when_the_english_page_is_newer(self):
        note = bd.translation_note("zh-TW/a.md", (100, "old day"), (200, "new day"))
        self.assertIn("new day", note)
        self.assertIn("可能已過時", note)

    def test_note_says_current_when_the_english_page_is_not_newer(self):
        self.assertIn("沒有變更", bd.translation_note("zh-TW/a.md", (200, "d"), (200, "d")))

    def test_no_claim_when_a_date_is_unknown_or_the_page_is_english(self):
        self.assertIsNone(bd.translation_note("zh-TW/a.md", None, (1, "d")))
        self.assertIsNone(bd.translation_note("zh-TW/a.md", (1, "d"), None))
        self.assertIsNone(bd.translation_note("a.md", (1, "d"), (2, "d")))

    def test_stamp_comes_from_the_last_commit_and_is_none_in_a_shallow_clone(self):
        stamp = bd.updated_stamp("new.md", "a.md", {})
        self.assertTrue(stamp[1].startswith("2026-03-04"))
        clone = Path(self.tmp.name) / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.root}", str(clone)], check=True, capture_output=True)
        bd.ROOT = clone
        self.assertIsNone(bd.updated_stamp("new.md", "a.md", {}))

    def test_an_override_date_is_used_as_the_stamp(self):
        stamp = bd.updated_stamp("new.md", "a.md", {"a.md": {"created": "2020-01-01", "updated": "2020-02-02"}})
        self.assertEqual(stamp[1], "2020-02-02")

    def test_meta_line_adds_the_note_for_a_translation_whose_english_source_is_newer(self):
        (self.root / "zh.md").write_text("字\n")
        run(self.root, "add", "."); run(self.root, "commit", "-qm", "zh", date="2026-01-05")
        line = bd.meta_line("zh.md", "zh-TW/new.md", overrides={}, table={}, english_src="new.md")
        self.assertIn("英文版於 2026-03-04", line)


class ShippedRecords(unittest.TestCase):
    def test_every_shipped_entry_points_at_a_real_evidence_file_and_a_published_page(self):
        table = json.loads((REPO / "docs/site/verification.json").read_text())
        for dest in table:
            self.assertIn(dest, bd.PAGES.values(), dest)
            self.assertIsNotNone(bd.verified_entry(dest, table))


if __name__ == "__main__":
    unittest.main()
