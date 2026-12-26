"""The prepared Stage 1 pilot profile of the real-run gate: refused while it is not approved, and exact once it is.

No real CLI is started and no token is spent (the same stub-backed gate as test_harness_option_b_limits.py). The profile `pilot_stage1` is NOT in
`OWNER_APPROVED_LIMIT_PROFILES`; most tests patch that set to see what the profile would allow, and `test_the_profile_is_refused_while_it_is_not_approved` does not.
"""
from __future__ import annotations

import json
import os
import types
import unittest
from unittest import mock

import test_harness_option_b_limits as ob
import test_harness_real_run as base

rr, launcher = base.rr, base.launcher
PRIMARY, BACKSTOP = rr.PILOT_STAGE1_PRIMARY, rr.PILOT_STAGE1_BACKSTOP


def pilot_doc(case: base.GateCase, **over) -> dict:
    doc = case.auth_doc(token_components=list(PRIMARY["components"]), token_cap=PRIMARY["cap"], stop_threshold=PRIMARY["stop"], wall_cap_s=2_700,
                        backstop_components=list(BACKSTOP["components"]), backstop_cap=BACKSTOP["cap"], backstop_stop_threshold=BACKSTOP["stop"],
                        limits_profile=rr.PILOT_STAGE1)
    doc.update(over)
    return doc


def approved():
    return ob.approved(rr.PILOT_STAGE1)


class ConstantsTest(unittest.TestCase):
    def test_the_numbers_are_the_founders_and_both_stops_are_exactly_85_percent(self) -> None:
        self.assertEqual((PRIMARY["cap"], PRIMARY["stop"], PRIMARY["components"]), (400_000, 340_000, ("cache_creation", "input", "output")))
        self.assertEqual((BACKSTOP["cap"], BACKSTOP["stop"]), (6_000_000, 5_100_000))
        self.assertEqual(tuple(sorted(BACKSTOP["components"])), rr.APPROVED["components"])
        self.assertEqual((PRIMARY["cap"] * 85, BACKSTOP["cap"] * 85), (PRIMARY["stop"] * 100, BACKSTOP["stop"] * 100))
        self.assertEqual(rr.PROFILE_WALL_CAP_S[rr.PILOT_STAGE1], 2_700)
        self.assertEqual(rr.PROFILE_ARMS[rr.PILOT_STAGE1], ("A", "B", "C"))
        self.assertNotIn("max_stop_percent", BACKSTOP)  # the launcher's default allowance of 85 already covers it

    def test_nothing_else_changed_and_the_profile_is_not_approved(self) -> None:
        self.assertEqual(rr.OWNER_APPROVED_LIMIT_PROFILES, frozenset({rr.DEFAULT_LIMITS_PROFILE}))
        self.assertEqual(rr.OWNER_APPROVED_API_PROFILES, frozenset({(rr.API, rr.OPTION_B), (rr.API, rr.OPTION_C)}))
        self.assertEqual((rr.APPROVED["arm"], rr.APPROVED["wall_cap_s"], rr.APPROVED["token_cap"]), ("C", 3_600, 50_000))
        self.assertEqual((rr.PROFILE_WALL_CAP_S[rr.OPTION_B], rr.PROFILE_WALL_CAP_S[rr.OPTION_C]), (3_600, 3_600))


class StopBoundariesTest(unittest.TestCase):
    def cfg(self) -> types.SimpleNamespace:
        return ob.two_limit_cfg(token_definition=launcher.TokenDefinition(list(PRIMARY["components"])), token_cap=PRIMARY["cap"], primary_stop=PRIMARY["stop"],
                                backstop_definition=launcher.TokenDefinition(list(BACKSTOP["components"])), backstop_cap=BACKSTOP["cap"], backstop_stop=BACKSTOP["stop"])

    def test_the_primary_stops_at_340_000_and_not_at_339_999(self) -> None:
        self.assertEqual(ob.limits_of(self.cfg(), [ob.call(input=339_999)]), (False, []))
        self.assertEqual(ob.limits_of(self.cfg(), [ob.call(input=340_000)]), (False, ["primary"]))

    def test_the_backstop_stops_at_5_100_000_and_not_at_5_099_999(self) -> None:
        self.assertEqual(ob.limits_of(self.cfg(), [ob.call(cache_read=5_099_999)]), (False, []))
        self.assertEqual(ob.limits_of(self.cfg(), [ob.call(cache_read=5_100_000)]), (False, ["backstop"]))

    def test_cache_reads_do_not_count_toward_the_primary(self) -> None:
        self.assertEqual(ob.limits_of(self.cfg(), [ob.call(input=10, cache_read=5_000_000)]), (False, []))

    def test_the_launcher_accepts_the_numbers_with_its_default_allowance(self) -> None:
        cfg = self.cfg()
        cfg.adapters = (base.RealStub(), base.RealStub())
        launcher.Cohort.check_limits(types.SimpleNamespace(cfg=cfg))


class Gate(ob.HermeticGate):
    def refused(self, doc: dict, text: str = "") -> None:
        with approved():
            with self.assertRaises(rr.GateError) as caught:
                rr.validate_authorization(doc)
        self.assertIn(text, str(caught.exception))

    def test_the_profile_is_refused_while_it_is_not_approved(self) -> None:
        """Merge safety: with the shipped code, a pilot authorization never starts anything."""
        for arm in "ABC":
            self.assertRefusedBeforeStart(auth=self.write_auth(pilot_doc(self, arm=arm)))

    def test_each_arm_loads_once_approved(self) -> None:
        for arm in "ABC":
            with approved():
                auth = rr.load_authorization(*self.write_auth(pilot_doc(self, arm=arm)))
                kwargs = rr.limit_kwargs(auth.doc)
            self.assertEqual((kwargs["primary_stop"], kwargs["backstop_stop"], kwargs["backstop_cap"]), (340_000, 5_100_000, 6_000_000), arm)
            self.assertNotIn("backstop_max_stop_percent", kwargs)

    def test_an_arm_outside_a_b_c_is_refused(self) -> None:
        for arm in ("D", "c", "", None, 1):
            self.refused(pilot_doc(self, arm=arm), "arm must be")

    def test_other_profiles_still_accept_only_arm_c(self) -> None:
        with ob.approved(rr.OPTION_B):
            for arm in ("A", "B"):
                with self.assertRaises(rr.GateError, msg=arm):
                    rr.validate_authorization(ob.b_doc(self, arm=arm))
        for arm in ("A", "B"):
            with self.assertRaises(rr.GateError, msg=arm):
                rr.validate_authorization(self.auth_doc(arm=arm))

    def test_the_wall_cap_is_45_minutes_for_the_pilot_and_3600_elsewhere(self) -> None:
        for value in (3_600, 2_699, 2_701, "2700", 2_700.0, True):
            self.refused(pilot_doc(self, wall_cap_s=value), "wall_cap_s")
        with approved():
            rr.validate_authorization(pilot_doc(self))
        with ob.approved(rr.OPTION_B):
            with self.assertRaises(rr.GateError):
                rr.validate_authorization(ob.b_doc(self, wall_cap_s=2_700))

    def test_any_changed_number_or_component_is_refused(self) -> None:
        for over in ({"token_cap": 400_001}, {"stop_threshold": 339_999}, {"backstop_cap": 6_000_001}, {"backstop_stop_threshold": 5_100_001},
                     {"token_components": ["input", "cache_creation", "cache_read", "output"]}, {"backstop_components": ["input", "cache_creation", "output"]}):
            self.refused(pilot_doc(self, **over))

    def test_api_billing_extra_keys_and_other_adapters_are_refused_even_when_approved(self) -> None:
        self.refused(pilot_doc(self, billing_mode="api"))
        self.refused(pilot_doc(self, followup_of="a" * 64))
        self.refused(pilot_doc(self, price_table={}))
        self.refused(pilot_doc(self, adapter="codex"), "claude_code")
        self.refused(pilot_doc(self, login_type="api"), "login_type")

    def test_the_legacy_option_b_option_c_and_api_paths_are_unchanged(self) -> None:
        with ob.approved(rr.OPTION_B):
            rr.validate_authorization(ob.b_doc(self))
        self.assertEqual(rr.limit_kwargs(rr.load_authorization(*self.write_auth()).doc), {})


class Markers(base.GateCase):
    def test_marker_names_are_per_arm_for_the_pilot_only(self) -> None:
        self.assertEqual(rr.marker_names("x" * 64, pilot_arm="B"), ("authorization-" + "x" * 64 + ".used", "stage1-pilot-arm-B.used"))
        self.assertEqual(rr.marker_names("x" * 64), ("authorization-" + "x" * 64 + ".used", rr.GLOBAL_MARKER))
        self.assertEqual(rr.marker_names("x" * 64, followup=True)[1], rr.FOLLOWUP_GLOBAL_MARKER)

    def test_one_cohort_per_arm_and_three_in_all(self) -> None:
        for i, arm in enumerate("ABC"):
            rr.preflight_markers(str(self.markers), f"{i:064x}", None, arm)
            rr.consume_markers(str(self.markers), f"{i:064x}", "t", None, arm)
        self.assertEqual(sorted(n for n in os.listdir(self.markers) if n.startswith("stage1")), [f"stage1-pilot-arm-{a}.used" for a in "ABC"])
        for i, arm in enumerate("ABC"):
            with self.assertRaises(rr.MarkerExists, msg=arm):
                rr.preflight_markers(str(self.markers), f"{i + 10:064x}", None, arm)  # another authorization of the same arm
            with self.assertRaises(rr.MarkerExists, msg=arm):
                rr.consume_markers(str(self.markers), f"{i + 10:064x}", "t", None, arm)

    def test_an_arm_does_not_block_another_arm(self) -> None:
        rr.consume_markers(str(self.markers), "a" * 64, "t", None, "A")
        rr.preflight_markers(str(self.markers), "b" * 64, None, "B")
        rr.consume_markers(str(self.markers), "b" * 64, "t", None, "B")

    def test_the_legacy_markers_are_neither_read_nor_changed(self) -> None:
        for name in (rr.GLOBAL_MARKER, rr.FOLLOWUP_GLOBAL_MARKER):
            (self.markers / name).write_text("consumed")
        before = {n: (self.markers / n).read_bytes() for n in os.listdir(self.markers)}
        rr.preflight_markers(str(self.markers), "c" * 64, None, "A")
        rr.consume_markers(str(self.markers), "c" * 64, "t", None, "A")
        self.assertEqual({n: (self.markers / n).read_bytes() for n in before}, before)
        with self.assertRaises(rr.MarkerExists):  # a default authorization is still refused by the consumed single-cohort marker
            rr.consume_markers(str(self.markers), "d" * 64, "t")

    def test_the_arm_marker_is_created_first_so_a_failure_never_leaves_an_arm_that_can_run_twice(self) -> None:
        real = rr._create_exclusive
        calls = []

        def failing_second(path: str, payload: dict) -> None:
            calls.append(os.path.basename(path))
            if len(calls) == 2:
                raise OSError("disk full")
            real(path, payload)
        with mock.patch.object(rr, "_create_exclusive", failing_second):
            with self.assertRaises(OSError):
                rr.consume_markers(str(self.markers), "e" * 64, "t", None, "A")
        self.assertEqual(calls[0], "stage1-pilot-arm-A.used")  # the arm marker first
        self.assertEqual(os.listdir(self.markers), [])  # and removed again: nothing half-consumed
        rr.consume_markers(str(self.markers), "f" * 64, "t", None, "A")  # the arm is still available

    def test_an_already_consumed_authorization_leaves_the_arm_available(self) -> None:
        keyed = self.markers / rr.marker_names("9" * 64, pilot_arm="A")[0]
        keyed.write_text("consumed")
        with self.assertRaises(rr.MarkerExists) as caught:
            rr.consume_markers(str(self.markers), "9" * 64, "t", None, "A")
        self.assertIn("already been consumed", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [keyed.name])  # the arm marker this launch created was removed again
        rr.consume_markers(str(self.markers), "8" * 64, "t", None, "A")  # another authorization can still use the arm

    def test_the_preflight_names_the_pilot_arm(self) -> None:
        rr.consume_markers(str(self.markers), "a" * 64, "t", None, "A")
        with self.assertRaises(rr.MarkerExists) as caught:
            rr.preflight_markers(str(self.markers), "b" * 64, None, "A")
        self.assertIn("arm A", str(caught.exception))

    def test_concurrent_launches_of_one_arm_have_exactly_one_winner(self) -> None:
        import threading
        wins, errors = [], []

        def go(i: int) -> None:
            try:
                rr.consume_markers(str(self.markers), f"{i:064x}", "t", None, "A")
                wins.append(i)
            except rr.MarkerExists:
                errors.append(i)
        threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((len(wins), len(errors)), (1, 7))
        self.assertEqual([n for n in os.listdir(self.markers) if n.startswith("authorization-")].__len__(), 1)  # losers removed their own keyed marker


class EndToEnd(ob.HermeticGate):
    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "emit_events.py").write_text(ob.EMIT_EVENTS)
        patcher = approved()
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_pilot(self, arm: str, events: list[dict]) -> dict:
        self.factory_args = {"script": str(self.tmp / "emit_events.py"), "per": json.dumps(events), "count": 1, "delay": 0.3}
        self.run_gate(self.write_auth(pilot_doc(self, arm=arm)))
        return self.read_result()

    def test_an_arm_b_run_records_its_profile_and_arm_and_spends_only_its_own_marker(self) -> None:
        res = self.run_pilot("B", [{"input": 200_000}, {"input": 150_000}])  # primary 350,000 >= 340,000
        self.assertEqual((res["status"], res["stop_reason"], res["stopped_by_limits"], res["limits_profile"], res["arm"]),
                         ("completed", "token_threshold", ["primary"], rr.PILOT_STAGE1, "B"))
        self.assertEqual((res["limits"]["primary"]["stop_threshold_tokens"], res["limits"]["backstop"]["stop_threshold_tokens"]), (340_000, 5_100_000))
        names = os.listdir(self.markers)
        self.assertIn("stage1-pilot-arm-B.used", names)
        self.assertNotIn(rr.GLOBAL_MARKER, names)
        self.assertEqual(len([n for n in names if n.startswith("authorization-")]), 1)

    def test_an_arm_c_run_reaches_the_launcher_with_the_45_minute_wall_cap(self) -> None:
        seen = {}
        real = launcher.CohortConfig

        def spy(**kw):
            seen.update(kw)
            return real(**kw)
        with mock.patch.object(launcher, "CohortConfig", spy):
            res = self.run_pilot("C", [{"input": 200_000}, {"input": 150_000}])
        self.assertEqual((seen["wall_cap_s"], seen["arm"]), (2_700.0, "C"))
        self.assertEqual((res["arm"], res["limits_profile"]), ("C", rr.PILOT_STAGE1))
        self.assertIn("stage1-pilot-arm-C.used", os.listdir(self.markers))

    def test_a_second_run_of_the_same_arm_is_refused_before_it_starts(self) -> None:
        self.run_pilot("A", [{"input": 200_000}, {"input": 150_000}])
        with self.assertRaises(rr.MarkerExists):
            self.run_gate(self.write_auth(pilot_doc(self, arm="A", case_id="wc-f05-isolated", task_family="wc-f05"), name="second.json"), out="out2")


if __name__ == "__main__":
    unittest.main()
