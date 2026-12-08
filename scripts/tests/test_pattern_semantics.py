"""Semantic tests for the Verification lists of the decision patterns.

check_patterns.py proves a list is well formed and total; it cannot prove the list
gives the right state. Each pattern here is evaluated over realistic scenarios.
A field that a scenario does not supply makes a comparison on it false. That alone
would let a guard such as `failures = 0` fail open, so every PASS line must name the
evidence it depends on, and test_dropping_any_reported_field_never_leaves_a_pass
removes each field of every PASS scenario to prove it.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_decision_record import check_record, schema_errors, separated  # noqa: E402
# Every skill's pattern directory is scanned so a second skill cannot ship unchecked patterns.
PATTERN_DIRS = sorted(REPO.glob("skills/*/references/patterns"))
PATTERN_FILES = sorted(f for d in PATTERN_DIRS for f in d.glob("*.md"))


def pattern_path(pattern_id: str) -> Path:
    matches = [f for f in PATTERN_FILES if f.stem == pattern_id]
    if len(matches) != 1:
        raise AssertionError(f"pattern {pattern_id!r} found {len(matches)} times")
    return matches[0]


TOKEN = re.compile(r"\s*(?:(?P<num>\d+)|(?P<op>!=|>=|<=|=|>|<)|(?P<par>[()])|(?P<word>[A-Za-z_][A-Za-z0-9_]*))")


def tokenize(cond: str) -> list[tuple[str, str]]:
    cond = cond.replace("tool or parser error", "tool_error")
    tokens, pos = [], 0
    while pos < len(cond):
        m = TOKEN.match(cond, pos)
        if not m or m.end() == pos:
            raise AssertionError(f"cannot tokenize {cond!r} at {pos}")
        kind = m.lastgroup
        tokens.append((kind, m.group(kind)))
        pos = m.end()
    return tokens


def holds(cond: str, fields: dict) -> bool:
    """Evaluate a condition of the ADR 0004 grammar without eval(). A missing field makes a comparison false."""
    tokens = tokenize(cond)
    index = 0

    def peek() -> tuple[str, str] | None:
        return tokens[index] if index < len(tokens) else None

    def take() -> tuple[str, str]:
        nonlocal index
        index += 1
        return tokens[index - 1]

    def expr() -> bool:
        value = term()
        while peek() == ("word", "or"):
            take()
            value = term() or value  # always parse both sides
        return value

    def term() -> bool:
        value = factor()
        while peek() == ("word", "and"):
            take()
            value = factor() and value
        return value

    def factor() -> bool:
        kind, text = take()
        if (kind, text) == ("par", "("):
            value = expr()
            assert take() == ("par", ")")
            return value
        assert kind == "word", f"unexpected {text!r} in {cond!r}"
        if text == "tool_error":
            return bool(fields.get("tool_error", False))
        op = take()[1]
        number = int(take()[1])
        if text not in fields:
            return False
        have = fields[text]
        return {"=": have == number, "!=": have != number, ">": have > number, "<": have < number,
                ">=": have >= number, "<=": have <= number}[op]

    result = expr()
    assert index == len(tokens), f"trailing tokens in {cond!r}"
    return result


def rules_of(pattern_id: str) -> list[tuple[str, str]]:
    text = pattern_path(pattern_id).read_text(encoding="utf-8")
    body = text.split("## Verification\n", 1)[1].split("\n## ", 1)[0].strip().splitlines()
    rules = []
    for line in body:
        cond, state = re.fullmatch(r"- (.+) -> ([A-Z_]+)", line).groups()
        rules.append((cond, state))
    return rules


def evaluate(pattern_id: str, fields: dict) -> str:
    for cond, state in rules_of(pattern_id):
        if cond == "otherwise" or holds(cond, fields):
            return state
    raise AssertionError(f"{pattern_id}: list is not total")


SCENARIOS = {
    "read-diagnostics-by-level": {
        "clean build": ({"exit": 0, "summary_found": 1, "parsed": 1, "errors": 0}, "PASS"),
        "build with two errors": ({"exit": 101, "summary_found": 1, "parsed": 1, "errors": 2}, "FAIL"),
        "failed with no error counted, go deeper": ({"exit": 101, "summary_found": 1, "parsed": 1, "errors": 0}, "NOT_VERIFIED"),
        "no summary line": ({"exit": 101, "summary_found": 0, "parsed": 1, "errors": 3}, "ERROR"),
        "malformed output": ({"exit": 0, "summary_found": 1, "parsed": 0, "errors": 0}, "ERROR"),
        "exit 0 but errors counted": ({"exit": 0, "summary_found": 1, "parsed": 1, "errors": 1}, "NOT_VERIFIED"),
        "tool or parser failure": ({"tool_error": True, "exit": 0, "summary_found": 1, "parsed": 1, "errors": 0}, "ERROR"),
        "exit status missing": ({"summary_found": 1, "parsed": 1, "errors": 0}, "NOT_VERIFIED"),
    },
    "separate-tool-failure-from-pass": {
        "clean run": ({"completed": 1, "exit": 0, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 0}, "PASS"),
        "run with a failing test": ({"completed": 1, "exit": 101, "parsed": 1, "result_found": 1, "failures": 1, "zero_tests": 0}, "FAIL"),
        "non-zero exit without a counted failure": ({"completed": 1, "exit": 2, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 0}, "FAIL"),
        "killed process even with exit 0 recorded": ({"completed": 0, "exit": 0, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 0}, "ERROR"),
        "timeout": ({"completed": 0, "parsed": 0, "result_found": 0, "failures": 0, "zero_tests": 0}, "ERROR"),
        "build failed before any result line": ({"completed": 1, "exit": 101, "parsed": 1, "result_found": 0, "failures": 0, "zero_tests": 0}, "ERROR"),
        "output did not parse": ({"completed": 1, "exit": 0, "parsed": 0, "result_found": 1, "failures": 0, "zero_tests": 0}, "ERROR"),
        "parser crashed": ({"tool_error": True, "completed": 1, "exit": 0, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 0}, "ERROR"),
        "failures field missing": ({"completed": 1, "exit": 0, "parsed": 1, "result_found": 1, "zero_tests": 0}, "NOT_VERIFIED"),
        "zero tests executed, clean exit": ({"completed": 1, "exit": 0, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 1}, "EMPTY_SELECTION"),
        "zero-test report not provided": ({"completed": 1, "exit": 0, "parsed": 1, "result_found": 1, "failures": 0}, "NOT_VERIFIED"),
        "zero tests and a crashing exit": ({"completed": 1, "exit": 101, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 1}, "ERROR"),
        "nextest no tests, documented advisory exit 4": ({"completed": 1, "exit": 4, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 1, "advisory_empty": 1}, "EMPTY_SELECTION"),
        "nextest exit 4 not reported as the advisory": ({"completed": 1, "exit": 4, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 1, "advisory_empty": 0}, "ERROR"),
        "filtered run with zero matches, exit 0": ({"completed": 1, "exit": 0, "parsed": 1, "result_found": 1, "failures": 0, "zero_tests": 1, "advisory_empty": 0}, "EMPTY_SELECTION"),
    },
    "redact-before-storing-output": {
        "nothing secret-shaped found": ({"scanned": 1, "secrets_found": 0}, "PASS"),
        "secrets found and all removed": ({"scanned": 1, "secrets_found": 3, "all_redacted": 1}, "PASS"),
        "secrets found and one left": ({"scanned": 1, "secrets_found": 3, "all_redacted": 0}, "FAIL"),
        "output could not be scanned": ({"scanned": 0, "secrets_found": 0}, "NOT_VERIFIED"),
        "scanner crashed": ({"tool_error": True, "scanned": 1, "secrets_found": 0}, "ERROR"),
        "secrets found, redaction not reported": ({"scanned": 1, "secrets_found": 2}, "NOT_VERIFIED"),
    },
    "miri-evidence-is-not-soundness": {
        "clean run reaching the unsafe code, observed-run claim": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "PASS"),
        "clean run, claim is soundness": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 1}, "NOT_VERIFIED"),
        "clean run that never reaches the unsafe code": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 0, "claim_is_soundness": 0}, "NOT_VERIFIED"),
        "undefined behavior reported": ({"miri_ran": 1, "exit": 1, "ub_reported": 1, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "FAIL"),
        "undefined behavior reported, soundness claimed": ({"miri_ran": 1, "exit": 1, "ub_reported": 2, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 1}, "FAIL"),
        "stopped on an unsupported operation, exit 0 recorded": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 1, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "NOT_VERIFIED"),
        "miri did not run": ({"miri_ran": 0, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "NOT_RUN"),
        "non-zero exit without a report": ({"miri_ran": 1, "exit": 101, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "FAIL"),
        "tool failure": ({"tool_error": True, "miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "ERROR"),
        "clean run with a check-disabling flag": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 0, "unsafe_executed": 1, "claim_is_soundness": 0}, "NOT_VERIFIED"),
        "flags unknown": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "unsafe_executed": 1, "claim_is_soundness": 0}, "NOT_VERIFIED"),
        "unreached unsafe code and a soundness claim": ({"miri_ran": 1, "exit": 0, "ub_reported": 0, "unsupported": 0, "default_checks": 1, "unsafe_executed": 0, "claim_is_soundness": 1}, "NOT_VERIFIED"),
        "undefined behavior and an unsupported stop": ({"miri_ran": 1, "exit": 1, "ub_reported": 1, "unsupported": 1, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "FAIL"),
        "non-zero exit and an unsupported stop": ({"miri_ran": 1, "exit": 1, "ub_reported": 0, "unsupported": 1, "default_checks": 1, "unsafe_executed": 1, "claim_is_soundness": 0}, "NOT_VERIFIED"),
    },
    "check-overflow-in-the-claimed-profile": {
        "same resolved setting, run passed": ({"run_passed": 1, "settings_known": 1, "profiles_match": 1}, "PASS"),
        "run under checks-on cited for a checks-off build": ({"run_passed": 1, "settings_known": 1, "profiles_match": 0}, "NOT_VERIFIED"),
        "settings assumed from profile names": ({"run_passed": 1, "settings_known": 0, "profiles_match": 1}, "NOT_VERIFIED"),
        "run itself did not pass": ({"run_passed": 0, "settings_known": 1, "profiles_match": 1}, "NOT_VERIFIED"),
        "nothing established": ({"run_passed": 1, "settings_known": 0, "profiles_match": 0}, "NOT_VERIFIED"),
        "tool failure": ({"tool_error": True, "run_passed": 1, "settings_known": 1, "profiles_match": 1}, "ERROR"),
    },
    "match-ffi-abi-to-expected-unwinding": {
        "nothing crosses, panics caught inside": ({"crossing_possible": 0, "foreign_enters": 0, "unwind_expected": 0}, "PASS"),
        "crossing intended with documented unwinding caller": ({"unwind_expected": 1, "abi_unwind": 1, "caller_unwind_documented": 1, "panic_unwind": 1}, "PASS"),
        "panic can reach a non-unwinding boundary and abort is accepted": ({"crossing_possible": 1, "abi_unwind": 0, "abort_ok": 1, "foreign_enters": 0, "unwind_expected": 0}, "PASS"),
        "foreign exception into a non-unwinding ABI": ({"foreign_enters": 1, "abi_unwind": 0, "unwind_expected": 0, "crossing_possible": 0}, "FAIL"),
        "crossing intended but ABI does not unwind": ({"unwind_expected": 1, "abi_unwind": 0, "caller_unwind_documented": 1, "panic_unwind": 1}, "FAIL"),
        "-unwind ABI built with panic=abort: no panic crosses": ({"unwind_expected": 1, "abi_unwind": 1, "caller_unwind_documented": 1, "panic_unwind": 0}, "NOT_VERIFIED"),
        "panic strategy unknown": ({"unwind_expected": 1, "abi_unwind": 1, "caller_unwind_documented": 1}, "NOT_VERIFIED"),
        "foreign exception into a non-unwinding ABI even if abort is accepted": ({"foreign_enters": 1, "abi_unwind": 0, "abort_ok": 1, "crossing_possible": 1, "unwind_expected": 0}, "FAIL"),
        "foreign exception with an -unwind ABI is not decided here": ({"foreign_enters": 1, "abi_unwind": 1, "unwind_expected": 0, "crossing_possible": 0}, "NOT_VERIFIED"),
        "panic can cross an -unwind ABI nobody expects": ({"crossing_possible": 1, "abi_unwind": 1, "unwind_expected": 0, "foreign_enters": 0}, "NOT_VERIFIED"),
        "panic reaches a non-unwinding boundary and abort is not acceptable": ({"crossing_possible": 1, "abi_unwind": 0, "abort_ok": 0, "foreign_enters": 0, "unwind_expected": 0}, "FAIL"),
        "unwinding ABI but caller behavior unknown": ({"unwind_expected": 1, "abi_unwind": 1}, "NOT_VERIFIED"),
        "unwinding ABI, caller not documented to cope": ({"unwind_expected": 1, "abi_unwind": 1, "caller_unwind_documented": 0}, "NOT_VERIFIED"),
        "nothing established": ({}, "NOT_VERIFIED"),
        "tool failure": ({"tool_error": True, "crossing_possible": 0, "foreign_enters": 0, "unwind_expected": 0}, "ERROR"),
    },
    "separate-data-races-from-race-conditions": {
        "data-race claim, safe code that builds": ({"build_ok": 1, "unsafe_present": 0, "claim_is_data_race": 1}, "PASS"),
        "broad claim, safe code, exploration of the real code complete without failures": ({"build_ok": 1, "unsafe_present": 0, "explored_real_code": 1, "exploration_complete": 1, "interleaving_failures": 0, "claim_is_data_race": 0}, "PASS"),
        "data-race claim but unsafe code present": ({"build_ok": 1, "unsafe_present": 1, "claim_is_data_race": 1}, "NOT_VERIFIED"),
        "data-race claim, build failed": ({"build_ok": 0, "unsafe_present": 0, "claim_is_data_race": 1}, "NOT_VERIFIED"),
        "broad claim from safe code that builds: deadlock not excluded": ({"build_ok": 1, "unsafe_present": 0, "claim_is_data_race": 0}, "NOT_VERIFIED"),
        "broad claim, exploration incomplete": ({"exploration_complete": 0, "interleaving_failures": 0, "claim_is_data_race": 0}, "NOT_VERIFIED"),
        "broad claim, only passing tests": ({"build_ok": 1, "unsafe_present": 0, "claim_is_data_race": 0, "exploration_complete": 0}, "NOT_VERIFIED"),
        "a failing interleaving is found": ({"exploration_complete": 1, "interleaving_failures": 1, "claim_is_data_race": 0}, "FAIL"),
        "failure reported by an incomplete exploration is still a failure": ({"exploration_complete": 0, "interleaving_failures": 1, "claim_is_data_race": 0}, "FAIL"),
        "broad claim, clean exploration, but unsafe code present": ({"build_ok": 1, "unsafe_present": 1, "explored_real_code": 1, "exploration_complete": 1, "interleaving_failures": 0, "claim_is_data_race": 0}, "NOT_VERIFIED"),
        "broad claim, clean exploration of a model, not the real code": ({"build_ok": 1, "unsafe_present": 0, "explored_real_code": 0, "exploration_complete": 1, "interleaving_failures": 0, "claim_is_data_race": 0}, "NOT_VERIFIED"),
        "broad claim, clean exploration but the code did not build": ({"build_ok": 0, "unsafe_present": 0, "explored_real_code": 1, "exploration_complete": 1, "interleaving_failures": 0, "claim_is_data_race": 0}, "NOT_VERIFIED"),
        "a failing interleaving beats a safe-code data-race pass": ({"build_ok": 1, "unsafe_present": 0, "claim_is_data_race": 1, "interleaving_failures": 2}, "FAIL"),
        "exploration says complete but claim scope not stated": ({"build_ok": 1, "unsafe_present": 0, "explored_real_code": 1, "exploration_complete": 1, "interleaving_failures": 0}, "NOT_VERIFIED"),
        "tool failure": ({"tool_error": True, "build_ok": 1, "unsafe_present": 0, "claim_is_data_race": 1}, "ERROR"),
    },
    "verify-against-the-locked-dependency-set": {
        "locked run against the tracked lock passed": ({"lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 1, "lock_error": 0, "run_passed": 1}, "PASS"),
        "unlocked run, or offline alone": ({"lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 0, "lock_error": 0, "run_passed": 1}, "NOT_VERIFIED"),
        "lock not tracked": ({"lock_tracked": 0, "lock_matches_revision": 1, "locked_flag": 1, "lock_error": 0, "run_passed": 1}, "NOT_VERIFIED"),
        "uncommitted lock differs from the revision's lock": ({"lock_tracked": 1, "lock_matches_revision": 0, "locked_flag": 1, "lock_error": 0, "run_passed": 1}, "NOT_VERIFIED"),
        "locked run stopped because the lock would change": ({"lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 1, "lock_error": 1, "run_passed": 0}, "FAIL"),
        "locked run stopped because the lock is missing": ({"lock_tracked": 0, "locked_flag": 1, "lock_error": 1, "run_passed": 0}, "FAIL"),
        "locked run whose tests failed": ({"lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 1, "lock_error": 0, "run_passed": 0}, "NOT_VERIFIED"),
        "lock error seen in an unlocked run is not this pattern's failure": ({"lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 0, "lock_error": 1, "run_passed": 0}, "NOT_VERIFIED"),
        "lock error not reported": ({"lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 1, "run_passed": 1}, "NOT_VERIFIED"),
        "tracking not reported": ({"lock_matches_revision": 1, "locked_flag": 1, "lock_error": 0, "run_passed": 1}, "NOT_VERIFIED"),
        "tool failure": ({"tool_error": True, "lock_tracked": 1, "lock_matches_revision": 1, "locked_flag": 1, "lock_error": 0, "run_passed": 1}, "ERROR"),
    },
    "claim-semver-compatibility-only-from-tool-output": {
        "clean report, narrow claim": ({"tool_ran": 1, "exit": 0, "breaking_reported": 0, "baseline_named": 1, "scope_covered": 1, "claim_is_full": 0}, "PASS"),
        "clean report, full compatibility claimed": ({"tool_ran": 1, "exit": 0, "breaking_reported": 0, "baseline_named": 1, "scope_covered": 1, "claim_is_full": 1}, "NOT_VERIFIED"),
        "breaking change reported": ({"tool_ran": 1, "exit": 1, "breaking_reported": 2, "baseline_named": 1, "scope_covered": 1, "claim_is_full": 0}, "FAIL"),
        "no tool run, diff read by eye": ({"tool_ran": 0, "exit": 0, "breaking_reported": 0, "baseline_named": 0, "scope_covered": 0, "claim_is_full": 0}, "NOT_RUN"),
        "tool crashed without a report": ({"tool_ran": 1, "exit": 101, "breaking_reported": 0, "baseline_named": 1, "scope_covered": 1, "claim_is_full": 0}, "ERROR"),
        "baseline not named": ({"tool_ran": 1, "exit": 0, "breaking_reported": 0, "baseline_named": 0, "scope_covered": 1, "claim_is_full": 0}, "NOT_VERIFIED"),
        "feature set or target unknown": ({"tool_ran": 1, "exit": 0, "breaking_reported": 0, "baseline_named": 1, "scope_covered": 0, "claim_is_full": 0}, "NOT_VERIFIED"),
    },
    "claim-msrv-only-from-a-build-with-that-toolchain": {
        "locked build and tests passed on the named toolchain": ({"declared_matches": 1, "toolchain_matches": 1, "locked_flag": 1, "scope_covered": 1, "toolchain_run": 1, "run_passed": 1}, "PASS"),
        "field declared but never built": ({"declared_matches": 1, "toolchain_matches": 0, "locked_flag": 0, "scope_covered": 0, "toolchain_run": 0, "run_passed": 0}, "NOT_RUN"),
        "built with a newer toolchain": ({"declared_matches": 1, "toolchain_matches": 0, "locked_flag": 1, "scope_covered": 1, "toolchain_run": 1, "run_passed": 1}, "NOT_VERIFIED"),
        "build failed on the named toolchain": ({"declared_matches": 1, "toolchain_matches": 1, "locked_flag": 1, "scope_covered": 1, "toolchain_run": 1, "run_passed": 0}, "FAIL"),
        "failure without the locked set is not a refutation": ({"declared_matches": 1, "toolchain_matches": 1, "locked_flag": 0, "scope_covered": 1, "toolchain_run": 1, "run_passed": 0}, "NOT_VERIFIED"),
        "passed without the locked set": ({"declared_matches": 1, "toolchain_matches": 1, "locked_flag": 0, "scope_covered": 1, "toolchain_run": 1, "run_passed": 1}, "NOT_VERIFIED"),
        "default features only": ({"declared_matches": 1, "toolchain_matches": 1, "locked_flag": 1, "scope_covered": 0, "toolchain_run": 1, "run_passed": 1}, "NOT_VERIFIED"),
        "claimed version differs from the field": ({"declared_matches": 0, "toolchain_matches": 1, "locked_flag": 1, "scope_covered": 1, "toolchain_run": 1, "run_passed": 1}, "NOT_VERIFIED"),
    },
    "claim-target-support-only-from-a-build-for-that-target": {
        "check for the claimed target and features passed": ({"target_run": 1, "exit": 0, "target_matches": 1, "features_match": 1, "claim_needs_run": 0}, "PASS"),
        "host build only": ({"target_run": 0, "exit": 0, "target_matches": 0, "features_match": 1, "claim_needs_run": 0}, "NOT_RUN"),
        "built a different target": ({"target_run": 1, "exit": 0, "target_matches": 0, "features_match": 1, "claim_needs_run": 0}, "NOT_VERIFIED"),
        "default features for a no_std claim": ({"target_run": 1, "exit": 0, "target_matches": 1, "features_match": 0, "claim_needs_run": 0}, "NOT_VERIFIED"),
        "target build failed": ({"target_run": 1, "exit": 101, "target_matches": 1, "features_match": 1, "claim_needs_run": 0}, "FAIL"),
        "claim is that it runs on the target": ({"target_run": 1, "exit": 0, "target_matches": 1, "features_match": 1, "claim_needs_run": 1}, "NOT_VERIFIED"),
    },
    "scope-advisory-scan-to-the-locked-set": {
        "clean scan of the claimed lock with a fresh database": ({"scan_ran": 1, "exit": 0, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 0}, "PASS"),
        "clean scan, safety claimed": ({"scan_ran": 1, "exit": 0, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 1}, "NOT_VERIFIED"),
        "clean scan of a different lockfile": ({"scan_ran": 1, "exit": 0, "advisories_reported": 0, "lock_matches": 0, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 0}, "NOT_VERIFIED"),
        "stale or unrecorded database": ({"scan_ran": 1, "exit": 0, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 0, "no_ignores": 1, "claim_is_safety": 0}, "NOT_VERIFIED"),
        "advisory ignored": ({"scan_ran": 1, "exit": 0, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 1, "no_ignores": 0, "claim_is_safety": 0}, "NOT_VERIFIED"),
        "advisory found in the claimed lock": ({"scan_ran": 1, "exit": 1, "advisories_reported": 1, "lock_matches": 1, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 0}, "FAIL"),
        "advisory found in a different lockfile": ({"scan_ran": 1, "exit": 1, "advisories_reported": 1, "lock_matches": 0, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 0}, "NOT_VERIFIED"),
        "scan did not run": ({"scan_ran": 0, "exit": 0, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 0}, "NOT_RUN"),
        "scanner failed without findings": ({"scan_ran": 1, "exit": 2, "advisories_reported": 0, "lock_matches": 1, "db_fresh": 1, "no_ignores": 1, "claim_is_safety": 0}, "ERROR"),
    },
    "fuzzing-without-a-crash-is-not-correctness-evidence": {
        "no crash within a recorded budget, narrow claim": ({"fuzz_ran": 1, "exit": 0, "crashes_found": 0, "budget_recorded": 1, "claim_is_correctness": 0}, "PASS"),
        "no crash, correctness claimed": ({"fuzz_ran": 1, "exit": 0, "crashes_found": 0, "budget_recorded": 1, "claim_is_correctness": 1}, "NOT_VERIFIED"),
        "no crash, budget not recorded": ({"fuzz_ran": 1, "exit": 0, "crashes_found": 0, "budget_recorded": 0, "claim_is_correctness": 0}, "NOT_VERIFIED"),
        "crash artifact produced": ({"fuzz_ran": 1, "exit": 77, "crashes_found": 1, "budget_recorded": 1, "claim_is_correctness": 0}, "FAIL"),
        "crash found, correctness claimed": ({"fuzz_ran": 1, "exit": 77, "crashes_found": 1, "budget_recorded": 1, "claim_is_correctness": 1}, "FAIL"),
        "fuzzer never ran": ({"fuzz_ran": 0, "exit": 0, "crashes_found": 0, "budget_recorded": 0, "claim_is_correctness": 0}, "NOT_RUN"),
        "fuzzer failed without an artifact": ({"fuzz_ran": 1, "exit": 1, "crashes_found": 0, "budget_recorded": 1, "claim_is_correctness": 0}, "ERROR"),
    },
    "choose-dispatch-form-from-the-variant-set": {
        "all evidence present, tests pass": ({"check_ran": 1, "tests_pass": 1, "set_listed": 1, "openness_recorded": 1, "speed_unmeasured": 0}, "PASS"),
        "tests ran and one failed": ({"check_ran": 1, "tests_pass": 0, "set_listed": 1, "openness_recorded": 1, "speed_unmeasured": 0}, "FAIL"),
        "tests never ran": ({"set_listed": 1, "openness_recorded": 1, "speed_unmeasured": 0, "check_ran": 0, "tests_pass": 0}, "NOT_RUN"),
        "tool or parser failure": ({"check_ran": 1, "tests_pass": 1, "set_listed": 1, "openness_recorded": 1, "speed_unmeasured": 0, "tool_error": True}, "ERROR"),
        "implementors not all listed": ({"check_ran": 1, "tests_pass": 1, "set_listed": 0, "openness_recorded": 1, "speed_unmeasured": 0}, "NOT_VERIFIED"),
        "extensibility not recorded": ({"check_ran": 1, "tests_pass": 1, "set_listed": 1, "openness_recorded": 0, "speed_unmeasured": 0}, "NOT_VERIFIED"),
        "speed is the only reason and unmeasured": ({"check_ran": 1, "tests_pass": 1, "set_listed": 1, "openness_recorded": 1, "speed_unmeasured": 1}, "NOT_VERIFIED"),
        "speed reason unmeasured even with a failing test is FAIL first": ({"check_ran": 1, "tests_pass": 0, "set_listed": 1, "openness_recorded": 1, "speed_unmeasured": 1}, "FAIL"),
    },
    "justify-an-ownership-change-by-a-named-need": {
        "need named, tests pass": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "error_only": 0, "speed_unmeasured": 0}, "PASS"),
        "tests ran and one failed": ({"check_ran": 1, "tests_pass": 0, "need_named": 1, "error_only": 0, "speed_unmeasured": 0}, "FAIL"),
        "tests never ran": ({"need_named": 1, "error_only": 0, "speed_unmeasured": 0, "check_ran": 0, "tests_pass": 0}, "NOT_RUN"),
        "tool or parser failure": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "error_only": 0, "speed_unmeasured": 0, "tool_error": True}, "ERROR"),
        "clone only made the compiler error go away": ({"check_ran": 1, "tests_pass": 1, "need_named": 0, "error_only": 1, "speed_unmeasured": 0}, "NOT_VERIFIED"),
        "no reason named": ({"check_ran": 1, "tests_pass": 1, "need_named": 0, "error_only": 0, "speed_unmeasured": 0}, "NOT_VERIFIED"),
        "speed reason with no measurement": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "error_only": 0, "speed_unmeasured": 1}, "NOT_VERIFIED"),
        "error-only flag not reported": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "speed_unmeasured": 0}, "NOT_VERIFIED"),
    },
    "use-explicit-lifetimes-only-when-elision-cannot-state-the-contract": {
        "elided form checked, relation named, tests pass": ({"check_ran": 1, "tests_pass": 1, "elision_checked": 1, "relation_named": 1}, "PASS"),
        "tests ran and one failed": ({"check_ran": 1, "tests_pass": 0, "elision_checked": 1, "relation_named": 1}, "FAIL"),
        "tests never ran": ({"elision_checked": 1, "relation_named": 1, "check_ran": 0, "tests_pass": 0}, "NOT_RUN"),
        "tool or parser failure": ({"check_ran": 1, "tests_pass": 1, "elision_checked": 1, "relation_named": 1, "tool_error": True}, "ERROR"),
        "elided form never tried": ({"check_ran": 1, "tests_pass": 1, "elision_checked": 0, "relation_named": 1}, "NOT_VERIFIED"),
        "relation between input and output not stated": ({"check_ran": 1, "tests_pass": 1, "elision_checked": 1, "relation_named": 0}, "NOT_VERIFIED"),
    },
    "choose-the-error-shape-from-the-caller-need": {
        "need named, no unexplained panic, tests pass": ({"check_ran": 1, "tests_pass": 1, "caller_need_named": 1, "unjustified_panics": 0, "error_trait_ok": 1}, "PASS"),
        "tests ran and one failed": ({"check_ran": 1, "tests_pass": 0, "caller_need_named": 1, "unjustified_panics": 0, "error_trait_ok": 1}, "FAIL"),
        "tests never ran": ({"caller_need_named": 1, "unjustified_panics": 0, "error_trait_ok": 1, "check_ran": 0, "tests_pass": 0}, "NOT_RUN"),
        "tool or parser failure": ({"check_ran": 1, "tests_pass": 1, "caller_need_named": 1, "unjustified_panics": 0, "error_trait_ok": 1, "tool_error": True}, "ERROR"),
        "an unwrap with no stated invariant remains": ({"check_ran": 1, "tests_pass": 1, "caller_need_named": 1, "unjustified_panics": 2, "error_trait_ok": 1}, "FAIL"),
        "panic count not reported": ({"check_ran": 1, "tests_pass": 1, "caller_need_named": 1, "error_trait_ok": 1}, "NOT_VERIFIED"),
        "caller need not read": ({"check_ran": 1, "tests_pass": 1, "caller_need_named": 0, "unjustified_panics": 0, "error_trait_ok": 1}, "NOT_VERIFIED"),
        "public error type lacks Error impl": ({"check_ran": 1, "tests_pass": 1, "caller_need_named": 1, "unjustified_panics": 0, "error_trait_ok": 0}, "NOT_VERIFIED"),
    },
    "rewrite-between-iterator-and-loop-only-with-equivalence-evidence": {
        "semantics compared, tests pass": ({"check_ran": 1, "tests_pass": 1, "semantics_compared": 1, "speed_unmeasured": 0}, "PASS"),
        "tests ran and one failed": ({"check_ran": 1, "tests_pass": 0, "semantics_compared": 1, "speed_unmeasured": 0}, "FAIL"),
        "tests never ran": ({"semantics_compared": 1, "speed_unmeasured": 0, "check_ran": 0, "tests_pass": 0}, "NOT_RUN"),
        "tool or parser failure": ({"check_ran": 1, "tests_pass": 1, "semantics_compared": 1, "speed_unmeasured": 0, "tool_error": True}, "ERROR"),
        "laziness, early exit and order not compared": ({"check_ran": 1, "tests_pass": 1, "semantics_compared": 0, "speed_unmeasured": 0}, "NOT_VERIFIED"),
        "rewrite claimed faster with no measurement": ({"check_ran": 1, "tests_pass": 1, "semantics_compared": 1, "speed_unmeasured": 1}, "NOT_VERIFIED"),
    },
    "add-a-newtype-or-builder-only-for-a-named-need": {
        "private item, need named, tests pass": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "public_item": 0}, "PASS"),
        "public item, need named, semver PASS, tests pass": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "public_item": 1, "semver_pass": 1}, "PASS"),
        "public item without a semver result": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "public_item": 1, "semver_pass": 0}, "NOT_VERIFIED"),
        "need not named": ({"check_ran": 1, "tests_pass": 1, "need_named": 0, "public_item": 0}, "NOT_VERIFIED"),
        "visibility not reported": ({"check_ran": 1, "tests_pass": 1, "need_named": 1}, "NOT_VERIFIED"),
        "tests ran and one failed": ({"check_ran": 1, "tests_pass": 0, "need_named": 1, "public_item": 0}, "FAIL"),
        "tests never ran": ({"need_named": 1, "public_item": 0, "check_ran": 0, "tests_pass": 0}, "NOT_RUN"),
        "tool or parser failure": ({"check_ran": 1, "tests_pass": 1, "need_named": 1, "public_item": 0, "tool_error": True}, "ERROR"),
    },
    "reuse-another-agents-result-only-when-identity-matches": {
        'every identity field matches, receipt passes, scope covered': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'PASS'),
        'receipt unreadable, malformed or hash not bound': ({'receipt_read': 0, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'receipt unreadable and identity unknown': ({'receipt_read': 0, 'receipt_pass': 1, 'source_same': 0, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'receipt read status not reported': ({'receipt_pass': 1, 'source_same': 0, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'source state differs: commit, dirty diff or submodules': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 0, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'FAIL'),
        'lock file hash differs': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 0, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'FAIL'),
        'toolchain, channel, target or profile differs': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 0, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'FAIL'),
        'flags recipe and hash both comparable and differ': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 0, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'FAIL'),
        'flags recipes differ so the hashes are not comparable': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 0, 'flags_same': 0, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'resolved features differ': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 0, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'FAIL'),
        'identity mismatch beats a receipt that did not pass': ({'receipt_read': 1, 'receipt_pass': 0, 'source_same': 0, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'FAIL'),
        'identity matches but verification did not pass or selection empty': ({'receipt_read': 1, 'receipt_pass': 0, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'receipt omits a package or target of the claim': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 0, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'claim not matched to a verified item or in unverified scope': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 0, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'check-only receipt reused as test evidence': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 0, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'reused artifacts without provenance': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 0}, 'NOT_VERIFIED'),
        'flags comparability not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'flags comparison not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'source comparison not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'lock comparison not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'toolchain comparison not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'features comparison not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'package coverage not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'scope coverage not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'run kind not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'cache provenance not reported': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1}, 'NOT_VERIFIED'),
        'receipt pass not reported': ({'receipt_read': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1}, 'NOT_VERIFIED'),
        'tool failure': ({'receipt_read': 1, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1, 'tool_error': True}, 'ERROR'),
        'tool failure with receipt unreadable': ({'receipt_read': 0, 'receipt_pass': 1, 'source_same': 1, 'lock_same': 1, 'toolchain_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'features_same': 1, 'packages_cover': 1, 'scope_covered': 1, 'run_kind_covers': 1, 'cache_provenance': 1, 'tool_error': True}, 'ERROR'),
    },
    "choose-target-directory-sharing-from-measurement": {
        'shared directory, same identity, wait and disk in budget, no cache tool': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'PASS'),
        'shared directory plus a cache tool whose limits were handled': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 1, 'cache_kinds_checked': 1}, 'PASS'),
        'private directories, costed, timed under the planned load, within budgets': ({'share_proposed': 0, 'private_costed': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1}, 'PASS'),
        'shared directory with different identity': ({'share_proposed': 1, 'identity_same': 0, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'FAIL'),
        'different identity beats a missing measurement': ({'share_proposed': 1, 'identity_same': 0, 'concurrency_measured': 0, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'FAIL'),
        'different identity with a cache tool': ({'share_proposed': 1, 'identity_same': 0, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 1, 'cache_kinds_checked': 1}, 'FAIL'),
        'shared but never timed under the planned load': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 0, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'shared with wait over the budget fixed beforehand': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 0, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'shared with disk over the budget after the timed run': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 0, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'cache tool proposed and its limits not handled': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 1, 'cache_kinds_checked': 0}, 'NOT_VERIFIED'),
        'cache tool proposed and its limits not reported': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 1}, 'NOT_VERIFIED'),
        'cache tool question not reported': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'identity not reported': ({'share_proposed': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'concurrency not reported': ({'share_proposed': 1, 'identity_same': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'wait not reported': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'shared disk not reported': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'sharing question not reported': ({'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0}, 'NOT_VERIFIED'),
        'private directories never costed': ({'share_proposed': 0, 'private_costed': 0, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'private directories over the disk budget': ({'share_proposed': 0, 'private_costed': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 0}, 'NOT_VERIFIED'),
        'private directories never timed under the planned load': ({'share_proposed': 0, 'private_costed': 1, 'concurrency_measured': 0, 'wait_within_budget': 1, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'private directories with waiting over budget from machine contention': ({'share_proposed': 0, 'private_costed': 1, 'concurrency_measured': 1, 'wait_within_budget': 0, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'private cost not reported': ({'share_proposed': 0, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'private concurrency not reported': ({'share_proposed': 0, 'private_costed': 1, 'wait_within_budget': 1, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'private wait not reported': ({'share_proposed': 0, 'private_costed': 1, 'concurrency_measured': 1, 'disk_within_budget': 1}, 'NOT_VERIFIED'),
        'private disk not reported': ({'share_proposed': 0, 'private_costed': 1, 'concurrency_measured': 1, 'wait_within_budget': 1}, 'NOT_VERIFIED'),
        'tool failure': ({'share_proposed': 1, 'identity_same': 1, 'concurrency_measured': 1, 'wait_within_budget': 1, 'disk_within_budget': 1, 'cache_tool_proposed': 0, 'tool_error': True}, 'ERROR'),
    },
    "restore-cached-artifacts-only-with-matching-identity-and-provenance": {
        'all identity, receipt, provenance, integrity and write-access checks confirmed': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'PASS'),
        'restored entry built from different source': ({'entry_reused': 1, 'source_same': 0, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'restored entry built with a different toolchain': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 0, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'restored entry built against a different lockfile': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 0, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'restored entry built with different resolved features': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 0, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'restored entry from a different profile': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 0, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'comparable flags hashes differ': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 0, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'producer receipt hashes to a different value than referenced': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 0, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'producer receipt identity differs from this build': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 0, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'recomputed content hash differs from the manifest hash': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 0, 'write_access_listed': 1}, 'FAIL'),
        'two different causes together': ({'entry_reused': 1, 'source_same': 0, 'toolchain_same': 1, 'lock_same': 0, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'receipt tampering and artifact mismatch together': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 0, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 0, 'write_access_listed': 1}, 'FAIL'),
        'different source beats unreported checks': ({'entry_reused': 1, 'source_same': 0}, 'FAIL'),
        'hash mismatch beats unreported checks': ({'entry_reused': 1, 'integrity_equal': 0}, 'FAIL'),
        'receipt hash mismatch beats unreported checks': ({'entry_reused': 1, 'receipt_hash_ok': 0}, 'FAIL'),
        'flags difference with comparable recipes beats unreported checks': ({'entry_reused': 1, 'flags_comparable': 1, 'flags_same': 0}, 'FAIL'),
        'another difference beats incomparable flags': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 0, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 0, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'FAIL'),
        'identity differs but restore not reported': ({'source_same': 0, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'flags recipes differ so hashes are not comparable': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 0, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'flags recipes differ and a differing hash is reported anyway': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 0, 'flags_same': 0, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'producer receipt records reuse of a further entry': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 0, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'producer not on the list or write history not covered': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 0, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'permission read showed an unlisted writer can write': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 0}, 'NOT_VERIFIED'),
        'entry_reused not reported': ({'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'source_same not reported': ({'entry_reused': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'toolchain_same not reported': ({'entry_reused': 1, 'source_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'lock_same not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'features_same not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'profile_same not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'flags_comparable not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'flags_same not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'receipt_hash_ok not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'receipt_identity_same not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'receipt_no_further_reuse not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'producer_listed not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'integrity_equal': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'integrity_equal not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'write_access_listed': 1}, 'NOT_VERIFIED'),
        'write_access_listed not reported': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1}, 'NOT_VERIFIED'),
        'tool failure': ({'entry_reused': 1, 'source_same': 1, 'toolchain_same': 1, 'lock_same': 1, 'features_same': 1, 'profile_same': 1, 'flags_comparable': 1, 'flags_same': 1, 'receipt_hash_ok': 1, 'receipt_identity_same': 1, 'receipt_no_further_reuse': 1, 'producer_listed': 1, 'integrity_equal': 1, 'write_access_listed': 1, 'tool_error': True}, 'ERROR'),
    },
    "deduplicate-an-identical-build-before-starting-another": {
        'no identical run found, rechecked after recording, own run recorded': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 1}, 'PASS'),
        'waited for an identical run and the reuse rule passed': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 1, 'wait_abandoned': 0, 'reuse_rule_passed': 1}, 'PASS'),
        'duplicate started with reason and own run recorded': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 0, 'reason_recorded': 1, 'own_run_recorded': 1}, 'PASS'),
        'wait abandoned, reason and measured wait recorded, own run recorded': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_abandoned': 1, 'reason_recorded': 1, 'own_run_recorded': 1}, 'PASS'),
        'plan cancels a run not started by this agent': ({'touches_foreign_run': 1, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 0, 'reason_recorded': 1, 'own_run_recorded': 1}, 'FAIL'),
        'foreign action alone': ({'touches_foreign_run': 1}, 'FAIL'),
        'scan narrower than every party or liveness unchecked': ({'touches_foreign_run': 0, 'others_discovered': 0, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'scan narrower with a duplicate found': ({'touches_foreign_run': 0, 'others_discovered': 0, 'duplicate_found': 1, 'wait_chosen': 0, 'reason_recorded': 1, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'earlier identical record found after own record': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 0, 'no_earlier_identical_after_record': 0, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'recheck after recording not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 0, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'own run not recorded': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 0}, 'NOT_VERIFIED'),
        'own run record not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1}, 'NOT_VERIFIED'),
        'waited past the fixed limit and reported as reused': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 0, 'wait_abandoned': 0, 'reuse_rule_passed': 1}, 'NOT_VERIFIED'),
        'wait ended without reuse but reported as a clean wait': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 1, 'wait_abandoned': 1, 'reuse_rule_passed': 1}, 'NOT_VERIFIED'),
        'waited but reuse rule did not pass': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 1, 'wait_abandoned': 0, 'reuse_rule_passed': 0}, 'NOT_VERIFIED'),
        'wait abandoned without a recorded reason': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_abandoned': 1, 'reason_recorded': 0, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'wait abandoned and own run not recorded': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_abandoned': 1, 'reason_recorded': 1, 'own_run_recorded': 0}, 'NOT_VERIFIED'),
        'duplicate started without a recorded reason': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 0, 'reason_recorded': 0, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'duplicate reason not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 0, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'duplicate started and not recorded': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 0, 'reason_recorded': 1, 'own_run_recorded': 0}, 'NOT_VERIFIED'),
        'foreign-run question not reported': ({'others_discovered': 1, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'discovery not reported': ({'touches_foreign_run': 0, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'duplicate lookup not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 1}, 'NOT_VERIFIED'),
        'discovery missing with a found duplicate': ({'touches_foreign_run': 0, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 1, 'wait_abandoned': 0, 'reuse_rule_passed': 1}, 'NOT_VERIFIED'),
        'wait choice not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_within_budget': 1, 'wait_abandoned': 0, 'reuse_rule_passed': 1}, 'NOT_VERIFIED'),
        'wait not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_abandoned': 0, 'reuse_rule_passed': 1}, 'NOT_VERIFIED'),
        'wait outcome not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 1, 'reuse_rule_passed': 1}, 'NOT_VERIFIED'),
        'reuse rule not reported': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 1, 'wait_chosen': 1, 'wait_within_budget': 1, 'wait_abandoned': 0}, 'NOT_VERIFIED'),
        'tool failure': ({'touches_foreign_run': 0, 'others_discovered': 1, 'duplicate_found': 0, 'no_earlier_identical_after_record': 1, 'own_run_recorded': 1, 'tool_error': True}, 'ERROR'),
    },
    "keep-queue-order-unless-a-recorded-rule-allows-moving-ahead": {
        'keeps recorded order, start gated, own wait within bound': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 1}, 'PASS'),
        'authorized move with a recorded reason, starvation checked, start gated': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'PASS'),
        "plan edits another party's entry": ({'touches_foreign_entry': 1, 'queue_read': 1, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 1}, 'FAIL'),
        'foreign edit alone': ({'touches_foreign_entry': 1}, 'FAIL'),
        'foreign edit beats a fully authorized move': ({'touches_foreign_entry': 1, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'FAIL'),
        'moves ahead and no rule allows it': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 0, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'FAIL'),
        'moves ahead and no allowance, nothing else reported': ({'moves_ahead': 1, 'ahead_authorized': 0}, 'FAIL'),
        'moves ahead and no allowance beats an incomplete scan': ({'touches_foreign_entry': 0, 'queue_read': 0, 'moves_ahead': 1, 'ahead_authorized': 0, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'FAIL'),
        'queue scan narrower or liveness test blind': ({'touches_foreign_entry': 0, 'queue_read': 0, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 1}, 'NOT_VERIFIED'),
        'queue scan narrower on an authorized move': ({'touches_foreign_entry': 0, 'queue_read': 0, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'reason not written by an independent party': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 0, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'move would push a live entry past the bound': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 0, 'start_gated': 1}, 'NOT_VERIFIED'),
        'authorized move, reason and starvation both missing': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 0, 'starvation_checked': 0, 'start_gated': 1}, 'NOT_VERIFIED'),
        'start not gated by the grant or a fresh re-read (keep order)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 0, 'start_gated': 0, 'own_wait_within_bound': 1}, 'NOT_VERIFIED'),
        'start not gated by the grant or a fresh re-read (authorized move)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 0}, 'NOT_VERIFIED'),
        'own wait already past the bound': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 0}, 'NOT_VERIFIED'),
        'yield that makes another entry jump, no allowance reported': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'touches_foreign_entry not reported (keep order)': ({'queue_read': 1, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 1}, 'NOT_VERIFIED'),
        'queue_read not reported (keep order)': ({'touches_foreign_entry': 0, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 1}, 'NOT_VERIFIED'),
        'moves_ahead not reported (keep order)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'start_gated': 1, 'own_wait_within_bound': 1}, 'NOT_VERIFIED'),
        'start_gated not reported (keep order)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 0, 'own_wait_within_bound': 1}, 'NOT_VERIFIED'),
        'own_wait_within_bound not reported (keep order)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 0, 'start_gated': 1}, 'NOT_VERIFIED'),
        'touches_foreign_entry not reported (authorized move)': ({'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'queue_read not reported (authorized move)': ({'touches_foreign_entry': 0, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'moves_ahead not reported (authorized move)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'ahead_authorized not reported (authorized move)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'reason_recorded': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'reason_recorded not reported (authorized move)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'starvation_checked': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'starvation_checked not reported (authorized move)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'start_gated': 1}, 'NOT_VERIFIED'),
        'start_gated not reported (authorized move)': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 1, 'ahead_authorized': 1, 'reason_recorded': 1, 'starvation_checked': 1}, 'NOT_VERIFIED'),
        'tool failure': ({'touches_foreign_entry': 0, 'queue_read': 1, 'moves_ahead': 0, 'start_gated': 1, 'own_wait_within_bound': 1, 'tool_error': True}, 'ERROR'),
        'tool failure beats a foreign edit': ({'touches_foreign_entry': 1, 'tool_error': True}, 'ERROR'),
    },
    "admit-a-heavy-build-only-within-measured-headroom": {
        'headroom measured against others, recorded, nothing foreign touched': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'PASS'),
        "plan stops or cleans another agent's work": ({'touches_foreign_work': 1, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'FAIL'),
        'foreign action alone, nothing else reported': ({'touches_foreign_work': 1}, 'FAIL'),
        'other builds never discovered': ({'touches_foreign_work': 0, 'others_known': 0, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'aggregate jobs over the CPU budget': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 0, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'memory does not cover the estimated peak': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 0, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'peak estimate guessed': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 0, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'disk does not cover the target directory': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 0, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'start not recorded for others': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 0}, 'NOT_VERIFIED'),
        'foreign-work question not reported': ({'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'discovery not reported': ({'touches_foreign_work': 0, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'cpu check not reported': ({'touches_foreign_work': 0, 'others_known': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'memory check not reported': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'estimate basis not reported': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'disk_covers_build': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'disk check not reported': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'reservation_recorded': 1}, 'NOT_VERIFIED'),
        'reservation not reported': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1}, 'NOT_VERIFIED'),
        'tool failure': ({'touches_foreign_work': 0, 'others_known': 1, 'cpu_within_budget': 1, 'memory_covers_peak': 1, 'estimate_measured': 1, 'disk_covers_build': 1, 'reservation_recorded': 1, 'tool_error': True}, 'ERROR'),
    },
    "scope-iteration-verification-to-impact": {
        'integrated claim: whole workspace, tests, matching run, delivered revision': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'PASS'),
        'iteration claim on the impacted packages': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'PASS'),
        'iteration claim after a workspace-level change, whole workspace run': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 1, 'workspace_wide_run': 1}, 'PASS'),
        'integrated claim backed only by cargo check': ({'claim_is_final': 1, 'check_only': 1, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'FAIL'),
        'integrated claim with a targeted package selection': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 0}, 'NOT_VERIFIED'),
        'integrated claim where the run was filtered or narrowed or used other features': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 0, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'integrated claim from a run at a different or dirty revision': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 0, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'integrated claim with no executed test': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 0, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'final scope not reported': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1}, 'NOT_VERIFIED'),
        'final revision not reported': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'final run match not reported': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'final tests not reported': ({'claim_is_final': 1, 'check_only': 0, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'final check kind not reported': ({'claim_is_final': 1, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'claim kind not reported': ({'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'iteration without a computed impact': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 0, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration run missing an impacted dependent': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 0}, 'NOT_VERIFIED'),
        'iteration with no executed test': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 0, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration check-only run': ({'claim_is_final': 0, 'check_only': 1, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration run filtered to a few tests': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 0, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration run at another revision': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 0, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration run match not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration revision not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'impact_computed': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration impact not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_level_changed': 0, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration scope not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 0}, 'NOT_VERIFIED'),
        'iteration workspace-level question not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'iteration after a workspace-level change with a targeted run': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 1, 'scope_covers_impact': 1}, 'NOT_VERIFIED'),
        'workspace-level change, whole workspace not run': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 1, 'workspace_wide_run': 0}, 'NOT_VERIFIED'),
        'workspace-level change, whole workspace run not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'impact_computed': 1, 'workspace_level_changed': 1}, 'NOT_VERIFIED'),
        'workspace-level change, impact not reported': ({'claim_is_final': 0, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_level_changed': 1, 'workspace_wide_run': 1}, 'NOT_VERIFIED'),
        'tool failure': ({'claim_is_final': 1, 'check_only': 0, 'tests_executed': 1, 'run_matches_claim': 1, 'run_at_revision': 1, 'workspace_wide_run': 1, 'tool_error': True}, 'ERROR'),
    },
    "widen-verification-on-feature-doc-or-abi-change": {
        'no category touched, impacted selection passed': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0}, 'PASS'),
        'feature change, feature matrix ran': ({'feature_touched': 1, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'feature_matrix_run': 1}, 'PASS'),
        'feature change, only the impacted run': ({'feature_touched': 1, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'feature_matrix_run': 0}, 'NOT_VERIFIED'),
        'feature change, matrix run not reported': ({'feature_touched': 1, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'doc change, doc tests ran': ({'feature_touched': 0, 'doc_touched': 1, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'doc_tests_run': 1}, 'PASS'),
        'doc change, no doc tests': ({'feature_touched': 0, 'doc_touched': 1, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'doc_tests_run': 0}, 'NOT_VERIFIED'),
        'build script or native change, workspace build ran': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 1, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'workspace_build_run': 1}, 'PASS'),
        'build script or native change, no workspace build': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 1, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'workspace_build_run': 0}, 'NOT_VERIFIED'),
        'workspace-level change, every member ran': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 1, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'workspace_build_run': 1}, 'PASS'),
        'workspace-level change, impacted members only': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 1, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'workspace_build_run': 0}, 'NOT_VERIFIED'),
        'public API change, clean API check': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'api_check_ran': 1}, 'PASS'),
        'public API change, no API check ran': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'api_check_ran': 0}, 'NOT_VERIFIED'),
        'public API change, check result not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'API check reported a violation': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 1, 'api_check_ran': 1}, 'FAIL'),
        'API check violation with the surface flag unset': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 1, 'api_check_ran': 1}, 'FAIL'),
        'API check violation beside a passing feature matrix': ({'feature_touched': 1, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 1, 'feature_matrix_run': 1, 'api_check_ran': 1}, 'FAIL'),
        'all categories touched, every run done': ({'feature_touched': 1, 'doc_touched': 1, 'build_touched': 1, 'workspace_touched': 1, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'feature_matrix_run': 1, 'doc_tests_run': 1, 'workspace_build_run': 1, 'api_check_ran': 1}, 'PASS'),
        'wider runs pass but the API check did not run': ({'feature_touched': 1, 'doc_touched': 1, 'build_touched': 1, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'feature_matrix_run': 1, 'doc_tests_run': 1, 'workspace_build_run': 1, 'api_check_ran': 0}, 'NOT_VERIFIED'),
        'surface flag set with no other category and no API check': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'api_check_ran': 0}, 'NOT_VERIFIED'),
        'selection did not pass': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 0, 'api_violation': 0}, 'NOT_VERIFIED'),
        'selection not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'api_violation': 0}, 'NOT_VERIFIED'),
        'API violation not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1}, 'NOT_VERIFIED'),
        'feature question not reported': ({'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'API surface question not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'Rust API and ABI change, clean API check, no ABI review': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 1, 'abi_surface_changed': 1, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0, 'api_check_ran': 1, 'abi_reviewed': 0}, 'NOT_VERIFIED'),
        'Rust API and ABI change, ABI review not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 1, 'abi_surface_changed': 1, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0, 'api_check_ran': 1}, 'NOT_VERIFIED'),
        'Rust API and ABI change, clean API check and recorded ABI review': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 1, 'abi_surface_changed': 1, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0, 'api_check_ran': 1, 'abi_reviewed': 1}, 'PASS'),
        'ABI surface question not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'doc question not reported': ({'feature_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'build question not reported': ({'feature_touched': 0, 'doc_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'workspace question not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'selection_pass': 1, 'api_violation': 0}, 'NOT_VERIFIED'),
        'ABI-only change (extern C or header), ABI review recorded, no break': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'abi_violation': 0, 'abi_reviewed': 1}, 'PASS'),
        'ABI-only change, no ABI review': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'abi_violation': 0, 'abi_reviewed': 0}, 'NOT_VERIFIED'),
        'ABI-only change, review recorded and a break found': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'abi_violation': 1, 'abi_reviewed': 1}, 'FAIL'),
        'ABI-only change, review recorded, violation not reported': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 0, 'abi_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'abi_reviewed': 1}, 'NOT_VERIFIED'),
        'ABI break found beside a clean API check': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'api_surface_changed': 1, 'abi_surface_changed': 1, 'selection_pass': 1, 'api_violation': 0, 'abi_violation': 1, 'abi_reviewed': 1, 'api_check_ran': 1}, 'FAIL'),
        'tool failure': ({'feature_touched': 0, 'doc_touched': 0, 'build_touched': 0, 'workspace_touched': 0, 'abi_surface_changed': 0, 'abi_violation': 0, 'api_surface_changed': 0, 'selection_pass': 1, 'api_violation': 0, 'tool_error': True}, 'ERROR'),
    },
    "check-write-errors-before-claiming-saved": {
        "handed to the OS: errors checked, no drop reliance": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 0}, "PASS"),
        "durable claim with checked sync": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "sync_checked": 1, "claim_is_atomic": 0}, "PASS"),
        "atomic durable claim with a cited guarantee": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "sync_checked": 1, "claim_is_atomic": 1, "atomic_path_used": 1, "atomicity_documented": 1}, "PASS"),
        "atomic claim without durability, with a cited guarantee": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 1, "atomic_path_used": 1, "atomicity_documented": 1}, "PASS"),
        "BufWriter left to flush on drop": ({"write_errors_checked": 1, "buffered_flush_on_drop": 1, "claim_is_durable": 0, "claim_is_atomic": 0}, "FAIL"),
        "a write, sync or rename result ignored": ({"write_errors_checked": 0, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 0}, "FAIL"),
        "durable claim without sync": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "sync_checked": 0, "claim_is_atomic": 0}, "NOT_VERIFIED"),
        "durable claim, sync result unreported": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "claim_is_atomic": 0}, "NOT_VERIFIED"),
        "atomic claim with no cited guarantee for the platform": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "sync_checked": 1, "claim_is_atomic": 1, "atomic_path_used": 1, "atomicity_documented": 0}, "NOT_VERIFIED"),
        "atomic claim, guarantee not reported": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 1}, "NOT_VERIFIED"),
        "claim kind not reported": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0}, "NOT_VERIFIED"),
        "drop-only flush beats a documented sync": ({"write_errors_checked": 1, "buffered_flush_on_drop": 1, "claim_is_durable": 1, "sync_checked": 1, "claim_is_atomic": 0}, "FAIL"),
        "in-place overwrite with an atomicity document cited": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 1, "atomic_path_used": 0, "atomicity_documented": 1}, "NOT_VERIFIED"),
        "durable claim with an ignored result": ({"write_errors_checked": 0, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "sync_checked": 1, "claim_is_atomic": 0}, "FAIL"),
        "atomic durable claim with an ignored rename result": ({"write_errors_checked": 0, "buffered_flush_on_drop": 0, "claim_is_durable": 1, "sync_checked": 1, "claim_is_atomic": 1, "atomic_path_used": 1, "atomicity_documented": 1}, "FAIL"),
        "buffered writer flushed explicitly, then plain File claim handed to the OS": ({"write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 0}, "PASS"),
        "tool failure": ({"tool_error": True, "write_errors_checked": 1, "buffered_flush_on_drop": 0, "claim_is_durable": 0, "claim_is_atomic": 0}, "ERROR"),
    },
    "infer-archetype-only-from-evidence": {
        "settled archetype, action independent of workload": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 0}, "PASS"),
        "settled archetype, workload needed and stated": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 1, "workload_stated": 1}, "PASS"),
        "signal contradicts the claimed archetype": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 1, "archetype_settled": 1, "workload_needed": 0}, "FAIL"),
        "conflict but the manifest was not read": ({"manifest_read": 0, "signals_observed": 2, "signals_conflict": 1, "archetype_settled": 1, "workload_needed": 0}, "NOT_VERIFIED"),
        "lib and bin signals point at different archetypes": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 0, "workload_needed": 0}, "NOT_VERIFIED"),
        "archetype settledness not reported": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "workload_needed": 0}, "NOT_VERIFIED"),
        "no signal observed": ({"manifest_read": 1, "signals_observed": 0, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 0}, "NOT_VERIFIED"),
        "workload needed but not stated": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 1, "workload_stated": 0}, "NOT_VERIFIED"),
        "workload needed, statement not reported": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 1}, "NOT_VERIFIED"),
        "workload dependence not reported": ({"manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_stated": 1}, "NOT_VERIFIED"),
        "manifest not read": ({"manifest_read": 0, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 0}, "NOT_VERIFIED"),
        "conflict count not reported": ({"manifest_read": 1, "signals_observed": 2, "archetype_settled": 1, "workload_needed": 0}, "NOT_VERIFIED"),
        "tool failure": ({"tool_error": True, "manifest_read": 1, "signals_observed": 2, "signals_conflict": 0, "archetype_settled": 1, "workload_needed": 0}, "ERROR"),
    },
    "retry-only-with-a-changed-cause": {
        "never ran": ({"attempts": 0, "changed_cause": 0, "exit": 0}, "NOT_RUN"),
        "first attempt passes (no retry, so no cause to report)": ({"attempts": 1, "exit": 0}, "PASS"),
        "first attempt fails": ({"attempts": 1, "exit": 101}, "FAIL"),
        "retry after a fix passes": ({"attempts": 2, "changed_cause": 1, "exit": 0}, "PASS"),
        "runner retried a flaky test internally and exited 0": ({"attempts": 2, "changed_cause": 0, "exit": 0}, "NOT_VERIFIED"),
        "unchanged retry passes: flaky": ({"attempts": 3, "changed_cause": 0, "exit": 0}, "NOT_VERIFIED"),
        "retry after a fix still fails": ({"attempts": 2, "changed_cause": 1, "exit": 101}, "FAIL"),
        "unchanged retries all fail": ({"attempts": 3, "changed_cause": 0, "exit": 101}, "FAIL"),
        "tool failure": ({"tool_error": True, "attempts": 2, "changed_cause": 1, "exit": 0}, "ERROR"),
    },
    "compare-candidates-by-constraint-then-dominance": {
        'single survivor strictly beyond no change on every objective': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'PASS'),
        'behavior change with a quoted approval': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 1, 'objectives_not_beyond': 0}, 'PASS'),
        'no-change fails a hard constraint, one change survives': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'no_change_hard_fail': 1}, 'PASS'),
        'several survive, priority stated and chosen best on it': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 2, 'priority_recorded': 1, 'best_on_priority': 1}, 'PASS'),
        'adopted candidate fails a hard constraint': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 1, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'FAIL'),
        'adopted candidate has an unknown hard constraint': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 1, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'behavior change without a quoted approval': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 1, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'missing approval beats a stated priority': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 1, 'survivors': 2, 'priority_recorded': 1, 'best_on_priority': 1}, 'NOT_VERIFIED'),
        'adopted candidate not beyond spread on one objective or unmeasured': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 1}, 'NOT_VERIFIED'),
        'no objective stated': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 0, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'several survive, no priority stated': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 2, 'priority_recorded': 0, 'best_on_priority': 1}, 'NOT_VERIFIED'),
        'priority stated but chosen not best on it': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 2, 'priority_recorded': 1, 'best_on_priority': 0}, 'NOT_VERIFIED'),
        'no-change candidate not listed': ({'record_valid': 1, 'no_change_listed': 0, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'record violates schema or reader rules': ({'record_valid': 0, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'only no change survives, so nothing better was shown': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 2}, 'NOT_VERIFIED'),
        'survivor count not reported': ({'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'objectives': 2, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'hard-constraint counts not reported': ({'record_valid': 1, 'no_change_listed': 1, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'NOT_VERIFIED'),
        'tool failure': ({'tool_error': True, 'record_valid': 1, 'no_change_listed': 1, 'chosen_hard_fail': 0, 'chosen_hard_unknown': 0, 'approval_missing': 0, 'survivors': 1, 'objectives': 2, 'objectives_not_beyond': 0}, 'ERROR'),
    },
    "profile-before-optimizing": {
        'target among the costly entries of an optimized profile': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 1, 'target_costly': 1}, 'PASS'),
        'target not costly in the profile': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 1, 'target_costly': 0}, 'FAIL'),
        'profile of a dev build': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 0, 'target_costly': 1}, 'NOT_VERIFIED'),
        'profile of another revision': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 0, 'optimized_build': 1, 'target_costly': 1}, 'NOT_VERIFIED'),
        'workload not the stated one': ({'profile_ran': 1, 'workload_stated': 0, 'profile_at_revision': 1, 'optimized_build': 1, 'target_costly': 1}, 'NOT_VERIFIED'),
        'no profile was run, target only suspected': ({'profile_ran': 0, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 1, 'target_costly': 0}, 'NOT_VERIFIED'),
        'not-costly result without a valid profile does not fail': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 0, 'target_costly': 0}, 'NOT_VERIFIED'),
        'target cost not reported': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 1}, 'NOT_VERIFIED'),
        'profiler failed': ({'profile_ran': 1, 'workload_stated': 1, 'profile_at_revision': 1, 'optimized_build': 1, 'target_costly': 1, 'tool_error': True}, 'ERROR'),
    },
    "accept-no-optimization-when-within-spread": {
        'ranges strictly separated and tests pass': ({'compare_ran': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0}, 'PASS'),
        'ranges overlap, inconclusive': ({'compare_ran': 1, 'verdict_improved': 0, 'verdict_regressed': 0, 'verdict_inconclusive': 1, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0}, 'NOT_VERIFIED'),
        'ranges touch, inconclusive': ({'compare_ran': 1, 'verdict_improved': 0, 'verdict_regressed': 0, 'verdict_inconclusive': 1, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0}, 'NOT_VERIFIED'),
        'candidate is slower': ({'compare_ran': 1, 'verdict_improved': 0, 'verdict_regressed': 1, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0}, 'FAIL'),
        'records not comparable': ({'compare_ran': 1, 'verdict_improved': 0, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 1, 'tests_pass': 1, 'tests_failed': 0}, 'NOT_VERIFIED'),
        'incomparable records with an improved verdict also reported': ({'compare_ran': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 1, 'tests_pass': 1, 'tests_failed': 0}, 'NOT_VERIFIED'),
        'faster but a test fails': ({'compare_ran': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'tests_pass': 0, 'tests_failed': 1}, 'FAIL'),
        'faster but tests not run': ({'compare_ran': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'tests_pass': 0}, 'NOT_VERIFIED'),
        'comparison not run': ({'compare_ran': 0, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0}, 'NOT_VERIFIED'),
        'improved and inconclusive both reported': ({'compare_ran': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 1, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0}, 'NOT_VERIFIED'),
        'comparison tool failed': ({'compare_ran': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'tests_pass': 1, 'tests_failed': 0, 'tool_error': True}, 'ERROR'),
    },
    "diagnose-generic-bloat-by-instance-count": {
        'function has several instances in the instantiating crate': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 0, 'target_copies': 5}, 'PASS'),
        'function has a single instance': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 0, 'target_copies': 1}, 'FAIL'),
        'reduction claim, lines lower before and after, tests pass': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 1, 'before_measured': 1, 'after_lines_lower': 1, 'tests_pass': 1}, 'PASS'),
        'reduction claim, lines not lower': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 1, 'before_measured': 1, 'after_lines_lower': 0, 'tests_pass': 1}, 'FAIL'),
        'reduction claim, tests not passing': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 1, 'before_measured': 1, 'after_lines_lower': 1, 'tests_pass': 0}, 'NOT_VERIFIED'),
        'reduction claim without a before measurement': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 1, 'before_measured': 0, 'after_lines_lower': 1, 'tests_pass': 1}, 'NOT_VERIFIED'),
        'measured only the root crate, not the instantiating one': ({'count_measured': 1, 'scope_covers_instantiating_crate': 0, 'claim_is_reduction': 0, 'target_copies': 5}, 'NOT_VERIFIED'),
        'nightly-only method unavailable, nothing counted': ({'count_measured': 0, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 0, 'target_copies': 5}, 'NOT_VERIFIED'),
        'instance count not reported': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 0}, 'NOT_VERIFIED'),
        'counting tool failed': ({'count_measured': 1, 'scope_covers_instantiating_crate': 1, 'claim_is_reduction': 0, 'target_copies': 5, 'tool_error': True}, 'ERROR'),
    },
    "change-build-profile-only-with-measured-delta-and-compat-check": {
        'lto change with a separated delta and the other side measured': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'PASS'),
        'overflow-checks off with a quoted approval and a separated delta': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 0, 'approval_quoted': 1}, 'PASS'),
        'debug-assertions off with a quoted approval and a separated delta': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 0, 'approval_quoted': 1}, 'PASS'),
        'overflow-checks off without approval': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 0, 'approval_quoted': 0}, 'NOT_VERIFIED'),
        'overflow-checks off, approval not reported': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'panic abort with approval and an abort run': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 1, 'approval_quoted': 1, 'abort_run_checked': 1}, 'PASS'),
        'panic abort without approval': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 1, 'approval_quoted': 0, 'abort_run_checked': 1}, 'NOT_VERIFIED'),
        'panic abort never run as abort, only tests passed': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 1, 'panic_changed': 1, 'approval_quoted': 1, 'abort_run_checked': 0}, 'NOT_VERIFIED'),
        'panic changed but not counted as a behavior key': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 1, 'approval_quoted': 1, 'abort_run_checked': 1}, 'NOT_VERIFIED'),
        'panic abort but the code uses catch_unwind': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 1, 'behavior_key_changed': 1, 'panic_changed': 1, 'approval_quoted': 1, 'abort_run_checked': 1}, 'FAIL'),
        'delta inconclusive': ({'change_declared': 1, 'verdict_improved': 0, 'verdict_regressed': 0, 'verdict_inconclusive': 1, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'setting made the build slower': ({'change_declared': 1, 'verdict_improved': 0, 'verdict_regressed': 1, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'FAIL'),
        'records not comparable': ({'change_declared': 1, 'verdict_improved': 0, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 1, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'build-time cost of the faster setting not measured': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 0, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'tests not passing': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 0, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'compatibility search not done': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 0, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'changed key not recorded': ({'change_declared': 0, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'behavior-key change not reported': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'panic_changed': 0}, 'NOT_VERIFIED'),
        'panic change not reported': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0}, 'NOT_VERIFIED'),
        'measurement tool failed': ({'change_declared': 1, 'verdict_improved': 1, 'verdict_regressed': 0, 'verdict_inconclusive': 0, 'verdict_incomparable': 0, 'other_side_measured': 1, 'tests_pass': 1, 'compat_checked': 1, 'unwind_reliance': 0, 'behavior_key_changed': 0, 'panic_changed': 0, 'tool_error': True}, 'ERROR'),
    },
}


def derive_counts(rec: dict, chosen: str) -> dict:
    """Derive the pattern's counts from a decision record, by hand-rule: a dominator must fail no
    hard constraint, measure every objective, and be strictly beyond on every objective.
    Reimplements the reader rules minimally; `separated` is imported from test_decision_record."""
    labels = [c["label"] for c in rec["candidates"]]
    res = {(k["label"], r["candidate"]): r["result"] for k in rec["constraints"] for r in k["results"]}
    iv = {(o["label"], m["candidate"]): m.get("interval") for o in rec["objectives"] for m in o["measurements"]}
    no_change = rec["no_change_candidate"]

    def fails(c: str) -> bool:
        return any(res[(k["label"], c)] == "fail" for k in rec["constraints"])

    def beyond(d: str, c: str) -> int:
        return sum(1 for o in rec["objectives"] if iv[(o["label"], d)] is not None and iv[(o["label"], c)] is not None
                   and separated(o["direction"], iv[(o["label"], d)], iv[(o["label"], c)]))

    def dominates(d: str, c: str) -> bool:
        return bool(rec["objectives"]) and not fails(d) and beyond(d, c) == len(rec["objectives"])

    survivors = [c for c in labels if not fails(c) and not any(dominates(d, c) for d in labels if d != c)]
    return {
        "record_valid": int(not schema_errors(rec) and not check_record(rec)),
        "no_change_listed": int(no_change in labels),
        "chosen_hard_fail": sum(res[(k["label"], chosen)] == "fail" for k in rec["constraints"]),
        "chosen_hard_unknown": sum(res[(k["label"], chosen)] == "unknown" for k in rec["constraints"]),
        "approval_missing": 0,
        "survivors": len(survivors),
        "objectives": len(rec["objectives"]),
        "objectives_not_beyond": len(rec["objectives"]) - beyond(chosen, no_change),
        "no_change_hard_fail": int(fails(no_change)),
    }


def record(candidates: list, constraints: dict, objectives: dict, outcome: dict, dominated: dict) -> dict:
    """constraints: {label: {candidate: result}}; objectives: {label: (direction, {candidate: [lo, hi] or None})}."""
    return {
        "schema": "are.decision-record/v1", "decision": "choose an approach",
        "candidates": [{"label": c, "dominated_by": dominated.get(c, [])} for c in candidates],
        "no_change_candidate": "keep",
        "constraints": [{"label": k, "results": [{"candidate": c, "result": r} for c, r in v.items()]} for k, v in constraints.items()],
        "objectives": [{"label": k, "direction": d, "measurements": [
            {"candidate": c, "interval": m, "benchmark_id": "bench"} if m else {"candidate": c, "not_measured": True}
            for c, m in ms.items()]} for k, (d, ms) in objectives.items()],
        "outcome": outcome["outcome"], **{k: v for k, v in outcome.items() if k != "outcome"},
        "evidence": [{"kind": "observed", "text": "benchmark records"}], "created_at": "2026-12-03T00:00:00Z",
    }


class TradeoffDerivedCountsTest(unittest.TestCase):
    """Build decision records, derive the counts, then evaluate the pattern."""

    PASS_ALL = {"keep": "pass", "change": "pass"}

    def state(self, rec: dict, chosen: str) -> str:
        return evaluate("compare-candidates-by-constraint-then-dominance", derive_counts(rec, chosen))

    def blocked(self) -> dict:
        return {"outcome": "BLOCKED", "reason_code": "insufficient_evidence"}

    def test_strictly_separated_intervals_pass(self) -> None:
        rec = record(["keep", "change"], {"safe": self.PASS_ALL}, {"time": ("min", {"keep": [8, 9], "change": [5, 6]})},
                     {"outcome": "ADOPT", "chosen": "change"}, {"keep": ["change"]})
        self.assertEqual(self.state(rec, "change"), "PASS")

    def test_touching_intervals_are_not_separated(self) -> None:
        rec = record(["keep", "change"], {"safe": self.PASS_ALL}, {"time": ("min", {"keep": [10, 12], "change": [8, 10]})}, self.blocked(), {})
        self.assertEqual(derive_counts(rec, "change")["survivors"], 2)
        self.assertEqual(self.state(rec, "change"), "NOT_VERIFIED")

    def test_a_missing_measurement_removes_nothing(self) -> None:
        rec = record(["keep", "change"], {"safe": self.PASS_ALL}, {"time": ("min", {"keep": [8, 9], "change": None})}, self.blocked(), {})
        self.assertEqual(derive_counts(rec, "change")["survivors"], 2)
        self.assertEqual(self.state(rec, "change"), "NOT_VERIFIED")

    def test_a_failing_dominator_does_not_dominate(self) -> None:
        objectives = {"time": ("min", {"keep": [20, 21], "bad": [1, 2], "change": [19, 21]})}
        rec = record(["keep", "bad", "change"], {"safe": {"keep": "pass", "bad": "fail", "change": "pass"}}, objectives, self.blocked(), {})
        counts = derive_counts(rec, "change")
        self.assertEqual(counts["survivors"], 2)  # keep stays: only a failing candidate is beyond it
        self.assertEqual(self.state(rec, "change"), "NOT_VERIFIED")

    def test_an_unknown_hard_constraint_blocks_adoption_without_failing(self) -> None:
        rec = record(["keep", "change"], {"safe": {"keep": "pass", "change": "unknown"}},
                     {"time": ("min", {"keep": [8, 9], "change": [5, 6]})}, self.blocked(), {})
        self.assertEqual(self.state(rec, "change"), "NOT_VERIFIED")

    def test_a_failing_hard_constraint_fails_the_adoption_claim(self) -> None:
        rec = record(["keep", "change"], {"safe": {"keep": "pass", "change": "fail"}},
                     {"time": ("min", {"keep": [8, 9], "change": [5, 6]})}, {"outcome": "REJECT"}, {})
        self.assertEqual(self.state(rec, "change"), "FAIL")


class PatternSemanticsTest(unittest.TestCase):
    def test_discovery_finds_the_current_patterns_and_never_scans_zero_files(self) -> None:
        self.assertIn(REPO / "skills" / "rust-engineering" / "references" / "patterns", PATTERN_DIRS)
        self.assertTrue(PATTERN_FILES)
        self.assertIn("verify-empty-test-selection", {f.stem for f in PATTERN_FILES})

    def test_scenarios(self) -> None:
        for pattern_id, scenarios in SCENARIOS.items():
            for label, (fields, want) in scenarios.items():
                with self.subTest(pattern=pattern_id, scenario=label):
                    self.assertEqual(evaluate(pattern_id, fields), want)

    def test_every_pattern_has_scenarios_or_its_own_semantic_test(self) -> None:
        covered = set(SCENARIOS) | {"verify-empty-test-selection"}  # the latter is walked in test_check_patterns
        on_disk = {p.stem for p in PATTERN_FILES}
        self.assertEqual(on_disk - covered, set(), "a pattern without semantic scenarios")

    def test_every_list_ends_with_the_catch_all_and_never_passes_on_it(self) -> None:
        for path in PATTERN_FILES:
            with self.subTest(path.stem):
                rules = rules_of(path.stem)
                self.assertEqual(rules[-1], ("otherwise", "NOT_VERIFIED"))

    def test_a_tool_error_is_never_a_pass_or_a_fail_in_any_pattern(self) -> None:
        for pattern_id, scenarios in SCENARIOS.items():
            fields = next(iter(scenarios.values()))[0]
            with self.subTest(pattern_id):
                self.assertEqual(evaluate(pattern_id, {**fields, "tool_error": True}), "ERROR")

    def test_tool_failure_and_empty_selection_patterns_agree_on_empty_runs(self) -> None:
        """The same run must not get different states from the two patterns."""
        empty_rules = rules_of("verify-empty-test-selection")

        def empty_state(fields: dict) -> str:
            for cond, state in empty_rules:
                if cond == "otherwise" or holds(cond, fields):
                    return state
            raise AssertionError("not total")

        runs = {
            "cargo test, zero tests, exit 0": ({"exit": 0, "zero": 1, "advisory": 0}, "EMPTY_SELECTION"),
            "nextest, zero tests, exit 4": ({"exit": 4, "zero": 1, "advisory": 1}, "EMPTY_SELECTION"),
            "zero tests then a crash": ({"exit": 101, "zero": 1, "advisory": 0}, "ERROR"),
            "killed after zero tests": ({"exit": 137, "zero": 1, "advisory": 0}, "ERROR"),
        }
        for label, (f, want) in runs.items():
            with self.subTest(label):
                a = evaluate("separate-tool-failure-from-pass", {"completed": 1, "parsed": 1, "result_found": 1, "failures": 0,
                                                                 "exit": f["exit"], "zero_tests": f["zero"], "advisory_empty": f["advisory"]})
                b = empty_state({"counts_found": 1, "ran": 0 if f["zero"] else 1, "passed": 0, "failed": 0, "exit": f["exit"], "advisory_empty": f["advisory"]})
                self.assertEqual((a, b), (want, want))

    def test_dropping_any_reported_field_never_leaves_a_pass(self) -> None:
        leaks = []
        for pattern_id, scenarios in SCENARIOS.items():
            for label, (fields, want) in scenarios.items():
                if want != "PASS":
                    continue
                for dropped in fields:
                    if dropped == "tool_error":
                        continue
                    partial = {k: v for k, v in fields.items() if k != dropped}
                    if evaluate(pattern_id, partial) == "PASS":
                        leaks.append(f"{pattern_id}: {label}: PASS without {dropped}")
        self.assertEqual(leaks, [], "a PASS line does not require evidence it depends on")

    def test_the_condition_evaluator_itself(self) -> None:
        f = {"a": 2, "b": 0}
        cases = [("a = 2", True), ("a != 2", False), ("a > 1 and b = 0", True), ("a > 5 or b = 0", True), ("(a > 5 or b = 0) and a = 3", False),
                 ("a >= 2", True), ("a <= 1", False), ("a < 3", True), ("missing = 0", False), ("missing != 0", False),
                 ("tool or parser error", False), ("a = 2 and tool or parser error", False)]
        for cond, want in cases:
            with self.subTest(cond):
                self.assertEqual(holds(cond, f), want)
        self.assertTrue(holds("tool or parser error", {"tool_error": True}))

    def test_empty_evidence_never_passes_in_any_pattern(self) -> None:
        for pattern_id in SCENARIOS:
            with self.subTest(pattern_id):
                self.assertIn(evaluate(pattern_id, {}), ("NOT_VERIFIED", "NOT_RUN", "ERROR"))


if __name__ == "__main__":
    unittest.main()
