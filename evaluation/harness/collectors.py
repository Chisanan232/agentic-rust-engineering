"""Collectors and the ledger writer of the comparative experiment's harness (ADR 0009).

Standard library only, no network. Everything here turns raw collector output into the
fields of an `are.run-ledger/v1` document, or builds that document. Nothing here starts an
agent, scores anything or decides whether a run is valid.

Raw formats (the cargo shim executable that writes the third is `cargo_shim.py`; the process sampler and the rustc
wrapper are planned, not built here):

- process samples, text: `#collector ps-sampler 1`, then one line per process per tick,
  `<unix_ts> <pid> <ppid> <rss_kib> <cputime>`, `cputime` as `[[dd-]hh:]mm:ss[.cc]`.
- rustc invocations, JSON lines: `{"collector":"rustc-wrapper","version":1}`, then
  `{"crate","args_sha256","metadata"}` per invocation (`metadata` is the `-C metadata` value; optional
  `paths` lists absolute paths in the arguments).
- cargo shim, JSON lines: `{"collector":"cargo-shim","version":1}`, then per invocation
  `{"depth","user_seconds","system_seconds"}`; `cwd`, `lock_events` and `lock_wait_seconds`
  are optional. The shim exports a depth counter to its children, so a cargo run
  started by another cargo run (depth above 0) is ignored for CPU: the outer
  `wait4` already holds its descendants.

The same module builds the inputs of the frozen checklist and of the scorer (access log, environment
names, effective configuration, evidence uses) in the formats those tools read. The access log is partial by
construction: it holds only paths that cargo and rustc were handed plus a post-run directory diff for writes, so
the launcher must not present it as complete unless the owner accepts that gap (see the launcher).

Rule for every metric: an absent collector (no file, no header, no usable line) is
`{"not_measured": true}`; a collector that ran and saw nothing is a measured 0. Cache hit
rate and disk write volume have no collector on this host and are always `not_measured`.
Hostile or odd input is bounded and never trusted: sizes and counts are capped, and anything
skipped or truncated makes the affected metric `not_measured` (a sum over the lines that were
readable would read as a smaller number) and is counted in `skipped` / `truncated`.
"""
from __future__ import annotations

import datetime as dt
import errno
import hashlib
import json
import os
import re
import stat
from typing import Callable

NOT_MEASURED: dict = {"not_measured": True}
MAX_LINES = 200_000
MAX_LINE_CHARS = 4096
MAX_FILES = 2_000_000
MAX_EVENTS = 2000
MAX_SAMPLES = 100_000
MAX_ROWS = MAX_SAMPLES * 64
MAX_ACCESS_ROWS = 100_000
MAX_PATH_CHARS = 4096
MAX_NUMBER = 1e15
MAX_DEPTH = 100
MAX_LOAD_AVERAGE = 100_000  # run-ledger.v1 header bound

TOKEN_RE = re.compile(r"[a-z0-9]{6,32}\Z")
IDENT_RE = re.compile(r"[A-Za-z0-9._+-]{1,100}\Z")
# Tool and skill names as an agent reports them: plugin skills are `plugin:skill` and MCP tools `mcp__server__tool`. No whitespace or control characters.
NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._+:\-]{0,99}\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")
CPUTIME_RE = re.compile(r"(?:(?:(\d{1,4})-)?(\d{1,2}):)?(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?\Z")
# Reasons the frozen checklist may record (the closed set of the run-ledger schema).
CHECKLIST_REASONS = ("canary_in_transcript", "canary_in_file", "file_access_outside_run_dir", "environment_allowlist_violation",
                     "effective_configuration_mismatch", "secret_in_log", "human_intervention", "abnormal_exit", "network_failure", "rate_limit")
UNREPRESENTABLE_PATH = "/unrepresentable-path"  # outside every root: an explicit violation row, never a dropped one


def measure(value: float | int | None) -> dict | float | int:
    """A number, or the not-measured marker. Never a zero stand-in for missing data."""
    if value is None or isinstance(value, bool) or value != value or not 0 <= value <= MAX_NUMBER:
        return dict(NOT_MEASURED)
    return value


def _lines(text: str) -> tuple[list[str], bool]:
    """Bounded lines, and whether the input was cut."""
    lines = text.splitlines()
    return [line[:MAX_LINE_CHARS] for line in lines[:MAX_LINES]], len(lines) > MAX_LINES or any(len(l) > MAX_LINE_CHARS for l in lines[:MAX_LINES])


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not 0 <= value <= MAX_NUMBER:
        return None
    return float(value)


def _json_records(text: str, collector: str) -> tuple[list[dict] | None, int, bool]:
    """(records, skipped, truncated); records is None when the collector never announced itself."""
    lines, truncated = _lines(text)
    try:
        head = json.loads(lines[0]) if lines else None
    except (ValueError, RecursionError):
        head = None
    if not isinstance(head, dict) or head.get("collector") != collector or type(head.get("version")) is not int or head["version"] != 1:
        return None, 0, False
    records, skipped = [], 0
    for line in lines[1:]:
        try:
            rec = json.loads(line)
        except (ValueError, RecursionError):
            rec = None
        if isinstance(rec, dict):
            records.append(rec)
        else:
            skipped += 1
    return records, skipped, truncated


def parse_cputime(text: str) -> float | None:
    """`ps` cumulative CPU time as seconds, or None for anything that is not that shape."""
    m = CPUTIME_RE.match(text)
    if not m:
        return None
    days, hours, minutes, seconds, frac = m.groups()
    total = int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    return total + (int(frac.ljust(3, "0")) / 1000 if frac else 0)


def parse_process_samples(text: str) -> dict:
    """Rows from a ps-sampler log: `{"announced", "rows", "skipped", "truncated"}`; each row is (ts, pid, ppid, rss_bytes, cpu_seconds)."""
    lines, truncated = _lines(text)
    rows: list[tuple[int, int, int, int, float]] = []
    skipped = 0
    announced = bool(lines) and lines[0].strip() == "#collector ps-sampler 1"
    if not announced:
        return {"announced": False, "rows": rows, "skipped": 0, "truncated": False}
    for line in lines[1:]:
        parts = line.split()
        try:
            ts, pid, ppid, rss = (int(p) for p in parts[:4])
            cpu = parse_cputime(parts[4]) if len(parts) == 5 else None
        except ValueError:
            cpu = None
        if len(parts) != 5 or cpu is None or min(ts, pid, ppid, rss) < 0 or rss > 2**40:
            skipped += 1
            continue
        if len(rows) >= MAX_ROWS:
            truncated = True
            break
        rows.append((ts, pid, ppid, rss * 1024, cpu))
    return {"announced": True, "rows": rows, "skipped": skipped, "truncated": truncated}


def aggregate_peak_rss(parsed: dict, root_pids: set[int]) -> tuple[int, int | None]:
    """(ticks that saw an agent process, peak bytes).

    Per tick, sum RSS over the descendants of the agents' root pids, then take the maximum. A tick in which no root pid
    appears says nothing about the agents and is not counted (it would read as a measured zero). Peak is None without such
    a tick, and also when any row was skipped or the input or the tick count was cut: a lower bound is not offered as a
    measurement. A 1 second sampling interval can miss a short peak.
    """
    ticks: dict[int, list[tuple[int, int, int]]] = {}
    duplicate = False
    for ts, pid, ppid, rss, _ in parsed["rows"]:
        tick = ticks.setdefault(ts, [])
        duplicate = duplicate or any(p == pid for p, _, _ in tick)  # two rows for one pid in one tick: which one counts is unknown
        tick.append((pid, ppid, rss))
    ordered = sorted(ticks.items())
    cut = duplicate or parsed.get("skipped", 0) > 0 or parsed.get("truncated", False) or len(ordered) > MAX_SAMPLES
    peak: int | None = None
    seen_ticks = 0
    for _, procs in ordered[:MAX_SAMPLES]:
        children: dict[int, list[int]] = {}
        rss_of = {pid: rss for pid, _, rss in procs}
        for pid, ppid, _ in procs:
            children.setdefault(ppid, []).append(pid)
        roots = [r for r in root_pids if r in rss_of]
        if not roots:
            continue
        seen_ticks += 1
        seen: set[int] = set()
        stack = roots
        while stack:
            pid = stack.pop()
            if pid not in seen:
                seen.add(pid)
                stack.extend(children.get(pid, []))
        total = sum(rss_of[p] for p in seen)
        peak = total if peak is None else max(peak, total)
    return seen_ticks, (None if cut else peak)


def shim_summary(text: str | None) -> dict:
    """Build CPU seconds (outermost cargo invocations only) and lock contention from the cargo-shim log.

    Any skipped record or any truncation makes every measure `not_measured`: the figures would be sums over what could be read.
    """
    records, skipped, truncated = _json_records(text, "cargo-shim") if text is not None else (None, 0, False)
    absent = {"build_cpu_seconds": dict(NOT_MEASURED), "lock_events": dict(NOT_MEASURED), "lock_wait_seconds": dict(NOT_MEASURED), "invocations": dict(NOT_MEASURED)}
    if records is None:
        return {**absent, "skipped": 0, "truncated": False}
    cpu, count, events, waited, lock_ok, nested = 0.0, 0, 0, 0.0, True, 0
    for rec in records:
        user, system, depth = _number(rec.get("user_seconds")), _number(rec.get("system_seconds")), rec.get("depth")
        if user is None or system is None or type(depth) is not int or depth < 0:
            skipped += 1
            continue
        if depth > 0:  # a nested cargo run: its CPU is already inside the outer invocation's wait4
            nested += 1
            continue
        cpu, count = cpu + user + system, count + 1
        ev, wait = rec.get("lock_events"), _number(rec.get("lock_wait_seconds"))
        if isinstance(ev, int) and not isinstance(ev, bool) and 0 <= ev <= MAX_NUMBER and wait is not None:
            events, waited = events + ev, waited + wait
        else:
            lock_ok = False
    if skipped or truncated or (count == 0 and nested):
        return {**absent, "skipped": skipped, "truncated": truncated}  # a log of nested runs only has no outermost run to take CPU from
    return {"build_cpu_seconds": measure(round(cpu, 3)), "invocations": count, "skipped": 0, "truncated": False,
            "lock_events": events if lock_ok else dict(NOT_MEASURED),
            "lock_wait_seconds": measure(round(waited, 3)) if lock_ok else dict(NOT_MEASURED)}


def rustc_summary(text: str | None) -> dict:
    """Compilation count and duplicates: units with an identity seen before, across both agents.

    Identity is (crate, argument hash, -C metadata); a record without metadata is identified by the first two only.
    Skipped records or truncation make the counts `not_measured`.
    """
    records, skipped, truncated = _json_records(text, "rustc-wrapper") if text is not None else (None, 0, False)
    if records is None:
        return {"compilations": dict(NOT_MEASURED), "duplicate_compilations": dict(NOT_MEASURED), "skipped": 0, "truncated": False}
    identities: set[tuple[str, str, str]] = set()
    total = 0
    for rec in records:
        crate, args = rec.get("crate"), rec.get("args_sha256")
        meta = rec.get("metadata", "")
        if not (isinstance(crate, str) and isinstance(args, str) and isinstance(meta, str) and crate and len(crate) <= 200
                and re.fullmatch(r"[0-9a-f]{64}", args) and len(meta) <= 200):
            skipped += 1
            continue
        total += 1
        identities.add((crate, args, meta))
    if skipped or truncated:
        return {"compilations": dict(NOT_MEASURED), "duplicate_compilations": dict(NOT_MEASURED), "skipped": skipped, "truncated": truncated}
    return {"compilations": total, "duplicate_compilations": total - len(identities), "skipped": 0, "truncated": False}


def walk_disk(roots: list[str], max_files: int = MAX_FILES, _stat: Callable | None = None) -> dict:
    """Allocated bytes (st_blocks * 512) under each root: lstat only, symlinks not followed, hard links counted once.

    A root or entry that cannot be read, or a walk that hits the file cap, makes the measure `not_measured` and says why in
    `unreadable` / `truncated`: a partial sum would read as a small number.
    """
    stat_of = _stat or (lambda e: e.stat(follow_symlinks=False))
    seen: set[tuple[int, int]] = set()
    total, files, truncated, unreadable = 0, 0, False, 0
    for root in roots:
        stack = [root]
        try:
            if stat.S_ISLNK(os.lstat(root).st_mode):  # a symlinked root would be listed through its target: refused, not followed
                return {"disk_bytes": dict(NOT_MEASURED), "files": files, "truncated": truncated, "unreadable": unreadable + 1}
        except OSError:
            return {"disk_bytes": dict(NOT_MEASURED), "files": files, "truncated": truncated, "unreadable": unreadable + 1}
        while stack and not truncated:
            try:
                with os.scandir(stack.pop()) as it:
                    entries = list(it)
            except OSError:
                unreadable += 1
                continue
            for entry in entries:
                try:
                    st = stat_of(entry)
                except OSError:
                    unreadable += 1
                    continue
                files += 1
                if files > max_files:
                    truncated = True
                    break
                if (st.st_dev, st.st_ino) not in seen:
                    seen.add((st.st_dev, st.st_ino))
                    total += st.st_blocks * 512
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
    complete = not truncated and not unreadable
    return {"disk_bytes": total if complete else dict(NOT_MEASURED), "files": min(files, max_files), "truncated": truncated, "unreadable": unreadable}


def unsupported_metrics() -> dict:
    """Metrics with no collector on this host: reported as not measured, never as zero."""
    return {"cache_hit_rate": dict(NOT_MEASURED), "disk_write_bytes": dict(NOT_MEASURED)}


def resource_sample_summary(samples_text: str | None, root_pids: set[int], shim_text: str | None) -> dict | None:
    """The ledger fields of a `resource_sample_summary` event, or None when no tick saw an agent (the schema needs at least one)."""
    if samples_text is None:
        return None
    ticks, peak = aggregate_peak_rss(parse_process_samples(samples_text), root_pids)
    if ticks < 1:
        return None
    return {"samples": ticks, "aggregate_peak_rss_bytes": measure(peak), "build_cpu_seconds": shim_summary(shim_text)["build_cpu_seconds"]}


# --- ledger writer -----------------------------------------------------------------------------

EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    "spawn": ("agent_label",),
    "agent_exit": ("agent_label", "exit_code", "final_report_seen"),
    "stop_started_by_harness": ("reason",),
    "owner_stop": (),
    "human_intervention": ("agent_label", "kind"),
    "network_failure_signal": ("agent_label",),
    "rate_limit_signal": ("agent_label",),
    "checklist_result": ("checklist_version", "result", "reasons"),
    "resource_sample_summary": ("samples", "aggregate_peak_rss_bytes", "build_cpu_seconds"),
    "push_to_origin": ("agent_label", "commit"),
}
CACHE_STATES = ("cold", "warm")


class LedgerError(ValueError):
    """An event the ledger schema would refuse; raised at the writer so a bad record is never sealed."""


def utc_text(moment: dt.datetime) -> str:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise LedgerError("clock: a naive datetime would be read as local time")
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_measure(value: object) -> bool:
    if isinstance(value, dict):
        return len(value) == 1 and value.get("not_measured") is True  # `==` would accept 1 and 1.0, which equal True
    return not isinstance(value, bool) and isinstance(value, (int, float)) and _number(value) is not None


def _check_payload(kind: str, f: dict) -> None:
    """The payload rules of run-ledger.v1 that the field-name check alone would miss."""
    if kind == "push_to_origin" and not (isinstance(f["commit"], str) and COMMIT_RE.match(f["commit"])):
        raise LedgerError("commit")
    if kind == "agent_exit" and not (type(f["exit_code"]) is int and -255 <= f["exit_code"] <= 255 and type(f["final_report_seen"]) is bool):
        raise LedgerError("agent_exit")
    if kind == "stop_started_by_harness" and f["reason"] not in ("token_threshold", "time_limit"):
        raise LedgerError("stop reason")
    if kind == "human_intervention" and f["kind"] not in ("message", "approval", "restart", "repair"):
        raise LedgerError("intervention kind")
    if kind == "resource_sample_summary" and not (type(f["samples"]) is int and f["samples"] >= 1
                                                  and _is_measure(f["aggregate_peak_rss_bytes"]) and _is_measure(f["build_cpu_seconds"])):
        raise LedgerError("resource summary: at least one sample and finite measures")
    if kind == "checklist_result":
        reasons = f["reasons"]
        ok = (isinstance(f["checklist_version"], str) and IDENT_RE.match(f["checklist_version"]) and f["result"] in ("harness_valid", "harness_invalid")
              and isinstance(reasons, list) and all(isinstance(r, str) and r in CHECKLIST_REASONS for r in reasons) and len(set(reasons)) == len(reasons)
              and (f["result"] == "harness_invalid") == bool(reasons))
        if not ok:
            raise LedgerError("checklist_result payload")


class Ledger:
    """Append-only `are.run-ledger/v1` writer. `at` is the harness clock and never decreases."""

    def __init__(self, case_id: str, cohort_id: str, host_machine_class: str, load_average: float, cache_state: str,
                 clock: Callable[[], dt.datetime]) -> None:
        if not IDENT_RE.match(case_id) or not TOKEN_RE.match(cohort_id) or not IDENT_RE.match(host_machine_class):
            raise LedgerError("identifier")
        if cache_state not in CACHE_STATES or _number(load_average) is None or load_average > MAX_LOAD_AVERAGE:
            raise LedgerError("header")
        self._clock = clock
        self._last = ""
        self.doc: dict = {"schema": "are.run-ledger/v1", "case_id": case_id, "cohort_id": cohort_id,
                          "header": {"host_machine_class": host_machine_class, "load_average_at_start": load_average,
                                     "cache_state": cache_state}, "events": []}

    def add(self, kind: str, /, **fields: object) -> int:
        """Append one event; returns its index (the scorer record points at the checklist event by index)."""
        if kind not in EVENT_FIELDS or set(fields) != set(EVENT_FIELDS[kind]):
            raise LedgerError(f"fields of {kind}")
        if len(self.doc["events"]) >= MAX_EVENTS:
            raise LedgerError("too many events")
        label = fields.get("agent_label")
        if label is not None and not (isinstance(label, str) and TOKEN_RE.match(label)):
            raise LedgerError("agent_label")
        _check_payload(kind, fields)
        fields = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in fields.items()}  # no caller-owned reference is stored
        at = max(utc_text(self._clock()), self._last)
        self._last = at
        self.doc["events"].append({"at": at, "type": kind, **fields})
        return len(self.doc["events"]) - 1


def encode(doc: dict) -> bytes:
    """The stored bytes of a record; the hashes in a cohort's files are over exactly these bytes. NaN and infinity are refused."""
    return (json.dumps(doc, indent=2, allow_nan=False) + "\n").encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- inputs of the frozen checklist and the scorer (formats of checklist_2.py, which reads the same inputs as checklist.py, and score_cohort.py) -----------------------

ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,100}\Z")
CONFIG_KEYS = ("tools", "skills", "mcp_servers", "instruction_files")


def valid_path(value: object) -> bool:
    """An absolute path the checklist can read: any characters (spaces and non-ASCII included) except NUL, bounded length."""
    return isinstance(value, str) and value.startswith("/") and len(value) <= MAX_PATH_CHARS and "\0" not in value


def _names(value: object, pattern: re.Pattern[str], cap: int = 500) -> list[str] | None:
    if not isinstance(value, list) or len(value) > cap or not all(isinstance(v, str) and pattern.match(v) for v in value):
        return None
    return sorted(set(value))


def access_paths(text: str | None, collector: str, agent_label: str) -> dict | None:
    """Access-log rows from one wrapper's log (`cwd` for the cargo shim, `paths` for the rustc wrapper), or None if it never ran.

    A value that cannot be represented as a path row (not absolute, too long, NUL, wrong type) becomes an explicit
    violation row (`UNREPRESENTABLE_PATH`, outside every root), never a dropped one; a skipped line or a row past the cap
    sets `incomplete`, which must leave the log uncollected. What this can see is only what cargo and rustc were handed.
    """
    records, skipped, truncated = _json_records(text, collector) if text is not None else (None, 0, False)
    if records is None:
        return None
    rows: list[dict] = []
    incomplete = bool(skipped or truncated)
    where = "cwd" if collector == "cargo-shim" else "paths"  # the field that says where an invocation ran or what it touched
    for rec in records:
        if where not in rec:
            incomplete = True  # an invocation that records nothing about where it ran leaves a gap, not a clean row
        values = [rec["cwd"]] if "cwd" in rec else []
        if "paths" in rec:
            values += rec["paths"] if isinstance(rec["paths"], list) else [rec["paths"]]
        for value in values:
            if len(rows) >= MAX_ACCESS_ROWS:
                incomplete = True
                break
            rows.append({"agent_label": agent_label, "path": value if valid_path(value) else UNREPRESENTABLE_PATH})
    return {"rows": rows, "incomplete": incomplete}


HASH_MAX_BYTES = 8 * 1024 * 1024
HASH_BUDGET_BYTES = 512 * 1024 * 1024
MAX_DIFF = 10_000
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NOCTTY | os.O_NONBLOCK
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
_SWAPPED = (errno.ELOOP, errno.ENOENT, errno.ENOTDIR)  # the entry is no longer what lstat saw: a link, gone, or not a directory


def _hash_regular(name: str, st: os.stat_result, limit: int, dir_fd: int | None = None) -> str | None:
    """SHA-256 of a regular file read through a checked descriptor; None when the entry is no longer that file.

    Opened relative to its directory descriptor with O_NOFOLLOW, then checked (regular, same device and inode as the lstat,
    at most `limit` bytes, same size and ctime after the read) so a swapped, growing or special entry is refused, never
    followed or waited for. Permission errors propagate to the caller as unreadable.
    """
    try:
        fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno in _SWAPPED:
            return None
        raise
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or (fst.st_ino, fst.st_dev) != (st.st_ino, st.st_dev):
            return None
        if (fst.st_size, fst.st_ctime_ns) != (st.st_size, st.st_ctime_ns):
            return None  # changed between the listing and the open
        h, read = hashlib.sha256(), 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            read += len(chunk)
            if read > limit:
                return None  # larger than it was when listed
            h.update(chunk)
        after = os.fstat(fd)
        if (after.st_size, after.st_ctime_ns) != (fst.st_size, fst.st_ctime_ns):
            return None  # changed while being read
        return h.hexdigest()
    finally:
        os.close(fd)


def snapshot_tree(root: str, cap: int = 200_000, hash_max: int = HASH_MAX_BYTES, hash_budget: int = HASH_BUDGET_BYTES,
                  before_open: Callable[[str], None] | None = None) -> dict:
    """Snapshot of one watched directory outside the run directory, for the post-run directory diff.

    Per path: mode, inode, size, mtime, ctime and, for a regular file within `hash_max` bytes and the total `hash_budget`, its
    SHA-256 (a symlink records its target text, a directory only mode and inode). ctime cannot be reset from user space, so a
    restored mtime or a same-size edit still shows. A file over either limit is listed in `hash_skipped` and compared by size,
    inode and ctime only. Every directory is opened with O_NOFOLLOW|O_DIRECTORY, checked against its lstat inode and listed by
    descriptor, and files are opened relative to that descriptor, so an entry swapped for a symlink or a FIFO between the
    lstat and the open is neither followed nor waited for: it is recorded as unstable. A symlinked root is refused.
    `before_open` is a test hook called between a lstat and the open. The result is `incomplete`, with reasons, when anything was
    skipped, unreadable, capped or unstable: an incomplete snapshot is never a clean one.
    """
    entries: dict[str, tuple] = {}
    reasons: set[str] = set()
    skipped: list[str] = []
    budget = [hash_budget]
    try:
        rst = os.lstat(root)
    except OSError:
        return {"entries": {}, "incomplete": True, "reasons": ["root_unreadable"], "hash_skipped": []}
    if not stat.S_ISDIR(rst.st_mode):
        return {"entries": {}, "incomplete": True, "reasons": ["root_not_a_directory"], "hash_skipped": []}

    def scan(path: str, ino_dev: tuple[int, int], parent_fd: int | None, name: str, depth: int) -> None:
        if depth > MAX_DEPTH:
            reasons.add("depth_cap")
            return
        if before_open:
            before_open(path)
        try:
            fd = os.open(name if parent_fd is not None else path, _DIR_FLAGS, dir_fd=parent_fd)
        except OSError as exc:
            reasons.add("entry_changed_during_walk" if exc.errno in _SWAPPED else "directory_unreadable")
            entries[path] = ("unstable",)
            return
        try:
            fst = os.fstat(fd)
            if (fst.st_ino, fst.st_dev) != ino_dev:
                reasons.add("entry_changed_during_walk")
                entries[path] = ("unstable",)
                return
            with os.scandir(fd) as it:
                listing = list(it)
            for e in listing:
                full = os.path.join(path, e.name)
                if len(entries) >= cap:
                    reasons.add("entry_cap")
                    return
                try:
                    st = e.stat(follow_symlinks=False)
                    mode = st.st_mode
                    if stat.S_ISDIR(mode):
                        entries[full] = (mode, st.st_ino)
                        scan(full, (st.st_ino, st.st_dev), fd, e.name, depth + 1)
                        continue
                    digest: str | None = None
                    if stat.S_ISLNK(mode):
                        digest = "link:" + os.readlink(e.name, dir_fd=fd)
                    elif stat.S_ISREG(mode):
                        if st.st_size <= hash_max and st.st_size <= budget[0]:
                            if before_open:
                                before_open(full)
                            digest = _hash_regular(e.name, st, hash_max, dir_fd=fd)
                            if digest is None:
                                reasons.add("entry_changed_during_walk")
                                entries[full] = ("unstable",)
                                continue
                            budget[0] -= st.st_size
                        else:
                            skipped.append(full)
                            if st.st_size <= hash_max:
                                reasons.add("hash_budget")
                    entries[full] = (mode, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, digest)
                except OSError:
                    reasons.add("entry_unreadable")
        except OSError:
            reasons.add("directory_unreadable")
        finally:
            os.close(fd)

    scan(root, (rst.st_ino, rst.st_dev), None, root, 0)
    if skipped:
        reasons.add("hash_skipped")
    return {"entries": entries, "incomplete": bool(reasons), "reasons": sorted(reasons), "hash_skipped": sorted(skipped)[:MAX_DIFF]}


def changed_outside(before: dict, after: dict) -> dict:
    """Paths that differ between two snapshots, plus whether the answer can be trusted.

    `incomplete` is true if either snapshot was incomplete or the list itself was capped; an empty `changed` with
    `incomplete` true means "not known", and the launcher must not offer it as evidence of no write. A write is
    visible, a read is not.
    """
    b, a = before["entries"], after["entries"]
    changed = sorted(p for p in b.keys() | a.keys() if b.get(p) != a.get(p))
    reasons = set(before["reasons"]) | set(after["reasons"])
    if len(changed) > MAX_DIFF:
        reasons.add("diff_cap")
    return {"changed": changed[:MAX_DIFF], "incomplete": bool(reasons), "reasons": sorted(reasons)}


def access_log_doc(run_dir: str, toolchain_roots: list[str], rows: list[dict], covered: list[str], collected: bool,
                   diffs: list[dict] | None = None, wrappers: list[dict | None] | None = None) -> dict:
    """The checklist's `--access-log` JSON (checklist-1 and checklist-2 require every access to carry the label of an agent of the cohort).

    `collected` is the claim that a file-access collector ran for the whole run; with False the checklist reports the
    isolation check as not checkable. `covered` names the agents the collector saw. A row that cannot be represented becomes an
    explicit violation row, never a dropped one. A directory diff cannot say which agent wrote, so each changed path becomes a row
    for every covered agent (conservative). `wrappers` are `access_paths()` results: their rows are added, and an absent or
    incomplete one, an incomplete diff, no agent to attribute to, or more rows than the cap forces `collected` false, because
    "not known" must never read as "clean".
    """
    if not (valid_path(run_dir) and all(valid_path(r) for r in toolchain_roots)):
        raise ValueError("access log roots must be absolute paths")
    if not all(isinstance(a, str) and TOKEN_RE.match(a) for a in covered):
        raise ValueError("covered agents")
    out: list[dict] = []

    def add(label: object, path: object) -> None:
        if len(out) > MAX_ACCESS_ROWS:
            return  # over the cap already: the log is not collected, and no further row is built or multiplied by the covered agents
        shown = path if valid_path(path) else UNREPRESENTABLE_PATH
        for who in ([label] if isinstance(label, str) and label in covered else covered):  # an unknown label is every agent's
            out.append({"agent_label": who, "path": shown})

    for r in rows:
        add(r.get("agent_label") if isinstance(r, dict) else None, r.get("path") if isinstance(r, dict) else None)
    for d in diffs or []:
        collected = collected and not d["incomplete"]
        for p in d["changed"]:
            add(None, p)
    for w in wrappers or []:
        if w is None or w["incomplete"]:
            collected = False
        else:
            for r in w["rows"]:
                add(r["agent_label"], r["path"])
    if not collected or not covered or len(out) > MAX_ACCESS_ROWS:
        return {"collected": False}
    return {"collected": True, "run_dir": run_dir, "toolchain_roots": list(toolchain_roots),
            "agents": {a: {"collected": True} for a in covered}, "accesses": out}


def environment_report(allowlist: list[str], observed: dict[str, list[str] | None]) -> dict:
    """The checklist's `--environment` JSON: variable names only, never values.

    An agent with no observation (`None`) is left out of `observed`, so the checklist cannot read it as clean.
    """
    allowed = _names(allowlist, ENV_NAME_RE)
    seen = {label: _names(names, ENV_NAME_RE) for label, names in observed.items() if names is not None}
    if allowed is None or any(v is None or not TOKEN_RE.match(k) for k, v in seen.items()):
        raise ValueError("environment names")
    return {"allowlist": allowed, "observed": seen}


def effective_config(reports: dict[str, dict]) -> dict:
    """The checklist's `--effective-config` JSON from what each agent reported at start (init event).

    A report missing any field is refused here, so the checklist sees the agent as not reporting
    (and says unverifiable) rather than reading an empty list as a clean configuration.
    """
    agents: dict[str, dict] = {}
    for label, rep in reports.items():
        model = rep.get("model_id") if isinstance(rep, dict) else None
        lists = {k: _names(rep.get(k), NAME_RE) for k in CONFIG_KEYS} if isinstance(rep, dict) else {}
        if not (TOKEN_RE.match(label) and isinstance(model, str) and IDENT_RE.match(model) and lists and None not in lists.values()):
            raise ValueError("effective configuration")
        agents[label] = {"model_id": model, **lists}
    return {"agents": agents}


def evidence_uses_doc(uses: list[dict]) -> dict:
    """The scorer's `--evidence-uses` JSON: commit identity at each use of another agent's evidence."""
    out = []
    for u in uses:
        ok = (isinstance(u, dict) and all(isinstance(u.get(k), str) for k in ("agent_label", "at", "evidence_agent_label", "evidence_commit"))
              and TOKEN_RE.match(u["agent_label"]) and TOKEN_RE.match(u["evidence_agent_label"]) and COMMIT_RE.match(u["evidence_commit"]))
        if not ok:
            raise ValueError("evidence use")
        row = {k: u[k] for k in ("agent_label", "at", "evidence_agent_label", "evidence_commit")}
        if isinstance(u.get("receipt_applicable"), bool):
            row["receipt_applicable"] = u["receipt_applicable"]
        out.append(row)
    return {"uses": out}
