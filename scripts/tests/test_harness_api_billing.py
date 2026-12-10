"""Tests of the API-billing mode of the real-run gate: the same single cohort, billed to API credits instead of a subscription login.

Fakes only: no real CLI is started, no network is used and no real credential is read. The "key" in these tests is an invented string in a temporary
file; the tests check where it goes (the two agent processes' environment at spawn) and where it never goes (argv, result, ledger, transcript, exception text,
the launcher's own environment). The default subscription path is checked to be unchanged.
"""
from __future__ import annotations

import json
import os
import sys
import types
import unittest
from unittest import mock

import test_harness_real_run as base

rr, launcher, col, ada = base.rr, base.launcher, base.col, base.ada

FAKE_KEY = "fake-test-key-" + "x" * 24  # invented; never a real credential
SOURCE = rr.API_KEY_SOURCE_ENV

# The first agent prints the given raw events after its init event; both agents record, in a file named by their own pid, whether the key they were
# given is the fake one and which credential-like names they hold besides it. Nothing else is written.
EMIT_API = """import json, os, sys, time
events, out_dir, first, leak = json.loads(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]
names = sorted(n for n in os.environ if n.startswith("ANTHROPIC") or n.startswith("CLAUDE_CODE_USE") or n.endswith("_KEY") or n.endswith("TOKEN"))
with open(os.path.join(out_dir, "env-%d.json" % os.getpid()), "w") as fh:
    json.dump({"key_matches": os.environ.get("ANTHROPIC_API_KEY") == __KEY__, "names": names}, fh)
print(json.dumps({"event": "init", "config": {"model_id": "claude-test-model-1", "tools": ["Edit", "Bash", "StructuredOutput"], "skills": [], "mcp_servers": [], "instruction_files": [], "env_names": ["PATH"]}}), flush=True)
if first and leak == "exact":
    sys.stderr.write("oops " + __KEY__ + "\\n"); sys.stderr.flush()
if first and leak == "shape":
    print("sk" + "-ant-" + "A" * 30, flush=True)
if first:
    time.sleep(1.0)  # the other agent must have reported its own init event before anything here can stop the run
    for ev in events:
        print(json.dumps(ev), flush=True)
        time.sleep(0.3)
time.sleep(300)
""".replace("__KEY__", repr(FAKE_KEY))


class ApiStub(base.RealStub):
    """A real-class stub that reports the pinned API key source and understands two extra raw events: `cost` and `result` (a terminal result with no cost)."""
    source = SOURCE
    argvs: list = []
    leak = "none"

    def parse(self, line: bytes):
        try:
            doc = json.loads(line)
        except ValueError:
            doc = None
        if isinstance(doc, dict) and doc.get("event") == "cost":
            return [{"kind": "cost", "usd": doc.get("usd")}]
        if isinstance(doc, dict) and doc.get("event") == "result":
            return [{"kind": "usage_check", "status": "ok"}]
        events = super().parse(line)
        for ev in events:
            if ev["kind"] == "init":
                ev["config"]["api_key_source"] = self.source
        return events

    def argv(self, ctx):
        out = [sys.executable, "-B", "-I", self.script, json.dumps(self.per), self.count, str(1 if ctx.index == 0 else 0), self.leak]
        self.clone = ctx.clone
        ApiStub.argvs.append(list(out))
        return out


class ApiCase(base.GateCase):
    def setUp(self) -> None:
        super().setUp()
        for name in ("MANAGED_FILES", "MANAGED_DIRS"):  # the host's managed settings are out of the picture, as in the Option B tests
            patcher = mock.patch.object(rr, name, ())
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.tmp / "emit_api.py").write_text(EMIT_API)
        (self.tmp / "envs").mkdir()
        (self.tmp / "keys").mkdir()
        self.key = self.tmp / "keys" / "key"
        self.write_key()
        ApiStub.argvs = []
        self.stub_args: dict = {"per": [], "source": SOURCE}
        rr.ADAPTER_FACTORIES["claude_code"] = self.api_factory

    def write_key(self, content: str = FAKE_KEY + "\n", mode: int = 0o600) -> None:
        if os.path.lexists(self.key):
            os.unlink(self.key)
        self.key.write_text(content)
        os.chmod(self.key, mode)

    def api_factory(self, settings, auth):
        def make():
            stub = ApiStub(script=str(self.tmp / "emit_api.py"))
            stub.per, stub.count, stub.source = self.stub_args["per"], str(self.tmp / "envs"), self.stub_args["source"]
            stub.leak = self.stub_args.get("leak", "none")
            return stub
        return (make(), make()), ("correct", "correct")

    def api_doc(self, **over) -> dict:
        p, b = rr.OPTION_B_PRIMARY, rr.OPTION_B_BACKSTOP
        doc = self.auth_doc(token_components=list(p["components"]), token_cap=p["cap"], stop_threshold=p["stop"], backstop_components=list(b["components"]),
                            backstop_cap=b["cap"], backstop_stop_threshold=b["stop"], limits_profile=rr.OPTION_B, billing_mode=rr.API, api_key_file=str(self.key),
                            api_spend_cap_usd=5.0, console_spend_limit_attested=True, api_credit_balance_before_usd=12.5, api_key_source=SOURCE,
                            api_spend_control=rr.SPEND_ATTESTED)
        for name in rr.SUBSCRIPTION_ONLY_KEYS:
            del doc[name]
        doc.update(over)
        return doc

    def waiver_doc(self, **over) -> dict:
        doc = self.api_doc(api_spend_control=rr.SPEND_WAIVED, console_spend_limit_attested=False, owner_waiver_record="Owner waived Console balance, spend limit and auto-reload confirmation on 2026-12-09.")
        del doc["api_credit_balance_before_usd"]
        doc.update(over)
        return doc

    def run_waived(self, events: list[dict] | None = None, **over) -> dict:
        self.stub_args["per"] = events or []
        self.run_gate(self.write_auth(self.waiver_doc(**over)), usage_before=None)
        return self.read_result()

    def run_api(self, events: list[dict] | None = None, **doc_over) -> dict:
        self.stub_args["per"] = events or []
        self.run_gate(self.write_auth(self.api_doc(**doc_over)), usage_before=None)
        return self.read_result()

    def refused(self, doc: dict | None = None, **kw) -> None:
        self.assertRefusedBeforeStart(auth=self.write_auth(self.api_doc() if doc is None else doc), usage_before=None, **kw)

    def all_text(self, directory) -> str:
        parts = []
        for dirpath, _, names in os.walk(directory):
            for n in names:
                with open(os.path.join(dirpath, n), "rb") as fh:
                    parts.append(fh.read().decode("utf-8", "replace"))
        return "\n".join(parts)


class DefaultPathUnchangedTest(ApiCase):
    def test_the_default_authorization_has_no_billing_mode_and_adds_no_api_arguments(self) -> None:
        auth = rr.load_authorization(*self.write_auth())
        self.assertNotIn(rr.BILLING_MODE_KEY, auth.doc)
        self.assertEqual(rr.billing_mode_of(auth.doc), rr.SUBSCRIPTION)
        self.assertEqual(rr.billing_kwargs(auth.doc), {})

    def test_the_default_result_keeps_its_weekly_usage_and_has_no_api_fields(self) -> None:
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        self.run_gate()
        res = self.read_result()
        self.assertIn("weekly_usage", res)
        for key in ("billing_mode", "api_cost_usd", "api_credit_balance", "console_spend_limit_attested"):
            self.assertNotIn(key, res)
        self.assertEqual(res["provenance"]["login_type"], "attested_in_authorization")

    def test_the_default_still_refuses_an_api_key_in_the_environment_and_a_missing_usage_percentage(self) -> None:
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        self.assertRefusedBeforeStart(probes=self.probes(environ={"ANTHROPIC_API_KEY": "x"}))
        self.assertRefusedBeforeStart(usage_before=None)

    def test_the_default_pins_and_cohort_configuration_carry_no_cost_limit(self) -> None:
        cfg = launcher.CohortConfig(case_id="wc-f05-isolated", arm="C", adapters=(), behaviors=("correct", "correct"), workspace_dir=self.workspace, run_root=str(self.tmp / "runs"),
                                    out_dir=str(self.tmp / "d"), eval_home=str(self.tmp / "home"), token_definition=launcher.TokenDefinition(list(rr.APPROVED["components"])),
                                    token_cap=50_000, wall_cap_s=60, checklist=lambda i: {}, pinned_config={}, toolchain_roots=[], accept_partial_access_log=True)
        self.assertEqual(set(launcher.definition_pins(cfg)), {"enforcing_components", "token_cap", "stop_when_total_times_100_at_least", "wall_cap_s"})
        self.assertEqual((cfg.api_key_file, cfg.api_cost_cap_usd, cfg.api_cost_stop_usd), (None, None, None))
        cfg.api_key_file, cfg.api_cost_cap_usd, cfg.api_cost_stop_usd = "/k", 5.0, 4.25
        self.assertEqual(launcher.definition_pins(cfg)["api_cost_usd"], {"cap": 5.0, "stop": 4.25})

    def test_option_b_under_the_subscription_login_is_still_refused(self) -> None:
        self.assertEqual(rr.OWNER_APPROVED_LIMIT_PROFILES, frozenset({rr.DEFAULT_LIMITS_PROFILE}))
        doc = self.api_doc()
        for key in rr.API_ONLY_KEYS:
            del doc[key]
        doc.update({name: self.auth_doc()[name] for name in rr.SUBSCRIPTION_ONLY_KEYS})
        with self.assertRaises(rr.GateError):
            rr.validate_authorization(doc)


class ApprovalTest(ApiCase):
    def test_the_approved_profile_is_exactly_api_with_option_b(self) -> None:
        self.assertEqual(rr.OWNER_APPROVED_API_PROFILES, frozenset({(rr.API, rr.OPTION_B), (rr.API, rr.OPTION_C)}))
        rr.validate_authorization(self.api_doc())

    def test_api_is_refused_when_the_approved_set_does_not_name_the_pair(self) -> None:
        with mock.patch.object(rr, "OWNER_APPROVED_API_PROFILES", frozenset()):
            self.refused()

    def test_api_with_the_approved_single_limit_or_another_profile_is_refused_before_any_marker(self) -> None:
        single = self.auth_doc(billing_mode=rr.API, api_key_file=str(self.key), api_spend_cap_usd=5.0, console_spend_limit_attested=True, api_credit_balance_before_usd=1, api_spend_control=rr.SPEND_ATTESTED,
                               api_key_source=SOURCE)
        for name in rr.SUBSCRIPTION_ONLY_KEYS:
            del single[name]
        self.refused(single)
        for name in ("option_c", "OPTION_B", rr.DEFAULT_LIMITS_PROFILE, None):
            with self.subTest(name):
                with self.assertRaises(rr.GateError):
                    rr.validate_authorization(self.api_doc(limits_profile=name))

    def test_unknown_or_default_spelled_billing_modes_are_refused(self) -> None:
        for name in ("subscription", "API", "key", "", None, 1, ["api"]):
            with self.subTest(repr(name)):
                with self.assertRaises(rr.GateError):
                    rr.validate_authorization(self.api_doc(billing_mode=name))

    def test_the_subscription_only_attestations_may_not_ride_along_and_the_api_ones_may_not_be_missing(self) -> None:
        for name, value in (("login_type", "subscription"), ("paid_overage_disabled", True), ("observed_auth_method", base.AUTH_METHOD)):
            with self.subTest(name), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(**{name: value}))
        for name in rr.API_ONLY_KEYS[1:]:
            doc = self.api_doc()
            del doc[name]
            with self.subTest(name), self.assertRaises(rr.GateError):
                rr.validate_authorization(doc)


class FieldValidationTest(ApiCase):
    def test_the_spend_cap_is_the_approved_constant(self) -> None:
        self.assertEqual((rr.API_SPEND_CAP_USD, rr.API_SPEND_STOP_USD), (5.0, 4.25))
        self.assertEqual(int(rr.API_SPEND_CAP_USD * 85), int(rr.API_SPEND_STOP_USD * 100))  # exactly 85%
        rr.validate_authorization(self.api_doc(api_spend_cap_usd=5))
        for bad in (4.99, 5.01, 10, 0, -5.0, True, "5", None, float("nan"), float("inf")):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(api_spend_cap_usd=bad))

    def test_the_console_limit_attestation_and_the_balance_are_required_and_typed(self) -> None:
        for bad in (False, None, "true", 1):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(console_spend_limit_attested=bad))
        for bad in (-1, True, "12", None, float("nan"), float("inf"), 2_000_000):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(api_credit_balance_before_usd=bad))
        rr.validate_authorization(self.api_doc(api_credit_balance_before_usd=0))

    def test_the_pinned_key_source_must_name_an_env_key_never_a_login_or_a_stored_key(self) -> None:
        for good in (SOURCE, "ANTHROPIC_API_KEY_ENV"):
            rr.validate_authorization(self.api_doc(api_key_source=good))
        for bad in ("none", "None", "oauth", "/login managed key", "claude.ai", "claudeai", "subscription", "user", "project", "org", "temporary", rr.NOT_REPORTED, "", None, 3):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(api_key_source=bad))

    def test_the_key_file_must_be_an_absolute_path_string(self) -> None:
        for bad in ("keys/key", "", None, 3, "/k\0ey"):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(api_key_file=bad))

    def test_the_command_line_takes_exactly_one_of_usage_before_and_api_billing(self) -> None:
        import contextlib
        import io
        common = ["--authorization", "a", "--authorization-sha256", "b", "--config", "c", "--canary-file", "d", "--out-dir", "e"]
        for extra in ([], ["--usage-before", "1", "--api-billing"]):
            with self.subTest(extra), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                rr.main(["run", *common, *extra])
            self.assertEqual(raised.exception.code, 2)

    def test_the_weekly_percentage_does_not_apply_to_api_billing(self) -> None:
        self.assertRefusedBeforeStart(auth=self.write_auth(self.api_doc()), usage_before=10.0)


class KeyFileTest(ApiCase):
    def test_a_missing_file_a_wrong_mode_an_empty_file_and_a_directory_are_refused_before_any_marker(self) -> None:
        os.unlink(self.key)
        self.refused()
        self.write_key(mode=0o644)
        self.refused()
        self.write_key(mode=0o640)
        self.refused()
        self.write_key(content="")
        self.refused()
        os.unlink(self.key)
        os.mkdir(self.key, 0o700)
        self.refused()

    def test_a_symlink_is_refused_whatever_it_points_at(self) -> None:
        target = self.tmp / "keys" / "real"
        target.write_text(FAKE_KEY)
        os.chmod(target, 0o600)
        os.unlink(self.key)
        os.symlink(target, self.key)
        self.refused()

    def test_a_key_file_inside_a_directory_the_run_uses_is_refused(self) -> None:
        for where in ("watch", "bundle", "home"):
            inside = self.tmp / where / "key"
            inside.write_text(FAKE_KEY)
            os.chmod(inside, 0o600)
            with self.subTest(where):
                self.refused(self.api_doc(api_key_file=str(inside)))
            os.unlink(inside)

    def test_a_key_file_inside_the_run_root_is_refused(self) -> None:
        inside = self.tmp / "runs" / "key"
        inside.write_text(FAKE_KEY)
        os.chmod(inside, 0o600)
        with self.assertRaises(rr.GateError):
            rr.check_api_key_file(str(inside), [str(self.tmp / "runs")])

    def test_a_key_file_inside_the_repository_is_refused(self) -> None:
        fake_repo = self.tmp / "fakerepo"
        fake_repo.mkdir()
        inside = fake_repo / "key"
        inside.write_text(FAKE_KEY)
        os.chmod(inside, 0o600)
        with mock.patch.object(rr, "REPO", fake_repo):
            self.refused(self.api_doc(api_key_file=str(inside)))

    def test_the_check_reads_metadata_only(self) -> None:
        with mock.patch.object(rr.os, "open", side_effect=lambda *a, **k: self.fail("the preflight must not open the key file")) as opened:
            rr.check_api_key_file(str(self.key), [])
        self.assertFalse(opened.called)

    def test_the_spawn_time_reader_refuses_a_bad_file_without_quoting_it(self) -> None:
        self.assertEqual(launcher.read_api_key(str(self.key)), FAKE_KEY)
        for content in (FAKE_KEY + " second token", "two\nlines " + FAKE_KEY, FAKE_KEY + "é", " \n"):
            self.write_key(content=content)
            with self.subTest(repr(content[:6])):
                with self.assertRaises(launcher.LauncherError) as raised:
                    launcher.read_api_key(str(self.key))
                self.assertNotIn(FAKE_KEY, str(raised.exception))
                self.assertNotIn("second", str(raised.exception))
        self.write_key(mode=0o644)
        with self.assertRaises(launcher.LauncherError) as raised:
            launcher.read_api_key(str(self.key))
        self.assertNotIn(FAKE_KEY, str(raised.exception))


class KeyHandlingTest(ApiCase):
    def test_the_key_reaches_only_the_two_agents_environment_and_nothing_that_is_recorded(self) -> None:
        res = self.run_api([{"event": "usage", "id": "m0", "input": 90_000, "cache_creation": 0, "cache_read": 0, "output": 0}])
        self.assertEqual(res["status"], "completed")
        envs = [json.loads((self.tmp / "envs" / n).read_text()) for n in sorted(os.listdir(self.tmp / "envs"))]
        self.assertEqual(len(envs), 2)  # both agents
        for env in envs:
            self.assertTrue(env["key_matches"])
            self.assertEqual(env["names"], ["ANTHROPIC_API_KEY"])  # no other credential or provider-switching name
        self.assertNotIn(FAKE_KEY, " ".join(" ".join(a) for a in ApiStub.argvs))
        self.assertNotIn(FAKE_KEY, self.all_text(self.tmp / "out"))
        self.assertNotIn(FAKE_KEY, json.dumps(res))
        self.assertNotIn("ANTHROPIC_API_KEY", os.environ)  # the launcher's own environment never held it

    def test_an_ambient_key_in_the_launchers_environment_is_refused_before_any_marker(self) -> None:
        self.assertRefusedBeforeStart(auth=self.write_auth(self.api_doc()), usage_before=None, probes=self.probes(environ={"ANTHROPIC_API_KEY": "ambient"}))

    def test_every_other_denied_variable_stays_denied_in_the_launchers_environment(self) -> None:
        for name in rr.DENIED_ENV:
            with self.subTest(name):
                self.assertRefusedBeforeStart(auth=self.write_auth(self.api_doc()), usage_before=None, probes=self.probes(environ={name: "x"}))
                for f in os.listdir(self.markers):
                    os.unlink(self.markers / f)

    def test_the_agent_environment_assertion_still_refuses_the_key_name_in_a_built_environment(self) -> None:
        state = types.SimpleNamespace(env={"PATH": "/usr/bin", "ANTHROPIC_API_KEY": "x"})
        with self.assertRaises(rr.GateError):
            rr.verify_agent_environment([state])

    def test_a_malformed_file_is_refused_before_the_markers_are_spent_and_never_quoted(self) -> None:
        self.write_key(content=FAKE_KEY + " trailing")  # passes the metadata checks of the preflight, fails the one read before the markers
        with self.assertRaises(launcher.LauncherError) as raised:
            self.run_gate(self.write_auth(self.api_doc()), usage_before=None)
        self.assertNotIn(FAKE_KEY, str(raised.exception))
        self.assertEqual(os.listdir(self.markers), [])  # nothing consumed
        self.assertFalse((self.tmp / "out" / rr.RESULT_NAME).exists())  # and no result: the cohort never started
        self.assertEqual(os.listdir(self.tmp / "envs"), [])  # no agent ran
        self.assertNotIn(FAKE_KEY, self.all_text(self.tmp / "out") if (self.tmp / "out").exists() else "")

    def test_the_key_is_not_kept_by_the_launcher_after_the_agents_are_spawned(self) -> None:
        seen: dict = {}
        real = launcher.Cohort.run_agents

        def spy(cohort):
            real(cohort)
            seen["after"] = cohort._api_key
        self.stub_args["per"] = [{"event": "cost", "usd": 4.25}]
        with mock.patch.object(launcher.Cohort, "run_agents", spy):
            self.run_gate(self.write_auth(self.api_doc()), usage_before=None)
        self.assertIsNone(seen["after"])


class HardeningTest(ApiCase):
    def test_the_key_is_not_left_on_the_cohort_when_before_start_refuses(self) -> None:
        seen: dict = {}
        real = launcher.Cohort.run_agents

        def refuse(cohort):
            seen["during"] = cohort._api_key
            raise launcher.LauncherError("spawn failed")
        with mock.patch.object(launcher.Cohort, "run_agents", refuse), mock.patch.object(rr.launcher.Cohort, "execute", launcher.Cohort.execute):
            prep = rr.prepare(*self.write_auth(self.api_doc()), self.config(), str(self.tmp / "canary.txt"), str(self.tmp / "o"), usage_before=None, probes=self.probes())
            cohort = launcher.Cohort(prep.cfg)
            cohort.setup()
            self.addCleanup(cohort.close)
            with self.assertRaises(launcher.LauncherError):
                cohort.execute()
        self.assertEqual(seen.get("during"), FAKE_KEY)
        self.assertIsNone(cohort._api_key)
        self.assertIs(real, launcher.Cohort.run_agents)

    def test_the_key_is_not_left_when_before_start_itself_raises(self) -> None:
        prep = rr.prepare(*self.write_auth(self.api_doc()), self.config(), str(self.tmp / "canary.txt"), str(self.tmp / "o"), usage_before=None, probes=self.probes())
        prep.cfg.before_start = lambda c: (_ for _ in ()).throw(launcher.LauncherError("refused"))
        cohort = launcher.Cohort(prep.cfg)
        cohort.setup()
        self.addCleanup(cohort.close)
        with self.assertRaises(launcher.LauncherError):
            cohort.execute()
        self.assertIsNone(cohort._api_key)

    def test_a_key_file_with_more_than_one_hard_link_is_refused(self) -> None:
        other = self.tmp / "keys" / "second-name"
        os.link(self.key, other)
        with self.assertRaises(rr.GateError):
            rr.check_api_key_file(str(self.key), [])
        with self.assertRaises(launcher.LauncherError):
            launcher.read_api_key(str(self.key))
        self.refused()

    def test_the_size_limit_is_enforced_on_what_was_read_as_well(self) -> None:
        real_read = launcher.os.read
        with mock.patch.object(launcher.os, "read", lambda fd, n: real_read(fd, n) + b"x" * (launcher.API_KEY_MAX_BYTES + 1)):
            with self.assertRaises(launcher.LauncherError):
                launcher.read_api_key(str(self.key))
        self.write_key(content="k" * (launcher.API_KEY_MAX_BYTES + 1))
        with self.assertRaises(rr.GateError):
            rr.check_api_key_file(str(self.key), [])


class KeyExposureScanTest(ApiCase):
    def run_leaky(self, leak: str) -> tuple[dict, str]:
        import contextlib
        import io
        self.stub_args["leak"] = leak
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                res = self.run_api([{"event": "cost", "usd": 4.25}])
            except launcher.NotRecordable:  # the frozen checklist itself stops on a secret-shaped string: the cohort is not recorded, and the result still says why
                res = self.read_result()
        return res, err.getvalue()

    def test_a_clean_run_records_the_scan_and_is_not_tainted(self) -> None:
        res, err = self.run_leaky("none")
        scan = res["key_exposure_scan"]
        self.assertEqual((scan["hits"], scan["exact_key_compared"], res["tainted"]), (0, True, False))
        self.assertGreater(scan["scanned"], 2)
        self.assertNotIn("KEY EXPOSURE", err)

    def test_the_exact_key_in_an_agents_stderr_taints_the_result_without_printing_it(self) -> None:
        res, err = self.run_leaky("exact")
        self.assertTrue(res["tainted"])
        self.assertGreaterEqual(res["key_exposure_scan"]["hits"], 1)
        self.assertIn("Rotate the key", err)
        for text in (err, json.dumps(res)):
            self.assertNotIn(FAKE_KEY, text)

    def test_a_key_shaped_string_in_a_stream_taints_the_result_without_printing_it(self) -> None:
        shaped = "sk" + "-ant-" + "A" * 30
        res, err = self.run_leaky("shape")
        self.assertTrue(res["tainted"])
        self.assertNotIn(shaped, err + json.dumps(res))

    def test_a_key_in_a_commit_of_a_clone_is_found(self) -> None:
        import subprocess
        import types as t
        clone = self.tmp / "clone"
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        (clone / "f.txt").write_text("sk" + "-ant-" + "B" * 30)
        env = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@i", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@i", "PATH": "/usr/bin:/bin", "HOME": str(self.tmp)}
        subprocess.run(["git", "-C", str(clone), "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", str(clone), "commit", "-q", "-m", "x"], check=True, env=env)
        os.unlink(clone / "f.txt")  # gone from the tree, still in history
        subprocess.run(["git", "-C", str(clone), "commit", "-qam", "rm"], check=True, env=env)
        cohort = t.SimpleNamespace(states=[t.SimpleNamespace(stream=b"", clone=str(clone))], run_dir=None, origin=None, git=launcher.shutil.which("git"), git_env=env)
        scan = rr.scan_key_exposure(cohort, str(self.tmp / "nowhere"), str(self.key))
        self.assertEqual(scan["hits"], 1)


class ScanFailClosedTest(ApiCase):
    def test_a_clean_complete_scan_is_recordable_and_unknown_is_tainted(self) -> None:
        clean = {"scanned": 5, "hits": 0, "unreadable": 0, "skipped_large": 0, "exact_key_compared": True}
        self.assertFalse(rr.scan_tainted(clean))
        for over in ({"hits": 1}, {"unreadable": 1}, {"skipped_large": 1}):
            self.assertTrue(rr.scan_tainted({**clean, **over}), over)
        self.assertTrue(rr.scan_tainted(None))

    def test_a_scan_that_raises_taints_the_result_and_makes_it_not_recordable(self) -> None:
        import contextlib
        import io
        err = io.StringIO()
        with mock.patch.object(rr, "scan_key_exposure", side_effect=RuntimeError("boom")), contextlib.redirect_stderr(err):
            res = self.run_api([{"event": "cost", "usd": 4.25}])
        self.assertEqual((res["tainted"], res["recordable"], res["key_exposure_scan"]), (True, False, None))
        self.assertIn("Rotate the key", err.getvalue())

    def test_a_large_file_or_an_unreadable_one_is_counted_and_taints(self) -> None:
        import types as t
        run_dir = self.tmp / "rd"
        run_dir.mkdir()
        (run_dir / "big.bin").write_bytes(b"x" * 10)
        cohort = t.SimpleNamespace(states=[], run_dir=str(run_dir), origin=None)
        with mock.patch.object(rr, "MAX_SCAN_ITEM_BYTES", 5):
            scan = rr.scan_key_exposure(cohort, str(self.tmp / "nowhere"), str(self.key))
        self.assertEqual(scan["skipped_large"], 1)
        self.assertTrue(rr.scan_tainted(scan))

    def test_a_failing_git_history_read_is_counted_unreadable(self) -> None:
        import types as t
        bad = self.tmp / "notarepo"
        bad.mkdir()
        cohort = t.SimpleNamespace(states=[t.SimpleNamespace(stream=b"", clone=str(bad))], run_dir=None, origin=None, git=launcher.shutil.which("git"),
                                   git_env={"PATH": "/usr/bin:/bin", "HOME": str(self.tmp), "GIT_CEILING_DIRECTORIES": str(self.tmp)})
        scan = rr.scan_key_exposure(cohort, str(self.tmp / "nowhere"), str(self.key))
        self.assertGreaterEqual(scan["unreadable"], 1)
        self.assertTrue(rr.scan_tainted(scan))

    def test_an_unavailable_exact_key_comparison_taints(self) -> None:
        self.assertTrue(rr.scan_tainted({"scanned": 5, "hits": 0, "unreadable": 0, "skipped_large": 0, "exact_key_compared": False}))
        self.write_key(content=FAKE_KEY + " bad")  # unreadable as a key now: the exact comparison cannot run
        import types as t
        scan = rr.scan_key_exposure(t.SimpleNamespace(states=[], run_dir=None, origin=None), str(self.tmp / "out2"), str(self.key))
        self.assertFalse(scan["exact_key_compared"])
        self.assertTrue(rr.scan_tainted(scan))

    def test_a_missing_expected_directory_or_repository_and_a_walk_error_are_unreadable(self) -> None:
        import types as t
        cohort = t.SimpleNamespace(states=[], run_dir=str(self.tmp / "gone"), origin=str(self.tmp / "gone.git"), git="git", git_env={})
        scan = rr.scan_key_exposure(cohort, str(self.tmp / "gone2"), str(self.key))
        self.assertEqual(scan["unreadable"], 3)
        locked = self.tmp / "locked"
        (locked / "sub").mkdir(parents=True)
        os.chmod(locked / "sub", 0)
        self.addCleanup(os.chmod, locked / "sub", 0o700)
        scan = rr.scan_key_exposure(t.SimpleNamespace(states=[], run_dir=str(locked), origin=None), str(self.tmp / "gone3"), str(self.key))
        self.assertGreaterEqual(scan["unreadable"], 2)

    def test_the_balance_is_not_recorded_on_a_tainted_or_verdictless_result(self) -> None:
        self.run_api([{"event": "cost", "usd": 4.25}])
        path = self.tmp / "out" / rr.RESULT_NAME
        good = json.loads(path.read_text())
        for over in ({"tainted": True, "recordable": False}, {"tainted": False, "recordable": False}, {"tainted": None}):
            doc = {**good, **over}
            path.write_text(json.dumps(doc))
            with self.subTest(over), self.assertRaises(rr.GateError) as raised:
                rr.record_api_balance(str(path), 7.0)
            self.assertNotIn(FAKE_KEY, str(raised.exception))
        del good["recordable"]
        path.write_text(json.dumps(good))
        with self.assertRaises(rr.GateError):
            rr.record_api_balance(str(path), 7.0)

    def test_a_clean_run_result_is_recordable(self) -> None:
        res = self.run_api([{"event": "cost", "usd": 4.25}])
        self.assertEqual((res["tainted"], res["recordable"], res["key_exposure_scan"]["skipped_large"]), (False, True, 0))


class OwnerWaiverTest(ApiCase):
    def test_a_truthful_waiver_is_accepted_with_the_balance_absent_or_null(self) -> None:
        rr.validate_authorization(self.waiver_doc())
        rr.validate_authorization(self.waiver_doc(api_credit_balance_before_usd=None))

    def test_a_waiver_that_attests_or_supplies_a_balance_is_refused(self) -> None:
        for over in ({"console_spend_limit_attested": True}, {"console_spend_limit_attested": None}, {"api_credit_balance_before_usd": 12.5}, {"api_credit_balance_before_usd": 0}):
            with self.subTest(over), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.waiver_doc(**over))

    def test_the_waiver_record_is_required_non_empty_short_and_free_of_key_shaped_text(self) -> None:
        for bad in ("", "   ", None, 3, "x" * 301, "owner " + "sk" + "-ant-" + "A" * 30, "bad\x00"):
            with self.subTest(repr(bad)[:20]), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.waiver_doc(owner_waiver_record=bad))
        doc = self.waiver_doc()
        del doc["owner_waiver_record"]
        with self.assertRaises(rr.GateError):
            rr.validate_authorization(doc)
        rr.validate_authorization(self.waiver_doc(owner_waiver_record="x" * 300))

    def test_the_spend_control_is_required_and_closed_and_the_attested_path_rejects_a_waiver_record(self) -> None:
        for bad in ("waived", "", None, ["owner_waiver"]):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.api_doc(api_spend_control=bad))
        doc = self.api_doc()
        del doc["api_spend_control"]
        with self.assertRaises(rr.GateError):
            rr.validate_authorization(doc)
        with self.assertRaises(rr.GateError):
            rr.validate_authorization(self.api_doc(owner_waiver_record="x"))
        doc = self.api_doc()
        del doc["api_credit_balance_before_usd"]
        with self.assertRaises(rr.GateError):  # attested needs its balance
            rr.validate_authorization(doc)

    def test_every_other_requirement_still_holds_under_a_waiver(self) -> None:
        for over in ({"api_spend_cap_usd": 6.0}, {"api_key_source": "none"}, {"limits_profile": rr.DEFAULT_LIMITS_PROFILE}, {"api_key_file": "relative"}):
            with self.subTest(over), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.waiver_doc(**over))
        os.unlink(self.key)
        self.assertRefusedBeforeStart(auth=self.write_auth(self.waiver_doc()), usage_before=None)

    def test_a_waived_run_records_the_waiver_truthfully_and_prints_the_notice(self) -> None:
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            res = self.run_waived([{"event": "cost", "usd": 4.25}])
        self.assertEqual((res["api_spend_control"], res["console_spend_limit_attested"], res["console_spend_limit_verified"], res["api_credit_balance_before_usd"]),
                         ("owner_waiver", False, False, None))
        self.assertEqual(res["api_credit_balance"]["before_usd"], None)
        self.assertIn("Owner waived", res["owner_waiver_record"])
        self.assertEqual(res["spend_controls_notice"], rr.WAIVER_NOTICE)
        self.assertEqual((res["api_cost_stop_usd"], res["api_cost_cap_usd"], res["stopped_by_limits"]), (4.25, 5.0, ["cost"]))
        self.assertIn("WAIVED by owner, not verified: Console spend limit/balance/auto-reload; USD stop is best-effort", err.getvalue())
        self.assertTrue(any("best-effort" in line for line in res["limitations"]))

    def test_the_attested_result_keeps_its_fields_and_has_no_waiver_fields(self) -> None:
        res = self.run_api([{"event": "cost", "usd": 4.25}])
        self.assertEqual((res["api_spend_control"], res["console_spend_limit_attested"], res["api_credit_balance"]["before_usd"]), ("console_limit_attested", True, 12.5))
        for key in ("console_spend_limit_verified", "owner_waiver_record", "spend_controls_notice"):
            self.assertNotIn(key, res)

    def test_preflight_prints_the_waiver_notice_and_the_attested_one_does_not(self) -> None:
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            out = rr.preflight(*self.write_auth(self.waiver_doc()), self.config(), str(self.canary), str(self.tmp / "pf"), usage_before=None, probes=self.probes())
        self.assertEqual(out["spend_controls_notice"], rr.WAIVER_NOTICE)
        out = rr.preflight(*self.write_auth(self.api_doc()), self.config(), str(self.canary), str(self.tmp / "pf2"), usage_before=None, probes=self.probes())
        self.assertNotIn("spend_controls_notice", out)

    def test_record_api_balance_after_usd_is_optional_only_under_a_waiver_and_still_refuses_a_tainted_result(self) -> None:
        self.run_waived([{"event": "cost", "usd": 4.25}])
        path = str(self.tmp / "out" / rr.RESULT_NAME)
        rr.record_api_balance(path, None)
        self.assertIsNone(self.read_result()["api_credit_balance"]["after_usd"])
        self.assertEqual(rr.main(["record-api-balance", "--result", path]), 0)
        rr.record_api_balance(path, 3.5)  # a value may still be recorded when the owner has one
        self.assertEqual(self.read_result()["api_credit_balance"]["after_usd"], 3.5)
        doc = self.read_result()
        doc.update(tainted=True, recordable=False)
        (self.tmp / "out" / rr.RESULT_NAME).write_text(json.dumps(doc))
        with self.assertRaises(rr.GateError):
            rr.record_api_balance(path, None)

    def test_after_usd_stays_required_when_the_balance_was_attested(self) -> None:
        self.run_api([{"event": "cost", "usd": 4.25}])
        with self.assertRaises(rr.GateError):
            rr.record_api_balance(str(self.tmp / "out" / rr.RESULT_NAME), None)


class NoSilentFallbackTest(ApiCase):
    def test_a_matching_key_source_lets_the_run_complete(self) -> None:
        res = self.run_api([{"event": "usage", "id": "m0", "input": 90_000, "cache_creation": 0, "cache_read": 0, "output": 0}])
        self.assertEqual((res["status"], res["init_mismatch"]), ("completed", None))

    def test_a_login_or_other_key_source_in_the_init_event_ends_both_agents(self) -> None:
        for source in ("none", "oauth", "/login managed key", "user", "apiKeyHelper", None):
            with self.subTest(repr(source)):
                for f in os.listdir(self.markers):
                    os.unlink(self.markers / f)
                for name in os.listdir(self.tmp / "envs"):
                    os.unlink(self.tmp / "envs" / name)
                if (self.tmp / "out").exists():
                    launcher.shutil.rmtree(self.tmp / "out")
                self.stub_args["source"] = source
                with self.assertRaises(launcher.LauncherError):
                    self.run_gate(self.write_auth(self.api_doc()), usage_before=None)
                res = self.read_result()
                self.assertEqual((res["status"], res["init_mismatch"]["fields"]), ("aborted", ["api_key_source"]))
                self.assertTrue(all(s["stopped_by_harness"] or s["exit_code"] is not None for s in res["per_agent"]))

    def test_api_mode_skips_the_login_probe_and_the_subscription_attestations(self) -> None:
        probes = self.probes(auth_status=lambda s, h: self.fail("`auth status` must not run in API mode"))
        prep = rr.prepare(*self.write_auth(self.api_doc()), self.config(), str(self.canary), str(self.tmp / "o"), usage_before=None, probes=probes)
        self.assertIsNone(prep.login)
        self.assertEqual((prep.cfg.api_key_file, prep.cfg.api_cost_cap_usd, prep.cfg.api_cost_stop_usd), (str(self.key), 5.0, 4.25))


class CostStopTest(ApiCase):
    def cost(self, usd) -> dict:
        return {"event": "cost", "usd": usd}

    def test_a_reported_cost_of_exactly_4_25_stops_the_run_by_the_cost_limit(self) -> None:
        res = self.run_api([self.cost(4.25)])
        self.assertEqual((res["status"], res["stop_reason"], res["stopped_by_limits"]), ("completed", "token_threshold", ["cost"]))
        self.assertEqual((res["api_cost_usd"], res["api_cost_stop_usd"], res["api_cost_cap_usd"], res["api_cost_overshoot_usd"]), (4.25, 4.25, 5.0, 0.0))
        self.assertEqual((res["billing_mode"], res["api_cost_unknown"], res["api_cost_cap_exceeded"], res["api_cost_complete"]), ("api", False, False, False))
        self.assertEqual(res["api_cost_at_stop_decision"], 4.25)

    def test_an_overshoot_is_recorded_and_a_cost_above_the_cap_is_flagged(self) -> None:
        res = self.run_api([self.cost(5.5)])
        self.assertEqual((res["api_cost_overshoot_usd"], res["api_cost_cap_exceeded"], res["stopped_by_limits"]), (1.25, True, ["cost"]))

    def test_a_token_limit_stops_the_run_alone_and_the_cost_stays_unmeasured(self) -> None:
        res = self.run_api([{"event": "usage", "id": "m0", "input": 90_000, "cache_creation": 0, "cache_read": 0, "output": 0}])
        self.assertEqual(res["stopped_by_limits"], ["primary"])
        self.assertEqual(res["api_cost_usd"], col.NOT_MEASURED)
        self.assertFalse(res["api_cost_complete"])
        self.assertEqual(res["api_cost_overshoot_usd"], col.NOT_MEASURED)

    def test_the_four_token_components_and_the_billing_fields_are_in_the_result_and_no_weekly_usage(self) -> None:
        res = self.run_api([self.cost(4.25)])
        self.assertEqual(set(res["totals_by_component"]), set(ada.COMPONENTS))
        self.assertEqual(res["limits_profile"], rr.OPTION_B)
        self.assertNotIn("weekly_usage", res)
        self.assertEqual(res["api_credit_balance"], {"before_usd": 12.5, "after_usd": None, "source": "operator-supplied", "captured_by_harness": False})
        self.assertTrue(res["console_spend_limit_attested"])
        self.assertEqual(res["provenance"]["login_type"], "not_applicable_api_mode")
        self.assertTrue(any("cost stop (4.25) is a derived 85%" in line for line in res["limitations"]))

    def test_a_terminal_result_without_a_cost_counts_as_unknown_and_stops_the_other_agent(self) -> None:
        res = self.run_api([{"event": "result"}])
        self.assertEqual((res["stopped_by_limits"], res["api_cost_unknown"], res["api_cost_usd"]), (["cost"], True, col.NOT_MEASURED))

    def test_an_invalid_cost_figure_counts_as_unknown_never_as_zero(self) -> None:
        for bad in (None, "4", True, -1, float("nan")):
            with self.subTest(repr(bad)):
                for f in os.listdir(self.markers):
                    os.unlink(self.markers / f)
                for name in os.listdir(self.tmp / "envs"):
                    os.unlink(self.tmp / "envs" / name)
                if (self.tmp / "out").exists():
                    launcher.shutil.rmtree(self.tmp / "out")
                res = self.run_api([self.cost(bad), {"event": "result"}])
                self.assertEqual((res["stopped_by_limits"], res["api_cost_unknown"]), (["cost"], True))


class CostEvaluationTest(unittest.TestCase):
    """The stop evaluation itself, at its boundaries, on a real Cohort object."""

    def cohort(self, costs: list, results: list[bool]) -> launcher.Cohort:
        cfg = launcher.CohortConfig(case_id="c", arm="C", adapters=(), behaviors=("correct", "correct"), workspace_dir="/w", run_root="/r", out_dir="/o", eval_home="/h",
                                    token_definition=launcher.TokenDefinition(["input"]), token_cap=1000, wall_cap_s=60, checklist=lambda i: {}, pinned_config={},
                                    toolchain_roots=[], accept_partial_access_log=True, api_key_file="/k", api_cost_cap_usd=5.0, api_cost_stop_usd=4.25)
        co = launcher.Cohort(cfg)
        co.states = [launcher.AgentState(f"a{i}", i, None, "/c", {}, cost_usd=c, flags={"usage_ok"} if r else set()) for i, (c, r) in enumerate(zip(costs, results))]
        return co

    def test_the_stop_is_at_or_above_4_25_summed_over_both_agents(self) -> None:
        self.assertFalse(self.cohort([4.24, None], [True, False]).cost_reached())
        self.assertTrue(self.cohort([4.25, None], [True, False]).cost_reached())
        self.assertFalse(self.cohort([2.0, 2.24], [True, True]).cost_reached())
        self.assertTrue(self.cohort([2.0, 2.25], [True, True]).cost_reached())

    def test_no_result_and_no_cost_yet_is_not_a_stop_but_a_result_without_cost_is(self) -> None:
        self.assertFalse(self.cohort([None, None], [False, False]).cost_reached())
        self.assertTrue(self.cohort([1.0, None], [True, True]).cost_reached())

    def test_without_a_cost_limit_nothing_is_ever_reached(self) -> None:
        co = self.cohort([9.0, None], [True, True])
        co.cfg.api_cost_stop_usd = None
        self.assertFalse(co.cost_reached())

    def test_the_launcher_refuses_a_malformed_cost_limit(self) -> None:
        def check(**over):
            co = self.cohort([None], [False])
            for k, v in over.items():
                setattr(co.cfg, k, v)
            co.check_cost_limit()
        check()
        for over in ({"api_cost_stop_usd": 4.26}, {"api_cost_stop_usd": None}, {"api_cost_cap_usd": None}, {"api_key_file": None}, {"api_key_file": "relative"},
                     {"api_cost_stop_usd": True}, {"api_cost_cap_usd": float("nan")}, {"api_cost_stop_usd": 0}, {"api_cost_cap_usd": -5.0}):
            with self.subTest(str(over)), self.assertRaises(launcher.LauncherError):
                check(**over)


class AdapterCostTest(unittest.TestCase):
    def agent(self) -> ada.ClaudeCodeAgent:
        return ada.ClaudeCodeAgent(ada.PinnedSettings(cli_path="/x/claude", cli_version="1.0.0", model="claude-test-model-1", effort="high", prompt="p"))

    def parse(self, result: dict) -> list[dict]:
        return self.agent().parse(json.dumps({"type": "result", "subtype": "success", "is_error": False, "usage": {}, **result}).encode())

    def test_a_result_with_a_cost_yields_one_cost_event(self) -> None:
        self.assertEqual([e for e in self.parse({"total_cost_usd": 1.5}) if e["kind"] == "cost"], [{"kind": "cost", "usd": 1.5}])

    def test_a_result_without_a_cost_key_yields_no_cost_event_and_a_non_number_yields_none(self) -> None:
        self.assertEqual([e for e in self.parse({}) if e["kind"] == "cost"], [])
        for bad in ("1.5", None, True, [1]):
            self.assertEqual([e["usd"] for e in self.parse({"total_cost_usd": bad}) if e["kind"] == "cost"], [None], msg=repr(bad))


class RecordBalanceTest(ApiCase):
    def test_the_balance_after_is_written_once_and_never_replaced(self) -> None:
        self.run_api([{"event": "cost", "usd": 4.25}])
        path = str(self.tmp / "out" / rr.RESULT_NAME)
        rr.record_api_balance(path, 7.25)
        self.assertEqual(self.read_result()["api_credit_balance"]["after_usd"], 7.25)
        with self.assertRaises(rr.GateError):
            rr.record_api_balance(path, 1.0)
        for bad in (-1, True, float("nan"), "3"):
            with self.subTest(repr(bad)), self.assertRaises(rr.GateError):
                rr.record_api_balance(path, bad)
        with self.assertRaises(rr.GateError):  # the subscription percentage has no place in an API result
            rr.record_usage(path, None, 5.0)
        self.assertEqual(rr.main(["record-api-balance", "--result", path, "--after-usd", "3"]), 2)  # already recorded: refused

    def test_a_subscription_result_has_no_api_balance_to_record(self) -> None:
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        self.run_gate()
        with self.assertRaises(rr.GateError):
            rr.record_api_balance(str(self.tmp / "out" / rr.RESULT_NAME), 1.0)


if __name__ == "__main__":
    unittest.main()
