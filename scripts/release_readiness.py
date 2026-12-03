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

Limits: the tool trusts the checkout it runs in. It executes the repository's
own Python checkers, so a checker replaced by a script that exits 0 yields PASS;
the report prints each checker's sha256 so a reviewer can compare it. It is for
the maintainer's own checkout; CI should run it from a trusted base ref, not from
the change under review. The hygiene checker must exit 0 before any other
checker is run. Text gates normalise Unicode (NFKC, format characters dropped)
and refuse non-ASCII status cells, but they are conservative text checks, not a
proof: NFKC does not fold confusable lookalikes (for example Cyrillic letters) in
prose outside status and verdict cells. The LICENSE gate compares the whole file's sha256 with the value
embedded below, so a legitimate license edit must update that constant. The hash is byte-exact,
so a checkout that converts line endings (autocrlf) fails the gate; that is the
safe direction.

What it does NOT prove: that the checkers are sufficient, that the license text
is legally valid for the owner's purpose, that hosted CI passed, that real-agent
evidence exists, or that publication is approved. Those need a person.
By-hand fallback: run each checker listed under scripts/ and evaluation/runner,
read the acceptance report verdict and its rows, and read each ADR status line.
"""
from __future__ import annotations

import hashlib
import datetime
import json
import os
import re
import subprocess
import sys
import unicodedata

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
# sha256 of the repository's Apache-2.0 LICENSE file as committed.
LICENSE_SHA256 = "c95bae1d1ce0235ecccd3560b772ec1efb97f348a79f0fbe0a634f0c2ccefe2c"
COMMUNITY_FILES = ("README.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md")
ACCEPTANCE_REPORT = "docs/evaluation/acceptance-report.md"
HISTORY_AUDIT = "docs/history-audit.md"
ADR_DIR = "docs/adr"

# ADR 0001..0010 must exist; the list is the minimum, extra ADRs are checked too.
REQUIRED_ADRS = tuple(f"{n:04d}" for n in range(1, 11))
ADR_NAME_RE = re.compile(r"(\d{4})-[a-z0-9][a-z0-9-]*\.md\Z")
# Only these statuses pass. "provisional" is excluded on purpose: ADR 0002 says its facts are unverified.
ADR_PASSING_STATUSES = ("accepted", "superseded")

VERSION_RE = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?\Z")
# Words that mean unfinished work. Used with word boundaries, on normalised text.
UNFINISHED_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:NOT[ _-]?RUN|NOT[ _-]?VERIFIED|UNVERIFIED|DEFERRED|BLOCKED|PARTIAL|FAIL|FAILED|TBD|TODO|UNKNOWN)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Report prose may say "failure" or "fail-closed" about a verified behaviour, so the body scan omits FAIL.
BODY_UNFINISHED_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:NOT[ _-]?RUN|NOT[ _-]?VERIFIED|UNVERIFIED|DEFERRED|BLOCKED|PARTIAL|TBD|TODO)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
NEGATED_READY_RE = re.compile(r"\bnot[ _-]+(?:release[ -]+)?ready\b|\bunready\b", re.IGNORECASE)
# Any of these words in the verdict line rejects it, even next to the READY_FOR_RELEASE literal.
VERDICT_NEGATION_RE = re.compile(r"\b(?:not|no|never|unready)\b", re.IGNORECASE)
# Words that qualify an ADR status away from accepted.
ADR_QUALIFIER_RE = re.compile(
    r"(?<![A-Za-z])(?:draft|withdrawn|rejected|proposed|provisional|deprecated|pending|unverified|tbd)(?![A-Za-z])",
    re.IGNORECASE,
)
READY_RE = re.compile(r"(?<![A-Za-z0-9_])READY_FOR_RELEASE(?![A-Za-z0-9_])")
STATUS_PASS_RE = re.compile(r"PASS(?![A-Za-z0-9_])")
FENCE_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


class EnvError(Exception):
    """The check could not run to completion; never convert this into a pass."""


def result(gate: str, status: str, detail: str) -> dict[str, str]:
    if status not in STATUSES:
        raise EnvError(f"unknown status {status}")
    safe = re.sub(r"[^\x20-\x7e]", "?", detail)
    return {"gate": gate, "status": status, "detail": safe[:MAX_DETAIL]}


def normalize(text: str) -> str:
    """NFKC-fold and drop format characters so fullwidth or zero-width tricks do not hide words."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def safe_path(root: str, rel: str) -> str | None:
    """Join root and rel, or None if any component below root is a symlink or absent."""
    current = root
    for part in rel.split("/"):
        current = os.path.join(current, part)
        try:
            if os.path.islink(current):
                return None
            os.lstat(current)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise EnvError(f"cannot stat {rel}: {exc.strerror}") from exc
    return current


def read_bytes(root: str, rel: str) -> bytes | None:
    """Return the file's bytes, or None if it is absent, behind a symlink or not a regular file."""
    path = safe_path(root, rel)
    if path is None or not os.path.isfile(path):
        return None
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise EnvError(f"{rel} exceeds {MAX_FILE_BYTES} bytes")
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as exc:
        raise EnvError(f"cannot read {rel}: {exc.strerror}") from exc


def read_text(root: str, rel: str) -> str | None:
    data = read_bytes(root, rel)
    return None if data is None else data.decode("utf-8", "replace")


def unmark(line: str) -> str:
    """Drop Markdown emphasis and code marks; underscores inside words (READY_FOR_RELEASE) stay."""
    return re.sub(r"(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", line.replace("*", "").replace("`", ""))


def strip_fences(text: str) -> tuple[str, bool]:
    """Remove fenced code blocks and HTML comments; also report a fence that is never closed."""
    out: list[str] = []
    fence = ""
    for line in COMMENT_RE.sub("", text).splitlines():
        match = FENCE_RE.match(line)
        if fence:
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
                fence = ""
            continue
        if match:
            fence = match.group(1)
            continue
        out.append(line)
    return "\n".join(out), bool(fence)


def gate_license(root: str) -> dict[str, str]:
    data = read_bytes(root, "LICENSE")
    if data is None:
        return result("license", "FAIL", "LICENSE is missing")
    digest = hashlib.sha256(data).hexdigest()
    if digest != LICENSE_SHA256:
        return result("license", "FAIL", f"LICENSE sha256 {digest[:12]} differs from the expected Apache-2.0 text")
    return result("license", "PASS", f"LICENSE sha256 matches {digest[:12]}")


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
    visible, unclosed = strip_fences(normalize(text))
    if unclosed:
        return result("changelog", "FAIL", "CHANGELOG.md has an unclosed code fence")
    heading = re.compile(r"^## \[" + re.escape(version) + r"\] - (\d{4}-\d{2}-\d{2})[ \t]*$", re.MULTILINE)
    for match in heading.finditer(visible):
        try:
            datetime.date.fromisoformat(match.group(1))
        except ValueError:
            continue
        return result("changelog", "PASS", f"dated entry for {version} present")
    return result("changelog", "FAIL", f"no dated entry '## [{version}] - YYYY-MM-DD' outside code and comments")


def gate_checker(root: str, name: str, argv: tuple[str, ...]) -> dict[str, str]:
    gate = f"checker-{name}"
    data = read_bytes(root, argv[0])
    if data is None:
        return result(gate, "FAIL", f"{argv[0]} is missing")
    fingerprint = hashlib.sha256(data).hexdigest()
    script = os.path.join(root, argv[0])
    env = {"PATH": os.environ.get("PATH", "")}
    try:
        # Output is discarded, so it is bounded and can never reach the report.
        proc = subprocess.run(
            [sys.executable, "-B", "-I", script, *argv[1:]],
            cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, check=False, timeout=CHECKER_TIMEOUT_SECONDS, shell=False,
        )
    except subprocess.TimeoutExpired:
        return result(gate, "FAIL", f"exceeded {CHECKER_TIMEOUT_SECONDS}s; sha256 {fingerprint}")
    except OSError as exc:
        return result(gate, "NOT_RUN", f"could not start: {exc.strerror}")
    if proc.returncode == 0:
        return result(gate, "PASS", f"exit 0; sha256 {fingerprint}")
    if proc.returncode == 1:
        return result(gate, "FAIL", f"exit 1 (findings); sha256 {fingerprint}")
    return result(gate, "NOT_RUN", f"exit {proc.returncode} (usage or environment error); sha256 {fingerprint}")


def table_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def gate_acceptance_report(root: str) -> dict[str, str]:
    gate = "acceptance-report"
    raw = read_text(root, ACCEPTANCE_REPORT)
    if raw is None:
        return result(gate, "FAIL", f"{ACCEPTANCE_REPORT} is missing")
    body, unclosed = strip_fences(normalize(raw))
    if unclosed:
        return result(gate, "BLOCKED", "the report has an unclosed code fence")
    lines = body.splitlines()
    verdicts = [ln for ln in (unmark(l).strip() for l in lines) if ln.lower().startswith("verdict:")]
    if not verdicts:
        return result(gate, "FAIL", "no verdict line")
    if len(verdicts) != 1:
        return result(gate, "BLOCKED", f"expected exactly one verdict line, found {len(verdicts)}")
    verdict = verdicts[0]
    if not verdict.isascii():
        return result(gate, "BLOCKED", "the verdict line contains non-ASCII text")
    if NEGATED_READY_RE.search(verdict) or VERDICT_NEGATION_RE.search(verdict) or UNFINISHED_RE.search(verdict):
        return result(gate, "BLOCKED", "the verdict line does not claim release readiness")
    if not READY_RE.search(verdict):
        return result(gate, "BLOCKED", "the verdict line does not state READY_FOR_RELEASE")
    # Every table row under the checklist heading counts, whatever its id looks like.
    start = next((i for i, l in enumerate(lines) if re.match(r"#+\s+.*checklist", l, re.IGNORECASE)), None)
    if start is None:
        return result(gate, "BLOCKED", "no checklist heading")
    table: list[str] = []
    for l in lines[start + 1:]:
        if l.lstrip().startswith("#"):
            break
        if l.lstrip().startswith("|"):
            table.append(l)
    table = [l for l in table if not re.fullmatch(r"[\s|:-]+", l)]
    if len(table) < 2:
        return result(gate, "BLOCKED", "no checklist rows to verify the verdict against")
    header = [c.lower() for c in table_cells(table[0])]
    if "status" not in header:
        return result(gate, "BLOCKED", "checklist has no Status column")
    column = header.index("status")
    rows = [table_cells(l) for l in table[1:]]
    bad = 0
    for cells in rows:
        ident = cells[0] if cells else ""
        status = cells[column] if len(cells) > column else ""
        if not (ident.isascii() and ident.isdigit() and status.isascii() and STATUS_PASS_RE.match(status)
                and not UNFINISHED_RE.search(status)):
            bad += 1
    if bad:
        return result(gate, "BLOCKED", f"{bad} of {len(rows)} checklist rows are not fully verified")
    if BODY_UNFINISHED_RE.search(body):
        return result(gate, "BLOCKED", "the report text still names unfinished work")
    return result(gate, "PASS", f"verdict ready and all {len(rows)} rows verified")


def gate_history_audit(root: str) -> dict[str, str]:
    if not (read_text(root, HISTORY_AUDIT) or "").strip():
        return result("history-audit", "FAIL", f"{HISTORY_AUDIT} is missing")
    return result("history-audit", "PASS", "history audit record present")


def adr_status(text: str) -> str | None:
    """Return the status word, suffixed with '+qualified' if the rest of the line weakens it."""
    for line in normalize(text).splitlines()[:12]:
        match = re.match(r"\s*Status\s*:\s*([A-Za-z]+)(.*)", unmark(line), re.IGNORECASE)
        if match:
            word = match.group(1).lower()
            return word + "+qualified" if ADR_QUALIFIER_RE.search(match.group(2)) else word
    return None


def gate_adrs(root: str) -> dict[str, str]:
    directory = safe_path(root, ADR_DIR)
    if directory is None or not os.path.isdir(directory):
        return result("adrs", "FAIL", f"{ADR_DIR} is missing or not a plain directory")
    try:
        names = sorted(os.listdir(directory))
    except OSError as exc:
        raise EnvError(f"cannot list {ADR_DIR}: {exc.strerror}") from exc
    adrs = [n for n in names if n.endswith(".md")]
    bad_names = [n for n in adrs if not ADR_NAME_RE.fullmatch(n)]
    if bad_names:
        return result("adrs", "FAIL", f"{len(bad_names)} ADR file name(s) do not match NNNN-name.md")
    numbers = {n[:4] for n in adrs}
    missing = [n for n in REQUIRED_ADRS if n not in numbers]
    if missing:
        return result("adrs", "FAIL", "required ADR(s) missing: " + ", ".join(missing))
    not_passing: list[str] = []
    for name in adrs:
        status = adr_status(read_text(root, f"{ADR_DIR}/{name}") or "")
        if status not in ADR_PASSING_STATUSES:
            not_passing.append(f"{name[:4]}={status or 'missing'}")
    if not_passing:
        return result("adrs", "BLOCKED", "ADR status not accepted: " + ", ".join(not_passing))
    return result("adrs", "PASS", f"{len(adrs)} ADRs, all accepted or superseded")


def evaluate(root: str, version: str) -> list[dict[str, str]]:
    gates = [gate_license(root), gate_notice(root), gate_community_files(root), gate_changelog(root, version)]
    hygiene_ok = True
    for name, argv in CHECKERS:
        if name != "hygiene" and not hygiene_ok:
            gates.append(result(f"checker-{name}", "NOT_RUN", "skipped: the hygiene checker did not pass"))
            continue
        gate = gate_checker(root, name, argv)
        if name == "hygiene":
            hygiene_ok = gate["status"] == "PASS"
        gates.append(gate)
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
    except Exception:  # noqa: BLE001 - an internal failure must never read as a report
        print("release_readiness: internal error", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps({"format_version": 1, "version": version, "gates": gates, "overall": overall(gates)}, indent=2))
    else:
        print(render_text(gates))
    return 0 if overall(gates) == "READY_FOR_RELEASE" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
