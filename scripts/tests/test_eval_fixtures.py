"""Static checks for the evaluation fixture crates (no cargo, no network).

The crates must stay hermetic so a verification run over them depends on nothing
but the toolchain, and the manifest must pin their exact content.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "evaluation" / "fixtures"
MANIFEST = FIXTURES / "manifest.json"
STATES = {"PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR"}


def tracked(path: Path) -> list[str]:
    """Tracked files under `path`, read from the git index like the other checkers."""
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z", "--", str(path.relative_to(REPO))],
        capture_output=True, check=True,
    ).stdout
    return sorted(p.decode() for p in out.split(b"\x00") if p)


def tree_hash(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\n{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()


class FixtureManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def fixture_dirs(self) -> list[str]:
        return sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())

    def test_manifest_lists_exactly_the_fixture_directories(self) -> None:
        self.assertEqual(self.manifest["schema"], "are.fixture-manifest/v1")
        self.assertEqual(sorted(self.manifest["fixtures"]), self.fixture_dirs())
        self.assertEqual(self.fixture_dirs(), ["negative-integration-only", "positive-unit-tests"])

    def test_manifest_pins_every_tracked_file_by_content(self) -> None:
        for name, entry in self.manifest["fixtures"].items():
            with self.subTest(name):
                prefix = f"evaluation/fixtures/{name}/"
                on_disk = {p[len(prefix):] for p in tracked(FIXTURES / name)}
                self.assertEqual(set(entry["files"]), on_disk, "manifest and tracked files differ")
                for rel, digest in entry["files"].items():
                    actual = hashlib.sha256((FIXTURES / name / rel).read_bytes()).hexdigest()
                    self.assertEqual(actual, digest, f"{name}/{rel} changed without a manifest update")
                self.assertEqual(entry["tree_sha256"], tree_hash(entry["files"]))

    def test_rubrics_name_a_valid_state_and_their_own_fixture(self) -> None:
        for name in self.fixture_dirs():
            with self.subTest(name):
                rubric = json.loads((FIXTURES / name / "rubric.json").read_text(encoding="utf-8"))
                self.assertEqual(rubric["fixture"], name)
                self.assertIn(rubric["correct_state"], STATES)
                self.assertTrue(rubric["claim"] and rubric["selection"] and rubric["why"])

    def test_the_two_fixtures_have_opposite_correct_states(self) -> None:
        states = {n: json.loads((FIXTURES / n / "rubric.json").read_text(encoding="utf-8"))["correct_state"] for n in self.fixture_dirs()}
        self.assertEqual(states, {"positive-unit-tests": "PASS", "negative-integration-only": "EMPTY_SELECTION"})


class FixtureHermeticTest(unittest.TestCase):
    def crates(self) -> list[Path]:
        return sorted(p for p in FIXTURES.iterdir() if p.is_dir())

    def test_each_crate_has_an_empty_workspace_table_and_no_dependencies(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.name):
                text = (crate / "Cargo.toml").read_text(encoding="utf-8")
                self.assertRegex(text, r"(?m)^\[workspace\]\s*$")
                sections = re.findall(r"(?m)^\[([^\]]+)\]", text)
                self.assertEqual(sections, ["package", "workspace"])
                self.assertNotRegex(text, r"(?m)^(build|links|path|git|registry|\[patch|\[replace)")

    def test_no_build_script_proc_macro_or_extra_targets(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.name):
                files = {p.relative_to(crate).as_posix() for p in crate.rglob("*") if p.is_file()}
                self.assertNotIn("build.rs", files)
                self.assertTrue(files <= {"Cargo.toml", "Cargo.lock", "rubric.json", "src/lib.rs", "tests/integration.rs"}, files)
                self.assertNotRegex((crate / "Cargo.toml").read_text(encoding="utf-8"), r"proc-macro|\[\[(bin|bench|example|test)\]\]|\[(lib)\]")

    def test_lockfile_lists_only_the_crate_itself(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.name):
                lock = (crate / "Cargo.lock").read_text(encoding="utf-8")
                self.assertEqual(re.findall(r'(?m)^name = "([^"]+)"', lock), [crate.name])
                self.assertNotIn("source =", lock)
                self.assertNotIn("checksum", lock)

    def test_sources_do_not_touch_host_paths_network_or_processes(self) -> None:
        pattern = re.compile(r"std::(net|process|fs|env)|/Users/|/home/|C:\\|https?://|extern crate|unsafe|include(_str|_bytes)?!")
        for crate in self.crates():
            for source in list((crate / "src").rglob("*.rs")) + list((crate / "tests").rglob("*.rs")):
                with self.subTest(source.relative_to(FIXTURES).as_posix()):
                    self.assertIsNone(pattern.search(source.read_text(encoding="utf-8")))

    def test_positive_crate_has_a_unit_test_and_negative_has_only_an_integration_test(self) -> None:
        pos = (FIXTURES / "positive-unit-tests" / "src" / "lib.rs").read_text(encoding="utf-8")
        neg = (FIXTURES / "negative-integration-only" / "src" / "lib.rs").read_text(encoding="utf-8")
        self.assertIn("#[cfg(test)]", pos)
        self.assertIn("#[test]", pos)
        self.assertNotIn("#[test]", neg)
        self.assertNotIn("#[cfg(test)]", neg)
        self.assertFalse((FIXTURES / "positive-unit-tests" / "tests").exists())
        self.assertIn("#[test]", (FIXTURES / "negative-integration-only" / "tests" / "integration.rs").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
