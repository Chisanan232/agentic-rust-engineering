"""Tests for skills/rust-engineering/scripts/cargo_timings_reader.py (synthetic input only)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "cargo_timings_reader.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cargo_timings"
NOT_VERIFIED_DURATIONS = {"available": False, "note": "no documented machine-readable timing format; HTML report is human-only", "state": "NOT_VERIFIED"}


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def run_raw(data: bytes | None, *flags: str, check: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-I", str(SCRIPT), *flags]
    if data is not None:
        cmd += ["--input", "-"]
    proc = subprocess.run(cmd, input=data, capture_output=True, check=False, timeout=120)
    if check:
        assert proc.returncode == 0, proc.stderr.decode()
    return proc


def run(data: bytes | None, *flags: str, exit_code: int | None = 0) -> dict:
    extra = list(flags) + (["--exit", str(exit_code)] if exit_code is not None else [])
    return json.loads(run_raw(data, *extra).stdout)


def graph(units: list, roots: list | None = None, version: int = 1) -> bytes:
    return json.dumps({"version": version, "units": units, "roots": [0] if roots is None else roots}).encode()


def unit(pkg: str = "p 1.0.0", mode: str = "build", features: list | None = None, deps: list | None = None, **extra) -> dict:
    base = {"pkg_id": pkg, "target": {"kind": ["lib"], "name": "p"}, "profile": {"name": "dev"}, "platform": None, "mode": mode, "features": features or [], "dependencies": deps or []}
    return {**base, **extra}


class StateTest(unittest.TestCase):
    def test_a_unit_graph_with_exit_zero_is_parsed(self) -> None:
        self.assertEqual(run(fixture("unit-graph.json"))["state"], "PARSED")

    def test_no_state_is_ever_pass(self) -> None:
        for name in sorted(p.name for p in FIXTURES.iterdir()):
            for exit_code in (None, 0, 1):
                with self.subTest(name=name, exit=exit_code):
                    self.assertNotEqual(run(fixture(name), exit_code=exit_code)["state"], "PASS")

    def test_durations_are_not_verified_in_every_state(self) -> None:
        for name in sorted(p.name for p in FIXTURES.iterdir()):
            with self.subTest(name=name):
                self.assertEqual(run(fixture(name))["durations"], NOT_VERIFIED_DURATIONS)

    def test_durations_are_not_verified_even_with_the_tool_missing(self) -> None:
        self.assertEqual(json.loads(run_raw(None, "--tool-missing").stdout)["durations"]["state"], "NOT_VERIFIED")

    def test_missing_exit_status_is_not_verified(self) -> None:
        self.assertEqual(run(fixture("unit-graph.json"), exit_code=None)["state"], "NOT_VERIFIED")

    def test_non_zero_exit_is_error(self) -> None:
        self.assertEqual(run(fixture("unit-graph.json"), exit_code=101)["state"], "ERROR")

    def test_empty_input_is_error(self) -> None:
        self.assertEqual(run(fixture("empty.json"))["state"], "ERROR")

    def test_truncated_json_is_error(self) -> None:
        self.assertEqual(run(fixture("unit-graph-truncated.json"))["state"], "ERROR")

    def test_json_that_is_not_a_unit_graph_is_error(self) -> None:
        for body in (b"[]", b'{"reason":"timing-info"}', b'{"version":1,"units":{},"roots":[]}', b'{"version":"1","units":[],"roots":[]}'):
            with self.subTest(body=body):
                self.assertEqual(run(body)["state"], "ERROR")

    def test_deeply_nested_json_is_error_not_a_crash(self) -> None:
        self.assertEqual(run(b"[" * 200000 + b"]" * 200000)["state"], "ERROR")

    def test_another_unit_graph_version_is_not_verified(self) -> None:
        self.assertEqual(run(graph([unit()], version=2))["state"], "NOT_VERIFIED")

    def test_a_graph_with_no_units_is_not_verified(self) -> None:
        self.assertEqual(run(graph([], roots=[]))["state"], "NOT_VERIFIED")

    def test_a_unit_missing_a_needed_field_is_unusable_and_not_verified(self) -> None:
        report = run(graph([unit(), {"pkg_id": "x"}]))
        self.assertEqual((report["state"], report["unit_graph"]["unusable_units"]), ("NOT_VERIFIED", 1))

    def test_a_dependency_index_out_of_range_is_not_verified(self) -> None:
        report = run(graph([unit(deps=[{"index": 5}])]))
        self.assertEqual((report["state"], report["unit_graph"]["invalid_indices"]), ("NOT_VERIFIED", 1))

    def test_a_root_index_out_of_range_is_not_verified(self) -> None:
        self.assertEqual(run(graph([unit()], roots=[3]))["state"], "NOT_VERIFIED")


class HtmlTest(unittest.TestCase):
    def test_the_html_report_is_not_verified_and_not_parsed(self) -> None:
        report = run(fixture("timings.html"))
        self.assertEqual((report["state"], report["input"]["kind"]), ("NOT_VERIFIED", "html"))
        self.assertEqual(report["unit_graph"]["units"], 0)

    def test_html_content_is_never_echoed(self) -> None:
        self.assertNotIn(b"Cargo Build Timings", run_raw(fixture("timings.html"), "--exit", "0").stdout)

    def test_html_is_recognized_from_content_after_whitespace_and_a_bom(self) -> None:
        self.assertEqual(run(b"\xef\xbb\xbf \r\n<HTML><body></body></HTML>")["input"]["kind"], "html")


class ToolMissingTest(unittest.TestCase):
    def test_tool_missing_without_input_is_not_run(self) -> None:
        report = json.loads(run_raw(None, "--tool-missing").stdout)
        self.assertEqual((report["state"], report["tool_missing"]), ("NOT_RUN", True))

    def test_tool_missing_with_empty_input_is_not_run(self) -> None:
        self.assertEqual(run(b"", "--tool-missing")["state"], "NOT_RUN")

    def test_an_unreadable_path_without_the_flag_is_a_usage_error(self) -> None:
        proc = run_raw(None, "--input", str(FIXTURES / "none.json"), check=False)
        self.assertEqual((proc.returncode, proc.stdout), (2, b""))


class FactsTest(unittest.TestCase):
    def test_units_edges_and_roots_are_counted(self) -> None:
        g = run(fixture("unit-graph.json"))["unit_graph"]
        self.assertEqual((g["version"], g["units"], g["roots"], g["dependency_edges"]), (1, 3, 1, 1))

    def test_modes_kinds_profiles_and_platforms_are_counted(self) -> None:
        g = run(fixture("unit-graph.json"))["unit_graph"]
        self.assertEqual((g["by_mode"], g["by_target_kind"], g["by_profile"], g["by_platform"]), ({"build": 3}, {"lib": 3}, {"dev": 3}, {"host": 2, "x86_64-unknown-linux-gnu": 1}))

    def test_one_unit_built_with_different_features_is_reported(self) -> None:
        built = run(fixture("unit-graph-features-differ.json"))["unit_graph"]["built_with_different_features"]
        self.assertEqual((built["count"], built["list"]), (1, [{"pkg_id": "dep 1.0.0 (registry+https://example.invalid/index)", "variants": 2}]))

    def test_the_same_package_for_different_platforms_is_not_a_feature_variant(self) -> None:
        self.assertEqual(run(fixture("unit-graph.json"))["unit_graph"]["built_with_different_features"]["count"], 0)

    def test_feature_order_does_not_create_a_variant(self) -> None:
        g = run(graph([unit(features=["a", "b"]), unit(features=["b", "a"])]))["unit_graph"]
        self.assertEqual(g["built_with_different_features"]["count"], 0)

    def test_units_with_features_and_std_units_are_counted(self) -> None:
        g = run(graph([unit(features=["a"]), unit(pkg="s 1.0.0", is_std=True)]))["unit_graph"]
        self.assertEqual((g["units_with_features"], g["std_units"]), (1, 1))

    def test_crlf_input_gives_the_same_facts(self) -> None:
        self.assertEqual(run(fixture("unit-graph-crlf.json"))["unit_graph"], run(fixture("unit-graph.json"))["unit_graph"])

    def test_the_command_is_echoed(self) -> None:
        self.assertEqual(run(fixture("unit-graph.json"), "--command", "cargo +nightly build --unit-graph")["command"], "cargo +nightly build --unit-graph")


class PathTest(unittest.TestCase):
    def test_source_paths_are_never_echoed(self) -> None:
        self.assertNotIn(b"src/lib.rs", run_raw(fixture("unit-graph.json"), "--exit", "0").stdout)

    def test_a_local_package_location_is_replaced(self) -> None:
        data = graph([unit(pkg="a 1.0.0 (path+file:///work/a)"), unit(pkg="a 1.0.0 (path+file:///work/a)", features=["x"])])
        text = run_raw(data, "--exit", "0").stdout.decode()
        self.assertIn("path+file://<path>", text)
        self.assertNotIn("/work/a", text)

    def test_a_windows_style_package_location_is_replaced(self) -> None:
        data = graph([unit(pkg="a 1.0.0 (path+file:///C:/work/a)"), unit(pkg="a 1.0.0 (path+file:///C:/work/a)", features=["x"])])
        self.assertNotIn("work", run_raw(data, "--exit", "0").stdout.decode())


class BoundsTest(unittest.TestCase):
    def test_input_over_the_cap_is_error(self) -> None:
        self.assertEqual(run(fixture("unit-graph.json"), "--max-input-bytes", "100")["state"], "ERROR")

    def test_distinct_mode_names_are_capped_with_an_other_bucket(self) -> None:
        g = run(graph([unit(mode=f"m{i}") for i in range(40)]))["unit_graph"]["by_mode"]
        self.assertEqual((len(g), g["(other)"]), (21, 20))

    def test_the_variant_list_is_bounded_with_an_omitted_count(self) -> None:
        units = [unit(pkg=f"p{i} 1.0.0", features=f) for i in range(30) for f in ([], ["x"])]
        built = run(graph(units), "--max-items", "4")["unit_graph"]["built_with_different_features"]
        self.assertEqual((built["count"], len(built["list"]), built["omitted"]), (30, 4, 26))

    def test_the_report_never_exceeds_the_output_byte_cap(self) -> None:
        data = graph([unit(pkg=f"p{i} 1.0.0", features=f) for i in range(3000) for f in ([], ["x"])])
        for cap in (65536, 3000, 800, 300, 60, 32):
            with self.subTest(cap=cap):
                self.assertLessEqual(len(run_raw(data, "--exit", "0", "--max-output-bytes", str(cap)).stdout), cap)

    def test_a_huge_graph_is_read_quickly(self) -> None:
        deps = [{"index": 0}]
        data = graph([unit(pkg=f"p{i} 1.0.0", deps=deps) for i in range(100000)])
        start = time.monotonic()
        report = run(data)
        self.assertEqual((report["state"], report["unit_graph"]["units"]), ("PARSED", 100000))
        self.assertLess(time.monotonic() - start, 60)


class RedactionTest(unittest.TestCase):
    HOME = "/Use" + "rs/alice/proj"
    SECRET = "pass" + "word=hunter2hunter2"

    def test_a_home_path_in_the_command_is_redacted(self) -> None:
        text = run_raw(fixture("unit-graph.json"), "--exit", "0", "--command", f"cd {self.HOME} && cargo build").stdout.decode()
        self.assertNotIn("alice", text)

    def test_a_secret_astride_the_text_cap_is_redacted_before_it_is_cut(self) -> None:
        command = "x" * 30 + " " + self.SECRET
        text = run_raw(fixture("unit-graph.json"), "--exit", "0", "--command", command, "--max-text", "40").stdout.decode()
        self.assertNotIn("hunter", text)

    def test_a_secret_in_a_package_id_is_redacted(self) -> None:
        pkg = "a 1.0.0 (git+https://user:" + "hunter2hunter2@example.invalid/r)"
        text = run_raw(graph([unit(pkg=pkg), unit(pkg=pkg, features=["x"])]), "--exit", "0").stdout.decode()
        self.assertNotIn("hunter", text)

    LEAK = "https://" + "u" * 50 + ":hunter2pw@h"

    def test_a_credential_in_a_mode_name_is_redacted_before_the_name_is_cut(self) -> None:
        text = run_raw(graph([unit(mode=self.LEAK)]), "--exit", "0").stdout.decode()
        self.assertNotIn("uuuuu", text)
        self.assertNotIn("hunter", text)

    def test_a_credential_in_a_profile_name_is_redacted_before_the_name_is_cut(self) -> None:
        data = graph([unit(profile={"name": self.LEAK})])
        self.assertNotIn("uuuuu", run_raw(data, "--exit", "0").stdout.decode())

    def test_a_credential_in_a_platform_is_redacted_before_the_name_is_cut(self) -> None:
        self.assertNotIn("uuuuu", run_raw(graph([unit(platform=self.LEAK)]), "--exit", "0").stdout.decode())

    def test_a_credential_in_a_target_kind_is_redacted_before_the_name_is_cut(self) -> None:
        data = graph([unit(target={"kind": [self.LEAK], "name": "p"})])
        self.assertNotIn("uuuuu", run_raw(data, "--exit", "0").stdout.decode())

    def test_a_long_plain_name_is_still_cut_for_display(self) -> None:
        mode = "m" * 200
        shown = run(graph([unit(mode=mode)]))["unit_graph"]["by_mode"]
        self.assertEqual([len(k) < 120 for k in shown], [True])


class DuplicateKeyTest(unittest.TestCase):
    def test_a_repeated_key_is_error(self) -> None:
        body = b'{"version":1,"version":2,"units":[],"roots":[]}'
        report = run(body)
        self.assertEqual(report["state"], "ERROR")
        self.assertIn("repeats an object key", report["reason"])

    def test_a_repeated_key_inside_a_unit_is_error(self) -> None:
        body = b'{"version":1,"units":[{"pkg_id":"a","pkg_id":"b"}],"roots":[]}'
        self.assertEqual(run(body)["state"], "ERROR")


if __name__ == "__main__":
    unittest.main()
