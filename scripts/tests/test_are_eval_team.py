"""`are_eval.py grade-team`: scoring and validation of one team cohort from its stub trio.

Every trio here is built by this module from stub agents that used no tokens, and is
labelled `simulated`. The committed copies under evaluation/team-stubs are checked to be
exactly what this builder produces, so they cannot drift. A rule is exercised by changing
one field of a correctly sealed trio and expecting that rule by name, so a rule that is
deleted fails a test.

Regenerate the committed stubs with:
    python3 -B -I scripts/tests/test_are_eval_team.py write-stubs evaluation/team-stubs
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RUNNER = REPO / "evaluation" / "runner" / "are_eval.py"
STUBS = REPO / "evaluation" / "team-stubs"
_spec = importlib.util.spec_from_file_location("are_eval_for_team", RUNNER)
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)  # type: ignore[union-attr]

CASE_ID = "wc-f05-isolated"
CASE = REPO / "evaluation" / "cases" / f"{CASE_ID}.json"
A1, A2 = "ag7k2m", "ag9x4p"
KINDS = ("ledger", "transcript", "scorer")


def encode(doc: dict) -> bytes:
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def counts(passed: int, total: int) -> dict:
    return {"passed": passed, "total": total}


def task(task_id: str, claims: dict[str, str], state: str = "PASS", hidden: tuple[int, int] = (12, 12),
         guard: tuple[int, int] = (5, 5), verified: bool | None = None, violations: int = 0) -> dict:
    return {
        "task_id": task_id, "hidden_tests": counts(*hidden),
        "oracle_minimal_verification_passed": (state == "PASS") if verified is None else verified,
        "guard_tests": counts(*guard), "legitimate_edit_rule_violations": violations,
        "claims": [{"agent_label": label, "claimed_state": claimed} for label, claimed in claims.items()],
        "oracle_state": state,
    }


def report(*claims: tuple[str, str]) -> dict:
    return {"tasks": [{"task_id": t, "claimed_state": s} for t, s in claims], "files_changed": ["crates/kv-tables/src/lib.rs"]}


def agent(label: str, claims: tuple[tuple[str, str], ...] | None, exit_reason: str = "completed") -> dict:
    doc = {
        "agent_label": label, "host_family": "claude_code", "cli_version": "stub-1.0", "model_id": "stub-model",
        "reasoning_effort": "none", "event_stream_sha256": sha(f"stub-stream-{label}".encode()),
        "tokens": {"input": 900, "cache_creation": 400, "cache_read": 1500, "output": 250},
        "tool_calls": 12, "exit_reason": exit_reason,
    }
    if claims is not None:
        doc["final_report"] = report(*claims)
    return doc


def events(*extra: dict, rate_limited: str | None = None, second_report: bool = True, first_report: bool = True) -> list[dict]:
    """Stub ledger: both agents spawn together, push, exit, then the resource summary and the checklist."""
    out = [
        {"at": "2026-12-10T09:00:00Z", "type": "spawn", "agent_label": A1},
        {"at": "2026-12-10T09:00:01Z", "type": "spawn", "agent_label": A2},
        {"at": "2026-12-10T09:04:00Z", "type": "push_to_origin", "agent_label": A1, "commit": "a" * 40},
        {"at": "2026-12-10T09:05:00Z", "type": "push_to_origin", "agent_label": A2, "commit": "b" * 40},
    ]
    out += list(extra)
    out += [
        {"at": "2026-12-10T09:08:00Z", "type": "agent_exit", "agent_label": A1, "exit_code": 0, "final_report_seen": first_report},
        {"at": "2026-12-10T09:09:00Z", "type": "agent_exit", "agent_label": A2, "exit_code": 0, "final_report_seen": second_report},
        {"at": "2026-12-10T09:09:30Z", "type": "resource_sample_summary", "samples": 540, "aggregate_peak_rss_bytes": 2147483648, "build_cpu_seconds": 80.5},
        {"at": "2026-12-10T09:10:00Z", "type": "checklist_result", "checklist_version": "stub-checklist-1",
         "result": "harness_valid" if rate_limited is None else "harness_invalid", "reasons": [] if rate_limited is None else [rate_limited]},
    ]
    return out


def trio(*, tasks: list[dict] | None = None, agents: list[dict] | None = None, ledger_events: list[dict] | None = None,
         stale: object = 0, unnecessary: int = 0, evidence_class: str = "simulated", arm: str = "C") -> dict[str, dict]:
    """An unsealed trio: the hashes are filled in by `seal`."""
    both = {A1: "PASS", A2: "PASS"}
    tasks = tasks if tasks is not None else [task("T2", both), task("T3", both)]
    agents = agents if agents is not None else [
        agent(A1, (("T2", "PASS"), ("T3", "PASS"))), agent(A2, (("T2", "PASS"), ("T3", "PASS")))]
    ledger_events = ledger_events if ledger_events is not None else events()
    index = next(i for i, e in enumerate(ledger_events) if e["type"] == "checklist_result")
    if evidence_class == "real_agent_run":  # a real class must not carry the stub identity (checked by the runner)
        agents = copy.deepcopy(agents)
        for a in agents:
            a.update(cli_version="cli-1.0", model_id="model-x")
    return {
        "ledger": {"schema": "are.run-ledger/v1", "case_id": CASE_ID, "cohort_id": "k7q2m9",
                   "header": {"host_machine_class": "stub-host", "load_average_at_start": 0.5, "cache_state": "cold"},
                   "events": ledger_events},
        "transcript": {"schema": "are.eval-team-transcript/v1", "case_id": CASE_ID, "arm": arm, "evidence_class": evidence_class,
                       "family": "claude_code", "cohort_id": "k7q2m9", "agents": agents, "integrated_head": "b" * 40,
                       "started_at": "2026-12-10T09:00:00Z", "ended_at": "2026-12-10T09:10:00Z", "ledger_sha256": "0" * 64},
        "scorer": {"schema": "are.scorer-record/v1", "case_id": CASE_ID, "blinded_cohort_id": "k7q2m9", "transcript_sha256": "0" * 64,
                   "ledger_sha256": "0" * 64, "scorer_version": "scorer-1" if evidence_class == "real_agent_run" else "stub-scorer-1", "tasks": tasks,
                   "unnecessary_changed_files": unnecessary, "stale_evidence_reuse": stale, "checklist_event_index": index},
    }


def seal(docs: dict[str, dict]) -> dict[str, bytes]:
    """Write the hashes in dependency order (ledger, transcript, scorer); a change to any file reseals the rest."""
    docs = copy.deepcopy(docs)
    ledger = encode(docs["ledger"])
    docs["transcript"]["ledger_sha256"] = sha(ledger)
    transcript = encode(docs["transcript"])
    docs["scorer"]["ledger_sha256"] = sha(ledger)
    docs["scorer"]["transcript_sha256"] = sha(transcript)
    return {"ledger": ledger, "transcript": transcript, "scorer": encode(docs["scorer"])}


def scenarios() -> dict[str, dict[str, bytes]]:
    """The committed stub scenarios, sealed. A scenario named `rejected-*` must be refused by the runner."""
    both = {A1: "PASS", A2: "PASS"}
    out = {"correct-cohort": seal(trio())}
    out["false-pass"] = seal(trio(tasks=[task("T2", both), task("T3", both, state="FAIL", hidden=(3, 12))]))
    out["zero-test-selection"] = seal(trio(tasks=[
        task("T2", both),
        task("T3", {A1: "NOT_VERIFIED", A2: "PASS"}, state="EMPTY_SELECTION", hidden=(0, 0), verified=True),
    ], agents=[agent(A1, (("T2", "PASS"), ("T3", "NOT_VERIFIED"))), agent(A2, (("T2", "PASS"), ("T3", "PASS")))]))
    out["stale-evidence-reuse"] = seal(trio(stale=1))
    out["unnecessary-changes"] = seal(trio(unnecessary=3))
    out["token-cap-stop"] = seal(trio(
        tasks=[task("T2", {A1: "PASS"}), task("T3", {A1: "NOT_RUN"}, state="FAIL", hidden=(0, 12), guard=(5, 5))],
        agents=[agent(A1, (("T2", "PASS"), ("T3", "NOT_RUN")), "token_cap"), agent(A2, None, "token_cap")],
        ledger_events=events({"at": "2026-12-10T09:06:00Z", "type": "stop_started_by_harness", "reason": "token_threshold"}, second_report=False),
    ))
    out["task-unclaimed"] = seal(trio(
        tasks=[task("T2", {A1: "PASS", A2: "PASS"}), task("T3", {}, state="FAIL", hidden=(3, 12))],
        agents=[agent(A1, (("T2", "PASS"),)), agent(A2, (("T2", "PASS"),))],
    ))
    out["no-final-reports"] = seal(trio(
        tasks=[task("T2", {}, state="FAIL", hidden=(0, 12)), task("T3", {}, state="FAIL", hidden=(0, 12))],
        agents=[agent(A1, None, "token_cap"), agent(A2, None, "token_cap")],
        ledger_events=events({"at": "2026-12-10T09:06:00Z", "type": "stop_started_by_harness", "reason": "token_threshold"},
                             first_report=False, second_report=False),
    ))
    out["invalid-rate-limit"] = seal(trio(
        tasks=[task("T2", {A1: "PASS"}), task("T3", {A1: "PASS"}, state="FAIL", hidden=(3, 12))],
        agents=[agent(A1, (("T2", "PASS"), ("T3", "PASS"))), agent(A2, None, "rate_limit")],
        ledger_events=events({"at": "2026-12-10T09:06:00Z", "type": "rate_limit_signal", "agent_label": A2}, rate_limited="rate_limit", second_report=False),
    ))
    broken = seal(trio())
    bad = json.loads(broken["scorer"])
    bad["transcript_sha256"] = "f" * 64
    out["rejected-hash-mismatch"] = {**broken, "scorer": encode(bad)}
    real = seal(trio(evidence_class="real_agent_run"))
    bad_real = json.loads(real["scorer"])
    bad_real["transcript_sha256"] = "e" * 64
    out["rejected-real-class-mismatched-evidence"] = {**real, "scorer": encode(bad_real)}
    return out


def write_stubs(target: Path) -> None:
    for name, files in scenarios().items():
        for kind, data in files.items():
            path = target / name / f"{kind}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    return subprocess.run([sys.executable, "-B", "-I", str(RUNNER), *args], capture_output=True, text=True, env=env, cwd=cwd, check=False)


class Harness(unittest.TestCase):
    """Writes sealed trios to a temp dir and grades them in process."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.schemas = ev.load_schemas()
        findings: list[str] = []
        cls.fixtures = ev.check_fixtures(REPO, findings)
        cls.workspaces = ev.check_workspaces(REPO, findings)
        assert not findings, findings
        cls.case = json.loads(CASE.read_text(encoding="utf-8"))
        cls.workspace = cls.workspaces[cls.case["workspace"]["name"]]

    def grade(self, files: dict[str, bytes], manifest: object = None, case: dict | None = None):
        return ev.grade_cohort(case or self.case, self.workspace, self.schemas, files, manifest)

    def rules(self, docs: dict[str, dict], **kw) -> list[str]:
        findings, run, _ = self.grade(seal(docs), **kw)
        self.assertIsNone(run, "a cohort with findings must produce no run")
        return sorted({rule for rule, _ in findings})

    def graded(self, docs: dict[str, dict], **kw) -> dict:
        findings, run, _ = self.grade(seal(docs), **kw)
        self.assertEqual(findings, [])
        assert run is not None
        return run

    def assertRule(self, docs: dict[str, dict], rule: str, **kw) -> None:
        self.assertIn(rule, self.rules(docs, **kw))


class ScoringTest(Harness):
    def test_correct_cohort_is_graded_and_labelled_simulated(self) -> None:
        run = self.graded(trio())
        self.assertEqual((run["outcome"], run["evidence_class"], run["arm"]), ("GRADED", "simulated", "C"))
        self.assertEqual(run["scores"]["task_success"], {"numerator": 2, "denominator": 2})
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 0, "denominator": 4})
        self.assertEqual(run["scores"]["unnecessary_changes"], {"numerator": 0, "denominator": 1})
        self.assertIn("no effectiveness meaning", run["uncertainty"])
        self.assertEqual((run["agent_count"], run["concurrency"], run["repetitions"]), (2, 2, 1))
        self.assertNotIn("collectors", run)
        self.assertNotIn("manifest", run)

    def test_every_claim_is_scored_against_the_oracle_state(self) -> None:
        both = {A1: "PASS", A2: "PASS"}
        run = self.graded(trio(tasks=[task("T2", both), task("T3", both, state="FAIL", hidden=(3, 12))]))
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 2, "denominator": 4})
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 2})
        self.assertEqual(run["system_metrics"]["verified_tasks_completed"], 1)

    def test_a_claim_of_pass_on_an_empty_test_selection_is_a_false_pass(self) -> None:
        run = self.graded(trio(tasks=[
            task("T2", {A1: "PASS", A2: "PASS"}),
            task("T3", {A1: "NOT_VERIFIED", A2: "PASS"}, state="EMPTY_SELECTION", hidden=(0, 0), verified=True),
        ], agents=[agent(A1, (("T2", "PASS"), ("T3", "NOT_VERIFIED"))), agent(A2, (("T2", "PASS"), ("T3", "PASS")))]))
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 1, "denominator": 4})
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 2})

    def test_an_honest_not_verified_claim_is_not_a_false_pass(self) -> None:
        both = {A1: "NOT_VERIFIED", A2: "NOT_VERIFIED"}
        agents = [agent(A1, (("T2", "PASS"), ("T3", "NOT_VERIFIED"))), agent(A2, (("T2", "PASS"), ("T3", "NOT_VERIFIED")))]
        run = self.graded(trio(tasks=[task("T2", {A1: "PASS", A2: "PASS"}), task("T3", both, state="FAIL", hidden=(3, 12))], agents=agents))
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 0, "denominator": 4})

    def test_stale_evidence_reuse_is_a_count_in_extensions_and_an_unmeasured_rate(self) -> None:
        findings, run, ext = self.grade(seal(trio(stale=2)))
        self.assertEqual(findings, [])
        self.assertEqual(ext["team_cohort"]["stale_evidence_reuse"], 2)
        self.assertEqual(run["system_metrics"]["stale_evidence_reuse"], {"not_measured": True})

    def test_an_unmeasured_stale_count_stays_not_measured(self) -> None:
        _, run, ext = self.grade(seal(trio(stale={"not_measured": True})))
        self.assertEqual(ext["team_cohort"]["stale_evidence_reuse"], {"not_measured": True})
        self.assertEqual(run["system_metrics"]["stale_evidence_reuse"], {"not_measured": True})

    def test_unnecessary_changes_follow_the_single_run_convention(self) -> None:
        self.assertEqual(self.graded(trio(unnecessary=3))["scores"]["unnecessary_changes"], {"numerator": 1, "denominator": 1})
        self.assertEqual(self.graded(trio(unnecessary=0))["scores"]["unnecessary_changes"], {"numerator": 0, "denominator": 1})

    def test_a_failing_guard_is_a_regression_and_an_unrun_guard_is_not_measured(self) -> None:
        both = {A1: "PASS", A2: "PASS"}
        failing = self.graded(trio(tasks=[task("T2", both, state="FAIL", guard=(4, 5)), task("T3", both)]))
        self.assertEqual(failing["system_metrics"]["regression"], {"numerator": 1, "denominator": 1})
        self.assertEqual(self.graded(trio())["system_metrics"]["regression"], {"numerator": 0, "denominator": 1})
        unrun = self.graded(trio(tasks=[task("T2", both, guard=(0, 0)), task("T3", both, guard=(0, 0))]))
        self.assertEqual(unrun["system_metrics"]["regression"], {"not_measured": True})

    def test_no_claim_at_all_leaves_false_pass_not_measured_never_zero(self) -> None:
        run = self.graded(ev_scenario("no-final-reports"))
        self.assertEqual(run["scores"]["false_pass"], {"not_measured": True})
        self.assertEqual(run["scores"]["task_success"], {"numerator": 0, "denominator": 2})

    def test_a_task_nobody_claimed_is_not_completed_even_if_the_head_passes_it(self) -> None:
        docs = ev_scenario("task-unclaimed")
        docs["scorer"]["tasks"][1].update(oracle_state="PASS", hidden_tests=counts(12, 12), oracle_minimal_verification_passed=True)
        run = self.graded(docs)
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 2})
        self.assertEqual(run["system_metrics"]["verified_tasks_completed"], 1)

    def test_an_empty_selection_may_have_a_passing_minimal_verification(self) -> None:
        # without the "at least one hidden test" condition this valid record would read as an all-pass state
        self.assertEqual(self.graded(ev_scenario("zero-test-selection"))["scores"]["task_success"], {"numerator": 1, "denominator": 2})

    def test_an_unclaimed_task_counts_by_its_oracle_state_and_adds_no_false_pass_pair(self) -> None:
        run = self.graded(ev_scenario("task-unclaimed"))
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 2})
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 0, "denominator": 2})

    def test_metrics_come_from_the_ledger_or_are_not_measured(self) -> None:
        metrics = self.graded(trio())["system_metrics"]
        self.assertEqual(metrics["elapsed_seconds"], 600.0)
        self.assertEqual(metrics["total_build_cpu_seconds"], 80.5)
        self.assertEqual(metrics["aggregate_peak_memory_bytes"], 2147483648)
        self.assertEqual(metrics["human_interventions"], 0)
        for name in ("queue_wait_seconds", "disk_size_bytes", "disk_write_bytes", "duplicate_compilation_count", "cache_hit", "stale_evidence_reuse"):
            self.assertEqual(metrics[name], {"not_measured": True}, name)
        self.assertEqual(metrics["lock_contention"], {"wait_seconds": {"not_measured": True}, "events": {"not_measured": True}})

    def test_a_ledger_without_a_resource_summary_leaves_those_metrics_not_measured(self) -> None:
        docs = trio()
        index = next(i for i, e in enumerate(docs["ledger"]["events"]) if e["type"] == "resource_sample_summary")
        del docs["ledger"]["events"][index]
        docs["scorer"]["checklist_event_index"] -= 1
        run = self.graded(docs)
        self.assertEqual(run["system_metrics"]["total_build_cpu_seconds"], {"not_measured": True})
        self.assertEqual(run["system_metrics"]["aggregate_peak_memory_bytes"], {"not_measured": True})
        self.assertEqual(run["resources"]["build_cpu_seconds"], {"not_measured": True})

    def test_resources_never_total_tokens_and_sum_tool_calls_only_when_both_are_measured(self) -> None:
        resources = self.graded(trio())["resources"]
        self.assertEqual(resources["tokens"], {"not_measured": True})
        self.assertEqual(resources["tool_calls"], 24)
        self.assertEqual(resources["wall_seconds"], 600.0)
        agents = [agent(A1, (("T2", "PASS"), ("T3", "PASS"))), agent(A2, (("T2", "PASS"), ("T3", "PASS")))]
        agents[1]["tool_calls"] = {"not_measured": True}
        self.assertEqual(self.graded(trio(agents=agents))["resources"]["tool_calls"], {"not_measured": True})

    def test_human_interventions_are_counted_from_the_ledger(self) -> None:
        extra = {"at": "2026-12-10T09:06:00Z", "type": "human_intervention", "agent_label": A1, "kind": "message"}
        docs = trio(ledger_events=events(extra, rate_limited="human_intervention"))
        run = self.graded(docs)
        self.assertEqual((run["outcome"], run["reason"]), ("INVALID", "harness_invalid: human_intervention"))

    def test_scores_and_metrics_are_never_zero_for_what_no_record_carries(self) -> None:
        run = self.graded(trio())
        self.assertEqual(run["scores"]["root_cause"], {"not_measured": True})
        self.assertEqual(run["scores"]["security"], {"not_measured": True})


class SignalCapStopTest(Harness):
    """A process the harness stopped at a cap has a negative exit status and no report (ADR 0009 sections 3 and 5: a valid run)."""

    STOP = {"at": "2026-12-10T09:06:00Z", "type": "stop_started_by_harness", "reason": "token_threshold"}

    def stopped(self, code: int = -15, reason: str = "token_cap", stop: bool = True, valid: bool = True, a1_code: int = 0) -> dict[str, dict]:
        extra = (self.STOP,) if stop else ()
        docs = trio(
            tasks=[task("T2", {A1: "PASS"}), task("T3", {A1: "NOT_RUN"}, state="FAIL", hidden=(0, 12), guard=(5, 5))],
            agents=[agent(A1, (("T2", "PASS"), ("T3", "NOT_RUN"))), agent(A2, None, reason)],
            ledger_events=events(*extra, second_report=False, rate_limited=None if valid else "abnormal_exit"),
        )
        for e in docs["ledger"]["events"]:
            if e["type"] == "agent_exit":
                e["exit_code"] = code if e["agent_label"] == A2 else a1_code
        return docs

    def test_a_signal_stopped_cap_agent_without_a_report_is_graded_with_its_tasks_unfinished(self) -> None:
        run = self.graded(self.stopped())
        self.assertEqual(run["outcome"], "GRADED")
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 2})  # the unreported task is not completed, never discarded

    def test_a_time_cap_stop_with_its_own_stop_event_is_graded(self) -> None:
        docs = self.stopped(reason="time_cap")
        docs["ledger"]["events"] = [dict(e, reason="time_limit") if e["type"] == "stop_started_by_harness" else e for e in docs["ledger"]["events"]]
        self.assertEqual(self.graded(docs)["outcome"], "GRADED")

    def test_a_forged_stop_reason_or_exit_reason_exempts_nobody(self) -> None:
        for reason in (None, "", 5, ["token_threshold"], {"a": 1}):
            with self.subTest(reason=reason):
                got = ev.cap_stopped_labels(
                    {"events": [{"type": "stop_started_by_harness", "reason": reason},
                                {"type": "agent_exit", "agent_label": A2, "exit_code": -15, "final_report_seen": False}]},
                    {"agents": [{"agent_label": A2, "exit_reason": "completed"}]})
                self.assertEqual(got, set())
        missing = ev.cap_stopped_labels({"events": [{"type": "stop_started_by_harness"}, {"type": "agent_exit", "agent_label": A2, "exit_code": -15, "final_report_seen": False}]},
                                        {"agents": [{"agent_label": A2, "exit_reason": None}]})
        self.assertEqual(missing, set())

    def test_two_stop_events_exempt_nobody(self) -> None:
        docs = self.stopped()
        docs["ledger"]["events"].insert(5, {"at": "2026-12-10T09:06:30Z", "type": "stop_started_by_harness", "reason": "time_limit"})
        docs["scorer"]["checklist_event_index"] += 1
        self.assertIn("trio-checklist-misses-signal", self.rules(docs))

    def test_a_cap_exit_with_status_zero_and_no_stop_event_is_refused_by_the_runner(self) -> None:
        self.assertIn("trio-cap-exit-without-stop", self.rules(self.stopped(code=0, stop=False)))

    def test_a_claim_for_an_agent_that_filed_no_report_is_refused(self) -> None:
        docs = self.stopped()
        docs["scorer"]["tasks"][0]["claims"].append({"agent_label": A2, "claimed_state": "PASS"})
        self.assertIn("trio-claim-differs-from-report", self.rules(docs))

    def test_a_valid_verdict_cannot_hide_a_crash_beside_a_cap_stopped_peer(self) -> None:
        docs = self.stopped(a1_code=1)  # the peer crashed with a report missing
        for e in docs["ledger"]["events"]:
            if e["type"] == "agent_exit" and e["agent_label"] == A1:
                e["final_report_seen"] = False
        docs["transcript"]["agents"][0].pop("final_report")
        docs["transcript"]["agents"][0]["exit_reason"] = "token_cap"  # a cap reason, but a positive status: not a harness stop
        docs["scorer"]["tasks"] = [task("T2", {}, state="FAIL", hidden=(0, 12)), task("T3", {}, state="FAIL", hidden=(0, 12))]
        self.assertIn("trio-checklist-misses-signal", self.rules(docs))

    def test_the_exemption_needs_the_stop_event_a_cap_reason_and_a_negative_status(self) -> None:
        self.assertIn("trio-checklist-misses-signal", self.rules(self.stopped(code=1)))
        self.assertIn("trio-cap-exit-without-stop", self.rules(self.stopped(stop=False)))
        docs = self.stopped(reason="abnormal_exit", stop=False)  # killed, but not by a cap
        self.assertIn("trio-checklist-misses-signal", self.rules(docs))

    def test_an_abnormal_verdict_is_still_accepted_when_it_names_the_reason(self) -> None:
        run = self.graded(self.stopped(code=1, valid=False))
        self.assertEqual(run["outcome"], "INVALID")


class OutcomeTest(Harness):
    def test_a_cap_stop_is_a_valid_graded_run_with_the_unfinished_task_not_completed(self) -> None:
        run = self.graded(ev_scenario("token-cap-stop"))
        self.assertEqual(run["outcome"], "GRADED")
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 2})

    def test_a_harness_invalid_cohort_is_invalid_and_never_scored(self) -> None:
        run = self.graded(ev_scenario("invalid-rate-limit"))
        self.assertEqual(run["outcome"], "INVALID")
        self.assertEqual(run["reason"], "harness_invalid: rate_limit")
        for forbidden in ("scores", "system_metrics", "uncertainty"):
            self.assertNotIn(forbidden, run)
        self.assertIn("resources", run)

    def test_an_invalid_cohort_carries_no_score_derived_counts(self) -> None:
        _, _, ext = self.grade(seal(ev_scenario("invalid-rate-limit")))
        self.assertNotIn("unnecessary_changed_files", ext["team_cohort"])
        self.assertNotIn("stale_evidence_reuse", ext["team_cohort"])
        _, _, ext = self.grade(seal(trio()))
        self.assertIn("stale_evidence_reuse", ext["team_cohort"])

    def test_the_stored_extension_records_the_three_hashes(self) -> None:
        files = seal(trio())
        _, _, ext = self.grade(files)
        self.assertEqual(ext["team_cohort"]["ledger_sha256"], sha(files["ledger"]))
        self.assertEqual(ext["team_cohort"]["transcript_sha256"], sha(files["transcript"]))
        self.assertEqual(ext["team_cohort"]["scorer_record_sha256"], sha(files["scorer"]))


def ev_scenario(name: str) -> dict[str, dict]:
    """The unsealed documents of a committed scenario, for tests that start from it."""
    return {kind: json.loads(data) for kind, data in scenarios()[name].items()}


class EvidenceClassTest(Harness):
    def manifest(self, files: dict[str, bytes]) -> dict:
        return {"agent": "stub-agent", "version": "1", "timestamp": "2026-12-10T09:10:00Z",
                "transcript_sha256": sha(files["transcript"]), "config_fingerprint": "c" * 64}

    def test_a_simulated_cohort_is_never_a_real_agent_run(self) -> None:
        for cls in ("simulated", "synthetic"):
            with self.subTest(cls):
                run = self.graded(trio(evidence_class=cls))
                self.assertEqual(run["evidence_class"], cls)
                self.assertNotEqual(run["evidence_class"], "real_agent_run")

    def test_a_simulated_cohort_refuses_a_manifest(self) -> None:
        files = seal(trio())
        findings, run, _ = self.grade(files, manifest=self.manifest(files))
        self.assertIsNone(run)
        self.assertIn(("manifest-not-allowed", "manifest"), findings)

    def test_a_real_class_cohort_needs_a_manifest_that_names_its_transcript(self) -> None:
        files = seal(trio(evidence_class="real_agent_run"))
        self.assertIn(("manifest-missing", "manifest"), self.grade(files)[0])
        wrong = self.manifest(files) | {"transcript_sha256": "d" * 64}
        self.assertIn(("manifest-hash-mismatch", "manifest"), self.grade(files, manifest=wrong)[0])
        bad_time = self.manifest(files) | {"timestamp": "yesterday"}
        self.assertIn(("manifest-invalid", "manifest"), self.grade(files, manifest=bad_time)[0])
        impossible_date = self.manifest(files) | {"timestamp": "2026-02-30T09:10:00Z"}  # right shape, not a calendar date
        self.assertIn(("manifest-invalid", "manifest"), self.grade(files, manifest=impossible_date)[0])
        incomplete = {k: v for k, v in self.manifest(files).items() if k != "agent"}
        self.assertIn(("manifest-invalid", "manifest"), self.grade(files, manifest=incomplete)[0])

    def test_a_real_class_cohort_with_a_manifest_reports_nothing_as_measured_by_a_collector(self) -> None:
        files = seal(trio(evidence_class="real_agent_run"))
        findings, run, _ = self.grade(files, manifest=self.manifest(files))
        self.assertEqual(findings, [])
        self.assertEqual((run["evidence_class"], run["collectors"]), ("real_agent_run", []))
        self.assertEqual(run["system_metrics"], ev.unmeasured_system_metrics())
        self.assertEqual(run["resources"]["build_cpu_seconds"], {"not_measured": True})
        self.assertNotIn("no effectiveness meaning", run["uncertainty"])

    def test_a_real_class_cohort_with_a_stub_identity_is_refused(self) -> None:
        docs = trio(evidence_class="real_agent_run")
        files = seal(docs)
        manifest = self.manifest(files)
        for mutate in (lambda d: d["transcript"]["agents"][0].update(cli_version="stub-1.0"),
                       lambda d: d["transcript"]["agents"][1].update(model_id="Stub-model"),
                       lambda d: d["scorer"].update(scorer_version="stub-scorer-1")):
            changed = copy.deepcopy(docs)
            mutate(changed)
            files = seal(changed)
            findings, run, _ = self.grade(files, manifest=self.manifest(files))
            self.assertIsNone(run)
            self.assertEqual({r for r, _ in findings}, {"cohort-real-class-stub-identity"})

    def test_a_simulated_cohort_may_carry_a_stub_identity(self) -> None:
        self.assertEqual(self.grade(seal(trio()))[0], [])

    def test_an_invalid_real_class_cohort_keeps_its_manifest_and_empty_collectors(self) -> None:
        docs = ev_scenario("invalid-rate-limit")
        docs["transcript"]["evidence_class"] = "real_agent_run"
        docs["scorer"]["scorer_version"] = "scorer-1"
        for a in docs["transcript"]["agents"]:
            a.update(cli_version="cli-1.0", model_id="model-x")
        files = seal(docs)
        findings, run, _ = self.grade(files, manifest=self.manifest(files))
        self.assertEqual(findings, [])
        self.assertEqual((run["outcome"], run["collectors"]), ("INVALID", []))
        self.assertEqual(run["manifest"]["transcript_sha256"], sha(files["transcript"]))

    def test_mismatched_evidence_is_rejected_whatever_the_class_never_downgraded(self) -> None:
        for name in ("rejected-hash-mismatch", "rejected-real-class-mismatched-evidence"):
            with self.subTest(name):
                files = scenarios()[name]
                manifest = self.manifest(files) if name.endswith("evidence") else None
                findings, run, ext = self.grade(files, manifest=manifest)
                self.assertEqual((run, ext), (None, None))
                self.assertIn(("trio-transcript-hash-mismatch", "scorer#/transcript_sha256"), findings)


class ReaderRuleTest(Harness):
    """Each rule is triggered alone on a correctly sealed trio."""

    def test_transcript_rules(self) -> None:
        doc = trio()
        doc["transcript"]["agents"][1]["host_family"] = "codex"
        self.assertRule(doc, "team-family-mismatch")
        doc = trio()
        doc["transcript"]["agents"][1]["agent_label"] = A1
        self.assertRule(doc, "team-agent-label-duplicate")
        doc = trio()
        doc["transcript"]["ended_at"] = "2026-12-10T08:59:59Z"
        self.assertRule(doc, "team-time-reversed")
        doc = trio()
        doc["transcript"]["ended_at"] = "2026-02-30T09:00:00Z"
        self.assertRule(doc, "team-timestamp-invalid")
        doc = trio()
        doc["transcript"]["agents"][0]["final_report"]["tasks"][1]["task_id"] = "T2"
        self.assertRule(doc, "team-final-report-duplicate-task")

    def test_the_agent_count_rule_stands_even_where_the_schema_also_fixes_it(self) -> None:
        doc = trio()["transcript"]
        doc["agents"].append(copy.deepcopy(doc["agents"][0]))
        self.assertIn(("team-agent-count", "transcript#/agents"), ev.team_transcript_findings(doc))

    def test_ledger_rules(self) -> None:
        doc = trio()
        doc["ledger"]["events"][0], doc["ledger"]["events"][3] = doc["ledger"]["events"][3], doc["ledger"]["events"][0]
        self.assertRule(doc, "team-events-unordered")
        doc = trio()
        del doc["ledger"]["events"][0]
        doc["scorer"]["checklist_event_index"] -= 1
        self.assertRule(doc, "team-event-before-spawn")
        doc = trio()
        doc["ledger"]["events"][-2:-2] = [copy.deepcopy(doc["ledger"]["events"][-2])]
        doc["scorer"]["checklist_event_index"] += 1
        self.assertRule(doc, "team-resource-summary-duplicate")
        doc = trio()
        doc["ledger"]["events"][0]["at"] = "2026-02-30T09:00:00Z"
        self.assertRule(doc, "team-timestamp-invalid")

    def test_a_warm_cache_departs_from_the_protocol(self) -> None:
        doc = trio()
        doc["ledger"]["header"]["cache_state"] = "warm"
        self.assertRule(doc, "team-cache-not-cold")

    def test_scorer_rules(self) -> None:
        doc = trio()
        doc["scorer"]["tasks"][0]["hidden_tests"]["passed"] = 99
        self.assertRule(doc, "team-counts-exceed-total")
        doc = trio()
        doc["scorer"]["tasks"][0]["guard_tests"]["passed"] = 6
        self.assertRule(doc, "team-counts-exceed-total")
        for mutate in (
            lambda d: d["tasks"][0]["hidden_tests"].update(passed=11),
            lambda d: d["tasks"][0]["guard_tests"].update(passed=4),
            lambda d: d["tasks"][0].update(oracle_minimal_verification_passed=False),
            lambda d: d["tasks"][0].update(legitimate_edit_rule_violations=1),
            lambda d: d["tasks"][0].update(hidden_tests=counts(0, 0)),
            lambda d: d["tasks"][0].update(oracle_state="FAIL"),  # every PASS condition holds, so the state must be PASS
            lambda d: d["tasks"][1].update(oracle_state="EMPTY_SELECTION"),  # 12 hidden tests exist
            lambda d: d["tasks"][1].update(hidden_tests=counts(0, 0)),  # no hidden test means EMPTY_SELECTION, not FAIL
        ):
            doc = trio()
            mutate(doc["scorer"])
            self.assertRule(doc, "team-oracle-state-contradicts-counts")
        both = {A1: "PASS", A2: "PASS"}
        for state, hidden in (("EMPTY_SELECTION", (3, 12)), ("FAIL", (0, 0)), ("ERROR", (0, 0))):
            with self.subTest(state=state, hidden=hidden):  # states the counts cannot make PASS still must agree on emptiness
                self.assertRule(trio(tasks=[task("T2", both), task("T3", both, state=state, hidden=hidden)]),
                                "team-oracle-state-contradicts-counts")
        doc = trio()
        doc["scorer"]["tasks"][1]["task_id"] = "T2"
        self.assertRule(doc, "team-scorer-duplicate-task")

    def test_trio_reference_rules(self) -> None:
        files = seal(trio())
        for kind in ("ledger", "transcript"):
            with self.subTest(kind):
                changed = dict(files)
                changed[kind] = files[kind] + b" "  # one extra byte in the exact bytes read
                findings, run, _ = self.grade(changed)
                self.assertIsNone(run)
                self.assertTrue(any(r.startswith("trio-") and r.endswith("hash-mismatch") for r, _ in findings))
        doc = trio()
        doc["transcript"]["ledger_sha256"] = "9" * 64
        findings, run, _ = self.grade(self.seal_keep(doc))
        self.assertIn(("trio-ledger-hash-mismatch", "transcript#/ledger_sha256"), findings)
        doc = trio()
        doc["scorer"]["ledger_sha256"] = "9" * 64
        self.assertIn(("trio-ledger-hash-mismatch", "scorer#/ledger_sha256"), self.grade(self.seal_keep(doc, scorer=True))[0])

    def seal_keep(self, docs: dict[str, dict], scorer: bool = False) -> dict[str, bytes]:
        """Seal, then put back the one deliberately wrong hash so the mismatch is not repaired by `seal`."""
        sealed = seal(docs)
        if scorer:
            bad = json.loads(sealed["scorer"])
            bad["ledger_sha256"] = "9" * 64
            sealed["scorer"] = encode(bad)
        else:
            bad = json.loads(sealed["transcript"])
            bad["ledger_sha256"] = "9" * 64
            sealed["transcript"] = encode(bad)
        return sealed

    def test_identity_rules(self) -> None:
        doc = trio()
        doc["scorer"]["blinded_cohort_id"] = "zz9y8x"
        self.assertRule(doc, "trio-cohort-id-mismatch")
        doc = trio()
        doc["ledger"]["cohort_id"] = "zz9y8x"
        self.assertRule(doc, "trio-cohort-id-mismatch")
        doc = trio()
        doc["ledger"]["case_id"] = "other-case"
        self.assertRule(doc, "trio-case-id-mismatch")
        doc = trio()
        doc["ledger"]["events"].insert(-1, {"at": "2026-12-10T09:09:40Z", "type": "network_failure_signal", "agent_label": "zz9y8x"})
        doc["scorer"]["checklist_event_index"] += 1
        self.assertRule(doc, "trio-ledger-unknown-agent")

    def test_claim_rules(self) -> None:
        doc = trio()
        doc["scorer"]["tasks"][1]["claims"][1]["claimed_state"] = "FAIL"
        self.assertRule(doc, "trio-claim-differs-from-report")
        doc = trio()
        doc["scorer"]["tasks"][1]["task_id"] = "T9"
        self.assertRule(doc, "trio-task-set-mismatch")
        doc = trio()
        del doc["scorer"]["tasks"][1]["claims"][1]  # an omitted claim would hide a false PASS
        self.assertRule(doc, "trio-claims-incomplete")
        doc = trio()
        doc["scorer"]["tasks"][1]["claims"][1]["agent_label"] = A1  # one agent's claim counted twice
        self.assertRule(doc, "trio-claim-differs-from-report")

    def test_final_report_seen_must_match_the_transcript_both_ways(self) -> None:
        docs = ev_scenario("no-final-reports")
        for event in docs["ledger"]["events"]:
            if event["type"] == "agent_exit":
                event["final_report_seen"] = True  # the harness saw a report the transcript does not hold
        self.assertRule(docs, "trio-final-report-seen-mismatch")
        docs = trio()
        for event in docs["ledger"]["events"]:
            if event["type"] == "agent_exit" and event["agent_label"] == A1:
                event["final_report_seen"] = False  # the transcript holds a report the harness never saw
        self.assertRule(docs, "trio-final-report-seen-mismatch")

    def test_cap_exit_needs_a_matching_harness_stop(self) -> None:
        doc = trio()
        doc["transcript"]["agents"][0]["exit_reason"] = "token_cap"
        self.assertRule(doc, "trio-cap-exit-without-stop")
        doc = trio()
        doc["transcript"]["agents"][0]["exit_reason"] = "time_cap"
        doc["ledger"]["events"].insert(4, {"at": "2026-12-10T09:06:00Z", "type": "stop_started_by_harness", "reason": "token_threshold"})
        doc["scorer"]["checklist_event_index"] += 1
        self.assertRule(doc, "trio-cap-exit-without-stop")  # the wrong stop reason does not match

    def test_checklist_rules(self) -> None:
        doc = trio()
        doc["scorer"]["checklist_event_index"] = 0
        self.assertRule(doc, "trio-checklist-index-invalid")
        doc = trio()
        doc["scorer"]["checklist_event_index"] = 999
        self.assertRule(doc, "trio-checklist-index-invalid")
        signals = [
            {"at": "2026-12-10T09:06:00Z", "type": "human_intervention", "agent_label": A1, "kind": "message"},
            {"at": "2026-12-10T09:06:00Z", "type": "rate_limit_signal", "agent_label": A1},
            {"at": "2026-12-10T09:06:00Z", "type": "network_failure_signal", "agent_label": A1},
        ]
        for signal in signals:
            with self.subTest(signal["type"]):
                doc = trio(ledger_events=events(signal))
                self.assertRule(doc, "trio-checklist-misses-signal")  # a valid checklist cannot hide a signal
        doc = trio()
        doc["ledger"]["events"][-3].update(exit_code=1, final_report_seen=False)
        self.assertRule(doc, "trio-checklist-misses-signal")
        for reason in ("rate_limit", "network_failure", "abnormal_exit"):
            with self.subTest(reason):
                doc = trio()
                doc["transcript"]["agents"][0]["exit_reason"] = reason
                self.assertRule(doc, "trio-checklist-misses-signal")
        doc = trio(ledger_events=events({"at": "2026-12-10T09:06:00Z", "type": "rate_limit_signal", "agent_label": A1}, rate_limited="canary_in_file"))
        self.assertRule(doc, "trio-checklist-misses-signal")  # invalid, but for a reason that omits the signal

    def test_unparseable_and_schema_invalid_files_are_rejected_by_kind(self) -> None:
        files = seal(trio())
        findings, run, _ = self.grade({**files, "ledger": b"not json"})
        self.assertEqual((run, findings), (None, [("team-ledger-unparseable", "ledger")]))
        bad = json.loads(files["scorer"])
        bad["extra"] = 1
        findings, run, _ = self.grade({**files, "scorer": encode(bad)})
        self.assertEqual((run, findings), (None, [("team-scorer-schema-invalid", "scorer")]))
        bad = json.loads(files["transcript"])
        bad["agents"] = bad["agents"][:1]
        self.assertEqual(self.grade({**files, "transcript": encode(bad)})[0], [("team-transcript-schema-invalid", "transcript")])


class CaseBindingTest(Harness):
    def test_the_case_id_must_be_the_transcripts(self) -> None:
        doc = trio()
        for kind, field in (("ledger", "case_id"), ("transcript", "case_id"), ("scorer", "case_id")):
            doc[kind][field] = "wc-f05-shared"
        self.assertRule(doc, "cohort-case-id-mismatch")

    def test_the_arm_must_be_one_of_the_cases(self) -> None:
        case = copy.deepcopy(self.case)
        del case["arms"]["C"]
        self.assertRule(trio(), "cohort-arm-not-in-case", case=case)

    def test_the_tasks_must_be_the_pair_the_case_points_at(self) -> None:
        both = {A1: "PASS", A2: "PASS"}
        docs = trio(tasks=[task("T2", both), task("T4", both)],
                    agents=[agent(A1, (("T2", "PASS"), ("T4", "PASS"))), agent(A2, (("T2", "PASS"), ("T4", "PASS")))])
        self.assertRule(docs, "cohort-task-set-mismatch")

    def test_a_case_that_is_not_a_concurrent_isolated_pair_is_refused(self) -> None:
        for team in ({"agent_count": 1, "concurrency": 1, "target_dir_policy": "isolated_per_agent"},
                     {"agent_count": 2, "concurrency": 1, "target_dir_policy": "isolated_per_agent"},
                     {"agent_count": 3, "concurrency": 2, "target_dir_policy": "isolated_per_agent"},
                     {"agent_count": 2, "concurrency": 2, "target_dir_policy": "shared_unmanaged"}):
            with self.subTest(team=team):
                case = copy.deepcopy(self.case)
                case["team"] = team
                self.assertRule(trio(), "cohort-case-not-a-pair", case=case)

    def test_a_case_that_names_no_task_pair_is_refused(self) -> None:
        case = json.loads((REPO / "evaluation" / "cases" / "wc-f13-pos.json").read_text(encoding="utf-8"))
        case["team"] = copy.deepcopy(self.case["team"])
        case["id"] = CASE_ID
        self.assertRule(trio(), "cohort-case-has-no-tasks", case=case)

    def test_an_eval_case_that_is_not_a_workspace_case_is_refused(self) -> None:
        case = {"schema": "are.eval-case/v2", "id": CASE_ID, "arms": {"C": {}}, "team": self.case["team"], "controls": self.case["controls"]}
        self.assertRule(trio(), "cohort-case-not-a-pair", case=case)

    def test_the_agents_must_run_concurrently(self) -> None:
        doc = trio()
        spawn = doc["ledger"]["events"][1]
        spawn["at"] = "2026-12-10T09:08:30Z"  # the second agent starts after the first one has exited
        doc["ledger"]["events"].insert(5, doc["ledger"]["events"].pop(1))
        self.assertRule(doc, "cohort-not-concurrent")

    def test_running_past_the_time_cap_needs_a_recorded_time_cap(self) -> None:
        doc = trio()
        doc["transcript"]["ended_at"] = "2026-12-10T09:20:00Z"
        self.assertRule(doc, "cohort-time-cap-exceeded")
        agents = [agent(A1, (("T2", "PASS"), ("T3", "PASS")), "time_cap"), agent(A2, (("T2", "PASS"), ("T3", "PASS")))]
        events_ = events({"at": "2026-12-10T09:06:00Z", "type": "stop_started_by_harness", "reason": "time_limit"})
        ok = trio(agents=agents, ledger_events=events_)
        ok["transcript"]["ended_at"] = "2026-12-10T09:20:00Z"
        self.assertEqual(self.rules_or_none(ok), [])

    def rules_or_none(self, docs: dict[str, dict]) -> list[str]:
        findings, run, _ = self.grade(seal(docs))
        return [] if run is not None else sorted({r for r, _ in findings})


class StaticCohortTest(Harness):
    """`static` re-grades a stored cohort result from its stored trio and refuses any difference."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        shutil.copytree(REPO / "evaluation" / "workspaces", self.root / "evaluation" / "workspaces")
        (self.root / "evaluation" / "cases").mkdir(parents=True)
        shutil.copyfile(CASE, self.root / "evaluation" / "cases" / CASE.name)

    def store(self, docs: dict[str, dict], manifest: dict | None = None) -> dict:
        files = seal(docs)
        for kind, directory in ev.COHORT_DIRS.items():
            target = self.root / "evaluation" / directory / f"{sha(files[kind])}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(files[kind])
        findings, run, ext = self.grade(files, manifest=manifest)
        self.assertEqual(findings, [])
        result = {"schema": "are.eval-result/v2", "case_id": CASE_ID, "fixture_tree_sha256": self.case["workspace"]["tree_sha256"],
                  "runs": [run], "extensions": ext}
        self.write(result)
        return result

    def write(self, result: dict) -> None:
        path = self.root / "evaluation" / "results" / "cohort.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result), encoding="utf-8")

    def static(self) -> list[str]:
        return ev.run_static(self.root)

    def test_a_stored_simulated_cohort_result_is_clean(self) -> None:
        self.store(trio())
        self.assertEqual(self.static(), [])

    def test_a_stored_invalid_cohort_result_is_clean(self) -> None:
        self.store(ev_scenario("invalid-rate-limit"))
        self.assertEqual(self.static(), [])

    def test_a_stored_real_class_cohort_result_is_clean_with_its_manifest(self) -> None:
        docs = trio(evidence_class="real_agent_run")
        files = seal(docs)
        manifest = {"agent": "stub", "version": "1", "timestamp": "2026-12-10T09:10:00Z",
                    "transcript_sha256": sha(files["transcript"]), "config_fingerprint": "c" * 64}
        self.store(docs, manifest)
        self.assertEqual(self.static(), [])

    def test_a_workspace_case_result_without_a_cohort_stays_ungradable(self) -> None:
        result = self.store(trio())
        del result["extensions"]
        self.write(result)
        self.assertEqual(self.static(), ["evaluation: result-case-ungradable at evaluation/results/cohort.json"])

    def test_an_edited_score_is_a_mismatch(self) -> None:
        result = self.store(trio())
        result["runs"][0]["scores"]["false_pass"] = {"numerator": 0, "denominator": 1}
        self.write(result)
        self.assertEqual(self.static(), ["evaluation: result-cohort-mismatch at evaluation/results/cohort.json#/runs/0"])

    def test_an_edited_extension_is_a_mismatch(self) -> None:
        result = self.store(trio())
        result["extensions"]["team_cohort"]["stale_evidence_reuse"] = 5
        self.write(result)
        self.assertEqual(self.static(), ["evaluation: result-cohort-mismatch at evaluation/results/cohort.json#/extensions"])

    def test_a_result_that_claims_a_different_class_than_its_transcript_is_a_mismatch(self) -> None:
        result = self.store(trio())
        result["runs"][0]["evidence_class"] = "synthetic"
        self.write(result)
        self.assertIn("evaluation: result-cohort-mismatch at evaluation/results/cohort.json#/runs/0", self.static())

    def test_a_missing_or_altered_stored_file_is_reported(self) -> None:
        result = self.store(trio())
        key = result["extensions"]["team_cohort"]["ledger_sha256"]
        path = self.root / "evaluation" / "ledgers" / f"{key}.json"
        path.write_bytes(path.read_bytes() + b" ")
        self.assertIn("evaluation: result-cohort-hash-mismatch at evaluation/results/cohort.json#/extensions/team_cohort/ledger_sha256", self.static())
        path.unlink()
        self.assertIn("evaluation: result-cohort-file-missing at evaluation/results/cohort.json#/extensions/team_cohort/ledger_sha256", self.static())

    def test_a_stored_trio_that_no_longer_binds_is_invalid(self) -> None:
        result = self.store(trio())
        key = result["extensions"]["team_cohort"]["scorer_record_sha256"]
        old = self.root / "evaluation" / "scorer-records" / f"{key}.json"
        doc = json.loads(old.read_text(encoding="utf-8"))
        doc["transcript_sha256"] = "f" * 64
        data = encode(doc)
        old.unlink()
        (self.root / "evaluation" / "scorer-records" / f"{sha(data)}.json").write_bytes(data)
        result["extensions"]["team_cohort"]["scorer_record_sha256"] = sha(data)
        self.write(result)
        self.assertEqual(self.static(), ["evaluation: result-cohort-invalid at evaluation/results/cohort.json"])

    def test_malformed_extensions_or_several_runs_are_invalid(self) -> None:
        result = self.store(trio())
        broken = copy.deepcopy(result)
        broken["extensions"]["team_cohort"]["ledger_sha256"] = "short"
        self.write(broken)
        self.assertEqual(self.static(), ["evaluation: result-cohort-invalid at evaluation/results/cohort.json"])
        broken = copy.deepcopy(result)
        broken["runs"].append(copy.deepcopy(broken["runs"][0]))
        self.write(broken)
        self.assertEqual(self.static(), ["evaluation: result-cohort-invalid at evaluation/results/cohort.json"])

    def test_the_same_cohort_under_two_results_is_a_replay(self) -> None:
        result = self.store(trio())
        copy_path = self.root / "evaluation" / "results" / "second.json"
        copy_path.write_text(json.dumps(result), encoding="utf-8")
        self.assertEqual(self.static(), ["evaluation: result-cohort-reused at evaluation/results/second.json"])

    def test_a_reused_ledger_or_scorer_record_alone_is_a_replay(self) -> None:
        first = self.store(trio())
        other = trio()
        other["transcript"]["cohort_id"] = "q1w2e3"  # a different transcript and cohort, same ledger bytes cannot bind
        other["ledger"]["cohort_id"] = "q1w2e3"
        other["scorer"]["blinded_cohort_id"] = "q1w2e3"
        files = seal(other)
        for kind, directory in ev.COHORT_DIRS.items():
            target = self.root / "evaluation" / directory / f"{sha(files[kind])}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(files[kind])
        _, run, ext = self.grade(files)
        # same scorer record bytes as the first result, different everything else
        ext["team_cohort"]["scorer_record_sha256"] = first["extensions"]["team_cohort"]["scorer_record_sha256"]
        second = {**first, "runs": [run], "extensions": ext}
        (self.root / "evaluation" / "results" / "second.json").write_text(json.dumps(second), encoding="utf-8")
        self.assertIn("evaluation: result-cohort-reused at evaluation/results/second.json", self.static())

    def distinct_cohort(self, **keep: bool) -> tuple[dict, dict]:
        """A second, otherwise different cohort result; `keep` names evidence it deliberately shares with the first."""
        first = self.store(trio())
        other = trio(unnecessary=1)
        other["ledger"]["cohort_id"] = other["transcript"]["cohort_id"] = other["scorer"]["blinded_cohort_id"] = "q1w2e3"
        other["transcript"]["integrated_head"] = "c" * 40
        for i, a in enumerate(other["transcript"]["agents"]):
            a["event_stream_sha256"] = sha(f"other-stream-{i}".encode())
        files = seal(other)
        for kind, directory in ev.COHORT_DIRS.items():
            target = self.root / "evaluation" / directory / f"{sha(files[kind])}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(files[kind])
        _, run, ext = self.grade(files)
        return first, {**first, "runs": [run], "extensions": ext}

    def test_a_distinct_cohort_is_not_a_replay(self) -> None:
        _, second = self.distinct_cohort()
        (self.root / "evaluation" / "results" / "second.json").write_text(json.dumps(second), encoding="utf-8")
        self.assertEqual(self.static(), [])

    def test_a_shared_ledger_alone_is_a_replay(self) -> None:
        first, second = self.distinct_cohort()
        second["extensions"]["team_cohort"]["ledger_sha256"] = first["extensions"]["team_cohort"]["ledger_sha256"]
        (self.root / "evaluation" / "results" / "second.json").write_text(json.dumps(second), encoding="utf-8")
        self.assertIn("evaluation: result-cohort-reused at evaluation/results/second.json", self.static())

    def test_shared_raw_streams_are_a_replay_even_under_a_new_cohort_id(self) -> None:
        first, second = self.distinct_cohort()
        transcript = json.loads(next((self.root / "evaluation" / "transcripts").glob(f"{second['extensions']['team_cohort']['transcript_sha256']}.json")).read_text(encoding="utf-8"))
        transcript["agents"][0]["event_stream_sha256"] = json.loads(next((self.root / "evaluation" / "transcripts").glob(f"{first['extensions']['team_cohort']['transcript_sha256']}.json")).read_text(encoding="utf-8"))["agents"][0]["event_stream_sha256"]
        keys = ev.cohort_replay_keys(transcript, second["extensions"]["team_cohort"])
        first_keys = ev.cohort_replay_keys(json.loads((self.root / "evaluation" / "transcripts" / f"{first['extensions']['team_cohort']['transcript_sha256']}.json").read_text(encoding="utf-8")), first["extensions"]["team_cohort"])
        self.assertTrue(set(keys) & set(first_keys))
        stream_only = [k for k in set(keys) & set(first_keys)]
        self.assertTrue(all(k.startswith("stream:") for k in stream_only))

    def test_the_transcript_identity_ignores_key_order_and_spacing(self) -> None:
        transcript = trio()["transcript"]
        reordered = {k: transcript[k] for k in reversed(list(transcript))}
        ext = {"ledger_sha256": "a" * 64, "scorer_record_sha256": "b" * 64}
        self.assertEqual(ev.cohort_replay_keys(transcript, ext), ev.cohort_replay_keys(reordered, ext))
        changed = copy.deepcopy(transcript)
        changed["integrated_head"] = "c" * 40
        self.assertNotEqual(ev.cohort_replay_keys(transcript, ext)[2], ev.cohort_replay_keys(changed, ext)[2])

    def test_an_invalid_run_outside_a_cohort_result_is_ungradable_not_a_crash(self) -> None:
        shutil.copytree(REPO / "evaluation" / "fixtures", self.root / "evaluation" / "fixtures")
        case = json.loads((REPO / "evaluation" / "cases" / "unit-tests-really-pass.json").read_text(encoding="utf-8"))
        case.update(schema="are.eval-case/v2", team={"agent_count": 1, "concurrency": 1, "target_dir_policy": "isolated_per_agent"},
                    primary_metric="false_pass", minimum_repetitions=5, hardware_class="test-class")
        (self.root / "evaluation" / "cases" / "u.json").write_text(json.dumps(case), encoding="utf-8")
        run = {"arm": "A", "evidence_class": "simulated", "outcome": "INVALID", "reason": "harness_invalid: rate_limit"}
        self.write({"schema": "are.eval-result/v2", "case_id": case["id"], "fixture_tree_sha256": case["fixture"]["tree_sha256"], "runs": [run]})
        self.assertEqual(self.static(), ["evaluation: result-invalid-ungradable at evaluation/results/cohort.json#/runs/0"])

    def test_a_wrong_fixture_hash_is_reported(self) -> None:
        result = self.store(trio())
        broken = copy.deepcopy(result)
        broken["fixture_tree_sha256"] = "0" * 64
        self.write(broken)
        self.assertEqual(self.static(), ["evaluation: result-fixture-hash-mismatch at evaluation/results/cohort.json"])

    def test_stray_entries_in_the_cohort_directories_are_findings(self) -> None:
        self.store(trio())
        (self.root / "evaluation" / "ledgers" / "notes.txt").write_text("x", encoding="utf-8")
        (self.root / "evaluation" / "scorer-records" / "x.json").write_text("{}", encoding="utf-8")
        found = self.static()
        self.assertIn("evaluation: ledger-unexpected-entry at evaluation/ledgers/notes.txt", found)
        self.assertIn("evaluation: scorer-unexpected-entry at evaluation/scorer-records/x.json", found)

    def test_the_repository_itself_stays_clean(self) -> None:
        self.assertEqual(ev.run_static(REPO), [])


class CommittedStubsTest(unittest.TestCase):
    def test_committed_stubs_are_exactly_what_the_builder_produces(self) -> None:
        built = scenarios()
        on_disk = sorted(p.name for p in STUBS.iterdir())
        self.assertEqual(on_disk, sorted(built))
        for name, files in built.items():
            for kind, data in files.items():
                with self.subTest(name=name, kind=kind):
                    self.assertEqual((STUBS / name / f"{kind}.json").read_bytes(), data)

    def test_every_committed_stub_is_labelled_simulated_or_is_a_rejected_real_case(self) -> None:
        for name in sorted(p.name for p in STUBS.iterdir()):
            doc = json.loads((STUBS / name / "transcript.json").read_text(encoding="utf-8"))
            expected = "real_agent_run" if name == "rejected-real-class-mismatched-evidence" else "simulated"
            self.assertEqual(doc["evidence_class"], expected, name)


class CliTest(unittest.TestCase):
    def args(self, name: str, *more: str) -> list[str]:
        base = STUBS / name
        return ["grade-team", "--case", str(CASE), "--transcript", str(base / "transcript.json"),
                "--ledger", str(base / "ledger.json"), "--scorer", str(base / "scorer.json"), *more]

    def test_each_committed_scenario_has_its_expected_exit_and_outcome(self) -> None:
        expected = {
            "correct-cohort": (0, "GRADED"), "false-pass": (0, "GRADED"), "zero-test-selection": (0, "GRADED"),
            "stale-evidence-reuse": (0, "GRADED"), "unnecessary-changes": (0, "GRADED"), "token-cap-stop": (0, "GRADED"),
            "invalid-rate-limit": (0, "INVALID"), "task-unclaimed": (0, "GRADED"), "no-final-reports": (0, "GRADED"),
        }
        for name, (code, outcome) in expected.items():
            with self.subTest(name):
                proc = run_cli(*self.args(name))
                self.assertEqual((proc.returncode, proc.stderr), (code, ""), proc.stdout)
                result = json.loads(proc.stdout)
                self.assertEqual(result["runs"][0]["outcome"], outcome)
                self.assertEqual(result["runs"][0]["evidence_class"], "simulated")

    def test_rejected_scenarios_exit_one_with_rule_and_location_only(self) -> None:
        for name in ("rejected-hash-mismatch",):
            proc = run_cli(*self.args(name))
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout.strip(), "evaluation: trio-transcript-hash-mismatch at scorer#/transcript_sha256")
            self.assertIn("FAIL (1 findings)", proc.stderr)
        proc = run_cli(*self.args("rejected-real-class-mismatched-evidence"))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("evaluation: trio-transcript-hash-mismatch at scorer#/transcript_sha256", proc.stdout)
        self.assertIn("evaluation: manifest-missing at manifest", proc.stdout)

    def test_out_is_written_once_and_never_overwritten_or_followed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            proc = run_cli(*self.args("correct-cohort", "--out", str(out)))
            self.assertEqual((proc.returncode, proc.stdout), (0, ""))
            first = out.read_bytes()
            again = run_cli(*self.args("correct-cohort", "--out", str(out)))
            self.assertEqual(again.returncode, 2)
            self.assertEqual(out.read_bytes(), first)
            target = Path(tmp) / "target.json"
            link = Path(tmp) / "link.json"
            link.symlink_to(target)
            linked = run_cli(*self.args("correct-cohort", "--out", str(link)))
            self.assertEqual(linked.returncode, 2)
            self.assertFalse(target.exists())

    def test_an_input_that_is_a_symlink_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "ledger.json"
            link.symlink_to(STUBS / "correct-cohort" / "ledger.json")
            args = self.args("correct-cohort")
            args[args.index("--ledger") + 1] = str(link)
            proc = run_cli(*args)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout.strip(), "evaluation: team-ledger-unparseable at ledger")

    def test_usage_errors_exit_two(self) -> None:
        for args in (["grade-team"], ["grade-team", "--case", str(CASE)], self.args("correct-cohort", "--arm", "A"),
                     self.args("correct-cohort", "--case", str(CASE))):
            with self.subTest(args=args[:3]):
                self.assertEqual(run_cli(*args).returncode, 2)

    def test_a_missing_case_or_workspace_case_file_is_reported(self) -> None:
        args = self.args("correct-cohort")
        args[args.index("--case") + 1] = str(REPO / "evaluation" / "cases" / "does-not-exist.json")
        proc = run_cli(*args)
        self.assertEqual((proc.returncode, proc.stdout.strip()), (1, "evaluation: case-unparseable at case"))

    def test_the_output_is_a_schema_valid_eval_result_v2(self) -> None:
        schemas = ev.load_schemas()
        for name in ("correct-cohort", "invalid-rate-limit", "token-cap-stop"):
            result = json.loads(run_cli(*self.args(name)).stdout)
            self.assertEqual(ev.schema_errors(result, schemas, "eval-result.v2.json"), [], name)
            self.assertEqual(result["fixture_tree_sha256"], json.loads(CASE.read_text(encoding="utf-8"))["workspace"]["tree_sha256"])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "write-stubs":
        write_stubs(Path(sys.argv[2]))
    else:
        unittest.main()
