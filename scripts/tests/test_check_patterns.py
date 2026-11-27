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
| [{PID}](references/patterns/{PID}.md) | evidence |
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

    def test_headings_inside_code_fences_are_ignored(self) -> None:
        self.pattern(self.mutated("## Escalation\n- Attach the complete raw output.\n", "## Escalation\n```\n## Not a section\n```\n- Attach the complete raw output.\n"))
        self.assert_clean()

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


if __name__ == "__main__":
    unittest.main()
