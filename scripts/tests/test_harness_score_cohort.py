"""Tests of evaluation/harness/score_cohort.py with a fake backend: no git, no cargo, no agent."""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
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
PASS_LINE = "test result: ok. {n} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n"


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
        return sc.RunResult(0, PASS_LINE.format(n=n))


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
        out = {"hidden_T1": sc.RunResult(101, "test result: FAILED. 2 passed; 1 failed; 0 ignored;\n")}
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
        out = {"hidden_T1": sc.RunResult(0, "running 0 tests\n")}
        task = score_with(self.tmp, out, spec=spec)[0]["tasks"][0]
        self.assertEqual((task["hidden_tests"], task["oracle_state"]), ({"passed": 0, "total": 0}, "EMPTY_SELECTION"))

    def test_failing_guard_or_minimal_verification_is_not_pass(self) -> None:
        for key, field in (("guard_T1", "guard_tests"), ("crate-T1", "oracle_minimal_verification_passed")):
            with self.subTest(key):
                out = {key: sc.RunResult(101, "test result: FAILED. 1 passed; 1 failed;\n")}
                with tempfile.TemporaryDirectory() as tmp:
                    task = score_with(Path(tmp), out)[0]["tasks"][0]
                self.assertEqual(task["oracle_state"], "FAIL")
                self.assertNotEqual(task[field], {"passed": 2, "total": 2} if field == "guard_tests" else True)

    def test_minimal_verification_with_no_tests_is_not_passed(self) -> None:
        out = {"crate-T1": sc.RunResult(0, "running 0 tests\n")}
        task = score_with(self.tmp, out)[0]["tasks"][0]
        self.assertFalse(task["oracle_minimal_verification_passed"])
        self.assertEqual(task["oracle_state"], "FAIL")

    def test_timeout_is_error(self) -> None:
        out = {"hidden_T1": sc.RunResult(-1, "", timed_out=True)}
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


FAILED = "test result: FAILED. 1 passed; 1 failed;\n"
MUTATION_SCENARIOS = {
    "clean": ({}, None, None),
    "hidden-fails": ({"hidden_T1": sc.RunResult(101, FAILED)}, None, None),
    "guard-fails": ({"guard_T2": sc.RunResult(101, FAILED)}, None, None),
    "minimal-fails": ({"crate-T1": sc.RunResult(101, FAILED)}, None, None),
    "timeout": ({"hidden_T2": sc.RunResult(-1, "", timed_out=True)}, None, None),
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
        self.assertEqual(json.loads(out.getvalue())["scorer_sha256"], sc.sha256((HARNESS / "score_cohort.py").read_bytes()))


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


if __name__ == "__main__":
    unittest.main()
