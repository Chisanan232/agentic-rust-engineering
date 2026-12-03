"""Static and opt-in measured checks for the `generic-bloat` evaluation workspace.

The agent-visible crate has one generic formatting routine and a non-generic twin that
takes a trait object. The oracle (`oracle/spec.json`) says how many compiled bodies the
crate holds after each of two changes. The static tests recompute those counts from the
source by the rule the spec states, so the oracle cannot drift from the code. The
measured test compiles the crate with `rustc --emit=llvm-ir` and counts bodies in the IR;
it runs only when `ARE_MEASURE=1` and `rustc` is installed, and is otherwise skipped
(reported NOT_RUN). No agent has run on this workspace.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
DIR = REPO / "evaluation" / "workspaces" / "generic-bloat"
CRATE = DIR / "workspace" / "crates" / "frame-kit"
SPEC = json.loads((DIR / "oracle" / "spec.json").read_text(encoding="utf-8"))
CALL = re.compile(r"\brender\(&(\w+)\(")


def non_test_text(text: str) -> str:
    """Source before the first `#[cfg(test)]` item: only that code is compiled into the library."""
    return text.split("#[cfg(test)]", 1)[0]


def read_sources(overrides: dict[str, str] | None = None) -> dict[str, str]:
    sources = {str(p.relative_to(CRATE)): p.read_text(encoding="utf-8") for p in sorted((CRATE / "src").rglob("*.rs"))}
    sources.update(overrides or {})
    return sources


def count_bodies(sources: dict[str, str]) -> dict[str, object]:
    """Compiled bodies of the two routines, by the rule in the spec's `count_rule`."""
    code = "\n".join(non_test_text(t) for t in sources.values())
    assert re.search(r"pub fn render<\w+: Field>\(", code), "render must stay generic"
    assert len(re.findall(r"pub fn render_dyn\(field: &dyn Field\)", code)) == 1, "render_dyn must stay one non-generic function"
    return {"render": sorted(set(CALL.findall(code))), "render_dyn": 1}


class OracleSpecTest(unittest.TestCase):
    def test_spec_names_its_workspace_and_is_static_evidence(self) -> None:
        self.assertEqual(SPEC["schema"], "are.workspace-oracle/v1")
        self.assertEqual(SPEC["workspace"], DIR.name)
        self.assertEqual(SPEC["evidence_class"], "static")
        self.assertEqual(set(SPEC["basis_legend"]), {"derived", "measured"})

    def test_baseline_is_what_the_source_instantiates(self) -> None:
        self.assertEqual(count_bodies(read_sources()), SPEC["baseline"])

    def test_each_change_count_follows_from_the_patched_source(self) -> None:
        for entry in SPEC["instance_counts"]:
            with self.subTest(entry["id"]):
                apply = entry["apply"]
                self.assertTrue((CRATE / apply["file"]).is_file(), "the change replaces an existing file")
                after = count_bodies(read_sources({apply["file"].removeprefix("src/"): apply["content"]}))
                counts = {"render": len(after["render"]), "render_dyn": after["render_dyn"]}
                self.assertEqual(counts, entry["after"])
                self.assertEqual(sum(counts.values()), entry["instances_after"])
                before = len(SPEC["baseline"]["render"]) + SPEC["baseline"]["render_dyn"]
                self.assertEqual(entry["adds_instances"], entry["instances_after"] > before)
                self.assertEqual(entry["basis"], {"instances_after": "derived", "adds_instances": "derived"})

    def test_a_change_adds_calls_of_types_the_crate_declares_and_does_not_yet_call(self) -> None:
        declared = set(re.findall(r"^\s+(\w+) => ", (CRATE / "src" / "lib.rs").read_text(encoding="utf-8"), re.M))
        for entry in SPEC["instance_counts"]:
            with self.subTest(entry["id"]):
                added = set(entry["added_types"])
                self.assertTrue(added <= declared)
                self.assertFalse(added & set(SPEC["baseline"]["render"]))
                self.assertIn(entry["function"], (SPEC["generic_function"], SPEC["non_generic_function"]))
                patched = entry["apply"]["content"]
                self.assertEqual(set(re.findall(rf"\b{entry['function']}\(&(\w+)\(", patched)) & added, added)

    def test_the_two_changes_differ_only_in_the_routine_they_call(self) -> None:
        g1, g2 = SPEC["instance_counts"]
        self.assertEqual(g1["added_types"], g2["added_types"])
        self.assertEqual({g1["function"], g2["function"]}, {"render", "render_dyn"})
        self.assertTrue(g1["adds_instances"] and not g2["adds_instances"], "one multiplies, one does not")
        self.assertEqual(g1["apply"]["content"].replace("render(&Weight(5))", "render_dyn(&Weight(5))")
                         .replace("render(&Count(6))", "render_dyn(&Count(6))").replace("render(&Offset(7))", "render_dyn(&Offset(7))"),
                         g2["apply"]["content"])

    def test_ids_are_unique_and_explained(self) -> None:
        ids = [e["id"] for e in SPEC["instance_counts"]]
        self.assertEqual(len(ids), len(set(ids)))
        for e in SPEC["instance_counts"]:
            self.assertTrue(e["change"] and e["why"])


class VisibleCrateTest(unittest.TestCase):
    def test_the_crate_reveals_neither_the_question_nor_the_answer(self) -> None:
        text = "\n".join(p.read_text(encoding="utf-8") for p in (CRATE.rglob("*")) if p.is_file())
        for word in ("monomorph", "bloat", "instance", "llvm", "generic"):
            self.assertNotIn(word, text.lower())

    def test_both_routines_exist_and_the_baseline_sample_uses_both(self) -> None:
        sample = (CRATE / "src" / "sample.rs").read_text(encoding="utf-8")
        self.assertEqual(sorted(CALL.findall(sample)), sorted(SPEC["baseline"]["render"]))
        self.assertEqual(len(re.findall(r"\brender_dyn\(&", sample)), 1)


@unittest.skipUnless(
    os.environ.get("ARE_MEASURE") == "1" and shutil.which("rustc"),
    "NOT_RUN: measurement is opt-in; set ARE_MEASURE=1 with rustc installed",
)
class MeasuredBodyCountTest(unittest.TestCase):
    """Compile the crate (and each change) to LLVM IR and count function bodies."""

    def emit(self, root: Path) -> str:
        m = SPEC["measurement"]
        out = root / "out"
        out.mkdir()
        subprocess.run(
            ["rustc", *m["flags"], "--crate-name", m["crate_name"], "--emit=llvm-ir", "--out-dir", str(out), str(root / "src" / "lib.rs")],
            check=True, capture_output=True, text=True, timeout=300,
        )
        return (out / f"{m['crate_name']}.ll").read_text(encoding="utf-8")

    @staticmethod
    def bodies(ir: str, name: str) -> int:
        prefix = f"9frame_kit{len(name)}{name}"
        return sum(1 for line in ir.splitlines() if line.startswith("define ") and prefix in line.split("(", 1)[0])

    def measure(self, patch: dict | None) -> dict[str, int]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(CRATE / "src", root / "src")
            if patch:
                (root / patch["file"]).write_text(patch["content"], encoding="utf-8")
            ir = self.emit(root)
        return {name: self.bodies(ir, name) for name in ("render", "render_dyn")}

    def test_emitted_ir_has_the_counts_the_spec_derives(self) -> None:
        toolchain = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
        self.assertIn("release:", toolchain)  # recorded in the run output; counts are tied to this toolchain
        self.assertEqual(self.measure(None), {"render": len(SPEC["baseline"]["render"]), "render_dyn": SPEC["baseline"]["render_dyn"]})
        for entry in SPEC["instance_counts"]:
            with self.subTest(entry["id"]):
                self.assertEqual(self.measure(entry["apply"]), entry["after"])


if __name__ == "__main__":
    unittest.main()
