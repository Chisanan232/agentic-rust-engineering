"""The hosted CI workflow must run every checker that release_readiness.py lists.

Plain-text parse of .github/workflows/ci.yml (no YAML dependency): each checker
argv in release_readiness.CHECKERS must appear as a `run:` command, so a checker
cannot be added to the readiness gate and silently left out of CI.
"""
from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
_spec = importlib.util.spec_from_file_location("release_readiness_for_ci", REPO / "scripts" / "release_readiness.py")
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)

RUN_RE = re.compile(r"^\s+run:\s*(.+?)\s*$", re.M)


class CiWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.runs = RUN_RE.findall(self.text)

    def test_every_readiness_checker_runs_in_ci(self) -> None:
        for name, argv in rr.CHECKERS:
            with self.subTest(name):
                prefix = "python3 -I " + " ".join(argv)
                hits = [r for r in self.runs if r == prefix or r.startswith(prefix + " ")]
                self.assertEqual(len(hits), 1, f"{prefix!r} must be one CI run step")

    def test_policy_step_covers_valid_fixtures_and_cannot_be_ignored(self) -> None:
        step = [r for r in self.runs if "check_policy.py" in r]
        self.assertEqual(step, ["python3 -I scripts/check_policy.py scripts/tests/fixtures/check_policy/valid"])
        self.assertTrue((REPO / "scripts/tests/fixtures/check_policy/valid").is_dir())

    def test_job_timeout_is_set_and_bounded(self) -> None:
        found = re.findall(r"^\s+timeout-minutes:\s*(\d+)\s*$", self.text, re.M)
        self.assertEqual(len(found), 1, "the hygiene job must declare exactly one timeout-minutes")
        self.assertTrue(1 <= int(found[0]) <= 30, f"timeout-minutes {found[0]} outside 1..30")

    def test_no_step_swallows_a_failure(self) -> None:
        self.assertNotIn("|| true", self.text)
        self.assertNotIn("continue-on-error", self.text)
        for r in self.runs:
            self.assertNotRegex(r, r"\|\||;|\|\s*(cat|tee)\b")


if __name__ == "__main__":
    unittest.main()
