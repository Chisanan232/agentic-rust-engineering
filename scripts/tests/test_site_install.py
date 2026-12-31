import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_docs_install", REPO / "docs" / "site" / "build_docs.py")
bd = importlib.util.module_from_spec(spec)
sys.modules["build_docs_install"] = bd
spec.loader.exec_module(bd)

CHOOSER = (REPO / "docs/site/content/getting-started/choose-your-install.md").read_text()
QUICKSTART = (REPO / "docs/quickstart.md").read_text()
README = (REPO / "README.md").read_text()
ROWS = json.loads((REPO / "docs/site/compatibility.json").read_text())


def blocks(text: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in re.finditer(r"```sh \[([^\]]+)\]\n(.*?)```", text, re.S)}


def commands(block: str) -> list[str]:
    joined = block.replace("\\\n", " ")
    return [" ".join(line.split()) for line in joined.splitlines() if line.strip() and not line.lstrip().startswith("#")]


class Chooser(unittest.TestCase):
    def test_host_commands_are_the_quickstarts(self):
        flat = " ".join(QUICKSTART.split())
        found = blocks(CHOOSER)
        for tab in ("Claude Code", "Codex"):
            for cmd in commands(found[tab]):
                self.assertIn(cmd, flat, cmd)

    def test_utility_command_is_the_readmes_and_its_target_exists(self):
        flat = " ".join(README.replace("\\\n", " ").split())
        for tab, block in blocks(CHOOSER).items():
            if tab.startswith(("macOS", "Linux")):
                for cmd in commands(block):
                    self.assertIn(cmd, flat, cmd)
                    self.assertTrue((REPO / re.search(r"(skills/\S+\.py)", cmd).group(1)).is_file())
                    self.assertTrue((REPO / re.search(r"--manifest-dir (\S+)", cmd).group(1)).is_dir())

    def test_only_the_platform_that_was_run_is_labelled_tested(self):
        labels = [t for t in blocks(CHOOSER) if "tested" in t or "not run" in t]
        self.assertEqual(sorted(labels), ["Linux (not run)", "macOS (tested)"])


class Matrix(unittest.TestCase):
    def test_every_row_has_a_known_status_and_an_existing_evidence_file(self):
        page = bd.compatibility_page(ROWS)
        self.assertEqual(page.count("\n| ") - 1, len(ROWS))

    def test_an_unknown_status_or_missing_evidence_fails_the_build(self):
        good = ROWS[0]
        for bad in ({**good, "status": "GREEN"}, {**good, "evidence": "docs/does-not-exist.md"}):
            with self.assertRaises(SystemExit):
                bd.compatibility_page([bad])

    def test_a_pass_row_is_backed_by_evidence_that_names_its_platform(self):
        for row in ROWS:
            if row["status"] == "PASS":
                self.assertIn(row["host"].split()[0], (REPO / row["evidence"]).read_text(), row["host"])

    def test_platforms_nobody_ran_are_not_shown_as_passing(self):
        for row in ROWS:
            if row["host"] in ("Linux", "Windows"):
                self.assertNotEqual(row["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
