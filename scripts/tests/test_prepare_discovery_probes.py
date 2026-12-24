"""Tests for scripts/prepare_discovery_probes.py: it prepares layouts and never claims a result."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "prepare_discovery_probes.py"
REPO = SCRIPT.parent.parent


def run(target: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), str(target)], capture_output=True, text=True, timeout=60)


class PrepareProbesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_prepares_five_layouts_with_every_fact_not_run(self) -> None:
        target = self.tmp / "probes"
        result = run(target)
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((target / "record.json").read_text())
        self.assertEqual([f["verdict"] for f in record["facts"]], ["NOT_RUN"] * 5)
        for fact in record["facts"]:
            self.assertEqual((fact["cli"], fact["cli_version"], fact["os"], fact["command"], fact["transcript_sha256"]), ("",) * 5)
            self.assertTrue((target / fact["folder"]).is_dir())
        self.assertIn("NOT_RUN", (target / "PROBES.md").read_text())

    def test_nonces_are_unique_and_each_skill_sits_only_where_its_fact_tests(self) -> None:
        target = self.tmp / "probes"
        self.assertEqual(run(target).returncode, 0)
        nonces = [f["nonce"] for f in json.loads((target / "record.json").read_text())["facts"]]
        self.assertEqual(len(set(nonces)), 5)
        skills = sorted({p.relative_to(target).parts[0] for p in target.rglob("SKILL.md")})
        self.assertEqual(skills, ["fact-1", "fact-2", "fact-3", "fact-4", "fact-5"])
        link = target / "fact-2" / "plugin" / "skills" / f"probe-{nonces[1]}"
        self.assertTrue(link.is_symlink())
        self.assertTrue((link / "SKILL.md").is_file())
        for nonce in nonces:
            holders = [p for p in target.rglob("SKILL.md") if nonce in p.read_text()]
            self.assertGreaterEqual(len(holders), 1)
            self.assertTrue(all(p.relative_to(target).parts[0] == f"fact-{nonces.index(nonce) + 1}" for p in holders))

    def test_refuses_an_existing_directory_and_leaves_it_untouched(self) -> None:
        target = self.tmp / "exists"
        target.mkdir()
        (target / "keep.txt").write_text("keep")
        result = run(target)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(os.listdir(target), ["keep.txt"])

    def test_refuses_a_directory_inside_this_checkout(self) -> None:
        target = REPO / "scripts" / "never-created-probe-dir"
        result = run(target)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(target.exists())

    def test_usage_error_without_an_argument(self) -> None:
        result = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
