#!/usr/bin/env python3
"""Run the real cargo and append its CPU time to a cargo-shim log.

Standard library only; no network. This is the producer of the `cargo-shim` log that
`collectors.shim_summary` reads (`{"collector":"cargo-shim","version":1}`, then one
`{"depth","user_seconds","system_seconds"}` line per invocation). It runs one command and
measures nothing else: no lock wait, no memory, no disk (those fields are left out, so the
reader reports them `not_measured`).

Use it as the `cargo` an agent runs, by putting a small executable named `cargo` that calls this
file first on that agent's PATH (the harness decides how; nothing here edits any configuration):

    ARE_CARGO_SHIM_LOG=/abs/path/log  ARE_CARGO_REAL=/abs/path/to/real/cargo  \\
        python3 cargo_shim.py build --workspace

Environment:
  ARE_CARGO_SHIM_LOG   absolute path of the log; appended to, created with mode 0600
  ARE_CARGO_REAL       absolute path of the real cargo executable (never looked up on PATH, so
                       a shim named `cargo` on PATH cannot call itself)
  ARE_CARGO_SHIM_DEPTH set by this tool for its child (0 outermost); a cargo started by cargo
                       sees 1 or more and is logged with that depth, which the reader ignores for
                       CPU because the outer invocation already holds its descendants

CPU is the change in this process's `RUSAGE_CHILDREN` user and system time across the run, so it
counts the cargo process and every descendant that was waited for (cargo waits for rustc). A
descendant that was detached or never waited for is not counted. Everything after the arguments
goes to cargo unchanged, and cargo's own exit status is this tool's exit status (a signal death is
128 plus the signal number). Exit status 2 with a message on standard error and nothing run: a
missing or invalid variable, or `ARE_CARGO_REAL` not an executable regular file.

A SIGINT, SIGTERM or SIGHUP that reaches the shim is passed to cargo, and the shim records the run once cargo has
ended; SIGKILL of the shim cannot be handled and leaves no record (the reader then sees one invocation fewer
and cannot tell). The log path must be a regular file (a FIFO or device is refused after cargo ran); only its last
component is checked for a symlink, so the harness must choose a path in a directory it controls.

The shim needs Python 3.9 or later (earlier versions raise from `send_signal` on an already-ended child).

Does NOT prove: the figure is the whole build's CPU when work escaped cargo's process tree, that
the platform's accounting is exact, or anything about wall time. If the log cannot be written
after cargo ran, the failure goes to standard error and cargo's status is still returned.
"""
from __future__ import annotations

import fcntl
import json
import os
import resource
import signal
import stat
import subprocess
import sys

HEADER = {"collector": "cargo-shim", "version": 1}
MAX_DEPTH = 100


def fail(message: str) -> int:
    print(f"cargo_shim: {message}", file=sys.stderr)
    return 2


def append_record(log: str, record: dict) -> None:
    # O_NONBLOCK: a FIFO at the log path must not hang the build after cargo has finished; it is refused below.
    fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(0, "the log path is not a regular file")
        fcntl.flock(fd, fcntl.LOCK_EX)  # one header, and no interleaved lines from parallel cargo runs
        lines = b""
        if os.fstat(fd).st_size == 0:
            lines += json.dumps(HEADER).encode() + b"\n"
        os.write(fd, lines + json.dumps(record).encode() + b"\n")
    finally:
        os.close(fd)  # closing releases the lock


def main(argv: list[str]) -> int:
    log, real = os.environ.get("ARE_CARGO_SHIM_LOG", ""), os.environ.get("ARE_CARGO_REAL", "")
    if not os.path.isabs(log):
        return fail("ARE_CARGO_SHIM_LOG must be an absolute path")
    if not os.path.isabs(real) or not os.path.isfile(real) or not os.access(real, os.X_OK):
        return fail("ARE_CARGO_REAL must be the absolute path of an executable regular file")
    if os.path.realpath(real) == os.path.realpath(__file__):
        return fail("ARE_CARGO_REAL points at this shim")
    raw_depth = os.environ.get("ARE_CARGO_SHIM_DEPTH", "0")
    if not (raw_depth.isascii() and raw_depth.isdigit() and len(raw_depth) <= 3 and int(raw_depth) <= MAX_DEPTH):
        return fail(f"ARE_CARGO_SHIM_DEPTH must be 0 to {MAX_DEPTH}")
    depth = int(raw_depth)
    env = dict(os.environ, ARE_CARGO_SHIM_DEPTH=str(depth + 1))
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    # A signal sent to the shim alone goes on to cargo, which stops itself; the shim still records the run.
    # The handlers exist before cargo starts, and a signal that arrives first is held and sent once cargo exists.
    holder: list = []
    early: list[int] = []
    forwarded = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def forward(number: int, _frame: object) -> None:
        (holder[0].send_signal(number) if holder else early.append(number))

    for sig in forwarded:
        signal.signal(sig, forward)
    child = subprocess.Popen([real, *argv], env=env)
    holder.append(child)
    for number in early:
        child.send_signal(number)
    status = child.wait()
    for sig in forwarded:  # cargo is gone: a later signal must stop the shim, not be forwarded to a reaped process
        signal.signal(sig, signal.default_int_handler if sig == signal.SIGINT else signal.SIG_DFL)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    record = {"depth": depth, "user_seconds": round(after.ru_utime - before.ru_utime, 6),
              "system_seconds": round(after.ru_stime - before.ru_stime, 6)}
    try:
        append_record(log, record)
    except OSError as exc:
        print(f"cargo_shim: could not write the log: {exc.strerror}", file=sys.stderr)
    return 128 - status if status < 0 else status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
