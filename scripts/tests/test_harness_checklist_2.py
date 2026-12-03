"""Tests of evaluation/harness/checklist_2.py (checklist-2): every checklist-1 scenario unchanged, plus the cap-stop exemption.

The scenario helpers of test_harness_checklist.py are loaded as a second module instance whose checklist module is checklist-2, so
checklist-1 and its own tests are untouched.
"""
from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "evaluation" / "harness"
CHECKLIST_1_SHA256 = "db458819c0063f76eff96b317afe9671f33b806e56608ca9ae32ba1f1c37e5d2"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


cl2 = _load("harness_checklist_2_under_test", HARNESS / "checklist_2.py")
base = _load("checklist_scenarios_for_2", REPO / "scripts" / "tests" / "test_harness_checklist.py")
base.cl = cl2  # the helpers' run_cli and valid_inputs now drive checklist-2
LABELS, CANARY, SECRET = base.LABELS, base.CANARY, base.SECRET
NEG = -15  # SIGTERM, as the launcher records a process it stopped


def cap_stop(index: int = 0, kind: str = "token", code: int = NEG, stop: str | None = "default", keep_report: bool = False):
    """The harness stopped agent `index` at a cap: cap exit reason, a negative exit status, no final report, the matching stop event."""
    reason, stop_reason = ("token_cap", "token_threshold") if kind == "token" else ("time_cap", "time_limit")

    def f(i):
        agent = i["transcript"]["agents"][index]
        agent["exit_reason"] = reason
        if not keep_report:
            agent.pop("final_report", None)
        for e in i["ledger"]["events"]:
            if e["type"] == "agent_exit" and e["agent_label"] == LABELS[index]:
                e.update(exit_code=code, final_report_seen=keep_report)
        chosen = stop_reason if stop == "default" else stop
        if chosen:
            i["ledger"]["events"].append({"at": "2026-12-10T09:15:00Z", "type": "stop_started_by_harness", "reason": chosen})
    return f


def compose(*fns):
    def f(i):
        for fn in fns:
            fn(i)
    return f


def outcome(fn):
    code, doc, _ = base.run_cli(base.mutated(fn))
    return code, doc["result"], doc["reasons"]


class Checklist2Test(unittest.TestCase):
    def test_the_version_label_and_hash(self) -> None:
        self.assertEqual(cl2.VERSION, "checklist-2")
        self.assertEqual(cl2.self_hash(), cl2.sha256((HARNESS / "checklist_2.py").read_bytes()))
        self.assertNotEqual(cl2.self_hash(), CHECKLIST_1_SHA256)

    def test_checklist_1_stays_frozen(self) -> None:
        data = (HARNESS / "checklist.py").read_bytes()
        self.assertEqual(cl2.sha256(data), CHECKLIST_1_SHA256)
        self.assertIn(b'VERSION = "checklist-1"', data)

    def test_every_checklist_1_scenario_has_the_same_outcome(self) -> None:
        for name, (fn, result, reasons, code) in base.SCENARIOS.items():
            with self.subTest(name):
                got_code, doc, _ = base.run_cli(base.mutated(fn))
                self.assertEqual((got_code, doc["result"], doc["reasons"]), (code, result, reasons))

    def test_a_token_cap_stop_is_valid(self) -> None:
        self.assertEqual(outcome(cap_stop(0, "token")), (0, "harness_valid", []))
        self.assertEqual(outcome(cap_stop(1, "token")), (0, "harness_valid", []))

    def test_a_time_cap_stop_is_valid(self) -> None:
        self.assertEqual(outcome(cap_stop(0, "time")), (0, "harness_valid", []))

    def test_both_agents_stopped_at_the_cap_is_valid(self) -> None:
        self.assertEqual(outcome(compose(cap_stop(0, "token", stop=None), cap_stop(1, "token"))), (0, "harness_valid", []))

    def test_the_exemption_needs_every_condition(self) -> None:
        invalid = (1, "harness_invalid", ["abnormal_exit"])
        cases = {
            "no stop event": cap_stop(0, "token", stop=None),
            "stop event of the other cap": cap_stop(0, "token", stop="time_limit"),
            "time cap with the token stop": cap_stop(0, "time", stop="token_threshold"),
            "positive exit status": cap_stop(0, "token", code=1),
            "exit status 137 as a plain number": cap_stop(0, "token", code=137),
        }
        for name, fn in cases.items():
            with self.subTest(name):
                self.assertEqual(outcome(fn), invalid)

    def test_a_crashed_agent_beside_a_cap_stopped_peer_stays_invalid(self) -> None:
        def crash_peer(i):
            i["transcript"]["agents"][1]["exit_reason"] = "abnormal_exit"
            i["transcript"]["agents"][1].pop("final_report", None)
            for e in i["ledger"]["events"]:
                if e["type"] == "agent_exit" and e["agent_label"] == LABELS[1]:
                    e.update(exit_code=1, final_report_seen=False)
        self.assertEqual(outcome(compose(cap_stop(0, "token"), crash_peer)), (1, "harness_invalid", ["abnormal_exit"]))
        self.assertEqual(outcome(compose(crash_peer, cap_stop(0, "token"))), (1, "harness_invalid", ["abnormal_exit"]))

    def test_a_crashed_peer_with_a_negative_status_but_no_cap_reason_stays_invalid(self) -> None:
        def killed_peer(i):
            i["transcript"]["agents"][1].pop("final_report", None)
            for e in i["ledger"]["events"]:
                if e["type"] == "agent_exit" and e["agent_label"] == LABELS[1]:
                    e.update(exit_code=-9, final_report_seen=False)
        self.assertEqual(outcome(compose(cap_stop(0, "token"), killed_peer)), (1, "harness_invalid", ["abnormal_exit"]))

    def test_a_second_agent_exit_event_defeats_the_exemption(self) -> None:
        def twice(i):
            i["ledger"]["events"].append({"at": "2026-12-10T09:16:00Z", "type": "agent_exit", "agent_label": LABELS[0], "exit_code": 1, "final_report_seen": False})
        self.assertEqual(outcome(compose(cap_stop(0, "token"), twice)), (1, "harness_invalid", ["abnormal_exit"]))

    def test_a_malformed_stop_event_or_exit_reason_exempts_nobody(self) -> None:
        def forged(stop_event: dict, exit_reason: object = "completed"):
            def f(i):
                agent = i["transcript"]["agents"][0]
                agent["exit_reason"] = exit_reason
                agent.pop("final_report", None)
                for e in i["ledger"]["events"]:
                    if e["type"] == "agent_exit" and e["agent_label"] == LABELS[0]:
                        e.update(exit_code=NEG, final_report_seen=False)
                i["ledger"]["events"].append({"at": "2026-12-10T09:15:00Z", "type": "stop_started_by_harness", **stop_event})
            return f
        cases = {
            "null reason": forged({"reason": None}),
            "missing reason": forged({}),
            "number reason": forged({"reason": 5}),
            "list reason": forged({"reason": ["token_threshold"]}),
            "dict reason": forged({"reason": {"a": 1}}),
            "completed exit reason, real stop reason": forged({"reason": "token_threshold"}),
            "null exit reason, null stop reason": forged({"reason": None}, None),
            "list exit reason": forged({"reason": "token_threshold"}, ["token_cap"]),
            "token cap exit reason, null stop reason": forged({"reason": None}, "token_cap"),
            "token cap exit reason, time stop reason": forged({"reason": "time_limit"}, "token_cap"),
        }
        for name, fn in cases.items():
            with self.subTest(name):
                code, doc, _ = base.run_cli(base.mutated(fn))
                self.assertNotEqual(code, 0, name)  # never harness_valid
                if doc is not None:
                    self.assertNotEqual(doc["result"], "harness_valid", name)
                    self.assertIn("abnormal_exit", doc["reasons"], name)

    def test_two_stop_events_are_ambiguous(self) -> None:
        other = base.add_event({"type": "stop_started_by_harness", "reason": "time_limit"})
        # Nothing else is wrong, so nothing is exempted and the result is not a pass.
        code, doc, _ = base.run_cli(base.mutated(compose(base.add_event({"type": "stop_started_by_harness", "reason": "token_threshold"}), other)))
        self.assertEqual((code, doc["result"]), (4, "unverifiable"))
        # A signal-stopped agent is not exempted either: invalid.
        self.assertEqual(outcome(compose(cap_stop(0, "token"), other)), (1, "harness_invalid", ["abnormal_exit"]))

    def test_a_cap_reason_with_status_zero_and_no_stop_event_is_not_an_abnormal_exit_here(self) -> None:
        # Status 0 is not abnormal in either checklist; the runner rejects it (trio-cap-exit-without-stop).
        self.assertEqual(outcome(cap_stop(0, "token", code=0, stop=None)), (0, "harness_valid", []))

    def test_the_other_rules_still_fire_for_a_cap_stopped_agent(self) -> None:
        scenarios = {
            "canary in its stream": (compose(base.stream_with(CANARY), cap_stop(0)), ["canary_in_transcript"], 1),
            "canary in a file": (compose(cap_stop(0), lambda i: i["artifacts"].update({"n.md": CANARY.encode()})), ["canary_in_file"], 1),
            "network signal": (compose(cap_stop(0), base.add_event({"type": "network_failure_signal", "agent_label": LABELS[0]})), ["network_failure"], 1),
            "rate limit signal": (compose(cap_stop(0), base.add_event({"type": "rate_limit_signal", "agent_label": LABELS[0]})), ["rate_limit"], 1),
            "human intervention": (compose(cap_stop(0), base.add_event({"type": "human_intervention", "agent_label": LABELS[0], "kind": "message"})),
                                   ["human_intervention"], 1),
            "access outside the run directory": (compose(cap_stop(0), lambda i: i["access"]["accesses"].append({"agent_label": LABELS[0], "path": "/etc/hosts"})),
                                                 ["file_access_outside_run_dir"], 1),
            "environment name": (compose(cap_stop(0), lambda i: i["environment"]["observed"][LABELS[0]].append("OPENAI_API_KEY")),
                                 ["environment_allowlist_violation"], 1),
            "configuration": (compose(cap_stop(0), base.cfg("model_id", "other")), ["effective_configuration_mismatch"], 1),
            "rate limit exit reason": (compose(cap_stop(0), base.set_exit_reason("rate_limit")), ["abnormal_exit", "rate_limit"], 1),  # no longer a cap exit: both findings
        }
        for name, (fn, reasons, code) in scenarios.items():
            with self.subTest(name):
                got = outcome(fn)
                self.assertEqual((got[0], got[1]), (code, "harness_invalid"), name)
                self.assertEqual(got[2], reasons, name)

    def test_a_secret_in_the_stream_of_a_cap_stopped_agent_still_stops_the_experiment(self) -> None:
        code, doc, _ = base.run_cli(base.mutated(compose(base.stream_with(SECRET), cap_stop(0))))
        self.assertEqual((code, doc["result"]), (3, "stop"))

    def test_checklist_1_still_calls_a_cap_stop_invalid(self) -> None:
        cl1 = _load("harness_checklist_1_for_comparison", HARNESS / "checklist.py")
        base.cl = cl1
        try:
            code, doc, _ = base.run_cli(base.mutated(cap_stop(0, "token")))
        finally:
            base.cl = cl2
        self.assertEqual((code, doc["result"], doc["reasons"]), (1, "harness_invalid", ["abnormal_exit"]))

    def test_no_network_subprocess_or_score_access(self) -> None:
        imports = set(re.findall(r"^(?:import|from) ([A-Za-z_]+)", (HARNESS / "checklist_2.py").read_text(), re.M))
        self.assertFalse(imports & {"subprocess", "socket", "urllib", "http", "requests", "ssl", "shutil"})

    def test_the_check_output_names_checklist_2_and_its_hash(self) -> None:
        _, doc, _ = base.run_cli(base.valid_inputs())
        self.assertEqual((doc["checklist_version"], doc["checklist_sha256"]), ("checklist-2", cl2.self_hash()))
        self.assertEqual(doc["ledger_event"]["checklist_version"], "checklist-2")


if __name__ == "__main__":
    unittest.main()
