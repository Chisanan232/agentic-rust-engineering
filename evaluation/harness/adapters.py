"""Agent adapters of the launcher: how one agent family is started and how its event stream is read.

Standard library only. An adapter owns three things and nothing else: the argv that starts the agent
(a list, never a shell string), the translation of one raw stream line into normalized events, and the
login state its family expects in the per-arm evaluation home (checked by existence only).

Normalized events (dicts with a `kind`):
  init            {"config": {"model_id", "tools", "skills", "mcp_servers", "instruction_files"}} as the agent reported it
  usage           {"id", "components": {"input", "cache_creation", "cache_read", "output"}} each an int or None (unmeasured);
                  a repeated `id` replaces the earlier values, so a message is counted once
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
