"""Collectors and the ledger writer (evaluation/harness/collectors.py): pure input-to-field behavior, no process is started."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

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
    CLEAN = "\n".join([
        "#collector ps-sampler 1",
        "100 10 1 1000 0:01.00", "100 11 10 500 0:00.50", "100 99 1 9000 0:00.00",  # 99 is not an agent process
        "101 10 1 2000 0:02.00", "101 11 10 100 0:00.50", "101 12 11 100 0:00.10",
    ])
    TEXT = CLEAN + "\ngarbage line\n101 x y z 0:00\n101 13 10 -5 0:00.00"

    def test_peak_sums_descendants_per_tick_in_bytes(self) -> None:
        ticks, peak = c.aggregate_peak_rss(c.parse_process_samples(self.CLEAN), {10})
        self.assertEqual((ticks, peak), (2, 2200 * 1024))

    def test_skipped_rows_make_the_peak_not_measured(self) -> None:
        parsed = c.parse_process_samples(self.TEXT)
        self.assertEqual(parsed["skipped"], 3)
        self.assertEqual(c.aggregate_peak_rss(parsed, {10}), (2, None))

    def test_the_other_process_is_excluded_and_two_roots_add(self) -> None:
        self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(self.CLEAN), {10, 99})[1], (9000 + 1500) * 1024)

    def test_a_tick_without_a_root_pid_is_not_a_measured_zero(self) -> None:
        text = "#collector ps-sampler 1\n5 77 1 100 0:00\n6 78 1 100 0:00\n"
        self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(text), {10}), (0, None))
        self.assertIsNone(c.resource_sample_summary(text, {10}, SHIM_HEAD))
        mixed = text + "7 10 1 300 0:00\n"
        self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(mixed), {10}), (1, 300 * 1024))

    def test_row_and_line_truncation_is_flagged_and_unmeasured(self) -> None:
        long_line = "#collector ps-sampler 1\n1 10 1 100 0:00\n2 10 1 100 0:00 " + "x" * 10_000 + "\n"
        parsed = c.parse_process_samples(long_line)
        self.assertTrue(parsed["truncated"])
        self.assertIsNone(c.aggregate_peak_rss(parsed, {10})[1])

    def test_a_tick_count_over_the_cap_is_unmeasured(self) -> None:
        old = c.MAX_SAMPLES
        c.MAX_SAMPLES = 2
        try:
            text = "#collector ps-sampler 1\n" + "".join(f"{t} 10 1 100 0:00\n" for t in range(4))
            self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(text), {10}), (2, None))
        finally:
            c.MAX_SAMPLES = old

    def test_no_header_or_no_tick_is_not_measured(self) -> None:
        self.assertIsNone(c.resource_sample_summary(None, {10}, None))
        self.assertIsNone(c.resource_sample_summary("100 10 1 1000 0:01.00", {10}, SHIM_HEAD))  # no collector header
        self.assertIsNone(c.resource_sample_summary("#collector ps-sampler 1\n", {10}, SHIM_HEAD))

    def test_two_rows_for_one_pid_in_a_tick_make_the_peak_not_measured(self) -> None:
        text = "#collector ps-sampler 1\n5 10 1 100 0:00\n5 10 1 900 0:00\n6 10 1 100 0:00\n"
        self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(text), {10}), (2, None))

    def test_a_pid_cycle_terminates(self) -> None:
        text = "#collector ps-sampler 1\n1 5 6 10 0:00\n1 6 5 10 0:00\n"
        self.assertEqual(c.aggregate_peak_rss(c.parse_process_samples(text), {5})[1], 20 * 1024)

    def test_summary_fields_and_missing_shim(self) -> None:
        shim = "\n".join([SHIM_HEAD, json.dumps({"depth": 0, "user_seconds": 1.5, "system_seconds": 0.5})])
        got = c.resource_sample_summary(self.CLEAN, {10}, shim)
        self.assertEqual(got, {"samples": 2, "aggregate_peak_rss_bytes": 2200 * 1024, "build_cpu_seconds": 2.0})
        self.assertEqual(c.resource_sample_summary(self.CLEAN, {10}, None)["build_cpu_seconds"], NM)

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

    def test_hostile_records_make_the_measures_not_measured_and_are_counted(self) -> None:
        text = "\n".join([SHIM_HEAD, "not json", "[1]", self.rec(user_seconds="9"), self.rec(user_seconds=-1), self.rec(depth=True), self.rec()])
        got = c.shim_summary(text)
        self.assertEqual((got["skipped"], got["build_cpu_seconds"], got["invocations"]), (5, NM, NM))

    def test_a_header_with_only_malformed_lines_is_never_a_measured_zero(self) -> None:
        got = c.shim_summary("\n".join([SHIM_HEAD, "garbage", "{bad"]))
        self.assertEqual((got["build_cpu_seconds"], got["lock_events"]), (NM, NM))
        got = c.rustc_summary("\n".join([RUSTC_HEAD, "garbage"]))
        self.assertEqual((got["compilations"], got["duplicate_compilations"]), (NM, NM))

    def test_a_log_of_nested_runs_only_is_not_a_measured_zero(self) -> None:
        got = c.shim_summary("\n".join([SHIM_HEAD, self.rec(depth=1), self.rec(depth=2)]))
        self.assertEqual((got["build_cpu_seconds"], got["lock_events"]), (NM, NM))
        self.assertEqual(c.shim_summary(SHIM_HEAD)["build_cpu_seconds"], 0.0)  # no runs at all is a collector that ran and saw nothing

    def test_the_header_version_must_be_the_integer_one(self) -> None:
        for version in ("true", "1.0", '"1"', "2"):
            self.assertEqual(c.shim_summary('{"collector":"cargo-shim","version":' + version + "}")["build_cpu_seconds"], NM, version)
            self.assertIsNone(c.access_paths('{"collector":"cargo-shim","version":' + version + "}", "cargo-shim", "ag7k2m"))

    def test_a_deeply_nested_line_is_skipped_not_fatal(self) -> None:
        deep = "[" * 100_000 + "]" * 100_000
        self.assertEqual(c.shim_summary("\n".join([SHIM_HEAD, deep]))["skipped"], 1)

    def test_truncation_by_line_count_or_length_is_flagged_and_unmeasured(self) -> None:
        old = c.MAX_LINES
        c.MAX_LINES = 3
        try:
            got = c.shim_summary("\n".join([SHIM_HEAD] + [self.rec()] * 5))
            self.assertEqual((got["truncated"], got["build_cpu_seconds"]), (True, NM))
        finally:
            c.MAX_LINES = old
        long = self.rec(note="x" * 5000)
        got = c.rustc_summary("\n".join([RUSTC_HEAD, rustc_line("a"), long]))
        self.assertEqual((got["truncated"], got["compilations"]), (True, NM))

    def test_lock_contention_needs_both_fields_everywhere(self) -> None:
        both = c.shim_summary("\n".join([SHIM_HEAD, self.rec(lock_events=2, lock_wait_seconds=1.5), self.rec(lock_events=0, lock_wait_seconds=0)]))
        self.assertEqual((both["lock_events"], both["lock_wait_seconds"]), (2, 1.5))
        part = c.shim_summary("\n".join([SHIM_HEAD, self.rec(lock_events=2, lock_wait_seconds=1.5), self.rec()]))
        self.assertEqual((part["lock_events"], part["lock_wait_seconds"]), (NM, NM))

    def test_duplicate_compilations_across_agents(self) -> None:
        text = "\n".join([RUSTC_HEAD, rustc_line("serde"), rustc_line("serde"), rustc_line("serde", meta="m2"), rustc_line("kv-core"), "{bad", json.dumps({"crate": 5})])
        got = c.rustc_summary(text)
        self.assertEqual((got["compilations"], got["duplicate_compilations"], got["skipped"]), (NM, NM, 2))
        clean = c.rustc_summary("\n".join([RUSTC_HEAD, rustc_line("serde"), rustc_line("serde"), rustc_line("serde", meta="m2"), rustc_line("kv-core")]))
        self.assertEqual((clean["compilations"], clean["duplicate_compilations"], clean["skipped"]), (4, 1, 0))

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

    def test_an_entry_that_cannot_be_statted_makes_the_measure_not_measured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a").write_text("x")
            Path(tmp, "b").write_text("y")

            def stat_fn(entry):
                if entry.name == "b":
                    raise PermissionError("denied")
                return entry.stat(follow_symlinks=False)
            got = c.walk_disk([tmp], _stat=stat_fn)
            self.assertEqual((got["disk_bytes"], got["unreadable"]), (NM, 1))

    def test_a_symlinked_root_is_not_followed_by_walk_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp, "real")
            real.mkdir()
            (real / "f").write_bytes(b"x" * 5000)
            os.symlink(real, Path(tmp, "link"))
            got = c.walk_disk([str(Path(tmp, "link"))])
            self.assertEqual((got["disk_bytes"], got["unreadable"]), (NM, 1))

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

    def test_payloads_are_validated_not_just_field_names(self) -> None:
        led = self.make()
        good = {"samples": 1, "aggregate_peak_rss_bytes": 5, "build_cpu_seconds": NM}
        led.add("resource_sample_summary", **good)
        bad = [("resource_sample_summary", {**good, "build_cpu_seconds": float("nan")}), ("resource_sample_summary", {**good, "aggregate_peak_rss_bytes": float("inf")}),
               ("resource_sample_summary", {**good, "build_cpu_seconds": "5"}), ("resource_sample_summary", {**good, "aggregate_peak_rss_bytes": True}),
               ("checklist_result", {"checklist_version": "v1", "result": "maybe", "reasons": []}),
               ("checklist_result", {"checklist_version": "v1", "result": "harness_valid", "reasons": ["rate_limit"]}),
               ("checklist_result", {"checklist_version": "v1", "result": "harness_invalid", "reasons": []}),
               ("checklist_result", {"checklist_version": "v1", "result": "harness_invalid", "reasons": "rate_limit"}),
               ("checklist_result", {"checklist_version": "v1", "result": "harness_invalid", "reasons": ["rate_limit", "rate_limit"]}),
               ("checklist_result", {"checklist_version": "v1", "result": "harness_invalid", "reasons": ["a judgment"]}),
               ("checklist_result", {"checklist_version": "a/b", "result": "harness_valid", "reasons": []}),
               ("human_intervention", {"agent_label": "ag7k2m", "kind": "shout"})]
        for kind, fields in bad:
            with self.assertRaises(c.LedgerError, msg=(kind, fields)):
                led.add(kind, **fields)
        led.add("checklist_result", checklist_version="v1", result="harness_invalid", reasons=["rate_limit"])

    def test_a_sealed_ledger_always_passes_the_schema(self) -> None:
        ev = load_module("are_eval_for_collectors_test", REPO / "evaluation" / "runner" / "are_eval.py")
        schemas = ev.load_schemas()
        led = self.make()
        led.add("spawn", agent_label="ag7k2m")
        led.add("agent_exit", agent_label="ag7k2m", exit_code=-15, final_report_seen=False)
        led.add("resource_sample_summary", samples=3, aggregate_peak_rss_bytes=7, build_cpu_seconds=NM)
        led.add("checklist_result", checklist_version="checklist-1", result="harness_invalid", reasons=["abnormal_exit"])
        self.assertEqual(ev.schema_errors(led.doc, schemas, "run-ledger.v1.json"), [])

    def test_header_bounds_are_the_schemas(self) -> None:
        now = lambda: dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)  # noqa: E731
        c.Ledger("c1", "k7q2m9", "h", 100_000, "cold", now)
        for bad in (100_001, 1e15, -0.1, float("nan"), True):
            with self.assertRaises(c.LedgerError, msg=str(bad)):
                c.Ledger("c1", "k7q2m9", "h", bad, "cold", now)
        with self.assertRaises(c.LedgerError):
            c.Ledger("c1", "k7q2m9", "h" * 101, 0.5, "cold", now)

    def test_stored_lists_are_copies_and_unhashable_reasons_are_ledger_errors(self) -> None:
        led = self.make()
        reasons = ["rate_limit"]
        led.add("checklist_result", checklist_version="v1", result="harness_invalid", reasons=reasons)
        reasons.append("abnormal_exit")
        self.assertEqual(led.doc["events"][0]["reasons"], ["rate_limit"])
        for bad in ([["rate_limit"]], [{"a": 1}], [None], [1]):
            with self.assertRaises(c.LedgerError, msg=str(bad)):
                led.add("checklist_result", checklist_version="v1", result="harness_invalid", reasons=bad)

    def test_encode_refuses_nan_and_infinity(self) -> None:
        for bad in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                c.encode({"x": bad})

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


class FollowUpTest(unittest.TestCase):
    def test_not_measured_must_be_the_exact_marker(self) -> None:
        good = {"samples": 1, "aggregate_peak_rss_bytes": 5, "build_cpu_seconds": NM}
        c.Ledger("wc-f05-isolated", "k7q2m9", "stub-host", 0.5, "cold", lambda: dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)).add("resource_sample_summary", **good)
        for marker in ({"not_measured": 1}, {"not_measured": 1.0}, {"not_measured": "true"}, {"not_measured": True, "extra": 1}, {"not_measured": False}, {}):
            led = c.Ledger("wc-f05-isolated", "k7q2m9", "stub-host", 0.5, "cold", lambda: dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc))
            for field in ("aggregate_peak_rss_bytes", "build_cpu_seconds"):
                with self.assertRaises(c.LedgerError, msg=(field, marker)):
                    led.add("resource_sample_summary", **{**good, field: marker})

    def test_a_naive_clock_is_refused_and_an_offset_clock_is_converted(self) -> None:
        naive = c.Ledger("wc-f05-isolated", "k7q2m9", "stub-host", 0.5, "cold", lambda: dt.datetime(2026, 12, 10, 9, 0, 0))
        with self.assertRaises(c.LedgerError):
            naive.add("owner_stop")
        plus2 = dt.timezone(dt.timedelta(hours=2))
        led = c.Ledger("wc-f05-isolated", "k7q2m9", "stub-host", 0.5, "cold", lambda: dt.datetime(2026, 12, 10, 11, 0, 0, tzinfo=plus2))
        led.add("owner_stop")
        self.assertEqual(led.doc["events"][0]["at"], "2026-12-10T09:00:00Z")

    def test_rows_are_bounded_before_they_are_multiplied_by_the_covered_agents(self) -> None:
        old_cap, real, calls = c.MAX_ACCESS_ROWS, c.valid_path, []
        c.MAX_ACCESS_ROWS = 10
        c.valid_path = lambda p: calls.append(p) or real(p)
        try:
            rows = [{"agent_label": None, "path": f"/run/x/{i}"} for i in range(1000)]
            self.assertEqual(c.access_log_doc("/run/x", [], rows, ["ag7k2m", "ag9x4p", "ag5k2m"], True), {"collected": False})
            self.assertLess(len(calls), 40)  # without the early stop every one of the 1000 rows is examined and tripled
        finally:
            c.MAX_ACCESS_ROWS, c.valid_path = old_cap, real


class CheckerInputsTest(unittest.TestCase):
    def test_access_rows_from_wrapper_logs_and_absent_collector(self) -> None:
        text = "\n".join([SHIM_HEAD, json.dumps({"cwd": "/run/a/clone", "depth": 0}), json.dumps({"cwd": "/run/a/clone", "paths": ["/etc/hosts", "/run/with space/\u00e9", "../x", 5, "/nul\u0000"]})])
        got = c.access_paths(text, "cargo-shim", "ag7k2m")
        self.assertEqual([r["path"] for r in got["rows"]], ["/run/a/clone", "/run/a/clone", "/etc/hosts", "/run/with space/\u00e9"] + [c.UNREPRESENTABLE_PATH] * 3)
        self.assertFalse(got["incomplete"])
        self.assertFalse(c.valid_path("/" + "a" * 5000))
        self.assertIsNone(c.access_paths(None, "cargo-shim", "ag7k2m"))
        self.assertIsNone(c.access_paths(text, "rustc-wrapper", "ag7k2m"))

    def test_a_path_with_spaces_is_kept_and_an_unrepresentable_one_is_a_violation_row_never_dropped(self) -> None:
        rows = [{"agent_label": "ag7k2m", "path": "/run dir/\u00fc"}, {"agent_label": "ag7k2m", "path": "relative"}, {"agent_label": "BAD", "path": "/y"}, 3]
        doc = c.access_log_doc("/run dir", ["/tool"], rows, ["ag7k2m"], True)
        self.assertEqual([a["path"] for a in doc["accesses"]], ["/run dir/\u00fc", c.UNREPRESENTABLE_PATH, "/y", c.UNREPRESENTABLE_PATH])
        self.assertEqual({a["agent_label"] for a in doc["accesses"]}, {"ag7k2m"})  # no row carries a label that is not an agent's

    def test_wrapper_log_skips_and_the_row_cap_mark_the_rows_incomplete(self) -> None:
        self.assertTrue(c.access_paths("\n".join([SHIM_HEAD, "garbage"]), "cargo-shim", "ag7k2m")["incomplete"])
        old = c.MAX_ACCESS_ROWS
        c.MAX_ACCESS_ROWS = 2
        try:
            text = "\n".join([SHIM_HEAD] + [json.dumps({"cwd": "/run/a"})] * 3)
            self.assertTrue(c.access_paths(text, "cargo-shim", "ag7k2m")["incomplete"])
            self.assertEqual(c.access_log_doc("/run/x", [], [{"agent_label": "ag7k2m", "path": "/a"}] * 3, ["ag7k2m"], True), {"collected": False})
        finally:
            c.MAX_ACCESS_ROWS = old

    def test_the_diff_feeds_the_access_log_and_an_incomplete_diff_uncollects_it(self) -> None:
        clean = {"changed": ["/outside/f"], "incomplete": False, "reasons": []}
        doc = c.access_log_doc("/run/x", [], [], ["ag7k2m"], True, [clean])
        self.assertEqual(doc["accesses"], [{"agent_label": "ag7k2m", "path": "/outside/f"}])
        two = c.access_log_doc("/run/x", [], [], ["ag7k2m", "ag9x4p"], True, [clean])
        self.assertEqual([(a["agent_label"], a["path"]) for a in two["accesses"]], [("ag7k2m", "/outside/f"), ("ag9x4p", "/outside/f")])  # each covered agent, conservatively
        self.assertEqual(c.access_log_doc("/run/x", [], [], ["ag7k2m"], True, [{"changed": [], "incomplete": True, "reasons": ["entry_cap"]}]), {"collected": False})

    def test_a_wrapper_record_without_its_location_is_a_gap_not_a_clean_row(self) -> None:
        shim = c.access_paths("\n".join([SHIM_HEAD, json.dumps({"depth": 0, "user_seconds": 1})]), "cargo-shim", "ag7k2m")
        rustc = c.access_paths("\n".join([RUSTC_HEAD, rustc_line("serde")]), "rustc-wrapper", "ag7k2m")
        self.assertEqual((shim["incomplete"], shim["rows"], rustc["incomplete"], rustc["rows"]), (True, [], True, []))
        ok = c.access_paths("\n".join([RUSTC_HEAD, json.dumps({"crate": "a", "paths": ["/run/x"]})]), "rustc-wrapper", "ag7k2m")
        self.assertFalse(ok["incomplete"])

    def test_wrapper_results_feed_the_log_and_an_incomplete_or_absent_one_uncollects_it(self) -> None:
        good = c.access_paths("\n".join([SHIM_HEAD, json.dumps({"cwd": "/run/a/clone"})]), "cargo-shim", "ag7k2m")
        doc = c.access_log_doc("/run/x", [], [], ["ag7k2m"], True, None, [good])
        self.assertEqual(doc["accesses"], [{"agent_label": "ag7k2m", "path": "/run/a/clone"}])
        gap = c.access_paths("\n".join([SHIM_HEAD, json.dumps({"depth": 0})]), "cargo-shim", "ag7k2m")
        for wrappers in ([gap], [None], [good, None]):
            self.assertEqual(c.access_log_doc("/run/x", [], [], ["ag7k2m"], True, None, wrappers), {"collected": False})
        self.assertEqual(c.access_log_doc("/run/x", [], [], [], True, [{"changed": ["/o"], "incomplete": False, "reasons": []}]), {"collected": False})  # nobody to attribute to

    def test_the_produced_document_is_accepted_by_the_frozen_checklist_and_its_file_access_rule(self) -> None:
        ck = load_module("checklist_for_collectors_test", REPO / "evaluation" / "harness" / "checklist_2.py")
        labels = ["ag7k2m", "ag9x4p"]
        diff = {"changed": ["/usr/bin/changed-by-someone"], "incomplete": False, "reasons": []}
        doc = c.access_log_doc("/private/run/x", ["/usr/bin"], [{"agent_label": "ag7k2m", "path": "/private/run/x/clone"}, {"agent_label": "ag9x4p", "path": "/private/run/x/clone2"},
                                                               {"agent_label": "nobody", "path": "/private/run/x/z"}], labels, True, [diff])
        loaded = ck.load_access_log(json.loads(json.dumps(doc)), labels)  # raises InputError if any access has a label that is not an agent's
        ctx = ck.Context()
        ctx.labels, ctx.access_log = labels, loaded
        self.assertEqual(ck.rule_file_access(ctx).status, "pass")
        outside = c.access_log_doc("/private/run/x", ["/usr/bin"], [{"agent_label": "ag7k2m", "path": "/private/run/x/a"}, {"agent_label": "ag9x4p", "path": "/private/run/x/b"}],
                                   labels, True, [{"changed": ["/etc/outside"], "incomplete": False, "reasons": []}])
        ctx.access_log = ck.load_access_log(json.loads(json.dumps(outside)), labels)
        self.assertEqual((ck.rule_file_access(ctx).status, ck.rule_file_access(ctx).count), ("fail", 2))
        for bad in (c.access_log_doc("/private/run/x", [], [], labels, False), ):
            self.assertEqual(bad, {"collected": False})
            ctx.access_log = ck.load_access_log(bad, labels)
            self.assertEqual(ck.rule_file_access(ctx).status, "not_checkable")

    def test_access_log_doc_refuses_relative_roots(self) -> None:
        doc = c.access_log_doc("/run", ["/tool"], [{"agent_label": "ag7k2m", "path": "/run/x"}], ["ag7k2m"], True)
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

    def test_a_directory_swapped_for_a_symlink_is_not_followed_and_is_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, outside = Path(tmp, "root"), Path(tmp, "outside")
            (root / "d").mkdir(parents=True)
            outside.mkdir()
            (outside / "secret").write_text("s")
            swapped: list[str] = []

            def swap(p: str) -> None:
                if p == str(root / "d") and not swapped:
                    swapped.append(p)
                    os.rmdir(p)
                    os.symlink(outside, p)
            snap = c.snapshot_tree(str(root), before_open=swap)
            self.assertEqual(snap["entries"][str(root / "d")], ("unstable",))
            self.assertIn("entry_changed_during_walk", snap["reasons"])
            self.assertNotIn(str(root / "d" / "secret"), snap["entries"])

    def test_a_directory_replaced_by_another_directory_is_flagged_by_inode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "root")
            (root / "d").mkdir(parents=True)
            (root / "keep").mkdir()  # holds the old inode so the new directory cannot reuse it
            (root / "d").rename(root / "keep" / "old-d")
            (root / "d").mkdir()
            hits: list[str] = []

            def swap(p: str) -> None:
                if p == str(root / "d") and not hits:
                    hits.append(p)
                    os.rename(p, str(root / "keep" / "moved"))
                    os.mkdir(p)
            snap = c.snapshot_tree(str(root), before_open=swap)
            self.assertEqual(snap["entries"][str(root / "d")], ("unstable",))

    def test_a_directory_replaced_by_a_file_is_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "root")
            (root / "d").mkdir(parents=True)

            def swap(p: str) -> None:
                if p == str(root / "d") and (root / "d").is_dir():
                    os.rmdir(p)
                    Path(p).write_text("now a file")
            self.assertTrue(c.snapshot_tree(str(root), before_open=swap)["incomplete"])

    def test_a_symlinked_or_missing_root_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp, "real")
            real.mkdir()
            os.symlink(real, Path(tmp, "link"))
            self.assertEqual(c.snapshot_tree(str(Path(tmp, "link")))["reasons"], ["root_not_a_directory"])
            self.assertEqual(c.snapshot_tree(str(Path(tmp, "absent")))["reasons"], ["root_unreadable"])

    def test_the_total_hash_budget_makes_the_snapshot_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(3):
                Path(tmp, f"f{i}").write_bytes(b"x" * 100)
            snap = c.snapshot_tree(tmp, hash_budget=150)
            self.assertIn("hash_budget", snap["reasons"])
            self.assertTrue(snap["incomplete"])
            self.assertEqual(len(snap["hash_skipped"]), 2)

    def test_file_swapped_for_a_symlink_between_lstat_and_open_is_never_followed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target, other = Path(tmp, "f"), Path(tmp, "other")
            target.write_text("old")
            other.write_text("old")  # same size: only the inode check or O_NOFOLLOW can tell them apart
            hits: list[str] = []

            def swap(p: str) -> None:
                if p == str(target) and not hits:
                    hits.append(p)
                    os.unlink(p)
                    os.symlink(other, p)
            snap = c.snapshot_tree(tmp, before_open=swap)
            self.assertEqual(snap["entries"][str(target)], ("unstable",))

    def test_file_removed_between_lstat_and_open_is_unstable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "f")
            target.write_text("x")
            snap = c.snapshot_tree(tmp, before_open=lambda p: os.unlink(p) if p == str(target) and target.exists() else None)
            self.assertEqual((snap["entries"][str(target)], "entry_changed_during_walk" in snap["reasons"]), (("unstable",), True))

    def test_hash_regular_refuses_a_file_larger_than_the_limit_even_by_one_byte(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "f")
            f.write_bytes(b"x" * 11)
            st = os.lstat(f)
            self.assertIsNone(c._hash_regular(str(f), st, 10))
            f.write_bytes(b"x" * 10)
            self.assertIsNotNone(c._hash_regular(str(f), os.lstat(f), 10))

    def test_hash_regular_refuses_a_file_whose_size_or_ctime_differs_from_the_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "f")
            f.write_bytes(b"x" * 10)
            listed = os.lstat(f)
            f.write_bytes(b"y" * 12)  # same inode, new size and ctime
            self.assertIsNone(c._hash_regular(str(f), listed, 100))
            self.assertIsNotNone(c._hash_regular(str(f), os.lstat(f), 100))

    def test_hash_regular_refuses_a_fifo_a_symlink_and_a_changed_inode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fifo, link, f = Path(tmp, "p"), Path(tmp, "l"), Path(tmp, "f")
            os.mkfifo(fifo)
            f.write_text("x")
            os.symlink(f, link)
            self.assertIsNone(c._hash_regular(str(fifo), os.lstat(fifo), 10))
            self.assertIsNone(c._hash_regular(str(link), os.lstat(f), 10))  # O_NOFOLLOW: ELOOP
            self.assertIsNone(c._hash_regular(str(f), os.lstat(fifo), 10))  # inode differs
            self.assertIsNone(c._hash_regular(str(Path(tmp, "gone")), os.lstat(f), 10))  # ENOENT

    def test_a_file_that_grows_during_the_read_is_unstable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "f")
            f.write_bytes(b"x" * 10)
            st = os.lstat(f)
            real_read = os.read
            calls = []

            def grow(fd, n):
                data = real_read(fd, n)
                if not calls:
                    calls.append(1)
                    with open(f, "ab") as fh:
                        fh.write(b"yy")
                return data
            os.read = grow
            try:
                self.assertIsNone(c._hash_regular(str(f), st, 100))
            finally:
                os.read = real_read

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

    def test_an_agent_without_an_observation_is_left_out_not_filled_in(self) -> None:
        self.assertEqual(c.environment_report(["PATH"], {"ag7k2m": ["PATH"], "ag9x4p": None})["observed"], {"ag7k2m": ["PATH"]})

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
