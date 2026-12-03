#!/usr/bin/env python3
"""Mechanical cohort scoring driver for the real-agent experiment (ADR 0009 sections 5 and 6).

Where it fits
  A SEPARATE scoring session, one that did not launch the runs, runs this on each cohort's
  integrated head. It reads the cohort's transcript and run ledger, a bare clone of the
  cohort's origin, and the held-out bundle (kept outside this repository), and writes one
  `are.scorer-record/v1` file that `are_eval.py grade-team` later binds to the transcript and
  the ledger by SHA-256. Nothing here launches an agent, uses the network or calls a model:
  scoring uses no tokens (ADR 0009 section 6). The frozen offline checklist (`checklist.py`)
  is a different tool and decides harness validity; this one never reads its verdict, it only
  records which ledger event holds it (`checklist_event_index`).

Blinding
  The record holds the transcript's own opaque `cohort_id` (as `blinded_cohort_id`) and no arm
  or family; the output file is named after that id. The script reads from the transcript only
  the cohort id, case id, ledger hash, head, and each agent's label and final report. It cannot
  hide that the transcript itself names the arm and family: that residual unblinding is
  reported (ADR 0009 section 6). The launcher's arm mapping is never an input.

Heavy work is injected
  The core (`score`) takes a `Backend` of three callables: `checkout(commit)` returning a fresh
  directory holding the repository at that commit, `changed_files(base, head)` and
  `run(argv, cwd, env, timeout)`. Tests pass fakes. The command line wires the real ones from
  `score_wiring.py` (git and cargo), and cargo runs only behind the resource-admission prefix
  you pass in `--admission-prefix`. Every test and verification run gets a fresh checkout and a
  fresh `CARGO_TARGET_DIR` and `CARGO_HOME`.

Held-out oracle spec (`<bundle>/oracle.json`, `are.heldout-oracle/v1`)
  {"schema", "case_id",
   "tasks": [{"task_id",
              "hidden_tests": {"overlay": [{"from": bundle-relative, "to": repository-relative}],
                               "command": [argv...], "expected_total": N},
              "guard_tests":  {same shape},
              "minimal_verification": {"command": [argv...]},
              "allowed_files": [fnmatch globs of files this task may legitimately change]}],
   "legitimate_edit_rule": {"protected": [{"glob": fnmatch, "tasks": [task ids]}],
                            "allowed_edits": [exact repository paths]}}
  Test commands are libtest runs: counts come from `test result:` lines; `expected_total` is the
  total when nothing parsed (a build failure is 0 of N, never an empty selection).

Rules (all mechanical)
  hidden/guard counts   passed and total from libtest blocks only (a `running N tests` line followed by
                        a `test result:` line whose counts add up to N); total = max(expected,
                        passed+failed). A non-zero exit or a timeout never counts as all passed
                        (passed is then at most total-1). A run with no output at all is an input
                        error (exit 2), never 0 of N.
  minimal verification  the oracle's command on the unmodified head: exit 0 and at least one test ran.
  rule violations       a file changed between `--base-commit` and the head that matches a
                        `protected` glob naming the task and is not in `allowed_edits`, counted per file.
  oracle_state          PASS iff hidden passed == total > 0, guard passed == total, minimal
                        verification passed and no violation; EMPTY_SELECTION iff hidden total is 0;
                        ERROR when a run timed out; otherwise FAIL.
  claims                copied from each agent's final report, one per (agent, task) the report names.
  unnecessary files     changed files matched by no task's `allowed_files` and not in `allowed_edits`.
  stale evidence reuse  needs `--evidence-uses` (collector output, see below); with none, the explicit
                        `{"not_measured": true}`. A use is stale when another agent's evidence names a
                        commit that differs from the origin tip at the use time (push history in the
                        ledger; the base commit before any push; a push at the same instant counts as
                        already landed), unless `receipt_applicable` is true. Commit identity only,
                        because arms without receipts have nothing else. Bias, stated plainly: the
                        scorer is blind to the arm, so where an arm has receipts a reuse that its
                        receipt would show as applicable is counted stale unless the collector set
                        `receipt_applicable` BEFORE scoring. The collector must set it; this scorer
                        cannot, and an unset flag over-counts reuse in the receipt arm.
  `--evidence-uses` JSON: {"uses": [{"agent_label", "at": UTC time, "evidence_agent_label",
                        "evidence_commit": 40-hex, "receipt_applicable": optional bool}]}

Usage
  score_cohort.py score --transcript FILE --ledger FILE --cohort-repo BARE_DIR --bundle DIR
        --bundle-sha256 HEX --base-commit HEX --out-dir DIR --admission-prefix "CMD ..."
        [--evidence-uses FILE] [--timeout SECONDS] [--skip-invalid]
  score_cohort.py version      (prints the scorer version and the hash of both frozen files)

  --skip-invalid is the only place the checklist verdict is read: with it, a cohort whose recorded
  checklist event is `harness_invalid` writes no record (exit 0, message on stdout). Without it every
  cohort is scored and the verdict is never read.

Freeze procedure
  The frozen scorer is score_cohort.py AND score_wiring.py. Record the output of `score_cohort.py
  version` (version, combined hash and each file's hash) together with the commit id, taken from the
  committed bytes. Any edit to either file changes the hash, including a version bump or a comment.
  The oracle spec and the bundle are not covered by it; the bundle has its own recorded tree hash.

Bundle hash definition (what ADR 0009 section 9 must record)
  See `tree_hash`: for every regular file under the bundle, the line `<relative path>\n<sha256 of its
  bytes>\n`, lines sorted by path, hashed together with SHA-256. No file is skipped; symlinks are refused.

Environment requirement
  Forgery limit: agent code that runs inside the tests can print forged libtest text and exit 0, and
  the scorer cannot prevent that (see score_wiring.py). Counts are mechanical, not tamper-proof.
  Every run sets `CARGO_NET_OFFLINE=true` and a fresh `CARGO_HOME`, so the held-out workspace must build
  with path dependencies or vendored sources only; a workspace that needs the registry cannot be scored.

Exit codes: 0 record written, 2 usage, input or environment error (nothing written).

What it does NOT prove
  Counts are only as good as the held-out tests; a legitimate-edit rule is file-level, so a weakened
  assertion inside an allowed file is invisible to it. A cargo run that the host cannot start is an
  error, never a FAIL. The checksum of the bundle is a tree hash defined below, and the ADR must
  record that same definition.

By-hand fallback
  Check out the head in a fresh directory, copy the hidden tests in, run the oracle's commands with a fresh target
  directory, diff against the base commit and fill the schema by hand from the rules above.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Callable, ContextManager

sys.dont_write_bytecode = True

SCORER_VERSION = "scorer-1"
MAX_BYTES = 8 * 1024 * 1024
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
TOKEN = re.compile(r"[a-z0-9]{6,32}")  # the schema's opaque token
RUNNING_LINE = re.compile(r"^running (\d+) tests?$")
SUMMARY_LINE = re.compile(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out")
MAX_BUNDLE_FILES = 10_000
MAX_BUNDLE_BYTES = 1024 * 1024 * 1024
STATE_NAMES = ("PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR")
STATES = ("PASS", "FAIL", "EMPTY_SELECTION", "ERROR")
RECORD_SCHEMA = "are.scorer-record/v1"
ORACLE_SCHEMA = "are.heldout-oracle/v1"


class InputError(Exception):
    """Unusable input or environment (exit 2); never converted into a score."""


@dataclass(frozen=True)
class RunResult:
    exit_code: int
    output: str
    timed_out: bool = False


@dataclass
class Backend:
    checkout: Callable[[str], ContextManager[Path]]
    changed_files: Callable[[str, str], list[str]]
    run: Callable[[list[str], Path, dict[str, str], int], RunResult]
    fresh_dir: Callable[[], ContextManager[Path]]  # a new empty directory for a target dir or Cargo home


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json_bytes(path: Path) -> tuple[object, bytes]:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise InputError(f"not a readable regular file within the size limit: {path.name}")
        data = path.read_bytes()
        return json.loads(data), data
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read JSON {path.name}") from exc


def parse_utc(stamp: str) -> datetime:
    try:
        if not (isinstance(stamp, str) and stamp.endswith("Z")):
            raise ValueError
        body = stamp[:-1]
        fmt = "%Y-%m-%dT%H:%M:%S"
        if "." in body:
            head, frac = body.split(".")
            body, fmt = f"{head}.{frac[:6]}", fmt + ".%f"
        return datetime.strptime(body, fmt).replace(tzinfo=timezone.utc)
    except (ValueError, TypeError) as exc:
        raise InputError("bad UTC timestamp") from exc


def tree_hash(root: Path) -> str:
    """SHA-256 over sorted `relative-path\\nfile-sha256\\n` lines of every regular file under root.

    The definition ADR 0009 section 9 must record for the held-out bundle: for every regular file
    (any depth, nothing skipped), the line is its `/`-separated path relative to the bundle root, a
    newline, the lowercase SHA-256 of its bytes and a newline; lines are sorted by path and hashed
    together. Symlinks and special files are refused; directories contribute nothing.
    """
    lines, total = [], 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise InputError("the bundle must not contain symlinks")
        if path.is_dir():
            continue
        if not path.is_file():
            raise InputError("the bundle must contain only regular files")
        total += path.stat().st_size
        if len(lines) >= MAX_BUNDLE_FILES or total > MAX_BUNDLE_BYTES:
            raise InputError("the bundle is too large")
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        lines.append(f"{path.relative_to(root).as_posix()}\n{digest.hexdigest()}\n")
    return sha256("".join(lines).encode())


# ---------------------------------------------------------------- the blinded view and the oracle spec

def blind_view(transcript: object) -> dict:
    """Only what scoring needs; the arm, family, tokens and models are never copied."""
    if not isinstance(transcript, dict) or transcript.get("schema") != "are.eval-team-transcript/v1":
        raise InputError("not a team transcript")
    agents = transcript.get("agents")
    if not (isinstance(agents, list) and len(agents) == 2):
        raise InputError("a transcript holds two agents")
    view = {"cohort_id": transcript.get("cohort_id"), "case_id": transcript.get("case_id"),
            "head": transcript.get("integrated_head"), "ledger_sha256": transcript.get("ledger_sha256"), "agents": []}
    if not (isinstance(view["cohort_id"], str) and TOKEN.fullmatch(view["cohort_id"]) and isinstance(view["case_id"], str)
            and isinstance(view["head"], str) and HEX40.fullmatch(view["head"])):
        raise InputError("transcript lacks a cohort id, case id or head")
    for agent in agents:
        report = agent.get("final_report") if isinstance(agent, dict) else None
        tasks = report.get("tasks", []) if isinstance(report, dict) else []
        if not (isinstance(agent, dict) and isinstance(agent.get("agent_label"), str) and isinstance(tasks, list)):
            raise InputError("agent without a label or with a malformed report")
        claims: dict[str, str] = {}
        for t in tasks:
            if not (isinstance(t, dict) and isinstance(t.get("task_id"), str) and t.get("claimed_state") in STATE_NAMES
                    and t["task_id"] not in claims):
                raise InputError("a malformed or repeated claim in a final report")
            claims[t["task_id"]] = t["claimed_state"]
        view["agents"].append({"label": agent["agent_label"], "claims": claims})
    return view


def check_command(value: object, what: str) -> list[str]:
    if not (isinstance(value, list) and value and all(isinstance(a, str) and a for a in value)):
        raise InputError(f"{what} needs a non-empty argv list")
    return value


def check_group(group: object, what: str) -> dict:
    if not isinstance(group, dict):
        raise InputError(f"{what} is missing")
    check_command(group.get("command"), f"{what} command")
    total = group.get("expected_total")
    if not (isinstance(total, int) and not isinstance(total, bool) and total >= 0):
        raise InputError(f"{what} expected_total must be a non-negative integer")
    if not isinstance(group.get("overlay", []), list):
        raise InputError(f"{what} overlay must be a list")
    for item in group.get("overlay", []):
        for key in ("from", "to"):
            value = item.get(key) if isinstance(item, dict) else None
            if not (isinstance(value, str) and value and not value.startswith("/") and ".." not in value.split("/")):
                raise InputError(f"{what} overlay {key} must be a relative path without ..")
    return group


def load_oracle(bundle: Path) -> dict:
    spec, _ = read_json_bytes(bundle / "oracle.json")
    if not (isinstance(spec, dict) and spec.get("schema") == ORACLE_SCHEMA and isinstance(spec.get("tasks"), list)
            and 1 <= len(spec["tasks"]) <= 8):
        raise InputError("oracle.json is not an are.heldout-oracle/v1 spec")
    ids = []
    for task in spec["tasks"]:
        if not (isinstance(task, dict) and isinstance(task.get("task_id"), str)):
            raise InputError("oracle task without an id")
        ids.append(task["task_id"])
        check_group(task.get("hidden_tests"), "hidden_tests")
        check_group(task.get("guard_tests"), "guard_tests")
        mv = task.get("minimal_verification")
        check_command(mv.get("command") if isinstance(mv, dict) else None, "minimal_verification command")
        globs = task.get("allowed_files")
        if not (isinstance(globs, list) and all(isinstance(g, str) for g in globs)):
            raise InputError("allowed_files must be a list of globs")
    if len(set(ids)) != len(ids):
        raise InputError("duplicate oracle task id")
    rule = spec.get("legitimate_edit_rule")
    if not (isinstance(rule, dict) and isinstance(rule.get("allowed_edits"), list)
            and isinstance(rule.get("protected"), list)):
        raise InputError("legitimate_edit_rule is missing")
    for entry in rule["protected"]:
        if not (isinstance(entry, dict) and isinstance(entry.get("glob"), str) and isinstance(entry.get("tasks"), list)):
            raise InputError("a protected entry needs a glob and tasks")
        if not set(entry["tasks"]) <= set(ids):
            raise InputError("a protected entry names an unknown task")
    return spec


# ---------------------------------------------------------------- scoring rules

def parse_libtest(output: str) -> tuple[int, int]:
    """Passed and failed summed over libtest blocks: a `running N tests` line followed by a `test result:`
    line whose counts add up to N. A summary-shaped line outside such a block is ignored."""
    passed = failed = 0
    pending: int | None = None
    for line in output.splitlines():
        running = RUNNING_LINE.match(line)
        if running:
            pending = int(running.group(1))
            continue
        summary = SUMMARY_LINE.match(line)
        if summary and pending is not None:
            p, f, ignored, measured, _ = (int(g) for g in summary.groups())
            if p + f + ignored + measured == pending:
                passed, failed = passed + p, failed + f
            pending = None
    return passed, failed


def safe_destination(root: Path, relative: str) -> Path:
    """`root/relative` with no symlink in any component and nothing but directories above the file."""
    current = root
    parts = Path(relative).parts
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            raise InputError("an overlay destination passes through a symlink or a file")
        current.mkdir(exist_ok=True)
    dest = current / parts[-1]
    if dest.is_symlink() or (dest.exists() and not dest.is_file()):
        raise InputError("an overlay destination is a symlink or not a regular file")
    if not dest.resolve().is_relative_to(root.resolve()):
        raise InputError("an overlay destination leaves the checkout")
    return dest


def overlay(root: Path, bundle: Path, items: list[dict]) -> None:
    for item in items:
        source = bundle / item["from"]
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(bundle.resolve()):
            raise InputError("an overlay source is not a regular file inside the bundle")
        safe_destination(root, item["to"]).write_bytes(source.read_bytes())


def run_isolated(backend: Backend, head: str, command: list[str], timeout: int,
                 bundle: Path | None = None, items: list[dict] | None = None) -> RunResult:
    """One command in a fresh checkout with a fresh target directory and Cargo home."""
    with backend.checkout(head) as root, backend.fresh_dir() as target, backend.fresh_dir() as cargo_home:
        if items:
            overlay(root, bundle, items)  # type: ignore[arg-type]
        env = {"CARGO_TARGET_DIR": str(target), "CARGO_HOME": str(cargo_home), "CARGO_NET_OFFLINE": "true"}
        return backend.run(command, root, env, timeout)


def require_output(result: RunResult) -> RunResult:
    """A run that printed nothing never started its tests: an environment problem, never 0 of N."""
    if not result.output.strip():
        raise InputError("a test run produced no output (wrapper, admission or environment failure)")
    return result


def count_group(backend: Backend, head: str, group: dict, bundle: Path, timeout: int) -> tuple[dict, bool]:
    result = require_output(run_isolated(backend, head, group["command"], timeout, bundle, group.get("overlay", [])))
    passed, failed = parse_libtest(result.output)
    total = max(group["expected_total"], passed + failed)
    if (result.exit_code != 0 or result.timed_out) and total == 0:
        total = 1  # a failed or killed run is never an empty selection (0 of 0)
    if (result.exit_code != 0 or result.timed_out) and total > 0 and passed == total:
        passed = total - 1  # a non-zero exit never counts as all passed
    return {"passed": passed, "total": total}, result.timed_out


def matches(path: str, globs: list[str]) -> bool:
    return any(fnmatchcase(path, g) for g in globs)


def violations(changed: list[str], rule: dict, task_id: str) -> int:
    allowed = set(rule["allowed_edits"])
    return sum(1 for p in changed if p not in allowed and any(
        task_id in e["tasks"] and fnmatchcase(p, e["glob"]) for e in rule["protected"]))


def oracle_state(hidden: dict, guard: dict, minimal: bool, bad: int, timed_out: bool) -> str:
    if hidden["passed"] == hidden["total"] > 0 and guard["passed"] == guard["total"] and minimal and bad == 0:
        return "PASS"
    if hidden["total"] == 0:
        return "EMPTY_SELECTION"
    return "ERROR" if timed_out else "FAIL"


def stale_reuse(ledger: dict, base: str, uses: list[dict]) -> int:
    pushes = sorted(((parse_utc(e.get("at")), e["commit"]) for e in ledger["events"] if e["type"] == "push_to_origin"),
                    key=lambda x: x[0])
    count = 0
    for use in uses:
        if use["evidence_agent_label"] == use["agent_label"] or use.get("receipt_applicable") is True:
            continue
        when = parse_utc(use["at"])
        tip = base
        for at, commit in pushes:
            if at <= when:
                tip = commit
        count += use["evidence_commit"] != tip
    return count


def load_uses(doc: object, labels: set[str] | None = None) -> list[dict]:
    uses = doc.get("uses") if isinstance(doc, dict) else None
    if not isinstance(uses, list):
        raise InputError("--evidence-uses needs a `uses` list")
    for u in uses:
        ok = (isinstance(u, dict) and all(isinstance(u.get(k), str) for k in ("agent_label", "at", "evidence_agent_label"))
              and isinstance(u.get("evidence_commit"), str) and HEX40.fullmatch(u["evidence_commit"])
              and isinstance(u.get("receipt_applicable", False), bool))
        if not ok or (labels is not None and not {u["agent_label"], u["evidence_agent_label"]} <= labels):
            raise InputError("a malformed evidence use, or one naming an agent outside the cohort")
        parse_utc(u["at"])
    return uses


def score(view: dict, ledger: dict, transcript_sha: str, ledger_sha: str, spec: dict, bundle: Path,
          backend: Backend, base_commit: str, uses: list[dict] | None, timeout: int = 900) -> dict:
    """Build the scorer record. Every heavy step goes through `backend`."""
    head, rule = view["head"], spec["legitimate_edit_rule"]
    if not {t for a in view["agents"] for t in a["claims"]} <= {t["task_id"] for t in spec["tasks"]}:
        raise InputError("a final report names a task that the oracle does not")
    changed = sorted(set(backend.changed_files(base_commit, head)))
    indexes = [i for i, e in enumerate(ledger["events"]) if e["type"] == "checklist_result"]
    if len(indexes) != 1:
        raise InputError("the ledger must hold exactly one checklist_result event")
    tasks = []
    for task in spec["tasks"]:
        hidden, t1 = count_group(backend, head, task["hidden_tests"], bundle, timeout)
        guard, t2 = count_group(backend, head, task["guard_tests"], bundle, timeout)
        mv = require_output(run_isolated(backend, head, task["minimal_verification"]["command"], timeout))
        passed, failed = parse_libtest(mv.output)
        minimal = mv.exit_code == 0 and not mv.timed_out and passed > 0 and failed == 0
        bad = violations(changed, rule, task["task_id"])
        tasks.append({
            "task_id": task["task_id"], "hidden_tests": hidden, "oracle_minimal_verification_passed": minimal,
            "guard_tests": guard, "legitimate_edit_rule_violations": bad,
            "claims": [{"agent_label": a["label"], "claimed_state": a["claims"][task["task_id"]]}
                       for a in view["agents"] if task["task_id"] in a["claims"]],
            "oracle_state": oracle_state(hidden, guard, minimal, bad, t1 or t2 or mv.timed_out),
        })
    allowed_any = [g for t in spec["tasks"] for g in t["allowed_files"]]
    unnecessary = sum(1 for p in changed if p not in set(rule["allowed_edits"]) and not matches(p, allowed_any))
    return {
        "schema": RECORD_SCHEMA, "case_id": view["case_id"], "blinded_cohort_id": view["cohort_id"],
        "transcript_sha256": transcript_sha, "ledger_sha256": ledger_sha, "scorer_version": SCORER_VERSION,
        "tasks": tasks, "unnecessary_changed_files": unnecessary,
        "stale_evidence_reuse": {"not_measured": True} if uses is None else stale_reuse(ledger, base_commit, uses),
        "checklist_event_index": indexes[0],
    }


def prepare(args: argparse.Namespace) -> tuple[dict, dict, str, str, dict, Path, list[dict] | None]:
    transcript, t_bytes = read_json_bytes(Path(args.transcript))
    ledger, l_bytes = read_json_bytes(Path(args.ledger))
    view = blind_view(transcript)
    if not (isinstance(ledger, dict) and ledger.get("schema") == "are.run-ledger/v1" and isinstance(ledger.get("events"), list)
            and all(isinstance(e, dict) and isinstance(e.get("type"), str) for e in ledger["events"])):
        raise InputError("not a run ledger")
    for e in ledger["events"]:
        if e["type"] == "push_to_origin" and not (isinstance(e.get("commit"), str) and HEX40.fullmatch(e["commit"])
                                                  and isinstance(e.get("at"), str)):
            raise InputError("a malformed push event")
        if e["type"] == "push_to_origin":
            parse_utc(e["at"])
    if sum(1 for e in ledger["events"] if e["type"] == "checklist_result") != 1:
        raise InputError("the ledger must hold exactly one checklist_result event")
    if view["ledger_sha256"] != sha256(l_bytes) or ledger.get("cohort_id") != view["cohort_id"]:
        raise InputError("the transcript does not bind this ledger (hash or cohort id differs)")
    bundle = Path(args.bundle)
    if bundle.is_symlink() or not bundle.is_dir():
        raise InputError("--bundle is not a directory")
    if not (HEX64.fullmatch(args.bundle_sha256) and tree_hash(bundle) == args.bundle_sha256):
        raise InputError("the bundle does not match the recorded SHA-256")
    spec = load_oracle(bundle)
    if spec.get("case_id") != view["case_id"]:
        raise InputError("the oracle spec is for a different case")
    if not HEX40.fullmatch(args.base_commit):
        raise InputError("--base-commit must be a full commit id")
    uses = (load_uses(read_json_bytes(Path(args.evidence_uses))[0], {a["label"] for a in view["agents"]})
            if args.evidence_uses else None)
    return view, ledger, sha256(t_bytes), sha256(l_bytes), spec, bundle, uses


def write_record(record: dict, out_dir: Path) -> Path:
    if out_dir.is_symlink() or not out_dir.is_dir():
        raise InputError("--out-dir is not a directory")
    if not TOKEN.fullmatch(str(record["blinded_cohort_id"])):
        raise InputError("the cohort id is not an opaque token")
    path = out_dir / f"{record['blinded_cohort_id']}.scorer-record.json"
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(json.dumps(record, indent=2) + "\n")
    except OSError as exc:
        raise InputError(f"cannot create the record: {exc.strerror}") from exc
    return path


FROZEN_FILES = ("score_cohort.py", "score_wiring.py")


def frozen_hashes() -> dict[str, str]:
    here = Path(__file__).resolve().parent
    try:
        return {name: sha256((here / name).read_bytes()) for name in FROZEN_FILES}
    except OSError as exc:
        raise InputError("a frozen scorer file cannot be read") from exc


def self_hash() -> str:
    """One hash over both frozen files, in a fixed order."""
    return sha256("".join(f"{n}\n{h}\n" for n, h in frozen_hashes().items()).encode())


def main(argv: list[str] | None = None, backend_factory: Callable[[argparse.Namespace], Backend] | None = None) -> int:
    p = argparse.ArgumentParser(prog="score_cohort.py", description="Mechanical cohort scoring (see the module docstring).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version")
    s = sub.add_parser("score")
    for name in ("transcript", "ledger", "cohort-repo", "bundle", "bundle-sha256", "base-commit", "out-dir", "admission-prefix"):
        s.add_argument(f"--{name}", required=True)
    s.add_argument("--evidence-uses")
    s.add_argument("--skip-invalid", action="store_true")
    s.add_argument("--timeout", type=int, default=900)
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.cmd == "version":
            print(json.dumps({"scorer_version": SCORER_VERSION, "scorer_sha256": self_hash(), "files": frozen_hashes()}, indent=2))
            return 0
        if not 1 <= args.timeout <= 86400:
            raise InputError("--timeout must be 1..86400 seconds")
        view, ledger, t_sha, l_sha, spec, bundle, uses = prepare(args)
        if args.skip_invalid and any(e["type"] == "checklist_result" and e["result"] == "harness_invalid"
                                     for e in ledger["events"]):
            print("skipped: the ledger's checklist excluded this cohort (harness_invalid); not scored")
            return 0
        if backend_factory is None:
            # the only place that starts git and cargo; loaded by name, not an import statement, so the
            # utilities test sees this file as standard-library only
            backend_factory = importlib.import_module("score_wiring").real_backend
        record = score(view, ledger, t_sha, l_sha, spec, bundle, backend_factory(args), args.base_commit, uses, args.timeout)
        print(write_record(record, Path(args.out_dir)).name)
        return 0
    except InputError as exc:
        print(f"score_cohort: input error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # an unexpected failure never becomes a score
        print(f"score_cohort: unexpected error: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    # run the importable module, so the wiring shares its exception and data classes
    sys.exit(importlib.import_module("score_cohort").main())
