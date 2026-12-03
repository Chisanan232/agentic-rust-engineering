"""Behavioural tests for scripts/release_readiness.py.

Each test builds a small synthetic repository in a temporary directory, with
stub checkers whose exit status the test chooses, so no real checker runs and
nothing outside the temporary directory is read or written.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "release_readiness.py"
_spec = importlib.util.spec_from_file_location("release_readiness_under_test", SCRIPT)
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)

LICENSE = "Apache License\nVersion 2.0, January 2004\nTERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION\n...\nEND OF TERMS AND CONDITIONS\n"
READY_REPORT = (
    "# Report\n\nVerdict: **READY_FOR_RELEASE.** Every row is verified.\n\n"
    "| # | Criterion | Status | Evidence | Gap |\n|---|---|---|---|---|\n"
    "| 1 | Thing | PASS | proof | none |\n| 2 | Other | PASS | proof | none |\n"
)


def build(root: Path, **override: object) -> None:
    files: dict[str, str] = {
        "LICENSE": LICENSE,
        "NOTICE": "Product\nLicensed under the Apache License, Version 2.0.\n",
        "README.md": "readme\n",
        "SECURITY.md": "security\n",
        "CONTRIBUTING.md": "contributing\n",
        "CHANGELOG.md": "# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-01-01\n",
        "docs/evaluation/acceptance-report.md": READY_REPORT,
        "docs/history-audit.md": "audit\n",
        "docs/adr/0001-a.md": "# A\n\nStatus: accepted.\n",
        "docs/adr/0002-b.md": "# B\n\nStatus: provisional. Reason.\n",
    }
    for name in ("scripts/check_hygiene.py", "scripts/check_skills.py", "scripts/check_patterns.py",
                 "scripts/check_schemas.py", "scripts/check_policy.py", "evaluation/runner/are_eval.py"):
        files[name] = "import sys\nsys.exit(0)\n"
    for key, value in override.items():
        files[key.replace("_dot_", ".")] = value  # type: ignore[assignment]
    for rel, content in files.items():
        if content is None:
            continue
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def put(self, rel: str, content: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def gates(self, version: str = "0.1.0") -> dict[str, dict[str, str]]:
        return {g["gate"]: g for g in rr.evaluate(str(self.root), version)}

    def status(self, gate: str, version: str = "0.1.0") -> str:
        return self.gates(version)[gate]["status"]


class ReadyTest(Case):
    def test_a_complete_repository_is_ready_and_every_gate_passes(self) -> None:
        build(self.root)
        gates = rr.evaluate(str(self.root), "0.1.0")
        self.assertEqual({g["status"] for g in gates}, {"PASS"})
        self.assertEqual(rr.overall(gates), "READY_FOR_RELEASE")

    def test_cli_exit_zero_only_when_ready(self) -> None:
        build(self.root)
        proc = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("overall: READY_FOR_RELEASE", proc.stdout)
        (self.root / "LICENSE").unlink()
        proc = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("overall: NOT_READY", proc.stdout)

    def test_json_report_has_format_version_and_gates(self) -> None:
        build(self.root)
        proc = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), "--root", str(self.root), "--json"], capture_output=True, text=True)
        data = json.loads(proc.stdout)
        self.assertEqual(data["format_version"], 1)
        self.assertEqual(data["overall"], "READY_FOR_RELEASE")
        self.assertTrue(all(set(g) == {"gate", "status", "detail"} for g in data["gates"]))


class FileGatesTest(Case):
    def test_missing_or_wrong_license_fails(self) -> None:
        build(self.root, LICENSE=None)
        self.assertEqual(self.status("license"), "FAIL")
        self.put("LICENSE", "MIT License\n")
        self.assertEqual(self.status("license"), "FAIL")

    def test_notice_must_exist_and_name_the_license(self) -> None:
        build(self.root, NOTICE="Product only\n")
        self.assertEqual(self.status("notice"), "FAIL")
        self.put("NOTICE", "   \n")
        self.assertEqual(self.status("notice"), "FAIL")

    def test_each_community_file_is_required(self) -> None:
        for name in ("README.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md"):
            with self.subTest(name):
                with tempfile.TemporaryDirectory() as d:
                    root = Path(d)
                    build(root)
                    (root / name).unlink()
                    gate = {g["gate"]: g for g in rr.evaluate(str(root), "0.1.0")}["community-files"]
                    self.assertEqual(gate["status"], "FAIL")
                    self.assertIn(name, gate["detail"])

    def test_changelog_needs_an_entry_for_the_target_version_not_just_unreleased(self) -> None:
        build(self.root, CHANGELOG_dot_md="# Changelog\n\n## [Unreleased]\n\nNotes mention 0.1.0 in prose.\n")
        self.assertEqual(self.status("changelog"), "FAIL")
        self.put("CHANGELOG.md", "## [0.1.0] - 2026-01-01\n")
        self.assertEqual(self.status("changelog"), "PASS")
        self.assertEqual(self.status("changelog", "0.2.0"), "FAIL")

    def test_a_symlinked_required_file_is_not_followed(self) -> None:
        build(self.root, LICENSE=None)
        outside = self.root / "elsewhere"
        outside.write_text(LICENSE, encoding="utf-8")
        (self.root / "LICENSE").symlink_to(outside)
        self.assertEqual(self.status("license"), "FAIL")

    def test_history_audit_is_required(self) -> None:
        build(self.root)
        (self.root / "docs" / "history-audit.md").unlink()
        self.assertEqual(self.status("history-audit"), "FAIL")


class CheckerGateTest(Case):
    def stub(self, rel: str, code: int) -> None:
        self.put(rel, f"import sys\nsys.exit({code})\n")

    def test_exit_one_is_a_fail_and_exit_two_is_not_run(self) -> None:
        build(self.root)
        self.stub("scripts/check_schemas.py", 1)
        self.stub("scripts/check_skills.py", 2)
        self.assertEqual(self.status("checker-schemas"), "FAIL")
        self.assertEqual(self.status("checker-skills"), "NOT_RUN")
        self.assertEqual(rr.overall(rr.evaluate(str(self.root), "0.1.0")), "NOT_READY")

    def test_a_missing_checker_fails_instead_of_passing(self) -> None:
        build(self.root)
        (self.root / "scripts" / "check_patterns.py").unlink()
        self.assertEqual(self.status("checker-patterns"), "FAIL")

    def test_evaluation_static_gets_its_argument(self) -> None:
        build(self.root)
        self.put("evaluation/runner/are_eval.py", "import sys\nsys.exit(0 if sys.argv[1:] == ['static'] else 1)\n")
        self.assertEqual(self.status("checker-evaluation-static"), "PASS")

    def test_a_hanging_checker_times_out_as_fail(self) -> None:
        build(self.root)
        self.put("scripts/check_hygiene.py", "import time\ntime.sleep(60)\n")
        original = rr.CHECKER_TIMEOUT_SECONDS
        rr.CHECKER_TIMEOUT_SECONDS = 1
        self.addCleanup(setattr, rr, "CHECKER_TIMEOUT_SECONDS", original)
        self.assertEqual(self.status("checker-hygiene"), "FAIL")

    def test_checker_output_is_never_echoed(self) -> None:
        build(self.root)
        self.put("scripts/check_hygiene.py", "import sys\nprint('SECRET-LOOKING-OUTPUT')\nsys.exit(1)\n")
        detail = self.gates()["checker-hygiene"]["detail"]
        self.assertNotIn("SECRET", detail)


class AcceptanceReportTest(Case):
    REPORT = "docs/evaluation/acceptance-report.md"

    def report(self, text: str) -> str:
        build(self.root)
        self.put(self.REPORT, text)
        return self.status("acceptance-report")

    def test_missing_report_or_verdict_fails(self) -> None:
        build(self.root)
        (self.root / self.REPORT).unlink()
        self.assertEqual(self.status("acceptance-report"), "FAIL")
        self.assertEqual(self.report("# Report\n\nNo verdict here.\n"), "FAIL")

    def test_negative_or_unverified_verdicts_block(self) -> None:
        for verdict in (
            "Verdict: **NOT_VERIFIED, not release-ready.**",
            "Verdict: not ready for release",
            "Verdict: READY_FOR_RELEASE except DEFERRED items",
            "Verdict: in progress",
        ):
            with self.subTest(verdict):
                text = READY_REPORT.replace("Verdict: **READY_FOR_RELEASE.** Every row is verified.", verdict)
                self.assertEqual(self.report(text), "BLOCKED")

    def test_a_ready_verdict_with_any_unfinished_row_blocks(self) -> None:
        for cell in ("NOT_RUN", "NOT_VERIFIED", "DEFERRED", "PARTIAL: ok", "PASS (content), NOT_RUN (effect)"):
            with self.subTest(cell):
                self.assertEqual(self.report(READY_REPORT.replace("| 2 | Other | PASS |", f"| 2 | Other | {cell} |")), "BLOCKED")

    def test_unfinished_words_in_the_gap_column_also_block(self) -> None:
        self.assertEqual(self.report(READY_REPORT.replace("| none |\n| 2", "| still DEFERRED |\n| 2", 1)), "BLOCKED")

    def test_a_ready_verdict_without_rows_blocks(self) -> None:
        self.assertEqual(self.report("Verdict: READY_FOR_RELEASE\n"), "BLOCKED")

    def test_all_rows_verified_passes(self) -> None:
        self.assertEqual(self.report(READY_REPORT), "PASS")


class AdrGateTest(Case):
    def test_a_draft_adr_blocks(self) -> None:
        build(self.root)
        self.put("docs/adr/0009-x.md", "# X\n\nStatus: draft. Becomes accepted later.\n")
        gate = self.gates()["adrs"]
        self.assertEqual(gate["status"], "BLOCKED")
        self.assertIn("0009", gate["detail"])

    def test_an_adr_without_a_status_line_fails(self) -> None:
        build(self.root)
        self.put("docs/adr/0003-y.md", "# Y\n\nNo status.\n")
        self.assertEqual(self.status("adrs"), "FAIL")

    def test_accepted_and_provisional_adrs_pass(self) -> None:
        build(self.root)
        self.assertEqual(self.status("adrs"), "PASS")


class UsageTest(Case):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *args], capture_output=True, text=True)

    def test_bad_arguments_exit_two(self) -> None:
        for args in (["--bogus"], ["--root"], ["--version", "one"], ["--root", "does-not-exist-dir"]):
            with self.subTest(args):
                proc = self.run_cli(*args)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")

    def test_it_never_invokes_version_control_or_publishing_commands(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        for word in ("git push", "git tag", "gh release", "gh repo", "shell=True", "urllib", "socket"):
            self.assertNotIn(word, source)
        self.assertIn("shell=False", source)


if __name__ == "__main__":
    unittest.main()
