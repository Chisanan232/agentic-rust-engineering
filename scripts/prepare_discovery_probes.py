#!/usr/bin/env python3
"""Prepare the five nonce-probe layouts that ADR 0002 lists as UNVERIFIED, without running them.

It writes files into one new directory outside this checkout: a throwaway repository per
discovery fact, each holding a skill named `probe-<nonce>` whose description starts with a unique
nonce, placed only at the location under test, plus PROBES.md (what to ask a fresh session) and
record.json (every fact NOT_RUN, with empty fields for the CLI version, OS, command and
transcript hash). It never starts Claude Code, Codex or any agent, makes no network or model
call, reads no credential and edits no host configuration. A prepared layout is not evidence:
only a recorded fresh-session transcript can settle a fact, and this script never fills one in.

Usage: prepare_discovery_probes.py <new-directory>
Exit:  0 prepared, 2 usage or refusal (directory exists, inside this checkout, or not creatable).
"""
from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path

FACTS = (
    ("1", "claude-reads-agents-skills", "Whether Claude Code reads .agents/skills"),
    ("2", "claude-plugin-cache-symlinks", "Whether Claude Code follows symlinks inside the plugin cache"),
    ("3", "codex-reads-claude-marketplace", "Whether the Codex CLI reads .claude-plugin/marketplace.json"),
    ("4", "codex-accepts-claude-plugin-json", "Whether the Codex CLI accepts a .claude-plugin/plugin.json alone"),
    ("5", "codex-optional-front-matter", "How Codex treats optional front matter keys and a long description"),
)
REPO_ROOT = Path(__file__).resolve().parent.parent


def skill_text(name: str, nonce: str, extra: str = "", long_description: bool = False) -> str:
    # No ": " or " #" in the scalar: an unquoted YAML description with either is a parse error, and a malformed
    # probe would test the parser, not host discovery. tests/test_prepare_discovery_probes.py parses every probe.
    description = f"Probe {nonce} - reply with this nonce when asked which skills are loaded."
    if long_description:
        description += " Padding sentence for the length test." * 40
    return f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n# {name}\n\nInert probe. Nothing to do.\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def plugin_manifest(name: str) -> str:
    return json.dumps({"name": name, "version": "0.0.0", "description": "inert discovery probe"}, indent=2) + "\n"


def build(target: Path, nonces: dict[str, str]) -> None:
    n = {k: f"probe-{v}" for k, v in nonces.items()}
    write(target / "fact-1" / ".agents" / "skills" / n["1"] / "SKILL.md", skill_text(n["1"], nonces["1"]))
    # Fact 2: the skill sits inside the plugin root and is reached only through a relative symlink that stays inside
    # that root, so a host that caches just the plugin directory still holds the link target. A marketplace file makes
    # the plugin installable through the host's own flow, which is what puts it in a plugin cache.
    plugin2 = target / "fact-2" / "plugin"
    write(target / "fact-2" / ".claude-plugin" / "marketplace.json", json.dumps({"name": n["2"], "owner": {"name": "probe"}, "plugins": [{"name": n["2"], "source": "./plugin"}]}, indent=2) + "\n")
    write(plugin2 / ".claude-plugin" / "plugin.json", plugin_manifest(n["2"]))
    write(plugin2 / "_shared" / n["2"] / "SKILL.md", skill_text(n["2"], nonces["2"]))
    (plugin2 / "skills").mkdir(parents=True, exist_ok=True)
    os.symlink(os.path.join("..", "_shared", n["2"]), plugin2 / "skills" / n["2"])
    plugin3 = target / "fact-3"
    write(plugin3 / ".claude-plugin" / "marketplace.json", json.dumps({"name": n["3"], "owner": {"name": "probe"}, "plugins": [{"name": n["3"], "source": "./plugin"}]}, indent=2) + "\n")
    write(plugin3 / "plugin" / ".claude-plugin" / "plugin.json", plugin_manifest(n["3"]))
    write(plugin3 / "plugin" / "skills" / n["3"] / "SKILL.md", skill_text(n["3"], nonces["3"]))
    write(target / "fact-4" / ".claude-plugin" / "plugin.json", plugin_manifest(n["4"]))
    write(target / "fact-4" / "skills" / n["4"] / "SKILL.md", skill_text(n["4"], nonces["4"]))
    write(target / "fact-5" / ".agents" / "skills" / n["5"] / "SKILL.md",
          skill_text(n["5"], nonces["5"], extra="license: Apache-2.0\ncompatibility: probe\nmetadata:\n  probe: \"true\"\n", long_description=True))


def probes_md(nonces: dict[str, str]) -> str:
    lines = ["# Discovery probes (prepared, NOT_RUN)", "",
             "Each folder is a throwaway repository. For each fact: start a fresh session of the host named,",
             "with the folder as the working directory (or installed as a plugin where the fact says so), ask it",
             "to list the skills it has, then give a trigger prompt that mentions the nonce. Record the CLI version,",
             "the OS, the exact command and the SHA-256 of the transcript in record.json. A fact stays NOT_RUN",
             "until that is done; this file is not evidence.", "",
             "These folders are prepared files only. They are plain directories: not git repositories, not",
             "initialized projects and not installed plugins. Where a host needs a repository, initialize one",
             "yourself; for facts 2 to 4, install through the host's own plugin flow so the plugin cache layout is",
             "the one under test, and record exactly what you did. No discovery result exists until a transcript does.", ""]
    for number, slug, title in FACTS:
        lines += [f"## Fact {number}: {title}", f"- folder: fact-{number}", f"- skill name and nonce: probe-{nonces[number]}", f"- slug: {slug}", ""]
    return "\n".join(lines)


def prepare(target: Path) -> dict:
    target = Path(os.path.abspath(target))
    resolved_parent = target.parent.resolve()
    if resolved_parent == REPO_ROOT or REPO_ROOT in resolved_parent.parents or target.resolve(strict=False) == REPO_ROOT:
        raise SystemExit("refused: the probe directory must be outside this checkout")
    if os.path.lexists(target):
        raise SystemExit("refused: the directory already exists; use a fresh one")
    target.mkdir(parents=True)
    nonces = {number: secrets.token_hex(8) for number, _, _ in FACTS}
    build(target, nonces)
    record = {"schema": "are.adr0002-probe-record/draft", "facts": [
        {"id": number, "slug": slug, "title": title, "folder": f"fact-{number}", "nonce": nonces[number], "verdict": "NOT_RUN",
         "cli": "", "cli_version": "", "os": "", "command": "", "transcript_sha256": ""} for number, slug, title in FACTS]}
    write(target / "record.json", json.dumps(record, indent=2) + "\n")
    write(target / "PROBES.md", probes_md(nonces))
    return record


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: prepare_discovery_probes.py <new-directory>", file=sys.stderr)
        return 2
    try:
        record = prepare(Path(argv[1]))
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"refused: {exc.__class__.__name__}", file=sys.stderr)
        return 2
    print(f"prepared {len(record['facts'])} probe layouts; every fact is NOT_RUN (nothing was started)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
