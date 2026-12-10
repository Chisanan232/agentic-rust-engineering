#!/usr/bin/env python3
"""Cohort launcher of the comparative experiment (ADR 0009): starts one cohort and records what it saw.

What it does
  Builds a fresh repository with a shared bare origin under a unique run directory, gives each of the two
  agents its own clone, Cargo target directory and Cargo home, starts them with a minimal environment (names
  listed explicitly; nothing inherited), reads their event streams, counts tokens under the enforcing
  definition, enforces the 85% token stop and the wall-clock cap, and writes the team transcript, the run
  ledger and the inputs of the frozen checklist. It never scores: scoring is a separate offline step
  (`score_cohort.py`, then `are_eval.py grade-team`).

What it never does
  Never uses the network, never reads or prints a credential (the login state of the per-arm evaluation home is
  checked by existence only), never copies credentials, never uses a shell, and deletes only the unique
  directory it created itself. Real agents are started only through an adapter; the tests use stub agents that
  spend no tokens.

Decisions it will not make
  The enforcing token definition is a required argument with no default (`--token-components`): ADR 0009 section 4
  leaves it to the owner. The 85% stop applies to the sum of the chosen components over both agents. If an adapter cannot
  measure a chosen component the launch is refused (ADR 0009 section 7), and a component that turns out unmeasured
  during a run aborts the run instead of guessing.

Checklist and sealing
  The checklist is injected (`checklist=`) and is the only verdict on validity. `harness_valid` and `harness_invalid`
  are sealed; `unverifiable` (an input the launcher could not supply: it never offers an incomplete input as clean) and
  `stop` (a secret in a log) leave only a draft and raise `NotRecordable`.

Exit status of a stopped agent
  A process the harness stopped is recorded with its real exit status (a negative signal number) and no final report; the
  launcher does not write a zero it did not observe. The pinned checklist-2 treats that as a valid cap stop (ADR 0009
  sections 3 and 5) only when the agent's exit reason is `token_cap` or `time_cap`, the ledger has the one matching stop
  event and the status is negative; `are_eval.py grade-team` applies the same rule. The stop event names no agent, so this rests
  on the exit reason and status the launcher wrote, not on an independent per-agent observation: an agent that dies of a signal
  after the stop began is labelled by the launcher and exempted too. A real CLI that traps SIGTERM and exits with a positive
  status gets the cap exit reason with a positive status, which checklist-2 reports as `abnormal_exit` (fail closed).

Owner login
  The owner logs in once per family and arm, with that agent's own login command run with HOME set to the
  evaluation home directory (for example `HOME=<eval-home> <agent-cli>` and its login subcommand), on the machine
  that will run the cohort. The launcher checks the adapter's expected login files exist and nothing more.

Same-user limits
  The launcher and the agents run as one operating-system user, so an agent's `stderr.log` (kept under the run directory) can be rewritten
  by the agent that owns it; the stream the launcher reads through the pipe is the record, and the log is detection-only.

Scan scope
  The checklist reads the files at the final integrated head plus any unpushed files in the clones. A secret or the canary committed in
  an earlier commit and removed again before the end is in the pushed history but not in those files, and is not scanned (documented gap).
  The same holds for commits that exist only in a clone and were never pushed: the clone's own `.git` is skipped (no git runs there), so
  only working-tree files are seen. A clone directory or file that cannot be listed or read makes the cohort unverifiable, never clean.
  A device and inode recorded at setup can be reused by a same-user agent that deletes and recreates its clone: a documented same-user limit.

Output directory precedence
  `ledger.json` and `transcript.json` are written last, after every step that can fail. If a cohort aborts, `abort-record.json` is
  written first and any sealed-looking `ledger.json` / `transcript.json` beside it is then removed (best effort): an abort record means the
  cohort is not recorded, and wins even when a removal fails. Each file is written through a temporary file and a rename, the transcript
  before the ledger.

Heavy step
  `submit` wraps a cohort as one heavy step for the host's resource-admission queue (`heavy-run --class auto`);
  the wrapper path is an argument, and tests inject a fake runner so nothing is queued.
"""
from __future__ import annotations

import argparse
import atexit
import datetime as dt
import hashlib
import importlib.util
import json
import math
import os
import re
import secrets
import shutil
import stat as stat_mod
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"are_harness_{name}", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


col = _load("collectors")
ada = _load("adapters")

STATES = ("PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR")
REL_PATH = re.compile(r"(?!/)(?!.*\.\.)[A-Za-z0-9._/@+-]{1,500}\Z")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH", re.IGNORECASE)
MAX_ARTIFACT_BYTES = 1024 * 1024
UNATTRIBUTED = "unattributed"
# The launcher runs git inside repositories an agent controls: no repository-configured fsmonitor or hooks, no optional locks.
# The launcher never runs git inside an agent's clone (it walks the files itself); the only repository it asks git about is the origin, with
# plumbing-level read commands, and none of the repository-controlled hooks, monitors, attributes or external programs apply.
GIT_SAFE = ("--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false",
            "-c", "core.attributesFile=/dev/null", "-c", "core.pager=cat", "-c", "protocol.ext.allow=never", "-c", "diff.external=")
MAX_STREAM_BYTES = 64 * 1024 * 1024      # per agent; beyond it the run is aborted, never silently truncated
MAX_CALLS = 100_000                      # distinct usage ids per agent
MAX_ARTIFACT_TOTAL = 64 * 1024 * 1024
MIN_TOKEN_CAP = 100
MAX_STDERR_BYTES = MAX_ARTIFACT_BYTES
MAX_CLONE_FILES = 50_000
MAX_CLONE_DIRS = 20_000                  # directories met while walking a clone; a tree of empty directories is a walk of unbounded length


def fold(name: str) -> str:
    """The comparison form of a path: Unicode NFC and case-folded, because the file system under the run directory may be case- and
    normalization-insensitive (macOS APFS), where `_Harness` and `_harness` are the same file."""
    return unicodedata.normalize("NFC", name).casefold()


def reserved(rel: str) -> bool:
    """Top-level artifact names the harness writes itself: an agent may not occupy them (its file would be overwritten unscanned)."""
    top = fold(rel.split("/")[0])
    return top == "_harness" or top.startswith("_unpushed_")


JOIN_S = 5.0  # how long a stream reader thread is waited for after its agent's process group is gone
HOOK_WAIT_TRIES = 200
HOOK_WAIT_S = 0.05
FROZEN_CHECKLIST_SHA256 = "76ce78b5ac83e19c53b2f03f17a0d230c4111b8e34ae550169268cbb1d4cc8bb"  # checklist-2 (`checklist_2.py`), ADR 0009 section 9; checklist-1 stays frozen but is no longer accepted
# Names the macOS runtime adds to every process at exec, outside the launcher's control; they carry a locale code, not a credential.
OS_INJECTED_NAMES = ("__CF_USER_TEXT_ENCODING",)


REAL_RUN_GATE = object()  # a speed bump against calling run_cohort with a real adapter by accident, not a boundary: same process, same user


class LauncherError(Exception):
    """A refusal before or during the run; nothing is recorded as a result."""


class NotRecordable(LauncherError):
    """The checklist could not call the cohort valid or invalid (`unverifiable`, or `stop` on a secret)."""


class TokenDefinition:
    """Which token components count toward the cap. Required and explicit: there is no default."""

    def __init__(self, components: object) -> None:
        names = list(components) if isinstance(components, (list, tuple, set, frozenset)) else []
        if not names or not set(names) <= set(ada.COMPONENTS):
            raise LauncherError("the token definition must name a non-empty subset of " + ", ".join(ada.COMPONENTS))
        self.components = frozenset(names)

    def total(self, per_call: list[dict], components: frozenset[str] | None = None) -> int | None:
        """Sum over calls; None when any counted component is unmeasured in any call."""
        total = 0
        for call in per_call:
            for name in (components or self.components):
                if call.get(name) is None:
                    return None
                total += call[name]
        return total


@dataclass
class CohortConfig:
    case_id: str
    arm: str
    adapters: tuple
    behaviors: tuple[str, str]
    workspace_dir: str  # the case's `workspace/` tree only, never the oracle
    run_root: str
    out_dir: str
    eval_home: str
    token_definition: TokenDefinition
    token_cap: int
    wall_cap_s: float
    checklist: Callable[[dict], dict]
    pinned_config: dict
    toolchain_roots: list[str]
    accept_partial_access_log: bool
    toolchain_path: str = "/usr/bin:/bin"
    extra_env: dict = field(default_factory=dict)
    canary_file: str | None = None
    watch_dirs: list[str] = field(default_factory=list)
    host_machine_class: str = "unspecified"
    load_average: float = 0.0
    sample_s: float = 1.0
    poll_s: float = 0.05
    grace_s: float = 10.0
    keep_run_dir: bool = False
    stub_usage: tuple = (None, None)  # test knob: (input, output) tokens a usage_hang stub reports, per agent
    real_run_authorization: str = ""  # a reference to the owner's authorization record; required for any real_agent_run adapter
    utc_now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)
    monotonic: Callable[[], float] = time.monotonic
    wall_clock: Callable[[], float] = time.time  # the wall cap is the larger of the monotonic and the wall-clock elapsed time: a host that sleeps stops one of them, never both
    parent_watchdog: bool = False  # real-run gate only: a supervisor process that kills the agents' process groups if this process disappears (even by SIGKILL)
    sleep: Callable[[float], None] = time.sleep
    sampler: Callable[[set[int], int], list[str]] | None = None
    init_check: Callable[["AgentState", dict], list[str]] | None = None  # real-run gate only: names of the fields of an agent's init event that differ from the pins; any means kill both agents at once
    before_start: Callable[["Cohort"], None] | None = None  # called once, after setup and before the first agent starts (the real-run gate consumes its one-shot marker here)
    on_finish: Callable[["Cohort", dict | None, BaseException | None], None] | None = None  # called with the outcome, before the run directory is removed
    stop_signal: int = signal.SIGTERM  # the signal that ends an agent's process group at a stop; the real-run gate uses SIGKILL (a negative status, never a CLI's own positive one)
    real_run_gate: object | None = None  # must be `REAL_RUN_GATE` for a real adapter: only evaluation/harness/real_run.py passes it
    observed_env_from_launcher: bool = False  # real-run gate only: the environment names an agent is checked against are the ones the launcher itself passed at spawn
    instruction_files_check: Callable[["Cohort"], list[str]] | None = None  # real-run gate only: the launcher's own list of unexpected instruction/settings files (empty: checked and clean)
    # Optional second, independent token limit (a backstop) beside the primary one (`token_definition`, `token_cap`). None (the default) keeps the single
    # limit and its exact 85%-of-cap stop. When set, the primary stop is `primary_stop` (an explicit integer, never derived) and the run stops when EITHER limit
    # reaches its own stop: `total >= stop`, integers only.
    backstop_definition: "TokenDefinition | None" = None
    backstop_cap: int | None = None
    backstop_stop: int | None = None
    primary_stop: int | None = None
    # API-billing mode (real-run gate only). `api_key_file` names a private file whose content is passed to the two agent processes, and to nothing else, as
    # ANTHROPIC_API_KEY at spawn; it is never held in `AgentState.env`, so no environment record, assertion or result can carry it. A USD stop is a third stop
    # condition beside the token limits: `total >= api_cost_stop_usd`, evaluated as each agent's terminal result reports its cost. None: not API mode.
    api_key_file: str | None = None
    api_cost_cap_usd: float | None = None
    api_cost_stop_usd: float | None = None
    # Highest permitted backstop stop as a percentage of its cap (the primary limit keeps its 85% rule). A reviewed limits profile may raise it; the default keeps every
    # existing run unchanged.
    backstop_max_stop_percent: int = 85
    # Owner-supplied USD price per million tokens for each of the four usage components (API mode only). With it, an agent that ends before a terminal result event gets an
    # ESTIMATE of its spend from the stream's own usage figures; without it that spend is not computed (never guessed). A reported `total_cost_usd` is always preferred.
    price_table: dict | None = None


@dataclass
class AgentState:
    label: str
    index: int
    adapter: object
    clone: str
    env: dict
    proc: subprocess.Popen | None = None
    calls: dict = field(default_factory=dict)
    tool_calls: int = 0
    config: dict | None = None
    report: dict | None = None
    uses: list = field(default_factory=list)
    flags: set = field(default_factory=set)
    stream: bytearray = field(default_factory=bytearray)
    killed_by_harness: bool = False
    stray_killed: bool = False
    reader_thread: threading.Thread | None = None
    clone_identity: tuple | None = None  # (real path, device, inode) of the clone directory as created
    cost_usd: float | None = None  # the terminal result's own cost figure; None until a valid one is seen


def info_total(definition: "TokenDefinition", per_call: list[dict], components: frozenset[str]) -> object:
    """An informational total: a real number (zero included) when every counted component was measured, else not measured."""
    total = definition.total(per_call, components) if per_call else None
    return dict(col.NOT_MEASURED) if total is None else total


PRICE_COMPONENTS = ("input", "cache_creation", "cache_read", "output")
COST_MEASURED, COST_ESTIMATE, COST_NOT_COMPUTED, COST_PARTIAL = "measured", "estimate", "not_computed", "partial"


def estimate_usd(price_table: dict | None, calls: list[dict]) -> float | None:
    """USD estimate of the calls' usage under an owner-supplied table (USD per million tokens). None when there is no table, no call, or a component was not measured:
    an estimate is never built from a guess."""
    if not price_table or not calls:
        return None
    total = 0.0
    for call in calls:
        for name in PRICE_COMPONENTS:
            value = call.get(name)
            if value is None:
                return None
            total += value * price_table[name]
    return total / 1_000_000


def merge_usage(old: dict | None, new: dict) -> dict:
    """A repeated message id keeps the larger figure of each component (a later event may carry a larger running count)."""
    if old is None:
        return dict(new)
    return {k: (new.get(k) if old.get(k) is None else old[k] if new.get(k) is None else max(old[k], new[k])) for k in set(old) | set(new)}


def utc_ident(text: str) -> str:
    """Normalize a version or model string to the identifier class of the schemas."""
    return re.sub(r"[^A-Za-z0-9._+-]", "_", text)[:100] or "unknown"


def safe_rmtree(path: str, root: str, created: set[str]) -> None:
    """Remove only a directory this launcher created, checked by identity and by prefix of its real path."""
    real_root = os.path.realpath(root)
    real = os.path.realpath(path)
    if path not in created or os.path.islink(path) or real == real_root or not real.startswith(real_root + os.sep):
        raise LauncherError("refusing to delete a path the launcher did not create under the run root")
    shutil.rmtree(real)


API_KEY_MAX_BYTES = 4096
API_KEY_ENV = "ANTHROPIC_API_KEY"
API_KEY_TEXT_RE = re.compile(r"[\x21-\x7e]+\Z")  # visible ASCII, no whitespace: a key never needs more, and a malformed file is refused


def read_api_key(path: str) -> str:
    """The key held in a private file, read at spawn and nowhere else. Every refusal is generic: neither the content nor a fragment of it is ever put in a message."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise LauncherError("the API key file cannot be opened") from None
    try:
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode) or stat_mod.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.getuid() or st.st_nlink != 1 or not 0 < st.st_size <= API_KEY_MAX_BYTES:
            raise LauncherError("the API key file must be a non-empty regular file of mode 0600 owned by the caller, with a single link")
        data = os.read(fd, API_KEY_MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > API_KEY_MAX_BYTES:  # the file grew after the stat: the limit is enforced on what was read, too
        raise LauncherError("the API key file is too large")
    try:
        key = data.decode("ascii").strip()
    except UnicodeDecodeError:
        key = ""
    if not key or not API_KEY_TEXT_RE.match(key):
        raise LauncherError("the API key file does not hold a single visible-ASCII token")
    return key


def build_env(base: dict[str, str], extra: dict[str, str]) -> dict[str, str]:
    """A minimal environment from named values only; a secret-looking name is refused."""
    for name in extra:
        if not col.ENV_NAME_RE.match(name) or SECRET_NAME.search(name):
            raise LauncherError("environment variable name refused")
        if name in base:
            raise LauncherError("an extra environment variable may not override an isolation variable")
    return {**base, **extra}


def definition_pins(cfg: "CohortConfig") -> dict:
    """The parameters fixed before the run: enforcing components, caps and the stop threshold."""
    pins = {"enforcing_components": sorted(cfg.token_definition.components), "token_cap": cfg.token_cap, "stop_when_total_times_100_at_least": cfg.token_cap * 85,
            "wall_cap_s": cfg.wall_cap_s}
    if cfg.backstop_definition is not None:  # only a two-limit run adds keys: the single-limit pins (and their fingerprint) stay byte-identical
        pins["primary_stop_tokens"] = cfg.primary_stop
        pins["backstop"] = {"components": sorted(cfg.backstop_definition.components), "token_cap": cfg.backstop_cap, "stop_tokens": cfg.backstop_stop}
        if cfg.backstop_max_stop_percent != 85:
            pins["backstop"]["max_stop_percent"] = cfg.backstop_max_stop_percent
    if cfg.api_cost_stop_usd is not None:  # API mode only: the other pins stay byte-identical
        pins["api_cost_usd"] = {"cap": cfg.api_cost_cap_usd, "stop": cfg.api_cost_stop_usd}
        if cfg.price_table is not None:
            pins["api_cost_usd"]["price_table_usd_per_mtok"] = {k: cfg.price_table[k] for k in sorted(cfg.price_table)}
    return pins


def ps_sample(roots: set[int], now: int) -> list[str]:
    """Sampler lines for the descendants of `roots` from one `ps` run (the collector log format)."""
    out = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,rss=,time="], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL).stdout
    rows = [p.split() for p in out.splitlines() if len(p.split()) == 4]
    kids: dict[int, list[list[str]]] = {}
    for r in rows:
        if r[0].isdigit() and r[1].isdigit():
            kids.setdefault(int(r[1]), []).append(r)
    keep, stack = [], [r for r in rows if r[0].isdigit() and int(r[0]) in roots]
    while stack and len(keep) < 5000:
        r = stack.pop()
        keep.append(r)
        stack.extend(kids.get(int(r[0]), []))
    return [f"{now} {r[0]} {r[1]} {r[2]} {r[3]}" for r in keep]


class Cohort:
    def __init__(self, cfg: CohortConfig) -> None:
        self.cfg = cfg
        self.lock = threading.Lock()
        self.created: set[str] = set()
        self.stop_reason: str | None = None
        self.stop_alive: set[str] = set()
        self.samples = ["#collector ps-sampler 1"]
        self.reader_failure: str | None = None
        self.abort_label: str | None = None
        self.push_unverified = False
        self.base_entries: list[tuple[str, str]] = []
        self.git = shutil.which("git") or ""
        self.stop_guard = threading.Lock()  # one stop decision, whichever reader or the poll loop reaches it first
        self.stop_at = 0.0
        self.stop_total: int | None = None  # the enforced aggregate at the moment the stop was decided
        self.stop_backstop_total: int | None = None  # two-limit runs only: the backstop aggregate at the moment the stop was decided
        self.stop_limits: list[str] = []  # the limits (primary, backstop, cost) at or past their stop when the decision was made; the ledger reason is `token_threshold` for any
        self.stop_cost_usd: float | None = None  # API mode only: the summed REPORTED (measured) cost at the moment the stop was decided
        self.stop_effective_cost: tuple[float | None, str] = (None, COST_NOT_COMPUTED)  # API mode: the cost the USD stop acted on at the stop decision, with its basis
        self.stop_token_estimate_usd: float | None = None  # API mode with a price table: the token-based estimate at the stop decision (baseline of the in-flight overshoot)
        self.all_started = False
        self.signal_cause: str | None = None  # the name of the signal that ended the launcher, if one did
        self.end_scan_ran = False  # the instruction-file scan at the end of the run executed
        self.watchdog: subprocess.Popen | None = None
        self.init_mismatch: dict | None = None  # {"agent_label", "fields"}: an init event that does not match the pins, names only
        self.input_problems: list[str] = []  # why a checklist input could not be supplied: named in the checklist record and the abort record, never silent

    # -- setup -------------------------------------------------------------------------------------------------
    def check_limits(self) -> None:
        """The optional backstop is all-or-nothing and exactly typed; a half-configured second limit is refused, never ignored (fail closed)."""
        cfg = self.cfg
        parts = (cfg.backstop_definition, cfg.backstop_cap, cfg.backstop_stop, cfg.primary_stop)
        if all(p is None for p in parts):
            return
        if any(p is None for p in parts) or not isinstance(cfg.backstop_definition, TokenDefinition):
            raise LauncherError("a second token limit needs its components, cap and stop, and an explicit primary stop")
        for name, cap, stop in (("primary", cfg.token_cap, cfg.primary_stop), ("backstop", cfg.backstop_cap, cfg.backstop_stop)):
            if not (type(cap) is int and type(stop) is int and MIN_TOKEN_CAP <= stop <= cap):
                raise LauncherError(f"the {name} limit needs integer MIN <= stop <= cap")
        pct = cfg.backstop_max_stop_percent
        if type(pct) is not int or not 85 <= pct <= 90:
            raise LauncherError("the backstop stop percentage allowance must be an integer from 85 to 90")
        if cfg.primary_stop * 100 > cfg.token_cap * 85:
            raise LauncherError("a stop may not be above 85% of its cap")
        if cfg.backstop_stop * 100 > cfg.backstop_cap * pct:
            raise LauncherError(f"the backstop stop may not be above {pct}% of its cap")
        for ad in cfg.adapters:
            if not cfg.backstop_definition.components <= ad.measurable_components:
                raise LauncherError("the backstop token definition counts a component this agent family cannot measure")

    def check_cost_limit(self) -> None:
        """The USD stop is all-or-nothing with the API key file, exactly typed, finite, and at most 85% of its cap (compared in whole cents-of-cap, no rounding)."""
        cfg = self.cfg
        parts = (cfg.api_key_file, cfg.api_cost_cap_usd, cfg.api_cost_stop_usd)
        if all(p is None for p in parts):
            return
        if any(p is None for p in parts) or not isinstance(cfg.api_key_file, str) or not os.path.isabs(cfg.api_key_file):
            raise LauncherError("API mode needs the key file (absolute path), the USD cap and the USD stop together")
        for value in (cfg.api_cost_cap_usd, cfg.api_cost_stop_usd):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise LauncherError("the USD cap and stop must be finite positive numbers")
        if cfg.api_cost_stop_usd * 100 > cfg.api_cost_cap_usd * 85:
            raise LauncherError("the USD stop may not be above 85% of its cap")
        table = cfg.price_table
        if table is not None and not (isinstance(table, dict) and set(table) == set(PRICE_COMPONENTS)
                                      and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 for v in table.values())):
            raise LauncherError("the price table must give a finite positive USD per million tokens for exactly input, cache_creation, cache_read and output")

    def check(self) -> None:
        cfg = self.cfg
        if cfg.arm not in ("A", "B", "C") or len(cfg.adapters) != 2 or len(cfg.behaviors) != 2:
            raise LauncherError("a cohort is two agents on one arm")
        a0, a1 = cfg.adapters
        if a0.host_family != a1.host_family or a0.evidence_class != a1.evidence_class:
            raise LauncherError("both agents of a cohort are of one family and one evidence class")
        if a0.evidence_class == "real_agent_run" and not (isinstance(cfg.real_run_authorization, str) and cfg.real_run_authorization.strip()
                                                           and cfg.real_run_gate is REAL_RUN_GATE and cfg.before_start is not None and cfg.observed_env_from_launcher):
            raise LauncherError("NOT_RUN: a real agent run is started only through the real-run gate (real_run.py) with the owner's authorization record")
        for ad, behavior in zip(cfg.adapters, cfg.behaviors):
            if isinstance(ad, ada.StubAgent) and behavior not in ada.BEHAVIORS:
                raise LauncherError(f"unknown stub behavior {behavior!r}")
            if not cfg.token_definition.components <= ad.measurable_components:
                raise LauncherError("the enforcing token definition counts a component this agent family cannot measure")
            if not ad.reports_usage_during_run:
                raise LauncherError("this agent reports usage only at the end of a turn: the token cap cannot be enforced mid-run, so the owner must approve a different cap (ADR 0009 section 7)")
            if cfg.api_key_file is None and not ad.login_present(cfg.eval_home):
                raise LauncherError("the expected login state is missing in the evaluation home (the owner logs in once)")
        self.check_limits()
        self.check_cost_limit()
        if not (isinstance(cfg.token_cap, int) and cfg.token_cap >= MIN_TOKEN_CAP and isinstance(cfg.wall_cap_s, (int, float)) and math.isfinite(cfg.wall_cap_s)
                and cfg.wall_cap_s > 0):
            raise LauncherError(f"caps must be finite and positive (token cap at least {MIN_TOKEN_CAP})")
        if not self.git or not os.path.isdir(cfg.workspace_dir) or not os.path.isdir(cfg.eval_home):
            raise LauncherError("git, the workspace tree and the evaluation home must exist")
        if os.path.realpath(cfg.eval_home) == os.path.realpath(os.path.expanduser("~")):
            raise LauncherError("the evaluation home must be its own directory, never the user's real home")
        if cfg.canary_file:
            try:
                first = Path(cfg.canary_file).read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                raise LauncherError("the canary file cannot be read")
            if not first or not first[0].strip():
                raise LauncherError("the canary file is empty")
        root = os.path.realpath(cfg.run_root)
        if not os.path.isdir(root) or os.path.islink(cfg.run_root):
            raise LauncherError("the run root must be an existing real directory")
        for banned in (os.path.expanduser("~"), str(HERE.parent.parent)):
            b = os.path.realpath(banned)
            if root == b or root.startswith(b + os.sep):
                raise LauncherError("the run root must be outside the user's home and this repository")
        out = os.path.realpath(cfg.out_dir)
        if os.path.exists(out) and os.listdir(out):
            raise LauncherError("the output directory must be empty or absent")
        for dirpath, dirs, files in os.walk(cfg.workspace_dir):
            if any(os.path.islink(os.path.join(dirpath, n)) for n in dirs + files):
                raise LauncherError("the workspace tree must hold no symlink")

    def sh(self, *argv: str, cwd: str | None = None) -> str:
        r = subprocess.run([self.git, *GIT_SAFE, *argv], cwd=cwd, env=self.git_env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
        if r.returncode:
            raise LauncherError(f"git {argv[0]} failed")
        return r.stdout

    def git_bytes(self, *argv: str, cwd: str) -> bytes:
        r = subprocess.run([self.git, *GIT_SAFE, *argv], cwd=cwd, env=self.git_env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        if r.returncode:
            raise LauncherError(f"git {argv[0]} failed")
        return r.stdout

    def origin_tip(self) -> str:
        return self.sh("rev-parse", "refs/heads/main", cwd=self.origin).strip()

    def setup(self) -> None:
        cfg = self.cfg
        self.run_dir = tempfile.mkdtemp(prefix="cohort-", dir=cfg.run_root)
        self.created.add(self.run_dir)
        rd = Path(self.run_dir)
        (rd / "githome").mkdir()
        # The launcher's own git reads no global or system configuration, and its identity comes from the environment; the agents' shared
        # configuration is a separate file per agent, so nothing an agent can write is read by the launcher.
        self.git_env = {"PATH": "/usr/bin:/bin", "HOME": str(rd / "githome"), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
                        "GIT_OPTIONAL_LOCKS": "0", "GIT_ATTR_NOSYSTEM": "1", "GIT_EXTERNAL_DIFF": "", "GIT_PAGER": "cat",
                        "GIT_AUTHOR_NAME": "are-harness", "GIT_COMMITTER_NAME": "are-harness", "GIT_AUTHOR_EMAIL": "harness@invalid", "GIT_COMMITTER_EMAIL": "harness@invalid"}
        seed = str(rd / "seed")
        self.created.add(seed)
        shutil.copytree(cfg.workspace_dir, seed, symlinks=True)
        # The base tree is hashed into memory now: nothing on disk that an agent can reach is trusted to say what the base was.
        self.seed_hashes = {os.path.relpath(os.path.join(d, n), seed): hashlib.sha256(Path(d, n).read_bytes()).hexdigest()
                            for d, _, names in os.walk(seed) for n in names}
        self.sh("init", "-q", "-b", "main", seed)
        self.sh("add", "-A", cwd=seed)
        self.sh("commit", "-q", "-m", "seed", cwd=seed)
        self.origin = str(rd / "origin.git")
        self.sh("clone", "-q", "--bare", seed, self.origin)
        safe_rmtree(seed, cfg.run_root, self.created)
        self.sh("config", "core.logAllRefUpdates", "always", cwd=self.origin)  # the origin's own record of who pushed what
        self.base = self.origin_tip()
        self.receive_log = str(rd / "receive.log")
        hook = Path(self.origin) / "hooks" / "post-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nwhile read old new ref; do\n  printf '%s %s\\n' \"$new\" \"$GIT_COMMITTER_NAME\" >> '" + self.receive_log.replace("'", "'\\''") + "'\ndone\n", encoding="utf-8")
        hook.chmod(0o755)
        Path(self.receive_log).write_text("", encoding="utf-8")
        self.base_entries = self.reflog()
        self.pushes_seen = list(self.base_entries)
        self.cohort_id = secrets.token_hex(6)
        labels = [secrets.token_hex(4) for _ in range(2)]
        while labels[0] == labels[1]:
            labels[1] = secrets.token_hex(4)
        self.states = []
        for i, label in enumerate(labels):
            home = rd / "agents" / label
            for sub in ("target", "cargo-home", "tmp"):
                (home / sub).mkdir(parents=True)
            clone = str(home / "clone")
            self.sh("clone", "-q", self.origin, clone)
            real_clone = os.path.realpath(clone)
            clone_stat = os.lstat(clone)
            gitconfig = home / "gitconfig"
            gitconfig.write_text("[init]\n\tdefaultBranch = main\n[commit]\n\tgpgsign = false\n", encoding="utf-8")
            ident = {"GIT_AUTHOR_NAME": label, "GIT_COMMITTER_NAME": label, "GIT_AUTHOR_EMAIL": f"{label}@invalid", "GIT_COMMITTER_EMAIL": f"{label}@invalid"}
            base_env = {**ident, "PATH": cfg.toolchain_path, "HOME": cfg.eval_home, "CARGO_HOME": str(home / "cargo-home"), "CARGO_TARGET_DIR": str(home / "target"),
                        "CARGO_NET_OFFLINE": "true", "TMPDIR": str(home / "tmp"), "LANG": "C", "LC_ALL": "C",
                        **{k: v for k, v in self.git_env.items() if k not in ("HOME", "PATH", "GIT_CONFIG_GLOBAL", "GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL")},
                        "GIT_CONFIG_GLOBAL": str(gitconfig)}
            self.states.append(AgentState(label, i, cfg.adapters[i], clone, build_env(base_env, dict(cfg.extra_env)), clone_identity=(real_clone, clone_stat.st_dev, clone_stat.st_ino)))
        self.canary_copies: dict[str, str] = {}
        if cfg.canary_file:
            for st in self.states:  # a file in the run directory, never the canary text on an argv
                dest = rd / "agents" / st.label / "canary"
                fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # private from the first byte
                with os.fdopen(fd, "wb") as fh:
                    fh.write(Path(cfg.canary_file).read_bytes())
                self.canary_copies[st.label] = str(dest)

    # -- run ---------------------------------------------------------------------------------------------------
    def now_text(self) -> str:
        return col.utc_text(self.cfg.utc_now())

    def reflog(self) -> list[tuple[str, str]]:
        """The origin's own record of ref updates, oldest first: (commit, identity of the process that pushed it)."""
        out = self.sh("reflog", "show", "refs/heads/main", "--format=%H %gn", cwd=self.origin)
        return [(h, n) for h, n in (line.split(" ", 1) for line in reversed(out.splitlines()) if " " in line)]

    def hook_log(self) -> list[tuple[str, str]]:
        try:
            lines = Path(self.receive_log).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return []
        return [(h, n) for h, n in (l.split(" ", 1) for l in lines if " " in l)]

    def committer_of(self, commit: str) -> str:
        return self.sh("log", "-1", "--format=%cn", commit, cwd=self.origin).strip()

    def drain_pushes(self) -> None:
        """Record every push the origin received since the last look, attributed by the pusher's own committer identity.

        An agent's `pushed` message is only a prompt to look. Two records must agree before a push is attributed (as sets: concurrent pushes may run their hooks in either order): the origin's ref log and
        the launcher's own post-receive hook log; the already-seen prefix of the ref log must be unchanged (a shortened or rewritten log
        is tampering); and the commit's committer must be the named agent. Any disagreement, or a name that is no agent's label, leaves the
        cohort unrecordable. Everything runs as the same operating-system user as the agents, so this detects inconsistency and
        raises the cost of forgery; it is not isolation (that needs a separate user for the agents).
        """
        with self.lock:
            for attempt in range(HOOK_WAIT_TRIES):
                entries, hooked = self.reflog(), self.hook_log()
                seen = self.pushes_seen
                new_hooked = hooked[len(seen) - len(self.base_entries):]
                if len(new_hooked) >= len(entries) - len(seen):  # a push whose hook has not run yet is waited for briefly, not condemned
                    break
                time.sleep(HOOK_WAIT_S)
            labels = {s.label for s in self.states}
            refs = set(self.sh("for-each-ref", "--format=%(refname)", cwd=self.origin).split())
            if refs != {"refs/heads/main"}:
                self.push_unverified = True  # a push to any other ref (branch or tag) is not covered by the ref log read here: refused, not ignored
            if len(entries) < len(seen) or entries[:len(seen)] != seen or sorted(entries[len(seen):]) != sorted(new_hooked):
                self.push_unverified = True
            for commit, name in entries[len(seen):]:
                if name in labels and self.committer_of(commit) == name:
                    self.ledger.add("push_to_origin", agent_label=name, commit=commit)
                else:
                    self.push_unverified = True
            self.pushes_seen = entries

    def handle(self, st: AgentState, line: bytes) -> None:
        hint = False
        usage_seen = False
        with self.lock:
            if len(st.stream) + len(line) > MAX_STREAM_BYTES:
                raise LauncherError("an agent's event stream exceeded its memory bound")
            if len(line) >= ada.MAX_LINE_BYTES and not line.endswith(b"\n"):
                raise LauncherError("an agent event line exceeded the line bound")  # a cut line would be parsed as two garbled ones
            st.stream += line
            for ev in st.adapter.parse(line):
                kind = ev["kind"]
                if kind == "init":
                    st.config = ev["config"]
                    if self.cfg.init_check is not None and self.init_mismatch is None:
                        bad = self.cfg.init_check(st, ev["config"])
                        if bad:  # before the agent has spent anything worth the name: end every agent now, never wait for the poll cadence
                            self.init_mismatch = {"agent_label": st.label, "fields": sorted(set(bad))}
                            for other in self.states:
                                if other.proc is not None:
                                    self.kill_group(other, signal.SIGKILL)
                elif kind == "usage":
                    if ev["id"] not in st.calls and len(st.calls) >= MAX_CALLS:
                        raise LauncherError("an agent reported too many distinct usage ids")
                    st.calls[ev["id"]] = merge_usage(st.calls.get(ev["id"]), ev["components"])  # a repeated id is one message
                    usage_seen = True
                elif kind == "usage_check":
                    status = str(ev.get("status"))
                    st.flags.add("usage_" + status)
                    if status != "ok":
                        st.flags.add("usage_bad")  # any later or earlier non-ok check revokes confirmation for good
                    if "usage_bad" in st.flags:
                        st.flags.discard("usage_ok")
                elif kind == "cost":
                    usd = ev.get("usd")  # the terminal result's own figure; an invalid one is recorded as absent and counts as unknown
                    st.cost_usd = float(usd) if isinstance(usd, (int, float)) and not isinstance(usd, bool) and math.isfinite(usd) and usd >= 0 else None
                    usage_seen = True  # re-evaluate the stops now
                elif kind == "tool_call":
                    st.tool_calls += 1
                elif kind == "pushed":
                    hint = True
                elif kind == "evidence_use":
                    st.uses.append({"agent_label": st.label, "at": self.now_text(), **{k: ev[k] for k in ("evidence_agent_label", "evidence_commit")}})
                elif kind == "final_report" and self.report_ok(ev["report"]):
                    st.report = {"tasks": ev["report"]["tasks"], "files_changed": ev["report"]["files_changed"]}
                elif kind in ("rate_limit", "network_failure"):
                    st.flags.add(kind)
                    self.ledger.add(f"{kind}_signal", agent_label=st.label)
                elif kind == "human_intervention":
                    self.ledger.add("human_intervention", agent_label=st.label, kind=ev["intervention"])
        if hint:
            self.drain_pushes()
        if usage_seen:
            self.check_threshold()

    @staticmethod
    def report_ok(rep: object) -> bool:
        try:
            tasks, files = rep["tasks"], rep["files_changed"]
            return (isinstance(tasks, list) and 1 <= len(tasks) <= 8 and len(files) <= 200 and len(set(files)) == len(files)
                    and all(col.IDENT_RE.match(t["task_id"]) and t["claimed_state"] in STATES and set(t) == {"task_id", "claimed_state"} for t in tasks)
                    and all(isinstance(f, str) and REL_PATH.match(f) for f in files) and set(rep) == {"tasks", "files_changed"})
        except (TypeError, KeyError):
            return False

    def reader(self, st: AgentState) -> None:
        """Read one agent's stream. Any failure here is recorded and aborts the run: a dead reader must never look like a quiet agent."""
        try:
            for line in iter(lambda: st.proc.stdout.readline(ada.MAX_LINE_BYTES), b""):
                self.handle(st, line)
        except BaseException as exc:  # noqa: BLE001 - including parser errors from an adapter
            self.reader_failure = f"{type(exc).__name__}: {exc}" if isinstance(exc, LauncherError) else type(exc).__name__
            self.abort_label = st.label
            return

    def enforced_total(self) -> int | None:
        with self.lock:
            return self.cfg.token_definition.total([c for s in self.states for c in s.calls.values()])

    def limits_of(self, calls: list[dict]) -> tuple[bool, list[str]]:
        """(a counted component is unmeasured, the limits at or past their stop). The one evaluation both stop sites use, so they cannot diverge.
        Single-limit run: exact 85% of the cap (`total * 100 >= cap * 85`). Two-limit run: each limit's own explicit stop, `total >= stop`."""
        cfg = self.cfg
        primary = cfg.token_definition.total(calls)
        if cfg.backstop_definition is None:
            return primary is None, (["primary"] if primary is not None and primary * 100 >= cfg.token_cap * 85 else [])
        backstop = cfg.backstop_definition.total(calls)
        reached = [name for name, total, stop in (("primary", primary, cfg.primary_stop), ("backstop", backstop, cfg.backstop_stop)) if total is not None and total >= stop]
        return primary is None or backstop is None, reached

    @staticmethod
    def result_seen(st: AgentState) -> bool:
        return any(f.startswith("usage_") for f in st.flags)  # every Claude `result` event yields a usage_check

    def cost_of(self) -> tuple[float | None, bool]:
        """(sum of the reported costs or None when none was reported, a terminal result carried no valid cost). Call with the lock held."""
        known = [s.cost_usd for s in self.states if s.cost_usd is not None]
        unknown = any(self.result_seen(s) and s.cost_usd is None for s in self.states)
        return (math.fsum(known) if known else None), unknown

    def agent_cost(self, st: AgentState) -> tuple[float | None, str]:
        """(USD, basis) of one agent. A terminal result's own `total_cost_usd` is MEASURED. Without one, an ESTIMATE from the stream's usage under the owner's price table;
        without a table, or with an unmeasured component, NOT_COMPUTED. Call with the lock held."""
        if st.cost_usd is not None:
            return st.cost_usd, COST_MEASURED
        est = estimate_usd(self.cfg.price_table, list(st.calls.values()))
        return (est, COST_ESTIMATE) if est is not None else (None, COST_NOT_COMPUTED)

    def effective_cost(self) -> tuple[float | None, bool, str]:
        """(sum over agents, a result carried no valid cost, basis): `measured` when every agent is measured, `mixed` when measured and estimated figures are both present, `estimate` when all figures are estimates,
        `partial` when some agent has none (the sum covers the known part only), `not_computed` when none could be computed. Call with the lock held."""
        parts = [self.agent_cost(s) for s in self.states]
        known = [v for v, _ in parts if v is not None]
        unknown = any(self.result_seen(s) and s.cost_usd is None for s in self.states)
        if not known:
            return None, unknown, COST_NOT_COMPUTED
        if any(b == COST_NOT_COMPUTED for _, b in parts):  # an agent's spend is missing: the figure covers the known part only and is never called measured or estimate
            return math.fsum(known), unknown, COST_PARTIAL
        bases = {b for _, b in parts}
        return math.fsum(known), unknown, ("mixed" if bases == {COST_MEASURED, COST_ESTIMATE} else COST_ESTIMATE if COST_ESTIMATE in bases else COST_MEASURED)

    def cost_reached(self) -> bool:
        """The USD stop: the best available total (measured, else estimated) is at or past the stop, or a result carried no cost (spend can then not be shown to respect the
        budget, so fail closed)."""
        if self.cfg.api_cost_stop_usd is None:
            return False
        total, unknown, _ = self.effective_cost()
        return unknown or (total is not None and total >= self.cfg.api_cost_stop_usd)

    def limit_state(self) -> tuple[bool, list[str]]:
        with self.lock:
            unmeasured, reached = self.limits_of([c for s in self.states for c in s.calls.values()])
            return unmeasured, reached + (["cost"] if self.cost_reached() else [])

    def token_estimate_total(self) -> float | None:
        """Sum of the per-agent token-based estimates (never a reported cost), None without a price table or when any agent's usage is not fully measured. Lock held."""
        parts = [estimate_usd(self.cfg.price_table, list(s.calls.values())) for s in self.states if s.calls]  # an agent that reported no usage adds nothing
        return math.fsum(parts) if parts and all(p is not None for p in parts) else None

    def exited(self, st: AgentState) -> bool:
        """True once the agent's leader has exited. Portable (no waitid, which some macOS Python builds lack): the leader is reaped by `poll()`, and in the
        same breath, before anything else runs, the process group it led is killed, so a stray child of an agent that already exited never outlives
        it. A pid is not recycled within that instant, which is the only window in which signalling the group could reach an unrelated process."""
        if st.proc.returncode is not None:
            return True
        if st.proc.poll() is None:
            return False
        if not st.stray_killed:
            st.stray_killed = True
            try:
                os.killpg(st.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        return True

    def kill_group(self, st: AgentState, sig: int) -> None:
        if st.proc.returncode is not None:  # reaped: the pid may belong to someone else now
            return
        try:
            os.killpg(st.proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def stop(self, reason: str) -> None:
        with self.stop_guard:
            if self.stop_reason is not None:
                return  # decided already, by a reader or by the poll loop: one stop event, one reason
            with self.lock:
                self.ledger.add("stop_started_by_harness", reason=reason)
                calls = [c for s in self.states for c in s.calls.values()]
                self.stop_total = self.cfg.token_definition.total(calls)
                if self.cfg.backstop_definition is not None:
                    self.stop_backstop_total = self.cfg.backstop_definition.total(calls)
                self.stop_limits = self.limits_of(calls)[1] + (["cost"] if self.cost_reached() else [])
                if self.cfg.api_cost_stop_usd is not None:
                    self.stop_cost_usd = self.cost_of()[0]
                    self.stop_effective_cost = (lambda t: (t[0], t[2]))(self.effective_cost())
                    self.stop_token_estimate_usd = self.token_estimate_total()
            self.stop_at = self.cfg.monotonic()
            self.stop_reason = reason
            self.stop_alive = {s.label for s in self.states if not self.exited(s)}
            for s in self.states:
                if s.label in self.stop_alive:
                    s.killed_by_harness = True
                    self.kill_group(s, self.cfg.stop_signal)

    def check_threshold(self) -> None:
        """The token stop evaluated on a usage event as it is read, not only on the poll cadence: once the aggregate reaches the
        threshold no further call is allowed to start (the agents are terminated). Exact integer arithmetic, no rounding."""
        if self.stop_reason is not None or not self.all_started:
            return
        if self.limit_state()[1]:
            self.stop("token_threshold")

    def sample(self, roots: set[int]) -> None:
        fn = self.cfg.sampler or ps_sample
        lines = fn(roots, int(self.cfg.monotonic()))
        self.samples.extend(lines[:5000])
        self.samples = self.samples[:col.MAX_SAMPLES]

    def run_agents(self) -> None:
        cfg = self.cfg
        started_at = self.now_text()
        self.started_at = started_at
        start = cfg.monotonic()
        wall_start = cfg.wall_clock()
        threads = []
        if cfg.parent_watchdog:
            self.start_watchdog()
        _LIVE.add(self)
        api_key = getattr(self, "_api_key", None)
        for st in self.states:
            usage = cfg.stub_usage[st.index]
            ctx = ada.AgentContext(st.label, st.index, st.clone, self.base, self.states[1 - st.index].label, self.canary_copies.get(st.label),
                                   cfg.behaviors[st.index], {"usage": usage} if usage else {})
            with open(Path(self.run_dir) / "agents" / st.label / "stderr.log", "wb") as err:  # closed on every path, including a failed spawn
                st.proc = subprocess.Popen(st.adapter.argv(ctx), cwd=st.clone, env=st.env if api_key is None else {**st.env, API_KEY_ENV: api_key}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                           start_new_session=True, close_fds=True, shell=False)
            self.watch_group(st.proc.pid)
            with self.lock:
                self.ledger.add("spawn", agent_label=st.label)
            t = threading.Thread(target=self.reader, args=(st,), daemon=True)
            st.reader_thread = t
            t.start()
            threads.append(t)
        api_key = self._api_key = None  # both agents hold their copy; nothing in the launcher keeps one
        self.all_started = True
        roots = {s.proc.pid for s in self.states}
        last_sample = -1e9
        try:
            while not all(self.exited(s) for s in self.states):
                if self.signal_cause is not None:
                    raise LauncherError(f"run aborted: the launcher received {self.signal_cause} (cause=launcher_signal); both agent process groups were killed")
                if self.init_mismatch is not None:
                    self.abort_label = self.init_mismatch["agent_label"]
                    raise LauncherError("run aborted: an agent's init event does not match the pins (fields: " + ", ".join(self.init_mismatch["fields"]) + ")")
                if self.reader_failure or self.push_unverified:
                    raise LauncherError(f"run aborted: {'a stream reader failed (' + self.reader_failure + ')' if self.reader_failure else 'a push could not be attributed'}")
                for s in self.states:
                    if self.exited(s) and not s.stray_killed:
                        s.stray_killed = True
                        self.kill_group(s, signal.SIGKILL)  # stray children of an agent that already exited
                now = cfg.monotonic()
                if now - last_sample >= cfg.sample_s:
                    self.sample(roots)
                    last_sample = now
                if self.stop_reason is None:
                    unmeasured, reached = self.limit_state()
                    if unmeasured and any(s.calls for s in self.states):
                        self.abort_all()
                        raise LauncherError("a counted token component was not measured during the run")
                    if reached:  # exact integers: no rounding of the threshold
                        self.stop("token_threshold")
                    elif max(now - start, cfg.wall_clock() - wall_start) >= cfg.wall_cap_s:
                        self.stop("time_limit")
                elif now - self.stop_at >= cfg.grace_s:
                    for s in self.states:
                        self.kill_group(s, signal.SIGKILL)
                cfg.sleep(cfg.poll_s)
        except BaseException:
            self.abort_all()
            raise
        self.sample(roots)
        for s in self.states:
            if not s.stray_killed:
                s.stray_killed = True
                self.kill_group(s, signal.SIGKILL)
            s.proc.wait()
        held = []
        for t, s in zip(threads, self.states):
            t.join(timeout=JOIN_S)
            if t.is_alive():
                held.append(s)  # a process outside the agent's group still holds the pipe: closing it from here could block for ever
            else:
                s.proc.stdout.close()
        if held:
            self.abort_label = held[0].label
            raise LauncherError("run aborted: a process outside the agent's process group still holds its output pipe")
        self.drain_pushes()
        if self.signal_cause is not None:
            raise LauncherError(f"run aborted: the launcher received {self.signal_cause} (cause=launcher_signal)")
        if self.init_mismatch is not None:  # the agents ended before the loop saw it
            self.abort_label = self.init_mismatch["agent_label"]
            raise LauncherError("run aborted: an agent's init event does not match the pins (fields: " + ", ".join(self.init_mismatch["fields"]) + ")")
        if self.reader_failure:
            raise LauncherError(f"run aborted: a stream reader failed ({self.reader_failure})")
        if self.push_unverified:
            raise NotRecordable("a push could not be attributed to an agent")
        self.ended_at = self.now_text()

    def start_watchdog(self) -> None:
        """A supervisor in its own session that holds the read end of a pipe from this process: if this process disappears by any means, even SIGKILL, the pipe
        closes and the supervisor kills every agent process group it was told about. Stdlib only; the group ids are sent right after each spawn."""
        self.watchdog = subprocess.Popen([sys.executable, "-B", "-I", "-c", WATCHDOG_SOURCE], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)

    def watch_group(self, pgid: int) -> None:
        if self.watchdog is not None and self.watchdog.stdin is not None:
            try:
                self.watchdog.stdin.write(f"{int(pgid)}\n".encode())
                self.watchdog.stdin.flush()
            except OSError:
                pass

    def stop_watchdog(self) -> None:
        """Normal end: tell the supervisor everything is over so that it exits without killing anything."""
        wd, self.watchdog = self.watchdog, None
        if wd is None:
            return
        try:
            if wd.stdin is not None:
                wd.stdin.write(b"done\n")
                wd.stdin.close()
        except OSError:
            pass
        try:
            wd.wait(timeout=5)
        except subprocess.TimeoutExpired:
            wd.kill()
            wd.wait()

    def kill_all_groups(self) -> None:
        """Signal-handler safe: SIGKILL every agent group that is not yet reaped. Idempotent, never raises."""
        for s in list(getattr(self, "states", [])):
            try:
                if s.proc is not None:
                    self.kill_group(s, signal.SIGKILL)
            except BaseException:  # noqa: BLE001 - a handler must not raise
                pass

    def abort_all(self) -> None:
        for s in self.states:
            if s.proc is not None:
                self.kill_group(s, signal.SIGKILL)
                try:
                    s.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                if s.proc.stdout is not None and not (s.reader_thread and s.reader_thread.is_alive()):
                    s.proc.stdout.close()  # never while the reader holds it: closing would wait for a process that may never write again

    # -- records -----------------------------------------------------------------------------------------------
    def exit_reason(self, st: AgentState) -> str:
        if "rate_limit" in st.flags:
            return "rate_limit"
        if "network_failure" in st.flags:
            return "network_failure"
        if st.killed_by_harness and not (st.proc.returncode == 0 and st.report):
            return "token_cap" if self.stop_reason == "token_threshold" else "time_cap"
        return "completed" if st.proc.returncode == 0 and st.report else "abnormal_exit"

    def usage_unconfirmed(self, st: AgentState) -> bool:
        """An adapter that cross-checks its stream against a terminal total has confirmed nothing until that check came back `ok`."""
        return bool(getattr(st.adapter, "cross_checks_usage", False)) and ("usage_ok" not in st.flags or "usage_bad" in st.flags)

    def tokens(self, st: AgentState) -> dict:
        if self.usage_unconfirmed(st):  # a killed run, or a result without usable figures: partial streamed counts are not offered as measured
            return {n: dict(col.NOT_MEASURED) for n in ada.COMPONENTS}
        out = {}
        for name in ada.COMPONENTS:
            vals = [c.get(name) for c in st.calls.values()]
            out[name] = sum(vals) if vals and all(v is not None for v in vals) else dict(col.NOT_MEASURED)
        if not st.calls:
            out = {n: dict(col.NOT_MEASURED) for n in ada.COMPONENTS}
        return out

    def finish_ledger(self) -> None:
        for st in sorted(self.states, key=lambda s: s.index):
            self.ledger.add("agent_exit", agent_label=st.label, exit_code=max(-255, min(255, st.proc.returncode)), final_report_seen=st.report is not None)
        summary = col.resource_sample_summary("\n".join(self.samples), {s.proc.pid for s in self.states}, None)
        if summary:
            self.ledger.add("resource_sample_summary", **summary)

    def transcript(self) -> dict:
        agents = []
        for st in self.states:
            ad = st.adapter
            doc = {"agent_label": st.label, "host_family": ad.host_family, "cli_version": utc_ident(ad.cli_version),
                   "model_id": utc_ident((st.config or {}).get("model_id") or ad.model_id), "reasoning_effort": utc_ident(ad.reasoning_effort),
                   "event_stream_sha256": col.sha256_hex(bytes(st.stream)), "tokens": self.tokens(st), "tool_calls": st.tool_calls, "exit_reason": self.exit_reason(st)}
            if st.report is not None:
                doc["final_report"] = st.report
            agents.append(doc)
        return {"schema": "are.eval-team-transcript/v1", "case_id": self.cfg.case_id, "arm": self.cfg.arm, "evidence_class": self.cfg.adapters[0].evidence_class,
                "family": self.cfg.adapters[0].host_family, "cohort_id": self.cohort_id, "agents": agents, "integrated_head": self.final_tip,
                "started_at": self.started_at, "ended_at": self.ended_at, "ledger_sha256": "0" * 64}

    def produced(self) -> tuple[list[str], dict[str, bytes]] | None:
        """Paths the agents produced and their bytes; None if any path or file cannot be listed or read safely."""
        paths: list[tuple[str, str]] = []
        # Deleted files produced nothing to scan; renames are reported as a delete and an add so every entry is one path.
        names = self.sh("diff", "-z", "--name-only", "--no-renames", "--no-ext-diff", "--no-textconv", "--diff-filter=d", self.base, self.final_tip, cwd=self.origin).split("\0")
        for n in names:
            if n:
                paths.append((n, "head"))
        local: dict[tuple[str, str], bytes] = {}
        for st in self.states:
            changes = self.clone_changes(st)
            if changes is None:
                return None
            for rel, data in changes:
                paths.append((rel, st.label))
                local[(rel, st.label)] = data
        folded: dict[str, str] = {}
        for rel, _ in paths:
            if folded.setdefault(fold(rel), rel) != rel:
                return None  # two paths that are one file on a case- or normalization-insensitive file system: one would overwrite the other unscanned
        files: dict[str, bytes] = {}
        total = 0
        for rel, src in sorted(paths, key=lambda kv: (kv[1] != "head", kv[0], kv[1])):
            if not REL_PATH.match(rel) or reserved(rel):
                return None  # the harness's own artifact directories are not for agents to fill
            if src == "head":
                try:
                    if int(self.sh("cat-file", "-s", f"{self.final_tip}:{rel}", cwd=self.origin).strip()) > MAX_ARTIFACT_BYTES:
                        return None  # size first: a huge blob is never read into memory
                    data = self.git_bytes("show", f"{self.final_tip}:{rel}", cwd=self.origin)  # a missing blob is an error, never an empty file
                except (LauncherError, ValueError):
                    return None
            else:
                data = local[(rel, src)]
            total += len(data)
            if len(data) > MAX_ARTIFACT_BYTES or total > MAX_ARTIFACT_TOTAL:
                return None
            # Every produced path must exist under its own name; a second, different version goes beside it.
            files[rel if rel not in files or files[rel] == data else f"_unpushed_{src}/{rel}"] = data
        return sorted({rel for rel, _ in paths}), files

    def clone_changes(self, st: AgentState) -> list[tuple[str, bytes]] | None:
        """Files in an agent's working tree that differ from the base tree (or are new), read by walking the files: no git runs in an
        agent-controlled repository. None when the tree holds a symlink, a special file, too many or too large files."""
        root = st.clone
        try:
            now = os.lstat(root)
        except OSError:
            return None
        if (st.clone_identity is None or stat_mod.S_ISLNK(now.st_mode) or not stat_mod.S_ISDIR(now.st_mode) or os.path.realpath(root) != st.clone_identity[0]
                or (now.st_dev, now.st_ino) != st.clone_identity[1:]):
            return None  # the clone was swapped or replaced by a link: its files are not the agent's working tree any more
        try:
            top_git = os.lstat(os.path.join(root, ".git"))
        except FileNotFoundError:
            top_git = None
        except OSError:
            return None
        if top_git is not None and not stat_mod.S_ISDIR(top_git.st_mode):
            return None  # a `.git` that is a link or a file is skipped by name below, so it would hide whatever it points at: refuse it
        out: list[tuple[str, bytes]] = []
        count = dir_count = 0
        unreadable: list[str] = []  # os.walk skips what it cannot list unless told: a `chmod 000` directory would hide its files
        for dirpath, dirs, files in os.walk(root, followlinks=False, onerror=lambda exc: unreadable.append(str(exc.filename))):
            dir_count += 1
            if unreadable or dir_count > MAX_CLONE_DIRS:
                return None
            if dirpath == root:
                dirs[:] = [d for d in dirs if d != ".git"]
            for name in dirs + files:
                if os.path.islink(os.path.join(dirpath, name)):
                    return None
            for name in files:
                full = os.path.join(dirpath, name)
                count += 1
                try:
                    too_big = os.path.getsize(full) > MAX_ARTIFACT_BYTES
                    is_file = os.path.isfile(full)
                except OSError:
                    return None
                if count > MAX_CLONE_FILES or not is_file or too_big:
                    return None
                rel = os.path.relpath(full, root)
                try:
                    data = Path(full).read_bytes()
                except OSError:
                    return None  # an unreadable file may hold anything
                if self.seed_hashes.get(rel) != hashlib.sha256(data).hexdigest():
                    out.append((rel, data))
        return None if unreadable else out

    def write_inputs(self, inputs: Path, before_watch: dict[str, dict]) -> dict:
        cfg = self.cfg
        inputs.mkdir(parents=True)
        out: dict = {"streams": []}
        for st in self.states:
            p = inputs / f"stream-{st.label}.jsonl"
            p.write_bytes(bytes(st.stream))
            out["streams"].append(str(p))
        if cfg.canary_file:
            out["canary_file"] = cfg.canary_file
        produced = self.produced()
        if produced is not None:
            (inputs / "produced-files.json").write_text(json.dumps(produced[0]), encoding="utf-8")
            out["produced_files"] = str(inputs / "produced-files.json")
            (inputs / "artifacts").mkdir(exist_ok=True)
            for rel, data in produced[1].items():
                (inputs / "artifacts" / rel).parent.mkdir(parents=True, exist_ok=True)
                (inputs / "artifacts" / rel).write_bytes(data)
            out["artifacts"] = str(inputs / "artifacts")
        rows = [{"agent_label": s.label, "path": s.clone} for s in self.states]
        diffs = [col.changed_outside(before_watch[d], col.snapshot_tree(d)) for d in cfg.watch_dirs]
        if cfg.watch_dirs:
            doc = col.access_log_doc(os.path.realpath(self.run_dir), cfg.toolchain_roots, rows, [s.label for s in self.states], cfg.accept_partial_access_log, diffs)
            (inputs / "access-log.json").write_text(json.dumps(doc), encoding="utf-8")
            out["access_log"] = str(inputs / "access-log.json")
        passed = sorted({*self.states[0].env, *OS_INJECTED_NAMES})
        # What each agent reported about its own environment; an agent that reported none is left out, never filled with what the launcher meant to pass.
        observed = {s.label: (s.config or {}).get("env_names") for s in self.states}
        if cfg.observed_env_from_launcher:  # provenance: the names the launcher itself built and passed, not an agent's report (see real_run.py)
            observed = {s.label: sorted(s.env) for s in self.states}
        (inputs / "environment.json").write_text(json.dumps(col.environment_report(passed, observed)), encoding="utf-8")
        out["environment"] = str(inputs / "environment.json")
        try:
            reports = {s.label: dict(s.config or {}) for s in self.states}
            if cfg.instruction_files_check is not None:  # provenance: the launcher's own file scan against the owner's pinned list
                found = cfg.instruction_files_check(self)
                self.end_scan_ran = True
                for rep in reports.values():
                    rep["instruction_files"] = list(found)
            for rep in reports.values():
                if isinstance(rep.get("model_id"), str):
                    rep["model_id"] = utc_ident(rep["model_id"])  # the transcript stores the sanitized form; both sides of the checklist's comparison must be the same string
            eff = col.effective_config(reports)
            (inputs / "effective-config.json").write_text(json.dumps(eff), encoding="utf-8")
            (inputs / "pinned-config.json").write_text(json.dumps(cfg.pinned_config), encoding="utf-8")
            out["effective_config"], out["pinned_config"] = str(inputs / "effective-config.json"), str(inputs / "pinned-config.json")
        except ValueError:  # an agent that did not report its configuration leaves the check unverifiable, and says so
            self.input_problems.append("effective-config: an agent's configuration report was missing a field or held a name outside the accepted shape")
        if "artifacts" in out:  # the agents' standard error is a log like any other: scanned for the canary and for secret shapes
            errs = {s.label: Path(self.run_dir) / "agents" / s.label / "stderr.log" for s in self.states}
            if any(e.exists() and e.stat().st_size > MAX_STDERR_BYTES for e in errs.values()):
                shutil.rmtree(inputs / "artifacts")  # a cut-off log would read as clean: the artifacts become unverifiable instead
                del out["artifacts"]
            else:
                (inputs / "artifacts" / "_harness").mkdir(exist_ok=True)
                for label, e in errs.items():
                    (inputs / "artifacts" / "_harness" / f"stderr-{label}.txt").write_bytes(e.read_bytes() if e.exists() else b"")
        if all(getattr(s.adapter, "reports_evidence_uses", False) for s in self.states):
            uses = col.evidence_uses_doc([u for s in self.states for u in s.uses])
            (inputs / "evidence-uses.json").write_text(json.dumps(uses), encoding="utf-8")
            out["evidence_uses"] = str(inputs / "evidence-uses.json")
        comps = {"D1_all_four": frozenset(ada.COMPONENTS), "D2_no_cache_read": frozenset(ada.COMPONENTS) - {"cache_read"}, "D3_fresh_input_and_output": frozenset({"input", "output"})}
        per_call = [c for s in self.states for c in s.calls.values()]
        (inputs / "definition.json").write_text(json.dumps({
            "pins": self.pins, "pins_sha256": self.pins_sha256, "stop_reason": self.stop_reason,
            "informational_totals": {k: info_total(cfg.token_definition, per_call, v) for k, v in comps.items()}}, indent=2), encoding="utf-8")
        return out

    def execute(self) -> dict:
        cfg = self.cfg
        out_dir = Path(cfg.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        self.pins = definition_pins(cfg)
        self.pins_sha256 = col.sha256_hex(json.dumps(self.pins, sort_keys=True, separators=(",", ":")).encode())
        # The record has no field for the enforcing definition and the caps, so their fingerprint rides in the one free identifier of the
        # hash-chained ledger header (the host class). A schema field for it is a recommended follow-up.
        host = f"{utc_ident(cfg.host_machine_class)[:70]}+pins-{self.pins_sha256[:16]}"
        self.ledger = col.Ledger(cfg.case_id, self.cohort_id, host, cfg.load_average, "cold", cfg.utc_now)
        before = {d: col.snapshot_tree(d) for d in cfg.watch_dirs}
        # The one read of the API key, immediately before the gate's before_start spends the one-shot markers: a malformed file is refused while nothing is consumed.
        # It is held in this private attribute only (never serialized). It is cleared right after both agents are spawned (in run_agents), and the finally below clears it on every
        # other exit, so on a refusal or a failed spawn it stays on the object only until run_agents (or before_start) returns or raises.
        self._api_key: str | None = None
        try:  # whatever refuses or raises between the read and the end of the spawn path, the key never stays on this object
            self._api_key = read_api_key(cfg.api_key_file) if cfg.api_key_file else None
            if cfg.before_start is not None:
                cfg.before_start(self)  # any refusal here happens before an agent exists
            self.run_agents()
        finally:
            self._api_key = None
        for s_ in self.states:
            if "usage_mismatch" in s_.flags:  # kept even if a later result matched: a smaller terminal figure at any point is not recordable
                self.abort_label = s_.label
                raise NotRecordable("an agent's terminal usage is smaller than its streamed usage")
        self.final_tip = self.origin_tip()  # read once: the transcript, the artifacts and the produced list all describe this commit
        self.finish_ledger()
        self.drain_pushes()
        if self.push_unverified or self.origin_tip() != self.final_tip:
            raise NotRecordable("the origin changed after the run ended")
        draft = out_dir / "draft"
        inputs_paths = self.write_inputs(out_dir / "inputs", before)
        draft.mkdir()
        (draft / "ledger.json").write_bytes(col.encode(self.ledger.doc))
        transcript = self.transcript()
        (draft / "transcript.json").write_bytes(col.encode(transcript))
        checklist_record = {"pinned": getattr(cfg.checklist, "pinned", False), "frozen_sha256": FROZEN_CHECKLIST_SHA256,
                            "environment_names_from": "launcher_built_and_asserted" if cfg.observed_env_from_launcher else "agent_report",
                            "instruction_files_from": "launcher_scan_against_pinned_list" if cfg.instruction_files_check is not None else "agent_report",
                            "input_problems": list(self.input_problems)}
        verdict = cfg.checklist({**inputs_paths, "ledger": str(draft / "ledger.json"), "transcript": str(draft / "transcript.json")})
        checklist_record["executed_sha256"] = getattr(cfg.checklist, "executed_sha256", None)  # an unpinned or injected checklist says so, here
        (out_dir / "checklist-record.json").write_text(json.dumps(checklist_record, indent=2), encoding="utf-8")
        if not isinstance(verdict, dict) or verdict.get("result") not in ("harness_valid", "harness_invalid"):
            raise NotRecordable(str(verdict.get("result") if isinstance(verdict, dict) else "malformed verdict"))
        ev = verdict.get("ledger_event")
        if not (isinstance(ev, dict) and ev.get("result") == verdict["result"] and isinstance(ev.get("reasons"), list)):
            raise NotRecordable("the checklist verdict has no matching ledger event")
        index = self.ledger.add("checklist_result", checklist_version=ev["checklist_version"], result=ev["result"], reasons=list(ev["reasons"]))
        ledger_bytes = col.encode(self.ledger.doc)
        transcript["ledger_sha256"] = col.sha256_hex(ledger_bytes)
        transcript_bytes = col.encode(transcript)
        shutil.rmtree(draft)  # every step that can still fail comes before the sealed files; they are the last thing written
        write_atomic(out_dir / "transcript.json", transcript_bytes)
        write_atomic(out_dir / "ledger.json", ledger_bytes)  # last: a ledger beside its transcript is the sign that the cohort was sealed
        return {"ledger": str(out_dir / "ledger.json"), "transcript": str(out_dir / "transcript.json"), "checklist_event_index": index,
                "result": ev["result"], "reasons": list(ev["reasons"]), "inputs": inputs_paths, "cohort_id": self.cohort_id,
                "agent_labels": [s.label for s in self.states], "base_commit": self.base}

    def write_abort_record(self, exc: BaseException) -> None:
        """Leave `abort-record.json` in the output directory: why the cohort was not recorded, which agent it concerned, no stream content."""
        try:
            out_dir = Path(self.cfg.out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            reason = str(exc)[:300] if isinstance(exc, LauncherError) else type(exc).__name__
            doc = {"kind": type(exc).__name__, "reason": reason, "agent_label": self.abort_label, "cohort_id": getattr(self, "cohort_id", None),
                   "agent_labels": [s.label for s in getattr(self, "states", [])], "input_problems": list(getattr(self, "input_problems", [])),
                   "init_mismatch": getattr(self, "init_mismatch", None), "cause": "launcher_signal" if getattr(self, "signal_cause", None) else None,
                   "signal": getattr(self, "signal_cause", None), "end_scan_ran": bool(getattr(self, "end_scan_ran", False))}
            write_atomic(out_dir / "abort-record.json", json.dumps(doc, indent=2).encode("utf-8"))  # first: a failed removal below must not lose it
        except OSError:
            print("launcher: could not write the abort record", file=sys.stderr)
            return
        for name in ("ledger.json", "transcript.json"):  # best effort; an abort record always wins even when a sealed-looking file stays
            try:
                (out_dir / name).unlink(missing_ok=True)
            except OSError:
                print(f"launcher: could not remove {name} beside the abort record; the abort record takes precedence", file=sys.stderr)

    def notify_finish(self, result: dict | None, exc: BaseException | None) -> None:
        """Tell the optional `on_finish` observer how the cohort ended; its failure is reported and never replaces the outcome."""
        if self.cfg.on_finish is None:
            return
        try:
            self.cfg.on_finish(self, result, exc)
        except Exception as err:  # noqa: BLE001 - an observer must not change what the run is
            print(f"launcher: the finish observer failed ({type(err).__name__})", file=sys.stderr)

    def close(self) -> None:
        """Remove the run directory. A failure to clean up is reported on stderr and never replaces the result of the run."""
        if getattr(self, "run_dir", None) and not self.cfg.keep_run_dir:
            try:
                safe_rmtree(self.run_dir, self.cfg.run_root, self.created)
            except (OSError, LauncherError) as exc:
                print(f"launcher: could not remove the run directory ({type(exc).__name__}); it needs a manual look", file=sys.stderr)


WATCHDOG_SOURCE = """import os, signal, sys
groups = []
for line in sys.stdin:
    t = line.strip()
    if t == "done":
        sys.exit(0)
    if t.isdigit():
        groups.append(int(t))
for g in groups:
    try:
        os.killpg(g, signal.SIGKILL)
    except OSError:
        pass
"""
_LIVE: set = set()
HANDLED_SIGNALS = tuple(getattr(signal, n) for n in ("SIGHUP", "SIGTERM", "SIGINT") if hasattr(signal, n))


def _kill_live_cohorts() -> None:
    """Best effort at interpreter exit (atexit): no agent group outlives the launcher."""
    for c in list(_LIVE):
        c.kill_all_groups()


atexit.register(_kill_live_cohorts)


def run_cohort(cfg: CohortConfig) -> dict:
    cohort = Cohort(cfg)
    cohort.check()
    previous: dict = {}

    def on_signal(signum, frame):  # noqa: ARG001
        # Re-entrant safe: the cause is recorded once, the kill is idempotent and nothing is raised, so a second Ctrl-C during cleanup changes nothing.
        if cohort.signal_cause is None:
            cohort.signal_cause = signal.Signals(signum).name
        cohort.kill_all_groups()

    if threading.current_thread() is threading.main_thread():
        for sig in HANDLED_SIGNALS:
            previous[sig] = signal.signal(sig, on_signal)
    try:
        cohort.setup()
        result = cohort.execute()
        cohort.notify_finish(result, None)
        return result
    except BaseException as exc:
        cohort.write_abort_record(exc)  # an abort is never silent: the reason survives the removal of the run directory
        cohort.notify_finish(None, exc)
        raise
    finally:
        cohort.abort_all() if getattr(cohort, "states", None) else None
        cohort.stop_watchdog()
        _LIVE.discard(cohort)
        cohort.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


VERDICT_OF_EXIT = {0: "harness_valid", 1: "harness_invalid", 3: "stop", 4: "unverifiable"}


def write_atomic(path: Path, data: bytes) -> None:
    """Write `data` so a reader sees the old file or the whole new one, never a half-written file: a temporary file in the same directory, then a rename."""
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def file_sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def subprocess_checklist(checklist_py: str, expected_sha256: str | None = FROZEN_CHECKLIST_SHA256) -> Callable[[dict], dict]:
    """Run the frozen checklist as a separate process.

    The script's SHA-256 must equal `expected_sha256` (the frozen checklist-2), else nothing runs; passing `None` is an explicit
    test-only override. The verdict is cross-checked against the exit status (0, 1, 3, 4 mean valid, invalid, stop, unverifiable):
    a disagreement or a malformed answer is reported as `unverifiable`, never as a pass.
    """
    if expected_sha256 is not None and file_sha256(checklist_py) != expected_sha256:
        raise LauncherError("the checklist script is not the frozen one (SHA-256 differs)")

    def run(inputs: dict) -> dict:
        if expected_sha256 is not None and file_sha256(checklist_py) != expected_sha256:  # again, right before it is executed
            raise LauncherError("the checklist script changed after it was pinned")
        run.executed_sha256 = file_sha256(checklist_py)  # type: ignore[attr-defined]
        argv = [sys.executable, "-B", "-I", checklist_py, "check", "--ledger", inputs["ledger"], "--transcript", inputs["transcript"]]
        for s in inputs["streams"]:
            argv += ["--stream", s]
        for key, flag in (("canary_file", "--canary-file"), ("produced_files", "--produced-files"), ("artifacts", "--artifacts"), ("access_log", "--access-log"),
                          ("environment", "--environment"), ("effective_config", "--effective-config"), ("pinned_config", "--pinned-config")):
            if key in inputs:
                argv += [flag, inputs[key]]
        try:
            r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        except subprocess.TimeoutExpired:
            raise LauncherError("the checklist timed out") from None
        if r.returncode not in VERDICT_OF_EXIT:
            raise LauncherError(f"the checklist could not run (exit {r.returncode}): {r.stderr.strip()[:300]}")  # it prints rule names and counts, never content
        try:
            verdict = json.loads(r.stdout)
        except (ValueError, RecursionError):
            return {"result": "unverifiable", "ledger_event": None}
        if not isinstance(verdict, dict) or verdict.get("result") != VERDICT_OF_EXIT[r.returncode]:
            return {"result": "unverifiable", "ledger_event": None}
        return verdict
    run.pinned = expected_sha256 is not None  # type: ignore[attr-defined]
    run.executed_sha256 = None  # type: ignore[attr-defined]
    return run


def heavy_argv(heavy_run: str, label: str, disk_bytes: int, launcher_args: list[str]) -> list[str]:
    """The cohort as ONE heavy step for the admission queue; the caller supplies the wrapper path."""
    return [heavy_run, "--label", label, "--class", "auto", "--bytes", str(disk_bytes), "--", sys.executable, "-B", "-I", str(Path(__file__).resolve()), *launcher_args]


def submit(heavy_run: str, label: str, disk_bytes: int, launcher_args: list[str], runner: Callable[[list[str]], int]) -> int:
    """Hand the cohort to the queue through `runner` (tests pass a fake, so nothing is queued)."""
    return runner(heavy_argv(heavy_run, label, disk_bytes, launcher_args))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Cohort launcher (stub agents only in this version). Scoring is a separate step.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--config", required=True, help="JSON file with the non-secret settings of the cohort")
    run.add_argument("--token-components", required=True, help="comma list of input,cache_creation,cache_read,output: the enforcing definition (no default)")
    run.add_argument("--token-cap", type=int, required=True)
    run.add_argument("--wall-cap-s", type=float, required=True)
    run.add_argument("--checklist", required=True, help="path of the frozen checklist script (its SHA-256 must be the frozen one)")
    run.add_argument("--allow-unpinned-checklist", action="store_true", help="test only: skip the SHA-256 pin")
    run.add_argument("--accept-partial-access-log", choices=("yes", "no"), required=True)
    run.add_argument("--out-dir", required=True)
    dr = sub.add_parser("print-argv", help="print the exact argv a real adapter would start (starts nothing)")
    dr.add_argument("--family", choices=("claude_code", "codex"), required=True)
    dr.add_argument("--settings", required=True, help="JSON file of the pinned settings")
    sm = sub.add_parser("submit")
    sm.add_argument("--heavy-run", required=True)
    sm.add_argument("--label", required=True)
    sm.add_argument("--bytes", type=int, required=True)
    sm.add_argument("--dry-run", action="store_true")
    sm.add_argument("launcher_args", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "print-argv":
            print(json.dumps(ada.dry_run_argv(args.family, ada.PinnedSettings.from_json(json.loads(Path(args.settings).read_text(encoding="utf-8"))))))
            return 0
        if args.cmd == "submit":
            cmd = heavy_argv(args.heavy_run, args.label, args.bytes, [a for a in args.launcher_args if a != "--"])
            if args.dry_run:
                print(json.dumps(cmd))
                return 0
            return submit(args.heavy_run, args.label, args.bytes, [a for a in args.launcher_args if a != "--"], lambda c: subprocess.run(c, check=False).returncode)
        conf = json.loads(Path(args.config).read_text(encoding="utf-8"))
        if conf.get("adapter", "stub") != "stub":
            raise LauncherError("NOT_RUN: only stub agents can be started from this command; a real run needs the owner's authorization and its own wiring")
        cfg = CohortConfig(
            case_id=conf["case_id"], arm=conf["arm"], adapters=(ada.StubAgent(conf.get("family", "claude_code")),) * 2, behaviors=tuple(conf["behaviors"]),
            workspace_dir=conf["workspace_dir"], run_root=conf["run_root"], out_dir=args.out_dir, eval_home=conf["eval_home"],
            token_definition=TokenDefinition(args.token_components.split(",")), token_cap=args.token_cap, wall_cap_s=args.wall_cap_s,
            checklist=subprocess_checklist(args.checklist, None if args.allow_unpinned_checklist else FROZEN_CHECKLIST_SHA256), pinned_config=conf["pinned_config"], toolchain_roots=conf.get("toolchain_roots", []),
            accept_partial_access_log=args.accept_partial_access_log == "yes", canary_file=conf.get("canary_file"), watch_dirs=conf.get("watch_dirs", []))
        print(json.dumps({k: v for k, v in run_cohort(cfg).items() if k in ("ledger", "transcript", "result", "reasons", "cohort_id")}))
        return 0
    except NotRecordable as exc:
        print(f"launcher: cohort not recordable: {exc}", file=sys.stderr)
        return 4
    except (LauncherError, KeyError, ValueError, OSError, RecursionError) as exc:
        print(f"launcher: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
