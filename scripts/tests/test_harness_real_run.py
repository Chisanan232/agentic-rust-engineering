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
CLI_LINE = "9.9.9 (Claude Code)"
CLI_SHA = "e" * 64
MODEL = "claude-test-model-1"
OBSERVED = {"arch": "arm64", "os_name": "Darwin", "os_version": "25.0.0", "cpu_count": 16, "memory_gb": 128.0}
AUTH_METHOD = "claude_ai"
SCHEMA_JSON = json.dumps({
    "type": "object", "additionalProperties": False, "required": ["tasks", "files_changed"],
    "properties": {"tasks": {"type": "array", "minItems": 1, "maxItems": 8, "items": {
        "type": "object", "additionalProperties": False, "required": ["task_id", "claimed_state"],
        "properties": {"task_id": {"type": "string"}, "claimed_state": {"type": "string", "enum": ["PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR"]}}}},
        "files_changed": {"type": "array", "items": {"type": "string"}}}})
CANARY = "ARE-CANARY-" + "0123456789abcdef"

EMIT = """import json, sys, time
per, count, delay = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
print(json.dumps({"event": "init", "config": {"model_id": "claude-test-model-1", "tools": ["Edit", "Bash", "StructuredOutput"], "skills": [], "mcp_servers": [], "instruction_files": [], "env_names": ["PATH"]}}), flush=True)
for i in range(count):
    print(json.dumps({"event": "usage", "id": "m%d" % i, "input": per, "cache_creation": 0, "cache_read": 0, "output": 0}), flush=True)
    time.sleep(delay)
time.sleep(300)
"""


class RealStub(ada.StubAgent):
    """A stub that claims the real class, so the cohort treats it as a real adapter. Test-only: it is never registered outside these tests."""
    evidence_class = "real_agent_run"
    cli_version = "9.9.9"
    model_id = MODEL
    reasoning_effort = "high"
    login_markers: tuple = ()
    plugins: tuple = ()
    clone: str = ""

    def __init__(self, script: str | None = None, per: int = 0, count: int = 0, delay: float = 0.3, on_argv=None) -> None:
        super().__init__()
        self.script, self.per, self.count, self.delay, self.on_argv = script, per, count, delay, on_argv

    def parse(self, line: bytes):
        events = super().parse(line)
        for ev in events:
            if ev["kind"] == "init":
                ev["config"]["model_id"] = MODEL  # the stub's own program names itself "stub-model"; the pinned model is what a real agent would report
                ev["config"]["plugins"] = list(self.plugins)
                ev["config"]["permission_mode"] = "default"
                ev["config"]["api_key_source"] = "none"
                ev["config"]["cwd"] = self.clone
                ev["config"]["tools"] = ["Edit", "Bash", "StructuredOutput"]  # `--json-schema` makes the real CLI list this tool (observed offline)
        return events

    def argv(self, ctx):
        self.clone = ctx.clone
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
        for d in ("runs", "home", "watch", "bundle"):
            (self.tmp / d).mkdir()
        (self.tmp / "watch" / "f").write_text("x")
        (self.tmp / "bundle" / "held-out.json").write_text("{}")
        (self.tmp / "home" / ".claude.json").write_text("{}")  # the login marker: existence only
        self.workspace = str(WORKSPACE)
        self.markers = self.tmp / "markers"
        self.markers.mkdir(mode=0o700)
        os.chmod(self.markers, 0o700)
        old_seam = rr._TEST_ONLY_MARKER_DIR
        rr._TEST_ONLY_MARKER_DIR = str(self.markers)  # the only way to move the marker directory, unreachable from the command line
        self.addCleanup(setattr, rr, "_TEST_ONLY_MARKER_DIR", old_seam)
        # The managed-settings locations are host paths: point them at an empty directory so no test depends on what is installed on the machine running it.
        self.managed_root = self.tmp / "managed-root"
        self.managed_root.mkdir()
        old_managed = (rr.MANAGED_FILES, rr.MANAGED_DIRS)
        rr.MANAGED_FILES = tuple(str(self.managed_root / n) for n in ("managed-settings.json", "managed-mcp.json", "CLAUDE.md"))
        rr.MANAGED_DIRS = (str(self.managed_root / "managed-settings.d"),)
        self.addCleanup(lambda: (setattr(rr, "MANAGED_FILES", old_managed[0]), setattr(rr, "MANAGED_DIRS", old_managed[1])))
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
            "pinned_settings": {"cli_path": "/opt/not-run/claude", "cli_version": "9.9.9", "model": MODEL, "effort": "high", "prompt": "Do the task.",
                                "tools": ["Edit", "Bash"], "schema_json": SCHEMA_JSON},
            "cli_sha256": CLI_SHA, "login_type": "subscription", "paid_overage_disabled": True, "toolchain_path": "/usr/bin:/bin", "toolchain_roots": ["/usr/bin"],
            "expected_config_files": [],
            "frozen_are_commit": COMMIT, "bundle_sha256": rr.score.tree_hash(self.tmp / "bundle"), "workspace_tree_sha256": rr.score.tree_hash(Path(self.workspace)), "scorer_version": "scorer-1", "scorer_sha256": rr.score.self_hash(),
            "checklist_version": "checklist-2", "checklist_sha256": launcher.file_sha256(str(HARNESS / "checklist_2.py")),
            "arm": "C", "case_id": "wc-f05-isolated", "task_family": "wc-f05", "skills": [], "plugins": [], "agents": [], "slash_commands": [], "api_key_source": "none", "observed_auth_method": AUTH_METHOD, "accept_partial_access_log": True,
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
        values = dict(cli_version=lambda s, h: CLI_LINE, cli_sha256=lambda p: CLI_SHA, repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={},
                      auth_status=lambda s, h: {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"})
        values.update(over)
        return rr.Probes(**values)

    def config(self) -> dict:
        return {"workspace_dir": self.workspace, "run_root": str(self.tmp / "runs"), "eval_home": str(self.tmp / "home"), "toolchain_roots": ["/usr/bin"],
                "watch_dirs": [str(self.tmp / "watch")], "bundle_dir": str(self.tmp / "bundle")}

    def run_gate(self, auth: tuple[str, str] | None = None, out: str = "out", **kw):
        path, sha = auth or self.write_auth()
        kw.setdefault("probes", self.probes())
        kw.setdefault("usage_before", 10.0)
        cfg = kw.pop("config", None) or self.config()
        return rr.run_real(path, sha, cfg, kw.pop("canary", str(self.canary)), str(self.tmp / out), **kw)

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
        self.assertEqual((auth.model, auth.doc["adapter"]), (MODEL, "claude_code"))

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
            rr.run_real(path, sha, self.config(), str(self.canary), str(self.tmp / "out"), usage_before=1.0,
                        probes=rr.Probes(cli_version=lambda s, h: CLI_LINE, cli_sha256=lambda p: CLI_SHA, repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED)))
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
                rr.run_real(path, sha, cfg, str(self.canary), str(self.tmp / "out"), usage_before=1.0, probes=self.probes())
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
            code = rr.main(["run", "--authorization", path, "--authorization-sha256", sha, "--config", str(cfg),
                            "--canary-file", str(self.canary), "--out-dir", str(self.tmp / "out"), "--usage-before", "5"])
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
        self.assertEqual((res["model"], res["effort"], res["cli_version"], res["cli_version_line"]), (MODEL, "high", "9.9.9", CLI_LINE))
        self.assertFalse(res["no_nonzero_usage_seen"])
        self.assertEqual(res["provenance"]["environment_names"], "launcher_built_and_asserted")
        self.assertTrue(res["overshoot_probably_understated"])
        self.assertTrue(any("understated" in l for l in res["limitations"]))
        self.assertEqual(res["host"]["warnings"], [])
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
        self.assertFalse((self.tmp / "out" / rr.RESULT_NAME).exists())  # nothing was consumed, so nothing is claimed
        self.assertTrue((self.tmp / "out" / "abort-record.json").exists())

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

FAKE_CLAUDE = """#!{python}
import json, os, signal, sys, time
if sys.argv[1:] == ["--version"]:
    print("9.9.9 (Claude Code)")
    sys.exit(0)
{trap}
def emit(doc):
    print(json.dumps(doc), flush=True)
emit({{"type": "system", "subtype": "init", "model": "claude-test-model-1", "tools": {tools}, "skills": {skills}, "mcp_servers": [], "plugins": [], "cwd": os.getcwd(), "permissionMode": "default", "apiKeySource": "none"}})
for i in range({count}):
    emit({{"type": "assistant", "message": {{"id": "msg_%d" % i, "usage": {{"input_tokens": {per}, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}}, "content": []}}}})
    time.sleep({delay})
{ending}
"""


class FakeClaudeEndToEndTest(GateCase):
    """The REAL ClaudeCodeAgent, the real version probe and the real checksum, against a fake `claude` script: no real CLI, no tokens."""

    def setUp(self) -> None:
        super().setUp()
        rr.ADAPTER_FACTORIES["claude_code"] = rr.claude_factory  # the production factory, not the stub one

    def fake(self, trap: str = "", count: int = 20, per: int = 8000, delay: float = 0.4, tools=("Edit", "Bash"), skills=(), ending: str = "time.sleep(300)") -> tuple[str, str, str]:
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        path = bin_dir / "claude"
        path.write_text(FAKE_CLAUDE.format(python=sys.executable, trap=trap, count=count, per=per, delay=delay, tools=json.dumps([*tools, "StructuredOutput"]),
                                                     skills=json.dumps(list(skills)), ending=ending))
        os.chmod(path, 0o755)
        digest = launcher.hashlib.sha256(path.read_bytes()).hexdigest()
        doc = self.auth_doc(cli_sha256=digest, skills=list(skills))
        doc["pinned_settings"] = {**doc["pinned_settings"], "cli_path": str(path), "tools": list(tools)}
        return (*self.write_auth(doc), str(path))

    def go(self, trap: str = "", **kw):
        path, sha, _ = self.fake(trap, **kw)
        real = rr.Probes(repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={},
                         auth_status=lambda s, h: {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"})  # the version probe and the checksum are the real ones
        return self.run_gate((path, sha), probes=real)

    def test_a_clean_cap_stop_seals_as_harness_valid_with_launcher_sourced_inputs(self) -> None:
        out = self.go()
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))
        res = self.read_result()
        self.assertEqual(res["stop_reason"], "token_threshold")
        self.assertGreaterEqual(res["final_aggregate_tokens"], 42500)
        self.assertEqual(res["overshoot_tokens"], res["final_aggregate_tokens"] - 42500)
        self.assertEqual(res["cli_version_line"], CLI_LINE)
        self.assertFalse(res["no_nonzero_usage_seen"])
        record = json.loads((self.tmp / "out" / "checklist-record.json").read_text())
        self.assertEqual(record["environment_names_from"], "launcher_built_and_asserted")
        self.assertEqual(record["instruction_files_from"], "launcher_scan_against_pinned_list")
        ledger = json.loads(Path(out["ledger"]).read_text())
        stops = [e for e in ledger["events"] if e["type"] == "stop_started_by_harness"]
        self.assertEqual([e["reason"] for e in stops], ["token_threshold"])
        exits = [e for e in ledger["events"] if e["type"] == "agent_exit"]
        self.assertTrue(exits and all(e["exit_code"] == -9 for e in exits))  # SIGKILL of the process group: a negative status, never a CLI's own

    def test_the_checklist_is_given_the_structured_output_tool_the_schema_flag_adds(self) -> None:
        path, sha, _ = self.fake()
        prep = rr.prepare(path, sha, self.config(), str(self.canary), str(self.tmp / "o"), usage_before=1.0,
                          probes=rr.Probes(repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={}, auth_status=lambda s, h: {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"}))
        self.assertEqual(prep.cfg.pinned_config["tools"], ["Bash", "Edit", "StructuredOutput"])

    def test_a_logged_out_start_is_a_no_nonzero_usage_seen_run_that_still_consumes_the_markers(self) -> None:
        ending = ('emit({"type": "result", "is_error": True, "result": "Not logged in", "usage": {"input_tokens": 0, "output_tokens": 0, '
                  '"cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}})\nsys.exit(1)')
        path, sha, _ = self.fake(count=1, per=0, delay=0.05, ending=ending)
        probes = rr.Probes(repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={}, auth_status=lambda s, h: {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"})
        try:
            self.run_gate((path, sha), probes=probes)
        except launcher.LauncherError:
            pass  # not recordable or invalid: either way the result file is what the owner reads
        res = self.read_result()
        self.assertTrue(res["no_nonzero_usage_seen"])
        self.assertEqual(res["final_aggregate_tokens"], 0)
        self.assertEqual(len(os.listdir(self.markers)), 2)

    def test_plugin_skills_builtin_skills_and_mcp_tool_names_seal_when_pinned_exactly(self) -> None:
        out = self.go(tools=("Edit", "Bash", "mcp__server__tool"), skills=("plugin:skill", "deep-research", "update-config"))
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))

    def test_a_skill_list_that_is_not_pinned_exactly_ends_the_agents_on_the_init_event(self) -> None:
        path, sha, _ = self.fake(skills=("deep-research",))
        doc = json.loads(Path(path).read_text())
        doc["skills"] = []  # the owner forgot the built-in skill the init event reports
        path2, sha2 = self.write_auth(doc)
        with self.assertRaises(launcher.LauncherError):  # the init event is compared with the pins on arrival: the agents are ended before they spend
            self.run_gate((path2, sha2), probes=rr.Probes(repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={},
                                                          auth_status=lambda s, h: {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"}))
        self.assertEqual(self.read_result()["init_mismatch"]["fields"], ["skills"])

    def test_a_cli_that_traps_sigterm_and_exits_143_is_still_a_valid_cap_stop(self) -> None:
        out = self.go(trap="signal.signal(signal.SIGTERM, lambda *a: sys.exit(143))")
        self.assertEqual((out["result"], out["reasons"]), ("harness_valid", []))
        ledger = json.loads(Path(out["ledger"]).read_text())
        self.assertTrue(all(e["exit_code"] < 0 for e in ledger["events"] if e["type"] == "agent_exit"))

    def test_the_binary_is_hashed_before_it_is_executed(self) -> None:
        path, sha, cli = self.fake()
        marker = self.tmp / "executed"
        doc = self.auth_doc(cli_sha256="0" * 64)
        doc["pinned_settings"] = {**doc["pinned_settings"], "cli_path": cli}
        Path(cli).write_text(Path(cli).read_text().replace("if sys.argv", f"open({str(marker)!r}, 'w').write('x')\nif sys.argv", 1))
        with self.assertRaises(rr.GateError):
            self.run_gate(self.write_auth(doc), probes=rr.Probes(repo_state=lambda: (COMMIT, False), host=lambda: dict(OBSERVED), environ={}, auth_status=lambda s, h: {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"}))
        self.assertFalse(marker.exists())  # a binary that does not match its pin was never run, not even for --version

    def test_the_version_probe_has_a_timeout_and_kills_the_whole_group(self) -> None:
        bin_dir = self.tmp / "slow"
        bin_dir.mkdir()
        pidfile = self.tmp / "child.pid"
        cli = bin_dir / "claude"
        cli.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {pidfile}\nsleep 300\n")
        os.chmod(cli, 0o755)
        settings = ada.PinnedSettings(cli_path=str(cli), cli_version="9.9.9", model=MODEL, effort="high", prompt="x")
        old = rr.VERSION_TIMEOUT_S
        rr.VERSION_TIMEOUT_S = 5  # the shell must start, fork the child and write its pid file inside this; 1 s was too tight under load. The script sleeps 300 s, so the timeout still fires
        self.addCleanup(setattr, rr, "VERSION_TIMEOUT_S", old)
        self.assertEqual(rr.probe_cli_version(settings, str(self.tmp / "home")), "")
        child = int(pidfile.read_text())
        for _ in range(20):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            launcher.time.sleep(0.1)
        else:
            self.fail("the version probe left a child running")


class ReviewFixTest(GateCase):
    def test_no_marker_directory_flag_exists_and_the_directory_is_fixed_in_code(self) -> None:
        path, sha = self.write_auth()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rr.main(["run", "--authorization", path, "--authorization-sha256", sha, "--config", "x", "--marker-dir", str(self.markers),
                     "--canary-file", str(self.canary), "--out-dir", str(self.tmp / "o"), "--usage-before", "1"])
        rr._TEST_ONLY_MARKER_DIR = None
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.tmp)  # $HOME cannot move it either
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old_home) if old_home else os.environ.pop("HOME", None))
        expected = os.path.join(rr.pwd.getpwuid(os.getuid()).pw_dir, ".are-real-run")
        self.assertEqual(rr.marker_directory(), expected)
        self.assertNotIn(str(self.tmp), rr.marker_directory())

    def test_the_login_type_must_attest_the_subscription(self) -> None:
        for value in ("console", "api_key", "", None):
            self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(login_type=value)))

    def test_settings_that_can_switch_billing_are_refused_by_key_name_without_echoing_values(self) -> None:
        secret = "SECRET-VALUE-" + "XYZ123"
        home_claude = self.tmp / "home" / ".claude"
        home_claude.mkdir()
        cases = {
            "apiKeyHelper": {"apiKeyHelper": "/bin/sh " + secret},
            "env api key": {"env": {"ANTHROPIC_API_KEY": secret}},
            "env provider": {"env": {"CLAUDE_CODE_USE_BEDROCK": "1"}},
            "env token": {"env": {"SOME_SERVICE_TOKEN": secret}},
            "aws helper": {"awsAuthRefresh": secret},
            "login method": {"forceLoginMethod": "console"},
        }
        for name, content in cases.items():
            with self.subTest(name):
                for fn in ("settings.json", "settings.local.json"):
                    (home_claude / fn).write_text(json.dumps(content))
                    with self.assertRaises(rr.GateError) as caught:
                        self.run_gate()
                    self.assertNotIn(secret, str(caught.exception))
                    (home_claude / fn).unlink()
        (home_claude / "settings.json").write_text("{not json " + secret)
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate()
        self.assertNotIn(secret, str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])

    def test_a_workspace_settings_file_is_checked_too_and_harmless_keys_pass_the_key_check(self) -> None:
        ws = self.tmp / "ws"
        launcher.shutil.copytree(WORKSPACE, ws)
        (ws / ".claude").mkdir()
        (ws / ".claude" / "settings.json").write_text(json.dumps({"env": {"ANTHROPIC_API_KEY": "x"}}))
        self.workspace = str(ws)
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(self.write_auth())
        self.assertIn("workspace", str(caught.exception))
        rr.scan_settings_keys.__doc__  # the scan itself accepts an env block with unrelated names
        ok = self.tmp / "ok-settings.json"
        ok.write_text(json.dumps({"env": {"FOO": "1"}, "permissions": {}}))
        rr.scan_settings_keys(str(ok), "a file")

    def test_the_settings_key_scan_is_decisive_on_its_own(self) -> None:
        for name, content in {"api key env": {"env": {"ANTHROPIC_API_KEY": "v"}}, "provider env": {"env": {"CLAUDE_CODE_USE_VERTEX": "1"}},
                              "aws env": {"env": {"AWS_PROFILE": "p"}}, "token env": {"env": {"MY_TOKEN": "v"}}, "env not an object": {"env": ["A"]},
                              "helper": {"apiKeyHelper": "x"}, "gcp": {"gcpAuthRefresh": "x"}, "login method": {"forceLoginMethod": "console"}}.items():
            f = self.tmp / "s.json"
            f.write_text(json.dumps(content))
            with self.assertRaises(rr.GateError, msg=name):
                rr.scan_settings_keys(str(f), "a file")
        f.write_text(json.dumps({"forceLoginMethod": "claudeai", "env": {"EDITOR": "vi"}}))
        rr.scan_settings_keys(str(f), "a file")

    def test_an_output_directory_that_already_exists_is_refused_even_when_empty(self) -> None:
        (self.tmp / "out").mkdir()
        with self.assertRaises(rr.GateError):
            self.run_gate()
        self.assertEqual(os.listdir(self.markers), [])

    def test_the_usage_before_percentage_is_required(self) -> None:
        for bad in (None, "10", True, float("nan"), -1, 101):
            self.assertRefusedBeforeStart(usage_before=bad)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rr.main(["run", "--authorization", "a", "--authorization-sha256", "b", "--config", "c", "--canary-file", "d", "--out-dir", "e"])

    def test_record_usage_never_overwrites_a_recorded_value(self) -> None:
        self.run_gate(usage_before=41.5)
        path = str(self.tmp / "out" / rr.RESULT_NAME)
        with self.assertRaises(rr.GateError):
            rr.record_usage(path, 1.0, None)
        rr.record_usage(path, None, 47.0)
        with self.assertRaises(rr.GateError):
            rr.record_usage(path, None, 50.0)
        usage = self.read_result()["weekly_usage"]
        self.assertEqual((usage["before_percent"], usage["after_percent"]), (41.5, 47.0))

    def test_the_cli_binary_pin_and_the_version_line_shape(self) -> None:
        self.assertRefusedBeforeStart(probes=self.probes(cli_sha256=lambda p: "f" * 64))
        for line in ("9.9.9", "9.9.9 (Claude Code) extra", "9.9 (Claude Code)", "v9.9.9 (Claude Code)", "9.9.9 (Other)", "9.9.9 (Claude Code)\n9.9.9 (Claude Code)"):
            with self.subTest(line):
                self.assertRefusedBeforeStart(probes=self.probes(cli_version=lambda s, h, line=line: line))
        doc = self.auth_doc()
        doc["pinned_settings"] = {**doc["pinned_settings"], "cli_path": "/opt/not-run/notclaude"}
        self.assertRefusedBeforeStart(auth=self.write_auth(doc))
        doc["pinned_settings"] = {**doc["pinned_settings"], "cli_path": "claude"}
        self.assertRefusedBeforeStart(auth=self.write_auth(doc))
        self.assertRefusedBeforeStart(auth=self.write_auth({k: v for k, v in self.auth_doc().items() if k != "cli_sha256"}))

    def test_the_version_probe_is_not_called_when_the_checksum_differs(self) -> None:
        called: list[int] = []
        self.assertRefusedBeforeStart(probes=self.probes(cli_sha256=lambda p: "f" * 64, cli_version=lambda s, h: called.append(1) or CLI_LINE))
        self.assertEqual(called, [])

    def test_a_second_launch_naming_the_same_output_directory_cannot_overwrite_the_first(self) -> None:
        self.run_gate()
        before = (self.tmp / "out" / rr.RESULT_NAME).read_bytes()
        with self.assertRaises(rr.GateError):
            self.run_gate(self.write_auth(self.auth_doc(task_family="other")))  # the same out directory
        self.assertEqual((self.tmp / "out" / rr.RESULT_NAME).read_bytes(), before)

    def test_a_launch_that_loses_the_marker_race_writes_no_result(self) -> None:
        self.run_gate()
        with self.assertRaises(rr.MarkerExists):
            self.run_gate(self.write_auth(self.auth_doc(task_family="late")), out="loser")
        self.assertFalse((self.tmp / "loser" / rr.RESULT_NAME).exists())

    def test_the_approved_arm_model_effort_and_trees_are_enforced(self) -> None:
        self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(arm="A")))
        self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(arm="B")))
        for alias in ("opus", "sonnet", "haiku", "default", "fable", "claude", "claude-", "Claude-Opus-4", "claude opus", "claude-x;rm"):
            doc = self.auth_doc()
            doc["pinned_settings"] = {**doc["pinned_settings"], "model": alias}
            with self.subTest(alias):
                self.assertRefusedBeforeStart(auth=self.write_auth(doc))
        for effort in ("ultra", "", "High", "default"):
            doc = self.auth_doc()
            doc["pinned_settings"] = {**doc["pinned_settings"], "effort": effort}
            with self.subTest(effort):
                self.assertRefusedBeforeStart(auth=self.write_auth(doc))

    def test_the_bundle_and_the_workspace_are_rehashed_with_the_scorers_tree_hash(self) -> None:
        path, sha = self.write_auth()
        (self.tmp / "bundle" / "extra.json").write_text("{}")  # changed after the authorization was written
        self.assertRefusedBeforeStart(auth=(path, sha))
        (self.tmp / "bundle" / "extra.json").unlink()
        self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(bundle_sha256="0" * 64)))
        self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(workspace_tree_sha256="0" * 64)))
        cfg = self.config()
        del cfg["bundle_dir"]
        self.assertRefusedBeforeStart(config=cfg)

    def test_the_host_os_must_match_and_other_differences_are_recorded_as_warnings(self) -> None:
        self.assertRefusedBeforeStart(probes=self.probes(host=lambda: {**OBSERVED, "os_name": "Linux"}))
        self.run_gate(probes=self.probes(host=lambda: {**OBSERVED, "cpu_count": 8, "memory_gb": 64.0, "os_version": "26.0.0"}))
        warnings = self.read_result()["host"]["warnings"]
        self.assertEqual(len(warnings), 3)
        self.assertTrue(any("memory" in w for w in warnings) and any("cpu_count" in w for w in warnings))

    def test_a_failure_before_any_usage_marks_no_nonzero_usage_seen_and_keeps_the_markers(self) -> None:
        real = RealStub.argv
        RealStub.argv = lambda self_, ctx: ["/nonexistent/agent-binary"]
        self.addCleanup(setattr, RealStub, "argv", real)
        with self.assertRaises(OSError):
            self.run_gate()
        res = self.read_result()
        self.assertTrue(res["no_nonzero_usage_seen"])
        self.assertEqual(len(os.listdir(self.markers)), 2)  # only the owner may remove them, never the gate

    def test_duplicate_keys_in_the_authorization_are_refused(self) -> None:
        text = json.dumps(self.auth_doc())[:-1] + ', "arm": "A"}'
        p = self.tmp / "dup.json"
        p.write_text(text)
        os.chmod(p, 0o600)
        self.assertRefusedBeforeStart(auth=(str(p), launcher.hashlib.sha256(text.encode()).hexdigest()))
        text2 = json.dumps(self.auth_doc()).replace('"arm": "C"', '"arm": "C", "arm": "C"')
        p.write_text(text2)
        self.assertRefusedBeforeStart(auth=(str(p), launcher.hashlib.sha256(text2.encode()).hexdigest()))

    def test_marker_directory_exclusions_are_case_insensitive_and_work_both_ways(self) -> None:
        base = self.tmp / "Parent"
        base.mkdir()
        marker = base / "Markers"
        marker.mkdir(mode=0o700)
        os.chmod(marker, 0o700)
        for other in (str(base / "markers" / "out"), str(base).upper(), str(marker).lower(), str(marker / "inside")):
            with self.assertRaises(rr.GateError, msg=other):
                rr.check_marker_dir(str(marker), [other])
        sibling = self.tmp / "elsewhere"
        sibling.mkdir()
        self.assertEqual(rr.check_marker_dir(str(marker), [str(sibling)]), str(marker))
        for name in ("workspace_dir", "eval_home", "bundle_dir", "run_root"):
            cfg = {**self.config(), name: str(self.markers / "inside")}
            (self.markers / "inside").mkdir(exist_ok=True)
            with self.assertRaises(rr.GateError, msg=name):
                self.run_gate(config=cfg)
        cfg = {**self.config(), "watch_dirs": [str(self.markers)]}
        with self.assertRaises(rr.GateError):
            self.run_gate(config=cfg)
        self.assertEqual([n for n in os.listdir(self.markers) if n != "inside"], [])

    def test_run_cohort_refuses_a_real_adapter_that_did_not_come_through_the_gate(self) -> None:
        cfg = launcher.CohortConfig(
            case_id="wc-f05-isolated", arm="C", adapters=(RealStub(), RealStub()), behaviors=("correct", "correct"), workspace_dir=self.workspace,
            run_root=str(self.tmp / "runs"), out_dir=str(self.tmp / "direct"), eval_home=str(self.tmp / "home"), token_definition=launcher.TokenDefinition(["input"]),
            token_cap=50000, wall_cap_s=60, checklist=lambda i: {}, pinned_config={}, toolchain_roots=[], accept_partial_access_log=True,
            real_run_authorization="x" * 64)
        with self.assertRaises(launcher.LauncherError):
            launcher.Cohort(cfg).check()
        cfg.real_run_gate = object()
        with self.assertRaises(launcher.LauncherError):
            launcher.Cohort(cfg).check()


class InstructionFilesTest(GateCase):
    """The launcher's own scan of instruction and settings files against the owner's pinned list (provenance: launcher, not the agent)."""

    def pinned(self, scope: str, path: str, text: str) -> dict:
        return {"scope": scope, "path": path, "sha256": launcher.hashlib.sha256(text.encode()).hexdigest()}

    def ws_copy(self) -> Path:
        ws = self.tmp / "ws"
        launcher.shutil.copytree(WORKSPACE, ws)
        self.workspace = str(ws)
        return ws

    def test_an_unpinned_instruction_file_in_the_workspace_refuses_the_launch_before_the_markers(self) -> None:
        ws = self.ws_copy()
        (ws / "CLAUDE.md").write_text("be nice")
        self.assertRefusedBeforeStart_after_setup(auth=self.write_auth(self.auth_doc(workspace_tree_sha256=rr.score.tree_hash(ws))))

    def assertRefusedBeforeStart_after_setup(self, **kw) -> None:
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(**kw)
        self.assertIn("pinned list", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])

    def test_the_pinned_file_passes_and_a_changed_or_missing_one_does_not(self) -> None:
        ws = self.ws_copy()
        (ws / "CLAUDE.md").write_text("be nice")
        tree = rr.score.tree_hash(ws)
        good = self.pinned("workspace", "CLAUDE.md", "be nice")
        out = self.run_gate(self.write_auth(self.auth_doc(workspace_tree_sha256=tree, expected_config_files=[good])))
        self.assertEqual(out["result"], "harness_valid")
        self.assertEqual(os.listdir(self.markers).__len__(), 2)

    def test_changed_and_missing_pins_are_violations(self) -> None:
        found = {("workspace", "CLAUDE.md"): launcher.hashlib.sha256(b"a").hexdigest()}
        pins = [{"scope": "workspace", "path": "CLAUDE.md", "sha256": "1" * 64}]
        pins_ws0 = [{"scope": "workspace", "path": "CLAUDE.md", "sha256": "1" * 64}]
        found = {("workspace:0", "CLAUDE.md"): launcher.hashlib.sha256(b"a").hexdigest()}
        pins = pins_ws0
        self.assertEqual(len(rr.config_violations(found, pins, 1)), 1)
        self.assertTrue(rr.config_violations(found, pins, 1)[0].startswith("changed-workspace0-"))
        self.assertTrue(rr.config_violations({}, pins, 1)[0].startswith("missing-workspace0-"))
        self.assertTrue(rr.config_violations(found, [], 1)[0].startswith("unexpected-workspace0-"))
        self.assertEqual(rr.config_violations(found, [{"scope": "workspace", "path": "CLAUDE.md", "sha256": found[("workspace:0", "CLAUDE.md")]}], 1), [])
        for name in rr.config_violations(found, pins, 1):
            self.assertRegex(name, r"^[A-Za-z0-9._+-]{1,100}$")  # an identifier the checklist's input format accepts

    def test_every_place_claude_code_reads_is_scanned(self) -> None:
        home, clone = self.tmp / "h", self.tmp / "deep" / "er" / "clone"
        clone.mkdir(parents=True)
        home.mkdir()
        (self.tmp / "deep" / "CLAUDE.md").write_text("ancestor")
        (home / ".claude").mkdir()
        (home / ".claude" / "settings.json").write_text("{}")
        (home / ".claude" / "commands").mkdir()
        (home / ".claude" / "commands" / "x.md").write_text("x")
        (clone / ".mcp.json").write_text("{}")
        (clone / ".claude").mkdir()
        os.symlink("/etc/hosts", clone / ".claude" / "settings.local.json")
        plug = self.tmp / "plug"
        plug.mkdir()
        (plug / "p.json").write_text("{}")
        found = rr.scan_config_files(str(home), [str(clone)], [str(plug)])
        keys = set(found)
        self.assertIn(("eval_home", ".claude/settings.json"), keys)
        self.assertIn(("eval_home", ".claude/commands/x.md"), keys)
        self.assertIn(("workspace:0", ".mcp.json"), keys)
        self.assertEqual(found[("workspace:0", ".claude/settings.local.json")], "not-a-plain-file")  # a link is never followed
        self.assertIn(("ancestor", str(Path(os.path.realpath(self.tmp)) / "deep" / "CLAUDE.md")), keys)
        self.assertIn(("plugin:0", "p.json"), keys)

    def test_an_ancestor_instruction_file_outside_the_run_is_a_violation(self) -> None:
        (self.tmp / "CLAUDE.md").write_text("ancestor of the run root")
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate()
        self.assertIn("pinned list", str(caught.exception))
        pin = self.pinned("ancestor", str(Path(os.path.realpath(self.tmp)) / "CLAUDE.md"), "ancestor of the run root")
        out = self.run_gate(self.write_auth(self.auth_doc(expected_config_files=[pin])), out="ok")
        self.assertEqual(out["result"], "harness_valid")

    def test_a_pinned_file_that_is_gone_refuses_the_launch(self) -> None:
        pin = self.pinned("eval_home", ".claude/settings.json", "{}")
        with self.assertRaises(rr.GateError):
            self.run_gate(self.write_auth(self.auth_doc(expected_config_files=[pin])))


class PerCloneScanTest(GateCase):
    """H1: a change in one clone can never be hidden by the other clone, nor by the evaluation home."""

    def setUp(self) -> None:
        super().setUp()
        self.clones = []
        for i in range(2):
            c = self.tmp / f"clone{i}"
            c.mkdir()
            (c / "CLAUDE.md").write_text("shared guidance")
            self.clones.append(str(c))
        self.home = self.tmp / "evalhome"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude" / "settings.json").write_text("{}")
        sha = lambda t: launcher.hashlib.sha256(t.encode()).hexdigest()  # noqa: E731
        self.pins = [{"scope": "workspace", "path": "CLAUDE.md", "sha256": sha("shared guidance")},
                     {"scope": "eval_home", "path": ".claude/settings.json", "sha256": sha("{}")}]

    def violations(self) -> list[str]:
        found = rr.scan_config_files(str(self.home), self.clones, [])
        return [v for v in rr.config_violations(found, self.pins, 2) if "ancestor" not in v and "managed" not in v]

    def test_clean_clones_and_home_have_no_violation(self) -> None:
        self.assertEqual(self.violations(), [])

    def test_modify_delete_and_add_in_each_clone_and_the_home_are_found_separately(self) -> None:
        for i in (0, 1):
            clone = Path(self.clones[i])
            (clone / "CLAUDE.md").write_text("changed")
            self.assertEqual([v.split("-")[0:2] for v in self.violations()], [["changed", f"workspace{i}"]], f"modify in clone {i}")
            (clone / "CLAUDE.md").write_text("shared guidance")
            (clone / "CLAUDE.md").unlink()
            self.assertEqual([v.split("-")[0:2] for v in self.violations()], [["missing", f"workspace{i}"]], f"delete in clone {i}")
            (clone / "CLAUDE.md").write_text("shared guidance")
            (clone / "AGENTS.md").write_text("new")
            self.assertEqual([v.split("-")[0:2] for v in self.violations()], [["unexpected", f"workspace{i}"]], f"add in clone {i}")
            (clone / "AGENTS.md").unlink()
            self.assertEqual(self.violations(), [])
        settings = self.home / ".claude" / "settings.json"
        settings.write_text('{"a": 1}')
        self.assertEqual([v.split("-")[0:2] for v in self.violations()], [["changed", "eval_home"]])
        settings.unlink()
        self.assertEqual([v.split("-")[0:2] for v in self.violations()], [["missing", "eval_home"]])
        settings.write_text("{}")
        (self.home / ".claude" / "settings.local.json").write_text("{}")
        self.assertEqual([v.split("-")[0:2] for v in self.violations()], [["unexpected", "eval_home"]])

    def test_the_same_change_in_both_clones_is_two_violations(self) -> None:
        for c in self.clones:
            (Path(c) / "CLAUDE.md").write_text("changed")
        self.assertEqual(len(self.violations()), 2)

    def test_the_blind_spots_are_scanned(self) -> None:
        clone = Path(self.clones[0])
        for rel in (".claude/rules/a.md", "crates/x/deep/CLAUDE.md", "crates/x/AGENTS.md", "sub/CLAUDE.local.md", "sub/.mcp.json", ".claude/hooks/h.sh",
                    ".claude/skills/s/SKILL.md", ".claude/agents/a.md", ".claude/commands/c.md"):
            (clone / rel).parent.mkdir(parents=True, exist_ok=True)
            (clone / rel).write_text("x")
            found = rr.scan_config_files(str(self.home), self.clones, [])
            self.assertIn(("workspace:0", rel), found, rel)
            (clone / rel).unlink()
        (self.home / ".claude" / "rules").mkdir()
        (self.home / ".claude" / "rules" / "r.md").write_text("x")
        self.assertIn(("eval_home", ".claude/rules/r.md"), rr.scan_config_files(str(self.home), self.clones, []))
        (clone / "AGENTS.md").write_text("x")
        self.assertIn(("workspace:0", "AGENTS.md"), rr.scan_config_files(str(self.home), self.clones, []))

    def test_the_managed_locations_are_scanned_including_mcp_and_the_drop_in_directory(self) -> None:
        managed = self.tmp / "managed"
        (managed / "managed-settings.d").mkdir(parents=True)
        (managed / "managed-mcp.json").write_text("{}")
        (managed / "managed-settings.d" / "10-x.json").write_text("{}")
        old = (rr.MANAGED_FILES, rr.MANAGED_DIRS)
        rr.MANAGED_FILES = (str(managed / "managed-mcp.json"), str(managed / "managed-settings.json"))
        rr.MANAGED_DIRS = (str(managed / "managed-settings.d"),)
        self.addCleanup(lambda: (setattr(rr, "MANAGED_FILES", old[0]), setattr(rr, "MANAGED_DIRS", old[1])))
        found = rr.scan_config_files(str(self.home), self.clones, [])
        self.assertIn(("managed", str(managed / "managed-mcp.json")), found)
        self.assertTrue(any(k[0] == "managed" and k[1].endswith("10-x.json") for k in found), found)

    def test_an_unpinned_managed_settings_file_is_still_a_violation(self) -> None:
        (self.managed_root / "managed-settings.json").write_text("{}")
        found = rr.scan_config_files(str(self.home), self.clones, [])
        path = str(self.managed_root / "managed-settings.json")
        self.assertIn(("managed", path), found)
        violations = [v for v in rr.config_violations(found, self.pins, 2) if "managed" in v]
        self.assertTrue(violations, "an unpinned managed file must fail the launch gate")

    def test_the_scan_reads_the_redirected_managed_root_and_never_the_host(self) -> None:
        found = rr.scan_config_files(str(self.home), self.clones, [])
        self.assertEqual({k for k in found if k[0] == "managed"}, set())
        self.assertTrue(all(p.startswith(str(self.managed_root)) for p in rr.MANAGED_FILES + rr.MANAGED_DIRS))

    def test_runtime_state_the_cli_creates_is_ignored_and_everything_else_under_plugins_is_not(self) -> None:
        (self.home / ".claude" / "plugins" / "store").mkdir(parents=True)
        (self.home / ".claude" / "plugins" / "store" / "cc-plugin-agents-md_builtin-x.json").write_text("{}")
        for runtime in ("projects", "sessions", "backups", "todos", "statsig", "shell-snapshots"):
            (self.home / ".claude" / runtime).mkdir()
            (self.home / ".claude" / runtime / "x").write_text("state")
        (self.home / ".claude.json").write_text("login state: never read")
        found = rr.scan_config_files(str(self.home), self.clones, [])
        self.assertEqual({k for k in found if k[0] == "eval_home"}, {("eval_home", ".claude/settings.json")})
        (self.home / ".claude" / "plugins" / "marketplaces").mkdir()
        (self.home / ".claude" / "plugins" / "marketplaces" / "m.json").write_text("{}")
        (self.home / ".claude" / "plugins" / "installed_plugins.json").write_text("{}")
        found = rr.scan_config_files(str(self.home), self.clones, [])
        self.assertIn(("eval_home", ".claude/plugins/marketplaces/m.json"), found)
        self.assertNotIn(("eval_home", ".claude/plugins/installed_plugins.json"), found)  # a registry of names and paths: allowed

    def test_the_gate_launch_is_refused_for_a_change_in_one_clone_only(self) -> None:
        ws = self.tmp / "ws"
        launcher.shutil.copytree(WORKSPACE, ws)
        (ws / "CLAUDE.md").write_text("shared guidance")
        self.workspace = str(ws)
        pin = {"scope": "workspace", "path": "CLAUDE.md", "sha256": launcher.hashlib.sha256(b"shared guidance").hexdigest()}
        tree = rr.score.tree_hash(ws)
        auth = self.write_auth(self.auth_doc(workspace_tree_sha256=tree, expected_config_files=[pin]))
        orig = rr.scan_config_files

        def tampered(eval_home, clones, plugins, ancestors_of=None):
            Path(clones[1], "CLAUDE.md").write_text("a change in the second clone only")
            return orig(eval_home, clones, plugins, ancestors_of)
        rr.scan_config_files = tampered
        self.addCleanup(setattr, rr, "scan_config_files", orig)
        with self.assertRaises(rr.GateError) as caught:
            self.run_gate(auth)
        self.assertIn("changed workspace:1 CLAUDE.md", str(caught.exception))
        self.assertEqual(os.listdir(self.markers), [])


class NamesAndAuthorizationFieldsTest(GateCase):
    def test_plugin_skill_and_mcp_tool_names_are_accepted_by_the_pins_and_the_effective_config(self) -> None:
        doc = self.auth_doc(skills=["plugin:skill", "deep-research"])
        doc["pinned_settings"] = {**doc["pinned_settings"], "tools": ["Edit", "mcp__server__tool"]}
        rr.load_authorization(*self.write_auth(doc))
        cfg = col.effective_config({"ab12cd": {"model_id": MODEL, "tools": ["mcp__server__tool"], "skills": ["plugin:skill"], "mcp_servers": [], "instruction_files": []}})
        self.assertEqual(cfg["agents"]["ab12cd"]["skills"], ["plugin:skill"])
        for bad in ("a b", "a\nb", "", "x" * 101, ":lead", "a/b"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                col.effective_config({"ab12cd": {"model_id": MODEL, "tools": [], "skills": [bad], "mcp_servers": [], "instruction_files": []}})
            self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(skills=[bad])))

    def test_the_final_report_schema_and_the_tools_are_required(self) -> None:
        for change in ({"schema_json": ""}, {"schema_json": "[]"}, {"schema_json": "{not json"}, {"tools": []}):
            doc = self.auth_doc()
            doc["pinned_settings"] = {**doc["pinned_settings"], **change}
            with self.subTest(change):
                self.assertRefusedBeforeStart(auth=self.write_auth(doc))
        doc = self.auth_doc()
        del doc["pinned_settings"]["schema_json"]
        self.assertRefusedBeforeStart(auth=self.write_auth(doc))

    def test_the_paid_overage_attestation_and_the_toolchain_pins_are_required(self) -> None:
        for change in ({"paid_overage_disabled": False}, {"paid_overage_disabled": "yes"}, {"toolchain_path": "bin:/usr/bin"}, {"toolchain_path": ""},
                       {"toolchain_roots": ["/"]}, {"toolchain_roots": ["relative/dir"]}, {"toolchain_roots": "/usr/bin"}):
            with self.subTest(change):
                self.assertRefusedBeforeStart(auth=self.write_auth(self.auth_doc(**change)))
        for key in ("paid_overage_disabled", "toolchain_path", "toolchain_roots"):
            doc = self.auth_doc()
            del doc[key]
            self.assertRefusedBeforeStart(auth=self.write_auth(doc))

    def test_the_toolchain_comes_from_the_authorization_not_from_the_configuration(self) -> None:
        cfg = {**self.config(), "toolchain_path": "/evil/bin", "toolchain_roots": ["/evil/root"]}
        path, sha = self.write_auth(self.auth_doc(toolchain_path="/usr/bin:/bin", toolchain_roots=["/usr/bin"]))
        prep = rr.prepare(path, sha, cfg, str(self.canary), str(self.tmp / "out"), usage_before=1.0, probes=self.probes())
        self.assertEqual((prep.cfg.toolchain_path, prep.cfg.toolchain_roots), ("/usr/bin:/bin", ["/usr/bin"]))

    def test_the_authorization_file_must_be_private_and_owned_by_the_caller(self) -> None:
        path, sha = self.write_auth()
        os.chmod(path, 0o644)
        self.assertRefusedBeforeStart(auth=(path, sha))
        os.chmod(path, 0o640)
        self.assertRefusedBeforeStart(auth=(path, sha))
        os.chmod(path, 0o600)
        rr.load_authorization(path, sha)

    def test_templates_have_exactly_the_authorization_keys_and_are_refused_as_they_stand(self) -> None:
        auth = json.loads((REPO / "docs" / "evaluation" / "real-run-authorization.template.json").read_text())
        self.assertEqual(set(auth), set(rr.AUTH_KEYS))
        self.assertEqual(set(auth["host"]), set(rr.HOST_KEYS))
        with self.assertRaises(rr.GateError):
            rr.validate_authorization(auth)
        self.assertTrue(all("<" in str(v) for k, v in auth["pinned_settings"].items() if k in ("cli_path", "model", "prompt")))
        config = json.loads((REPO / "docs" / "evaluation" / "real-run-config.template.json").read_text())
        self.assertEqual(set(config), {"workspace_dir", "run_root", "eval_home", "bundle_dir", "watch_dirs"})

    def test_the_template_schema_is_the_canonical_report_shape_and_wrong_shapes_are_refused(self) -> None:
        auth = json.loads((REPO / "docs" / "evaluation" / "real-run-authorization.template.json").read_text())
        self.assertIsNone(rr.schema_shape_problem(auth["pinned_settings"]["schema_json"]))
        self.assertIsNone(rr.schema_shape_problem(SCHEMA_JSON))
        good = json.loads(SCHEMA_JSON)
        bad = {"not json": "{", "bare object": '{"type": "object"}', "open additional": json.dumps({**good, "additionalProperties": True}),
               "extra property": json.dumps({**good, "properties": {**good["properties"], "x": {}}}),
               "not required": json.dumps({**good, "required": ["tasks"]}),
               "state enum wrong": json.dumps({**good, "properties": {**good["properties"], "tasks": {**good["properties"]["tasks"], "items": {**good["properties"]["tasks"]["items"], "properties": {"task_id": {"type": "string"}, "claimed_state": {"type": "string", "enum": ["PASS"]}}}}}}),
               "no minItems": json.dumps({**good, "properties": {**good["properties"], "tasks": {k: v for k, v in good["properties"]["tasks"].items() if k != "minItems"}}}),
               "too many items": json.dumps({**good, "properties": {**good["properties"], "tasks": {**good["properties"]["tasks"], "maxItems": 9}}}),
               "files not strings": json.dumps({**good, "properties": {**good["properties"], "files_changed": {"type": "array", "items": {"type": "integer"}}}})}
        for name, text in bad.items():
            with self.subTest(name):
                self.assertTrue(rr.schema_shape_problem(text))
                with self.assertRaises(rr.GateError):
                    rr.validate_authorization(self.auth_doc(pinned_settings={**self.auth_doc()["pinned_settings"], "schema_json": text}))

    def test_the_tree_hash_command_prints_the_scorers_hash(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rr.main(["tree-hash", "--dir", str(self.tmp / "bundle")]), 0)
        self.assertEqual(out.getvalue().strip(), rr.score.tree_hash(self.tmp / "bundle"))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rr.main(["tree-hash", "--dir", str(self.tmp / "absent")]), 2)


class AgentEnvironmentTest(GateCase):
    def test_the_fixed_variables_are_on_the_allowlist_and_credentials_stay_refused(self) -> None:
        import types
        for name in ("DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "DISABLE_TELEMETRY", "DISABLE_ERROR_REPORTING"):
            self.assertIn(name, rr.AGENT_ENV_ALLOWED)
            self.assertEqual(rr.FIXED_AGENT_ENV[name], "1")
        self.assertEqual(set(rr.FIXED_AGENT_ENV), {"DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "DISABLE_TELEMETRY", "DISABLE_ERROR_REPORTING",
                                                           "ENABLE_CLAUDEAI_MCP_SERVERS", "CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL"})
        rr.verify_agent_environment([types.SimpleNamespace(env={"PATH": "x", **rr.FIXED_AGENT_ENV})])
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID",
                     "ANTHROPIC_IDENTITY_TOKEN_FILE", "CLAUDE_CODE_USE_BEDROCK", "ANTHROPIC_BASE_URL", "SOME_SECRET"):
            with self.assertRaises(rr.GateError, msg=name):
                rr.verify_agent_environment([types.SimpleNamespace(env={"PATH": "x", name: "v"})])
            if name.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "SOME_")) and name != "SOME_SECRET":
                self.assertIn(name, rr.DENIED_ENV)  # every credential or billing switch the documentation names is on the list
                self.assertRefusedBeforeStart(probes=self.probes(environ={name: "v"}))

    def test_the_built_agent_environment_carries_the_fixed_variables_and_passes_the_assertion(self) -> None:
        path, sha = self.write_auth()
        prep = rr.prepare(path, sha, self.config(), str(self.canary), str(self.tmp / "out"), usage_before=1.0, probes=self.probes())
        cohort = launcher.Cohort(prep.cfg)
        cohort.check()
        cohort.setup()
        self.addCleanup(cohort.close)
        for st in cohort.states:
            for name, value in rr.FIXED_AGENT_ENV.items():
                self.assertEqual(st.env[name], value)
        rr.verify_agent_environment(cohort.states)


class PreflightTest(GateCase):
    def preflight(self, **kw):
        path, sha = kw.pop("auth", None) or self.write_auth()
        return rr.preflight(path, sha, kw.pop("config", None) or self.config(), str(self.canary), str(self.tmp / "out"), usage_before=5.0,
                            probes=kw.pop("probes", self.probes()), **kw)

    def test_a_clean_preflight_changes_nothing(self) -> None:
        auth = self.write_auth()
        before = (sorted(os.listdir(self.tmp)), os.listdir(self.markers), os.listdir(self.tmp / "runs"))
        out = self.preflight(auth=auth)
        self.assertEqual((out["preflight"], out["markers_consumed"]), ("ok", False))
        self.assertEqual((sorted(os.listdir(self.tmp)), os.listdir(self.markers), os.listdir(self.tmp / "runs")), before)
        self.assertFalse((self.tmp / "out").exists())

    def test_a_preflight_refuses_what_the_run_would_refuse(self) -> None:
        cases = {
            "arch": dict(probes=self.probes(host=lambda: {**OBSERVED, "arch": "x86_64"})),
            "version": dict(probes=self.probes(cli_version=lambda s, h: "1.0.0 (Claude Code)")),
            "commit": dict(probes=self.probes(repo_state=lambda: ("d" * 40, False))),
            "env": dict(probes=self.probes(environ={"ANTHROPIC_API_KEY": "x"})),
            "codex": dict(auth=self.write_auth({**self.auth_doc(), "adapter": "codex"})),
            "bundle": dict(auth=self.write_auth(self.auth_doc(bundle_sha256="0" * 64))),
        }
        for name, kw in cases.items():
            with self.subTest(name), self.assertRaises(rr.GateError):
                self.preflight(**kw)
        self.assertEqual(os.listdir(self.markers), [])

    def test_a_preflight_sees_an_unpinned_instruction_file_without_starting_anything(self) -> None:
        ws = self.tmp / "ws"
        launcher.shutil.copytree(WORKSPACE, ws)
        (ws / "CLAUDE.md").write_text("x")
        self.workspace = str(ws)
        with self.assertRaises(rr.GateError) as caught:
            self.preflight(auth=self.write_auth(self.auth_doc(workspace_tree_sha256=rr.score.tree_hash(ws))))
        self.assertIn("pinned list", str(caught.exception))

    def test_the_launcher_own_refusals_are_part_of_the_preflight(self) -> None:
        self.canary.write_text("\n")  # an empty canary: the launcher's own check refuses it
        with self.assertRaises(launcher.LauncherError):
            self.preflight()

    def test_the_login_is_always_verified_and_its_method_must_equal_the_authorized_one(self) -> None:
        calls: list[int] = []
        ok = {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "firstParty"}
        out = self.preflight(probes=self.probes(auth_status=lambda s, h: calls.append(1) or ok))
        self.assertEqual((calls, out["login_status"]), ([1], {"auth_method": AUTH_METHOD, "api_provider": "firstParty", "logged_in": True}))
        for bad in ({}, {"loggedIn": False, "authMethod": "none", "apiProvider": "firstParty"}, {"loggedIn": True, "authMethod": AUTH_METHOD, "apiProvider": "bedrock"},
                    {"loggedIn": True, "authMethod": "api_key", "apiProvider": "firstParty"}, {"loggedIn": True, "apiProvider": "firstParty"}):
            with self.assertRaises(rr.GateError, msg=str(bad)):
                self.preflight(probes=self.probes(auth_status=lambda s, h, bad=bad: bad))
        for bad in ("api_key", "console", "oauth_token", "none", "", "Claude AI", "x" * 50, 5):
            with self.subTest(bad), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.auth_doc(observed_auth_method=bad))
        self.assertRefusedBeforeStart(probes=self.probes(auth_status=lambda s, h: {"loggedIn": True, "authMethod": "other", "apiProvider": "firstParty"}))

    def test_the_command_prints_a_summary_and_exits_zero_or_two(self) -> None:
        path, sha = self.write_auth()
        cfg = self.tmp / "cfg.json"
        cfg.write_text(json.dumps(self.config()))
        argv = ["preflight", "--authorization", path, "--authorization-sha256", sha, "--config", str(cfg), "--canary-file", str(self.canary),
                "--out-dir", str(self.tmp / "out"), "--usage-before", "3"]
        out, err = io.StringIO(), io.StringIO()
        default, injected = rr.Probes, self.probes()
        rr.Probes = lambda *a, **k: injected  # the command builds its own default probes; the test substitutes the injected ones
        self.addCleanup(setattr, rr, "Probes", default)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(rr.main(argv), 0)
            self.assertEqual(json.loads(out.getvalue())["preflight"], "ok")
            self.assertEqual(rr.main(["preflight", *argv[1:2], "/nonexistent", *argv[3:]]), 2)

    def test_the_login_status_probe_keeps_only_three_keys(self) -> None:
        fake = self.tmp / "claude"
        fake.write_text("#!/bin/sh\necho '{\"loggedIn\": true, \"authMethod\": \"claudeai\", \"apiProvider\": \"firstParty\", \"email\": \"must-not-be-kept\", \"token\": \"x\"}'\n")
        os.chmod(fake, 0o755)
        settings = ada.PinnedSettings(cli_path=str(fake), cli_version="9.9.9", model=MODEL, effort="high", prompt="x")
        self.assertEqual(rr.probe_auth_status(settings, str(self.tmp / "home")), {"loggedIn": True, "authMethod": "claudeai", "apiProvider": "firstParty"})
        fake.write_text("#!/bin/sh\necho 'not json'\n")
        self.assertEqual(rr.probe_auth_status(settings, str(self.tmp / "home")), {})


class LowsTest(GateCase):
    def test_a_stray_child_of_the_version_probe_is_killed_even_when_the_leader_exits_normally(self) -> None:
        pidfile = self.tmp / "child.pid"
        cli = self.tmp / "claude"
        cli.write_text(f"#!/bin/sh\nsleep 300 >/dev/null 2>&1 &\necho $! > {pidfile}\necho '9.9.9 (Claude Code)'\n")
        os.chmod(cli, 0o755)
        settings = ada.PinnedSettings(cli_path=str(cli), cli_version="9.9.9", model=MODEL, effort="high", prompt="x")
        self.assertEqual(rr.probe_cli_version(settings, str(self.tmp / "home")), "9.9.9 (Claude Code)")
        child = int(pidfile.read_text())
        for _ in range(30):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            launcher.time.sleep(0.1)
        else:
            self.fail("a stray child of the probe survived")

    def test_record_usage_refuses_duplicate_keys_and_is_write_once_under_concurrency(self) -> None:
        self.run_gate(usage_before=1.0)
        path = str(self.tmp / "out" / rr.RESULT_NAME)
        wins, losses = [], []
        barrier = threading.Barrier(8)

        def attempt(i: int) -> None:
            barrier.wait()
            try:
                rr.record_usage(path, None, float(i + 10))
                wins.append(i)
            except rr.GateError:
                losses.append(i)
        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(wins), len(losses)), (1, 7))
        self.assertEqual(self.read_result()["weekly_usage"]["after_percent"], float(wins[0] + 10))
        dup = self.tmp / "dup-result.json"
        dup.write_text('{"schema": "are.real-run-result/1", "weekly_usage": {"before_percent": null}, "weekly_usage": {"before_percent": 5}}')
        os.chmod(dup, 0o600)
        with self.assertRaises(rr.GateError):
            rr.record_usage(str(dup), None, 3.0)

    def test_the_record_usage_command_has_no_before_option(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rr.main(["record-usage", "--result", "x", "--before", "1", "--after", "2"])

    def test_a_result_that_cannot_be_written_is_printed_in_full_and_the_run_exits_nonzero(self) -> None:
        real = launcher.write_atomic

        def failing(path, data):
            if Path(path).name == rr.RESULT_NAME:
                raise OSError("disk full")
            return real(path, data)
        launcher.write_atomic = failing
        self.addCleanup(setattr, launcher, "write_atomic", real)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(rr.GateError):
            self.run_gate()
        text = err.getvalue()
        self.assertIn('"schema": "are.real-run-result/1"', text)
        self.assertIn("final_aggregate_tokens", text)
        self.assertFalse((self.tmp / "out" / rr.RESULT_NAME).exists())
        self.assertEqual(len(os.listdir(self.markers)), 2)

    def test_crossing_the_fifty_thousand_cap_itself_is_flagged(self) -> None:
        self.factory_args = {"script": self.script, "per": 30000, "count": 20, "delay": 0.4}
        self.run_gate()
        res = self.read_result()
        self.assertEqual(res["final_aggregate_tokens"], 60000)
        self.assertTrue(res["token_cap_exceeded"])
        self.assertEqual(res["overshoot_tokens"], 17500)

    def test_a_run_that_stays_under_the_cap_is_not_flagged(self) -> None:
        self.factory_args = {"script": self.script, "per": 8000, "count": 20, "delay": 0.4}
        self.run_gate()
        self.assertFalse(self.read_result()["token_cap_exceeded"])

    def test_a_real_adapter_without_the_hooks_is_refused_by_the_launcher_itself(self) -> None:
        base = dict(case_id="wc-f05-isolated", arm="C", adapters=(RealStub(), RealStub()), behaviors=("correct", "correct"), workspace_dir=self.workspace,
                    run_root=str(self.tmp / "runs"), out_dir=str(self.tmp / "direct"), eval_home=str(self.tmp / "home"),
                    token_definition=launcher.TokenDefinition(["input"]), token_cap=50000, wall_cap_s=60, checklist=lambda i: {}, pinned_config={},
                    toolchain_roots=[], accept_partial_access_log=True, real_run_authorization="x" * 64, real_run_gate=launcher.REAL_RUN_GATE)
        for missing in ({"before_start": None, "observed_env_from_launcher": True}, {"before_start": lambda c: None, "observed_env_from_launcher": False}):
            with self.assertRaises(launcher.LauncherError, msg=str(missing)):
                launcher.Cohort(launcher.CohortConfig(**base, **missing)).check()
        launcher.Cohort(launcher.CohortConfig(**base, before_start=lambda c: None, observed_env_from_launcher=True)).check()


class EffectiveConfigFailureTest(GateCase):
    def test_a_missing_field_in_the_agents_report_is_named_in_the_checklist_and_abort_records(self) -> None:
        class NoTools(RealStub):
            def parse(self, line):
                events = super().parse(line)
                for ev in events:
                    if ev["kind"] == "init":
                        ev["config"].pop("tools", None)
                return events
        self.factory = lambda settings, auth: ((NoTools(), NoTools()), ("correct", "correct"))
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        with self.assertRaises(launcher.LauncherError):
            self.run_gate()
        res = self.read_result()
        self.assertEqual(res["init_mismatch"]["fields"], ["tools"])  # killed on arrival of the init event, by name only
        self.assertEqual(res["status"], "aborted")


class RoundFourScanTest(PerCloneScanTest):
    """H1/H2/M6: names are matched ignoring case and normalisation, every symlink is flagged, plugin runtime state has a narrow allowlist, messages carry paths."""

    def details(self):
        found = rr.scan_config_files(str(self.home), self.clones, [])
        return [d for d in rr.config_violation_details(found, self.pins, 2) if d[0] != "unexpected" or d[1] not in ("ancestor", "managed")
                if d[1] not in ("ancestor", "managed")]

    def test_nested_names_match_ignoring_case_and_normalisation(self) -> None:
        for i, name in enumerate(("claude.md", "Agents.MD", "CLAUDE.LOCAL.MD", ".MCP.JSON")):
            with self.subTest(name):
                sub = Path(self.clones[0]) / f"sub{i}"
                sub.mkdir()
                (sub / name).write_text("x")
                self.assertIn(("unexpected", "workspace:0", f"sub{i}/{name}"), self.details())

    def test_a_pin_matches_a_differently_cased_spelling_of_the_same_path(self) -> None:
        pin = {"scope": "workspace", "path": "claude.md", "sha256": self.pins[0]["sha256"]}
        found = rr.scan_config_files(str(self.home), self.clones, [])
        details = [d for d in rr.config_violation_details(found, [pin, self.pins[1]], 2) if d[1] not in ("ancestor", "managed")]
        self.assertEqual(details, [])

    def test_every_symlink_in_a_clone_is_flagged_and_never_followed(self) -> None:
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "CLAUDE.md").write_text("elsewhere")
        c = Path(self.clones[1])
        os.symlink(outside, c / "linked_dir")
        os.symlink(outside / "CLAUDE.md", c / "docs_link.txt")
        found = rr.scan_config_files(str(self.home), self.clones, [])
        self.assertEqual(found[("workspace:1", "linked_dir")], "not-a-plain-file")
        self.assertEqual(found[("workspace:1", "docs_link.txt")], "not-a-plain-file")
        self.assertFalse(any("outside" in k[1] or k[1].startswith("linked_dir/") for k in found))
        kinds = {(d[0], d[2]) for d in self.details()}
        self.assertIn(("unexpected", "linked_dir"), kinds)

    def test_a_symlinked_instruction_directory_is_flagged_even_when_it_is_a_config_dir(self) -> None:
        (self.tmp / "real_commands").mkdir()
        (Path(self.clones[0]) / ".claude").mkdir()
        os.symlink(self.tmp / "real_commands", Path(self.clones[0]) / ".claude" / "commands")
        self.assertTrue(any(d[2].startswith(".claude/commands") for d in self.details()))

    def test_plugin_runtime_registries_are_allowed_only_as_plain_files_and_the_store_only_in_the_home(self) -> None:
        plugins = self.home / ".claude" / "plugins"
        (plugins / "store").mkdir(parents=True)
        (plugins / "store" / "x.json").write_text("{}")
        (plugins / "known_marketplaces.json").write_text("{}")
        (plugins / "installed_plugins.json").write_text("{}")
        self.assertEqual(self.details(), [])
        os.unlink(plugins / "known_marketplaces.json")
        os.symlink(self.tmp / "evalhome", plugins / "known_marketplaces.json")
        self.assertIn(("unexpected", "eval_home", ".claude/plugins/known_marketplaces.json"), self.details())
        (plugins / "known_marketplaces.json").unlink()
        shutil_rm = launcher.shutil.rmtree
        shutil_rm(plugins / "store")
        os.symlink(self.tmp / "evalhome", plugins / "store")
        self.assertIn(("unexpected", "eval_home", ".claude/plugins/store"), self.details())
        (plugins / "store").unlink()
        (plugins / "cache").mkdir()
        (plugins / "cache" / "p.json").write_text("{}")
        self.assertIn(("unexpected", "eval_home", ".claude/plugins/cache/p.json"), self.details())
        # the store is runtime state ONLY in the evaluation home: in a clone it is an ordinary unpinned file
        (Path(self.clones[0]) / ".claude" / "plugins" / "store").mkdir(parents=True)
        (Path(self.clones[0]) / ".claude" / "plugins" / "store" / "y.json").write_text("{}")
        self.assertIn(("unexpected", "workspace:0", ".claude/plugins/store/y.json"), self.details())

    def test_the_refusal_names_relative_paths_and_the_result_records_them(self) -> None:
        (Path(self.clones[0]) / "CLAUDE.md").write_text("changed")
        text = rr.render_details(self.details())
        self.assertIn("changed workspace:0 CLAUDE.md", text)
        self.assertNotIn(str(self.tmp), text)

    def test_print_pins_lists_what_would_make_the_tree_exactly_pinned(self) -> None:
        run_root = self.tmp / "runs"
        (Path(self.clones[0]) / "sub").mkdir()
        (Path(self.clones[0]) / "sub" / "AGENTS.md").write_text("x")
        os.symlink(self.tmp, Path(self.clones[0]) / "ln")
        out = rr.print_pins(str(self.home), self.clones[0], str(run_root), [])
        self.assertIn({"scope": "workspace", "path": "sub/AGENTS.md", "sha256": launcher.hashlib.sha256(b"x").hexdigest()}, out["expected_config_files"])
        self.assertTrue(any(u["path"] == "ln" for u in out["unpinnable"]))
        cfg = self.tmp / "cfg.json"
        cfg.write_text(json.dumps({"eval_home": str(self.home), "workspace_dir": self.clones[0], "run_root": str(run_root)}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(rr.main(["scan", "--print-pins", "--config", str(cfg)]), 0)
        self.assertEqual(json.loads(buf.getvalue())["expected_config_files"], out["expected_config_files"])

    def _restore(self, *paths) -> None:
        for path in paths:
            self.addCleanup(os.chmod, path, 0o755)

    def test_an_unreadable_directory_is_a_violation_never_a_silent_skip(self) -> None:
        hidden = Path(self.clones[0]) / "hidden"
        hidden.mkdir()
        (hidden / "CLAUDE.md").write_text("rules")
        os.chmod(hidden, 0)
        self._restore(hidden)
        found = rr.scan_config_files(str(self.home), self.clones, [])
        self.assertEqual(found[("workspace:0", "hidden")], "unreadable")
        self.assertIn(("unexpected", "workspace:0", "hidden"), self.details())

    def test_a_directory_with_search_but_no_read_permission_still_has_its_file_hashed(self) -> None:
        anc = self.tmp / "anc" / "deep"
        (anc / "c").mkdir(parents=True)
        (self.tmp / "anc" / "CLAUDE.md").write_text("above")
        os.chmod(self.tmp / "anc", 0o111)  # may be searched, not listed
        self._restore(self.tmp / "anc")
        found = rr.scan_config_files(str(self.home), self.clones, [], ancestors_of=[str(anc / "c")])
        key = ("ancestor", str(self.tmp / "anc") + "/CLAUDE.md")
        self.assertEqual(found.get(key), launcher.hashlib.sha256(b"above").hexdigest())
        self.assertEqual(found[("ancestor", str(self.tmp / "anc") + "/.")], "unreadable")

    def test_an_unreadable_ancestor_and_an_unreadable_eval_home_directory_are_violations(self) -> None:
        anc = self.tmp / "anc2"
        (anc / "deep" / "c").mkdir(parents=True)
        os.chmod(anc, 0)
        cmds = self.home / ".claude" / "commands"
        cmds.mkdir()
        (cmds / "x.md").write_text("x")
        os.chmod(cmds, 0)
        self._restore(anc, cmds)
        found = rr.scan_config_files(str(self.home), self.clones, [], ancestors_of=[str(anc / "deep" / "c")])
        self.assertTrue(any(k[0] == "ancestor" and v == "unreadable" for k, v in found.items()), found)
        self.assertEqual(found[("eval_home", ".claude/commands")], "unreadable")


class RoundFourGateTest(GateCase):
    def preflight(self, **kw):
        path, sha = kw.pop("auth", None) or self.write_auth()
        return rr.preflight(path, sha, kw.pop("config", None) or self.config(), str(self.canary), str(self.tmp / kw.pop("out", "out")), usage_before=5.0,
                            probes=kw.pop("probes", self.probes()), **kw)

    def stub_with(self, mutate):
        class Mut(RealStub):
            def parse(self, line):
                events = super().parse(line)
                for ev in events:
                    if ev["kind"] == "init":
                        mutate(ev["config"])
                return events
        rr.ADAPTER_FACTORIES["claude_code"] = lambda settings, auth: ((Mut(), Mut()), ("correct", "correct"))

    def test_an_init_event_that_differs_from_the_pins_aborts_the_cohort_by_field_name(self) -> None:
        cases = {"model": (lambda c: c.__setitem__("model_id", "claude-other-9"), ["model"]),
                 "extra tool": (lambda c: c.__setitem__("tools", ["Edit", "Bash", "StructuredOutput", "WebFetch"]), ["tools"]),
                 "missing skills key": (lambda c: c.pop("skills"), ["skills"]),
                 "an mcp server": (lambda c: c.__setitem__("mcp_servers", ["srv"]), ["mcp_servers"]),
                 "an extra plugin": (lambda c: c.__setitem__("plugins", ["rogue"]), ["plugins"]),
                 "permission mode": (lambda c: c.__setitem__("permission_mode", "bypassPermissions"), ["permission_mode"]),
                 "cwd": (lambda c: c.__setitem__("cwd", "/tmp"), ["cwd"])}
        for name, (mutate, fields) in cases.items():
            with self.subTest(name):
                for f in os.listdir(self.markers):
                    os.unlink(self.markers / f)
                shutil_out = self.tmp / "out"
                if shutil_out.exists():
                    launcher.shutil.rmtree(shutil_out)
                self.stub_with(mutate)
                with self.assertRaises(launcher.LauncherError):
                    self.run_gate()
                res = self.read_result()
                self.assertEqual((res["status"], res["init_mismatch"]["fields"]), ("aborted", fields))

    def test_a_matching_init_event_with_plugins_permission_mode_and_cwd_passes_the_check(self) -> None:
        def mutate(c):
            c["permission_mode"] = "default"
            c["cwd"] = "ignored-by-the-stub"
        self.stub_with(lambda c: None)
        prep = rr.prepare(*self.write_auth(), self.config(), str(self.canary), str(self.tmp / "o2"), usage_before=1.0, probes=self.probes())
        st = type("S", (), {"clone": str(self.tmp)})()
        good = {"model_id": MODEL, "tools": ["Edit", "Bash", "StructuredOutput"], "skills": [], "mcp_servers": [], "plugins": [], "permission_mode": "default", "cwd": str(self.tmp), "api_key_source": "none"}
        self.assertEqual(prep.cfg.init_check(st, good), [])
        self.assertEqual(prep.cfg.init_check(st, {**good, "permission_mode": "plan"}), ["permission_mode"])
        self.assertEqual(prep.cfg.init_check(st, {**good, "cwd": "/"}), ["cwd"])
        self.assertEqual(prep.cfg.init_check(st, {**good, "tools": "Edit"}), ["tools"])
        self.assertEqual(sorted(prep.cfg.init_check(st, {})), ["api_key_source", "cwd", "mcp_servers", "model", "permission_mode", "plugins", "skills", "tools"])
        for key in ("permission_mode", "cwd", "api_key_source"):
            self.assertEqual(prep.cfg.init_check(st, {k: v for k, v in good.items() if k != key}), [key])  # required: absent is a mismatch
        self.assertEqual(prep.cfg.init_check(st, {**good, "api_key_source": "user"}), ["api_key_source"])
        self.assertEqual(prep.cfg.init_check(st, {**good, "agents": ["x"], "slash_commands": ["y"], "output_style": "fancy", "additional_directories": ["/"],
                                                  "memory_paths": ["/etc/passwd"]}), ["agents", "slash_commands", "output_style", "additional_directories", "memory_paths"])
        self.assertEqual(prep.cfg.init_check(st, {**good, "agents": [], "slash_commands": [], "output_style": "default", "additional_directories": [],
                                                  "memory_paths": [str(self.tmp / "home" / ".claude" / "projects" / "x")]}), [])

    def test_nonempty_pinned_sets_are_compared_as_sets_and_a_missing_command_is_named(self) -> None:
        # Regression for an aborted launch: pins derived without an API key listed two slash commands that the
        # CLI does not report when a key is present. Synthetic names only; no CLI, key or model is involved.
        pinned = ["cmd-a", "cmd-b", "cmd-c", "cmd-d"]
        doc = self.auth_doc(slash_commands=pinned, agents=["agent-x", "agent-y"], skills=["skill-1", "skill-2"], plugins=["plug-1", "plug-2"])
        self.stub_with(lambda c: None)
        prep = rr.prepare(*self.write_auth(doc), self.config(), str(self.canary), str(self.tmp / "o3"), usage_before=1.0, probes=self.probes())
        st = type("S", (), {"clone": str(self.tmp)})()
        good = {"model_id": MODEL, "tools": ["Edit", "Bash", "StructuredOutput"], "skills": ["skill-2", "skill-1"], "mcp_servers": [], "plugins": ["plug-2", "plug-1"],
                "permission_mode": "default", "cwd": str(self.tmp), "api_key_source": "none", "agents": ["agent-y", "agent-x"], "slash_commands": list(reversed(pinned))}
        self.assertEqual(prep.cfg.init_check(st, good), [])  # order never matters
        self.assertEqual(prep.cfg.init_check(st, {**good, "slash_commands": pinned[:2]}), ["slash_commands"])  # two fewer than pinned
        self.assertEqual(prep.cfg.init_check(st, {**good, "slash_commands": pinned + ["cmd-e"]}), ["slash_commands"])  # one more than pinned
        self.assertEqual(prep.cfg.init_check(st, {**good, "slash_commands": pinned[:3] + ["cmd-z"]}), ["slash_commands"])  # same size, different member
        self.assertEqual(prep.cfg.init_check(st, {**good, "slash_commands": "cmd-a"}), ["slash_commands"])  # malformed counts as different
        self.assertEqual(prep.cfg.init_check(st, {**good, "skills": ["skill-1"], "plugins": ["plug-1", "rogue"]}), ["skills", "plugins"])

    def test_a_consumed_followup_marker_refuses_a_correct_authorization_without_spending_anything(self) -> None:
        # Preflight ordering: the marker gate refuses before any run directory, output or second marker exists,
        # so a fixed authorization is never silently started over a consumed one-shot guard.
        auth = self.write_auth()
        self.run_gate(auth=auth)  # consumes the single-cohort marker for this authorization
        before = sorted(os.listdir(self.markers))
        with self.assertRaises(rr.MarkerExists):
            self.run_gate(auth=self.write_auth(self.auth_doc(slash_commands=[])), out="out2")
        self.assertEqual(sorted(os.listdir(self.markers)), before)
        self.assertFalse((self.tmp / "out2").exists())

    def test_model_ids_may_carry_a_context_suffix_but_never_be_an_alias(self) -> None:
        for good in ("claude-opus-4-8[1m]", "claude-sonnet-4-5-20250929", "claude-test-model-1"):
            self.assertTrue(rr.MODEL_ID_RE.match(good), good)
        for bad in ("opus", "default", "claude-x[", "claude-opus-4-8[1m]x", "claude-opus-4-8[]", "claude-opus-4-8[A]"):
            self.assertFalse(rr.MODEL_ID_RE.match(bad), bad)

    def test_the_probes_run_without_os_waitid_and_with_the_fixed_agent_environment(self) -> None:
        script = self.tmp / "envdump.py"
        script.write_text("import json, os, sys\nprint(json.dumps(sorted(os.environ)))\n")
        had = hasattr(os, "waitid")
        saved = getattr(os, "waitid", None)
        if had:
            del os.waitid
            self.addCleanup(setattr, os, "waitid", saved)
        text = rr._run_minimal([sys.executable, "-B", "-I", str(script)], str(self.tmp / "home"), 20)
        names = set(json.loads(text))
        self.assertTrue(set(rr.FIXED_AGENT_ENV) <= names, names)
        self.assertTrue(names <= set(rr.FIXED_AGENT_ENV) | {"PATH", "HOME", "LANG", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}, names)

    def test_a_probe_that_hangs_is_killed_with_its_whole_process_group(self) -> None:
        script = self.tmp / "hang.py"
        script.write_text("import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\ntime.sleep(300)\n")
        t0 = rr.time.monotonic()
        self.assertEqual(rr._run_minimal([sys.executable, "-B", "-I", str(script)], str(self.tmp / "home"), 1.0), "")
        self.assertLess(rr.time.monotonic() - t0, 10)

    def test_the_launcher_reaps_without_os_waitid(self) -> None:
        had = hasattr(os, "waitid")
        saved = getattr(os, "waitid", None)
        if had:
            del os.waitid
            self.addCleanup(setattr, os, "waitid", saved)
        self.stub_with(lambda c: None)
        self.factory_args = {"script": self.script, "per": 9000, "count": 6, "delay": 0.2}
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        self.run_gate()
        self.assertEqual(self.read_result()["stop_reason"], "token_threshold")

    def test_a_gate_below_the_minimum_python_refuses(self) -> None:
        old = rr.MIN_PYTHON
        rr.MIN_PYTHON = (99, 0)
        self.addCleanup(setattr, rr, "MIN_PYTHON", old)
        self.assertRefusedBeforeStart()

    def test_the_cli_is_hashed_and_run_by_its_resolved_path(self) -> None:
        real = self.tmp / "bin" / "claude-real"
        real.parent.mkdir()
        real.write_text("x")
        link = self.tmp / "bin" / "claude"
        os.symlink(real, link)
        seen: list[str] = []
        doc = self.auth_doc()
        doc["pinned_settings"] = {**doc["pinned_settings"], "cli_path": str(link)}
        probes = self.probes(cli_sha256=lambda p: seen.append(p) or CLI_SHA, cli_version=lambda s, h: seen.append(s.cli_path) or CLI_LINE)
        prep = rr.prepare(*self.write_auth(doc), self.config(), str(self.canary), str(self.tmp / "o3"), usage_before=1.0, probes=probes)
        self.assertEqual(seen, [str(real)] * 2)
        self.assertEqual(prep.auth.settings.cli_path, str(real))

    def test_a_launcher_refusal_leaves_no_output_directory(self) -> None:
        self.canary.write_text("\n")
        with self.assertRaises(launcher.LauncherError):
            self.run_gate()
        self.assertFalse((self.tmp / "out").exists())
        self.assertEqual(os.listdir(self.markers), [])

    def test_preflight_refuses_an_output_directory_whose_parent_is_missing_and_says_the_cli_ran(self) -> None:
        with self.assertRaises(rr.GateError):
            self.preflight(out="no/such/parent")
        note = self.preflight()["note"]
        self.assertIn("auth status", note)

    def test_correct_usage_keeps_the_original_and_the_reason(self) -> None:
        self.run_gate()
        path = str(self.tmp / "out" / rr.RESULT_NAME)
        with self.assertRaises(rr.GateError):
            rr.correct_usage(path, "after", 40.0, "typo")  # nothing recorded yet
        rr.record_usage(path, None, 4.7)
        with self.assertRaises(rr.GateError):
            rr.record_usage(path, None, 47.0)
        for bad in ((-1, "r"), (float("nan"), "r"), (50, ""), (50, "x" * 400)):
            with self.assertRaises(rr.GateError):
                rr.correct_usage(path, "after", *bad)
        rr.correct_usage(path, "after", 47.0, "typed 4.7 for 47")
        usage = self.read_result()["weekly_usage"]
        self.assertEqual(usage["after_percent"], 47.0)
        self.assertEqual([(c["previous"], c["new"], c["reason"]) for c in usage["corrections"]], [(4.7, 47.0, "typed 4.7 for 47")])
        self.assertEqual(rr.main(["correct-usage", "--result", path, "--which", "after", "--value", "46", "--reason", "again"]), 0)
        self.assertEqual(len(self.read_result()["weekly_usage"]["corrections"]), 2)


class RoundFiveScanTest(PerCloneScanTest):
    def details(self, plugins=()):
        found = rr.scan_config_files(str(self.home), self.clones, list(plugins))
        return [d for d in rr.config_violation_details(found, self.pins, 2) if d[1] not in ("ancestor", "managed")]

    def test_the_nested_scan_covers_claude_directories_and_settings_at_any_depth_ignoring_case(self) -> None:
        c = Path(self.clones[0])
        for rel in ("pkg/.claude/skills/x/SKILL.md", "a/b/.CLAUDE/Commands/c.md", "a/.claude/agents/z.md", "q/.Claude/RULES/r.md", "m/.claude/settings.local.json",
                    "m/.claude/Settings.JSON"):
            (c / rel).parent.mkdir(parents=True, exist_ok=True)
            (c / rel).write_text("x")
            with self.subTest(rel):
                self.assertIn(("unexpected", "workspace:0", rel), self.details())
        (c / "m" / ".claude" / "notes.txt").write_text("not an instruction file")
        self.assertNotIn(("unexpected", "workspace:0", "m/.claude/notes.txt"), self.details())

    def test_every_symlink_under_a_nested_claude_directory_is_flagged(self) -> None:
        c = Path(self.clones[1])
        (c / "p" / ".claude").mkdir(parents=True)
        os.symlink(self.tmp, c / "p" / ".claude" / "skills")
        self.assertIn(("unexpected", "workspace:1", "p/.claude/skills"), self.details())

    def test_two_plugin_directories_sharing_a_relative_path_have_separate_keys(self) -> None:
        dirs = []
        for i in range(2):
            d = self.tmp / f"plug{i}"
            d.mkdir()
            (d / "CLAUDE.md").write_text(f"plugin {i}")
            dirs.append(str(d))
        found = rr.scan_config_files(str(self.home), self.clones, dirs)
        self.assertEqual({k for k in found if k[0].startswith("plugin")}, {("plugin:0", "CLAUDE.md"), ("plugin:1", "CLAUDE.md")})
        pins = [*self.pins, {"scope": "plugin:0", "path": "CLAUDE.md", "sha256": found[("plugin:0", "CLAUDE.md")]}]
        got = [d for d in rr.config_violation_details(found, pins, 2) if d[1].startswith("plugin")]
        self.assertEqual(got, [("unexpected", "plugin:1", "CLAUDE.md")])
        rr._valid_expected([{"scope": "plugin:3", "path": "a/b", "sha256": "a" * 64}])
        for bad in ("plugin", "plugin:", "plugin:x", "plugin:123"):
            with self.assertRaises(rr.GateError):
                rr._valid_expected([{"scope": bad, "path": "a/b", "sha256": "a" * 64}])

    def test_allowlisted_registry_files_must_be_plain_bounded_json_objects(self) -> None:
        plugins = self.home / ".claude" / "plugins"
        plugins.mkdir(parents=True)
        reg = plugins / "known_marketplaces.json"
        cases = {"valid": (lambda: reg.write_text("{}"), None),
                 "array": (lambda: reg.write_text("[]"), "not-a-json-object"),
                 "not json": (lambda: reg.write_text("{"), "unreadable"),
                 "oversize": (lambda: reg.write_text("{" + " " * (rr.MAX_REGISTRY_BYTES + 1) + "}"), "not-a-plain-file"),
                 "directory": (lambda: reg.mkdir(), "not-a-plain-file"),
                 "symlink": (lambda: os.symlink(self.tmp / "evalhome", reg), "not-a-plain-file")}
        for name, (make, expect) in cases.items():
            with self.subTest(name):
                if reg.is_symlink() or reg.is_file():
                    reg.unlink()
                elif reg.is_dir():
                    reg.rmdir()
                make()
                found = rr.scan_config_files(str(self.home), self.clones, [])
                self.assertEqual(found.get(("eval_home", ".claude/plugins/known_marketplaces.json")), expect)
        reg.unlink() if (reg.is_symlink() or reg.is_file()) else reg.rmdir()
        (plugins / "store").write_text("a file where the directory belongs")
        self.assertEqual(rr.scan_config_files(str(self.home), self.clones, [])[("eval_home", ".claude/plugins/store")], "not-a-plain-directory")


class RoundFiveGateTest(GateCase):
    def test_the_two_new_environment_variables_are_fixed_and_allowed(self) -> None:
        self.assertEqual(rr.FIXED_AGENT_ENV["ENABLE_CLAUDEAI_MCP_SERVERS"], "false")
        self.assertEqual(rr.FIXED_AGENT_ENV["CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL"], "1")
        self.assertTrue({"ENABLE_CLAUDEAI_MCP_SERVERS", "CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL"} <= rr.AGENT_ENV_ALLOWED)

    def test_api_key_source_is_pinned_and_a_stored_key_source_is_refused(self) -> None:
        rr.validate_authorization(self.auth_doc(api_key_source="oauth"))
        rr.validate_authorization(self.auth_doc(api_key_source=rr.NOT_REPORTED))
        for bad in ("user", "project", "org", "temporary", "", 5, "a b", None):
            with self.subTest(bad), self.assertRaises(rr.GateError):
                rr.validate_authorization(self.auth_doc(api_key_source=bad))

    def test_the_end_scan_flag_is_false_until_the_end_scan_ran(self) -> None:
        self.run_gate()
        res = self.read_result()
        self.assertEqual((res["start_scan_ran"], res["end_scan_ran"], res["cause"]), (True, True, None))
        self.assertTrue(any("SIGKILL" in x and "not_measured" in x for x in res["limitations"]))

    def test_an_init_mismatch_abort_says_the_end_scan_did_not_run(self) -> None:
        class Bad(RealStub):
            def parse(self, line):
                events = super().parse(line)
                for ev in events:
                    if ev["kind"] == "init":
                        ev["config"]["model_id"] = "claude-other-9"
                return events
        rr.ADAPTER_FACTORIES["claude_code"] = lambda settings, auth: ((Bad(), Bad()), ("correct", "correct"))
        with self.assertRaises(launcher.LauncherError):
            self.run_gate()
        res = self.read_result()
        self.assertEqual((res["start_scan_ran"], res["end_scan_ran"]), (True, False))
        self.assertFalse(json.loads((self.tmp / "out" / "abort-record.json").read_text())["end_scan_ran"])

    def test_the_cli_and_the_trees_are_hashed_again_at_spawn_time(self) -> None:
        calls = []
        with self.assertRaises(rr.GateError):
            self.run_gate(probes=self.probes(cli_sha256=lambda p: calls.append(1) or (CLI_SHA if len(calls) == 1 else "f" * 64)))
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(os.listdir(self.markers), [])  # refused before the markers were written

    def test_the_wall_cap_is_the_larger_of_the_monotonic_and_the_wall_clock_elapsed_time(self) -> None:
        self.factory_args = {"script": self.script, "per": 10, "count": 3, "delay": 0.3}
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        path, sha = self.write_auth()
        prep = rr.prepare(path, sha, self.config(), str(self.canary), str(self.tmp / "out"), usage_before=1.0, probes=self.probes())
        ticks = [0]

        def wall():
            ticks[0] += 1
            return launcher.time.time() + (0 if ticks[0] == 1 else 4000)  # the host slept: the monotonic clock stood still, the wall clock did not
        cfg = rr.dataclasses.replace(prep.cfg, wall_clock=wall)
        os.mkdir(self.tmp / "out", 0o700)
        with contextlib.suppress(launcher.LauncherError):
            launcher.run_cohort(cfg)
        self.assertEqual(self.read_result()["stop_reason"], "time_limit")

    def test_a_signal_kills_both_agent_groups_writes_the_records_and_restores_the_handlers(self) -> None:
        import signal as sg
        self.factory_args = {"script": self.script, "per": 10, "count": 2, "delay": 0.3}
        rr.ADAPTER_FACTORIES["claude_code"] = self.factory
        before = {s: sg.getsignal(s) for s in launcher.HANDLED_SIGNALS}

        def hit():
            os.kill(os.getpid(), sg.SIGTERM)
            os.kill(os.getpid(), sg.SIGINT)  # a second signal during cleanup must change nothing and raise nothing
        timer = threading.Timer(3.0, hit)
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaises(launcher.LauncherError) as caught:
            self.run_gate()
        self.assertIn("launcher_signal", str(caught.exception))
        res = self.read_result()
        self.assertEqual((res["cause"], res["status"]), ("launcher_signal", "aborted"))
        self.assertEqual(json.loads((self.tmp / "out" / "abort-record.json").read_text())["cause"], "launcher_signal")
        self.assertEqual({s: sg.getsignal(s) for s in launcher.HANDLED_SIGNALS}, before)
        leftover = launcher.subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
        self.assertNotIn(str(self.tmp / "emit.py"), leftover)

    def test_the_supervisor_kills_the_agent_groups_when_the_launcher_dies_by_sigkill_and_not_after_done(self) -> None:
        import signal as sg
        import time as tm
        victim = launcher.subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], start_new_session=True)
        self.addCleanup(lambda: (victim.poll() is None and victim.kill(), victim.wait()))
        parent = launcher.subprocess.Popen(
            [sys.executable, "-B", "-I", "-c",
             "import subprocess, sys, time\n"
             "wd = subprocess.Popen([sys.executable, '-B', '-I', '-c', sys.argv[1]], stdin=subprocess.PIPE, start_new_session=True)\n"
             "wd.stdin.write((sys.argv[2] + '\\n').encode()); wd.stdin.flush()\n"
             "print('ready', flush=True)\n"
             "time.sleep(300)\n", launcher.WATCHDOG_SOURCE, str(victim.pid)], stdout=launcher.subprocess.PIPE)
        self.assertEqual(parent.stdout.readline().strip(), b"ready")
        tm.sleep(0.5)
        self.assertIsNone(victim.poll())  # the supervisor does nothing while the launcher lives
        parent.send_signal(sg.SIGKILL)
        parent.wait()
        end = tm.monotonic() + 15
        while victim.poll() is None and tm.monotonic() < end:
            tm.sleep(0.1)
        self.assertEqual(victim.poll(), -sg.SIGKILL)
        # a normal end ("done") kills nothing
        other = launcher.subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], start_new_session=True)
        self.addCleanup(lambda: (other.poll() is None and other.kill(), other.wait()))
        wd = launcher.subprocess.Popen([sys.executable, "-B", "-I", "-c", launcher.WATCHDOG_SOURCE], stdin=launcher.subprocess.PIPE)
        wd.stdin.write(f"{other.pid}\ndone\n".encode())
        wd.stdin.close()
        self.assertEqual(wd.wait(timeout=10), 0)
        self.assertIsNone(other.poll())


if __name__ == "__main__":
    unittest.main()
