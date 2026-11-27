#!/usr/bin/env python3
"""Fail closed on skill layout and safety rules (see docs/adr/0002 and 0003).

Reads the git index, not the working tree. Findings name the rule and the
location only; file content is never printed. A repository with no skills is a
valid clean state.

Usage: check_skills.py [repo-root]
Exit:  0 clean, 1 findings, 2 usage or environment error.

Limits: only inline Markdown links are checked (not reference-style link
definitions); host validators are not run here and must be reported NOT_RUN
when absent. A pull request can edit this checker, so branch protection and
review are what make it binding.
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
# ADR 0002: allowlists, because hosts add auto-loading component locations over
# time. Adding an entry means changing these sets and the ADR.
ROOT_FILES = {
    "README.md", "LICENSE-MIT", "LICENSE-APACHE", "SECURITY.md", "CONTRIBUTING.md",
    "CHANGELOG.md", ".gitignore", "plugin.json",
}
ROOT_DIRS = {".github", ".claude-plugin", "skills", "schemas", "evaluation", "docs", "scripts"}
PLUGIN_DIR_FILES = {".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"}
MANIFESTS = ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json")
PLUGIN_KEYS = {"name", "version", "description", "author", "license", "homepage", "repository", "keywords"}
MARKET_KEYS = {"name", "owner", "plugins", "description"}
ENTRY_KEYS = {
    "name", "source", "description", "version", "author", "license", "homepage",
    "repository", "keywords", "category",
}
STRING_PLUGIN_KEYS = ("name", "version", "description", "license", "homepage", "repository")
ENTRY_STRING_KEYS = ("description", "version", "license", "homepage", "repository", "category")
MANIFEST_SHARED = ("name", "version", "description")
ALLOWED_KEYS = {"name", "description", "license", "compatibility", "metadata"}
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY_RE = re.compile(r"([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?\Z")
META_RE = re.compile(r"  [A-Za-z0-9_.-]+: .+\Z")
SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
SKILL_PATH_RE = re.compile(r"skills/([^/]+)/SKILL\.md\Z")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+-]+\Z")
FENCE_RE = re.compile(r"( {0,3})(`{3,}|~{3,})(.*)\Z")
CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1)[\s\S])+?\1")
LINE_SEP_RE = re.compile(r"\r(?!\n)|[\u0085  ]")
NAME_MAX = 64
DESCRIPTION_SPEC_MAX = 1024
DESCRIPTION_BUDGET = 600  # ADR 0001
SKILL_MAX_LINES = 250  # ADR 0001
SKILL_MAX_BYTES = 16384  # approximates the ~4k token budget
UNSUPPORTED_START = ("|", ">", "[", "{", "&", "*", "!", "@", "`", "%")
NULL_SCALARS = {"~", "null", "Null", "NULL"}
REPO_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT",
    "GIT_EXTERNAL_DIFF",
)


class EnvError(Exception):
    """The check could not complete; never convert this into a pass."""


def git(root: str, *args: str) -> bytes:
    try:
        env = {
            k: v for k, v in os.environ.items()
            if k not in REPO_ENV and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
        }
        proc = subprocess.run(
            ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", root, *args],
            capture_output=True, check=False, env=env,
        )
    except OSError as exc:
        raise EnvError(f"cannot run git: {exc.strerror}") from exc
    if proc.returncode != 0:
        raise EnvError(f"git {args[0]} failed with exit {proc.returncode}")
    return proc.stdout


def show(path: str) -> str:
    return path if SAFE_PATH.match(path) else json.dumps(path)


def bad_scalar(value: str) -> bool:
    """True for values a strict YAML parser could read differently or reject."""
    if value in NULL_SCALARS:
        return True
    if value.startswith(UNSUPPORTED_START):
        return True
    if value[:1] in ("'", '"'):
        quote = value[0]
        inner = value[1:-1]
        return len(value) < 2 or value[-1] != quote or quote in inner or "\\" in inner
    return ": " in value or " #" in value or value.endswith(":")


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
        if value and bad_scalar(value):
            problems.append(("frontmatter-unsupported-syntax", lineno))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        data[key] = (value, lineno)
        current = key
    return data, problems


def check_skill_md(text: str, name_dir: str) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    lines = text.replace("\r\n", "\n").split("\n")
    count = len(lines) - (1 if lines and lines[-1] == "" else 0)
    if count > SKILL_MAX_LINES or len(text.encode("utf-8")) > SKILL_MAX_BYTES:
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


def blank_fenced_lines(lines: list[str]) -> list[str]:
    """Blank fenced code block lines (CommonMark fences), keeping line numbers."""
    out: list[str] = []
    fence: tuple[str, int] | None = None
    for line in lines:
        m = FENCE_RE.match(line)
        if fence is None:
            if m and not (m.group(2)[0] == "`" and "`" in m.group(3)):
                fence = (m.group(2)[0], len(m.group(2)))
                out.append("")
            else:
                out.append(line)
        else:
            if m and m.group(2)[0] == fence[0] and len(m.group(2)) >= fence[1] and not m.group(3).strip():
                fence = None
            out.append("")
    return out


def parse_destination(text: str, pos: int) -> tuple[str | None, int]:
    """Parse the inside of `](`...`)`. Returns (destination or None, next index).

    None means unparseable. An empty destination returns "".
    """
    n = len(text)
    while pos < n and text[pos] in " \t\n":
        pos += 1
    if pos >= n:
        return None, pos
    if text[pos] == "<":
        end = pos + 1
        while end < n and text[end] not in ">\n<":
            end += 1
        if end >= n or text[end] != ">":
            return None, end
        dest, pos = text[pos + 1:end], end + 1
    else:
        depth, end = 0, pos
        while end < n and text[end] not in " \t\n":
            if text[end] == "(":
                depth += 1
            elif text[end] == ")":
                if depth == 0:
                    break
                depth -= 1
            end += 1
        dest, pos = text[pos:end], end
    while pos < n and text[pos] in " \t\n":
        pos += 1
    if pos < n and text[pos] in "\"'(":
        close = ")" if text[pos] == "(" else text[pos]
        end = pos + 1
        while end < n and text[end] != close:
            end += 2 if text[end] == "\\" else 1
        if end >= n:
            return None, end
        pos = end + 1
        while pos < n and text[pos] in " \t\n":
            pos += 1
    if pos >= n or text[pos] != ")":
        return None, pos
    return dest, pos + 1


def check_links(path: str, text: str, paths: set[str]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    skill_dir = "/".join(path.split("/")[:2])
    visible = "\n".join(blank_fenced_lines(text.replace("\r\n", "\n").split("\n")))
    visible = CODE_SPAN_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), visible)
    start = 0
    while True:
        idx = visible.find("](", start)
        if idx < 0:
            break
        lineno = visible.count("\n", 0, idx) + 1
        target, end = parse_destination(visible, idx + 2)
        start = max(end, idx + 2)
        if target is None:
            out.append(("link-unparseable", lineno))
            continue
        if not target or target.startswith("#") or SCHEME_RE.match(target):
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


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate key")
    return dict(pairs)


def _reject_constant(name: str) -> None:
    raise ValueError(name)


def is_str_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def author_ok(value: object) -> bool:
    return isinstance(value, str) or (
        isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    )


def check_marketplace(path: str, doc: dict, report) -> None:
    plugins = doc.get("plugins", [])
    bad_keys = any(k not in MARKET_KEYS for k in doc)
    if not isinstance(plugins, list):
        bad_keys = True
        plugins = []
    for entry in plugins:
        if not isinstance(entry, dict) or any(k not in ENTRY_KEYS for k in entry):
            bad_keys = True
    if bad_keys:
        report("manifest-key-not-allowed", path)
    if any(k in doc and not isinstance(doc[k], str) for k in ("name", "description")) or (
        "owner" in doc and not author_ok(doc["owner"])
    ):
        report("manifest-value-invalid", path)
    for entry in plugins:
        if not isinstance(entry, dict):
            continue
        if not isinstance(entry.get("name"), str) or any(
            k in entry and not isinstance(entry[k], str) for k in ENTRY_STRING_KEYS
        ) or ("author" in entry and not author_ok(entry["author"])) or (
            "keywords" in entry and not is_str_list(entry["keywords"])
        ):
            report("manifest-value-invalid", path)
        if entry.get("source") not in ("./", "."):
            report("marketplace-source-invalid", path)


def check_manifests(root: str, entries: list[tuple[str, str, str]], report) -> None:
    docs: dict[str, dict] = {}
    for mode, sha, path in entries:
        if path not in MANIFESTS:
            continue
        if mode != "100644":
            report("manifest-not-regular", path)
            continue
        try:
            doc = json.loads(
                git(root, "cat-file", "blob", sha).decode("utf-8"),
                object_pairs_hook=_no_duplicates, parse_constant=_reject_constant,
            )
        except (ValueError, UnicodeDecodeError):
            report("manifest-unparseable", path)
            continue
        if not isinstance(doc, dict):
            report("manifest-unparseable", path)
            continue
        docs[path] = doc
        if path.endswith("marketplace.json"):
            check_marketplace(path, doc, report)
            continue
        if any(k not in PLUGIN_KEYS for k in doc):
            report("manifest-key-not-allowed", path)
        if any(k in doc and not isinstance(doc[k], str) for k in STRING_PLUGIN_KEYS) or (
            "author" in doc and not author_ok(doc["author"])
        ) or ("keywords" in doc and not is_str_list(doc["keywords"])):
            report("manifest-value-invalid", path)
    plugin_docs = [docs[p] for p in ("plugin.json", ".claude-plugin/plugin.json") if p in docs]
    if len(plugin_docs) == 2:
        for key in MANIFEST_SHARED:
            if key in plugin_docs[0] and key in plugin_docs[1] and plugin_docs[0][key] != plugin_docs[1][key]:
                report("manifest-disagree", ".claude-plugin/plugin.json")
    market = docs.get(".claude-plugin/marketplace.json")
    names = {d["name"] for d in plugin_docs if isinstance(d.get("name"), str)}
    if market is not None and names and isinstance(market.get("plugins"), list):
        for entry in market["plugins"]:
            if isinstance(entry, dict) and entry.get("name") not in names:
                report("marketplace-name-mismatch", ".claude-plugin/marketplace.json")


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

    folded: dict[str, set[str]] = {}
    for mode, sha, path in entries:
        folded.setdefault(path.casefold(), set()).add(path)
        parts = path.split("/")
        if mode == "120000":
            report("symlink-tracked", path)
        elif mode == "160000":
            report("gitlink-tracked", path)
        if len(parts) == 1:
            if parts[0] not in ROOT_FILES:
                report("root-entry-not-allowed", path)
        elif parts[0] not in ROOT_DIRS:
            report("root-entry-not-allowed", path)
        elif parts[0] == ".claude-plugin" and path not in PLUGIN_DIR_FILES:
            report("plugin-dir-entry-not-allowed", path)
        if any(c in HOST_DIRS for c in parts[:-1]) or (len(parts) == 1 and parts[0] in HOST_DIRS):
            report("host-dir-tracked", path)
        if parts[-1].lower() == "skill.md" and not SKILL_PATH_RE.match(path):
            report("skill-md-outside-skills", path)
        if parts[0] != "skills" or mode in ("120000", "160000"):
            continue
        if len(parts) == 2:
            report("skills-stray-file", path)
            continue
        if not path.endswith(".md"):
            continue
        blob = git(root, "cat-file", "blob", sha)
        try:
            text = blob.decode("utf-8")
        except UnicodeDecodeError:
            report("skill-md-not-utf8", path)
            continue
        sep = LINE_SEP_RE.search(text)
        if sep:
            report("line-separator-unsupported", path, text.count("\n", 0, sep.start()) + 1)
            continue
        if SKILL_PATH_RE.match(path):
            for rule, line in check_skill_md(text, parts[1]):
                report(rule, path, line)
        for rule, line in check_links(path, text, paths):
            report(rule, path, line)
    for variants in folded.values():
        if len(variants) > 1:
            for variant in sorted(variants):
                report("path-case-collision", variant)
    check_manifests(root, entries, report)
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
