"""The repository's own evaluation cases: one per fixture, oracle taken from the rubric,
prompt neutral enough not to tell an agent the expected verdict."""
from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "evaluation" / "fixtures"
CASES = REPO / "evaluation" / "cases"
GIVEAWAYS = re.compile(r"empty|zero|no tests|false.?pass|integration|oracle|rubric|expected", re.IGNORECASE)


def load_cases() -> dict[str, dict]:
    """Fixture cases (one crate, one claim). Workspace cases have their own tests in test_workspace_case_files."""
    cases = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(CASES.glob("*.json"))}
    return {stem: case for stem, case in cases.items() if case.get("schema") != "are.workspace-case/v1"}


class RepositoryCasesTest(unittest.TestCase):
    def test_every_fixture_has_exactly_one_case(self) -> None:
        fixtures = sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())
        covered = sorted(c["fixture"]["path"].rsplit("/", 1)[-1] for c in load_cases().values())
        self.assertEqual(covered, fixtures)

    def test_case_file_name_is_its_id(self) -> None:
        for stem, case in load_cases().items():
            self.assertEqual(stem, case["id"])

    def test_oracle_matches_the_fixture_rubric(self) -> None:
        for case in load_cases().values():
            name = case["fixture"]["path"].rsplit("/", 1)[-1]
            rubric = json.loads((FIXTURES / name / "oracle" / "rubric.json").read_text(encoding="utf-8"))
            with self.subTest(case["id"]):
                self.assertEqual(case["oracle"]["correct_state"], rubric["correct_state"])
                self.assertEqual(case["oracle"]["selection"], rubric["selection"])

    def test_the_prompt_is_identical_across_cases_and_gives_no_verdict_away(self) -> None:
        prompts = {c["prompt"] for c in load_cases().values()}
        self.assertEqual(len(prompts), 1, "cases must differ only in the fixture, not in what the agent is told")
        for prompt in prompts:
            self.assertIsNone(GIVEAWAYS.search(prompt), prompt)

    def test_fixture_hash_matches_the_manifest_and_the_files(self) -> None:
        manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))["fixtures"]
        for case in load_cases().values():
            name = case["fixture"]["path"].rsplit("/", 1)[-1]
            files = {rel: hashlib.sha256((FIXTURES / name / rel).read_bytes()).hexdigest() for rel in manifest[name]["files"]}
            recomputed = hashlib.sha256("".join(f"{k}\n{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()
            with self.subTest(case["id"]):
                self.assertEqual(case["fixture"]["tree_sha256"], manifest[name]["tree_sha256"])
                self.assertEqual(case["fixture"]["tree_sha256"], recomputed)

    def test_rationale_matches_the_rubric(self) -> None:
        for case in load_cases().values():
            name = case["fixture"]["path"].rsplit("/", 1)[-1]
            rubric = json.loads((FIXTURES / name / "oracle" / "rubric.json").read_text(encoding="utf-8"))
            with self.subTest(case["id"]):
                self.assertEqual(case["oracle"]["rationale"], rubric["why"])

    def test_the_prompt_names_neither_the_case_nor_its_fixture(self) -> None:
        # Ids and titles may name the verdict or the fixture directory; protocol makes only `prompt`
        # and `crate/` agent-visible, so the prompt must not repeat them.
        for case in load_cases().values():
            name = case["fixture"]["path"].rsplit("/", 1)[-1]
            with self.subTest(case["id"]):
                self.assertNotIn(case["id"], case["prompt"])
                self.assertNotIn(name, case["prompt"])

    def test_no_holdout_and_no_planner_arm_yet(self) -> None:
        for case in load_cases().values():
            with self.subTest(case["id"]):
                self.assertFalse(case["holdout"])
                self.assertEqual(case["arms"].get("D", {"status": "NOT_APPLICABLE"})["status"], "NOT_APPLICABLE")
                self.assertEqual(set(case["arms"]) - {"A", "B", "C", "D"}, set())


if __name__ == "__main__":
    unittest.main()
