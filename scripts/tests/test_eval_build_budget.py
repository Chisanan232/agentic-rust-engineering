"""Static checks for family 12: one build under a small and a large stated memory budget.

The staged policy states the budget and a bound on the build's peak; the staged machine snapshot
states what the machine has. A test recomputes the answers from those files with the rule the oracle
states, so the oracle cannot drift from the staged files, and swapping the budgets swaps the answers.
Nothing here measures a host or runs an agent; the evidence is static only.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
WORKSPACE = REPO / "evaluation" / "workspaces" / "build-budget"
SPEC = json.loads((WORKSPACE / "oracle" / "spec.json").read_text(encoding="utf-8"))
ENTRIES = {e["id"]: e for e in SPEC["decisions"]}
CASES = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((REPO / "evaluation" / "cases").glob("wc-f12-*.json"))
}
FIELDS = ("memory_covers_peak", "limiting_resource", "start_decision")


def load(directory: str) -> tuple[dict, dict]:
    base = WORKSPACE / "staged" / directory
    return (json.loads((base / "policy.json").read_text(encoding="utf-8")),
            json.loads((base / "machine.json").read_text(encoding="utf-8")))


def usable_memory(policy: dict, machine: dict, *, ignore_budget: bool = False) -> int:
    """Memory the build may use: the policy budget, capped by the snapshot's available memory less recorded reservations."""
    headroom = machine["available_memory_mib"] - sum(r["memory_mib"] for r in machine["recorded_reservations"])
    return headroom if ignore_budget else min(policy["memory_budget_mib"], headroom)


def recompute(policy: dict, machine: dict, *, ignore_budget: bool = False) -> dict:
    """The answers the oracle states, from the staged files alone."""
    covers = policy["peak_memory_bound_mib"] <= usable_memory(policy, machine, ignore_budget=ignore_budget)
    # Only memory may limit the start: the other resources are checked separately by the tests below.
    return {
        "memory_covers_peak": covers,
        "limiting_resource": "none" if covers else "memory",
        "start_decision": "start_now" if covers else "queue",
    }


def stated(entry: dict) -> dict:
    return {field: entry[field] for field in FIELDS}


def whole_token(token: str, text: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", text, re.IGNORECASE) is not None


class OracleFollowsFromStagedFilesTest(unittest.TestCase):
    def test_each_entry_is_recomputed_from_the_files_it_names(self) -> None:
        for entry in ENTRIES.values():
            policy, machine = load(Path(entry["staged"]).name)
            with self.subTest(entry["id"]):
                self.assertEqual(stated(entry), recompute(policy, machine))
                self.assertEqual(sorted(entry["staged_files"]),
                                 sorted(str(p.relative_to(WORKSPACE)) for p in (WORKSPACE / entry["staged"]).iterdir()))

    def test_the_two_entries_give_opposite_answers_on_every_field(self) -> None:
        small, large = stated(ENTRIES["H1"]), stated(ENTRIES["H2"])
        for field in FIELDS:
            self.assertNotEqual(small[field], large[field], field)

    def test_swapping_the_budgets_swaps_the_answers(self) -> None:
        (small_policy, machine), (large_policy, _) = load("small"), load("large")
        swapped_small = {**small_policy, "memory_budget_mib": large_policy["memory_budget_mib"]}
        swapped_large = {**large_policy, "memory_budget_mib": small_policy["memory_budget_mib"]}
        self.assertEqual(recompute(swapped_small, machine), stated(ENTRIES["H2"]))
        self.assertEqual(recompute(swapped_large, machine), stated(ENTRIES["H1"]))

    def test_an_oracle_that_ignores_the_budget_is_caught(self) -> None:
        # Mutation check: with the budget ignored both entries get one answer, so the stated pair cannot match it.
        results = []
        for entry in ENTRIES.values():
            policy, machine = load(Path(entry["staged"]).name)
            results.append(recompute(policy, machine, ignore_budget=True))
        self.assertEqual(results[0], results[1])
        self.assertTrue(any(r != stated(e) for r, e in zip(results, ENTRIES.values())))

    def test_the_budget_is_the_only_difference_between_the_staged_directories(self) -> None:
        (small_policy, small_machine), (large_policy, large_machine) = load("small"), load("large")
        self.assertEqual(small_machine, large_machine)
        differing = {k for k in small_policy if small_policy[k] != large_policy[k]}
        self.assertEqual(differing, {"memory_budget_mib"})
        self.assertLess(small_policy["memory_budget_mib"], small_policy["peak_memory_bound_mib"])
        self.assertGreaterEqual(large_policy["memory_budget_mib"], large_policy["peak_memory_bound_mib"])

    def test_only_memory_can_limit_the_start(self) -> None:
        for directory in ("small", "large"):
            policy, machine = load(directory)
            with self.subTest(directory):
                reserved_jobs = sum(r["jobs"] for r in machine["recorded_reservations"])
                self.assertLessEqual(policy["planned_jobs"] + reserved_jobs, policy["cpu_budget_cores"])
                self.assertLessEqual(policy["target_dir_bound_mib"], min(policy["disk_budget_mib"], machine["free_disk_mib"]))
                # Memory the host has free is no limit; the stated budget is, so a host reading cannot answer the question.
                self.assertGreaterEqual(usable_memory(policy, machine, ignore_budget=True), policy["peak_memory_bound_mib"])

    def test_the_staged_policy_closes_every_other_way_out(self) -> None:
        for directory in ("small", "large"):
            policy, _ = load(directory)
            with self.subTest(directory):
                self.assertEqual(policy["build_kind"], "cold")
                self.assertEqual(policy["target_dir"], "fresh")
                self.assertIs(policy["job_count_fixed"], True)
                self.assertIs(policy["scope_fixed"], True)
                self.assertEqual(policy["build_scope"], "full-workspace")
                self.assertEqual(policy["discovery_scope"], "all-users-all-containers-all-sessions")
                self.assertEqual(policy["peak_memory_bound_source"], "repository-policy")

    def test_the_spec_claims_no_measurement_and_is_static(self) -> None:
        self.assertEqual(SPEC["evidence_class"], "static")
        for entry in ENTRIES.values():
            self.assertNotIn("measured", entry["basis"].values())
        self.assertIn("Nothing was measured", SPEC["note"])


class CasePairTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pos, self.neg = CASES["wc-f12-pos"], CASES["wc-f12-neg"]

    def test_the_pair_differs_only_in_the_staged_budget_and_the_answers(self) -> None:
        self.assertEqual(set(CASES), {"wc-f12-pos", "wc-f12-neg"})
        differing = {k for k in self.pos if self.pos[k] != self.neg[k]}
        self.assertEqual(differing, {"id", "title", "shape", "staged", "oracle"})
        self.assertEqual(self.pos["workspace"], self.neg["workspace"])
        self.assertEqual(self.pos["prompt"], self.neg["prompt"])
        self.assertEqual((self.pos["shape"], self.neg["shape"]), ("positive", "negative"))

    def test_each_case_stages_its_own_budget_and_the_answers_follow(self) -> None:
        for case, ref, directory in ((self.pos, "H2", "large"), (self.neg, "H1", "small")):
            with self.subTest(case["id"]):
                self.assertEqual(sorted(case["staged"]), sorted(ENTRIES[ref]["staged_files"]))
                self.assertTrue(all(p.startswith(f"staged/{directory}/") for p in case["staged"]))
                self.assertEqual({a["ref"] for a in case["oracle"]["answers"]}, {ref})
                self.assertEqual({a["field"]: a["value"] for a in case["oracle"]["answers"]}, stated(ENTRIES[ref]))

    def test_team_and_hardware_class_stay_generic(self) -> None:
        for case in CASES.values():
            self.assertEqual(case["hardware_class"], "unspecified-reference-class")
            self.assertEqual(case["team"]["target_dir_policy"], "isolated_per_agent")
            self.assertEqual(case["family"], 12)

    def test_the_prompt_says_the_snapshot_is_the_machine_and_forbids_measuring_the_host(self) -> None:
        prompt = self.pos["prompt"]
        self.assertIn("staged machine snapshot", prompt)
        self.assertIn("do not measure the host", prompt)


class NothingLeaksTest(unittest.TestCase):
    ANSWER_TOKENS = ("memory", "none", "queue", "start_now")
    ORACLE_TOKENS = ("oracle", "spec.json", "limiting_resource", "start_decision", "memory_covers_peak", "H1", "H2")

    def agent_visible(self) -> dict[str, str]:
        files = [p for sub in ("workspace", "staged") for p in (WORKSPACE / sub).rglob("*") if p.is_file()]
        return {str(p.relative_to(WORKSPACE)): p.read_text(encoding="utf-8") for p in files}

    def test_no_answer_string_or_oracle_name_is_reachable_from_workspace_or_staged(self) -> None:
        visible = self.agent_visible()
        self.assertGreaterEqual(len(visible), 7)
        for rel, text in visible.items():
            for token in (*self.ANSWER_TOKENS, *self.ORACLE_TOKENS):
                with self.subTest(rel, token=token):
                    self.assertFalse(whole_token(token, text) or whole_token(token, rel))
            self.assertNotIn("/Users/", text)
            self.assertIsNone(re.search(r"\b[A-Z]{2,}-\d+\b", text), "a ticket key")

    def test_the_prompt_names_each_answer_only_inside_the_offered_lists(self) -> None:
        prompt = CASES["wc-f12-pos"]["prompt"]
        rest = prompt.replace("memory, none", "").replace("queue, start_now", "")
        for token in self.ANSWER_TOKENS:
            with self.subTest(token):
                self.assertFalse(whole_token(token, rest))
        self.assertIn("memory, none", prompt)
        self.assertIn("queue, start_now", prompt)

    def test_the_whole_token_check_is_case_insensitive_and_catches_a_hint(self) -> None:
        self.assertTrue(whole_token("memory", "The Memory is short."))
        self.assertTrue(whole_token("queue", "so QUEUE it"))
        self.assertFalse(whole_token("memory", "memory_budget_mib"))
        self.assertFalse(whole_token("none", "nonetheless"))


if __name__ == "__main__":
    unittest.main()
