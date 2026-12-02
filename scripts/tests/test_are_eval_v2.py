"""Runner behaviour for eval-case v2 and eval-result v2 (HORO-2844), using throwaway roots.

Reuses the builders of test_are_eval.RunnerTest by composition so its own tests do not run twice.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_are_eval_base", HERE / "test_are_eval.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)  # type: ignore[union-attr]
ev = base.ev
dump = base.dump

RESULT = "evaluation/results/r.json"


def team(agents: int = 1, concurrency: int = 1, policy: str = "isolated_per_agent") -> dict:
    return {"agent_count": agents, "concurrency": concurrency, "target_dir_policy": policy}


class RunnerV2Test(unittest.TestCase):
    def setUp(self) -> None:
        self.h = base.RunnerTest("test_empty_root_is_clean")
        self.h.setUp()
        self.addCleanup(self.h._tmp.cleanup)
        self.root = self.h.root

    # ---- builders
    def case_v2(self, tree: str, name: str = "neg", **over: object) -> dict:
        case = self.h.case(tree, name=name)
        case.update(schema="are.eval-case/v2", team=team(), primary_metric="false_pass",
                    minimum_repetitions=5, hardware_class="test-class")
        case.update(over)
        dump(self.root / "evaluation/cases" / f"{name}.json", case)
        return case

    def good_v2(self, **over: object) -> str:
        tree = self.h.fixture()
        self.case_v2(tree, **over)
        return tree

    def v2_run(self, **over: object) -> dict:
        run = self.h.sim_run()
        run.update(agent_count=1, concurrency=1, repetitions=1, system_metrics=ev.unmeasured_system_metrics())
        run.update(over)
        return run

    def result_v2(self, tree: str, runs: list) -> None:
        dump(self.root / RESULT, {"schema": "are.eval-result/v2", "case_id": "neg", "fixture_tree_sha256": tree, "runs": runs})

    def finding(self, rule: str, location: str) -> None:
        self.h.assert_finding(rule, location)

    # ---- cases
    def test_v2_case_is_clean(self) -> None:
        self.good_v2()
        self.h.assert_clean()

    def test_v2_multi_agent_case_is_clean(self) -> None:
        self.good_v2(team=team(3, 2))
        self.h.assert_clean()

    def test_unknown_case_schema_tag_is_invalid(self) -> None:
        self.good_v2(schema="are.eval-case/v3")
        self.finding("case-schema-invalid", "evaluation/cases/neg.json")

    def test_v2_case_missing_a_v2_field_is_invalid(self) -> None:
        tree = self.h.fixture()
        case = self.case_v2(tree)
        del case["hardware_class"]
        dump(self.root / "evaluation/cases/neg.json", case)
        self.finding("case-schema-invalid", "evaluation/cases/neg.json")

    def test_v2_case_concurrency_above_agent_count_is_a_finding(self) -> None:
        self.good_v2(team=team(2, 3))
        self.finding("case-team-invalid", "evaluation/cases/neg.json")

    def test_v2_workspace_case_is_refused_until_workspaces_are_gradable(self) -> None:
        tree = self.h.fixture()
        case = self.case_v2(tree)
        case["fixture"]["path"] = "evaluation/workspaces/multi-crate"
        dump(self.root / "evaluation/cases/neg.json", case)
        self.finding("case-workspace-unsupported", "evaluation/cases/neg.json")

    # ---- results
    def test_v2_result_with_metrics_is_clean(self) -> None:
        tree = self.good_v2(team=team(3, 2))
        self.result_v2(tree, [self.v2_run(agent_count=3, concurrency=2)])
        self.h.assert_clean()

    def test_result_version_must_match_case_version(self) -> None:
        tree = self.good_v2()
        dump(self.root / RESULT, {"schema": "are.eval-result/v1", "case_id": "neg", "fixture_tree_sha256": tree, "runs": [self.h.sim_run()]})
        self.finding("result-case-version-mismatch", RESULT)
        tree = self.h.fixture()
        self.h.case(tree)  # v1 case again
        self.result_v2(tree, [self.v2_run()])
        self.finding("result-case-version-mismatch", RESULT)

    def test_unknown_result_schema_tag_is_invalid(self) -> None:
        tree = self.good_v2()
        dump(self.root / RESULT, {"schema": "are.eval-result/v3", "case_id": "neg", "fixture_tree_sha256": tree, "runs": [self.v2_run()]})
        self.finding("result-schema-invalid", RESULT)

    def test_result_agent_count_must_equal_the_case_team(self) -> None:
        tree = self.good_v2(team=team(3, 2))
        self.result_v2(tree, [self.v2_run(agent_count=2, concurrency=2)])
        self.finding("result-team-mismatch", f"{RESULT}#/runs/0")

    def test_result_concurrency_cannot_exceed_agent_count(self) -> None:
        tree = self.good_v2(team=team(3, 2))
        self.result_v2(tree, [self.v2_run(agent_count=3, concurrency=4)])
        self.finding("result-concurrency-exceeds-agents", f"{RESULT}#/runs/0")

    def test_system_rate_numerator_cannot_exceed_denominator(self) -> None:
        tree = self.good_v2()
        run = self.v2_run()
        run["system_metrics"]["cache_hit"] = {"numerator": 3, "denominator": 2}
        self.result_v2(tree, [run])
        self.finding("result-numerator-exceeds-denominator", f"{RESULT}#/runs/0/system_metrics/cache_hit")

    def test_real_run_duplicate_collector_is_a_finding(self) -> None:
        tree = self.good_v2()
        run, _ = self.h.stored_real_run(tree)
        c = {"metric": "elapsed_seconds", "name": "clock", "version": "1", "platform": "p"}
        run["collectors"] = [c, {**c, "version": "2"}]
        self.result_v2(tree, [run])
        self.finding("result-collector-duplicate", f"{RESULT}#/runs/0")

    def test_real_run_built_from_its_transcript_is_clean(self) -> None:
        tree = self.good_v2()
        run, _ = self.h.stored_real_run(tree)
        self.assertEqual(run["agent_count"], 1)
        self.assertEqual(run["collectors"], [])
        self.result_v2(tree, [run])
        self.h.assert_clean()

    def test_real_run_cannot_claim_a_measured_system_metric(self) -> None:
        tree = self.good_v2()
        run, _ = self.h.stored_real_run(tree)
        run["system_metrics"]["elapsed_seconds"] = 12.5
        run["collectors"] = [{"metric": "elapsed_seconds", "name": "clock", "version": "1", "platform": "p"}]
        self.result_v2(tree, [run])
        self.finding("result-metric-unverifiable", f"{RESULT}#/runs/0")

    def test_real_run_cannot_claim_more_than_one_repetition_or_agent(self) -> None:
        tree = self.good_v2()
        for over in ({"repetitions": 5}, {"agent_count": 2, "concurrency": 2}):
            with self.subTest(over):
                run, _ = self.h.stored_real_run(tree)
                run.update(over)
                self.result_v2(tree, [run])
                proc = self.h.static()
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn(f"evaluation: result-team-unverifiable at {RESULT}#/runs/0", proc.stdout)

    # ---- grade
    def grade_v2(self, arm: str = "A", **kw: object):
        return self.h.grade(arm=arm, **kw)  # type: ignore[arg-type]

    def test_grade_of_a_v2_case_emits_a_v2_result_with_nothing_invented(self) -> None:
        self.good_v2()
        out = json.loads(self.grade_v2(transcript=self.h.transcript("PASS")).stdout)
        self.assertEqual(out["schema"], "are.eval-result/v2")
        run = out["runs"][0]
        self.assertEqual((run["agent_count"], run["concurrency"], run["repetitions"]), (1, 1, 1))
        self.assertEqual(run["system_metrics"], ev.unmeasured_system_metrics())
        self.assertNotIn("collectors", run)  # simulated runs carry no collectors

    def test_graded_v2_result_passes_static(self) -> None:
        tree = self.good_v2()
        out = json.loads(self.grade_v2(transcript=self.h.transcript("PASS")).stdout)
        dump(self.root / RESULT, out)
        self.h.assert_clean()

    def test_grade_with_a_manifest_adds_empty_collectors_and_passes_static(self) -> None:
        self.good_v2()
        tpath = self.h.transcript("PASS")
        digest = base.hashlib.sha256(tpath.read_bytes()).hexdigest()
        mpath = self.h.scratch / "m.json"
        dump(mpath, {"agent": "a", "version": "1", "timestamp": "2026-11-27T10:00:00Z", "transcript_sha256": digest, "config_fingerprint": base.H})
        proc = self.grade_v2(transcript=tpath, manifest=mpath)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["runs"][0]["collectors"], [])
        dump(self.root / "evaluation/transcripts" / f"{digest}.json", tpath.read_text())
        dump(self.root / RESULT, out)
        self.h.assert_clean()

    def test_grade_refuses_a_multi_agent_case_because_a_transcript_is_one_agent(self) -> None:
        self.good_v2(team=team(3, 2))
        proc = self.grade_v2(transcript=self.h.transcript("PASS"))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("evaluation: grade-team-unsupported at case", proc.stdout)

    def test_arm_d_on_a_v2_case_is_a_v2_not_applicable_run_without_team_fields(self) -> None:
        tree = self.good_v2(arms={"A": {"description": "d", "skill": None}, "B": {"description": "d", "skill": "s"},
                                  "C": {"description": "d", "skill": "rust-engineering"}, "D": {"description": "d", "status": "NOT_APPLICABLE"}})
        out = json.loads(self.grade_v2(arm="D").stdout)
        self.assertEqual(out["schema"], "are.eval-result/v2")
        self.assertEqual(set(out["runs"][0]), {"arm", "evidence_class", "outcome", "reason"})
        dump(self.root / RESULT, out)
        self.h.assert_clean()

    def test_v1_grade_output_is_unchanged(self) -> None:
        self.h.good()
        out = json.loads(self.grade_v2(transcript=self.h.transcript("PASS")).stdout)
        self.assertEqual(out["schema"], "are.eval-result/v1")
        self.assertNotIn("system_metrics", out["runs"][0])


class RepositoryV2Test(unittest.TestCase):
    def test_unmeasured_metrics_cover_every_schema_metric(self) -> None:
        schema = json.loads((base.REPO / "schemas" / "eval-result.v2.json").read_text())
        self.assertEqual(set(ev.SYSTEM_METRIC_NAMES), set(schema["$defs"]["system_metrics"]["properties"]))
        self.assertEqual(set(ev.SYSTEM_RATES), {"cache_hit", "regression", "stale_evidence_reuse"})

    def test_case_metric_enum_is_the_system_metrics_scores_and_resources(self) -> None:
        case = json.loads((base.REPO / "schemas" / "eval-case.v2.json").read_text())
        res = json.loads((base.REPO / "schemas" / "eval-result.v2.json").read_text())
        expected = set(res["$defs"]["system_metrics"]["properties"]) | set(res["$defs"]["scores"]["properties"]) | set(res["$defs"]["resources"]["properties"]) | {"none"}
        self.assertEqual(set(case["properties"]["primary_metric"]["enum"]), expected)


if __name__ == "__main__":
    unittest.main()
