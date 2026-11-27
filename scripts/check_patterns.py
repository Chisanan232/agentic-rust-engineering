#!/usr/bin/env python3
"""Validate decision-pattern files against docs/adr/0004. Fails closed.

Patterns live at `skills/<skill>/references/patterns/<id>.md`; other reference
files are free-form. Reads the git index, not the working tree. Findings name
the rule and location only; file content is never printed.

Usage: check_patterns.py [repo-root]
Exit:  0 clean, 1 findings, 2 usage or environment error.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

PATTERN_RE = re.compile(r"skills/([^/]+)/references/patterns/([^/]+)\Z")
KEBAB_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
KEY_RE = re.compile(r"([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?\Z")
REQUIRED_KEYS = ("id", "version", "constraint", "applies-to")
CONSTRAINTS = {"invariant", "approval-gated", "default"}
SECTIONS = (
    "Principle", "Rationale", "Applies when", "Preconditions", "Exceptions",
    "Alternatives", "Trade-offs", "Required evidence", "Verification",
    "Escalation", "References",
)
OUTCOMES = {"ADOPT", "REJECT", "NOT_APPLICABLE"}
REASON_CODES = {"insufficient_evidence", "conflicting_policy", "missing_tool", "unsafe_scope"}
STATES = {"PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR"}
EVIDENCE_KINDS = {"observed", "inferred", "user_reported"}
LINE_CAP = 60
EXCEPTION_RE = re.compile(r"- WHEN (.+) THEN (ADOPT|REJECT|NOT_APPLICABLE|BLOCKED(?:\(([a-z_]+)\))?): (.+)\Z")
EVIDENCE_RE = re.compile(r"- \[([a-z_]+)\] (.+?)(?: \{fields: ([a-z][a-z0-9_]*(?:, [a-z][a-z0-9_]*)*)\})?\Z")
VERIFY_RE = re.compile(r"- (.+) -> ([A-Z_]+)\Z")
REFERENCE_RE = re.compile(r"- https?://\S+ \((?:retrieved )?(?:\d{4}-\d{2}-\d{2}|v?\d[\w.\-]*)\)\Z")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+-]+\Z")
TOKEN_RE = re.compile(r"\s*(\(|\)|tool or parser error|and\b|or\b|[a-z][a-z0-9_]*|!=|>=|<=|=|>|<|\d+)")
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


def parse_condition(text: str) -> tuple[set[str], str | None]:
    """Return (fields used, error rule or None) for a verification condition."""
    if text == "otherwise":
        return set(), None
    tokens: list[str] = []
    pos = 0
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m:
            return set(), "verification-condition-invalid"
        tokens.append(m.group(1))
        pos = m.end()
    fields: set[str] = set()
    state = {"i": 0, "error": None}

    def peek() -> str | None:
        return tokens[state["i"]] if state["i"] < len(tokens) else None

    def take() -> str | None:
        tok = peek()
        state["i"] += 1
        return tok

    def fail(rule: str) -> None:
        if state["error"] is None:
            state["error"] = rule

    def atom() -> None:
        tok = take()
        if tok == "(":
            expr()
            if take() != ")":
                fail("verification-condition-invalid")
        elif tok == "tool or parser error":
            return
        elif tok and re.fullmatch(r"[a-z][a-z0-9_]*", tok) and tok not in ("and", "or", "otherwise"):
            fields.add(tok)
            op, num = take(), take()
            if op not in ("=", "!=", ">", "<", ">=", "<=") or not (num and num.isdigit()):
                fail("verification-condition-invalid")
        else:
            fail("verification-condition-invalid")

    def expr() -> None:
        atom()
        ops = set()
        while peek() in ("and", "or"):
            ops.add(take())
            atom()
        if len(ops) > 1:
            fail("verification-condition-ambiguous")

    expr()
    if state["i"] != len(tokens):
        fail("verification-condition-invalid")
    return fields, state["error"]


def split_sections(lines: list[str], start: int) -> tuple[list[tuple[str, int, list[tuple[int, str]]]], list[tuple[str, int]]]:
    sections: list[tuple[str, int, list[tuple[int, str]]]] = []
    problems: list[tuple[str, int]] = []
    in_fence = False
    for i in range(start, len(lines)):
        line = lines[i]
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.startswith("## "):
            sections.append((line[3:].strip(), i + 1, []))
        elif sections and line.strip():
            sections[-1][2].append((i + 1, line.rstrip()))
    return sections, problems


def check_pattern(path: str, text: str, skill_md: str | None) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if len(lines) > LINE_CAP:
        out.append(("file-over-line-cap", LINE_CAP + 1))
    if not path.endswith(".md"):
        out.append(("pattern-file-not-markdown", 0))
        return out
    if not lines or lines[0] != "---":
        return out + [("frontmatter-missing", 1)]
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
    if end is None:
        return out + [("frontmatter-unterminated", 1)]
    data: dict[str, tuple[str, int]] = {}
    for i in range(1, end):
        line, lineno = lines[i], i + 1
        if not line.strip():
            continue
        m = KEY_RE.match(line)
        if not m or line.startswith(" "):
            out.append(("frontmatter-unsupported-syntax", lineno))
            continue
        key, value = m.group(1), (m.group(2) or "").strip()
        if key in data:
            out.append(("frontmatter-duplicate-key", lineno))
        if "\\" in value or value.startswith(("|", ">", "[", "{", "&", "*", "!", "'")):
            out.append(("frontmatter-unsupported-syntax", lineno))
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        data[key] = (value, lineno)
    for key, (_, lineno) in data.items():
        if key not in REQUIRED_KEYS:
            out.append(("frontmatter-key-not-allowed", lineno))
    for key in REQUIRED_KEYS:
        if key not in data:
            out.append(("frontmatter-key-missing", 1))
    stem = path.rsplit("/", 1)[-1][:-3]
    if "id" in data:
        pid, lineno = data["id"]
        if not KEBAB_RE.match(pid):
            out.append(("id-invalid", lineno))
        elif pid != stem:
            out.append(("id-mismatch", lineno))
    if "version" in data:
        raw = lines[data["version"][1] - 1]
        if not re.fullmatch(r'version: "[1-9][0-9]*"', raw):
            out.append(("version-invalid", data["version"][1]))
    if "constraint" in data and data["constraint"][0] not in CONSTRAINTS:
        out.append(("constraint-invalid", data["constraint"][1]))
    if "applies-to" in data and not KEBAB_RE.match(data["applies-to"][0]):
        out.append(("applies-to-invalid", data["applies-to"][1]))

    sections, _ = split_sections(lines, end + 1)
    names = [s[0] for s in sections]
    for name, lineno, _ in sections:
        if name not in SECTIONS:
            out.append(("section-unknown", lineno))
    for name in SECTIONS:
        if name not in names:
            out.append(("section-missing", 1))
    known = [n for n in names if n in SECTIONS]
    if len(set(known)) != len(known):
        out.append(("section-duplicate", 1))
    elif known != [s for s in SECTIONS if s in known]:
        out.append(("section-order", 1))
    body = {name: (lineno, items) for name, lineno, items in sections if name in SECTIONS}
    for name, (lineno, items) in body.items():
        if not items:
            out.append(("section-empty", lineno))

    declared: set[str] = set()
    for lineno, line in body.get("Required evidence", (0, []))[1]:
        m = EVIDENCE_RE.match(line)
        if not m:
            out.append(("evidence-malformed", lineno))
        elif m.group(1) not in EVIDENCE_KINDS:
            out.append(("evidence-kind-invalid", lineno))
        elif m.group(3):
            declared |= set(m.group(3).split(", "))
    for lineno, line in body.get("Exceptions", (0, []))[1]:
        m = EXCEPTION_RE.match(line)
        if not m:
            out.append(("exception-malformed", lineno))
        elif m.group(2).startswith("BLOCKED"):
            if m.group(3) is None:
                out.append(("exception-blocked-needs-code", lineno))
            elif m.group(3) not in REASON_CODES:
                out.append(("reason-code-unknown", lineno))
    for lineno, line in body.get("References", (0, []))[1]:
        if not REFERENCE_RE.match(line):
            out.append(("reference-malformed", lineno))
    verify = body.get("Verification", (0, []))[1]
    for idx, (lineno, line) in enumerate(verify):
        m = VERIFY_RE.match(line)
        if not m:
            out.append(("verification-malformed", lineno))
            continue
        if m.group(2) not in STATES:
            out.append(("verification-state-unknown", lineno))
        if m.group(1) == "otherwise" and idx != len(verify) - 1:
            out.append(("verification-otherwise-not-last", lineno))
        fields, err = parse_condition(m.group(1))
        if err:
            out.append((err, lineno))
        for field in sorted(fields - declared):
            out.append(("verification-field-undeclared", lineno))
            break
    if verify:
        last = VERIFY_RE.match(verify[-1][1])
        if not last or last.group(1) != "otherwise" or last.group(2) != "NOT_VERIFIED":
            out.append(("verification-not-total", verify[-1][0]))
    pid = data.get("id", ("", 0))[0]
    if skill_md is not None and pid and f"references/patterns/{pid}.md" not in skill_md:
        out.append(("pattern-not-routed", 1))
    if skill_md is None:
        out.append(("pattern-not-routed", 1))
    return out


def scan(root: str) -> tuple[list[str], int]:
    if git(root, "rev-parse", "--is-inside-work-tree").strip() != b"true":
        raise EnvError("not inside a git work tree")
    top = git(root, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    root = top or root
    entries: dict[str, tuple[str, str]] = {}
    for raw in filter(None, git(root, "ls-files", "-s", "-z").split(b"\x00")):
        meta, _, raw_path = raw.partition(b"\t")
        parts = meta.split()
        entries[raw_path.decode("utf-8", "replace")] = (parts[0].decode(), parts[1].decode())
    findings: list[str] = []
    count = 0
    for path in sorted(entries):
        m = PATTERN_RE.match(path)
        if not m:
            continue
        count += 1
        mode, sha = entries[path]
        if mode != "100644":
            findings.append(f"patterns: pattern-not-regular-file at {show(path)}")
            continue
        skill_path = f"skills/{m.group(1)}/SKILL.md"
        skill_md = None
        if skill_path in entries and entries[skill_path][0] == "100644":
            skill_md = git(root, "cat-file", "blob", entries[skill_path][1]).decode("utf-8", "replace")
        text = git(root, "cat-file", "blob", sha).decode("utf-8", "replace")
        for rule, line in check_pattern(path, text, skill_md):
            loc = f"{show(path)}:{line}" if line else show(path)
            findings.append(f"patterns: {rule} at {loc}")
    return findings, count


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print("usage: check_patterns.py [repo-root]", file=sys.stderr)
        return 2
    root = argv[1] if len(argv) == 2 else "."
    try:
        findings, count = scan(root)
    except EnvError as exc:
        print(f"patterns: ERROR {exc}", file=sys.stderr)
        return 2
    except MemoryError:
        print("patterns: ERROR blob too large to check in memory", file=sys.stderr)
        return 2
    for line in findings:
        print(line)
    if findings:
        print(f"patterns: FAIL ({len(findings)} findings, {count} patterns)", file=sys.stderr)
        return 1
    print(f"patterns: PASS ({count} patterns)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
