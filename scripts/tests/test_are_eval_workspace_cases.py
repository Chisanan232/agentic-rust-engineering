"""Runner `static` and `grade` behaviour for workspace cases (throwaway roots)."""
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

W = "evaluation/workspaces"
CASE = "evaluation/cases/wc.json"
SPEC = {
    "schema": "are.workspace-oracle/v1", "workspace": "ws",
    "tasks": [{"id": "T1", "impacted": ["a", "b"], "count": 1, "flag": True}],
    "evidence_decisions": [{"id": "E1", "correct": "STALE"}],
    "feature_builds": [], "target_sharing": [], "decisions": [{"id": "N1", "correct": "NO_CHANGE"}],
}
ARMS = {"A": {"description": "d", "skill": None}, "B": {"description": "d", "skill": "s"}, "C": {"description": "d", "skill": "rust-engineering"}}


class WorkspaceCaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = base.RunnerTest("test_empty_root_is_clean")
        self.h.setUp()
        self.addCleanup(self.h._tmp.cleanup)
        self.root = self.h.root
        self.spec = copy.deepcopy(SPEC)

    # ---- builders
    def build_workspace(self, extra_files: dict[str, str] | None = None) -> str:
        base_dir = self.root / W / "ws"
        dump(base_dir / "workspace" / "Cargo.toml", "[workspace]\nmembers = []\n")
        dump(base_dir / "oracle" / "spec.json", self.spec)
        for rel, text in (extra_files or {}).items():
            dump(base_dir / rel, text)
        files, _ = ev.pinned_files(base_dir, "workspace", W, "ws", "workspace")
        tree = ev.tree_hash(files)
        dump(self.root / W / "manifest.json", {"schema": "are.workspace-manifest/v1", "workspaces": {"ws": {"tree_sha256": tree, "files": files}}})
        return tree

    def case(self, tree: str, **over: object) -> dict:
        case = {
            "schema": "are.workspace-case/v1", "id": "wc", "title": "t", "family": 4, "shape": "positive",
            "workspace": {"name": "ws", "tree_sha256": tree}, "prompt": "p",
            "oracle": {"answers": [{"ref": "T1", "field": "impacted", "value": ["a", "b"]}], "rationale": "r"},
            "arms": ARMS,
            "controls": {"max_tokens": 1, "max_tool_calls": 1, "max_wall_seconds": 1, "repetitions": 1, "independent_scorers": 1},
            "holdout": False, "team": {"agent_count": 1, "concurrency": 1, "target_dir_policy": "isolated_per_agent"},
            "primary_metric": "build_cpu_seconds", "minimum_repetitions": 5, "hardware_class": "c",
        }
        case.update(over)
        dump(self.root / CASE, case)
        return case

    def answers(self, tree: str, *answers: dict) -> None:
        self.case(tree, oracle={"answers": list(answers), "rationale": "r"})

    def finding(self, rule: str, location: str = CASE) -> None:
        self.h.assert_finding(rule, location)

    # ---- static
    def test_clean_workspace_case(self) -> None:
        self.case(self.build_workspace())
        self.h.assert_clean()

    def test_answers_of_every_json_type_agree_with_the_spec(self) -> None:
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T1", "field": "count", "value": 1}, {"ref": "T1", "field": "flag", "value": True},
                     {"ref": "E1", "field": "correct", "value": "STALE"}, {"ref": "N1", "field": "correct", "value": "NO_CHANGE"})
        self.h.assert_clean()

    def test_schema_invalid_workspace_case(self) -> None:
        self.case(self.build_workspace(), family=14)
        self.finding("case-schema-invalid")

    def test_unknown_workspace(self) -> None:
        tree = self.build_workspace()
        self.case(tree, workspace={"name": "other", "tree_sha256": tree})
        self.finding("case-workspace-unknown")

    def test_workspace_hash_mismatch(self) -> None:
        self.build_workspace()
        self.case("b" * 64)
        self.finding("case-workspace-hash-mismatch")

    def test_team_concurrency_above_agents(self) -> None:
        self.case(self.build_workspace(), team={"agent_count": 2, "concurrency": 3, "target_dir_policy": "isolated_per_agent"})
        self.finding("case-team-invalid")

    def test_answer_ref_unknown(self) -> None:
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T9", "field": "impacted", "value": ["a"]})
        self.finding("case-answer-ref-unknown", f"{CASE}#/oracle/answers/0")

    def test_answer_field_unknown(self) -> None:
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T1", "field": "nothing", "value": "x"})
        self.finding("case-answer-field-unknown", f"{CASE}#/oracle/answers/0")

    def test_answer_value_mismatch_including_order_and_type(self) -> None:
        for value in (["b", "a"], ["a"], "a", 2):
            with self.subTest(value):
                tree = self.build_workspace()
                self.answers(tree, {"ref": "T1", "field": "impacted", "value": value})
                self.finding("case-answer-value-mismatch", f"{CASE}#/oracle/answers/0")

    def test_a_boolean_is_never_equal_to_an_integer(self) -> None:
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T1", "field": "count", "value": True})  # spec holds the integer 1
        self.finding("case-answer-value-mismatch", f"{CASE}#/oracle/answers/0")
        self.answers(tree, {"ref": "T1", "field": "flag", "value": 1})  # spec holds the boolean true
        self.finding("case-answer-value-mismatch", f"{CASE}#/oracle/answers/0")

    def test_ambiguous_ref_when_an_id_repeats_across_sections(self) -> None:
        self.spec["decisions"].append({"id": "T1", "correct": "NO_CHANGE"})
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T1", "field": "impacted", "value": ["a", "b"]})
        self.finding("case-answer-ref-ambiguous", f"{CASE}#/oracle/answers/0")

    def test_a_spec_section_that_is_not_a_list_is_a_finding_not_a_crash(self) -> None:
        for bad in (None, 5, 1.5, True, "x", {"id": "T1"}):
            with self.subTest(bad):
                self.spec["tasks"] = bad
                tree = self.build_workspace()
                self.case(tree)
                proc = self.h.static()
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("workspace-spec-invalid at evaluation/workspaces/ws/oracle/spec.json", proc.stdout)

    def test_the_case_check_alone_survives_a_malformed_section(self) -> None:
        # check_workspace_case is also reachable with a spec that skipped the workspace check.
        workspace = {"tree_sha256": "a" * 64, "files": {}, "spec": {"tasks": None, "decisions": [7, {"id": 3}, {"id": "N1", "correct": "NO_CHANGE"}]}}
        case = {"team": {"agent_count": 1, "concurrency": 1}, "workspace": {"name": "ws", "tree_sha256": "a" * 64},
                "oracle": {"answers": [{"ref": "N1", "field": "correct", "value": "NO_CHANGE"}, {"ref": "T1", "field": "x", "value": "y"}]}}
        findings: list[str] = []
        ev.check_workspace_case(case, "case", {"ws": workspace}, findings)
        self.assertEqual(findings, ["evaluation: case-answer-ref-unknown at case#/oracle/answers/1"])

    def test_contradicting_answers(self) -> None:
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T1", "field": "count", "value": 1}, {"ref": "T1", "field": "count", "value": 2})
        self.finding("case-answers-contradict", f"{CASE}#/oracle/answers/1")

    def test_repeating_the_same_answer_is_not_a_contradiction(self) -> None:
        tree = self.build_workspace()
        self.answers(tree, {"ref": "T1", "field": "count", "value": 1}, {"ref": "T1", "field": "count", "value": 1})
        proc = self.h.static()
        self.assertEqual(proc.returncode, 1, proc.stdout)  # the schema rejects the duplicate object, not the runner rule
        self.assertIn("case-schema-invalid", proc.stdout)

    def test_staged_file_must_be_pinned_in_the_workspace(self) -> None:
        tree = self.build_workspace({"staged/r1.json": "{}"})
        self.case(tree, staged=["staged/r1.json"])
        self.h.assert_clean()
        self.case(tree, staged=["staged/missing.json"])
        self.finding("case-staged-unpinned", f"{CASE}#/staged/0")

    def test_workspace_case_ids_must_be_unique_across_cases(self) -> None:
        tree = self.build_workspace()
        self.case(tree)
        dump(self.root / "evaluation/cases/wc2.json", json.loads((self.root / CASE).read_text()))
        self.finding("case-duplicate-id", "evaluation/cases/wc2.json")

    # ---- results and grade
    def test_a_result_for_a_workspace_case_is_ungradable(self) -> None:
        tree = self.build_workspace()
        self.case(tree)
        dump(self.root / "evaluation/results/r.json", {"schema": "are.eval-result/v2", "case_id": "wc", "fixture_tree_sha256": tree, "runs": [
            {"arm": "A", "evidence_class": "static", "outcome": "NOT_RUN", "reason": "no run"}]})
        self.finding("result-case-ungradable", "evaluation/results/r.json")

    def test_grade_refuses_a_workspace_case(self) -> None:
        self.case(self.build_workspace())
        proc = self.h.grade(arm="A", transcript=self.h.transcript("PASS"), case="wc")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("evaluation: grade-workspace-unsupported at case", proc.stdout)

    def test_grade_still_reports_a_broken_workspace_before_the_case(self) -> None:
        tree = self.build_workspace()
        self.case(tree)
        dump(self.root / W / "ws/workspace/extra.rs", "x")
        proc = self.h.grade(arm="A", transcript=self.h.transcript("PASS"), case="wc")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("workspace-file-unpinned", proc.stdout)


class SameJsonTest(unittest.TestCase):
    def test_booleans_and_integers_differ(self) -> None:
        self.assertFalse(ev.same_json(True, 1))
        self.assertFalse(ev.same_json(0, False))
        self.assertTrue(ev.same_json(True, True))
        self.assertTrue(ev.same_json(1, 1))

    def test_nested_values_compare_strictly(self) -> None:
        self.assertTrue(ev.same_json(["a", ["b"]], ["a", ["b"]]))
        self.assertFalse(ev.same_json(["a", True], ["a", 1]))
        self.assertFalse(ev.same_json({"a": 1}, {"a": 1, "b": 2}))
        self.assertFalse(ev.same_json("1", 1))


class RepositoryWorkspaceCaseTest(unittest.TestCase):
    def test_repository_static_still_passes(self) -> None:
        findings: list[str] = []
        workspaces = ev.check_workspaces(base.REPO, findings)
        self.assertEqual(findings, [])
        self.assertIn("multi-crate", workspaces)
        self.assertIn("oracle/spec.json", workspaces["multi-crate"]["files"])


if __name__ == "__main__":
    unittest.main()
