"""Tests for skills/rust-engineering/scripts/cargo_tree_reader.py (synthetic input only)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "cargo_tree_reader.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cargo_tree"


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


def dup_versions(report: dict) -> dict:
    return {d["name"]: d["versions"] for d in report["duplicates"]["list"]}


class StateTest(unittest.TestCase):
    def test_a_complete_tree_with_exit_zero_is_parsed(self) -> None:
        self.assertEqual(run(fixture("simple.txt"))["state"], "PARSED")

    def test_no_state_is_ever_pass(self) -> None:
        for name in sorted(p.name for p in FIXTURES.iterdir()):
            for exit_code in (None, 0, 1):
                with self.subTest(name=name, exit=exit_code):
                    self.assertNotEqual(run(fixture(name), exit_code=exit_code)["state"], "PASS")

    def test_missing_exit_status_is_not_verified(self) -> None:
        self.assertEqual(run(fixture("simple.txt"), exit_code=None)["state"], "NOT_VERIFIED")

    def test_non_zero_exit_is_error(self) -> None:
        self.assertEqual(run(fixture("simple.txt"), exit_code=101)["state"], "ERROR")

    def test_empty_input_is_error(self) -> None:
        self.assertEqual(run(fixture("empty.txt"))["state"], "ERROR")

    def test_whitespace_only_input_is_error(self) -> None:
        self.assertEqual(run(b" \r\n\n\t\n")["state"], "ERROR")

    def test_a_cargo_error_line_is_error(self) -> None:
        self.assertEqual(run(fixture("error-output.txt"))["state"], "ERROR")

    def test_text_with_no_package_line_is_error(self) -> None:
        self.assertEqual(run(b"hello\nworld\n")["state"], "ERROR")

    def test_a_cargo_warning_line_is_counted_and_does_not_block(self) -> None:
        report = run(b"warning: unused manifest key\n" + fixture("simple.txt"))
        self.assertEqual((report["state"], report["cargo_messages"]["warnings"]), ("PARSED", 1))


class ToolMissingTest(unittest.TestCase):
    def test_tool_missing_without_input_is_not_run(self) -> None:
        report = json.loads(run_raw(None, "--tool-missing").stdout)
        self.assertEqual((report["state"], report["tool_missing"]), ("NOT_RUN", True))

    def test_tool_missing_with_empty_input_is_not_run_not_error(self) -> None:
        self.assertEqual(run(b"", "--tool-missing")["state"], "NOT_RUN")

    def test_tool_missing_with_an_unreadable_input_path_is_not_run(self) -> None:
        proc = run_raw(None, "--tool-missing", "--input", str(FIXTURES / "no-such-file.txt"))
        self.assertEqual(json.loads(proc.stdout)["state"], "NOT_RUN")

    def test_an_unreadable_input_path_without_the_flag_is_a_usage_error(self) -> None:
        proc = run_raw(None, "--input", str(FIXTURES / "no-such-file.txt"), check=False)
        self.assertEqual((proc.returncode, proc.stdout), (2, b""))

    def test_no_input_and_no_flag_is_a_usage_error(self) -> None:
        self.assertEqual(run_raw(None, check=False).returncode, 2)


class FactsTest(unittest.TestCase):
    def test_duplicate_versions_are_listed_per_name(self) -> None:
        report = run(fixture("simple.txt"))
        self.assertEqual(dup_versions(report), {"bytes": ["1.5.0", "1.6.0"], "rand": ["0.7.3", "0.8.5"], "rand_core": ["0.5.1", "0.6.4"]})

    def test_a_repeated_identical_version_is_not_a_duplicate(self) -> None:
        report = run(fixture("repeats.txt"))
        self.assertEqual((report["duplicates"]["names"], report["markers"]["repeat"]), (0, 1))

    def test_depth_and_roots_from_indent_prefix(self) -> None:
        report = run(fixture("simple.txt"))
        self.assertEqual((report["roots"], report["max_depth"], report["depth_histogram"]), (1, 2, {"0": 1, "1": 6, "2": 4}))

    def test_depth_prefix_gives_the_same_shape_as_indent(self) -> None:
        report = run(fixture("depth-prefix.txt"), "--prefix", "depth")
        self.assertEqual((report["state"], report["roots"], report["max_depth"], report["depth_histogram"]), ("PARSED", 1, 2, {"0": 1, "1": 2, "2": 2}))

    def test_none_prefix_reports_depth_as_null_not_zero(self) -> None:
        report = run(b"demo v0.1.0\nserde v1.0.0\nserde v1.1.0\n", "--prefix", "none")
        self.assertEqual((report["roots"], report["max_depth"], report["depth_histogram"], report["duplicates"]["names"]), (None, None, None, 1))

    def test_depth_text_read_as_indent_is_not_parsed(self) -> None:
        self.assertNotEqual(run(fixture("depth-prefix.txt"))["state"], "PARSED")

    def test_ascii_charset_matches_the_unicode_shape(self) -> None:
        report = run(fixture("ascii-charset.txt"))
        self.assertEqual((report["state"], report["roots"], report["max_depth"]), ("PARSED", 1, 2))

    def test_dependency_kinds_follow_the_section_headers(self) -> None:
        self.assertEqual(run(fixture("simple.txt"))["kinds"], {"build": 1, "dev": 3, "normal": 7})

    def test_feature_edges_are_counted_per_package(self) -> None:
        report = run(fixture("features-syn.txt"))["feature_edges"]
        self.assertEqual((report["count"], report["top"][0]), (11, {"package": "syn", "edges": 9}))

    def test_workspace_output_with_blank_separated_roots_counts_every_root(self) -> None:
        report = run(fixture("workspace-multiroot.txt"))
        self.assertEqual((report["state"], report["roots"], dup_versions(report)), ("PARSED", 3, {"serde": ["0.9.15", "1.0.200"]}))

    def test_proc_macro_marker_is_counted(self) -> None:
        self.assertEqual(run(fixture("simple.txt"))["markers"]["proc_macro"], 1)

    def test_the_command_is_echoed(self) -> None:
        self.assertEqual(run(fixture("simple.txt"), "--command", "cargo tree --offline --locked")["command"], "cargo tree --offline --locked")


class OsDifferenceTest(unittest.TestCase):
    def test_crlf_input_gives_the_same_facts_as_lf(self) -> None:
        lf = run(fixture("crlf.txt").replace(b"\r\n", b"\n"))
        crlf = run(fixture("crlf.txt"))
        for key in ("state", "lines", "packages", "roots", "max_depth", "kinds", "markers"):
            self.assertEqual(crlf[key], lf[key], key)

    def test_backslash_and_unc_paths_count_as_path_sources(self) -> None:
        self.assertEqual(run(fixture("windows-paths.txt"))["sources"]["path"], 3)

    def test_no_source_location_is_echoed(self) -> None:
        text = run_raw(fixture("windows-paths.txt"), "--exit", "0").stdout.decode()
        for fragment in ("C:", "share", "crates", "work"):
            self.assertNotIn(fragment, text)


class PartialInputTest(unittest.TestCase):
    def test_a_cut_last_line_is_not_verified_and_flagged(self) -> None:
        report = run(fixture("truncated.txt"))
        self.assertEqual((report["state"], report["input"]["last_line_unterminated"]), ("NOT_VERIFIED", True))

    def test_unrecognized_lines_are_counted_by_number_only(self) -> None:
        proc = run_raw(fixture("malformed.txt"), "--exit", "0")
        report = json.loads(proc.stdout)
        self.assertEqual((report["state"], report["malformed_lines"]), ("NOT_VERIFIED", {"count": 2, "line_numbers": [3, 4]}))
        self.assertNotIn(b"this is not a tree line", proc.stdout)

    def test_input_over_the_cap_is_cut_at_a_line_and_not_verified(self) -> None:
        data = fixture("simple.txt")
        report = run(data, "--max-input-bytes", "120")
        self.assertEqual((report["state"], report["input"]["cut_at_input_cap"], report["malformed_lines"]["count"], report["input"]["bytes"]), ("NOT_VERIFIED", True, 0, 120))

    def test_a_cap_smaller_than_the_first_line_leaves_nothing_to_read(self) -> None:
        self.assertEqual(run(fixture("simple.txt"), "--max-input-bytes", "5")["state"], "ERROR")


class BoundsTest(unittest.TestCase):
    @staticmethod
    def many_duplicates(n: int) -> bytes:
        lines = ["root v0.1.0"] + [f"├── pkg{i} v1.0.0\n├── pkg{i} v2.0.0" for i in range(n)]
        return ("\n".join(lines) + "\n").encode()

    def test_the_duplicate_list_is_bounded_with_an_omitted_count(self) -> None:
        dups = run(self.many_duplicates(50), "--max-items", "3")["duplicates"]
        self.assertEqual((dups["names"], len(dups["list"]), dups["omitted"]), (50, 3, 47))

    def test_the_report_never_exceeds_the_output_byte_cap(self) -> None:
        data = self.many_duplicates(2000)
        for cap in (65536, 4000, 1200, 400, 60, 32):
            with self.subTest(cap=cap):
                self.assertLessEqual(len(run_raw(data, "--exit", "0", "--max-output-bytes", str(cap)).stdout), cap)

    def test_a_tiny_cap_still_prints_the_state(self) -> None:
        out = json.loads(run_raw(self.many_duplicates(5), "--exit", "0", "--max-output-bytes", "32").stdout)
        self.assertIn("state", out)

    def test_scaling_down_is_marked_in_the_report(self) -> None:
        report = run(self.many_duplicates(2000), "--max-output-bytes", "3000")
        self.assertTrue(report["truncation"]["scaled_to_fit"])

    def test_a_huge_input_is_read_within_the_cap_and_quickly(self) -> None:
        data = ("root v0.1.0\n" + "├── dep v1.0.0\n" * 300000).encode()
        start = time.monotonic()
        report = run(data, "--max-input-bytes", "1000000")
        self.assertEqual((report["state"], report["input"]["cut_at_input_cap"]), ("NOT_VERIFIED", True))
        self.assertLess(time.monotonic() - start, 30)

    def test_distinct_packages_are_tracked_only_up_to_a_cap(self) -> None:
        data = ("root v0.1.0\n" + "".join(f"├── p{i} v1.0.0\n" for i in range(50100))).encode()
        report = run(data)
        self.assertEqual((report["state"], report["packages"]["untracked"] > 0), ("NOT_VERIFIED", True))

    def test_line_numbers_survive_a_long_run_of_blank_lines(self) -> None:
        data = b"root v0.1.0\n" + b"\n" * 200000 + b"nonsense\n"
        report = run(data)
        self.assertEqual((report["lines"], report["malformed_lines"]["line_numbers"]), (2, [200002]))

    def test_a_line_over_the_length_cap_is_unrecognized_not_parsed(self) -> None:
        report = run("root v0.1.0\n└── ".encode() + b"a" * 5000 + b" v1.0.0\n")
        self.assertEqual(report["malformed_lines"]["count"], 1)

    def test_adversarial_lines_finish_quickly(self) -> None:
        lines = [b"\xe2\x94\x82   " * 3000 + b"x", b"a" * 200000, b"[" * 100000, b"x v" + b"1" * 100000, b"x feature \"" + b"a" * 100000]
        start = time.monotonic()
        report = run(b"root v0.1.0\n" + b"\n".join(lines) + b"\n")
        self.assertEqual(report["malformed_lines"]["count"], len(lines))
        self.assertLess(time.monotonic() - start, 10)


class RedactionTest(unittest.TestCase):
    # Built from pieces so this file holds no home path or secret-shaped literal.
    HOME = "/Use" + "rs/alice/proj"
    SECRET = "pass" + "word=hunter2hunter2"

    def test_a_home_path_in_the_command_is_redacted(self) -> None:
        text = run_raw(fixture("simple.txt"), "--exit", "0", "--command", f"cd {self.HOME} && cargo tree").stdout.decode()
        self.assertNotIn("alice", text)
        self.assertIn("<home>", text)

    def test_a_secret_astride_the_text_cap_is_redacted_before_it_is_cut(self) -> None:
        command = "x" * 30 + " " + self.SECRET
        text = run_raw(fixture("simple.txt"), "--exit", "0", "--command", command, "--max-text", "40").stdout.decode()
        self.assertNotIn("hunter", text)
        self.assertNotIn("pass" + "word", text.replace("[REDACTED]", ""))

    def test_the_extra_home_flag_is_redacted(self) -> None:
        text = run_raw(fixture("simple.txt"), "--exit", "0", "--command", "cd /opt/ci-agent-7/x", "--home", "/opt/ci-agent-7").stdout.decode()
        self.assertNotIn("ci-agent-7", text)


if __name__ == "__main__":
    unittest.main()
