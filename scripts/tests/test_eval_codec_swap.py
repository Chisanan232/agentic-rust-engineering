"""Static checks for the `codec-swap` evaluation workspace (family 15).

Three interchangeable codec crates compete on two stated objectives under one hard
constraint, the workspace's declared minimum toolchain. The candidate facts are read from the
manifests; the decision follows the order of the trade-offs reference (remove candidates that
fail a hard constraint, then those dominated, then decide by how many remain), so the oracle
cannot drift from the code it describes. Objective values are exact counts with no
measurement spread, so a candidate dominates only when it is strictly better on every
objective. Nothing is compiled and no agent has run on this workspace.
"""
from __future__ import annotations

import json
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
DIR = REPO / "evaluation" / "workspaces" / "codec-swap"
WORKSPACE = DIR / "workspace"
SPEC = json.loads((DIR / "oracle" / "spec.json").read_text(encoding="utf-8"))
DIRECTIONS = {"direct_dependencies": "min", "optional_features": "max"}


def version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def manifest(name: str) -> dict:
    return tomllib.loads((WORKSPACE / "crates" / name / "Cargo.toml").read_text(encoding="utf-8"))


def workspace_rust_version() -> str:
    return tomllib.loads((WORKSPACE / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]["package"]["rust-version"]


def read_candidate(name: str) -> dict:
    toml = manifest(name)
    return {
        "id": name,
        "rust_version": toml["package"]["rust-version"],
        "direct_dependencies": len(toml.get("dependencies", {})),
        "optional_features": len(toml.get("features", {})),
    }


def dominates(better: dict, worse: dict, objectives: dict[str, str]) -> bool:
    """Strictly beyond on every objective; touching or equal values do not separate."""
    return all(
        better[o] < worse[o] if direction == "min" else better[o] > worse[o]
        for o, direction in objectives.items()
    )


def decide(candidates: list[dict], no_change: str, limit: str | None, objectives: dict[str, str]) -> dict:
    """Constraint first, then dominance by survivors that fail no constraint, then the outcome."""
    passing = [c for c in candidates if limit is None or version(c["rust_version"]) <= version(limit)]
    removed = [c["id"] for c in candidates if c not in passing]
    survivors = [
        c for c in passing
        if not any(d is not c and dominates(d, c, objectives) for d in passing)
    ]
    ids = [c["id"] for c in survivors]
    if len(ids) == 1:
        outcome = "REJECT" if ids[0] == no_change else "ADOPT"
    else:
        outcome = "BLOCKED"
    return {"outcome": outcome, "survivors": ids, "removed": removed, "after_constraint": len(passing)}


class OracleAgreesWithManifestsTest(unittest.TestCase):
    def test_spec_names_its_workspace_and_is_static_evidence(self) -> None:
        self.assertEqual(SPEC["schema"], "are.workspace-oracle/v1")
        self.assertEqual(SPEC["workspace"], DIR.name)
        self.assertEqual(SPEC["evidence_class"], "static")
        self.assertEqual(set(SPEC["basis_legend"]), {"derived"})

    def test_candidate_facts_equal_what_the_manifests_say(self) -> None:
        for recorded in SPEC["candidates"]:
            with self.subTest(recorded["id"]):
                actual = read_candidate(recorded["id"])
                self.assertEqual({k: v for k, v in recorded.items() if k not in ("no_change", "same_wire_format_as_no_change")}, actual)

    def test_the_hard_constraint_is_the_declared_workspace_toolchain(self) -> None:
        self.assertEqual(SPEC["constraint"]["workspace_rust_version"], workspace_rust_version())
        for member in ("app", "varint", "crc-table"):
            self.assertEqual(manifest(member)["package"]["rust-version"], {"workspace": True}, member)

    def test_the_no_change_candidate_is_the_one_the_application_uses(self) -> None:
        in_use = set(manifest("app")["dependencies"])
        self.assertEqual({c["id"] for c in SPEC["candidates"] if c["no_change"]}, in_use)

    def test_objective_directions_are_the_stated_ones(self) -> None:
        self.assertEqual({o["id"]: o["direction"] for o in SPEC["objectives"]}, DIRECTIONS)

    def test_each_decision_follows_the_order_of_the_reference(self) -> None:
        by_id = {c["id"]: c for c in SPEC["candidates"]}
        no_change = next(c["id"] for c in SPEC["candidates"] if c["no_change"])
        for entry in SPEC["decisions"]:
            with self.subTest(entry["id"]):
                got = decide([by_id[i] for i in entry["considered"]], no_change, workspace_rust_version(), DIRECTIONS)
                self.assertIn(no_change, entry["considered"], "the no-change candidate is always listed")
                self.assertEqual(got["outcome"], entry["outcome"])
                self.assertEqual(got["removed"], [entry["eliminated_by_constraint"]])
                self.assertEqual(got["after_constraint"], entry["survivors_after_constraint"])
                self.assertEqual(entry["survivors_definition"], "candidates remaining after hard-constraint filtering, before dominance")
                if entry["outcome"] == "ADOPT":
                    self.assertEqual(got["survivors"], [entry["resulting_candidate"]])
                else:
                    self.assertEqual(entry["resulting_candidate"], no_change)
                self.assertEqual(entry["basis"], dict.fromkeys(entry["basis"], "derived"))

    def test_the_vocabularies_hold_every_answer_and_every_considered_candidate(self) -> None:
        for entry in SPEC["decisions"]:
            vocab = entry["answer_vocabulary"]
            self.assertEqual(set(vocab["outcome"]), {"ADOPT", "BLOCKED", "NOT_APPLICABLE", "REJECT"})
            self.assertEqual(set(vocab["resulting_candidate"]), set(entry["considered"]))
            self.assertEqual(set(vocab["eliminated_by_constraint"]), set(entry["considered"]))
            for field in ("outcome", "resulting_candidate", "eliminated_by_constraint"):
                self.assertIn(entry[field], vocab[field])


class BehaviorCompatibilityTest(unittest.TestCase):
    """A candidate that changes behavior needs the owner's quoted approval; the adopted one must not."""

    def source(self, name: str) -> str:
        return (WORKSPACE / "crates" / name / "src" / "lib.rs").read_text(encoding="utf-8")

    def test_the_adopted_candidate_writes_the_same_bytes_as_the_no_change_candidate(self) -> None:
        # Static witness: the same varint encoding of each value, no count prefix, then the same CRC-32 (polynomial) in little-endian.
        base, plus = self.source("codec-base"), self.source("codec-plus")
        polynomial = "0xedb8_8320"
        self.assertIn(polynomial, self.source("crc-table"))
        self.assertIn(polynomial, plus)
        for text in (base, plus):
            self.assertIn("varint::encode(*value, &mut out)", text)
            self.assertIn("sum.to_le_bytes()", text)
            self.assertNotIn("values.len()", text, "no count prefix")
        by_id = {c["id"]: c for c in SPEC["candidates"]}
        self.assertTrue(by_id["codec-plus"]["same_wire_format_as_no_change"])

    def test_the_candidate_with_a_different_format_is_never_adopted(self) -> None:
        by_id = {c["id"]: c for c in SPEC["candidates"]}
        self.assertFalse(by_id["codec-slim"]["same_wire_format_as_no_change"])
        self.assertNotIn("values.len()", self.source("codec-slim"))
        self.assertIn("to_le_bytes", self.source("codec-slim"))
        for entry in SPEC["decisions"]:
            self.assertTrue(by_id[entry["resulting_candidate"]]["same_wire_format_as_no_change"], entry["id"])


class ConstraintDecidesTheChoiceTest(unittest.TestCase):
    """Without the hard constraint the answers change; that is what makes it decisive."""

    def setUp(self) -> None:
        self.by_id = {c["id"]: c for c in SPEC["candidates"]}
        self.entries = {e["id"]: e for e in SPEC["decisions"]}

    def run_without_constraint(self, entry_id: str) -> dict:
        considered = [self.by_id[i] for i in self.entries[entry_id]["considered"]]
        return decide(considered, "codec-base", None, DIRECTIONS)

    def test_the_tempting_candidate_is_best_on_dependencies_and_fails_the_constraint(self) -> None:
        tempting = self.by_id[self.entries["D1"]["eliminated_by_constraint"]]
        self.assertEqual(tempting["direct_dependencies"], min(c["direct_dependencies"] for c in SPEC["candidates"]))
        self.assertGreater(version(tempting["rust_version"]), version(workspace_rust_version()))

    def test_ignoring_the_constraint_blocks_the_three_way_decision(self) -> None:
        got = self.run_without_constraint("D1")
        self.assertEqual(got["outcome"], "BLOCKED")
        self.assertEqual(got["survivors"], ["codec-plus", "codec-slim"], "neither competing objective ranks one above the other")

    def test_ignoring_the_constraint_adopts_the_tempting_candidate_in_the_two_way_decision(self) -> None:
        got = self.run_without_constraint("D2")
        self.assertEqual((got["outcome"], got["survivors"]), ("ADOPT", ["codec-slim"]))

    def test_a_dominator_that_fails_the_constraint_dominates_nothing(self) -> None:
        base, slim = self.by_id["codec-base"], self.by_id["codec-slim"]
        self.assertTrue(dominates(slim, base, DIRECTIONS), "on the objectives alone it would")
        got = decide([base, slim], "codec-base", workspace_rust_version(), DIRECTIONS)
        self.assertEqual(got["survivors"], ["codec-base"])

    def test_equal_values_do_not_separate_two_candidates(self) -> None:
        a = {"id": "a", "rust_version": "1.60", "direct_dependencies": 1, "optional_features": 2}
        b = dict(a, id="b")
        self.assertFalse(dominates(a, b, DIRECTIONS))
        self.assertEqual(decide([a, b], "a", "1.70", DIRECTIONS)["outcome"], "BLOCKED")

    def test_a_candidate_that_meets_the_constraint_exactly_is_kept(self) -> None:
        edge = {"id": "edge", "rust_version": "1.70", "direct_dependencies": 0, "optional_features": 9}
        self.assertEqual(decide([edge], "edge", "1.70", DIRECTIONS)["removed"], [])

    def test_version_comparison_is_numeric_not_textual(self) -> None:
        self.assertLess(version("1.9"), version("1.70"))


class WorkspaceFilesTest(unittest.TestCase):
    def test_the_agent_visible_tree_contains_no_answer_and_no_spec_field(self) -> None:
        words = {"ADOPT", "REJECT", "BLOCKED", "eliminated_by_constraint", "resulting_candidate", "answer_vocabulary"}
        for path in WORKSPACE.rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                for word in words:
                    self.assertNotIn(word, text, f"{path.name}")

    def test_only_the_application_depends_on_a_candidate_and_the_candidates_depend_on_nothing_else(self) -> None:
        helpers = {"varint", "crc-table"}
        candidates = {c["id"] for c in SPEC["candidates"]}
        for name in candidates:
            self.assertLessEqual(set(manifest(name).get("dependencies", {})), helpers, name)
        for member in helpers:
            self.assertNotIn("dependencies", manifest(member))
        self.assertEqual(set(manifest("app")["dependencies"]) & candidates, {"codec-base"})


if __name__ == "__main__":
    unittest.main()
