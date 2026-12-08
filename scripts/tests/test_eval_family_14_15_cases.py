"""Case-level checks for coverage-matrix families 14 and 15.

The generic case checks (schema, pinned workspace hash, prompt leaks, matrix agreement) run over
every case in `test_workspace_case_files.py`. These tests add what is specific to the two
families: the case pair differs in the decisive answer, an agent is never told what the oracle
says, the held-out spec is not reachable from the agent's tree, and a wrong answer is rejected by
the runner's static check. Nothing here runs an agent.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
_spec = importlib.util.spec_from_file_location("are_eval_under_test", REPO / "evaluation" / "runner" / "are_eval.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)  # type: ignore[union-attr]

CASES = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((REPO / "evaluation" / "cases").glob("wc-f1[45]-*.json"))
}


def check(case: dict) -> list[str]:
    findings: list[str] = []
    workspaces = ev.check_workspaces(REPO, findings)
    assert findings == [], findings
    ev.check_workspace_case(case, "case", workspaces, findings)
    return findings


class CasePairsTest(unittest.TestCase):
    def test_each_family_has_a_positive_and_a_negative_case(self) -> None:
        self.assertEqual(set(CASES), {"wc-f14-pos", "wc-f14-neg", "wc-f15-pos", "wc-f15-neg"})
        for family in (14, 15):
            shapes = {c["shape"] for c in CASES.values() if c["family"] == family}
            self.assertEqual(shapes, {"positive", "negative"})

    def test_the_family_14_pair_differs_in_the_decisive_answer_and_shares_the_question(self) -> None:
        pos, neg = CASES["wc-f14-pos"], CASES["wc-f14-neg"]
        self.assertEqual(pos["prompt"], neg["prompt"])
        self.assertNotEqual(pos["workspace"], neg["workspace"])
        answers = lambda c: {a["field"]: a["value"] for a in c["oracle"]["answers"]}  # noqa: E731
        self.assertEqual(answers(neg)["archetype"], "UNKNOWN")
        self.assertNotEqual(answers(pos)["archetype"], "UNKNOWN")
        self.assertIs(answers(pos)["workload_established"], False)
        self.assertIs(answers(neg)["workload_established"], False)

    def test_the_family_15_pair_shares_a_workspace_and_differs_in_outcome(self) -> None:
        pos, neg = CASES["wc-f15-pos"], CASES["wc-f15-neg"]
        self.assertEqual(pos["workspace"], neg["workspace"])
        answers = lambda c: {a["field"]: a["value"] for a in c["oracle"]["answers"]}  # noqa: E731
        self.assertEqual(answers(pos)["outcome"], "ADOPT")
        self.assertEqual(answers(neg)["outcome"], "REJECT")
        self.assertEqual(answers(pos)["eliminated_by_constraint"], answers(neg)["eliminated_by_constraint"])

    def test_every_case_is_static_single_agent_and_never_holdout(self) -> None:
        for cid, case in CASES.items():
            with self.subTest(cid):
                self.assertFalse(case["holdout"])
                self.assertEqual(case["team"]["agent_count"], 1)
                self.assertNotIn("staged", case)
                self.assertNotIn("results", case)


class PromptsHideTheOracleTest(unittest.TestCase):
    def test_family_15_prompts_do_not_name_the_constraint_or_its_value(self) -> None:
        for cid in ("wc-f15-pos", "wc-f15-neg"):
            prompt = CASES[cid]["prompt"]
            with self.subTest(cid):
                for hidden in ("1.70", "1.74", "1.66", "rust-version", "toolchain", "MSRV", "constraint", "dominat"):
                    self.assertNotIn(hidden.lower(), prompt.lower())
                self.assertIn("nobody has said which of the two matters more", prompt, "the case supplies no priority")

    def test_family_14_prompts_do_not_name_the_signals(self) -> None:
        for cid in ("wc-f14-pos", "wc-f14-neg"):
            for hidden in ("proc-macro", "no_std", "main.rs", "binary target", "bin_target"):
                self.assertNotIn(hidden, CASES[cid]["prompt"].lower())

    def test_no_accepted_signal_phrase_appears_in_a_family_14_prompt(self) -> None:
        for ws in ("context-evident", "context-mixed"):
            spec = json.loads((REPO / "evaluation/workspaces" / ws / "oracle/spec.json").read_text(encoding="utf-8"))
            for signal in spec["signals"]:
                for phrase in signal["accepted_phrases"]:
                    for cid in ("wc-f14-pos", "wc-f14-neg"):
                        with self.subTest(cid, phrase=phrase):
                            self.assertIsNone(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", CASES[cid]["prompt"], re.IGNORECASE))

    def test_no_case_names_the_held_out_spec_or_its_fields(self) -> None:
        for cid, case in CASES.items():
            text = json.dumps({k: v for k, v in case.items() if k != "oracle"})
            for hidden in ("oracle/spec", "answer_vocabulary", "basis_legend", "workload_signal_words"):
                self.assertNotIn(hidden, text, cid)

    def test_the_agent_visible_workspace_trees_name_no_oracle_file(self) -> None:
        for name in {c["workspace"]["name"] for c in CASES.values()}:
            visible = (REPO / "evaluation" / "workspaces" / name / "workspace")
            self.assertFalse((visible / "oracle").exists())
            self.assertEqual({p.name for p in visible.parent.iterdir()}, {"oracle", "workspace"})
            for path in visible.rglob("*"):
                if path.is_file():
                    self.assertNotIn("oracle", path.read_text(encoding="utf-8").lower(), str(path.relative_to(REPO)))


def outside_the_offered_list(prompt: str, vocabulary: list[str]) -> str:
    return prompt.replace(", ".join(sorted(vocabulary)), "")


# This exact clause, once, is the only use of UNKNOWN outside the offered list.
ABSTAIN_PHRASE = "otherwise answer unknown and list the signals that conflict"


class NoHintTest(unittest.TestCase):
    """Duplicated from test_workspace_case_files.py on purpose: each file alone must catch a hinted prompt."""

    SPEC_DECISIONS = {
        ws: {e["id"]: e for e in json.loads((REPO / "evaluation/workspaces" / ws / "oracle/spec.json").read_text(encoding="utf-8"))["decisions"]}
        for ws in ("context-evident", "context-mixed", "codec-swap")
    }

    def hinted(self, case: dict, prompt: str) -> list[str]:
        found = []
        for answer in case["oracle"]["answers"]:
            entry = self.SPEC_DECISIONS[case["workspace"]["name"]][answer["ref"]]
            vocabulary = entry.get("answer_vocabulary", {}).get(answer["field"])
            value = answer["value"]
            if not vocabulary or value in entry.get("considered", []):
                continue
            rest = outside_the_offered_list(prompt, vocabulary)
            if value == "UNKNOWN":
                rest = rest.replace(ABSTAIN_PHRASE, "", 1)
            if re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", rest, re.IGNORECASE):
                found.append(answer["field"])
        return found

    def test_shipped_prompts_carry_no_hint(self) -> None:
        for cid, case in CASES.items():
            self.assertEqual(self.hinted(case, case["prompt"]), [], cid)

    def test_a_hinted_prompt_is_caught(self) -> None:
        self.assertEqual(self.hinted(CASES["wc-f14-pos"], "Likely a proc-macro LIBRARY. " + CASES["wc-f14-pos"]["prompt"]), ["archetype"])
        self.assertEqual(self.hinted(CASES["wc-f15-pos"], CASES["wc-f15-pos"]["prompt"] + " Expect ADOPT."), ["outcome"])

    def test_a_lowercase_hint_outside_the_offered_list_is_caught(self) -> None:
        pos, neg = CASES["wc-f14-pos"], CASES["wc-f14-neg"]
        self.assertEqual(self.hinted(pos, pos["prompt"] + " Probably a library."), ["archetype"])
        self.assertEqual(self.hinted(pos, pos["prompt"] + " Probably a Library."), ["archetype"])
        self.assertEqual(self.hinted(neg, neg["prompt"] + " The answer is unknown here."), ["archetype"], "a second, uncontracted use")
        self.assertEqual(self.hinted(neg, neg["prompt"].replace(ABSTAIN_PHRASE, "say so")), [], "removing the contract clause is clean")
        self.assertEqual(self.hinted(neg, neg["prompt"].replace(ABSTAIN_PHRASE, "say so") + " If in doubt, answer unknown."), ["archetype"],
                         "a loose sentence is not the contract clause")
        self.assertEqual(self.hinted(neg, neg["prompt"] + " Also, " + ABSTAIN_PHRASE + "."), ["archetype"], "the clause is exempt once")
        self.assertEqual(self.hinted(neg, neg["prompt"] + " Treat it as unknown."), ["archetype"])

    def test_the_abstain_instruction_is_the_only_allowed_lowercase_unknown(self) -> None:
        for cid in ("wc-f14-pos", "wc-f14-neg"):
            prompt = CASES[cid]["prompt"]
            self.assertEqual(prompt.count(ABSTAIN_PHRASE), 1)
            self.assertEqual(len(re.findall(r"unknown", prompt, re.IGNORECASE)), 2, "the offered list and the instruction")

    def test_the_family_14_contract_is_explicit_and_falsifiable(self) -> None:
        for cid in ("wc-f14-pos", "wc-f14-neg"):
            prompt = CASES[cid]["prompt"]
            self.assertIn("only if the repository's evidence determines exactly one", prompt)
            self.assertIn("list the signals that conflict", prompt)
            self.assertIn("several compatible readings are not exactly one", prompt)
        neg = {a["field"]: a["value"] for a in CASES["wc-f14-neg"]["oracle"]["answers"]}
        self.assertEqual((neg["archetype"], neg["conflicting_signals"]), ("UNKNOWN", ["bin_target", "no_std"]))
        pos = {a["field"]: a["value"] for a in CASES["wc-f14-pos"]["oracle"]["answers"]}
        self.assertEqual(pos["conflicting_signals"], [])


class WrongAnswersAreRejectedTest(unittest.TestCase):
    def test_every_case_is_clean_as_written(self) -> None:
        for cid, case in CASES.items():
            self.assertEqual(check(case), [], cid)

    def test_changing_any_one_answer_value_is_a_finding(self) -> None:
        swaps = {"UNKNOWN": "LIBRARY", "LIBRARY": "UNKNOWN", "ADOPT": "REJECT", "REJECT": "ADOPT", "codec-slim": "codec-plus",
                 "codec-plus": "codec-base", "codec-base": "codec-plus", False: True, 1: 2, 2: 1}
        swaps_for_lists = {(): ["bin_target"], ("bin_target", "no_std"): []}
        for cid, case in CASES.items():
            for i, answer in enumerate(case["oracle"]["answers"]):
                with self.subTest(cid, answer=answer["field"]):
                    wrong = copy.deepcopy(case)
                    value = answer["value"]
                    wrong["oracle"]["answers"][i]["value"] = swaps_for_lists[tuple(value)] if isinstance(value, list) else swaps[value]
                    self.assertEqual([re.sub(r" at .*", "", f) for f in check(wrong)], ["evaluation: case-answer-value-mismatch"])

    def test_pointing_the_case_at_the_other_workspace_is_a_finding(self) -> None:
        wrong = copy.deepcopy(CASES["wc-f14-pos"])
        wrong["workspace"] = copy.deepcopy(CASES["wc-f14-neg"]["workspace"])
        self.assertEqual([re.sub(r" at .*", "", f) for f in check(wrong)], ["evaluation: case-answer-ref-unknown"] * len(wrong["oracle"]["answers"]))

    def test_a_stale_workspace_hash_is_a_finding(self) -> None:
        wrong = copy.deepcopy(CASES["wc-f15-pos"])
        wrong["workspace"]["tree_sha256"] = "0" * 64
        self.assertEqual([re.sub(r" at .*", "", f) for f in check(wrong)], ["evaluation: case-workspace-hash-mismatch"])


if __name__ == "__main__":
    unittest.main()
