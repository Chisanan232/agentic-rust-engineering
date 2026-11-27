"""Behavioural tests for scripts/check_skills.py using throwaway git repos.

Each rule has a test that asserts the rule name and location in the output, so
a checker that exits 1 silently cannot pass.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "check_skills.py"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def run_git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=ENV)


def skill_md(name: str = "demo", description: str = "Does a demo thing.", extra: str = "", body: str = "Body.\n") -> str:
    return f"---\nname: {name}\ndescription: {description}\n{extra}---\n{body}"


class CheckSkillsTest(unittest.TestCase):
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

    def add_to_index(self, name: str, text: str) -> None:
        """Add an entry to the index only, so case variants can coexist on any filesystem."""
        sha = subprocess.run(
            ["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
            input=text, capture_output=True, text=True, check=True, env=ENV,
        ).stdout.strip()
        run_git(self.repo, "update-index", "--add", "--cacheinfo", f"100644,{sha},{name}")

    def scan(self, root: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), str(root or self.repo)],
            capture_output=True, text=True, check=False, env=ENV,
        )

    def assert_finding(self, rule: str, location: str) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, rf"(?m)^skills: {re.escape(rule)} at {re.escape(location)}$")

    def assert_clean(self) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("skills: PASS", proc.stdout)

    def valid_skill(self, name: str = "demo") -> None:
        self.add(f"skills/{name}/SKILL.md", skill_md(name=name, body="See [ref](references/a.md).\n"))
        self.add(f"skills/{name}/references/a.md", "# A\n")

    # --- clean states ---
    def test_empty_repository_is_clean(self) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("skills: PASS (0 entries)", proc.stdout)

    def test_valid_skill_is_clean(self) -> None:
        self.valid_skill()
        self.assert_clean()

    def test_metadata_map_and_optional_keys_are_allowed(self) -> None:
        extra = "license: MIT OR Apache-2.0\ncompatibility: any\nmetadata:\n  author: someone\n  version: 1\n"
        self.add("skills/demo/SKILL.md", skill_md(extra=extra))
        self.assert_clean()

    # --- layout rules ---
    def test_skill_md_outside_skills(self) -> None:
        self.add("docs/SKILL.md", skill_md())
        self.assert_finding("skill-md-outside-skills", "docs/SKILL.md")

    def test_skill_md_wrong_case_outside_skills(self) -> None:
        self.add("docs/skill.md", skill_md())
        self.assert_finding("skill-md-outside-skills", "docs/skill.md")

    def test_skill_md_too_deep(self) -> None:
        self.add("skills/demo/sub/SKILL.md", skill_md())
        self.assert_finding("skill-md-outside-skills", "skills/demo/sub/SKILL.md")

    def test_host_directories_are_flagged_at_any_depth(self) -> None:
        for path in (".claude/x.md", "sub/.agents/y.md", ".codex/z.md"):
            with self.subTest(path=path):
                self.setUp()
                self.add(path, "x\n")
                self.assert_finding("host-dir-tracked", path)

    def test_plugin_manifest_directory_is_not_a_host_dir(self) -> None:
        self.add(".claude-plugin/plugin.json", "{}\n")
        self.assert_clean()

    def test_root_entries_outside_the_allowlist(self) -> None:
        paths = ("bin/tool", "hooks/h.json", "agents/a.md", "commands/c.md", "monitors/m", "evals/e",
                 ".mcp.json", ".lsp.json", "settings.json", "output-styles/s.md", "themes/t.json",
                 "workflows/w.yml", "CLAUDE.md", "Makefile")
        for path in paths:
            with self.subTest(path=path):
                self.setUp()
                self.add(path, "x\n")
                self.assert_finding("root-entry-not-allowed", path)

    def test_every_allowlisted_root_entry_is_clean(self) -> None:
        for path in ("README.md", "LICENSE-MIT", "LICENSE-APACHE", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md",
                     ".gitignore", ".github/CODEOWNERS", ".claude-plugin/plugin.json", "schemas/a.json",
                     "evaluation/b.md", "docs/c.md", "scripts/d.py"):
            with self.subTest(path=path):
                self.setUp()
                self.add(path, "{}\n" if path.endswith(".json") else "x\n")
                self.assert_clean()

    def test_nested_bin_is_allowed(self) -> None:
        self.add("skills/demo/scripts/bin/tool", "x\n")
        self.add("skills/demo/SKILL.md", skill_md())
        self.assert_clean()

    def test_stray_file_directly_under_skills(self) -> None:
        self.add("skills/README.md", "x\n")
        self.assert_finding("skills-stray-file", "skills/README.md")

    def test_skill_directory_without_skill_md(self) -> None:
        self.add("skills/demo/references/a.md", "# A\n")
        self.assert_finding("skill-md-missing", "skills/demo")

    def test_gitlink_inside_skills(self) -> None:
        run_git(self.repo, "update-index", "--add", "--cacheinfo", "160000," + "a" * 40 + ",skills/demo/vendored")
        self.assert_finding("gitlink-tracked", "skills/demo/vendored")

    def test_symlink_inside_skills(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md())
        os.symlink("SKILL.md", self.repo / "skills/demo/alias.md")
        run_git(self.repo, "add", "--", "skills/demo/alias.md")
        self.assert_finding("symlink-tracked", "skills/demo/alias.md")

    # --- manifest rules ---
    def test_unlisted_key_in_plugin_manifest(self) -> None:
        for key in ("hooks", "mcpServers", "lspServers", "monitors", "agents", "commands", "workflows",
                    "outputStyles", "themes", "experimental", "skills", "dependencies", "channels", "unknownFutureKey"):
            with self.subTest(key=key):
                self.setUp()
                self.add("plugin.json", f'{{"name": "demo", "{key}": {{}}}}\n')
                self.assert_finding("manifest-key-not-allowed", "plugin.json")

    def test_every_allowlisted_plugin_key_is_clean(self) -> None:
        doc = ('{"name": "demo", "version": "0.1.0", "description": "d", "author": "a", "license": "MIT",'
               ' "homepage": "h", "repository": "r", "keywords": ["k"]}\n')
        self.add(".claude-plugin/plugin.json", doc)
        self.assert_clean()

    def test_unlisted_key_inside_a_marketplace_entry(self) -> None:
        self.add(".claude-plugin/marketplace.json", '{"name": "m", "plugins": [{"name": "demo", "hooks": {}}]}\n')
        self.assert_finding("manifest-key-not-allowed", ".claude-plugin/marketplace.json")

    def test_unlisted_top_level_key_in_marketplace(self) -> None:
        self.add(".claude-plugin/marketplace.json", '{"name": "m", "plugins": [], "hooks": {}}\n')
        self.assert_finding("manifest-key-not-allowed", ".claude-plugin/marketplace.json")

    def test_marketplace_plugins_must_be_a_list_of_objects(self) -> None:
        self.add(".claude-plugin/marketplace.json", '{"name": "m", "plugins": ["demo"]}\n')
        self.assert_finding("manifest-key-not-allowed", ".claude-plugin/marketplace.json")

    def test_unparseable_manifest(self) -> None:
        self.add("plugin.json", "{not json\n")
        self.assert_finding("manifest-unparseable", "plugin.json")

    def test_manifest_that_is_not_an_object(self) -> None:
        self.add(".claude-plugin/plugin.json", "[]\n")
        self.assert_finding("manifest-unparseable", ".claude-plugin/plugin.json")

    def test_plain_manifests_that_agree_are_clean(self) -> None:
        doc = '{"name": "demo", "version": "0.1.0", "description": "d"}\n'
        self.add("plugin.json", doc)
        self.add(".claude-plugin/plugin.json", doc)
        self.add(".claude-plugin/marketplace.json", '{"name": "m", "plugins": [{"name": "demo", "source": "./"}]}\n')
        self.assert_clean()

    def test_manifests_that_disagree(self) -> None:
        self.add("plugin.json", '{"name": "demo", "version": "0.1.0"}\n')
        self.add(".claude-plugin/plugin.json", '{"name": "demo", "version": "0.2.0"}\n')
        self.assert_finding("manifest-disagree", ".claude-plugin/plugin.json")

    def test_marketplace_entry_name_must_match_plugin_name(self) -> None:
        self.add(".claude-plugin/plugin.json", '{"name": "demo"}\n')
        self.add(".claude-plugin/marketplace.json", '{"name": "m", "plugins": [{"name": "other"}]}\n')
        self.assert_finding("marketplace-name-mismatch", ".claude-plugin/marketplace.json")

    # --- front matter rules ---
    def test_frontmatter_missing(self) -> None:
        self.add("skills/demo/SKILL.md", "No front matter.\n")
        self.assert_finding("frontmatter-missing", "skills/demo/SKILL.md:1")

    def test_frontmatter_unterminated(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: x\n")
        self.assert_finding("frontmatter-unterminated", "skills/demo/SKILL.md:1")

    def test_key_outside_allowed_set(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(extra="when_to_use: sometimes\n"))
        self.assert_finding("frontmatter-key-not-allowed", "skills/demo/SKILL.md:4")

    def test_allowed_tools_is_banned(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(extra="allowed-tools: Bash(cargo:*)\n"))
        self.assert_finding("allowed-tools-banned", "skills/demo/SKILL.md:4")

    def test_block_scalar_description_is_unsupported(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: >\n  folded\n---\nBody\n")
        self.assert_finding("frontmatter-unsupported-syntax", "skills/demo/SKILL.md:3")

    def test_duplicate_key(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(extra="name: demo\n"))
        self.assert_finding("frontmatter-duplicate-key", "skills/demo/SKILL.md:4")

    def test_name_missing(self) -> None:
        self.add("skills/demo/SKILL.md", "---\ndescription: x\n---\nBody\n")
        self.assert_finding("name-missing", "skills/demo/SKILL.md:1")

    def test_name_invalid(self) -> None:
        self.add("skills/Demo/SKILL.md", skill_md(name="Demo"))
        self.assert_finding("name-invalid", "skills/Demo/SKILL.md:2")

    def test_name_with_double_hyphen_is_invalid(self) -> None:
        self.add("skills/a--b/SKILL.md", skill_md(name="a--b"))
        self.assert_finding("name-invalid", "skills/a--b/SKILL.md:2")

    def test_name_longer_than_64_is_invalid(self) -> None:
        long_name = "a" * 65
        self.add(f"skills/{long_name}/SKILL.md", skill_md(name=long_name))
        self.assert_finding("name-invalid", f"skills/{long_name}/SKILL.md:2")

    def test_name_directory_mismatch(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(name="other"))
        self.assert_finding("name-dir-mismatch", "skills/demo/SKILL.md:2")

    def test_description_missing(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: demo\n---\nBody\n")
        self.assert_finding("description-missing", "skills/demo/SKILL.md:1")

    def test_description_over_budget(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(description="d" * 601))
        self.assert_finding("description-over-budget", "skills/demo/SKILL.md:3")

    def test_description_over_spec_limit(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(description="d" * 1025))
        self.assert_finding("description-too-long", "skills/demo/SKILL.md:3")

    def test_description_at_budget_is_clean(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(description="d" * 600))
        self.assert_clean()

    def test_skill_md_over_line_budget(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="line\n" * 260))
        self.assert_finding("skill-md-over-budget", "skills/demo/SKILL.md:1")

    def test_skill_md_over_byte_budget_with_few_lines(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="x" * 17000 + "\n"))
        self.assert_finding("skill-md-over-budget", "skills/demo/SKILL.md:1")

    # --- link rules ---
    def test_broken_link(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="[x](references/missing.md)\n"))
        self.assert_finding("link-broken", "skills/demo/SKILL.md:5")

    def test_link_escaping_the_skill(self) -> None:
        self.add("README.md", "# r\n")
        self.add("skills/demo/SKILL.md", skill_md(body="[x](../../README.md)\n"))
        self.assert_finding("link-escapes-skill", "skills/demo/SKILL.md:5")

    def test_absolute_link_escapes(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="[x](/etc/hosts)\n"))
        self.assert_finding("link-escapes-skill", "skills/demo/SKILL.md:5")

    def test_link_into_a_sibling_skill_escapes(self) -> None:
        self.valid_skill("other")
        self.add("skills/demo/SKILL.md", skill_md(body="[x](../other/SKILL.md)\n"))
        self.assert_finding("link-escapes-skill", "skills/demo/SKILL.md:5")

    def test_broken_link_inside_a_reference_file(self) -> None:
        self.valid_skill()
        self.add("skills/demo/references/b.md", "[x](nope.md)\n")
        self.assert_finding("link-broken", "skills/demo/references/b.md:1")

    def test_external_anchor_and_directory_links_are_fine(self) -> None:
        body = "[a](https://example.invalid/x) [b](#top) [c](references/) [d](references/a.md#sec)\n"
        self.add("skills/demo/SKILL.md", skill_md(body=body))
        self.add("skills/demo/references/a.md", "# A\n")
        self.assert_clean()

    def test_links_inside_code_fences_are_ignored(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="```\n[x](missing.md)\n```\n"))
        self.assert_clean()

    # --- failure handling ---
    def test_output_never_echoes_file_content(self) -> None:
        marker = "unique-description-marker"
        self.add("skills/demo/SKILL.md", skill_md(description=marker, extra="allowed-tools: x\n"))
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(marker, proc.stdout + proc.stderr)

    def test_path_with_newline_cannot_forge_output_lines(self) -> None:
        self.add("docs/.agents/a\nskills: PASS (0 entries)", "x\n")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(len(proc.stdout.splitlines()), 1, proc.stdout)
        self.assertRegex(proc.stdout, r'^skills: host-dir-tracked at "docs/.agents/a\\nskills: PASS')

    def test_untracked_files_are_out_of_scope(self) -> None:
        self.add("README.md", "ok\n")
        (self.repo / "CLAUDE.md").write_text("x\n")
        self.assert_clean()

    def test_subdirectory_root_checks_the_whole_repository(self) -> None:
        self.add("docs/ok.txt", "ok\n")
        self.add("CLAUDE.md", "x\n")
        proc = self.scan(root=self.repo / "docs")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^skills: root-entry-not-allowed at CLAUDE\.md$")

    def test_corrupt_index_is_an_error_not_a_pass(self) -> None:
        self.add("a.md", "ok\n")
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
        self.assertIn("skills: ERROR", proc.stderr)

    def test_too_many_arguments_is_a_usage_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "a", "b"],
            capture_output=True, text=True, check=False, env=ENV,
        )
        self.assertEqual(proc.returncode, 2)

    # --- review hardening: modes, symlinks, separators ---
    def test_manifest_with_the_exec_bit_is_not_regular(self) -> None:
        self.add("plugin.json", '{"name": "demo", "hooks": {}, "skills": "x"}\n')
        run_git(self.repo, "update-index", "--chmod=+x", "plugin.json")
        self.assert_finding("manifest-not-regular", "plugin.json")

    def test_symlinked_manifest_is_flagged(self) -> None:
        self.add("docs/evil.json", '{"hooks": {}}\n')
        os.symlink("docs/evil.json", self.repo / "plugin.json")
        run_git(self.repo, "add", "--", "plugin.json")
        self.assert_finding("symlink-tracked", "plugin.json")

    def test_symlinks_outside_skills_are_flagged(self) -> None:
        self.add("docs/real.md", "x\n")
        for link, target in (("docs/alias.md", "real.md"), ("scripts/up", ".."), (".github/x", "../docs")):
            with self.subTest(link=link):
                self.setUp()
                self.add("docs/real.md", "x\n")
                (self.repo / link).parent.mkdir(parents=True, exist_ok=True)
                os.symlink(target, self.repo / link)
                run_git(self.repo, "add", "--", link)
                self.assert_finding("symlink-tracked", link)

    def test_gitlink_outside_skills_is_flagged(self) -> None:
        run_git(self.repo, "update-index", "--add", "--cacheinfo", "160000," + "b" * 40 + ",docs/vendored")
        self.assert_finding("gitlink-tracked", "docs/vendored")

    def test_bare_carriage_return_cannot_smuggle_a_key(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: ok\rallowed-tools: Bash\n---\nBody\n")
        self.assert_finding("line-separator-unsupported", "skills/demo/SKILL.md:3")

    def test_unicode_line_separators_are_refused(self) -> None:
        for sep in ("\u0085", " ", " "):
            with self.subTest(sep=hex(ord(sep))):
                self.setUp()
                self.add("skills/demo/SKILL.md", f"---\nname: demo\ndescription: ok{sep}hooks: x\n---\nBody\n")
                self.assert_finding("line-separator-unsupported", "skills/demo/SKILL.md:3")

    def test_crlf_files_are_accepted(self) -> None:
        self.add("skills/demo/SKILL.md", "---\r\nname: demo\r\ndescription: ok\r\n---\r\nBody\r\n")
        self.assert_clean()

    def test_non_utf8_skill_md(self) -> None:
        path = self.repo / "skills/demo/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"---\nname: demo\ndescription: \xff\xfe ok\n---\nBody\n")
        run_git(self.repo, "add", "--", "skills/demo/SKILL.md")
        self.assert_finding("skill-md-not-utf8", "skills/demo/SKILL.md")

    def test_skill_md_case_variants_inside_a_skill(self) -> None:
        for name in ("SKILL.MD", "skill.md", "Skill.md"):
            with self.subTest(name=name):
                self.setUp()
                self.add_to_index("skills/demo/SKILL.md", skill_md())
                self.add_to_index(f"skills/demo/{name}", skill_md())
                self.assert_finding("skill-md-outside-skills", f"skills/demo/{name}")

    def test_case_colliding_paths(self) -> None:
        self.add_to_index("docs/A.md", "x\n")
        self.add_to_index("docs/a.md", "y\n")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertRegex(proc.stdout, r"(?m)^skills: path-case-collision at docs/A\.md$")
        self.assertRegex(proc.stdout, r"(?m)^skills: path-case-collision at docs/a\.md$")

    def test_plugin_directory_allows_only_the_two_manifests(self) -> None:
        self.add(".claude-plugin/agents/a.md", "x\n")
        self.assert_finding("plugin-dir-entry-not-allowed", ".claude-plugin/agents/a.md")

    def test_directories_named_like_root_files_are_refused(self) -> None:
        self.add("README.md/x", "x\n")
        self.assert_finding("root-entry-not-allowed", "README.md/x")

    def test_root_file_named_like_a_directory_is_refused(self) -> None:
        self.add("docs", "x\n")
        self.assert_finding("root-entry-not-allowed", "docs")

    # --- budgets at the boundary ---
    def test_name_of_exactly_64_characters_is_clean(self) -> None:
        name = "a" * 64
        self.add(f"skills/{name}/SKILL.md", skill_md(name=name))
        self.assert_clean()

    def test_line_budget_boundary_with_and_without_trailing_newline(self) -> None:
        header = "---\nname: demo\ndescription: ok\n---\n"
        for body_lines, trailing, expect_over in ((246, True, False), (247, True, True), (246, False, False), (247, False, True)):
            with self.subTest(lines=body_lines, trailing=trailing):
                self.setUp()
                body = "\n".join(["x"] * body_lines) + ("\n" if trailing else "")
                self.add("skills/demo/SKILL.md", header + body)
                if expect_over:
                    self.assert_finding("skill-md-over-budget", "skills/demo/SKILL.md:1")
                else:
                    self.assert_clean()

    def test_byte_budget_boundary(self) -> None:
        header = "---\nname: demo\ndescription: ok\n---\n"
        for size, expect_over in ((16384, False), (16385, True)):
            with self.subTest(size=size):
                self.setUp()
                body = "x" * (size - len(header) - 1) + "\n"
                self.add("skills/demo/SKILL.md", header + body)
                if expect_over:
                    self.assert_finding("skill-md-over-budget", "skills/demo/SKILL.md:1")
                else:
                    self.assert_clean()

    def test_description_budget_counts_characters_not_bytes(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(description="é" * 600))
        self.assert_clean()

    # --- scalars the YAML parsers of hosts could reject or read differently ---
    def test_scalars_that_strict_yaml_rejects(self) -> None:
        for bad in ("Use when: foo", '"unterminated', "'unterminated", "@leading", "`tick", "%percent",
                    "text #comment", "ends with colon:", "~", "null", "Null", "NULL", '"a"b"', '"back\\slash"'):
            with self.subTest(bad=bad):
                self.setUp()
                self.add("skills/demo/SKILL.md", f"---\nname: demo\ndescription: {bad}\n---\nBody\n")
                self.assert_finding("frontmatter-unsupported-syntax", "skills/demo/SKILL.md:3")

    def test_quoted_scalars_may_contain_colons_and_hashes(self) -> None:
        self.add("skills/demo/SKILL.md", '---\nname: demo\ndescription: "Use when: foo # bar"\n---\nBody\n')
        self.assert_clean()

    def test_single_quoted_name_is_unquoted_before_validation(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: 'demo'\ndescription: ok\n---\nBody\n")
        self.assert_clean()

    def test_empty_description_is_missing(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription:\n---\nBody\n")
        self.assert_finding("description-missing", "skills/demo/SKILL.md:3")

    def test_metadata_nesting_only_applies_under_metadata(self) -> None:
        self.add("skills/demo/SKILL.md", "---\nname: demo\ndescription: ok\n  nested: value\n---\nBody\n")
        self.assert_finding("frontmatter-unsupported-syntax", "skills/demo/SKILL.md:4")

    # --- commonmark links ---
    def test_escaping_links_in_every_inline_form_are_caught(self) -> None:
        forms = {
            "padded": "[a]( ../../../README.md )",
            "single-quoted title": "[a](../../../README.md 't')",
            "paren title": "[a](../../../README.md (t))",
            "double-quoted title": '[a](../../../README.md "t")',
            "angle brackets": "[a](<../../../README.md>)",
            "angle brackets with space": "[a](<../../../x y.md>)",
            "destination on next line": "[a](\n../../../README.md)",
            "image": "![a](../../../README.md)",
        }
        for label, link in forms.items():
            with self.subTest(form=label):
                self.setUp()
                self.add("skills/demo/SKILL.md", skill_md(body=f"{link}\n"))
                self.assert_finding("link-escapes-skill", "skills/demo/SKILL.md:5")

    def test_unparseable_links_fail_closed(self) -> None:
        for bad in ("[a](<unterminated", "[a](x \"unterminated title", "[a](x y)", "[a](", "[a](x (t)"):
            with self.subTest(bad=bad):
                self.setUp()
                self.add("skills/demo/SKILL.md", skill_md(body=f"{bad}\n"))
                self.assert_finding("link-unparseable", "skills/demo/SKILL.md:5")

    def test_link_with_parentheses_in_destination(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="[a](references/a(1).md)\n"))
        self.add("skills/demo/references/a(1).md", "# A\n")
        self.assert_clean()

    def test_code_spans_do_not_create_links(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="use `](` literally and `[a](missing.md)` here\n"))
        self.assert_clean()

    def test_sibling_directory_prefix_is_not_the_skill_directory(self) -> None:
        self.valid_skill("demo-evil")
        self.add("skills/demo/SKILL.md", skill_md(body="[x](../demo-evil/references/a.md)\n"))
        self.assert_finding("link-escapes-skill", "skills/demo/SKILL.md:5")

    def test_dot_dot_normalisation_inside_the_skill_is_fine(self) -> None:
        self.add("skills/demo/SKILL.md", skill_md(body="[x](references/../references/a.md)\n"))
        self.add("skills/demo/references/a.md", "# A\n")
        self.assert_clean()

    def test_fence_rules_follow_commonmark(self) -> None:
        escape = "[x](../../../README.md)"
        cases = {
            "four-space indented fence is not a fence": f"    ```\n{escape}\n",
            "tilde inside a backtick fence does not close it": f"```\n~~~\n```\n{escape}\n",
            "inline span at line start is not a fence": f"```a``` text\n{escape}\n",
            "backtick fence info string with backtick is not a fence": f"``` js `x`\n{escape}\n",
        }
        for label, body in cases.items():
            with self.subTest(case=label):
                self.setUp()
                self.add("skills/demo/SKILL.md", skill_md(body=body))
                proc = self.scan()
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertRegex(proc.stdout, r"(?m)^skills: link-escapes-skill at skills/demo/SKILL\.md:\d+$")

    def test_fences_hide_links_only_while_open(self) -> None:
        body = ("````\n[a](missing.md)\n````\n```\n[b](missing.md)\n```\n~~~~\n[c](missing.md)\n~~~~\n"
                "````\n```\n[d](missing.md)\n")  # last fence never closes, so it hides the rest
        self.add("skills/demo/SKILL.md", skill_md(body=body))
        self.assert_clean()

    # --- manifests ---
    def test_duplicate_manifest_keys_are_unparseable(self) -> None:
        self.add("plugin.json", '{"name": "a", "name": "b"}\n')
        self.assert_finding("manifest-unparseable", "plugin.json")

    def test_nan_in_manifest_is_unparseable(self) -> None:
        self.add("plugin.json", '{"name": "a", "version": NaN}\n')
        self.assert_finding("manifest-unparseable", "plugin.json")

    def test_manifest_values_must_be_strings(self) -> None:
        for doc in ('{"name": "a", "version": 1}', '{"name": ["a"]}', '{"name": "a", "keywords": "k"}',
                    '{"name": "a", "author": 3}', '{"name": "a", "author": {"name": 3}}'):
            with self.subTest(doc=doc):
                self.setUp()
                self.add("plugin.json", doc + "\n")
                self.assert_finding("manifest-value-invalid", "plugin.json")

    def test_author_object_with_strings_is_clean(self) -> None:
        self.add("plugin.json", '{"name": "a", "author": {"name": "n", "email": "e"}}\n')
        self.assert_clean()

    def test_marketplace_source_must_be_the_repository_root(self) -> None:
        for source in ('"../../x"', '{"source": "github", "repo": "x/y"}', '"./sub"', '"https://example.invalid/x.git"', "null"):
            with self.subTest(source=source):
                self.setUp()
                self.add(".claude-plugin/plugin.json", '{"name": "demo"}\n')
                self.add(".claude-plugin/marketplace.json", f'{{"name": "m", "plugins": [{{"name": "demo", "source": {source}}}]}}\n')
                self.assert_finding("marketplace-source-invalid", ".claude-plugin/marketplace.json")

    def test_marketplace_source_accepts_dot_and_dot_slash(self) -> None:
        for source in ("./", "."):
            with self.subTest(source=source):
                self.setUp()
                self.add(".claude-plugin/plugin.json", '{"name": "demo"}\n')
                self.add(".claude-plugin/marketplace.json", f'{{"name": "m", "plugins": [{{"name": "demo", "source": "{source}"}}]}}\n')
                self.assert_clean()

    def test_marketplace_values_must_be_strings(self) -> None:
        self.add(".claude-plugin/marketplace.json", '{"name": 1, "plugins": []}\n')
        self.assert_finding("manifest-value-invalid", ".claude-plugin/marketplace.json")

    def test_marketplace_entry_name_is_checked_against_either_manifest(self) -> None:
        self.add(".claude-plugin/plugin.json", '{"name": "demo"}\n')
        self.add(".claude-plugin/marketplace.json", '{"name": "m", "plugins": [{"name": "other", "source": "./"}]}\n')
        self.assert_finding("marketplace-name-mismatch", ".claude-plugin/marketplace.json")

    # --- environment ---
    def test_git_environment_cannot_redirect_the_check(self) -> None:
        self.add("CLAUDE.md", "x\n")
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
                self.assertRegex(proc.stdout, r"(?m)^skills: root-entry-not-allowed at CLAUDE\.md$")


if __name__ == "__main__":
    unittest.main()
