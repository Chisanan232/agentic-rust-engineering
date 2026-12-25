"""Tests of the reviewed `option_c` limits profile (the one authorized follow-up cohort) and of the cost accounting labels (measured versus estimate).

Fakes only, as in test_harness_api_billing.py: no real CLI, no network, no credential. The price tables here are test inputs, not published prices.
"""
from __future__ import annotations

import hashlib
import json
import os
import types
import unittest

import test_harness_api_billing as api
import test_harness_real_run as base

rr, launcher, col = base.rr, base.launcher, base.col

FIRST = hashlib.sha256(b"the consumed first-cohort authorization").hexdigest()
PRICE = {"model": base.MODEL, "usd_per_mtok": {"input": 1.0, "cache_creation": 2.0, "cache_read": 5.0, "output": 3.0}, "source": "test table", "retrieved_on": "2026-12-10"}
RATES = {k: float(v) for k, v in PRICE["usd_per_mtok"].items()}


def call(**c: int) -> dict:
    return {"input": 0, "cache_creation": 0, "cache_read": 0, "output": 0, **c}


def usage(i: int, **c: int) -> dict:
    return {"event": "usage", "id": f"m{i}", "input": 0, "cache_creation": 0, "cache_read": 0, "output": 0, **c}


class EstimateTest(unittest.TestCase):
    def test_the_estimate_is_tokens_times_the_supplied_rates_per_million(self) -> None:
        self.assertAlmostEqual(launcher.estimate_usd(RATES, [call(input=1_000_000, output=500_000), call(cache_read=2_000_000, cache_creation=1_000_000)]), 1.0 + 1.5 + 10.0 + 2.0)

    def test_no_table_no_call_or_an_unmeasured_component_gives_no_estimate_never_a_guess(self) -> None:
        self.assertIsNone(launcher.estimate_usd(None, [call(input=5)]))
        self.assertIsNone(launcher.estimate_usd(RATES, []))
        self.assertIsNone(launcher.estimate_usd(RATES, [call(input=5, cache_read=None)]))


class EffectiveCostBasisTest(unittest.TestCase):
    def basis(self, *agents: tuple) -> tuple:
        """Each agent is (reported cost or None, calls); a table makes calls estimable."""
        states = [types.SimpleNamespace(cost_usd=c, calls={i: v for i, v in enumerate(calls)}, flags=set()) for c, calls in agents]
        cohort = types.SimpleNamespace(states=states, cfg=types.SimpleNamespace(price_table=RATES), result_seen=launcher.Cohort.result_seen)
        cohort.agent_cost = lambda st: launcher.Cohort.agent_cost(cohort, st)
        total, unknown, basis = launcher.Cohort.effective_cost(cohort)
        return (None if total is None else round(total, 6)), basis

    def test_a_measured_agent_beside_a_not_computed_one_is_partial_never_measured(self) -> None:
        self.assertEqual(self.basis((3.0, []), (None, [])), (3.0, "partial"))

    def test_an_estimate_beside_a_not_computed_agent_is_partial_and_nothing_known_is_not_computed(self) -> None:
        self.assertEqual(self.basis((None, [call(input=1_000_000)]), (None, [])), (1.0, "partial"))
        self.assertEqual(self.basis((None, []), (None, [])), (None, "not_computed"))

    def test_complete_figures_keep_their_basis(self) -> None:
        self.assertEqual(self.basis((3.0, []), (2.0, [])), (5.0, "measured"))
        self.assertEqual(self.basis((None, [call(input=1_000_000)]), (None, [call(output=1_000_000)])), (4.0, "estimate"))
        self.assertEqual(self.basis((3.0, []), (None, [call(input=1_000_000)])), (4.0, "mixed"))


class LauncherLimitsTest(base.GateCase):
    def cohort(self, **over):
        cfg = dict(token_definition=launcher.TokenDefinition(list(rr.OPTION_C_PRIMARY["components"])), token_cap=100_000, primary_stop=85_000,
                   backstop_definition=launcher.TokenDefinition(list(rr.OPTION_C_BACKSTOP["components"])), backstop_cap=2_000_000, backstop_stop=1_800_000,
                   backstop_max_stop_percent=90, adapters=(base.RealStub(), base.RealStub()))
        cfg.update(over)
        return types.SimpleNamespace(cfg=types.SimpleNamespace(**cfg))

    def minimal_cfg(self) -> dict:
        return dict(case_id="wc-f05-isolated", arm="C", adapters=(), behaviors=("correct", "correct"), workspace_dir=self.workspace, run_root=str(self.tmp / "runs"),
                    out_dir=str(self.tmp / "direct"), eval_home=str(self.tmp / "home"), token_definition=launcher.TokenDefinition(list(rr.APPROVED["components"])),
                    token_cap=50_000, wall_cap_s=60, checklist=lambda i: {}, pinned_config={}, toolchain_roots=[], accept_partial_access_log=True)

    def test_a_backstop_stop_at_90_percent_needs_the_raised_allowance_and_never_exceeds_it(self) -> None:
        launcher.Cohort.check_limits(self.cohort())
        for over in ({"backstop_max_stop_percent": 85}, {"backstop_stop": 1_800_001}, {"backstop_max_stop_percent": 91}, {"backstop_max_stop_percent": 90.0},
                     {"backstop_max_stop_percent": True}, {"backstop_max_stop_percent": 84}):
            with self.assertRaises(launcher.LauncherError, msg=str(over)):
                launcher.Cohort.check_limits(self.cohort(**over))

    def test_the_primary_stop_keeps_its_85_percent_rule_whatever_the_backstop_allowance(self) -> None:
        with self.assertRaises(launcher.LauncherError):
            launcher.Cohort.check_limits(self.cohort(primary_stop=85_001))

    def test_a_price_table_is_exact_finite_and_positive(self) -> None:
        def check(table):
            launcher.Cohort.check_cost_limit(types.SimpleNamespace(cfg=types.SimpleNamespace(api_key_file="/k", api_cost_cap_usd=5.0, api_cost_stop_usd=4.25, price_table=table)))
        check(None)
        check(RATES)
        for bad in ({**RATES, "extra": 1.0}, {k: v for k, v in RATES.items() if k != "output"}, {**RATES, "input": 0}, {**RATES, "input": float("nan")}, {**RATES, "input": True}):
            with self.assertRaises(launcher.LauncherError, msg=str(bad)):
                check(bad)

    def test_pins_gain_the_new_keys_only_when_they_are_used(self) -> None:
        plain = launcher.CohortConfig(**self.minimal_cfg())
        self.assertEqual(set(launcher.definition_pins(plain)), {"enforcing_components", "token_cap", "stop_when_total_times_100_at_least", "wall_cap_s"})
        both = launcher.CohortConfig(**{**self.minimal_cfg(), "primary_stop": 85_000, "backstop_definition": launcher.TokenDefinition(["input"]), "backstop_cap": 2_000_000,
                                        "backstop_stop": 1_800_000, "backstop_max_stop_percent": 90, "api_key_file": "/k", "api_cost_cap_usd": 5.0, "api_cost_stop_usd": 4.25,
                                        "price_table": RATES})
        pins = launcher.definition_pins(both)
        self.assertEqual(pins["backstop"]["max_stop_percent"], 90)
        self.assertEqual(pins["api_cost_usd"]["price_table_usd_per_mtok"], dict(sorted(RATES.items())))


class FollowupCase(api.ApiCase):
    def seed_first(self, digest: str = FIRST, global_marker: bool = True, recorded: str | None = None) -> None:
        payload = json.dumps({"authorization_sha256": recorded or digest, "created_at": "2026-12-05T00:00:00Z", "pid": 1}, sort_keys=True) + "\n"
        for name, present in ((f"authorization-{digest}.used", True), (rr.GLOBAL_MARKER, global_marker)):
            if present:
                path = self.markers / name
                path.write_text(payload)
                os.chmod(path, 0o600)

    def snapshot(self) -> dict:
        return {n: (self.markers / n).read_bytes() for n in sorted(os.listdir(self.markers))}

    def c_over(self, **over) -> dict:
        p, b = rr.OPTION_C_PRIMARY, rr.OPTION_C_BACKSTOP
        out = dict(token_components=list(p["components"]), token_cap=p["cap"], stop_threshold=p["stop"], backstop_components=list(b["components"]), backstop_cap=b["cap"],
                   backstop_stop_threshold=b["stop"], limits_profile=rr.OPTION_C, followup_of=FIRST, price_table=PRICE)
        out.update(over)
        return {k: v for k, v in out.items() if v is not None}

    def c_doc(self, **over) -> dict:
        doc = self.waiver_doc(**self.c_over())
        doc.update(over)
        return {k: v for k, v in doc.items() if v is not None}

    def run_c(self, events: list[dict] | None = None, **over) -> dict:
        self.stub_args["per"] = events or []
        self.run_gate(self.write_auth(self.c_doc(**over)), usage_before=None)
        return self.read_result()

    def assertRefusedKeepingMarkers(self, doc: dict) -> None:
        before = self.snapshot()
        with self.assertRaises(rr.GateError):
            self.run_gate(self.write_auth(doc), usage_before=None)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.tmp / "out").exists())


class OptionCProfileTest(FollowupCase):
    def test_the_constants_are_the_authorized_numbers(self) -> None:
        self.assertEqual((rr.OPTION_C_PRIMARY["cap"], rr.OPTION_C_PRIMARY["stop"], rr.OPTION_C_PRIMARY["components"]), (100_000, 85_000, ("cache_creation", "input", "output")))
        self.assertEqual((rr.OPTION_C_BACKSTOP["cap"], rr.OPTION_C_BACKSTOP["stop"]), (2_000_000, 1_800_000))
        self.assertEqual(tuple(sorted(rr.OPTION_C_BACKSTOP["components"])), rr.APPROVED["components"])
        self.assertEqual(rr.OPTION_B_BACKSTOP["stop"], 380_000)  # option_b is untouched
        self.assertEqual((rr.API_SPEND_CAP_USD, rr.API_SPEND_STOP_USD, rr.APPROVED["wall_cap_s"]), (5.0, 4.25, 3_600))

    def test_only_the_pair_api_plus_option_c_with_a_consumed_first_cohort_is_accepted(self) -> None:
        self.seed_first()
        res = self.run_c([usage(0, input=90_000)])
        self.assertEqual((res["status"], res["limits_profile"], res["followup_of"], res["stopped_by_limits"]), ("completed", "option_c", FIRST, ["primary"]))
        self.assertEqual(res["limits"]["backstop"]["token_cap"], 2_000_000)
        self.assertEqual(res["limits"]["backstop"]["stop_threshold_tokens"], 1_800_000)

    def test_the_consumed_first_markers_are_left_exactly_as_they_were_and_the_followup_gets_its_own(self) -> None:
        self.seed_first()
        before = self.snapshot()
        self.run_c([usage(0, input=90_000)])
        after = self.snapshot()
        for name, data in before.items():
            self.assertEqual(after[name], data)
        extra = sorted(set(after) - set(before))
        self.assertEqual(len(extra), 2)
        self.assertIn(rr.FOLLOWUP_GLOBAL_MARKER, extra)

    def test_the_followup_marker_is_keyed_by_its_own_digest_and_records_the_consumed_one(self) -> None:
        self.seed_first()
        self.stub_args["per"] = [usage(0, input=90_000)]
        auth = self.write_auth(self.c_doc())
        own = auth[1]
        self.assertNotEqual(own, FIRST)
        self.run_gate(auth, usage_before=None)
        keyed = self.markers / rr.marker_names(own, followup=True)[0]
        self.assertTrue(keyed.is_file())
        for path in (keyed, self.markers / rr.FOLLOWUP_GLOBAL_MARKER):
            rec = json.loads(path.read_text())
            self.assertEqual((rec["authorization_sha256"], rec["followup_of"]), (own, FIRST))
        first = json.loads((self.markers / rr.marker_names(FIRST)[0]).read_text())
        self.assertEqual(first["authorization_sha256"], FIRST)
        self.assertNotIn("followup_of", first)

    def test_a_second_followup_is_refused_after_the_first_followup_consumed_its_marker(self) -> None:
        self.seed_first()
        self.run_c([usage(0, input=90_000)])
        launcher.shutil.rmtree(self.tmp / "out")
        self.assertRefusedKeepingMarkers(self.c_doc(price_table=dict(PRICE, source="another source")))

    def test_the_same_authorization_cannot_be_run_twice(self) -> None:
        self.seed_first()
        self.run_c([usage(0, input=90_000)])
        launcher.shutil.rmtree(self.tmp / "out")
        with self.assertRaises(rr.MarkerExists):
            self.run_gate(self.write_auth(self.c_doc()), usage_before=None)

    def test_option_c_is_refused_without_a_consumed_first_cohort(self) -> None:
        self.assertRefusedKeepingMarkers(self.c_doc())  # nothing seeded
        self.seed_first(global_marker=False)
        self.assertRefusedKeepingMarkers(self.c_doc())
        for name in os.listdir(self.markers):
            os.unlink(self.markers / name)
        self.seed_first(digest=hashlib.sha256(b"other").hexdigest())
        self.assertRefusedKeepingMarkers(self.c_doc())  # followup_of names an authorization that was never consumed

    def test_a_global_marker_that_records_another_digest_is_refused(self) -> None:
        self.seed_first()
        other = json.dumps({"authorization_sha256": hashlib.sha256(b"another cohort").hexdigest(), "created_at": "2026-12-05T00:00:00Z", "pid": 1}) + "\n"
        (self.markers / rr.GLOBAL_MARKER).write_text(other)
        self.assertRefusedKeepingMarkers(self.c_doc())

    def test_option_c_with_a_console_attestation_is_refused_so_the_waiver_cannot_be_dropped(self) -> None:
        self.seed_first()
        doc = self.api_doc(**self.c_over())
        self.assertEqual(doc["api_spend_control"], rr.SPEND_ATTESTED)
        self.assertRefusedKeepingMarkers(doc)

    def test_a_first_marker_that_records_another_digest_is_refused(self) -> None:
        self.seed_first(recorded=hashlib.sha256(b"someone else").hexdigest())
        self.assertRefusedKeepingMarkers(self.c_doc())

    def test_option_c_without_followup_of_or_with_a_malformed_one_is_refused(self) -> None:
        self.seed_first()
        self.assertRefusedKeepingMarkers(self.c_doc(followup_of=None))
        for bad in ("abc", FIRST.upper(), 5, None):
            doc = self.c_doc()
            doc["followup_of"] = bad
            self.assertRefusedKeepingMarkers(doc)

    def test_followup_of_is_not_allowed_under_option_b_or_the_default_limits(self) -> None:
        self.seed_first()
        self.assertRefusedKeepingMarkers(self.waiver_doc(followup_of=FIRST))

    def test_option_c_is_refused_under_the_subscription_login(self) -> None:
        self.seed_first()
        doc = self.auth_doc(**self.c_over())
        doc.pop("price_table")
        self.assertRefusedKeepingMarkers(doc)

    def test_any_other_number_or_component_is_refused(self) -> None:
        self.seed_first()
        for over in ({"backstop_cap": 450_000}, {"backstop_stop_threshold": 1_800_001}, {"backstop_stop_threshold": 380_000}, {"stop_threshold": 90_000}, {"token_cap": 50_000},
                     {"backstop_components": ["input", "output"]}, {"wall_cap_s": 7_200}, {"api_spend_cap_usd": 6.0}):
            self.assertRefusedKeepingMarkers(self.c_doc(**over))

    def test_option_b_is_unchanged_and_cannot_use_the_followup_marker(self) -> None:
        self.seed_first()
        self.assertRefusedKeepingMarkers(self.waiver_doc())  # option_b: the single-cohort marker exists
        self.assertEqual(rr.marker_names("x" * 64), ("authorization-" + "x" * 64 + ".used", rr.GLOBAL_MARKER))

    def test_the_price_table_is_optional_but_validated(self) -> None:
        self.seed_first()
        for bad in (dict(PRICE, model="claude-other-1"), dict(PRICE, retrieved_on="today"), dict(PRICE, source=""), dict(PRICE, usd_per_mtok={"input": 1.0}),
                    dict(PRICE, usd_per_mtok={**PRICE["usd_per_mtok"], "output": -1.0}), {**PRICE, "extra": 1}, "table"):
            self.assertRefusedKeepingMarkers(self.c_doc(price_table=bad))
        res = self.run_c([usage(0, input=90_000)], price_table=None)
        self.assertEqual(res["cost_accounting"]["price_table"], "not_supplied")


class CostAccountingTest(FollowupCase):
    def setUp(self) -> None:
        super().setUp()
        self.seed_first()

    def test_a_killed_agent_gets_a_labelled_estimate_that_drives_the_usd_stop(self) -> None:
        res = self.run_c([usage(0, cache_read=900_000)])  # 900,000 reads x 5.0 per million = 4.50, past the 4.25 stop; the backstop (1,800,000) is not reached
        acct = res["cost_accounting"]
        self.assertEqual(res["stopped_by_limits"], ["cost"])
        self.assertEqual((acct["combined_basis"], acct["measured_usd"], acct["combined_complete"]), ("partial", col.NOT_MEASURED, False))  # the idle second agent has no figure
        self.assertAlmostEqual(acct["estimated_usd"], 4.5)
        self.assertEqual({a["basis"] for a in acct["per_agent"]}, {"estimate", "not_computed"})
        self.assertEqual(acct["at_stop_decision"]["basis"], "partial")
        self.assertEqual(acct["price_table"], PRICE)
        self.assertEqual(res["api_cost_usd"], col.NOT_MEASURED)  # the measured figure is never filled from an estimate
        self.assertTrue(acct["usd_stop_is_best_effort"])

    def test_without_a_price_table_the_spend_is_not_computed_and_no_usd_stop_acts(self) -> None:
        res = self.run_c([usage(0, input=90_000, cache_read=900_000)], price_table=None)
        acct = res["cost_accounting"]
        self.assertEqual(res["stopped_by_limits"], ["primary"])
        self.assertEqual((acct["combined_basis"], acct["combined_usd"], acct["estimated_usd"]), ("not_computed", col.NOT_MEASURED, col.NOT_MEASURED))
        self.assertEqual({a["basis"] for a in acct["per_agent"]}, {"not_computed"})

    def test_a_reported_total_cost_usd_is_measured_and_preferred_over_the_estimate(self) -> None:
        res = self.run_c([usage(0, input=1000), {"event": "cost", "usd": 4.3}])
        acct = res["cost_accounting"]
        self.assertEqual(res["stopped_by_limits"], ["cost"])
        self.assertEqual((acct["combined_basis"], acct["measured_usd"], acct["estimated_usd"]), ("partial", 4.3, col.NOT_MEASURED))
        self.assertFalse(acct["combined_complete"])
        self.assertEqual(acct["at_stop_decision"], {"usd": 4.3, "basis": "partial"})  # never `measured` while another agent's spend is missing
        self.assertIn("measured", {a["basis"] for a in acct["per_agent"]})
        self.assertEqual(res["api_cost_usd"], 4.3)

    def test_the_inflight_part_after_the_stop_decision_is_recorded_apart_from_the_totals_to_the_decision(self) -> None:
        res = self.run_c([usage(0, cache_read=900_000), usage(1, output=1_000)])
        acct = res["cost_accounting"]
        self.assertIn("in_flight_after_stop_decision", acct)
        self.assertEqual(acct["in_flight_after_stop_decision"]["basis"], "estimate")
        self.assertGreaterEqual(acct["in_flight_after_stop_decision"]["estimated_usd"], 0)
        for limit in ("primary", "backstop"):
            self.assertIn("in_flight_tokens_after_stop_decision", res["limits"][limit])
        self.assertAlmostEqual(acct["at_stop_decision"]["usd"], 4.5)

    def test_every_cost_figure_carries_a_basis_and_the_result_says_estimates_are_not_measured(self) -> None:
        res = self.run_c([usage(0, cache_read=900_000)])
        for entry in res["cost_accounting"]["per_agent"]:
            self.assertIn(entry["basis"], ("measured", "estimate", "not_computed"))
            self.assertTrue(entry["basis_detail"])
        self.assertTrue(any("never reported as measured" in line for line in res["limitations"]))
        self.assertFalse(res["console_spend_limit_verified"])
        self.assertTrue(res["spend_controls_notice"].startswith("WAIVED by owner, not verified"))


if __name__ == "__main__":
    unittest.main()
