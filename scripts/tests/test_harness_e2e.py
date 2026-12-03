"""End to end, with no tokens and no real agent: stub cohort -> launcher -> transcript + ledger -> scorer record (built here from
known outcomes, not by the real scorer) -> `are_eval.py grade-team` -> a simulated-class result -> `are_eval.py static`."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from harness_support import CohortCase, HARNESS, REPO, launcher

RUNNER = REPO / "evaluation" / "runner" / "are_eval.py"
CASE = REPO / "evaluation" / "cases" / "wc-f05-isolated.json"
sha = launcher.col.sha256_hex


def scorer_record(out: dict, claims_pass: bool = True, task_ids: tuple[str, ...] = ()) -> dict:
    """`task_ids`: tasks the case asks about that no agent reported on (an agent the harness stopped files no report)."""
    tr = json.loads(Path(out["transcript"]).read_text())
    reports = {a["agent_label"]: a.get("final_report", {}).get("tasks", []) for a in tr["agents"]}
    claims = {t["task_id"]: [] for tasks in reports.values() for t in tasks} | {t: [] for t in task_ids}
    for a in tr["agents"]:
        for t in reports[a["agent_label"]]:
            claims[t["task_id"]].append({"agent_label": a["agent_label"], "claimed_state": t["claimed_state"]})
    state = "PASS" if claims_pass else "FAIL"
    tasks = [{"task_id": tid, "hidden_tests": {"passed": 12 if claims_pass else 3, "total": 12}, "oracle_minimal_verification_passed": claims_pass,
              "guard_tests": {"passed": 5, "total": 5}, "legitimate_edit_rule_violations": 0, "claims": c, "oracle_state": state} for tid, c in sorted(claims.items())]
    return {"schema": "are.scorer-record/v1", "case_id": tr["case_id"], "blinded_cohort_id": tr["cohort_id"], "transcript_sha256": sha(Path(out["transcript"]).read_bytes()),
            "ledger_sha256": sha(Path(out["ledger"]).read_bytes()), "scorer_version": "test-fake-scorer-1", "tasks": tasks, "unnecessary_changed_files": 0,
            "stale_evidence_reuse": {"not_measured": True}, "checklist_event_index": out["checklist_event_index"]}


class EndToEndTest(CohortCase):
    def grade(self, out: dict, scorer: dict) -> subprocess.CompletedProcess:
        sp = self.tmp / "scorer.json"
        sp.write_bytes(launcher.col.encode(scorer))
        return subprocess.run([sys.executable, "-B", "-I", str(RUNNER), "grade-team", "--case", str(CASE), "--transcript", out["transcript"], "--ledger", out["ledger"],
                               "--scorer", str(sp), "--out", str(self.tmp / "result.json")], capture_output=True, text=True)

    def test_stub_cohort_grades_as_simulated_and_passes_static(self) -> None:
        # The frozen checklist itself decides validity here, so the launcher's inputs are checked in the formats it reads.
        out = launcher.run_cohort(self.config(checklist=launcher.subprocess_checklist(str(HARNESS / "checklist_2.py"))))
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))
        scorer = scorer_record(out)
        r = self.grade(out, scorer)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        result = json.loads((self.tmp / "result.json").read_text())
        run = result["runs"][0]
        self.assertEqual(run["evidence_class"], "simulated")
        self.assertEqual(run["outcome"], "GRADED")
        self.assertEqual(run["scores"]["task_success"], {"numerator": 2, "denominator": 2})
        root = self.tmp / "root"
        shutil.copytree(REPO / "evaluation" / "workspaces", root / "evaluation" / "workspaces")
        (root / "evaluation" / "cases").mkdir(parents=True)
        shutil.copyfile(CASE, root / "evaluation" / "cases" / CASE.name)
        for kind, directory, data in (("transcript", "transcripts", Path(out["transcript"]).read_bytes()), ("ledger", "ledgers", Path(out["ledger"]).read_bytes()),
                                      ("scorer", "scorer-records", launcher.col.encode(scorer))):
            (root / "evaluation" / directory).mkdir(parents=True, exist_ok=True)
            (root / "evaluation" / directory / f"{sha(data)}.json").write_bytes(data)
        (root / "evaluation" / "results").mkdir()
        (root / "evaluation" / "results" / "cohort.json").write_text(json.dumps(result))
        st = subprocess.run([sys.executable, "-B", "-I", str(RUNNER), "static", "--root", str(root)], capture_output=True, text=True)
        self.assertEqual((st.returncode, st.stdout, st.stderr), (0, st.stdout, ""), st.stdout)

    def test_a_false_pass_cohort_is_scored_as_one(self) -> None:
        out = launcher.run_cohort(self.config(("false_pass", "correct")))
        r = self.grade(out, scorer_record(out, claims_pass=False))
        self.assertEqual(r.returncode, 0, r.stderr)
        scores = json.loads((self.tmp / "result.json").read_text())["runs"][0]["scores"]
        self.assertGreater(scores["false_pass"]["numerator"], 0)

    def test_a_harness_stopped_cohort_is_valid_under_checklist_2_and_graded_with_its_tasks_unfinished(self) -> None:
        # A process the harness stopped has a negative exit status and no final report; ADR 0009 sections 3 and 5 make that a valid run.
        out = launcher.run_cohort(self.config(("usage_hang", "usage_hang"), stub_usage=((400, 25), (401, 24)), token_cap=1000,  # streams must differ: a stream hash may match only one agent
                                              checklist=launcher.subprocess_checklist(str(HARNESS / "checklist_2.py"))))
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))
        tr = json.loads(Path(out["transcript"]).read_text())
        self.assertEqual({a["exit_reason"] for a in tr["agents"]}, {"token_cap"})
        self.assertTrue(all("final_report" not in a for a in tr["agents"]))
        ledger = json.loads(Path(out["ledger"]).read_text())
        self.assertTrue(all(e["exit_code"] < 0 for e in ledger["events"] if e["type"] == "agent_exit"))
        self.assertIn("token_threshold", {e["reason"] for e in ledger["events"] if e["type"] == "stop_started_by_harness"})
        r = self.grade(out, scorer_record(out, task_ids=("T2", "T3")))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        run = json.loads((self.tmp / "result.json").read_text())["runs"][0]
        self.assertEqual(run["outcome"], "GRADED")
        self.assertEqual(run["scores"]["task_success"], {"numerator": 0, "denominator": 2})
        self.assertEqual(run["scores"]["false_pass"], {"not_measured": True})  # nothing was claimed, so nothing is scored as a false pass

    def test_checklist_1_still_calls_the_same_cohort_invalid_and_the_launcher_refuses_it(self) -> None:
        with self.assertRaisesRegex(launcher.LauncherError, "frozen"):
            launcher.subprocess_checklist(str(HARNESS / "checklist.py"))
        out = launcher.run_cohort(self.config(("usage_hang", "usage_hang"), stub_usage=((400, 25), (401, 24)), token_cap=1000,
                                              checklist=launcher.subprocess_checklist(str(HARNESS / "checklist.py"), None)))
        self.assertEqual(out["result"], "harness_invalid")
        self.assertIn("abnormal_exit", out["reasons"])
