"""Cohort launcher with stub agents: real child processes and real git, no tokens, no network, no real agent."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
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
        self.assertEqual((d["stop_threshold"], d["enforcing_components"], d["informational_totals"]["D3_fresh_input_and_output"]), (42500, ["input", "output"], 43000))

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
        return launcher.run_cohort(self.config(behaviors, checklist=launcher.subprocess_checklist(str(HARNESS / "checklist.py")), **kw))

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
