"""The optional utilities still work when `cargo`, `rustc` and `git` cannot be found.

SKILL.md ("Without optional tools") tells an agent to report a missing tool's checks as
NOT_RUN and carry on. This runs each shipped utility as a real subprocess with a scrubbed
environment (the only PATH entry is an empty directory, no HOME, a fresh working directory)
on checked-in fixtures, so any hidden dependence on a toolchain binary shows up as a
failure. It is a behaviour test of the utilities on recorded input, class `synthetic`:
it does not run an agent and does not show that an agent follows the guidance.

Not covered, and not coverable here: a missing Python. A script cannot run without its
interpreter, so that case remains by-hand guidance (NOT_RUN for the affected checks).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import test_evidence_applicability as ea_fixtures
import test_impact_scope as impact_fixtures

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPTS = REPO / "skills" / "rust-engineering" / "scripts"
FIX = REPO / "scripts" / "tests" / "fixtures"


class WithoutToolchain(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.empty_bin = self.root / "emptybin"
        self.empty_bin.mkdir()
        self.cwd = self.root / "cwd"
        self.cwd.mkdir()

    def run_script(self, name: str, *args: str) -> subprocess.CompletedProcess:
        env = {"PATH": str(self.empty_bin)}
        return subprocess.run([sys.executable, "-B", "-I", str(SCRIPTS / name), *args], capture_output=True, text=True,
                              env=env, cwd=str(self.cwd), timeout=60)

    def assert_json(self, proc: subprocess.CompletedProcess, code: int) -> dict:
        self.assertEqual(proc.returncode, code, proc.stderr)
        return json.loads(proc.stdout)

    def test_the_toolchain_is_really_absent(self) -> None:
        proc = subprocess.run([sys.executable, "-c", "import shutil;print([shutil.which(t) for t in ('cargo','rustc','git')])"],
                              capture_output=True, text=True, env={"PATH": str(self.empty_bin)}, cwd=str(self.cwd))
        self.assertEqual(proc.stdout.strip(), "[None, None, None]")

    def test_cargo_diagnostics_reads_a_recorded_stream(self) -> None:
        out = self.assert_json(self.run_script("cargo_diagnostics.py", "--input", str(FIX / "cargo_diagnostics" / "clean-build.jsonl")), 0)
        self.assertTrue(out["L0"]["build_finished"]["success"])

    def test_cargo_timings_reader_reads_a_recorded_unit_graph(self) -> None:
        out = self.assert_json(self.run_script("cargo_timings_reader.py", "--input", str(FIX / "cargo_timings" / "unit-graph.json")), 0)
        self.assertEqual(out["format"], "are.cargo-unit-graph/v1")

    def test_artifact_accounting_reads_a_directory_without_the_toolchain(self) -> None:
        tree = self.root / "artifacts"
        (tree / "debug").mkdir(parents=True)
        (tree / "debug" / "a.bin").write_bytes(b"x" * 10)
        out = self.assert_json(self.run_script("artifact_accounting.py", "--dir", f"t={tree}"), 0)
        self.assertEqual((out["directories"][0]["state"], out["directories"][0]["apparent_bytes"]), ("OBSERVED", 10))

    def test_admission_preflight_decides_from_supplied_files_without_the_toolchain(self) -> None:
        policy = {"cpu_budget_cores": 8, "memory_budget_mib": 4096, "disk_budget_mib": 20480, "planned_jobs": 4,
                  "peak_memory_bound_mib": 3072, "target_dir_bound_mib": 2048, "peak_memory_bound_source": "repository-policy",
                  "target_dir_bound_source": "repository-policy", "discovery_scope": "all-users-all-containers-all-sessions",
                  "reservation_recorded": True, "plan_touches_foreign_work": False, "snapshot_max_age_seconds": 300}
        snapshot = {"available_memory_mib": 12288, "free_disk_mib": 204800, "logical_cpus": 10, "taken_at": "2026-12-25T11:59:00Z"}
        files = []
        for name, doc in (("policy.json", policy), ("snapshot.json", snapshot)):
            path = self.root / name
            path.write_text(json.dumps(doc))
            files.append(str(path))
        out = self.assert_json(self.run_script("admission_preflight.py", "--policy", files[0], "--snapshot", files[1],
                                               "--now", "2026-12-25T12:00:00Z"), 0)
        self.assertEqual(out["verdict"], "PASS")

    def test_build_log_metrics_reads_a_recorded_log_without_the_toolchain(self) -> None:
        out = self.assert_json(self.run_script("build_log_metrics.py", "--log", f"a={FIX / 'build_log' / 'real-cargo-1.99.1-first-build.txt'}"), 0)
        self.assertEqual(out["totals"]["compiled_units"], 1)

    def test_cargo_tree_reader_reads_recorded_tree_output(self) -> None:
        out = self.assert_json(self.run_script("cargo_tree_reader.py", "--input", str(FIX / "cargo_tree" / "features-syn.txt")), 0)
        self.assertGreater(out["feature_edges"]["count"], 0)

    def test_compare_benchmarks_compares_two_recorded_samples(self) -> None:
        out = self.assert_json(self.run_script("compare_benchmarks.py", str(FIX / "compare_benchmarks" / "baseline.json"),
                                               str(FIX / "compare_benchmarks" / "improved.json")), 0)
        self.assertEqual(out["comparison"]["verdict"], "IMPROVED")

    def test_test_receipt_summarises_a_recorded_test_log(self) -> None:
        out = self.assert_json(self.run_script("test_receipt.py", "--exit", "0", "--output",
                                               str(FIX / "test_receipt" / "libtest-pass-single.txt")), 0)
        self.assertEqual(out["counts"], {"failed": 0, "passed": 4, "ran": 4})

    def test_impact_scope_reads_recorded_metadata(self) -> None:
        env = impact_fixtures.Env(self)
        out = self.assert_json(self.run_script("impact_scope.py", "--metadata", str(env.dir / "meta.json"),
                                               "--changed", "crates/kv-core/src/lib.rs"), 0)
        self.assertIn("kv-core", out["candidate_scope"]["packages"])

    def test_evidence_applicability_decides_from_recorded_receipts(self) -> None:
        files = {}
        for name, data in (("r.json", ea_fixtures.receipt()), ("t.json", ea_fixtures.task()), ("v.json", ea_fixtures.VERIFICATION)):
            path = self.root / name
            path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
            files[name] = str(path)
        out = self.assert_json(self.run_script("evidence_applicability.py", "--receipt", files["r.json"], "--current", files["t.json"],
                                               "--verification", files["v.json"]), 0)
        self.assertEqual(out["verdict"], "APPLICABLE")

    def test_discover_context_reports_not_run_and_keeps_the_file_facts(self) -> None:
        proj = self.root / "proj"
        (proj / "src").mkdir(parents=True)
        (proj / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n')
        (proj / "src" / "main.rs").write_text("fn main() {}\n")
        out = self.assert_json(self.run_script("discover_context.py", "--manifest-dir", str(proj), "--trust-checkout"), 0)
        self.assertEqual([c["status"] for c in out["commands"]], ["NOT_RUN", "NOT_RUN"])
        self.assertEqual({c.get("reason") for c in out["commands"]}, {"tool_missing"})
        ids = {f["id"] for f in out["facts"]}
        self.assertIn("package.demo.version", ids)
        self.assertIn("resolve.graph", ids)
        unknown = {f["id"] for f in out["facts"] if f.get("evidence_kind") == "unknown"}
        self.assertIn("toolchain.rustc", unknown)


if __name__ == "__main__":
    unittest.main()
