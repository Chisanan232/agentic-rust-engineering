"""Collectors and the ledger writer of the comparative experiment's harness (ADR 0009).

Standard library only, no network. Everything here turns raw collector output into the
fields of an `are.run-ledger/v1` document, or builds that document. Nothing here starts an
agent, scores anything or decides whether a run is valid.

Raw formats (the collector executables that write them are planned, not built here):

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
Hostile or odd input is bounded and skipped, never trusted: sizes and counts are capped,
and malformed lines are counted in `skipped`.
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

    def add(self, kind: str, /, **fields: object) -> int:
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


# --- inputs of the frozen checklist and the scorer (formats of checklist.py and score_cohort.py) -----------------------

ABS_PATH_RE = re.compile(r"/[A-Za-z0-9._/@+=:~-]{0,1000}\Z")
ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,100}\Z")
CONFIG_KEYS = ("tools", "skills", "mcp_servers", "instruction_files")


def _names(value: object, pattern: re.Pattern[str], cap: int = 500) -> list[str] | None:
    if not isinstance(value, list) or len(value) > cap or not all(isinstance(v, str) and pattern.match(v) for v in value):
        return None
    return sorted(set(value))


def access_paths(text: str | None, collector: str, agent_label: str) -> list[dict] | None:
    """Absolute paths one wrapper recorded (`cwd` for the cargo shim, `paths` for the rustc wrapper), as access-log rows.

    None when the collector never ran. What it can see is only what cargo and rustc were handed: a file an agent
    opens by any other route (an editor tool, `cat`, a script) is invisible here.
    """
    records, _ = _json_records(text, collector) if text is not None else (None, 0)
    if records is None:
        return None
    out: list[dict] = []
    for rec in records:
        for value in [rec.get("cwd"), *(rec.get("paths") if isinstance(rec.get("paths"), list) else [])]:
            if isinstance(value, str) and ABS_PATH_RE.match(value) and len(out) < 100_000:
                out.append({"agent_label": agent_label, "path": value})
    return out


def _hash_regular(path: str, st: os.stat_result, limit: int) -> str | None:
    """SHA-256 of a regular file read through a checked descriptor; None when the entry is no longer that file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOENT, errno.ENXIO):  # swapped for a link, removed, or a FIFO with no reader
            return None
        raise  # permission and the like: the caller records the entry as unreadable
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or (fst.st_ino, fst.st_dev) != (st.st_ino, st.st_dev):
            return None
        h, left = hashlib.sha256(), limit + 1
        while left > 0:
            chunk = os.read(fd, min(65536, left))
            if not chunk:
                break
            h.update(chunk)
            left -= len(chunk)
        return h.hexdigest()
    finally:
        os.close(fd)


HASH_MAX_BYTES = 8 * 1024 * 1024
MAX_DIFF = 10_000


def snapshot_tree(root: str, cap: int = 200_000, hash_max: int = HASH_MAX_BYTES,
                  before_open: Callable[[str], None] | None = None) -> dict:
    """Snapshot of one watched directory outside the run directory, for the post-run directory diff.

    Per path: mode, inode, size, mtime, ctime and, for a regular file up to `hash_max` bytes, its SHA-256 (a symlink
    records its target text, a directory only mode and inode). ctime cannot be reset from user space, so a restored
    mtime or a same-size edit still shows. A larger file is hashed no further and is listed in `hash_skipped`; it is
    compared by size, inode and ctime only. A file is opened with O_NOFOLLOW and O_NONBLOCK and its descriptor is
    checked (regular file, same device and inode as the lstat) before anything is read, so an entry swapped for a
    symlink or a FIFO between the two calls neither hangs the walk nor is followed: it is recorded as unstable and the
    snapshot is incomplete. `before_open` is a test hook called between the lstat and the open. Errors are handled per entry. The result is `incomplete`, with reasons,
    when anything was skipped, unreadable or capped: an incomplete snapshot is never a clean one.
    """
    entries: dict[str, tuple] = {}
    reasons: set[str] = set()
    skipped: list[str] = []
    stack = [root]
    try:
        os.lstat(root)
    except OSError:
        return {"entries": {}, "incomplete": True, "reasons": ["root_unreadable"], "hash_skipped": []}
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                listing = list(it)
        except OSError:
            reasons.add("directory_unreadable")
            continue
        for e in listing:
            if len(entries) >= cap:
                reasons.add("entry_cap")
                break
            try:
                st = e.stat(follow_symlinks=False)
                mode = st.st_mode
                if stat.S_ISDIR(mode):
                    stack.append(e.path)
                    entries[e.path] = (mode, st.st_ino)
                    continue
                digest: str | None = None
                if stat.S_ISLNK(mode):
                    digest = "link:" + os.readlink(e.path)
                elif stat.S_ISREG(mode) and st.st_size <= hash_max:
                    if before_open:
                        before_open(e.path)
                    digest = _hash_regular(e.path, st, hash_max)
                    if digest is None:
                        reasons.add("entry_changed_during_walk")
                        entries[e.path] = ("unstable",)
                        continue
                elif stat.S_ISREG(mode):
                    skipped.append(e.path)
                entries[e.path] = (mode, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, digest)
            except OSError:
                reasons.add("entry_unreadable")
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


def access_log_doc(run_dir: str, toolchain_roots: list[str], rows: list[dict], covered: list[str], collected: bool) -> dict:
    """The checklist's `--access-log` JSON.

    `collected` is the claim that a file-access collector ran for the whole run; with False the checklist reports the
    isolation check as not checkable. `covered` names the agents the collector saw. Rows are trusted only after shape
    checks.
    """
    if not (ABS_PATH_RE.match(run_dir) and all(ABS_PATH_RE.match(r) for r in toolchain_roots)):
        raise ValueError("access log roots must be absolute paths")
    if not collected:
        return {"collected": False}
    if not all(isinstance(a, str) and TOKEN_RE.match(a) for a in covered):
        raise ValueError("covered agents")
    clean = [{"agent_label": r["agent_label"], "path": r["path"]} for r in rows
             if isinstance(r, dict) and isinstance(r.get("agent_label"), str) and TOKEN_RE.match(r["agent_label"])
             and isinstance(r.get("path"), str) and ABS_PATH_RE.match(r["path"])]
    return {"collected": True, "run_dir": run_dir, "toolchain_roots": list(toolchain_roots),
            "agents": {a: {"collected": True} for a in covered}, "accesses": clean}


def environment_report(allowlist: list[str], observed: dict[str, list[str]]) -> dict:
    """The checklist's `--environment` JSON: variable names only, never values."""
    allowed = _names(allowlist, ENV_NAME_RE)
    seen = {label: _names(names, ENV_NAME_RE) for label, names in observed.items()}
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
        lists = {k: _names(rep.get(k), IDENT_RE) for k in CONFIG_KEYS} if isinstance(rep, dict) else {}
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
