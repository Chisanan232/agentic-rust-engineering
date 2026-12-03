"""Decision-record schema: fixtures plus the reader-side rules the schema description documents.

JSON Schema cannot express cross-field rules (label uniqueness, references, interval order,
dominance, disqualification of the chosen candidate). `check_record` below makes them
executable for tests only; it is not shipped.
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import check_schemas as cs  # noqa: E402

SCHEMAS = REPO / "schemas"
FIXTURES = SCHEMAS / "fixtures" / "decision-record" / "v1"
NAME = "decision-record.v1.json"
FORBIDDEN_FIELDS = {"score", "weight", "rank", "verdict"}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def schema_errors(record: object) -> list[str]:
    schemas = {NAME: load(SCHEMAS / NAME), "common.v1.json": load(SCHEMAS / "common.v1.json")}
    return cs.validate(record, schemas[NAME], cs.make_loader(schemas, NAME), 0, NAME)


def separated(direction: str, better: list, worse: list) -> bool:
    """Strictly beyond the measured spread; touching intervals are not separated."""
    return better[1] < worse[0] if direction == "min" else better[0] > worse[1]


def check_record(rec: dict) -> list[str]:
    """Return the rule ids a schema-valid record violates."""
    found: set[str] = set()
    labels = [c["label"] for c in rec["candidates"]]
    known = set(labels)
    for group in ("candidates", "constraints", "objectives"):
        names = [x["label"] for x in rec[group]]
        if len(set(names)) != len(names):
            found.add(f"duplicate-{group}-label")
    if rec["no_change_candidate"] not in known:
        found.add("no-change-candidate-unknown")
    if "chosen" in rec and rec["chosen"] not in known:
        found.add("chosen-unknown")
    dominated = {c["label"]: c["dominated_by"] for c in rec["candidates"]}
    if any(d not in known for ds in dominated.values() for d in ds):
        found.add("dominated-by-unknown")
    results: dict[tuple[str, str], str] = {}
    for con in rec["constraints"]:
        refs = [r["candidate"] for r in con["results"]]
        if set(refs) != known or len(refs) != len(known):
            found.add("constraint-coverage")
        results.update({(con["label"], r["candidate"]): r["result"] for r in con["results"]})
    meas: dict[tuple[str, str], list | None] = {}
    for ob in rec["objectives"]:
        refs = [x["candidate"] for x in ob["measurements"]]
        if set(refs) != known or len(refs) != len(known):
            found.add("measurement-coverage")
        for x in ob["measurements"]:
            iv = x.get("interval")
            if iv is not None and iv[0] > iv[1]:
                found.add("interval-reversed")
            meas[(ob["label"], x["candidate"])] = iv
    for c, ds in dominated.items():
        for d in ds:
            if d == c:
                found.add("dominated-by-self")
            for ob in rec["objectives"]:
                a, b = meas.get((ob["label"], d)), meas.get((ob["label"], c))
                if a is None or b is None:
                    found.add("dominance-without-measurement")
                elif not separated(ob["direction"], a, b):
                    found.add("dominance-not-separated")
            if not rec["objectives"]:
                found.add("dominance-without-measurement")
    if rec["outcome"] == "ADOPT" and rec["chosen"] in known:
        ch = rec["chosen"]
        verdicts = [results.get((con["label"], ch)) for con in rec["constraints"]]
        if "fail" in verdicts:
            found.add("chosen-fails-constraint")
        if "unknown" in verdicts:
            found.add("chosen-has-unknown-constraint")
        if dominated[ch]:
            found.add("chosen-is-dominated")
        survivors = [c for c in labels if not dominated[c]
                     and all(results.get((con["label"], c)) != "fail" for con in rec["constraints"])]
        if len(survivors) > 1 and not rec.get("approvals"):
            found.add("several-survivors-without-approval")
    return sorted(found)


def fixtures(kind: str) -> list[Path]:
    return sorted((FIXTURES / kind).glob("*.json"))


class FixtureTest(unittest.TestCase):
    def test_enough_fixtures_exist(self) -> None:
        self.assertGreaterEqual(len(fixtures("valid")), 8)
        self.assertGreaterEqual(len(fixtures("invalid")), 30)

    def test_valid_fixtures_satisfy_schema_and_reader_rules(self) -> None:
        for path in fixtures("valid"):
            with self.subTest(path.name):
                rec = load(path)
                self.assertEqual(schema_errors(rec), [])
                self.assertEqual(check_record(rec), [])

    def test_invalid_fixtures_are_schema_errors(self) -> None:
        for path in fixtures("invalid"):
            with self.subTest(path.name):
                self.assertNotEqual(schema_errors(load(path)), [])

    def test_valid_fixtures_cover_every_outcome_path_documented(self) -> None:
        recs = [load(p) for p in fixtures("valid")]
        self.assertTrue(any(r["outcome"] == "BLOCKED" and r["reason_code"] == "insufficient_evidence" for r in recs))
        self.assertTrue(any(r.get("chosen") == r["no_change_candidate"] for r in recs))
        self.assertTrue(any(r.get("approvals") for r in recs))
        self.assertTrue(any(len(r["candidates"]) == 1 for r in recs))
        self.assertTrue(any(o["direction"] == "max" for r in recs for o in r["objectives"]))

    def test_no_score_weight_rank_or_verdict_name_exists_in_the_schema(self) -> None:
        text = (SCHEMAS / NAME).read_text(encoding="utf-8")
        for word in FORBIDDEN_FIELDS:
            self.assertNotIn(f'"{word}"', text)


class ReaderRuleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.base = load(FIXTURES / "valid" / "adopt-after-dominance.json")

    def crafted(self, mutate) -> dict:
        rec = copy.deepcopy(self.base)
        mutate(rec)
        self.assertEqual(schema_errors(rec), [], "a reader-side violation must be schema-valid")
        return rec

    def assert_violates(self, rule: str, mutate) -> None:
        self.assertIn(rule, check_record(self.crafted(mutate)))

    def test_duplicate_labels(self) -> None:
        self.assert_violates("duplicate-candidates-label", lambda r: r["candidates"].append({"label": "smallvec", "dominated_by": []}))
        self.assert_violates("duplicate-constraints-label", lambda r: r["constraints"].append(copy.deepcopy(r["constraints"][0])))
        self.assert_violates("duplicate-objectives-label", lambda r: r["objectives"].append(copy.deepcopy(r["objectives"][0])))

    def test_unknown_references(self) -> None:
        self.assert_violates("no-change-candidate-unknown", lambda r: r.__setitem__("no_change_candidate", "ghost"))
        self.assert_violates("chosen-unknown", lambda r: r.__setitem__("chosen", "ghost"))
        self.assert_violates("dominated-by-unknown", lambda r: r["candidates"][0].__setitem__("dominated_by", ["ghost"]))

    def test_coverage_of_candidates(self) -> None:
        self.assert_violates("constraint-coverage", lambda r: r["constraints"][0]["results"].pop())
        self.assert_violates("constraint-coverage", lambda r: r["constraints"][0]["results"].append(copy.deepcopy(r["constraints"][0]["results"][0])))
        self.assert_violates("measurement-coverage", lambda r: r["objectives"][0]["measurements"].pop())

    def test_interval_order(self) -> None:
        self.assert_violates("interval-reversed", lambda r: r["objectives"][0]["measurements"][0].__setitem__("interval", [951, 900]))

    def test_dominance_rules(self) -> None:
        self.assert_violates("dominated-by-self", lambda r: r["candidates"][0].__setitem__("dominated_by", ["keep-vec"]))
        self.assert_violates("dominance-not-separated", lambda r: r["objectives"][0]["measurements"][0].__setitem__("interval", [400, 450]))
        touching = lambda r: r["objectives"][0]["measurements"][0].__setitem__("interval", [450, 500])  # noqa: E731
        self.assert_violates("dominance-not-separated", touching)

        def unmeasured(r: dict) -> None:
            r["objectives"][0]["measurements"][0] = {"candidate": "keep-vec", "not_measured": True}
        self.assert_violates("dominance-without-measurement", unmeasured)

        def unmeasured_dominator(r: dict) -> None:
            r["objectives"][0]["measurements"][1] = {"candidate": "smallvec", "not_measured": True}
        self.assert_violates("dominance-without-measurement", unmeasured_dominator)

    def test_chosen_candidate_rules(self) -> None:
        def fail(r: dict) -> None:
            r["constraints"][0]["results"][1]["result"] = "fail"
        self.assert_violates("chosen-fails-constraint", fail)

        def unknown(r: dict) -> None:
            r["constraints"][0]["results"][1]["result"] = "unknown"
        self.assert_violates("chosen-has-unknown-constraint", unknown)
        self.assert_violates("chosen-is-dominated", lambda r: r.__setitem__("chosen", "keep-vec"))

    def test_several_survivors_need_a_recorded_approval(self) -> None:
        def two_survivors(r: dict) -> None:
            r["candidates"][0]["dominated_by"] = []
            for ob in r["objectives"]:
                ob["measurements"][0]["interval"], ob["measurements"][1]["interval"] = [400, 700], [500, 800]
        self.assert_violates("several-survivors-without-approval", two_survivors)

        def with_approval(r: dict) -> None:
            two_survivors(r)
            r["approvals"] = [{"approver": "maintainer", "subject": "priority", "quote": "latency first"}]
        self.assertEqual(check_record(self.crafted(with_approval)), [])


if __name__ == "__main__":
    unittest.main()
