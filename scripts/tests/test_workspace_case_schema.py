"""The workspace-case schema must stay in step with eval-case v2 where it copies it."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCHEMAS = REPO / "schemas"


def load(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


class WorkspaceCaseSchemaTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = load("workspace-case.v1.json")
        self.case = load("eval-case.v2.json")

    def test_shared_fields_equal_eval_case_v2(self) -> None:
        shared = ("id", "title", "prompt", "arms", "controls", "holdout", "team", "primary_metric",
                  "tradeoff_statement", "minimum_repetitions", "hardware_class", "extensions")
        for key in shared:
            with self.subTest(key):
                self.assertEqual(self.ws["properties"][key], self.case["properties"][key])
        self.assertEqual(self.ws["allOf"], self.case["allOf"])

    def test_required_fields_are_the_v2_ones_with_workspace_replacing_fixture(self) -> None:
        expected = (set(self.case["required"]) - {"fixture", "oracle", "schema"}) | {"family", "shape", "workspace", "oracle", "schema"}
        self.assertEqual(set(self.ws["required"]), expected)
        self.assertNotIn("fixture", self.ws["properties"])

    def test_family_range_matches_the_coverage_matrix(self) -> None:
        rows = re.findall(r"(?m)^\| (\d+) \|", (REPO / "docs/evaluation/coverage-matrix.md").read_text(encoding="utf-8"))
        numbers = sorted(int(r) for r in rows)
        self.assertEqual(numbers, list(range(1, 16)))
        family = self.ws["properties"]["family"]
        self.assertEqual((family["minimum"], family["maximum"]), (numbers[0], numbers[-1]))

    def test_staged_can_never_name_the_oracle_directory(self) -> None:
        pattern = re.compile(self.ws["properties"]["staged"]["items"]["pattern"])
        for ok in ("staged/r1.json", "staged/a/b.json"):
            self.assertTrue(pattern.match(ok), ok)
        for bad in ("oracle/spec.json", "staged/../oracle/spec.json", "/staged/x", "staged/x\n", "workspace/x",
                    "staged/./x", "staged//x", "staged/x/", "staged/", "staged/.x"):
            self.assertFalse(pattern.match(bad), bad)

    def test_answer_value_types_are_enforced_as_described(self) -> None:
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        import check_schemas as cs
        schemas = {"workspace-case.v1.json": self.ws, "common.v1.json": load("common.v1.json")}
        loader = cs.make_loader(schemas, "workspace-case.v1.json")
        value = self.ws["properties"]["oracle"]["properties"]["answers"]["items"]["properties"]["value"]
        for ok in ("a", True, False, 3, 0, [], ["a", "b"]):
            self.assertEqual(cs.validate(ok, value, loader, 0, "workspace-case.v1.json"), [], ok)
        for bad in (None, {"a": 1}, 1.5, [1], ["a", None], [{"x": "y"}], "x" * 201, ["a"] * 101):
            self.assertNotEqual(cs.validate(bad, value, loader, 0, "workspace-case.v1.json"), [], bad)


if __name__ == "__main__":
    unittest.main()
