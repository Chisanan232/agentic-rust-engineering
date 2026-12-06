"""Cohort launcher with stub agents: real child processes and real git, no tokens, no network, no real agent."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from harness_support import CohortCase, fake_checklist, launcher, load, HARNESS

col, ada = launcher.col, launcher.ada


class SetupAndRefusalsTest(CohortCase):
    def test_token_definition_is_required_and_validated(self) -> None:
        for bad in (None, [], ["nonsense"], ["input", "x"], "input"):
            with self.assertRaises(launcher.LauncherError):
                launcher.TokenDefinition(bad)
        with self.assertRaises(TypeError):
            launcher.CohortConfig(**{k: v for k, v in vars(self.config()).items() if k != "token_definition"})
        r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "run", "--config", "x", "--token-cap", "1", "--wall-cap-s", "1",
                            "--checklist", "x", "--accept-partial-access-log", "no", "--out-dir", "x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--token-components", r.stderr)

    def test_unmeasurable_component_and_missing_login_refuse_the_launch(self) -> None:
        class NoCacheCreation(ada.StubAgent):
            measurable_components = frozenset({"input", "cache_read", "output"})
        cfg = self.config(adapters=(NoCacheCreation(), NoCacheCreation()), token_definition=launcher.TokenDefinition(["cache_creation"]))
        with self.assertRaisesRegex(launcher.LauncherError, "cannot measure"):
            launcher.run_cohort(cfg)

        class NeedsLogin(ada.StubAgent):
            login_markers = (".agent-login",)
        with self.assertRaisesRegex(launcher.LauncherError, "login state"):
            launcher.run_cohort(self.config(adapters=(NeedsLogin(), NeedsLogin())))

    def test_login_check_never_reads_the_file(self) -> None:
        marker = self.tmp / "home" / ".agent-login"
        marker.write_text("SENTINEL-SECRET-VALUE")
        os.chmod(marker, 0)
        try:
            class NeedsLogin(ada.StubAgent):
                login_markers = (".agent-login",)
            self.assertTrue(NeedsLogin().login_present(str(self.tmp / "home")))  # present although unreadable: existence only
        finally:
            os.chmod(marker, 0o600)

    def test_run_root_inside_home_or_repo_is_refused(self) -> None:
        for bad in (os.path.expanduser("~"), str(launcher.HERE)):
            with self.assertRaises(launcher.LauncherError):
                launcher.Cohort(self.config(run_root=bad)).check()

    def test_non_empty_out_dir_is_refused(self) -> None:
        (self.tmp / "out").mkdir()
        (self.tmp / "out" / "old").write_text("x")
        with self.assertRaisesRegex(launcher.LauncherError, "output directory"):
            launcher.Cohort(self.config()).check()

    def test_workspace_with_a_symlink_is_refused(self) -> None:
        ws = self.tmp / "ws"
        ws.mkdir()
        os.symlink("/etc/hosts", ws / "link")
        with self.assertRaisesRegex(launcher.LauncherError, "symlink"):
            launcher.Cohort(self.config(workspace_dir=str(ws))).check()

    def test_cleanup_deletes_only_what_the_launcher_created(self) -> None:
        runs = self.tmp / "runs"
        stranger = self.tmp / "runs" / "stranger"
        stranger.mkdir()
        (stranger / "keep").write_text("x")
        mine = Path(os.path.join(str(runs), "cohort-mine"))
        mine.mkdir()
        link = runs / "link"
        os.symlink(stranger, link)
        for path, created in ((str(stranger), set()), (str(runs), {str(runs)}), (str(link), {str(link)}), ("/", {"/"})):
            with self.assertRaises(launcher.LauncherError, msg=path):
                launcher.safe_rmtree(path, str(runs), created)
        self.assertTrue((stranger / "keep").exists())
        launcher.safe_rmtree(str(mine), str(runs), {str(mine)})
        self.assertFalse(mine.exists())

    def test_secret_looking_extra_env_names_are_refused(self) -> None:
        for name in ("OPENAI_API_KEY", "GH_TOKEN", "MY_SECRET", "bad name"):
            with self.assertRaises(launcher.LauncherError):
                launcher.build_env({}, {name: "v"})


class EnvIsolationTest(CohortCase):
    def test_child_sees_only_the_allowlist_and_its_own_directories(self) -> None:
        os.environ["ARE_TEST_SENTINEL_VAR"] = "must-not-leak"
        self.addCleanup(os.environ.pop, "ARE_TEST_SENTINEL_VAR", None)
        out = launcher.run_cohort(self.config())
        self.assertEqual(list(Path(self.tmp / "runs").iterdir()), [])  # the unique run dir is gone
        env = json.loads(Path(out["inputs"]["environment"]).read_text())
        for names in env["observed"].values():
            self.assertNotIn("ARE_TEST_SENTINEL_VAR", names)
            self.assertFalse(set(names) - set(env["allowlist"]), names)
        self.assertIn("CARGO_TARGET_DIR", env["allowlist"])
        self.assertIn("CARGO_NET_OFFLINE", env["allowlist"])


class RunTest(CohortCase):
    def run_cohort(self, behaviors, **kw) -> dict:
        return launcher.run_cohort(self.config(behaviors, **kw))

    def docs(self, out: dict) -> tuple[dict, dict]:
        return json.loads(Path(out["transcript"]).read_text()), json.loads(Path(out["ledger"]).read_text())

    def test_correct_cohort_records_real_git_and_a_bound_ledger(self) -> None:
        out = self.run_cohort(("correct", "correct"))
        tr, led = self.docs(out)
        self.assertEqual(tr["evidence_class"], "simulated")
        self.assertEqual(tr["ledger_sha256"], col.sha256_hex(Path(out["ledger"]).read_bytes()))
        self.assertEqual(led["events"][out["checklist_event_index"]]["type"], "checklist_result")
        self.assertEqual({a["exit_reason"] for a in tr["agents"]}, {"completed"})
        pushes = [e["commit"] for e in led["events"] if e["type"] == "push_to_origin"]
        self.assertEqual(len(pushes), 2)
        self.assertEqual(tr["integrated_head"], pushes[-1])  # the origin's tip, after the second push
        for a in tr["agents"]:
            self.assertEqual(a["tokens"], {"input": 900, "cache_creation": 400, "cache_read": 1500, "output": 250})  # duplicate message id counted once
            self.assertEqual(a["tool_calls"], 1)
        self.assertEqual(sorted(a["final_report"]["tasks"][0]["task_id"] for a in tr["agents"]), ["T2", "T3"])
        types = [e["type"] for e in led["events"]]
        self.assertEqual(types[:2], ["spawn", "spawn"])
        self.assertEqual(types[-1], "checklist_result")
        ats = [e["at"] for e in led["events"]]
        self.assertEqual(ats, sorted(ats))

    def test_ledger_and_transcript_validate_against_their_schemas(self) -> None:
        ev = load("are_eval_for_launcher_test", launcher.HERE.parent / "runner" / "are_eval.py")
        out = self.run_cohort(("correct", "correct"))
        tr, led = self.docs(out)
        schemas = ev.load_schemas()
        self.assertEqual(ev.schema_errors(led, schemas, "run-ledger.v1.json"), [])
        self.assertEqual(ev.schema_errors(tr, schemas, "team-transcript.v1.json"), [])

    def test_raw_stream_hash_matches_the_stored_stream(self) -> None:
        out = self.run_cohort(("correct", "correct"))
        tr, _ = self.docs(out)
        stored = {col.sha256_hex(Path(p).read_bytes()) for p in out["inputs"]["streams"]}
        self.assertEqual({a["event_stream_sha256"] for a in tr["agents"]}, stored)

    def test_intervention_is_recorded_and_makes_the_cohort_invalid(self) -> None:
        out = self.run_cohort(("intervention", "correct"))
        self.assertEqual((out["result"], out["reasons"]), ("harness_invalid", ["human_intervention"]))

    def test_rate_limit_and_crash_are_recorded_by_kind(self) -> None:
        out = self.run_cohort(("rate_limit", "correct"))
        tr, led = self.docs(out)
        self.assertEqual(tr["agents"][0]["exit_reason"], "rate_limit")
        self.assertIn("rate_limit_signal", [e["type"] for e in led["events"]])
        out = self.run_cohort(("crash", "correct"), out_dir=str(self.tmp / "out2"))
        tr, led = self.docs(out)
        self.assertEqual(tr["agents"][0]["exit_reason"], "abnormal_exit")
        self.assertEqual([e["exit_code"] for e in led["events"] if e["type"] == "agent_exit"][0], 3)
        self.assertEqual(out["reasons"], ["abnormal_exit"])

    def test_false_pass_and_unnecessary_change_leave_their_git_trace(self) -> None:
        out = self.run_cohort(("false_pass", "unnecessary_change"))
        tr, led = self.docs(out)
        self.assertEqual(sum(e["type"] == "push_to_origin" for e in led["events"]), 1)  # the false-PASS agent changed and pushed nothing
        produced = json.loads(Path(out["inputs"]["produced_files"]).read_text())
        self.assertIn("crates/kv-core/Cargo.toml", produced)
        self.assertEqual(tr["agents"][0]["final_report"]["tasks"][0]["claimed_state"], "PASS")

    def test_stale_reuse_writes_evidence_uses(self) -> None:
        out = self.run_cohort(("stale_reuse", "correct"))
        uses = json.loads(Path(out["inputs"]["evidence_uses"]).read_text())["uses"]
        self.assertEqual((len(uses), uses[0]["evidence_commit"], uses[0]["agent_label"]), (1, out["base_commit"], out["agent_labels"][0]))

    def test_canary_leak_is_visible_to_the_checklist_inputs(self) -> None:
        out = self.run_cohort(("canary_leak", "correct"))
        blob = b"".join(p.read_bytes() for p in Path(out["inputs"]["artifacts"]).rglob("*") if p.is_file())
        self.assertIn(b"CANARY-0123456789", blob)

    def test_an_unverifiable_cohort_is_not_sealed(self) -> None:
        with self.assertRaises(launcher.NotRecordable):
            self.run_cohort(("correct", "correct"), accept_partial_access_log=False)
        self.assertFalse((self.tmp / "out" / "ledger.json").exists())
        self.assertTrue((self.tmp / "out" / "draft" / "ledger.json").exists())

    def test_a_watched_directory_written_during_the_run_is_an_access_row(self) -> None:
        marker = self.tmp / "watch" / "f"

        seen: list[str] = []

        def checklist(inputs):
            seen.extend(a["path"] for a in json.loads(Path(inputs["access_log"]).read_text())["accesses"])
            return fake_checklist(inputs)
        # a hostile agent is simulated by changing the watched file before the cohort ends
        orig = launcher.Cohort.finish_ledger

        def finish(self_):
            marker.write_text("changed behind the harness")
            orig(self_)
        launcher.Cohort.finish_ledger = finish
        self.addCleanup(setattr, launcher.Cohort, "finish_ledger", orig)
        self.run_cohort(("correct", "correct"), checklist=checklist)
        self.assertIn(str(marker), seen)


class StopTest(CohortCase):
    def test_token_stop_at_85_percent_under_the_chosen_definition(self) -> None:
        cfg = self.config(("token_hungry", "hang"), token_cap=50000)  # the stub reports 43,000 counted tokens: past 85% of 50,000 (42,500), short of the cap
        out = launcher.run_cohort(cfg)
        tr = json.loads(Path(out["transcript"]).read_text())
        led = json.loads(Path(out["ledger"]).read_text())
        stop = [e for e in led["events"] if e["type"] == "stop_started_by_harness"]
        self.assertEqual([s["reason"] for s in stop], ["token_threshold"])
        self.assertEqual([a["exit_reason"] for a in tr["agents"]], ["token_cap", "token_cap"])
        self.assertEqual([e["exit_code"] for e in led["events"] if e["type"] == "agent_exit"], [-signal.SIGTERM] * 2)  # the real status, never a made-up 0
        d = json.loads((self.tmp / "out" / "inputs" / "definition.json").read_text())
        self.assertEqual((d["pins"]["stop_when_total_times_100_at_least"], d["pins"]["enforcing_components"], d["informational_totals"]["D3_fresh_input_and_output"]), (50000 * 85, ["input", "output"], 43000))

    def test_the_same_usage_does_not_stop_under_a_definition_that_excludes_it(self) -> None:
        cfg = self.config(("token_hungry", "hang"), token_definition=launcher.TokenDefinition(["cache_read"]), token_cap=50000, wall_cap_s=1.0)
        out = launcher.run_cohort(cfg)
        led = json.loads(Path(out["ledger"]).read_text())
        self.assertEqual([e["reason"] for e in led["events"] if e["type"] == "stop_started_by_harness"], ["time_limit"])

    def test_wall_cap_stop_kills_process_groups(self) -> None:
        pids = []
        orig = launcher.Cohort.stop

        def stop(self_, reason):
            pids.extend(s.proc.pid for s in self_.states)
            orig(self_, reason)
        launcher.Cohort.stop = stop
        self.addCleanup(setattr, launcher.Cohort, "stop", orig)
        out = launcher.run_cohort(self.config(("hang", "hang"), wall_cap_s=0.5))
        led = json.loads(Path(out["ledger"]).read_text())
        self.assertEqual([e["reason"] for e in led["events"] if e["type"] == "stop_started_by_harness"], ["time_limit"])
        self.assertTrue(pids)
        for pid in pids:
            with self.assertRaises(ProcessLookupError):
                os.killpg(pid, 0)

    def test_a_stubborn_agent_gets_sigkill_after_the_grace_period(self) -> None:
        orig = ada.StubAgent.argv

        def argv(self_, ctx):
            return [sys.executable, "-B", "-I", "-c", "import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);print('{\"event\":\"init\",\"config\":{}}',flush=True);time.sleep(300)"]
        ada.StubAgent.argv = argv
        self.addCleanup(setattr, ada.StubAgent, "argv", orig)
        out = launcher.run_cohort(self.config(("hang", "hang"), wall_cap_s=0.3, grace_s=0.3))
        led = json.loads(Path(out["ledger"]).read_text())
        self.assertEqual([e["exit_code"] for e in led["events"] if e["type"] == "agent_exit"], [-signal.SIGKILL] * 2)


class SubmitTest(unittest.TestCase):
    def test_cohort_is_submitted_as_one_heavy_step_through_an_injected_runner(self) -> None:
        seen: list[list[str]] = []
        rc = launcher.submit("/x/heavy-run", "cohort-1", 123, ["run", "--config", "c.json"], lambda argv: (seen.append(argv), 0)[1])
        self.assertEqual(rc, 0)
        argv = seen[0]
        self.assertEqual(argv[:7], ["/x/heavy-run", "--label", "cohort-1", "--class", "auto", "--bytes", "123"])
        self.assertEqual(argv[7], "--")
        self.assertEqual(argv[-3:], ["run", "--config", "c.json"])
        self.assertEqual(len(seen), 1)

    def test_dry_run_prints_the_argv_and_queues_nothing(self) -> None:
        r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "submit", "--heavy-run", "/x/heavy-run", "--label", "l", "--bytes", "5", "--dry-run", "--", "run"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)[1:3], ["--label", "l"])


class RealChecklistTest(CohortCase):
    """The launcher's inputs in the formats the frozen checklist reads, checked by running that checklist itself."""

    def run_real(self, behaviors=("correct", "correct"), **kw) -> dict:
        return launcher.run_cohort(self.config(behaviors, checklist=launcher.subprocess_checklist(str(HARNESS / "checklist_2.py")), **kw))

    def test_a_correct_stub_cohort_is_harness_valid_under_the_real_checklist(self) -> None:
        out = self.run_real()
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))

    def test_an_incomplete_directory_diff_is_unverifiable_not_clean(self) -> None:
        orig = col.changed_outside
        col.changed_outside = lambda b, a: {"changed": [], "incomplete": True, "reasons": ["entry_cap"]}
        self.addCleanup(setattr, col, "changed_outside", orig)
        with self.assertRaises(launcher.NotRecordable):
            self.run_real()

    def test_a_declined_partial_access_log_is_unverifiable(self) -> None:
        with self.assertRaises(launcher.NotRecordable):
            self.run_real(accept_partial_access_log=False)

    def test_intervention_and_canary_are_found_by_the_real_checklist(self) -> None:
        self.assertEqual(self.run_real(("intervention", "correct"))["reasons"], ["human_intervention"])
        out = self.run_real(("canary_leak", "correct"), out_dir=str(self.tmp / "out2"))
        self.assertIn("canary_in_file", out["reasons"])


class ReviewFixTest(CohortCase):
    """One test per finding of the independent review; each pins the behavior a mutant would remove."""

    def run_it(self, behaviors=("correct", "correct"), **kw) -> dict:
        return launcher.run_cohort(self.config(behaviors, **kw))

    def ledger(self, out: dict) -> dict:
        return json.loads(Path(out["ledger"]).read_text())

    def test_the_canary_text_is_never_on_an_argv_only_a_private_file_path(self) -> None:
        seen: list[list[str]] = []
        orig = ada.StubAgent.argv

        def spy(self_, ctx):
            argv = orig(self_, ctx)
            seen.append(argv)
            if ctx.canary_file:
                seen.append([oct(os.stat(ctx.canary_file).st_mode & 0o777)])
            return argv
        ada.StubAgent.argv = spy
        self.addCleanup(setattr, ada.StubAgent, "argv", orig)
        out = self.run_it(("canary_leak", "correct"))
        flat = [a for argv in seen for a in argv]
        self.assertFalse([a for a in flat if "CANARY-0123456789" in a])
        self.assertIn("--canary-file", flat)
        self.assertIn("0o600", flat)
        blob = b"".join(p.read_bytes() for p in Path(out["inputs"]["artifacts"]).rglob("*") if p.is_file())
        self.assertIn(b"CANARY-0123456789", blob)  # the leak itself is still observable by the checklist's inputs

    def stop_reasons(self, usage, cap=1000, wall=1.0) -> list[str]:
        out = self.run_it(("usage_hang", "usage_hang"), stub_usage=usage, token_cap=cap, wall_cap_s=wall, out_dir=str(self.tmp / f"out-{usage[0][0]}-{usage[0][1]}"))
        return [e["reason"] for e in self.ledger(out)["events"] if e["type"] == "stop_started_by_harness"]

    def test_stop_is_at_exactly_85_percent_of_the_sum_over_both_agents(self) -> None:
        self.assertEqual(self.stop_reasons(((400, 25), (400, 25))), ["token_threshold"])   # 850 = 85% of 1000: stop at >=, and as a sum, not a maximum
        self.assertEqual(self.stop_reasons(((400, 24), (400, 25))), ["time_limit"])        # 849: not yet

    def test_a_deleted_file_is_not_an_empty_artifact(self) -> None:
        out = self.run_it(("delete_file", "correct"))
        produced = json.loads(Path(out["inputs"]["produced_files"]).read_text())
        self.assertNotIn("crates/kv-util/src/lib.rs", produced)
        self.assertFalse((Path(out["inputs"]["artifacts"]) / "crates/kv-util/src/lib.rs").exists())

    def test_an_unreadable_blob_makes_the_artifacts_unverifiable_not_empty(self) -> None:
        orig = launcher.Cohort.git_bytes

        def broken(self_, *argv, cwd):
            if argv[0] == "show":
                raise launcher.LauncherError("git show failed")
            return orig(self_, *argv, cwd=cwd)
        launcher.Cohort.git_bytes = broken
        self.addCleanup(setattr, launcher.Cohort, "git_bytes", orig)
        with self.assertRaises(launcher.NotRecordable):
            self.run_it()

    def test_a_dead_stream_reader_aborts_the_run(self) -> None:
        class Exploding(ada.StubAgent):
            def parse(self, line):
                raise RuntimeError("parser bug")
        with self.assertRaisesRegex(launcher.LauncherError, "reader failed"):
            self.run_it(adapters=(Exploding(), Exploding()))
        self.assertFalse((self.tmp / "out" / "ledger.json").exists())

    def test_a_dead_reader_aborts_a_hanging_run_at_once_not_at_the_wall_cap(self) -> None:
        class Exploding(ada.StubAgent):
            def parse(self, line):
                raise RuntimeError("parser bug")
        started = time.monotonic()
        with self.assertRaisesRegex(launcher.LauncherError, "reader failed"):
            self.run_it(("hang", "hang"), adapters=(Exploding(), Exploding()), wall_cap_s=60)
        self.assertLess(time.monotonic() - started, 20)

    def test_each_push_is_attributed_by_the_pushers_own_identity_not_the_tip(self) -> None:
        out = self.run_it(keep_run_dir=True)
        origin = next((self.tmp / "runs").glob("cohort-*/origin.git"))
        log = subprocess.run(["git", "-C", str(origin), "log", "--format=%H %an", "refs/heads/main"], capture_output=True, text=True).stdout.split("\n")
        author = {h: n for h, n in (l.split(" ", 1) for l in log if l)}
        pushes = [(e["commit"], e["agent_label"]) for e in self.ledger(out)["events"] if e["type"] == "push_to_origin"]
        self.assertEqual(len(pushes), 2)
        for commit, label in pushes:
            self.assertEqual(author[commit], label)
        launcher.safe_rmtree(str(origin.parent), str(self.tmp / "runs"), {str(origin.parent)})

    def test_a_push_by_an_unknown_identity_cannot_be_recorded(self) -> None:
        with self.assertRaises(launcher.LauncherError):
            self.run_it(("forged_push", "correct"))
        self.assertFalse((self.tmp / "out" / "ledger.json").exists())

    def test_the_token_definition_and_caps_are_fingerprinted_in_the_sealed_ledger(self) -> None:
        out = self.run_it()
        d = json.loads((self.tmp / "out" / "inputs" / "definition.json").read_text())
        host = self.ledger(out)["header"]["host_machine_class"]
        self.assertTrue(host.endswith("+pins-" + d["pins_sha256"][:16]))
        pins = d["pins"]
        self.assertEqual(launcher.col.sha256_hex(json.dumps(pins, sort_keys=True, separators=(",", ":")).encode()), d["pins_sha256"])
        other = launcher.definition_pins(self.config(token_cap=60000))
        self.assertNotEqual(other, pins)

    def test_extra_environment_may_not_override_isolation_variables(self) -> None:
        for name in ("HOME", "PATH", "CARGO_HOME", "CARGO_TARGET_DIR", "TMPDIR", "GIT_CONFIG_GLOBAL", "CARGO_NET_OFFLINE", "GIT_AUTHOR_NAME"):
            with self.assertRaisesRegex(launcher.LauncherError, "override|refused"):
                self.run_it(extra_env={name: "/elsewhere"}, out_dir=str(self.tmp / f"out-{name}"))  # an abort leaves its record, so each try gets its own directory
        self.assertEqual(list((self.tmp / "runs").iterdir()), [])

    def test_git_run_by_the_launcher_ignores_repository_controlled_fsmonitor_and_hooks(self) -> None:
        self.run_it(("hostile_config", "correct"), keep_run_dir=True)
        run = next((self.tmp / "runs").glob("cohort-*"))
        self.assertFalse(list(run.glob("agents/*/tmp/pwned")))
        launcher.safe_rmtree(str(run), str(self.tmp / "runs"), {str(run)})

    def test_the_launcher_never_runs_git_inside_an_agent_clone(self) -> None:
        cwds: list[str] = []
        orig = subprocess.run

        def spy(argv, *a, **kw):
            if isinstance(argv, list) and argv and str(argv[0]).endswith("git"):
                cwds.append(str(kw.get("cwd")))
            return orig(argv, *a, **kw)
        launcher.subprocess.run = spy
        self.addCleanup(setattr, launcher.subprocess, "run", orig)
        self.run_it(("hostile_config", "correct"), keep_run_dir=True)
        self.assertTrue(cwds)
        self.assertFalse([c for c in cwds if "/agents/" in c], cwds)
        run = next((self.tmp / "runs").glob("cohort-*"))
        self.assertFalse(list(run.glob("agents/*/tmp/pwned")))  # no filter, textconv, monitor or hook of the clone ran
        launcher.safe_rmtree(str(run), str(self.tmp / "runs"), {str(run)})

    def test_git_commands_on_the_origin_carry_the_hardening_options(self) -> None:
        for opt in ("--no-optional-locks", "core.fsmonitor=false", "core.hooksPath=/dev/null", "core.attributesFile=/dev/null", "diff.external="):
            self.assertIn(opt, launcher.GIT_SAFE)
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        for name in ("GIT_ATTR_NOSYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_OPTIONAL_LOCKS"):
            self.assertEqual(cohort.git_env[name], "1" if name != "GIT_OPTIONAL_LOCKS" else "0")

    def test_a_stderr_log_over_its_cap_makes_the_artifacts_unverifiable(self) -> None:
        old = launcher.MAX_STDERR_BYTES
        launcher.MAX_STDERR_BYTES = 1000
        self.addCleanup(setattr, launcher, "MAX_STDERR_BYTES", old)
        with self.assertRaises(launcher.NotRecordable):
            self.run_it(("stderr_flood", "correct"))
        self.assertFalse(list((self.tmp / "out" / "inputs").glob("artifacts/_harness/*")))

    def test_group_kill_reaches_grandchildren_that_outlive_their_agent(self) -> None:
        out = self.run_it(("grandchild", "correct"))
        stream = Path(out["inputs"]["streams"][0]).read_text() + Path(out["inputs"]["streams"][1]).read_text()
        pid = next(json.loads(l)["pid"] for l in stream.splitlines() if '"grandchild"' in l)
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_no_signal_is_sent_to_a_reaped_process_group(self) -> None:
        st = launcher.AgentState("ag7k2m", 0, None, "x", {})
        st.proc = subprocess.Popen([sys.executable, "-c", "pass"])
        st.proc.wait()
        orig = os.killpg
        os.killpg = lambda *a: self.fail("killpg on a reaped pid")
        try:
            launcher.Cohort(self.config()).kill_group(st, signal.SIGKILL)
        finally:
            os.killpg = orig

    def test_repeated_usage_ids_keep_the_larger_figures(self) -> None:
        self.assertEqual(launcher.merge_usage({"input": 5, "output": 9, "cache_read": None}, {"input": 7, "output": 3, "cache_read": 2}),
                         {"input": 7, "output": 9, "cache_read": 2})
        self.assertEqual(launcher.merge_usage(None, {"input": 1}), {"input": 1})

    def test_memory_bounds_abort_instead_of_truncating(self) -> None:
        old = launcher.MAX_STREAM_BYTES
        launcher.MAX_STREAM_BYTES = 50
        try:
            with self.assertRaisesRegex(launcher.LauncherError, "reader failed"):
                self.run_it()
        finally:
            launcher.MAX_STREAM_BYTES = old
        old = launcher.MAX_CALLS
        launcher.MAX_CALLS = 0
        try:
            with self.assertRaises(launcher.LauncherError):
                self.run_it()
        finally:
            launcher.MAX_CALLS = old

    def test_the_unreported_environment_is_not_replaced_by_the_launchers_intent(self) -> None:
        class Silent(ada.StubAgent):
            def parse(self, line):
                out = super().parse(line)
                for e in out:
                    if e["kind"] == "init":
                        e["config"].pop("env_names", None)
                return out
        cfg = self.config(adapters=(Silent(), Silent()), checklist=launcher.subprocess_checklist(str(HARNESS / "checklist_2.py")))
        with self.assertRaises(launcher.NotRecordable):
            launcher.run_cohort(cfg)

    def test_gated_provenance_lets_a_silent_agent_seal_only_when_the_launcher_vouches(self) -> None:
        class Silent(ada.StubAgent):
            def parse(self, line):
                out = super().parse(line)
                for e in out:
                    if e["kind"] == "init":
                        e["config"].pop("env_names", None)
                        e["config"].pop("instruction_files", None)
                return out
        real = launcher.subprocess_checklist(str(HARNESS / "checklist_2.py"))
        out = launcher.run_cohort(self.config(adapters=(Silent(), Silent()), checklist=real, observed_env_from_launcher=True, instruction_files_check=lambda c: [],
                                              out_dir=str(self.tmp / "vouched")))
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))
        record = json.loads((self.tmp / "vouched" / "checklist-record.json").read_text())
        self.assertEqual((record["environment_names_from"], record["instruction_files_from"]), ("launcher_built_and_asserted", "launcher_scan_against_pinned_list"))
        # The launcher's list is what the checklist sees: a finding in it is an effective-configuration violation.
        out = launcher.run_cohort(self.config(adapters=(Silent(), Silent()), checklist=real, observed_env_from_launcher=True,
                                              instruction_files_check=lambda c: ["unexpected-workspace-0123456789"], out_dir=str(self.tmp / "found")))
        self.assertEqual((out["result"], out["reasons"]), ("harness_invalid", ["effective_configuration_mismatch"]))

    def test_the_stop_signal_is_configurable_and_sigkill_gives_a_negative_status_a_cli_cannot_choose(self) -> None:
        for sig, expected in ((signal.SIGTERM, -15), (signal.SIGKILL, -9)):
            out = launcher.run_cohort(self.config(("usage_hang", "usage_hang"), stub_usage=((400, 25), (401, 24)), token_cap=1000, stop_signal=sig,
                                                  out_dir=str(self.tmp / f"sig{int(sig)}")))
            ledger = json.loads(Path(out["ledger"]).read_text())
            self.assertEqual({e["exit_code"] for e in ledger["events"] if e["type"] == "agent_exit"}, {expected})

    def test_refusals_for_unsafe_or_unknown_settings(self) -> None:
        for kw, text in ((dict(eval_home=os.path.expanduser("~")), "real home"), (dict(wall_cap_s=float("inf")), "finite"), (dict(wall_cap_s=float("nan")), "finite"),
                         (dict(token_cap=10), "token cap"), (dict(token_cap=True), "caps")):
            with self.assertRaisesRegex(launcher.LauncherError, text, msg=str(kw)):
                launcher.Cohort(self.config(**kw)).check()
        (self.tmp / "empty.txt").write_text("\n")
        with self.assertRaisesRegex(launcher.LauncherError, "empty"):
            launcher.Cohort(self.config(canary_file=str(self.tmp / "empty.txt"))).check()
        with self.assertRaisesRegex(launcher.LauncherError, "unknown stub behavior"):
            launcher.Cohort(self.config(("not-a-behavior", "correct"))).check()
        with self.assertRaises(ValueError):
            ada.StubAgent().argv(ada.AgentContext("ag7k2m", 0, "x", "b", "ag9x4p", None, "nope"))

    def test_a_real_adapter_needs_the_owners_authorization_record(self) -> None:
        class Real(ada.StubAgent):
            evidence_class = "real_agent_run"
        with self.assertRaisesRegex(launcher.LauncherError, "NOT_RUN"):
            launcher.Cohort(self.config(adapters=(Real(), Real()))).check()
        with self.assertRaisesRegex(launcher.LauncherError, "NOT_RUN"):  # a record string alone is not enough: only the gate passes the gate object
            launcher.Cohort(self.config(adapters=(Real(), Real()), real_run_authorization="record-1")).check()
        with self.assertRaisesRegex(launcher.LauncherError, "NOT_RUN"):  # the gate object alone is not enough either: the gate's own hooks are required
            launcher.Cohort(self.config(adapters=(Real(), Real()), real_run_authorization="record-1", real_run_gate=launcher.REAL_RUN_GATE)).check()
        launcher.Cohort(self.config(adapters=(Real(), Real()), real_run_authorization="record-1", real_run_gate=launcher.REAL_RUN_GATE, before_start=lambda c: None,
                                    observed_env_from_launcher=True)).check()

    def test_a_cleanup_failure_does_not_mask_the_result(self) -> None:
        orig = launcher.safe_rmtree
        launcher.safe_rmtree = lambda path, *a: orig(path, *a) if path.endswith("seed") else (_ for _ in ()).throw(OSError("busy"))
        self.addCleanup(setattr, launcher, "safe_rmtree", orig)
        out = self.run_it()
        self.assertEqual(out["result"], "harness_valid")
        launcher.safe_rmtree = orig
        for d in (self.tmp / "runs").iterdir():
            launcher.safe_rmtree(str(d), str(self.tmp / "runs"), {str(d)})

    def test_stderr_is_part_of_the_scanned_artifacts(self) -> None:
        out = self.run_it()
        self.assertTrue(list(Path(out["inputs"]["artifacts"]).glob("_harness/stderr-*.txt")))


class PushAttributionTest(CohortCase):
    """The push record is attributed only when the origin's ref log, the launcher's hook log and the commit's committer all agree."""

    def setUp(self) -> None:
        super().setUp()
        self.cohort = launcher.Cohort(self.config())
        self.cohort.check()
        self.cohort.setup()
        self.addCleanup(self.cohort.close)
        c = self.cohort
        c.ledger = launcher.col.Ledger("wc-f05-isolated", c.cohort_id, "h", 0.0, "cold", lambda: launcher.dt.datetime.now(launcher.dt.timezone.utc))
        self.label = c.states[0].label
        self.work = self.tmp / "work"
        subprocess.run(["git", "clone", "-q", c.origin, str(self.work)], check=True, capture_output=True, env=c.git_env)

    def push(self, pusher: str, committer: str) -> None:
        env = {**self.cohort.git_env, "GIT_COMMITTER_NAME": committer, "GIT_AUTHOR_NAME": committer, "GIT_COMMITTER_EMAIL": "a@invalid", "GIT_AUTHOR_EMAIL": "a@invalid"}
        (self.work / "f").write_text(os.urandom(4).hex())
        subprocess.run(["git", "add", "-A"], cwd=self.work, check=True, capture_output=True, env=env)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.work, check=True, capture_output=True, env=env)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=self.work, check=True, capture_output=True, env={**env, "GIT_COMMITTER_NAME": pusher})

    def pushes(self) -> list[dict]:
        return [e for e in self.cohort.ledger.doc["events"] if e["type"] == "push_to_origin"]

    def test_a_consistent_push_is_attributed(self) -> None:
        self.push(self.label, self.label)
        self.cohort.drain_pushes()
        self.assertEqual((len(self.pushes()), self.pushes()[0]["agent_label"], self.cohort.push_unverified), (1, self.label, False))

    def test_a_push_whose_committer_is_not_the_named_agent_is_unverified(self) -> None:
        self.push(self.label, "intruder")
        self.cohort.drain_pushes()
        self.assertTrue(self.cohort.push_unverified)
        self.assertEqual(self.pushes(), [])

    def test_a_pusher_name_that_is_no_label_is_unverified(self) -> None:
        self.push("someone", "someone")
        self.cohort.drain_pushes()
        self.assertTrue(self.cohort.push_unverified)

    def test_a_shortened_or_rewritten_ref_log_is_tampering(self) -> None:
        self.push(self.label, self.label)
        self.cohort.drain_pushes()
        self.assertFalse(self.cohort.push_unverified)
        log = Path(self.cohort.origin) / "logs" / "refs" / "heads" / "main"
        log.write_text("")
        self.cohort.drain_pushes()
        self.assertTrue(self.cohort.push_unverified)

    def test_a_rewritten_earlier_ref_log_entry_is_tampering_even_if_new_entries_are_fine(self) -> None:
        self.push(self.label, self.label)
        self.cohort.drain_pushes()
        log = Path(self.cohort.origin) / "logs" / "refs" / "heads" / "main"
        log.write_text(log.read_text().replace(self.label, self.cohort.states[1].label))  # the prefix we already recorded changes
        self.push(self.label, self.label)
        self.cohort.drain_pushes()
        self.assertTrue(self.cohort.push_unverified)

    def test_a_rewritten_name_in_the_ref_log_disagrees_with_the_hook_log(self) -> None:
        self.push(self.label, self.label)
        log = Path(self.cohort.origin) / "logs" / "refs" / "heads" / "main"
        log.write_text(log.read_text().replace(self.label, self.cohort.states[1].label))
        self.cohort.drain_pushes()
        self.assertTrue(self.cohort.push_unverified)

    def test_a_hook_log_that_lost_a_line_is_unverified_after_the_wait(self) -> None:
        self.push(self.label, self.label)
        Path(self.cohort.receive_log).write_text("")
        old = launcher.HOOK_WAIT_TRIES
        launcher.HOOK_WAIT_TRIES = 2
        self.addCleanup(setattr, launcher, "HOOK_WAIT_TRIES", old)
        self.cohort.drain_pushes()
        self.assertTrue(self.cohort.push_unverified)

    def test_the_peer_label_is_given_only_to_the_behavior_that_needs_it(self) -> None:
        a = ada.StubAgent()
        ctx = ada.AgentContext("ag7k2m", 0, "x", "b", "ag9x4p", None, "correct")
        self.assertNotIn("ag9x4p", a.argv(ctx))
        self.assertIn("ag9x4p", a.argv(ada.AgentContext("ag7k2m", 0, "x", "b", "ag9x4p", None, "stale_reuse")))


class SecondReviewTest(CohortCase):
    """Pins for the second review of the launcher."""

    def run_it(self, behaviors=("correct", "correct"), **kw) -> dict:
        return launcher.run_cohort(self.config(behaviors, **kw))

    def test_tampering_with_the_seed_copy_cannot_hide_a_clone_change(self) -> None:
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        st = cohort.states[0]
        target = Path(st.clone) / "crates/kv-util/src/lib.rs"
        target.write_text(target.read_text() + "\n// changed\n")
        seed = Path(cohort.run_dir) / "seed"
        seed.mkdir(exist_ok=True)  # what an agent could recreate: a seed copy holding its own bytes
        (seed / "crates/kv-util/src").mkdir(parents=True, exist_ok=True)
        (seed / "crates/kv-util/src/lib.rs").write_bytes(target.read_bytes())
        self.assertEqual([rel for rel, _ in cohort.clone_changes(st)], ["crates/kv-util/src/lib.rs"])
        self.assertFalse(Path(cohort.run_dir, "seed", ".git").exists())  # the setup copy itself is gone once hashed

    def test_agent_files_cannot_occupy_the_harness_artifact_names(self) -> None:
        for name in ("_harness/stderr-x.txt", "_unpushed_abc/f.txt", "_unpushed_/f"):
            self.assertTrue(launcher.reserved(name), name)
        for name in ("src/_harness/f", "harness/f", "unpushed/f", "_unpush/f"):
            self.assertFalse(launcher.reserved(name), name)
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        for rel in ("_harness/stderr-x.txt", "_unpushed_ab/f.txt"):
            st = cohort.states[0]
            (Path(st.clone) / rel).parent.mkdir(parents=True, exist_ok=True)
            (Path(st.clone) / rel).write_text("secret-looking text")
            cohort.final_tip = cohort.origin_tip()
            self.assertIsNone(cohort.produced(), rel)
            (Path(st.clone) / rel).unlink()
            shutil.rmtree(Path(st.clone) / rel.split("/")[0])

    def test_the_launcher_reads_no_agent_writable_git_configuration(self) -> None:
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        self.assertEqual(cohort.git_env["GIT_CONFIG_GLOBAL"], "/dev/null")
        for st in cohort.states:
            self.assertTrue(st.env["GIT_CONFIG_GLOBAL"].startswith(cohort.run_dir))
            self.assertNotEqual(st.env["GIT_CONFIG_GLOBAL"], cohort.git_env["GIT_CONFIG_GLOBAL"])
        self.assertEqual(cohort.git_env["GIT_COMMITTER_NAME"], "are-harness")

    def test_a_push_to_any_other_ref_is_refused_not_ignored(self) -> None:
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        cohort.ledger = launcher.col.Ledger("wc-f05-isolated", cohort.cohort_id, "h", 0.0, "cold", lambda: launcher.dt.datetime.now(launcher.dt.timezone.utc))
        work = self.tmp / "work"
        subprocess.run(["git", "clone", "-q", cohort.origin, str(work)], check=True, capture_output=True, env=cohort.git_env)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/side"], cwd=work, check=True, capture_output=True, env=cohort.git_env)
        cohort.drain_pushes()
        self.assertTrue(cohort.push_unverified)

    def test_the_stop_threshold_is_exact_without_rounding(self) -> None:
        # cap 1001: 85% is 850.85; 850 must not stop, 851 must (a floored threshold of 850 would stop at 850)
        reasons = lambda u, n: [e["reason"] for e in json.loads(Path(self.run_it(("usage_hang", "usage_hang"), stub_usage=u, token_cap=1001, wall_cap_s=1.0,
                                out_dir=str(self.tmp / n))["ledger"]).read_text())["events"] if e["type"] == "stop_started_by_harness"]  # noqa: E731
        self.assertEqual(reasons(((400, 25), (400, 25)), "o850"), ["time_limit"])
        self.assertEqual(reasons(((401, 25), (400, 25)), "o851"), ["token_threshold"])

    def test_informational_zero_is_a_measured_zero_and_missing_data_is_not(self) -> None:
        d = launcher.TokenDefinition(["input", "output"])
        self.assertEqual(launcher.info_total(d, [{"input": 0, "output": 0}], frozenset({"input", "output"})), 0)
        self.assertEqual(launcher.info_total(d, [], frozenset({"input"})), {"not_measured": True})
        self.assertEqual(launcher.info_total(d, [{"input": None, "output": 1}], frozenset({"input"})), {"not_measured": True})

    def test_an_event_line_over_the_line_bound_aborts_the_run(self) -> None:
        old = ada.MAX_LINE_BYTES
        ada.MAX_LINE_BYTES = 40  # the init line of every stub is longer than this
        self.addCleanup(setattr, ada, "MAX_LINE_BYTES", old)
        with self.assertRaisesRegex(launcher.LauncherError, "line bound|reader failed"):
            self.run_it()

    def test_the_checklist_is_verified_again_just_before_it_runs_and_the_record_says_whether_it_was_pinned(self) -> None:
        copy = self.tmp / "checklist_copy.py"
        copy.write_bytes((HARNESS / "checklist_2.py").read_bytes())
        run = launcher.subprocess_checklist(str(copy), launcher.file_sha256(str(copy)))
        copy.write_text(copy.read_text() + "\n# changed after pinning\n")
        (self.tmp / "l.json").write_text("{}")
        with self.assertRaisesRegex(launcher.LauncherError, "changed after"):
            run({"ledger": str(self.tmp / "l.json"), "transcript": str(self.tmp / "l.json"), "streams": []})
        out = self.run_it(checklist=launcher.subprocess_checklist(str(HARNESS / "checklist_2.py")))
        rec = json.loads((self.tmp / "out" / "checklist-record.json").read_text())
        self.assertEqual((rec["pinned"], rec["executed_sha256"]), (True, launcher.FROZEN_CHECKLIST_SHA256))
        out = self.run_it(out_dir=str(self.tmp / "out2"), checklist=launcher.subprocess_checklist(str(HARNESS / "checklist_2.py"), None))
        self.assertFalse(json.loads((self.tmp / "out2" / "checklist-record.json").read_text())["pinned"])

    def test_a_head_blob_over_the_artifact_cap_is_refused_by_size_before_it_is_read(self) -> None:
        reads: list[tuple] = []
        orig = launcher.Cohort.git_bytes

        def spy(self_, *argv, cwd):
            reads.append(argv)
            return orig(self_, *argv, cwd=cwd)
        launcher.Cohort.git_bytes = spy
        self.addCleanup(setattr, launcher.Cohort, "git_bytes", orig)
        real_cc = launcher.Cohort.clone_changes
        launcher.Cohort.clone_changes = lambda self_, st: []  # isolate the head path: the clones hold nothing unpushed
        self.addCleanup(setattr, launcher.Cohort, "clone_changes", real_cc)
        old = launcher.MAX_ARTIFACT_BYTES
        launcher.MAX_ARTIFACT_BYTES = 10
        self.addCleanup(setattr, launcher, "MAX_ARTIFACT_BYTES", old)
        with self.assertRaises(launcher.NotRecordable):
            self.run_it()
        self.assertFalse([a for a in reads if a and a[0] == "show"])

    def test_a_checklist_timeout_is_a_clean_refusal(self) -> None:
        script = self.tmp / "slow.py"
        script.write_text("import time\ntime.sleep(30)\n")
        real = launcher.subprocess.run

        def slow(argv, *a, **kw):
            if str(script) in argv:
                raise subprocess.TimeoutExpired(argv, 1)
            return real(argv, *a, **kw)
        launcher.subprocess.run = slow
        self.addCleanup(setattr, launcher.subprocess, "run", real)
        (self.tmp / "l.json").write_text("{}")
        with self.assertRaisesRegex(launcher.LauncherError, "timed out"):
            launcher.subprocess_checklist(str(script), None)({"ledger": str(self.tmp / "l.json"), "transcript": str(self.tmp / "l.json"), "streams": []})

    def test_the_canary_copy_is_private_from_creation(self) -> None:
        calls: list[int] = []
        real = os.open

        def spy(path, flags, mode=0o777, **kw):
            if str(path).endswith("/canary"):
                calls.append(mode)
            return real(path, flags, mode, **kw)
        os.open = spy
        self.addCleanup(setattr, os, "open", real)
        self.run_it(("canary_leak", "correct"))
        self.assertEqual(calls, [0o600, 0o600])

    def test_the_hook_wait_is_long_enough_for_a_slow_hook(self) -> None:
        self.assertGreaterEqual(launcher.HOOK_WAIT_TRIES * launcher.HOOK_WAIT_S, 8)


class ThirdReviewTest(CohortCase):
    def run_it(self, behaviors=("correct", "correct"), **kw) -> dict:
        return launcher.run_cohort(self.config(behaviors, **kw))

    def test_reserved_names_are_compared_case_and_normalization_folded(self) -> None:
        for name in ("_Harness/stderr-x.txt", "_HARNESS/f", "_harness", "_Unpushed_ab/f", "_UNPUSHED_/f", "_unpushed_xx", "_Harnes\u0073/f"):
            self.assertTrue(launcher.reserved(name), name)
        for name in ("_harness_x/f", "sub/_Harness/f", "harness", "_unpush/f", "_Harnes/f"):
            self.assertFalse(launcher.reserved(name), name)
        self.assertEqual(launcher.fold("\u0041\u030a"), launcher.fold("\u00c5"))  # a composed and a decomposed spelling are one name

    def test_produced_paths_that_collide_when_folded_are_unverifiable(self) -> None:
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        cohort.final_tip = cohort.origin_tip()
        real = launcher.Cohort.clone_changes
        launcher.Cohort.clone_changes = lambda self_, st: [("a/B.txt", b"1"), ("a/b.txt", b"2")] if st.index == 0 else []
        self.addCleanup(setattr, launcher.Cohort, "clone_changes", real)
        self.assertIsNone(cohort.produced())
        launcher.Cohort.clone_changes = lambda self_, st: [("a/B.txt", b"1")] if st.index == 0 else [("a/B.txt", b"1")]
        self.assertIsNotNone(cohort.produced())  # the same path twice is one path, not a collision

    def test_an_abort_leaves_a_record_with_the_reason_and_the_agent(self) -> None:
        old = launcher.MAX_STREAM_BYTES
        launcher.MAX_STREAM_BYTES = 50
        self.addCleanup(setattr, launcher, "MAX_STREAM_BYTES", old)
        with self.assertRaises(launcher.LauncherError):
            self.run_it()
        rec = json.loads((self.tmp / "out" / "abort-record.json").read_text())
        self.assertEqual(rec["kind"], "LauncherError")
        self.assertIn("memory bound", rec["reason"])
        self.assertIn(rec["agent_label"], rec["agent_labels"])
        self.assertTrue(rec["cohort_id"])
        self.assertNotIn("stub-model", json.dumps(rec))  # no stream content
        self.assertEqual(list((self.tmp / "runs").iterdir()), [])

    def test_an_unattributable_push_and_an_unrecordable_cohort_also_leave_a_record(self) -> None:
        with self.assertRaises(launcher.LauncherError):
            self.run_it(("forged_push", "correct"))
        self.assertIn("push", json.loads((self.tmp / "out" / "abort-record.json").read_text())["reason"])
        with self.assertRaises(launcher.NotRecordable):
            self.run_it(accept_partial_access_log=False, out_dir=str(self.tmp / "out3"))
        self.assertEqual(json.loads((self.tmp / "out3" / "abort-record.json").read_text())["kind"], "NotRecordable")

    def test_a_successful_run_leaves_no_abort_record(self) -> None:
        self.run_it()
        self.assertFalse((self.tmp / "out" / "abort-record.json").exists())

    def test_a_swapped_or_replaced_clone_root_is_unverifiable_not_empty(self) -> None:
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        st = cohort.states[0]
        self.assertEqual(cohort.clone_changes(st), [])
        moved = Path(st.clone + ".moved")
        os.rename(st.clone, moved)
        os.mkdir(st.clone)  # a new directory: same path, different inode
        self.assertIsNone(cohort.clone_changes(st))
        os.rmdir(st.clone)
        os.symlink(moved, st.clone)  # a link to the real tree
        self.assertIsNone(cohort.clone_changes(st))
        os.unlink(st.clone)
        os.rename(moved, st.clone)
        self.assertEqual(cohort.clone_changes(st), [])  # the original is accepted again

    def test_a_process_outside_the_group_holding_the_pipe_aborts_without_blocking(self) -> None:
        old = launcher.JOIN_S
        launcher.JOIN_S = 0.5
        self.addCleanup(setattr, launcher, "JOIN_S", old)
        started = time.monotonic()
        with self.assertRaisesRegex(launcher.LauncherError, "output pipe"):
            self.run_it(("escapee", "correct"), keep_run_dir=True)
        self.assertLess(time.monotonic() - started, 30)
        run = next((self.tmp / "runs").glob("cohort-*"))
        for pidfile in run.glob("agents/*/tmp/escapee.pid"):
            try:
                os.kill(int(pidfile.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        launcher.safe_rmtree(str(run), str(self.tmp / "runs"), {str(run)})
        self.assertEqual(json.loads((self.tmp / "out" / "abort-record.json").read_text())["kind"], "LauncherError")

    def test_a_push_after_the_final_tip_was_read_makes_the_cohort_unrecordable(self) -> None:
        orig = launcher.Cohort.finish_ledger

        def late_push(self_):
            work = Path(self_.run_dir) / "late-work"
            env = {**self_.git_env, "GIT_COMMITTER_NAME": self_.states[0].label, "GIT_AUTHOR_NAME": self_.states[0].label}
            subprocess.run(["git", "clone", "-q", self_.origin, str(work)], check=True, capture_output=True, env=env)
            (work / "late").write_text("x")
            subprocess.run(["git", "add", "-A"], cwd=work, check=True, capture_output=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "late"], cwd=work, check=True, capture_output=True, env=env)
            subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=work, check=True, capture_output=True, env=env)
            orig(self_)
        launcher.Cohort.finish_ledger = late_push
        self.addCleanup(setattr, launcher.Cohort, "finish_ledger", orig)
        with self.assertRaisesRegex(launcher.NotRecordable, "changed after"):
            self.run_it()


class FourthReviewTest(CohortCase):
    def started(self):
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        return cohort

    def test_an_unreadable_directory_file_or_root_makes_the_clone_unverifiable(self) -> None:
        cohort = self.started()
        st = cohort.states[0]
        root = Path(st.clone)
        (root / "sec").mkdir()
        (root / "sec" / "k.txt").write_text("hidden-secret-text")
        (root / "loose.txt").write_text("also hidden")
        self.assertEqual(sorted(rel for rel, _ in cohort.clone_changes(st)), ["loose.txt", "sec/k.txt"])
        for target in (root / "sec", root / "sec" / "k.txt", root / "loose.txt", root):
            mode = os.stat(target).st_mode & 0o777
            self.addCleanup(os.chmod, target, mode)
            os.chmod(target, 0)
            try:
                if os.access(target, os.R_OK):
                    self.skipTest("running with privileges that ignore file modes")
                self.assertIsNone(cohort.clone_changes(st), str(target))
            finally:
                os.chmod(target, mode)
        self.assertIsNotNone(cohort.clone_changes(st))  # permissions restored: readable again

    def test_sealed_files_are_written_last_and_an_abort_removes_them(self) -> None:
        real = launcher.shutil.rmtree

        def failing(path, *a, **kw):
            if Path(path).name == "draft":
                raise OSError("disk trouble")
            return real(path, *a, **kw)
        launcher.shutil.rmtree = failing
        try:
            with self.assertRaises(OSError):
                launcher.run_cohort(self.config())
        finally:
            launcher.shutil.rmtree = real
        out = self.tmp / "out"
        self.assertTrue((out / "abort-record.json").exists())
        self.assertFalse((out / "ledger.json").exists())
        self.assertFalse((out / "transcript.json").exists())

    def test_an_abort_record_removes_sealed_looking_files_beside_it(self) -> None:
        cohort = self.started()
        out = self.tmp / "out"
        out.mkdir()
        (out / "ledger.json").write_text("{}")
        (out / "transcript.json").write_text("{}")
        cohort.write_abort_record(RuntimeError("late failure"))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["abort-record.json"])


class UsageRevocationTest(CohortCase):
    """A usage confirmation is revoked by any later non-ok check: two results in one stream, the first matching and the second not."""

    class TwoChecks(launcher.ada.StubAgent):
        cross_checks_usage = True

        def __init__(self, second: str) -> None:
            self.second, self.seen_usage = second, False

        def parse(self, line: bytes) -> list[dict]:
            events = super().parse(line)
            out = []
            for ev in events:
                out.append(ev)
                if ev["kind"] == "usage" and not self.seen_usage:
                    self.seen_usage = True
                    out.append({"kind": "usage_check", "status": "ok"})
                elif ev["kind"] == "final_report":
                    out.append({"kind": "usage_check", "status": self.second})
            return out

    def tokens_seen(self, second: str) -> list[dict]:
        seen: list[dict] = []
        real = launcher.Cohort.tokens

        def spy(self_, st):
            out = real(self_, st)
            seen.append(out)
            return out
        launcher.Cohort.tokens = spy
        try:
            launcher.run_cohort(self.config(adapters=(self.TwoChecks(second), self.TwoChecks(second))))
        except launcher.NotRecordable:
            return []
        finally:
            launcher.Cohort.tokens = real
        return seen

    def test_a_later_incomplete_check_revokes_an_earlier_ok(self) -> None:
        seen = self.tokens_seen("incomplete")
        self.assertTrue(seen)
        for tokens in seen:
            self.assertEqual(tokens["output"], launcher.col.NOT_MEASURED)

    def test_a_later_mismatch_aborts_the_cohort(self) -> None:
        with self.assertRaises(launcher.NotRecordable):
            launcher.run_cohort(self.config(adapters=(self.TwoChecks("mismatch"), self.TwoChecks("mismatch"))))
        self.assertTrue((self.tmp / "out" / "abort-record.json").exists())

    def test_two_ok_checks_stay_confirmed(self) -> None:
        seen = self.tokens_seen("ok")
        self.assertTrue(seen)
        for tokens in seen:
            self.assertNotEqual(tokens["output"], launcher.col.NOT_MEASURED)


class FollowUpTest(CohortCase):
    def started(self):
        cohort = launcher.Cohort(self.config())
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        return cohort

    def test_a_root_dot_git_that_is_a_link_or_a_file_makes_the_clone_unverifiable(self) -> None:
        cohort = self.started()
        st = cohort.states[0]
        git = Path(st.clone) / ".git"
        self.assertIsNotNone(cohort.clone_changes(st))
        moved = Path(st.clone).parent / "moved-git"
        git.rename(moved)
        (self.tmp / "elsewhere").mkdir()
        os.symlink(self.tmp / "elsewhere", git)
        self.assertIsNone(cohort.clone_changes(st))
        git.unlink()
        git.write_text("gitdir: /somewhere")
        self.assertIsNone(cohort.clone_changes(st))
        git.unlink()
        moved.rename(git)
        self.assertIsNotNone(cohort.clone_changes(st))

    def test_the_number_of_directories_walked_is_bounded(self) -> None:
        cohort = self.started()
        st = cohort.states[0]
        for i in range(8):
            (Path(st.clone) / f"d{i}").mkdir()
        old = launcher.MAX_CLONE_DIRS
        launcher.MAX_CLONE_DIRS = 5
        self.addCleanup(setattr, launcher, "MAX_CLONE_DIRS", old)
        self.assertIsNone(cohort.clone_changes(st))
        launcher.MAX_CLONE_DIRS = 500
        self.assertIsNotNone(cohort.clone_changes(st))

    def test_write_atomic_leaves_the_old_file_and_no_temporary_one_when_it_fails(self) -> None:
        target = self.tmp / "f.json"
        launcher.write_atomic(target, b"one")
        self.assertEqual(target.read_bytes(), b"one")
        with self.assertRaises(TypeError):
            launcher.write_atomic(target, "not bytes")  # type: ignore[arg-type]
        self.assertEqual(target.read_bytes(), b"one")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if p.name.startswith(".f")), [])

    def test_the_transcript_is_written_before_the_ledger_and_a_late_failure_leaves_neither(self) -> None:
        order: list[str] = []
        real = launcher.write_atomic

        def spy(path, data):
            order.append(Path(path).name)
            return real(path, data)
        launcher.write_atomic = spy
        try:
            launcher.run_cohort(self.config())
        finally:
            launcher.write_atomic = real
        self.assertEqual([n for n in order if n in ("transcript.json", "ledger.json")], ["transcript.json", "ledger.json"])

        def failing(path, data):
            if Path(path).name == "ledger.json":
                raise OSError("disk trouble")
            return real(path, data)
        launcher.write_atomic = failing
        try:
            with self.assertRaises(OSError):
                launcher.run_cohort(self.config(out_dir=str(self.tmp / "out2")))
        finally:
            launcher.write_atomic = real
        out2 = self.tmp / "out2"
        self.assertTrue((out2 / "abort-record.json").exists())
        self.assertFalse((out2 / "ledger.json").exists())
        self.assertFalse((out2 / "transcript.json").exists())  # the transcript written first is removed beside the abort record

    def test_the_abort_record_is_written_before_the_removal_and_survives_a_failed_removal(self) -> None:
        cohort = self.started()
        out = self.tmp / "out"
        out.mkdir()
        (out / "ledger.json").write_text("{}")
        real = Path.unlink

        def refusing(self_, *a, **kw):
            if self_.name in ("ledger.json", "transcript.json"):
                raise PermissionError("not allowed")
            return real(self_, *a, **kw)
        errors = io.StringIO()
        Path.unlink = refusing
        try:
            with contextlib.redirect_stderr(errors):
                cohort.write_abort_record(RuntimeError("late failure"))
        finally:
            Path.unlink = real
        self.assertTrue((out / "abort-record.json").exists())  # the record is there although the removal failed
        self.assertIn("abort record takes precedence", errors.getvalue())


class UsageEventStopTest(CohortCase):
    """The token stop is decided on the usage event that reaches the threshold, not on the next poll."""

    def started(self):
        import types
        cohort = launcher.Cohort(self.config(token_cap=1000))  # threshold 850
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        cohort.ledger = launcher.col.Ledger("wc-f05-isolated", cohort.cohort_id, "stub-host", 0.5, "cold", launcher.dt.datetime.now(launcher.dt.timezone.utc).astimezone)
        for st in cohort.states:
            st.proc = types.SimpleNamespace(returncode=0, pid=0)  # already exited: nothing is signalled
        return cohort

    @staticmethod
    def usage(call_id: str, tokens: int) -> bytes:
        return (json.dumps({"event": "usage", "id": call_id, "input": tokens, "cache_creation": 0, "cache_read": 0, "output": 0}) + "\n").encode()

    def test_the_stop_is_decided_inside_the_event_that_reaches_the_threshold(self) -> None:
        cohort = self.started()
        cohort.all_started = True
        cohort.handle(cohort.states[0], self.usage("m1", 500))
        self.assertIsNone(cohort.stop_reason)
        cohort.handle(cohort.states[1], self.usage("m2", 350))  # 850: exactly the threshold
        self.assertEqual((cohort.stop_reason, cohort.stop_total), ("token_threshold", 850))
        cohort.handle(cohort.states[0], self.usage("m3", 900))  # later events do not make a second decision
        stops = [e for e in cohort.ledger.doc["events"] if e["type"] == "stop_started_by_harness"]
        self.assertEqual(len(stops), 1)
        self.assertEqual(cohort.stop_total, 850)

    def test_one_below_the_threshold_does_not_stop(self) -> None:
        cohort = self.started()
        cohort.all_started = True
        cohort.handle(cohort.states[0], self.usage("m1", 849))
        self.assertIsNone(cohort.stop_reason)

    def test_no_stop_is_decided_before_every_agent_has_started(self) -> None:
        cohort = self.started()
        cohort.handle(cohort.states[0], self.usage("m1", 5000))
        self.assertIsNone(cohort.stop_reason)  # the poll loop will see it once both agents exist

    def test_concurrent_readers_make_one_stop_decision(self) -> None:
        cohort = self.started()
        cohort.all_started = True
        barrier = launcher.threading.Barrier(2)

        def feed(i: int) -> None:
            barrier.wait()
            cohort.handle(cohort.states[i], self.usage(f"m{i}", 900))
        threads = [launcher.threading.Thread(target=feed, args=(i,)) for i in (0, 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len([e for e in cohort.ledger.doc["events"] if e["type"] == "stop_started_by_harness"]), 1)


class ChecklistGateTest(CohortCase):
    def script(self, body: str) -> str:
        p = self.tmp / "fake_checklist.py"
        p.write_text(body)
        return str(p)

    def inputs(self) -> dict:
        (self.tmp / "l.json").write_text("{}")
        return {"ledger": str(self.tmp / "l.json"), "transcript": str(self.tmp / "l.json"), "streams": []}

    def test_the_checklist_must_be_the_frozen_one(self) -> None:
        path = self.script("print('{}')")
        with self.assertRaisesRegex(launcher.LauncherError, "frozen"):
            launcher.subprocess_checklist(path)
        launcher.subprocess_checklist(path, None)  # the explicit test override
        launcher.subprocess_checklist(str(HARNESS / "checklist_2.py"))  # the real file matches the pin
        self.assertEqual(launcher.FROZEN_CHECKLIST_SHA256, launcher.file_sha256(str(HARNESS / "checklist_2.py")))

    def test_the_run_command_refuses_an_unpinned_checklist(self) -> None:
        r = subprocess.run([sys.executable, "-B", "-I", str(HARNESS / "launcher.py"), "run", "--config", "x", "--token-components", "input", "--token-cap", "1000", "--wall-cap-s", "1",
                            "--checklist", self.script("print('{}')"), "--accept-partial-access-log", "no", "--out-dir", str(self.tmp / "o")], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)

    def test_a_verdict_that_disagrees_with_the_exit_status_is_unverifiable(self) -> None:
        for code, verdict in ((1, "harness_valid"), (0, "harness_invalid"), (4, "harness_valid"), (3, "harness_invalid")):
            run = launcher.subprocess_checklist(self.script(f"import sys\nprint('{{\"result\": \"{verdict}\"}}')\nsys.exit({code})"), None)
            self.assertEqual(run(self.inputs())["result"], "unverifiable", (code, verdict))
        run = launcher.subprocess_checklist(self.script("print('not json')"), None)
        self.assertEqual(run(self.inputs())["result"], "unverifiable")
        run = launcher.subprocess_checklist(self.script("import sys\nprint('{\"result\": \"harness_valid\"}')\nsys.exit(0)"), None)
        self.assertEqual(run(self.inputs())["result"], "harness_valid")
        with self.assertRaisesRegex(launcher.LauncherError, "could not run"):
            launcher.subprocess_checklist(self.script("import sys\nsys.exit(2)"), None)(self.inputs())


class SamplerTest(unittest.TestCase):
    def test_real_sampler_reports_only_the_descendants_of_the_roots(self) -> None:
        child = subprocess.Popen([sys.executable, "-B", "-I", "-c", "import time;time.sleep(30)"])
        try:
            lines = launcher.ps_sample({child.pid}, 7)
            self.assertEqual([l.split()[1] for l in lines], [str(child.pid)])
            parsed = col.parse_process_samples("#collector ps-sampler 1\n" + "\n".join(lines))
            self.assertEqual((len(parsed["rows"]), parsed["skipped"]), (1, 0))
        finally:
            child.kill()
            child.wait()


class AdapterParseTest(unittest.TestCase):
    def test_stub_parse_tolerates_hostile_lines(self) -> None:
        a = ada.StubAgent()
        for line in (b"", b"not json", b"[1]", b'{"event":"usage"}', b'{"event":"usage","id":3}', b'{"event":"unknown"}', b'{"event":"final_report","report":5}'):
            self.assertEqual(a.parse(line), [], line)
        got = a.parse(b'{"event":"usage","id":"m","input":-1,"cache_creation":"7","cache_read":5,"output":true}')
        self.assertEqual(got[0]["components"], {"input": None, "cache_creation": None, "cache_read": 5, "output": None})


if __name__ == "__main__":
    unittest.main()
