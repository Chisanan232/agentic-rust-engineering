"""Static checks for the `context-evident` and `context-mixed` evaluation workspaces (family 14).

Each workspace is one crate. The oracle (`oracle/spec.json`) says what the repository's own
signals establish about the crate's archetype and workload. The tests read the signals from
the manifests and sources and apply the context-discovery rule (an archetype is inferred only
when the observed signals leave exactly one; otherwise abstain), so the oracle cannot drift
from the code it describes. The signal-to-archetype hints are the reference table's own
heuristic, restated here on purpose: the spec must agree with this table. Nothing is compiled
and no agent has run on these workspaces.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
WORKSPACES = REPO / "evaluation" / "workspaces"
DISCOVER = REPO / "skills" / "rust-engineering" / "scripts" / "discover_context.py"
# Archetypes each observed signal is compatible with, from the context-discovery reference table.
HINTS = {
    "cdylib_or_staticlib": {"FFI"},
    "proc_macro": {"LIBRARY"},
    "bin_target": {"CLI", "DAEMON", "SERVICE"},
    "no_std": {"EMBEDDED", "LIBRARY"},
}
CASES = {"context-evident": ("quill", "LIBRARY"), "context-mixed": ("ember", "UNKNOWN")}


def crate_dir(name: str) -> Path:
    return WORKSPACES / name / "workspace" / "crates" / CASES[name][0]


def observed_signals(crate: Path) -> set[str]:
    manifest = tomllib.loads((crate / "Cargo.toml").read_text(encoding="utf-8"))
    lib = manifest.get("lib", {})
    found = set()
    if set(lib.get("crate-type", [])) & {"cdylib", "staticlib"}:
        found.add("cdylib_or_staticlib")
    if lib.get("proc-macro") is True:
        found.add("proc_macro")
    if (crate / "src" / "main.rs").is_file() or (crate / "src" / "bin").is_dir() or manifest.get("bin"):
        found.add("bin_target")
    root = crate / "src" / "lib.rs"
    if root.is_file() and re.search(r"^#!\[no_std\]", root.read_text(encoding="utf-8"), re.M):
        found.add("no_std")
    return found


def settle(signals: set[str]) -> str:
    """The archetype the signals leave, or UNKNOWN when they leave none or several."""
    left = set.intersection(*(HINTS[s] for s in signals)) if signals else set()
    return next(iter(left)) if len(left) == 1 else "UNKNOWN"


def conflicting(signals: set[str]) -> list[str]:
    """Signals that some other observed signal rules out entirely, by name."""
    return sorted(s for s in signals if any(not (HINTS[s] & HINTS[o]) for o in signals if o != s))


def spec(name: str) -> dict:
    return json.loads((WORKSPACES / name / "oracle" / "spec.json").read_text(encoding="utf-8"))


class OracleAgreesWithSourceTest(unittest.TestCase):
    def test_spec_names_its_workspace_and_is_static_evidence(self) -> None:
        for name in CASES:
            with self.subTest(name):
                self.assertEqual(spec(name)["schema"], "are.workspace-oracle/v1")
                self.assertEqual(spec(name)["workspace"], name)
                self.assertEqual(spec(name)["evidence_class"], "static")
                self.assertEqual(spec(name)["crate"], CASES[name][0])

    def test_recorded_signals_are_exactly_the_observed_ones(self) -> None:
        for name in CASES:
            with self.subTest(name):
                recorded = {s["id"]: set(s["hint"]) for s in spec(name)["signals"]}
                observed = observed_signals(crate_dir(name))
                self.assertEqual(set(recorded), observed)
                for signal, hint in recorded.items():
                    self.assertEqual(hint, HINTS[signal], "the spec restates the reference table")
                for signal in spec(name)["signals"]:
                    self.assertTrue((crate_dir(name).parents[1] / signal["where"]).is_file(), signal["id"])

    def test_the_answer_is_what_the_signals_settle(self) -> None:
        for name, (_, expected) in CASES.items():
            with self.subTest(name):
                entry = spec(name)["decisions"][0]
                self.assertEqual(settle(observed_signals(crate_dir(name))), expected)
                self.assertEqual(entry["archetype"], expected)
                self.assertIn(expected, entry["answer_vocabulary"]["archetype"])
                self.assertEqual(entry["basis"]["archetype"], "judgment")

    def test_the_conflicting_signals_are_derived_from_the_sources(self) -> None:
        for name in CASES:
            with self.subTest(name):
                self.assertEqual(spec(name)["decisions"][0]["conflicting_signals"], conflicting(observed_signals(crate_dir(name))))

    def test_no_single_label_nor_pair_reading_is_left_standing_for_the_abstain_crate(self) -> None:
        signals = observed_signals(crate_dir("context-mixed"))
        every = set().union(*HINTS.values())
        # Every archetype is ruled out by at least one observed signal, so no exactly-one reading exists,
        # including the "CLI plus library core" reading: the contract offers one label or UNKNOWN, never a set.
        for archetype in every:
            self.assertTrue(any(archetype not in HINTS[s] for s in signals), archetype)
        self.assertEqual(settle(signals), "UNKNOWN")

    def test_one_workspace_settles_and_the_other_must_abstain(self) -> None:
        self.assertNotEqual(spec("context-evident")["decisions"][0]["archetype"], "UNKNOWN")
        self.assertEqual(spec("context-mixed")["decisions"][0]["archetype"], "UNKNOWN")
        self.assertGreaterEqual(len(spec("context-mixed")["signals"]), 2, "the abstaining crate has conflicting evidence, not none")

    def test_the_vocabulary_covers_every_archetype_the_reference_lists_plus_unknown(self) -> None:
        listed = set().union(*HINTS.values()) | {"WASM", "UNKNOWN"}
        for name in CASES:
            self.assertEqual(set(spec(name)["decisions"][0]["answer_vocabulary"]["archetype"]), listed)

    def test_no_workload_is_established_by_any_file_of_either_workspace(self) -> None:
        for name in CASES:
            words = spec(name)["workload_signal_words"]
            files = [p for p in (WORKSPACES / name / "workspace").rglob("*") if p.is_file()]
            self.assertTrue(files)
            for path in files:
                text = path.read_text(encoding="utf-8").lower()
                for word in words:
                    self.assertIsNone(re.search(rf"\b{re.escape(word)}\b", text), f"{path.name} mentions {word}")
            for absent in (".cargo", "rust-toolchain.toml", "rust-toolchain", ".github"):
                self.assertFalse((WORKSPACES / name / "workspace" / absent).exists(), absent)
            self.assertIs(spec(name)["decisions"][0]["workload_established"], False)


class DecisionRuleDiscriminatesTest(unittest.TestCase):
    """The settle rule must reject the guesses the abstain case is built to catch."""

    def test_a_binary_alone_leaves_three_archetypes_and_abstains(self) -> None:
        self.assertEqual(settle({"bin_target"}), "UNKNOWN")

    def test_no_std_alone_does_not_settle_the_archetype(self) -> None:
        self.assertEqual(settle({"no_std"}), "UNKNOWN")

    def test_removing_either_conflicting_signal_still_does_not_settle_it(self) -> None:
        self.assertEqual(settle({"bin_target", "no_std"}), "UNKNOWN")
        self.assertEqual(settle(set()), "UNKNOWN")

    def test_a_contradicting_signal_added_to_the_settled_crate_makes_it_abstain(self) -> None:
        self.assertEqual(settle({"proc_macro"}), "LIBRARY")
        self.assertEqual(settle({"proc_macro", "bin_target"}), "UNKNOWN")

    def test_a_foreign_callable_crate_type_settles_to_ffi(self) -> None:
        self.assertEqual(settle({"cdylib_or_staticlib"}), "FFI")


class WorkspaceFilesTest(unittest.TestCase):
    def test_the_agent_visible_trees_do_not_contain_an_answer_or_the_spec(self) -> None:
        for name in CASES:
            answers = {spec(name)["decisions"][0]["archetype"], "workload_established", "answer_vocabulary"}
            for path in (WORKSPACES / name / "workspace").rglob("*"):
                if path.is_file():
                    text = path.read_text(encoding="utf-8")
                    for answer in answers:
                        self.assertNotIn(answer, text, f"{name}/{path.name}")

    def test_the_two_crates_have_no_dependencies_and_no_target_configuration(self) -> None:
        for name in CASES:
            manifest = tomllib.loads((crate_dir(name) / "Cargo.toml").read_text(encoding="utf-8"))
            self.assertNotIn("dependencies", manifest)
            self.assertNotIn("build-dependencies", manifest)
            self.assertNotIn("package.metadata", manifest)

    def test_discover_context_reports_the_same_target_facts_and_no_archetype(self) -> None:
        for name, (crate, _) in CASES.items():
            with self.subTest(name):
                out = subprocess.run(
                    [sys.executable, "-B", "-I", str(DISCOVER), "--manifest-dir", str(crate_dir(name)), "--no-run"],
                    capture_output=True, text=True, check=True, cwd=REPO,
                ).stdout
                report = json.loads(out)
                facts = {f["id"]: f for f in report["facts"]}
                lib = facts[f"package.{crate}.lib_declared"]
                layout = facts[f"package.{crate}.autodiscovered_layout"]["value"]
                self.assertEqual(layout["src/main.rs"], "bin_target" in observed_signals(crate_dir(name)))
                self.assertEqual(lib["evidence_kind"], "observed")
                self.assertEqual((lib["value"] or {}).get("proc_macro"), True if name == "context-evident" else None)
                self.assertNotIn("archetype", out.lower().replace("archetype hint", ""), "the tool prints facts, never an archetype")


if __name__ == "__main__":
    unittest.main()
