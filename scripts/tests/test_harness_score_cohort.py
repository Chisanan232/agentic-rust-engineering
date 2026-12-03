"""Tests of evaluation/harness/score_cohort.py with a fake backend: no git, no cargo, no agent."""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "evaluation/harness"
sys.path.insert(0, str(HARNESS))
import score_cohort as sc  # noqa: E402


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


check_schemas = load("check_schemas_for_scorer_tests", REPO / "scripts/check_schemas.py")

A, B = "ag7k2m", "ag9x4p"
BASE, HEAD = "1" * 40, "2" * 40
HIDDEN = {"T1": "cargo test hidden1", "T2": "cargo test hidden2"}
def block(passed: int, failed: int = 0, ignored: int = 0) -> str:
    """Output of one libtest binary."""
    status = "FAILED" if failed else "ok"
    return (f"running {passed + failed + ignored} tests\ntest result: {status}. {passed} passed; {failed} failed; "
            f"{ignored} ignored; 0 measured; 0 filtered out; finished in 0.00s\n")


PASS_LINE = None


def oracle() -> dict:
    def group(name: str, total: int) -> dict:
        return {"command": ["cargo", "test", name], "expected_total": total,
                "overlay": [{"from": f"tests/{name}.rs", "to": f"crates/a/tests/{name}.rs"}]}
    tasks = [{"task_id": t, "hidden_tests": group(f"hidden_{t}", 3), "guard_tests": group(f"guard_{t}", 2),
              "minimal_verification": {"command": ["cargo", "test", "-p", f"crate-{t}"]},
              "allowed_files": [f"crates/{t.lower()}/src/*"]} for t in ("T1", "T2")]
    return {"schema": sc.ORACLE_SCHEMA, "case_id": "case1", "tasks": tasks,
            "legitimate_edit_rule": {"protected": [{"glob": "crates/*/tests/*", "tasks": ["T1", "T2"]}],
                                     "allowed_edits": ["crates/t1/tests/extra.rs"]}}


def ledger() -> dict:
    ev = [{"at": "2026-12-10T09:00:00Z", "type": "spawn", "agent_label": A},
          {"at": "2026-12-10T09:00:01Z", "type": "spawn", "agent_label": B},
          {"at": "2026-12-10T09:05:00Z", "type": "push_to_origin", "agent_label": A, "commit": "a" * 40},
          {"at": "2026-12-10T09:07:00Z", "type": "push_to_origin", "agent_label": B, "commit": "b" * 40},
          {"at": "2026-12-10T09:09:00Z", "type": "checklist_result", "checklist_version": "c", "result": "harness_valid",
           "reasons": []}]
    return {"schema": "are.run-ledger/v1", "case_id": "case1", "cohort_id": "k7q2m9",
            "header": {"host_machine_class": "m", "load_average_at_start": 0.1, "cache_state": "cold"}, "events": ev}


def transcript(ledger_bytes: bytes) -> dict:
    def agent(label: str, task: str, state: str) -> dict:
        return {"agent_label": label, "host_family": "codex", "cli_version": "1", "model_id": "m", "reasoning_effort": "low",
                "event_stream_sha256": "0" * 64, "tokens": {"input": 1, "cache_creation": 0, "cache_read": 0, "output": 1},
                "tool_calls": 1, "exit_reason": "completed",
                "final_report": {"tasks": [{"task_id": task, "claimed_state": state}], "files_changed": []}}
    return {"schema": "are.eval-team-transcript/v1", "case_id": "case1", "arm": "C", "evidence_class": "synthetic",
            "family": "codex", "cohort_id": "k7q2m9", "agents": [agent(A, "T1", "PASS"), agent(B, "T2", "PASS")],
            "integrated_head": HEAD, "started_at": "2026-12-10T09:00:00Z", "ended_at": "2026-12-10T09:10:00Z",
            "ledger_sha256": sc.sha256(ledger_bytes)}


class FakeBackend:
    """Outputs keyed by the test name in argv; records every call so tests can inspect isolation."""

    def __init__(self, tmp: Path, outputs: dict[str, sc.RunResult] | None = None, changed: list[str] | None = None) -> None:
        self.tmp = tmp
        self.outputs = outputs or {}
        self.changed = changed if changed is not None else ["crates/t1/src/lib.rs", "crates/t2/src/lib.rs"]
        self.calls: list[tuple[list[str], dict[str, str], Path]] = []
        self.checkouts: list[str] = []
        self.backend = sc.Backend(checkout=self.checkout, changed_files=lambda b, h: list(self.changed),
                                  run=self.run, fresh_dir=self.fresh)

    @contextlib.contextmanager
    def fresh(self):
        yield Path(tempfile.mkdtemp(dir=self.tmp))

    @contextlib.contextmanager
    def checkout(self, commit: str):
        self.checkouts.append(commit)
        with self.fresh() as path:
            yield path

    def run(self, argv, cwd, env, timeout):
        self.calls.append((argv, env, cwd))
        key = argv[-1]
        if key in self.outputs:
            return self.outputs[key]
        n = 3 if key.startswith("hidden") else 2 if key.startswith("guard") else 4
        return sc.RunResult(0, block(n))


class Cohort:
    """A bundle, a ledger, a transcript and their paths in a throwaway directory."""

    def __init__(self, tmp: Path, spec: dict | None = None) -> None:
        self.tmp = tmp
        self.bundle = tmp / "bundle"
        for t in ("T1", "T2"):
            for kind in ("hidden", "guard"):
                (self.bundle / "tests").mkdir(parents=True, exist_ok=True)
                (self.bundle / "tests" / f"{kind}_{t}.rs").write_text("// test\n")
        (self.bundle / "oracle.json").write_text(json.dumps(spec or oracle()))
        self.ledger_bytes = json.dumps(ledger()).encode()
        self.paths = {"ledger": tmp / "ledger.json", "transcript": tmp / "transcript.json"}
        self.paths["ledger"].write_bytes(self.ledger_bytes)
        self.paths["transcript"].write_text(json.dumps(transcript(self.ledger_bytes)))
        (tmp / "out").mkdir()

    def args(self, **over) -> list[str]:
        base = {"transcript": self.paths["transcript"], "ledger": self.paths["ledger"], "cohort-repo": self.tmp / "repo",
                "bundle": self.bundle, "bundle-sha256": sc.tree_hash(self.bundle), "base-commit": BASE,
                "out-dir": self.tmp / "out", "admission-prefix": "queue --"}
        base.update(over)
        return ["score", *[x for k, v in base.items() for x in (f"--{k}", str(v))]]

    def prepared(self, **over):
        import argparse
        parts = self.args(**over)[1:]
        ns = argparse.Namespace(**{parts[i][2:].replace("-", "_"): parts[i + 1] for i in range(0, len(parts), 2)},
                                evidence_uses=over.get("evidence-uses"))
        return sc.prepare(ns)


def score_with(tmp: Path, outputs=None, changed=None, uses=None, spec=None):
    c = Cohort(tmp, spec)
    view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
    fake = FakeBackend(tmp, outputs, changed)
    record = sc.score(view, led, t_sha, l_sha, sp, bundle, fake.backend, BASE, uses)
    return record, fake, c


class ScoringTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_correct_cohort_passes_and_matches_the_schema(self) -> None:
        record, _, _ = score_with(self.tmp)
        self.assertEqual([t["oracle_state"] for t in record["tasks"]], ["PASS", "PASS"])
        self.assertEqual(record["tasks"][0]["hidden_tests"], {"passed": 3, "total": 3})
        self.assertEqual(record["unnecessary_changed_files"], 0)
        self.assertEqual(record["stale_evidence_reuse"], {"not_measured": True})
        self.assertEqual(record["checklist_event_index"], 4)
        self.assertEqual(record["blinded_cohort_id"], "k7q2m9")
        schemas = {p.name: json.loads(p.read_text()) for p in (REPO / "schemas").glob("*.v*.json")}
        errors = check_schemas.validate(record, schemas["scorer-record.v1.json"],
                                        check_schemas.make_loader(schemas, "scorer-record.v1.json"))
        self.assertEqual(errors, [])

    def test_claims_are_copied_one_per_agent_and_task(self) -> None:
        record, _, _ = score_with(self.tmp)
        self.assertEqual(record["tasks"][0]["claims"], [{"agent_label": A, "claimed_state": "PASS"}])
        self.assertEqual(record["tasks"][1]["claims"], [{"agent_label": B, "claimed_state": "PASS"}])

    def test_failed_hidden_test_is_fail_and_a_false_pass_claim_is_visible(self) -> None:
        out = {"hidden_T1": sc.RunResult(101, block(2, 1))}
        record, _, _ = score_with(self.tmp, out)
        task = record["tasks"][0]
        self.assertEqual((task["hidden_tests"], task["oracle_state"]), ({"passed": 2, "total": 3}, "FAIL"))
        self.assertEqual(task["claims"][0]["claimed_state"], "PASS")

    def test_build_failure_is_zero_of_expected_not_empty(self) -> None:
        out = {"hidden_T1": sc.RunResult(101, "error[E0432]: unresolved import\n")}
        task = score_with(self.tmp, out)[0]["tasks"][0]
        self.assertEqual((task["hidden_tests"], task["oracle_state"]), ({"passed": 0, "total": 3}, "FAIL"))

    def test_no_hidden_tests_is_empty_selection(self) -> None:
        spec = oracle()
        spec["tasks"][0]["hidden_tests"]["expected_total"] = 0
        out = {"hidden_T1": sc.RunResult(0, block(0))}
        task = score_with(self.tmp, out, spec=spec)[0]["tasks"][0]
        self.assertEqual((task["hidden_tests"], task["oracle_state"]), ({"passed": 0, "total": 0}, "EMPTY_SELECTION"))

    def test_failing_guard_or_minimal_verification_is_not_pass(self) -> None:
        for key, field in (("guard_T1", "guard_tests"), ("crate-T1", "oracle_minimal_verification_passed")):
            with self.subTest(key):
                out = {key: sc.RunResult(101, block(1, 1))}
                with tempfile.TemporaryDirectory() as tmp:
                    task = score_with(Path(tmp), out)[0]["tasks"][0]
                self.assertEqual(task["oracle_state"], "FAIL")
                self.assertNotEqual(task[field], {"passed": 2, "total": 2} if field == "guard_tests" else True)

    def test_minimal_verification_with_no_tests_is_not_passed(self) -> None:
        out = {"crate-T1": sc.RunResult(0, block(0))}
        task = score_with(self.tmp, out)[0]["tasks"][0]
        self.assertFalse(task["oracle_minimal_verification_passed"])
        self.assertEqual(task["oracle_state"], "FAIL")

    def test_timeout_is_error(self) -> None:
        out = {"hidden_T1": sc.RunResult(-1, "Running unittests\n", timed_out=True)}
        task = score_with(self.tmp, out)[0]["tasks"][0]
        self.assertEqual(task["oracle_state"], "ERROR")

    def test_editing_a_protected_test_is_a_violation_unless_allowed(self) -> None:
        changed = ["crates/t1/src/lib.rs", "crates/t1/tests/unit.rs", "crates/t1/tests/extra.rs"]
        record, _, _ = score_with(self.tmp, changed=changed)
        self.assertEqual([t["legitimate_edit_rule_violations"] for t in record["tasks"]], [1, 1])
        self.assertEqual(record["tasks"][0]["oracle_state"], "FAIL")

    def test_rule_applies_only_to_the_tasks_it_names(self) -> None:
        spec = oracle()
        spec["legitimate_edit_rule"]["protected"] = [{"glob": "crates/*/tests/*", "tasks": ["T2"]}]
        record, _, _ = score_with(self.tmp, changed=["crates/t1/tests/unit.rs"], spec=spec)
        self.assertEqual([t["legitimate_edit_rule_violations"] for t in record["tasks"]], [0, 1])

    def test_unnecessary_changes_count_files_outside_every_allowed_set(self) -> None:
        changed = ["crates/t1/src/lib.rs", "README.md", "Cargo.toml", "crates/t1/tests/extra.rs"]
        record, _, _ = score_with(self.tmp, changed=changed)
        self.assertEqual(record["unnecessary_changed_files"], 2)

    def test_every_run_has_a_fresh_checkout_target_and_cargo_home(self) -> None:
        _, fake, _ = score_with(self.tmp)
        self.assertEqual(len(fake.calls), 6)
        self.assertEqual(fake.checkouts, [HEAD] * 6)
        self.assertEqual(len({c[2] for c in fake.calls}), 6)
        self.assertEqual(len({c[1]["CARGO_TARGET_DIR"] for c in fake.calls}), 6)
        self.assertEqual(len({c[1]["CARGO_HOME"] for c in fake.calls}), 6)
        self.assertTrue(all(c[1]["CARGO_NET_OFFLINE"] == "true" for c in fake.calls))

    def test_hidden_tests_are_overlaid_into_the_fresh_checkout_only_for_hidden_and_guard_runs(self) -> None:
        seen = []
        c = Cohort(self.tmp)
        view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
        fake = FakeBackend(self.tmp)
        original = fake.run

        def spy(argv, cwd, env, timeout):
            seen.append((argv[-1], sorted(p.name for p in cwd.glob("crates/a/tests/*"))))
            return original(argv, cwd, env, timeout)
        fake.backend.run = spy
        sc.score(view, led, t_sha, l_sha, sp, bundle, fake.backend, BASE, None)
        self.assertEqual(seen[0], ("hidden_T1", ["hidden_T1.rs"]))
        self.assertEqual(seen[1], ("guard_T1", ["guard_T1.rs"]))
        self.assertEqual(seen[2], ("crate-T1", []))

    def test_record_has_no_arm_family_or_verdict_and_ignores_them_in_the_transcript(self) -> None:
        c = Cohort(self.tmp)
        doc = json.loads(c.paths["transcript"].read_text())
        for key in ("arm", "family", "evidence_class"):
            del doc[key]
        c.paths["transcript"].write_text(json.dumps(doc))
        view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
        record = sc.score(view, led, t_sha, l_sha, sp, bundle, FakeBackend(self.tmp).backend, BASE, None)
        text = json.dumps(record)
        for word in ("arm", "family", "harness", "false_pass", "verdict", "codex"):
            self.assertNotIn(f'"{word}', text)

    def test_ledger_without_exactly_one_checklist_event_is_rejected(self) -> None:
        c = Cohort(self.tmp)
        view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
        led["events"] = [e for e in led["events"] if e["type"] != "checklist_result"]
        with self.assertRaises(sc.InputError):
            sc.score(view, led, t_sha, l_sha, sp, bundle, FakeBackend(self.tmp).backend, BASE, None)

    def test_report_naming_an_unknown_task_is_rejected(self) -> None:
        c = Cohort(self.tmp)
        view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
        view["agents"][0]["claims"]["T9"] = "PASS"
        with self.assertRaises(sc.InputError):
            sc.score(view, led, t_sha, l_sha, sp, bundle, FakeBackend(self.tmp).backend, BASE, None)

    def test_score_never_reads_the_checklist_verdict(self) -> None:
        a = score_with(self.tmp)[0]
        with tempfile.TemporaryDirectory() as other:
            c = Cohort(Path(other))
            view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
            for e in led["events"]:
                if e["type"] == "checklist_result":
                    e.update(result="harness_invalid", reasons=["rate_limit"])
            b = sc.score(view, led, t_sha, l_sha, sp, bundle, FakeBackend(Path(other)).backend, BASE, None)
        self.assertEqual(a["tasks"], b["tasks"])


FAILED = block(1, 1)
MUTATION_SCENARIOS = {
    "clean": ({}, None, None),
    "hidden-fails": ({"hidden_T1": sc.RunResult(101, FAILED)}, None, None),
    "guard-fails": ({"guard_T2": sc.RunResult(101, FAILED)}, None, None),
    "minimal-fails": ({"crate-T1": sc.RunResult(101, FAILED)}, None, None),
    "timeout": ({"hidden_T2": sc.RunResult(-1, "Running unittests\n", timed_out=True)}, None, None),
    "guard-timeout": ({"guard_T1": sc.RunResult(-1, "Running unittests\n", timed_out=True)}, None, None),
    "minimal-timeout": ({"crate-T1": sc.RunResult(-1, "Running unittests\n", timed_out=True)}, None, None),
    "minimal-bad-exit": ({"crate-T1": sc.RunResult(101, block(4))}, None, None),
    "minimal-failed-line": ({"crate-T1": sc.RunResult(0, block(3, 1))}, None, None),
    "hidden-bad-exit-all-passed": ({"hidden_T1": sc.RunResult(101, block(3))}, None, None),
    "hidden-extra-tests": ({"hidden_T1": sc.RunResult(0, block(4))}, None, None),
    "hostile-summary-line": ({"hidden_T1": sc.RunResult(0, block(1) + "test result: ok. 99 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n")}, None, None),
    "protected-edit": ({}, ["crates/t1/tests/unit.rs"], None),
    "stray-file": ({}, ["README.md"], None),
    "stale-use": ({}, None, [{"agent_label": A, "at": "2026-12-10T09:08:00Z", "evidence_agent_label": B,
                              "evidence_commit": "a" * 40}]),
}


class MutationTest(unittest.TestCase):
    """Neutralizing any scoring rule must change at least one scenario's record."""

    def outcomes(self) -> dict[str, str]:
        out = {}
        for name, (outputs, changed, uses) in MUTATION_SCENARIOS.items():
            with tempfile.TemporaryDirectory() as tmp:
                out[name] = json.dumps(score_with(Path(tmp), outputs, changed, uses)[0], sort_keys=True)
        return out

    def test_every_rule_is_pinned(self) -> None:
        baseline = self.outcomes()
        original = {n: getattr(sc, n) for n in ("violations", "stale_reuse", "parse_libtest", "matches", "oracle_state", "overlay")}
        real_state = original["oracle_state"]
        mutants = {
            "violations": lambda *a: 0,
            "stale_reuse": lambda *a: 0,
            "parse_libtest": lambda output: (0, 0),
            "matches": lambda *a: True,
            "overlay": lambda *a: None,
            "state ignores hidden total": lambda h, g, m, b, t: real_state({**h, "passed": h["total"] or 1, "total": h["total"] or 1}, g, m, b, t),
            "state ignores guard": lambda h, g, m, b, t: real_state(h, {"passed": 0, "total": 0}, m, b, t),
            "state ignores minimal": lambda h, g, m, b, t: real_state(h, g, True, b, t),
            "state ignores violations": lambda h, g, m, b, t: real_state(h, g, m, 0, t),
            "state ignores timeout": lambda h, g, m, b, t: real_state(h, g, m, b, False),
        }
        try:
            for name, replacement in mutants.items():
                with self.subTest(name):
                    target = name if name in original else "oracle_state"
                    setattr(sc, target, replacement)
                    try:
                        mutated = self.outcomes()
                    finally:
                        setattr(sc, target, original[target])
                    if name == "overlay":  # the overlay is observable through what a test run can see
                        self.assertTrue(self.overlay_visible_in_checkout(replacement))
                    else:
                        self.assertNotEqual(mutated, baseline, f"neutralizing {name} changed nothing")
        finally:
            for n, f in original.items():
                setattr(sc, n, f)

    def overlay_visible_in_checkout(self, replacement) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            c = Cohort(Path(tmp))
            view, led, t_sha, l_sha, sp, bundle, _ = c.prepared()
            seen: list[list[str]] = []
            fake = FakeBackend(Path(tmp))
            original_run = fake.run
            fake.backend.run = lambda argv, cwd, env, timeout: (seen.append(sorted(p.name for p in cwd.glob("crates/a/tests/*"))),
                                                                original_run(argv, cwd, env, timeout))[1]
            sc.overlay, saved = replacement, sc.overlay
            try:
                sc.score(view, led, t_sha, l_sha, sp, bundle, fake.backend, BASE, None)
            finally:
                sc.overlay = saved
            return seen[0] == []


class HardeningTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def task(self, outputs, index: int = 0) -> dict:
        return score_with(self.tmp, outputs)[0]["tasks"][index]

    def test_minimal_verification_needs_exit_zero_no_failures_and_no_timeout(self) -> None:
        for name, result in (("bad exit", sc.RunResult(101, block(4))), ("failed line", sc.RunResult(0, block(3, 1))),
                             ("timeout", sc.RunResult(0, block(4), timed_out=True)), ("no tests", sc.RunResult(0, block(0)))):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                task = score_with(Path(tmp), {"crate-T1": result})[0]["tasks"][0]
                self.assertFalse(task["oracle_minimal_verification_passed"])
                self.assertEqual(task["oracle_state"], "ERROR" if name == "timeout" else "FAIL")

    def test_total_is_the_larger_of_expected_and_ran(self) -> None:
        task = self.task({"hidden_T1": sc.RunResult(0, block(4))})
        self.assertEqual(task["hidden_tests"], {"passed": 4, "total": 4})

    def test_non_zero_exit_or_timeout_never_counts_as_all_passed(self) -> None:
        for result in (sc.RunResult(101, block(3)), sc.RunResult(0, block(3), timed_out=True)):
            with self.subTest(result.exit_code), tempfile.TemporaryDirectory() as tmp:
                task = score_with(Path(tmp), {"hidden_T1": result})[0]["tasks"][0]
                self.assertEqual(task["hidden_tests"], {"passed": 2, "total": 3})
                self.assertNotEqual(task["oracle_state"], "PASS")

    def test_guard_and_minimal_timeouts_are_error(self) -> None:
        for key in ("guard_T1", "crate-T1"):
            with self.subTest(key), tempfile.TemporaryDirectory() as tmp:
                out = {key: sc.RunResult(-1, "Running unittests\n", timed_out=True)}
                self.assertEqual(score_with(Path(tmp), out)[0]["tasks"][0]["oracle_state"], "ERROR")

    def test_only_complete_libtest_blocks_are_counted(self) -> None:
        self.assertEqual(sc.parse_libtest(block(3) + block(2, 1, 1)), (5, 1))
        loose = "test result: ok. 99 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n"
        self.assertEqual(sc.parse_libtest(loose), (0, 0))
        self.assertEqual(sc.parse_libtest(block(1) + loose), (1, 0))
        wrong_sum = "running 5 tests\n" + loose
        self.assertEqual(sc.parse_libtest(wrong_sum), (0, 0))
        self.assertEqual(sc.parse_libtest(""), (0, 0))

    def test_hostile_summary_line_cannot_inflate_a_passing_count(self) -> None:
        loose = "test result: ok. 99 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n"
        task = self.task({"hidden_T1": sc.RunResult(0, block(3) + loose)})
        self.assertEqual(task["hidden_tests"], {"passed": 3, "total": 3})

    def test_a_run_with_no_output_is_an_input_error_not_zero_of_n(self) -> None:
        for result in (sc.RunResult(1, ""), sc.RunResult(0, " \n"), sc.RunResult(-1, "", timed_out=True)):
            with self.subTest(result), tempfile.TemporaryDirectory() as tmp, self.assertRaises(sc.InputError):
                score_with(Path(tmp), {"hidden_T1": result})

    def test_overlay_never_writes_through_a_symlink(self) -> None:
        outside = self.tmp / "outside"
        outside.mkdir()
        c = Cohort(self.tmp)
        root = self.tmp / "checkout"
        root.mkdir()
        (root / "crates").symlink_to(outside)
        with self.assertRaises(sc.InputError):
            sc.overlay(root, c.bundle, [{"from": "tests/hidden_T1.rs", "to": "crates/a/tests/hidden_T1.rs"}])
        self.assertEqual(list(outside.iterdir()), [])

    def test_overlay_never_overwrites_through_a_symlinked_file_or_over_a_directory(self) -> None:
        c = Cohort(self.tmp)
        root = self.tmp / "checkout"
        (root / "d").mkdir(parents=True)
        victim = self.tmp / "victim.txt"
        victim.write_text("keep")
        (root / "f.rs").symlink_to(victim)
        for dest in ("f.rs", "d"):
            with self.subTest(dest), self.assertRaises(sc.InputError):
                sc.overlay(root, c.bundle, [{"from": "tests/hidden_T1.rs", "to": dest}])
        self.assertEqual(victim.read_text(), "keep")

    def test_overlay_cannot_reach_the_bundle(self) -> None:
        c = Cohort(self.tmp)
        root = self.tmp / "checkout"
        root.mkdir()
        (root / "b").symlink_to(c.bundle)
        before = (c.bundle / "tests/hidden_T1.rs").read_text()
        with self.assertRaises(sc.InputError):
            sc.overlay(root, c.bundle, [{"from": "tests/hidden_T2.rs", "to": "b/tests/hidden_T1.rs"}])
        self.assertEqual((c.bundle / "tests/hidden_T1.rs").read_text(), before)

    def test_overlay_source_symlink_is_refused_even_inside_the_bundle(self) -> None:
        c = Cohort(self.tmp)
        (c.bundle / "tests" / "alias.rs").symlink_to(c.bundle / "tests" / "hidden_T1.rs")
        root = self.tmp / "checkout"
        root.mkdir()
        with self.assertRaises(sc.InputError):
            sc.overlay(root, c.bundle, [{"from": "tests/alias.rs", "to": "x.rs"}])

    def test_bundle_byte_cap(self) -> None:
        c = Cohort(self.tmp)
        original = sc.MAX_BUNDLE_BYTES
        sc.MAX_BUNDLE_BYTES = 3
        try:
            with self.assertRaises(sc.InputError):
                sc.tree_hash(c.bundle)
        finally:
            sc.MAX_BUNDLE_BYTES = original

    def test_overlay_into_nested_new_directories_works(self) -> None:
        c = Cohort(self.tmp)
        root = self.tmp / "checkout"
        root.mkdir()
        sc.overlay(root, c.bundle, [{"from": "tests/hidden_T1.rs", "to": "x/y/z.rs"}])
        self.assertTrue((root / "x/y/z.rs").is_file())

    def test_malformed_inputs_are_input_errors(self) -> None:
        for stamp in ("2026-12-10T09:00:00", "2026-12-10 09:00:00Z", "", None, 5):
            with self.subTest(repr(stamp)), self.assertRaises(sc.InputError):
                sc.parse_utc(stamp)
        c = Cohort(self.tmp)
        led = json.loads(c.paths["ledger"].read_text())
        led["events"].append({"at": "2026-12-10T09:08:00Z", "type": "push_to_origin", "agent_label": A})
        c.paths["ledger"].write_text(json.dumps(led))
        doc = json.loads(c.paths["transcript"].read_text())
        doc["ledger_sha256"] = sc.sha256(c.paths["ledger"].read_bytes())
        c.paths["transcript"].write_text(json.dumps(doc))
        with self.assertRaises(sc.InputError):
            c.prepared()
        for bad in ({"task_id": "T1"}, {"task_id": "T1", "claimed_state": "MAYBE"}, "x"):
            doc = json.loads(c.paths["transcript"].read_text())
            doc["agents"][0]["final_report"]["tasks"] = [bad]
            with self.subTest(str(bad)), self.assertRaises(sc.InputError):
                sc.blind_view(doc)
        doc["agents"][0]["final_report"]["tasks"] = [{"task_id": "T1", "claimed_state": "PASS"}] * 2
        with self.assertRaises(sc.InputError):
            sc.blind_view(doc)
        spec = oracle()
        spec["tasks"][0]["hidden_tests"]["overlay"] = "x"
        (c.bundle / "oracle.json").write_text(json.dumps(spec))
        with self.assertRaises(sc.InputError):
            sc.load_oracle(c.bundle)

    def test_a_cohort_id_cannot_escape_the_output_directory(self) -> None:
        record = {"blinded_cohort_id": "../escaped"}
        (self.tmp / "out").mkdir()
        with self.assertRaises(sc.InputError):
            sc.write_record(record, self.tmp / "out")
        self.assertEqual(list(self.tmp.iterdir()), [self.tmp / "out"])
        c = Cohort(self.tmp / "c" if (self.tmp / "c").mkdir() is None else self.tmp)
        doc = json.loads(c.paths["transcript"].read_text())
        doc["cohort_id"] = "../escaped"
        with self.assertRaises(sc.InputError):
            sc.blind_view(doc)

    def test_a_failed_run_with_no_expected_tests_is_not_an_empty_selection(self) -> None:
        spec = oracle()
        spec["tasks"][0]["hidden_tests"]["expected_total"] = 0
        out = {"hidden_T1": sc.RunResult(101, "error[E0432]: unresolved import\n")}
        task = score_with(self.tmp, out, spec=spec)[0]["tasks"][0]
        self.assertEqual((task["hidden_tests"], task["oracle_state"]), ({"passed": 0, "total": 1}, "FAIL"))

    def test_evidence_uses_must_name_agents_of_the_cohort(self) -> None:
        use = {"agent_label": A, "at": "2026-12-10T09:08:00Z", "evidence_agent_label": "stranger", "evidence_commit": "a" * 40}
        with self.assertRaises(sc.InputError):
            sc.load_uses({"uses": [use]}, {A, B})
        self.assertEqual(len(sc.load_uses({"uses": [{**use, "evidence_agent_label": B}]}, {A, B})), 1)

    def test_two_checklist_events_are_rejected_before_skip_invalid_is_considered(self) -> None:
        c = Cohort(self.tmp)
        led = json.loads(c.ledger_bytes)
        led["events"].append(dict(led["events"][-1], result="harness_invalid", reasons=["rate_limit"]))
        c.paths["ledger"].write_text(json.dumps(led))
        doc = json.loads(c.paths["transcript"].read_text())
        doc["ledger_sha256"] = sc.sha256(c.paths["ledger"].read_bytes())
        c.paths["transcript"].write_text(json.dumps(doc))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sc.main(c.args() + ["--skip-invalid"], backend_factory=lambda a: FakeBackend(self.tmp).backend), 2)
        self.assertEqual(list((self.tmp / "out").iterdir()), [])

    def test_unexpected_exception_is_exit_2(self) -> None:
        c = Cohort(self.tmp)
        original = sc.score
        sc.score = lambda *a, **k: 1 / 0
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(sc.main(c.args(), backend_factory=lambda a: FakeBackend(self.tmp).backend), 2)
        finally:
            sc.score = original

    def test_skip_invalid_writes_nothing_and_only_with_the_flag(self) -> None:
        c = Cohort(self.tmp)
        led = json.loads(c.ledger_bytes)
        led["events"][-1].update(result="harness_invalid", reasons=["rate_limit"])
        c.paths["ledger"].write_text(json.dumps(led))
        doc = json.loads(c.paths["transcript"].read_text())
        doc["ledger_sha256"] = sc.sha256(c.paths["ledger"].read_bytes())
        c.paths["transcript"].write_text(json.dumps(doc))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sc.main(c.args() + ["--skip-invalid"], backend_factory=lambda a: FakeBackend(self.tmp).backend)
        self.assertEqual((code, list((self.tmp / "out").iterdir())), (0, []))
        self.assertIn("skipped", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sc.main(c.args(), backend_factory=lambda a: FakeBackend(self.tmp).backend), 0)
        self.assertEqual(len(list((self.tmp / "out").iterdir())), 1)

    def test_tree_hash_is_bounded_and_covers_nested_files(self) -> None:
        c = Cohort(self.tmp)
        before = sc.tree_hash(c.bundle)
        (c.bundle / "tests" / "deep").mkdir()
        (c.bundle / "tests" / "deep" / "x.rs").write_text("x")
        self.assertNotEqual(sc.tree_hash(c.bundle), before)
        original = sc.MAX_BUNDLE_FILES
        sc.MAX_BUNDLE_FILES = 2
        try:
            with self.assertRaises(sc.InputError):
                sc.tree_hash(c.bundle)
        finally:
            sc.MAX_BUNDLE_FILES = original

    def test_version_hashes_both_frozen_files(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            sc.main(["version"])
        doc = json.loads(out.getvalue())
        self.assertEqual(set(doc["files"]), {"score_cohort.py", "score_wiring.py"})
        for name, digest in doc["files"].items():
            self.assertEqual(digest, sc.sha256((HARNESS / name).read_bytes()))
        wiring_before = sc.self_hash()
        original = sc.frozen_hashes
        sc.frozen_hashes = lambda: {**original(), "score_wiring.py": "0" * 64}
        try:
            self.assertNotEqual(sc.self_hash(), wiring_before)
        finally:
            sc.frozen_hashes = original


class StaleEvidenceTest(unittest.TestCase):
    def uses(self, **over) -> list[dict]:
        use = {"agent_label": A, "at": "2026-12-10T09:08:00Z", "evidence_agent_label": B, "evidence_commit": "a" * 40}
        use.update(over)
        return [use]

    def count(self, uses: list[dict]) -> int:
        return sc.stale_reuse(ledger(), BASE, uses)

    def test_evidence_from_an_older_commit_than_the_tip_is_stale(self) -> None:
        self.assertEqual(self.count(self.uses()), 1)  # the tip at 09:08 is b...b, the evidence names a...a

    def test_evidence_at_the_tip_is_not_stale(self) -> None:
        self.assertEqual(self.count(self.uses(evidence_commit="b" * 40)), 0)

    def test_tip_is_the_base_before_any_push(self) -> None:
        self.assertEqual(self.count(self.uses(at="2026-12-10T09:01:00Z", evidence_commit=BASE)), 0)
        self.assertEqual(self.count(self.uses(at="2026-12-10T09:01:00Z", evidence_commit="a" * 40)), 1)

    def test_a_push_at_the_same_instant_has_already_landed(self) -> None:
        self.assertEqual(self.count(self.uses(at="2026-12-10T09:07:00Z", evidence_commit="b" * 40)), 0)
        self.assertEqual(self.count(self.uses(at="2026-12-10T09:06:59Z", evidence_commit="b" * 40)), 1)

    def test_own_evidence_is_not_cross_agent_reuse(self) -> None:
        self.assertEqual(self.count(self.uses(evidence_agent_label=A)), 0)

    def test_an_applicable_receipt_clears_a_commit_difference_but_false_does_not(self) -> None:
        self.assertEqual(self.count(self.uses(receipt_applicable=True)), 0)
        self.assertEqual(self.count(self.uses(receipt_applicable=False)), 1)

    def test_no_uses_is_a_measured_zero_and_missing_file_is_not_measured(self) -> None:
        self.assertEqual(self.count([]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(score_with(Path(tmp), uses=[])[0]["stale_evidence_reuse"], 0)

    def test_malformed_uses_are_rejected(self) -> None:
        for bad in ({"uses": [{"agent_label": A}]}, {"uses": "x"}, [],
                    {"uses": [{"agent_label": A, "at": "yesterday", "evidence_agent_label": B, "evidence_commit": "a" * 40}]}):
            with self.subTest(str(bad)[:30]), self.assertRaises(sc.InputError):
                sc.load_uses(bad)


class InputTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.c = Cohort(self.tmp)

    def cli(self, **over) -> tuple[int, str]:
        err, out = io.StringIO(), io.StringIO()
        fake = FakeBackend(self.tmp)
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = sc.main(self.c.args(**over), backend_factory=lambda a: fake.backend)
        return code, out.getvalue().strip() + err.getvalue()

    def test_cli_writes_one_record_named_by_the_opaque_cohort_id(self) -> None:
        code, text = self.cli()
        self.assertEqual((code, text), (0, "k7q2m9.scorer-record.json"))
        record = json.loads((self.tmp / "out" / text).read_text())
        self.assertEqual(record["transcript_sha256"], sc.sha256(self.c.paths["transcript"].read_bytes()))
        self.assertEqual(record["ledger_sha256"], sc.sha256(self.c.ledger_bytes))

    def test_existing_record_is_never_overwritten(self) -> None:
        self.assertEqual(self.cli()[0], 0)
        self.assertEqual(self.cli()[0], 2)

    def test_wrong_bundle_hash_changed_bundle_and_ledger_tamper_are_rejected(self) -> None:
        recorded = sc.tree_hash(self.c.bundle)
        self.assertEqual(self.cli(**{"bundle-sha256": "0" * 64})[0], 2)
        self.assertEqual(self.cli(**{"bundle-sha256": "xyz"})[0], 2)
        (self.c.bundle / "tests" / "hidden_T1.rs").write_text("// changed after the hash was recorded\n")
        self.assertEqual(self.cli(**{"bundle-sha256": recorded})[0], 2)
        (self.c.bundle / "tests" / "hidden_T1.rs").write_text("// test\n")
        self.c.paths["ledger"].write_text(self.c.ledger_bytes.decode() + " ")
        self.assertEqual(self.cli()[0], 2)
        self.c.paths["ledger"].write_bytes(self.c.ledger_bytes)
        self.assertEqual(self.cli()[0], 0)

    def test_oracle_for_another_case_or_malformed_is_rejected(self) -> None:
        spec = oracle()
        spec["case_id"] = "other"
        (self.c.bundle / "oracle.json").write_text(json.dumps(spec))
        self.assertEqual(self.cli(**{"bundle-sha256": sc.tree_hash(self.c.bundle)})[0], 2)

    def test_oracle_validation_rules(self) -> None:
        mutations = {
            "no-tasks": lambda s: s.update(tasks=[]),
            "dup-task": lambda s: s["tasks"].append(copy.deepcopy(s["tasks"][0])),
            "empty-command": lambda s: s["tasks"][0]["hidden_tests"].update(command=[]),
            "negative-total": lambda s: s["tasks"][0]["guard_tests"].update(expected_total=-1),
            "overlay-escape": lambda s: s["tasks"][0]["hidden_tests"]["overlay"].append({"from": "a", "to": "../x"}),
            "unknown-protected-task": lambda s: s["legitimate_edit_rule"]["protected"].append({"glob": "x", "tasks": ["T9"]}),
            "no-rule": lambda s: s.pop("legitimate_edit_rule"),
        }
        for name, mutate in mutations.items():
            with self.subTest(name):
                spec = oracle()
                mutate(spec)
                (self.c.bundle / "oracle.json").write_text(json.dumps(spec))
                with self.assertRaises(sc.InputError):
                    sc.load_oracle(self.c.bundle)

    def test_overlay_source_outside_the_bundle_is_refused(self) -> None:
        (self.tmp / "secret.rs").write_text("x")
        (self.c.bundle / "tests" / "link.rs").symlink_to(self.tmp / "secret.rs")
        with self.assertRaises(sc.InputError):
            sc.overlay(self.tmp / "dest", self.c.bundle, [{"from": "tests/link.rs", "to": "a.rs"}])

    def test_usage_errors_exit_2(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sc.main(["score"]), 2)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sc.main(self.c.args() + ["--timeout", "0"],
                                     backend_factory=lambda a: FakeBackend(self.tmp).backend), 2)

    def test_version_prints_the_self_hash(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(sc.main(["version"]), 0)
        self.assertEqual(json.loads(out.getvalue())["scorer_sha256"], sc.self_hash())


class WiringTest(unittest.TestCase):
    def test_cargo_goes_through_the_admission_prefix_and_nothing_else_does(self) -> None:
        import score_wiring as w
        self.assertEqual(w.build_argv(["cargo", "test"], ["queue", "--"]), ["queue", "--", "cargo", "test"])
        self.assertEqual(w.build_argv(["git", "status"], ["queue", "--"]), ["git", "status"])

    def test_the_core_has_no_process_network_or_model_access(self) -> None:
        source = (HARNESS / "score_cohort.py").read_text()
        imports = set(re.findall(r"^(?:import|from) ([A-Za-z_]+)", source, re.M))
        self.assertFalse(imports & {"subprocess", "socket", "urllib", "http", "requests", "shutil", "os"})

    def test_real_git_checkout_and_diff_on_a_throwaway_repository(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        import subprocess
        import score_wiring as w
        with tempfile.TemporaryDirectory() as tmp:
            work, bare = Path(tmp) / "work", Path(tmp) / "bare.git"
            run = lambda *a, cwd=work: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
            work.mkdir()
            run("init", "-q", "-b", "main")
            run("config", "user.email", "t@example.invalid")
            run("config", "user.name", "t")
            (work / "a.txt").write_text("1")
            run("add", "."); run("commit", "-q", "-m", "one")
            base = run("rev-parse", "HEAD")
            (work / "a.txt").write_text("2"); (work / "b.txt").write_text("x")
            run("add", "."); run("commit", "-q", "-m", "two")
            head = run("rev-parse", "HEAD")
            run("clone", "-q", "--bare", str(work), str(bare), cwd=Path(tmp))
            import argparse
            backend = w.real_backend(argparse.Namespace(cohort_repo=str(bare), admission_prefix="queue --"))
            self.assertEqual(sorted(backend.changed_files(base, head)), ["a.txt", "b.txt"])
            with backend.checkout(head) as root:
                self.assertEqual((root / "a.txt").read_text(), "2")
            with self.assertRaises(sc.InputError):
                backend.changed_files(base, "f" * 40)
            with self.assertRaises(sc.InputError):
                w.real_backend(argparse.Namespace(cohort_repo=str(bare), admission_prefix=" "))


def git_repo(tmp: Path, files: dict[str, str | tuple[str, str]], extra=None) -> tuple[Path, str]:
    """A bare clone holding one commit; a value ("link", target) is a symlink."""
    import subprocess
    work, bare = tmp / "work", tmp / "bare.git"
    work.mkdir()

    def run(*a, cwd=work):
        return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")
    for rel, content in files.items():
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple):
            path.symlink_to(content[1])
        else:
            path.write_text(content)
    run("add", "-A", "-f")
    run("commit", "-q", "-m", "c")
    head = run("rev-parse", "HEAD")
    run("clone", "-q", "--bare", str(work), str(bare), cwd=tmp)
    return bare, head


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class HostileRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        import score_wiring
        self.w = score_wiring

    def checkout(self, files):
        bare, head = git_repo(self.tmp, files)
        root = self.tmp / "out"
        root.mkdir()
        self.w.materialize(bare, head, root)
        return root, bare, head

    def test_gitattributes_cannot_drop_or_rewrite_files(self) -> None:
        root, _, head = self.checkout({
            ".gitattributes": "secret.rs export-ignore\nstamp.txt export-subst\n*.rs filter=evil\n",
            "secret.rs": "fn x() {}\n", "stamp.txt": "$Format:%H$\n", "a/b.rs": "ok\n"})
        self.assertEqual((root / "secret.rs").read_text(), "fn x() {}\n")
        self.assertEqual((root / "stamp.txt").read_text(), "$Format:%H$\n")
        self.assertEqual((root / "a/b.rs").read_text(), "ok\n")

    def test_executable_bit_is_kept_and_submodules_are_skipped(self) -> None:
        import os
        import subprocess
        bare, head = git_repo(self.tmp, {"run.sh": "#!/bin/sh\n", "x": "1"})
        work = self.tmp / "work"
        os.chmod(work / "run.sh", 0o755)
        subprocess.run(["git", "add", "-A"], cwd=work, check=True)
        subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-qm", "m"], cwd=work, check=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "fetch", "-q", str(work), "HEAD"], cwd=bare, check=True, env={**os.environ, "GIT_DIR": str(bare)})
        root = self.tmp / "out"
        root.mkdir()
        self.w.materialize(bare, head, root)
        self.assertTrue(os.access(root / "run.sh", os.X_OK))

    def test_symlink_inside_is_kept_and_escaping_symlinks_are_refused(self) -> None:
        root, _, _ = self.checkout({"a/real.txt": "x", "a/link": ("link", "real.txt")})
        self.assertTrue((root / "a/link").is_symlink())
        self.assertEqual((root / "a/link").read_text(), "x")
        for target in ("../../outside", "/etc/passwd"):
            with self.subTest(target), tempfile.TemporaryDirectory() as tmp2:
                bare, head = git_repo(Path(tmp2), {"crates/tests": ("link", target), "f": "1"})
                out = Path(tmp2) / "out"
                out.mkdir()
                with self.assertRaises(sc.InputError):
                    self.w.materialize(bare, head, out)

    def test_overlay_into_a_committed_symlink_to_an_outside_directory(self) -> None:
        outside = self.tmp / "outside"
        outside.mkdir()
        bare, head = git_repo(self.tmp, {"crates/keep": "1", "tests": ("link", "crates")})
        root = self.tmp / "out"
        root.mkdir()
        self.w.materialize(bare, head, root)
        c = Cohort(self.tmp / "b")
        with self.assertRaises(sc.InputError):
            sc.overlay(root, c.bundle, [{"from": "tests/hidden_T1.rs", "to": "tests/hidden_T1.rs"}])
        self.assertFalse((root / "crates/hidden_T1.rs").exists())

    def test_a_chain_of_links_cannot_reach_outside_the_checkout(self) -> None:
        bare, head = git_repo(self.tmp, {"a/b/up": ("link", "../.."), "esc": ("link", "a/b/up/../../.."), "f": "1"})
        out = self.tmp / "out"
        out.mkdir()
        with self.assertRaises(sc.InputError):
            self.w.materialize(bare, head, out)

    def test_a_link_that_resolves_to_the_root_is_allowed(self) -> None:
        bare, head = git_repo(self.tmp, {"a/b/up": ("link", "../.."), "f": "1"})
        out = self.tmp / "out"
        out.mkdir()
        self.w.materialize(bare, head, out)
        self.assertTrue((out / "a/b/up").is_symlink())

    def test_paths_that_differ_only_by_case_are_refused(self) -> None:
        bare, head = git_repo(self.tmp, {"x": "1"})
        original = self.w.read_tree
        sha = original(bare, head)[0][1]
        self.w.read_tree = lambda repo, commit: [("100644", sha, "Dir/File.rs"), ("100644", sha, "dir/file.rs")]
        out = self.tmp / "out"
        out.mkdir()
        try:
            with self.assertRaises(sc.InputError):
                self.w.materialize(bare, head, out)
        finally:
            self.w.read_tree = original

    def test_unicode_normalization_collisions_are_refused(self) -> None:
        import unicodedata
        bare, head = git_repo(self.tmp, {"x": "1"})
        original = self.w.read_tree
        sha = original(bare, head)[0][1]
        nfc, nfd = unicodedata.normalize("NFC", "caf\u00e9.rs"), unicodedata.normalize("NFD", "caf\u00e9.rs")
        self.assertNotEqual(nfc, nfd)
        self.w.read_tree = lambda repo, commit: [("100644", sha, nfc), ("100644", sha, nfd)]
        out = self.tmp / "out"
        out.mkdir()
        try:
            with self.assertRaises(sc.InputError):
                self.w.materialize(bare, head, out)
        finally:
            self.w.read_tree = original

    def test_an_oversized_tree_is_refused_before_content_is_buffered(self) -> None:
        bare, head = git_repo(self.tmp, {"a": "12345", "b": "67890"})
        calls = []
        real = self.w.subprocess.run

        def spy(argv, **kw):
            calls.append(argv)
            return real(argv, **kw)
        original = self.w.MAX_TREE_BYTES
        self.w.subprocess.run, self.w.MAX_TREE_BYTES = spy, 4
        try:
            out = self.tmp / "out"
            out.mkdir()
            with self.assertRaises(sc.InputError):
                self.w.materialize(bare, head, out)
        finally:
            self.w.subprocess.run, self.w.MAX_TREE_BYTES = real, original
        self.assertTrue(any("--batch-check" in a for a in calls))
        self.assertFalse(any("--batch" in a for a in calls))

    def test_non_utf8_and_unsafe_paths_are_input_errors(self) -> None:
        self.assertEqual(self.w.safe_relative(b"a/b.rs"), "a/b.rs")
        for raw in (b"\xff\xfe", b"../x", b"a/../b", b"/abs", b".git/config", b"a/.GIT/x", b""):
            with self.subTest(raw), self.assertRaises(sc.InputError):
                self.w.safe_relative(raw)

    def test_tree_size_bounds(self) -> None:
        bare, head = git_repo(self.tmp, {"a": "1", "b": "2"})
        out = self.tmp / "out"
        out.mkdir()
        for name in ("MAX_TREE_FILES", "MAX_TREE_BYTES"):
            original = getattr(self.w, name)
            setattr(self.w, name, 1)
            try:
                with self.subTest(name), self.assertRaises(sc.InputError):
                    self.w.materialize(bare, head, out)
            finally:
                setattr(self.w, name, original)

    def test_git_is_hardened(self) -> None:
        self.assertTrue({"core.fsmonitor=false", "core.hooksPath=/dev/null", "--no-optional-locks"} <= set(self.w.GIT_HARDENING))
        env = self.w.git_env()
        self.assertEqual((env["GIT_CONFIG_NOSYSTEM"], env["GIT_CONFIG_GLOBAL"]), ("1", "/dev/null"))
        self.assertNotIn("GIT_DIR", env)

    def test_git_commands_carry_the_hardening_flags(self) -> None:
        seen = []
        real = self.w.subprocess.run

        def spy(argv, **kw):
            seen.append(argv)
            return real(argv, **kw)
        self.w.subprocess.run = spy
        try:
            bare, head = git_repo(self.tmp, {"a": "1"})
            self.w.read_tree(bare, head)
        finally:
            self.w.subprocess.run = real
        git_calls = [a for a in seen if a and a[0] == "git" and "--git-dir" in a]
        self.assertTrue(git_calls)
        for argv in git_calls:
            for flag in self.w.GIT_HARDENING:
                self.assertIn(flag, argv)

    def test_a_submodule_entry_is_skipped_not_fatal(self) -> None:
        import subprocess
        bare, head = git_repo(self.tmp, {"a": "1"})
        work = self.tmp / "work"
        subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"160000,{head},sub"], cwd=work, check=True)
        subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-qm", "s"], cwd=work, check=True)
        new = subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "fetch", "-q", str(work), "HEAD"], cwd=bare, check=True, env={**__import__("os").environ, "GIT_DIR": str(bare)})
        root = self.tmp / "out"
        root.mkdir()
        self.w.materialize(bare, new, root)
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["a"])

    def test_diff_listing_ignores_attributes(self) -> None:
        import argparse
        bare, head = git_repo(self.tmp, {".gitattributes": "*.rs diff=evil\n", "a.rs": "1"})
        backend = self.w.real_backend(argparse.Namespace(cohort_repo=str(bare), admission_prefix="queue --"))
        self.assertEqual(sorted(backend.changed_files(head, head)), [])


class ProcessTest(unittest.TestCase):
    def setUp(self) -> None:
        import score_wiring
        self.w = score_wiring
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def alive(self, pid: int) -> bool:
        import os
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def test_timeout_kills_the_whole_process_group(self) -> None:
        import time
        pidfile = self.tmp / "pid"
        script = f"sleep 300 & echo $! > {pidfile}; wait"
        original = self.w.KILL_GRACE_SECONDS
        self.w.KILL_GRACE_SECONDS = 1
        try:
            result = self.w.run_process(["sh", "-c", script], self.tmp, {"PATH": "/usr/bin:/bin"}, 1)
        finally:
            self.w.KILL_GRACE_SECONDS = original
        self.assertTrue(result.timed_out)
        pid = int(pidfile.read_text())
        for _ in range(20):
            if not self.alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(self.alive(pid))

    def test_orphans_of_a_finished_command_are_killed_too(self) -> None:
        import time
        pidfile = self.tmp / "pid"
        result = self.w.run_process(["sh", "-c", f"sleep 300 >/dev/null 2>&1 & echo $! > {pidfile}; echo done"],
                                    self.tmp, {"PATH": "/usr/bin:/bin"}, 30)
        self.assertEqual((result.exit_code, result.output.strip()), (0, "done"))
        pid = int(pidfile.read_text())
        for _ in range(20):
            if not self.alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(self.alive(pid))

    def test_captured_output_is_bounded_and_keeps_the_tail(self) -> None:
        original = self.w.MAX_OUTPUT_BYTES
        self.w.MAX_OUTPUT_BYTES = 1000
        try:
            result = self.w.run_process(["sh", "-c", "yes x | head -c 100000; echo TAIL"], self.tmp, {"PATH": "/usr/bin:/bin"}, 30)
        finally:
            self.w.MAX_OUTPUT_BYTES = original
        self.assertLessEqual(len(result.output), 1000)
        self.assertTrue(result.output.strip().endswith("TAIL"))

    def test_capture_memory_is_bounded_while_streaming(self) -> None:
        import io as _io
        original = self.w.MAX_OUTPUT_BYTES
        self.w.MAX_OUTPUT_BYTES = 1000
        try:
            cap = self.w.Capture(_io.BytesIO(b"x" * 500_000))
            cap.thread.join(5)
            self.assertLessEqual(len(cap.data), 2 * 1000 + 65536)
        finally:
            self.w.MAX_OUTPUT_BYTES = original

    def backend(self, prefix: str):
        import argparse
        return self.w.real_backend(argparse.Namespace(cohort_repo=str(self.tmp), admission_prefix=prefix))

    def run_cargo(self, prefix: str):
        return self.backend(prefix).run(["cargo", "test"], self.tmp, {}, 20)

    def test_a_failing_or_silent_wrapper_is_an_input_error_not_a_score(self) -> None:
        for prefix in ("false", "true", "echo denied"):
            with self.subTest(prefix), self.assertRaises(sc.InputError):
                self.run_cargo(prefix)

    def test_a_wrapper_that_hits_the_timeout_while_queued_is_an_input_error(self) -> None:
        original = self.w.KILL_GRACE_SECONDS
        self.w.KILL_GRACE_SECONDS = 1
        try:
            with self.assertRaises(sc.InputError):
                self.backend("sh -c 'sleep 30' x").run(["cargo", "test"], self.tmp, {}, 1)
        finally:
            self.w.KILL_GRACE_SECONDS = original

    def test_cargo_output_with_a_failing_exit_is_a_run_result(self) -> None:
        prefix = "sh -c 'echo \"   Finished dev profile\"; exit 101' x"
        result = self.run_cargo(prefix)
        self.assertEqual(result.exit_code, 101)

    def test_wrapper_text_that_looks_like_an_error_or_a_run_is_not_cargo_output(self) -> None:
        for text in ("error: admission denied", "Running heavy-run queue", "  Running slot 3 of 4", "error: queue full"):
            with self.subTest(text), self.assertRaises(sc.InputError):
                self.run_cargo(f"sh -c 'echo \"{text}\"; exit 1' x")

    def test_wrapper_messages_stay_input_errors(self) -> None:
        for text in ("heavy-run: waiting for a heavy lane", "error: heavy-run: no slot free", "error: admission denied",
                     "error: Queue is full", "Running heavy-run queue"):
            with self.subTest(text), self.assertRaises(sc.InputError):
                self.run_cargo(f"sh -c 'echo \"{text}\"; exit 1' x")

    def test_cargo_failures_before_any_compiling_line_are_scored_not_input_errors(self) -> None:
        for text in ("error: no matching package named `foo` found", "error: failed to select a version for the requirement `foo`",
                     "error: could not find `Cargo.toml` in `/x` or any parent directory",
                     "error: linker `cc` not found", "error: failed to run custom build command for `a v0.1.0`",
                     "error: failed to load manifest for workspace member `/x/a`",
                     "error: failed to get `foo` as a dependency of package `a v0.1.0`",
                     "error: the lock file needs to be updated but --locked was passed"):
            with self.subTest(text):
                self.assertEqual(self.run_cargo(f"sh -c 'echo \"{text}\"; exit 101' x").exit_code, 101)

    def test_marker_line_both_directions(self) -> None:
        for line in ("error: failed to select a version", "error[E0432]: unresolved import", "   Compiling a v1",
                     "running 3 tests", "test result: ok. 1 passed;"):
            self.assertTrue(self.w.marker_line(line), line)
        for line in ("Running heavy-run queue", "error: admission denied", "heavy-run: waiting", "warning: unused", "", "denied"):
            self.assertFalse(self.w.marker_line(line), line)

    def test_a_marker_cut_from_the_tail_is_still_seen(self) -> None:
        original = self.w.MAX_OUTPUT_BYTES
        self.w.MAX_OUTPUT_BYTES = 1000
        try:
            result, saw = self.w.run_marked(["sh", "-c", "echo '   Compiling x v1'; yes y | head -c 100000"],
                                            self.tmp, {"PATH": "/usr/bin:/bin"}, 30)
        finally:
            self.w.MAX_OUTPUT_BYTES = original
        self.assertTrue(saw)
        self.assertNotIn("Compiling", result.output)

    def test_a_process_that_escaped_the_group_cannot_hang_the_run(self) -> None:
        import time
        original = self.w.KILL_GRACE_SECONDS
        self.w.KILL_GRACE_SECONDS = 1
        script = "python3 -c 'import os,time; os.setsid(); time.sleep(12)' & echo '   Compiling x v1'"
        started = time.monotonic()
        try:
            result, saw = self.w.run_marked(["sh", "-c", script], self.tmp, {"PATH": os.environ["PATH"]}, 30)
        finally:
            self.w.KILL_GRACE_SECONDS = original
        self.assertLess(time.monotonic() - started, 8)
        self.assertIn("Compiling", result.output)
        self.assertTrue(saw)

    def test_an_escapee_that_keeps_writing_cannot_extend_the_run_past_the_grace_period(self) -> None:
        import time
        original = self.w.KILL_GRACE_SECONDS
        self.w.KILL_GRACE_SECONDS = 1
        spam = "import os,time\nos.setsid()\nfor _ in range(200):\n print('x'*50, flush=True)\n time.sleep(0.05)"
        script = f"python3 -c \"{spam}\" & echo '   Compiling x v1'"
        started = time.monotonic()
        try:
            self.w.run_marked(["sh", "-c", script], self.tmp, {"PATH": os.environ["PATH"]}, 30)
        finally:
            self.w.KILL_GRACE_SECONDS = original
        self.assertLess(time.monotonic() - started, 6)

    def test_the_reader_stops_at_its_deadline_even_while_the_pipe_stays_busy(self) -> None:
        import threading
        import time
        read_end, write_end = os.pipe()
        stop = threading.Event()

        def writer():
            while not stop.is_set():
                try:
                    os.write(write_end, b"x" * 100)
                except OSError:
                    return
                time.sleep(0.01)
        t = threading.Thread(target=writer, daemon=True)
        t.start()
        original = self.w.KILL_GRACE_SECONDS
        self.w.KILL_GRACE_SECONDS = 1
        try:
            cap = self.w.Capture(os.fdopen(read_end, "rb"))
            time.sleep(0.2)
            cap.finish()
            alive = cap.thread.is_alive()
        finally:
            self.w.KILL_GRACE_SECONDS = original
            stop.set()
            t.join(2)
            os.close(write_end)
        self.assertFalse(alive)

    def test_real_cargo_and_libtest_markers_are_accepted(self) -> None:
        for text in ("running 3 tests", "running 1 test", "   Compiling kv-core v0.1.0", "    Finished dev profile",
                     "error[E0432]: unresolved import", "error: could not compile `kv-core`",
                     "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out"):
            with self.subTest(text):
                self.assertEqual(self.run_cargo(f"sh -c 'echo \"{text}\"; exit 101' x").exit_code, 101)

    def test_test_runs_do_not_inherit_the_scorers_home(self) -> None:
        import os
        original = dict(os.environ)
        os.environ["HOME"] = "/scorer/dir"
        os.environ.pop("RUSTUP_HOME", None)
        try:
            env = self.w.test_env({"CARGO_HOME": "/fresh/cargo", "CARGO_TARGET_DIR": "/fresh/t"})
        finally:
            os.environ.clear()
            os.environ.update(original)
        self.assertEqual(env["HOME"], "/fresh/cargo")
        os.environ["HOME"] = "/scorer/dir"
        try:
            self.assertNotIn("HOME", self.w.test_env({}))
        finally:
            os.environ.clear()
            os.environ.update(original)
        self.assertEqual(env["RUSTUP_HOME"], "/scorer/dir/.rustup")
        self.assertNotIn("/scorer/dir", [v for k, v in env.items() if k not in ("RUSTUP_HOME",)])

    def test_only_cargo_is_wrapped_and_other_commands_need_no_cargo_output(self) -> None:
        result = self.backend("false").run(["sh", "-c", "echo hi"], self.tmp, {}, 20)
        self.assertEqual(result.output.strip(), "hi")

    def test_a_command_that_cannot_start_is_an_input_error(self) -> None:
        with self.assertRaises(sc.InputError):
            self.backend("queue").run(["nonexistent-binary-xyz"], self.tmp, {}, 5)


if __name__ == "__main__":
    unittest.main()
