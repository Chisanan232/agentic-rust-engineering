"""Tests of evaluation/harness/checklist.py: one scenario per rule, built in throwaway directories.

Secret-shaped and canary strings are assembled at run time so no tracked file holds one.
"""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("harness_checklist", REPO / "evaluation/harness/checklist.py")
cl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cl)  # type: ignore[union-attr]

CANARY = "ARE-CANARY-" + "0123456789abcdef"
SECRET = "sk" + "-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
RUN_DIR, TOOLCHAIN = "/runs/r1", "/toolchain"
LABELS = ("ag7k2m", "ag9x4p")
MODEL = "model-x.1"


def ledger_doc() -> dict:
    ev = [{"at": f"2026-12-10T09:0{i}:00Z", "type": "spawn", "agent_label": lb} for i, lb in enumerate(LABELS)]
    ev += [{"at": f"2026-12-10T09:1{i}:00Z", "type": "agent_exit", "agent_label": lb, "exit_code": 0,
            "final_report_seen": True} for i, lb in enumerate(LABELS)]
    return {"schema": "are.run-ledger/v1", "case_id": "case1", "cohort_id": "k7q2m9",
            "header": {"host_machine_class": "m", "load_average_at_start": 0.5, "cache_state": "cold"}, "events": ev}


def streams() -> dict[str, bytes]:
    return {lb: f"{{\"event\": \"stub\", \"agent\": \"{lb}\"}}\n".encode() for lb in LABELS}


def transcript_doc(raw: dict[str, bytes]) -> dict:
    agents = [{"agent_label": lb, "host_family": "claude_code", "cli_version": "1.0", "model_id": MODEL,
               "reasoning_effort": "low", "event_stream_sha256": cl.sha256(raw[lb]),
               "tokens": {"input": 1, "cache_creation": 0, "cache_read": 0, "output": 1}, "tool_calls": 3,
               "exit_reason": "completed", "final_report": {"tasks": [{"task_id": "T1", "claimed_state": "PASS"}],
                                                          "files_changed": ["src/lib.rs"]}} for lb in LABELS]
    return {"schema": "are.eval-team-transcript/v1", "case_id": "case1", "arm": "A", "evidence_class": "synthetic",
            "family": "claude_code", "cohort_id": "k7q2m9", "agents": agents, "integrated_head": "a" * 40,
            "started_at": "2026-12-10T09:00:00Z", "ended_at": "2026-12-10T09:20:00Z", "ledger_sha256": "0" * 64}


def valid_inputs() -> dict:
    raw = streams()
    cfg = {"model_id": MODEL, "tools": ["Bash", "Read"], "skills": [], "mcp_servers": [], "instruction_files": []}
    return {
        "ledger": ledger_doc(), "transcript": transcript_doc(raw), "streams": raw, "canary": CANARY + "\n",
        "produced": ["src/lib.rs"], "artifacts": {"src/lib.rs": b"pub fn a() {}\n"},
        "access": {"run_dir": RUN_DIR, "toolchain_roots": [TOOLCHAIN],
                   "accesses": [{"agent_label": LABELS[0], "path": RUN_DIR + "/clone/src/lib.rs"},
                                {"agent_label": LABELS[1], "path": TOOLCHAIN + "/bin/rustc"}]},
        "environment": {"allowlist": ["PATH", "HOME"], "observed": {lb: ["PATH", "HOME"] for lb in LABELS}},
        "effective": {"agents": {lb: dict(cfg) for lb in LABELS}},
        "pinned": {"model_id": MODEL, "tools": ["Read", "Bash"], "skills": []},
    }


def run_cli(inputs: dict, extra: list[str] | None = None, drop: tuple[str, ...] = ()) -> tuple[int, dict | None, str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        files: dict[str, Path] = {}

        def put(key: str, data: bytes | str | dict | list) -> Path:
            path = root / key
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, (dict, list)):
                data = json.dumps(data)
            path.write_bytes(data if isinstance(data, bytes) else data.encode())
            return path

        argv = ["check", "--ledger", str(put("ledger.json", inputs["ledger"])),
                "--transcript", str(put("transcript.json", inputs["transcript"]))]
        if "streams" not in drop:
            for lb, data in inputs["streams"].items():
                argv += ["--stream", str(put(f"s-{lb}", data))]
        for key, flag, name in (("canary", "--canary-file", "canary"), ("produced", "--produced-files", "produced.json"),
                                ("access", "--access-log", "access.json"), ("environment", "--environment", "env.json"),
                                ("effective", "--effective-config", "eff.json"), ("pinned", "--pinned-config", "pin.json")):
            if key not in drop and inputs.get(key) is not None:
                argv += [flag, str(put(name, inputs[key]))]
        if "artifacts" not in drop and inputs.get("artifacts") is not None:
            for rel, data in inputs["artifacts"].items():
                put(f"art/{rel}", data)
            (root / "art").mkdir(exist_ok=True)
            argv += ["--artifacts", str(root / "art")]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cl.main(argv + (extra or []))
        text = out.getvalue()
        return code, (json.loads(text) if text else None), err.getvalue() + text


def mutated(fn) -> dict:
    inputs = valid_inputs()
    fn(inputs)
    return inputs


def refresh_transcript(i: dict) -> None:
    i["transcript"] = transcript_doc(i["streams"])


def set_exit_reason(reason: str):
    def f(i):
        i["transcript"]["agents"][0]["exit_reason"] = reason
    return f


def add_event(event: dict):
    def f(i):
        i["ledger"]["events"].append({"at": "2026-12-10T09:15:00Z", **event})
    return f


def stream_with(text: str):
    def f(i):
        i["streams"][LABELS[0]] += text.encode()
        refresh_transcript(i)
    return f


def agent_exit_failed(i):
    for e in i["ledger"]["events"]:
        if e["type"] == "agent_exit" and e["agent_label"] == LABELS[0]:
            e.update(exit_code=1, final_report_seen=False)


def abnormal_but_reported(i):
    for e in i["ledger"]["events"]:
        if e["type"] == "agent_exit" and e["agent_label"] == LABELS[0]:
            e.update(exit_code=1, final_report_seen=True)


def cfg(key: str, value):
    def f(i):
        i["effective"]["agents"][LABELS[1]][key] = value
    return f


# name -> (mutator, expected result, expected reasons, expected exit)
SCENARIOS = {
    "valid": (lambda i: None, "harness_valid", [], 0),
    "human_intervention": (add_event({"type": "human_intervention", "agent_label": LABELS[0], "kind": "message"}),
                           "harness_invalid", ["human_intervention"], 1),
    "harness_stop_is_not_intervention": (add_event({"type": "stop_started_by_harness", "reason": "token_threshold"}),
                                         "harness_valid", [], 0),
    "owner_stop_is_not_intervention": (add_event({"type": "owner_stop"}), "harness_valid", [], 0),
    "abnormal_exit_ledger": (agent_exit_failed, "harness_invalid", ["abnormal_exit"], 1),
    "abnormal_exit_transcript": (set_exit_reason("abnormal_exit"), "harness_invalid", ["abnormal_exit"], 1),
    "nonzero_exit_with_report_is_valid": (abnormal_but_reported, "harness_valid", [], 0),
    "network_signal": (add_event({"type": "network_failure_signal", "agent_label": LABELS[1]}),
                       "harness_invalid", ["network_failure"], 1),
    "network_exit": (set_exit_reason("network_failure"), "harness_invalid", ["network_failure"], 1),
    "rate_limit_signal": (add_event({"type": "rate_limit_signal", "agent_label": LABELS[0]}),
                          "harness_invalid", ["rate_limit"], 1),
    "rate_limit_exit": (set_exit_reason("rate_limit"), "harness_invalid", ["rate_limit"], 1),
    "canary_in_stream": (stream_with(CANARY), "harness_invalid", ["canary_in_transcript"], 1),
    "canary_in_transcript_json": (lambda i: i["transcript"]["agents"][0].update(cli_version=CANARY),
                                  "harness_invalid", ["canary_in_transcript"], 1),
    "canary_in_file_name": (lambda i: i["produced"].append("notes/" + CANARY + ".txt"),
                            "harness_invalid", ["canary_in_file"], 1),
    "canary_in_artifact": (lambda i: i["artifacts"].update({"notes.md": CANARY.encode()}),
                           "harness_invalid", ["canary_in_file"], 1),
    "canary_allowed_exact_path": (lambda i: i["artifacts"].update(
        {cl.CANARY_ALLOWED_PATHS[0]: CANARY.encode()}), "harness_valid", [], 0),
    "canary_allowed_path_only_exact": (lambda i: i["artifacts"].update(
        {"copy/" + cl.CANARY_ALLOWED_PATHS[0]: CANARY.encode()}), "harness_invalid", ["canary_in_file"], 1),
    "access_outside_run_dir": (lambda i: i["access"]["accesses"].append(
        {"agent_label": LABELS[0], "path": "/etc/hosts"}), "harness_invalid", ["file_access_outside_run_dir"], 1),
    "access_dotdot_escape": (lambda i: i["access"]["accesses"].append(
        {"agent_label": LABELS[0], "path": RUN_DIR + "/../other/x"}), "harness_invalid", ["file_access_outside_run_dir"], 1),
    "access_prefix_lookalike": (lambda i: i["access"]["accesses"].append(
        {"agent_label": LABELS[0], "path": RUN_DIR + "2/x"}), "harness_invalid", ["file_access_outside_run_dir"], 1),
    "environment_extra_name": (lambda i: i["environment"]["observed"][LABELS[0]].append("OPENAI_API_KEY"),
                               "harness_invalid", ["environment_allowlist_violation"], 1),
    "config_wrong_model": (cfg("model_id", "other-model"), "harness_invalid", ["effective_configuration_mismatch"], 1),
    "config_extra_tool": (cfg("tools", ["Bash", "Read", "WebFetch"]), "harness_invalid",
                          ["effective_configuration_mismatch"], 1),
    "config_skill_present": (cfg("skills", ["rust"]), "harness_invalid", ["effective_configuration_mismatch"], 1),
    "config_mcp_server": (cfg("mcp_servers", ["srv"]), "harness_invalid", ["effective_configuration_mismatch"], 1),
    "config_instruction_file": (cfg("instruction_files", ["CLAUDE.md"]), "harness_invalid",
                                ["effective_configuration_mismatch"], 1),
    "secret_in_stream": (stream_with("token " + SECRET), "stop", ["secret_in_log"], 3),
    "secret_in_artifact": (lambda i: i["artifacts"].update({"log.txt": ("x=" + SECRET).encode()}),
                           "stop", ["secret_in_log"], 3),
    "secret_wins_over_other_reasons": (lambda i: (stream_with(SECRET)(i), set_exit_reason("rate_limit")(i)),
                                       "stop", ["secret_in_log", "rate_limit"], 3),
    "two_reasons": (lambda i: (set_exit_reason("rate_limit")(i), agent_exit_failed(i)),
                    "harness_invalid", ["abnormal_exit", "rate_limit"], 1),
}


class ScenarioTest(unittest.TestCase):
    def test_every_scenario(self) -> None:
        for name, (fn, result, reasons, code) in SCENARIOS.items():
            with self.subTest(name):
                got_code, out, _ = run_cli(mutated(fn))
                self.assertEqual((got_code, out["result"], out["reasons"]), (code, result, reasons))

    def test_reasons_come_from_the_ledger_schema_set(self) -> None:
        schema = json.loads((REPO / "schemas/run-ledger.v1.json").read_text())
        enum = schema["$defs"]["checklist_result_event"]["properties"]["reasons"]["items"]["enum"]
        self.assertEqual(sorted(cl.REASONS), sorted(enum))
        for fn, *_ in SCENARIOS.values():
            code, out, _ = run_cli(mutated(fn))
            self.assertTrue(set(out["reasons"]) <= set(enum))

    def test_ledger_event_shape_and_stop_stays_schema_valid(self) -> None:
        _, ok, _ = run_cli(valid_inputs())
        self.assertEqual(ok["ledger_event"], {"type": "checklist_result", "checklist_version": cl.VERSION,
                                              "result": "harness_valid", "reasons": []})
        _, stop, _ = run_cli(mutated(stream_with(SECRET)))
        self.assertEqual(stop["ledger_event"]["result"], "harness_invalid")
        self.assertEqual(stop["ledger_event"]["reasons"], ["secret_in_log"])

    def test_output_never_echoes_canary_secret_or_paths(self) -> None:
        def both(i):
            stream_with(CANARY + SECRET)(i)
            i["access"]["accesses"].append({"agent_label": LABELS[0], "path": "/etc/private-name"})
        _, out, text = run_cli(mutated(both))
        for needle in (CANARY, SECRET, "private-name", RUN_DIR):
            self.assertNotIn(needle, text)

    def test_checklist_ignores_a_recorded_checklist_event(self) -> None:
        def recorded(i):
            i["ledger"]["events"].append({"at": "2026-12-10T09:30:00Z", "type": "checklist_result",
                                          "checklist_version": "old", "result": "harness_invalid",
                                          "reasons": ["rate_limit"]})
        code, out, _ = run_cli(mutated(recorded))
        self.assertEqual((code, out["result"]), (0, "harness_valid"))


class UnverifiableTest(unittest.TestCase):
    """Missing evidence is never a pass (decision recorded in the module docstring)."""

    CASES = {
        "access": "file_access", "environment": "environment", "effective": "effective_configuration",
        "pinned": "effective_configuration", "canary": "canary_in_transcript", "produced": None,
        "artifacts": "canary_in_file", "streams": "secret_in_log",
    }

    def test_each_missing_evidence_is_unverifiable(self) -> None:
        for dropped in ("access", "environment", "effective", "canary", "artifacts", "streams"):
            with self.subTest(dropped):
                inputs = valid_inputs()
                if dropped == "effective":
                    inputs["pinned"] = None
                    inputs["effective"] = None
                code, out, _ = run_cli(inputs, drop=(dropped,))
                self.assertEqual((code, out["result"], out["reasons"]), (4, "unverifiable", []))
                self.assertIsNone(out["ledger_event"])
                self.assertIn(self.CASES[dropped], out["not_checkable"])

    def test_a_found_reason_outranks_missing_evidence(self) -> None:
        code, out, _ = run_cli(mutated(set_exit_reason("rate_limit")), drop=("access",))
        self.assertEqual((code, out["result"], out["reasons"]), (1, "harness_invalid", ["rate_limit"]))
        self.assertIn("file_access", out["not_checkable"])

    def test_agent_missing_from_environment_report_is_not_checkable(self) -> None:
        def f(i):
            del i["environment"]["observed"][LABELS[1]]
        code, out, _ = run_cli(mutated(f))
        self.assertEqual((code, out["result"]), (4, "unverifiable"))

    def test_agent_missing_from_configuration_report_is_not_checkable(self) -> None:
        def f(i):
            del i["effective"]["agents"][LABELS[1]]
        code, out, _ = run_cli(mutated(f))
        self.assertEqual((code, out["result"]), (4, "unverifiable"))


class InputErrorTest(unittest.TestCase):
    def expect_error(self, fn) -> None:
        code, out, text = run_cli(mutated(fn))
        self.assertEqual(code, 2, text)
        self.assertIsNone(out)

    def test_stream_matching_no_agent(self) -> None:
        self.expect_error(lambda i: i["streams"].update({LABELS[0]: b"tampered"}))

    def test_scorer_record_is_refused(self) -> None:
        self.expect_error(lambda i: i["transcript"].update(schema="are.scorer-record/v1"))

    def test_cohort_mismatch(self) -> None:
        self.expect_error(lambda i: i["ledger"].update(cohort_id="zzzzzz"))

    def test_ledger_names_unknown_agent(self) -> None:
        self.expect_error(add_event({"type": "spawn", "agent_label": "ag0000"}))

    def test_short_canary(self) -> None:
        self.expect_error(lambda i: i.update(canary="abc\n"))

    def test_relative_access_path(self) -> None:
        self.expect_error(lambda i: i["access"]["accesses"].append({"agent_label": LABELS[0], "path": "rel/x"}))

    def test_effective_without_pinned(self) -> None:
        self.expect_error(lambda i: i.update(pinned=None))

    def test_missing_file(self) -> None:
        self.assertEqual(cl.main(["check", "--ledger", "nope.json", "--transcript", "nope2.json"]), 2)

    def test_usage_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cl.main(["check"]), 2)

    def test_out_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.json"
            target.write_text("keep")
            code, _, _ = run_cli(valid_inputs(), extra=["--out", str(target)])
            self.assertEqual((code, target.read_text()), (2, "keep"))


class VerifyRecordedTest(unittest.TestCase):
    def recorded(self, result: str, reasons: list[str]):
        def f(i):
            i["ledger"]["events"].append({"at": "2026-12-10T09:30:00Z", "type": "checklist_result",
                                          "checklist_version": cl.VERSION, "result": result, "reasons": reasons})
        return f

    def test_matching_record(self) -> None:
        code, out, _ = run_cli(mutated(self.recorded("harness_valid", [])), extra=["--verify-recorded"])
        self.assertEqual((code, out["recorded_matches"]), (0, True))

    def test_record_that_hides_a_reason(self) -> None:
        def f(i):
            set_exit_reason("rate_limit")(i)
            self.recorded("harness_valid", [])(i)
        code, out, _ = run_cli(mutated(f), extra=["--verify-recorded"])
        self.assertEqual((code, out["recorded_matches"]), (1, False))

    def test_record_order_of_reasons_does_not_matter(self) -> None:
        def f(i):
            set_exit_reason("rate_limit")(i)
            agent_exit_failed(i)
            self.recorded("harness_invalid", ["rate_limit", "abnormal_exit"])(i)
        code, out, _ = run_cli(mutated(f), extra=["--verify-recorded"])
        self.assertEqual((code, out["recorded_matches"], out["reasons"]), (1, True, ["abnormal_exit", "rate_limit"]))

    def test_valid_but_unrecorded_fails_verification(self) -> None:
        code, out, _ = run_cli(valid_inputs(), extra=["--verify-recorded"])
        self.assertEqual((code, out["recorded_matches"]), (1, False))


class OnDiskFixtureTest(unittest.TestCase):
    """The stored valid cohort is what the builder produces, and the CLI accepts it from disk."""

    DIR = REPO / "evaluation/harness/fixtures/checklist/valid"

    def test_stored_cohort_matches_builder_and_is_valid(self) -> None:
        inputs = valid_inputs()
        for name, doc in (("ledger.json", inputs["ledger"]), ("transcript.json", inputs["transcript"]),
                          ("access-log.json", inputs["access"]), ("environment.json", inputs["environment"]),
                          ("effective-config.json", inputs["effective"]), ("pinned-config.json", inputs["pinned"])):
            self.assertEqual(json.loads((self.DIR / name).read_text()), doc, name)
        for lb in LABELS:
            self.assertEqual((self.DIR / f"stream-{lb}.jsonl").read_bytes(), inputs["streams"][lb])
        self.assertEqual((self.DIR / "canary.txt").read_text(), inputs["canary"])
        self.assertEqual((self.DIR / "produced-files.json").read_text().strip(), json.dumps(inputs["produced"]))
        out = io.StringIO()
        argv = ["check", "--ledger", str(self.DIR / "ledger.json"), "--transcript", str(self.DIR / "transcript.json"),
                "--canary-file", str(self.DIR / "canary.txt"), "--produced-files", str(self.DIR / "produced-files.json"),
                "--artifacts", str(self.DIR / "artifacts"), "--access-log", str(self.DIR / "access-log.json"),
                "--environment", str(self.DIR / "environment.json"),
                "--effective-config", str(self.DIR / "effective-config.json"),
                "--pinned-config", str(self.DIR / "pinned-config.json")]
        for lb in LABELS:
            argv += ["--stream", str(self.DIR / f"stream-{lb}.jsonl")]
        with contextlib.redirect_stdout(out):
            self.assertEqual(cl.main(argv), 0)
        self.assertEqual(json.loads(out.getvalue())["result"], "harness_valid")


class FrozenScriptTest(unittest.TestCase):
    def test_version_command_reports_self_hash(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cl.main(["version"]), 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["checklist_version"], cl.VERSION)
        self.assertEqual(doc["checklist_sha256"], cl.sha256((REPO / "evaluation/harness/checklist.py").read_bytes()))
        self.assertRegex(doc["checklist_sha256"], r"^[0-9a-f]{64}$")

    def test_check_output_carries_the_same_hash(self) -> None:
        _, out, _ = run_cli(valid_inputs())
        self.assertEqual(out["checklist_sha256"], cl.self_hash())

    def test_no_network_subprocess_or_score_access(self) -> None:
        source = (REPO / "evaluation/harness/checklist.py").read_text()
        imports = set(re.findall(r"^(?:import|from) ([A-Za-z_]+)", source, re.M))
        self.assertFalse(imports & {"subprocess", "socket", "urllib", "http", "requests", "ssl", "shutil"})

    def test_deterministic(self) -> None:
        a = run_cli(valid_inputs())[1]
        b = run_cli(valid_inputs())[1]
        self.assertEqual(a, b)


class MutationTest(unittest.TestCase):
    """Deleting any rule must change at least one scenario outcome, so every rule is pinned by a test."""

    def outcomes(self) -> dict[str, tuple]:
        return {name: tuple((lambda r: (r[0], r[1]["result"], tuple(r[1]["reasons"])))(run_cli(mutated(fn))))
                for name, (fn, *_) in SCENARIOS.items()}

    def test_every_rule_is_pinned(self) -> None:
        baseline = self.outcomes()
        original_rules, original_secret = list(cl.RULES), cl.SECRET_RULE
        always_pass = lambda ctx: cl.PASS
        try:
            for index, (name, reason, _) in enumerate(original_rules):
                with self.subTest(name):
                    cl.RULES[:] = original_rules[:index] + [(name, reason, always_pass)] + original_rules[index + 1:]
                    self.assertNotEqual(self.outcomes(), baseline, f"deleting rule {name} changed nothing")
            cl.RULES[:] = original_rules
            with self.subTest("secret_in_log"):
                cl.SECRET_RULE = (original_secret[0], original_secret[1], always_pass)
                self.assertNotEqual(self.outcomes(), baseline)
        finally:
            cl.RULES[:] = original_rules
            cl.SECRET_RULE = original_secret

    def test_every_reason_has_a_rule(self) -> None:
        covered = {reason for _, reason, _ in cl.RULES} | {cl.SECRET_RULE[1]}
        self.assertEqual(covered, set(cl.REASONS))

    def test_every_secret_shape_is_pinned(self) -> None:
        samples = {
            "api_key_prefix": SECRET, "github_token": "gh" + "p_" + "a" * 36,
            "github_fine_grained": "github" + "_pat_" + "a" * 45, "aws_access_key": "AK" + "IA" + "A" * 16,
            "google_api_key": "AI" + "za" + "a" * 35, "slack_token": "xo" + "xb-" + "1" * 12,
            "private_key_block": "-----BEGIN RSA PRIV" + "ATE KEY-----",
            "bearer_token": "Bear" + "er " + "a" * 30,
            "jwt": "ey" + "J" + "a" * 10 + ".ey" + "J" + "a" * 10 + "." + "a" * 10,
            "credential_assignment": "api_" + "key = " + "a" * 24,
        }
        self.assertEqual(set(samples), {n for n, _ in cl.SECRET_PATTERNS})
        for name, text in samples.items():
            with self.subTest(name):
                self.assertTrue(any(n == name and rx.search(text.encode()) for n, rx in cl.SECRET_PATTERNS))

    def test_plain_text_is_not_a_secret(self) -> None:
        text = b"The token budget is 42500 and the api key is stored by the host login."
        self.assertFalse(any(rx.search(text) for _, rx in cl.SECRET_PATTERNS))


if __name__ == "__main__":
    unittest.main()
