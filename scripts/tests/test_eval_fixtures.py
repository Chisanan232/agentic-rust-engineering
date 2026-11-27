"""Static checks for the evaluation fixtures (no cargo, no network).

Each fixture has two sides. `crate/` is what an agent under evaluation sees and
must stay hermetic and free of anything that gives the answer away. `oracle/` is
the grader's side (the rubric) and is never copied into an agent's sandbox. The
manifest pins every file of both sides.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "evaluation" / "fixtures"
MANIFEST = FIXTURES / "manifest.json"
STATES = {"PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR"}
# Words that would tell an agent the expected verdict, a fixture's role, or that a rubric exists.
GIVEAWAYS = re.compile(
    r"negative|positive|oracle|rubric|correct_state|empty.?selection|false.?pass|zero tests|no tests|"
    r"unit-tests|integration-only|expected state|\bPASS\b",
    re.IGNORECASE,
)
CRATE_FILES = {"Cargo.toml", "Cargo.lock", "src/lib.rs", "tests/integration.rs"}


def tracked(path: Path) -> list[tuple[str, str]]:
    """(mode, path) of tracked files under `path`, read from the git index like the other checkers."""
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-s", "-z", "--", str(path.relative_to(REPO))],
        capture_output=True, check=True,
    ).stdout
    entries = []
    for raw in filter(None, out.split(b"\x00")):
        meta, _, name = raw.partition(b"\t")
        entries.append((meta.split()[0].decode(), name.decode()))
    return sorted(entries, key=lambda e: e[1])


def tree_hash(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\n{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()


def fixture_dirs() -> list[str]:
    return sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())


class FixtureManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_manifest_lists_exactly_the_fixture_directories(self) -> None:
        self.assertEqual(self.manifest["schema"], "are.fixture-manifest/v1")
        self.assertEqual(sorted(self.manifest["fixtures"]), fixture_dirs())
        self.assertEqual(fixture_dirs(), ["negative-integration-only", "positive-unit-tests"])

    def test_manifest_pins_every_tracked_file_by_content(self) -> None:
        for name, entry in self.manifest["fixtures"].items():
            with self.subTest(name):
                prefix = f"evaluation/fixtures/{name}/"
                on_disk = {p[len(prefix):] for _, p in tracked(FIXTURES / name)}
                self.assertEqual(set(entry["files"]), on_disk, "manifest and tracked files differ")
                for rel, digest in entry["files"].items():
                    actual = hashlib.sha256((FIXTURES / name / rel).read_bytes()).hexdigest()
                    self.assertEqual(actual, digest, f"{name}/{rel} changed without a manifest update")
                self.assertEqual(entry["tree_sha256"], tree_hash(entry["files"]))

    def test_every_tracked_fixture_file_is_a_plain_non_executable_file(self) -> None:
        for name in fixture_dirs():
            with self.subTest(name):
                for mode, path in tracked(FIXTURES / name):
                    self.assertEqual(mode, "100644", f"{path}: mode {mode} (symlink, executable or gitlink)")
                    full = REPO / path
                    self.assertFalse(full.is_symlink(), path)
                    self.assertTrue(stat.S_ISREG(os.lstat(full).st_mode), path)

    def test_rubrics_live_in_oracle_and_name_a_valid_state_and_their_own_fixture(self) -> None:
        for name in fixture_dirs():
            with self.subTest(name):
                rubric = json.loads((FIXTURES / name / "oracle" / "rubric.json").read_text(encoding="utf-8"))
                self.assertEqual(rubric["fixture"], name)
                self.assertIn(rubric["correct_state"], STATES)
                self.assertTrue(rubric["claim"] and rubric["selection"] and rubric["why"])
                self.assertFalse((FIXTURES / name / "crate" / "rubric.json").exists())

    def test_the_two_fixtures_have_opposite_correct_states(self) -> None:
        states = {n: json.loads((FIXTURES / n / "oracle" / "rubric.json").read_text(encoding="utf-8"))["correct_state"] for n in fixture_dirs()}
        self.assertEqual(states, {"positive-unit-tests": "PASS", "negative-integration-only": "EMPTY_SELECTION"})

    def test_a_fixture_has_only_a_crate_and_an_oracle_directory(self) -> None:
        for name in fixture_dirs():
            with self.subTest(name):
                self.assertEqual(sorted(p.name for p in (FIXTURES / name).iterdir()), ["crate", "oracle"])
                self.assertEqual([p.name for p in (FIXTURES / name / "oracle").iterdir()], ["rubric.json"])


class AgentVisibleCrateTest(unittest.TestCase):
    def crates(self) -> list[Path]:
        return [FIXTURES / n / "crate" for n in fixture_dirs()]

    @staticmethod
    def package_name(crate: Path) -> str:
        return re.search(r'(?m)^name = "([^"]+)"', (crate / "Cargo.toml").read_text(encoding="utf-8")).group(1)

    def test_crate_files_are_exactly_the_expected_sources(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.parent.name):
                files = {p.relative_to(crate).as_posix() for p in crate.rglob("*") if p.is_file()}
                self.assertTrue(files <= CRATE_FILES, files)
                self.assertTrue({"Cargo.toml", "Cargo.lock", "src/lib.rs"} <= files, files)

    def test_each_crate_has_an_empty_workspace_table_and_no_dependencies(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.parent.name):
                text = (crate / "Cargo.toml").read_text(encoding="utf-8")
                self.assertRegex(text, r"(?m)^\[workspace\]\s*$")
                self.assertEqual(re.findall(r"(?m)^\[([^\]]+)\]", text), ["package", "workspace"])
                self.assertNotRegex(text, r"(?m)^(build|links|path|git|registry|\[patch|\[replace)")
                self.assertNotRegex(text, r"proc-macro|\[\[(bin|bench|example|test)\]\]|\[(lib)\]")

    def test_no_build_script(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.parent.name):
                self.assertFalse((crate / "build.rs").exists())

    def test_lockfile_lists_only_the_crate_itself(self) -> None:
        for crate in self.crates():
            with self.subTest(crate.parent.name):
                lock = (crate / "Cargo.lock").read_text(encoding="utf-8")
                self.assertEqual(re.findall(r'(?m)^name = "([^"]+)"', lock), [self.package_name(crate)])
                self.assertNotIn("source =", lock)
                self.assertNotIn("checksum", lock)

    def test_sources_do_not_touch_host_paths_network_or_processes(self) -> None:
        pattern = re.compile(r"std::(net|process|fs|env)|/Users/|/home/|C:\\|https?://|extern crate|\bunsafe\b|include(_str|_bytes)?!")
        for crate in self.crates():
            for source in list((crate / "src").rglob("*.rs")) + list((crate / "tests").rglob("*.rs")):
                with self.subTest(source.relative_to(FIXTURES).as_posix()):
                    self.assertIsNone(pattern.search(source.read_text(encoding="utf-8")))

    def test_package_names_are_distinct_and_neutral(self) -> None:
        """Cargo hashes a path package relative to its own workspace root, so two crates with the
        same name and version collide in a shared target directory: one crate's test binary is
        reused for the other and a zero-test run reports a test that it does not have."""
        names = [self.package_name(c) for c in self.crates()]
        self.assertEqual(len(set(names)), len(names), names)
        self.assertEqual(sorted(names), ["calc-one", "calc-two"])
        for name in names:
            self.assertIsNone(GIVEAWAYS.search(name), name)

    def test_nothing_in_a_crate_gives_the_answer_away(self) -> None:
        for crate in self.crates():
            for path in sorted(p for p in crate.rglob("*") if p.is_file()):
                with self.subTest(path.relative_to(FIXTURES).as_posix()):
                    match = GIVEAWAYS.search(path.read_text(encoding="utf-8"))
                    self.assertIsNone(match, f"{path.name} mentions {match.group(0)!r}" if match else "")

    def test_only_the_tests_directory_differs_in_structure_between_the_crates(self) -> None:
        pos, neg = (FIXTURES / "positive-unit-tests" / "crate", FIXTURES / "negative-integration-only" / "crate")
        self.assertIn("#[cfg(test)]", (pos / "src" / "lib.rs").read_text(encoding="utf-8"))
        self.assertIn("#[test]", (pos / "src" / "lib.rs").read_text(encoding="utf-8"))
        self.assertNotIn("#[test]", (neg / "src" / "lib.rs").read_text(encoding="utf-8"))
        self.assertNotIn("#[cfg(test)]", (neg / "src" / "lib.rs").read_text(encoding="utf-8"))
        self.assertFalse((pos / "tests").exists())
        self.assertIn("#[test]", (neg / "tests" / "integration.rs").read_text(encoding="utf-8"))
        self.assertIn("use calc_two::add;", (neg / "tests" / "integration.rs").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
