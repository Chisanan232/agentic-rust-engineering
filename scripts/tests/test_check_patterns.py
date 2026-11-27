"""Behavioural tests for scripts/check_patterns.py using throwaway git repos.

Each rule has a test that mutates one aspect of a valid pattern and asserts the
rule name and location in the output.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "check_patterns.py"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
PID = "demo-pattern"
PATH = f"skills/demo/references/patterns/{PID}.md"

GOOD = f"""---
id: {PID}
version: "1"
constraint: invariant
applies-to: test-verification
---
## Principle
A run that executed zero tests verifies nothing.
## Rationale
Exit status alone cannot tell verified from unverified.
## Applies when
- A test run is cited as evidence for a claim.
## Preconditions
- The runner output is available.
## Exceptions
- WHEN the claim is only that tests compile THEN NOT_APPLICABLE: cite a no-run build.
- WHEN the output cannot be obtained THEN BLOCKED(missing_tool): say what was missing.
## Alternatives
- Widen the selection and rerun.
## Trade-offs
- A wider selection costs time.
## Required evidence
- [observed] runner and exit status {{fields: exit}}
- [observed] executed and failed counts {{fields: ran, failed}}
## Verification
- tool or parser error -> ERROR
- ran = 0 -> EMPTY_SELECTION
- ran > 0 and failed = 0 and exit = 0 -> PASS
- ran > 0 and (failed > 0 or exit != 0) -> FAIL
- otherwise -> NOT_VERIFIED
## Escalation
- Attach the complete raw output.
## References
- https://example.invalid/doc (retrieved 2026-11-27)
"""
SKILL = f"""---
name: demo
description: Demo.
---
| [{PID}](references/patterns/{PID}.md) | test-verification: evidence |
"""


def run_git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=ENV)


def swap(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)


class CheckPatternsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()
        run_git(self.repo, "init", "-q")
        run_git(self.repo, "config", "user.email", "t@example.invalid")
        run_git(self.repo, "config", "user.name", "t")

    def add(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        run_git(self.repo, "add", "--", name)

    def pattern(self, text: str = GOOD, routed: bool = True) -> None:
        self.add(PATH, text)
        if routed:
            self.add("skills/demo/SKILL.md", SKILL)

    def add_to_index(self, name: str, text: str, mode: str = "100644") -> None:
        """Index-only entry, so case variants can coexist on a case-insensitive filesystem."""
        sha = subprocess.run(
            ["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
            input=text, capture_output=True, text=True, check=True, env=ENV,
        ).stdout.strip()
        run_git(self.repo, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{name}")

    def scan(self, root: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), str(root or self.repo)],
            capture_output=True, text=True, check=False, env=ENV,
        )

    def assert_finding(self, rule: str, line: int | None = None) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        loc = re.escape(PATH) + (rf":{line}" if line is not None else r"(?::\d+)?")
        self.assertRegex(proc.stdout, rf"(?m)^patterns: {re.escape(rule)} at {loc}$")

    def assert_clean(self, count: int = 1) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(f"patterns: PASS ({count} patterns)", proc.stdout)

    def mutated(self, old: str, new: str) -> str:
        return swap(GOOD, old, new)

    # --- clean ---
    def test_valid_pattern_is_clean(self) -> None:
        self.pattern()
        self.assert_clean()

    def test_no_patterns_is_clean(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.assert_clean(0)

    def test_other_reference_files_are_ignored(self) -> None:
        self.add("skills/demo/references/free-form.md", "no front matter at all\n")
        self.assert_clean(0)

    def test_blocked_exception_with_known_code_is_clean(self) -> None:
        for code in ("insufficient_evidence", "conflicting_policy", "missing_tool", "unsafe_scope"):
            with self.subTest(code=code):
                self.setUp()
                self.pattern(self.mutated("BLOCKED(missing_tool)", f"BLOCKED({code})"))
                self.assert_clean()

    # --- file level ---
    def test_non_markdown_file_in_patterns_directory(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.add("skills/demo/references/patterns/notes.txt", "x\n")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, r"(?m)^patterns: pattern-file-not-markdown at skills/demo/references/patterns/notes\.txt$")

    def test_file_over_line_cap(self) -> None:
        self.pattern(self.mutated("- Widen the selection and rerun.\n", "- Widen the selection and rerun.\n" + "- more\n" * 30))
        self.assert_finding("file-over-line-cap", 61)

    def test_file_at_line_cap_is_clean(self) -> None:
        lines = GOOD.count("\n")
        pad = "- more\n" * (60 - lines)
        self.pattern(self.mutated("- Widen the selection and rerun.\n", "- Widen the selection and rerun.\n" + pad))
        self.assert_clean()

    def test_symlink_is_not_a_regular_pattern_file(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        target = self.repo / "elsewhere.md"
        target.write_text(GOOD)
        link = self.repo / PATH
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink("../../../../elsewhere.md", link)
        run_git(self.repo, "add", "--", PATH)
        self.assert_finding("pattern-not-regular-file")

    # --- front matter ---
    def test_frontmatter_missing(self) -> None:
        self.pattern("## Principle\nx\n")
        self.assert_finding("frontmatter-missing", 1)

    def test_frontmatter_unterminated(self) -> None:
        self.pattern("---\nid: demo-pattern\n")
        self.assert_finding("frontmatter-unterminated", 1)

    def test_block_scalar_value_is_unsupported(self) -> None:
        self.pattern(self.mutated("applies-to: test-verification", "applies-to: >"))
        self.assert_finding("frontmatter-unsupported-syntax", 5)

    def test_backslash_in_value_is_unsupported(self) -> None:
        self.pattern(self.mutated('version: "1"', 'version: "1\\n"'))
        self.assert_finding("frontmatter-unsupported-syntax", 3)

    def test_duplicate_key(self) -> None:
        self.pattern(self.mutated("applies-to: test-verification\n", "applies-to: test-verification\napplies-to: other\n"))
        self.assert_finding("frontmatter-duplicate-key", 6)

    def test_key_outside_the_required_set(self) -> None:
        self.pattern(self.mutated("applies-to: test-verification\n", "applies-to: test-verification\nowner: someone\n"))
        self.assert_finding("frontmatter-key-not-allowed", 6)

    def test_required_key_missing(self) -> None:
        self.pattern(self.mutated("applies-to: test-verification\n", ""))
        self.assert_finding("frontmatter-key-missing", 1)

    def test_id_must_be_kebab_case(self) -> None:
        self.pattern(self.mutated(f"id: {PID}", "id: Demo_Pattern"))
        self.assert_finding("id-invalid", 2)

    def test_id_must_equal_file_name(self) -> None:
        self.pattern(self.mutated(f"id: {PID}", "id: other-pattern"))
        self.assert_finding("id-mismatch", 2)

    def test_version_must_be_a_quoted_positive_integer(self) -> None:
        for bad in ('version: 1', 'version: "0"', 'version: "1.2"', 'version: ""', "version: '1'"):
            with self.subTest(bad=bad):
                self.setUp()
                self.pattern(self.mutated('version: "1"', bad))
                proc = self.scan()
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertRegex(proc.stdout, r"(?m)^patterns: (version-invalid|frontmatter-unsupported-syntax) at ")

    def test_constraint_must_be_a_known_class(self) -> None:
        self.pattern(self.mutated("constraint: invariant", "constraint: mandatory"))
        self.assert_finding("constraint-invalid", 4)

    def test_every_constraint_class_is_clean(self) -> None:
        for cls in ("invariant", "approval-gated", "default"):
            with self.subTest(cls=cls):
                self.setUp()
                self.pattern(self.mutated("constraint: invariant", f"constraint: {cls}"))
                self.assert_clean()

    def test_applies_to_must_be_kebab_case(self) -> None:
        self.pattern(self.mutated("applies-to: test-verification", "applies-to: Test Verification"))
        self.assert_finding("applies-to-invalid", 5)

    # --- sections ---
    def test_unknown_section(self) -> None:
        self.pattern(self.mutated("## Escalation", "## Extras\n- x\n## Escalation"))
        self.assert_finding("section-unknown")

    def test_missing_section(self) -> None:
        self.pattern(self.mutated("## Trade-offs\n- A wider selection costs time.\n", ""))
        self.assert_finding("section-missing", 1)

    def test_duplicate_section(self) -> None:
        self.pattern(self.mutated("## Escalation\n- Attach the complete raw output.\n", "## Escalation\n- Attach the complete raw output.\n## Escalation\n- again\n"))
        self.assert_finding("section-duplicate", 1)

    def test_sections_out_of_order(self) -> None:
        swapped = self.mutated(
            "## Alternatives\n- Widen the selection and rerun.\n## Trade-offs\n- A wider selection costs time.\n",
            "## Trade-offs\n- A wider selection costs time.\n## Alternatives\n- Widen the selection and rerun.\n",
        )
        self.pattern(swapped)
        self.assert_finding("section-order", 1)

    def test_empty_section(self) -> None:
        self.pattern(self.mutated("## Preconditions\n- The runner output is available.\n", "## Preconditions\n"))
        self.assert_finding("section-empty")

    def test_code_fences_are_not_allowed_in_patterns(self) -> None:
        for fence in ("```", "~~~", "  ```"):
            with self.subTest(fence=fence):
                self.setUp()
                self.pattern(self.mutated("## Escalation\n- Attach the complete raw output.\n", f"## Escalation\n{fence}\n- ran >= 0 -> PASS\n{fence}\n- Attach the complete raw output.\n"))
                self.assert_finding("fence-not-allowed")

    def test_a_fenced_verification_line_cannot_hide_from_the_shape_checks(self) -> None:
        self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", "~~~\n- ran = 0 => EMPTY_SELECTION\n```\n- ran = 0 -> EMPTY_SELECTION"))
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertRegex(proc.stdout, r"(?m)^patterns: fence-not-allowed at ")

    # --- line shapes ---
    def test_evidence_line_must_be_tagged(self) -> None:
        self.pattern(self.mutated("- [observed] runner and exit status {fields: exit}", "- runner and exit status {fields: exit}"))
        self.assert_finding("evidence-malformed")

    def test_assumed_and_unknown_are_not_valid_required_kinds(self) -> None:
        for kind in ("assumed", "unknown", "guess"):
            with self.subTest(kind=kind):
                self.setUp()
                self.pattern(self.mutated("- [observed] runner and exit status {fields: exit}", f"- [{kind}] runner and exit status {{fields: exit}}"))
                self.assert_finding("evidence-kind-invalid")

    def test_inferred_and_user_reported_are_valid_required_kinds(self) -> None:
        for kind in ("inferred", "user_reported"):
            with self.subTest(kind=kind):
                self.setUp()
                self.pattern(self.mutated("- [observed] runner and exit status {fields: exit}", f"- [{kind}] runner and exit status {{fields: exit}}"))
                self.assert_clean()

    def test_exception_must_have_the_when_then_shape(self) -> None:
        self.pattern(self.mutated("- WHEN the claim is only that tests compile THEN NOT_APPLICABLE: cite a no-run build.", "- Sometimes it does not apply."))
        self.assert_finding("exception-malformed")

    def test_exception_outcome_must_be_known(self) -> None:
        self.pattern(self.mutated("THEN NOT_APPLICABLE:", "THEN MAYBE:"))
        self.assert_finding("exception-malformed")

    def test_blocked_exception_needs_a_reason_code(self) -> None:
        self.pattern(self.mutated("THEN BLOCKED(missing_tool):", "THEN BLOCKED:"))
        self.assert_finding("exception-blocked-needs-code")

    def test_blocked_reason_code_must_be_known(self) -> None:
        self.pattern(self.mutated("BLOCKED(missing_tool)", "BLOCKED(whatever)"))
        self.assert_finding("reason-code-unknown")

    def test_reference_needs_a_url_and_a_version_or_date(self) -> None:
        for bad in ("- https://example.invalid/doc", "- see the docs (retrieved 2026-11-27)", "- https://example.invalid/doc (recently)"):
            with self.subTest(bad=bad):
                self.setUp()
                self.pattern(self.mutated("- https://example.invalid/doc (retrieved 2026-11-27)", bad))
                self.assert_finding("reference-malformed")

    def test_reference_with_a_version_is_clean(self) -> None:
        self.pattern(self.mutated("(retrieved 2026-11-27)", "(v1.2.3)"))
        self.assert_clean()

    # --- verification list ---
    def test_verification_line_shape(self) -> None:
        self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", "- ran = 0 => EMPTY_SELECTION"))
        self.assert_finding("verification-malformed")

    def test_verification_state_must_be_known(self) -> None:
        self.pattern(self.mutated("-> EMPTY_SELECTION", "-> GREEN"))
        self.assert_finding("verification-state-unknown")

    def test_otherwise_must_be_last(self) -> None:
        self.pattern(self.mutated("- tool or parser error -> ERROR\n", "- otherwise -> NOT_VERIFIED\n- tool or parser error -> ERROR\n"))
        self.assert_finding("verification-otherwise-not-last")

    def test_list_must_end_with_otherwise_not_verified(self) -> None:
        for last in ("- otherwise -> PASS", "- ran = 0 -> EMPTY_SELECTION"):
            with self.subTest(last=last):
                self.setUp()
                self.pattern(self.mutated("- otherwise -> NOT_VERIFIED", last))
                self.assert_finding("verification-not-total")

    def test_invalid_condition_syntax(self) -> None:
        for bad in ("ran ~ 0", "ran = ", "= 0", "ran = zero", "(ran = 0", "ran = 0)", "ran = 0 and"):
            with self.subTest(bad=bad):
                self.setUp()
                self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", f"- {bad} -> EMPTY_SELECTION"))
                self.assert_finding("verification-condition-invalid")

    def test_mixing_and_with_or_requires_parentheses(self) -> None:
        self.pattern(self.mutated("ran > 0 and failed = 0 and exit = 0 -> PASS", "ran > 0 and failed = 0 or exit = 0 -> PASS"))
        self.assert_finding("verification-condition-ambiguous")

    def test_fields_must_be_declared_in_required_evidence(self) -> None:
        self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", "- executed = 0 -> EMPTY_SELECTION"))
        self.assert_finding("verification-field-undeclared")

    def test_all_comparison_operators_are_accepted(self) -> None:
        for op in ("=", "!=", ">", "<", ">=", "<="):
            with self.subTest(op=op):
                self.setUp()
                self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", f"- ran {op} 0 -> EMPTY_SELECTION"))
                self.assert_clean()

    # --- routing ---
    def test_pattern_must_be_linked_from_skill_md(self) -> None:
        self.add(PATH, GOOD)
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo.\n---\nno links\n")
        self.assert_finding("pattern-not-routed", 1)

    def test_pattern_without_a_skill_md_is_not_routed(self) -> None:
        self.pattern(routed=False)
        self.assert_finding("pattern-not-routed", 1)

    # --- failure handling ---
    def test_output_never_echoes_file_content(self) -> None:
        marker = "unique-principle-marker"
        self.pattern(self.mutated("A run that executed zero tests verifies nothing.", marker).replace("version: \"1\"", "version: 1"))
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(marker, proc.stdout + proc.stderr)

    def test_path_with_newline_cannot_forge_output_lines(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.add("skills/demo/references/patterns/a\npatterns: PASS (0 patterns).md", GOOD)
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        for line in proc.stdout.splitlines():
            self.assertTrue(line.startswith("patterns: "), line)

    def test_untracked_files_are_out_of_scope(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        bad = self.repo / "skills/demo/references/patterns/bad.md"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("not a pattern\n")
        self.assert_clean(0)

    def test_subdirectory_root_checks_the_whole_repository(self) -> None:
        self.add("docs/ok.txt", "ok\n")
        self.pattern(self.mutated("constraint: invariant", "constraint: mandatory"))
        proc = self.scan(root=self.repo / "docs")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^patterns: constraint-invalid at ")

    def test_corrupt_index_is_an_error_not_a_pass(self) -> None:
        self.pattern()
        (self.repo / ".git" / "index").write_bytes(b"garbage")
        proc = self.scan()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn("PASS", proc.stdout)

    def test_non_repository_is_an_error(self) -> None:
        outside = Path(self._tmp.name) / "plain"
        outside.mkdir()
        env = {**ENV, "GIT_CEILING_DIRECTORIES": self._tmp.name}
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), str(outside)],
            capture_output=True, text=True, check=False, env=env,
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("patterns: ERROR", proc.stderr)

    def test_too_many_arguments_is_a_usage_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "a", "b"],
            capture_output=True, text=True, check=False, env=ENV,
        )
        self.assertEqual(proc.returncode, 2)

    # --- review hardening ---
    def test_routing_requires_a_real_markdown_link(self) -> None:
        bad_skills = {
            "backup file name": f"| [x](references/patterns/{PID}.md.bak) | test-verification |\n",
            "plain text mention": f"see references/patterns/{PID}.md for more test-verification\n",
            "prefixed path": f"| [x](xreferences/patterns/{PID}.md) | test-verification |\n",
            "html comment": f"<!-- [x](references/patterns/{PID}.md) test-verification -->\n",
            "inside a fence": f"```\n| [x](references/patterns/{PID}.md) | test-verification |\n```\n",
        }
        for label, body in bad_skills.items():
            with self.subTest(case=label):
                self.setUp()
                self.add(PATH, GOOD)
                self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo.\n---\n" + body)
                self.assert_finding("pattern-not-routed", 1)

    def test_route_table_line_must_contain_the_applies_to_token(self) -> None:
        self.add(PATH, GOOD)
        self.add("skills/demo/SKILL.md", f"---\nname: demo\ndescription: Demo.\n---\n| [x](references/patterns/{PID}.md) | evidence |\n")
        self.assert_finding("applies-to-not-routed", 1)

    def test_patterns_in_subdirectories_are_not_silently_skipped(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.add("skills/demo/references/patterns/sub/x.md", GOOD)
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^patterns: pattern-path-invalid at skills/demo/references/patterns/sub/x\.md$")

    def test_nested_pattern_layouts_are_not_silently_skipped(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.add("skills/demo/a/references/patterns/x.md", GOOD)
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^patterns: pattern-path-invalid at skills/demo/a/references/patterns/x\.md$")

    def test_duplicate_pattern_ids_across_skills(self) -> None:
        self.pattern()
        self.add(f"skills/other/references/patterns/{PID}.md", GOOD)
        self.add("skills/other/SKILL.md", SKILL)
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertRegex(proc.stdout, rf"(?m)^patterns: id-duplicate at skills/other/references/patterns/{PID}\.md$")

    def test_text_between_front_matter_and_first_section(self) -> None:
        self.pattern(self.mutated("---\n## Principle", "---\nstray prose\n## Principle"))
        self.assert_finding("text-before-first-section", 7)

    def test_nul_bytes_and_invalid_utf8(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.add(PATH, GOOD.replace("verifies nothing", "verifies\x00nothing"))
        self.assert_finding("nul-byte", 1)
        self.setUp()
        path = self.repo / PATH
        path.parent.mkdir(parents=True)
        path.write_bytes(GOOD.encode().replace(b"verifies nothing", b"verifies \xff\xfe"))
        run_git(self.repo, "add", "--", PATH)
        self.add("skills/demo/SKILL.md", SKILL)
        self.assert_finding("not-utf8")

    def test_line_separators_other_than_newline_are_refused(self) -> None:
        for sep in ("\r", "\u0085", " ", " "):
            with self.subTest(sep=hex(ord(sep))):
                self.setUp()
                self.pattern(self.mutated("verifies nothing.", f"verifies{sep}nothing."))
                self.assert_finding("line-separator-unsupported", 8)

    def test_overlong_lines_are_refused_before_any_regex_runs(self) -> None:
        hostile = "- WHEN a THEN ADOPT: x" + " THEN ADOPT: x" * 5000
        self.pattern(self.mutated("- WHEN the claim is only that tests compile THEN NOT_APPLICABLE: cite a no-run build.", hostile))
        self.assert_finding("line-too-long", 16)

    def test_line_of_exactly_the_length_cap_is_accepted(self) -> None:
        line = "- A run that executed zero tests " + "x" * (1000 - len("- A run that executed zero tests "))
        self.assertEqual(len(line), 1000)
        self.pattern(self.mutated("- A test run is cited as evidence for a claim.", line))
        self.assert_clean()

    def test_deeply_nested_conditions_do_not_crash_the_checker(self) -> None:
        for depth in (21, 400):
            with self.subTest(depth=depth):
                self.setUp()
                cond = "(" * depth + "ran = 0" + ")" * depth
                self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", f"- {cond} -> EMPTY_SELECTION"))
                self.assert_finding("verification-condition-invalid")

    def test_moderate_nesting_is_accepted(self) -> None:
        self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", "- ((ran = 0)) -> EMPTY_SELECTION"))
        self.assert_clean()

    def test_numbers_must_be_short_ascii_digits(self) -> None:
        for num in ("٠", "99999999999999999999", "1_0", "-1"):
            with self.subTest(num=num):
                self.setUp()
                self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", f"- ran = {num} -> EMPTY_SELECTION"))
                self.assert_finding("verification-condition-invalid")

    def test_tool_error_atom_cannot_be_combined(self) -> None:
        self.pattern(self.mutated("- tool or parser error -> ERROR", "- tool or parser error and ran = 0 -> ERROR"))
        self.assert_finding("verification-condition-invalid")

    def test_references_need_a_real_host_and_a_real_date(self) -> None:
        for bad in ("- http://x (v1)", "- https://example.invalid/doc (1whatever)", "- https://example.invalid/doc (retrieved 9999-99-99)",
                    "- https://example.invalid/doc (retrieved 2026-02-30)", "- https://example.invalid/doc (retrieved 26-1-1)"):
            with self.subTest(bad=bad):
                self.setUp()
                self.pattern(self.mutated("- https://example.invalid/doc (retrieved 2026-11-27)", bad))
                self.assert_finding("reference-malformed")

    def test_front_matter_values_with_trailing_whitespace_are_refused(self) -> None:
        for key, old in (("id", f"id: {PID}"), ("constraint", "constraint: invariant")):
            with self.subTest(key=key):
                self.setUp()
                self.pattern(self.mutated(old, old + "  "))
                self.assert_finding("frontmatter-unsupported-syntax")

    def test_git_environment_cannot_redirect_the_check(self) -> None:
        self.pattern(self.mutated("constraint: invariant", "constraint: mandatory"))
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        run_git(other, "init", "-q")
        for var, value in (("GIT_DIR", str(other / ".git")), ("GIT_INDEX_FILE", os.devnull)):
            with self.subTest(var=var):
                proc = subprocess.run(
                    [sys.executable, "-I", str(SCRIPT), str(self.repo)],
                    capture_output=True, text=True, check=False, env={**ENV, var: value},
                )
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertRegex(proc.stdout, r"(?m)^patterns: constraint-invalid at ")

    # --- round 2 hardening ---
    def test_pattern_directory_case_variants_are_not_silently_skipped(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        for path in ("skills/demo/references/Patterns/y.md", "skills/demo/references/PATTERNS/y.md", "Skills/demo/references/patterns/y.md"):
            with self.subTest(path=path):
                self.setUp()
                self.add("skills/demo/SKILL.md", SKILL)
                self.add_to_index(path, GOOD)
                proc = self.scan()
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertRegex(proc.stdout, rf"(?m)^patterns: pattern-path-invalid at {re.escape(path)}$")

    def test_symlinked_patterns_directory_is_flagged(self) -> None:
        self.add("skills/demo/SKILL.md", SKILL)
        self.add_to_index("skills/demo/references/patterns", "../elsewhere", mode="120000")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertRegex(proc.stdout, r"(?m)^patterns: pattern-path-invalid at skills/demo/references/patterns$")

    def test_routing_cannot_be_faked(self) -> None:
        link = f"[x](references/patterns/{PID}.md)"
        fakes = {
            "unterminated comment": f"<!--\n| {link} | test-verification |\n",
            "link split by a comment": f"| [x](refer<!-- -->ences/patterns/{PID}.md) | test-verification |\n",
            "four-backtick fence holding a three-backtick line": f"````\n```\n| {link} | test-verification |\n",
            "tilde fence holding a backtick line": f"~~~\n```\n| {link} | test-verification |\n~~~\n",
            "inline code": f"| `{link}` | test-verification |\n",
            "indented code": f"    | {link} | test-verification |\n",
            "block quote": f"> | {link} | test-verification |\n",
            "image": f"| !{link} | test-verification |\n",
        }
        for label, body in fakes.items():
            with self.subTest(case=label):
                self.setUp()
                self.add(PATH, GOOD)
                self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo.\n---\n" + body)
                self.assert_finding("pattern-not-routed", 1)

    def test_a_real_route_after_closed_constructs_is_accepted(self) -> None:
        body = (f"<!-- note -->\n```\ncode\n```\n~~~~\nmore\n~~~~\n"
                f"| [x](references/patterns/{PID}.md) | test-verification: evidence |\n")
        self.add(PATH, GOOD)
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo.\n---\n" + body)
        self.assert_clean()

    def test_applies_to_must_be_a_whole_word_outside_the_link_target(self) -> None:
        text = GOOD.replace("applies-to: test-verification", "applies-to: demo")
        for label, row in {
            "token only inside the link target": f"| [x](references/patterns/{PID}.md) | evidence |\n",
            "token only as part of a longer word": f"| [x](references/patterns/{PID}.md) | demonstration |\n",
        }.items():
            with self.subTest(case=label):
                self.setUp()
                self.add(PATH, text)
                self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo.\n---\n" + row)
                self.assert_finding("applies-to-not-routed", 1)

    def test_unterminated_comment_flood_does_not_stall_the_checker(self) -> None:
        import time
        self.add(PATH, GOOD)
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo.\n---\n" + "<!-- " * 60000)
        started = time.monotonic()
        self.assert_finding("pattern-not-routed", 1)
        self.assertLess(time.monotonic() - started, 20)

    def test_fences_in_block_quotes_and_lists_are_not_allowed(self) -> None:
        for prefix in ("> ```", "- ```", "1. ~~~", "> > ```"):
            with self.subTest(prefix=prefix):
                self.setUp()
                self.pattern(self.mutated("## Escalation\n- Attach the complete raw output.\n", f"## Escalation\n{prefix}\n- Attach the complete raw output.\n"))
                self.assert_finding("fence-not-allowed")

    def test_vertical_tab_form_feed_and_file_separator_are_refused(self) -> None:
        for sep in ("\x0b", "\x0c", "\x1c"):
            with self.subTest(sep=hex(ord(sep))):
                self.setUp()
                self.pattern(self.mutated("verifies nothing.", f"verifies{sep}nothing."))
                self.assert_finding("line-separator-unsupported", 8)

    def test_html_comments_are_not_allowed_in_patterns(self) -> None:
        self.pattern(self.mutated("## Preconditions\n- The runner output is available.\n", "## Preconditions\n<!-- hidden -->\n- The runner output is available.\n"))
        self.assert_finding("html-comment-not-allowed", 14)

    def test_findings_output_is_capped(self) -> None:
        many = "".join(f"junk{i}\n" for i in range(400))
        self.pattern(self.mutated("---\n## Principle", "---\n## Principle\n" + many + "## Rationale") if False else GOOD.replace("## Escalation\n", "## Escalation\n" + "".join(f"- ```\n" for _ in range(300))))
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertLessEqual(len(proc.stdout.splitlines()), 201)
        self.assertIn("more findings not shown", proc.stdout)

    def test_reference_hosts_must_look_like_domain_names(self) -> None:
        for bad in ("https://-.-/x", "http://127.0.0.1/x", "https://example./x", "https://.example.com/x", "https://exa mple.com/x"):
            with self.subTest(bad=bad):
                self.setUp()
                self.pattern(self.mutated("- https://example.invalid/doc (retrieved 2026-11-27)", f"- {bad} (retrieved 2026-11-27)"))
                self.assert_finding("reference-malformed")

    def test_reference_with_port_and_path_is_accepted(self) -> None:
        self.pattern(self.mutated("https://example.invalid/doc", "https://docs.example.com:8443/a/b?c=d#e"))
        self.assert_clean()

    def test_missing_required_keys_never_crash_the_checker(self) -> None:
        for old in ('version: "1"\n', f"id: {PID}\n", "constraint: invariant\n"):
            with self.subTest(old=old):
                self.setUp()
                self.pattern(self.mutated(old, ""))
                proc = self.scan()
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_empty_verification_and_evidence_sections_never_crash(self) -> None:
        for section in ("## Verification\n", "## Required evidence\n"):
            with self.subTest(section=section):
                self.setUp()
                text = re.sub(rf"{re.escape(section)}(?:- .*\n)+", section, GOOD)
                self.pattern(text)
                proc = self.scan()
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertRegex(proc.stdout, r"(?m)^patterns: section-empty at ")

    def test_evidence_line_without_a_fields_suffix_is_allowed(self) -> None:
        self.pattern(self.mutated("- [observed] runner and exit status {fields: exit}", "- [observed] the runner name and version"))
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, r"(?m)^patterns: verification-field-undeclared at ")

    def test_last_line_is_checked_without_a_trailing_newline(self) -> None:
        self.pattern(GOOD.rstrip("\n"))
        self.assert_clean()
        self.setUp()
        self.pattern(GOOD.rstrip("\n").replace("- https://example.invalid/doc (retrieved 2026-11-27)", "- not a reference"))
        self.assert_finding("reference-malformed")

    def test_blank_lines_in_front_matter_and_quoted_values_are_accepted(self) -> None:
        self.pattern(self.mutated(f"id: {PID}\nversion", f'id: "{PID}"\n\nversion'))
        self.assert_clean()

    def test_condition_must_not_continue_after_a_complete_comparison(self) -> None:
        self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", "- ran = 0 failed = 0 -> EMPTY_SELECTION"))
        self.assert_finding("verification-condition-invalid")

    def test_not_run_is_an_accepted_state(self) -> None:
        self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", "- ran = 0 -> NOT_RUN"))
        self.assert_clean()

    def test_depth_and_number_boundaries(self) -> None:
        for cond, ok in (("(" * 20 + "ran = 0" + ")" * 20, True), ("ran = 123456789", True), ("ran = 1234567890", False)):
            with self.subTest(cond=cond):
                self.setUp()
                self.pattern(self.mutated("- ran = 0 -> EMPTY_SELECTION", f"- {cond} -> EMPTY_SELECTION"))
                if ok:
                    self.assert_clean()
                else:
                    self.assert_finding("verification-condition-invalid")

    def test_line_length_cap_boundary(self) -> None:
        over = "- A run that executed zero tests " + "x" * (1001 - len("- A run that executed zero tests "))
        self.pattern(self.mutated("- A test run is cited as evidence for a claim.", over))
        self.assert_finding("line-too-long", 12)

    def test_real_pattern_gives_the_right_state_for_realistic_runner_outcomes(self) -> None:
        real = Path(__file__).resolve().parents[2] / "skills/rust-engineering/references/patterns/verify-empty-test-selection.md"
        lines = real.read_text(encoding="utf-8").split("## Verification\n", 1)[1].split("## ", 1)[0].strip().splitlines()
        rules = []
        for line in lines:
            cond, state = re.fullmatch(r"- (.+) -> ([A-Z_]+)", line).groups()
            expr = cond.replace("tool or parser error", "tool_error").replace(" = ", " == ")
            rules.append((expr, state))

        def evaluate(fields: dict) -> str:
            for expr, state in rules:
                if expr == "otherwise":
                    return state
                try:
                    if eval(expr, {"__builtins__": {}}, dict(fields)):  # fixed, repository-owned expressions
                        return state
                except NameError:
                    continue
            raise AssertionError("list is not total")

        ok = {"tool_error": False, "counts_found": 1, "advisory_empty": 0}
        cases = {
            "cargo test passes": ({**ok, "ran": 3, "passed": 3, "failed": 0, "exit": 0}, "PASS"),
            "cargo test with a failing test": ({**ok, "ran": 2, "passed": 1, "failed": 1, "exit": 101}, "FAIL"),
            "cargo test empty selection": ({**ok, "ran": 0, "passed": 0, "failed": 0, "exit": 0}, "EMPTY_SELECTION"),
            "cargo test compile error": ({"tool_error": False, "counts_found": 0, "advisory_empty": 0, "exit": 101}, "ERROR"),
            "early target empty, later target crashes": ({**ok, "ran": 0, "passed": 0, "failed": 0, "exit": 101}, "ERROR"),
            "killed by a timeout after an empty target": ({**ok, "ran": 0, "passed": 0, "failed": 0, "exit": 124}, "ERROR"),
            "nextest passes": ({**ok, "ran": 2, "passed": 2, "failed": 0, "exit": 0}, "PASS"),
            "nextest no tests, default advisory exit": ({**ok, "advisory_empty": 1, "ran": 0, "passed": 0, "failed": 0, "exit": 4}, "EMPTY_SELECTION"),
            "nextest no tests with --no-tests=pass": ({**ok, "ran": 0, "passed": 0, "failed": 0, "exit": 0}, "EMPTY_SELECTION"),
            "nextest killed, no summary": ({"tool_error": False, "counts_found": 0, "advisory_empty": 0, "exit": 137}, "ERROR"),
            "tool or parser failure": ({**ok, "tool_error": True, "ran": 5, "passed": 5, "failed": 0, "exit": 0}, "ERROR"),
            "counts present but exit status missing": ({**ok, "ran": 5, "passed": 5, "failed": 0}, "NOT_VERIFIED"),
        }
        for label, (fields, want) in cases.items():
            with self.subTest(outcome=label):
                self.assertEqual(evaluate(fields), want)


if __name__ == "__main__":
    unittest.main()
