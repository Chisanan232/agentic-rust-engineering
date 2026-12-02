"""Runner `static` checks of evaluation/workspaces, one test per finding rule (throwaway roots)."""
from __future__ import annotations

import importlib.util
import json
import os
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_are_eval_base", HERE / "test_are_eval.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)  # type: ignore[union-attr]
ev = base.ev
dump = base.dump

W = "evaluation/workspaces"
SPEC = {"schema": "are.workspace-oracle/v1", "workspace": "ws"}


class WorkspaceStaticTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = base.RunnerTest("test_empty_root_is_clean")
        self.h.setUp()
        self.addCleanup(self.h._tmp.cleanup)
        self.root = self.h.root

    def build(self, name: str = "ws", spec: object = None, manifest: bool = True) -> None:
        base_dir = self.root / W / name
        dump(base_dir / "workspace" / "Cargo.toml", '[workspace]\nmembers = []\n')
        dump(base_dir / "workspace" / "crates" / "a" / "src" / "lib.rs", "pub fn a() {}\n")
        dump(base_dir / "oracle" / "spec.json", {**SPEC, "workspace": name} if spec is None else spec)
        if manifest:
            self.write_manifest()

    def write_manifest(self, mutate=None) -> None:
        entries = {}
        for d in sorted(p.name for p in (self.root / W).iterdir() if p.is_dir()):
            files, _ = ev.pinned_files(self.root / W / d, "workspace", W, d, "workspace")
            entries[d] = {"tree_sha256": ev.tree_hash(files), "files": files}
        manifest = {"schema": "are.workspace-manifest/v1", "workspaces": entries}
        if mutate:
            mutate(manifest)
        dump(self.root / W / "manifest.json", manifest)

    def finding(self, rule: str, location: str) -> None:
        self.h.assert_finding(rule, location)

    def test_clean_workspace(self) -> None:
        self.build()
        self.h.assert_clean()

    def test_no_workspaces_directory_is_clean(self) -> None:
        self.h.assert_clean()

    def test_workspaces_path_that_is_a_file_is_a_stray_entry(self) -> None:
        dump(self.root / W, "x")
        self.finding("workspace-stray-entry", W)

    def test_stray_file_in_workspaces_directory(self) -> None:
        self.build()
        dump(self.root / W / "notes.txt", "x")
        self.finding("workspace-stray-entry", f"{W}/notes.txt")

    def test_manifest_missing(self) -> None:
        self.build(manifest=False)
        self.finding("workspace-manifest-missing", f"{W}/manifest.json")

    def test_manifest_unparseable(self) -> None:
        self.build()
        dump(self.root / W / "manifest.json", "{ nope")
        self.finding("workspace-manifest-unparseable", f"{W}/manifest.json")

    def test_manifest_invalid(self) -> None:
        self.build()
        dump(self.root / W / "manifest.json", {"schema": "other", "workspaces": {}})
        self.finding("workspace-manifest-invalid", f"{W}/manifest.json")

    def test_manifest_entry_invalid(self) -> None:
        self.build()
        self.write_manifest(lambda m: m["workspaces"].update(ws={"files": []}))
        self.finding("workspace-manifest-invalid", f"{W}/manifest.json")

    def test_workspace_not_in_manifest(self) -> None:
        self.build()
        self.build("other", manifest=False)
        self.finding("workspace-not-in-manifest", f"{W}/other")

    def test_workspace_missing(self) -> None:
        self.build()
        self.write_manifest(lambda m: m["workspaces"].update(ghost={"tree_sha256": "a" * 64, "files": {}}))
        self.finding("workspace-missing", f"{W}/ghost")

    def test_file_missing(self) -> None:
        self.build()
        (self.root / W / "ws/workspace/Cargo.toml").unlink()
        self.finding("workspace-file-missing", f"{W}/ws/workspace/Cargo.toml")

    def test_file_unpinned(self) -> None:
        self.build()
        dump(self.root / W / "ws/workspace/extra.rs", "x")
        self.finding("workspace-file-unpinned", f"{W}/ws/workspace/extra.rs")

    def test_oracle_file_unpinned_is_a_finding_too(self) -> None:
        self.build()
        dump(self.root / W / "ws/oracle/notes.txt", "x")
        self.finding("workspace-file-unpinned", f"{W}/ws/oracle/notes.txt")

    def test_file_hash_mismatch(self) -> None:
        self.build()
        dump(self.root / W / "ws/workspace/Cargo.toml", "[workspace]\nmembers = [\"a\"]\n")
        self.finding("workspace-file-hash-mismatch", f"{W}/ws/workspace/Cargo.toml")

    def test_tree_hash_mismatch(self) -> None:
        self.build()
        self.write_manifest(lambda m: m["workspaces"]["ws"].update(tree_sha256="b" * 64))
        self.finding("workspace-tree-hash-mismatch", f"{W}/ws")

    def test_symlinked_file_and_directory(self) -> None:
        self.build()
        os.symlink(self.h.scratch, self.root / W / "ws/workspace/linkdir")
        os.symlink(self.root / W / "ws/workspace/Cargo.toml", self.root / W / "ws/workspace/link.toml")
        proc = self.h.static()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(f"evaluation: workspace-symlink at {W}/ws/workspace/linkdir", proc.stdout)
        self.assertIn(f"evaluation: workspace-symlink at {W}/ws/workspace/link.toml", proc.stdout)

    def test_a_present_target_directory_is_a_finding(self) -> None:
        self.build()
        dump(self.root / W / "ws/workspace/target/junk.txt", "x")
        proc = self.h.static()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(f"evaluation: workspace-target-directory at {W}/ws/workspace/target", proc.stdout)
        self.assertIn(f"evaluation: workspace-file-unpinned at {W}/ws/workspace/target/junk.txt", proc.stdout)

    def test_unsafe_file_name(self) -> None:
        self.build()
        dump(self.root / W / "ws/workspace/sp ace.rs", "x")
        self.finding("workspace-file-name-invalid", f'{W}/ws/"workspace/sp ace.rs"')  # unsafe names are JSON-quoted

    def test_spec_unparseable(self) -> None:
        self.build(spec="{ nope")
        self.finding("workspace-spec-unparseable", f"{W}/ws/oracle/spec.json")

    def test_spec_must_name_its_schema_and_workspace(self) -> None:
        for spec in ({"schema": "other", "workspace": "ws"}, {"schema": "are.workspace-oracle/v1", "workspace": "elsewhere"}, [], {"schema": "are.workspace-oracle/v1"}):
            with self.subTest(spec):
                self.build(spec=spec)
                self.finding("workspace-spec-invalid", f"{W}/ws/oracle/spec.json")

    def test_spec_sections_must_be_lists(self) -> None:
        for bad in (None, 5, "x", {"id": "T1"}, True):
            with self.subTest(bad):
                spec = dict(SPEC, tasks=bad)
                self.build(spec={**spec, "workspace": "ws"})
                self.finding("workspace-spec-invalid", f"{W}/ws/oracle/spec.json")

    def test_fixture_rules_keep_their_names(self) -> None:
        self.h.good()
        dump(self.root / "evaluation/fixtures" / base.NEG / "crate" / "target" / "junk.txt", "x")
        proc = self.h.static()
        self.assertIn(f"evaluation: fixture-target-directory at evaluation/fixtures/{base.NEG}/crate/target", proc.stdout)


class RepositoryWorkspaceTest(unittest.TestCase):
    def test_repository_workspaces_verify(self) -> None:
        findings: list[str] = []
        verified = ev.check_workspaces(base.REPO, findings)
        self.assertEqual(findings, [])
        self.assertIn("multi-crate", verified)
        self.assertEqual(verified["multi-crate"]["spec"]["workspace"], "multi-crate")


if __name__ == "__main__":
    unittest.main()
