#!/usr/bin/env python3
"""Fail when tracked content must not reach a public repository.

Scans every path and every blob in the git index (not the working tree) for
private tracker keys or URLs, an internal organization name, absolute home
paths and private-key blocks. It fails closed: git or read errors exit 2
instead of passing, gitlinks (submodules) are findings because their content
is not scanned, and symlink targets are scanned as blob content.

Findings name the rule and location only; matched content is never printed.
A path finding must print the path because the path is the location.

Usage: check_hygiene.py [repo-root]
Exit:  0 clean, 1 findings, 2 usage or environment error.

Limits (documented, not hidden):
- UTF-8, NUL-stripped and BOM-marked UTF-16 text are scanned; other encodings
  and compressed or encrypted blobs are not. Git LFS paths are scanned as
  their pointer text, not the real content.
- The whole repository containing the given root is scanned, not a subtree.
- This is a backstop against accidental leaks. A pull request can edit this
  script or its workflow, so branch protection and review are the control
  that makes it binding; neither can be enforced by this script itself.
- Printed paths have rule matches replaced by a placeholder so a leaked key
  in a file name is not copied into CI logs.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

# Bracket and class tricks keep this file from matching its own rules.
RULES: tuple[tuple[str, str], ...] = (
    ("private-tracker-key", r"(?:HORO|HVDL|AAASM|FORNX)-[0-9]+"),
    ("private-org-name", r"hor[o]nom"),
    ("private-tracker-url", r"atlassian[.]net"),
    ("absolute-home-path", r"/(?:Users|home)/[A-Za-z0-9._-]+"),
    ("private-key-block", r"-----BEGIN[A-Z\s]*PRIVATE KEY-----"),
)
COMPILED = tuple((name, re.compile(rx, re.IGNORECASE)) for name, rx in RULES)
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+\[\]-]+\Z")
# Variables that redirect git to a different repository or index.
REPO_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE",
)
UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")


class EnvError(Exception):
    """The scan could not be completed; never convert this into a pass."""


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
    for _, rx in COMPILED:
        path = rx.sub("[REDACTED]", path)
    return path if SAFE_PATH.match(path) else json.dumps(path)


def text_variants(data: bytes) -> list[str]:
    variants = [data.decode("utf-8", "replace")]
    if b"\x00" in data:
        variants.append(data.replace(b"\x00", b"").decode("utf-8", "replace"))
    if data.startswith(UTF16_BOMS):
        variants.append(data.decode("utf-16", "replace"))
    return variants


def scan_text(text: str) -> set[tuple[str, int]]:
    found: set[tuple[str, int]] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        for name, rx in COMPILED:
            if rx.search(line):
                found.add((name, lineno))
    return found


def scan(root: str) -> tuple[list[str], int]:
    if git(root, "rev-parse", "--is-inside-work-tree").strip() != b"true":
        raise EnvError("not inside a git work tree")
    top = git(root, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    root = top or root
    listing = git(root, "ls-files", "-s", "-z")
    findings: list[str] = []
    count = 0
    for entry in filter(None, listing.split(b"\x00")):
        meta, _, raw_path = entry.partition(b"\t")
        mode, sha = meta.split()[0].decode(), meta.split()[1].decode()
        path = raw_path.decode("utf-8", "replace")
        count += 1
        for name, rx in COMPILED:
            if rx.search(path):
                findings.append(f"hygiene: {name} in path {show(path)}")
        if mode == "160000":
            findings.append(f"hygiene: gitlink-not-scanned at {show(path)}")
            continue
        blob = git(root, "cat-file", "blob", sha)
        hits: set[tuple[str, int]] = set()
        for variant in text_variants(blob):
            hits |= scan_text(variant)
        for name, lineno in sorted(hits, key=lambda h: (h[1], h[0])):
            findings.append(f"hygiene: {name} at {show(path)}:{lineno}")
    return findings, count


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print("usage: check_hygiene.py [repo-root]", file=sys.stderr)
        return 2
    root = argv[1] if len(argv) == 2 else "."
    try:
        findings, count = scan(root)
    except EnvError as exc:
        print(f"hygiene: ERROR {exc}", file=sys.stderr)
        return 2
    except MemoryError:
        print("hygiene: ERROR blob too large to scan in memory", file=sys.stderr)
        return 2
    for line in findings:
        print(line)
    if findings:
        print(f"hygiene: FAIL ({len(findings)} findings, {count} entries)", file=sys.stderr)
        return 1
    print(f"hygiene: PASS ({count} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
