"""The real git and cargo wiring for score_cohort.py: the only module here that starts a process.

Frozen together with score_cohort.py (`score_cohort.py version` hashes both files).

Cargo (any argv starting with `cargo`) is started only behind the resource-admission prefix the
caller passes, for example `scripts/heavy-run --class auto --`. Exit-code contract for that prefix:
it runs the command and exits with the command's own status, so a failing test is a non-zero exit
WITH cargo output. A run that shows no cargo output at all (the wrapper failed, was denied, or the
timeout hit while still queued) is an environment error, never a score. The queue wait counts
against `--timeout`, so choose it with the expected wait in mind.

Residual limits, stated plainly. Test code runs as the scorer's user: the scrubbed HOME is a mitigation,
not a sandbox. Agent code can print forged libtest lines to fd 1 and exit 0, and the parser cannot tell
them from cargo's (libtest's JSON format is unstable on stable cargo); only complete `running N` and
`test result:` blocks that add up are counted, which a forger can still satisfy. A process that
escapes with setsid leaves our process group and is not killed. Process-group kills run after the
leader is reaped, so a recycled pid is a theoretical risk.

Git reads are read-only against the bare clone and hardened: no system or global config, no hooks,
no fsmonitor, no optional locks. The checkout is built from the tree object itself (`ls-tree` and
`cat-file`), never `git archive` or `checkout`, so the agent's `.gitattributes` (export-ignore,
export-subst, filters) cannot change what is scored. Only regular files, the executable bit and
symlinks that stay inside the checkout are materialized; submodules are skipped.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import os
import re
import shlex
import signal
import subprocess
import select
import tempfile
import threading
import time
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Iterator

# Imported by name at run time, not with an import statement: the two files are sibling scripts, not a
# package, and the utilities test accepts only standard-library import statements.
_core = importlib.import_module("score_cohort")
Backend, InputError, RunResult = _core.Backend, _core.InputError, _core.RunResult

PASS_THROUGH = ("PATH", "HOME", "RUSTUP_HOME", "RUSTUP_TOOLCHAIN", "LANG")
GIT_TIMEOUT = 120
MAX_TREE_FILES = 50_000
MAX_TREE_BYTES = 512 * 1024 * 1024
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
KILL_GRACE_SECONDS = 5
# Evidence that cargo (or libtest) ran. Cargo's own failures can come before any `Compiling` line
# (resolution, manifest, linker, build script), so any `error: ` or `error[E..]: ` line counts, unless it
# is a message of the admission wrapper. A bare `Running`, `waiting for a lane` or similar never counts.
CARGO_OUTPUT = re.compile(
    r"^\s*(?:running \d+ tests?$|Compiling \S|Finished \S|Doc-tests \S|test result: (?:ok|FAILED)\.)")
ERROR_LINE = re.compile(r"^\s*error(?:\[E\d+\])?: (?P<message>.*)$")
WRAPPER_MESSAGE = re.compile(
    r"heavy-run|^(?:admission|queue|queued|heavy|lane|slot|denied|refused|memory|disk|resource|wrapper|waiting)\b",
    re.I)
GIT_HARDENING = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "--no-optional-locks"]
TREE_LINE = re.compile(rb"^(\d{6}) (\w+) ([0-9a-f]{40})\t(.+)$", re.S)


def marker_line(line: str) -> bool:
    """True when one output line shows cargo or libtest at work, not the admission wrapper."""
    if CARGO_OUTPUT.match(line):
        return True
    error = ERROR_LINE.match(line)
    return bool(error) and not WRAPPER_MESSAGE.search(error.group("message"))


def looks_like_cargo(output: str) -> bool:
    return any(marker_line(line) for line in output.splitlines())


def build_argv(argv: list[str], prefix: list[str]) -> list[str]:
    return [*prefix, *argv] if argv and argv[0] == "cargo" else list(argv)


def clean_env(extra: dict[str, str]) -> dict[str, str]:
    env = {k: os.environ[k] for k in PASS_THROUGH if k in os.environ}
    env.update(extra)
    return env


def test_env(extra: dict[str, str]) -> dict[str, str]:
    """Environment of a test run: the scorer's HOME is not passed, so agent code under test finds no
    dotfiles or credentials there. HOME is the run's fresh Cargo home; the toolchain is named explicitly."""
    env = clean_env(extra)
    toolchain = os.environ.get("RUSTUP_HOME") or str(Path(os.environ.get("HOME", "/nonexistent")) / ".rustup")
    env.pop("HOME", None)
    env["RUSTUP_HOME"] = toolchain
    if "CARGO_HOME" in env:
        env["HOME"] = env["CARGO_HOME"]
    return env


def git_env() -> dict[str, str]:
    return clean_env({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"})


def git(repo: Path, *args: str, stdin: bytes | None = None) -> bytes:
    try:
        done = subprocess.run(["git", *GIT_HARDENING, "--git-dir", str(repo), *args], capture_output=True,
                              env=git_env(), input=stdin, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError("git could not be run") from exc
    if done.returncode != 0:
        raise InputError(f"git {args[0]} failed")
    return done.stdout


def safe_relative(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InputError("a path in the tree is not valid UTF-8") from exc
    parts = PurePosixPath(text).parts
    if not parts or text.startswith("/") or any(c in ("", ".", "..") or c.lower() == ".git" for c in parts) or "\0" in text:
        raise InputError("the tree holds an unsafe path")
    return text


def read_tree(repo: Path, commit: str) -> list[tuple[str, str, str]]:
    """(mode, sha, path) of every blob and symlink of the commit's tree."""
    listing = git(repo, "ls-tree", "-r", "-z", "--full-tree", commit)
    entries = []
    for raw in listing.split(b"\0"):
        if not raw:
            continue
        m = TREE_LINE.match(raw)
        if not m:
            raise InputError("an unreadable tree entry")
        mode, kind, sha, path = m.group(1).decode(), m.group(2).decode(), m.group(3).decode(), m.group(4)
        if kind == "commit":  # a submodule is not part of the scored tree
            continue
        if kind != "blob" or mode not in ("100644", "100755", "120000"):
            raise InputError("an unexpected tree entry kind")
        entries.append((mode, sha, safe_relative(path)))
    if len(entries) > MAX_TREE_FILES:
        raise InputError("the tree holds too many files")
    return entries


def read_blobs(repo: Path, shas: list[str]) -> dict[str, bytes]:
    """Raw blob contents through one `cat-file --batch`; no filter or attribute is applied."""
    unique = sorted(set(shas))
    request = ("\n".join(unique) + "\n").encode()
    if unique:  # sizes first, so an oversized tree is refused before any content is buffered
        sizes = git(repo, "cat-file", "--batch-check", stdin=request).split(b"\n")
        declared = 0
        for line in sizes:
            fields = line.split()
            if len(fields) == 3 and fields[1] == b"blob" and fields[2].isdigit():
                declared += int(fields[2])
                if declared > MAX_TREE_BYTES:
                    raise InputError("the tree is too large")
    out = git(repo, "cat-file", "--batch", stdin=request) if unique else b""
    blobs, pos, total = {}, 0, 0
    for sha in unique:
        end = out.index(b"\n", pos)
        header = out[pos:end].split()
        if len(header) != 3 or header[0].decode() != sha or header[1] != b"blob":
            raise InputError("an unreadable blob")
        size = int(header[2])
        total += size
        if total > MAX_TREE_BYTES:
            raise InputError("the tree is too large")
        blobs[sha] = out[end + 1:end + 1 + size]
        pos = end + 1 + size + 1
    return blobs


def link_stays_inside(root: Path, link: Path, target: str) -> bool:
    """Real-path test: `a/up -> ../..` followed by `esc -> a/up/../../..` escapes only once links resolve."""
    if target.startswith("/") or "\0" in target:
        return False
    real_root = os.path.realpath(root)
    resolved = os.path.realpath(link)
    return resolved == real_root or resolved.startswith(real_root + os.sep)


def materialize(repo: Path, commit: str, root: Path) -> None:
    entries = read_tree(repo, commit)
    blobs = read_blobs(repo, [sha for _, sha, _ in entries])
    links = []
    seen: set[str] = set()
    for _, _, rel in entries:
        folded = unicodedata.normalize("NFC", rel).casefold()
        if folded in seen:
            raise InputError("two tree paths differ only by case")
        seen.add(folded)
    for mode, sha, rel in entries:  # regular files first, so no path goes through a symlink
        if mode == "120000":
            links.append((sha, rel))
            continue
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blobs[sha])
        dest.chmod(0o755 if mode == "100755" else 0o644)
    for sha, rel in links:
        link, target = root / rel, blobs[sha].decode("utf-8", "replace")
        if not link_stays_inside(root, link, target):
            raise InputError("a symlink in the tree points outside the checkout")
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.exists() or link.is_symlink():
            raise InputError("a symlink collides with another path")
        os.symlink(target, link)
    for sha, rel in links:  # every link again, now that chains of links exist
        if not link_stays_inside(root, root / rel, blobs[sha].decode("utf-8", "replace")):
            raise InputError("a symlink in the tree resolves outside the checkout")


class Capture:
    """Keeps the tail of a stream, bounded, and notes whether a cargo marker line ever went by (even if the
    line is later cut from the tail). Reading is deadline-bound: it never blocks on a pipe that a process
    which escaped our group still holds open."""

    def __init__(self, stream) -> None:
        self.data = bytearray()
        self.saw_marker = False
        self.partial = b""
        self.stop = threading.Event()
        self.deadline = float("inf")
        self.thread = threading.Thread(target=self.pump, args=(stream,), daemon=True)
        self.thread.start()

    def feed(self, chunk: bytes) -> None:
        self.data += chunk
        if len(self.data) > 2 * MAX_OUTPUT_BYTES:
            del self.data[:-MAX_OUTPUT_BYTES]
        if not self.saw_marker:
            lines = (self.partial + chunk).split(b"\n")
            self.partial = lines.pop()[-4096:]
            self.saw_marker = any(marker_line(line.decode("utf-8", "replace")) for line in lines)

    def chunks(self, stream):
        try:
            fd = stream.fileno()
        except (AttributeError, OSError, ValueError):  # not a real pipe (tests): plain blocking reads
            yield from iter(lambda: stream.read(65536), b"")
            return
        while time.monotonic() < self.deadline:
            ready, _, _ = select.select([fd], [], [], 0.1)
            if ready:
                chunk = os.read(fd, 65536)
                if not chunk:
                    return
                yield chunk
            elif self.stop.is_set():
                return

    def pump(self, stream) -> None:
        try:
            for chunk in self.chunks(stream):
                self.feed(chunk)
        except (ValueError, OSError):
            pass  # the stream was closed under us

    def finish(self) -> str:
        """Called once the leader is reaped: drain what is already there, for at most the grace period."""
        self.deadline = time.monotonic() + KILL_GRACE_SECONDS
        self.stop.set()
        self.thread.join(KILL_GRACE_SECONDS + 1)
        if self.partial and not self.saw_marker:
            self.saw_marker = marker_line(self.partial.decode("utf-8", "replace"))
        return bytes(self.data[-MAX_OUTPUT_BYTES:]).decode("utf-8", "replace")

    def text(self) -> str:
        return self.finish()


def kill_group(proc: subprocess.Popen, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, sig)


def run_process(argv: list[str], cwd: Path, env: dict[str, str], timeout: int) -> RunResult:
    return run_marked(argv, cwd, env, timeout)[0]


def run_marked(argv: list[str], cwd: Path, env: dict[str, str], timeout: int) -> tuple[RunResult, bool]:
    """Run in its own session; on timeout, and after exit, no member of the process group survives.
    Also returns whether a cargo marker line was seen anywhere in the output."""
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        raise InputError(f"cannot start the command: {exc.strerror}") from exc
    capture = Capture(proc.stdout)
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_group(proc, signal.SIGTERM)
        try:
            proc.wait(timeout=KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            pass
    kill_group(proc, signal.SIGKILL)  # grandchildren that outlived the leader
    proc.wait()
    text = capture.finish()  # the reader stops by itself within the grace period, even if a pipe is still held
    with contextlib.suppress(OSError, ValueError):
        proc.stdout.close()
    return RunResult(-1 if timed_out else proc.returncode, text, timed_out), capture.saw_marker


def real_backend(args: argparse.Namespace) -> Backend:
    repo = Path(args.cohort_repo)
    prefix = shlex.split(args.admission_prefix)
    if not prefix:
        raise InputError("--admission-prefix must name the resource-admission command")

    @contextlib.contextmanager
    def fresh_dir() -> Iterator[Path]:
        with tempfile.TemporaryDirectory(prefix="are-score-") as tmp:
            yield Path(tmp).resolve()

    @contextlib.contextmanager
    def checkout(commit: str) -> Iterator[Path]:
        git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
        with fresh_dir() as tmp:
            materialize(repo, commit, tmp)
            yield tmp

    def changed_files(base: str, head: str) -> list[str]:
        out = git(repo, "diff", "--name-only", "--no-renames", "--no-ext-diff", "--no-textconv", "-z", base, head)
        return [safe_relative(p) for p in out.split(b"\0") if p]

    def run(argv: list[str], cwd: Path, env: dict[str, str], timeout: int) -> RunResult:
        result, saw_marker = run_marked(build_argv(argv, prefix), cwd, test_env(env), timeout)
        if argv and argv[0] == "cargo" and not saw_marker:
            raise InputError("the run showed no cargo output: the admission wrapper failed, denied the "
                             "command, or the timeout hit while queued")
        return result

    return Backend(checkout=checkout, changed_files=changed_files, run=run, fresh_dir=fresh_dir)
