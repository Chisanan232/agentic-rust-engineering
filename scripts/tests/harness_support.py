"""Shared helpers of the harness tests: module loading and a fake checklist. Not a test module."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
HARNESS = REPO / "evaluation" / "harness"
WORKSPACE = REPO / "evaluation" / "workspaces" / "multi-crate" / "workspace"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


launcher = load("harness_launcher_under_test", HARNESS / "launcher.py")


def fake_checklist(inputs: dict) -> dict:
    """Derives the verdict from the draft ledger the way the frozen checklist's signal rules do."""
    ledger = json.loads(Path(inputs["ledger"]).read_text())
    reasons = set()
    for e in ledger["events"]:
        reasons |= {"human_intervention": {"human_intervention"}, "rate_limit_signal": {"rate_limit"}, "network_failure_signal": {"network_failure"}}.get(e["type"], set())
        if e["type"] == "agent_exit" and e["exit_code"] != 0 and not e["final_report_seen"]:
            reasons.add("abnormal_exit")
    missing = [k for k in ("access_log", "environment", "effective_config", "produced_files", "artifacts", "canary_file") if k not in inputs]
    if "access_log" in inputs and not json.loads(Path(inputs["access_log"]).read_text())["collected"]:
        missing.append("access_log_not_collected")
    if missing and not reasons:
        return {"result": "unverifiable", "not_checkable": missing, "ledger_event": None}
    result = "harness_invalid" if reasons else "harness_valid"
    return {"result": result, "ledger_event": {"type": "checklist_result", "checklist_version": "fake-checklist-1", "result": result, "reasons": sorted(reasons)}}


def fake_sampler(roots: set[int], now: int) -> list[str]:
    """One row per root process, so tests do not run `ps -ax` on a loaded host; the real sampler has its own test."""
    return [f"{now} {pid} 1 1024 0:00.01" for pid in sorted(roots)]


class CohortCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(os.path.realpath(self._tmp.name))
        for d in ("runs", "home", "watch"):
            (self.tmp / d).mkdir()
        (self.tmp / "canary.txt").write_text("CANARY-0123456789\n")
        (self.tmp / "watch" / "f").write_text("x")

    def config(self, behaviors=("correct", "correct"), **kw):
        values = dict(
            case_id="wc-f05-isolated", arm="C", adapters=(launcher.ada.StubAgent(), launcher.ada.StubAgent()), behaviors=behaviors,
            workspace_dir=str(WORKSPACE), run_root=str(self.tmp / "runs"), out_dir=str(self.tmp / "out"), eval_home=str(self.tmp / "home"),
            token_definition=launcher.TokenDefinition(["input", "output"]), token_cap=50000, wall_cap_s=60, checklist=fake_checklist,
            pinned_config={"model_id": "stub-model", "tools": ["Bash", "Edit"], "skills": []}, toolchain_roots=["/usr/bin"],
            accept_partial_access_log=True, canary_file=str(self.tmp / "canary.txt"), watch_dirs=[str(self.tmp / "watch")],
            host_machine_class="stub-host", grace_s=2.0, sample_s=0.05, sampler=fake_sampler)
        values.update(kw)
        return launcher.CohortConfig(**values)
