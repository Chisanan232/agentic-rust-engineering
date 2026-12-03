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


def events(adapter, name: str) -> list[dict]:
    out = []
    for line in (FIX / name).read_bytes().splitlines():
        out += adapter.parse(line)
    return out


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

    def test_init_config_lacks_instruction_files_so_the_check_stays_open(self) -> None:
        init = self.ev[0]
        self.assertEqual(init["config"], {"model_id": "model-under-test", "tools": ["Read", "Edit", "Bash"], "skills": [], "mcp_servers": []})
        with self.assertRaises(ValueError):
            launcher.col.effective_config({"ag7k2m": init["config"]})

    def test_usage_per_message_id_missing_components_are_none(self) -> None:
        usage = [e for e in self.ev if e["kind"] == "usage"]
        self.assertEqual([u["id"] for u in usage], ["msg_01", "msg_01", "msg_02", "msg_03"])
        self.assertEqual(usage[2]["components"], {"input": 80, "cache_creation": 0, "cache_read": 4000, "output": 55})  # unknown field tolerated
        self.assertEqual(usage[3]["components"], {"input": 50, "cache_creation": None, "cache_read": None, "output": 20})

    def test_counting_once_per_message_id_in_the_launcher_accounting(self) -> None:
        calls = {}
        for e in self.ev:
            if e["kind"] == "usage":
                calls[e["id"]] = e["components"]  # the launcher's rule: a repeated id replaces
        self.assertEqual(len(calls), 3)
        self.assertEqual(launcher.TokenDefinition(["input", "output"]).total([c for c in calls.values() if None not in (c["input"], c["output"])]), 120 + 30 + 80 + 55 + 50 + 20)

    def test_tool_use_counted_once_and_rate_limit_retry_noted(self) -> None:
        kinds = [e["kind"] for e in self.ev]
        self.assertEqual(kinds.count("tool_call"), 2)
        self.assertEqual(kinds.count("rate_limit"), 1)

    def test_final_report_from_structured_output_only(self) -> None:
        reports = [e for e in self.ev if e["kind"] == "final_report"]
        self.assertEqual(reports[0]["report"]["tasks"], [{"task_id": "T2", "claimed_state": "PASS"}])
        a = ada.ClaudeCodeAgent(settings("claude-settings.json"))
        self.assertEqual(a.parse(b'{"type":"result","subtype":"success","result":"{\\"tasks\\":[]}"}'), [])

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
        self.assertEqual(usage[0]["components"], {"input": 900, "cache_read": 300, "output": 200, "cache_creation": None})

    def test_definitions_that_need_an_unreported_component_are_refused(self) -> None:
        self.assertFalse(launcher.TokenDefinition(["cache_creation"]).components <= self.adapter.measurable_components)
        self.assertFalse(self.adapter.reports_usage_during_run)

    def test_tool_item_counted_once_and_report_from_the_last_message(self) -> None:
        kinds = [e["kind"] for e in self.ev]
        self.assertEqual((kinds.count("tool_call"), kinds.count("final_report")), (1, 1))

    def test_failures_are_classified_without_storing_the_message(self) -> None:
        got = [e["kind"] for e in events(ada.CodexAgent(settings("codex-settings.json")), "codex-failure-events.jsonl")]
        self.assertEqual(got, ["rate_limit", "network_failure"])


class LaunchGateTest(CohortCase):
    def test_midrun_cap_cannot_be_enforced_for_codex(self) -> None:
        a = ada.CodexAgent(settings("codex-settings.json"))
        cfg = self.config(adapters=(a, ada.CodexAgent(settings("codex-settings.json"))), token_definition=launcher.TokenDefinition(["input", "output"]))
        with self.assertRaisesRegex(launcher.LauncherError, "mid-run"):
            launcher.Cohort(cfg).check()

    def test_real_adapters_can_never_be_mistaken_for_stubs(self) -> None:
        self.assertEqual(ada.ClaudeCodeAgent(settings("claude-settings.json")).evidence_class, "real_agent_run")
        self.assertEqual(ada.StubAgent().evidence_class, "simulated")


if __name__ == "__main__":
    unittest.main()
