#!/usr/bin/env python3
"""Count compilations, fresh units and lock waits in saved Cargo build logs.

Optional, local, read-only, standard library only; no network, no subprocess, no clock.
It never runs cargo: you give it the saved terminal output of one or more `cargo build`
runs (for the best result `cargo build -v`, one log per agent) and it prints one JSON report.
It is a fact reader over text: it measures nothing itself and never prints PASS.

Usage:
  build_log_metrics.py --log LABEL=FILE [--log LABEL=FILE]... [--max-bytes N]

LABEL is 1 to 64 characters from [A-Za-z0-9._-], starting with a letter, digit or
underscore, and unique. At most 8 logs. A log is a regular file (a symlink is refused), at most
--max-bytes (default 8 MiB, at most 64 MiB); ANSI colour codes are removed first. No path from the
log is printed; units are named by crate name, version and compiler metadata hash.

Lines read (Cargo's terminal wording; `Compiling`, `Running` and `Fresh` were seen in real Cargo 1.99.1
captures of a lib crate and of a lib+bin package, `Blocking` comes from Cargo's documented output and is NOT_VERIFIED on a real log):
  `Compiling NAME vVERSION (SOURCE)`   a package was compiled (a package with a lib and a bin prints one
                                       Compiling line and has two compiler calls)
  `Running `... rustc --crate-name NAME ... -C metadata=HASH ...``  (-v only) the compiler call;
                                       the metadata hash is the unit's identity. A Running line is
                                       matched to the oldest unmatched Compiling line of the same crate; further
                                       calls of a crate already seen are kept as extra compiler calls (a lib+bin
                                       package; a test, bench or example target of the same package is counted the same way,
                                       and is not told apart).
  `Fresh NAME vVERSION (SOURCE)`       (-v only) a unit that was reused, not compiled
  `Blocking waiting for file lock on ...`  a wait for a build-directory or package-cache lock
Everything else is ignored and counted in `ignored_lines`.

Report per log and in `totals`:
  compiled_units          Compiling lines (packages)
  compiler_calls          compiler calls with a metadata hash (extra calls of the same package included);
                          null when the log has none (no -v), which means unknown, not zero
  fresh_units             Fresh lines; null when the log has no Fresh line (needs -v)
  cache_hit_rate          fresh / (fresh + compiled); null unless fresh_units is not null
  duplicate_compilations  compilations of an identity already compiled earlier, over all logs in
                          the order given; identity is `metadata` (exact) when every Compiling line
                          has a matching Running line, else `name_version` (approximate: the same
                          crate built with other features or flags would be miscounted)
  lock_wait_events        number of Blocking lines
  lock_wait_seconds       always null: Cargo prints no timestamp, so the wait time is NOT_VERIFIED
`identity` is `metadata`, `name_version` or `none` (no Compiling line); one Compiling line without a
compiler line (no -v, or a library target renamed away from its package name) makes it `name_version` for
all logs, and `units_without_compiler_line` counts them per log. Whether the metadata hash is the same for the
same unit built from two different checkouts is NOT_VERIFIED (it was not tested), so a duplicate
across checkouts may be missed.

State (a fact reader): PARSED (the file was read and had at least one recognised line),
NOT_VERIFIED (read, nothing recognised, or a field is a lower bound: see `notes`), ERROR (missing,
not a regular file, a symlink, empty, over --max-bytes, or not text). Exit status of this tool:
0 a report was written (read each `state`), 2 usage error with no report.

Does NOT prove: that the log is complete, that a Fresh line means the cache of any tool (it means
Cargo's own fingerprint matched), CPU time, memory or disk use, or that another Cargo version prints
the same wording. Without -v there are no Fresh lines, so the cache hit rate is unavailable.
By-hand fallback: count `Compiling` and `Fresh` lines with a text search and say so.
"""
from __future__ import annotations

import json
import os
import re
import sys

FORMAT = "are.build-log-metrics/v1"
LABEL_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}\Z")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
COMPILING_RE = re.compile(r"^\s*Compiling ([A-Za-z0-9_.+-]{1,80}) v(\S{1,60})(?: \(.*\))?\s*$")
FRESH_RE = re.compile(r"^\s*Fresh ([A-Za-z0-9_.+-]{1,80}) v(\S{1,60})(?: \(.*\))?\s*$")
RUNNING_RE = re.compile(r"^\s*Running `")
RUSTC_CRATE_RE = re.compile(r" --crate-name ([A-Za-z0-9_]{1,80})(?: |$)")
METADATA_RE = re.compile(r" -C metadata=([0-9a-f]{8,32})(?: |$)")
BLOCKING_RE = re.compile(r"^\s*Blocking waiting for file lock on ")
MAX_LOGS = 8
MAX_LINE = 65536  # longer lines are ignored; a real compiler line grows with the number of --extern flags
DEFAULT_BYTES, HARD_BYTES = 8 * 1024 * 1024, 64 * 1024 * 1024


class UsageError(Exception):
    pass


def parse_args(argv: list[str]) -> tuple[list[tuple[str, str]], int]:
    logs: list[tuple[str, str]] = []
    max_bytes = DEFAULT_BYTES
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg not in ("--log", "--max-bytes"):
            raise UsageError(f"unknown argument {arg}")
        if i + 1 >= len(argv):
            raise UsageError(f"{arg} needs a value")
        value = argv[i + 1]
        i += 2
        if arg == "--log":
            label, sep, path = value.partition("=")
            if not sep or not path or not LABEL_RE.match(label):
                raise UsageError("--log needs LABEL=FILE with a valid label")
            if any(label == l for l, _ in logs):
                raise UsageError(f"duplicate label {label}")
            logs.append((label, path))
        else:
            if not (value.isascii() and value.isdigit() and len(value) <= 9) or not 1 <= int(value) <= HARD_BYTES:
                raise UsageError(f"--max-bytes must be 1 to {HARD_BYTES}")
            max_bytes = int(value)
    if not logs:
        raise UsageError("at least one --log is required")
    if len(logs) > MAX_LOGS:
        raise UsageError(f"at most {MAX_LOGS} logs")
    return logs, max_bytes


def read_log(path: str, max_bytes: int) -> tuple[str | None, str]:
    """Return (text, error); exactly one is non-empty."""
    try:
        st = os.lstat(path)
    except OSError:
        return None, "the file is missing or cannot be read"
    if os.path.islink(path) or not os.path.isfile(path):
        return None, "the path is a symlink or not a regular file"
    if st.st_size == 0:
        return None, "the file is empty"
    if st.st_size > max_bytes:
        return None, "the file is larger than --max-bytes"
    try:
        with open(path, "rb") as fh:
            data = fh.read(max_bytes + 1)
    except OSError:
        return None, "the file cannot be read"
    if len(data) > max_bytes or b"\x00" in data:
        return None, "the file is too large or is not text"
    try:
        return data.decode("utf-8"), ""
    except UnicodeDecodeError:
        return None, "the file is not UTF-8 text"


def scan(text: str) -> dict:
    compiled: list[tuple[str, str, str | None]] = []  # name, version, metadata
    pending: dict[str, list[int]] = {}  # crate name -> Compiling lines still awaiting their Running line
    extra: list[str] = []  # compiler calls beyond the first of a package (a package with a lib and a bin has two)
    seen_crates: set[str] = set()
    fresh = blocking = ignored = 0
    for raw in text.splitlines():
        if len(raw) > MAX_LINE:
            ignored += 1
            continue
        line = ANSI_RE.sub("", raw)
        m = COMPILING_RE.match(line)
        if m:
            compiled.append((m.group(1), m.group(2), None))
            # Cargo writes crate names with `_` where the package name has `-`.
            pending.setdefault(m.group(1).replace("-", "_"), []).append(len(compiled) - 1)
            seen_crates.add(m.group(1).replace("-", "_"))
            continue
        if RUNNING_RE.match(line):
            crate, meta = RUSTC_CRATE_RE.search(line), METADATA_RE.search(line)
            waiting = pending.get(crate.group(1)) if crate and meta and "rustc" in line[:400] else None
            if waiting:
                i = waiting.pop(0)
                compiled[i] = (compiled[i][0], compiled[i][1], meta.group(1))
            elif crate and meta and crate.group(1) in seen_crates and "rustc" in line[:400]:
                extra.append(meta.group(1))
            else:
                ignored += 1
            continue
        if FRESH_RE.match(line):
            fresh += 1
        elif BLOCKING_RE.match(line):
            blocking += 1
        else:
            ignored += 1
    return {"compiled": compiled, "extra_calls": extra, "fresh": fresh, "blocking": blocking, "ignored": ignored}


def build_report(labels: list[str], scans: dict[str, dict | str]) -> dict:
    parsed = {l: s for l, s in scans.items() if isinstance(s, dict)}
    exact = bool(parsed) and all(m is not None for s in parsed.values() for _, _, m in s["compiled"])
    seen: dict[str, int] = {}
    dups = {l: 0 for l in parsed}
    for label in labels:
        s = parsed.get(label)
        if not s:
            continue
        keys = [m for _, _, m in s["compiled"]] + s["extra_calls"] if exact else [f"{n} {v}" for n, v, _ in s["compiled"]]
        for key in keys:
            if key in seen:
                dups[label] += 1
            seen[key] = seen.get(key, 0) + 1
    logs_out = []
    for label in labels:
        s = scans[label]
        if isinstance(s, str):
            logs_out.append({"label": label, "state": "ERROR", "error": s})
            continue
        n, f = len(s["compiled"]), s["fresh"]
        calls = sum(1 for _, _, m in s["compiled"] if m is not None) + len(s["extra_calls"])
        recognised = n + f + s["blocking"]
        notes = []
        if f == 0:
            notes.append("no Fresh line: cache hit rate unavailable (log without -v, or nothing was reused)")
        notes.append("lock wait seconds are not printed by Cargo: NOT_VERIFIED")
        logs_out.append({
            "label": label,
            "state": "PARSED" if recognised else "NOT_VERIFIED",
            "compiled_units": n,
            "compiler_calls": calls if calls else None,  # null, not 0: a log without -v has no compiler lines to count
            "fresh_units": f if f else None,
            "cache_hit_rate": round(f / (f + n), 4) if f and (f + n) else None,
            "duplicate_compilations": dups[label],
            "units_without_compiler_line": sum(1 for _, _, m in s["compiled"] if m is None),
            "lock_wait_events": s["blocking"],
            "lock_wait_seconds": None,
            "ignored_lines": s["ignored"],
            "notes": notes,
        })
    ok = [o for o in logs_out if o["state"] != "ERROR"]
    n = sum(o["compiled_units"] for o in ok)
    with_fresh = [o for o in ok if o["fresh_units"] is not None]
    fr = [o["fresh_units"] for o in with_fresh]
    fr_compiled = sum(o["compiled_units"] for o in with_fresh)  # the rate only counts logs that can show reuse
    identity = "none" if not n else "metadata" if exact else "name_version"
    totals = {
        "compiled_units": n,
        "compiler_calls": sum(o["compiler_calls"] or 0 for o in ok) if any(o["compiler_calls"] for o in ok) else None,
        "fresh_units": sum(fr) if fr else None,
        "cache_hit_rate": round(sum(fr) / (sum(fr) + fr_compiled), 4) if fr and (sum(fr) + fr_compiled) else None,
        "duplicate_compilations": sum(dups.values()),
        "identity": identity,
        "lock_wait_events": sum(o["lock_wait_events"] for o in ok),
        "cache_rate_logs": len(with_fresh),
        "lock_wait_seconds": None,
    }
    totals["cache_rate_note"] = ("only logs with a Fresh line count, so a -v log that reused nothing is left out and the rate "
                                 "is an upper bound; a rate needs -v")
    if identity == "name_version":
        totals["note"] = "identity is approximate: the same crate built with other features or flags counts as a duplicate"
    return {"format": FORMAT, "logs": logs_out, "totals": totals}


def main(argv: list[str]) -> int:
    try:
        logs, max_bytes = parse_args(argv)
    except UsageError as exc:
        print(f"usage error: {exc}", file=sys.stderr)
        return 2
    scans: dict[str, dict | str] = {}
    for label, path in logs:
        text, err = read_log(path, max_bytes)
        scans[label] = err if text is None else scan(text)
    json.dump(build_report([l for l, _ in logs], scans), sys.stdout, indent=1, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
