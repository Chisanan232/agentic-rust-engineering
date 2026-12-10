"""Behavioural tests for scripts/build_publication_tree.py.

Each test builds a small synthetic git repository in a temporary directory and
runs the exporter as a child process, so nothing outside the temporary
directory is read or written.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "build_publication_tree.py"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
# Built from parts so this file carries no marker the hygiene scan would flag.
TRACKER_KEY = "HO" + "RO-" + "123"
SESSION_URL = "https://claude." + "ai/code/session_x"


A36 = "A1b2C3d4" * 5  # 40 alphanumeric characters
# Secret-shaped strings, always assembled from parts so no such literal is committed.
SECRET_SHAPES = {
    "secret-shape-github-token": "gh" + "p_" + A36,
    "secret-shape-github-token ": "github_" + "pat_" + A36[:30],
    "secret-shape-anthropic-key": "sk" + "-ant-" + A36[:24],
    "secret-shape-api-key": "sk" + "-" + A36[:34],
    "secret-shape-aws-key-id": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "secret-shape-slack-token": "xo" + "xb-" + "1234567890-abcdefghij",
    "secret-shape-google-key": "AI" + "za" + A36[:35],
    "secret-shape-private-key-block": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "secret-shape-bearer": "Bea" + "rer " + A36[:30],
    "secret-shape-assigned-literal": "pass" + "word = '" + A36[:20] + "'",
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *GIT_ID, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


class ExporterTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.repo = self.tmp / "src"
        self.out = self.tmp / "out"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "scripts").mkdir()
        for name in ("check_hygiene.py", "release_readiness.py"):
            shutil.copy(REPO / "scripts" / name, self.repo / "scripts" / name)
        shutil.copy(REPO / "LICENSE", self.repo / "LICENSE")
        for name, text in {
            "NOTICE": "Product\nLicensed under the Apache License, Version 2.0.\n",
            "README.md": "readme\n", "SECURITY.md": "security\n",
            "CONTRIBUTING.md": "contributing\n", "CHANGELOG.md": "changelog\n",
            ".github/CODEOWNERS": "* @someone\n", "docs/a.md": "plain\n",
        }.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        tool = self.repo / "scripts" / "tool.sh"
        tool.write_text("#!/bin/sh\n", encoding="utf-8")
        tool.chmod(0o755)
        self.commit("initial")

    def commit(self, message: str) -> str:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD").strip()

    def export(self, *extra: str, out: Path | None = None) -> subprocess.CompletedProcess[str]:
        return run("--repo", str(self.repo), "--commit", "HEAD", "--output", str(out or self.out), *extra)

    def test_exports_allow_listed_files_and_manifest(self) -> None:
        sha = git(self.repo, "rev-parse", "HEAD").strip()
        proc = self.export("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["source_commit"], sha)
        paths = {f["path"] for f in data["files"]}
        self.assertIn("docs/a.md", paths)
        self.assertNotIn(".github/CODEOWNERS", paths)
        self.assertFalse((self.out / ".github" / "CODEOWNERS").exists())
        self.assertFalse((self.out / ".git").exists())
        self.assertTrue(os.access(self.out / "scripts" / "tool.sh", os.X_OK))
        self.assertEqual(data["findings"], [])

    def test_source_repository_is_untouched(self) -> None:
        before = (git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--porcelain"))
        self.assertEqual(self.export().returncode, 0)
        after = (git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--porcelain"))
        self.assertEqual(before, after)
        self.assertEqual(git(self.repo, "tag"), "")

    def test_manifest_is_reproducible(self) -> None:
        first = json.loads(self.export("--json").stdout)
        second = json.loads(self.export("--json", out=self.tmp / "out2").stdout)
        self.assertEqual(first["manifest_sha256"], second["manifest_sha256"])
        self.assertEqual(first["files"], second["files"])

    def test_uncommitted_and_untracked_files_are_not_exported(self) -> None:
        (self.repo / "untracked.txt").write_text(f"{TRACKER_KEY}\n", encoding="utf-8")
        (self.repo / "docs" / "a.md").write_text(f"{TRACKER_KEY}\n", encoding="utf-8")
        proc = self.export("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((self.out / "untracked.txt").exists())
        self.assertEqual((self.out / "docs" / "a.md").read_text(encoding="utf-8"), "plain\n")

    def test_refuses_non_empty_output(self) -> None:
        self.out.mkdir()
        (self.out / "keep.txt").write_text("x", encoding="utf-8")
        proc = self.export()
        self.assertEqual(proc.returncode, 2)
        self.assertEqual([p.name for p in self.out.iterdir()], ["keep.txt"])

    def test_accepts_existing_empty_output(self) -> None:
        self.out.mkdir()
        self.assertEqual(self.export().returncode, 0)

    def test_refuses_output_inside_source_repository(self) -> None:
        proc = self.export(out=self.repo / "build" / "out")
        self.assertEqual(proc.returncode, 2)
        self.assertFalse((self.repo / "build").exists())

    def test_refuses_symlink_in_tree(self) -> None:
        os.symlink("docs/a.md", self.repo / "link.md")
        self.commit("add symlink")
        proc = self.export()
        self.assertEqual(proc.returncode, 2)
        self.assertIn("symlink", proc.stderr)

    def test_finding_for_tracker_key_without_echoing_it(self) -> None:
        (self.repo / "docs" / "a.md").write_text(f"see {TRACKER_KEY}\n", encoding="utf-8")
        self.commit("leak")
        proc = self.export()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("private-tracker-key at docs/a.md:1", proc.stderr)
        self.assertNotIn(TRACKER_KEY, proc.stderr + proc.stdout)

    def test_finding_for_session_url(self) -> None:
        (self.repo / "docs" / "a.md").write_text(f"{SESSION_URL}\n", encoding="utf-8")
        self.commit("leak")
        proc = self.export()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("agent-session-url at docs/a.md:1", proc.stderr)

    def test_secret_shapes_fail_closed_without_echoing_the_match(self) -> None:
        for name, value in SECRET_SHAPES.items():
            with self.subTest(name):
                out = self.tmp / ("out-" + str(abs(hash(name))))
                (self.repo / "docs" / "a.md").write_text(f"x {value} y\n", encoding="utf-8")
                self.commit("shape " + name)
                proc = self.export(out=out)
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertIn(name.strip() + " at docs/a.md:1", proc.stderr)
                self.assertNotIn(A36[:20], proc.stderr + proc.stdout)

    def test_long_lines_scan_in_bounded_time(self) -> None:
        (self.repo / "docs" / "a.md").write_text("password = '" + "a" * 600_000 + "\n" + "ghp" + "_" * 600_000 + "\n", encoding="utf-8")
        self.commit("long")
        self.assertEqual(self.export().returncode, 0)

    def test_reviewed_synthetic_fixture_is_exempt_only_while_unchanged(self) -> None:
        rel = "scripts/tests/fixtures/cargo_diagnostics/secret-in-message.jsonl"
        target = self.repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, target)
        self.commit("add reviewed fixture")
        self.assertEqual(self.export().returncode, 0)
        target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.commit("edit reviewed fixture")
        proc = self.export(out=self.tmp / "out3")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("secret-shape", proc.stderr)

    def test_missing_license_fails_verification(self) -> None:
        git(self.repo, "rm", "-q", "LICENSE")
        self.commit("drop license")
        proc = self.export()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("gate license FAIL", proc.stderr)

    def test_usage_errors(self) -> None:
        self.assertEqual(run("--commit", "HEAD").returncode, 2)
        self.assertEqual(run("--repo", str(self.repo), "--commit", "-x", "--output", str(self.out)).returncode, 2)
        self.assertEqual(self.export(out=self.tmp / "missing" / "out").returncode, 2)


if __name__ == "__main__":
    unittest.main()
