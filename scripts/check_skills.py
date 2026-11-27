#!/usr/bin/env python3
"""Fail closed on skill layout and safety rules (see docs/adr/0002 and 0003).

Reads the git index, not the working tree. Findings name the rule and the
location only; file content is never printed. A repository with no skills is a
valid clean state.

Usage: check_skills.py [repo-root]
Exit:  0 clean, 1 findings, 2 usage or environment error.

Limits: only inline Markdown links are checked (not reference-style links);
host validators are not run here and must be reported NOT_RUN when absent.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote

HOST_DIRS = {".claude", ".agents", ".codex"}
# ADR 0002: an allowlist, because hosts add auto-loading component locations
# over time. Adding a root entry means changing this set and the ADR.
ALLOWED_ROOT = {
    "README.md", "LICENSE-MIT", "LICENSE-APACHE", "SECURITY.md", "CONTRIBUTING.md",
    "CHANGELOG.md", ".gitignore", ".github", ".claude-plugin", "plugin.json",
    "skills", "schemas", "evaluation", "docs", "scripts",
}
MANIFESTS = ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json")
# Manifest key allowlists (ADR 0002). Any other key can load components or other
# plugins, so unknown keys fail closed instead of being enumerated.
PLUGIN_KEYS = {"name", "version", "description", "author", "license", "homepage", "repository", "keywords"}
MARKET_KEYS = {"name", "owner", "plugins", "description"}
ENTRY_KEYS = {
    "name", "source", "description", "version", "author", "license", "homepage",
    "repository", "keywords", "category",
}
MANIFEST_SHARED = ("name", "version", "description")
ALLOWED_KEYS = {"name", "description", "license", "compatibility", "metadata"}
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY_RE = re.compile(r"([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?\Z")
META_RE = re.compile(r"  [A-Za-z0-9_.-]+: .+\Z")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
SKILL_PATH_RE = re.compile(r"skills/([^/]+)/SKILL\.md\Z")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+-]+\Z")
NAME_MAX = 64
DESCRIPTION_SPEC_MAX = 1024
DESCRIPTION_BUDGET = 600  # ADR 0001
SKILL_MAX_LINES = 250  # ADR 0001
SKILL_MAX_BYTES = 16384  # approximates the ~3k token budget
UNSUPPORTED_START = ("|", ">", "[", "{", "&", "*", "!")
REPO_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE",
)


class EnvError(Exception):
    """The check could not complete; never convert this into a pass."""


def git(root: str, *args: str) -> bytes:
    try:
        env = {k: v for k, v in os.environ.items() if k not in REPO_ENV}
        proc = subprocess.run(
            ["git", "--no-replace-objects", "-C", root, *args],
            capture_output=True, check=False, env=env,
        )
    except OSError as exc:
        raise EnvError(f"cannot run git: {exc.strerror}") from exc
    if proc.returncode != 0:
        raise EnvError(f"git {args[0]} failed with exit {proc.returncode}")
    return proc.stdout


def show(path: str) -> str:
    return path if SAFE_PATH.match(path) else json.dumps(path)


def parse_front_matter(lines: list[str]) -> tuple[dict[str, tuple[str, int]], list[tuple[str, int]]]:
    """Strict flat subset. Returns ({key: (value, line)}, [(rule, line)])."""
    problems: list[tuple[str, int]] = []
    data: dict[str, tuple[str, int]] = {}
    if not lines or lines[0] != "---":
        return data, [("frontmatter-missing", 1)]
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
    if end is None:
        return data, [("frontmatter-unterminated", 1)]
    current = ""
    for i in range(1, end):
        line, lineno = lines[i], i + 1
        if not line.strip():
            continue
        if line.startswith(" "):
            if current == "metadata" and META_RE.match(line):
                continue
            problems.append(("frontmatter-unsupported-syntax", lineno))
            continue
        m = KEY_RE.match(line)
        if not m:
            problems.append(("frontmatter-unsupported-syntax", lineno))
            continue
        key, value = m.group(1), (m.group(2) or "").strip()
        if key in data:
            problems.append(("frontmatter-duplicate-key", lineno))
        if value.startswith(UNSUPPORTED_START):
            problems.append(("frontmatter-unsupported-syntax", lineno))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        data[key] = (value, lineno)
        current = key
    return data, problems


def check_skill_md(path: str, text: str, name_dir: str) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    lines = text.replace("\r\n", "\n").split("\n")
    if len(lines) > SKILL_MAX_LINES + 1 or len(text.encode("utf-8")) > SKILL_MAX_BYTES:
        out.append(("skill-md-over-budget", 1))
    data, problems = parse_front_matter(lines)
    out.extend(problems)
    for key, (_, lineno) in data.items():
        if key == "allowed-tools":
            out.append(("allowed-tools-banned", lineno))
        elif key not in ALLOWED_KEYS:
            out.append(("frontmatter-key-not-allowed", lineno))
    name = data.get("name")
    if name is None:
        out.append(("name-missing", 1))
    else:
        if not NAME_RE.match(name[0]) or len(name[0]) > NAME_MAX:
            out.append(("name-invalid", name[1]))
        if name[0] != name_dir:
            out.append(("name-dir-mismatch", name[1]))
    desc = data.get("description")
    if desc is None or not desc[0]:
        out.append(("description-missing", desc[1] if desc else 1))
    else:
        if len(desc[0]) > DESCRIPTION_SPEC_MAX:
            out.append(("description-too-long", desc[1]))
        elif len(desc[0]) > DESCRIPTION_BUDGET:
            out.append(("description-over-budget", desc[1]))
    return out


def check_links(path: str, text: str, paths: set[str]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    skill_dir = "/".join(path.split("/")[:2])
    in_fence = False
    for lineno, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for target in LINK_RE.findall(line):
            if target.startswith("#") or SCHEME_RE.match(target):
                continue
            rel = unquote(re.split(r"[#?]", target, maxsplit=1)[0])
            if not rel:
                continue
            if rel.startswith("/"):
                out.append(("link-escapes-skill", lineno))
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), rel))
            if resolved == ".." or resolved.startswith("../") or not (
                resolved == skill_dir or resolved.startswith(skill_dir + "/")
            ):
                out.append(("link-escapes-skill", lineno))
            elif resolved not in paths and not any(p.startswith(resolved + "/") for p in paths):
                out.append(("link-broken", lineno))
    return out


def scan(root: str) -> tuple[list[str], int]:
    if git(root, "rev-parse", "--is-inside-work-tree").strip() != b"true":
        raise EnvError("not inside a git work tree")
    top = git(root, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    root = top or root
    entries: list[tuple[str, str, str]] = []
    for raw in filter(None, git(root, "ls-files", "-s", "-z").split(b"\x00")):
        meta, _, raw_path = raw.partition(b"\t")
        parts = meta.split()
        entries.append((parts[0].decode(), parts[1].decode(), raw_path.decode("utf-8", "replace")))
    paths = {p for _, _, p in entries}
    findings: list[str] = []

    def report(rule: str, path: str, line: int = 0) -> None:
        loc = f"{show(path)}:{line}" if line else show(path)
        findings.append(f"skills: {rule} at {loc}")

    for mode, sha, path in entries:
        parts = path.split("/")
        if parts[0] not in ALLOWED_ROOT:
            report("root-entry-not-allowed", path)
        if any(c in HOST_DIRS for c in parts[:-1]):
            report("host-dir-tracked", path)
        base = parts[-1]
        if base.lower() == "skill.md" and not SKILL_PATH_RE.match(path):
            report("skill-md-outside-skills", path)
        if parts[0] != "skills":
            continue
        if len(parts) == 2:
            report("skills-stray-file", path)
            continue
        if mode == "120000":
            report("symlink-in-skills", path)
            continue
        if mode == "160000":
            report("gitlink-in-skills", path)
            continue
        is_skill = SKILL_PATH_RE.match(path) is not None
        if not is_skill and not path.endswith(".md"):
            continue
        text = git(root, "cat-file", "blob", sha).decode("utf-8", "replace")
        if is_skill:
            for rule, line in check_skill_md(path, text, parts[1]):
                report(rule, path, line)
        for rule, line in check_links(path, text, paths):
            report(rule, path, line)
    manifests: dict[str, dict] = {}
    for mode, sha, path in entries:
        if path in MANIFESTS and mode == "100644":
            try:
                doc = json.loads(git(root, "cat-file", "blob", sha).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                report("manifest-unparseable", path)
                continue
            if not isinstance(doc, dict):
                report("manifest-unparseable", path)
                continue
            manifests[path] = doc
            is_market = path.endswith("marketplace.json")
            bad = any(k not in (MARKET_KEYS if is_market else PLUGIN_KEYS) for k in doc)
            plugins = doc.get("plugins", [])
            if is_market:
                if not isinstance(plugins, list):
                    bad = True
                else:
                    bad = bad or any(not isinstance(e, dict) or any(k not in ENTRY_KEYS for k in e) for e in plugins)
            if bad:
                report("manifest-key-not-allowed", path)
    plugin_docs = [manifests[p] for p in ("plugin.json", ".claude-plugin/plugin.json") if p in manifests]
    if len(plugin_docs) == 2:
        for key in MANIFEST_SHARED:
            if key in plugin_docs[0] and key in plugin_docs[1] and plugin_docs[0][key] != plugin_docs[1][key]:
                report("manifest-disagree", ".claude-plugin/plugin.json")
    market = manifests.get(".claude-plugin/marketplace.json")
    if market is not None and plugin_docs and "name" in plugin_docs[0]:
        for entry in market.get("plugins", []) if isinstance(market.get("plugins"), list) else []:
            if isinstance(entry, dict) and entry.get("name") != plugin_docs[0]["name"]:
                report("marketplace-name-mismatch", ".claude-plugin/marketplace.json")
    for name in sorted({p.split("/")[1] for p in paths if p.startswith("skills/") and p.count("/") >= 2}):
        if f"skills/{name}/SKILL.md" not in paths:
            report("skill-md-missing", f"skills/{name}")
    return findings, len(entries)


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print("usage: check_skills.py [repo-root]", file=sys.stderr)
        return 2
    root = argv[1] if len(argv) == 2 else "."
    try:
        findings, count = scan(root)
    except EnvError as exc:
        print(f"skills: ERROR {exc}", file=sys.stderr)
        return 2
    except MemoryError:
        print("skills: ERROR blob too large to check in memory", file=sys.stderr)
        return 2
    for line in findings:
        print(line)
    if findings:
        print(f"skills: FAIL ({len(findings)} findings, {count} entries)", file=sys.stderr)
        return 1
    print(f"skills: PASS ({count} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
