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
        self.assertFalse(os.path.isabs(os.readlink(link)))
        # the link target must stay inside the plugin root, so a cache holding only plugin/ keeps it
        plugin_root = (target / "fact-2" / "plugin").resolve()
        self.assertTrue(link.resolve().is_relative_to(plugin_root))
        self.assertTrue((target / "fact-2" / ".claude-plugin" / "marketplace.json").is_file())
        for nonce in nonces:
            holders = [p for p in target.rglob("SKILL.md") if nonce in p.read_text()]
            self.assertGreaterEqual(len(holders), 1)
            self.assertTrue(all(p.relative_to(target).parts[0] == f"fact-{nonces.index(nonce) + 1}" for p in holders))

    def test_every_probe_skill_has_valid_front_matter_for_the_intended_test(self) -> None:
        # A malformed probe would test the parser, not host discovery (a PR review caught an unquoted ': ').
        sys.path.insert(0, str(SCRIPT.parent))
        import check_skills
        try:
            import yaml
        except ImportError:
            yaml = None
        target = self.tmp / "probes"
        self.assertEqual(run(target).returncode, 0)
        facts = json.loads((target / "record.json").read_text())["facts"]
        for fact in facts:
            for skill in (target / fact["folder"]).rglob("SKILL.md"):
                text = skill.read_text()
                lines = text.split("\n")
                data, problems = check_skills.parse_front_matter(lines)
                self.assertEqual(problems, [], (fact["id"], problems))
                self.assertIn(fact["nonce"], data["description"][0])
                if yaml is not None:
                    block = text.split("---\n")[1]
                    loaded = yaml.safe_load(block)
                    self.assertEqual(loaded["name"], data["name"][0])
                    self.assertTrue(loaded["description"].startswith(f"Probe {fact['nonce']}"))
                rules = {rule for rule, _ in check_skills.check_skill_md(text, skill.parent.name)}
                if fact["id"] == "5":  # intentionally outside the description budget and with optional keys
                    self.assertLessEqual(rules, {"description-too-long"}, rules)
                else:
                    self.assertEqual(rules, set(), (fact["id"], rules))

    def test_instructions_say_the_layouts_are_prepared_files_not_installs(self) -> None:
        target = self.tmp / "probes"
        self.assertEqual(run(target).returncode, 0)
        text = (target / "PROBES.md").read_text()
        for phrase in ("prepared files only", "not git repositories", "not installed plugins", "No discovery result exists until a transcript does"):
            self.assertIn(phrase, text)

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
