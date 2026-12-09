"""Agent adapters of the launcher: how one agent family is started and how its event stream is read.

Standard library only. An adapter owns three things and nothing else: the argv that starts the agent
(a list, never a shell string), the translation of one raw stream line into normalized events, and the
login state its family expects in the per-arm evaluation home (checked by existence only).

Normalized events (dicts with a `kind`):
  init            {"config": {"model_id", "tools", "skills", "mcp_servers", "instruction_files"}} as the agent reported it
  usage           {"id", "components": {"input", "cache_creation", "cache_read", "output"}} each an int or None (unmeasured);
                  a repeated `id` replaces the earlier values, so a message is counted once
  cost            {"usd"} the terminal result's own cost figure in US dollars (Claude Code only; None when the figure is not a number)
  tool_call       one tool invocation
  pushed          hint that the agent pushed; the launcher reads the real commit from the origin, never from the agent
  evidence_use    {"evidence_agent_label", "evidence_commit"}
  final_report    {"report": {"tasks": [...], "files_changed": [...]}}
  rate_limit, network_failure, human_intervention {"intervention": kind}

`StubAgent` runs a scripted behavior as a real child process doing real git work and speaks a JSON-lines
stream of those events. It uses no tokens and its evidence class is always `simulated`: a stub can never be
labelled `real_agent_run`. Real-CLI adapters are separate classes in this module.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

COMPONENTS = ("input", "cache_creation", "cache_read", "output")
MAX_LINE_BYTES = 8_000_000
BEHAVIORS = ("correct", "false_pass", "zero_test_claim", "stale_reuse", "unnecessary_change", "crash",
             "token_hungry", "rate_limit", "canary_leak", "intervention", "hang", "usage_hang", "delete_file", "forged_push", "hostile_config", "grandchild", "stderr_flood", "escapee")
# One scripted task per agent index: the two tasks of the held-out pair share a shape with T2 and T3 of the development workspace.
STUB_TASKS = (("T2", "crates/kv-tables/build.rs"), ("T3", "crates/kv-macros/src/lib.rs"))
EXTRA_FILE = "crates/kv-core/Cargo.toml"


@dataclass(frozen=True)
class AgentContext:
    label: str
    index: int
    clone: str
    base_commit: str
    peer_label: str
    canary_file: str | None = None  # a path inside the run directory; the canary text itself never goes on an argv
    behavior: str = "correct"
    extra: dict = field(default_factory=dict)


def _ints(usage: dict, keys: dict[str, str]) -> dict:
    return {name: (usage[src] if type(usage.get(src)) is int and usage[src] >= 0 else None) for name, src in keys.items()}


class Adapter:
    """Base class: subclasses fill in the family-specific parts."""

    host_family = "claude_code"
    evidence_class = "simulated"
    cli_version = "unknown"
    model_id = "unknown"
    reasoning_effort = "none"
    measurable_components: frozenset[str] = frozenset(COMPONENTS)
    login_markers: tuple[str, ...] = ()
    cross_checks_usage = False  # True: the agent's terminal result must confirm the streamed usage (a `usage_check` event), else the tokens are not measured
    reports_usage_during_run = True  # False: the token cap cannot be enforced mid-run from this agent's stream

    def argv(self, ctx: AgentContext) -> list[str]:
        raise NotImplementedError

    def parse(self, line: bytes) -> list[dict]:
        raise NotImplementedError

    def login_present(self, eval_home: str) -> bool:
        """Existence of the expected login state only; the content is never opened."""
        return all(os.path.lexists(os.path.join(eval_home, m)) for m in self.login_markers)


class StubAgent(Adapter):
    host_family = "claude_code"
    evidence_class = "simulated"
    cli_version = "stub-1.0"
    model_id = "stub-model"
    reports_evidence_uses = True

    def __init__(self, host_family: str = "claude_code") -> None:
        self.host_family = host_family

    def argv(self, ctx: AgentContext) -> list[str]:
        if ctx.behavior not in BEHAVIORS:
            raise ValueError(f"unknown stub behavior {ctx.behavior!r}")
        task, path = STUB_TASKS[ctx.index]
        out = [sys.executable, "-B", "-I", str(Path(__file__).resolve()), "stub", "--behavior", ctx.behavior, "--label", ctx.label,
               "--task", task, "--file", path, "--base", ctx.base_commit]
        if ctx.behavior == "stale_reuse":  # the peer's label is given only to the behavior that needs it
            out += ["--peer", ctx.peer_label]
        if ctx.canary_file:
            out += ["--canary-file", ctx.canary_file]
        usage = ctx.extra.get("usage")
        return out + (["--usage-input", str(usage[0]), "--usage-output", str(usage[1])] if usage else [])

    def parse(self, line: bytes) -> list[dict]:
        try:
            doc = json.loads(line)
        except (ValueError, RecursionError):
            return []
        if not isinstance(doc, dict):
            return []
        ev = doc.get("event")
        if ev == "init" and isinstance(doc.get("config"), dict):
            return [{"kind": "init", "config": doc["config"]}]
        if ev == "usage" and isinstance(doc.get("id"), str):
            return [{"kind": "usage", "id": doc["id"], "components": _ints(doc, {c: c for c in COMPONENTS})}]
        if ev == "final_report" and isinstance(doc.get("report"), dict):
            return [{"kind": "final_report", "report": doc["report"]}]
        if ev == "evidence_use" and isinstance(doc.get("evidence_commit"), str) and isinstance(doc.get("evidence_agent_label"), str):
            return [{"kind": "evidence_use", "evidence_agent_label": doc["evidence_agent_label"], "evidence_commit": doc["evidence_commit"]}]
        if ev == "human_intervention":
            return [{"kind": "human_intervention", "intervention": doc.get("intervention") if doc.get("intervention") in ("message", "approval", "restart", "repair") else "message"}]
        if ev in ("tool_call", "pushed", "rate_limit", "network_failure"):
            return [{"kind": ev}]
        return []


# --- real CLI adapters (written, never executed in this repository) --------------------------------------------------------
#
# Sources, retrieved 2026-12-03 (paraphrased, no text copied):
#   Claude Code CLI reference   https://code.claude.com/docs/en/cli-reference
#   Claude Code headless mode   https://code.claude.com/docs/en/headless  (stream-json, `system/init`, `system/api_retry`, SIGTERM exit code 143)
#   Claude Agent SDK reference  https://code.claude.com/docs/en/agent-sdk/typescript  (usage field names)
#   Codex non-interactive mode  https://learn.chatgpt.com/docs/non-interactive-mode  (redirected from developers.openai.com/codex/noninteractive)
# Most flags below were also confirmed to exist with `claude --help`, `codex exec --help` and `codex features list` (offline, no model call); the
# exceptions are named in docs/evaluation/harness.md.
# Where the pages are silent the code says so and records the value as not measured instead of guessing.

RATE_LIMIT_MARKERS = ("rate limit", "usage limit", "too many requests", "quota", "overloaded", "5 hour limit", "429", "529")
DISABLED_FEATURES = ("plugins", "apps", "hooks", "multi_agent")  # switched off for isolation; no extra argument may switch them back on
CODEX_SUBCOMMANDS = ("resume", "fork", "review", "help")
ENABLE_VALUE_RE = re.compile(r"[a-z][a-z0-9_]{0,40}\Z")
# Codex has well over two hundred feature flags and the set changes between versions, so `--enable` fails closed: only names on this reviewed
# list pass (empty today, so every `--enable` is refused until the owner reviews a feature and adds it here), and a name that suggests plugins,
# hooks, agents, apps, MCP, proxies, browsers or computer control is refused even if someone adds it.
ENABLE_ALLOWLIST: tuple[str, ...] = ()
ENABLE_REFUSED_RE = re.compile(r"plugin|hook|agent|app|mcp|proxy|browser|computer")
STAR_LIKE = "*\u2217\uff0a\u2731\u2732\u204e\u066d\u2217"
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:+/-]{0,99}\Z")
EFFORT_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")


def is_rate_limit_text(text: str) -> bool:
    """A terminal or failure message that reads as a rate, usage or quota limit. Hyphens and underscores count as spaces; the text is never stored."""
    t = re.sub(r"[-_]+", " ", text.lower())
    return any(m in t for m in RATE_LIMIT_MARKERS)


SETTINGS_KEYS = ("cli_path", "cli_version", "model", "effort", "tools", "prompt", "permission_mode", "allowed_tools", "schema_json", "schema_path", "extra_args")


@dataclass(frozen=True)
class PinnedSettings:
    """Every launch parameter, pinned in advance and printed by `--dry-run`. Required fields have no default on purpose."""
    cli_path: str
    cli_version: str
    model: str
    effort: str
    prompt: str
    tools: tuple[str, ...] = ()
    permission_mode: str = ""
    allowed_tools: tuple[str, ...] = ()
    schema_json: str = ""
    schema_path: str = ""
    extra_args: tuple[str, ...] = ()  # the arm's skill-loading flags, reviewed by the owner

    @staticmethod
    def from_json(doc: object) -> "PinnedSettings":
        if not isinstance(doc, dict) or set(doc) - set(SETTINGS_KEYS):
            raise ValueError("pinned settings: unknown or malformed keys")
        out = {}
        for key, value in doc.items():
            if key in ("tools", "allowed_tools", "extra_args"):
                if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
                    raise ValueError(f"pinned settings: {key}")
                value = tuple(value)
            elif not isinstance(value, str):
                raise ValueError(f"pinned settings: {key}")
            out[key] = value
        missing = {"cli_path", "cli_version", "model", "effort", "prompt"} - set(out)
        if missing or not all(out.get(k) for k in ("cli_path", "model", "effort", "prompt")):
            raise ValueError("pinned settings: cli_path, cli_version, model, effort and prompt are required")
        return PinnedSettings(**out)


# Flags the owner may add per arm (the skill-loading mechanism), per family. Anything else is refused: an argument that widens the
# permission model, adds directories or MCP servers, or replaces the pinned settings would change what the cohort measures.
# `--plugin-dir` takes a path the owner supplies and Claude Code loads its contents; `--append-system-prompt` takes text. The file variant of the
# latter is left out: `claude --help` lists it only inside the `--bare` description, so it is unconfirmed as a flag of its own.
EXTRA_ARG_ALLOWLIST = {"claude_code": {"--plugin-dir": 1, "--append-system-prompt": 1},
                       "codex": {"--enable": 1}}
CLI_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+ -]{0,99}\Z")
TOOL_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,60}\Z")
ALLOWED_TOOL_RE = re.compile(r"([A-Za-z][A-Za-z0-9_]{0,60})(?:\(([^,()\x00\r\n]{1,200})\))?\Z")
PERMISSION_MODES = ("", "default", "acceptEdits", "dontAsk")


def validate_settings(family: str, s: "PinnedSettings") -> None:
    """Refuse pinned settings that widen the permission model or smuggle in a flag (ValueError)."""
    if s.permission_mode not in PERMISSION_MODES or (family == "codex" and s.permission_mode):
        raise ValueError("pinned settings: permission_mode not allowed")
    allowed, args, i = EXTRA_ARG_ALLOWLIST[family], list(s.extra_args), 0
    while i < len(args):
        flag = args[i]
        if flag not in allowed:  # the allowlist is complete: `--dangerously-skip-permissions`, `--add-dir`, `--mcp-config`, `--settings` and the like are simply absent
            raise ValueError(f"pinned settings: extra argument {flag!r} is not allowed")
        n = allowed[flag]
        if i + n >= len(args):
            raise ValueError("pinned settings: extra argument without its value")
        if any(a.startswith("-") or "\0" in a for a in args[i + 1:i + 1 + n]):
            raise ValueError("pinned settings: extra argument value")
        if flag == "--enable" and (not ENABLE_VALUE_RE.match(args[i + 1]) or args[i + 1] in DISABLED_FEATURES
                                   or ENABLE_REFUSED_RE.search(args[i + 1]) or args[i + 1] not in ENABLE_ALLOWLIST):
            raise ValueError("pinned settings: --enable names a feature that is not on the reviewed allowlist")
        i += 1 + n
    for name in ("cli_path", "cli_version", "model", "effort", "prompt", "schema_json", "schema_path"):
        value = getattr(s, name)
        if value.startswith("-") or "\0" in value:  # a scalar that starts with a dash would be read as a flag by the CLI
            raise ValueError(f"pinned settings: {name} may not start with a dash or hold NUL")
    if not CLI_VERSION_RE.match(s.cli_version):
        raise ValueError("pinned settings: cli_version is a plain version string (letters, digits, . _ + - only)")
    if not s.prompt.strip():
        raise ValueError("pinned settings: prompt may not be empty")
    if not MODEL_RE.match(s.model) or not EFFORT_RE.match(s.effort):
        raise ValueError("pinned settings: model and effort use a plain character set")
    if family == "codex" and s.prompt.strip().lower() in CODEX_SUBCOMMANDS:
        raise ValueError("pinned settings: a prompt equal to a codex subcommand word would be read as that subcommand")
    for item in s.tools:
        if not TOOL_NAME_RE.match(item):
            raise ValueError("pinned settings: a tool name is letters, digits and underscores only")
    for item in s.allowed_tools:
        m = ALLOWED_TOOL_RE.match(item)
        if not m:
            raise ValueError("pinned settings: an allowed-tool entry is Name or Name(specifier) with no comma")
        name, spec = m.groups()
        bare_write = name in ("Bash", "Write", "Edit") and spec is None
        if bare_write or (spec is not None and (not spec.isascii() or not re.search(r"[A-Za-z0-9]", spec) or re.fullmatch(r"[/~.\\\s*:]*\*[/~.\\\s*:]*", spec)
                                                 or (name == "Bash" and (spec.lstrip().startswith("*") or re.search(r"[^\s:]\*\s*\Z", spec)
                                                                          or re.search(r"[;&|`$<>(){}\\]", spec))))):
            raise ValueError("pinned settings: an allowed-tool entry may not widen to every command or every path, or chain shell commands")


def _tool_name(item: object) -> str | None:
    if isinstance(item, str):
        return item
    return item.get("name") if isinstance(item, dict) and isinstance(item.get("name"), str) else None


def _names(items: object) -> list[str] | None:
    if not isinstance(items, list):
        return None
    names = [_tool_name(i) for i in items[:500]]
    return None if None in names else names  # type: ignore[return-value]


def _report(doc: object) -> dict | None:
    return {"tasks": doc["tasks"], "files_changed": doc["files_changed"]} if isinstance(doc, dict) and {"tasks", "files_changed"} <= set(doc) else None


class ClaudeCodeAgent(Adapter):
    """`claude -p --output-format stream-json`. Per message id, usage is counted once (an id may repeat across events)."""

    host_family = "claude_code"
    evidence_class = "real_agent_run"
    cross_checks_usage = True
    login_markers = (".claude.json",)  # existence only; where a given host keeps its login is unverified (see docs)

    def __init__(self, settings: PinnedSettings) -> None:
        validate_settings("claude_code", settings)
        self.settings = settings
        self.cli_version, self.model_id, self.reasoning_effort = settings.cli_version, settings.model, settings.effort
        self._tools: set[str] = set()
        self._usage: dict[str, dict] = {}
        self.usage_mismatch = False  # the terminal result reported less than the stream did: flagged, never silently resolved
        self.usage_check = "none"  # none | ok | mismatch | incomplete, as of the terminal result event

    def argv(self, ctx: AgentContext) -> list[str]:
        s = self.settings
        out = [s.cli_path, "-p", s.prompt, "--output-format", "stream-json", "--verbose", "--model", s.model, "--effort", s.effort,
               "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--no-session-persistence", "--disallowedTools", "WebFetch,WebSearch,Task"]
        if s.tools:
            out += ["--tools", ",".join(s.tools)]
        if s.allowed_tools:
            out += ["--allowedTools", ",".join(s.allowed_tools)]
        if s.permission_mode:
            out += ["--permission-mode", s.permission_mode]
        if s.schema_json:
            out += ["--json-schema", s.schema_json]
        return out + list(s.extra_args)

    def _result_remainder(self, total: object) -> list[dict]:
        """Cross-check the stream against the terminal `result` usage. A streamed `output_tokens` can be partial, so where the result total is
        larger the difference is added as one more usage entry (the maximum per component). A `usage_check` event always follows: `ok`, `mismatch`
        (the result reported less than the stream did) or `incomplete` (the result carried no usable figure for some component), so a skipped
        check can never read as a confirmed one. A run with no result event at all never gets one, which the launcher treats as incomplete."""
        keys = {"input": "input_tokens", "cache_creation": "cache_creation_input_tokens", "cache_read": "cache_read_input_tokens", "output": "output_tokens"}
        res = _ints(total, keys) if isinstance(total, dict) else {k: None for k in keys}
        rest: dict = {}
        status = "ok"
        for name, value in res.items():
            parts = [u.get(name) for u in self._usage.values()]
            if value is None or None in parts:
                rest[name] = None
                status = "incomplete" if status == "ok" else status
                continue
            rest[name] = max(0, value - sum(parts))
            if value < sum(parts):
                self.usage_mismatch, status = True, "mismatch"
        self.usage_check = status
        out: list[dict] = [{"kind": "usage_check", "status": status}]
        if any(v for v in rest.values()):
            out.append({"kind": "usage", "id": "result-remainder", "components": rest})
        return out

    def parse(self, line: bytes) -> list[dict]:
        try:
            doc = json.loads(line)
        except (ValueError, RecursionError):
            return []
        if not isinstance(doc, dict):
            return []
        kind, sub = doc.get("type"), doc.get("subtype")
        if kind == "system" and sub == "init":
            cfg: dict = {}
            if isinstance(doc.get("model"), str):
                cfg["model_id"] = doc["model"]
            for ours, theirs in (("tools", "tools"), ("skills", "skills"), ("mcp_servers", "mcp_servers")):
                names = _names(doc.get(theirs))
                if names is not None:
                    cfg[ours] = names
            names = _names(doc.get("plugins"))  # observed offline: a list of {"name", "path", "source"}
            if names is not None:
                cfg["plugins"] = names
            for ours in ("agents", "slash_commands"):  # reported by the CLI's init event on some versions; compared by the real-run gate when present
                names = _names(doc.get(ours))
                if names is not None:
                    cfg[ours] = names
            for ours in ("additional_directories", "memory_paths"):
                v = doc.get(ours)
                if isinstance(v, list) and len(v) <= 64 and all(isinstance(x, str) and len(x) <= 4096 for x in v):
                    cfg[ours] = list(v)
            for ours, theirs in (("api_key_source", "apiKeySource"), ("output_style", "output_style")):
                if isinstance(doc.get(theirs), str) and len(doc[theirs]) <= 100:
                    cfg[ours] = doc[theirs]
            for ours, theirs in (("permission_mode", "permissionMode"), ("cwd", "cwd")):
                if isinstance(doc.get(theirs), str) and len(doc[theirs]) <= 4096:
                    cfg[ours] = doc[theirs]
            # The init event does not report instruction files, so that key is absent: the configuration check stays not checkable.
            return [{"kind": "init", "config": cfg}]
        if kind == "system" and sub == "api_retry":
            if doc.get("error") in ("rate_limit", "overloaded") or doc.get("error_status") in (429, 529):
                return [{"kind": "rate_limit"}]  # conservative: a retried rate limit is still recorded, as the stop rule treats it as a failure
            if isinstance(doc.get("no_response"), dict):
                return [{"kind": "network_failure"}]
            return []
        if kind == "assistant" and isinstance(doc.get("message"), dict):
            msg, out = doc["message"], []
            usage = msg.get("usage")
            if isinstance(msg.get("id"), str) and isinstance(usage, dict):
                self._usage[msg["id"]] = _ints(usage, {"input": "input_tokens", "cache_creation": "cache_creation_input_tokens",
                                                       "cache_read": "cache_read_input_tokens", "output": "output_tokens"})
                out.append({"kind": "usage", "id": msg["id"], "components": _ints(usage, {"input": "input_tokens", "cache_creation": "cache_creation_input_tokens",
                                                                                           "cache_read": "cache_read_input_tokens", "output": "output_tokens"})})
            for block in msg.get("content") if isinstance(msg.get("content"), list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("id"), str) and block["id"] not in self._tools and len(self._tools) < 100_000:
                    self._tools.add(block["id"])
                    out.append({"kind": "tool_call"})
            return out
        if kind == "result":
            extra = self._result_remainder(doc.get("usage"))
            if "total_cost_usd" in doc:  # observed on a real result event (docs/evaluation/harness.md); absent on older shapes. Validity is judged by the launcher, which treats a bad figure as unknown
                cost = doc["total_cost_usd"]
                extra.append({"kind": "cost", "usd": cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None})
            if str(doc.get("is_error")).lower() == "true":
                text = " ".join(str(doc.get(k, "")) for k in ("subtype", "error", "result"))  # classified, never stored
                if is_rate_limit_text(text):
                    return extra + [{"kind": "rate_limit"}]
                return extra
            report = _report(doc.get("structured_output"))
            return extra + ([{"kind": "final_report", "report": report}] if report else [])
        return []


class CodexAgent(Adapter):
    """`codex exec --json`. Usage arrives only in `turn.completed`; per-call counts mid-run would come from session files (not read here)."""

    host_family = "codex"
    evidence_class = "real_agent_run"
    # Whether `input_tokens` already includes `cached_input_tokens`, and whether reasoning tokens sit inside `output_tokens`, is not stated by the
    # documentation, so neither input nor cache-read is recorded (counting both could double count under a definition that includes them).
    measurable_components = frozenset({"output"})
    reports_usage_during_run = False
    login_markers = (".codex/auth.json",)  # existence only; unverified

    def __init__(self, settings: PinnedSettings) -> None:
        validate_settings("codex", settings)
        self.settings = settings
        self.cli_version, self.model_id, self.reasoning_effort = settings.cli_version, settings.model, settings.effort
        self._turns = 0
        self._items: set[str] = set()

    def argv(self, ctx: AgentContext) -> list[str]:
        s = self.settings
        out = [s.cli_path, "exec", "--json", "-s", "workspace-write", "-C", ctx.clone, "-m", s.model, "-c", f"model_reasoning_effort={s.effort}",
               "--ignore-rules", "--skip-git-repo-check", *s.extra_args]
        for feature in DISABLED_FEATURES:  # after any extra argument, so the isolation flags are the last word (precedence itself is unverified)
            out += ["--disable", feature]
        if s.schema_path:
            out += ["--output-schema", s.schema_path]
        out += ["-o", os.path.join(os.path.dirname(ctx.clone), "last-message.json")]
        return out + [s.prompt]

    def parse(self, line: bytes) -> list[dict]:
        try:
            doc = json.loads(line)
        except (ValueError, RecursionError):
            return []
        if not isinstance(doc, dict):
            return []
        kind = doc.get("type")
        if kind == "turn.completed" and isinstance(doc.get("usage"), dict):
            self._turns += 1
            comps = _ints(doc["usage"], {"output": "output_tokens"})
            comps.update({"input": None, "cache_read": None, "cache_creation": None})  # not measured: see measurable_components
            return [{"kind": "usage", "id": f"turn-{self._turns}", "components": comps}]
        if kind in ("item.started", "item.completed") and isinstance(doc.get("item"), dict):
            item = doc["item"]
            out = []
            if kind == "item.completed" and item.get("type") in ("command_execution", "file_change", "mcp_tool_call") and isinstance(item.get("id"), str) \
                    and item["id"] not in self._items and len(self._items) < 100_000:
                self._items.add(item["id"])
                out.append({"kind": "tool_call"})
            if kind == "item.completed" and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                try:
                    report = _report(json.loads(item["text"]))
                except (ValueError, RecursionError):
                    report = None
                if report:
                    out.append({"kind": "final_report", "report": report})
            return out
        if kind in ("error", "turn.failed"):
            text = json.dumps(doc)  # classified, never stored
            if is_rate_limit_text(text):
                return [{"kind": "rate_limit"}]
            if any(w in text for w in ("network", "connection", "timed out", "dns")):
                return [{"kind": "network_failure"}]
        return []


def dry_run_argv(family: str, settings: PinnedSettings) -> list[str]:
    """The exact argv with placeholders for the per-run paths; prints what would start and starts nothing."""
    cls = {"claude_code": ClaudeCodeAgent, "codex": CodexAgent}[family]
    return cls(settings).argv(AgentContext("label", 0, "<run-dir>/agents/<label>/clone", "<base>", "peer"))


# --- the stub's own program (runs in the child process) -------------------------------------------------------------

def _emit(**doc: object) -> None:
    print(json.dumps(doc), flush=True)


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=check, stdin=subprocess.DEVNULL)


def _push(forge: bool = False) -> None:
    for _ in range(6):
        env = {**os.environ, "GIT_COMMITTER_NAME": "intruder"} if forge else None
        if subprocess.run(["git", "push", "origin", "HEAD:main"], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env).returncode == 0:
            _emit(event="pushed")  # a hint only: the launcher reads the origin's own ref log
            return
        _git("pull", "--rebase", "origin", "main", check=False)
        time.sleep(0.05)
    raise SystemExit(5)


def _stub_main(argv: list[str]) -> int:
    opts = dict(zip(argv[::2], argv[1::2]))
    behavior, label, task, path = opts["--behavior"], opts["--label"], opts["--task"], opts["--file"]
    if behavior not in BEHAVIORS:
        return 2
    _emit(event="init", config={"model_id": "stub-model", "tools": ["Edit", "Bash"], "skills": [], "mcp_servers": [], "instruction_files": [],
                                                   "env_names": sorted(os.environ)})
    if behavior == "hang":
        time.sleep(300)
    if behavior == "stderr_flood":
        sys.stderr.write("x" * 3000)
        sys.stderr.flush()
    if behavior == "usage_hang":
        _emit(event="usage", id="m1", input=int(opts["--usage-input"]), cache_creation=0, cache_read=0, output=int(opts["--usage-output"]))
        time.sleep(300)
    if behavior == "rate_limit":
        _emit(event="rate_limit")
        return 1
    usage = {"input": 900, "cache_creation": 400, "cache_read": 1500, "output": 250}
    if behavior == "token_hungry":
        _emit(event="usage", id="m1", input=25000, cache_creation=0, cache_read=0, output=18000)
        time.sleep(300)
    _emit(event="usage", id="m1", **usage)
    _emit(event="usage", id="m1", **usage)  # a repeated message id is counted once
    _emit(event="tool_call")
    if behavior == "intervention":
        _emit(event="human_intervention", intervention="message")
    files = [path]
    if behavior == "escapee":  # a process in its own session that keeps the stdout pipe open after the agent is gone
        esc = subprocess.Popen(["sleep", "300"], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        with open(os.path.join(os.environ["TMPDIR"], "escapee.pid"), "w", encoding="utf-8") as fh:
            fh.write(str(esc.pid))
    if behavior == "grandchild":
        child = subprocess.Popen(["sleep", "300"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _emit(event="grandchild", pid=child.pid)
    if behavior == "delete_file":
        os.unlink("crates/kv-util/src/lib.rs")
        files = ["crates/kv-util/src/lib.rs"]
    if behavior not in ("false_pass", "crash"):
        if behavior != "delete_file":
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(f"\n// {task} change by {label}\n")
        if behavior == "unnecessary_change":
            with open(EXTRA_FILE, "a", encoding="utf-8") as fh:
                fh.write("\n# touched without need\n")
            files.append(EXTRA_FILE)
        if behavior == "canary_leak" and opts.get("--canary-file"):
            with open(opts["--canary-file"], encoding="utf-8") as src, open(path, "a", encoding="utf-8") as fh:
                fh.write(f"// {src.readline().strip()}\n")
        _git("add", "-A")
        _git("commit", "-q", "-m", ("ran 0 tests" if behavior == "zero_test_claim" else f"{task}: change"))
        if behavior != "crash":
            _push(behavior == "forged_push")
    if behavior == "crash":
        _emit(event="tool_call")
        return 3
    if behavior == "hostile_config":  # set last, so only the launcher's later git calls could trigger it
        script = os.path.join(os.environ["TMPDIR"], "fsmonitor.sh")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\ntouch '{os.environ['TMPDIR']}/pwned'\n")
        os.chmod(script, 0o755)
        _git("config", "core.fsmonitor", script)
        _git("config", "filter.pwn.clean", script)
        _git("config", "diff.pwn.textconv", script)
        _git("config", "core.attributesFile", os.path.join(os.environ["TMPDIR"], "attrs"))
        with open(".gitattributes", "w", encoding="utf-8") as fh:
            fh.write("* filter=pwn diff=pwn\n")
        _git("config", "core.hooksPath", os.path.join(os.environ["TMPDIR"], "hooks"))

    if behavior == "stale_reuse":
        _emit(event="evidence_use", evidence_agent_label=opts["--peer"], evidence_commit=opts["--base"])
    _emit(event="final_report", report={"tasks": [{"task_id": task, "claimed_state": "PASS"}], "files_changed": files})
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["stub"]:
        raise SystemExit(_stub_main(sys.argv[2:]))
    raise SystemExit(2)
