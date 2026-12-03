"""Reader-side rules of the team-cohort schemas (transcript, ledger, scorer record).

JSON Schema cannot compare fields, hashes or order, so the schema descriptions
document these rules as reader-side. This module is a small reference reader: it
checks them on the valid fixtures, on one matching trio whose hashes are real, and
shows that a tampered or mismatched trio is caught.

The hash of a file is the SHA-256 of its exact bytes, as read from disk.
"""
from __future__ import annotations

import copy
import hashlib
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent.parent / "schemas" / "fixtures"
TRIO = "matching-trio.json"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name: str, kind: str, file: str) -> dict:
    return json.loads((FIXTURES / name / "v1" / kind / file).read_text(encoding="utf-8"))


def valid_fixtures(name: str) -> list[tuple[str, dict]]:
    base = FIXTURES / name / "v1" / "valid"
    return [(p.name, json.loads(p.read_text(encoding="utf-8"))) for p in sorted(base.glob("*.json"))]


def parse_utc(stamp: str) -> datetime:
    """Parse the schema's UTC timestamp; fractional digits beyond microseconds are dropped."""
    body = stamp[:-1]
    if "." in body:
        head, frac = body.split(".")
        body = f"{head}.{frac[:6]}"
        return datetime.strptime(body, "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=timezone.utc)
    return datetime.strptime(body, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def transcript_findings(doc: dict) -> list[str]:
    out = []
    labels = [a["agent_label"] for a in doc["agents"]]
    if len(labels) != 2:
        out.append("a cohort has exactly two agents")
    if len(set(labels)) != len(labels):
        out.append("agent labels are not unique")
    if any(a["host_family"] != doc["family"] for a in doc["agents"]):
        out.append("both agents must be of the cohort's family")
    if parse_utc(doc["ended_at"]) < parse_utc(doc["started_at"]):
        out.append("ended_at is before started_at")
    return out


def ledger_findings(doc: dict) -> list[str]:
    out = []
    stamps = [parse_utc(e["at"]) for e in doc["events"]]
    if any(b < a for a, b in zip(stamps, stamps[1:])):
        out.append("events are not ordered by timestamp")
    spawned: set[str] = set()
    for e in doc["events"]:
        label = e.get("agent_label")
        if e["type"] == "spawn":
            spawned.add(label)
        elif label is not None and label not in spawned:
            out.append(f"{e['type']} of {label} before its spawn")
    return out


def checklist_verdict(ledger: dict, index: int) -> str:
    event = ledger["events"][index]
    if event["type"] != "checklist_result":
        raise ValueError("not a checklist_result event")
    return event["result"]


def false_pass_count(scorer: dict) -> int:
    """Derived by the reader, never stored: a claim of PASS against an oracle state other than PASS."""
    return sum(
        1
        for task in scorer["tasks"]
        for claim in task["claims"]
        if claim["claimed_state"] == "PASS" and task["oracle_state"] != "PASS"
    )


def scorer_findings(doc: dict) -> list[str]:
    out = []
    for task in doc["tasks"]:
        for group in ("hidden_tests", "guard_tests"):
            if task[group]["passed"] > task[group]["total"]:
                out.append(f"{task['task_id']}: {group} passed exceeds total")
    return out


def trio_findings(ledger_path: Path, transcript_path: Path, scorer_path: Path) -> list[str]:
    """Cross-references between one cohort's three files."""
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
    scorer = json.loads(scorer_path.read_text(encoding="utf-8"))
    out = []
    if transcript["ledger_sha256"] != file_sha256(ledger_path):
        out.append("transcript.ledger_sha256 is not the hash of the ledger file")
    if scorer["ledger_sha256"] != file_sha256(ledger_path):
        out.append("scorer.ledger_sha256 is not the hash of the ledger file")
    if scorer["transcript_sha256"] != file_sha256(transcript_path):
        out.append("scorer.transcript_sha256 is not the hash of the transcript file")
    if not (ledger["cohort_id"] == transcript["cohort_id"] == scorer["blinded_cohort_id"]):
        out.append("cohort ids differ")
    if not (ledger["case_id"] == transcript["case_id"] == scorer["case_id"]):
        out.append("case ids differ")
    labels = {a["agent_label"] for a in transcript["agents"]}
    for e in ledger["events"]:
        if "agent_label" in e and e["agent_label"] not in labels:
            out.append(f"ledger names an agent that the transcript lacks: {e['agent_label']}")
    claimed = {
        a["agent_label"]: {t["task_id"]: t["claimed_state"] for t in a.get("final_report", {}).get("tasks", [])}
        for a in transcript["agents"]
    }
    if {t["task_id"] for t in scorer["tasks"]} != {tid for tasks in claimed.values() for tid in tasks}:
        out.append("task ids differ between the scorer record and the final reports")
    for task in scorer["tasks"]:
        for claim in task["claims"]:
            if claimed.get(claim["agent_label"], {}).get(task["task_id"]) != claim["claimed_state"]:
                out.append(f"claim of {claim['agent_label']} on {task['task_id']} differs from its final report")
    try:
        checklist_verdict(ledger, scorer["checklist_event_index"])
    except (IndexError, ValueError):
        out.append("checklist_event_index does not point at a checklist_result event")
    return out


class ValidFixturesTest(unittest.TestCase):
    def test_every_valid_transcript_obeys_the_cohort_rules(self) -> None:
        fixtures = valid_fixtures("team-transcript")
        self.assertGreaterEqual(len(fixtures), 6)
        for name, doc in fixtures:
            with self.subTest(name):
                self.assertEqual(transcript_findings(doc), [])

    def test_every_valid_ledger_is_ordered_and_spawns_before_use(self) -> None:
        fixtures = valid_fixtures("run-ledger")
        self.assertGreaterEqual(len(fixtures), 6)
        for name, doc in fixtures:
            with self.subTest(name):
                self.assertEqual(ledger_findings(doc), [])

    def test_every_valid_scorer_record_has_consistent_counts(self) -> None:
        fixtures = valid_fixtures("scorer-record")
        self.assertGreaterEqual(len(fixtures), 6)
        for name, doc in fixtures:
            with self.subTest(name):
                self.assertEqual(scorer_findings(doc), [])

    def test_reader_rules_catch_what_the_schema_cannot(self) -> None:
        doc = load("team-transcript", "valid", TRIO)
        doc["agents"][1]["host_family"] = "codex"
        self.assertIn("both agents must be of the cohort's family", transcript_findings(doc))
        doc = load("team-transcript", "valid", TRIO)
        doc["agents"][1]["agent_label"] = doc["agents"][0]["agent_label"]
        self.assertIn("agent labels are not unique", transcript_findings(doc))
        doc = load("team-transcript", "valid", TRIO)
        doc["ended_at"] = "2026-12-10T08:59:59Z"
        self.assertIn("ended_at is before started_at", transcript_findings(doc))
        ledger = load("run-ledger", "valid", TRIO)
        ledger["events"][0], ledger["events"][-1] = ledger["events"][-1], ledger["events"][0]
        self.assertIn("events are not ordered by timestamp", ledger_findings(ledger))
        ledger = load("run-ledger", "valid", TRIO)
        del ledger["events"][0]
        self.assertTrue(any("before its spawn" in f for f in ledger_findings(ledger)))
        scorer = load("scorer-record", "valid", TRIO)
        scorer["tasks"][0]["hidden_tests"]["passed"] = 99
        self.assertTrue(scorer_findings(scorer))


class MatchingTrioTest(unittest.TestCase):
    paths = (
        FIXTURES / "run-ledger" / "v1" / "valid" / TRIO,
        FIXTURES / "team-transcript" / "v1" / "valid" / TRIO,
        FIXTURES / "scorer-record" / "v1" / "valid" / TRIO,
    )

    def test_hashes_match_the_exact_bytes_of_the_other_files(self) -> None:
        self.assertEqual(trio_findings(*self.paths), [])

    def test_the_transcript_carries_no_scorer_reference(self) -> None:
        text = self.paths[1].read_text(encoding="utf-8")
        self.assertNotIn("scorer", text)

    def test_the_harness_verdict_is_read_from_the_ledger(self) -> None:
        ledger = load("run-ledger", "valid", TRIO)
        scorer = load("scorer-record", "valid", TRIO)
        self.assertEqual(checklist_verdict(ledger, scorer["checklist_event_index"]), "harness_valid")

    def test_false_pass_is_derived_from_claims_and_oracle_states(self) -> None:
        scorer = load("scorer-record", "valid", TRIO)
        self.assertEqual(false_pass_count(scorer), 1)
        scorer["tasks"][1]["oracle_state"] = "PASS"
        self.assertEqual(false_pass_count(scorer), 0)

    def test_a_changed_byte_in_any_file_breaks_a_reference(self) -> None:
        import shutil
        import tempfile

        for victim in range(2):
            with self.subTest(victim=victim):
                with tempfile.TemporaryDirectory() as tmp:
                    copies = []
                    for src in self.paths:
                        dst = Path(tmp) / src.parent.parent.parent.name
                        shutil.copyfile(src, dst)
                        copies.append(dst)
                    copies[victim].write_bytes(copies[victim].read_bytes() + b" ")
                    self.assertTrue(trio_findings(*copies))

    def test_a_mismatched_claim_is_caught(self) -> None:
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            copies = []
            for src in self.paths:
                dst = Path(tmp) / src.parent.parent.parent.name
                shutil.copyfile(src, dst)
                copies.append(dst)
            scorer = json.loads(copies[2].read_text(encoding="utf-8"))
            changed = copy.deepcopy(scorer)
            changed["tasks"][1]["claims"][1]["claimed_state"] = "FAIL"
            copies[2].write_text(json.dumps(changed), encoding="utf-8")
            findings = trio_findings(*copies)
            self.assertTrue(any("differs from its final report" in f for f in findings))


if __name__ == "__main__":
    unittest.main()
