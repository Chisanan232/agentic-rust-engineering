"""Collectors and the ledger writer (evaluation/harness/collectors.py): pure input-to-field behavior, no process is started."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
_spec = importlib.util.spec_from_file_location("harness_collectors", REPO / "evaluation" / "harness" / "collectors.py")
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)  # type: ignore[union-attr]

NM = {"not_measured": True}
SHIM_HEAD = '{"collector":"cargo-shim","version":1}'
RUSTC_HEAD = '{"collector":"rustc-wrapper","version":1}'


def rustc_line(crate: str, meta: str = "m1", arg: str = "a") -> str:
    return json.dumps({"crate": crate, "args_sha256": arg * 64, "metadata": meta})


class ParseTest(unittest.TestCase):
    def test_cputime_shapes(self) -> None:
        self.assertEqual(c.parse_cputime("0:01.50"), 1.5)
        self.assertEqual(c.parse_cputime("01:02:03"), 3723)
        self.assertEqual(c.parse_cputime("2-00:00:01.5"), 172801.5)
        for bad in ("", "abc", "1:2:3:4", "1:99999", "-1:00", "0:00.1234", "1e3"):
            self.assertIsNone(c.parse_cputime(bad), bad)

    def test_measure_never_turns_missing_into_zero(self) -> None:
        for bad in (None, True, float("nan"), -1, 1e30):
            self.assertEqual(c.measure(bad), NM)
        self.assertEqual(c.measure(0), 0)


class SamplesTest(unittest.TestCase):
    TEXT = "\n".join([
        "#collector ps-sampler 1",
        "100 10 1 1000 0:01.00", "100 11 10 500 0:00.50", "100 99 1 9000 0:00.00",  # 99 is not an agent process
        "101 10 1 2000 0:02.00", "101 11 10 100 0:00.50", "101 12 11 100 0:00.10",
        "garbage line", "101 x y z 0:00", "101 13 10 -5 0:00.00",
    ])

    def test_peak_sums_descendants_per_tick_in_bytes(self) -> None:
        parsed = c.parse_process_samples(self.TEXT)
        self.assertEqual(parsed["skipped"], 3)
        ticks, peak = c.aggregate_peak_rss(parsed, {10})
        self.assertEqual((ticks, peak), (2, 2200 * 1024))

    def test_the_other_process_is_excluded_and_two_roots_add(self) -> None:
        parsed = c.parse_process_samples(self.TEXT)
        self.assertEqual(c.aggregate_peak_rss(parsed, {10, 99})[1], (9000 + 1500) * 1024)

    def test_no_header_or_no_tick_is_not_measured(self) -> None:
        self.assertIsNone(c.resource_sample_summary(None, {10}, None))
        self.assertIsNone(c.resource_sample_summary("100 10 1 1000 0:01.00", {10}, SHIM_HEAD))  # no collector header
        self.assertIsNone(c.resource_sample_summary("#collector ps-sampler 1\n", {10}, SHIM_HEAD))

    def test_a_pid_cycle_terminates(self) -> None:
        text = "#collector ps-sampler 1\n1 5 6 10 0:00\n1 6 5 10 0:00\n"
        self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(text), {5})[1], 20 * 1024)

    def test_summary_fields_and_missing_shim(self) -> None:
        shim = "\n".join([SHIM_HEAD, json.dumps({"depth": 0, "user_seconds": 1.5, "system_seconds": 0.5})])
        got = c.resource_sample_summary(self.TEXT, {10}, shim)
        self.assertEqual(got, {"samples": 2, "aggregate_peak_rss_bytes": 2200 * 1024, "build_cpu_seconds": 2.0})
        self.assertEqual(c.resource_sample_summary(self.TEXT, {10}, None)["build_cpu_seconds"], NM)

    def test_oversized_line_is_truncated_not_trusted(self) -> None:
        text = "#collector ps-sampler 1\n1 5 1 10 0:00 " + "x" * 10_000 + "\n"
        self.assertEqual(c.parse_process_samples(text)["rows"], [])


class ShimAndRustcTest(unittest.TestCase):
    def rec(self, **kw: object) -> str:
        return json.dumps({"depth": 0, "user_seconds": 1, "system_seconds": 1, **kw})

    def test_nested_cargo_is_not_counted_twice(self) -> None:
        text = "\n".join([SHIM_HEAD, self.rec(), self.rec(depth=1, user_seconds=50), self.rec(user_seconds=2)])
        got = c.shim_summary(text)
        self.assertEqual((got["build_cpu_seconds"], got["invocations"]), (5.0, 2))

    def test_absent_collector_is_not_measured_and_empty_one_is_zero(self) -> None:
        for absent in (None, "", "no header\n", '{"collector":"other","version":1}'):
            self.assertEqual(c.shim_summary(absent)["build_cpu_seconds"], NM, absent)
        self.assertEqual(c.shim_summary(SHIM_HEAD)["build_cpu_seconds"], 0.0)
        self.assertEqual(c.rustc_summary(RUSTC_HEAD)["duplicate_compilations"], 0)
        self.assertEqual(c.rustc_summary(None)["duplicate_compilations"], NM)

    def test_hostile_records_are_skipped_and_counted(self) -> None:
        text = "\n".join([SHIM_HEAD, "not json", "[1]", self.rec(user_seconds="9"), self.rec(user_seconds=-1),
                           self.rec(depth=True), self.rec()])
        got = c.shim_summary(text)
        self.assertEqual((got["invocations"], got["skipped"], got["build_cpu_seconds"]), (1, 5, 2.0))

    def test_lock_contention_needs_both_fields_everywhere(self) -> None:
        both = c.shim_summary("\n".join([SHIM_HEAD, self.rec(lock_events=2, lock_wait_seconds=1.5), self.rec(lock_events=0, lock_wait_seconds=0)]))
        self.assertEqual((both["lock_events"], both["lock_wait_seconds"]), (2, 1.5))
        part = c.shim_summary("\n".join([SHIM_HEAD, self.rec(lock_events=2, lock_wait_seconds=1.5), self.rec()]))
        self.assertEqual((part["lock_events"], part["lock_wait_seconds"]), (NM, NM))

    def test_duplicate_compilations_across_agents(self) -> None:
        text = "\n".join([RUSTC_HEAD, rustc_line("serde"), rustc_line("serde"), rustc_line("serde", meta="m2"), rustc_line("kv-core"), "{bad", json.dumps({"crate": 5})])
        got = c.rustc_summary(text)
        self.assertEqual((got["compilations"], got["duplicate_compilations"], got["skipped"]), (4, 1, 2))

    def test_unsupported_metrics_are_never_zero(self) -> None:
        self.assertEqual(c.unsupported_metrics(), {"cache_hit_rate": NM, "disk_write_bytes": NM})


class DiskTest(unittest.TestCase):
    def test_walk_counts_allocated_bytes_once_and_ignores_symlink_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, outside = Path(tmp, "t"), Path(tmp, "outside")
            root.mkdir()
            outside.mkdir()
            (outside / "big").write_bytes(b"x" * 100_000)
            (root / "a").write_bytes(b"y" * 10_000)
            os.link(root / "a", root / "a-link")
            os.symlink(outside, root / "to-outside")
            got = c.walk_disk([str(root)])
            self.assertFalse(got["truncated"])
            self.assertEqual(got["disk_bytes"], os.lstat(root / "a").st_blocks * 512 + os.lstat(root / "to-outside").st_blocks * 512)

    def test_missing_root_or_truncation_is_not_measured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(c.walk_disk([str(Path(tmp, "absent"))])["disk_bytes"], NM)
            for i in range(5):
                Path(tmp, f"f{i}").write_text("x")
            got = c.walk_disk([tmp], max_files=3)
            self.assertEqual((got["disk_bytes"], got["truncated"]), (NM, True))


class LedgerTest(unittest.TestCase):
    def make(self) -> "c.Ledger":
        times = iter(dt.datetime(2026, 12, 10, 9, 0, s, tzinfo=dt.timezone.utc) for s in (5, 3, 9, 9, 10, 11, 12, 13))
        return c.Ledger("wc-f05-isolated", "k7q2m9", "stub-host", 0.5, "cold", lambda: next(times))

    def test_at_never_decreases_and_index_is_returned(self) -> None:
        led = self.make()
        self.assertEqual(led.add("spawn", agent_label="ag7k2m"), 0)
        led.add("spawn", agent_label="ag9x4p")
        ats = [e["at"] for e in led.doc["events"]]
        self.assertEqual(ats, ["2026-12-10T09:00:05Z", "2026-12-10T09:00:05Z"])

    def test_refuses_what_the_schema_refuses(self) -> None:
        led = self.make()
        bad = [("spawn", {"agent_label": "Bad Label"}), ("spawn", {}), ("spawn", {"agent_label": "ag7k2m", "x": 1}),
               ("nope", {}), ("push_to_origin", {"agent_label": "ag7k2m", "commit": "abc"}),
               ("agent_exit", {"agent_label": "ag7k2m", "exit_code": True, "final_report_seen": True}),
               ("agent_exit", {"agent_label": "ag7k2m", "exit_code": 999, "final_report_seen": True}),
               ("stop_started_by_harness", {"reason": "because"}),
               ("resource_sample_summary", {"samples": 0, "aggregate_peak_rss_bytes": NM, "build_cpu_seconds": NM})]
        for kind, fields in bad:
            with self.assertRaises(c.LedgerError, msg=kind):
                led.add(kind, **fields)
        self.assertEqual(led.doc["events"], [])

    def test_an_event_field_named_kind_is_accepted(self) -> None:
        led = self.make()
        led.add("human_intervention", agent_label="ag7k2m", kind="message")
        self.assertEqual(led.doc["events"][0]["kind"], "message")

    def test_header_validation_and_event_cap(self) -> None:
        now = lambda: dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)  # noqa: E731
        for args in (("bad id", "k7q2m9", "h", 0.5, "cold"), ("c1", "ARM-A-1", "h", 0.5, "cold"), ("c1", "k7q2m9", "h", 0.5, "tepid")):
            with self.assertRaises(c.LedgerError):
                c.Ledger(*args, now)
        led = c.Ledger("c1", "k7q2m9", "h", 0.5, "cold", now)
        for _ in range(c.MAX_EVENTS):
            led.add("owner_stop")
        with self.assertRaises(c.LedgerError):
            led.add("owner_stop")

    def test_encode_and_hash_are_over_the_same_bytes(self) -> None:
        data = c.encode({"a": 1})
        self.assertEqual(data, b'{\n  "a": 1\n}\n')
        self.assertEqual(len(c.sha256_hex(data)), 64)


class CheckerInputsTest(unittest.TestCase):
    def test_access_rows_from_wrapper_logs_and_absent_collector(self) -> None:
        text = "\n".join([SHIM_HEAD, json.dumps({"cwd": "/run/a/clone", "depth": 0}), json.dumps({"cwd": "relative"}),
                           json.dumps({"paths": ["/etc/hosts", 5, "../x"]})])
        rows = c.access_paths(text, "cargo-shim", "ag7k2m")
        self.assertEqual([r["path"] for r in rows], ["/run/a/clone", "/etc/hosts"])
        self.assertIsNone(c.access_paths(None, "cargo-shim", "ag7k2m"))
        self.assertIsNone(c.access_paths(text, "rustc-wrapper", "ag7k2m"))

    def test_access_log_doc_drops_malformed_rows_and_refuses_relative_roots(self) -> None:
        doc = c.access_log_doc("/run", ["/tool"], [{"agent_label": "ag7k2m", "path": "/run/x"}, {"agent_label": "BAD", "path": "/y"}, 3], ["ag7k2m"], True)
        self.assertEqual(doc, {"collected": True, "run_dir": "/run", "toolchain_roots": ["/tool"], "agents": {"ag7k2m": {"collected": True}},
                               "accesses": [{"agent_label": "ag7k2m", "path": "/run/x"}]})
        with self.assertRaises(ValueError):
            c.access_log_doc("run", [], [], [], True)
        with self.assertRaises(ValueError):
            c.access_log_doc("/run", [], [], ["BAD"], True)

    def test_an_uncollected_log_says_so_and_carries_no_rows(self) -> None:
        self.assertEqual(c.access_log_doc("/run", [], [{"agent_label": "ag7k2m", "path": "/x"}], ["ag7k2m"], False), {"collected": False})

    def diff(self, tmp: str, mutate, **kw) -> dict:
        before = c.snapshot_tree(tmp, **kw)
        mutate()
        return c.changed_outside(before, c.snapshot_tree(tmp, **kw))

    def test_directory_diff_sees_writes_not_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "keep").write_text("a")
            Path(tmp, "edit").write_text("a")
            got = self.diff(tmp, lambda: (Path(tmp, "edit").write_text("longer"), Path(tmp, "new").write_text("n"), Path(tmp, "keep").read_text()))
            self.assertEqual(got, {"changed": sorted([str(Path(tmp, "edit")), str(Path(tmp, "new"))]), "incomplete": False, "reasons": []})

    def test_mtime_reset_and_same_size_edit_are_seen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "f")
            f.write_text("aaaa")
            old = os.stat(f)

            def edit() -> None:
                f.write_text("bbbb")  # same size
                os.utime(f, ns=(old.st_atime_ns, old.st_mtime_ns))  # mtime put back
            self.assertEqual(self.diff(tmp, edit)["changed"], [str(f)])

    def test_symlink_swap_is_seen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp, "l")
            os.symlink("/one", link)
            def swap() -> None:
                link.unlink()
                os.symlink("/two", link)
            self.assertEqual(self.diff(tmp, swap)["changed"], [str(link)])

    def test_entry_records_content_hash_ctime_and_link_target(self) -> None:
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            f, link = Path(tmp, "f"), Path(tmp, "l")
            f.write_text("abc")
            os.symlink("/one", link)
            entries = c.snapshot_tree(tmp)["entries"]
            st = os.lstat(f)
            self.assertEqual(entries[str(f)][3:], (st.st_mtime_ns, st.st_ctime_ns, hashlib.sha256(b"abc").hexdigest()))
            self.assertEqual(entries[str(link)][-1], "link:/one")

    def test_entry_swapped_between_lstat_and_open_is_unstable_and_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "f")
            other = Path(tmp, "other")
            other.write_text("o")
            for name, swap in (("symlink", lambda p: (os.unlink(p), os.symlink(str(other), p))),
                               ("fifo", lambda p: (os.unlink(p), os.mkfifo(p))),
                               ("replaced", lambda p: (os.unlink(p), Path(p).write_text("new")))):
                target.write_text("old")
                swapped: list[str] = []
                snap = c.snapshot_tree(tmp, before_open=lambda p, fn=swap: (swapped.append(p), fn(p)) if p == str(target) and not swapped else None)
                self.assertEqual(snap["entries"][str(target)], ("unstable",), name)
                self.assertIn("entry_changed_during_walk", snap["reasons"], name)
                self.assertTrue(snap["incomplete"], name)
                os.unlink(target)

    def test_a_fifo_in_the_tree_does_not_hang(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.mkfifo(Path(tmp, "pipe"))
            snap = c.snapshot_tree(tmp)
            self.assertIn(str(Path(tmp, "pipe")), snap["entries"])

    def test_a_cap_hit_is_incomplete_never_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(5):
                Path(tmp, f"f{i}").write_text("x")
            snap = c.snapshot_tree(tmp, cap=3)
            self.assertTrue(snap["incomplete"])
            self.assertIn("entry_cap", snap["reasons"])
            self.assertTrue(c.changed_outside(snap, snap)["incomplete"])

    def test_an_unreadable_entry_is_incomplete_not_skipped_silently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "secret")
            f.write_text("x")
            f.chmod(0)
            try:
                if os.access(f, os.R_OK):
                    self.skipTest("running with privileges that ignore file modes")
                snap = c.snapshot_tree(tmp)
            finally:
                f.chmod(0o600)
            self.assertEqual((snap["incomplete"], snap["reasons"]), (True, ["entry_unreadable"]))

    def test_a_large_file_is_hash_skipped_and_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "big").write_bytes(b"x" * 100)
            snap = c.snapshot_tree(tmp, hash_max=10)
            self.assertEqual((snap["incomplete"], snap["reasons"], len(snap["hash_skipped"])), (True, ["hash_skipped"], 1))

    def test_a_missing_root_is_incomplete(self) -> None:
        self.assertTrue(c.snapshot_tree("/nonexistent-root-for-test")["incomplete"])

    def test_environment_report_holds_names_only(self) -> None:
        self.assertEqual(c.environment_report(["PATH", "HOME"], {"ag7k2m": ["PATH"]}), {"allowlist": ["HOME", "PATH"], "observed": {"ag7k2m": ["PATH"]}})
        for bad in ({"ag7k2m": ["TOKEN=abc"]}, {"ag7k2m": "PATH"}, {"X": ["PATH"]}):
            with self.assertRaises(ValueError):
                c.environment_report(["PATH"], bad)

    def test_effective_config_needs_every_field(self) -> None:
        full = {"model_id": "m1", "tools": ["Read"], "skills": [], "mcp_servers": [], "instruction_files": []}
        self.assertEqual(c.effective_config({"ag7k2m": full})["agents"]["ag7k2m"]["tools"], ["Read"])
        partial = {k: v for k, v in full.items() if k != "mcp_servers"}
        with self.assertRaises(ValueError):
            c.effective_config({"ag7k2m": partial})

    def test_evidence_uses_doc(self) -> None:
        use = {"agent_label": "ag7k2m", "at": "2026-12-10T09:00:00Z", "evidence_agent_label": "ag9x4p", "evidence_commit": "a" * 40, "receipt_applicable": False, "extra": 1}
        self.assertEqual(c.evidence_uses_doc([use])["uses"][0].keys(), {"agent_label", "at", "evidence_agent_label", "evidence_commit", "receipt_applicable"})
        with self.assertRaises(ValueError):
            c.evidence_uses_doc([{**use, "evidence_commit": "zz"}])


if __name__ == "__main__":
    unittest.main()
