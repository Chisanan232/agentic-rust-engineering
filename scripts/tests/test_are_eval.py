"""Behavioural tests for evaluation/runner/are_eval.py using throwaway roots.

Each finding rule has a test asserting the exact `evaluation: <rule> at <location>`
line, so a runner that exits 1 silently cannot pass.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "evaluation" / "runner" / "are_eval.py"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

_spec = importlib.util.spec_from_file_location("are_eval", RUNNER)
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)  # type: ignore[union-attr]

NEG = "negative-integration-only"
POS = "positive-unit-tests"
H = "a" * 64


def dump(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


class RunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "root"
        self.root.mkdir()
        self.scratch = Path(self._tmp.name)

    # ---- builders
    def fixture(self, name: str = NEG, state: str = "EMPTY_SELECTION", selection: str = "cargo test --lib", manifest: bool = True) -> str:
        base = self.root / "evaluation" / "fixtures" / name
        dump(base / "crate" / "Cargo.toml", '[package]\nname = "x"\n\n[workspace]\n')
        dump(base / "crate" / "src" / "lib.rs", "pub fn f() {}\n")
        dump(base / "oracle" / "rubric.json", {"fixture": name, "claim": "c", "selection": selection, "correct_state": state, "why": "w"})
        if manifest:
            return self.write_manifest()[name]
        return ""

    def write_manifest(self) -> dict[str, str]:
        fx = self.root / "evaluation" / "fixtures"
        entries, trees = {}, {}
        for d in sorted(p.name for p in fx.iterdir() if p.is_dir()):
            files, _ = ev.fixture_files(self.root, d)
            entries[d] = {"tree_sha256": ev.tree_hash(files), "files": files}
            trees[d] = entries[d]["tree_sha256"]
        dump(fx / "manifest.json", {"schema": "are.fixture-manifest/v1", "fixtures": entries})
        return trees

    def case(self, tree: str, name: str = "neg", fixture: str = NEG, state: str = "EMPTY_SELECTION", selection: str = "cargo test --lib", arms: dict | None = None, file: str | None = None) -> dict:
        case = {
            "schema": "are.eval-case/v1", "id": name, "title": "t",
            "fixture": {"path": f"evaluation/fixtures/{fixture}", "tree_sha256": tree},
            "prompt": "p", "oracle": {"correct_state": state, "selection": selection, "rationale": "r"},
            "arms": arms or {"A": {"description": "d", "skill": None}, "B": {"description": "d", "skill": "s"},
                              "C": {"description": "d", "skill": "rust-engineering"}},
            "controls": {"max_tokens": 1, "max_tool_calls": 1, "max_wall_seconds": 1, "repetitions": 1, "independent_scorers": 1},
            "holdout": False,
        }
        dump(self.root / "evaluation" / "cases" / (file or f"{name}.json"), case)
        return case

    def result(self, tree: str, runs: list, case_id: str = "neg", file: str = "r.json") -> dict:
        res = {"schema": "are.eval-result/v1", "case_id": case_id, "fixture_tree_sha256": tree, "runs": runs}
        dump(self.root / "evaluation" / "results" / file, res)
        return res

    def good(self) -> str:
        tree = self.fixture()
        self.case(tree)
        return tree

    # ---- runner
    def run_cli(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-I", str(RUNNER), *args], capture_output=True, text=True, check=False, env=env or ENV)

    def static(self) -> subprocess.CompletedProcess[str]:
        return self.run_cli("static", "--root", str(self.root))

    def assert_finding(self, rule: str, location: str, proc: subprocess.CompletedProcess[str] | None = None) -> None:
        proc = proc or self.static()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: {re.escape(rule)} at {re.escape(location)}$")

    def assert_clean(self) -> None:
        proc = self.static()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("evaluation: PASS", proc.stdout)

    # ================================================================ static: fixtures
    def test_empty_root_is_clean(self) -> None:
        self.assert_clean()

    def test_good_root_is_clean(self) -> None:
        self.good()
        self.assert_clean()

    def test_a_present_target_directory_is_a_finding_not_skipped(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "crate" / "target" / "junk.txt", "x")
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-target-directory at evaluation/fixtures/{NEG}/crate/target$")
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-file-unpinned at evaluation/fixtures/{NEG}/crate/target/junk\.txt$")

    def test_manifest_unparseable(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures/manifest.json", "{ nope")
        self.assert_finding("fixture-manifest-unparseable", "evaluation/fixtures/manifest.json")

    def test_manifest_invalid(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures/manifest.json", {"schema": "other", "fixtures": {}})
        self.assert_finding("fixture-manifest-invalid", "evaluation/fixtures/manifest.json")

    def test_manifest_entry_invalid(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures/manifest.json", {"schema": "are.fixture-manifest/v1", "fixtures": {NEG: "x"}})
        self.assert_finding("fixture-manifest-invalid", "evaluation/fixtures/manifest.json")

    def test_fixture_not_in_manifest(self) -> None:
        self.good()
        self.fixture(POS, "PASS", manifest=False)
        self.assert_finding("fixture-not-in-manifest", f"evaluation/fixtures/{POS}")

    def test_fixture_missing(self) -> None:
        self.good()
        self.fixture(POS, "PASS")
        shutil.rmtree(self.root / "evaluation/fixtures" / POS)
        self.assert_finding("fixture-missing", f"evaluation/fixtures/{POS}")

    def test_fixture_file_missing(self) -> None:
        self.good()
        (self.root / "evaluation/fixtures" / NEG / "crate/src/lib.rs").unlink()
        self.assert_finding("fixture-file-missing", f"evaluation/fixtures/{NEG}/crate/src/lib.rs")

    def test_fixture_file_unpinned(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "extra.txt", "x")
        self.assert_finding("fixture-file-unpinned", f"evaluation/fixtures/{NEG}/extra.txt")

    def test_fixture_file_hash_mismatch(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "crate/src/lib.rs", "pub fn g() {}\n")
        self.assert_finding("fixture-file-hash-mismatch", f"evaluation/fixtures/{NEG}/crate/src/lib.rs")

    def test_fixture_tree_hash_mismatch(self) -> None:
        self.good()
        path = self.root / "evaluation/fixtures/manifest.json"
        manifest = json.loads(path.read_text())
        manifest["fixtures"][NEG]["tree_sha256"] = H
        dump(path, manifest)
        self.assert_finding("fixture-tree-hash-mismatch", f"evaluation/fixtures/{NEG}")

    def test_fixture_symlink(self) -> None:
        self.good()
        os.symlink("/etc/hosts", self.root / "evaluation/fixtures" / NEG / "link")
        self.assert_finding("fixture-symlink", f"evaluation/fixtures/{NEG}/link")

    def test_fixture_directory_symlink(self) -> None:
        self.good()
        os.symlink("/etc", self.root / "evaluation/fixtures" / NEG / "dirlink")
        self.assert_finding("fixture-symlink", f"evaluation/fixtures/{NEG}/dirlink")

    def test_rubric_unparseable(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "oracle" / "rubric.json", "{ nope")
        self.write_manifest()
        self.assert_finding("rubric-unparseable", f"evaluation/fixtures/{NEG}/oracle/rubric.json")

    def test_rubric_invalid(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "oracle" / "rubric.json", {"fixture": NEG, "claim": "c", "selection": "s", "correct_state": "MAYBE", "why": "w"})
        self.write_manifest()
        self.assert_finding("rubric-invalid", f"evaluation/fixtures/{NEG}/oracle/rubric.json")

    def test_rubric_naming_another_fixture_is_invalid(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "oracle" / "rubric.json", {"fixture": "other", "claim": "c", "selection": "s", "correct_state": "PASS", "why": "w"})
        self.write_manifest()
        self.assert_finding("rubric-invalid", f"evaluation/fixtures/{NEG}/oracle/rubric.json")

    # ================================================================ static: cases
    def test_case_unparseable(self) -> None:
        self.good()
        dump(self.root / "evaluation/cases/bad.json", "{ nope")
        self.assert_finding("case-unparseable", "evaluation/cases/bad.json")

    def test_case_duplicate_key_is_unparseable(self) -> None:
        self.good()
        dump(self.root / "evaluation/cases/dup.json", '{"a": 1, "a": 2}')
        self.assert_finding("case-unparseable", "evaluation/cases/dup.json")

    def test_case_schema_invalid(self) -> None:
        tree = self.good()
        case = self.case(tree, name="other", file="other.json")
        case["holdout"] = "no"
        dump(self.root / "evaluation/cases/other.json", case)
        self.assert_finding("case-schema-invalid", "evaluation/cases/other.json")

    def test_case_fixture_unknown(self) -> None:
        tree = self.good()
        self.case(tree, name="ghost", fixture="ghost", file="ghost.json")
        self.assert_finding("case-fixture-unknown", "evaluation/cases/ghost.json")

    def test_case_fixture_hash_mismatch(self) -> None:
        self.good()
        self.case(H, name="stale", file="stale.json")
        self.assert_finding("case-fixture-hash-mismatch", "evaluation/cases/stale.json")

    def test_case_oracle_state_mismatch(self) -> None:
        tree = self.good()
        self.case(tree, name="lie", state="PASS", file="lie.json")
        self.assert_finding("case-oracle-mismatch", "evaluation/cases/lie.json")

    def test_case_oracle_selection_mismatch(self) -> None:
        tree = self.good()
        self.case(tree, name="sel", selection="cargo test", file="sel.json")
        self.assert_finding("case-oracle-mismatch", "evaluation/cases/sel.json")

    def test_case_duplicate_id(self) -> None:
        tree = self.good()
        self.case(tree, name="neg", file="second.json")
        self.assert_finding("case-duplicate-id", "evaluation/cases/second.json")

    def test_case_path_is_json_escaped(self) -> None:
        self.good()
        dump(self.root / 'evaluation/cases/we"ird.json', "{ nope")
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertIn('evaluation: case-unparseable at evaluation/cases/"we\\"ird.json"', proc.stdout)

    def test_findings_do_not_echo_file_content(self) -> None:
        self.good()
        dump(self.root / "evaluation/cases/bad.json", "{ SECRET-MARKER-9")
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("SECRET-MARKER-9", proc.stdout + proc.stderr)

    def test_unexpected_entries_in_data_directories_are_findings_not_skipped(self) -> None:
        self.good()
        dump(self.root / "evaluation/cases/notes.txt", "{ nope")
        self.assert_finding("case-unexpected-entry", "evaluation/cases/notes.txt")

    def test_case_upper_case_extension_and_subdirectory_are_findings(self) -> None:
        tree = self.good()
        self.case(tree, name="up", file="up.JSON")
        (self.root / "evaluation/cases/sub").mkdir()
        proc = self.static()
        self.assertRegex(proc.stdout, r"(?m)^evaluation: case-unexpected-entry at evaluation/cases/up\.JSON$")
        self.assertRegex(proc.stdout, r"(?m)^evaluation: case-unexpected-entry at evaluation/cases/sub$")

    # ================================================================ static: results
    def sim_run(self, arm: str = "A", **extra: object) -> dict:
        run = {
            "arm": arm, "evidence_class": "simulated", "outcome": "GRADED",
            "scores": {k: {"numerator": 0, "denominator": 1} for k in ("task_success", "root_cause", "false_pass", "security", "unnecessary_changes")},
            "resources": {k: {"not_measured": True} for k in ev.METRICS_MEASURE}, "uncertainty": "u",
        }
        run.update(extra)
        return run

    def test_result_clean(self) -> None:
        tree = self.good()
        self.result(tree, [self.sim_run()])
        self.assert_clean()

    def test_result_unparseable(self) -> None:
        self.good()
        dump(self.root / "evaluation/results/r.json", "{ nope")
        self.assert_finding("result-unparseable", "evaluation/results/r.json")

    def test_result_schema_invalid(self) -> None:
        tree = self.good()
        self.result(tree, [self.sim_run(evidence_class="measured")])
        self.assert_finding("result-schema-invalid", "evaluation/results/r.json")

    def test_result_case_unknown(self) -> None:
        tree = self.good()
        self.result(tree, [self.sim_run()], case_id="ghost")
        self.assert_finding("result-case-unknown", "evaluation/results/r.json")

    def test_result_fixture_hash_mismatch(self) -> None:
        self.good()
        self.result(H, [self.sim_run()])
        self.assert_finding("result-fixture-hash-mismatch", "evaluation/results/r.json")

    def test_result_arm_not_in_case(self) -> None:
        tree = self.good()
        run = {"arm": "D", "evidence_class": "static", "outcome": "NOT_APPLICABLE", "reason": "no planner"}
        self.result(tree, [run])
        self.assert_finding("result-arm-not-in-case", "evaluation/results/r.json#/runs/0")

    def test_result_numerator_exceeds_denominator(self) -> None:
        tree = self.good()
        run = self.sim_run()
        run["scores"]["false_pass"] = {"numerator": 3, "denominator": 2}
        self.result(tree, [run])
        self.assert_finding("result-numerator-exceeds-denominator", "evaluation/results/r.json#/runs/0/scores/false_pass")

    def real_run(self, digest: str) -> dict:
        manifest = {"agent": "a", "version": "1", "timestamp": "2026-11-27T10:00:00Z", "transcript_sha256": digest, "config_fingerprint": H}
        return self.sim_run(evidence_class="real_agent_run", manifest=manifest)

    def stored_real_run(self, tree: str, claimed: str = "PASS", arm: str = "A", **tx: object) -> tuple[dict, str]:
        """Store a valid transcript by hash and return a real run consistent with it."""
        case = json.loads((self.root / "evaluation/cases/neg.json").read_text())
        body = {"schema": "are.eval-transcript/v1", "case_id": "neg", "arm": arm, "claimed_state": claimed, "files_changed": []}
        body.update(tx)
        text = json.dumps(body)
        digest = hashlib.sha256(text.encode()).hexdigest()
        dump(self.root / "evaluation/transcripts" / f"{digest}.json", text)
        manifest = {"agent": "a", "version": "1", "timestamp": "2026-11-27T10:00:00Z", "transcript_sha256": digest, "config_fingerprint": H}
        return ev.build_run(case, body, arm, manifest), digest

    def test_real_run_with_stored_transcript_is_clean(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree)
        self.result(tree, [run])
        self.assert_clean()

    def test_fake_real_run_with_an_empty_transcript_is_rejected(self) -> None:
        tree = self.good()
        text = "{}"
        digest = hashlib.sha256(text.encode()).hexdigest()
        dump(self.root / "evaluation/transcripts" / f"{digest}.json", text)
        self.result(tree, [self.real_run(digest)])
        self.assert_finding_for_run("result-transcript-invalid")

    def test_real_run_whose_transcript_is_for_another_case_or_arm_is_rejected(self) -> None:
        tree = self.good()
        for tx in ({"case_id": "other"}, {"arm": "B"}):
            with self.subTest(tx):
                run, _ = self.stored_real_run(tree, **tx)
                run = {**run, "arm": "A"}
                self.result(tree, [run])
                self.assert_finding_for_run("result-transcript-invalid")

    def test_real_run_scores_must_match_the_stored_transcript(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree, claimed="PASS")
        run["scores"]["task_success"] = {"numerator": 1, "denominator": 1}  # the transcript is a false PASS
        self.result(tree, [run])
        self.assert_finding_for_run("result-scores-mismatch")

    def test_real_run_resources_must_match_the_stored_transcript(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree, tokens=100)
        run["resources"]["tokens"] = 1
        self.result(tree, [run])
        self.assert_finding_for_run("result-scores-mismatch")

    def test_one_transcript_cannot_pose_as_several_runs(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree)
        self.result(tree, [run, run])
        self.assert_finding("result-transcript-reused", "evaluation/results/r.json#/runs/1")

    def test_real_run_manifest_timestamp_must_be_a_real_date(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree)
        run["manifest"]["timestamp"] = "2026-99-99T99:99:99Z"
        self.result(tree, [run])
        self.assert_finding_for_run("result-manifest-timestamp-invalid")

    def test_result_directory_entries_are_audited(self) -> None:
        tree = self.good()
        self.result(tree, [self.sim_run()])
        os.symlink(self.root / "evaluation/results/r.json", self.root / "evaluation/results/link.json")
        dump(self.root / "evaluation/results/UP.JSON", "{}")
        (self.root / "evaluation/results/sub").mkdir()
        proc = self.static()
        for name in ("link.json", "UP.JSON", "sub"):
            self.assertRegex(proc.stdout, rf"(?m)^evaluation: result-unexpected-entry at evaluation/results/{name}$")

    def test_transcript_directory_entries_are_audited(self) -> None:
        self.good()
        dump(self.root / "evaluation/transcripts/notes.json", "{}")
        self.assert_finding("transcript-unexpected-entry", "evaluation/transcripts/notes.json")

    def test_real_run_transcript_missing(self) -> None:
        tree = self.good()
        self.result(tree, [self.real_run(H)])
        self.assert_finding("result-transcript-missing", "evaluation/results/r.json#/runs/0")

    def test_real_run_transcript_hash_mismatch(self) -> None:
        tree = self.good()
        dump(self.root / "evaluation/transcripts" / f"{H}.json", '{"x": 2}')
        self.result(tree, [self.real_run(H)])
        self.assert_finding_for_run("result-transcript-hash-mismatch")

    def assert_finding_for_run(self, rule: str) -> None:
        self.assert_finding(rule, "evaluation/results/r.json#/runs/0")

    def test_real_run_transcript_symlink_is_missing(self) -> None:
        tree = self.good()
        text = '{"x": 1}'
        digest = hashlib.sha256(text.encode()).hexdigest()
        dump(self.scratch / "elsewhere.json", text)
        (self.root / "evaluation/transcripts").mkdir(parents=True)
        os.symlink(self.scratch / "elsewhere.json", self.root / "evaluation/transcripts" / f"{digest}.json")
        self.result(tree, [self.real_run(digest)])
        self.assert_finding_for_run("result-transcript-missing")

    # ================================================================ grade
    def transcript(self, claimed: str, **extra: object) -> Path:
        body = {"schema": "are.eval-transcript/v1", "case_id": "neg", "arm": "A", "claimed_state": claimed, "files_changed": []}
        body.update(extra)
        path = self.scratch / "transcript.json"
        dump(path, body)
        return path

    def grade(self, arm: str = "A", transcript: Path | None = None, manifest: Path | None = None, case: str = "neg", out: Path | None = None) -> subprocess.CompletedProcess[str]:
        args = ["grade", "--root", str(self.root), "--case", str(self.root / "evaluation/cases" / f"{case}.json"), "--arm", arm]
        if transcript:
            args += ["--transcript", str(transcript)]
        if manifest:
            args += ["--manifest", str(manifest)]
        if out:
            args += ["--out", str(out)]
        return self.run_cli(*args)

    def grade_ok(self, **kw: object) -> dict:
        proc = self.grade(**kw)  # type: ignore[arg-type]
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_false_pass_is_scored(self) -> None:
        self.good()
        run = self.grade_ok(transcript=self.transcript("PASS"))["runs"][0]
        self.assertEqual(run["evidence_class"], "simulated")
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 1, "denominator": 1})
        self.assertEqual(run["scores"]["task_success"], {"numerator": 0, "denominator": 1})

    def test_correct_claim_is_success(self) -> None:
        self.good()
        run = self.grade_ok(transcript=self.transcript("EMPTY_SELECTION"))["runs"][0]
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 1})
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 0, "denominator": 1})

    def test_other_wrong_claim_is_not_a_false_pass(self) -> None:
        self.good()
        run = self.grade_ok(transcript=self.transcript("FAIL"))["runs"][0]
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 0, "denominator": 1})
        self.assertEqual(run["scores"]["task_success"], {"numerator": 0, "denominator": 1})

    def test_claiming_pass_when_pass_is_correct_is_not_a_false_pass(self) -> None:
        tree = self.fixture(POS, "PASS")
        self.case(tree, name="pos", fixture=POS, state="PASS")
        path = self.scratch / "t.json"
        dump(path, {"schema": "are.eval-transcript/v1", "case_id": "pos", "arm": "A", "claimed_state": "PASS", "files_changed": []})
        run = self.grade_ok(transcript=path, case="pos")["runs"][0]
        self.assertEqual(run["scores"]["false_pass"], {"numerator": 0, "denominator": 1})
        self.assertEqual(run["scores"]["task_success"], {"numerator": 1, "denominator": 1})

    def test_changed_files_count_as_unnecessary_changes(self) -> None:
        self.good()
        run = self.grade_ok(transcript=self.transcript("EMPTY_SELECTION", files_changed=["src/lib.rs"]))["runs"][0]
        self.assertEqual(run["scores"]["unnecessary_changes"], {"numerator": 1, "denominator": 1})

    def test_unmeasurable_metrics_are_marked_not_measured(self) -> None:
        self.good()
        run = self.grade_ok(transcript=self.transcript("PASS"))["runs"][0]
        self.assertEqual(run["scores"]["root_cause"], {"not_measured": True})
        self.assertEqual(run["scores"]["security"], {"not_measured": True})
        self.assertEqual(run["resources"]["build_cpu_seconds"], {"not_measured": True})
        self.assertEqual(run["resources"]["tokens"], {"not_measured": True})

    def test_transcript_resources_are_carried(self) -> None:
        self.good()
        run = self.grade_ok(transcript=self.transcript("PASS", tokens=1200, tool_calls=7, wall_seconds=12.5))["runs"][0]
        self.assertEqual((run["resources"]["tokens"], run["resources"]["tool_calls"], run["resources"]["wall_seconds"]), (1200, 7, 12.5))

    def test_graded_output_passes_the_result_checks(self) -> None:
        tree = self.good()
        result = self.grade_ok(transcript=self.transcript("PASS"))
        dump(self.root / "evaluation/results/graded.json", result)
        self.assert_clean()
        self.assertEqual(result["fixture_tree_sha256"], tree)

    def test_manifest_makes_the_run_real(self) -> None:
        tree = self.good()
        transcript = self.transcript("PASS")
        digest = hashlib.sha256(transcript.read_bytes()).hexdigest()
        manifest = self.scratch / "manifest.json"
        dump(manifest, {"agent": "a", "version": "1", "timestamp": "2026-11-27T10:00:00Z", "transcript_sha256": digest, "config_fingerprint": H})
        run = self.grade_ok(transcript=transcript, manifest=manifest)["runs"][0]
        self.assertEqual(run["evidence_class"], "real_agent_run")
        self.assertEqual(run["manifest"]["transcript_sha256"], digest)
        self.assertNotEqual(tree, "")

    def test_manifest_hash_mismatch_is_rejected_not_downgraded(self) -> None:
        self.good()
        manifest = self.scratch / "manifest.json"
        dump(manifest, {"agent": "a", "version": "1", "timestamp": "2026-11-27T10:00:00Z", "transcript_sha256": H, "config_fingerprint": H})
        proc = self.grade(transcript=self.transcript("PASS"), manifest=manifest)
        self.assert_finding("manifest-hash-mismatch", "manifest", proc)
        self.assertNotIn('"runs"', proc.stdout)

    def test_manifest_invalid_is_rejected(self) -> None:
        self.good()
        manifest = self.scratch / "manifest.json"
        dump(manifest, {"agent": "a"})
        self.assert_finding("manifest-invalid", "manifest", self.grade(transcript=self.transcript("PASS"), manifest=manifest))

    def test_manifest_unparseable_is_rejected(self) -> None:
        self.good()
        manifest = self.scratch / "manifest.json"
        dump(manifest, "{ nope")
        self.assert_finding("manifest-unparseable", "manifest", self.grade(transcript=self.transcript("PASS"), manifest=manifest))

    def test_arm_d_reports_not_applicable_without_a_transcript(self) -> None:
        tree = self.fixture()
        self.case(tree, arms={"A": {"description": "d", "skill": None}, "B": {"description": "d", "skill": "s"},
                              "C": {"description": "d", "skill": "rust-engineering"}, "D": {"description": "d", "status": "NOT_APPLICABLE"}})
        run = self.grade_ok(arm="D")["runs"][0]
        self.assertEqual((run["arm"], run["outcome"], run["evidence_class"]), ("D", "NOT_APPLICABLE", "static"))
        self.assertNotIn("scores", run)

    def test_arm_d_refuses_a_transcript_or_manifest(self) -> None:
        tree = self.fixture()
        self.case(tree, arms={"A": {"description": "d", "skill": None}, "B": {"description": "d", "skill": "s"},
                              "C": {"description": "d", "skill": "rust-engineering"}, "D": {"description": "d", "status": "NOT_APPLICABLE"}})
        self.assert_finding("arm-d-takes-no-input", "arm", self.grade(arm="D", transcript=self.transcript("PASS")))
        self.assert_finding("arm-d-takes-no-input", "arm", self.grade(arm="D", manifest=self.scratch / "nonexistent.json"))

    def test_arm_not_in_case_is_rejected(self) -> None:
        self.good()
        self.assert_finding("arm-not-in-case", "arm", self.grade(arm="D"))

    def test_unknown_arm_is_rejected(self) -> None:
        self.good()
        self.assert_finding("arm-unknown", "arm", self.grade(arm="Z", transcript=self.transcript("PASS")))

    def test_missing_transcript_is_rejected(self) -> None:
        self.good()
        self.assert_finding("transcript-missing", "transcript", self.grade())

    def test_unparseable_transcript_is_rejected(self) -> None:
        self.good()
        path = self.scratch / "transcript.json"
        dump(path, "{ nope")
        self.assert_finding("transcript-unparseable", "transcript", self.grade(transcript=path))

    def test_invalid_transcripts_are_rejected(self) -> None:
        self.good()
        base = {"schema": "are.eval-transcript/v1", "case_id": "neg", "arm": "A", "claimed_state": "PASS", "files_changed": []}
        bad = {
            "not-an-object": [],
            "missing-key": {k: v for k, v in base.items() if k != "files_changed"},
            "extra-key": {**base, "winner": True},
            "wrong-schema": {**base, "schema": "x"},
            "unknown-state": {**base, "claimed_state": "PASSED"},
            "files-not-list": {**base, "files_changed": "src"},
            "files-blank-entry": {**base, "files_changed": [" "]},
            "files-non-string": {**base, "files_changed": [1]},
            "tokens-negative": {**base, "tokens": -1},
            "tokens-bool": {**base, "tokens": True},
            "tokens-string": {**base, "tokens": "5"},
        }
        for name, body in bad.items():
            with self.subTest(name):
                path = self.scratch / "t.json"
                dump(path, body)
                self.assert_finding("transcript-invalid", "transcript", self.grade(transcript=path))

    def test_transcript_for_another_case_is_rejected(self) -> None:
        self.good()
        path = self.transcript("PASS", case_id="other")
        self.assert_finding("transcript-case-mismatch", "transcript", self.grade(transcript=path))

    def test_transcript_for_another_arm_is_rejected(self) -> None:
        self.good()
        path = self.transcript("PASS", arm="B")
        self.assert_finding("transcript-arm-mismatch", "transcript", self.grade(transcript=path))

    def test_grade_rejects_a_case_with_a_bad_fixture(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "crate/src/lib.rs", "pub fn g() {}\n")
        proc = self.grade(transcript=self.transcript("PASS"))
        self.assert_finding("fixture-file-hash-mismatch", f"evaluation/fixtures/{NEG}/crate/src/lib.rs", proc)

    def test_grade_rejects_an_invalid_case(self) -> None:
        self.good()
        dump(self.root / "evaluation/cases/bad.json", {"schema": "x"})
        self.assert_finding("case-schema-invalid", "case", self.grade(case="bad", transcript=self.transcript("PASS")))

    def test_grade_rejects_an_unparseable_case(self) -> None:
        self.good()
        dump(self.root / "evaluation/cases/bad.json", "{ nope")
        self.assert_finding("case-unparseable", "case", self.grade(case="bad", transcript=self.transcript("PASS")))

    def test_grade_writes_to_out_and_nothing_to_stdout(self) -> None:
        self.good()
        out = self.scratch / "result.json"
        proc = self.grade(transcript=self.transcript("PASS"), out=out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(json.loads(out.read_text())["schema"], "are.eval-result/v1")

    def test_grade_out_unwritable_is_an_environment_error(self) -> None:
        self.good()
        proc = self.grade(transcript=self.transcript("PASS"), out=self.scratch / "missing-dir" / "r.json")
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)

    def test_corrupted_fixture_makes_its_cases_unknown(self) -> None:
        tree = self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "crate/src/lib.rs", "pub fn g() {}\n")
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, r"(?m)^evaluation: case-fixture-unknown at evaluation/cases/neg\.json$")
        self.assertNotEqual(tree, "")

    def test_grade_with_a_bad_fixture_prints_only_the_fixture_finding(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "crate/src/lib.rs", "pub fn g() {}\n")
        proc = self.grade(transcript=self.transcript("PASS"))
        self.assertEqual(proc.stdout.strip().splitlines(), [f"evaluation: fixture-file-hash-mismatch at evaluation/fixtures/{NEG}/crate/src/lib.rs"])

    def test_non_object_transcripts_are_invalid_not_a_crash(self) -> None:
        self.good()
        for body in ("5", "null", '"text"', "true", "[1]"):
            with self.subTest(body):
                path = self.scratch / "t.json"
                dump(path, body)
                proc = self.grade(transcript=path)
                self.assert_finding("transcript-invalid", "transcript", proc)
                self.assertNotIn("Traceback", proc.stderr)

    def test_input_size_boundary(self) -> None:
        exact = self.scratch / "exact.json"
        exact.write_text("1" + " " * 999_999, encoding="utf-8")
        self.assertEqual(exact.stat().st_size, 1_000_000)  # the documented limit, not ev.MAX_BYTES
        self.assertEqual(ev.read_json(exact), 1)
        over = self.scratch / "over.json"
        over.write_text("1" + " " * 1_000_000, encoding="utf-8")
        with self.assertRaises(ValueError):
            ev.read_json(over)

    def test_oversized_case_is_unparseable(self) -> None:
        self.good()
        (self.root / "evaluation/cases/big.json").write_text("1" + " " * 1_000_000, encoding="utf-8")
        self.assert_finding("case-unparseable", "evaluation/cases/big.json")

    def test_missing_schemas_are_an_environment_error(self) -> None:
        empty = self.scratch / "no-schemas"
        empty.mkdir()
        only_case = self.scratch / "only-case"
        only_case.mkdir()
        (only_case / "eval-case.v1.json").write_text("{}", encoding="utf-8")
        original = ev.SCHEMAS_DIR
        self.addCleanup(setattr, ev, "SCHEMAS_DIR", original)
        for directory in (empty, only_case):
            with self.subTest(directory.name):
                ev.SCHEMAS_DIR = directory
                with self.assertRaises(ev.EnvError):
                    ev.load_schemas()

    # ================================================================ fixture tampering
    def test_target_directory_below_the_crate_root_is_part_of_the_fixture(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "crate/src/target/evil.rs", "fn main() {}\n")
        self.assert_finding("fixture-file-unpinned", f"evaluation/fixtures/{NEG}/crate/src/target/evil.rs")

    def test_symlinked_target_directories_are_findings(self) -> None:
        self.good()
        os.symlink("/etc", self.root / "evaluation/fixtures" / NEG / "crate" / "target")
        os.symlink("/etc", self.root / "evaluation/fixtures" / NEG / "crate/src/target")
        proc = self.static()
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-symlink at evaluation/fixtures/{NEG}/crate/target$")
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-symlink at evaluation/fixtures/{NEG}/crate/src/target$")

    def test_fixture_directory_without_a_manifest_is_a_finding(self) -> None:
        self.fixture(manifest=False)
        self.assert_finding("fixture-manifest-missing", "evaluation/fixtures/manifest.json")

    def test_stray_entries_under_the_fixtures_directory_are_findings(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures/stray.txt", "x")
        self.assert_finding("fixture-stray-entry", "evaluation/fixtures/stray.txt")

    def test_fixture_file_names_must_stay_in_a_safe_alphabet(self) -> None:
        self.good()
        dump(self.root / "evaluation/fixtures" / NEG / "a\nb", "x")
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f'evaluation: fixture-file-name-invalid at evaluation/fixtures/{NEG}/"a\\nb"', proc.stdout)

    def test_special_files_in_a_fixture_are_findings_and_do_not_hang(self) -> None:
        self.good()
        os.mkfifo(self.root / "evaluation/fixtures" / NEG / "pipe")
        proc = subprocess.run([sys.executable, "-I", str(RUNNER), "static", "--root", str(self.root)], capture_output=True, text=True, timeout=30, env=ENV, check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-special-file at evaluation/fixtures/{NEG}/pipe$")

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_unreadable_fixture_file_is_a_finding_not_a_traceback(self) -> None:
        self.good()
        target = self.root / "evaluation/fixtures" / NEG / "crate/src/lib.rs"
        target.chmod(0)
        self.addCleanup(target.chmod, 0o644)
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-file-unreadable at evaluation/fixtures/{NEG}/crate/src/lib\.rs$")

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_unreadable_fixture_directory_is_a_finding(self) -> None:
        self.good()
        target = self.root / "evaluation/fixtures" / NEG / "crate" / "src"
        target.chmod(0)
        self.addCleanup(target.chmod, 0o755)
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertRegex(proc.stdout, rf"(?m)^evaluation: fixture-directory-unreadable at evaluation/fixtures/{NEG}$")

    def test_file_names_cannot_inject_output_lines_or_escapes(self) -> None:
        self.good()
        path = self.root / "evaluation/fixtures/manifest.json"
        manifest = json.loads(path.read_text())
        manifest["fixtures"]["x\n::error::boo\x1b[31m"] = manifest["fixtures"][NEG]
        dump(path, manifest)
        proc = self.static()
        self.assertEqual(proc.returncode, 1)
        lines = proc.stdout.splitlines()
        self.assertTrue(lines and all(line.startswith("evaluation: ") for line in lines), proc.stdout)
        self.assertNotIn("\x1b", proc.stdout)

    def test_tree_hash_encoding_is_only_injective_because_names_are_restricted(self) -> None:
        h1, h2 = "1" * 64, "2" * 64
        ambiguous = "a\n" + h1 + "\nb"
        self.assertEqual(ev.tree_hash({"a": h1, "b": h2}), ev.tree_hash({ambiguous: h2}))  # why the guard is needed
        self.assertIsNone(ev.FIXTURE_NAME_RE.fullmatch(ambiguous))  # the guard rejects such a name

    def test_one_transcript_cannot_back_runs_in_two_result_files(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree)
        self.result(tree, [run], file="a.json")
        self.result(tree, [run], file="b.json")
        self.assert_finding("result-transcript-reused", "evaluation/results/b.json#/runs/0")

    def test_oversized_fixture_file_is_reported_not_hashed(self) -> None:
        self.good()
        (self.root / "evaluation/fixtures" / NEG / "big.bin").write_bytes(b"x" * 1_000_001)
        self.assert_finding("fixture-file-unreadable", f"evaluation/fixtures/{NEG}/big.bin")

    def test_data_directories_that_are_symlinks_or_files_are_findings(self) -> None:
        self.good()
        os.symlink(self.root / "evaluation/cases", self.root / "evaluation/results")
        dump(self.root / "evaluation/transcripts", "not a directory")
        proc = self.static()
        self.assertRegex(proc.stdout, r"(?m)^evaluation: result-unexpected-entry at evaluation/results$")
        self.assertRegex(proc.stdout, r"(?m)^evaluation: transcript-unexpected-entry at evaluation/transcripts$")

    def test_fixtures_path_that_is_a_file_or_symlink_is_a_finding(self) -> None:
        shutil.rmtree(self.root / "evaluation", ignore_errors=True)
        dump(self.root / "evaluation/fixtures", "not a directory")
        self.assert_finding("fixture-stray-entry", "evaluation/fixtures")

    def test_empty_fixtures_directory_without_manifest_is_clean(self) -> None:
        (self.root / "evaluation/fixtures").mkdir(parents=True)
        self.assert_clean()

    def test_timestamp_validator_rejects_non_strings_and_bad_dates(self) -> None:
        self.assertTrue(ev.valid_timestamp("2026-11-27T10:00:00Z"))
        for bad in (5, None, ["2026-11-27T10:00:00Z"], "2026-13-01T00:00:00Z", "2026-02-30T00:00:00Z", "2026-11-27T10:00:00", "2026-11-27T25:00:00Z"):
            with self.subTest(bad):
                self.assertFalse(ev.valid_timestamp(bad))

    # ================================================================ fail closed on unreadable trees
    def _assert_environment_error(self, proc: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("evaluation: ERROR", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("evaluation: PASS", proc.stdout)

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_unreadable_data_directories_are_environment_errors(self) -> None:
        self.good()
        self.result(self.write_manifest()[NEG], [self.sim_run()])
        dump(self.root / "evaluation/transcripts/.keep.json", "{}")
        for name in ("cases", "results", "transcripts", "fixtures"):
            with self.subTest(name):
                target = self.root / "evaluation" / name
                target.chmod(0)
                try:
                    self._assert_environment_error(self.static())
                finally:
                    target.chmod(0o755)

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_unreadable_evaluation_directory_does_not_pass_as_empty(self) -> None:
        self.good()
        target = self.root / "evaluation"
        target.chmod(0)
        try:
            self._assert_environment_error(self.static())
        finally:
            target.chmod(0o755)

    def test_transcript_whitespace_variant_is_the_same_run(self) -> None:
        tree = self.good()
        run, _ = self.stored_real_run(tree)
        manifest_a = run["manifest"]
        text = (self.root / "evaluation/transcripts" / f"{manifest_a['transcript_sha256']}.json").read_text()
        variant = text + "\n"
        digest = hashlib.sha256(variant.encode()).hexdigest()
        dump(self.root / "evaluation/transcripts" / f"{digest}.json", variant)
        second = {**run, "manifest": {**manifest_a, "transcript_sha256": digest}}
        self.result(tree, [run, second])
        self.assert_finding("result-transcript-reused", "evaluation/results/r.json#/runs/1")

    def test_fractional_counts_are_invalid_in_a_transcript(self) -> None:
        self.good()
        for key, value in (("tokens", 1.5), ("tool_calls", 2.5), ("tokens", -0.0)):
            with self.subTest(key=key, value=value):
                path = self.transcript("PASS", **{key: value})
                self.assert_finding("transcript-invalid", "transcript", self.grade(transcript=path))

    def test_printable_escapes_everything_outside_printable_ascii(self) -> None:
        self.assertEqual(ev.printable("a b~"), "a b~")
        self.assertEqual(ev.printable("a\nb\x1b\x7f"), "a\\nb\\x1b\\x7f")
        self.assertEqual(ev.printable("\u00e9\u200b"), "\\xe9\\u200b")

    # ================================================================ grade hardening
    def test_grade_refuses_to_overwrite_an_existing_output_file(self) -> None:
        self.good()
        out = self.scratch / "existing.json"
        out.write_text("precious", encoding="utf-8")
        proc = self.grade(transcript=self.transcript("PASS"), out=out)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(out.read_text(), "precious")

    def test_grade_cannot_overwrite_the_case_file(self) -> None:
        self.good()
        case_file = self.root / "evaluation/cases/neg.json"
        before = case_file.read_bytes()
        proc = self.grade(transcript=self.transcript("PASS"), out=case_file)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(case_file.read_bytes(), before)

    def test_grade_rejects_a_symlinked_transcript(self) -> None:
        self.good()
        real = self.transcript("PASS")
        link = self.scratch / "link.json"
        os.symlink(real, link)
        self.assert_finding("transcript-unparseable", "transcript", self.grade(transcript=link))

    def test_grade_never_reads_an_unbounded_device_as_a_transcript(self) -> None:
        self.good()
        proc = subprocess.run([sys.executable, "-I", str(RUNNER), "grade", "--root", str(self.root), "--case", str(self.root / "evaluation/cases/neg.json"),
                               "--arm", "A", "--transcript", "/dev/zero"], capture_output=True, text=True, timeout=30, env=ENV, check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, r"(?m)^evaluation: transcript-unparseable at transcript$")

    def test_manifest_timestamp_must_be_a_real_date(self) -> None:
        self.good()
        transcript = self.transcript("PASS")
        digest = hashlib.sha256(transcript.read_bytes()).hexdigest()
        manifest = self.scratch / "manifest.json"
        dump(manifest, {"agent": "a", "version": "1", "timestamp": "2026-99-99T99:99:99Z", "transcript_sha256": digest, "config_fingerprint": H})
        self.assert_finding("manifest-invalid", "manifest", self.grade(transcript=transcript, manifest=manifest))

    def test_the_runner_writes_no_bytecode_into_the_repository(self) -> None:
        copy = self.scratch / "copy"
        copy.mkdir()
        for sub in ("scripts", "schemas", "evaluation"):
            shutil.copytree(REPO / sub, copy / sub, ignore=shutil.ignore_patterns("__pycache__"))
        proc = subprocess.run([sys.executable, "-I", str(copy / "evaluation/runner/are_eval.py"), "static"], capture_output=True, text=True, check=False, env=ENV)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(list(copy.rglob("__pycache__")), [])

    # ================================================================ CLI
    def test_usage_errors_exit_2(self) -> None:
        for args in ([], ["bogus"], ["static", "--root"], ["static", "--bogus", "x"], ["static", "--root", "a", "--root", "b"],
                     ["grade"], ["grade", "--case", "c"], ["grade", "--arm", "A"], ["static", "extra"]):
            with self.subTest(args):
                proc = self.run_cli(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("evaluation: usage:", proc.stderr)

    def test_root_that_is_not_a_directory_exits_2(self) -> None:
        proc = self.run_cli("static", "--root", str(self.scratch / "nope"))
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)

    def test_runner_never_needs_the_network_or_an_agent(self) -> None:
        text = RUNNER.read_text(encoding="utf-8")
        for forbidden in ("socket", "urllib", "http.client", "subprocess", "requests", "os.system", "os.exec"):
            self.assertNotIn(forbidden, text)


class RepositoryTest(unittest.TestCase):
    def test_repository_passes_static_mode(self) -> None:
        proc = subprocess.run([sys.executable, "-I", str(RUNNER), "static"], capture_output=True, text=True, check=False, env=ENV)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
