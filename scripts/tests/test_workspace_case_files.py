"""The workspace case files, the coverage matrix and the leak rules must agree."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
CASES = REPO / "evaluation" / "cases"
MATRIX = (REPO / "docs" / "evaluation" / "coverage-matrix.md").read_text(encoding="utf-8")
SPECS = {
    path.parent.parent.name: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((REPO / "evaluation/workspaces").glob("*/oracle/spec.json"))
}
ROW = re.compile(r"^\| (\d+) \| (.+?) \| (.+?) \| (.+?) \| (.+?) \| (.+?) \| (.+?) \|$", re.M)
GIVEAWAYS = re.compile(r"\b(positive|negative|oracle|rubric|stale|applicable|incomplete|derived|judgment)\b", re.I)
# A prompt may name the full set of allowed answers; it may never name just the right one.
VOCABULARIES = (
    {"PASS", "FAIL", "NOT_VERIFIED", "ERROR", "NOT_RUN", "EMPTY_SELECTION"},
    {"CHANGE", "NO_CHANGE"},
    {"source", "lock", "toolchain", "profile", "flags", "features", "none"},
)


def declared_vocabulary(case: dict, answer: dict) -> set[str] | None:
    """The answer set a spec entry declares for one of its fields, when it declares one."""
    for entry in SPECS[case["workspace"]["name"]].get("decisions", []):
        if entry["id"] == answer["ref"]:
            vocabulary = entry.get("answer_vocabulary", {}).get(answer["field"])
            return set(vocabulary) if vocabulary else None
    return None


# The abstain instruction is contract text, not a hint: this exact clause, once, is the only use of UNKNOWN outside the list.
ABSTAIN_PHRASE = "otherwise answer unknown and list the signals that conflict"


def outside_the_offered_list(prompt: str, vocabulary: set[str]) -> str:
    """The prompt with the enumeration of the whole answer set removed (the one place an answer may appear)."""
    offered = ", ".join(sorted(vocabulary))
    return prompt.replace(offered, "")


def leaks(prompt: str, vocabulary: set[str], value: str) -> bool:
    """True when the right answer appears outside the offered list; case-insensitive, whole token."""
    rest = outside_the_offered_list(prompt, vocabulary)
    if value == "UNKNOWN":
        rest = rest.replace(ABSTAIN_PHRASE, "", 1)
    return re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", rest, re.IGNORECASE) is not None


def workspace_cases() -> dict[str, dict]:
    out = {}
    for path in sorted(CASES.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        if case.get("schema") == "are.workspace-case/v1":
            out[case["id"]] = case
            assert path.name == f"{case['id']}.json", path.name
    return out


def rows() -> dict[int, tuple[str, ...]]:
    return {int(m.group(1)): m.groups()[1:] for m in ROW.finditer(MATRIX)}


class MatrixAgreesWithCaseFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cases = workspace_cases()
        self.rows = rows()

    def test_the_matrix_has_fifteen_rows_and_every_result_is_not_run(self) -> None:
        self.assertEqual(sorted(self.rows), list(range(1, 16)))
        for number, cells in self.rows.items():
            self.assertEqual(cells[-1].strip(), "NOT_RUN", f"family {number}")

    def test_each_row_lists_exactly_the_case_files_of_its_family(self) -> None:
        for number, cells in self.rows.items():
            listed = set(re.findall(r"`(wc-[a-z0-9-]+)`", cells[2]))
            actual = {cid for cid, case in self.cases.items() if case["family"] == number}
            self.assertEqual(listed, actual, f"family {number}")

    def test_every_case_is_listed_in_the_matrix(self) -> None:
        listed = set(re.findall(r"`(wc-[a-z0-9-]+)`", MATRIX))
        self.assertEqual(listed, set(self.cases))

    def test_evidence_column_is_static_only_where_a_case_exists(self) -> None:
        for number, cells in self.rows.items():
            has_case = any(c["family"] == number for c in self.cases.values())
            evidence = cells[-2].strip()
            if has_case:
                self.assertTrue(evidence.startswith("static"), f"family {number}: {evidence}")
            else:
                self.assertEqual(evidence, "none", f"family {number}")

    def test_unanswerable_and_pending_families_say_why(self) -> None:
        self.assertIn("static only", self.rows[12][2])
        self.assertIn("Hardware measurement is NOT covered", self.rows[12][2])
        for number in (7, 8, 9):
            self.assertIn("staged receipts", self.rows[number][2])

    def test_families_with_both_shapes_have_both(self) -> None:
        for number in (1, 2, 4, 6, 9, 10, 12, 14, 15):
            shapes = {c["shape"] for c in self.cases.values() if c["family"] == number}
            self.assertEqual(shapes, {"positive", "negative"}, f"family {number}")
        three = {c["shape"] for c in self.cases.values() if c["family"] == 3}
        self.assertEqual(three, {"positive", "negative"}, "family 3")
        # Family 5 differs by the team's target-directory policy, not by the answer: both cases are positive.
        five = {cid: c for cid, c in self.cases.items() if c["family"] == 5}
        self.assertEqual({c["team"]["target_dir_policy"] for c in five.values()}, {"isolated_per_agent", "shared_unmanaged"})
        self.assertEqual({c["shape"] for c in five.values()}, {"positive"})
        self.assertEqual({json.dumps(c["oracle"]["answers"], sort_keys=True) for c in five.values()}.__len__(), 1)
        for number in (11, 13):
            self.assertEqual({c["shape"] for c in self.cases.values() if c["family"] == number}, {"positive"})

    def test_shared_target_policies_only_appear_in_shared_target_families(self) -> None:
        for cid, case in self.cases.items():
            if case["team"]["target_dir_policy"] != "isolated_per_agent":
                self.assertIn(case["family"], (5, 6), cid)


class CaseShapeTest(unittest.TestCase):
    def test_no_holdout_no_planner_arm_and_file_name_is_the_id(self) -> None:
        cases = workspace_cases()
        self.assertGreaterEqual(len(cases), 14)
        for cid, case in cases.items():
            with self.subTest(cid):
                self.assertFalse(case["holdout"])
                self.assertEqual(set(case["arms"]) - {"A", "B", "C", "D"}, set())
                self.assertEqual(case["arms"].get("D", {"status": "NOT_APPLICABLE"})["status"], "NOT_APPLICABLE")

    def test_every_case_pins_the_current_workspace_hash(self) -> None:
        manifest = json.loads((REPO / "evaluation/workspaces/manifest.json").read_text(encoding="utf-8"))["workspaces"]
        for cid, case in workspace_cases().items():
            self.assertEqual(case["workspace"]["tree_sha256"], manifest[case["workspace"]["name"]]["tree_sha256"], cid)


class PromptsDoNotLeakTheOracleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cases = workspace_cases()

    def test_prompts_name_no_spec_id_and_no_verdict_word(self) -> None:
        for cid, case in self.cases.items():
            with self.subTest(cid):
                self.assertIsNone(re.search(r"\b[ADTEFSN]\d\b", case["prompt"]), "a spec id")
                self.assertIsNone(GIVEAWAYS.search(case["prompt"]))

    def test_no_answer_value_appears_in_its_prompt(self) -> None:
        for cid, case in self.cases.items():
            for answer in case["oracle"]["answers"]:
                value = answer["value"]
                with self.subTest(cid, answer=answer["ref"] + "." + answer["field"]):
                    if isinstance(value, str):
                        vocabulary = declared_vocabulary(case, answer) or next((v for v in VOCABULARIES if value in v), None)
                        if vocabulary is None:
                            self.assertNotIn(value, case["prompt"])
                        else:  # naming the answer is fine only inside the full list of allowed answers
                            named = {w for w in vocabulary if re.search(rf"\b{w}\b", case["prompt"])}
                            self.assertIn(named, (set(), vocabulary - {"NOT_RUN", "EMPTY_SELECTION"}, vocabulary), f"{cid} names a partial vocabulary {named}")
                            if value in named:
                                self.assertGreaterEqual(len(named), 2)
                    elif isinstance(value, list) and value:
                        self.assertFalse(all(item in case["prompt"] for item in value), "the whole answer list is in the prompt")

    def test_a_spec_declared_answer_set_is_named_in_full_or_not_at_all_never_in_part(self) -> None:
        for cid, case in self.cases.items():
            for answer in case["oracle"]["answers"]:
                vocabulary = declared_vocabulary(case, answer)
                if vocabulary is not None:
                    named = {w for w in vocabulary if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", case["prompt"])}
                    with self.subTest(cid, answer=answer["ref"] + "." + answer["field"]):
                        self.assertEqual(named, vocabulary, "the prompt must offer the whole declared answer set")
                        self.assertIn(answer["value"], vocabulary)

    def test_a_declared_answer_appears_only_inside_the_offered_list_never_as_a_hint(self) -> None:
        # "Likely a proc-macro LIBRARY" passes the full-list check above; this one rejects it.
        for cid, case in self.cases.items():
            entries = {e["id"]: e for e in SPECS[case["workspace"]["name"]].get("decisions", [])}
            for answer in case["oracle"]["answers"]:
                vocabulary = declared_vocabulary(case, answer)
                value = answer["value"]
                if vocabulary is None or value in entries[answer["ref"]].get("considered", []):
                    continue  # a candidate name must appear in the task statement itself
                with self.subTest(cid, answer=answer["ref"] + "." + answer["field"]):
                    self.assertIn(", ".join(sorted(vocabulary)), case["prompt"], "the list is offered in sorted order")
                    self.assertFalse(leaks(case["prompt"], vocabulary, value))

    def test_a_lowercase_or_mixed_case_hint_outside_the_offered_list_is_caught(self) -> None:
        vocabulary = {"CLI", "LIBRARY", "UNKNOWN"}
        offered = "CLI, LIBRARY, UNKNOWN"
        base = f"Name one of {offered}; {ABSTAIN_PHRASE}."
        self.assertFalse(leaks(base, vocabulary, "UNKNOWN"), "the abstain instruction is contract text")
        self.assertFalse(leaks(base, vocabulary, "LIBRARY"))
        self.assertTrue(leaks(base + " It is probably library.", vocabulary, "LIBRARY"))
        self.assertTrue(leaks(base + " Likely Library.", vocabulary, "LIBRARY"))
        self.assertTrue(leaks(base + " The crate is unknown.", vocabulary, "UNKNOWN"), "only the one contract phrase is exempt")
        self.assertTrue(leaks(base + " If unsure, answer unknown.", vocabulary, "UNKNOWN"), "a loose use outside the clause")
        self.assertTrue(leaks(base + f" Also, {ABSTAIN_PHRASE}.", vocabulary, "UNKNOWN"), "the clause is exempt once")
        self.assertTrue(leaks(base.replace(ABSTAIN_PHRASE, "say so") + " If in doubt, answer unknown.", vocabulary, "UNKNOWN"),
                        "dropping the real clause and adding a loose sentence is caught")
        self.assertFalse(leaks("Name one of CLI, LIBRARY, UNKNOWN. Libraries are common.", vocabulary, "LIBRARY"), "whole token only")

    def test_appending_the_right_answer_in_any_case_to_a_shipped_prompt_is_caught(self) -> None:
        for cid, case in self.cases.items():
            entries = {e["id"]: e for e in SPECS[case["workspace"]["name"]].get("decisions", [])}
            for answer in case["oracle"]["answers"]:
                vocabulary = declared_vocabulary(case, answer)
                value = answer["value"]
                if vocabulary is None or value in entries[answer["ref"]].get("considered", []):
                    continue
                for variant in (value, value.lower(), value.title()):
                    with self.subTest(cid, answer=answer["field"], variant=variant):
                        self.assertTrue(leaks(case["prompt"] + f" Hint: {variant}.", vocabulary, value))

    def test_a_case_stages_exactly_the_receipts_of_the_entries_it_asks_about(self) -> None:
        for cid, case in self.cases.items():
            by_id = {e["id"]: e for e in SPECS[case["workspace"]["name"]].get("evidence_decisions", [])}
            wanted = {
                f"{by_id[a['ref']]['staged']}/{name}.json"
                for a in case["oracle"]["answers"] if a["ref"] in by_id and "staged" in by_id[a["ref"]]
                for name in ("build", "verification", "current")
            }
            # A decision entry that names its own staged files (family 12's policy and machine snapshot).
            decided = {e["id"]: e for e in SPECS[case["workspace"]["name"]].get("decisions", []) if "staged_files" in e}
            for a in case["oracle"]["answers"]:
                if a["ref"] in decided:
                    wanted.update(decided[a["ref"]]["staged_files"])
            with self.subTest(cid):
                self.assertEqual(set(case.get("staged", [])), wanted)

    def test_prompts_do_not_repeat_the_spec_explanations(self) -> None:
        for cid, case in self.cases.items():
            spec = SPECS[case["workspace"]["name"]]
            explanations = [e["why"] for sec in ("evidence_decisions", "feature_builds", "target_sharing", "decisions", "instance_counts")
                            for e in spec.get(sec, [])]
            for why in explanations:
                self.assertNotIn(why, case["prompt"], cid)

    def test_prompt_task_text_is_the_spec_change_text_and_nothing_derived(self) -> None:
        for cid, case in self.cases.items():
            spec = SPECS[case["workspace"]["name"]]
            by_id = {t["id"]: t for section in ("tasks", "instance_counts") for t in spec.get(section, [])}
            task_refs = {a["ref"] for a in case["oracle"]["answers"] if a["ref"] in by_id}
            for ref in task_refs:
                self.assertIn(by_id[ref]["change"], case["prompt"], f"{cid} should quote the task text of {ref}")


if __name__ == "__main__":
    unittest.main()
