"""Launcher and checklist-wrapper refusals that no earlier test reached.

Found by a read-only audit of the harness against its tests: the verdict cross-check of `subprocess_checklist`, the frozen-hash refusal at construction,
a checklist verdict that has no matching ledger event, and a run root that is a symlink or missing. Stub agents, real child processes, no tokens.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness_support import CohortCase, HARNESS, launcher

INPUTS = {"ledger": "l.json", "transcript": "t.json", "streams": []}


class SubprocessChecklist(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(os.path.realpath(tmp.name))

    def script(self, body: str) -> str:
        path = self.dir / "fake_checklist.py"
        path.write_text(f"import sys\n{body}\n")
        return str(path)

    def run_fake(self, body: str) -> dict:
        return launcher.subprocess_checklist(self.script(body), None)(dict(INPUTS))

    def test_a_verdict_that_disagrees_with_the_exit_status_is_unverifiable_not_valid(self) -> None:
        self.assertEqual(self.run_fake('print(\'{"result": "harness_valid", "ledger_event": {}}\')\nsys.exit(1)'), {"result": "unverifiable", "ledger_event": None})

    def test_an_unparsable_or_non_object_answer_is_unverifiable(self) -> None:
        for body in ("print('not json')", "print('[]')", "print('\"harness_valid\"')", "print('')"):
            self.assertEqual(self.run_fake(body)["result"], "unverifiable", body)

    def test_an_agreeing_verdict_is_returned_unchanged(self) -> None:
        out = self.run_fake('print(\'{"result": "harness_valid", "ledger_event": {"result": "harness_valid"}}\')')
        self.assertEqual(out, {"result": "harness_valid", "ledger_event": {"result": "harness_valid"}})

    def test_an_exit_status_outside_the_four_verdicts_is_a_refusal_not_a_verdict(self) -> None:
        with self.assertRaisesRegex(launcher.LauncherError, "could not run"):
            self.run_fake("sys.exit(2)")

    def test_an_edited_checklist_is_refused_at_construction(self) -> None:
        edited = self.dir / "checklist_2.py"
        edited.write_bytes((HARNESS / "checklist_2.py").read_bytes() + b"\n# edited\n")
        with self.assertRaisesRegex(launcher.LauncherError, "not the frozen one"):
            launcher.subprocess_checklist(str(edited))


class VerdictWithoutEvent(CohortCase):
    n = 0

    def run_with(self, verdict: object) -> None:
        VerdictWithoutEvent.n += 1  # each cohort gets its own output directory and run root: a refused cohort leaves files behind
        out, runs = self.tmp / f"out{self.n}", self.tmp / f"runs{self.n}"
        runs.mkdir()
        with self.assertRaises(launcher.NotRecordable) as caught:
            launcher.run_cohort(self.config(checklist=lambda inputs: verdict, out_dir=str(out), run_root=str(runs)))
        self.last = str(caught.exception)

    def test_a_valid_verdict_without_its_ledger_event_is_not_recordable(self) -> None:
        self.run_with({"result": "harness_valid", "ledger_event": None})
        self.assertIn("no matching ledger event", self.last)

    def test_an_event_that_contradicts_the_verdict_or_lacks_reasons_is_not_recordable(self) -> None:
        self.run_with({"result": "harness_valid", "ledger_event": {"result": "harness_invalid", "reasons": [], "checklist_version": "x"}})
        self.assertIn("no matching ledger event", self.last)
        self.run_with({"result": "harness_valid", "ledger_event": {"result": "harness_valid", "checklist_version": "x"}})
        self.assertIn("no matching ledger event", self.last)

    def test_a_non_object_or_unknown_verdict_is_not_recordable(self) -> None:
        self.run_with("harness_valid")
        self.assertIn("malformed verdict", self.last)
        self.run_with({"result": "stop"})
        self.assertIn("stop", self.last)
        self.run_with({"result": "unverifiable", "ledger_event": None})
        self.assertIn("unverifiable", self.last)


class RunRoot(CohortCase):
    def test_a_missing_or_symlinked_run_root_is_refused(self) -> None:
        link = self.tmp / "linked-runs"
        real = self.tmp / "real-runs"
        real.mkdir()
        os.symlink(real, link)
        for bad in (str(self.tmp / "no-such-runs"), str(link)):
            with self.assertRaisesRegex(launcher.LauncherError, "existing real directory"):
                launcher.Cohort(self.config(run_root=bad)).check()


class GitFailures(CohortCase):
    def setUp(self) -> None:
        super().setUp()
        self.cohort = launcher.Cohort(self.config())
        self.addCleanup(self.cohort.close)  # registered first: closed even if check or setup raises
        self.cohort.check()
        self.cohort.setup()

    def test_a_failing_git_command_is_a_refusal_not_an_empty_answer(self) -> None:
        with self.assertRaisesRegex(launcher.LauncherError, "git rev-parse failed"):
            self.cohort.sh("rev-parse", "refs/heads/no-such-branch", cwd=self.cohort.origin)
        with self.assertRaisesRegex(launcher.LauncherError, "git show failed"):
            self.cohort.git_bytes("show", "0" * 40, cwd=self.cohort.origin)


class UnattributedPush(CohortCase):
    def test_a_push_that_could_not_be_attributed_leaves_an_abort_record_and_nothing_sealed(self) -> None:
        """The stub agents push, so the patched drain marks the cohort mid-run or after the last poll depending on timing: either way it is refused.
        Both outcomes say the push could not be attributed, are LauncherErrors, and leave an abort record and no sealed file."""
        def mark_unverified(cohort) -> None:
            cohort.push_unverified = True
        with mock.patch.object(launcher.Cohort, "drain_pushes", mark_unverified):
            with self.assertRaisesRegex(launcher.LauncherError, "push could not be attributed") as caught:
                launcher.run_cohort(self.config())
        out = self.tmp / "out"
        record = json.loads((out / "abort-record.json").read_text())
        self.assertEqual(record["kind"], type(caught.exception).__name__)
        self.assertIn(record["kind"], ("LauncherError", "NotRecordable"))
        self.assertFalse((out / "ledger.json").exists())
        self.assertFalse((out / "transcript.json").exists())


if __name__ == "__main__":
    unittest.main()
