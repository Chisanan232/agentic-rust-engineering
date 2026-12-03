"""Collectors and the ledger writer of the comparative experiment's harness (ADR 0009).

Standard library only, no network. Everything here turns raw collector output into the
fields of an `are.run-ledger/v1` document, or builds that document. Nothing here starts an
agent, scores anything or decides whether a run is valid.

Raw formats (the collector executables that write them are planned, not built here):

- process samples, text: `#collector ps-sampler 1`, then one line per process per tick,
  `<unix_ts> <pid> <ppid> <rss_kib> <cputime>`, `cputime` as `[[dd-]hh:]mm:ss[.cc]`.
- rustc invocations, JSON lines: `{"collector":"rustc-wrapper","version":1}`, then
  `{"crate","args_sha256","metadata"}` per invocation (`metadata` is the `-C metadata` value).
- cargo shim, JSON lines: `{"collector":"cargo-shim","version":1}`, then per invocation
  `{"depth","user_seconds","system_seconds"}`; `lock_events` and `lock_wait_seconds`
  are optional. The shim exports a depth counter to its children, so a cargo run
  started by another cargo run (depth above 0) is ignored for CPU: the outer
  `wait4` already holds its descendants.

Rule for every metric: an absent collector (no file, no header, no usable line) is
`{"not_measured": true}`; a collector that ran and saw nothing is a measured 0. Cache hit
rate and disk write volume have no collector on this host and are always `not_measured`.
Hostile or odd input is bounded and skipped, never trusted: sizes and counts are capped,
and malformed lines are counted in `skipped`.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from typing import Callable

NOT_MEASURED: dict = {"not_measured": True}
MAX_LINES = 200_000
MAX_LINE_CHARS = 4096
MAX_FILES = 2_000_000
MAX_EVENTS = 2000
MAX_SAMPLES = 100_000
MAX_NUMBER = 1e15

TOKEN_RE = re.compile(r"[a-z0-9]{6,32}\Z")
IDENT_RE = re.compile(r"[A-Za-z0-9._+-]{1,100}\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")
CPUTIME_RE = re.compile(r"(?:(?:(\d{1,4})-)?(\d{1,2}):)?(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?\Z")


def measure(value: float | int | None) -> dict | float | int:
    """A number, or the not-measured marker. Never a zero stand-in for missing data."""
    if value is None or isinstance(value, bool) or value != value or not 0 <= value <= MAX_NUMBER:
        return dict(NOT_MEASURED)
    return value


def _lines(text: str) -> list[str]:
    return [line[:MAX_LINE_CHARS] for line in text.splitlines()[:MAX_LINES]]


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not 0 <= value <= MAX_NUMBER:
        return None
    return float(value)


def _json_records(text: str, collector: str) -> tuple[list[dict] | None, int]:
    """Records after a matching header line; `None` when the collector never announced itself."""
    lines = _lines(text)
    try:
        head = json.loads(lines[0]) if lines else None
    except ValueError:
        head = None
    if not isinstance(head, dict) or head.get("collector") != collector or head.get("version") != 1:
        return None, 0
    records, skipped = [], 0
    for line in lines[1:]:
        try:
            rec = json.loads(line)
        except ValueError:
            rec = None
        if isinstance(rec, dict):
            records.append(rec)
        else:
            skipped += 1
    return records, skipped


def parse_cputime(text: str) -> float | None:
    """`ps` cumulative CPU time as seconds, or None for anything that is not that shape."""
    m = CPUTIME_RE.match(text)
    if not m:
        return None
    days, hours, minutes, seconds, frac = m.groups()
    total = int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    return total + (int(frac.ljust(3, "0")) / 1000 if frac else 0)


def parse_process_samples(text: str) -> dict:
    """Rows from a ps-sampler log: `{"announced", "rows", "skipped"}`; each row is (ts, pid, ppid, rss_bytes, cpu_seconds)."""
    lines = _lines(text)
    rows: list[tuple[int, int, int, int, float]] = []
    skipped = 0
    announced = bool(lines) and lines[0].strip() == "#collector ps-sampler 1"
    if not announced:
        return {"announced": False, "rows": rows, "skipped": 0}
    for line in lines[1:]:
        parts = line.split()
        try:
            ts, pid, ppid, rss = (int(p) for p in parts[:4])
            cpu = parse_cputime(parts[4]) if len(parts) == 5 else None
        except ValueError:
            cpu = None
        if len(parts) != 5 or cpu is None or min(ts, pid, ppid, rss) < 0 or rss > 2**40 or len(rows) >= MAX_SAMPLES * 64:
            skipped += 1
            continue
        rows.append((ts, pid, ppid, rss * 1024, cpu))
    return {"announced": True, "rows": rows, "skipped": skipped}


def aggregate_peak_rss(parsed: dict, root_pids: set[int]) -> tuple[int, int | None]:
    """(tick count, peak bytes). Per tick, sum RSS over the descendants of the agents' root pids, then take the maximum.

    A 1 second sampling interval can miss a short peak, so this is a lower bound. Peak is None without a tick.
    """
    ticks: dict[int, list[tuple[int, int, int]]] = {}
    for ts, pid, ppid, rss, _ in parsed["rows"]:
        ticks.setdefault(ts, []).append((pid, ppid, rss))
    ticks = dict(list(sorted(ticks.items()))[:MAX_SAMPLES])
    peak: int | None = None
    for procs in ticks.values():
        children: dict[int, list[int]] = {}
        rss_of = {pid: rss for pid, _, rss in procs}
        for pid, ppid, _ in procs:
            children.setdefault(ppid, []).append(pid)
        seen: set[int] = set()
        stack = [r for r in root_pids if r in rss_of]
        while stack:
            pid = stack.pop()
            if pid not in seen:
                seen.add(pid)
                stack.extend(children.get(pid, []))
        total = sum(rss_of[p] for p in seen)
        peak = total if peak is None else max(peak, total)
    return len(ticks), peak


def shim_summary(text: str | None) -> dict:
    """Build CPU seconds (outermost cargo invocations only) and lock contention from the cargo-shim log."""
    records, skipped = _json_records(text, "cargo-shim") if text is not None else (None, 0)
    if records is None:
        return {"build_cpu_seconds": dict(NOT_MEASURED), "lock_events": dict(NOT_MEASURED),
                "lock_wait_seconds": dict(NOT_MEASURED), "invocations": dict(NOT_MEASURED), "skipped": 0}
    cpu, count, events, waited, lock_ok = 0.0, 0, 0, 0.0, True
    for rec in records:
        user, system, depth = _number(rec.get("user_seconds")), _number(rec.get("system_seconds")), rec.get("depth")
        if user is None or system is None or type(depth) is not int or depth < 0:
            skipped += 1
            continue
        if depth > 0:  # a nested cargo run: its CPU is already inside the outer invocation's wait4
            continue
        cpu, count = cpu + user + system, count + 1
        ev, wait = rec.get("lock_events"), _number(rec.get("lock_wait_seconds"))
        if isinstance(ev, int) and not isinstance(ev, bool) and 0 <= ev <= MAX_NUMBER and wait is not None:
            events, waited = events + ev, waited + wait
        else:
            lock_ok = False
    return {"build_cpu_seconds": measure(round(cpu, 3)), "invocations": count, "skipped": skipped,
            "lock_events": events if lock_ok else dict(NOT_MEASURED),
            "lock_wait_seconds": measure(round(waited, 3)) if lock_ok else dict(NOT_MEASURED)}


def rustc_summary(text: str | None) -> dict:
    """Compilation count and duplicates: units with an identity seen before, across both agents.

    Identity is (crate, argument hash, -C metadata); a record without metadata is identified by the first two only.
    """
    records, skipped = _json_records(text, "rustc-wrapper") if text is not None else (None, 0)
    if records is None:
        return {"compilations": dict(NOT_MEASURED), "duplicate_compilations": dict(NOT_MEASURED), "skipped": 0}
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
    return {"compilations": total, "duplicate_compilations": total - len(identities), "skipped": skipped}


def walk_disk(roots: list[str], max_files: int = MAX_FILES) -> dict:
    """Allocated bytes (st_blocks * 512) under each root: lstat only, symlinks not followed, hard links counted once.

    A root that cannot be read makes the whole measure not_measured: a partial sum would read as a small number.
    """
    seen: set[tuple[int, int]] = set()
    total, files, truncated = 0, 0, False
    for root in roots:
        stack = [root]
        try:
            os.lstat(root)
        except OSError:
            return {"disk_bytes": dict(NOT_MEASURED), "files": files, "truncated": truncated}
        while stack and not truncated:
            try:
                with os.scandir(stack.pop()) as it:
                    entries = list(it)
            except OSError:
                return {"disk_bytes": dict(NOT_MEASURED), "files": files, "truncated": truncated}
            for entry in entries:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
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
    return {"disk_bytes": dict(NOT_MEASURED) if truncated else total, "files": min(files, max_files), "truncated": truncated}


def unsupported_metrics() -> dict:
    """Metrics with no collector on this host: reported as not measured, never as zero."""
    return {"cache_hit_rate": dict(NOT_MEASURED), "disk_write_bytes": dict(NOT_MEASURED)}


def resource_sample_summary(samples_text: str | None, root_pids: set[int], shim_text: str | None) -> dict | None:
    """The ledger fields of a `resource_sample_summary` event, or None when no tick was sampled (the schema needs at least one)."""
    if samples_text is None:
        return None
    ticks, peak = aggregate_peak_rss(parse_process_samples(samples_text), root_pids)
    if ticks < 1:
        return None
    return {"samples": ticks, "aggregate_peak_rss_bytes": measure(peak),
            "build_cpu_seconds": shim_summary(shim_text)["build_cpu_seconds"]}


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
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ledger:
    """Append-only `are.run-ledger/v1` writer. `at` is the harness clock and never decreases."""

    def __init__(self, case_id: str, cohort_id: str, host_machine_class: str, load_average: float, cache_state: str,
                 clock: Callable[[], dt.datetime]) -> None:
        if not IDENT_RE.match(case_id) or not TOKEN_RE.match(cohort_id) or not IDENT_RE.match(host_machine_class):
            raise LedgerError("identifier")
        if cache_state not in CACHE_STATES or _number(load_average) is None:
            raise LedgerError("header")
        self._clock = clock
        self._last = ""
        self.doc: dict = {"schema": "are.run-ledger/v1", "case_id": case_id, "cohort_id": cohort_id,
                          "header": {"host_machine_class": host_machine_class, "load_average_at_start": load_average,
                                     "cache_state": cache_state}, "events": []}

    def add(self, kind: str, **fields: object) -> int:
        """Append one event; returns its index (the scorer record points at the checklist event by index)."""
        if kind not in EVENT_FIELDS or set(fields) != set(EVENT_FIELDS[kind]):
            raise LedgerError(f"fields of {kind}")
        if len(self.doc["events"]) >= MAX_EVENTS:
            raise LedgerError("too many events")
        label = fields.get("agent_label")
        if label is not None and not (isinstance(label, str) and TOKEN_RE.match(label)):
            raise LedgerError("agent_label")
        if kind == "push_to_origin" and not (isinstance(fields["commit"], str) and COMMIT_RE.match(fields["commit"])):
            raise LedgerError("commit")
        if kind == "agent_exit" and not (type(fields["exit_code"]) is int and -255 <= fields["exit_code"] <= 255
                                         and type(fields["final_report_seen"]) is bool):
            raise LedgerError("agent_exit")
        if kind == "stop_started_by_harness" and fields["reason"] not in ("token_threshold", "time_limit"):
            raise LedgerError("stop reason")
        if kind == "resource_sample_summary" and not (type(fields["samples"]) is int and fields["samples"] >= 1):
            raise LedgerError("a resource summary needs at least one sample")
        at = max(utc_text(self._clock()), self._last)
        self._last = at
        self.doc["events"].append({"at": at, "type": kind, **fields})
        return len(self.doc["events"]) - 1


def encode(doc: dict) -> bytes:
    """The stored bytes of a record; the hashes in a cohort's files are over exactly these bytes."""
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
