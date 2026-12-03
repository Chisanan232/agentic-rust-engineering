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
  A process the harness stopped is recorded with its real exit status (a negative signal number). The runner
  and the checklist both treat a non-zero exit without a final report as an abnormal exit, so a cap stop is
  graded INVALID today. That conflicts with ADR 0009 sections 3 and 5 and is reported as an open decision; the
  launcher does not write a zero it did not observe.

Owner login
  The owner logs in once per family and arm, with that agent's own login command run with HOME set to the
  evaluation home directory (for example `HOME=<eval-home> <agent-cli>` and its login subcommand), on the machine
  that will run the cohort. The launcher checks the adapter's expected login files exist and nothing more.

Heavy step
  `submit` wraps a cohort as one heavy step for the host's resource-admission queue (`heavy-run --class auto`);
  the wrapper path is an argument, and tests inject a fake runner so nothing is queued.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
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
# Names the macOS runtime adds to every process at exec, outside the launcher's control; they carry a locale code, not a credential.
OS_INJECTED_NAMES = ("__CF_USER_TEXT_ENCODING",)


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
    utc_now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    sampler: Callable[[set[int], int], list[str]] | None = None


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


def build_env(base: dict[str, str], extra: dict[str, str]) -> dict[str, str]:
    """A minimal environment from named values only; a secret-looking name is refused."""
    for name in extra:
        if not col.ENV_NAME_RE.match(name) or SECRET_NAME.search(name):
            raise LauncherError("environment variable name refused")
    return {**base, **extra}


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
        self.git = shutil.which("git") or ""

    # -- setup -------------------------------------------------------------------------------------------------
    def check(self) -> None:
        cfg = self.cfg
        if cfg.arm not in ("A", "B", "C") or len(cfg.adapters) != 2 or len(cfg.behaviors) != 2:
            raise LauncherError("a cohort is two agents on one arm")
        a0, a1 = cfg.adapters
        if a0.host_family != a1.host_family or a0.evidence_class != a1.evidence_class:
            raise LauncherError("both agents of a cohort are of one family and one evidence class")
        for ad in cfg.adapters:
            if not cfg.token_definition.components <= ad.measurable_components:
                raise LauncherError("the enforcing token definition counts a component this agent family cannot measure")
            if not ad.reports_usage_during_run:
                raise LauncherError("this agent reports usage only at the end of a turn: the token cap cannot be enforced mid-run, so the owner must approve a different cap (ADR 0009 section 7)")
            if not ad.login_present(cfg.eval_home):
                raise LauncherError("the expected login state is missing in the evaluation home (the owner logs in once)")
        if not (isinstance(cfg.token_cap, int) and cfg.token_cap > 0 and cfg.wall_cap_s > 0):
            raise LauncherError("caps must be positive")
        if not self.git or not os.path.isdir(cfg.workspace_dir) or not os.path.isdir(cfg.eval_home):
            raise LauncherError("git, the workspace tree and the evaluation home must exist")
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
        r = subprocess.run([self.git, *argv], cwd=cwd, env=self.git_env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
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
        (rd / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n[user]\n\tname = are-harness\n\temail = harness@invalid\n[commit]\n\tgpgsign = false\n", encoding="utf-8")
        (rd / "githome").mkdir()
        self.git_env = {"PATH": "/usr/bin:/bin", "HOME": str(rd / "githome"), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(rd / "gitconfig"), "GIT_TERMINAL_PROMPT": "0"}
        seed = str(rd / "seed")
        shutil.copytree(cfg.workspace_dir, seed, symlinks=True)
        self.sh("init", "-q", "-b", "main", seed)
        self.sh("add", "-A", cwd=seed)
        self.sh("commit", "-q", "-m", "seed", cwd=seed)
        self.origin = str(rd / "origin.git")
        self.sh("clone", "-q", "--bare", seed, self.origin)
        self.base = self.origin_tip()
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
            base_env = {"PATH": cfg.toolchain_path, "HOME": cfg.eval_home, "CARGO_HOME": str(home / "cargo-home"), "CARGO_TARGET_DIR": str(home / "target"),
                        "CARGO_NET_OFFLINE": "true", "TMPDIR": str(home / "tmp"), "LANG": "C", "LC_ALL": "C",
                        **{k: v for k, v in self.git_env.items() if k != "HOME" and k != "PATH"}}
            self.states.append(AgentState(label, i, cfg.adapters[i], clone, build_env(base_env, dict(cfg.extra_env))))
        canary = None
        if cfg.canary_file:
            canary = Path(cfg.canary_file).read_text(encoding="utf-8").splitlines()[0].strip()
        self.canary = canary

    # -- run ---------------------------------------------------------------------------------------------------
    def now_text(self) -> str:
        return col.utc_text(self.cfg.utc_now())

    def handle(self, st: AgentState, line: bytes) -> None:
        with self.lock:
            st.stream += line
            for ev in st.adapter.parse(line):
                kind = ev["kind"]
                if kind == "init":
                    st.config = ev["config"]
                elif kind == "usage":
                    st.calls[ev["id"]] = ev["components"]  # a repeated id replaces: counted once
                elif kind == "tool_call":
                    st.tool_calls += 1
                elif kind == "pushed":
                    self.ledger.add("push_to_origin", agent_label=st.label, commit=self.origin_tip())  # the origin's word, not the agent's
                elif kind == "evidence_use":
                    st.uses.append({"agent_label": st.label, "at": self.now_text(), **{k: ev[k] for k in ("evidence_agent_label", "evidence_commit")}})
                elif kind == "final_report" and self.report_ok(ev["report"]):
                    st.report = {"tasks": ev["report"]["tasks"], "files_changed": ev["report"]["files_changed"]}
                elif kind in ("rate_limit", "network_failure"):
                    st.flags.add(kind)
                    self.ledger.add(f"{kind}_signal", agent_label=st.label)
                elif kind == "human_intervention":
                    self.ledger.add("human_intervention", agent_label=st.label, kind=ev["intervention"])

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
        for line in iter(lambda: st.proc.stdout.readline(ada.MAX_LINE_BYTES), b""):
            self.handle(st, line)

    def enforced_total(self) -> int | None:
        with self.lock:
            return self.cfg.token_definition.total([c for s in self.states for c in s.calls.values()])

    def kill_group(self, st: AgentState, sig: int) -> None:
        try:
            os.killpg(st.proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def stop(self, reason: str) -> None:
        with self.lock:
            self.ledger.add("stop_started_by_harness", reason=reason)
        self.stop_reason = reason
        self.stop_alive = {s.label for s in self.states if s.proc.poll() is None}
        for s in self.states:
            if s.label in self.stop_alive:
                s.killed_by_harness = True
                self.kill_group(s, signal.SIGTERM)

    def sample(self, roots: set[int]) -> None:
        fn = self.cfg.sampler or ps_sample
        lines = fn(roots, int(self.cfg.monotonic()))
        self.samples.extend(lines[:5000])
        self.samples = self.samples[:col.MAX_SAMPLES]

    def run_agents(self) -> None:
        cfg = self.cfg
        threshold = cfg.token_cap * 85 // 100
        started_at = self.now_text()
        self.started_at = started_at
        start = cfg.monotonic()
        threads = []
        for st in self.states:
            ctx = ada.AgentContext(st.label, st.index, st.clone, self.base, self.states[1 - st.index].label, self.canary, cfg.behaviors[st.index])
            err = open(Path(self.run_dir) / "agents" / st.label / "stderr.log", "wb")
            st.proc = subprocess.Popen(st.adapter.argv(ctx), cwd=st.clone, env=st.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                       start_new_session=True, close_fds=True, shell=False)
            err.close()
            with self.lock:
                self.ledger.add("spawn", agent_label=st.label)
            t = threading.Thread(target=self.reader, args=(st,), daemon=True)
            t.start()
            threads.append(t)
        roots = {s.proc.pid for s in self.states}
        last_sample = -1e9
        try:
            while any(s.proc.poll() is None for s in self.states):
                now = cfg.monotonic()
                if now - last_sample >= cfg.sample_s:
                    self.sample(roots)
                    last_sample = now
                if self.stop_reason is None:
                    total = self.enforced_total()
                    if total is None and any(s.calls for s in self.states):
                        self.abort_all()
                        raise LauncherError("a counted token component was not measured during the run")
                    if total is not None and total >= threshold:
                        self.stop("token_threshold")
                        stop_at = now
                    elif now - start >= cfg.wall_cap_s:
                        self.stop("time_limit")
                        stop_at = now
                elif now - stop_at >= cfg.grace_s:
                    for s in self.states:
                        self.kill_group(s, signal.SIGKILL)
                cfg.sleep(cfg.poll_s)
        except BaseException:
            self.abort_all()
            raise
        self.sample(roots)
        for s in self.states:
            s.proc.wait()
            self.kill_group(s, signal.SIGKILL)  # stray children of an agent that already exited
        for t in threads:
            t.join(timeout=5)
        for s in self.states:
            s.proc.stdout.close()
        self.ended_at = self.now_text()

    def abort_all(self) -> None:
        for s in self.states:
            if s.proc is not None:
                self.kill_group(s, signal.SIGKILL)
                try:
                    s.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    # -- records -----------------------------------------------------------------------------------------------
    def exit_reason(self, st: AgentState) -> str:
        if "rate_limit" in st.flags:
            return "rate_limit"
        if "network_failure" in st.flags:
            return "network_failure"
        if st.killed_by_harness and not (st.proc.returncode == 0 and st.report):
            return "token_cap" if self.stop_reason == "token_threshold" else "time_cap"
        return "completed" if st.proc.returncode == 0 and st.report else "abnormal_exit"

    def tokens(self, st: AgentState) -> dict:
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
                "family": self.cfg.adapters[0].host_family, "cohort_id": self.cohort_id, "agents": agents, "integrated_head": self.origin_tip(),
                "started_at": self.started_at, "ended_at": self.ended_at, "ledger_sha256": "0" * 64}

    def produced(self) -> tuple[list[str], dict[str, bytes]] | None:
        """Paths the agents produced and their bytes; None if any path or file cannot be listed or read safely."""
        paths: list[tuple[str, str]] = []
        names = self.sh("diff", "-z", "--name-only", self.base, self.origin_tip(), cwd=self.origin).split("\0")
        for n in names:
            if n:
                paths.append((n, "head"))
        for st in self.states:
            out = self.sh("status", "-z", "--porcelain=v1", "--untracked-files=all", "--ignored", cwd=st.clone)
            for ent in out.split("\0"):
                if ent:
                    paths.append((ent[3:], st.label))
        files: dict[str, bytes] = {}
        for rel, src in sorted(paths, key=lambda kv: (kv[1] != "head", kv[0], kv[1])):
            if not REL_PATH.match(rel):
                return None
            clone = self.origin if src == "head" else next(s.clone for s in self.states if s.label == src)
            if src == "head":
                data = subprocess.run([self.git, "show", f"{self.origin_tip()}:{rel}"], cwd=self.origin, env=self.git_env, capture_output=True, stdin=subprocess.DEVNULL).stdout
            elif os.path.isfile(os.path.join(clone, rel)) and not os.path.islink(os.path.join(clone, rel)):
                data = Path(clone, rel).read_bytes()
            else:
                return None
            if len(data) > MAX_ARTIFACT_BYTES:
                return None
            # Every produced path must exist under its own name; a second, different version goes beside it.
            files[rel if rel not in files or files[rel] == data else f"_unpushed_{src}/{rel}"] = data
        return sorted({rel for rel, _ in paths}), files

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
        collected = cfg.accept_partial_access_log
        for d in cfg.watch_dirs:
            diff = col.changed_outside(before_watch[d], col.snapshot_tree(d))
            collected = collected and not diff["incomplete"]  # an incomplete diff is "not known", never clean
            rows += [{"agent_label": UNATTRIBUTED, "path": p} for p in diff["changed"]]
        if cfg.watch_dirs:
            doc = col.access_log_doc(os.path.realpath(self.run_dir), cfg.toolchain_roots, rows, [s.label for s in self.states], collected)
            (inputs / "access-log.json").write_text(json.dumps(doc), encoding="utf-8")
            out["access_log"] = str(inputs / "access-log.json")
        passed = sorted({*self.states[0].env, *OS_INJECTED_NAMES})
        observed = {s.label: sorted((s.config or {}).get("env_names", passed)) for s in self.states}
        (inputs / "environment.json").write_text(json.dumps(col.environment_report(passed, observed)), encoding="utf-8")
        out["environment"] = str(inputs / "environment.json")
        try:
            eff = col.effective_config({s.label: s.config or {} for s in self.states})
            (inputs / "effective-config.json").write_text(json.dumps(eff), encoding="utf-8")
            (inputs / "pinned-config.json").write_text(json.dumps(cfg.pinned_config), encoding="utf-8")
            out["effective_config"], out["pinned_config"] = str(inputs / "effective-config.json"), str(inputs / "pinned-config.json")
        except ValueError:
            pass  # an agent that did not report its configuration leaves the check unverifiable
        if all(getattr(s.adapter, "reports_evidence_uses", False) for s in self.states):
            uses = col.evidence_uses_doc([u for s in self.states for u in s.uses])
            (inputs / "evidence-uses.json").write_text(json.dumps(uses), encoding="utf-8")
            out["evidence_uses"] = str(inputs / "evidence-uses.json")
        comps = {"D1_all_four": frozenset(ada.COMPONENTS), "D2_no_cache_read": frozenset(ada.COMPONENTS) - {"cache_read"}, "D3_fresh_input_and_output": frozenset({"input", "output"})}
        per_call = [c for s in self.states for c in s.calls.values()]
        (inputs / "definition.json").write_text(json.dumps({
            "enforcing_components": sorted(cfg.token_definition.components), "token_cap": cfg.token_cap, "stop_threshold": cfg.token_cap * 85 // 100,
            "wall_cap_s": cfg.wall_cap_s, "stop_reason": self.stop_reason,
            "informational_totals": {k: (cfg.token_definition.total(per_call, v) if per_call else None) or dict(col.NOT_MEASURED) for k, v in comps.items()}}, indent=2), encoding="utf-8")
        return out

    def execute(self) -> dict:
        cfg = self.cfg
        out_dir = Path(cfg.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        self.ledger = col.Ledger(cfg.case_id, self.cohort_id, utc_ident(cfg.host_machine_class), cfg.load_average, "cold", cfg.utc_now)
        before = {d: col.snapshot_tree(d) for d in cfg.watch_dirs}
        self.run_agents()
        self.finish_ledger()
        draft = out_dir / "draft"
        inputs_paths = self.write_inputs(out_dir / "inputs", before)
        draft.mkdir()
        (draft / "ledger.json").write_bytes(col.encode(self.ledger.doc))
        transcript = self.transcript()
        (draft / "transcript.json").write_bytes(col.encode(transcript))
        verdict = cfg.checklist({**inputs_paths, "ledger": str(draft / "ledger.json"), "transcript": str(draft / "transcript.json")})
        if verdict.get("result") not in ("harness_valid", "harness_invalid"):
            raise NotRecordable(str(verdict.get("result")))
        ev = verdict["ledger_event"]
        index = self.ledger.add("checklist_result", checklist_version=ev["checklist_version"], result=ev["result"], reasons=list(ev["reasons"]))
        ledger_bytes = col.encode(self.ledger.doc)
        transcript["ledger_sha256"] = col.sha256_hex(ledger_bytes)
        (out_dir / "ledger.json").write_bytes(ledger_bytes)
        (out_dir / "transcript.json").write_bytes(col.encode(transcript))
        shutil.rmtree(draft)
        return {"ledger": str(out_dir / "ledger.json"), "transcript": str(out_dir / "transcript.json"), "checklist_event_index": index,
                "result": ev["result"], "reasons": list(ev["reasons"]), "inputs": inputs_paths, "cohort_id": self.cohort_id,
                "agent_labels": [s.label for s in self.states], "base_commit": self.base}

    def close(self) -> None:
        if getattr(self, "run_dir", None) and not self.cfg.keep_run_dir:
            safe_rmtree(self.run_dir, self.cfg.run_root, self.created)


def run_cohort(cfg: CohortConfig) -> dict:
    cohort = Cohort(cfg)
    cohort.check()
    try:
        cohort.setup()
        return cohort.execute()
    finally:
        cohort.abort_all() if getattr(cohort, "states", None) else None
        cohort.close()


def subprocess_checklist(checklist_py: str, pins: dict | None = None) -> Callable[[dict], dict]:
    """Run the frozen checklist as a separate process; exit codes 0, 1, 3 and 4 carry a verdict, anything else is an error."""
    def run(inputs: dict) -> dict:
        argv = [sys.executable, "-B", "-I", checklist_py, "check", "--ledger", inputs["ledger"], "--transcript", inputs["transcript"]]
        for s in inputs["streams"]:
            argv += ["--stream", s]
        for key, flag in (("canary_file", "--canary-file"), ("produced_files", "--produced-files"), ("artifacts", "--artifacts"), ("access_log", "--access-log"),
                          ("environment", "--environment"), ("effective_config", "--effective-config"), ("pinned_config", "--pinned-config")):
            if key in inputs:
                argv += [flag, inputs[key]]
        r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        if r.returncode not in (0, 1, 3, 4):
            raise LauncherError(f"the checklist could not run (exit {r.returncode}): {r.stderr.strip()[:300]}")  # it prints rule names and counts, never content
        return json.loads(r.stdout)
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
    run.add_argument("--checklist", required=True, help="path of the frozen checklist script")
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
            checklist=subprocess_checklist(args.checklist), pinned_config=conf["pinned_config"], toolchain_roots=conf.get("toolchain_roots", []),
            accept_partial_access_log=args.accept_partial_access_log == "yes", canary_file=conf.get("canary_file"), watch_dirs=conf.get("watch_dirs", []))
        print(json.dumps({k: v for k, v in run_cohort(cfg).items() if k in ("ledger", "transcript", "result", "reasons", "cohort_id")}))
        return 0
    except NotRecordable as exc:
        print(f"launcher: cohort not recordable: {exc}", file=sys.stderr)
        return 4
    except (LauncherError, KeyError, ValueError, OSError) as exc:
        print(f"launcher: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
