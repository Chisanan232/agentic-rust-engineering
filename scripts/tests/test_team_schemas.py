"""Reader-side rules of the team-cohort schemas (transcript, ledger, scorer record).

JSON Schema cannot compare fields, hashes or order, so the schema descriptions
document these rules as reader-side. The one implementation lives in the runner
(evaluation/runner/are_eval.py, `grade-team`); this module checks it on the valid
fixtures, on one matching trio whose hashes are real, and shows that a tampered or
mismatched trio is caught.

The hash of a file is the SHA-256 of its exact bytes, as read from disk.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCHEMAS = REPO / "schemas"
FIXTURES = SCHEMAS / "fixtures"
TRIO = "matching-trio.json"

_spec = importlib.util.spec_from_file_location("are_eval_for_team_schemas", REPO / "evaluation" / "runner" / "are_eval.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)  # type: ignore[union-attr]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name: str, kind: str, file: str) -> dict:
    return json.loads((FIXTURES / name / "v1" / kind / file).read_text(encoding="utf-8"))


def valid_fixtures(name: str) -> list[tuple[str, dict]]:
    base = FIXTURES / name / "v1" / "valid"
    return [(p.name, json.loads(p.read_text(encoding="utf-8"))) for p in sorted(base.glob("*.json"))]


def transcript_findings(doc: dict) -> list[str]:
    return [rule for rule, _ in ev.team_transcript_findings(doc)]


def may_be_reported_as_real_agent_run(transcript: dict) -> bool:
    """The ledger and scorer record inherit the class through the hashes that bind them to the transcript."""
    return transcript["evidence_class"] == "real_agent_run"


def protocol_findings(ledger: dict) -> list[str]:
    return [rule for rule, _ in ev.team_protocol_findings(ledger)]


def ledger_findings(doc: dict) -> list[str]:
    return [rule for rule, _ in ev.team_ledger_findings(doc)]


def checklist_verdict(ledger: dict, index: int) -> str:
    event = ev.checklist_event(ledger, index)
    if event is None:
        raise ValueError("not a checklist_result event")
    return event["result"]


def false_pass_count(scorer: dict) -> int:
    """Derived by the reader, never stored."""
    return ev.cohort_scores(scorer)["false_pass"]["numerator"]


def scorer_findings(doc: dict) -> list[str]:
    return [rule for rule, _ in ev.team_scorer_findings(doc)]


def trio_findings(ledger_path: Path, transcript_path: Path, scorer_path: Path) -> list[str]:
    """Cross-references between one cohort's three files, read once as exact bytes."""
    blobs = {"ledger": ledger_path.read_bytes(), "transcript": transcript_path.read_bytes(), "scorer": scorer_path.read_bytes()}
    docs = {kind: json.loads(data) for kind, data in blobs.items()}
    hashes = {kind: hashlib.sha256(data).hexdigest() for kind, data in blobs.items()}
    return [rule for rule, _ in ev.team_trio_findings(docs["ledger"], docs["transcript"], docs["scorer"], hashes)]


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

    def test_only_the_warm_cache_fixture_departs_from_the_protocol(self) -> None:
        for name, doc in valid_fixtures("run-ledger"):
            with self.subTest(name):
                expected = name == "warm-cache-zero-load.json"
                self.assertEqual(bool(protocol_findings(doc)), expected)

    def test_every_valid_scorer_record_has_consistent_counts(self) -> None:
        fixtures = valid_fixtures("scorer-record")
        self.assertGreaterEqual(len(fixtures), 6)
        for name, doc in fixtures:
            with self.subTest(name):
                self.assertEqual(scorer_findings(doc), [])

    def test_reader_rules_catch_what_the_schema_cannot(self) -> None:
        doc = load("team-transcript", "valid", TRIO)
        doc["agents"][1]["host_family"] = "codex"
        self.assertIn("team-family-mismatch", transcript_findings(doc))
        doc = load("team-transcript", "valid", TRIO)
        doc["agents"][1]["agent_label"] = doc["agents"][0]["agent_label"]
        self.assertIn("team-agent-label-duplicate", transcript_findings(doc))
        doc = load("team-transcript", "valid", TRIO)
        doc["ended_at"] = "2026-12-10T08:59:59Z"
        self.assertIn("team-time-reversed", transcript_findings(doc))
        ledger = load("run-ledger", "valid", TRIO)
        ledger["events"][0], ledger["events"][-1] = ledger["events"][-1], ledger["events"][0]
        self.assertIn("team-events-unordered", ledger_findings(ledger))
        ledger = load("run-ledger", "valid", TRIO)
        del ledger["events"][0]
        self.assertIn("team-event-before-spawn", ledger_findings(ledger))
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

    def _mutated(self, which: int, mutate) -> list[str]:
        """Copy the trio, change one parsed file with `mutate`, and return the reader's findings."""
        with tempfile.TemporaryDirectory() as tmp:
            copies = []
            for src in self.paths:
                dst = Path(tmp) / src.parent.parent.parent.name
                shutil.copyfile(src, dst)
                copies.append(dst)
            doc = json.loads(copies[which].read_text(encoding="utf-8"))
            mutate(doc)
            copies[which].write_text(json.dumps(doc), encoding="utf-8")
            return trio_findings(*copies)

    def test_a_changed_byte_in_any_file_breaks_a_reference(self) -> None:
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

    def assertFinding(self, findings: list[str], fragment: str) -> None:
        self.assertTrue(any(fragment in f for f in findings), f"{fragment!r} not in {findings}")

    def test_a_mismatched_claim_is_caught(self) -> None:
        def mutate(doc: dict) -> None:
            doc["tasks"][1]["claims"][1]["claimed_state"] = "FAIL"

        self.assertFinding(self._mutated(2, mutate), "trio-claim-differs-from-report")

    def test_a_cohort_id_mismatch_is_caught(self) -> None:
        self.assertFinding(self._mutated(0, lambda d: d.update(cohort_id="zz9y8x")), "trio-cohort-id-mismatch")
        self.assertFinding(self._mutated(2, lambda d: d.update(blinded_cohort_id="zz9y8x")), "trio-cohort-id-mismatch")

    def test_a_case_id_mismatch_is_caught(self) -> None:
        self.assertFinding(self._mutated(1, lambda d: d.update(case_id="other-case")), "trio-case-id-mismatch")

    def test_a_ledger_label_unknown_to_the_transcript_is_caught(self) -> None:
        def mutate(doc: dict) -> None:
            doc["events"].insert(-1, {"at": "2026-12-10T09:41:45Z", "type": "network_failure_signal", "agent_label": "zz9y8x"})

        self.assertFinding(self._mutated(0, mutate), "trio-ledger-unknown-agent")

    def test_a_task_id_set_mismatch_is_caught(self) -> None:
        self.assertFinding(self._mutated(2, lambda d: d["tasks"][1].update(task_id="task-9")), "trio-task-set-mismatch")

    def test_a_bad_checklist_event_index_is_caught(self) -> None:
        self.assertFinding(self._mutated(2, lambda d: d.update(checklist_event_index=0)), "trio-checklist-index-invalid")
        self.assertFinding(self._mutated(2, lambda d: d.update(checklist_event_index=999)), "trio-checklist-index-invalid")

    def test_a_cap_exit_needs_the_matching_harness_stop(self) -> None:
        def mutate(doc: dict) -> None:
            doc["agents"][0]["exit_reason"] = "token_cap"

        self.assertFinding(self._mutated(1, mutate), "trio-cap-exit-without-stop")

        def with_stop(doc: dict) -> None:
            doc["events"].insert(-1, {"at": "2026-12-10T09:41:45Z", "type": "stop_started_by_harness", "reason": "token_threshold"})

        with tempfile.TemporaryDirectory() as tmp:
            copies = []
            for src in self.paths:
                dst = Path(tmp) / src.parent.parent.parent.name
                shutil.copyfile(src, dst)
                copies.append(dst)
            for which, fn in ((1, mutate), (0, with_stop)):
                doc = json.loads(copies[which].read_text(encoding="utf-8"))
                fn(doc)
                copies[which].write_text(json.dumps(doc), encoding="utf-8")
            self.assertNotIn("trio-cap-exit-without-stop", trio_findings(*copies))


class ReaderRuleTest(unittest.TestCase):
    def test_a_simulated_or_synthetic_cohort_is_never_a_real_agent_run(self) -> None:
        classes = {name: may_be_reported_as_real_agent_run(doc) for name, doc in valid_fixtures("team-transcript")}
        self.assertTrue(classes["matching-trio.json"])
        self.assertFalse(classes["simulated-stub-agents.json"])
        self.assertFalse(classes["synthetic-evidence.json"])

    def test_duplicate_task_ids_in_a_final_report_are_caught(self) -> None:
        doc = load("team-transcript", "valid", TRIO)
        doc["agents"][0]["final_report"]["tasks"][1]["task_id"] = doc["agents"][0]["final_report"]["tasks"][0]["task_id"]
        self.assertIn("team-final-report-duplicate-task", transcript_findings(doc))

    def test_a_pass_oracle_state_must_agree_with_the_counts(self) -> None:
        scorer = load("scorer-record", "valid", TRIO)
        scorer["tasks"][0]["hidden_tests"]["passed"] = 11
        self.assertIn("team-oracle-state-contradicts-counts", scorer_findings(scorer))
        scorer = load("scorer-record", "valid", TRIO)
        scorer["tasks"][0]["legitimate_edit_rule_violations"] = 1
        self.assertIn("team-oracle-state-contradicts-counts", scorer_findings(scorer))
        scorer = load("scorer-record", "valid", TRIO)
        scorer["tasks"][0]["hidden_tests"] = {"passed": 0, "total": 0}
        self.assertIn("team-oracle-state-contradicts-counts", scorer_findings(scorer))


class SharedDefinitionTest(unittest.TestCase):
    """Local copies that are meant to stay equal to the checkpoint schema's must stay equal."""

    def setUp(self) -> None:
        self.checkpoint = json.loads((SCHEMAS / "checkpoint.v1.json").read_text(encoding="utf-8"))["$defs"]
        self.checkpoint_commit = json.loads((SCHEMAS / "checkpoint.v1.json").read_text(encoding="utf-8"))["properties"]["source"]["properties"]["commit"]

    def test_commit_copy_equals_the_checkpoint_commit(self) -> None:
        for name in ("team-transcript", "run-ledger"):
            with self.subTest(name):
                local = json.loads((SCHEMAS / f"{name}.v1.json").read_text(encoding="utf-8"))["$defs"]["commit"]
                for key in ("type", "maxLength", "pattern"):
                    self.assertEqual(local[key], self.checkpoint_commit[key])

    def test_timestamp_copy_differs_only_by_the_trailing_newline_guard(self) -> None:
        theirs = self.checkpoint["utc_timestamp"]["pattern"].replace("^(?!.*\\n)", "^")
        for name in ("team-transcript", "run-ledger"):
            with self.subTest(name):
                local = json.loads((SCHEMAS / f"{name}.v1.json").read_text(encoding="utf-8"))["$defs"]["utc_timestamp"]["pattern"]
                self.assertEqual(local.replace("$(?![\\s\\S])", "$"), theirs)

    def test_count_and_measure_are_referenced_not_redeclared(self) -> None:
        for name in ("team-transcript", "run-ledger", "scorer-record"):
            with self.subTest(name):
                defs = json.loads((SCHEMAS / f"{name}.v1.json").read_text(encoding="utf-8"))["$defs"]
                self.assertTrue({"count", "measure", "not_measured"}.isdisjoint(defs))


if __name__ == "__main__":
    unittest.main()
