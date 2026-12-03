#!/usr/bin/env python3
"""Report which release gates this repository can verify about itself.

A gate is PASS, FAIL, BLOCKED or NOT_RUN. The overall result is
READY_FOR_RELEASE only when every gate is PASS; any other result is NOT_READY.
Gates:
  license, notice, community-files, changelog, checker-<name> (hygiene, skills,
  patterns, schemas, policy, evaluation-static), acceptance-report,
  history-audit, adrs.

FAIL means a check ran and found a defect or a required file is missing.
BLOCKED means the repository states that the work is not finished or needs an
owner decision (an unverified acceptance row, a draft ADR). NOT_RUN means a
check could not be started. This script never decides to release: it never
creates a tag, never pushes, never publishes and never changes visibility, and
it performs no network access. Its only side effect is running the
repository's own checkers as child processes with fixed arguments, no shell, a
minimal environment and a time limit.

Usage: release_readiness.py [--root DIR] [--version X.Y.Z] [--json]
  --root     repository root (default: the root containing this script)
  --version  version whose changelog entry is required (default: 0.1.0)
  --json     print the report as JSON instead of text
Exit:  0 every gate PASS, 1 any other result, 2 usage or internal error.

What it does NOT prove: that the checkers are sufficient, that the license text
is legally valid for the owner's purpose, that hosted CI passed, that real-agent
evidence exists, or that publication is approved. Those need a person.
By-hand fallback: run each checker listed under scripts/ and evaluation/runner,
read the acceptance report verdict and its rows, and read each ADR status line.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys

DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_VERSION = "0.1.0"
MAX_FILE_BYTES = 2_000_000
CHECKER_TIMEOUT_SECONDS = 300
MAX_DETAIL = 160
STATUSES = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")

# Fixed argv for each checker, relative to the repository root.
CHECKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("hygiene", ("scripts/check_hygiene.py",)),
    ("skills", ("scripts/check_skills.py",)),
    ("patterns", ("scripts/check_patterns.py",)),
    ("schemas", ("scripts/check_schemas.py",)),
    ("policy", ("scripts/check_policy.py",)),
    ("evaluation-static", ("evaluation/runner/are_eval.py", "static")),
)
LICENSE_MARKERS = (
    "Apache License",
    "Version 2.0, January 2004",
    "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION",
    "END OF TERMS AND CONDITIONS",
)
COMMUNITY_FILES = ("README.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md")
ACCEPTANCE_REPORT = "docs/evaluation/acceptance-report.md"
HISTORY_AUDIT = "docs/history-audit.md"
ADR_DIR = "docs/adr"

VERSION_RE = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?\Z")
# Any of these anywhere in an acceptance row, or in the verdict line, blocks.
UNFINISHED_RE = re.compile(r"NOT_RUN|NOT_VERIFIED|DEFERRED|BLOCKED|PARTIAL|FAIL|UNKNOWN|TODO|planned", re.IGNORECASE)
NEGATED_READY_RE = re.compile(r"\bnot[ _-]+(?:release[ -]+)?ready\b|\bunready\b", re.IGNORECASE)
READY_RE = re.compile(r"READY_FOR_RELEASE|\brelease[- ]ready\b", re.IGNORECASE)
ADR_STATUS_RE = re.compile(r"Status:\s*(\S+)", re.IGNORECASE)


class EnvError(Exception):
    """The check could not run to completion; never convert this into a pass."""


def result(gate: str, status: str, detail: str) -> dict[str, str]:
    if status not in STATUSES:
        raise EnvError(f"unknown status {status}")
    return {"gate": gate, "status": status, "detail": detail[:MAX_DETAIL]}


def read_text(root: str, rel: str) -> str | None:
    """Return the file's text, or None if it is absent, a symlink or not a regular file."""
    path = os.path.join(root, rel)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise EnvError(f"cannot stat {rel}: {exc.strerror}") from exc
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    if info.st_size > MAX_FILE_BYTES:
        raise EnvError(f"{rel} exceeds {MAX_FILE_BYTES} bytes")
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "replace")
    except OSError as exc:
        raise EnvError(f"cannot read {rel}: {exc.strerror}") from exc


def gate_license(root: str) -> dict[str, str]:
    text = read_text(root, "LICENSE")
    if text is None:
        return result("license", "FAIL", "LICENSE is missing")
    missing = [m for m in LICENSE_MARKERS if m not in text]
    if missing:
        return result("license", "FAIL", f"LICENSE lacks {len(missing)} Apache-2.0 marker(s)")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return result("license", "PASS", f"Apache-2.0 markers present (sha256 prefix {digest})")


def gate_notice(root: str) -> dict[str, str]:
    text = read_text(root, "NOTICE")
    if text is None or not text.strip():
        return result("notice", "FAIL", "NOTICE is missing or empty")
    if "Apache License" not in text:
        return result("notice", "FAIL", "NOTICE does not name the Apache License")
    return result("notice", "PASS", "NOTICE present and names the license")


def gate_community_files(root: str) -> dict[str, str]:
    missing = [f for f in COMMUNITY_FILES if not (read_text(root, f) or "").strip()]
    if missing:
        return result("community-files", "FAIL", "missing or empty: " + ", ".join(missing))
    return result("community-files", "PASS", ", ".join(COMMUNITY_FILES) + " present")


def gate_changelog(root: str, version: str) -> dict[str, str]:
    text = read_text(root, "CHANGELOG.md")
    if text is None:
        return result("changelog", "FAIL", "CHANGELOG.md is missing")
    heading = re.compile(r"^##\s+\[?v?" + re.escape(version) + r"\]?(?:\s|$)", re.MULTILINE)
    if not heading.search(text):
        return result("changelog", "FAIL", f"no changelog entry for version {version}")
    return result("changelog", "PASS", f"entry for {version} present")


def gate_checker(root: str, name: str, argv: tuple[str, ...]) -> dict[str, str]:
    gate = f"checker-{name}"
    script = os.path.join(root, argv[0])
    if read_text(root, argv[0]) is None:
        return result(gate, "FAIL", f"{argv[0]} is missing")
    env = {"PATH": os.environ.get("PATH", "")}
    try:
        proc = subprocess.run(
            [sys.executable, "-B", "-I", script, *argv[1:]],
            cwd=root, env=env, capture_output=True, check=False,
            stdin=subprocess.DEVNULL, timeout=CHECKER_TIMEOUT_SECONDS, shell=False,
        )
    except subprocess.TimeoutExpired:
        return result(gate, "FAIL", f"exceeded {CHECKER_TIMEOUT_SECONDS}s")
    except OSError as exc:
        return result(gate, "NOT_RUN", f"could not start: {exc.strerror}")
    if proc.returncode == 0:
        return result(gate, "PASS", "exit 0")
    if proc.returncode == 1:
        return result(gate, "FAIL", "exit 1 (findings)")
    return result(gate, "NOT_RUN", f"exit {proc.returncode} (usage or environment error)")


def gate_acceptance_report(root: str) -> dict[str, str]:
    gate = "acceptance-report"
    text = read_text(root, ACCEPTANCE_REPORT)
    if text is None:
        return result(gate, "FAIL", f"{ACCEPTANCE_REPORT} is missing")
    verdict = next((ln for ln in text.splitlines() if ln.lstrip().lower().startswith("verdict:")), None)
    if verdict is None:
        return result(gate, "FAIL", "no verdict line")
    rows = []
    for ln in text.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if ln.lstrip().startswith("|") and len(cells) >= 3 and cells[0].isdigit():
            rows.append(cells)
    if NEGATED_READY_RE.search(verdict) or UNFINISHED_RE.search(verdict):
        return result(gate, "BLOCKED", "the verdict line does not claim release readiness")
    if not READY_RE.search(verdict):
        return result(gate, "BLOCKED", "the verdict line does not state READY_FOR_RELEASE")
    if not rows:
        return result(gate, "BLOCKED", "no checklist rows to verify the verdict against")
    unfinished = [r[0] for r in rows if UNFINISHED_RE.search(" | ".join(r)) or not r[2].upper().startswith("PASS")]
    if unfinished:
        return result(gate, "BLOCKED", f"{len(unfinished)} of {len(rows)} rows are not fully verified")
    return result(gate, "PASS", f"verdict ready and all {len(rows)} rows verified")


def gate_history_audit(root: str) -> dict[str, str]:
    if not (read_text(root, HISTORY_AUDIT) or "").strip():
        return result("history-audit", "FAIL", f"{HISTORY_AUDIT} is missing")
    return result("history-audit", "PASS", "history audit record present")


def gate_adrs(root: str) -> dict[str, str]:
    directory = os.path.join(root, ADR_DIR)
    try:
        names = sorted(n for n in os.listdir(directory) if n.endswith(".md"))
    except FileNotFoundError:
        return result("adrs", "FAIL", f"{ADR_DIR} is missing")
    except OSError as exc:
        raise EnvError(f"cannot list {ADR_DIR}: {exc.strerror}") from exc
    if not names:
        return result("adrs", "FAIL", "no ADR files")
    drafts: list[str] = []
    unstated: list[str] = []
    for name in names:
        text = read_text(root, f"{ADR_DIR}/{name}") or ""
        match = ADR_STATUS_RE.search("\n".join(text.splitlines()[:12]))
        if match is None:
            unstated.append(name)
        elif match.group(1).strip().lower().rstrip(".;,:") == "draft":
            drafts.append(name.split("-", 1)[0])
    if unstated:
        return result("adrs", "FAIL", f"{len(unstated)} ADR(s) without a status line")
    if drafts:
        return result("adrs", "BLOCKED", "draft ADR(s): " + ", ".join(drafts))
    return result("adrs", "PASS", f"{len(names)} ADRs, none draft")


def evaluate(root: str, version: str) -> list[dict[str, str]]:
    gates = [gate_license(root), gate_notice(root), gate_community_files(root), gate_changelog(root, version)]
    gates.extend(gate_checker(root, name, argv) for name, argv in CHECKERS)
    gates.extend((gate_acceptance_report(root), gate_history_audit(root), gate_adrs(root)))
    return gates


def overall(gates: list[dict[str, str]]) -> str:
    return "READY_FOR_RELEASE" if gates and all(g["status"] == "PASS" for g in gates) else "NOT_READY"


def render_text(gates: list[dict[str, str]]) -> str:
    width = max(len(g["gate"]) for g in gates)
    lines = [f"{g['gate']:<{width}}  {g['status']:<8}  {g['detail']}" for g in gates]
    counts = {s: sum(1 for g in gates if g["status"] == s) for s in STATUSES}
    lines.append("summary: " + " ".join(f"{s}={n}" for s, n in counts.items()))
    lines.append(f"overall: {overall(gates)}")
    lines.append("no tag, push, publication or visibility change was made")
    return "\n".join(lines)


def parse_args(argv: list[str]) -> tuple[str, str, bool]:
    root, version, as_json = DEFAULT_ROOT, DEFAULT_VERSION, False
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--json":
            as_json = True
        elif arg in ("--root", "--version") and args:
            value = args.pop(0)
            if arg == "--root":
                root = value
            else:
                version = value
        else:
            raise EnvError("usage: release_readiness.py [--root DIR] [--version X.Y.Z] [--json]")
    if not VERSION_RE.match(version):
        raise EnvError("--version must look like X.Y.Z")
    if not os.path.isdir(root):
        raise EnvError("--root is not a directory")
    return os.path.abspath(root), version, as_json


def main(argv: list[str]) -> int:
    try:
        root, version, as_json = parse_args(argv[1:])
        gates = evaluate(root, version)
    except EnvError as exc:
        print(f"release_readiness: {exc}", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps({"format_version": 1, "version": version, "gates": gates, "overall": overall(gates)}, indent=2))
    else:
        print(render_text(gates))
    return 0 if overall(gates) == "READY_FOR_RELEASE" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
