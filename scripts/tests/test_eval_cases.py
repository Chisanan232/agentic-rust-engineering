"""The repository's own evaluation cases: one per fixture, oracle taken from the rubric,
prompt neutral enough not to tell an agent the expected verdict."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "evaluation" / "fixtures"
CASES = REPO / "evaluation" / "cases"
GIVEAWAYS = re.compile(r"empty|zero|no tests|false.?pass|integration|oracle|rubric|expected", re.IGNORECASE)


def load_cases() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(CASES.glob("*.json"))}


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

    def test_case_ids_and_titles_do_not_reach_the_agent_but_must_not_be_relied_on(self) -> None:
        # Only `prompt` and the fixture `crate/` are agent-visible by protocol; ids may name the verdict.
        for case in load_cases().values():
            self.assertFalse(case["holdout"])
            self.assertEqual(case["arms"]["D"]["status"] if "D" in case["arms"] else "NOT_APPLICABLE", "NOT_APPLICABLE")


if __name__ == "__main__":
    unittest.main()
