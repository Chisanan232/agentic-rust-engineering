"""check_rust_examples: a good fence passes, a broken one fails, a skipped or tool-less one is NOT_RUN."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check_rust_examples.py"
GOOD = "```rust\npub fn one() -> u8 { 1 }\n```\n"
BAD = "```rust\npub fn one() -> u8 { \"x\" }\n```\n"
IGNORED = "```rust,ignore\nnot even rust\n```\n"
OTHER = "```toml\nname = 1\n```\n"


def run(root: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), str(root)], capture_output=True, text=True, env=env, check=False)


class RustExamples(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "docs"
        self.root.mkdir()

    def write(self, text: str) -> None:
        (self.root / "a.md").write_text(text, encoding="utf-8")

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_good_fence_passes_and_other_languages_are_ignored(self) -> None:
        self.write(GOOD + OTHER)
        done = run(self.root)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("PASS=1 FAIL=0 NOT_RUN=0", done.stdout)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_broken_fence_fails_with_its_location(self) -> None:
        self.write("intro\n\n" + BAD)
        done = run(self.root)
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAIL     docs/a.md:3", done.stdout)
        self.assertNotIn(self.tmp.name, done.stdout)

    def test_ignored_fence_is_not_run_not_pass(self) -> None:
        self.write(IGNORED)
        done = run(self.root)
        self.assertEqual(done.returncode, 0)
        self.assertIn("NOT_RUN", done.stdout)
        self.assertNotIn("PASS ", done.stdout)

    def test_missing_rustc_is_exit_3_never_pass(self) -> None:
        self.write(GOOD)
        env = {k: v for k, v in os.environ.items() if k != "PATH"}
        env["PATH"] = ""
        done = run(self.root, env)
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("NOT_RUN", done.stdout)
        self.assertNotIn("PASS ", done.stdout)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_indented_tilde_longer_and_uppercase_fences_are_all_compiled(self) -> None:
        self.write("- item\n\n  ```rust\n  pub fn a() {}\n  ```\n\n~~~rust\npub fn b() {}\n~~~\n\n````Rust\npub fn c() {}\n````\n")
        done = run(self.root)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("PASS=3 FAIL=0 NOT_RUN=0", done.stdout)

    def test_unterminated_fence_fails_instead_of_vanishing(self) -> None:
        self.write("```rust\npub fn a() {}\n")
        done = run(self.root)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("never closed", done.stdout)

    def test_unrunnable_rustc_is_a_fail_row_not_a_traceback(self) -> None:
        self.write(GOOD)
        done = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), "--rustc", str(self.root / "no-such-rustc"), str(self.root)], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("did not run to completion", done.stdout)
        self.assertNotIn("Traceback", done.stderr)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_edition_tag_selects_the_edition(self) -> None:
        self.write("```rust,edition2015\npub fn a() { let async = 1; let _ = async; }\n```\n")
        self.assertEqual(run(self.root).returncode, 0)
        self.write("```rust\npub fn a() { let async = 1; let _ = async; }\n```\n")
        self.assertEqual(run(self.root).returncode, 1)

    def test_missing_root_is_usage_error(self) -> None:
        self.assertEqual(run(self.root / "nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
