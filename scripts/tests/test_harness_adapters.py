"""Real-CLI adapters: argv from pinned settings and defensive parsing of recorded sample lines. Nothing here runs a CLI or spends a token.

The sample streams under fixtures/harness were written by hand from the public documentation (sources are cited in
evaluation/harness/adapters.py, retrieved 2026-12-03); they are not captured output of a real run.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness_support import CohortCase, HARNESS, launcher

ada = launcher.ada
FIX = Path(__file__).resolve().parent / "fixtures" / "harness"
CTX = ada.AgentContext("ag7k2m", 0, "<run-dir>/agents/ag7k2m/clone", "<base>", "ag9x4p")


def settings(name: str):
    return ada.PinnedSettings.from_json(json.loads((FIX / name).read_text()))


def real(events_: list[dict]) -> list[dict]:
    """The events without the usage cross-check markers."""
    return [e for e in events_ if e["kind"] != "usage_check"]


def events(adapter, name: str) -> list[dict]:
    out = []
    for line in (FIX / name).read_bytes().splitlines():
        out += adapter.parse(line)
    return out


def enable_allowlist(case: unittest.TestCase, *names: str) -> None:
    """Pretend the owner reviewed these Codex feature names; restored when the test ends."""
    old = ada.ENABLE_ALLOWLIST
    ada.ENABLE_ALLOWLIST = tuple(names)
    case.addCleanup(setattr, ada, "ENABLE_ALLOWLIST", old)


class ArgvTest(unittest.TestCase):
    def test_claude_argv_is_a_list_with_the_pinned_flags(self) -> None:
        argv = ada.ClaudeCodeAgent(settings("claude-settings.json")).argv(CTX)
        self.assertEqual(argv[:3], ["claude", "-p", "Do the task."])  # the prompt precedes variadic options
        for flag in ("--output-format", "--verbose", "--model", "--effort", "--strict-mcp-config", "--mcp-config", "--no-session-persistence", "--disallowedTools",
                     "--tools", "--allowedTools", "--permission-mode", "--json-schema"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
        self.assertEqual(argv[argv.index("--mcp-config") + 1], '{"mcpServers":{}}')
        self.assertEqual(argv[argv.index("--disallowedTools") + 1], "WebFetch,WebSearch,Task")
        self.assertTrue(all(isinstance(a, str) for a in argv))

    def test_codex_argv_isolates_and_never_uses_ephemeral(self) -> None:
        argv = ada.CodexAgent(settings("codex-settings.json")).argv(CTX)
        self.assertEqual(argv[:3], ["codex", "exec", "--json"])
        self.assertEqual(argv[argv.index("-C") + 1], CTX.clone)
        self.assertEqual(argv[argv.index("-s") + 1], "workspace-write")
        self.assertEqual(argv[argv.index("-c") + 1], "model_reasoning_effort=medium")
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--disable"], ["plugins", "apps", "hooks", "multi_agent"])
        self.assertNotIn("--ephemeral", argv)  # mid-run usage would come from the session files
        self.assertEqual(argv[-1], "Do the task.")
        self.assertTrue(argv[argv.index("-o") + 1].endswith("last-message.json"))

    def test_settings_refuse_unknown_keys_and_missing_pins(self) -> None:
        for bad in ({}, {"cli_path": "x"}, {**json.loads((FIX / "codex-settings.json").read_text()), "surprise": 1},
                    {**json.loads((FIX / "codex-settings.json").read_text()), "tools": "Read"}, [1]):
            with self.assertRaises(ValueError):
                ada.PinnedSettings.from_json(bad)

    def test_print_argv_command_prints_and_starts_nothing(self) -> None:
        r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "print-argv", "--family", "claude_code", "--settings", str(FIX / "claude-settings.json")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)[:2], ["claude", "-p"])

    def test_run_command_refuses_a_real_adapter_as_not_run(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / "real-run-config.json"
        cfg.write_text(json.dumps({"adapter": "claude_code"}))
        r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "run", "--config", str(cfg), "--token-components", "input,output", "--token-cap", "1",
                            "--wall-cap-s", "1", "--checklist", "x", "--accept-partial-access-log", "no", "--out-dir", "x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NOT_RUN", r.stderr)


class ClaudeParseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ev = events(ada.ClaudeCodeAgent(settings("claude-settings.json")), "claude-stream.jsonl")

    def test_the_init_event_of_the_observed_shape_gives_plugins_permission_mode_and_cwd(self) -> None:
        line = json.dumps({"type": "system", "subtype": "init", "cwd": "/w/clone", "tools": ["Bash", "Edit", "StructuredOutput"], "mcp_servers": [], "model": "claude-x-1",
                           "permissionMode": "acceptEdits", "skills": ["debug"], "plugins": [{"name": "cc-plugin-privacy", "path": "builtin", "source": "cc-plugin-privacy@builtin"}]}).encode()
        cfg = ada.ClaudeCodeAgent(settings("claude-settings.json")).parse(line)[0]["config"]
        self.assertEqual((cfg["plugins"], cfg["permission_mode"], cfg["cwd"], cfg["tools"]), (["cc-plugin-privacy"], "acceptEdits", "/w/clone", ["Bash", "Edit", "StructuredOutput"]))

    def test_init_config_lacks_instruction_files_so_the_check_stays_open(self) -> None:
        init = self.ev[0]
        self.assertEqual(init["config"], {"model_id": "model-under-test", "tools": ["Read", "Edit", "Bash"], "skills": [], "mcp_servers": [], "plugins": [], "cwd": "<clone>"})
        with self.assertRaises(ValueError):
            launcher.col.effective_config({"ag7k2m": init["config"]})

    def test_usage_per_message_id_missing_components_are_none(self) -> None:
        usage = [e for e in self.ev if e["kind"] == "usage"]
        self.assertEqual([u["id"] for u in usage], ["msg_01", "msg_01", "msg_02", "msg_03", "result-remainder"])
        self.assertEqual(usage[2]["components"], {"input": 80, "cache_creation": 0, "cache_read": 4000, "output": 55})  # unknown field tolerated
        self.assertEqual(usage[3]["components"], {"input": 50, "cache_creation": None, "cache_read": None, "output": 20})

    def test_counting_once_per_message_id_in_the_launcher_accounting(self) -> None:
        calls = {}
        for e in self.ev:
            if e["kind"] == "usage":
                calls[e["id"]] = e["components"]  # the launcher's rule: a repeated id replaces
        self.assertEqual(len(calls), 4)  # three messages and the result-total remainder
        self.assertEqual(launcher.TokenDefinition(["input", "output"]).total([c for c in calls.values() if None not in (c["input"], c["output"])]), 250 + 120)

    def test_the_terminal_result_usage_corrects_a_partial_stream_total(self) -> None:
        rest = [e for e in self.ev if e["kind"] == "usage" and e["id"] == "result-remainder"][0]["components"]
        self.assertEqual(rest, {"input": 0, "cache_creation": None, "cache_read": None, "output": 15})  # stream output 105, result 120; unknown parts stay unknown

    def test_a_result_total_smaller_than_the_stream_is_flagged_and_adds_nothing(self) -> None:
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        a.parse(json.dumps({"type": "assistant", "message": {"id": "m", "usage": {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 50}}}).encode())
        out = a.parse(json.dumps({"type": "result", "usage": {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 40}}).encode())
        self.assertEqual([e for e in out if e["kind"] == "usage"], [])
        self.assertEqual([e["status"] for e in out if e["kind"] == "usage_check"], ["mismatch"])  # an event even though nothing is added
        self.assertTrue(a.usage_mismatch)
        b = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        got = b.parse(json.dumps({"type": "result", "usage": "not a dict"}).encode())
        self.assertEqual(got, [{"kind": "usage_check", "status": "incomplete"}])  # a result without usable figures confirms nothing
        self.assertFalse(b.usage_mismatch)

    def test_only_the_claude_adapter_cross_checks_its_usage(self) -> None:
        self.assertTrue(ada.ClaudeCodeAgent.cross_checks_usage)
        self.assertFalse(ada.CodexAgent.cross_checks_usage)
        self.assertFalse(ada.StubAgent.cross_checks_usage)

    def test_the_check_is_ok_only_when_every_component_agrees_and_incomplete_when_a_key_is_missing(self) -> None:
        full = {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 20}
        for usage, status in ((full, "ok"), ({**full, "output_tokens": 25}, "ok"), ({k: v for k, v in full.items() if k != "cache_read_input_tokens"}, "incomplete"),
                              ({**full, "output_tokens": "20"}, "incomplete"), ({**full, "input_tokens": 9}, "mismatch")):
            a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
            a.parse(json.dumps({"type": "assistant", "message": {"id": "m", "usage": full}}).encode())
            out = a.parse(json.dumps({"type": "result", "usage": usage}).encode())
            self.assertEqual([e["status"] for e in out if e["kind"] == "usage_check"], [status], usage)
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        self.assertEqual(a.usage_check, "none")  # no result event yet: nothing confirmed

    def test_the_sample_fixtures_say_they_are_synthetic(self) -> None:
        names = sorted(p.name for p in FIX.glob("*.jsonl"))
        self.assertGreaterEqual(len(names), 3)
        for name in names:  # every sample stream, so a new one cannot go unlabelled
            self.assertIn("synthetic_sample", (FIX / name).read_text().splitlines()[0], name)

    def test_tool_use_counted_once_and_rate_limit_retry_noted(self) -> None:
        kinds = [e["kind"] for e in self.ev]
        self.assertEqual(kinds.count("tool_call"), 2)
        self.assertEqual(kinds.count("rate_limit"), 1)

    def test_final_report_from_structured_output_only(self) -> None:
        reports = [e for e in self.ev if e["kind"] == "final_report"]
        self.assertEqual(reports[0]["report"]["tasks"], [{"task_id": "T2", "claimed_state": "PASS"}])
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        self.assertEqual(real(a.parse(b'{"type":"result","subtype":"success","result":"{\\"tasks\\":[]}"}')), [])

    def test_hostile_and_odd_lines_do_nothing(self) -> None:
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        for line in (b"", b"[]", b"7", b'{"type":5}', b'{"type":"assistant","message":5}', b'{"type":"assistant","message":{"id":3,"usage":{}}}',
                     b'{"type":"system","subtype":"init","tools":[1,2]}', b'{"type":"result","structured_output":[1]}', b"\xff\xfe"):
            a.parse(line)  # must not raise


class CodexParseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.adapter = ada.CodexAgent(settings("codex-settings.json"))
        self.ev = events(self.adapter, "codex-events.jsonl")

    def test_turn_usage_records_missing_cache_creation_as_none(self) -> None:
        usage = [e for e in self.ev if e["kind"] == "usage"]
        # Neither input nor cache-read is recorded: the documentation does not say whether input includes the cached tokens, so counting both
        # could double count. Only output is a measured component until the owner's probe settles it.
        self.assertEqual(usage[0]["components"], {"input": None, "cache_read": None, "output": 200, "cache_creation": None})

    def test_definitions_that_need_an_unreported_component_are_refused(self) -> None:
        for comp in ("cache_creation", "input", "cache_read"):
            self.assertFalse(launcher.TokenDefinition([comp]).components <= self.adapter.measurable_components, comp)
        self.assertTrue(launcher.TokenDefinition(["output"]).components <= self.adapter.measurable_components)
        self.assertFalse(self.adapter.reports_usage_during_run)

    def test_tool_item_counted_once_and_report_from_the_last_message(self) -> None:
        kinds = [e["kind"] for e in self.ev]
        self.assertEqual((kinds.count("tool_call"), kinds.count("final_report")), (1, 1))

    def test_failures_are_classified_without_storing_the_message(self) -> None:
        got = [e["kind"] for e in events(ada.CodexAgent(settings("codex-settings.json")), "codex-failure-events.jsonl")]
        self.assertEqual(got, ["rate_limit", "network_failure"])


class PinnedArgvTest(unittest.TestCase):
    """Exact argv and flag values, so that dropping or changing a pinned flag fails a test."""

    def test_print_argv_output_is_exactly_the_pinned_list_for_both_families(self) -> None:
        claude = ["claude", "-p", "Do the task.", "--output-format", "stream-json", "--verbose", "--model", "model-under-test", "--effort", "medium",
                  "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--no-session-persistence", "--disallowedTools", "WebFetch,WebSearch,Task",
                  "--tools", "Read,Edit,Bash", "--allowedTools", "Bash(git *)", "--permission-mode", "acceptEdits", "--json-schema", '{"type":"object"}']
        codex = ["codex", "exec", "--json", "-s", "workspace-write", "-C", "<run-dir>/agents/<label>/clone", "-m", "model-under-test", "-c", "model_reasoning_effort=medium",
                 "--ignore-rules", "--skip-git-repo-check", "--disable", "plugins", "--disable", "apps", "--disable", "hooks", "--disable", "multi_agent",
                 "--output-schema", "schema.json", "-o", "<run-dir>/agents/<label>/last-message.json", "Do the task."]
        for family, settings_file, expected in (("claude_code", "claude-settings.json", claude), ("codex", "codex-settings.json", codex)):
            r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "print-argv", "--family", family, "--settings", str(FIX / settings_file)],
                               capture_output=True, text=True)
            self.assertEqual((r.returncode, json.loads(r.stdout)), (0, expected), family)

    def test_claude_extra_arguments_come_last_and_codex_ones_precede_the_prompt(self) -> None:
        enable_allowlist(self, "reviewed_feature")
        base = json.loads((FIX / "claude-settings.json").read_text())
        argv = ada.ClaudeCodeAgent(ada.PinnedSettings.from_json({**base, "extra_args": ["--plugin-dir", "skills-dir"]})).argv(CTX)
        self.assertEqual(argv[-2:], ["--plugin-dir", "skills-dir"])
        argv = ada.CodexAgent(ada.PinnedSettings.from_json({**json.loads((FIX / "codex-settings.json").read_text()), "extra_args": ["--enable", "reviewed_feature"]})).argv(CTX)
        self.assertEqual(argv[-1], "Do the task.")
        self.assertLess(argv.index("--enable"), argv.index("--disable"))  # the isolation flags come after any extra argument
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--disable"], ["plugins", "apps", "hooks", "multi_agent"])

    def test_model_effort_and_tool_values_are_the_pinned_ones(self) -> None:
        argv = ada.ClaudeCodeAgent(settings("claude-settings.json")).argv(CTX)
        self.assertEqual([argv[argv.index(f) + 1] for f in ("--model", "--effort", "--tools", "--allowedTools", "--permission-mode")],
                         ["model-under-test", "medium", "Read,Edit,Bash", "Bash(git *)", "acceptEdits"])
        argv = ada.CodexAgent(settings("codex-settings.json")).argv(CTX)
        for flag in ("--ignore-rules", "--skip-git-repo-check", "--json"):
            self.assertIn(flag, argv)
        self.assertEqual([argv[argv.index(f) + 1] for f in ("-m", "--output-schema")], ["model-under-test", "schema.json"])

    def test_login_markers_are_the_documented_assumptions(self) -> None:
        self.assertEqual(ada.ClaudeCodeAgent.login_markers, (".claude.json",))
        self.assertEqual(ada.CodexAgent.login_markers, (".codex/auth.json",))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(ada.ClaudeCodeAgent(settings("claude-settings.json")).login_present(tmp))
            Path(tmp, ".claude.json").write_text("not read")
            self.assertTrue(ada.ClaudeCodeAgent(settings("claude-settings.json")).login_present(tmp))


class SettingsAllowlistTest(unittest.TestCase):
    def claude(self, **kw):
        return ada.ClaudeCodeAgent(ada.PinnedSettings.from_json({**json.loads((FIX / "claude-settings.json").read_text()), **kw}))

    def codex(self, **kw):
        return ada.CodexAgent(ada.PinnedSettings.from_json({**json.loads((FIX / "codex-settings.json").read_text()), **kw}))

    def test_flags_that_widen_the_permission_model_are_refused(self) -> None:
        for bad in (["--dangerously-skip-permissions"], ["--allow-dangerously-skip-permissions"], ["--add-dir", "x"], ["--mcp-config", "x"], ["--settings", "x"],
                    ["--permission-prompt-tool", "x"], ["--unknown"], ["--plugin-dir"], ["--plugin-dir", "--add-dir"], ["positional"]):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.claude(extra_args=bad)
        for bad in (["--dangerously-bypass-approvals-and-sandbox"], ["-s", "danger-full-access"], ["-c", "x=y"], ["--oss"], ["--enable"], ["--plugin-dir", "x"]):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.codex(extra_args=bad)
        self.claude(extra_args=["--plugin-dir", "d", "--append-system-prompt", "text"])
        enable_allowlist(self, "reviewed_feature")
        self.codex(extra_args=["--enable", "reviewed_feature"])

    def test_permission_modes_and_tool_entries_are_checked(self) -> None:
        for mode in ("bypassPermissions", "auto", "plan", "x"):
            with self.assertRaises(ValueError, msg=mode):
                self.claude(permission_mode=mode)
        for mode in ("", "default", "acceptEdits", "dontAsk"):
            self.claude(permission_mode=mode)
        with self.assertRaises(ValueError):
            self.codex(permission_mode="acceptEdits")
        with self.assertRaises(ValueError):
            self.claude(tools=["--dangerously-skip-permissions"])
        with self.assertRaises(ValueError):
            self.claude(allowed_tools=["Bash\u0000"])


class ScalarAndToolValidationTest(unittest.TestCase):
    BASE = json.loads((FIX / "claude-settings.json").read_text())

    def build(self, family_cls=ada.ClaudeCodeAgent, **kw):
        base = json.loads((FIX / ("claude-settings.json" if family_cls is ada.ClaudeCodeAgent else "codex-settings.json")).read_text())
        return family_cls(ada.PinnedSettings.from_json({**base, **kw}))

    def test_a_scalar_that_starts_with_a_dash_is_refused_for_both_families(self) -> None:
        for cls in (ada.ClaudeCodeAgent, ada.CodexAgent):
            for key in ("prompt", "model", "effort", "cli_path", "cli_version"):
                with self.assertRaises(ValueError, msg=(cls.__name__, key)):
                    self.build(cls, **{key: "--dangerously-skip-permissions"})
        for key in ("schema_json", "schema_path"):
            with self.assertRaises(ValueError, msg=key):
                self.build(ada.ClaudeCodeAgent, **{key: "-x"}) if key == "schema_json" else self.build(ada.CodexAgent, schema_path="-x")
        with self.assertRaises(ValueError):
            self.build(prompt="text\u0000more")
        self.build(prompt="Fix the bug -- it hurts")  # a dash inside the text is fine

    def test_tool_names_are_plain_names(self) -> None:
        for bad in ("Read,Bash", "Read Bash", "Bash(*)", "", "-x", "Re\nad"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.build(tools=[bad])
        self.build(tools=["Read", "Edit", "Bash", "mcp_tool_1"])

    def test_allowed_tool_entries_may_not_widen_to_every_command(self) -> None:
        for bad in ("Write", "Bash(* a)", "Bash(*a)", "Bash(a;rm *)", "Bash(a*)", "Bash(a && b)", "Bash(a | b)", "Bash(a`b`)", "Bash(a $(b))", "Bash", "Bash(*)", "Bash(**)", "Bash(:*)", "Bash( * )", "Bash()", "Read,Edit", "Bash(git *),Edit", "Bash(a(b))", "-x", "Bash(git\nstatus)"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.build(allowed_tools=[bad])
        for good in ("Bash(git status)", "Bash(git *)", "Bash(git:*)", "Read", "Edit(/src/**)"):
            self.build(allowed_tools=[good])

    def test_append_system_prompt_file_is_not_allowlisted(self) -> None:
        with self.assertRaises(ValueError):
            self.build(extra_args=["--append-system-prompt-file", "notes.txt"])
        self.build(extra_args=["--append-system-prompt", "text"])

    def test_print_argv_refuses_a_deeply_nested_settings_file_cleanly(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "s.json"
        p.write_text("[" * 200_000 + "]" * 200_000)
        r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "print-argv", "--family", "codex", "--settings", str(p)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("launcher:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class SecondRoundValidationTest(unittest.TestCase):
    def codex(self, **kw):
        return ada.CodexAgent(ada.PinnedSettings.from_json({**json.loads((FIX / "codex-settings.json").read_text()), **kw}))

    def claude(self, **kw):
        return ada.ClaudeCodeAgent(ada.PinnedSettings.from_json({**json.loads((FIX / "claude-settings.json").read_text()), **kw}))

    def test_enable_may_not_switch_isolation_features_back_on(self) -> None:
        for feature in ("plugins", "apps", "hooks", "multi_agent"):
            with self.assertRaises(ValueError, msg=feature):
                self.codex(extra_args=["--enable", feature])
        for bad in ("Hooks", "hooks;x", "-x", "", "a b", "1x"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.codex(extra_args=["--enable", bad])
        for bad in (["-c", "features.hooks=true"], ["--config", "features.plugins=true"], ["--disable", "x"], ["-c", "features.apps=true", "--enable", "x"]):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.codex(extra_args=bad)
        for refused in ("multi_agent_v2", "plugin_hooks", "remote_plugin", "plugin_sharing", "memories", "network_proxy", "computer_use", "browser_use",
                        "apps_mcp_path_override", "some_feature"):
            with self.assertRaises(ValueError, msg=refused):  # not on the (empty) reviewed allowlist
                self.codex(extra_args=["--enable", refused])
        enable_allowlist(self, "memories_x", "plugin_x")
        self.codex(extra_args=["--enable", "memories_x"])
        with self.assertRaises(ValueError):  # a name that suggests plugins stays refused even when someone lists it
            self.codex(extra_args=["--enable", "plugin_x"])
        self.assertEqual(ada.ENABLE_ALLOWLIST, ("memories_x", "plugin_x"))

    def test_a_codex_prompt_equal_to_a_subcommand_word_is_refused(self) -> None:
        for word in ("resume", "fork", "review", "help", " Review ", "HELP"):
            with self.assertRaises(ValueError, msg=word):
                self.codex(prompt=word)
        self.codex(prompt="review the change")
        self.claude(prompt="resume")  # Claude's prompt follows -p, so the word is only text

    def test_version_model_and_effort_are_plain(self) -> None:
        for kw in ({"cli_version": "  "}, {"model": "bad model"}, {"model": "m;rm"}, {"model": "a\nb"}, {"effort": "Medium"}, {"effort": "x y"}, {"effort": ""}):
            for build in (self.codex, self.claude):
                with self.assertRaises(ValueError, msg=str(kw)):
                    build(**kw)
        for good in ({"model": "vendor/model-1.5:beta"}, {"effort": "xhigh"}, {"effort": "low_2"}):
            self.codex(**good)

    def test_wildcards_in_unicode_and_broad_path_specifiers_are_refused(self) -> None:
        for bad in ("Bash(\uff0a)", "Bash(\u2217)", "Bash(\uff0a\uff0a)", "Read(/**)", "Edit(**)", "Read(~/**)", "Read(**/*)", "Read(/*)", "Write(.)", "Bash(git \u00e9)",
                    "Read(\\*)", "Edit( / ** )"):
            with self.assertRaises(ValueError, msg=bad):
                self.claude(allowed_tools=[bad])
        for good in ("Read(/src/**/*.rs)", "Bash(git status)", "Edit(/crates/kv-tables/**)", "Bash(cargo test *)"):
            self.claude(allowed_tools=[good])

    def test_pinned_scalars_and_the_prompt_are_checked_in_the_direct_constructor(self) -> None:
        for bad in ("1.0\nx", "1.0\r", "", "  ", "-1", "1.0\0"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.claude(cli_version=bad)
        self.claude(cli_version="2.1.3 (build 4)".replace("(", "").replace(")", ""))
        base = json.loads((FIX / "claude-settings.json").read_text())
        for family, agent in (("claude", ada.ClaudeCodeAgent), ("codex", ada.CodexAgent)):
            fix = json.loads((FIX / f"{family if family == 'codex' else 'claude'}-settings.json").read_text())
            direct = ada.PinnedSettings(**{**{k: (tuple(v) if isinstance(v, list) else v) for k, v in fix.items()}, "prompt": "  "})
            with self.assertRaises(ValueError, msg=family):
                agent(direct)
        self.assertTrue(base)

    def test_codex_failure_text_classification(self) -> None:
        c = ada.CodexAgent(settings("codex-settings.json"))
        for text in ("usage limit reached", "HTTP 429", "quota exceeded", "Too Many Requests", "rate-limit", "5-hour limit reached", "Rate Limit"):
            self.assertEqual(c.parse(json.dumps({"type": "turn.failed", "error": {"message": text}}).encode()), [{"kind": "rate_limit"}], text)
        self.assertEqual(c.parse(json.dumps({"type": "error", "message": "network connection reset"}).encode()), [{"kind": "network_failure"}])
        self.assertEqual(c.parse(json.dumps({"type": "error", "message": "bad schema"}).encode()), [])


class LauncherUsageWiringTest(CohortCase):
    """The terminal-usage cross-check as the launcher sees it (a stub that behaves like an adapter that cross-checks)."""

    def checked(self, status):
        class Checked(ada.StubAgent):
            cross_checks_usage = True

            def parse(self_, line):
                out = super().parse(line)
                if status and any(e["kind"] == "final_report" for e in out):
                    out.append({"kind": "usage_check", "status": status})
                return out
        return (Checked(), Checked())

    def run_with(self, status, **kw):
        return launcher.run_cohort(self.config(adapters=self.checked(status), **kw))

    def tokens(self, out):
        return [a["tokens"] for a in json.loads(Path(out["transcript"]).read_text())["agents"]]

    def test_a_confirmed_usage_is_measured(self) -> None:
        for t in self.tokens(self.run_with("ok")):
            self.assertEqual(t["output"], 250)

    def test_a_missing_or_incomplete_confirmation_is_not_measured_but_recordable(self) -> None:
        for status, name in ((None, "none"), ("incomplete", "inc")):
            for t in self.tokens(self.run_with(status, out_dir=str(self.tmp / f"o-{name}"))):
                self.assertEqual(t, {k: {"not_measured": True} for k in ("input", "cache_creation", "cache_read", "output")})

    def test_a_mismatch_leaves_the_cohort_unrecordable_with_a_record(self) -> None:
        with self.assertRaisesRegex(launcher.NotRecordable, "smaller"):
            self.run_with("mismatch")
        rec = json.loads((self.tmp / "out" / "abort-record.json").read_text())
        self.assertEqual(rec["kind"], "NotRecordable")
        self.assertIn(rec["agent_label"], rec["agent_labels"])
        self.assertFalse((self.tmp / "out" / "ledger.json").exists())


class RobustParsingTest(unittest.TestCase):
    DEEP = b"[" * 200_000 + b"]" * 200_000

    def test_a_deeply_nested_line_is_ignored_by_both_adapters(self) -> None:
        for a in (ada.ClaudeCodeAgent(settings("claude-settings.json")), ada.CodexAgent(settings("codex-settings.json")), ada.StubAgent()):
            self.assertEqual(a.parse(self.DEEP), [])
            self.assertEqual(a.parse(b'{"a":' * 5000), [])
        codex = ada.CodexAgent(settings("codex-settings.json"))
        self.assertEqual(codex.parse(json.dumps({"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": "[" * 100_000 + "]" * 100_000}}).encode()), [])

    def test_a_recursion_error_inside_the_message_text_is_caught(self) -> None:
        codex = ada.CodexAgent(settings("codex-settings.json"))
        line = json.dumps({"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": "{}"}}).encode()
        real, calls = ada.json.loads, []

        def second_call_overflows(text, *a, **kw):
            calls.append(1)
            if len(calls) == 2:
                raise RecursionError("simulated: a nested message")
            return real(text, *a, **kw)
        ada.json.loads = second_call_overflows
        try:
            self.assertEqual(codex.parse(line), [])
        finally:
            ada.json.loads = real
        self.assertEqual(len(calls), 2)

    def test_a_repeated_tool_use_id_is_one_call_and_a_repeated_item_id_is_one_call(self) -> None:
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        line = json.dumps({"type": "assistant", "message": {"id": "m", "usage": {}, "content": [{"type": "tool_use", "id": "t1", "name": "Edit"}]}}).encode()
        self.assertEqual([e["kind"] for e in a.parse(line) + a.parse(line)].count("tool_call"), 1)
        c = ada.CodexAgent(settings("codex-settings.json"))
        item = json.dumps({"type": "item.completed", "item": {"id": "i1", "type": "command_execution"}}).encode()
        self.assertEqual([e["kind"] for e in c.parse(item) + c.parse(item)].count("tool_call"), 1)
        other = json.dumps({"type": "item.completed", "item": {"id": "i2", "type": "reasoning"}}).encode()
        self.assertEqual(c.parse(other), [])

    def test_api_retry_branches(self) -> None:
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        retry = lambda **kw: json.dumps({"type": "system", "subtype": "api_retry", **kw}).encode()  # noqa: E731
        self.assertEqual(a.parse(retry(error="rate_limit")), [{"kind": "rate_limit"}])
        self.assertEqual(a.parse(retry(error="unknown", no_response={"waited_ms": 5})), [{"kind": "network_failure"}])
        self.assertEqual(a.parse(retry(error="server_error", error_status=500)), [])
        self.assertEqual(a.parse(retry(error="overloaded")), [{"kind": "rate_limit"}])
        self.assertEqual(a.parse(retry(error="unknown", error_status=429)), [{"kind": "rate_limit"}])
        self.assertEqual(a.parse(retry(error="unknown", error_status=529)), [{"kind": "rate_limit"}])

    def test_a_terminal_error_result_is_classified(self) -> None:
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        res = lambda **kw: json.dumps({"type": "result", **kw}).encode()  # noqa: E731
        self.assertEqual(real(a.parse(res(is_error=True, subtype="error_during_execution", result="API Error: 429 rate limit exceeded"))), [{"kind": "rate_limit"}])
        self.assertEqual(real(a.parse(res(is_error=True, result="Rate_Limit reached"))), [{"kind": "rate_limit"}])
        for text in ("usage limit reached", "Overloaded", "HTTP 529"):
            self.assertEqual(real(a.parse(res(is_error=True, result=text))), [{"kind": "rate_limit"}], text)
        for text in ("5-hour limit reached", "Too Many Requests", "rate-limit exceeded", "quota exhausted", "RATE_LIMIT"):
            self.assertEqual(real(a.parse(res(is_error=True, result=text))), [{"kind": "rate_limit"}], text)
        self.assertEqual(real(a.parse(res(is_error="true", result="usage limit reached"))), [{"kind": "rate_limit"}])  # a string flag counts
        self.assertEqual(real(a.parse(res(is_error=True, result="something else broke"))), [])
        self.assertEqual(real(a.parse(res(is_error=True, structured_output={"tasks": [], "files_changed": []}))), [])  # an error result is never a final report
        self.assertEqual(real(a.parse(res(is_error=False, result="rate limit is a topic here"))), [])

    def test_the_launcher_reader_survives_a_hostile_stream_from_a_real_adapter(self) -> None:
        # the reader catches anything: a parser that raises aborts the run (covered with the launcher), it never leaves a quiet dead thread
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        for line in (b"\xff" * 10, b"{" * 10, b'{"type": "assistant", "message": {"id": ["x"], "usage": {"input_tokens": "9"}, "content": [1, 2, null]}}'):
            a.parse(line)


class LaunchGateTest(CohortCase):
    def test_midrun_cap_cannot_be_enforced_for_codex(self) -> None:
        a = ada.CodexAgent(settings("codex-settings.json"))
        (self.tmp / "home" / ".codex").mkdir()
        (self.tmp / "home" / ".codex" / "auth.json").write_text("login state, never read")
        cfg = self.config(adapters=(a, ada.CodexAgent(settings("codex-settings.json"))), token_definition=launcher.TokenDefinition(["output"]), real_run_authorization="owner-record-1", real_run_gate=launcher.REAL_RUN_GATE, before_start=lambda c: None, observed_env_from_launcher=True)
        with self.assertRaisesRegex(launcher.LauncherError, "mid-run"):
            launcher.Cohort(cfg).check()
        wrong = self.config(adapters=(a, ada.CodexAgent(settings("codex-settings.json"))), token_definition=launcher.TokenDefinition(["input", "output"]), real_run_authorization="owner-record-1", real_run_gate=launcher.REAL_RUN_GATE, before_start=lambda c: None, observed_env_from_launcher=True)
        with self.assertRaisesRegex(launcher.LauncherError, "cannot measure"):
            launcher.Cohort(wrong).check()

    def test_real_adapters_are_gated_in_the_launcher_not_only_in_the_cli(self) -> None:
        (self.tmp / "home" / ".claude.json").write_text("login state, never read")
        a, b = ada.ClaudeCodeAgent(settings("claude-settings.json")), ada.ClaudeCodeAgent(settings("claude-settings.json"))
        with self.assertRaisesRegex(launcher.LauncherError, "NOT_RUN"):
            launcher.Cohort(self.config(adapters=(a, b))).check()
        launcher.Cohort(self.config(adapters=(a, b), real_run_authorization="owner-record-1", real_run_gate=launcher.REAL_RUN_GATE, before_start=lambda c: None, observed_env_from_launcher=True)).check()  # authorized, measurable, logged in: allowed to start
        with self.assertRaisesRegex(launcher.LauncherError, "NOT_RUN"):
            launcher.Cohort(self.config(adapters=(a, b), real_run_authorization="  ")).check()

    def test_run_command_refuses_every_non_stub_adapter_name(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in ("claude_code", "codex", "unknown", ""):
            cfg = Path(tmp.name) / "c.json"
            cfg.write_text(json.dumps({"adapter": name}))
            r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "run", "--config", str(cfg), "--token-components", "input,output", "--token-cap", "1000",
                                "--wall-cap-s", "1", "--checklist", "x", "--accept-partial-access-log", "no", "--out-dir", "x"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, name)
            self.assertIn("NOT_RUN", r.stderr, name)

    def test_real_adapters_can_never_be_mistaken_for_stubs(self) -> None:
        self.assertEqual(ada.ClaudeCodeAgent(settings("claude-settings.json")).evidence_class, "real_agent_run")
        self.assertEqual(ada.StubAgent().evidence_class, "simulated")


if __name__ == "__main__":
    unittest.main()
