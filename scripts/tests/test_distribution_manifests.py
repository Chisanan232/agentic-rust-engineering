"""Offline checks of the plugin and marketplace manifests against the documented formats.

Formats (retrieved 2026-12-03): https://code.claude.com/docs/en/plugins-reference
(`.claude-plugin/plugin.json`; only `name` is required; `skills/<name>/SKILL.md`
at the plugin root is discovered by default), the Claude Code marketplace
reference (`name`, `owner`, `plugins` required; an entry needs `name` and
`source`) and https://developers.openai.com/codex/plugins/build (a root
`plugin.json` is the portable entry point; `skills/` at the root is discovered
without a `skills` field). No network, standard library only.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
PLUGIN = REPO / ".claude-plugin" / "plugin.json"
ROOT_PLUGIN = REPO / "plugin.json"
MARKET = REPO / ".claude-plugin" / "marketplace.json"
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
RESERVED_PREFIXES = ("claude-", "anthropic-", "anthropics-", "cc-plugin-")
FORBIDDEN_TEXT = (
    re.compile(r"/(?:Users|home)/"),
    re.compile(r"[A-Z]{2,}-[0-9]+"),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"https?://", re.I),
)
RELEASE_HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+[^\]]*)\]", re.M)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ManifestTests(unittest.TestCase):
    def test_manifests_are_valid_json_objects(self) -> None:
        for path in (PLUGIN, ROOT_PLUGIN, MARKET):
            with self.subTest(path=path.name):
                self.assertIsInstance(load(path), dict)

    def test_plugin_required_and_identity_fields(self) -> None:
        for path in (PLUGIN, ROOT_PLUGIN):
            doc = load(path)
            with self.subTest(path=str(path.relative_to(REPO))):
                self.assertRegex(doc["name"], r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
                self.assertFalse(doc["name"].startswith(RESERVED_PREFIXES))
                self.assertEqual(doc["license"], "Apache-2.0")
                self.assertTrue(doc["description"].strip())
                self.assertTrue(doc["author"]["name"].strip())

    def test_the_two_plugin_manifests_are_identical(self) -> None:
        self.assertEqual(load(PLUGIN), load(ROOT_PLUGIN))

    def test_marketplace_required_fields_and_entry(self) -> None:
        doc = load(MARKET)
        self.assertRegex(doc["name"], ID_RE)
        self.assertFalse(doc["name"].startswith(RESERVED_PREFIXES))
        self.assertTrue(doc["owner"]["name"].strip())
        self.assertEqual(len(doc["plugins"]), 1)
        entry = doc["plugins"][0]
        self.assertEqual(entry["name"], load(PLUGIN)["name"])
        self.assertIn(entry["source"], ("./", "."))
        self.assertRegex(entry["name"], ID_RE)

    def test_skills_use_the_default_location_without_a_skills_key(self) -> None:
        for path in (PLUGIN, ROOT_PLUGIN):
            self.assertNotIn("skills", load(path))
        skill = REPO / "skills" / "rust-engineering" / "SKILL.md"
        self.assertTrue(skill.is_file())
        front = skill.read_text(encoding="utf-8").split("---")[1]
        self.assertIn("name: rust-engineering", front.splitlines())

    def test_no_component_keys_that_load_code(self) -> None:
        loaders = {"hooks", "mcpServers", "lspServers", "agents", "commands", "monitors",
                   "dependencies", "channels", "userConfig", "experimental"}
        for path in (PLUGIN, ROOT_PLUGIN):
            self.assertFalse(loaders & set(load(path)))
        for entry in load(MARKET)["plugins"]:
            self.assertFalse(loaders & set(entry))

    def test_no_private_or_machine_specific_content(self) -> None:
        for path in (PLUGIN, ROOT_PLUGIN, MARKET):
            text = path.read_text(encoding="utf-8")
            for pattern in FORBIDDEN_TEXT:
                with self.subTest(path=path.name, pattern=pattern.pattern):
                    self.assertIsNone(pattern.search(text))

    def test_version_agrees_with_changelog(self) -> None:
        """No released heading means no version; otherwise the newest heading is the version."""
        changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        releases = RELEASE_HEADING.findall(changelog)
        docs = [load(PLUGIN), load(ROOT_PLUGIN)] + load(MARKET)["plugins"]
        for doc in docs:
            if releases:
                self.assertEqual(doc.get("version"), releases[0])
            else:
                self.assertNotIn("version", doc)


class QuickstartTests(unittest.TestCase):
    def test_quickstart_is_short_and_honest(self) -> None:
        text = (REPO / "docs" / "quickstart.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 80)
        self.assertIn("NOT_RUN", text)
        self.assertIn("2026-12-03", text)

    def test_quickstart_commands_name_existing_files(self) -> None:
        text = (REPO / "docs" / "quickstart.md").read_text(encoding="utf-8")
        for rel in re.findall(r"python3 -B -I (\S+\.py)", text):
            with self.subTest(rel=rel):
                self.assertTrue((REPO / rel).is_file())

    def test_quickstart_uses_the_manifest_plugin_name(self) -> None:
        text = (REPO / "docs" / "quickstart.md").read_text(encoding="utf-8")
        name = load(PLUGIN)["name"]
        market = load(MARKET)["name"]
        self.assertIn(f"{name}@{market}", text)


if __name__ == "__main__":
    unittest.main()
