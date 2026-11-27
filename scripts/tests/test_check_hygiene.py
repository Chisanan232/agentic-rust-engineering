"""Behavioural tests for scripts/check_hygiene.py using throwaway git repos.

Forbidden fixtures are assembled from fragments so this file passes the scan
it tests. Every detection case asserts the rule and location in the output,
so a scanner that exits 1 silently cannot pass.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "check_hygiene.py"

KEY = "HO" "RO"
HOST = "atlassian" ".net"
HOMEDIR = "Us" "ers"
ALGO = "RS" "A"
ORG = "hor" "onom"


# Isolate from the developer's global and system git configuration.
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def run_git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True, env=ENV,
    ).stdout


class HygieneTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()
        run_git(self.repo, "init", "-q")
        run_git(self.repo, "config", "user.email", "t@example.invalid")
        run_git(self.repo, "config", "user.name", "t")

    def add(self, name: str, data: bytes | str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        run_git(self.repo, "add", "--", name)

    def scan(self, root: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), str(root or self.repo)],
            capture_output=True,
            text=True,
            check=False,
            env=env or ENV,
        )

    def assert_finding(self, rule: str, location: str, content: str | None = None) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        pattern = rf"(?m)^hygiene: {re.escape(rule)} at {re.escape(location)}$"
        self.assertRegex(proc.stdout, pattern)
        if content:
            self.assertNotIn(content, proc.stdout + proc.stderr)

    def test_clean_repo_passes(self) -> None:
        self.add("a.md", "# Title\nplain text\n")
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hygiene: PASS (1 entries)", proc.stdout)

    def test_each_content_class_is_detected_with_location(self) -> None:
        cases = {
            "private-tracker-key": f"see {KEY}-123 here",
            "private-tracker-url": f"https://x.{HOST}/browse/Y-1",
            "absolute-home-path": f"cd /{HOMEDIR}/someone/proj",
            "private-key-block": f"-----BEGIN {ALGO} PRIVATE KEY-----",
            "private-org-name": f"built at {ORG}",
        }
        for rule, content in cases.items():
            with self.subTest(rule=rule):
                self.setUp()
                self.add("f.txt", f"ok line\n{content}\n")
                self.assert_finding(rule, "f.txt:2", content)

    def test_home_path_at_end_of_line_is_detected(self) -> None:
        self.add("f.txt", f"cd /{HOMEDIR}/someone")
        self.assert_finding("absolute-home-path", "f.txt:1")

    def test_capitalised_home_user_is_detected(self) -> None:
        self.add("f.txt", f"/{HOMEDIR}/Someone/proj/")
        self.assert_finding("absolute-home-path", "f.txt:1")

    def test_symlink_target_is_scanned(self) -> None:
        link = self.repo / "link"
        os.symlink(f"/{HOMEDIR}/someone/secret", link)
        run_git(self.repo, "add", "--", "link")
        self.assert_finding("absolute-home-path", "link:1")

    def test_tracker_key_in_filename_is_detected(self) -> None:
        self.add(f"{KEY}-77.md", "clean content\n")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, r"(?m)^hygiene: private-tracker-key in path \[REDACTED\]\.md$")
        self.assertNotIn(KEY, proc.stdout + proc.stderr)

    def test_utf16_content_is_detected(self) -> None:
        self.add("u16.txt", f"{KEY}-5\n".encode("utf-16"))
        self.assert_finding("private-tracker-key", "u16.txt:1")

    def test_nul_interleaved_content_is_detected(self) -> None:
        data = b"\x00".join(bytes([b]) for b in f"{KEY}-5".encode()) + b"\n"
        self.add("nul.bin", data)
        self.assert_finding("private-tracker-key", "nul.bin:1")

    def test_gitlink_is_flagged_not_skipped(self) -> None:
        run_git(
            self.repo, "update-index", "--add", "--cacheinfo",
            "160000," + "a" * 40 + ",sub",
        )
        self.assert_finding("gitlink-not-scanned", "sub")

    def test_filename_with_newline_cannot_forge_output_lines(self) -> None:
        self.add(f"a\nhygiene: PASS ({KEY}-1)", f"{KEY}-1\n")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        for line in proc.stdout.splitlines():
            self.assertTrue(line.startswith("hygiene: "), line)

    def test_scans_index_not_working_tree(self) -> None:
        self.add("f.txt", f"{KEY}-9\n")
        (self.repo / "f.txt").write_text("clean now\n")  # unstaged edit
        self.assert_finding("private-tracker-key", "f.txt:1")

    def test_untracked_files_are_out_of_scope(self) -> None:
        self.add("a.md", "ok\n")
        (self.repo / "untracked.txt").write_text(f"{KEY}-9\n")
        self.assertEqual(self.scan().returncode, 0)

    def test_corrupt_index_is_an_error_not_a_pass(self) -> None:
        self.add("a.md", "ok\n")
        (self.repo / ".git" / "index").write_bytes(b"garbage")
        proc = self.scan()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn("PASS", proc.stdout)

    def test_non_repository_is_an_error(self) -> None:
        outside = Path(self._tmp.name) / "plain"
        outside.mkdir()
        env = {**ENV, "GIT_CEILING_DIRECTORIES": self._tmp.name}
        proc = self.scan(root=outside, env=env)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("hygiene: ERROR", proc.stderr)

    def test_case_insensitive_key_and_org(self) -> None:
        self.add("lower.txt", f"{KEY.lower()}-12\n{ORG.upper()}\n")
        self.assert_finding("private-tracker-key", "lower.txt:1")
        self.assert_finding("private-org-name", "lower.txt:2")

    def test_key_next_to_word_characters_is_detected(self) -> None:
        for text in (f"feat_{KEY}-12", f"x{KEY}-5", f"{KEY}-5a", f"{KEY}-5_x"):
            with self.subTest(text=text):
                self.setUp()
                self.add("f.txt", text + "\n")
                self.assert_finding("private-tracker-key", "f.txt:1", text)

    def test_key_header_with_tab_is_detected(self) -> None:
        self.add("k.pem", f"-----BEGIN {ALGO}\tPRIVATE KEY-----\n")
        self.assert_finding("private-key-block", "k.pem:1")

    def test_crlf_content_is_detected_on_the_right_line(self) -> None:
        self.add("crlf.txt", f"one\r\ntwo {KEY}-1\r\n")
        self.assert_finding("private-tracker-key", "crlf.txt:2")

    def test_very_long_line_is_scanned(self) -> None:
        self.add("long.txt", "a" * 2_000_000 + f" {KEY}-1\n")
        self.assert_finding("private-tracker-key", "long.txt:1")

    def test_empty_repository_passes_with_zero_entries(self) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hygiene: PASS (0 entries)", proc.stdout)

    def test_unicode_path_without_findings_passes(self) -> None:
        self.add("docs/概要.md", "clean\n")
        self.assertEqual(self.scan().returncode, 0)

    def test_subdirectory_root_scans_whole_repository(self) -> None:
        self.add("sub/clean.txt", "ok\n")
        self.add("top.txt", f"{KEY}-3\n")
        proc = self.scan(root=self.repo / "sub")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^hygiene: private-tracker-key at top\.txt:1$")

    def test_conflicted_index_entries_are_scanned(self) -> None:
        sha = subprocess.run(
            ["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
            input=f"{KEY}-4\n", capture_output=True, text=True, check=True, env=ENV,
        ).stdout.strip()
        lines = "".join(f"100644 {sha} {stage}\tc.txt\n" for stage in (1, 2, 3))
        subprocess.run(
            ["git", "-C", str(self.repo), "update-index", "--index-info"],
            input=lines, text=True, check=True, capture_output=True, env=ENV,
        )
        self.assert_finding("private-tracker-key", "c.txt:1")

    def test_git_dir_environment_cannot_redirect_the_scan(self) -> None:
        self.add("bad.txt", f"{KEY}-8\n")
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        run_git(other, "init", "-q")
        env = {**ENV, "GIT_DIR": str(other / ".git")}
        proc = self.scan(env=env)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

    def test_too_many_arguments_is_a_usage_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "a", "b"],
            capture_output=True, text=True, check=False, env=ENV,
        )
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
