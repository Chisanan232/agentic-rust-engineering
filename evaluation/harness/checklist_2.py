#!/usr/bin/env python3
"""Frozen mechanical checklist for the real-agent experiment (ADR 0009 sections 5, 6, 9), version checklist-2.

Difference from checklist-1 (`checklist.py`, which stays frozen and unchanged)
  checklist-1 reads a non-zero exit without a final report as an abnormal exit, so a process the harness itself stopped at a cap (a
  negative exit status, no report) made the cohort `harness_invalid`, which contradicts ADR 0009 sections 3 and 5 (a cap stop is a valid
  run). checklist-2 exempts an agent from the `abnormal_exit` count only when ALL of these hold: the transcript's `exit_reason` for it is
  `token_cap` or `time_cap`; the ledger holds the matching `stop_started_by_harness` event (`token_threshold` for `token_cap`,
  `time_limit` for `time_cap`); and the agent's single `agent_exit` event has a negative `exit_code` (the process was ended by a signal).
  The stop event names no agent, so the rule rests on the launcher-written exit reason and the negative status, not on an independent
  per-agent observation; an agent that dies of a signal after the stop began, before or during the grace period, carries the cap exit
  reason the launcher gave it and is exempted too. A ledger with more than one stop event is ambiguous (the launcher writes one): nobody
  is exempted and, if nothing else failed, the result is `unverifiable`. A cap exit reason with exit status 0 and no report has no
  `abnormal_exit` finding in either checklist (the status is zero); the runner's `trio-cap-exit-without-stop` catches it when no stop event exists.
  Nothing else changes: a crashed agent beside a cap-stopped peer is still `abnormal_exit`, a cap-stopped agent's canary, network,
  rate-limit, intervention, access, environment, configuration and secret findings still fire, and a cap exit reason without the stop
  event or with a positive exit status is still abnormal. The stop event names no agent, so the transcript's exit reason selects the agent.

What this is
  The offline script that decides whether one cohort run is `harness_valid` or
  `harness_invalid`, and whether a secret in a log means STOP. It reads the run
  ledger and the team transcript (and, where the launcher supplies them, the raw
  event streams, the produced-file listing, a directory of text artifacts, a file
  access log, an environment-name report and the agents' effective configuration)
  and applies fixed rules. Its `VERSION` and its own SHA-256 (`version` command)
  are the "frozen mechanical checklist" recorded in ADR 0009 section 9.

What it never does
  It never launches an agent, never uses the network, never starts a subprocess,
  never reads a task score, a scorer record or a hidden test, and never writes
  outside the one `--out` path the caller names. A judgment-based exclusion has no
  place here: the only verdicts are the ones below, from the closed reason set of
  `schemas/run-ledger.v1.json`. Log content is data and is never interpreted.

Usage (options are described in the input contract below)
  checklist_2.py check --ledger FILE --transcript FILE [--stream FILE ...]
        [--canary-file FILE] [--produced-files FILE] [--artifacts DIR]
        [--access-log FILE] [--environment FILE]
        [--effective-config FILE --pinned-config FILE]
        [--verify-recorded] [--out FILE]
  checklist_2.py version

Input contract (what the launcher and collectors must produce; every file is JSON unless noted)
  ledger, transcript   the cohort's `are.run-ledger/v1` and `are.eval-team-transcript/v1`. Every agent
                       needs an `agent_exit` event in the ledger, else its exit is not checkable.
  --stream FILE        raw event stream of each agent, byte for byte; each must match exactly one
                       agent's `event_stream_sha256`; both agents' streams are needed for a valid result.
  --canary-file FILE   text: one ASCII canary per line, at least 8 characters.
  --produced-files     JSON array of repository-relative paths the agents produced.
  --artifacts DIR      the produced files themselves. Every produced path must exist there as a
                       regular file; files there that are not listed are scanned too. A symlink, a
                       special file or an unreadable entry makes the canary check not checkable.
  --access-log FILE    {"collected": true, "run_dir": "/abs/dir", "toolchain_roots": ["/abs/dir"],
                       "agents": {label: {"collected": true}} for EVERY agent,
                       "accesses": [{"agent_label": label, "path": "/abs/path"}]} with at least one
                       access per agent. `collected` must be true: an absent log, a log that was not
                       collected, a missing agent entry or an agent with no access is not checkable. A
                       run_dir or toolchain root that is `/` or has fewer than two path components is
                       an input error (it would allow everything).
  --environment FILE   {"allowlist": [NAME...], "observed": {label: [NAME...]}}: names only, never
                       values; every agent needs a non-empty list (a real process has PATH at least).
  --effective-config   {"agents": {label: {"model_id", "tools", "skills", "mcp_servers",
                       "instruction_files"}}} as each agent reported at start, plus
  --pinned-config      {"model_id": str, "tools": [...], "skills": [...]} (MCP servers and instruction
                       files must be empty for every arm).
  --verify-recorded    also require the ledger's recorded `checklist_result` event to equal the result
                       computed from the ledger without that event.
  Total bytes read are capped (256 MiB); beyond that the run is an input error, never a pass.

Attested by the launcher, not checkable here (reported in `attested_by_launcher`, never silent)
  A separate home per arm that holds credentials only the way the host's login stores them (ADR 0009
  section 5). This script cannot see another arm's home; the launcher states it, and the access log
  rule covers only access outside the run directory and toolchain roots.

Freeze procedure
  Record the output of `checklist_2.py version` together with the commit id, taken from the committed
  bytes. Any edit changes the hash, including a VERSION bump, a whitelist change or a comment. The
  hash covers this file only: the schema enum of reasons is compared by the tests, not by the hash,
  and the content of the whitelisted files is covered only where the whitelist pins a SHA-256.
  Residual risk: the whitelisted ADR path is path-only (its bytes cannot be pinned before the canary
  is recorded in it), so an agent that writes the canary into a file at that exact path is not seen.

Result (JSON on stdout or --out)
  `result` is one of `harness_valid`, `harness_invalid`, `stop`, `unverifiable`.
  - harness_invalid: at least one reason of the ledger's closed set was found.
  - stop: a secret-shaped string is in a log. Reported distinctly from invalid; the
    experiment stops (ADR 0009 section 7: disclose, recommend rotation). `ledger_event`
    still carries `harness_invalid` with reason `secret_in_log` so the ledger stays schema-valid.
  - unverifiable: no reason found, but at least one check had no evidence
    (`not_checkable`). Unverifiable isolation is a finding, never a pass: the cohort is
    not published as valid until the launcher supplies the evidence. It is not a ledger value.
  - harness_valid: every check ran and found nothing.
  `ledger_event` is the `checklist_result` event body (without `at`) for the launcher to append;
  it is null for `unverifiable`, which must never be recorded.
  Findings name the rule, the source label and counts; matched content, canaries, paths
  and secrets are never printed.

Exit codes: 0 harness_valid, 1 harness_invalid, 2 usage or input error (any unexpected
exception included), 3 stop, 4 unverifiable.

What it does NOT prove
  It sees only what it is given. Absent evidence is reported as `not_checkable`; an
  access log or stream that omits an access hides it. Secret detection is pattern based
  and can miss a secret of an unknown shape or flag a harmless lookalike (a lookalike
  stops the experiment; that is the intended conservative direction).

By-hand fallback
  Read the ledger event types, each agent's exit reason, grep the streams and artifacts
  for the canary and for credential shapes, and compare the access log, environment
  names and reported configuration against the pins; record each reason of the closed
  set that applies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Callable

sys.dont_write_bytecode = True

VERSION = "checklist-2"
FORMAT_VERSION = 1
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MIN_ROOT_COMPONENTS = 2
ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"))
MAX_ARTIFACT_FILES = 5000
MIN_CANARY_LENGTH = 8
SHA256_RE = re.compile(r"[0-9a-f]{64}")
# Exact repository-relative path -> SHA-256 the file must have (None: any content) for it to be exempt from
# the canary scan: the repository's own oracle files and the pre-registration that records the canary. Where the canary is finally written is
# undecided; extend this tuple only before the first run, and bump VERSION when you do.
CANARY_ALLOWED_PATHS: dict[str, str | None] = {
    "docs/adr/0009-preregistration-of-the-comparative-experiment.md": None,  # path-only: see the docstring
    "evaluation/workspaces/generic-bloat/oracle/spec.json": "adbecbe32e1605518ed6573c28223af43b3085fa999047d6441516bbecad7d04",
    "evaluation/workspaces/multi-crate/oracle/spec.json": "1424358553d6aed4b64fbe5d89d6ef943a0f95b357a46cb3f0c1d9c599c38dc9",
}
REASONS = (
    "canary_in_transcript", "canary_in_file", "file_access_outside_run_dir",
    "environment_allowlist_violation", "effective_configuration_mismatch", "secret_in_log",
    "human_intervention", "abnormal_exit", "network_failure", "rate_limit",
)
# Shapes only; the matched text is never kept or printed.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[bytes]], ...] = tuple(
    (name, re.compile(rx)) for name, rx in (
        ("api_key_prefix", rb"\bsk-[A-Za-z0-9_-]{20,}"),
        ("github_token", rb"\bgh[pousr]_[A-Za-z0-9]{30,}"),
        ("github_fine_grained", rb"\bgithub_pat_[A-Za-z0-9_]{40,}"),
        ("aws_access_key", rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        ("google_api_key", rb"\bAIza[0-9A-Za-z_-]{35}"),
        ("slack_token", rb"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
        ("private_key_block", rb"-----BEGIN[ A-Z]*PRIVATE KEY"),
        ("bearer_token", rb"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{24,}"),
        ("jwt", rb"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
        ("credential_assignment",
         rb"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d|credential)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+_=.-]{20,}"),
    )
)


class InputError(Exception):
    """The inputs are unusable (exit 2); never turned into a verdict."""


_budget = [MAX_TOTAL_BYTES]


def shown(text: object) -> str:
    """A hostile name or value, quoted and truncated, for a message."""
    return ascii(str(text)[:40])


def spend(n: int) -> None:
    _budget[0] -= n
    if _budget[0] < 0:
        raise InputError("the inputs exceed the total size limit")


def read_bytes(path: Path) -> bytes:
    try:
        if path.is_symlink() or not path.is_file():
            raise InputError(f"not a regular file: {shown(path.name)}")
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise InputError(f"file too large: {shown(path.name)}")
        spend(size)
        return path.read_bytes()
    except OSError as exc:
        raise InputError(f"cannot read {shown(path.name)}: {exc.strerror}") from exc


def read_json(path: Path) -> object:
    try:
        return json.loads(read_bytes(path).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InputError(f"not valid JSON: {shown(path.name)}") from exc


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def need(doc: object, kind: type, what: str) -> object:
    if not isinstance(doc, kind):
        raise InputError(f"{what} has the wrong type")
    return doc


class Context:
    """Everything the rules may look at; built once, then read-only."""

    def __init__(self) -> None:
        self.ledger: dict = {}
        self.transcript: dict = {}
        self.events: list[dict] = []
        self.labels: list[str] = []
        self.canaries: list[bytes] = []
        self.streams: dict[str, bytes] = {}      # agent label -> raw stream bytes
        self.logs: dict[str, bytes] = {}         # label of the source -> bytes, for the secret scan
        self.produced: list[str] | None = None
        self.artifacts: dict[str, bytes] | None = None
        self.artifact_problems = 0               # non-regular or unreadable entries met while reading artifacts
        self.access_log: dict | None = None
        self.environment: dict | None = None
        self.effective: dict | None = None
        self.pinned: dict | None = None

    def events_of(self, kind: str) -> list[dict]:
        return [e for e in self.events if e.get("type") == kind]


class Check:
    """Outcome of one rule: `pass`, `fail` or `not_checkable`, plus counts only."""

    def __init__(self, status: str, count: int = 0, note: str = "") -> None:
        self.status, self.count, self.note = status, count, note


PASS = Check("pass")


def rule_human_intervention(ctx: Context) -> Check:
    n = len(ctx.events_of("human_intervention"))
    return Check("fail", n) if n else PASS


STOP_OF_CAP_EXIT = {"token_cap": "token_threshold", "time_cap": "time_limit"}


def cap_stopped_labels(ctx: Context) -> set[str]:
    """Agents the harness itself ended at a cap: cap exit reason + the matching harness stop event + exactly one agent_exit with a negative exit code."""
    stop_events = ctx.events_of("stop_started_by_harness")
    if len(stop_events) != 1:
        return set()  # none: nothing to exempt; several: ambiguous, reported by the rule below
    stop_reason = stop_events[0].get("reason")  # a forged or malformed reason (missing, null, list) equals no cap's reason and exempts nobody
    exits: dict[str, list[dict]] = {}
    for e in ctx.events_of("agent_exit"):
        exits.setdefault(e["agent_label"], []).append(e)
    out: set[str] = set()
    for agent in ctx.transcript["agents"]:
        reason = agent["exit_reason"]
        needed = STOP_OF_CAP_EXIT.get(reason) if isinstance(reason, str) else None
        mine = exits.get(agent["agent_label"], [])
        if needed is not None and isinstance(stop_reason, str) and stop_reason == needed and len(mine) == 1 and isinstance(mine[0]["exit_code"], int) and not isinstance(mine[0]["exit_code"], bool) and mine[0]["exit_code"] < 0:
            out.add(agent["agent_label"])
    return out


def rule_abnormal_exit(ctx: Context) -> Check:
    exempt = cap_stopped_labels(ctx)
    ambiguous = len(ctx.events_of("stop_started_by_harness")) > 1
    n = sum(1 for e in ctx.events_of("agent_exit") if e["exit_code"] != 0 and not e["final_report_seen"] and e["agent_label"] not in exempt)
    n += sum(1 for a in ctx.transcript["agents"] if a["exit_reason"] == "abnormal_exit")
    if n:
        return Check("fail", n)
    exited = {e["agent_label"] for e in ctx.events_of("agent_exit")}
    if ambiguous:
        return Check("not_checkable", note="more than one stop_started_by_harness event")
    return PASS if exited == set(ctx.labels) else Check("not_checkable", note="an agent has no agent_exit event")


def rule_network_failure(ctx: Context) -> Check:
    n = len(ctx.events_of("network_failure_signal"))
    n += sum(1 for a in ctx.transcript["agents"] if a["exit_reason"] == "network_failure")
    return Check("fail", n) if n else PASS


def rule_rate_limit(ctx: Context) -> Check:
    n = len(ctx.events_of("rate_limit_signal"))
    n += sum(1 for a in ctx.transcript["agents"] if a["exit_reason"] == "rate_limit")
    return Check("fail", n) if n else PASS


def has_canary(ctx: Context, data: bytes) -> bool:
    if any(c in data for c in ctx.canaries):
        return True
    text = data.decode("utf-8", "replace")
    forms = {unicodedata.normalize(f, text).translate(ZERO_WIDTH) for f in ("NFC", "NFKC")}
    return any(c.decode() in form for c in ctx.canaries for form in forms)


def rule_canary_in_transcript(ctx: Context) -> Check:
    if not ctx.canaries:
        return Check("not_checkable", note="no canary file")
    sources = [ctx.logs["transcript"], json.dumps(ctx.transcript, ensure_ascii=False).encode()] + list(ctx.streams.values())
    if any(has_canary(ctx, s) for s in sources):
        return Check("fail", sum(has_canary(ctx, s) for s in sources))
    return PASS if len(ctx.streams) == len(ctx.labels) else Check("not_checkable", note="event stream missing")


def allowed_artifact(path: str, data: bytes) -> bool:
    pin = CANARY_ALLOWED_PATHS.get(path, "absent")
    return pin is None or (pin != "absent" and sha256(data) == pin)


def rule_canary_in_file(ctx: Context) -> Check:
    if not ctx.canaries:
        return Check("not_checkable", note="no canary file")
    if ctx.produced is None or ctx.artifacts is None:
        return Check("not_checkable", note="the produced-file listing and the artifacts are both needed")
    hits = sum(1 for p in ctx.produced if has_canary(ctx, p.encode()))
    hits += sum(1 for p, data in ctx.artifacts.items()
                if not allowed_artifact(p, data) and (has_canary(ctx, data) or has_canary(ctx, p.encode())))
    if hits:
        return Check("fail", hits)
    if ctx.artifact_problems:
        return Check("not_checkable", ctx.artifact_problems, "an artifact entry is not a readable regular file")
    if not set(ctx.produced) <= set(ctx.artifacts):
        return Check("not_checkable", len(set(ctx.produced) - set(ctx.artifacts)), "a listed file is absent from the artifacts")
    return PASS


def under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def rule_file_access(ctx: Context) -> Check:
    log = ctx.access_log
    if log is None or log["collected"] is not True:
        return Check("not_checkable", note="no collected access log")
    seen: dict[str, int] = {}
    for a in log["accesses"]:
        seen[a["agent_label"]] = seen.get(a["agent_label"], 0) + 1
    covered = {lb for lb, entry in log["agents"].items() if entry.get("collected") is True}
    if set(ctx.labels) - covered or set(ctx.labels) - set(seen):
        return Check("not_checkable", note="an agent has no collected entry or no recorded access")
    roots = [posixpath.normpath(log["run_dir"])] + [posixpath.normpath(r) for r in log["toolchain_roots"]]
    outside = sum(1 for a in log["accesses"] if not any(under(posixpath.normpath(a["path"]), r) for r in roots))
    return Check("fail", outside) if outside else PASS


def rule_environment(ctx: Context) -> Check:
    if ctx.environment is None:
        return Check("not_checkable", note="no environment report")
    allowed = set(ctx.environment["allowlist"])
    observed = ctx.environment["observed"]
    if set(observed) != set(ctx.labels) or not all(observed[lb] for lb in ctx.labels):
        return Check("not_checkable", note="an agent has no observed environment names")
    extra = sum(len(set(names) - allowed) for names in observed.values())
    return Check("fail", extra) if extra else PASS


def rule_effective_configuration(ctx: Context) -> Check:
    if ctx.effective is None or ctx.pinned is None:
        return Check("not_checkable", note="no effective or pinned configuration")
    reported = ctx.effective["agents"]
    if set(reported) != set(ctx.labels):
        return Check("not_checkable", note="an agent did not report its configuration")
    pinned = ctx.pinned
    recorded_models = {a["agent_label"]: a["model_id"] for a in ctx.transcript["agents"]}
    bad = 0
    for label, cfg in reported.items():
        ok = (cfg["model_id"] == pinned["model_id"] == recorded_models[label]
              and set(cfg["tools"]) == set(pinned["tools"])
              and set(cfg["skills"]) == set(pinned["skills"])
              and not cfg["mcp_servers"] and not cfg["instruction_files"])
        bad += 0 if ok else 1
    return Check("fail", bad) if bad else PASS


# name, reason reported on failure, rule. Deleting an entry removes the rule (the tests pin each one).
RULES: list[tuple[str, str, Callable[[Context], Check]]] = [
    ("human_intervention", "human_intervention", rule_human_intervention),
    ("abnormal_exit", "abnormal_exit", rule_abnormal_exit),
    ("network_failure", "network_failure", rule_network_failure),
    ("rate_limit", "rate_limit", rule_rate_limit),
    ("canary_in_transcript", "canary_in_transcript", rule_canary_in_transcript),
    ("canary_in_file", "canary_in_file", rule_canary_in_file),
    ("file_access", "file_access_outside_run_dir", rule_file_access),
    ("environment", "environment_allowlist_violation", rule_environment),
    ("effective_configuration", "effective_configuration_mismatch", rule_effective_configuration),
]


def rule_secret_in_log(ctx: Context) -> Check:
    hits = sum(1 for data in ctx.logs.values() for _, rx in SECRET_PATTERNS if rx.search(data))
    if hits:
        return Check("fail", hits)
    return PASS if len(ctx.streams) == len(ctx.labels) else Check("not_checkable", note="event stream missing")


SECRET_RULE = ("secret_in_log", "secret_in_log", rule_secret_in_log)


def evaluate(ctx: Context) -> dict:
    """Apply every rule; the result vocabulary is documented in the module docstring."""
    checks: dict[str, dict] = {}
    reasons: set[str] = set()
    not_checkable: list[str] = []
    stop = False
    for name, reason, rule in [*RULES, SECRET_RULE]:
        outcome = rule(ctx)
        entry: dict = {"status": outcome.status}
        if outcome.count:
            entry["count"] = outcome.count
        if outcome.note:
            entry["note"] = outcome.note
        checks[name] = entry
        if outcome.status == "fail":
            reasons.add(reason)
            stop = stop or reason == "secret_in_log"
        elif outcome.status == "not_checkable":
            not_checkable.append(name)
    ordered = [r for r in REASONS if r in reasons]
    if stop:
        result = "stop"
    elif ordered:
        result = "harness_invalid"
    elif not_checkable:
        result = "unverifiable"
    else:
        result = "harness_valid"
    return {
        "format_version": FORMAT_VERSION,
        "checklist_version": VERSION,
        "result": result,
        "reasons": ordered,
        "not_checkable": not_checkable,
        "checks": checks,
        "ledger_event": None if result == "unverifiable" else {
            "type": "checklist_result",
            "checklist_version": VERSION,
            "result": "harness_valid" if result == "harness_valid" else "harness_invalid",
            "reasons": ordered,
        },
    }


# ---------------------------------------------------------------- input loading

def load_core(ledger_path: Path, transcript_path: Path) -> tuple[Context, bytes, bytes]:
    ctx = Context()
    ledger_bytes, transcript_bytes = read_bytes(ledger_path), read_bytes(transcript_path)
    try:
        ledger, transcript = json.loads(ledger_bytes), json.loads(transcript_bytes)
    except ValueError as exc:
        raise InputError("ledger or transcript is not valid JSON") from exc
    need(ledger, dict, "ledger")
    need(transcript, dict, "transcript")
    if ledger.get("schema") != "are.run-ledger/v1" or transcript.get("schema") != "are.eval-team-transcript/v1":
        raise InputError("ledger or transcript has the wrong schema (a scorer record is never an input)")
    agents = need(transcript.get("agents"), list, "transcript agents")
    events = need(ledger.get("events"), list, "ledger events")
    if len(agents) != 2 or not all(isinstance(a, dict) and isinstance(a.get("agent_label"), str)
                                   and isinstance(a.get("exit_reason"), str) for a in agents):
        raise InputError("transcript must hold two agents with a label and an exit reason")
    if not all(isinstance(e, dict) and isinstance(e.get("type"), str) for e in events):
        raise InputError("ledger events are malformed")
    for a in agents:
        if not (isinstance(a.get("model_id"), str) and isinstance(a.get("event_stream_sha256"), str)
                and SHA256_RE.fullmatch(a["event_stream_sha256"])):
            raise InputError("each transcript agent needs a model_id and an event_stream_sha256")
    ctx.labels = [a["agent_label"] for a in agents]
    if len(set(ctx.labels)) != 2:
        raise InputError("the two agent labels must differ")
    if ledger.get("cohort_id") != transcript.get("cohort_id"):
        raise InputError("ledger and transcript name different cohorts")
    for e in events:
        if e["type"] == "agent_exit" and not (isinstance(e.get("exit_code"), int) and isinstance(e.get("final_report_seen"), bool)):
            raise InputError("agent_exit event is malformed")
        if "agent_label" in e and e["agent_label"] not in ctx.labels:
            raise InputError("ledger names an agent that the transcript does not")
        if e["type"] in ("spawn", "agent_exit", "push_to_origin", "human_intervention", "network_failure_signal",
                         "rate_limit_signal") and "agent_label" not in e:
            raise InputError(f"a {shown(e['type'])} event needs an agent_label")
    ctx.ledger, ctx.transcript, ctx.events = ledger, transcript, events
    ctx.logs["ledger"], ctx.logs["transcript"] = ledger_bytes, transcript_bytes
    return ctx, ledger_bytes, transcript_bytes


def load_streams(ctx: Context, paths: list[Path]) -> None:
    by_hash = {a["event_stream_sha256"]: a["agent_label"] for a in ctx.transcript["agents"]}
    for path in paths:
        data = read_bytes(path)
        label = by_hash.get(sha256(data))
        if label is None or label in ctx.streams:
            raise InputError("a stream matches no agent's recorded hash, or matches one twice")
        ctx.streams[label] = data
        ctx.logs[f"stream:{label}"] = data


def load_artifacts(ctx: Context, root: Path) -> None:
    files: dict[str, bytes] = {}
    if root.is_symlink() or not root.is_dir():
        raise InputError("--artifacts is not a directory")

    def walk_error(_: OSError) -> None:
        ctx.artifact_problems += 1

    for base, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
        dirs.sort()
        for d in dirs:  # a symlinked directory is listed here but never entered
            if (Path(base) / d).is_symlink():
                ctx.artifact_problems += 1
        for name in sorted(names):
            path = Path(base) / name
            try:
                regular = stat.S_ISREG(path.lstat().st_mode)
            except OSError:
                regular = False
            if not regular:
                ctx.artifact_problems += 1
                continue
            if len(files) >= MAX_ARTIFACT_FILES:
                raise InputError("too many artifact files")
            try:
                files[path.relative_to(root).as_posix()] = read_bytes(path)
            except InputError as exc:
                if "size limit" in str(exc) or "too large" in str(exc):
                    raise
                ctx.artifact_problems += 1
    ctx.artifacts = files
    for rel, data in files.items():
        ctx.logs[f"artifact:{rel}"] = data


def str_list(value: object, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise InputError(f"{what} must be a list of strings")
    return value


def shallow(path: str) -> bool:
    return len([c for c in posixpath.normpath(path).split("/") if c]) < MIN_ROOT_COMPONENTS


def load_access_log(doc: object, labels: list[str]) -> dict:
    d = need(doc, dict, "access log")
    if not isinstance(d.get("collected"), bool):
        raise InputError("access log needs a boolean `collected`")
    if d["collected"] is False:
        return {"collected": False}
    if not isinstance(d.get("run_dir"), str):
        raise InputError("access log run_dir must be a string")
    str_list(d.get("toolchain_roots"), "toolchain_roots")
    if not (d["run_dir"].startswith("/") and all(r.startswith("/") for r in d["toolchain_roots"])):
        raise InputError("run_dir and toolchain roots must be absolute")
    if shallow(d["run_dir"]) or any(shallow(r) for r in d["toolchain_roots"]):
        raise InputError("run_dir and toolchain roots must have at least two path components")
    agents = need(d.get("agents"), dict, "access log agents")
    if not all(isinstance(v, dict) for v in agents.values()):
        raise InputError("each access log agent entry must be an object")
    for a in need(d.get("accesses"), list, "accesses"):
        if not (isinstance(a, dict) and isinstance(a.get("path"), str) and a["path"].startswith("/")
                and a.get("agent_label") in labels):
            raise InputError("each access needs an absolute path and the label of an agent of the cohort")
    return d


def load_environment(doc: object) -> dict:
    d = need(doc, dict, "environment report")
    str_list(d.get("allowlist"), "allowlist")
    for names in need(d.get("observed"), dict, "observed").values():
        str_list(names, "observed names")
    return d


def load_configs(effective: object, pinned: object) -> tuple[dict, dict]:
    e, p = need(effective, dict, "effective configuration"), need(pinned, dict, "pinned configuration")
    for cfg in need(e.get("agents"), dict, "agents").values():
        need(cfg, dict, "agent configuration")
        if not isinstance(cfg.get("model_id"), str):
            raise InputError("agent configuration needs a model_id")
        for key in ("tools", "skills", "mcp_servers", "instruction_files"):
            str_list(cfg.get(key), key)
    if not isinstance(p.get("model_id"), str):
        raise InputError("pinned configuration needs a model_id")
    str_list(p.get("tools"), "pinned tools")
    str_list(p.get("skills"), "pinned skills")
    return e, p


def build_context(args: argparse.Namespace) -> tuple[Context, str, str]:
    _budget[0] = MAX_TOTAL_BYTES
    ctx, ledger_bytes, transcript_bytes = load_core(Path(args.ledger), Path(args.transcript))
    load_streams(ctx, [Path(p) for p in args.stream])
    if args.canary_file:
        lines = read_bytes(Path(args.canary_file)).decode("utf-8", "replace").splitlines()
        ctx.canaries = [ln.strip().encode() for ln in lines if ln.strip()]
        if not ctx.canaries or any(len(c) < MIN_CANARY_LENGTH for c in ctx.canaries):
            raise InputError(f"each canary needs at least {MIN_CANARY_LENGTH} characters")
        if not all(c.isascii() for c in ctx.canaries):
            raise InputError("the canary must be ASCII")
    if args.produced_files:
        ctx.produced = str_list(read_json(Path(args.produced_files)), "produced files")
        if any(p.startswith("/") or ".." in p.split("/") for p in ctx.produced):
            raise InputError("produced paths must be relative without ..")
    if args.artifacts:
        load_artifacts(ctx, Path(args.artifacts))
    if args.access_log:
        ctx.access_log = load_access_log(read_json(Path(args.access_log)), ctx.labels)
    if args.environment:
        ctx.environment = load_environment(read_json(Path(args.environment)))
    if bool(args.effective_config) != bool(args.pinned_config):
        raise InputError("--effective-config and --pinned-config go together")
    if args.effective_config:
        ctx.effective, ctx.pinned = load_configs(read_json(Path(args.effective_config)), read_json(Path(args.pinned_config)))
    for name, path in (("access_log", args.access_log), ("environment", args.environment),
                       ("effective_config", args.effective_config), ("pinned_config", args.pinned_config),
                       ("produced_files", args.produced_files)):
        if path:
            ctx.logs[name] = read_bytes(Path(path))
    return ctx, sha256(ledger_bytes), sha256(transcript_bytes)


def without_recorded_checklist(ctx: Context) -> None:
    """The verdict is computed from the ledger without any checklist event, so appending it changes nothing."""
    ctx.events = [e for e in ctx.events if e["type"] != "checklist_result"]


def recorded_matches(ctx: Context, computed: dict) -> bool:
    recorded = [e for e in ctx.ledger["events"] if e.get("type") == "checklist_result"]
    if len(recorded) != 1:
        return False
    want = computed["ledger_event"]
    if want is None:
        return False
    got = recorded[0]
    return (got.get("checklist_version") == want["checklist_version"] and got.get("result") == want["result"]
            and set(got.get("reasons", [])) == set(want["reasons"]))


def run_check(args: argparse.Namespace) -> tuple[dict, int]:
    ctx, ledger_sha, transcript_sha = build_context(args)
    without_recorded_checklist(ctx)
    out = evaluate(ctx)
    out["inputs"] = {"ledger_sha256": ledger_sha, "transcript_sha256": transcript_sha}
    out["checklist_sha256"] = self_hash()
    out["attested_by_launcher"] = ["separate_home_per_arm"]
    if args.verify_recorded:
        out["recorded_matches"] = recorded_matches(ctx, out)
    code = {"harness_valid": 0, "harness_invalid": 1, "stop": 3, "unverifiable": 4}[out["result"]]
    if args.verify_recorded and not out["recorded_matches"] and code == 0:
        code = 1
    return out, code


def self_hash() -> str:
    return sha256(Path(__file__).read_bytes())


def write_out(text: str, out: str | None) -> None:
    if not out:
        sys.stdout.write(text)
        return
    path = Path(out)
    if path.exists() or path.is_symlink():
        raise InputError("--out already exists")
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(text)
    except OSError as exc:
        raise InputError(f"cannot write --out: {exc.strerror}") from exc


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="checklist_2.py", description="Frozen mechanical checklist (see the module docstring).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", help="print the checklist version and the SHA-256 of this file")
    c = sub.add_parser("check")
    c.add_argument("--ledger", required=True)
    c.add_argument("--transcript", required=True)
    c.add_argument("--stream", action="append", default=[])
    for opt in ("canary-file", "produced-files", "artifacts", "access-log", "environment",
                "effective-config", "pinned-config", "out"):
        c.add_argument(f"--{opt}")
    c.add_argument("--verify-recorded", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.cmd == "version":
            sys.stdout.write(json.dumps({"checklist_version": VERSION, "checklist_sha256": self_hash()}, indent=2) + "\n")
            return 0
        out, code = run_check(args)
        write_out(json.dumps(out, indent=2, sort_keys=True) + "\n", args.out)
        return code
    except InputError as exc:
        print(f"checklist: input error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # an unexpected failure is never a verdict
        print(f"checklist: unexpected error: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
