"""Tests of evaluation/harness/real_run.py, the gate for the single approved real Claude Code cohort.

No real CLI is started and no token is spent: the adapter registry entry is replaced by a stub-backed test-only factory, and the machine
probes (CLI version, repository state, host) are injected. Nothing real is committed: every authorization here is built from invented values.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from harness_support import HARNESS, REPO, WORKSPACE, load

rr = load("real_run_under_test", HARNESS / "real_run.py")
launcher, ada, col = rr.launcher, rr.ada, rr.col

COMMIT = "c" * 40
BUNDLE = "b" * 64
CLI_LINE = "9.9.9 (Claude Code)"
OBSERVED = {"arch": "arm64", "os_name": "Darwin", "os_version": "25.0.0", "cpu_count": 16, "memory_gb": 128.0}
CANARY = "ARE-CANARY-" + "0123456789abcdef"

EMIT = """import json, sys, time
per, count, delay = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
print(json.dumps({"event": "init", "config": {"model_id": "stub-model", "tools": ["Edit", "Bash"], "skills": [], "mcp_servers": [], "instruction_files": [], "env_names": ["PATH"]}}), flush=True)
for i in range(count):
    print(json.dumps({"event": "usage", "id": "m%d" % i, "input": per, "cache_creation": 0, "cache_read": 0, "output": 0}), flush=True)
    time.sleep(delay)
time.sleep(300)
"""


class RealStub(ada.StubAgent):
    """A stub that claims the real class, so the cohort treats it as a real adapter. Test-only: it is never registered outside these tests."""
    evidence_class = "real_agent_run"
    cli_version = "9.9.9"
    model_id = "stub-model"
    reasoning_effort = "high"
    login_markers: tuple = ()

    def __init__(self, script: str | None = None, per: int = 0, count: int = 0, delay: float = 0.3, on_argv=None) -> None:
        super().__init__()
        self.script, self.per, self.count, self.delay, self.on_argv = script, per, count, delay, on_argv

    def argv(self, ctx):
        if self.on_argv:
            self.on_argv()
        if self.script is None:
            return super().argv(ctx)
        count = self.count if ctx.index == 0 else 0  # only the first agent spends; the other waits
        return [sys.executable, "-B", "-I", self.script, str(self.per), str(count), str(self.delay)]


class GateCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(os.path.realpath(self._tmp.name))
        for d in ("runs", "home", "watch"):
            (self.tmp / d).mkdir()
        (self.tmp / "watch" / "f").write_text("x")
        self.markers = self.tmp / "markers"
        self.markers.mkdir(mode=0o700)
        os.chmod(self.markers, 0o700)
        self.canary = self.tmp / "canary.txt"
        self.canary.write_text(CANARY + "\n")
        os.chmod(self.canary, 0o600)
        (self.tmp / "emit.py").write_text(EMIT)
        self.script = str(self.tmp / "emit.py")
        self.factory_args: dict = {}
        self.argv_calls: list[bool] = []
        real = dict(rr.ADAPTER_FACTORIES)
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        self.addCleanup(lambda: (rr.ADAPTER_FACTORIES.clear(), rr.ADAPTER_FACTORIES.update(real)))
        self.n = 0

    def factory(self, settings, auth):
        kw = self.factory_args
        return (RealStub(**kw), RealStub(**kw)), ("correct", "correct")

    # -- builders ------------------------------------------------------------------------------------------------
    def auth_doc(self, **over) -> dict:
        doc = {
            "schema": rr.SCHEMA, "adapter": "claude_code", "token_components": ["input", "cache_creation", "cache_read", "output"], "token_cap": 50000,
            "stop_threshold": 42500, "wall_cap_s": 3600,
            "pinned_settings": {"cli_path": "/opt/not-run/claude", "cli_version": "9.9.9", "model": "stub-model", "effort": "high", "prompt": "Do the task.",
                                "tools": ["Edit", "Bash"]},
            "frozen_are_commit": COMMIT, "bundle_sha256": BUNDLE, "scorer_version": "scorer-1", "scorer_sha256": rr.score.self_hash(),
            "checklist_version": "checklist-2", "checklist_sha256": launcher.file_sha256(str(HARNESS / "checklist_2.py")),
            "arm": "C", "case_id": "wc-f05-isolated", "task_family": "wc-f05", "skills": [], "accept_partial_access_log": True,
            "host": {"description": "test host", "arch": "arm64", "os_name": "Darwin", "os_version": "25.0.0", "cpu_count": 16, "memory_gb": 128},
        }
        doc.update(over)
        return doc

    def write_auth(self, doc: dict | None = None, name: str | None = None) -> tuple[str, str]:
        self.n += 1
        path = self.tmp / (name or f"auth{self.n}.json")
        data = json.dumps(self.auth_doc() if doc is None else doc, sort_keys=True).encode()
        path.write_bytes(data)
        os.chmod(path, 0o600)
        return str(path), launcher.hashlib.sha256(data).hexdigest()

    def probes(self, **over):
        values = dict(cli_version=lambda s, h: CLI_LINE, repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={})
        values.update(over)
        return rr.Probes(**values)

    def config(self) -> dict:
        return {"workspace_dir": str(WORKSPACE), "run_root": str(self.tmp / "runs"), "eval_home": str(self.tmp / "home"), "toolchain_roots": ["/usr/bin"],
                "watch_dirs": [str(self.tmp / "watch")]}

    def run_gate(self, auth: tuple[str, str] | None = None, out: str = "out", **kw):
        path, sha = auth or self.write_auth()
        kw.setdefault("probes", self.probes())
        return rr.run_real(path, sha, self.config(), str(self.markers), kw.pop("canary", str(self.canary)), str(self.tmp / out), **kw)

    def assertRefusedBeforeStart(self, exc_type=rr.GateError, **kw):
        """A refusal leaves no marker, no run directory content and no output."""
        with self.assertRaises(exc_type):
            self.run_gate(**kw)
        self.assertEqual(os.listdir(self.markers), [])
        self.assertEqual(os.listdir(self.tmp / "runs"), [])
        self.assertFalse((self.tmp / kw.get("out", "out")).exists())

    def read_result(self, out: str = "out") -> dict:
        return json.loads((self.tmp / out / rr.RESULT_NAME).read_text())


class AuthorizationTest(GateCase):
    def test_a_complete_authorization_loads(self) -> None:
        auth = rr.load_authorization(*self.write_auth())
        self.assertEqual((auth.model, auth.doc["adapter"]), ("stub-model", "claude_code"))

    def test_every_missing_unknown_or_mismatched_field_is_refused_before_anything_starts(self) -> None:
        good = self.auth_doc()
        bad: dict[str, dict] = {}
        for key in rr.AUTH_KEYS:
            doc = copy.deepcopy(good)
            del doc[key]
            bad[f"missing {key}"] = doc
        bad["unknown key"] = {**good, "extra": 1}
        bad["codex adapter"] = {**good, "adapter": "codex"}
        bad["other adapter"] = {**good, "adapter": "gemini"}
        bad["schema"] = {**good, "schema": "other/v1"}
        bad["components short"] = {**good, "token_components": ["input", "output"]}
        bad["components extra"] = {**good, "token_components": ["input", "cache_creation", "cache_read", "output", "reasoning"]}
        bad["components not strings"] = {**good, "token_components": [1, 2, 3, 4]}
        bad["cap 60000"] = {**good, "token_cap": 60000, "stop_threshold": 51000}
        bad["threshold not 85 percent"] = {**good, "stop_threshold": 40000}
        bad["threshold 85 percent of another cap"] = {**good, "token_cap": 100000, "stop_threshold": 85000}
        bad["cap as float"] = {**good, "token_cap": 50000.0}
        bad["cap as bool"] = {**good, "token_cap": True}
        bad["wall 7200"] = {**good, "wall_cap_s": 7200}
        bad["wall as string"] = {**good, "wall_cap_s": "3600"}
        bad["scorer version"] = {**good, "scorer_version": "scorer-2"}
        bad["checklist version"] = {**good, "checklist_version": "checklist-1"}
        bad["commit short"] = {**good, "frozen_are_commit": "abc"}
        bad["commit upper"] = {**good, "frozen_are_commit": "C" * 40}
        bad["bundle not hex"] = {**good, "bundle_sha256": "z" * 64}
        bad["scorer hash short"] = {**good, "scorer_sha256": "a" * 10}
        bad["arm D"] = {**good, "arm": "D"}
        bad["case id empty"] = {**good, "case_id": ""}
        bad["task family missing chars"] = {**good, "task_family": "a b"}
        bad["skills not a list"] = {**good, "skills": "x"}
        bad["partial log not a bool"] = {**good, "accept_partial_access_log": "yes"}
        bad["host not an object"] = {**good, "host": "arm64"}
        bad["host key missing"] = {**good, "host": {k: v for k, v in good["host"].items() if k != "memory_gb"}}
        bad["host key extra"] = {**good, "host": {**good["host"], "gpu": "x"}}
        bad["host arch unknown"] = {**good, "host": {**good["host"], "arch": "riscv"}}
        bad["host cpu zero"] = {**good, "host": {**good["host"], "cpu_count": 0}}
        bad["host memory negative"] = {**good, "host": {**good["host"], "memory_gb": -1}}
        bad["host memory nan"] = {**good, "host": {**good["host"], "memory_gb": float("nan")}}
        bad["host description empty"] = {**good, "host": {**good["host"], "description": " "}}
        for field in ("model", "effort", "cli_version", "prompt"):
            bad[f"empty {field}"] = {**good, "pinned_settings": {**good["pinned_settings"], field: ""}}
            bad[f"no {field}"] = {**good, "pinned_settings": {k: v for k, v in good["pinned_settings"].items() if k != field}}
        bad["relative cli path"] = {**good, "pinned_settings": {**good["pinned_settings"], "cli_path": "claude"}}
        bad["unknown pinned key"] = {**good, "pinned_settings": {**good["pinned_settings"], "dangerously": "x"}}
        bad["widening extra arg"] = {**good, "pinned_settings": {**good["pinned_settings"], "extra_args": ["--add-dir", "/"]}}
        bad["not an object"] = []
        for name, doc in bad.items():
            with self.subTest(name):
                self.assertRefusedBeforeStart(auth=self.write_auth(doc))

    def test_the_content_is_bound_by_its_digest(self) -> None:
        path, sha = self.write_auth()
        Path(path).write_bytes(Path(path).read_bytes() + b" ")  # changed after the operator took its digest
        self.assertRefusedBeforeStart(auth=(path, sha))
        self.assertRefusedBeforeStart(auth=(path, "0" * 64))
        self.assertRefusedBeforeStart(auth=(path, "ABC"))
        self.assertRefusedBeforeStart(auth=(path, sha.upper()))

    def test_a_link_or_a_missing_or_oversized_file_is_refused(self) -> None:
        path, sha = self.write_auth()
        link = self.tmp / "link.json"
        os.symlink(path, link)
        self.assertRefusedBeforeStart(auth=(str(link), sha))
        self.assertRefusedBeforeStart(auth=(str(self.tmp / "absent.json"), sha))
        big = self.tmp / "big.json"
        big.write_bytes(b" " * (rr.MAX_AUTH_BYTES + 1))
        self.assertRefusedBeforeStart(auth=(str(big), launcher.hashlib.sha256(big.read_bytes()).hexdigest()))

    def test_a_non_json_file_and_json_constants_are_refused(self) -> None:
        for text in (b"not json", b"{\"a\": NaN}", b"[1, 2"):
            p = self.tmp / "bad.json"
            p.write_bytes(text)
            self.assertRefusedBeforeStart(auth=(str(p), launcher.hashlib.sha256(text).hexdigest()))

    def test_codex_is_refused_even_with_a_codex_factory_registered(self) -> None:
        rr.ADAPTER_FACTORIES["codex"] = self.factory
        self.addCleanup(rr.ADAPTER_FACTORIES.pop, "codex", None)
        self.assertRefusedBeforeStart(auth=self.write_auth({**self.auth_doc(), "adapter": "codex"}))


class PinTest(GateCase):
    def test_the_pinned_cli_version_must_equal_the_reported_one(self) -> None:
        for line in ("9.9.8 (Claude Code)", "", "x 9.9.9", "10.9.9"):
            with self.subTest(line):
                self.assertRefusedBeforeStart(probes=self.probes(cli_version=lambda s, h, line=line: line))

    def test_the_frozen_commit_must_be_head_and_the_tree_clean(self) -> None:
        self.assertRefusedBeforeStart(probes=self.probes(repo_state=lambda: ("d" * 40, False)))
        self.assertRefusedBeforeStart(probes=self.probes(repo_state=lambda: (COMMIT, True)))

    def test_scorer_and_checklist_hashes_must_match_the_files(self) -> None:
        self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(scorer_sha256="0" * 64)))
        self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(checklist_sha256="0" * 64)))

    def test_the_launcher_pin_and_the_checklist_file_must_agree(self) -> None:
        old = launcher.FROZEN_CHECKLIST_SHA256
        launcher.FROZEN_CHECKLIST_SHA256 = "0" * 64
        self.addCleanup(setattr, launcher, "FROZEN_CHECKLIST_SHA256", old)
        self.assertRefusedBeforeStart()

    def test_the_declared_architecture_must_equal_the_observed_one(self) -> None:
        self.assertRefusedBeforeStart(probes=self.probes(host=lambda: {**OBSERVED, "arch": "x86_64"}))
        doc = self.auth_doc()
        doc["host"] = {**doc["host"], "arch": "x86_64"}
        self.assertRefusedBeforeStart(auth=self.write_auth(doc))  # declared x86_64 on an arm64 host
        self.assertRefusedBeforeStart(probes=self.probes(host=lambda: {"os_name": "Darwin"}))  # no observed arch at all

    def test_the_repository_probe_reads_this_repository(self) -> None:
        head, dirty = rr.probe_repo_state()
        self.assertRegex(head, r"^[0-9a-f]{40}$")
        self.assertIsInstance(dirty, bool)

    def test_the_host_probe_reports_the_machine(self) -> None:
        got = rr.probe_host()
        self.assertEqual(got["arch"], rr.platform.machine())
        self.assertGreaterEqual(got["cpu_count"], 1)


class ProductionWiringTest(GateCase):
    def test_the_production_factory_builds_two_independent_claude_adapters_and_starts_nothing(self) -> None:
        auth = rr.load_authorization(*self.write_auth())
        adapters, behaviors = rr.claude_factory(auth.settings, auth)
        self.assertEqual(len(adapters), 2)
        self.assertIsNot(adapters[0], adapters[1])
        self.assertTrue(all(isinstance(a, ada.ClaudeCodeAgent) and a.evidence_class == "real_agent_run" for a in adapters))
        argv = adapters[0].argv(ada.AgentContext("l", 0, "/c", "b", "p"))
        self.assertEqual(argv[:2], ["/opt/not-run/claude", "-p"])
        self.assertIn("--no-session-persistence", argv)
        self.assertEqual(behaviors, ("claude", "claude"))

    def test_only_claude_code_is_registered_in_the_module(self) -> None:
        fresh = load("real_run_fresh_for_registry", HARNESS / "real_run.py")
        self.assertEqual(sorted(fresh.ADAPTER_FACTORIES), ["claude_code"])
        self.assertIs(fresh.ADAPTER_FACTORIES["claude_code"], fresh.claude_factory)

    def test_the_cli_version_probe_runs_the_given_path_with_version_only(self) -> None:
        fake = self.tmp / "fake-cli"
        fake.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ] && [ $# -eq 1 ]; then echo '9.9.9 (Claude Code)'; else exit 9; fi\n")
        os.chmod(fake, 0o755)
        auth = rr.load_authorization(*self.write_auth())
        settings = ada.PinnedSettings(**{**{k: (tuple(v) if isinstance(v, list) else v) for k, v in auth.doc["pinned_settings"].items()}, "cli_path": str(fake)})
        self.assertEqual(rr.probe_cli_version(settings, str(self.tmp / "home")), "9.9.9 (Claude Code)")
        fake.write_text("#!/bin/sh\nexit 3\n")
        self.assertEqual(rr.probe_cli_version(settings, str(self.tmp / "home")), "")  # a failing CLI reports nothing, which is a mismatch


class EnvironmentAndFilesTest(GateCase):
    def test_a_credential_variable_in_the_environment_is_refused(self) -> None:
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CLAUDE_CODE_USE_BEDROCK"):
            with self.subTest(name):
                self.assertRefusedBeforeStart(probes=self.probes(environ={"PATH": "/usr/bin", name: "x"}))

    def test_the_real_process_environment_is_checked_by_default(self) -> None:
        old = os.environ.get("ANTHROPIC_API_KEY")
        os.environ["ANTHROPIC_API_KEY"] = "not-a-real-key"
        self.addCleanup(lambda: os.environ.pop("ANTHROPIC_API_KEY") if old is None else os.environ.__setitem__("ANTHROPIC_API_KEY", old))
        path, sha = self.write_auth()
        with self.assertRaises(rr.GateError):
            rr.run_real(path, sha, self.config(), str(self.markers), str(self.canary), str(self.tmp / "out"),
                        probes=rr.Probes(cli_version=lambda s, h: CLI_LINE, repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED)))
        self.assertEqual(os.listdir(self.markers), [])

    def test_an_agent_environment_outside_the_allowlist_is_refused(self) -> None:
        import types
        ok = [types.SimpleNamespace(env={"PATH": "x", "HOME": "y"})]
        rr.verify_agent_environment(ok)
        for name in ("ANTHROPIC_API_KEY", "MY_SECRET", "SOMETHING_ELSE"):
            with self.assertRaises(rr.GateError, msg=name):
                rr.verify_agent_environment([types.SimpleNamespace(env={"PATH": "x", name: "v"})])

    def test_watch_dirs_are_required_so_the_single_run_is_not_wasted(self) -> None:
        path, sha = self.write_auth()
        for watch in (None, [], ["/nonexistent-dir"], "x"):
            cfg = {**self.config(), "watch_dirs": watch}
            if watch is None:
                del cfg["watch_dirs"]
            with self.assertRaises(rr.GateError, msg=watch):
                rr.run_real(path, sha, cfg, str(self.markers), str(self.canary), str(self.tmp / "out"), probes=self.probes())
        self.assertEqual(os.listdir(self.markers), [])

    def test_the_canary_file_must_be_private(self) -> None:
        os.chmod(self.canary, 0o644)
        self.assertRefusedBeforeStart()
        os.chmod(self.canary, 0o640)
        self.assertRefusedBeforeStart()
        os.chmod(self.canary, 0o400)
        self.assertRefusedBeforeStart()  # exactly 0600
        os.chmod(self.canary, 0o600)
        link = self.tmp / "canary-link"
        os.symlink(self.canary, link)
        self.assertRefusedBeforeStart(canary=str(link))
        self.assertRefusedBeforeStart(canary=str(self.tmp / "absent"))

    def test_the_marker_directory_is_checked(self) -> None:
        run_root, out = str(self.tmp / "runs"), str(self.tmp / "out")
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir("relative", [run_root, out])
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir(str(self.tmp / "absent"), [run_root, out])
        loose = self.tmp / "loose"
        loose.mkdir()
        os.chmod(loose, 0o775)
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir(str(loose), [run_root, out])
        link = self.tmp / "marker-link"
        os.symlink(self.markers, link)
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir(str(link), [run_root, out])
        inside_runs = self.tmp / "runs" / "m"
        inside_runs.mkdir(mode=0o700)
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir(str(inside_runs), [run_root, out])
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir(str(self.tmp), [run_root, out])  # a parent of the run root
        with self.assertRaises(rr.GateError):
            rr.check_marker_dir(str(REPO / "evaluation"), [run_root, out])
        self.assertEqual(rr.check_marker_dir(str(self.markers), [run_root, out]), str(self.markers))

    def test_a_refusal_never_prints_the_canary(self) -> None:
        err, out = io.StringIO(), io.StringIO()
        path, sha = self.write_auth({**self.auth_doc(), "adapter": "codex"})
        cfg = self.tmp / "cfg.json"
        cfg.write_text(json.dumps(self.config()))
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = rr.main(["run", "--authorization", path, "--authorization-sha256", sha, "--config", str(cfg), "--marker-dir", str(self.markers),
                            "--canary-file", str(self.canary), "--out-dir", str(self.tmp / "out")])
        self.assertEqual(code, 2)
        self.assertNotIn(CANARY, err.getvalue() + out.getvalue())


class MarkerTest(GateCase):
    def test_consuming_creates_both_markers_with_private_mode(self) -> None:
        rr.consume_markers(str(self.markers), "a" * 64, "2026-12-10T09:00:00Z")
        names = sorted(os.listdir(self.markers))
        self.assertEqual(names, sorted([f"authorization-{'a' * 64}.used", rr.GLOBAL_MARKER]))
        for n in names:
            self.assertEqual(stat.S_IMODE(os.stat(self.markers / n).st_mode), 0o600)
        self.assertEqual(json.loads((self.markers / rr.GLOBAL_MARKER).read_text())["authorization_sha256"], "a" * 64)

    def test_an_existing_marker_of_either_kind_refuses_and_leaves_things_as_they_are(self) -> None:
        rr.consume_markers(str(self.markers), "a" * 64, "t")
        before = {n: (self.markers / n).read_bytes() for n in os.listdir(self.markers)}
        with self.assertRaises(rr.MarkerExists):
            rr.consume_markers(str(self.markers), "a" * 64, "t")  # same authorization
        with self.assertRaises(rr.MarkerExists):
            rr.consume_markers(str(self.markers), "b" * 64, "t")  # another authorization, the global marker
        self.assertEqual({n: (self.markers / n).read_bytes() for n in os.listdir(self.markers)}, before)  # the loser's keyed marker was removed again

    def test_a_planted_link_is_never_followed(self) -> None:
        target = self.tmp / "elsewhere"
        target.write_text("keep")
        os.symlink(target, self.markers / f"authorization-{'c' * 64}.used")
        with self.assertRaises(rr.MarkerExists):
            rr.consume_markers(str(self.markers), "c" * 64, "t")
        self.assertEqual(target.read_text(), "keep")

    def test_concurrent_launches_with_different_authorizations_produce_exactly_one_winner(self) -> None:
        for round_no in range(5):
            d = self.tmp / f"m{round_no}"
            d.mkdir(mode=0o700)
            outcomes: list[str] = []
            barrier = threading.Barrier(8)

            def attempt(i: int) -> None:
                barrier.wait()
                try:
                    rr.consume_markers(str(d), f"{i:064x}", "t")
                    outcomes.append("won")
                except rr.MarkerExists:
                    outcomes.append("refused")
            threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(outcomes.count("won"), 1, outcomes)
            self.assertEqual(len(os.listdir(d)), 2)  # the global marker and the winner's own: every loser cleaned up after itself

    def test_concurrent_launches_with_one_authorization_produce_exactly_one_winner(self) -> None:
        outcomes: list[str] = []
        barrier = threading.Barrier(8)

        def attempt() -> None:
            barrier.wait()
            try:
                rr.consume_markers(str(self.markers), "d" * 64, "t")
                outcomes.append("won")
            except rr.MarkerExists:
                outcomes.append("refused")
        threads = [threading.Thread(target=attempt) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(outcomes.count("won"), 1, outcomes)


class GatedRunTest(GateCase):
    def test_a_gated_run_completes_records_everything_and_burns_the_authorization(self) -> None:
        argv_markers: list[list[str]] = []
        self.factory_args = {"on_argv": lambda: argv_markers.append(sorted(os.listdir(self.markers)))}
        auth = self.write_auth()
        out = self.run_gate(auth)
        self.assertEqual(out["result"], "harness_valid")
        # The markers existed before the first agent was started.
        self.assertTrue(argv_markers)
        self.assertTrue(all(rr.GLOBAL_MARKER in names and f"authorization-{auth[1]}.used" in names for names in argv_markers), argv_markers)
        res = self.read_result()
        self.assertEqual((res["schema"], res["status"], res["adapter"]), ("are.real-run-result/1", "completed", "claude_code"))
        self.assertEqual((res["model"], res["effort"], res["cli_version"], res["cli_version_line"]), ("stub-model", "high", "9.9.9", CLI_LINE))
        self.assertEqual((res["arm"], res["case_id"], res["task_family"], res["authorization_sha256"]), ("C", "wc-f05-isolated", "wc-f05", auth[1]))
        self.assertEqual(res["host"]["declared"]["arch"], "arm64")
        self.assertEqual(res["host"]["observed"], OBSERVED)
        self.assertEqual((res["token_cap"], res["stop_threshold_tokens"], res["token_definition"]), (50000, 42500, ["cache_creation", "cache_read", "input", "output"]))
        self.assertEqual(res["final_aggregate_tokens"], 6100)  # two stub agents, 900 + 400 + 1500 + 250 each, each call once
        self.assertEqual((res["overshoot_tokens"], res["stop_reason"]), (0, None))
        self.assertEqual(res["totals_by_component"], {"input": 1800, "cache_creation": 800, "cache_read": 3000, "output": 500})
        self.assertEqual(len(res["per_agent"]), 2)
        self.assertTrue(all(a["totals_by_component"]["input"] == 900 for a in res["per_agent"]))
        self.assertIsNotNone(res["started_at"])
        self.assertGreaterEqual(res["duration_seconds"], 0)
        self.assertEqual(res["weekly_usage"]["source"], "operator-supplied")
        self.assertFalse(res["weekly_usage"]["captured_by_harness"])
        self.assertIn("rounded", res["weekly_usage"]["limitations"])
        self.assertEqual(res["harness_result"]["result"], "harness_valid")
        ledger = json.loads(Path(out["ledger"]).read_text())
        self.assertTrue(ledger["header"]["host_machine_class"].startswith("arm64-darwin+pins-"))
        self.assertEqual(os.listdir(self.tmp / "runs"), [])

    def test_the_second_run_is_refused_by_the_markers_even_with_another_authorization(self) -> None:
        self.run_gate(self.write_auth())
        markers = sorted(os.listdir(self.markers))
        self.assertEqual(len(markers), 2)
        for auth in (self.write_auth(), self.write_auth(self.auth_doc(task_family="other"))):
            with self.assertRaises(rr.MarkerExists):
                self.run_gate(auth, out="out2")
            self.assertEqual(sorted(os.listdir(self.markers)), markers)  # nothing added, nothing removed
            self.assertEqual(os.listdir(self.tmp / "runs"), [])
        # The early look refuses before a run directory is even made.
        with self.assertRaises(rr.MarkerExists):
            self.run_gate(self.write_auth(self.auth_doc(task_family="third")), out="out3")

    def test_a_removed_marker_is_the_only_way_to_run_again(self) -> None:
        self.run_gate(self.write_auth())
        for n in os.listdir(self.markers):
            os.unlink(self.markers / n)  # the owner's action
        out = self.run_gate(self.write_auth(), out="out-again")
        self.assertEqual(out["result"], "harness_valid")

    def test_the_marker_survives_a_crash_after_it_was_written(self) -> None:
        real = RealStub.argv
        RealStub.argv = lambda self_, ctx: ["/nonexistent/agent-binary"]  # the spawn itself fails after the markers exist
        self.addCleanup(setattr, RealStub, "argv", real)
        with self.assertRaises(OSError):
            self.run_gate(self.write_auth())
        self.assertEqual(len(os.listdir(self.markers)), 2)  # consumed although nothing ran
        res = self.read_result()
        self.assertEqual(res["status"], "aborted")
        self.assertEqual(res["abort"]["kind"], "FileNotFoundError")
        self.assertTrue((self.tmp / "out" / "abort-record.json").exists())
        with self.assertRaises(rr.MarkerExists):
            self.run_gate(self.write_auth(), out="out2")

    def test_a_refusal_after_setup_but_before_the_marker_burns_nothing(self) -> None:
        old = rr.verify_agent_environment
        rr.verify_agent_environment = lambda states: (_ for _ in ()).throw(rr.GateError("NOT_RUN: test refusal"))
        self.addCleanup(setattr, rr, "verify_agent_environment", old)
        with self.assertRaises(rr.GateError):
            self.run_gate(self.write_auth())
        self.assertEqual(os.listdir(self.markers), [])
        self.assertEqual(self.read_result()["status"], "aborted")

    def test_concurrent_gated_runs_with_different_authorizations_let_exactly_one_start(self) -> None:
        started: list[int] = []
        self.factory_args = {"on_argv": lambda: started.append(1)}
        results: list[str] = []
        barrier = threading.Barrier(2)
        auths = [self.write_auth(self.auth_doc(task_family=f"fam{i}")) for i in range(2)]

        def go(i: int) -> None:
            barrier.wait()
            try:
                self.run_gate(auths[i], out=f"race{i}")
                results.append("ran")
            except rr.MarkerExists:
                results.append("refused")
        threads = [threading.Thread(target=go, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["ran", "refused"])
        self.assertEqual(len(started), 2)  # two agents of one cohort, never four


class ThresholdAndOvershootTest(GateCase):
    def test_the_stop_is_decided_on_the_event_that_crosses_the_threshold_and_the_overshoot_is_recorded(self) -> None:
        # One agent reports 8,000 tokens every 0.4 s, the other none: 40,000 is below 42,500, the sixth event makes 48,000.
        self.factory_args = {"script": self.script, "per": 8000, "count": 20, "delay": 0.4}
        out = self.run_gate()
        res = self.read_result()
        self.assertEqual(res["stop_reason"], "token_threshold")
        self.assertEqual(res["final_aggregate_tokens"], 48000)
        self.assertEqual(res["aggregate_at_stop_decision"], 48000)
        self.assertEqual(res["overshoot_tokens"], 5500)  # max(0, 48,000 - 42,500)
        self.assertEqual(res["status"], "completed")
        self.assertEqual(out["result"], "harness_valid")  # a cap stop is a valid run under checklist-2
        ledger = json.loads(Path(out["ledger"]).read_text())
        self.assertEqual([e["reason"] for e in ledger["events"] if e["type"] == "stop_started_by_harness"], ["token_threshold"])
        spenders = [a for a in res["per_agent"] if a["usage_calls"]]
        self.assertEqual(len(spenders), 1)
        self.assertEqual(spenders[0]["usage_calls"], 6)
        self.assertEqual(spenders[0]["totals_by_component"]["input"], 48000)
        self.assertTrue(all(a["stopped_by_harness"] for a in res["per_agent"]))


class ResultAndUsageTest(GateCase):
    def test_weekly_usage_is_written_only_from_operator_input(self) -> None:
        self.run_gate(usage_before=41.5)
        path = str(self.tmp / "out" / rr.RESULT_NAME)
        self.assertEqual(self.read_result()["weekly_usage"]["before_percent"], 41.5)
        self.assertIsNone(self.read_result()["weekly_usage"]["after_percent"])
        rr.record_usage(path, None, 47.0)
        usage = self.read_result()["weekly_usage"]
        self.assertEqual((usage["before_percent"], usage["after_percent"], usage["captured_by_harness"]), (41.5, 47.0, False))
        for bad in (-1, 101, float("nan"), True):
            with self.assertRaises(rr.GateError, msg=bad):
                rr.record_usage(path, bad, None)
        other = self.tmp / "other.json"
        other.write_text("{}")
        with self.assertRaises(rr.GateError):
            rr.record_usage(str(other), 1, 1)

    def test_an_invalid_before_value_is_refused_before_anything_starts(self) -> None:
        self.assertRefusedBeforeStart(usage_before=150)
        self.assertRefusedBeforeStart(usage_before=True)


if __name__ == "__main__":
    unittest.main()
