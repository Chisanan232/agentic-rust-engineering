#!/usr/bin/env python3
"""Gate for the single approved real Claude Code cohort (ADR 0009). Standard library only; no network; starts no agent by itself.

What it is
  `launcher.py run` starts stub agents only and refuses every other adapter (NOT_RUN). This module is the one explicit path by which a real
  cohort can start, and it starts one only when an operator-supplied authorization file passes every check below. The file is never committed
  and nothing here invents a value: the repository holds only code and tests (which use a test-only adapter registration, never a real CLI).

What is approved, in code
  APPROVED fixes what the owner approved: one cohort of two Claude Code agents, the four-component token count (uncached input, cache
  creation, cache reads, output, summed over both agents, each call once), a cap of 50,000 with the stop at 42,500 (exactly 85%), a 3,600 s
  wall cap. An authorization file may not loosen any of them; changing them needs a reviewed code change.

Checks, in order (any failure refuses; nothing has started, nothing is spent)
  0. The configuration names `watch_dirs` (existing directories that must stay untouched): without them there is no file-access evidence,
     the checklist could only answer `unverifiable` and the single approved run would be wasted.
  1. The authorization file's SHA-256 equals the digest the operator passes on the command line (the content is bound, not just named).
  2. The file is a closed JSON object: no unknown or missing key, exact types, adapter `claude_code` (Codex and anything else refused).
  3. Token components, cap, stop threshold (cap * 85 / 100) and wall cap equal APPROVED. Model, effort, CLI path and CLI version are pinned
     and non-empty, and the pinned CLI version equals the first word of `<cli> --version` observed now.
  4. The frozen ARE commit equals this repository's HEAD (clean tracked files); scorer-1 and checklist-2 hashes equal the files on disk and
     the launcher's own pin.
  5. The declared host architecture equals `platform.machine()`; the observed host is recorded (hosts are never pooled).
  6. No credential environment variable is present in the launcher's environment (the run must use the existing subscription login), the
     canary file is a private (0600) regular file owned by the caller, the marker directory is private and outside the run and output paths.
  7. Last, after setup and before the first agent exists: the one-shot markers are created exclusively (O_EXCL). An authorization is
     consumed exactly once; ANY second real run is refused while the global marker exists. Deleting a marker is an owner action.

Result
  `real-run-result.json` beside the ledger (written on success and on abort): authorization digest, pinned identity, host, timestamps,
  the final aggregate under the enforcing definition, the stop threshold, the overshoot, the aggregate at the stop decision, per-component and
  per-agent totals, and the operator-supplied weekly usage percentages (the harness does not capture them; `record-usage` fills the
  after value). It is not a frozen schema; the ledger and transcript schemas are unchanged.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import hmac
import importlib.util
import json
import math
import os
import platform
import re
import stat as stat_mod
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"are_harness_{name}", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


launcher = _load("launcher")
score = _load("score_cohort")
ada, col = launcher.ada, launcher.col

SCHEMA = "are.real-run-authorization/v1"
RESULT_NAME = "real-run-result.json"
GLOBAL_MARKER = "single-cohort.used"
APPROVED = {"adapter": "claude_code", "components": ("cache_creation", "cache_read", "input", "output"), "token_cap": 50_000,
            "stop_threshold": 42_500, "wall_cap_s": 3_600, "scorer_version": "scorer-1", "checklist_version": "checklist-2"}
# Credential-bearing or billing-switching variables: the run uses the owner's existing subscription login, so none may exist in the
# launcher's environment (they could never reach an agent, which gets a fixed allowlist, but their presence means the wrong setup).
DENIED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_BEDROCK_BASE_URL", "ANTHROPIC_VERTEX_PROJECT_ID",
              "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
              "OPENAI_API_KEY", "CODEX_API_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS")
# The complete set of names an agent's process may have. Anything else is refused: the launcher's environment builder and this list must agree.
AGENT_ENV_ALLOWED = frozenset({
    "GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "PATH", "HOME", "CARGO_HOME", "CARGO_TARGET_DIR",
    "CARGO_NET_OFFLINE", "TMPDIR", "LANG", "LC_ALL", "GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS", "GIT_ATTR_NOSYSTEM",
    "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_CONFIG_GLOBAL"})
AUTH_KEYS = ("schema", "adapter", "token_components", "token_cap", "stop_threshold", "wall_cap_s", "pinned_settings", "frozen_are_commit", "bundle_sha256",
             "scorer_version", "scorer_sha256", "checklist_version", "checklist_sha256", "arm", "case_id", "task_family", "skills",
             "accept_partial_access_log", "host")
HOST_KEYS = ("description", "arch", "os_name", "os_version", "cpu_count", "memory_gb")
ARCHES = ("arm64", "x86_64")
HEX40, HEX64 = re.compile(r"[0-9a-f]{40}\Z"), re.compile(r"[0-9a-f]{64}\Z")
MAX_AUTH_BYTES = 64 * 1024
LIMITATIONS = ("The weekly usage percentages are typed in by the operator from the provider's own display; the harness never reads them. They are "
               "rounded by the provider, they cover everything charged to the account in that week (not only this cohort), and they cannot be "
               "attributed to either agent. They are a cross-check on the token count, not a measurement of it.")


class GateError(launcher.LauncherError):
    """A refusal by the real-run gate. Nothing has started."""


class MarkerExists(GateError):
    """A one-shot marker already exists: this authorization, or a real cohort, has been consumed."""


# -- authorization -----------------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Authorization:
    sha256: str
    doc: dict
    settings: "ada.PinnedSettings"

    @property
    def model(self) -> str:
        return self.settings.model


def _refuse(why: str) -> "GateError":
    return GateError(f"NOT_RUN: authorization refused: {why}")


def read_private_file(path: str, what: str, max_bytes: int) -> bytes:
    """Read a regular file without following a final symlink; the content is returned and never printed."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise GateError(f"{what} cannot be opened") from None
    try:
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            raise GateError(f"{what} must be a regular file of at most {max_bytes} bytes")
        data = os.read(fd, max_bytes + 1)
    finally:
        os.close(fd)
    if len(data) > max_bytes:
        raise GateError(f"{what} is too large")
    return data


def check_private(path: str, what: str) -> None:
    """A file that only its owner can read or write (0600), owned by the caller, not a link."""
    try:
        st = os.lstat(path)
    except OSError:
        raise GateError(f"{what} cannot be read") from None
    if not stat_mod.S_ISREG(st.st_mode) or stat_mod.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.getuid():
        raise GateError(f"{what} must be a regular file with mode 0600 owned by the caller (never a link)")


def load_authorization(path: str, expected_sha256: str) -> Authorization:
    if not (isinstance(expected_sha256, str) and HEX64.match(expected_sha256)):
        raise _refuse("the expected SHA-256 must be 64 lowercase hex digits")
    data = read_private_file(path, "the authorization file", MAX_AUTH_BYTES)
    digest = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(digest, expected_sha256):
        raise _refuse("the file's SHA-256 differs from the digest given on the command line")
    try:
        doc = json.loads(data.decode("utf-8"), parse_constant=lambda _: (_ for _ in ()).throw(ValueError("constant")))
    except (ValueError, RecursionError, UnicodeDecodeError):
        raise _refuse("not a JSON document") from None
    return Authorization(digest, doc, validate_authorization(doc))


def _text(doc: dict, key: str, limit: int = 200) -> str:
    value = doc.get(key)
    if not (isinstance(value, str) and value.strip() and len(value) <= limit and value.isprintable()):
        raise _refuse(f"{key} must be a non-empty printable string")
    return value


def validate_authorization(doc: object) -> "ada.PinnedSettings":
    """Every field, exactly. Returns the pinned settings of the agents; raises GateError otherwise."""
    if not isinstance(doc, dict):
        raise _refuse("not an object")
    if set(doc) != set(AUTH_KEYS):
        raise _refuse("missing or unknown keys: " + ", ".join(sorted(set(doc) ^ set(AUTH_KEYS)))[:200])
    if doc["schema"] != SCHEMA:
        raise _refuse("unknown schema")
    if doc["adapter"] != APPROVED["adapter"]:
        raise _refuse("only the claude_code adapter is approved (Codex and every other adapter are refused)")
    comps = doc["token_components"]
    if not (isinstance(comps, list) and all(isinstance(c, str) for c in comps) and tuple(sorted(comps)) == APPROVED["components"]):
        raise _refuse("token_components must be exactly input, cache_creation, cache_read, output")
    for key, approved in (("token_cap", APPROVED["token_cap"]), ("stop_threshold", APPROVED["stop_threshold"]), ("wall_cap_s", APPROVED["wall_cap_s"])):
        if type(doc[key]) is not int or doc[key] != approved:
            raise _refuse(f"{key} must be the approved integer {approved}")
    if doc["token_cap"] * 85 != doc["stop_threshold"] * 100:
        raise _refuse("the stop threshold must be exactly 85% of the cap")
    if doc["scorer_version"] != APPROVED["scorer_version"] or doc["checklist_version"] != APPROVED["checklist_version"]:
        raise _refuse("scorer-1 and checklist-2 are the approved versions")
    for key, rx in (("frozen_are_commit", HEX40), ("bundle_sha256", HEX64), ("scorer_sha256", HEX64), ("checklist_sha256", HEX64)):
        if not (isinstance(doc[key], str) and rx.match(doc[key])):
            raise _refuse(f"{key} must be lowercase hex of the right length")
    if doc["arm"] not in ("A", "B", "C"):
        raise _refuse("arm must be A, B or C")
    for key in ("case_id", "task_family"):
        if not (isinstance(doc[key], str) and col.IDENT_RE.match(doc[key])):
            raise _refuse(f"{key} must be an identifier")
    if not (isinstance(doc["skills"], list) and all(isinstance(s, str) and col.IDENT_RE.match(s) for s in doc["skills"])):
        raise _refuse("skills must be a list of identifiers (empty for an arm without skills)")
    if type(doc["accept_partial_access_log"]) is not bool:
        raise _refuse("accept_partial_access_log must be an explicit boolean")
    host = doc["host"]
    if not (isinstance(host, dict) and set(host) == set(HOST_KEYS)):
        raise _refuse("host must name exactly: " + ", ".join(HOST_KEYS))
    for key in ("description", "os_name", "os_version"):
        _text(host, key)
    if host["arch"] not in ARCHES:
        raise _refuse("host.arch must be arm64 or x86_64")
    if type(host["cpu_count"]) is not int or host["cpu_count"] < 1 or isinstance(host["memory_gb"], bool) or not isinstance(host["memory_gb"], (int, float)) \
            or not math.isfinite(host["memory_gb"]) or host["memory_gb"] <= 0:
        raise _refuse("host.cpu_count and host.memory_gb must be positive numbers")
    try:
        settings = ada.PinnedSettings.from_json(doc["pinned_settings"])
        ada.validate_settings("claude_code", settings)
    except ValueError as exc:
        raise _refuse(str(exc)[:200]) from None
    if not os.path.isabs(settings.cli_path):
        raise _refuse("the CLI path must be absolute (no lookup on a search path)")
    if not (settings.model.strip() and settings.effort.strip() and settings.cli_version.strip()):
        raise _refuse("model, effort and cli_version must be pinned")
    return settings


# -- probes of the machine (replaceable in tests; the defaults never start an agent) ---------------------------------
def probe_cli_version(settings: "ada.PinnedSettings", eval_home: str) -> str:
    """`<cli> --version`, in a minimal environment, argv list, no shell. Prints nothing secret; the output is compared and recorded."""
    out = subprocess.run([settings.cli_path, "--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, check=False,
                         env={"PATH": "/usr/bin:/bin", "HOME": eval_home, "LANG": "C"})
    return out.stdout.strip() if out.returncode == 0 else ""


def probe_repo_state() -> tuple[str, bool]:
    """(HEAD commit of this repository, True when a tracked file differs)."""
    base = ["git", *launcher.GIT_SAFE, "-C", str(REPO)]
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    head = subprocess.run([*base, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, env=env, check=False)
    dirty = subprocess.run([*base, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL, env=env, check=False)
    if head.returncode != 0 or dirty.returncode != 0:
        raise GateError("the repository state could not be read")
    return head.stdout.strip(), bool(dirty.stdout.strip())


def probe_host() -> dict:
    try:
        memory_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30, 1)
    except (ValueError, OSError, AttributeError):
        memory_gb = None
    return {"arch": platform.machine(), "os_name": platform.system(), "os_version": platform.release(), "cpu_count": os.cpu_count(), "memory_gb": memory_gb}


@dataclasses.dataclass
class Probes:
    cli_version: Callable[["ada.PinnedSettings", str], str] = probe_cli_version
    repo_state: Callable[[], tuple[str, bool]] = probe_repo_state
    host: Callable[[], dict] = probe_host
    environ: Mapping[str, str] | None = None  # None: the process environment


def verify_environment(environ: Mapping[str, str]) -> None:
    present = sorted(n for n in DENIED_ENV if n in environ)
    if present:
        raise GateError("NOT_RUN: credential or billing variables are set in the launcher's environment (" + ", ".join(present) + "); "
                        "the run must use the existing subscription login: unset them")


def verify_agent_environment(states: list) -> None:
    """Every agent's environment holds only names on the allowlist (assertion at launch, after the launcher built it)."""
    for st in states:
        extra = sorted(set(st.env) - AGENT_ENV_ALLOWED)
        denied = sorted(set(st.env) & set(DENIED_ENV))
        if extra or denied:
            raise GateError("NOT_RUN: an agent environment would hold names outside the allowlist: " + ", ".join(denied + extra)[:200])


def verify_host(auth: Authorization, probes: Probes) -> dict:
    declared = auth.doc["host"]
    observed = probes.host()
    if not isinstance(observed, dict) or observed.get("arch") != declared["arch"]:
        raise GateError(f"NOT_RUN: the declared host architecture ({declared['arch']}) differs from the observed one ({observed.get('arch') if isinstance(observed, dict) else None}); "
                        "results of different hosts are never pooled")
    return {"declared": dict(declared), "observed": {k: observed.get(k) for k in ("arch", "os_name", "os_version", "cpu_count", "memory_gb")}}


def verify_pins(auth: Authorization, probes: Probes, eval_home: str) -> str:
    """The commit, the scorer, the checklist and the CLI version, each against the file or command that exists now. Returns the CLI's full version line."""
    head, dirty = probes.repo_state()
    if head != auth.doc["frozen_are_commit"] or dirty:
        raise GateError("NOT_RUN: this repository is not at the frozen ARE commit with clean tracked files")
    checklist_file = str(HERE / "checklist_2.py")
    disk = launcher.file_sha256(checklist_file)
    if not (disk == auth.doc["checklist_sha256"] == launcher.FROZEN_CHECKLIST_SHA256):
        raise GateError("NOT_RUN: checklist-2 on disk, in the launcher pin and in the authorization are not one and the same file")
    if not (score.SCORER_VERSION == auth.doc["scorer_version"] and score.self_hash() == auth.doc["scorer_sha256"]):
        raise GateError("NOT_RUN: the scorer on disk is not the authorized scorer-1")
    line = probes.cli_version(auth.settings, eval_home)
    if not line or line.split()[0] != auth.settings.cli_version:
        raise GateError("NOT_RUN: the pinned CLI version differs from the version the CLI reports now")
    return line


# -- one-shot markers ------------------------------------------------------------------------------------------------
def check_marker_dir(marker_dir: str, forbidden: list[str]) -> str:
    """An existing private directory owned by the caller, outside the run root, the output directory and this repository."""
    if not os.path.isabs(marker_dir):
        raise GateError("the marker directory must be an absolute path")
    try:
        st = os.lstat(marker_dir)
    except OSError:
        raise GateError("the marker directory must exist") from None
    if not stat_mod.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat_mod.S_IMODE(st.st_mode) & 0o077:
        raise GateError("the marker directory must be a real directory owned by the caller, mode 0700 or stricter")
    real = os.path.realpath(marker_dir)
    for bad in [*forbidden, str(REPO)]:
        other = os.path.realpath(bad)
        if real == other or real.startswith(other + os.sep) or other.startswith(real + os.sep):
            raise GateError("the marker directory must lie outside the run root, the output directory and the repository")
    return real


def marker_names(auth_sha256: str) -> tuple[str, str]:
    return f"authorization-{auth_sha256}.used", GLOBAL_MARKER


def _create_exclusive(path: str, payload: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def consume_markers(marker_dir: str, auth_sha256: str, when: str) -> None:
    """Create the authorization's marker and then the global one, each with O_EXCL, and make them durable before returning.

    Of any number of concurrent launches exactly one creates the global marker; a launch that loses removes only the authorization marker
    it had just created itself. An existing marker of either kind refuses the launch (MarkerExists). Removing a marker is an owner action.
    """
    keyed, global_name = (os.path.join(marker_dir, n) for n in marker_names(auth_sha256))
    payload = {"authorization_sha256": auth_sha256, "created_at": when, "pid": os.getpid(),
               "note": "one-shot marker of the single approved real cohort; removing it is an owner decision"}
    try:
        _create_exclusive(keyed, payload)
    except FileExistsError:
        raise MarkerExists("NOT_RUN: this authorization has already been consumed (its marker exists)") from None
    try:
        _create_exclusive(global_name, payload)
    except FileExistsError:
        os.unlink(keyed)  # created by this launch a moment ago, nothing else refers to it
        raise MarkerExists("NOT_RUN: a real cohort has already been started on this host (the single-cohort marker exists)") from None
    except BaseException:
        os.unlink(keyed)
        raise
    dir_fd = os.open(marker_dir, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def preflight_markers(marker_dir: str, auth_sha256: str) -> None:
    """An early, advisory look so that an obvious refusal costs nothing; the exclusive creation later is what decides."""
    if any(os.path.lexists(os.path.join(marker_dir, n)) for n in marker_names(auth_sha256)):
        raise MarkerExists("NOT_RUN: a one-shot marker already exists for this authorization or for the single cohort")


# -- adapters ----------------------------------------------------------------------------------------------------
def claude_factory(settings: "ada.PinnedSettings", auth: Authorization) -> tuple[tuple, tuple[str, str]]:
    """Two independent Claude Code adapters (each keeps its own usage state). The stub behaviors are not used by a real adapter."""
    return (ada.ClaudeCodeAgent(settings), ada.ClaudeCodeAgent(settings)), ("claude", "claude")


# Only claude_code is registered. Tests replace this entry with a stub-backed factory; nothing else can name an adapter.
ADAPTER_FACTORIES: dict[str, Callable] = {"claude_code": claude_factory}


# -- result file ---------------------------------------------------------------------------------------------------
def _component_totals(calls: list[dict]) -> dict:
    out: dict = {}
    for name in ada.COMPONENTS:
        values = [c.get(name) for c in calls]
        out[name] = sum(values) if values and all(v is not None for v in values) else dict(col.NOT_MEASURED)
    return out


def build_result(cohort, ctx: dict, result: dict | None, exc: BaseException | None) -> dict:
    cfg = cohort.cfg
    end = cfg.utc_now()
    states = getattr(cohort, "states", [])
    all_calls = [c for s in states for c in s.calls.values()]
    final = cfg.token_definition.total(all_calls) if all_calls else None
    threshold = APPROVED["stop_threshold"]
    stop_total = getattr(cohort, "stop_total", None)
    doc = {
        "schema": "are.real-run-result/1",
        "status": "completed" if exc is None and result is not None else "aborted",
        "authorization_sha256": ctx["authorization_sha256"], "cohort_id": getattr(cohort, "cohort_id", None),
        "adapter": APPROVED["adapter"], "model": ctx["model"], "effort": ctx["effort"], "cli_version": ctx["cli_version"], "cli_version_line": ctx["cli_version_line"],
        "arm": cfg.arm, "case_id": cfg.case_id, "task_family": ctx["task_family"], "host": ctx["host"],
        "started_at": ctx.get("started_at"), "ended_at": col.utc_text(end),
        "duration_seconds": round((end - ctx["start_dt"]).total_seconds(), 3) if ctx.get("start_dt") else None,
        "token_definition": sorted(cfg.token_definition.components), "token_cap": cfg.token_cap, "stop_threshold_tokens": threshold,
        "final_aggregate_tokens": final if final is not None else dict(col.NOT_MEASURED),
        "overshoot_tokens": max(0, final - threshold) if final is not None else dict(col.NOT_MEASURED),
        "aggregate_at_stop_decision": stop_total if stop_total is not None else dict(col.NOT_MEASURED),
        "stop_reason": getattr(cohort, "stop_reason", None),
        "totals_by_component": _component_totals(all_calls) if all_calls else {n: dict(col.NOT_MEASURED) for n in ada.COMPONENTS},
        "per_agent": [{"agent_label": s.label, "usage_calls": len(s.calls), "totals_by_component": _component_totals(list(s.calls.values())) if s.calls else
                       {n: dict(col.NOT_MEASURED) for n in ada.COMPONENTS}, "usage_confirmed_by_terminal_result": not cohort.usage_unconfirmed(s),
                       "exit_code": s.proc.returncode if s.proc is not None else None, "stopped_by_harness": s.killed_by_harness} for s in states],
        "weekly_usage": {"before_percent": ctx["usage_before"], "after_percent": None, "source": "operator-supplied", "captured_by_harness": False,
                         "limitations": LIMITATIONS},
        "limitations": ["Counts come from the agent's own stream; the final call may overshoot the threshold, and that overshoot is recorded, not prevented.",
                        "The stream-based aggregate has not been compared with the provider's own billing figure.",
                        "Markers and checks detect and refuse; agents run as the same operating-system user as the launcher."],
    }
    if result is not None:
        doc["harness_result"] = {"result": result["result"], "reasons": result["reasons"]}
    if exc is not None:
        doc["abort"] = {"kind": type(exc).__name__, "reason": str(exc)[:300] if isinstance(exc, launcher.LauncherError) else None}
    return doc


# -- the gated run --------------------------------------------------------------------------------------------------
def run_real(authorization_path: str, authorization_sha256: str, config: dict, marker_dir: str, canary_file: str, out_dir: str, *,
             usage_before: float | None = None, probes: Probes | None = None) -> dict:
    probes = probes or Probes()
    auth = load_authorization(authorization_path, authorization_sha256)
    settings, doc = auth.settings, auth.doc
    environ = os.environ if probes.environ is None else probes.environ
    verify_environment(environ)
    if usage_before is not None and not (isinstance(usage_before, (int, float)) and not isinstance(usage_before, bool) and 0 <= usage_before <= 100):
        raise GateError("the weekly usage percentage must be a number from 0 to 100")
    for key in ("workspace_dir", "run_root", "eval_home"):
        if not isinstance(config.get(key), str):
            raise GateError(f"the configuration needs {key}")
    watch = config.get("watch_dirs")
    if not (isinstance(watch, list) and watch and all(isinstance(d, str) and os.path.isdir(d) for d in watch)):
        # Without a watched directory there is no file-access evidence, the checklist could only say unverifiable, and the one approved run would be spent.
        raise GateError("NOT_RUN: the configuration needs watch_dirs: existing directories that must stay untouched (the file-access evidence)")
    check_private(canary_file, "the canary file")
    marker_real = check_marker_dir(marker_dir, [config["run_root"], out_dir])
    preflight_markers(marker_real, auth.sha256)
    host = verify_host(auth, probes)
    line = verify_pins(auth, probes, config["eval_home"])
    factory = ADAPTER_FACTORIES.get(doc["adapter"])
    if factory is None:
        raise GateError("NOT_RUN: no adapter is registered for this authorization")
    adapters, behaviors = factory(settings, auth)
    for ad in adapters:
        if ad.host_family != "claude_code" or ad.evidence_class != "real_agent_run":
            raise GateError("NOT_RUN: the adapter is not a real Claude Code adapter")
    ctx = {"authorization_sha256": auth.sha256, "model": settings.model, "effort": settings.effort, "cli_version": settings.cli_version, "cli_version_line": line[:200],
           "task_family": doc["task_family"], "host": host, "usage_before": usage_before}
    now = lambda: launcher.dt.datetime.now(launcher.dt.timezone.utc)  # noqa: E731

    def before_start(cohort) -> None:
        verify_agent_environment(cohort.states)  # assertion at launch, on the environments the launcher actually built
        consume_markers(marker_real, auth.sha256, col.utc_text(now()))  # durable before the first agent exists
        ctx["start_dt"] = cohort.cfg.utc_now()

    def on_finish(cohort, result, exc) -> None:
        ctx["started_at"] = getattr(cohort, "started_at", None)
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        launcher.write_atomic(out / RESULT_NAME, col.encode(build_result(cohort, ctx, result, exc)))

    observed = host["observed"]
    cfg = launcher.CohortConfig(
        case_id=doc["case_id"], arm=doc["arm"], adapters=adapters, behaviors=behaviors, workspace_dir=config["workspace_dir"], run_root=config["run_root"],
        out_dir=out_dir, eval_home=config["eval_home"], token_definition=launcher.TokenDefinition(list(doc["token_components"])), token_cap=doc["token_cap"],
        wall_cap_s=float(doc["wall_cap_s"]), checklist=launcher.subprocess_checklist(str(HERE / "checklist_2.py")),
        pinned_config={"model_id": settings.model, "tools": list(settings.tools), "skills": list(doc["skills"])},
        toolchain_roots=list(config.get("toolchain_roots", [])), accept_partial_access_log=doc["accept_partial_access_log"], canary_file=canary_file,
        toolchain_path=config.get("toolchain_path", "/usr/bin:/bin"), watch_dirs=list(config.get("watch_dirs", [])),
        host_machine_class=launcher.utc_ident(f"{observed['arch']}-{observed['os_name']}".lower()), real_run_authorization=auth.sha256,
        before_start=before_start, on_finish=on_finish)
    return launcher.run_cohort(cfg)


def record_usage(result_path: str, before: float | None, after: float | None) -> None:
    """Fill the operator-supplied weekly usage percentages of a finished result. The harness captured neither; this only writes what was typed."""
    for v in (before, after):
        if v is not None and not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 100):
            raise GateError("a weekly usage percentage is a number from 0 to 100")
    path = Path(result_path)
    doc = json.loads(read_private_file(str(path), "the result file", 4 * 1024 * 1024).decode("utf-8"))
    if not (isinstance(doc, dict) and doc.get("schema") == "are.real-run-result/1" and isinstance(doc.get("weekly_usage"), dict)):
        raise GateError("not a real-run result file")
    if before is not None:
        doc["weekly_usage"]["before_percent"] = before
    if after is not None:
        doc["weekly_usage"]["after_percent"] = after
    launcher.write_atomic(path, col.encode(doc))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Gate for the single approved real Claude Code cohort.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--authorization", required=True, help="the operator-supplied authorization file (never committed)")
    run.add_argument("--authorization-sha256", required=True, help="the SHA-256 the operator expects of that file")
    run.add_argument("--config", required=True, help="JSON with workspace_dir, run_root, eval_home and optional toolchain_roots, toolchain_path, watch_dirs")
    run.add_argument("--marker-dir", required=True, help="a private directory outside the run and output paths that holds the one-shot markers")
    run.add_argument("--canary-file", required=True, help="a 0600 file holding the canary (a path, never the value)")
    run.add_argument("--out-dir", required=True)
    run.add_argument("--usage-before", type=float, help="weekly usage percentage before the run, typed by the operator")
    rec = sub.add_parser("record-usage", help="write the operator's weekly usage percentages into a finished result")
    rec.add_argument("--result", required=True)
    rec.add_argument("--before", type=float)
    rec.add_argument("--after", type=float)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "record-usage":
            record_usage(args.result, args.before, args.after)
            return 0
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        out = run_real(args.authorization, args.authorization_sha256, config, args.marker_dir, args.canary_file, args.out_dir, usage_before=args.usage_before)
        print(json.dumps({k: v for k, v in out.items() if k in ("ledger", "transcript", "result", "reasons", "cohort_id")}))
        return 0
    except launcher.NotRecordable as exc:
        print(f"real_run: cohort not recordable: {exc}", file=sys.stderr)
        return 4
    except (launcher.LauncherError, KeyError, ValueError, OSError, RecursionError, subprocess.SubprocessError) as exc:
        print(f"real_run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
