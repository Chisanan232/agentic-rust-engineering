import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()


class Readme(unittest.TestCase):
    def test_relative_links_resolve(self):
        for target in re.findall(r"\]\(((?!https?://|#)[^)\s]+)\)", README):
            self.assertTrue((ROOT / target.split("#")[0]).exists(), target)

    def test_both_documentation_languages_are_linked(self):
        self.assertIn("https://chisanan232.github.io/agentic-rust-engineering/)", README)
        self.assertIn("https://chisanan232.github.io/agentic-rust-engineering/zh-TW/)", README)

    def test_contribution_security_and_license_are_linked(self):
        for name in ("CONTRIBUTING.md", "SECURITY.md", "LICENSE", "NOTICE"):
            self.assertIn(f"]({name})", README)

    def test_quickstart_command_runs_and_prints_tagged_facts(self):
        block = re.search(r"```sh\n(.*?)```", README, re.S).group(1)
        command = block.split("cd agentic-rust-engineering\n", 1)[1].replace("\\\n", " ").split()
        self.assertEqual(command[:3], ["python3", "-B", "-I"])
        out = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        facts = json.loads(out.stdout)["facts"]
        self.assertTrue(facts)
        self.assertTrue(all({"id", "evidence_kind"} <= set(f) for f in facts))
        self.assertIn("observed", {f["evidence_kind"] for f in facts})
        self.assertIn("unknown", {f["evidence_kind"] for f in facts})


if __name__ == "__main__":
    unittest.main()
