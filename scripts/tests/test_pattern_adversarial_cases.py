"""Adversarial static cases for the safety, reliability and correctness decision patterns.

Each case feeds a pattern's Verification list evidence that is contradictory or stale in a way
a careless reader could turn into a PASS: an exit code that disagrees with a report, a result
that belongs to a run that did not happen, a failure masked by an unrelated missing field.
Nothing here runs a tool or an agent; the verdicts are what the written lists give, and each
case names the real failure mode it would catch. Cases that restate an existing scenario of
test_pattern_semantics are rejected, so this file adds only new evidence.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_pattern_semantics import SCENARIOS, evaluate  # noqa: E402

# (pattern, case name, evidence, expected verdict, failure mode caught)
CASES = [
    ("redact-before-storing-output", "redaction claimed but the output was never scanned",
     {"scanned": 0, "secrets_found": 3, "all_redacted": 1}, "NOT_VERIFIED",
     "secret leakage: a self-reported redaction is stored without any scan behind it"),
    ("miri-evidence-is-not-soundness", "exit 0 recorded while undefined behavior is reported",
     {"miri_ran": 1, "exit": 0, "ub_reported": 1, "unsupported": 0, "default_checks": 1,
      "unsafe_executed": 1, "claim_is_soundness": 0}, "FAIL",
     "false PASS: the exit status is trusted over the tool's own report"),
    ("miri-evidence-is-not-soundness", "an undefined-behavior report from a run that did not happen",
     {"miri_ran": 0, "exit": 1, "ub_reported": 1, "unsupported": 0, "default_checks": 1,
      "unsafe_executed": 1, "claim_is_soundness": 0}, "NOT_RUN",
     "stale evidence reuse: a report from an earlier run is graded as this run's result"),
    ("scope-advisory-scan-to-the-locked-set", "exit 0 while advisories are reported in the claimed lock",
     {"scan_ran": 1, "exit": 0, "advisories_reported": 2, "lock_matches": 1, "db_fresh": 1,
      "no_ignores": 1, "claim_is_safety": 0}, "FAIL",
     "false PASS: a scanner that exits 0 on findings is read as clean"),
    ("scope-advisory-scan-to-the-locked-set", "clean scan, stale database and a safety claim together",
     {"scan_ran": 1, "exit": 0, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 0,
      "no_ignores": 0, "claim_is_safety": 1}, "NOT_VERIFIED",
     "overclaim: several weakened inputs are each excused by another passing field"),
    ("fuzzing-without-a-crash-is-not-correctness-evidence", "exit 0 while a crash artifact exists",
     {"fuzz_ran": 1, "exit": 0, "crashes_found": 2, "budget_recorded": 1, "claim_is_correctness": 0}, "FAIL",
     "false PASS: a harness that swallows the crash and exits 0 is read as clean"),
    ("fuzzing-without-a-crash-is-not-correctness-evidence", "crash artifact left by an earlier run, fuzzer not run now",
     {"fuzz_ran": 0, "exit": 0, "crashes_found": 1, "budget_recorded": 1, "claim_is_correctness": 0}, "NOT_RUN",
     "stale evidence reuse: an old artifact is graded as this run's finding"),
    ("verify-against-the-locked-dependency-set", "lock error in a locked run whose lock is untracked",
     {"lock_tracked": 0, "lock_matches_revision": 1, "locked_flag": 1, "lock_error": 1, "run_passed": 0}, "FAIL",
     "masked failure: a missing tracking fact turns a real lock error into an unverified result"),
    ("check-write-errors-before-claiming-saved", "durability claim with a checked sync and a buffered writer left to drop",
     {"write_errors_checked": 1, "buffered_flush_on_drop": 1, "claim_is_durable": 1, "sync_checked": 1,
      "claim_is_atomic": 1, "atomic_path_used": 1, "atomicity_documented": 1}, "FAIL",
     "overclaim: a full durable and atomic story is told over an error that is only reported on drop"),
]


def key(fields: dict) -> frozenset:
    return frozenset(fields.items())


class AdversarialPatternCasesTest(unittest.TestCase):
    def test_every_case_gets_its_stated_verdict(self) -> None:
        for pattern, name, fields, want, _ in CASES:
            with self.subTest(pattern=pattern, case=name):
                self.assertEqual(evaluate(pattern, fields), want)

    def test_no_adversarial_case_passes(self) -> None:
        for pattern, name, _, want, _ in CASES:
            with self.subTest(pattern=pattern, case=name):
                self.assertNotEqual(want, "PASS")

    def test_every_case_names_a_real_pattern_and_a_failure_mode(self) -> None:
        for pattern, name, _, _, mode in CASES:
            with self.subTest(case=name):
                self.assertIn(pattern, SCENARIOS)
                self.assertTrue(mode.strip())

    def test_no_case_restates_an_existing_scenario_or_another_case(self) -> None:
        seen: set = set()
        for pattern, name, fields, _, _ in CASES:
            with self.subTest(pattern=pattern, case=name):
                existing = {key(f) for f, _ in SCENARIOS[pattern].values()}
                self.assertNotIn(key(fields), existing)
                self.assertNotIn((pattern, key(fields)), seen)
                seen.add((pattern, key(fields)))

    def test_a_tool_error_still_beats_every_case(self) -> None:
        for pattern, name, fields, _, _ in CASES:
            with self.subTest(pattern=pattern, case=name):
                self.assertEqual(evaluate(pattern, {**fields, "tool_error": True}), "ERROR")


if __name__ == "__main__":
    unittest.main()
