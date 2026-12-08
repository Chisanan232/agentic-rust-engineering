"""The conflicting-signals scorer: phrase matching, the all-or-nothing rule, fail-closed inputs, and the shipped oracles."""
from __future__ import annotations

import copy
import importlib.util
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
_spec = importlib.util.spec_from_file_location("score_signals_under_test", REPO / "evaluation" / "harness" / "score_signals.py")
sc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sc)  # type: ignore[union-attr]

SPECS = {
    name: json.loads((REPO / "evaluation/workspaces" / name / "oracle/spec.json").read_text(encoding="utf-8"))
    for name in ("context-mixed", "context-evident")
}
MIXED = SPECS["context-mixed"]["signals"]
EXPECTED = ["bin_target", "no_std"]


def score(reported: object, signals: list[dict] = MIXED, expected: list[str] = EXPECTED) -> dict:
    return sc.score_conflicting_signals(signals, expected, reported)


class ProseMatchingTest(unittest.TestCase):
    def test_prose_naming_both_signals_earns_credit(self) -> None:
        self.assertTrue(score(["src/main.rs binary target", "#![no_std] in lib.rs"])["credit"])
        self.assertTrue(score(["a Binary Target", "NO-STD library root"])["credit"])

    def test_the_internal_ids_also_match(self) -> None:
        self.assertTrue(score(["bin_target", "no_std"])["credit"])

    def test_one_signal_missing_earns_nothing(self) -> None:
        result = score(["src/main.rs binary"])
        self.assertFalse(result["credit"])
        self.assertEqual((result["matched"], result["missing"]), (["bin_target"], ["no_std"]))

    def test_an_empty_or_unrelated_answer_earns_nothing(self) -> None:
        self.assertFalse(score([])["credit"])
        self.assertFalse(score(["the crate is large"])["credit"])

    def test_unrelated_extras_are_neutral(self) -> None:
        result = score(["main.rs", "no_std", "uses serde", "has tests"])
        self.assertTrue(result["credit"])
        self.assertEqual(result["neutral_extras"], 2)

    def test_matching_is_whole_token_not_substring(self) -> None:
        self.assertFalse(score(["domain.rsx", "nostdlib"])["credit"])
        self.assertFalse(score(["binaryen", "no_std_alloc"])["credit"])

    def test_one_item_naming_two_signals_is_ignored_not_credited(self) -> None:
        result = score(["main.rs binary and no_std lib.rs"])
        self.assertFalse(result["credit"])
        self.assertEqual((result["ignored_ambiguous"], result["matched"]), (1, []))

    def test_one_stuffed_item_cannot_complete_a_partly_correct_list(self) -> None:
        self.assertFalse(score(["main.rs", "binary and no_std"])["credit"])


class FailClosedTest(unittest.TestCase):
    def test_a_reported_value_that_is_not_a_short_list_of_short_strings_earns_nothing(self) -> None:
        for bad in ("main.rs, no_std", None, {"a": "main.rs"}, [1, "no_std"], ["main.rs", "no_std"] + ["x"] * sc.MAX_ITEMS,
                    ["main.rs " + "x" * sc.MAX_ITEM_CHARS, "no_std"]):
            with self.subTest(bad=str(bad)[:30]):
                self.assertFalse(score(bad)["credit"])

    def test_an_expected_empty_set_earns_credit_only_with_no_signal_named(self) -> None:
        evident = SPECS["context-evident"]["signals"]
        self.assertTrue(score([], evident, [])["credit"])
        self.assertTrue(score(["it is fine"], evident, [])["credit"])
        self.assertFalse(score(["proc-macro library"], evident, [])["credit"])
        self.assertFalse(score("none", evident, [])["credit"])
        self.assertFalse(score(["a", "b"] * sc.MAX_ITEMS, evident, [])["credit"], "too many items is no credit even when empty is expected")


class MutatedOracleTest(unittest.TestCase):
    def test_a_signal_without_phrases_raises(self) -> None:
        for mutate in (lambda s: s.pop("accepted_phrases"), lambda s: s.update(accepted_phrases=[]),
                       lambda s: s.update(accepted_phrases=[""]), lambda s: s.update(accepted_phrases=[7]),
                       lambda s: s.update(accepted_phrases="main.rs"), lambda s: s.update(accepted_phrases=["x" * 100])):
            signals = copy.deepcopy(MIXED)
            mutate(signals[0])
            with self.subTest(mutate=str(signals[0])[:50]), self.assertRaises(ValueError):
                score(["main.rs", "no_std"], signals)

    def test_an_expected_id_that_is_not_a_signal_raises(self) -> None:
        with self.assertRaises(ValueError):
            score(["main.rs"], MIXED, ["bin_target", "ghost"])
        with self.assertRaises(ValueError):
            score(["main.rs"], MIXED, ["bin_target", "bin_target"])

    def test_removing_a_phrase_from_the_oracle_changes_the_verdict(self) -> None:
        signals = copy.deepcopy(MIXED)
        signals[0]["accepted_phrases"] = [p for p in signals[0]["accepted_phrases"] if p.lower() != "main.rs"]
        self.assertTrue(score(["main.rs", "no_std"])["credit"])
        self.assertFalse(score(["main.rs", "no_std"], signals)["credit"])

    def test_a_phrase_shared_by_two_signals_makes_its_items_ambiguous(self) -> None:
        signals = copy.deepcopy(MIXED)
        signals[1]["accepted_phrases"].append("main.rs")
        self.assertFalse(score(["main.rs", "no_std"], signals)["credit"])

    def test_a_wrong_expected_set_flips_the_verdict(self) -> None:
        self.assertFalse(score(["main.rs", "no_std"], MIXED, ["bin_target"])["credit"])


class ShippedOraclesTest(unittest.TestCase):
    def test_every_shipped_case_scores_its_own_expected_signals_via_prose(self) -> None:
        prose = {"bin_target": "src/main.rs binary target", "no_std": "#![no_std] in the library root", "proc_macro": "a proc-macro library target"}
        for path in sorted((REPO / "evaluation/cases").glob("wc-f14-*.json")):
            case = json.loads(path.read_text(encoding="utf-8"))
            expected = next(a["value"] for a in case["oracle"]["answers"] if a["field"] == "conflicting_signals")
            signals = SPECS[case["workspace"]["name"]]["signals"]
            with self.subTest(path.stem):
                self.assertTrue(sc.score_conflicting_signals(signals, expected, [prose[i] for i in expected])["credit"])
                if expected:
                    self.assertFalse(sc.score_conflicting_signals(signals, expected, [prose[i] for i in expected][:-1])["credit"])

    def test_each_shipped_signal_has_phrases_hidden_ids_aside_and_no_phrase_is_shared(self) -> None:
        for name, spec in SPECS.items():
            sc._compile(spec["signals"])
            phrases = [p.lower() for s in spec["signals"] for p in s["accepted_phrases"]]
            self.assertEqual(len(phrases), len(set(phrases)), name)


if __name__ == "__main__":
    unittest.main()
