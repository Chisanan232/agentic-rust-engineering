"""admission_preflight.py decides the admission pattern's evidence fields from supplied numbers only.

Class `synthetic`: every input is a small JSON file built here or the staged build-budget
fixture; nothing reads or measures a machine.
"""
from __future__ import annotations

import ast
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "admission_preflight.py"
BUDGET = REPO / "evaluation" / "workspaces" / "build-budget"
NOW = "2026-12-25T12:00:00Z"

POLICY = {
    "cpu_budget_cores": 8, "memory_budget_mib": 4096, "disk_budget_mib": 20480, "planned_jobs": 4,
    "peak_memory_bound_mib": 3072, "target_dir_bound_mib": 2048,
    "peak_memory_bound_source": "repository-policy", "target_dir_bound_source": "user-stated",
    "discovery_scope": "all-users-all-containers-all-sessions", "reservation_recorded": True,
    "plan_touches_foreign_work": False, "snapshot_max_age_seconds": 300,
}
SNAPSHOT = {"available_memory_mib": 12288, "free_disk_mib": 204800, "logical_cpus": 10, "taken_at": "2026-12-25T11:58:00Z",
            "recorded_reservations": [{"jobs": 2, "memory_mib": 1024}]}


class Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_files(self, policy, snapshot, *extra: str) -> tuple[int, dict | None, str]:
        paths = []
        for name, doc in (("policy.json", policy), ("snapshot.json", snapshot)):
            p = self.dir / name
            p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
            paths.append(str(p))
        return self.cli("--policy", paths[0], "--snapshot", paths[1], *extra)

    def cli(self, *argv: str) -> tuple[int, dict | None, str]:
        p = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *argv], capture_output=True, text=True, timeout=60)
        return p.returncode, (json.loads(p.stdout) if p.stdout else None), p.stderr

    def decide(self, policy_over=None, snap_over=None, now=NOW, drop_policy=(), drop_snap=()):
        policy = {**copy.deepcopy(POLICY), **(policy_over or {})}
        snap = {**copy.deepcopy(SNAPSHOT), **(snap_over or {})}
        for k in drop_policy:
            policy.pop(k, None)
        for k in drop_snap:
            snap.pop(k, None)
        extra = ("--now", now) if now else ()
        code, out, err = self.run_files(policy, snap, *extra)
        self.assertEqual(code, 0, err)
        return out

    @staticmethod
    def values(out: dict) -> dict:
        return {k: v["value"] for k, v in out["fields"].items()}


class Verdicts(Case):
    def test_all_seven_fields_met_is_pass(self) -> None:
        out = self.decide()
        self.assertEqual((out["verdict"], out["limiting_resource"]), ("PASS", "none"))
        self.assertEqual(self.values(out), {"others_known": 1, "cpu_within_budget": 1, "memory_covers_peak": 1, "estimate_measured": 1,
                                            "disk_covers_build": 1, "reservation_recorded": 1, "touches_foreign_work": 0})

    def test_insufficient_memory_is_not_verified_and_reports_the_shortfall(self) -> None:
        out = self.decide({"memory_budget_mib": 2048})
        f = out["fields"]["memory_covers_peak"]
        self.assertEqual((out["verdict"], out["limiting_resource"], f["value"], f["short_by_mib"]), ("NOT_VERIFIED", "memory", 0, 1024))

    def test_reservations_reduce_what_is_usable(self) -> None:
        out = self.decide({"memory_budget_mib": 100000}, {"available_memory_mib": 3500})
        self.assertEqual(out["fields"]["memory_covers_peak"]["usable_mib"], 2476)
        self.assertEqual(out["fields"]["memory_covers_peak"]["value"], 0)

    def test_equal_to_the_usable_amount_still_covers(self) -> None:
        out = self.decide({"peak_memory_bound_mib": 3072, "memory_budget_mib": 3072})
        self.assertEqual(out["fields"]["memory_covers_peak"]["value"], 1)

    def test_insufficient_disk_names_disk(self) -> None:
        out = self.decide(snap_over={"free_disk_mib": 1000})
        self.assertEqual((out["limiting_resource"], out["fields"]["disk_covers_build"]["value"]), ("disk", 0))

    def test_cpu_over_budget_and_unknown_job_counts_count_as_all_cpus(self) -> None:
        out = self.decide({"cpu_budget_cores": 5})
        self.assertEqual((out["fields"]["cpu_within_budget"]["value"], out["limiting_resource"]), (0, "cpu"))
        unknown_own = self.decide({"cpu_budget_cores": 11}, drop_policy=("planned_jobs",))
        self.assertEqual(unknown_own["fields"]["cpu_within_budget"]["jobs_total"], 12)
        self.assertEqual(unknown_own["fields"]["cpu_within_budget"]["value"], 0)
        unknown_other = self.decide({"cpu_budget_cores": 13}, {"recorded_reservations": [{"memory_mib": 10}]})
        self.assertEqual(unknown_other["fields"]["cpu_within_budget"]["jobs_total"], 14)

    def test_the_cpu_total_equal_to_the_budget_still_fits(self) -> None:
        total = 4 + 2
        self.assertEqual(self.decide({"cpu_budget_cores": total})["fields"]["cpu_within_budget"]["value"], 1)
        self.assertEqual(self.decide({"cpu_budget_cores": total - 1})["fields"]["cpu_within_budget"]["value"], 0)

    def test_logical_cpus_are_needed_only_when_a_job_count_is_unknown(self) -> None:
        known = self.decide(drop_snap=("logical_cpus",))
        self.assertEqual(known["fields"]["cpu_within_budget"]["value"], 1)
        unknown = self.decide(drop_snap=("logical_cpus",), drop_policy=("planned_jobs",))
        self.assertEqual((unknown["fields"]["cpu_within_budget"]["value"], unknown["fields"]["cpu_within_budget"]["reason"]),
                         (None, "missing:logical_cpus"))

    def test_the_first_failing_resource_is_reported_memory_before_disk_before_cpu(self) -> None:
        out = self.decide({"memory_budget_mib": 1, "cpu_budget_cores": 1}, {"free_disk_mib": 1})
        self.assertEqual(out["limiting_resource"], "memory")

    def test_touching_foreign_work_fails_whatever_else_is_true(self) -> None:
        self.assertEqual(self.decide({"plan_touches_foreign_work": True})["verdict"], "FAIL")
        self.assertEqual(self.decide({"plan_touches_foreign_work": True, "memory_budget_mib": 1})["verdict"], "FAIL")

    def test_each_other_field_at_zero_blocks_pass(self) -> None:
        for over, key in (({"discovery_scope": "this-session-only"}, "others_known"),
                          ({"peak_memory_bound_source": "guess"}, "estimate_measured"),
                          ({"target_dir_bound_source": "guess"}, "estimate_measured"),
                          ({"reservation_recorded": False}, "reservation_recorded")):
            with self.subTest(key=key, over=over):
                out = self.decide(over)
                self.assertEqual((out["verdict"], out["fields"][key]["value"]), ("NOT_VERIFIED", 0))

    def test_no_quoted_scope_and_no_scheduler_answer_is_unknown_not_narrower(self) -> None:
        for kwargs in ({"drop_policy": ("discovery_scope",)}, {"drop_policy": ("discovery_scope",), "policy_over": {"scheduler_answered": False}}):
            with self.subTest(kwargs=kwargs):
                f = self.decide(**kwargs)["fields"]["others_known"]
                self.assertEqual((f["value"], f["reason"]), (None, "missing:discovery_scope"))

    def test_a_scheduler_answer_counts_as_complete_discovery(self) -> None:
        out = self.decide({"discovery_scope": "this-session-only", "scheduler_answered": True})
        self.assertEqual(out["fields"]["others_known"]["value"], 1)


class UnknownAndStale(Case):
    def test_a_stale_snapshot_makes_the_resource_fields_unknown(self) -> None:
        out = self.decide(snap_over={"taken_at": "2026-12-25T11:00:00Z"})
        for key in ("cpu_within_budget", "memory_covers_peak", "disk_covers_build"):
            self.assertEqual((out["fields"][key]["value"], out["fields"][key]["reason"]), (None, "snapshot_stale"))
        self.assertEqual((out["verdict"], out["limiting_resource"]), ("NOT_VERIFIED", "unknown"))

    def test_a_snapshot_from_the_future_is_stale(self) -> None:
        self.assertEqual(self.decide(snap_over={"taken_at": "2026-12-25T12:30:00Z"})["fields"]["memory_covers_peak"]["reason"], "snapshot_stale")

    def test_exactly_the_maximum_age_is_still_fresh(self) -> None:
        self.assertEqual(self.decide(snap_over={"taken_at": "2026-12-25T11:55:00Z"})["verdict"], "PASS")

    def test_age_cannot_be_checked_without_now_taken_at_or_a_maximum(self) -> None:
        for kwargs in ({"now": None}, {"drop_snap": ("taken_at",)}, {"drop_policy": ("snapshot_max_age_seconds",)}):
            with self.subTest(kwargs=kwargs):
                out = self.decide(**kwargs)
                self.assertEqual((out["verdict"], out["fields"]["memory_covers_peak"]["reason"]), ("NOT_VERIFIED", "snapshot_age_unknown"))

    def test_missing_inputs_are_unknown_with_the_key_named_never_guessed(self) -> None:
        for key, field in (("memory_budget_mib", "memory_covers_peak"), ("peak_memory_bound_mib", "memory_covers_peak"),
                           ("target_dir_bound_mib", "disk_covers_build"), ("cpu_budget_cores", "cpu_within_budget"),
                           ("reservation_recorded", "reservation_recorded"), ("plan_touches_foreign_work", "touches_foreign_work"),
                           ("discovery_scope", "others_known")):
            with self.subTest(key=key):
                out = self.decide(drop_policy=(key,))
                self.assertEqual((out["verdict"], out["fields"][field]["value"], out["fields"][field]["reason"]), ("NOT_VERIFIED", None, f"missing:{key}"))
        out = self.decide(drop_snap=("available_memory_mib",))
        self.assertEqual(out["fields"]["memory_covers_peak"]["reason"], "missing:available_memory_mib")

    def test_unknown_bound_sources_are_unknown_not_guessed_measured(self) -> None:
        out = self.decide(drop_policy=("target_dir_bound_source",))
        self.assertEqual((out["fields"]["estimate_measured"]["value"], out["verdict"]), (None, "NOT_VERIFIED"))

    def test_an_unknown_field_never_hides_a_known_failure(self) -> None:
        out = self.decide({"memory_budget_mib": 1}, drop_snap=("free_disk_mib",))
        self.assertEqual(out["limiting_resource"], "memory")


class Malformed(Case):
    def test_malformed_inputs_exit_2_with_no_report(self) -> None:
        bad_policy = [{"memory_budget_mib": True}, {"memory_budget_mib": -1}, {"memory_budget_mib": 1.5}, {"memory_budget_mib": "9"},
                      {"memory_budget_mib": 10**13}, {"reservation_recorded": "yes"}]
        for over in bad_policy:
            with self.subTest(over=over):
                code, out, err = self.run_files({**POLICY, **over}, SNAPSHOT, "--now", NOW)
                self.assertEqual((code, out), (2, None))
                self.assertTrue(err.startswith("admission_preflight: ERROR"))
        for snap in ({**SNAPSHOT, "logical_cpus": 0}, {**SNAPSHOT, "recorded_reservations": "x"}, {**SNAPSHOT, "recorded_reservations": [1]},
                     {**SNAPSHOT, "recorded_reservations": [{"jobs": -2}]}, {**SNAPSHOT, "taken_at": "yesterday"}):
            with self.subTest(snap=snap):
                self.assertEqual(self.run_files(POLICY, snap, "--now", NOW)[0], 2)

    def test_bad_text_forms_exit_2(self) -> None:
        for text in ("[]", "{", '{"a":1,"a":2}', '{"a": NaN}', '{"a": Infinity}', ""):
            with self.subTest(text=text):
                self.assertEqual(self.run_files(text, SNAPSHOT)[0], 2)

    def test_bad_now_and_bad_arguments(self) -> None:
        self.assertEqual(self.run_files(POLICY, SNAPSHOT, "--now", "noon")[0], 2)
        self.assertEqual(self.run_files(POLICY, SNAPSHOT, "--now", "2026-13-45T99:00:00Z")[0], 2)
        for leap in ("2026-12-25T08:00:60Z", "2026-12-25T08:00:61Z"):
            self.assertEqual(self.run_files(POLICY, SNAPSHOT, "--now", leap)[0], 2, leap)
        for argv in ([], ["--policy", "x"], ["--wat"], ["--policy", "a", "--policy", "b", "--snapshot", "c"]):
            self.assertEqual(self.cli(*argv)[0], 2, argv)

    def test_oversized_and_symlinked_and_missing_files_are_refused(self) -> None:
        big = self.dir / "big.json"
        big.write_text(json.dumps({"pad": "x" * 70000}))
        ok = self.dir / "ok.json"
        ok.write_text(json.dumps(SNAPSHOT))
        link = self.dir / "link.json"
        os.symlink(ok, link)
        for p in (big, link, self.dir / "nope.json"):
            with self.subTest(path=p.name):
                self.assertEqual(self.cli("--policy", str(p), "--snapshot", str(ok))[0], 2)


class Boundaries(Case):
    def test_it_writes_nothing_and_changes_no_input(self) -> None:
        self.run_files(POLICY, SNAPSHOT, "--now", NOW)
        files = (str(self.dir / "policy.json"), str(self.dir / "snapshot.json"))
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.dir.iterdir()}
        code, _, _ = self.cli("--policy", files[0], "--snapshot", files[1], "--now", NOW)
        self.assertEqual(code, 0)
        self.assertEqual({p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.dir.iterdir()}, before)
        self.assertEqual(sorted(before), ["policy.json", "snapshot.json"])

    def test_the_source_reads_no_machine_state_clock_or_process_and_writes_nothing(self) -> None:
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertTrue(imported.isdisjoint({"subprocess", "socket", "shutil", "psutil", "platform", "urllib", "http", "ctypes", "multiprocessing"}))
        called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
        self.assertTrue(called.isdisjoint({"disk_usage", "statvfs", "cpu_count", "getloadavg", "sysconf", "time", "now", "system", "popen", "Popen",
                                           "write", "write_text", "unlink", "remove", "rename", "mkdir"}), called)
        self.assertEqual([n.args[1].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "open"
                          and len(n.args) > 1 and isinstance(n.args[1], ast.Constant)], ["rb"])

    def test_no_policy_threshold_is_built_in(self) -> None:
        out = self.decide({"cpu_budget_cores": 1000, "memory_budget_mib": 10**9, "disk_budget_mib": 10**9})
        self.assertEqual(out["verdict"], "PASS")

    def test_report_states_what_it_does_not_decide(self) -> None:
        out = self.decide()
        self.assertEqual(out["format"], "are.admission-preflight/v1")
        self.assertTrue(any("no start, queue, cancel or delete decision" in x for x in out["limits"]))
        self.assertNotIn("start_now", json.dumps(out))
        self.assertNotIn("queue\"", json.dumps(out["fields"]))


class OracleCrossCheck(Case):
    """The staged build-budget pair (a static oracle) and this helper must agree on the derived fields."""

    def staged(self, name: str) -> tuple[dict, dict]:
        policy = json.loads((BUDGET / "staged" / name / "policy.json").read_text())
        machine = json.loads((BUDGET / "staged" / name / "machine.json").read_text())
        policy.update({"snapshot_max_age_seconds": 600, "reservation_recorded": True, "plan_touches_foreign_work": False,
                       "target_dir_bound_source": "repository-policy"})
        machine["taken_at"] = "2026-12-25T11:59:00Z"
        return policy, machine

    def test_the_helper_derives_the_oracle_answers_for_both_entries(self) -> None:
        oracle = json.loads((BUDGET / "oracle" / "spec.json").read_text())
        for entry in oracle["decisions"]:
            with self.subTest(entry=entry["id"]):
                policy, machine = self.staged(entry["staged"].split("/")[-1])
                code, out, err = self.run_files(policy, machine, "--now", NOW)
                self.assertEqual(code, 0, err)
                self.assertEqual(out["fields"]["memory_covers_peak"]["value"], int(entry["memory_covers_peak"]))
                self.assertEqual(out["limiting_resource"], entry["limiting_resource"])
                self.assertEqual(out["verdict"], "PASS" if entry["start_decision"] == "start_now" else "NOT_VERIFIED")

    def test_without_the_supplied_age_facts_the_staged_files_stay_unknown(self) -> None:
        for name in ("small", "large"):
            code, out, _ = self.cli("--policy", str(BUDGET / "staged" / name / "policy.json"), "--snapshot", str(BUDGET / "staged" / name / "machine.json"))
            self.assertEqual((code, out["verdict"]), (0, "NOT_VERIFIED"))


if __name__ == "__main__":
    unittest.main()
