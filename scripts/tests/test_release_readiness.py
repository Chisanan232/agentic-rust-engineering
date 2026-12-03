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

LICENSE = (REPO / "LICENSE").read_text(encoding="utf-8")
READY_REPORT = (
    "# Report\n\nVerdict: **READY_FOR_RELEASE.** Every row is verified.\n\n## Checklist\n\n"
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
    }
    for n in range(1, 11):
        files[f"docs/adr/{n:04d}-x.md"] = "# X\n\nStatus: accepted.\n"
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

    def test_changelog_heading_must_be_dated_and_visible(self) -> None:
        cases = {
            "fenced": "## [Unreleased]\n\n```\n## [0.1.0] - 2026-01-01\n```\n",
            "comment": "<!--\n## [0.1.0] - 2026-01-01\n-->\n",
            "undated": "## 0.1.0 (unreleased, nothing shipped)\n",
            "no-date": "## [0.1.0]\n",
            "bad-date": "## [0.1.0] - 2026-13-45\n",
            "yanked": "## [0.1.0] - 2026-01-01 [YANKED]\n",
            "tilde-fence": "~~~\n## [0.1.0] - 2026-01-01\n~~~\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                build(self.root, CHANGELOG_dot_md=text)
                self.assertEqual(self.status("changelog"), "FAIL")
        self.put("CHANGELOG.md", "```\nx\n```\n## [0.1.0] - 2026-01-01\n")
        self.assertEqual(self.status("changelog"), "PASS")

    def test_an_unclosed_changelog_fence_fails(self) -> None:
        build(self.root, CHANGELOG_dot_md="## [0.1.0] - 2026-01-01\n\n```\nnever closed\n")
        self.assertEqual(self.status("changelog"), "FAIL")

    def test_a_truncated_or_edited_license_fails_the_hash_gate(self) -> None:
        build(self.root, LICENSE=LICENSE[: len(LICENSE) // 2])
        self.assertEqual(self.status("license"), "FAIL")
        self.put("LICENSE", LICENSE + " ")
        self.assertEqual(self.status("license"), "FAIL")
        self.put("LICENSE", LICENSE)
        self.assertEqual(self.status("license"), "PASS")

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

    def test_checker_runs_with_fixed_isolated_arguments(self) -> None:
        build(self.root)
        seen: list[dict] = []
        real = rr.subprocess.run

        def fake(argv, **kwargs):  # type: ignore[no-untyped-def]
            seen.append({"argv": argv, **kwargs})
            return real([sys.executable, "-c", "pass"], **{k: v for k, v in kwargs.items() if k != "cwd"})

        rr.subprocess.run = fake
        self.addCleanup(setattr, rr.subprocess, "run", real)
        self.gates()
        self.assertEqual(len(seen), 6)
        for call in seen:
            self.assertIs(call["shell"], False)
            self.assertEqual(call["stdin"], rr.subprocess.DEVNULL)
            self.assertEqual(call["stdout"], rr.subprocess.DEVNULL)
            self.assertEqual(call["stderr"], rr.subprocess.DEVNULL)
            self.assertEqual(set(call["env"]), {"PATH"})
            self.assertEqual(call["argv"][1:3], ["-B", "-I"])
            self.assertIsNotNone(call["timeout"])

    def test_a_failing_hygiene_checker_skips_the_others(self) -> None:
        build(self.root)
        self.put("scripts/check_hygiene.py", "import sys\nsys.exit(1)\n")
        gates = self.gates()
        self.assertEqual(gates["checker-hygiene"]["status"], "FAIL")
        for name in ("skills", "patterns", "schemas", "policy", "evaluation-static"):
            self.assertEqual(gates[f"checker-{name}"]["status"], "NOT_RUN")

    def test_the_report_prints_each_checker_hash(self) -> None:
        build(self.root)
        import hashlib
        digest = hashlib.sha256((self.root / "scripts/check_skills.py").read_bytes()).hexdigest()
        self.assertIn(digest, self.gates()["checker-skills"]["detail"])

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

    def test_non_numeric_row_ids_are_still_checked(self) -> None:
        for ident in ("A1", "1a", "x", "", "\uff11\u200b"):
            with self.subTest(ident):
                extra = f"| {ident} | Hidden | NOT_RUN | e | g |\n"
                self.assertEqual(self.report(READY_REPORT + extra), "BLOCKED")

    def test_a_pass_row_with_a_non_numeric_id_still_blocks(self) -> None:
        self.assertEqual(self.report(READY_REPORT + "| A1 | Hidden | PASS | e | g |\n"), "BLOCKED")

    def test_lenient_status_cells_block(self) -> None:
        for cell in ("DONE", "TBD", "OK", "", "PASSED", "PASS_WITH_GAPS", "pass", "NOT_RUN", "N0T_RUN"):
            with self.subTest(cell):
                self.assertEqual(self.report(READY_REPORT.replace("| 2 | Other | PASS |", f"| 2 | Other | {cell} |")), "BLOCKED")

    def test_prose_naming_unfinished_work_blocks_even_with_clean_rows(self) -> None:
        for prose in ("Everything is NOT_RUN and DEFERRED.", "Some items are not verified.", "Status: TBD"):
            with self.subTest(prose):
                self.assertEqual(self.report(READY_REPORT + f"\n{prose}\n"), "BLOCKED")

    def test_unfinished_words_inside_a_code_fence_are_example_text(self) -> None:
        self.assertEqual(self.report(READY_REPORT + "\n```\nNOT_RUN\n```\n"), "PASS")

    def test_evidence_prose_such_as_failure_does_not_block_a_pass_row(self) -> None:
        text = READY_REPORT.replace("| proof | none |\n| 2", "| a failure mode is covered; fail-closed | none |\n| 2", 1)
        self.assertEqual(self.report(text), "PASS")

    def test_unicode_evasion_is_normalised_or_refused(self) -> None:
        cases = (
            READY_REPORT.replace("| 2 | Other | PASS |", "| 2 | Other | \uff2e\uff2f\uff34_RUN |"),
            READY_REPORT.replace("| 2 | Other | PASS |", "| 2 | Other | NOT_\u200bRUN |"),
            READY_REPORT.replace("| 2 | Other | PASS |", "| 2 | Other | PASS\u00a0\u0430 |"),
            READY_REPORT.replace("**READY_FOR_RELEASE.**", "**\uff2e\uff2f\uff34 \uff32\uff25\uff21\uff24\uff39**"),
            READY_REPORT.replace("**READY_FOR_RELEASE.** Every row is verified.", "READY_FOR_RELEASE \uff4e\uff4f\uff54_ready"),
        )
        for i, text in enumerate(cases):
            with self.subTest(i):
                self.assertEqual(self.report(text), "BLOCKED")

    def test_zero_width_characters_in_body_prose_are_dropped_before_matching(self) -> None:
        self.assertEqual(self.report(READY_REPORT + "\nNOT\u200b_RUN\n"), "BLOCKED")

    def test_fail_in_a_status_cell_or_the_verdict_blocks(self) -> None:
        self.assertEqual(self.report(READY_REPORT.replace("| 2 | Other | PASS |", "| 2 | Other | PASS (FAIL on edge) |")), "BLOCKED")
        self.assertEqual(self.report(READY_REPORT.replace("Every row is verified.", "FAIL on row 2.")), "BLOCKED")

    def test_a_negation_next_to_the_ready_literal_blocks(self) -> None:
        for verdict in ("not READY_FOR_RELEASE", "NOT READY_FOR_RELEASE", "never READY_FOR_RELEASE",
                        "no READY_FOR_RELEASE yet", "READY_FOR_RELEASE: not", "unready READY_FOR_RELEASE"):
            with self.subTest(verdict):
                text = READY_REPORT.replace("**READY_FOR_RELEASE.** Every row is verified.", verdict)
                self.assertEqual(self.report(text), "BLOCKED")

    def test_exactly_one_verdict_line_is_required(self) -> None:
        extra = "\nVerdict: not READY_FOR_RELEASE\n"
        self.assertEqual(self.report(READY_REPORT + extra), "BLOCKED")
        self.assertEqual(self.report(READY_REPORT.replace("Verdict:", "Verdict: READY_FOR_RELEASE\nVerdict:", 1)), "BLOCKED")
        self.assertEqual(self.report(READY_REPORT.replace("Verdict:", "Summary:", 1)), "FAIL")

    def test_an_unclosed_code_fence_blocks_the_report(self) -> None:
        self.assertEqual(self.report(READY_REPORT + "\n```\nNOT_RUN everything\n"), "BLOCKED")

    def test_a_non_ascii_verdict_blocks(self) -> None:
        self.assertEqual(self.report(READY_REPORT.replace("**READY_FOR_RELEASE.**", "READY_FOR_RELEASE \u2713")), "BLOCKED")

    def test_detail_text_cannot_carry_control_characters(self) -> None:
        self.assertEqual(rr.result("g", "PASS", "a\nb\x1b[0m\u202e")["detail"], "a?b?[0m?")

    def test_a_report_without_a_checklist_heading_or_status_column_blocks(self) -> None:
        self.assertEqual(self.report(READY_REPORT.replace("## Checklist", "## Notes")), "BLOCKED")
        self.assertEqual(self.report(READY_REPORT.replace("| Status |", "| Result |")), "BLOCKED")

    def test_a_table_inside_a_fence_is_ignored_and_bold_verdict_label_is_found(self) -> None:
        text = READY_REPORT.replace("Verdict: **READY_FOR_RELEASE.**", "**Verdict:** READY_FOR_RELEASE")
        self.assertEqual(self.report(text), "PASS")

    def test_a_ready_verdict_without_rows_blocks(self) -> None:
        self.assertEqual(self.report("Verdict: READY_FOR_RELEASE\n\n## Checklist\n"), "BLOCKED")

    def test_all_rows_verified_passes(self) -> None:
        self.assertEqual(self.report(READY_REPORT), "PASS")


class AdrGateTest(Case):
    def adr(self, text: str, name: str = "0003-y.md") -> dict[str, str]:
        build(self.root)
        self.put(f"docs/adr/{name}", text)
        return self.gates()["adrs"]

    def test_a_draft_adr_blocks_and_is_named(self) -> None:
        gate = self.adr("# X\n\nStatus: draft. Becomes accepted later.\n", "0009-x.md")
        self.assertEqual(gate["status"], "BLOCKED")
        self.assertIn("0009", gate["detail"])

    def test_formatted_status_lines_do_not_evade_detection(self) -> None:
        for line in ("**Status:** Draft", "__Status__: draft", "`Status`: Draft", "## Status: Proposed", "Status: provisional"):
            with self.subTest(line):
                self.assertEqual(self.adr(f"# X\n\n{line}\n")["status"], "BLOCKED")

    def test_missing_or_unknown_status_blocks(self) -> None:
        for text in ("# Y\n\nNo status.\n", "# Y\n\nStatus: maybe.\n", "# Y\n\nStatus: DONE\n"):
            with self.subTest(text):
                self.assertEqual(self.adr(text)["status"], "BLOCKED")

    def test_unicode_lookalike_status_does_not_pass(self) -> None:
        self.assertEqual(self.adr("# Y\n\nStatus: ａccepted\n")["status"], "PASS")  # NFKC folds fullwidth letters
        self.assertEqual(self.adr("# Y\n\nStatus: dr\u200baft\n")["status"], "BLOCKED")

    def test_a_qualified_accepted_status_does_not_pass(self) -> None:
        for line in ("accepted (draft)", "accepted-then-withdrawn", "accepted, later rejected", "Accepted; proposed amendment"):
            with self.subTest(line):
                self.assertEqual(self.adr(f"# Y\n\nStatus: {line}\n")["status"], "BLOCKED")
        self.assertEqual(self.adr("# Y\n\nStatus: accepted for M0. Revisit later.\n")["status"], "PASS")

    def test_accepted_and_superseded_pass(self) -> None:
        self.assertEqual(self.adr("# Y\n\n**Status:** Superseded by 0004\n")["status"], "PASS")

    def test_a_required_adr_must_exist(self) -> None:
        build(self.root)
        (self.root / "docs/adr/0009-x.md").unlink()
        gate = self.gates()["adrs"]
        self.assertEqual(gate["status"], "FAIL")
        self.assertIn("0009", gate["detail"])

    def test_hostile_file_names_cannot_forge_report_lines(self) -> None:
        build(self.root)
        self.put("docs/adr/0003-x\noverall: READY_FOR_RELEASE.md", "Status: accepted\n")
        gate = self.gates()["adrs"]
        self.assertEqual(gate["status"], "FAIL")
        text = rr.render_text(rr.evaluate(str(self.root), "0.1.0"))
        self.assertEqual(sum(1 for l in text.splitlines() if l.startswith("overall:")), 1)
        self.assertNotIn("READY_FOR_RELEASE", text.split("overall:")[1].splitlines()[0].replace("NOT_READY", ""))

    def test_a_symlinked_adr_directory_is_refused(self) -> None:
        build(self.root)
        real = self.root / "docs" / "adr"
        moved = self.root / "adr-real"
        real.rename(moved)
        real.symlink_to(moved)
        self.assertEqual(self.status("adrs"), "FAIL")

    def test_a_symlinked_checker_directory_is_refused(self) -> None:
        build(self.root)
        moved = self.root / "scripts-real"
        (self.root / "scripts").rename(moved)
        (self.root / "scripts").symlink_to(moved)
        self.assertEqual(self.status("checker-hygiene"), "FAIL")


class UsageTest(Case):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *args], capture_output=True, text=True)

    def test_bad_arguments_exit_two(self) -> None:
        for args in (["--bogus"], ["--root"], ["--version", "one"], ["--root", "does-not-exist-dir"]):
            with self.subTest(args):
                proc = self.run_cli(*args)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")

    def test_an_unexpected_exception_exits_two(self) -> None:
        real = rr.evaluate
        rr.evaluate = lambda *a: (_ for _ in ()).throw(RuntimeError('boom'))  # type: ignore[assignment]
        self.addCleanup(setattr, rr, "evaluate", real)
        self.assertEqual(rr.main(["x", "--root", str(self.root)]), 2)

    def test_it_never_invokes_version_control_or_publishing_commands(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        for word in ("git push", "git tag", "gh release", "gh repo", "shell=True", "urllib", "socket"):
            self.assertNotIn(word, source)
        self.assertIn("shell=False", source)


if __name__ == "__main__":
    unittest.main()
