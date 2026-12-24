"""Tests for scripts/check_api_key_shape.py: booleans only, never the content."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "check_api_key_shape.py"
GOOD = "sk-ant-" + "Ab1_-" * 10  # invented; not a credential


def run(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), str(path)], capture_output=True, text=True, timeout=60)


class KeyShapeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def key(self, content: str, mode: int = 0o600, name: str = "key") -> Path:
        path = self.tmp / name
        path.write_text(content)
        os.chmod(path, mode)
        return path

    def test_plausible_shape_passes_and_says_validity_is_not_verified(self) -> None:
        result = run(self.key(GOOD + "\n"))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("NOT_VERIFIED", result.stdout)
        # the pass path must not echo the key or any fragment of it either, and prints only the five fixed lines
        for fragment in (GOOD, GOOD[7:20], GOOD[-12:]):
            self.assertNotIn(fragment, result.stdout + result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 5)
        self.assertEqual(result.stderr, "")

    def test_wrong_shapes_fail_without_echoing_any_content(self) -> None:
        secret_like = "zz-other-credential-" + "q" * 40
        for content in (secret_like, "sk-ant-short", "sk-ant-" + "a b" * 20, "", "sk-ant-" + "é" * 40):
            with self.subTest(len(content)):
                result = run(self.key(content, name=f"k{len(content)}"))
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("zz-other", result.stdout + result.stderr)
                self.assertNotIn("qqqq", result.stdout + result.stderr)
                self.assertNotIn("short", result.stdout + result.stderr)

    def test_a_loose_mode_a_symlink_and_a_missing_file_fail(self) -> None:
        self.assertEqual(run(self.key(GOOD, mode=0o644, name="loose")).returncode, 1)
        good = self.key(GOOD, name="real")
        link = self.tmp / "link"
        os.symlink(good, link)
        self.assertEqual(run(link).returncode, 1)
        self.assertEqual(run(self.tmp / "missing").returncode, 1)

    def test_a_fifo_a_directory_a_hard_link_and_oversize_or_non_ascii_files_fail_without_hanging(self) -> None:
        fifo = self.tmp / "fifo"
        os.mkfifo(fifo, 0o600)
        self.assertEqual(run(fifo).returncode, 1)  # O_NONBLOCK: opening a FIFO must not block forever (run() has a timeout)
        self.assertEqual(run(self.tmp).returncode, 1)
        good = self.key(GOOD, name="orig")
        os.link(good, self.tmp / "second-name")
        self.assertEqual(run(good).returncode, 1)  # more than one hard link
        big = run(self.key("sk-ant-" + "a" * 5000, name="big"))
        self.assertEqual(big.returncode, 1)
        self.assertNotIn("aaaa", big.stdout + big.stderr)
        raw = self.tmp / "raw"
        raw.write_bytes(b"sk-ant-" + b"\xff\xfe" * 30 + b"MARKERxyz")
        os.chmod(raw, 0o600)
        res = run(raw)
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("MARKERxyz", res.stdout + res.stderr)

    def test_usage_error(self) -> None:
        result = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
