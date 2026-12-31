import json
import re
import shlex
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PAGE = (REPO / "docs/site/content/guides/tutorial.md").read_text()
BLOCKS = re.findall(r"```(sh|text)\n(.*?)```", PAGE, re.S)


def status() -> str:
    return subprocess.run(["git", "status", "--short"], cwd=REPO, capture_output=True, text=True, check=False).stdout


def lookup(doc, path: str):
    for part in path.split("."):
        m = re.fullmatch(r"(\w+)(?:\[(\d+)\])?", part)
        doc = doc[m.group(1)]
        if m.group(2) is not None:
            doc = doc[int(m.group(2))]
    return doc


def check(line: str, doc: dict) -> None:
    fact = re.fullmatch(r"fact (\S+) = (.*) \| (\w+)", line)
    if fact:
        found = [f for f in doc["facts"] if f["id"] == fact.group(1)]
        assert found, f"no fact {fact.group(1)}"
        assert json.dumps(found[0]["value"]) == fact.group(2), (fact.group(1), found[0]["value"])
        assert found[0]["evidence_kind"] == fact.group(3), fact.group(1)
        return
    path, expected = line.split(" = ", 1)
    assert str(lookup(doc, path)) == expected, (path, lookup(doc, path))


class Tutorial(unittest.TestCase):
    def test_every_command_runs_and_prints_what_the_page_says(self):
        before = status()
        doc, ran, checked = None, 0, 0
        for kind, body in BLOCKS:
            if kind == "sh":
                joined = body.replace("\\\n", " ")
                if "python3" not in joined:
                    continue
                out = subprocess.run(shlex.split(joined), cwd=REPO, capture_output=True, text=True, timeout=120, check=False)
                self.assertEqual(out.returncode, 0, out.stderr)
                doc, ran = json.loads(out.stdout), ran + 1
            else:
                for line in filter(None, (ln.strip() for ln in body.splitlines())):
                    check(line, doc)
                    checked += 1
        self.assertEqual(ran, 4)
        self.assertGreaterEqual(checked, 9)
        self.assertEqual(status(), before, "a tutorial command wrote into the repository")

    def test_the_page_asks_for_no_credentials_and_needs_no_network(self):
        text = PAGE.lower()
        for word in ("password", "token", "api key", "login"):
            self.assertNotIn(word, text.replace("no credentials", ""))
        self.assertNotIn("curl", text)
        self.assertIn("no network request", text)

    def test_a_wrong_expectation_would_be_caught(self):
        with self.assertRaises(AssertionError):
            check("state = PASS", {"state": "EMPTY_SELECTION"})


if __name__ == "__main__":
    unittest.main()
