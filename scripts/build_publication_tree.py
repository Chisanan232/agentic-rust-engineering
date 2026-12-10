#!/usr/bin/env python3
"""Export a publishable copy of one commit into a new, empty directory.

Used to prepare a fresh public repository without touching the existing one:
the source repository is only read (`git rev-parse`, `ls-tree`, `cat-file`);
nothing is committed, tagged, pushed, rewritten or published, and no git
history is exported. The output is a plain directory tree, not a repository.

Steps, in order, each failing closed:
1. Resolve the commit and list its tracked files (a tree, not the work tree, so
   uncommitted and untracked files can never leak in).
2. Drop the paths in EXCLUDED_PATHS (files that name private accounts or belong
   to the old repository's hosting setup, see docs/publication-tree.md).
   Symlinks and gitlinks are refused rather than copied.
3. Write the remaining blobs into OUTPUT, which must be absent or empty and
   outside the source repository.
4. Verify the output: the hygiene rules of the exported tree plus publication
   markers (private agent-session URLs and trailers, names of operator-only
   helper tools, secret-shaped strings), and the LICENSE / NOTICE / community-file gates of the
   exported release_readiness.py.
5. Print a manifest: source commit, tree id, file count, one sha256 line per
   file and a digest of those lines. Same commit and same script give the same
   manifest.

Usage: build_publication_tree.py --commit REV --output DIR [--repo DIR] [--json]
Exit:  0 exported and verified, 1 verification findings (output is left in place
       for inspection and must not be published), 2 usage or environment error.

Limits: the verification is a backstop, not a legal or privacy review. It does
not scan git history (there is none in the output), non-UTF-8 or compressed
blobs, or text that merely paraphrases private information. The exported
`scripts/check_hygiene.py` and `scripts/release_readiness.py` are imported from
the output, so the exported commit's own rules are the ones applied; run the
full checkers inside the new repository after `git init` as well.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys

# Paths (exact, relative to the repository root) that are never exported.
EXCLUDED_PATHS: tuple[str, ...] = (
    # Names the old repository's owner account; the new repository needs its own.
    ".github/CODEOWNERS",
)

# Reviewed synthetic fixtures that deliberately hold secret-shaped strings (they test
# redaction). Exempt from the secret-shape rules only, and only while the file's sha256
# is exactly the reviewed one, so any edit fails closed again. A dedicated scanner on
# the new repository may still flag them; see docs/publication-tree.md.
REVIEWED_SYNTHETIC_SECRET_SHAPES: dict[str, str] = {
    "scripts/tests/fixtures/cargo_diagnostics/secret-in-message.jsonl":
        "68b02624f167b223089263ea701c6b7a21c6a0de2be3dd06276d38dace38d91c",
}

# Brackets keep this file from matching its own rules.
PUBLICATION_RULES: tuple[tuple[str, str], ...] = (
    ("agent-session-url", r"claude[.]ai/code"),
    ("agent-session-trailer", r"Claude-Session\s*:"),
    # Scripts of another checkout that the exported docs must not name; the
    # generic queue-wrapper options of the harness are product behaviour, not leaks.
    ("operator-helper-name", r"memory-admissi[o]n|classify-ste[p]"),
    # Secret shapes. Every pattern is a literal prefix plus one flat character-class
    # run (no nested or overlapping quantifiers), so matching is linear in line length.
    # A finding names the rule and location only, never the matched text.
    ("secret-shape-github-token", r"(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pa[t]_[A-Za-z0-9_]{22,})"),
    ("secret-shape-anthropic-key", r"s[k]-ant-[A-Za-z0-9_-]{20,}"),
    ("secret-shape-api-key", r"(?<![A-Za-z0-9_-])s[k]-[A-Za-z0-9]{32,}"),
    ("secret-shape-aws-key-id", r"(?<![A-Za-z0-9])AKI[A][0-9A-Z]{16}(?![A-Za-z0-9])"),
    ("secret-shape-slack-token", r"xo[x][baprs]-[A-Za-z0-9-]{10,}"),
    ("secret-shape-google-key", r"AIz[a][0-9A-Za-z_-]{35}"),
    ("secret-shape-private-key-block", r"-----BEGIN[A-Z ]{0,30}PRIVATE KEY-----"),
    ("secret-shape-bearer", r"Beare[r]\s+[A-Za-z0-9._~+/=-]{24,}"),
    ("secret-shape-assigned-literal",
     r"(?:passwor[d]|passwd|token|secret|api[_-]?key)[\"']?\s{0,5}[:=]\s{0,5}[\"'][^\s\"']{16,}[\"']"),
)

REPO_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE",
)
COMMIT_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._/~^@{}-]{0,200}\Z")
HEX40_RE = re.compile(r"[0-9a-f]{40}\Z")


class EnvError(Exception):
    """Usage or environment problem; never converted into a pass."""


def git(repo: str, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if k not in REPO_ENV}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        proc = subprocess.run(
            ["git", "--no-replace-objects", "-C", repo, *args],
            capture_output=True, check=False, env=env,
        )
    except OSError as exc:
        raise EnvError(f"cannot run git: {exc.strerror}") from exc
    if proc.returncode != 0:
        raise EnvError(f"git {args[0]} failed with exit {proc.returncode}")
    return proc.stdout


def resolve_commit(repo: str, rev: str) -> tuple[str, str]:
    if not COMMIT_RE.match(rev) or rev.startswith("-"):
        raise EnvError("--commit must be a revision name or sha")
    sha = git(repo, "rev-parse", "--verify", "--end-of-options", rev + "^{commit}").decode().strip()
    if not HEX40_RE.match(sha):
        raise EnvError("commit did not resolve to a 40-character sha")
    tree = git(repo, "rev-parse", "--verify", sha + "^{tree}").decode().strip()
    return sha, tree


def list_files(repo: str, sha: str) -> list[tuple[str, str, str]]:
    """Return sorted (mode, blob sha, path) for every exported file of the commit."""
    out = git(repo, "ls-tree", "-r", "-z", "--full-tree", sha)
    files: list[tuple[str, str, str]] = []
    for entry in filter(None, out.split(b"\x00")):
        meta, _, raw = entry.partition(b"\t")
        mode, kind, blob = meta.decode().split()
        path = raw.decode("utf-8", "strict")
        parts = path.split("/")
        if path.startswith("/") or any(p in ("", ".", "..", ".git") for p in parts):
            raise EnvError("unsafe path in the commit tree")
        if mode in ("120000", "160000") or kind != "blob":
            raise EnvError(f"refusing symlink or gitlink at {path!r}")
        if path in EXCLUDED_PATHS:
            continue
        files.append((mode, blob, path))
    files.sort(key=lambda f: f[2])
    return files


def check_output_dir(repo: str, output: str) -> str:
    out = os.path.realpath(output)
    top = os.path.realpath(git(repo, "rev-parse", "--show-toplevel").decode().strip())
    common = os.path.realpath(os.path.join(
        top, git(repo, "rev-parse", "--git-common-dir").decode().strip()))
    for guard in (top, os.path.dirname(common)):
        if out == guard or out.startswith(guard + os.sep) or guard.startswith(out + os.sep):
            raise EnvError("output directory must be outside the source repository")
    if os.path.lexists(out):
        if os.path.islink(output) or not os.path.isdir(out):
            raise EnvError("output exists and is not a plain directory")
        if os.listdir(out):
            raise EnvError("output directory is not empty")
    elif not os.path.isdir(os.path.dirname(out)):
        raise EnvError("parent of the output directory does not exist")
    return out


def write_tree(repo: str, out: str, files: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Write blobs and return (sha256, mode, path) rows in path order."""
    os.makedirs(out, exist_ok=True)
    rows: list[tuple[str, str, str]] = []
    for mode, blob, path in files:
        data = git(repo, "cat-file", "blob", blob)
        dest = os.path.join(out, *path.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "xb") as handle:
            handle.write(data)
        os.chmod(dest, 0o755 if mode == "100755" else 0o644)
        rows.append((hashlib.sha256(data).hexdigest(), mode, path))
    return rows


def load_module(out: str, rel: str, name: str):
    sys.dont_write_bytecode = True  # importing must not add files to the output
    path = os.path.join(out, rel)
    if not os.path.isfile(path):
        raise EnvError(f"exported tree has no {rel}")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify(out: str, rows: list[tuple[str, str, str]]) -> list[str]:
    findings: list[str] = []
    hygiene = load_module(out, "scripts/check_hygiene.py", "exported_check_hygiene")
    readiness = load_module(out, "scripts/release_readiness.py", "exported_release_readiness")
    extra = tuple((n, re.compile(rx, re.IGNORECASE)) for n, rx in PUBLICATION_RULES)
    for digest, _mode, path in rows:
        with open(os.path.join(out, *path.split("/")), "rb") as handle:
            data = handle.read()
        if hashlib.sha256(data).hexdigest() != digest:
            findings.append(f"verify: hash mismatch at {hygiene.show(path)}")
        for name, rx in (*hygiene.COMPILED, *extra):
            if rx.search(path):
                findings.append(f"verify: {name} in path {hygiene.show(path)}")
        hits: set[tuple[str, int]] = set()
        for variant in hygiene.text_variants(data):
            hits |= hygiene.scan_text(variant)
            for lineno, line in enumerate(variant.splitlines(), start=1):
                hits |= {(n, lineno) for n, rx in extra if rx.search(line)}
        if REVIEWED_SYNTHETIC_SECRET_SHAPES.get(path) == digest:
            hits = {h for h in hits if not h[0].startswith("secret-shape-")}
        for name, lineno in sorted(hits, key=lambda h: (h[1], h[0])):
            findings.append(f"verify: {name} at {hygiene.show(path)}:{lineno}")
    actual = sorted(
        os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/")
        for d, _dirs, names in os.walk(out) for f in names)
    if actual != [p for _d, _m, p in rows]:
        findings.append("verify: output file set differs from the manifest")
    for gate in (readiness.gate_license(out), readiness.gate_notice(out),
                 readiness.gate_community_files(out)):
        if gate["status"] != "PASS":
            findings.append(f"verify: gate {gate['gate']} {gate['status']}: {gate['detail']}")
    return findings


def manifest_text(sha: str, tree: str, rows: list[tuple[str, str, str]]) -> tuple[str, str]:
    lines = [f"{digest}  {mode}  {path}" for digest, mode, path in rows]
    body = "\n".join(lines) + "\n"
    return body, hashlib.sha256(body.encode()).hexdigest()


def parse_args(argv: list[str]) -> tuple[str, str, str, bool]:
    commit = output = None
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    as_json = False
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--json":
            as_json = True
        elif arg in ("--commit", "--output", "--repo") and args:
            value = args.pop(0)
            if arg == "--commit":
                commit = value
            elif arg == "--output":
                output = value
            else:
                repo = value
        else:
            raise EnvError("usage: build_publication_tree.py --commit REV --output DIR [--repo DIR] [--json]")
    if not commit or not output:
        raise EnvError("usage: build_publication_tree.py --commit REV --output DIR [--repo DIR] [--json]")
    return commit, output, repo, as_json


def main(argv: list[str]) -> int:
    try:
        commit, output, repo, as_json = parse_args(argv[1:])
        sha, tree = resolve_commit(repo, commit)
        files = list_files(repo, sha)
        out = check_output_dir(repo, output)
        rows = write_tree(repo, out, files)
        findings = verify(out, rows)
    except (EnvError, UnicodeDecodeError, OSError, SyntaxError, ImportError) as exc:
        print(f"build_publication_tree: ERROR {exc}", file=sys.stderr)
        return 2
    body, digest = manifest_text(sha, tree, rows)
    for line in findings:
        print(line, file=sys.stderr)
    if as_json:
        print(json.dumps({
            "format_version": 1, "source_commit": sha, "source_tree": tree,
            "file_count": len(rows), "manifest_sha256": digest,
            "files": [{"sha256": d, "mode": m, "path": p} for d, m, p in rows],
            "findings": findings, "excluded": list(EXCLUDED_PATHS),
            "reviewed_secret_shape_exceptions": sorted(REVIEWED_SYNTHETIC_SECRET_SHAPES),
        }, indent=2))
    else:
        print(f"source_commit: {sha}")
        print(f"source_tree: {tree}")
        print(f"file_count: {len(rows)}")
        print(f"excluded: {', '.join(EXCLUDED_PATHS)}")
        print(f"reviewed_secret_shape_exceptions: {', '.join(sorted(REVIEWED_SYNTHETIC_SECRET_SHAPES))}")
        print(f"manifest_sha256: {digest}")
        print(body, end="")
    if findings:
        print(f"build_publication_tree: FAIL ({len(findings)} findings); do not publish this output", file=sys.stderr)
        return 1
    print("build_publication_tree: PASS (no git, tag, push or visibility change was made)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
