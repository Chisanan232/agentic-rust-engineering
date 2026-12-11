"""Behavioural tests for scripts/check_codex_install.py on throwaway trees.

The checker never runs Codex, so these tests assert two things: each static
failure is detected with its rule code, and nothing that needs a real Codex run
is ever reported PASS.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "check_codex_install.py"
REPO = SCRIPT.parent.parent
NAME = "demo-skill"
PLUGIN = {"name": "demo-plugin", "description": "d", "license": "Apache-2.0"}
MARKET = {"name": "demo-market", "owner": {"name": "o"},
          "plugins": [{"name": "demo-plugin", "source": "./"}]}
SKILL = f"---\nname: {NAME}\ndescription: Use for demos.\n---\n# Demo\n\nSee [ref](references/a.md).\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(root: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *extra, str(root)],
                          capture_output=True, text=True, check=False)


def states(proc: subprocess.CompletedProcess) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for line in proc.stdout.splitlines():
        parts = line.split(" ", 3)
        if len(parts) == 4:
            out.setdefault(parts[1], []).append((parts[0], parts[2]))
    return out


class CodexInstallTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        write(self.root / "plugin.json", json.dumps(PLUGIN))
        write(self.root / ".claude-plugin" / "plugin.json", json.dumps(PLUGIN))
        write(self.root / ".claude-plugin" / "marketplace.json", json.dumps(MARKET))
        write(self.root / "skills" / NAME / "SKILL.md", SKILL)
        write(self.root / "skills" / NAME / "references" / "a.md", "# A\n")

    def assert_fail(self, check: str, code: str) -> None:
        proc = run(self.root)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(("FAIL", code), states(proc)[check], proc.stdout)

    def test_clean_tree_passes_static_and_reports_codex_not_verified(self) -> None:
        proc = run(self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        got = states(proc)
        for check in ("manifest", "marketplace", "skill-layout", "no-host-dirs", "manual-copy"):
            self.assertEqual([s for s, _ in got[check]], ["PASS"], check)
        for check in ("codex-marketplace-accepts", "codex-skill-discovery", "codex-install-behavior"):
            self.assertEqual([s for s, _ in got[check]], ["NOT_VERIFIED"], check)
        self.assertIn("verdict STATIC_PASS_CODEX_NOT_VERIFIED", proc.stdout)

    def test_codex_checks_are_never_pass_on_any_tree(self) -> None:
        for proc in (run(self.root), run(REPO)):
            got = states(proc)
            for check in ("codex-marketplace-accepts", "codex-skill-discovery", "codex-install-behavior"):
                self.assertNotIn("PASS", [s for s, _ in got[check]])

    def test_json_output_carries_the_same_states(self) -> None:
        doc = json.loads(run(self.root, "--json").stdout)
        self.assertEqual(doc["verdict"], "STATIC_PASS_CODEX_NOT_VERIFIED")
        self.assertEqual({c["state"] for c in doc["checks"]}, {"PASS", "NOT_VERIFIED"})

    def test_missing_manifest_fails(self) -> None:
        (self.root / "plugin.json").unlink()
        self.assert_fail("manifest", "unreadable-or-symlink")

    def test_invalid_json_manifest_fails_closed(self) -> None:
        write(self.root / "plugin.json", "{not json")
        self.assert_fail("manifest", "invalid-json")

    def test_manifests_that_differ_fail(self) -> None:
        write(self.root / "plugin.json", json.dumps({**PLUGIN, "description": "other"}))
        self.assert_fail("manifest", "manifests-differ")

    def test_component_loading_key_fails(self) -> None:
        bad = json.dumps({**PLUGIN, "hooks": {}})
        write(self.root / "plugin.json", bad)
        write(self.root / ".claude-plugin" / "plugin.json", bad)
        self.assert_fail("manifest", "component-loading-key")

    def test_marketplace_entry_name_mismatch_fails(self) -> None:
        market = {**MARKET, "plugins": [{"name": "other", "source": "./"}]}
        write(self.root / ".claude-plugin" / "marketplace.json", json.dumps(market))
        self.assert_fail("marketplace", "entry-name-differs-from-plugin")

    def test_marketplace_source_escaping_root_fails(self) -> None:
        market = {**MARKET, "plugins": [{"name": "demo-plugin", "source": "../"}]}
        write(self.root / ".claude-plugin" / "marketplace.json", json.dumps(market))
        self.assert_fail("marketplace", "source-does-not-resolve-to-plugin-root")

    def test_skill_name_must_match_directory(self) -> None:
        write(self.root / "skills" / NAME / "SKILL.md", SKILL.replace(f"name: {NAME}", "name: other"))
        self.assert_fail("skill-layout", "name-differs-from-directory")

    def test_missing_front_matter_fails(self) -> None:
        write(self.root / "skills" / NAME / "SKILL.md", "# no front matter\n")
        self.assert_fail("skill-layout", "front-matter-missing-or-unterminated")

    def test_no_skills_fails_closed(self) -> None:
        for p in sorted((self.root / "skills").rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        self.assert_fail("skill-layout", "no-skill-found")

    def test_committed_host_directory_fails(self) -> None:
        (self.root / ".agents" / "skills").mkdir(parents=True)
        self.assert_fail("no-host-dirs", "host-config-directory-present")

    def test_broken_link_fails_in_the_isolated_copy(self) -> None:
        (self.root / "skills" / NAME / "references" / "a.md").unlink()
        self.assert_fail("manual-copy", "link-broken-or-leaves-skill-in-copy")

    def test_link_leaving_the_skill_fails_in_the_isolated_copy(self) -> None:
        write(self.root / "outside.md", "# x\n")
        write(self.root / "skills" / NAME / "SKILL.md", SKILL + "\n[up](../../outside.md)\n")
        self.assert_fail("manual-copy", "link-broken-or-leaves-skill-in-copy")

    def test_links_inside_code_are_ignored(self) -> None:
        write(self.root / "skills" / NAME / "SKILL.md",
              SKILL + "\n`[x](gone.md)`\n\n```\n[y](gone.md)\n```\n")
        self.assertEqual(run(self.root).returncode, 0)

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_symlink_inside_skill_fails(self) -> None:
        os.symlink(self.root / "plugin.json", self.root / "skills" / NAME / "link.md")
        self.assert_fail("manual-copy", "symlink-inside-skill")

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_symlinked_skill_directory_fails_and_outside_content_is_not_copied(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            write(Path(outside) / "SKILL.md", SKILL)
            write(Path(outside) / "references" / "a.md", "# A\n")
            for p in sorted((self.root / "skills" / NAME).rglob("*"), reverse=True):
                p.unlink() if p.is_file() else p.rmdir()
            (self.root / "skills" / NAME).rmdir()
            os.symlink(outside, self.root / "skills" / NAME)
            proc = run(self.root)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            got = states(proc)
            self.assertIn(("FAIL", "skill-directory-is-symlink"), got["skill-layout"])
            self.assertIn(("FAIL", "skill-directory-is-symlink"), got["manual-copy"])
            self.assertNotIn("PASS", [s for s, _ in got["manual-copy"]])

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_symlinked_skills_directory_fails(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            os.rename(self.root / "skills", Path(outside) / "skills")
            os.symlink(Path(outside) / "skills", self.root / "skills")
            self.assert_fail("skill-layout", "skills-directory-is-symlink")

    def test_oversized_markdown_fails_instead_of_being_read(self) -> None:
        write(self.root / "skills" / NAME / "references" / "a.md", "x" * (1024 * 1024 + 1))
        self.assert_fail("manual-copy", "file-over-size-cap")

    def test_oversized_manifest_fails(self) -> None:
        write(self.root / "plugin.json", json.dumps({**PLUGIN, "pad": "x" * (1024 * 1024 + 1)}))
        self.assert_fail("manifest", "file-over-size-cap")

    def test_oversized_skill_md_fails_layout(self) -> None:
        write(self.root / "skills" / NAME / "SKILL.md", SKILL + "x" * (1024 * 1024 + 1))
        self.assert_fail("skill-layout", "front-matter-missing-or-unterminated")

    @unittest.skipIf(not hasattr(os, "mkfifo"), "fifo")
    def test_fifo_is_rejected_without_blocking(self) -> None:
        os.mkfifo(self.root / "skills" / NAME / "references" / "pipe.md")
        os.remove(self.root / "plugin.json")
        os.mkfifo(self.root / "plugin.json")
        proc = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), str(self.root)],
                              capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        got = states(proc)
        self.assertIn(("FAIL", "not-a-regular-file"), got["manifest"])
        self.assertIn(("FAIL", "non-regular-file-inside-skill"), got["manual-copy"])

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_dangling_host_directory_symlink_fails(self) -> None:
        os.symlink(self.root / "does-not-exist", self.root / ".codex")
        self.assert_fail("no-host-dirs", "host-config-directory-present")

    def test_unexpected_exception_exits_2_without_traceback_or_pass(self) -> None:
        code = (
            "import sys, runpy\n"
            f"sys.argv = [{str(SCRIPT)!r}, {str(self.root)!r}]\n"
            f"mod = runpy.run_path({str(SCRIPT)!r}, run_name='not_main')\n"
            "def boom(root): raise RecursionError()\n"
            "mod['main'].__globals__['run_checks'] = boom\n"
            f"sys.exit(mod['main']([{str(self.root)!r}]))\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-I", "-c", code],
                              capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("PASS", proc.stdout)
        self.assertIn("unexpected failure", proc.stderr)

    def test_deeply_nested_json_fails_cleanly(self) -> None:
        write(self.root / "plugin.json", "[" * 50000 + "]" * 50000)
        proc = run(self.root)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_output_never_echoes_file_content(self) -> None:
        marker = "secret-marker-content"
        write(self.root / "skills" / NAME / "references" / "a.md", f"# {marker}\n[b](gone.md)\n")
        proc = run(self.root)
        self.assertNotIn(marker, proc.stdout + proc.stderr)

    def test_usage_and_environment_errors_exit_2(self) -> None:
        self.assertEqual(run(self.root / "missing").returncode, 2)
        proc = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), "a", "b"],
                              capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 2)

    def test_the_repository_itself_has_no_static_failure(self) -> None:
        proc = run(REPO)
        self.assertEqual(proc.returncode, 0, proc.stdout)


if __name__ == "__main__":
    unittest.main()
