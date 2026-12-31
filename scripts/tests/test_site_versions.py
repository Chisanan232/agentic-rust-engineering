import json
import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "docs" / "site"
VERSIONS = json.loads((SITE / "versions.json").read_text())


def git_tags() -> set[str]:
    out = subprocess.run(["git", "tag", "-l"], cwd=REPO, capture_output=True, text=True, check=False)
    return set(out.stdout.split())


class VersionData(unittest.TestCase):
    def test_next_line_is_labelled_in_both_languages(self):
        for key in ("label", "label_zh", "support"):
            self.assertTrue(VERSIONS["next"][key].strip(), key)

    def test_every_released_version_is_a_real_git_tag_with_a_link(self):
        for v in VERSIONS["released"]:
            self.assertIn(v["tag"], git_tags(), "a documented release needs a real tag")
            self.assertTrue(v["link"].startswith("/"))

    def test_the_menu_is_built_from_this_file(self):
        config = (SITE / ".vitepress" / "config.mts").read_text()
        self.assertIn("../versions.json", config)
        self.assertIn("versionNav(false)", config)
        self.assertIn("versionNav(true)", config)

    def test_version_pages_name_no_version_that_does_not_exist(self):
        allowed = {"0.1.0"} | {v["tag"].lstrip("v") for v in VERSIONS["released"]}
        for page in ("versions.md", "zh-TW/versions.md"):
            found = set(re.findall(r"\b\d+\.\d+\.\d+\b", (SITE / "content" / page).read_text()))
            self.assertTrue(found <= allowed, f"{page}: {found - allowed}")

    def test_stable_is_not_claimed_while_nothing_is_released(self):
        if VERSIONS["released"]:
            self.skipTest("a release exists")
        text = (SITE / "content" / "versions.md").read_text()
        self.assertIn("| `stable` | None.", text)
        self.assertNotIn("stable", json.dumps(VERSIONS))


if __name__ == "__main__":
    unittest.main()
