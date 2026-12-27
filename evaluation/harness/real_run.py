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
  PROPOSAL, NOT IN EFFECT: an optional `limits_profile` of `option_b` (two limits, either stops the run; constants OPTION_B_*) is recognized, but it is
  refused unless `OWNER_APPROVED_LIMIT_PROFILES` names it. That set is edited only by a reviewed change made after the owner approves the numbers. The one exception is the
  reviewed pair api + option_b in `OWNER_APPROVED_API_PROFILES` (API billing, below): under the subscription login `option_b` is still refused.

  FOLLOW-UP (`option_c`): the one further cohort the owner authorized after the first was stopped by its inclusive backstop. Same shape as `option_b` with the inclusive limit 2,000,000 / 1,800,000;
  accepted only as the pair api + option_c with `followup_of` (the SHA-256 of the consumed first-cohort authorization), under its own global marker `single-cohort-followup.used`. The consumed
  markers are only read, never changed. An optional digest-bound `price_table` lets the result carry a labelled cost ESTIMATE for an agent ended before a result event.

  STAGE 1 PILOT (`pilot_stage1`, PREPARED, NOT IN EFFECT): the limits of the pilot of ADR 0011 as the owner decided on 2026-12-26 (relayed through the Command Center; no durable owner
  record is merged): subscription login only, primary 400,000 / 340,000 (fresh input + cache creation + output), inclusive backstop 6,000,000 / 5,100,000, wall cap 2,700 s, arms A, B or
  C (one cohort per arm, each with its own global marker `stage1-pilot-arm-<arm>.used`; the legacy markers are neither read nor changed). It is NOT in `OWNER_APPROVED_LIMIT_PROFILES`
  and is never accepted under API billing, so an authorization naming it is refused until a reviewed one-line change adds it after the owner's record exists.

  API BILLING (amendment): an optional `billing_mode: "api"` runs the same cohort on API credits instead of the subscription login. It is accepted only as the reviewed pair in
  `OWNER_APPROVED_API_PROFILES` (api + option_b), with a USD 5.00 cap and a derived USD 4.25 stop. The key is read from a private file at spawn only and given to the two agents' environment
  alone; the init event must report the pinned `api_key_source`. The default (no `billing_mode`) is unchanged. See docs/evaluation/harness.md, "API billing mode".

Checks, in order (any failure refuses; nothing has started, nothing is spent)
  0. The configuration names `watch_dirs` (existing directories that must stay untouched): without them there is no file-access evidence,
     the checklist could only answer `unverifiable` and the single approved run would be wasted.
  1. The authorization file's SHA-256 equals the digest the operator passes on the command line (the content is bound, not just named).
  2. The file is a closed JSON object: no unknown or missing key, exact types, adapter `claude_code` (Codex and anything else refused).
  3. Token components, cap, stop threshold (cap * 85 / 100), wall cap and arm C equal APPROVED (the prepared pilot profile has its own wall cap and arms A, B, C). The model is a full model id (no alias),
     effort is one of the CLI's levels, the CLI path is absolute and named `claude`, and its SHA-256 equals the pinned one BEFORE the binary is
     executed; its `--version` line must be `<major>.<minor>.<patch> (Claude Code)` and its first word equals the pinned version.
  4. The frozen ARE commit equals this repository's HEAD (clean tracked files); scorer-1 and checklist-2 hashes equal the files on disk and
     the launcher's own pin; the bundle and the workspace are re-hashed with the scorer's tree hash and must equal the authorized hashes.
  5. The declared host architecture and OS name equal the observed ones (refusal); a differing CPU count, memory or OS version is recorded as a
     warning; the observed host is recorded (hosts are never pooled).
  6. No credential environment variable is present in the launcher's environment (the run must use the existing subscription login), the
     attested `login_type` is `subscription`, and no settings file (the evaluation home's, the workspace's) names a billing switch (an
     `apiKeyHelper`, an `env` block with ANTHROPIC_*, CLAUDE_CODE_USE_*, API key or token names): checked by KEY NAME only, values never read
     into output. The canary file is a private (0600) regular file owned by the caller.
  7. The marker directory is FIXED IN CODE (`~/.are-real-run`, the owner's real home from the account database, mode 0700, created by the
     owner); no flag, environment variable or authorization field can move it, so a second directory cannot buy a second cohort.
  8. Last, after setup and before the first agent exists: the one-shot markers are created exclusively (O_EXCL). An authorization is
     consumed exactly once; ANY second real run is refused while the global marker exists, except the one `option_c` follow-up, which has its
     own global marker and requires both markers of the consumed first cohort (see FOLLOW-UP). Deleting a marker is an owner action.

Provenance of the two checklist inputs a real Claude Code stream cannot supply (honest, not agent-reported)
  The Claude `init` event reports no environment names and no instruction files. For this gated path only, the launcher feeds the checklist
  (a) the environment NAMES it itself built and passed at spawn (asserted against a fixed allowlist), and (b) the list of instruction and
  settings files it found (workspace clones, ancestors of the clone, the evaluation home, managed settings, plugin directories) that are not in the
  owner-pinned `expected_config_files` of the digest-bound authorization (name, scope and SHA-256), or that changed or went missing. Both are
  recorded in `checklist-record.json` as launcher-sourced. Login state files are never read. Every other path keeps the rule: unreported means not checkable.

Result
  `real-run-result.json` beside the ledger (written on success and on abort): authorization digest, pinned identity, host, timestamps,
  the final aggregate under the enforcing definition, the stop threshold, the overshoot, the aggregate at the stop decision, per-component and
  per-agent totals, and the operator-supplied weekly usage percentages (the harness does not capture them; `record-usage` fills the
  after value). It is not a frozen schema; the ledger and transcript schemas are unchanged.
"""
from __future__ import annotations

import argparse
import dataclasses
import fcntl
import hashlib
import hmac
import importlib.util
import json
import math
import os
import platform
import pwd
import re
import signal
import stat as stat_mod
import subprocess
import sys
import threading
import time
import unicodedata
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
MARKER_DIR_NAME = ".are-real-run"
APPROVED = {"adapter": "claude_code", "components": ("cache_creation", "cache_read", "input", "output"), "token_cap": 50_000,
            "stop_threshold": 42_500, "wall_cap_s": 3_600, "scorer_version": "scorer-1", "checklist_version": "checklist-2", "arm": "C",
            "login_type": "subscription"}
# Limits profiles. The default (no `limits_profile` key in the authorization) is APPROVED above: one four-component limit, cap 50,000, stop 42,500.
# OPTION_B is a PROPOSAL, held until the owner approves its numbers: two limits summed over both agents (each token once), the run stops when EITHER
# stops it. The numbers are plain constants so the owner can change them; every stop is an explicit integer compared with `>=`, never derived.
#   primary : fresh input + cache creation + output (cache reads excluded), cap 100,000, stop 85,000 (exactly 85%)
#   backstop: all four components inclusive, cap 450,000, stop 380,000 (84.4% of the cap: 85% would be 382,500; kept as specified, owner to confirm)
LIMITS_PROFILE_KEY = "limits_profile"
DEFAULT_LIMITS_PROFILE = "approved_single"
OPTION_B = "option_b"
OPTION_B_PRIMARY = {"components": ("cache_creation", "input", "output"), "cap": 100_000, "stop": 85_000}
OPTION_B_BACKSTOP = {"components": ("cache_creation", "cache_read", "input", "output"), "cap": 450_000, "stop": 380_000}
BACKSTOP_KEYS = ("backstop_components", "backstop_cap", "backstop_stop_threshold")
# OPTION_C: the limits of the ONE follow-up cohort the owner authorized after the first cohort was stopped by its inclusive backstop (cache reads were 90.8% of that count).
# Same shape as option_b; the primary accounting still EXCLUDES cache reads. The inclusive backstop is raised to 2,000,000 with its stop at 1,800,000 (90% of the cap, which is why
# the launcher's backstop allowance is raised to 90 for this profile only). It is accepted only as the reviewed pair api + option_c and only together with `followup_of`.
OPTION_C = "option_c"
OPTION_C_PRIMARY = {"components": ("cache_creation", "input", "output"), "cap": 100_000, "stop": 85_000}
OPTION_C_BACKSTOP = {"components": ("cache_creation", "cache_read", "input", "output"), "cap": 2_000_000, "stop": 1_800_000, "max_stop_percent": 90}
# PILOT_STAGE1: PREPARED, NOT IN EFFECT. The Stage 1 pilot of ADR 0011 as the owner decided it on 2026-12-26 (relayed through the Command Center; no durable owner record is
# merged yet, so the profile is deliberately NOT in OWNER_APPROVED_LIMIT_PROFILES and an authorization naming it is refused). Subscription login only; primary = fresh input +
# cache creation + output, cache reads only in the inclusive backstop; both stops are exactly 85%; wall cap 45 minutes; arms A, B and C, one cohort per arm.
PILOT_STAGE1 = "pilot_stage1"
PILOT_STAGE1_PRIMARY = {"components": ("cache_creation", "input", "output"), "cap": 400_000, "stop": 340_000}
PILOT_STAGE1_BACKSTOP = {"components": ("cache_creation", "cache_read", "input", "output"), "cap": 6_000_000, "stop": 5_100_000}
PILOT_MARKER = "stage1-pilot-arm-{arm}.used"
LIMIT_SPECS = {OPTION_B: (OPTION_B_PRIMARY, OPTION_B_BACKSTOP), OPTION_C: (OPTION_C_PRIMARY, OPTION_C_BACKSTOP),
               PILOT_STAGE1: (PILOT_STAGE1_PRIMARY, PILOT_STAGE1_BACKSTOP)}
PROFILE_WALL_CAP_S = {OPTION_B: APPROVED["wall_cap_s"], OPTION_C: APPROVED["wall_cap_s"], PILOT_STAGE1: 2_700}
PROFILE_ARMS = {PILOT_STAGE1: ("A", "B", "C")}  # every other profile: the one approved arm, APPROVED["arm"]
TWO_LIMIT_PROFILES = frozenset(LIMIT_SPECS)
FOLLOWUP_KEY, PRICE_TABLE_KEY = "followup_of", "price_table"
FOLLOWUP_GLOBAL_MARKER = "single-cohort-followup.used"
PRICE_TABLE_KEYS = ("model", "usd_per_mtok", "source", "retrieved_on")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
# Profiles the owner has approved. Option B is NOT in this set, so an authorization naming it is refused until a reviewed change adds it here (and records it
# in the preregistration record). Merging the proposal therefore cannot change what a real run does under the subscription login (it is in effect only as the pair api + option_b, `OWNER_APPROVED_API_PROFILES`).
OWNER_APPROVED_LIMIT_PROFILES: frozenset[str] = frozenset({DEFAULT_LIMITS_PROFILE})
# Billing modes. The default (no `billing_mode` key) is the owner's SUBSCRIPTION login and is unchanged. `api` runs the same cohort on Anthropic API billing with an
# existing Console key, held in a private file the launcher reads only at spawn. A (billing mode, limits profile) pair is accepted only when this reviewed set names it;
# nothing else (not `api` with the approved single limit, not `api` with another profile) can start a run.
BILLING_MODE_KEY = "billing_mode"
SUBSCRIPTION, API = "subscription", "api"
OWNER_APPROVED_API_PROFILES: frozenset[tuple[str, str]] = frozenset({(API, OPTION_B), (API, OPTION_C)})
API_SPEND_CAP_USD = 5.0  # approved: existing credits only, no auto-purchase, no subscription fallback
API_SPEND_STOP_USD = 4.25  # DERIVED, not separately approved: exactly 85% of the cap (the same rule as the token stops)
# How the owner stands on the Console spend limit and the credit balance (required in API mode). `console_limit_attested`: the owner attests a workspace spend limit at or below the
# cap and supplies the balance. `owner_waiver`: the owner decided to run without confirming either, accepting the billing uncertainty; nothing is attested, so the harness records
# console_spend_limit_attested false, no balance and the owner's waiver record, and the USD cap and stop are best-effort software controls, not a provider-enforced limit.
SPEND_CONTROL_KEY = "api_spend_control"
SPEND_ATTESTED, SPEND_WAIVED = "console_limit_attested", "owner_waiver"
SPEND_CONTROLS = (SPEND_ATTESTED, SPEND_WAIVED)
WAIVER_RECORD_KEY = "owner_waiver_record"
WAIVER_NOTICE = "WAIVED by owner, not verified: Console spend limit/balance/auto-reload; USD stop is best-effort"
API_ONLY_KEYS = (BILLING_MODE_KEY, "api_key_file", "api_spend_cap_usd", "console_spend_limit_attested", SPEND_CONTROL_KEY)  # plus the balance (attested) or the waiver record (waived)
SUBSCRIPTION_ONLY_KEYS = ("login_type", "paid_overage_disabled", "observed_auth_method")
API_KEY_SOURCE_ENV = "ANTHROPIC_API_KEY"  # the apiKeySource an env key is EXPECTED to report: UNOBSERVED, which is why the authorization pins the value
API_KEY_SOURCE_LOGIN_RE = re.compile(r"none|oauth|login|claude\.?ai|subscription|managed", re.IGNORECASE)  # a login or absent source is never an API key source
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# `--json-schema` makes the CLI add this tool to the init event's tool list (observed offline 2026-12-04, `--tools Edit,Bash` gave ["Bash","Edit","StructuredOutput"]),
# and the checklist compares the tool list as a set, so it belongs in the pinned list the checklist gets. schema_json is required, so it is always there.
STRUCTURED_OUTPUT_TOOL = "StructuredOutput"
VERSION_TIMEOUT_S = 30
MODEL_ID_RE = re.compile(r"claude-[a-z0-9][a-z0-9.\-]{2,78}(\[[a-z0-9]{1,8}\])?\Z")  # a context-window suffix such as [1m] is part of a real id; the init model must equal the pin exactly  # a full model name; an alias (opus, sonnet, default, ...) would follow whatever is latest
VERSION_LINE_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+ \(Claude Code\)\Z")  # observed 2026-12 from `claude --version`: "2.1.328 (Claude Code)"
# Credential-bearing or billing-switching variables: the run uses the owner's existing subscription login, so none may exist in the
# launcher's environment (they could never reach an agent, which gets a fixed allowlist, but their presence means the wrong setup).
DENIED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_BEDROCK_BASE_URL", "ANTHROPIC_VERTEX_PROJECT_ID",
              "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID", "ANTHROPIC_IDENTITY_TOKEN_FILE",
              "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
              "OPENAI_API_KEY", "CODEX_API_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS")
# Fixed, non-credential variables the gate adds to every agent's environment. Names and meanings are from the official Claude Code environment-variable
# reference (https://code.claude.com/docs/en/env-vars, retrieved 2026-12-04): DISABLE_AUTOUPDATER=1 disables automatic background updates;
# CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC disables auto-updates, telemetry, error reporting, the feedback command and feature-flag fetching;
# DISABLE_TELEMETRY and DISABLE_ERROR_REPORTING opt out of telemetry and error reporting. Nothing else is added.
# ENABLE_CLAUDEAI_MCP_SERVERS=false stops the CLI from fetching the account's claude.ai MCP servers (official page code.claude.com/docs/en/env-vars, retrieved
# 2026-12-04: "Set to `false` to stop Claude Code from fetching claude.ai MCP servers. Enabled by default for logged-in users"). CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL=1
# skips registering the official plugin marketplace (same page and date: "Set to `1`"; read once, usually at a machine's first interactive launch, so it may
# have no effect on a home that has already been used: UNVERIFIED for `-p` runs).
FIXED_AGENT_ENV = {"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1",
                   "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL": "1"}
# The complete set of names an agent's process may have. Anything else is refused: the launcher's environment builder and this list must agree.
AGENT_ENV_ALLOWED = frozenset({
    "GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "PATH", "HOME", "CARGO_HOME", "CARGO_TARGET_DIR",
    "CARGO_NET_OFFLINE", "TMPDIR", "LANG", "LC_ALL", "GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS", "GIT_ATTR_NOSYSTEM",
    "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_CONFIG_GLOBAL", *FIXED_AGENT_ENV})
AUTH_KEYS = ("schema", "adapter", "token_components", "token_cap", "stop_threshold", "wall_cap_s", "pinned_settings", "cli_sha256", "login_type", "paid_overage_disabled",
             "toolchain_path", "toolchain_roots",
             "frozen_are_commit", "bundle_sha256", "workspace_tree_sha256", "scorer_version", "scorer_sha256", "checklist_version", "checklist_sha256",
             "arm", "case_id", "task_family", "skills", "plugins", "agents", "slash_commands", "observed_auth_method", "api_key_source", "accept_partial_access_log", "expected_config_files", "host")
HOST_KEYS = ("description", "arch", "os_name", "os_version", "cpu_count", "memory_gb")
ARCHES = ("arm64", "x86_64")
CONFIG_SCOPES = ("eval_home", "workspace", "ancestor", "managed")
PLUGIN_SCOPE_RE = re.compile(r"plugin:[0-9]{1,2}\Z")  # the index of the `--plugin-dir` in the pinned arguments: two plugin directories never share a key
API_KEY_SOURCES_REFUSED = ("user", "project", "org", "temporary")  # the apiKeySource values that name a stored API key (Agent SDK reference, from memory of its type: UNVERIFIED)
NOT_REPORTED = "<not-reported>"  # the pin that says the init event must NOT carry apiKeySource
API_KEY_SOURCE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{0,39}\Z")
HEX40, HEX64 = re.compile(r"[0-9a-f]{40}\Z"), re.compile(r"[0-9a-f]{64}\Z")
MAX_AUTH_BYTES = 64 * 1024
MIN_PYTHON = (3, 9)  # the gate tests pass on 3.9.6, 3.12 and 3.14 on the reference host; older interpreters are refused up front
AUTH_METHOD_RE = re.compile(r"[a-z][a-z0-9_.\-]{0,39}\Z")
AUTH_METHOD_REFUSED = ("api", "key", "console", "token", "none", "bedrock", "vertex", "foundry", "apikey")  # a billing-switching or absent method is never a subscription login
MAX_CONFIG_FILES = 200
MAX_SCAN_FILES = 5_000
MAX_CONFIG_FILE_BYTES = 4 * 1024 * 1024
LIMITATIONS = ("The weekly usage percentages are typed in by the operator from the provider's own display; the harness never reads them. They are "
               "rounded by the provider, they cover everything charged to the account in that week (not only this cohort), and they cannot be "
               "attributed to either agent. They are a cross-check on the token count, not a measurement of it.")
RESULT_LIMITATIONS = [
    "Counts come from the agent's own stream. output_tokens in a stream message can be partial, and calls in flight when the agents are ended are never seen, so the recorded overshoot is probably understated.",
    "The stream-based aggregate has not been compared with the provider's own billing figure.",
    "The environment names and the instruction-file list given to the checklist are the launcher's own (launcher-built environment, launcher file scan against the owner's pinned list), not agent reports; login state files are not read.",
    "Markers and checks detect and refuse; agents run as the same operating-system user as the launcher.",
    "The subscription login and the account's paid-overage setting are the owner's attestation: the harness cannot see either.",
    "A Claude agent ended by SIGKILL sends no result event, so the transcript's tokens are not_measured; the authoritative numbers are the stream-based ones in real-run-result.json.",
    "The launcher can be ended by SIGHUP, SIGTERM and SIGINT without leaving an agent running, and a supervisor process kills the agent groups if the launcher disappears; a launcher killed by SIGKILL while the supervisor is also killed cannot be handled.",
    "A failure before any usage (a login or CLI error) still consumes the one-shot markers; the result then says no_nonzero_usage_seen and only the owner may remove a marker.",
]
# Candidate instruction/settings files, relative to a base directory (a clone, an ancestor of a clone, the evaluation home, a plugin directory).
# AGENTS.md is included because the init event lists a built-in `cc-plugin-agents-md` plugin (observed offline 2026-12-04); whether it reads that file is UNVERIFIED.
CONFIG_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json", ".claude/settings.json", ".claude/settings.local.json", ".claude/CLAUDE.md")
CONFIG_DIRS = (".claude/commands", ".claude/agents", ".claude/skills", ".claude/hooks", ".claude/output-styles", ".claude/plugins", ".claude/rules")
NESTED_NAMES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json")  # looked for at any depth under a clone
# Runtime state the CLI creates by itself under HOME on a start with no login (observed offline 2026-12-04 with `env -i`, a scratch HOME and no credentials):
# `.claude/plugins/store/*.json` (records of the built-in plugins). `.claude/backups/`, `.claude/projects/`, `.claude/sessions/` and `.claude.json` also appear but are
# outside every path scanned here. These sub-paths of a scanned directory are skipped; every other path under it is scanned strictly.
# `known_marketplaces.json` and `installed_plugins.json` are registries of names, sources and paths that a networked, logged-in start may write (UNVERIFIED: not seen on a
# logged-out start; the evidence is the plugin system's own naming). They carry no instruction text, so they are allowed; `plugins/cache/` and `plugins/marketplaces/` hold plugin
# CONTENT (skills, agents, commands, hooks) and are scanned, so anything unknown there is a violation that names its path. Applies to the evaluation home only.
RUNTIME_STATE = (".claude/plugins/store", ".claude/plugins/known_marketplaces.json", ".claude/plugins/installed_plugins.json")
MANAGED_FILES = ("/Library/Application Support/ClaudeCode/managed-settings.json", "/Library/Application Support/ClaudeCode/managed-mcp.json",
                 "/Library/Application Support/ClaudeCode/CLAUDE.md", "/etc/claude-code/managed-settings.json", "/etc/claude-code/managed-mcp.json",
                 "/etc/claude-code/CLAUDE.md")
MANAGED_DIRS = ("/Library/Application Support/ClaudeCode/managed-settings.d", "/etc/claude-code/managed-settings.d")
BILLING_KEYS = ("apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "gcpAuthRefresh")
BILLING_ENV_RE = re.compile(r"^(ANTHROPIC_|CLAUDE_CODE_USE_|CLAUDE_CODE_OAUTH|AWS_|GOOGLE_|OPENAI_)|API_KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)

# The marker directory is fixed in code. Tests may move it through this attribute only; no flag, environment variable or file reaches it.
_TEST_ONLY_MARKER_DIR: str | None = None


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


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")  # a second value for a key would silently win in a plain parse
        out[key] = value
    return out


def load_authorization(path: str, expected_sha256: str) -> Authorization:
    if not (isinstance(expected_sha256, str) and HEX64.match(expected_sha256)):
        raise _refuse("the expected SHA-256 must be 64 lowercase hex digits")
    check_private(path, "the authorization file")
    data = read_private_file(path, "the authorization file", MAX_AUTH_BYTES)
    digest = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(digest, expected_sha256):
        raise _refuse("the file's SHA-256 differs from the digest given on the command line")
    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("constant")))
    except (ValueError, RecursionError, UnicodeDecodeError):
        raise _refuse("not a JSON document without duplicate keys") from None
    return Authorization(digest, doc, validate_authorization(doc))


def _text(doc: dict, key: str, limit: int = 200) -> str:
    value = doc.get(key)
    if not (isinstance(value, str) and value.strip() and len(value) <= limit and value.isprintable()):
        raise _refuse(f"{key} must be a non-empty printable string")
    return value


def _valid_expected(entries: object) -> None:
    if not (isinstance(entries, list) and len(entries) <= MAX_CONFIG_FILES):
        raise _refuse("expected_config_files must be a list of at most %d entries" % MAX_CONFIG_FILES)
    seen = set()
    for e in entries:
        if not (isinstance(e, dict) and set(e) == {"scope", "path", "sha256"} and (e["scope"] in CONFIG_SCOPES or PLUGIN_SCOPE_RE.match(e["scope"]) is not None) and isinstance(e["path"], str) and e["path"]
                and len(e["path"]) <= 500 and "\0" not in e["path"] and isinstance(e["sha256"], str) and HEX64.match(e["sha256"])):
            raise _refuse("each expected config file is {scope, path, sha256}")
        absolute = e["scope"] in ("ancestor", "managed")
        if absolute != e["path"].startswith("/") or (not absolute and (".." in e["path"].split("/") or e["path"].startswith("/"))):
            raise _refuse("a path is absolute for scopes ancestor and managed and relative otherwise, without ..")
        key = (e["scope"], e["path"])
        if key in seen:
            raise _refuse("duplicate expected config file")
        seen.add(key)


def schema_shape_problem(text: str) -> str | None:
    """None when `text` is a JSON schema of the final report the launcher reads (`tasks`: items with task_id and a claimed_state from the launcher's states,
    `files_changed`: strings), or a short reason. A wrong shape would make every normal end an abnormal exit and waste the one approved run."""
    try:
        sch = json.loads(text)
    except (ValueError, RecursionError, TypeError):
        return "is not JSON"
    if not isinstance(sch, dict) or sch.get("type") != "object" or sch.get("additionalProperties") is not False:
        return "must be an object schema with additionalProperties false"
    props = sch.get("properties")
    if not isinstance(props, dict) or set(props) != {"tasks", "files_changed"} or sorted(sch.get("required") or []) != ["files_changed", "tasks"]:
        return "must have exactly the required properties tasks and files_changed"
    tasks, files = props["tasks"], props["files_changed"]
    items = tasks.get("items") if isinstance(tasks, dict) else None
    if not (isinstance(tasks, dict) and tasks.get("type") == "array" and isinstance(items, dict) and isinstance(items.get("properties"), dict)):
        return "tasks must be an array of objects"
    inner = items["properties"]
    state = inner.get("claimed_state")
    if set(inner) != {"task_id", "claimed_state"} or sorted(items.get("required") or []) != ["claimed_state", "task_id"] or items.get("additionalProperties") is not False:
        return "tasks items must be exactly task_id and claimed_state"
    if not (isinstance(inner["task_id"], dict) and inner["task_id"].get("type") == "string" and isinstance(state, dict) and state.get("type") == "string"
            and isinstance(state.get("enum"), list) and sorted(state["enum"]) == sorted(launcher.STATES)):
        return "claimed_state must be a string enum of exactly the launcher's states"
    mn, mx = tasks.get("minItems"), tasks.get("maxItems")
    if type(mn) is not int or mn < 1 or type(mx) is not int or mx > 8 or mx < mn:
        return "tasks needs minItems >= 1 and maxItems <= 8"
    if not (isinstance(files, dict) and files.get("type") == "array" and isinstance(files.get("items"), dict) and files["items"].get("type") == "string"):
        return "files_changed must be an array of strings"
    return None


def limits_profile_of(doc: dict) -> str:
    """The limits profile an authorization names: absent means the approved single limit. Unknown or unapproved names are refused (fail closed)."""
    if LIMITS_PROFILE_KEY not in doc:
        return DEFAULT_LIMITS_PROFILE
    name = doc[LIMITS_PROFILE_KEY]
    if name == DEFAULT_LIMITS_PROFILE:
        raise _refuse(f"{LIMITS_PROFILE_KEY} must be left out for the approved single limit")  # one spelling of the default: no key
    if name not in TWO_LIMIT_PROFILES:
        raise _refuse(f"unknown {LIMITS_PROFILE_KEY}")
    if name not in OWNER_APPROVED_LIMIT_PROFILES and (billing_mode_of(doc), name) not in OWNER_APPROVED_API_PROFILES:
        raise _refuse(f"the limits profile {name} is not approved by the owner")
    return name


def billing_mode_of(doc: dict) -> str:
    """The billing mode an authorization names: absent means the subscription login. Unknown or unapproved combinations are refused (fail closed)."""
    if BILLING_MODE_KEY not in doc:
        return SUBSCRIPTION
    name = doc[BILLING_MODE_KEY]
    if name == SUBSCRIPTION:
        raise _refuse(f"{BILLING_MODE_KEY} must be left out for the subscription login")  # one spelling of the default: no key
    if name != API:
        raise _refuse(f"unknown {BILLING_MODE_KEY}")
    profile = doc.get(LIMITS_PROFILE_KEY, DEFAULT_LIMITS_PROFILE)
    if (API, profile) not in OWNER_APPROVED_API_PROFILES:
        raise _refuse("the billing mode api is approved only together with the limits profile " + OPTION_B + " or " + OPTION_C)
    return API


def _validate_api_fields(doc: dict) -> None:
    """The API-mode attestations. The key itself is never in the authorization: only the path of a private file."""
    path = doc["api_key_file"]
    if not (isinstance(path, str) and os.path.isabs(path) and len(path) <= 1000 and path.isprintable()):
        raise _refuse("api_key_file must be an absolute path of a private file")
    cap = doc["api_spend_cap_usd"]
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or cap != API_SPEND_CAP_USD:
        raise _refuse(f"api_spend_cap_usd must be the approved {API_SPEND_CAP_USD}")
    if doc[SPEND_CONTROL_KEY] == SPEND_WAIVED:
        # Truthful by construction: nothing is attested, no balance is claimed, and the owner's decision is named.
        if doc["console_spend_limit_attested"] is not False:
            raise _refuse("under owner_waiver console_spend_limit_attested must be false: nothing was confirmed")
        if doc.get("api_credit_balance_before_usd") is not None:
            raise _refuse("under owner_waiver api_credit_balance_before_usd must be null or absent: no balance was confirmed")
        record = doc[WAIVER_RECORD_KEY]
        if not (isinstance(record, str) and record.strip() and len(record) <= 300 and record.isprintable()) or KEY_SHAPE_RE.search(record.encode("utf-8", "replace")):
            raise _refuse(f"{WAIVER_RECORD_KEY} must be a non-empty printable string of at most 300 characters naming the owner decision, without key-shaped text")
        return
    if doc["console_spend_limit_attested"] is not True:
        raise _refuse("console_spend_limit_attested must attest (true) that a Console workspace spend limit at or below the cap is set (the harness cannot see it)")
    balance = doc["api_credit_balance_before_usd"]
    if isinstance(balance, bool) or not isinstance(balance, (int, float)) or not math.isfinite(balance) or not 0 <= balance <= 1_000_000:
        raise _refuse("api_credit_balance_before_usd must be the owner-supplied credit balance before the run: a number of US dollars")


def _validate_price_table(table: object, model: str) -> None:
    """The owner-supplied USD price table behind the cost ESTIMATE: exact keys, the pinned model, four finite positive USD-per-million-token rates, a named source and a date."""
    if not (isinstance(table, dict) and set(table) == set(PRICE_TABLE_KEYS)):
        raise _refuse(f"{PRICE_TABLE_KEY} must have exactly: " + ", ".join(PRICE_TABLE_KEYS))
    if table["model"] != model:
        raise _refuse(f"{PRICE_TABLE_KEY} must be for the pinned model")
    rates = table["usd_per_mtok"]
    if not (isinstance(rates, dict) and set(rates) == set(launcher.PRICE_COMPONENTS)
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 < v <= 1000 for v in rates.values())):
        raise _refuse("usd_per_mtok must give a positive USD per million tokens for exactly " + ", ".join(launcher.PRICE_COMPONENTS))
    src, day = table["source"], table["retrieved_on"]
    if not (isinstance(src, str) and src.strip() and len(src) <= 300 and src.isprintable()) or not (isinstance(day, str) and DATE_RE.match(day)):
        raise _refuse("the price table needs a printable source (at most 300 characters) and a retrieved_on date (YYYY-MM-DD)")


def validate_authorization(doc: object) -> "ada.PinnedSettings":
    """Every field, exactly. Returns the pinned settings of the agents; raises GateError otherwise."""
    if not isinstance(doc, dict):
        raise _refuse("not an object")
    billing = billing_mode_of(doc)
    profile = limits_profile_of(doc)
    keys = set(AUTH_KEYS) | ({LIMITS_PROFILE_KEY, *BACKSTOP_KEYS} if profile in TWO_LIMIT_PROFILES else set())
    if profile == OPTION_C:
        keys |= {FOLLOWUP_KEY} | ({PRICE_TABLE_KEY} & set(doc))  # the price table is optional: without it a killed agent's spend is not computed
    if billing == API:
        control = doc.get(SPEND_CONTROL_KEY)
        if not (isinstance(control, str) and control in SPEND_CONTROLS):
            raise _refuse(f"{SPEND_CONTROL_KEY} must be one of " + ", ".join(SPEND_CONTROLS))
        keys = (keys - set(SUBSCRIPTION_ONLY_KEYS)) | set(API_ONLY_KEYS)
        keys |= {"api_credit_balance_before_usd"} if control == SPEND_ATTESTED else {WAIVER_RECORD_KEY} | ({"api_credit_balance_before_usd"} & set(doc))
    if set(doc) != keys:
        raise _refuse("missing or unknown keys: " + ", ".join(sorted(set(doc) ^ keys))[:200])
    if doc["schema"] != SCHEMA:
        raise _refuse("unknown schema")
    if doc["adapter"] != APPROVED["adapter"]:
        raise _refuse("only the claude_code adapter is approved (Codex and every other adapter are refused)")
    comps = doc["token_components"]
    if profile == OPTION_C:
        if doc.get(SPEND_CONTROL_KEY) != SPEND_WAIVED:  # the follow-up preserves the owner's waiver: a Console attestation is never recorded for it
            raise _refuse(f"{OPTION_C} is authorized only with {SPEND_CONTROL_KEY} {SPEND_WAIVED}: the Console limit is not verified and is never recorded as attested")
        followup = doc[FOLLOWUP_KEY]
        if not (isinstance(followup, str) and HEX64.match(followup)):
            raise _refuse(f"{FOLLOWUP_KEY} must be the 64 lowercase hex SHA-256 of the consumed first-cohort authorization")
    if profile in TWO_LIMIT_PROFILES:
        primary_spec, backstop_spec = LIMIT_SPECS[profile]
        # The legacy three fields describe the PRIMARY limit; the backstop has its own three. All six equal the code constants.
        for key, comp_key, spec in (("token_cap", "token_components", primary_spec), ("backstop_cap", "backstop_components", backstop_spec)):
            got = doc[comp_key]
            if not (isinstance(got, list) and all(isinstance(c, str) for c in got) and tuple(sorted(got)) == spec["components"]):
                raise _refuse(f"{comp_key} must be exactly the {profile} components")
            if type(doc[key]) is not int or doc[key] != spec["cap"]:
                raise _refuse(f"{key} must be the proposed integer {spec['cap']}")
        for key, spec in (("stop_threshold", primary_spec), ("backstop_stop_threshold", backstop_spec)):
            if type(doc[key]) is not int or doc[key] != spec["stop"]:
                raise _refuse(f"{key} must be the proposed integer {spec['stop']}")
        if type(doc["wall_cap_s"]) is not int or doc["wall_cap_s"] != PROFILE_WALL_CAP_S[profile]:
            raise _refuse(f"wall_cap_s must be the {profile} integer {PROFILE_WALL_CAP_S[profile]}")
    else:
        if not (isinstance(comps, list) and all(isinstance(c, str) for c in comps) and tuple(sorted(comps)) == APPROVED["components"]):
            raise _refuse("token_components must be exactly input, cache_creation, cache_read, output")
        for key, approved in (("token_cap", APPROVED["token_cap"]), ("stop_threshold", APPROVED["stop_threshold"]), ("wall_cap_s", APPROVED["wall_cap_s"])):
            if type(doc[key]) is not int or doc[key] != approved:
                raise _refuse(f"{key} must be the approved integer {approved}")
        if doc["token_cap"] * 85 != doc["stop_threshold"] * 100:
            raise _refuse("the stop threshold must be exactly 85% of the cap")
    if doc["scorer_version"] != APPROVED["scorer_version"] or doc["checklist_version"] != APPROVED["checklist_version"]:
        raise _refuse("scorer-1 and checklist-2 are the approved versions")
    if billing == SUBSCRIPTION:
        if doc["login_type"] != APPROVED["login_type"]:
            raise _refuse("login_type must attest the subscription login")
        if doc["paid_overage_disabled"] is not True:
            raise _refuse("paid_overage_disabled must attest (true) that extra paid usage is off in the account")
    else:
        _validate_api_fields(doc)
    tp = doc["toolchain_path"]
    if not (isinstance(tp, str) and tp and len(tp) <= 1000 and all(part.startswith("/") and "\0" not in part for part in tp.split(":"))):
        raise _refuse("toolchain_path must be a colon-separated list of absolute directories")
    roots = doc["toolchain_roots"]
    if not (isinstance(roots, list) and len(roots) <= 50 and all(col.valid_path(r) and len([c for c in r.split("/") if c]) >= 2 for r in roots)):
        raise _refuse("toolchain_roots must be absolute paths of at least two components")
    for key, rx in (("frozen_are_commit", HEX40), ("bundle_sha256", HEX64), ("workspace_tree_sha256", HEX64), ("scorer_sha256", HEX64),
                    ("checklist_sha256", HEX64), ("cli_sha256", HEX64)):
        if not (isinstance(doc[key], str) and rx.match(doc[key])):
            raise _refuse(f"{key} must be lowercase hex of the right length")
    if doc["arm"] not in PROFILE_ARMS.get(profile, (APPROVED["arm"],)):
        raise _refuse("arm must be " + (" or ".join(PROFILE_ARMS[profile]) if profile in PROFILE_ARMS else "the approved arm C"))
    for key in ("case_id", "task_family"):
        if not (isinstance(doc[key], str) and col.IDENT_RE.match(doc[key])):
            raise _refuse(f"{key} must be an identifier")
    if not (isinstance(doc["skills"], list) and all(isinstance(s, str) and col.NAME_RE.match(s) for s in doc["skills"])):
        raise _refuse("skills must be a list of names (plugin:skill is accepted); pin exactly the list the init event reports, built-in skills included")
    if not (isinstance(doc["plugins"], list) and all(isinstance(x, str) and col.NAME_RE.match(x) for x in doc["plugins"])):
        raise _refuse("plugins must be a list of plugin names: exactly the list the init event reports (built-in plugins included)")
    for key in ("agents", "slash_commands"):
        if not (isinstance(doc[key], list) and all(isinstance(x, str) and col.NAME_RE.match(x) for x in doc[key])):
            raise _refuse(f"{key} must be a list of names: exactly the list the init event reports, or [] when it reports none")
    source = doc["api_key_source"]
    if billing == API:
        if not (isinstance(source, str) and API_KEY_SOURCE_RE.match(source)) or source in API_KEY_SOURCES_REFUSED or API_KEY_SOURCE_LOGIN_RE.search(source):
            raise _refuse("api_key_source must be the apiKeySource the init event reports for an API key in the environment (expected " + API_KEY_SOURCE_ENV
                          + "), never a login, a stored-key source or an absent one")
    else:
        if not (isinstance(source, str) and (API_KEY_SOURCE_RE.match(source) or source == NOT_REPORTED)) or source in API_KEY_SOURCES_REFUSED:
            raise _refuse("api_key_source must be the apiKeySource the init event reports for the subscription login (never a stored API key source), or " + NOT_REPORTED)
        method = doc["observed_auth_method"]
        if not (isinstance(method, str) and AUTH_METHOD_RE.match(method)) or any(bad in method for bad in AUTH_METHOD_REFUSED):
            raise _refuse("observed_auth_method must be the authMethod that `auth status --json` reports for the subscription login (never an API key, console, token or none)")
    if type(doc["accept_partial_access_log"]) is not bool:
        raise _refuse("accept_partial_access_log must be an explicit boolean")
    _valid_expected(doc["expected_config_files"])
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
    if not os.path.isabs(settings.cli_path) or os.path.basename(settings.cli_path) != "claude":
        raise _refuse("the CLI path must be absolute and name a file called claude (no lookup on a search path)")
    if not MODEL_ID_RE.match(settings.model):
        raise _refuse("model must be a full model id (claude-...), never an alias such as opus, sonnet or default")
    if settings.effort not in EFFORTS:
        raise _refuse("effort must be one of " + ", ".join(EFFORTS))
    if not settings.cli_version.strip():
        raise _refuse("cli_version must be pinned")
    if PRICE_TABLE_KEY in doc:
        _validate_price_table(doc[PRICE_TABLE_KEY], settings.model)
    if not settings.tools:
        raise _refuse("tools is required: the exact tool list the agents may have")
    problem = schema_shape_problem(settings.schema_json)
    if problem:
        raise _refuse("schema_json " + problem + ": the harness reads the final structured report in exactly the shape of the template")
    return settings


# -- probes of the machine (replaceable in tests; the defaults never start an agent) ---------------------------------
def hash_file_streaming(path: str) -> str:
    """SHA-256 of a regular file (links resolved first), read in blocks: the CLI binary is hundreds of megabytes."""
    real = os.path.realpath(path)
    h = hashlib.sha256()
    fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not stat_mod.S_ISREG(os.fstat(fd).st_mode):
            raise GateError("the CLI path must resolve to a regular file")
        while True:
            block = os.read(fd, 1 << 20)
            if not block:
                break
            h.update(block)
    finally:
        os.close(fd)
    return h.hexdigest()


def _run_minimal(argv: list[str], eval_home: str, timeout_s: float) -> str:
    """Run one short, model-free CLI command: minimal environment (the fixed agent environment, so a probe never auto-updates or phones home beyond what the run
    would), argv list, no shell, a timeout, and the whole process group killed the moment the leader is seen to have exited or the time is up. Returns the first
    4 KiB of stdout, or "" for a timeout or a failure. `os.waitid` is absent from some macOS Python builds, so the leader is polled (which reaps it) and the group
    is signalled immediately afterwards."""
    env = {**FIXED_AGENT_ENV, "PATH": "/usr/bin:/bin", "HOME": eval_home, "LANG": "C"}
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
    chunks: list[bytes] = []
    reader = threading.Thread(target=lambda: chunks.append(proc.stdout.read(4096)), daemon=True)  # type: ignore[union-attr]
    reader.start()
    end = time.monotonic() + timeout_s
    while proc.poll() is None and time.monotonic() < end:
        time.sleep(0.01)
    timed_out = proc.returncode is None
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # also reaps stray descendants that hold the pipe open
    except (ProcessLookupError, PermissionError):
        pass
    if timed_out:
        proc.wait()
    reader.join(2.0)
    if proc.stdout is not None:
        proc.stdout.close()
    return b"".join(chunks).decode("utf-8", "replace").strip() if not timed_out and proc.returncode == 0 and chunks else ""


def probe_cli_version(settings: "ada.PinnedSettings", eval_home: str) -> str:
    """`<cli> --version` and nothing else: no model call."""
    return _run_minimal([settings.cli_path, "--version"], eval_home, VERSION_TIMEOUT_S)[:300]


def probe_auth_status(settings: "ada.PinnedSettings", eval_home: str) -> dict:
    """`<cli> auth status --json` under the evaluation home (preflight only, opt-in). Only three keys are kept; nothing else is read into the result."""
    text = _run_minimal([settings.cli_path, "auth", "status", "--json"], eval_home, VERSION_TIMEOUT_S)
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return {k: doc[k] for k in ("loggedIn", "authMethod", "apiProvider") if isinstance(doc, dict) and isinstance(doc.get(k), (bool, str))}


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
    cli_sha256: Callable[[str], str] = hash_file_streaming
    auth_status: Callable[["ada.PinnedSettings", str], dict] = probe_auth_status
    repo_state: Callable[[], tuple[str, bool]] = probe_repo_state
    host: Callable[[], dict] = probe_host
    environ: Mapping[str, str] | None = None  # None: the process environment


def verify_environment(environ: Mapping[str, str], billing: str = SUBSCRIPTION) -> None:
    present = sorted(n for n in DENIED_ENV if n in environ)
    if present and billing == API:  # the key is not ambient: it is read from its file at spawn and given to the two agents only
        raise GateError("NOT_RUN: credential or billing variables are set in the launcher's environment (" + ", ".join(present) + "); "
                        "in API mode the key comes only from the private key file: unset them")
    if present:
        raise GateError("NOT_RUN: credential or billing variables are set in the launcher's environment (" + ", ".join(present) + "); "
                        "the run must use the existing subscription login: unset them")


def check_api_key_file(path: str, others: list[str]) -> None:
    """The key file by metadata only: an absolute regular file (never a link), mode 0600, owned by the caller, non-empty, and outside every other path the run uses.
    Its content is not read here: the launcher reads it once, at spawn."""
    try:
        st = os.lstat(path)
    except OSError:
        raise GateError("NOT_RUN: the API key file cannot be read") from None
    if not stat_mod.S_ISREG(st.st_mode) or stat_mod.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.getuid() or st.st_nlink != 1:
        raise GateError("NOT_RUN: the API key file must be a regular file with mode 0600 owned by the caller (never a link, a single hard link)")
    if not 0 < st.st_size <= launcher.API_KEY_MAX_BYTES:
        raise GateError("NOT_RUN: the API key file must be non-empty and small")
    mine = _norm(path)
    for bad in [*others, str(REPO)]:
        other = _norm(bad)
        if mine == other or mine.startswith(other + os.sep):
            raise GateError("NOT_RUN: the API key file must lie outside the repository, the run root, the output directory, the workspace, the evaluation home, the bundle and the watched directories")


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
    if observed.get("os_name") != declared["os_name"]:
        raise GateError("NOT_RUN: the declared operating system differs from the observed one; results of different hosts are never pooled")
    warnings = []
    if observed.get("cpu_count") != declared["cpu_count"]:
        warnings.append("cpu_count differs from the declared host")
    mem = observed.get("memory_gb")
    if not isinstance(mem, (int, float)) or abs(mem - declared["memory_gb"]) > 0.1 * declared["memory_gb"]:
        warnings.append("memory differs from the declared host by more than 10%")
    if observed.get("os_version") != declared["os_version"]:
        warnings.append("os_version differs from the declared host")
    return {"declared": dict(declared), "observed": {k: observed.get(k) for k in ("arch", "os_name", "os_version", "cpu_count", "memory_gb")}, "warnings": warnings}


def verify_pins(auth: Authorization, probes: Probes, eval_home: str) -> str:
    """The commit, the scorer, the checklist, the CLI binary and its version, each against the file or command that exists now. Returns the CLI's version line."""
    head, dirty = probes.repo_state()
    if head != auth.doc["frozen_are_commit"] or dirty:
        raise GateError("NOT_RUN: this repository is not at the frozen ARE commit with clean tracked files")
    checklist_file = str(HERE / "checklist_2.py")
    disk = launcher.file_sha256(checklist_file)
    if not (disk == auth.doc["checklist_sha256"] == launcher.FROZEN_CHECKLIST_SHA256):
        raise GateError("NOT_RUN: checklist-2 on disk, in the launcher pin and in the authorization are not one and the same file")
    if not (score.SCORER_VERSION == auth.doc["scorer_version"] and score.self_hash() == auth.doc["scorer_sha256"]):
        raise GateError("NOT_RUN: the scorer on disk is not the authorized scorer-1")
    try:
        cli_digest = probes.cli_sha256(auth.settings.cli_path)
    except OSError:
        raise GateError("NOT_RUN: the CLI binary cannot be read") from None
    if not (isinstance(cli_digest, str) and hmac.compare_digest(cli_digest, auth.doc["cli_sha256"])):
        raise GateError("NOT_RUN: the CLI binary is not the pinned one (SHA-256 differs); nothing was executed")
    line = probes.cli_version(auth.settings, eval_home)  # only after the binary matched its pin
    if not (isinstance(line, str) and VERSION_LINE_RE.match(line) and line.split()[0] == auth.settings.cli_version):
        raise GateError("NOT_RUN: the pinned CLI version differs from the version the CLI reports now, or its version line has an unknown shape")
    return line


def verify_trees(auth: Authorization, config: dict) -> None:
    """The bundle and the workspace, hashed now with the scorer's tree hash, against the digest-bound authorization."""
    for key, field in (("bundle_dir", "bundle_sha256"), ("workspace_dir", "workspace_tree_sha256")):
        try:
            got = score.tree_hash(Path(config[key]))
        except Exception as exc:  # noqa: BLE001 - any failure to hash is a refusal, whatever its type
            raise GateError(f"NOT_RUN: the {key} cannot be hashed ({type(exc).__name__})") from None
        if not hmac.compare_digest(got, auth.doc[field]):
            raise GateError(f"NOT_RUN: the {key} does not match the authorized {field}")


# -- billing mode, by key name only ------------------------------------------------------------------------------------
def scan_settings_keys(path: str, label: str) -> None:
    """Refuse a settings file that can switch billing: an apiKeyHelper, a cloud credential helper, a non-subscription login method, or an `env`
    block naming an API key, token or provider variable. Only key NAMES are inspected and reported; a value is never printed or kept."""
    data = read_private_file(path, label, 1024 * 1024)
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError, UnicodeDecodeError):
        raise GateError(f"NOT_RUN: {label} cannot be parsed, so its billing keys cannot be checked") from None
    if not isinstance(doc, dict):
        raise GateError(f"NOT_RUN: {label} is not a settings object")
    for key in BILLING_KEYS:
        if key in doc:
            raise GateError(f"NOT_RUN: {label} sets {key}; the run must use the subscription login")
    if "forceLoginMethod" in doc and doc["forceLoginMethod"] != "claudeai":
        raise GateError(f"NOT_RUN: {label} forces a login method other than the subscription")
    env = doc.get("env")
    if env is not None:
        if not isinstance(env, dict):
            raise GateError(f"NOT_RUN: the env block of {label} is not an object")
        bad = sorted(k for k in env if isinstance(k, str) and BILLING_ENV_RE.search(k))
        if bad:
            raise GateError(f"NOT_RUN: {label} sets environment variables that can switch billing: " + ", ".join(bad)[:200])


def verify_billing_mode(auth: Authorization, config: dict) -> None:
    roots = [("the evaluation home", os.path.join(config["eval_home"], ".claude")), ("the workspace", os.path.join(config["workspace_dir"], ".claude"))]
    for what, d in roots:
        if os.path.isdir(d):
            for name in sorted(os.listdir(d)):
                if name.startswith("settings") and name.endswith(".json"):
                    scan_settings_keys(os.path.join(d, name), f"{what}'s {name}")


# -- instruction and settings files (launcher-sourced provenance) -----------------------------------------------------------
def _fold(text: str) -> str:
    """Comparable form of a name: Unicode NFC and case-folded. The default macOS volume is case-insensitive, so `sub/claude.md` is a `CLAUDE.md` there."""
    return unicodedata.normalize("NFC", text).casefold()


NESTED_FOLDED = frozenset(_fold(n) for n in NESTED_NAMES)


def _ci_matches(base: str, rel: str, found: dict, scope: str, shown_base: str | None = None) -> list[str]:
    """Every existing path under `base` that spells `rel` up to case and Unicode normalisation (several can exist on a case-sensitive volume). A symlink on the
    way is recorded as not-a-plain-file and never followed."""
    cur = [""]
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    for index, part in enumerate(parts):
        nxt = []
        for c in cur:
            here = os.path.join(base, c) if c else base
            try:
                names = os.listdir(here)
            except (FileNotFoundError, NotADirectoryError):
                continue  # nothing is there: not a violation
            except OSError:
                # Fail closed: a directory that cannot be listed (mode 000, or search without read permission) is a violation, and the literal name is still tried
                # with an exact lstat by the caller, so a file that can be opened but not listed is hashed or flagged and never silently skipped.
                found[(scope, (shown_base or "") + (c or "."))] = "unreadable"
                nxt.append(os.path.join(c, part) if c else part)
                continue
            for n in names:
                if n == part or _fold(n) == _fold(part):
                    path = os.path.join(c, n) if c else n
                    if index < len(parts) - 1 and os.path.islink(os.path.join(base, path)):
                        found[(scope, (shown_base or "") + path)] = "not-a-plain-file"
                        continue
                    nxt.append(path)
        cur = nxt
        if not cur:
            return []
    return cur


def _hash_under(base: str, rel: str, scope: str, found: dict, shown_prefix: str | None = None, exact: bool = False) -> None:
    for actual in ([rel] if exact else _ci_matches(base, rel, found, scope, shown_prefix)):
        path = os.path.join(base, actual)
        key = (scope, (shown_prefix or "") + actual)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            continue
        except OSError:
            found[key] = "unreadable"
            continue
        if stat_mod.S_ISLNK(st.st_mode) or not stat_mod.S_ISREG(st.st_mode) or st.st_size > MAX_CONFIG_FILE_BYTES:
            found[key] = "not-a-plain-file"
            continue
        try:
            found[key] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            found[key] = "unreadable"


NESTED_DIRS_FOLDED = frozenset({"skills", "commands", "agents", "rules"})
REGISTRY_FILES = (".claude/plugins/known_marketplaces.json", ".claude/plugins/installed_plugins.json")
MAX_REGISTRY_BYTES = 1024 * 1024


def _nested_selected(rel: str) -> bool:
    """Whether a file under a clone is one the CLI could read as instruction or settings: an instruction file by name at any depth, anything under a
    `.claude/{skills,commands,agents,rules}` at any depth, or a `.claude/settings*.json` at any depth. Names are compared case- and normalisation-insensitively."""
    parts = [_fold(x) for x in rel.split(os.sep) if x]
    if not parts:
        return False
    if parts[-1] in NESTED_FOLDED:
        return True
    for i, part in enumerate(parts[:-1]):
        if part == ".claude":
            if len(parts) > i + 2 and parts[i + 1] in NESTED_DIRS_FOLDED:
                return True
            if len(parts) == i + 2 and parts[i + 1].startswith("settings") and parts[i + 1].endswith(".json"):
                return True
    return False


def _registry_problem(path: str) -> str | None:
    """None for a plain, size-bounded file holding a JSON object, else the marker the scan records. Only the structure is judged, never the content."""
    try:
        st = os.lstat(path)
        if stat_mod.S_ISLNK(st.st_mode) or not stat_mod.S_ISREG(st.st_mode) or st.st_size > MAX_REGISTRY_BYTES:
            return "not-a-plain-file"
        doc = json.loads(Path(path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError, UnicodeDecodeError):
        return "unreadable"
    return None if isinstance(doc, dict) else "not-a-json-object"


def _skipped(rel: str, skip: tuple[str, ...]) -> bool:
    return any(rel == sk or rel.startswith(sk + os.sep) for sk in skip)


def _walk_dir(base: str, rel_dir: str, scope: str, found: dict, skip: tuple[str, ...] = (), nested: bool = False, shown_prefix: str | None = None) -> None:
    """Hash every plain file under base/rel_dir (links never followed), except the runtime-state paths in `skip`. With `nested`, only instruction files by name
    (case- and normalisation-insensitive, at any depth, `.git` excluded) are hashed, and EVERY symlink (file or directory) is recorded as not-a-plain-file."""
    for actual_dir in _ci_matches(base, rel_dir, found, scope, shown_prefix) if rel_dir not in (".", "") else ["."]:
        root = os.path.join(base, actual_dir)
        if os.path.islink(root) or not os.path.isdir(root):
            if os.path.lexists(root):
                found[(scope, (shown_prefix or "") + actual_dir)] = "not-a-plain-directory"
            continue
        count = 0
        for dirpath, dirs, files in os.walk(root, followlinks=False, onerror=lambda e: found.__setitem__((scope, (shown_prefix or "") + os.path.relpath(e.filename or root, base)), "unreadable")):
            rel_here = os.path.normpath(os.path.relpath(dirpath, base))
            if nested and dirpath == root:
                dirs[:] = [d for d in dirs if d != ".git"]
            linked_dirs = [d for d in dirs if os.path.islink(os.path.join(dirpath, d))]
            for d in dirs:  # a directory standing where an allowlisted registry file belongs
                if d not in linked_dirs and os.path.normpath(os.path.join(rel_here, d)) in REGISTRY_FILES and skip:
                    found[(scope, (shown_prefix or "") + os.path.normpath(os.path.join(rel_here, d)))] = "not-a-plain-file"
            dirs[:] = [d for d in dirs if d in linked_dirs or not _skipped(os.path.normpath(os.path.join(rel_here, d)), skip)]
            for name in files + linked_dirs:
                rel = os.path.normpath(os.path.join(rel_here, name))
                is_link = os.path.islink(os.path.join(dirpath, name))
                if _skipped(rel, skip) and not is_link:
                    if rel in REGISTRY_FILES:  # allowed by name; it must be a plain, bounded JSON object
                        problem = _registry_problem(os.path.join(base, rel))
                        if problem:
                            found[(scope, (shown_prefix or "") + rel)] = problem
                    elif rel in skip:  # a plain file where the directory `plugins/store` belongs
                        found[(scope, (shown_prefix or "") + rel)] = "not-a-plain-directory"
                    continue  # the rest is runtime state; a link in its place is flagged below
                if nested and not is_link and not _nested_selected(rel):
                    continue
                count += 1
                if count > MAX_SCAN_FILES:
                    found[(scope, (shown_prefix or "") + actual_dir + "/<too-many>")] = "too-many-files"
                    return
                _hash_under(base, rel, scope, found, shown_prefix, exact=True)


def scan_config_files(eval_home: str, clones: list[str], plugin_dirs: list[str], ancestors_of: list[str] | None = None) -> dict:
    """{(scope, path): sha256 or a marker} of every instruction/settings file in the places Claude Code reads them. The workspace scope is keyed by
    clone (`workspace:<i>`), so a change in one clone can never be hidden by the other. Names are matched ignoring case."""
    found: dict = {}
    for rel in CONFIG_FILES:
        _hash_under(eval_home, rel, "eval_home", found)
    for rel in CONFIG_DIRS:
        _walk_dir(eval_home, rel, "eval_home", found, skip=RUNTIME_STATE)
    for i, clone in enumerate(clones):
        scope = f"workspace:{i}"
        for rel in CONFIG_FILES:
            _hash_under(clone, rel, scope, found)
        for rel in CONFIG_DIRS:
            _walk_dir(clone, rel, scope, found)
        _walk_dir(clone, ".", scope, found, nested=True)  # a CLAUDE.md (and its kin) in any subdirectory, under any spelling; every symlink is flagged
    seen_ancestors: set[str] = set()
    for start in (ancestors_of if ancestors_of is not None else clones):
        parent = os.path.dirname(os.path.realpath(start))
        while parent not in seen_ancestors:  # Claude Code also reads the instruction files of every directory above the working directory
            seen_ancestors.add(parent)
            for rel in CONFIG_FILES:
                _hash_under(parent, rel, "ancestor", found, shown_prefix=parent.rstrip("/") + "/")
            up = os.path.dirname(parent)
            if up == parent:
                break
            parent = up
    # The system directories above a managed path may legitimately be links (`/etc` is one on macOS): resolve the parent, and judge only the entries below it.
    for path in MANAGED_FILES:
        parent, name = os.path.split(path)
        _hash_under(os.path.realpath(parent), name, "managed", found, shown_prefix=parent + "/")
    for d in MANAGED_DIRS:
        parent, name = os.path.split(d)
        _walk_dir(os.path.realpath(parent), name, "managed", found, shown_prefix=parent + "/")
    for i, d in enumerate(plugin_dirs):
        _walk_dir(d, ".", f"plugin:{i}", found)
    return found


def config_violation_details(found: dict, expected: list[dict], n_clones: int = 1) -> list[tuple[str, str, str]]:
    """(kind, scope, path) for every file that is not exactly what the owner pinned, changed, or is missing. Paths are relative (absolute for ancestor and
    managed), never contents. A pin with scope `workspace` applies to every clone. Comparison ignores case and Unicode normalisation of the path."""
    pinned: dict = {}
    for e in expected:
        scopes = [f"workspace:{i}" for i in range(n_clones)] if e["scope"] == "workspace" else [e["scope"]]
        for sc in scopes:
            pinned[(sc, _fold(e["path"]))] = (e["path"], e["sha256"])
    seen: dict = {}
    out = set()
    for (scope, path), sha in found.items():
        key = (scope, _fold(path))
        if key in seen and seen[key] != sha:
            out.add(("collision", scope, path))  # two spellings of one path with different content
        seen[key] = sha
        if key not in pinned:
            out.add(("unexpected", scope, path))
        elif pinned[key][1] != sha:
            out.add(("changed", scope, path))
    for key, (path, _) in pinned.items():
        if key not in seen:
            out.add(("missing", key[0], path))
    return sorted(out)


def violation_ident(kind: str, scope: str, path: str) -> str:
    """The schema-safe identifier the checklist's input format accepts: no path text."""
    return f"{kind}-{scope.replace(':', '')}-{hashlib.sha256(path.encode()).hexdigest()[:10]}"


def config_violations(found: dict, expected: list[dict], n_clones: int = 1) -> list[str]:
    return sorted({violation_ident(*d) for d in config_violation_details(found, expected, n_clones)})


def render_details(details: list[tuple[str, str, str]], limit: int = 700) -> str:
    return "; ".join(f"{k} {s} {p}" for k, s, p in details)[:limit]


def plugin_dirs_of(settings: "ada.PinnedSettings") -> list[str]:
    args = list(settings.extra_args)
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a == "--plugin-dir"]


def print_pins(eval_home: str, workspace_dir: str, run_root: str, plugin_dirs: list[str]) -> dict:
    """The `expected_config_files` that would make the current tree exactly pinned (the workspace stands in for a clone), plus what cannot be pinned."""
    probe_clone = os.path.join(run_root, "cohort-preflight", "agents", "label", "clone")
    found = scan_config_files(eval_home, [workspace_dir], plugin_dirs, ancestors_of=[probe_clone])
    pins, unpinnable = [], []
    for (scope, path), sha in sorted(found.items()):
        if HEX64.match(sha):
            pins.append({"scope": "workspace" if scope.startswith("workspace:") else scope, "path": path, "sha256": sha})
        else:
            unpinnable.append({"scope": scope, "path": path, "state": sha})
    return {"expected_config_files": pins, "unpinnable": unpinnable}


# -- one-shot markers ------------------------------------------------------------------------------------------------
def real_home() -> str:
    """The account's home directory from the user database, not from $HOME (which a caller can change)."""
    return pwd.getpwuid(os.getuid()).pw_dir


def marker_directory() -> str:
    return _TEST_ONLY_MARKER_DIR if _TEST_ONLY_MARKER_DIR is not None else os.path.join(real_home(), MARKER_DIR_NAME)


def _norm(path: str) -> str:
    """Comparable form of a path: links resolved, case folded (the default macOS volume is case-insensitive)."""
    return os.path.normcase(os.path.realpath(path)).casefold()


def check_marker_dir(marker_dir: str, others: list[str]) -> str:
    """An existing private directory owned by the caller that neither contains nor lies inside any other path the run uses."""
    if not os.path.isabs(marker_dir):
        raise GateError("the marker directory must be an absolute path")
    try:
        st = os.lstat(marker_dir)
    except OSError:
        raise GateError(f"the marker directory ({marker_dir}) must exist: the owner creates it with mode 0700") from None
    if not stat_mod.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat_mod.S_IMODE(st.st_mode) & 0o077:
        raise GateError("the marker directory must be a real directory owned by the caller, mode 0700 or stricter")
    real = os.path.realpath(marker_dir)
    mine = _norm(marker_dir)
    for bad in [*others, str(REPO)]:
        other = _norm(bad)
        if mine == other or mine.startswith(other + os.sep) or other.startswith(mine + os.sep):
            raise GateError("the marker directory must lie outside the run root, the output directory, the workspace, the evaluation home, the watched and bundle directories and the repository")
    return real


def marker_names(auth_sha256: str, followup: bool = False, pilot_arm: str | None = None) -> tuple[str, str]:
    """(the authorization's own marker, the global marker). The one follow-up cohort has its own global marker, so it never touches the consumed `single-cohort.used`.
    A Stage 1 pilot cohort has one global marker per arm, so at most one cohort runs per arm and neither legacy marker is read or changed."""
    if pilot_arm is not None:
        return f"authorization-{auth_sha256}.used", PILOT_MARKER.format(arm=pilot_arm)
    return f"authorization-{auth_sha256}.used", FOLLOWUP_GLOBAL_MARKER if followup else GLOBAL_MARKER


def pilot_arm_of(doc: dict) -> str | None:
    """The arm whose per-arm marker a cohort consumes: set only for the pilot profile."""
    return doc["arm"] if doc.get(LIMITS_PROFILE_KEY) == PILOT_STAGE1 else None


def require_first_cohort_consumed(marker_dir: str, followup_of: str) -> None:
    """A follow-up is allowed only after the first cohort was really consumed: both its global marker and the marker of the named authorization exist, the latter as a plain
    file that records that very digest. Anything else refuses (fail closed). Nothing is created or changed."""
    first_keyed, first_global = (os.path.join(marker_dir, n) for n in marker_names(followup_of))
    try:
        recorded = [json.loads(read_private_file(path, "the first cohort's marker", 4096).decode("utf-8")) for path in (first_keyed, first_global)]
    except (OSError, GateError, ValueError, RecursionError, UnicodeDecodeError):
        raise MarkerExists("NOT_RUN: the follow-up names a first cohort whose consumed markers are not both present: nothing to follow up") from None
    if not all(isinstance(r, dict) and r.get("authorization_sha256") == followup_of for r in recorded):
        raise MarkerExists("NOT_RUN: the first cohort's markers do not both record the authorization named by followup_of")


def _create_exclusive(path: str, payload: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def consume_markers(marker_dir: str, auth_sha256: str, when: str, followup_of: str | None = None, pilot_arm: str | None = None) -> None:
    """Create the authorization's marker and then the global one, each with O_EXCL, and make them durable before returning.

    Of any number of concurrent launches exactly one creates the global marker; a launch that loses removes only the authorization marker
    it had just created itself. An existing marker of either kind refuses the launch (MarkerExists). Removing a marker is an owner action.
    """
    if followup_of is not None:
        if followup_of == auth_sha256:
            raise MarkerExists("NOT_RUN: a follow-up cannot name itself")
        require_first_cohort_consumed(marker_dir, followup_of)
    keyed, global_name = (os.path.join(marker_dir, n) for n in marker_names(auth_sha256, followup_of is not None, pilot_arm))
    payload = {"authorization_sha256": auth_sha256, "created_at": when, "pid": os.getpid(),
               "note": "one-shot marker of the single approved real cohort; removing it is an owner decision"}
    if followup_of is not None:
        payload["followup_of"] = followup_of
        payload["note"] = "one-shot marker of the one authorized follow-up cohort; removing it is an owner decision"
    if pilot_arm is not None:
        payload["pilot_arm"] = pilot_arm
        payload["note"] = "one-shot marker of the Stage 1 pilot cohort of this arm; removing it is an owner decision"
    if pilot_arm is not None:
        # The per-arm marker comes first: a crash between the two files then leaves at most an orphan ARM marker (the arm stays spent until the owner removes it),
        # never an arm that can run twice.
        try:
            _create_exclusive(global_name, payload)
        except FileExistsError:
            raise MarkerExists(f"NOT_RUN: a Stage 1 pilot cohort of arm {pilot_arm} has already been started on this host (its marker exists)") from None
        try:
            _create_exclusive(keyed, payload)
        except FileExistsError:
            os.unlink(global_name)  # created by this launch a moment ago, nothing else refers to it
            raise MarkerExists("NOT_RUN: this authorization has already been consumed (its marker exists)") from None
        except BaseException:
            os.unlink(global_name)
            try:
                os.unlink(keyed)  # a partial keyed file this launch may have created before the failure
            except FileNotFoundError:
                pass
            raise
    else:
        try:
            _create_exclusive(keyed, payload)
        except FileExistsError:
            raise MarkerExists("NOT_RUN: this authorization has already been consumed (its marker exists)") from None
        try:
            _create_exclusive(global_name, payload)
        except FileExistsError:
            os.unlink(keyed)  # created by this launch a moment ago, nothing else refers to it
            raise MarkerExists("NOT_RUN: a real cohort has already been started on this host (the %s marker exists)" % ("follow-up" if followup_of is not None else "single-cohort")) from None
        except BaseException:
            os.unlink(keyed)
            raise
    dir_fd = os.open(marker_dir, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def preflight_markers(marker_dir: str, auth_sha256: str, followup_of: str | None = None, pilot_arm: str | None = None) -> None:
    """An early, advisory look so that an obvious refusal costs nothing; the exclusive creation later is what decides."""
    if followup_of is not None:
        if followup_of == auth_sha256:
            raise MarkerExists("NOT_RUN: a follow-up cannot name itself")
        require_first_cohort_consumed(marker_dir, followup_of)
    if any(os.path.lexists(os.path.join(marker_dir, n)) for n in marker_names(auth_sha256, followup_of is not None, pilot_arm)):
        raise MarkerExists("NOT_RUN: a one-shot marker already exists for this authorization or for the " + (f"Stage 1 pilot cohort of arm {pilot_arm}" if pilot_arm is not None else "single cohort"))


# -- adapters ----------------------------------------------------------------------------------------------------
def claude_factory(settings: "ada.PinnedSettings", auth: Authorization) -> tuple[tuple, tuple[str, str]]:
    """Two independent Claude Code adapters (each keeps its own usage state). The stub behaviors are not used by a real adapter."""
    return (ada.ClaudeCodeAgent(settings), ada.ClaudeCodeAgent(settings)), ("claude", "claude")


# Only claude_code is registered. Tests replace this entry with a stub-backed factory; nothing else can name an adapter.
ADAPTER_FACTORIES: dict[str, Callable] = {"claude_code": claude_factory}


def limit_kwargs(doc: dict) -> dict:
    """The optional second limit for the launcher: nothing for the approved single limit, the explicit stops for an approved Option B authorization."""
    profile = limits_profile_of(doc)
    if profile not in TWO_LIMIT_PROFILES:
        return {}
    out = {"primary_stop": doc["stop_threshold"], "backstop_definition": launcher.TokenDefinition(list(doc["backstop_components"])),
           "backstop_cap": doc["backstop_cap"], "backstop_stop": doc["backstop_stop_threshold"]}
    pct = LIMIT_SPECS[profile][1].get("max_stop_percent")
    if pct is not None:
        out["backstop_max_stop_percent"] = pct
    return out


def billing_kwargs(doc: dict) -> dict:
    """The launcher's API-mode settings: nothing for the subscription login."""
    if billing_mode_of(doc) != API:
        return {}
    out = {"api_key_file": doc["api_key_file"], "api_cost_cap_usd": API_SPEND_CAP_USD, "api_cost_stop_usd": API_SPEND_STOP_USD}
    if PRICE_TABLE_KEY in doc:
        out["price_table"] = {k: float(v) for k, v in doc[PRICE_TABLE_KEY]["usd_per_mtok"].items()}
    return out


# -- result file ---------------------------------------------------------------------------------------------------
API_RESULT_LIMITATIONS = [
    "Counts come from the agent's own stream. output_tokens in a stream message can be partial, and calls in flight when the agents are ended are never seen, so the recorded overshoot is probably understated.",
    "The stream-based aggregate has not been compared with the provider's own billing figure.",
    "The environment names and the instruction-file list given to the checklist are the launcher's own (launcher-built environment, launcher file scan against the owner's pinned list), not agent reports; login state files are not read. "
    "The API key is added to the two agent processes' environment at spawn only, so its name is not in the launcher-built names.",
    "Markers and checks detect and refuse; agents run as the same operating-system user as the launcher, and an agent with a shell tool can read its own environment, key included.",
    "The measured USD figure is the agent's own terminal result (`total_cost_usd`). A Claude result event arrives only when an agent ends normally: an agent ended by the harness (SIGKILL) sends none, so its spend is "
    "not measured by the harness. Without an owner price table the cost stop acts on completed agents only; with one it also acts on a labelled estimate. The token limits are the live stop; the Console workspace spend limit and the credit balance after the run are the real bound.",
    "The cost stop (4.25) is a derived 85% of the approved 5.00 cap, not a separately approved number.",
    "Every cost figure is labelled `measured` (a terminal result's total_cost_usd) or `estimate` (stream usage tokens x the owner-supplied price table, with its source and date); an estimate is "
    "never reported as measured, and with no price table a killed agent's spend is `not_computed`. The estimate uses the stream's usage, whose output_tokens can be partial, and "
    "applies one cache-creation rate to all cache writes, so it can differ from the provider's bill in either direction.",
    "A result event with no valid cost counts as unknown spend, which stops the other agent (fail closed) and is recorded; it is never counted as zero.",
    "The Console workspace spend limit and the credit balance before and after are the owner's attestations and typed figures: the harness cannot see either.",
    "A Claude agent ended by SIGKILL sends no result event, so the transcript's tokens are not_measured; the authoritative numbers are the stream-based ones in real-run-result.json.",
    "The launcher can be ended by SIGHUP, SIGTERM and SIGINT without leaving an agent running, and a supervisor process kills the agent groups if the launcher disappears; a launcher killed by SIGKILL while the supervisor is also killed cannot be handled.",
    "A failure before any usage (a key or CLI error) still consumes the one-shot markers; the result then says no_nonzero_usage_seen and only the owner may remove a marker.",
]


KEY_SHAPE_RE = re.compile(rb"sk-ant-[A-Za-z0-9_-]{20,}")
MAX_SCAN_ITEM_BYTES = 64 * 1024 * 1024


def scan_key_exposure(cohort, out_dir: str, key_file: str) -> dict:
    """After an API-billing run: did anything the run produced capture a key? Looks, in memory, for the shape of a Console key and for the exact key bytes (read again
    from the key file for this comparison only) in each agent's stream, every file of the run directory and the output directory (stderr logs, clones, ledger,
    transcript) and the full history of the origin and of each clone (pushed and local commits). Only counts are returned; no matched text, and no path, is ever kept or printed."""
    try:
        exact: bytes | None = launcher.read_api_key(key_file).encode("ascii")
    except (launcher.LauncherError, OSError):
        exact = None
    state = {"scanned": 0, "hits": 0, "unreadable": 0, "skipped_large": 0}

    def visit(data: bytes) -> None:
        state["scanned"] += 1
        if KEY_SHAPE_RE.search(data) or (exact is not None and exact in data):
            state["hits"] += 1

    for st in getattr(cohort, "states", []):
        visit(bytes(st.stream))
    run_dir = getattr(cohort, "run_dir", None)
    for root in [d for d in (run_dir, out_dir) if d]:
        if not os.path.isdir(root):
            state["unreadable"] += 1  # a directory the scan expected is missing: not covered
            continue
        def walk_failed(_exc: OSError) -> None:
            state["unreadable"] += 1
        for dirpath, dirs, files in os.walk(root, followlinks=False, onerror=walk_failed):
            dirs[:] = [d for d in dirs if d != ".git" and not d.endswith(".git")]  # object stores are compressed: the history is read through git below
            for name in files:
                path = os.path.join(dirpath, name)
                try:
                    st_ = os.lstat(path)
                    if name == RESULT_NAME or not stat_mod.S_ISREG(st_.st_mode):
                        continue
                    if st_.st_size > MAX_SCAN_ITEM_BYTES:
                        state["skipped_large"] += 1  # not scanned: counted, and unknown is treated as tainted
                        continue
                    visit(Path(path).read_bytes())
                except OSError:
                    state["unreadable"] += 1
    repos = [getattr(cohort, "origin", None), *[s.clone for s in getattr(cohort, "states", [])]]
    for repo in [r for r in repos if r]:
        if not os.path.isdir(repo):
            state["unreadable"] += 1  # an expected repository is missing: its history was not covered
            continue
        try:
            out = subprocess.run([cohort.git, *launcher.GIT_SAFE, "-C", repo, "log", "--all", "-p", "--no-ext-diff", "--no-textconv", "--format=%H%n%an%n%ae%n%B"],
                                 env=cohort.git_env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120, check=False)
            if out.returncode != 0:
                state["unreadable"] += 1
            if len(out.stdout) > MAX_SCAN_ITEM_BYTES:
                state["skipped_large"] += 1  # the tail of the history was not scanned
            visit(out.stdout[:MAX_SCAN_ITEM_BYTES])
        except (OSError, subprocess.SubprocessError):
            state["unreadable"] += 1
    return {"scanned": state["scanned"], "hits": state["hits"], "unreadable": state["unreadable"], "skipped_large": state["skipped_large"], "exact_key_compared": exact is not None}


def scan_tainted(scan: dict | None) -> bool:
    """Fail closed: a hit, a failed scan, an unreadable or skipped-large item, or a failed git history read all taint the result. Unknown is never clean."""
    return scan is None or scan["hits"] > 0 or scan["unreadable"] > 0 or scan["skipped_large"] > 0 or scan["exact_key_compared"] is not True


def _waiver_fields(ctx: dict) -> dict:
    return {"console_spend_limit_verified": False, "api_credit_balance_before_usd": None, WAIVER_RECORD_KEY: ctx["owner_waiver_record"], "spend_controls_notice": WAIVER_NOTICE}


def _api_billing_fields(cohort, ctx: dict) -> dict:
    """Result keys of an API-billing run (top level): the reported cost per agent and in total, the stop, the cap, the overshoot, and the operator-supplied balances."""
    nm = lambda v: v if v is not None else dict(col.NOT_MEASURED)  # noqa: E731
    states = getattr(cohort, "states", [])
    known = [s.cost_usd for s in states if s.cost_usd is not None]
    total = round(math.fsum(known), 8) if known else None
    unknown = bool(states) and any(cohort.result_seen(s) and s.cost_usd is None for s in states)
    at_stop = getattr(cohort, "stop_cost_usd", None)
    return {"billing_mode": API, "api_cost_usd": nm(total), "api_cost_stop_usd": API_SPEND_STOP_USD, "api_cost_cap_usd": API_SPEND_CAP_USD,
            "api_cost_complete": bool(states) and len(known) == len(states), "api_cost_unknown": unknown,
            "api_cost_at_stop_decision": nm(None if at_stop is None else round(at_stop, 8)),
            "api_cost_overshoot_usd": nm(None if total is None else round(max(0.0, total - API_SPEND_STOP_USD), 8)),
            "api_cost_cap_exceeded": None if total is None else total > API_SPEND_CAP_USD,
            "api_cost_per_agent": [{"agent_label": s.label, "cost_usd": nm(s.cost_usd)} for s in states],
            "api_credit_balance": {"before_usd": ctx["api_balance_before"], "after_usd": None, "source": "operator-supplied", "captured_by_harness": False},
            "api_spend_control": ctx["api_spend_control"], "console_spend_limit_attested": ctx["api_spend_control"] == SPEND_ATTESTED, "key_exposure_scan": ctx.get("key_exposure_scan"),
            "tainted": scan_tainted(ctx.get("key_exposure_scan")), "recordable": not scan_tainted(ctx.get("key_exposure_scan")),
            "cost_accounting": _cost_accounting(cohort, ctx)}


COST_BASIS_TEXT = {
    launcher.COST_MEASURED: "the agent's own terminal result event (total_cost_usd)",
    launcher.COST_ESTIMATE: "no valid cost from a terminal result event (the agent was ended before one, or it carried none): stream usage tokens x the owner-supplied price table (an estimate, never a measured cost)",
    launcher.COST_NOT_COMPUTED: "no result event and no price table (or an unmeasured usage component): the spend of this agent is not computed",
}


def _cost_accounting(cohort, ctx: dict) -> dict:
    """Every cost figure with its label: `measured` (a terminal result's total_cost_usd) or `estimate` (tokens x the owner's price table), never one presented as the other.
    The in-flight part is what accrued between the stop decision and the agents actually ending, kept apart from the totals up to the decision."""
    nm = lambda v: v if v is not None else dict(col.NOT_MEASURED)  # noqa: E731
    states = getattr(cohort, "states", [])
    parts = [cohort.agent_cost(s) for s in states]  # read without the lock, like _api_billing_fields: the agents have ended and `on_finish` may run on a path that holds it
    token_estimate_end = cohort.token_estimate_total()
    measured = [v for v, b in parts if b == launcher.COST_MEASURED]
    estimated = [v for v, b in parts if b == launcher.COST_ESTIMATE]
    known = [v for v, _ in parts if v is not None]
    if not known:
        basis = launcher.COST_NOT_COMPUTED
    elif len(known) < len(parts):
        basis = launcher.COST_PARTIAL  # some agent has no figure: the combined figure is the known part only
    elif not estimated:
        basis = launcher.COST_MEASURED
    else:
        basis = launcher.COST_ESTIMATE if not measured else "mixed"
    at_usd, at_basis = getattr(cohort, "stop_effective_cost", (None, launcher.COST_NOT_COMPUTED))
    at_est = getattr(cohort, "stop_token_estimate_usd", None)
    in_flight = None if token_estimate_end is None or at_est is None else round(max(0.0, token_estimate_end - at_est), 8)
    table = ctx.get("price_table")
    return {
        "per_agent": [{"agent_label": s.label, "usd": nm(v), "basis": b, "basis_detail": COST_BASIS_TEXT[b]} for s, (v, b) in zip(states, parts)],
        "measured_usd": nm(round(math.fsum(measured), 8) if measured else None),
        "estimated_usd": nm(round(math.fsum(estimated), 8) if estimated else None),
        "combined_usd": nm(round(math.fsum(known), 8) if known else None), "combined_basis": basis, "combined_complete": bool(states) and len(known) == len(states),
        "at_stop_decision": {"usd": nm(None if at_usd is None else round(at_usd, 8)), "basis": at_basis},
        "in_flight_after_stop_decision": {"estimated_usd": nm(in_flight), "basis": launcher.COST_ESTIMATE if in_flight is not None else launcher.COST_NOT_COMPUTED},
        "price_table": table if table is not None else "not_supplied",
        "usd_stop_is_best_effort": True,
    }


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
    two_limits = cfg.backstop_definition is not None
    api = ctx.get("billing_mode") == API
    threshold = cfg.primary_stop if two_limits else APPROVED["stop_threshold"]
    stop_total = getattr(cohort, "stop_total", None)
    doc = {
        "schema": "are.real-run-result/1",
        "status": "completed" if exc is None and result is not None else "aborted",
        # No usage event, or only zero figures (this is what the harness saw, not proof that nothing was charged) (a logged-out start reports one zero-usage message). The markers are consumed all the same;
        # only the owner may remove them.
        "no_nonzero_usage_seen": not all_calls or all(all(v == 0 for v in c.values()) for c in all_calls),
        "authorization_sha256": ctx["authorization_sha256"], "cohort_id": getattr(cohort, "cohort_id", None),
        "adapter": APPROVED["adapter"], "model": ctx["model"], "effort": ctx["effort"], "cli_version": ctx["cli_version"], "cli_version_line": ctx["cli_version_line"],
        "arm": cfg.arm, "case_id": cfg.case_id, "task_family": ctx["task_family"], "host": ctx["host"],
        "provenance": {"environment_names": "launcher_built_and_asserted", "instruction_files": "launcher_scan_against_pinned_list",
                       "login_type": "attested_in_authorization" if not api else "not_applicable_api_mode", "bundle_and_workspace": "rehashed_at_launch"},
        "started_at": ctx.get("started_at"), "ended_at": col.utc_text(end),
        "duration_seconds": round((end - ctx["start_dt"]).total_seconds(), 3) if ctx.get("start_dt") else None,
        "token_definition": sorted(cfg.token_definition.components), "token_cap": cfg.token_cap, "stop_threshold_tokens": threshold,
        "final_aggregate_tokens": final if final is not None else dict(col.NOT_MEASURED),
        "overshoot_tokens": max(0, final - threshold) if final is not None else dict(col.NOT_MEASURED),
        "overshoot_probably_understated": True,
        "token_cap_exceeded": (final > cfg.token_cap) if final is not None else None,  # the 50,000 cap itself, not only the 42,500 stop threshold
        "aggregate_at_stop_decision": stop_total if stop_total is not None else dict(col.NOT_MEASURED),
        "stop_reason": getattr(cohort, "stop_reason", None),
        "totals_by_component": _component_totals(all_calls) if all_calls else {n: dict(col.NOT_MEASURED) for n in ada.COMPONENTS},
        "per_agent": [{"agent_label": s.label, "usage_calls": len(s.calls), "totals_by_component": _component_totals(list(s.calls.values())) if s.calls else
                       {n: dict(col.NOT_MEASURED) for n in ada.COMPONENTS}, "usage_confirmed_by_terminal_result": not cohort.usage_unconfirmed(s),
                       "exit_code": s.proc.returncode if s.proc is not None else None, "stopped_by_harness": s.killed_by_harness} for s in states],
        "weekly_usage": {"before_percent": ctx["usage_before"], "after_percent": None, "source": "operator-supplied", "captured_by_harness": False,
                         "limitations": LIMITATIONS},
        "limitations": list(RESULT_LIMITATIONS),
    }
    if api:  # API billing: the weekly subscription percentage does not exist; the reported cost and the operator's credit balances take its place
        del doc["weekly_usage"]
        doc["limitations"] = list(API_RESULT_LIMITATIONS)
        doc.update(_api_billing_fields(cohort, ctx))
        if ctx["api_spend_control"] == SPEND_WAIVED:
            doc.update(_waiver_fields(ctx))
            doc["limitations"].append("The owner waived confirmation of the Console credit balance, the workspace spend limit and auto-reload and accepted the billing uncertainty: the USD 5 target and the USD 4.25 stop are best-effort software controls, not a provider-enforced cap, and nothing about them was verified.")
    if two_limits:  # Option B only: the single-limit result keeps exactly its existing keys. The existing aggregate fields above describe the PRIMARY limit.
        backstop_final = cfg.backstop_definition.total(all_calls) if all_calls else None
        stop_backstop = getattr(cohort, "stop_backstop_total", None)
        nm = lambda v: v if v is not None else dict(col.NOT_MEASURED)  # noqa: E731
        doc["limits_profile"] = ctx.get("limits_profile", OPTION_B)
        if ctx.get("followup_of") is not None:
            doc["followup_of"] = ctx["followup_of"]
        in_flight = lambda end, at: max(0, end - at) if end is not None and at is not None else dict(col.NOT_MEASURED)  # noqa: E731
        doc["limits"] = {
            "primary": {"components": sorted(cfg.token_definition.components), "token_cap": cfg.token_cap, "stop_threshold_tokens": cfg.primary_stop,
                        "final_aggregate_tokens": nm(final), "aggregate_at_stop_decision": nm(stop_total),
                        "overshoot_tokens": max(0, final - cfg.primary_stop) if final is not None else dict(col.NOT_MEASURED),
                        "token_cap_exceeded": (final > cfg.token_cap) if final is not None else None,
                        "in_flight_tokens_after_stop_decision": in_flight(final, stop_total)},
            "backstop": {"components": sorted(cfg.backstop_definition.components), "token_cap": cfg.backstop_cap, "stop_threshold_tokens": cfg.backstop_stop,
                         "final_aggregate_tokens": nm(backstop_final), "aggregate_at_stop_decision": nm(stop_backstop),
                         "overshoot_tokens": max(0, backstop_final - cfg.backstop_stop) if backstop_final is not None else dict(col.NOT_MEASURED),
                         "token_cap_exceeded": (backstop_final > cfg.backstop_cap) if backstop_final is not None else None,
                         "in_flight_tokens_after_stop_decision": in_flight(backstop_final, stop_backstop)}}
        doc["stopped_by_limits"] = list(getattr(cohort, "stop_limits", [])) if getattr(cohort, "stop_reason", None) == "token_threshold" else []
    doc["init_mismatch"] = getattr(cohort, "init_mismatch", None)
    doc["cause"] = "launcher_signal" if getattr(cohort, "signal_cause", None) else None
    doc["signal"] = getattr(cohort, "signal_cause", None)
    doc["start_scan_ran"] = ctx.get("scans_run", 0) >= 1
    doc["end_scan_ran"] = bool(getattr(cohort, "end_scan_ran", False))  # false: config_violations describes the start scan only, an empty list does not mean the end was checked
    doc["config_violations"] = [{"kind": k, "scope": sc, "path": pth} for k, sc, pth in ctx.get("config_violation_details", [])]
    doc["login_check"] = ctx.get("login")
    if result is not None:
        doc["harness_result"] = {"result": result["result"], "reasons": result["reasons"]}
    if exc is not None:
        doc["abort"] = {"kind": type(exc).__name__, "reason": str(exc)[:300] if isinstance(exc, launcher.LauncherError) else None}
    return doc


# -- the gated run --------------------------------------------------------------------------------------------------
@dataclasses.dataclass
class Prepared:
    cfg: "launcher.CohortConfig"
    ctx: dict
    auth: Authorization
    config: dict
    out_dir: str
    plugins: list
    login: dict | None = None


def prepare(authorization_path: str, authorization_sha256: str, config: dict, canary_file: str, out_dir: str, *,
            usage_before: float | None = None, probes: Probes | None = None) -> Prepared:
    """Every check the gate makes and the cohort configuration it would run, with no side effect: nothing is created, no marker is written,
    no agent starts. `run_real` and `preflight` both go through it."""
    probes = probes or Probes()
    if sys.version_info[:2] < MIN_PYTHON:
        raise GateError("NOT_RUN: this gate needs Python %d.%d or newer (this is %d.%d)" % (*MIN_PYTHON, *sys.version_info[:2]))
    auth = load_authorization(authorization_path, authorization_sha256)
    # Hash and spawn ONE resolved path: a link swapped between the check and the launch cannot change what runs.
    resolved = os.path.realpath(auth.settings.cli_path)
    auth = dataclasses.replace(auth, settings=dataclasses.replace(auth.settings, cli_path=resolved))
    settings, doc = auth.settings, auth.doc
    environ = os.environ if probes.environ is None else probes.environ
    billing = billing_mode_of(doc)
    verify_environment(environ, billing)
    if billing == API:
        if usage_before is not None:
            raise GateError("the weekly usage percentage does not apply to API billing: the credit balance is in the authorization")
    elif isinstance(usage_before, bool) or not isinstance(usage_before, (int, float)) or not math.isfinite(usage_before) or not 0 <= usage_before <= 100:
        raise GateError("the weekly usage percentage before the run is required: a number from 0 to 100, typed by the operator")
    for key in ("workspace_dir", "run_root", "eval_home", "bundle_dir"):
        if not (isinstance(config.get(key), str) and os.path.isabs(config[key])):
            raise GateError(f"the configuration needs {key} as an absolute path")
    watch = config.get("watch_dirs")
    if not (isinstance(watch, list) and watch and all(isinstance(d, str) and os.path.isdir(d) for d in watch)):
        # Without a watched directory there is no file-access evidence, the checklist could only answer unverifiable, and the one approved run would be spent.
        raise GateError("NOT_RUN: the configuration needs watch_dirs: existing directories that must stay untouched (the file-access evidence)")
    check_private(canary_file, "the canary file")
    marker_real = check_marker_dir(marker_directory(), [config["run_root"], out_dir, config["workspace_dir"], config["eval_home"], config["bundle_dir"], *watch])
    followup_of = doc.get(FOLLOWUP_KEY)
    preflight_markers(marker_real, auth.sha256, followup_of, pilot_arm_of(doc))
    host = verify_host(auth, probes)
    line = verify_pins(auth, probes, config["eval_home"])
    verify_trees(auth, config)
    verify_billing_mode(auth, config)
    key_file_others = [config["run_root"], out_dir, config["workspace_dir"], config["eval_home"], config["bundle_dir"], *watch, marker_real]
    if billing == API:
        check_api_key_file(doc["api_key_file"], key_file_others)  # metadata only; no `auth status`: there is no login to check and none may be the fallback
        login = None
    else:
        login = probes.auth_status(settings, config["eval_home"])  # always: a logged-out start spends the one-shot markers for nothing
        if not isinstance(login, dict) or login.get("loggedIn") is not True or login.get("apiProvider") != "firstParty":
            raise GateError("NOT_RUN: `auth status` does not report a logged-in first-party session under the evaluation home (owner action: log in there)")
        if login.get("authMethod") != doc["observed_auth_method"]:
            raise GateError("NOT_RUN: the login method `auth status` reports differs from the authorized observed_auth_method (the account may be on an API key or another billing path)")
        login = {"auth_method": login["authMethod"], "api_provider": login["apiProvider"], "logged_in": True}
    factory = ADAPTER_FACTORIES.get(doc["adapter"])
    if factory is None:
        raise GateError("NOT_RUN: no adapter is registered for this authorization")
    adapters, behaviors = factory(settings, auth)
    for ad in adapters:
        if ad.host_family != "claude_code" or ad.evidence_class != "real_agent_run":
            raise GateError("NOT_RUN: the adapter is not a real Claude Code adapter")
    plugins = plugin_dirs_of(settings)
    ctx = {"authorization_sha256": auth.sha256, "model": settings.model, "effort": settings.effort, "cli_version": settings.cli_version, "cli_version_line": line[:200],
           "task_family": doc["task_family"], "host": host, "usage_before": usage_before, "consumed": False, "result_write_failed": False,
           "limits_profile": limits_profile_of(doc), "followup_of": doc.get(FOLLOWUP_KEY), "price_table": doc.get(PRICE_TABLE_KEY)}
    if billing == API:
        ctx.update(billing_mode=API, api_balance_before=doc.get("api_credit_balance_before_usd"), api_spend_control=doc[SPEND_CONTROL_KEY],
                   owner_waiver_record=doc.get(WAIVER_RECORD_KEY))
        if doc[SPEND_CONTROL_KEY] == SPEND_WAIVED:
            sys.stderr.write("real_run: " + WAIVER_NOTICE + "\n")
            sys.stderr.flush()
    now = lambda: launcher.dt.datetime.now(launcher.dt.timezone.utc)  # noqa: E731

    def violations(cohort) -> list[str]:
        clones = [s.clone for s in cohort.states]
        ctx["scans_run"] = ctx.get("scans_run", 0) + 1  # the first call is the start scan (before_start), the second the end scan (the launcher's input provenance)
        details = config_violation_details(scan_config_files(config["eval_home"], clones, plugins), doc["expected_config_files"], len(clones))
        ctx["config_violation_details"] = details
        return sorted({violation_ident(*d) for d in details})

    pinned_tools = set(settings.tools) | {STRUCTURED_OUTPUT_TOOL}
    pinned_skills, pinned_plugins = set(doc["skills"]), set(doc["plugins"])
    pinned_agents, pinned_commands = set(doc["agents"]), set(doc["slash_commands"])
    pinned_mode = settings.permission_mode or "default"
    allowed_roots = [os.path.realpath(config["eval_home"]), os.path.realpath(config["run_root"])]

    def init_check(st, found: dict) -> list[str]:
        """Names of the init-event fields that differ from the pins. A missing or malformed field counts as a difference; the permission mode, the cwd and the
        apiKeySource are REQUIRED. The agents, slash commands, output style, extra directories and memory paths are compared when the event reports them."""
        def names(key):
            v = found.get(key)
            return set(v) if isinstance(v, (list, tuple, set)) and all(isinstance(x, str) for x in v) else None
        bad = []
        if found.get("model_id") != settings.model:
            bad.append("model")
        if names("tools") != pinned_tools:
            bad.append("tools")
        if names("skills") != pinned_skills:
            bad.append("skills")
        if names("mcp_servers") != set():
            bad.append("mcp_servers")
        if names("plugins") != pinned_plugins:
            bad.append("plugins")
        if found.get("permission_mode") != pinned_mode:
            bad.append("permission_mode")
        if not (isinstance(found.get("cwd"), str) and os.path.realpath(found["cwd"]) == os.path.realpath(st.clone)):
            bad.append("cwd")
        source = found.get("api_key_source")
        if (source is not None) if doc["api_key_source"] == NOT_REPORTED else source != doc["api_key_source"]:
            bad.append("api_key_source")
        for key, pinned in (("agents", pinned_agents), ("slash_commands", pinned_commands)):
            if key in found and names(key) != pinned:
                bad.append(key)
        if "output_style" in found and found["output_style"] != "default":
            bad.append("output_style")
        if "additional_directories" in found and found["additional_directories"] != []:
            bad.append("additional_directories")
        if "memory_paths" in found:
            paths = found["memory_paths"]
            roots = [os.path.realpath(st.clone), *allowed_roots]
            if not (isinstance(paths, list) and all(isinstance(x, str) and any(os.path.realpath(x) == r or os.path.realpath(x).startswith(r + os.sep) for r in roots) for x in paths)):
                bad.append("memory_paths")
        return bad

    def before_start(cohort) -> None:
        # Hash again at spawn time: what was checked at preparation is what is about to run (the CLI file, the workspace and the bundle).
        try:
            if not hmac.compare_digest(probes.cli_sha256(settings.cli_path), doc["cli_sha256"]):
                raise GateError("NOT_RUN: the CLI binary changed between the checks and the launch")
        except OSError:
            raise GateError("NOT_RUN: the CLI binary cannot be read at launch") from None
        verify_trees(auth, config)
        verify_agent_environment(cohort.states)  # assertion at launch, on the environments the launcher actually built
        if billing == API:
            check_api_key_file(doc["api_key_file"], key_file_others)  # again at launch, before the markers are spent
        bad = violations(cohort)
        if bad:
            raise GateError("NOT_RUN: instruction or settings files differ from the owner's pinned list: " + render_details(ctx["config_violation_details"]))
        consume_markers(marker_real, auth.sha256, col.utc_text(now()), followup_of, pilot_arm_of(doc))  # durable before the first agent exists
        ctx["consumed"] = True
        ctx["start_dt"] = cohort.cfg.utc_now()

    def on_finish(cohort, result, exc) -> None:
        if not ctx["consumed"]:
            return  # a launch that did not consume the markers never writes a result: it must not be able to overwrite another launch's
        ctx["started_at"] = getattr(cohort, "started_at", None)
        if billing == API:
            try:
                ctx["key_exposure_scan"] = scan_key_exposure(cohort, out_dir, doc["api_key_file"])
            except Exception:  # noqa: BLE001 - a failed scan is recorded as not done and the result is tainted and not recordable, never clean
                ctx["key_exposure_scan"] = None
            scan = ctx["key_exposure_scan"]
            if scan is not None and scan["hits"]:
                sys.stderr.write("real_run: KEY EXPOSURE: the API key, or something shaped like one, was found in %d place(s) the run produced; the result is tainted. Rotate the key now.\n" % scan["hits"])
                sys.stderr.flush()
            elif scan_tainted(scan):
                sys.stderr.write("real_run: the key exposure scan could not run or could not cover everything; the result is tainted and not recordable. Rotate the key.\n")
                sys.stderr.flush()
        data = col.encode(build_result(cohort, ctx, result, exc))
        try:
            launcher.write_atomic(Path(out_dir) / RESULT_NAME, data)
        except OSError:
            ctx["result_write_failed"] = True  # the cohort was spent: the owner must not lose its numbers
            sys.stderr.write("real_run: the result file could not be written; the full result follows\n" + data.decode("utf-8") + "\n")
            sys.stderr.flush()

    observed = host["observed"]
    cfg = launcher.CohortConfig(
        case_id=doc["case_id"], arm=doc["arm"], adapters=adapters, behaviors=behaviors, workspace_dir=config["workspace_dir"], run_root=config["run_root"],
        out_dir=out_dir, eval_home=config["eval_home"], token_definition=launcher.TokenDefinition(list(doc["token_components"])), token_cap=doc["token_cap"], **limit_kwargs(doc), **billing_kwargs(doc),
        wall_cap_s=float(doc["wall_cap_s"]), checklist=launcher.subprocess_checklist(str(HERE / "checklist_2.py")),
        pinned_config={"model_id": launcher.utc_ident(settings.model), "tools": sorted(set(settings.tools) | {STRUCTURED_OUTPUT_TOOL}), "skills": list(doc["skills"])},
        toolchain_roots=list(doc["toolchain_roots"]), accept_partial_access_log=doc["accept_partial_access_log"], canary_file=canary_file,
        toolchain_path=doc["toolchain_path"], watch_dirs=list(watch), extra_env=dict(FIXED_AGENT_ENV),
        host_machine_class=launcher.utc_ident(f"{observed['arch']}-{observed['os_name']}".lower()), real_run_authorization=auth.sha256,
        before_start=before_start, on_finish=on_finish, init_check=init_check, stop_signal=signal.SIGKILL, real_run_gate=launcher.REAL_RUN_GATE,
        observed_env_from_launcher=True, instruction_files_check=violations, parent_watchdog=True)
    ctx["login"] = login
    prepared = Prepared(cfg, ctx, auth, config, out_dir, plugins, login)
    prepared.violations = violations  # type: ignore[attr-defined]
    return prepared


def run_real(authorization_path: str, authorization_sha256: str, config: dict, canary_file: str, out_dir: str, *,
             usage_before: float | None = None, probes: Probes | None = None) -> dict:
    prep = prepare(authorization_path, authorization_sha256, config, canary_file, out_dir, usage_before=usage_before, probes=probes)
    launcher.Cohort(prep.cfg).check()  # the launcher's own refusals come BEFORE the output directory exists, so a refusal leaves nothing to clean up
    try:
        os.mkdir(out_dir, 0o700)  # exclusive: of two launches naming one output directory only one gets it, so neither can overwrite the other's files
    except FileExistsError:
        raise GateError("NOT_RUN: the output directory must not exist yet (the gate creates it)") from None
    except OSError:
        raise GateError("NOT_RUN: the output directory cannot be created (its parent must exist)") from None
    out = launcher.run_cohort(prep.cfg)
    if prep.ctx["result_write_failed"]:
        raise GateError("the cohort ran but real-run-result.json could not be written; the full result was printed to stderr: save it now")
    return out


def preflight(authorization_path: str, authorization_sha256: str, config: dict, canary_file: str, out_dir: str, *,
              usage_before: float | None = None, probes: Probes | None = None) -> dict:
    """All the gate's checks, without consuming a marker, creating anything or starting an agent: the operator can validate everything before spending the one shot."""
    prep = prepare(authorization_path, authorization_sha256, config, canary_file, out_dir, usage_before=usage_before, probes=probes)
    if os.path.lexists(out_dir):
        raise GateError("NOT_RUN: the output directory must not exist yet (the gate creates it)")
    parent = os.path.dirname(os.path.abspath(out_dir))
    if not (os.path.isdir(parent) and os.access(parent, os.W_OK | os.X_OK)):
        raise GateError("NOT_RUN: the parent of the output directory must exist and be writable (the gate creates only the directory itself)")
    launcher.Cohort(prep.cfg).check()  # the launcher's own refusals (run root, evaluation home, login marker, workspace links, canary)
    probe_clone = os.path.join(config["run_root"], "cohort-preflight", "agents", "label", "clone")
    found = scan_config_files(config["eval_home"], [config["workspace_dir"]] * 2, prep.plugins, ancestors_of=[probe_clone])  # the workspace stands in for the clones
    bad = config_violations(found, prep.auth.doc["expected_config_files"], 2)
    if bad:
        raise GateError("NOT_RUN: instruction or settings files differ from the owner's pinned list: " + ", ".join(bad)[:300])
    waived = prep.ctx.get("api_spend_control") == SPEND_WAIVED
    return {**({"spend_controls_notice": WAIVER_NOTICE} if waived else {}),
            "preflight": "ok", "authorization_sha256": prep.auth.sha256, "markers_consumed": False, "login_status": prep.login,
            "note": "every gate check passed; no marker was written and no agent started. The CLI itself WAS run (`--version` and `auth status --json`, no model call) "
                    "under the evaluation home, which can create runtime state files there; the instruction scan ignores those."}


def _locked_result_update(result_path: str, mutate: Callable[[dict], None], section: str = "weekly_usage") -> None:
    path = Path(result_path)
    lock = os.open(str(path.with_name(f".{path.name}.lock")), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)  # two writers cannot both see an empty slot
        try:
            doc = json.loads(read_private_file(str(path), "the result file", 4 * 1024 * 1024).decode("utf-8"), object_pairs_hook=_no_duplicates)
        except (ValueError, RecursionError, UnicodeDecodeError):
            raise GateError("the result file is not valid JSON without duplicate keys") from None
        if not (isinstance(doc, dict) and doc.get("schema") == "are.real-run-result/1" and isinstance(doc.get(section), dict)):
            raise GateError("not a real-run result file")
        mutate(doc)
        launcher.write_atomic(path, col.encode(doc))
    finally:
        os.close(lock)


def _percent(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 100


def record_usage(result_path: str, before: float | None, after: float | None) -> None:
    """Fill the operator-supplied weekly usage percentages of a finished result. Write-once under a lock: a value already recorded is never replaced."""
    for v in (before, after):
        if v is not None and not _percent(v):
            raise GateError("a weekly usage percentage is a number from 0 to 100")

    def mutate(doc: dict) -> None:
        usage = doc["weekly_usage"]
        for key, value in (("before_percent", before), ("after_percent", after)):
            if value is None:
                continue
            if usage.get(key) is not None:
                raise GateError(f"{key} is already recorded and is never overwritten (a typo is corrected with correct-usage)")
            usage[key] = value
    _locked_result_update(result_path, mutate)


def record_api_balance(result_path: str, after: float | None = None) -> None:
    """Fill the operator-supplied credit balance after an API-billing run. Write-once under a lock: a value already recorded is never replaced."""
    if after is not None and (isinstance(after, bool) or not isinstance(after, (int, float)) or not math.isfinite(after) or not 0 <= after <= 1_000_000):
        raise GateError("the credit balance after the run is a number of US dollars")

    def mutate(doc: dict) -> None:
        if doc.get("recordable") is not True or doc.get("tainted") is not False:  # a tainted result, or one with no scan verdict, is never completed
            raise GateError("this result is tainted or has no clean key exposure verdict: the balance is not recorded; rotate the key and see the owner")
        balance = doc["api_credit_balance"]
        if after is None:  # optional only under an owner waiver, where no balance was ever confirmed; the result keeps its null
            if doc.get("api_spend_control") != SPEND_WAIVED:
                raise GateError("the credit balance after the run is required (--after-usd) unless the owner waived the spend confirmation")
            return
        if balance.get("after_usd") is not None:
            raise GateError("after_usd is already recorded and is never overwritten")
        balance["after_usd"] = after
    _locked_result_update(result_path, mutate, "api_credit_balance")


def correct_usage(result_path: str, which: str, value: float, reason: str) -> None:
    """Replace a recorded weekly usage percentage while keeping the original: the previous value, the new one and the reason are appended to `corrections`."""
    if which not in ("before", "after") or not _percent(value):
        raise GateError("which is before or after, and the value a number from 0 to 100")
    if not (isinstance(reason, str) and reason.strip() and len(reason) <= 300 and reason.isprintable()):
        raise GateError("a printable reason of at most 300 characters is required")

    def mutate(doc: dict) -> None:
        usage = doc["weekly_usage"]
        key = f"{which}_percent"
        if usage.get(key) is None:
            raise GateError(f"{key} is not recorded yet: use record-usage")
        corrections = usage.setdefault("corrections", [])
        if not isinstance(corrections, list) or len(corrections) >= 20:
            raise GateError("the corrections list is full or malformed")
        corrections.append({"field": key, "previous": usage[key], "new": value, "reason": reason, "at": col.utc_text(launcher.dt.datetime.now(launcher.dt.timezone.utc))})
        usage[key] = value
    _locked_result_update(result_path, mutate)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Gate for the single approved real Claude Code cohort.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, helptext in (("run", "start the one approved cohort"), ("preflight", "run every gate check without consuming a marker or starting an agent")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("--authorization", required=True, help="the operator-supplied authorization file (never committed)")
        sp.add_argument("--authorization-sha256", required=True, help="the SHA-256 the operator expects of that file")
        sp.add_argument("--config", required=True, help="JSON with workspace_dir, run_root, eval_home, bundle_dir and watch_dirs")
        sp.add_argument("--canary-file", required=True, help="a 0600 file holding the canary (a path, never the value)")
        sp.add_argument("--out-dir", required=True, help="must not exist yet; the gate creates it")
        sp.add_argument("--usage-before", type=float, default=None, help="weekly usage percentage before the run, typed by the operator (subscription login: required)")
        sp.add_argument("--api-billing", action="store_true", help="API billing mode: given instead of --usage-before; the authorization must name billing_mode api (a mismatch is refused)")
    rec = sub.add_parser("record-usage", help="write the operator's weekly usage percentage after the run into the result (write-once)")
    rec.add_argument("--result", required=True)
    rec.add_argument("--after", type=float, required=True)
    rab = sub.add_parser("record-api-balance", help="write the operator's API credit balance after the run into the result (API mode, write-once)")
    rab.add_argument("--result", required=True)
    rab.add_argument("--after-usd", type=float, default=None, help="credit balance after the run; optional only when the result records an owner waiver")
    cor = sub.add_parser("correct-usage", help="correct a mistyped weekly usage percentage: the original is kept in a corrections list, with a reason")
    cor.add_argument("--result", required=True)
    cor.add_argument("--which", required=True, choices=("before", "after"))
    cor.add_argument("--value", type=float, required=True)
    cor.add_argument("--reason", required=True)
    scn = sub.add_parser("scan", help="print the expected_config_files that would pin the current tree (no model call; nothing is written)")
    scn.add_argument("--print-pins", action="store_true", required=True)
    scn.add_argument("--config", required=True)
    scn.add_argument("--plugin-dir", action="append", default=[], help="a --plugin-dir the pinned settings pass (repeatable)")
    th = sub.add_parser("tree-hash", help="print the scorer's tree hash of a directory (for bundle_sha256 and workspace_tree_sha256)")
    th.add_argument("--dir", required=True)
    args = ap.parse_args(argv)
    if args.cmd in ("run", "preflight") and args.api_billing == (args.usage_before is not None):
        ap.error("exactly one of --usage-before (subscription login) and --api-billing (API billing mode) is required")  # exit status 2, as for any missing required argument
    try:
        if args.cmd == "record-usage":
            record_usage(args.result, None, args.after)
            return 0
        if args.cmd == "record-api-balance":
            record_api_balance(args.result, args.after_usd)
            return 0
        if args.cmd == "correct-usage":
            correct_usage(args.result, args.which, args.value, args.reason)
            return 0
        if args.cmd == "scan":
            cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
            print(json.dumps(print_pins(cfg["eval_home"], cfg["workspace_dir"], cfg["run_root"], list(args.plugin_dir)), indent=2))
            return 0
        if args.cmd == "tree-hash":
            if not os.path.isdir(args.dir) or os.path.islink(args.dir):
                raise GateError("the directory to hash must be an existing real directory")
            print(score.tree_hash(Path(args.dir)))
            return 0
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        if args.cmd == "preflight":
            print(json.dumps(preflight(args.authorization, args.authorization_sha256, config, args.canary_file, args.out_dir, usage_before=args.usage_before), indent=2))
            return 0
        out = run_real(args.authorization, args.authorization_sha256, config, args.canary_file, args.out_dir, usage_before=args.usage_before)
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
