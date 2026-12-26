"""Refusals of the real-run gate that no other test reached: the launch-time CLI re-hash, the exclusive output directory, a result that cannot be written, and a follow-up that names itself.

Same stub-backed gate as test_harness_real_run.py: no real CLI starts and no token is spent.
"""
from __future__ import annotations

import contextlib
import io
import os
import unittest
from unittest import mock

import test_harness_option_b_limits as ob
import test_harness_real_run as base

rr, launcher = base.rr, base.launcher


class Gate(ob.HermeticGate):
    def swapping_probe(self, after: int, raises: bool = False):
        """The CLI hash probe: the pinned value for the first `after` calls, then a different hash (or an OSError)."""
        calls: list[str] = []

        def sha(path: str) -> str:
            calls.append(path)
            if len(calls) <= after:
                return base.CLI_SHA
            if raises:
                raise OSError("gone")
            return "f" * 64
        return sha, calls

    def preparation_calls(self) -> int:
        """How many times the gate hashes the CLI before it starts anything (the count the launch-time re-hash comes after)."""
        sha, calls = self.swapping_probe(10 ** 6)
        self.run_gate(probes=self.probes(cli_sha256=sha), out="count")
        return len(calls) - 1  # the last call is the launch-time one

    def test_a_cli_binary_swapped_after_the_checks_is_refused_at_launch_and_nothing_is_spent(self) -> None:
        n = self.preparation_calls()
        for name in os.listdir(self.markers):
            os.unlink(self.markers / name)  # the counting run consumed the one-shot markers
        sha, calls = self.swapping_probe(n)
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(self.write_auth(name="swap.json"), probes=self.probes(cli_sha256=sha), out="swap")
        self.assertIn("changed between the checks and the launch", str(caught.exception))
        self.assertEqual(len(calls), n + 1)
        self.assertEqual(os.listdir(self.markers), [])  # refused before the markers were spent

    def test_a_cli_binary_that_cannot_be_read_at_launch_is_refused(self) -> None:
        n = self.preparation_calls()
        for name in os.listdir(self.markers):
            os.unlink(self.markers / name)
        sha, _ = self.swapping_probe(n, raises=True)
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(self.write_auth(name="gone.json"), probes=self.probes(cli_sha256=sha), out="gone")
        self.assertIn("cannot be read at launch", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])

    def test_an_existing_empty_output_directory_is_refused_by_the_gate_not_adopted(self) -> None:
        (self.tmp / "taken").mkdir()  # the launcher accepts an empty directory; the gate's exclusive mkdir must not
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(out="taken")
        self.assertIn("must not exist yet", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])

    def test_a_non_empty_output_directory_is_refused_and_left_alone(self) -> None:
        (self.tmp / "taken").mkdir()
        (self.tmp / "taken" / "keep.txt").write_text("mine")
        with self.assertRaisesRegex(launcher.LauncherError, "must be empty or absent") as caught:  # the launcher's own check, not the gate's mkdir
            self.run_gate(out="taken")
        self.assertNotIsInstance(caught.exception, rr.GateError)
        self.assertEqual((self.tmp / "taken" / "keep.txt").read_text(), "mine")
        self.assertEqual(os.listdir(self.markers), [])

    def test_a_missing_parent_of_the_output_directory_is_refused(self) -> None:
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(out="no/such/parent/out")
        self.assertIn("cannot be created", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])

    def test_a_result_that_cannot_be_written_is_printed_in_full_and_the_gate_raises(self) -> None:
        real = launcher.write_atomic

        def failing(path, data, *a, **kw):
            if os.path.basename(str(path)) == rr.RESULT_NAME:
                raise OSError("read-only")
            return real(path, data, *a, **kw)
        err = io.StringIO()
        with mock.patch.object(launcher, "write_atomic", failing), contextlib.redirect_stderr(err):
            with self.assertRaises(rr.GateError) as caught:
                self.run_gate()
        self.assertIn("could not be written", str(caught.exception))
        self.assertIn("the full result follows", err.getvalue())
        import json
        dumped = json.loads(err.getvalue().split("the full result follows\n", 1)[1])  # the whole result is on stderr, not a fragment
        self.assertTrue({"status", "stop_reason", "totals_by_component", "per_agent", "arm", "case_id", "limitations"} <= set(dumped), sorted(dumped))
        self.assertEqual(dumped["arm"], "C")
        self.assertFalse((self.tmp / "out" / rr.RESULT_NAME).exists())


class SelfFollowUp(base.GateCase):
    def test_a_follow_up_cannot_name_its_own_authorization(self) -> None:
        for call in (lambda: rr.preflight_markers(str(self.markers), "a" * 64, "a" * 64),
                     lambda: rr.consume_markers(str(self.markers), "a" * 64, "t", "a" * 64)):
            with self.assertRaises(rr.MarkerExists) as caught:
                call()
            self.assertIn("cannot name itself", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])


if __name__ == "__main__":
    unittest.main()
