"""The real git and cargo wiring for score_cohort.py: the only module here that starts a process.

Cargo (any argv starting with `cargo`) is started only behind the resource-admission prefix the
caller passes, for example `scripts/heavy-run --class auto --`. Git runs read-only against the
bare clone. Every directory it creates is fresh and removed afterwards.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Iterator

from score_cohort import Backend, InputError, RunResult

PASS_THROUGH = ("PATH", "HOME", "RUSTUP_HOME", "RUSTUP_TOOLCHAIN", "LANG")
GIT_TIMEOUT = 120


def build_argv(argv: list[str], prefix: list[str]) -> list[str]:
    return [*prefix, *argv] if argv and argv[0] == "cargo" else list(argv)


def clean_env(extra: dict[str, str]) -> dict[str, str]:
    env = {k: os.environ[k] for k in PASS_THROUGH if k in os.environ}
    env.update(extra)
    return env


def git(repo: Path, *args: str) -> bytes:
    env = clean_env({})
    try:
        done = subprocess.run(["git", "--git-dir", str(repo), *args], capture_output=True, env=env, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError("git could not be run") from exc
    if done.returncode != 0:
        raise InputError(f"git {args[0]} failed")
    return done.stdout


def real_backend(args: argparse.Namespace) -> Backend:
    repo = Path(args.cohort_repo)
    prefix = shlex.split(args.admission_prefix)
    if not prefix:
        raise InputError("--admission-prefix must name the resource-admission command")

    @contextlib.contextmanager
    def fresh_dir() -> Iterator[Path]:
        with tempfile.TemporaryDirectory(prefix="are-score-") as tmp:
            yield Path(tmp)

    @contextlib.contextmanager
    def checkout(commit: str) -> Iterator[Path]:
        git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
        with fresh_dir() as tmp:
            archive = git(repo, "archive", "--format=tar", commit)
            done = subprocess.run(["tar", "-x", "-C", str(tmp)], input=archive, capture_output=True, timeout=GIT_TIMEOUT)
            if done.returncode != 0:
                raise InputError("could not unpack the head")
            yield tmp

    def changed_files(base: str, head: str) -> list[str]:
        out = git(repo, "diff", "--name-only", "--no-renames", "-z", base, head)
        return [p.decode() for p in out.split(b"\0") if p]

    def run(argv: list[str], cwd: Path, env: dict[str, str], timeout: int) -> RunResult:
        try:
            done = subprocess.run(build_argv(argv, prefix), cwd=cwd, env=clean_env(env), capture_output=True,
                                  timeout=timeout, text=True, errors="replace")
        except subprocess.TimeoutExpired:
            return RunResult(-1, "", timed_out=True)
        except OSError as exc:
            raise InputError(f"cannot start the command: {exc.strerror}") from exc
        return RunResult(done.returncode, done.stdout + done.stderr)

    return Backend(checkout=checkout, changed_files=changed_files, run=run, fresh_dir=fresh_dir)
