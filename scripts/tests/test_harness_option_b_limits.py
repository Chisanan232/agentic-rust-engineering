"""Tests of the proposed Option B limits profile (two token limits, either stops the run) and of the guarantee that merging it changes nothing.

No real CLI is started and no token is spent: the same stub-backed gate as test_harness_real_run.py. Option B is refused under the subscription login unless the owner-approved
set names it (it is accepted only as the pair api + option_b, see test_harness_api_billing.py), so most tests patch that set; `test_option_b_is_refused_while_it_is_not_approved` does not, and is the merge-safety test.
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

import test_harness_real_run as base

rr, launcher, col = base.rr, base.launcher, base.col

# One event per list item: what the first stub agent reports as one usage event (the other agent stays silent).
EMIT_EVENTS = """import json, sys, time
events, delay = json.loads(sys.argv[1]), float(sys.argv[3])
print(json.dumps({"event": "init", "config": {"model_id": "claude-test-model-1", "tools": ["Edit", "Bash", "StructuredOutput"], "skills": [], "mcp_servers": [], "instruction_files": [], "env_names": ["PATH"]}}), flush=True)
if int(sys.argv[2]):
    for i, ev in enumerate(events):
        print(json.dumps({"event": "usage", "id": "m%d" % i, "input": ev.get("input", 0), "cache_creation": ev.get("cache_creation", 0),
                          "cache_read": ev.get("cache_read", 0), "output": ev.get("output", 0)}), flush=True)
        time.sleep(delay)
time.sleep(300)
"""

PRIMARY = base.rr.OPTION_B_PRIMARY
BACKSTOP = base.rr.OPTION_B_BACKSTOP


def b_doc(case: base.GateCase, **over) -> dict:
    doc = case.auth_doc(token_components=list(PRIMARY["components"]), token_cap=PRIMARY["cap"], stop_threshold=PRIMARY["stop"],
                        backstop_components=list(BACKSTOP["components"]), backstop_cap=BACKSTOP["cap"], backstop_stop_threshold=BACKSTOP["stop"],
                        limits_profile=rr.OPTION_B)
    doc.update(over)
    return doc


def approved(*names: str):
    return mock.patch.object(rr, "OWNER_APPROVED_LIMIT_PROFILES", frozenset({rr.DEFAULT_LIMITS_PROFILE, *names}))


def call(**c: int) -> dict:
    return {"input": 0, "cache_creation": 0, "cache_read": 0, "output": 0, **c}


def two_limit_cfg(**over) -> types.SimpleNamespace:
    cfg = dict(token_definition=launcher.TokenDefinition(list(PRIMARY["components"])), token_cap=PRIMARY["cap"], primary_stop=PRIMARY["stop"],
               backstop_definition=launcher.TokenDefinition(list(BACKSTOP["components"])), backstop_cap=BACKSTOP["cap"], backstop_stop=BACKSTOP["stop"],
               backstop_max_stop_percent=85)  # the launcher's default allowance
    cfg.update(over)
    return types.SimpleNamespace(**cfg)


def limits_of(cfg, calls):
    return launcher.Cohort.limits_of(types.SimpleNamespace(cfg=cfg), calls)


class ConstantsTest(unittest.TestCase):
    def test_the_proposed_numbers_are_the_ones_named_and_the_primary_is_exactly_85_percent(self) -> None:
        self.assertEqual((PRIMARY["cap"], PRIMARY["stop"], PRIMARY["components"]), (100_000, 85_000, ("cache_creation", "input", "output")))
        self.assertEqual((BACKSTOP["cap"], BACKSTOP["stop"]), (450_000, 380_000))
        self.assertEqual(tuple(sorted(BACKSTOP["components"])), rr.APPROVED["components"])
        self.assertEqual(PRIMARY["cap"] * 85, PRIMARY["stop"] * 100)  # integer arithmetic, no rounding
        self.assertLessEqual(BACKSTOP["stop"] * 100, BACKSTOP["cap"] * 85)  # 380,000 is below 85% of 450,000 (382,500)

    def test_the_default_limits_are_still_the_approved_single_limit(self) -> None:
        self.assertEqual((rr.APPROVED["token_cap"], rr.APPROVED["stop_threshold"]), (50_000, 42_500))
        self.assertEqual(rr.OWNER_APPROVED_LIMIT_PROFILES, frozenset({rr.DEFAULT_LIMITS_PROFILE}))


class StopEvaluationTest(unittest.TestCase):
    """The single evaluation both stop sites use, at the integer boundary of each limit."""

    def test_the_primary_stops_at_exactly_85_000_and_not_at_84_999(self) -> None:
        self.assertEqual(limits_of(two_limit_cfg(), [call(input=84_999)]), (False, []))
        self.assertEqual(limits_of(two_limit_cfg(), [call(input=85_000)]), (False, ["primary"]))

    def test_the_backstop_stops_at_exactly_380_000_and_not_at_379_999(self) -> None:
        self.assertEqual(limits_of(two_limit_cfg(), [call(cache_read=379_999)]), (False, []))
        self.assertEqual(limits_of(two_limit_cfg(), [call(cache_read=380_000)]), (False, ["backstop"]))

    def test_cache_reads_do_not_count_toward_the_primary_limit(self) -> None:
        self.assertEqual(limits_of(two_limit_cfg(), [call(input=10, cache_read=300_000)]), (False, []))

    def test_each_limit_stops_alone_and_both_are_named_when_both_are_reached(self) -> None:
        self.assertEqual(limits_of(two_limit_cfg(), [call(output=90_000)])[1], ["primary"])
        self.assertEqual(limits_of(two_limit_cfg(), [call(input=1, cache_read=400_000)])[1], ["backstop"])
        self.assertEqual(limits_of(two_limit_cfg(), [call(input=85_000, cache_read=295_000)])[1], ["primary", "backstop"])

    def test_the_totals_are_summed_over_calls_each_counted_once(self) -> None:
        self.assertEqual(limits_of(two_limit_cfg(), [call(input=40_000), call(cache_creation=30_000), call(output=15_000)])[1], ["primary"])

    def test_an_unmeasured_component_of_either_limit_is_reported_so_the_run_aborts(self) -> None:
        self.assertTrue(limits_of(two_limit_cfg(), [call(input=1, cache_read=None)])[0])  # only the backstop counts cache reads
        self.assertTrue(limits_of(two_limit_cfg(), [call(output=None)])[0])
        self.assertFalse(limits_of(two_limit_cfg(), [call(input=1)])[0])

    def test_the_single_limit_keeps_its_exact_85_percent_rule(self) -> None:
        cfg = types.SimpleNamespace(token_definition=launcher.TokenDefinition(list(rr.APPROVED["components"])), token_cap=50_000, backstop_definition=None)
        self.assertEqual(limits_of(cfg, [call(input=42_499)]), (False, []))
        self.assertEqual(limits_of(cfg, [call(cache_read=42_500)]), (False, ["primary"]))  # cache reads count in the approved single limit


class HermeticGate(base.GateCase):
    """The gate scans the host's managed Claude Code settings; an owner machine may have some, which would refuse every stubbed run. The scan itself is covered by
    test_harness_real_run.py: here the host's files are taken out of the picture."""

    def setUp(self) -> None:
        super().setUp()
        for name in ("MANAGED_FILES", "MANAGED_DIRS"):
            patcher = mock.patch.object(rr, name, ())
            patcher.start()
            self.addCleanup(patcher.stop)


class LauncherChecksTest(base.GateCase):
    def check(self, **over) -> None:
        cfg = two_limit_cfg(adapters=(base.RealStub(), base.RealStub()), **over)
        launcher.Cohort.check_limits(types.SimpleNamespace(cfg=cfg))

    def test_the_proposed_limits_are_accepted(self) -> None:
        self.check()

    def test_a_half_configured_second_limit_is_refused(self) -> None:
        for field in ("backstop_definition", "backstop_cap", "backstop_stop", "primary_stop"):
            with self.assertRaises(launcher.LauncherError, msg=field):
                self.check(**{field: None})

    def test_a_stop_above_85_percent_of_its_cap_or_a_non_integer_is_refused(self) -> None:
        for over in ({"primary_stop": 85_001}, {"backstop_stop": 382_501}, {"backstop_stop": 380_000.0}, {"primary_stop": True}, {"backstop_cap": 450_000.0}):
            with self.assertRaises(launcher.LauncherError, msg=str(over)):
                self.check(**over)

    def test_the_single_limit_pins_are_unchanged_and_two_limits_add_only_their_own_keys(self) -> None:
        single = launcher.CohortConfig(**{**self.minimal_cfg()})
        self.assertEqual(set(launcher.definition_pins(single)), {"enforcing_components", "token_cap", "stop_when_total_times_100_at_least", "wall_cap_s"})
        both = launcher.CohortConfig(**{**self.minimal_cfg(), "primary_stop": 85_000, "backstop_definition": launcher.TokenDefinition(["input"]),
                                        "backstop_cap": 450_000, "backstop_stop": 380_000})
        extra = set(launcher.definition_pins(both)) - set(launcher.definition_pins(single))
        self.assertEqual(extra, {"primary_stop_tokens", "backstop"})

    def minimal_cfg(self) -> dict:
        return dict(case_id="wc-f05-isolated", arm="C", adapters=(), behaviors=("correct", "correct"), workspace_dir=self.workspace, run_root=str(self.tmp / "runs"),
                    out_dir=str(self.tmp / "direct"), eval_home=str(self.tmp / "home"), token_definition=launcher.TokenDefinition(list(rr.APPROVED["components"])),
                    token_cap=50_000, wall_cap_s=60, checklist=lambda i: {}, pinned_config={}, toolchain_roots=[], accept_partial_access_log=True)


class AuthorizationProfileTest(HermeticGate):
    def test_option_b_is_refused_while_it_is_not_approved(self) -> None:
        """Merge safety: with the shipped code, an authorization naming Option B never starts anything."""
        self.assertEqual(rr.OWNER_APPROVED_LIMIT_PROFILES, frozenset({rr.DEFAULT_LIMITS_PROFILE}))
        self.assertRefusedBeforeStart(auth=self.write_auth(b_doc(self)))

    def test_a_complete_option_b_authorization_loads_once_approved(self) -> None:
        with approved(rr.OPTION_B):
            auth = rr.load_authorization(*self.write_auth(b_doc(self)))
            kwargs = rr.limit_kwargs(auth.doc)
        self.assertEqual((kwargs["backstop_stop"], kwargs["primary_stop"], kwargs["backstop_cap"]), (380_000, 85_000, 450_000))

    def test_the_default_authorization_still_loads_and_adds_no_limit_arguments(self) -> None:
        self.assertEqual(rr.limit_kwargs(rr.load_authorization(*self.write_auth()).doc), {})

    def test_unknown_misspelled_or_default_named_profiles_are_refused_even_when_approved(self) -> None:
        with approved(rr.OPTION_B):
            for name in ("option_c", "OPTION_B", "", None, 3, rr.DEFAULT_LIMITS_PROFILE):
                with self.assertRaises(rr.GateError, msg=repr(name)):
                    rr.validate_authorization(b_doc(self, limits_profile=name))

    def test_the_profile_key_without_its_backstop_keys_or_with_extra_keys_is_refused(self) -> None:
        with approved(rr.OPTION_B):
            for key in rr.BACKSTOP_KEYS:
                doc = b_doc(self)
                del doc[key]
                with self.assertRaises(rr.GateError, msg=key):
                    rr.validate_authorization(doc)
            with self.assertRaises(rr.GateError):
                rr.validate_authorization(b_doc(self, surprise=1))

    def test_backstop_keys_without_the_profile_are_refused(self) -> None:
        doc = self.auth_doc(backstop_cap=450_000, backstop_components=list(BACKSTOP["components"]), backstop_stop_threshold=380_000)
        with approved(rr.OPTION_B), self.assertRaises(rr.GateError):
            rr.validate_authorization(doc)

    def test_every_number_must_equal_the_code_constants(self) -> None:
        bad = {"primary cap": {"token_cap": 100_001}, "primary stop": {"stop_threshold": 84_999}, "primary stop float": {"stop_threshold": 85_000.0},
               "backstop cap": {"backstop_cap": 450_001}, "backstop stop": {"backstop_stop_threshold": 382_500}, "backstop stop bool": {"backstop_stop_threshold": True},
               "primary components include cache reads": {"token_components": list(BACKSTOP["components"])},
               "backstop components lack cache reads": {"backstop_components": list(PRIMARY["components"])},
               "wall cap": {"wall_cap_s": 7200}, "approved numbers under the profile": {"token_cap": 50_000, "stop_threshold": 42_500}}
        with approved(rr.OPTION_B):
            for label, over in bad.items():
                with self.assertRaises(rr.GateError, msg=label):
                    rr.validate_authorization(b_doc(self, **over))

    def test_the_approved_numbers_still_cannot_be_loosened_in_the_default_profile(self) -> None:
        with approved(rr.OPTION_B):
            for over in ({"token_cap": 100_000, "stop_threshold": 85_000}, {"token_components": ["input", "cache_creation", "output"]}):
                with self.assertRaises(rr.GateError, msg=str(over)):
                    rr.validate_authorization(self.auth_doc(**over))


class GatedTwoLimitRunTest(HermeticGate):
    """End to end through the gate with the stub agents: which limit stops the run, and what the result records."""

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "emit_events.py").write_text(EMIT_EVENTS)
        patcher = approved(rr.OPTION_B)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_b(self, events: list[dict], delay: float = 0.3) -> dict:
        import json
        self.factory_args = {"script": str(self.tmp / "emit_events.py"), "per": json.dumps(events), "count": 1, "delay": delay}
        self.run_gate(self.write_auth(b_doc(self)))
        return self.read_result()

    def test_the_primary_limit_stops_the_run_alone_and_the_overshoot_is_recorded_for_each_limit(self) -> None:
        res = self.run_b([{"input": 40_000}, {"input": 45_000, "cache_creation": 5_000}])  # primary 40,000 then 90,000
        self.assertEqual((res["status"], res["stop_reason"], res["stopped_by_limits"], res["limits_profile"]), ("completed", "token_threshold", ["primary"], "option_b"))
        p, b = res["limits"]["primary"], res["limits"]["backstop"]
        self.assertEqual((p["stop_threshold_tokens"], p["token_cap"], b["stop_threshold_tokens"], b["token_cap"]), (85_000, 100_000, 380_000, 450_000))
        self.assertEqual((p["final_aggregate_tokens"], b["final_aggregate_tokens"]), (90_000, 90_000))
        self.assertEqual((p["aggregate_at_stop_decision"], b["aggregate_at_stop_decision"]), (90_000, 90_000))
        self.assertEqual((p["overshoot_tokens"], b["overshoot_tokens"]), (5_000, 0))
        self.assertEqual((p["token_cap_exceeded"], b["token_cap_exceeded"]), (False, False))
        # The existing fields describe the primary limit and are all still present.
        self.assertEqual((res["token_cap"], res["stop_threshold_tokens"], res["final_aggregate_tokens"], res["overshoot_tokens"]), (100_000, 85_000, 90_000, 5_000))
        self.assertEqual(res["totals_by_component"], {"input": 85_000, "cache_creation": 5_000, "cache_read": 0, "output": 0})
        self.assertEqual(len(res["per_agent"]), 2)

    def test_the_backstop_stops_the_run_alone_when_cache_reads_pile_up(self) -> None:
        res = self.run_b([{"input": 1, "cache_read": 100_000}] * 5)  # the primary stays tiny; the backstop reaches 400,000 at the 4th event
        self.assertEqual((res["stop_reason"], res["stopped_by_limits"]), ("token_threshold", ["backstop"]))
        p, b = res["limits"]["primary"], res["limits"]["backstop"]
        self.assertLess(p["final_aggregate_tokens"], 85_000)
        self.assertGreaterEqual(b["final_aggregate_tokens"], 380_000)
        self.assertEqual(b["overshoot_tokens"], b["final_aggregate_tokens"] - 380_000)
        self.assertEqual(p["overshoot_tokens"], 0)
        self.assertEqual(res["totals_by_component"]["cache_read"], b["final_aggregate_tokens"] - res["totals_by_component"]["input"])

    def test_both_limits_reached_on_one_event_are_both_named(self) -> None:
        res = self.run_b([{"input": 1}, {"input": 84_999, "cache_read": 295_000}])
        self.assertEqual(res["stopped_by_limits"], ["primary", "backstop"])
        self.assertEqual((res["limits"]["primary"]["overshoot_tokens"], res["limits"]["backstop"]["overshoot_tokens"]), (0, 0))

    def test_the_ledger_reason_stays_token_threshold_for_either_limit(self) -> None:
        import json
        from pathlib import Path
        self.factory_args = {"script": str(self.tmp / "emit_events.py"), "per": json.dumps([{"input": 1}, {"cache_read": 400_000}]), "count": 1, "delay": 0.3}
        out = self.run_gate(self.write_auth(b_doc(self)))
        ledger = json.loads(Path(out["ledger"]).read_text())
        self.assertEqual([e["reason"] for e in ledger["events"] if e["type"] == "stop_started_by_harness"], ["token_threshold"])
        self.assertEqual(out["result"], "harness_valid")  # a cap stop stays valid under the frozen checklist


class DefaultResultUnchangedTest(HermeticGate):
    def test_the_approved_single_limit_result_has_no_option_b_fields_and_the_same_numbers(self) -> None:
        self.run_gate()
        res = self.read_result()
        for key in ("limits", "limits_profile", "stopped_by_limits"):
            self.assertNotIn(key, res)
        self.assertEqual((res["token_cap"], res["stop_threshold_tokens"], res["token_definition"]), (50_000, 42_500, ["cache_creation", "cache_read", "input", "output"]))


if __name__ == "__main__":
    unittest.main()
