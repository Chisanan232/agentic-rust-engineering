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

    def test_usage_error(self) -> None:
        result = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
