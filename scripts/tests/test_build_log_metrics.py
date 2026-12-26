"""build_log_metrics.py counts lines of saved Cargo logs and changes nothing.

Four fixtures are real captures (Cargo 1.99.1, `cargo build -v`: a lib crate first, again with nothing
changed and after an edit, and a lib+bin package; paths rewritten, Cargo's cache-cleanup lines dropped). They show the `Compiling`,
`Running`, `Fresh` and `Dirty` wording. The `Blocking` cases are written by hand from Cargo's documented
wording, class `synthetic`: they test the parser, not that Cargo prints exactly this.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "build_log_metrics.py"
FIXDIR = REPO / "scripts" / "tests" / "fixtures" / "build_log"
REAL = FIXDIR / "real-cargo-1.99.1-first-build.txt"
REAL_FRESH = FIXDIR / "real-cargo-1.99.1-second-build-fresh.txt"
REAL_DIRTY = FIXDIR / "real-cargo-1.99.1-after-edit-dirty.txt"
REAL_LIBBIN = FIXDIR / "real-cargo-1.99.1-lib-and-bin.txt"


def run(*argv: str) -> tuple[int, dict | None, str]:
    p = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *argv], capture_output=True, text=True, timeout=60)
    return p.returncode, (json.loads(p.stdout) if p.stdout else None), p.stderr


def running(name: str, meta: str) -> str:
    return f"     Running `/tc/bin/rustc --crate-name {name} --edition=2021 src/lib.rs -C metadata={meta} -C extra-filename=-x`\n"


class Logs(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))

    def log(self, name: str, text: str) -> str:
        p = self.root / name
        p.write_text(text)
        return str(p)

    def report(self, *logs: str) -> dict:
        args = []
        for i, path in enumerate(logs):
            args += ["--log", f"l{i}={path}"]
        code, out, err = run(*args)
        self.assertEqual(code, 0, err)
        assert out is not None
        return out

    def test_real_capture_gives_an_exact_identity_and_no_cache_rate(self) -> None:
        out = self.report(str(REAL))
        t = out["totals"]
        self.assertEqual((t["compiled_units"], t["identity"], t["duplicate_compilations"]), (1, "metadata", 0))
        self.assertIsNone(t["cache_hit_rate"])
        self.assertEqual(out["logs"][0]["state"], "PARSED")
        self.assertIsNone(out["logs"][0]["cache_hit_rate"])
        self.assertIsNone(out["logs"][0]["fresh_units"])

    def test_real_second_build_shows_fresh_and_a_full_hit_rate(self) -> None:
        log = self.report(str(REAL_FRESH))["logs"][0]
        self.assertEqual((log["compiled_units"], log["fresh_units"], log["cache_hit_rate"]), (0, 1, 1.0))

    def test_real_rebuild_after_an_edit_repeats_the_first_units_identity(self) -> None:
        out = self.report(str(REAL), str(REAL_FRESH), str(REAL_DIRTY))
        self.assertEqual(out["totals"]["identity"], "metadata")
        self.assertEqual([l["duplicate_compilations"] for l in out["logs"]], [0, 0, 1])
        self.assertEqual(out["totals"]["cache_hit_rate"], 1.0)

    def test_real_lib_and_bin_package_has_one_compiling_line_and_two_compiler_calls(self) -> None:
        log = self.report(str(REAL_LIBBIN))["logs"][0]
        self.assertEqual((log["compiled_units"], log["compiler_calls"], log["units_without_compiler_line"]), (1, 2, 0))

    def test_rebuilding_a_lib_and_bin_package_repeats_both_compiler_calls(self) -> None:
        out = self.report(str(REAL_LIBBIN), str(REAL_LIBBIN))
        self.assertEqual((out["totals"]["identity"], out["totals"]["duplicate_compilations"]), ("metadata", 2))

    def test_a_log_without_compiler_lines_has_unknown_not_zero_compiler_calls(self) -> None:
        out = self.report(self.log("x", "   Compiling a v1.0.0\n"))
        self.assertIsNone(out["logs"][0]["compiler_calls"])
        self.assertIsNone(out["totals"]["compiler_calls"])

    def test_a_compiler_line_of_an_unrelated_crate_is_ignored(self) -> None:
        text = "   Compiling a v1.0.0\n" + running("a", "aaaaaaaa11111111") + running("zzz", "dddddddd44444444")
        out = self.report(self.log("x", text))
        self.assertEqual((out["logs"][0]["compiler_calls"], out["logs"][0]["ignored_lines"]), (1, 1))

    def test_extra_calls_do_not_enter_the_approximate_rule_but_are_counted(self) -> None:
        text = "   Compiling a v1.0.0\n   Compiling b v1.0.0\n" + running("a", "aaaaaaaa11111111") + running("a", "eeeeeeee55555555")
        out = self.report(self.log("x", text), self.log("y", text))
        self.assertEqual(out["totals"]["identity"], "name_version")
        self.assertEqual((out["totals"]["compiler_calls"], out["totals"]["duplicate_compilations"]), (4, 2))

    def test_fresh_lines_give_a_cache_hit_rate(self) -> None:
        text = ("   Compiling a v1.0.0 (/w/a)\n" + running("a", "aaaaaaaa11111111")
                + "       Fresh b v2.0.0\n       Fresh c v3.0.0\n       Fresh d v4.0.0\n")
        t = self.report(self.log("x", text))["totals"]
        self.assertEqual((t["compiled_units"], t["fresh_units"], t["cache_hit_rate"]), (1, 3, 0.75))

    def test_same_unit_compiled_by_two_agents_is_a_duplicate(self) -> None:
        text = "   Compiling a v1.0.0 (/w/a)\n" + running("a", "aaaaaaaa11111111")
        out = self.report(self.log("x", text), self.log("y", text))
        self.assertEqual(out["totals"]["duplicate_compilations"], 1)
        self.assertEqual([l["duplicate_compilations"] for l in out["logs"]], [0, 1])

    def test_same_name_other_metadata_is_not_a_duplicate(self) -> None:
        a = "   Compiling a v1.0.0 (/w/a)\n" + running("a", "aaaaaaaa11111111")
        b = "   Compiling a v1.0.0 (/w/a)\n" + running("a", "bbbbbbbb22222222")
        self.assertEqual(self.report(self.log("x", a), self.log("y", b))["totals"]["duplicate_compilations"], 0)

    def test_without_running_lines_identity_is_approximate(self) -> None:
        text = "   Compiling a v1.0.0 (/w/a)\n"
        out = self.report(self.log("x", text), self.log("y", text))
        t = out["totals"]
        self.assertEqual((t["identity"], t["duplicate_compilations"]), ("name_version", 1))
        self.assertIn("approximate", t["note"])

    def test_hyphenated_package_matches_its_underscored_crate_name(self) -> None:
        text = "   Compiling my-crate v0.1.0 (/w/m)\n" + running("my_crate", "cccccccc33333333")
        self.assertEqual(self.report(self.log("x", text))["totals"]["identity"], "metadata")

    def test_lock_waits_are_counted_and_have_no_seconds(self) -> None:
        text = "    Blocking waiting for file lock on build directory\n" * 2 + "   Compiling a v1.0.0\n"
        t = self.report(self.log("x", text))["totals"]
        self.assertEqual(t["lock_wait_events"], 2)
        self.assertIsNone(t["lock_wait_seconds"])

    def test_ansi_codes_are_removed(self) -> None:
        text = "\x1b[1m\x1b[32m   Compiling\x1b[0m a v1.0.0 (/w/a)\n"
        self.assertEqual(self.report(self.log("x", text))["totals"]["compiled_units"], 1)

    def test_unrecognised_text_is_not_verified_not_pass(self) -> None:
        out = self.report(self.log("x", "hello\nworld\n"))
        self.assertEqual(out["logs"][0]["state"], "NOT_VERIFIED")
        self.assertEqual(out["logs"][0]["ignored_lines"], 2)

    def test_bad_inputs_are_errors_without_a_value(self) -> None:
        empty, big, nul = self.log("e", ""), self.log("b", "x" * 100), self.log("n", "a\x00b")
        link = self.root / "link"
        os.symlink(empty, link)
        code, out, _ = run("--log", f"e={empty}", "--log", f"b={big}", "--log", f"n={nul}", "--log", f"l={link}",
                           "--log", f"m={self.root / 'missing'}", "--max-bytes", "50")
        self.assertEqual(code, 0)
        assert out is not None
        self.assertEqual([l["state"] for l in out["logs"]], ["ERROR"] * 5)
        self.assertTrue(all("compiled_units" not in l for l in out["logs"]))

    def test_no_path_from_the_log_is_printed(self) -> None:
        text = "   Compiling a v1.0.0 (/secret/place)\n" + running("a", "aaaaaaaa11111111")
        code, out, _ = run("--log", f"x={self.log('x', text)}")
        self.assertEqual(code, 0)
        self.assertNotIn("/secret/place", json.dumps(out))

    def test_usage_errors_exit_2_with_no_report(self) -> None:
        for argv in ([], ["--log", "nolabel"], ["--log", "a=f", "--log", "a=g"], ["--log", "a=f", "--max-bytes", "0"], ["--bogus"]):
            code, out, _ = run(*argv)
            self.assertEqual((code, out), (2, None), argv)

    def test_totals_cache_rate_only_counts_logs_that_can_show_reuse(self) -> None:
        v = "   Compiling a v1.0.0\n" + running("a", "aaaaaaaa11111111") + "       Fresh b v1.0.0\n" * 3
        plain = "   Compiling c v1.0.0\n" * 10
        out = self.report(self.log("v", v), self.log("p", plain))
        self.assertEqual(out["logs"][0]["cache_hit_rate"], 0.75)
        self.assertEqual(out["totals"]["cache_hit_rate"], 0.75)

    def test_interleaved_parallel_compiles_keep_their_own_metadata(self) -> None:
        text = ("   Compiling a v1.0.0\n   Compiling b v1.0.0\n" + running("a", "aaaaaaaa11111111") + running("b", "bbbbbbbb22222222"))
        self.assertEqual(self.report(self.log("x", text), self.log("y", text))["totals"]["identity"], "metadata")
        self.assertEqual(self.report(self.log("x", text), self.log("y", text))["totals"]["duplicate_compilations"], 2)

    def test_non_ascii_digits_in_max_bytes_are_a_usage_error_not_a_crash(self) -> None:
        code, out, err = run("--log", f"a={REAL}", "--max-bytes", "\u00b2")
        self.assertEqual((code, out), (2, None), err)

    def test_an_over_long_line_is_ignored_even_when_it_would_match(self) -> None:
        text = "   Compiling a v1.0.0 (" + "x" * 70000 + ")\n   Compiling b v1.0.0\n"
        out = self.report(self.log("x", text))
        self.assertEqual((out["logs"][0]["compiled_units"], out["logs"][0]["ignored_lines"]), (1, 1))

    def test_a_huge_digit_string_in_max_bytes_is_a_usage_error(self) -> None:
        code, out, err = run("--log", f"a={REAL}", "--max-bytes", "9" * 5000)
        self.assertEqual((code, out), (2, None), err)

    def test_a_long_real_style_compiler_line_still_matches(self) -> None:
        long_running = running("a", "aaaaaaaa11111111").rstrip("\n")[:-1] + " --extern x=/t/libx.rlib" * 400 + "`\n"
        self.assertGreater(len(long_running), 4096)
        out = self.report(self.log("x", "   Compiling a v1.0.0\n" + long_running))
        self.assertEqual((out["totals"]["identity"], out["logs"][0]["units_without_compiler_line"]), ("metadata", 0))

    def test_units_without_a_compiler_line_are_counted_and_downgrade_identity(self) -> None:
        text = "   Compiling a v1.0.0\n" + running("a", "aaaaaaaa11111111") + "   Compiling b v1.0.0\n"
        out = self.report(self.log("x", text))
        self.assertEqual((out["totals"]["identity"], out["logs"][0]["units_without_compiler_line"]), ("name_version", 1))

    def test_cache_rate_note_says_it_is_an_upper_bound(self) -> None:
        out = self.report(self.log("x", "       Fresh a v1.0.0\n   Compiling b v1.0.0\n"))
        self.assertEqual(out["totals"]["cache_rate_logs"], 1)
        self.assertIn("upper bound", out["totals"]["cache_rate_note"])

    def test_a_file_that_is_not_utf8_is_an_error(self) -> None:
        p = self.root / "bin"
        p.write_bytes(b"   Compiling a v1.0.0\n\xff\xfe\n")
        code, out, _ = run("--log", f"x={p}")
        self.assertEqual(code, 0)
        assert out is not None
        self.assertEqual(out["logs"][0]["state"], "ERROR")

    def test_the_script_reads_a_file_only(self) -> None:
        tree = ast.parse(SCRIPT.read_text())
        banned_modules = {"subprocess", "socket", "urllib", "http", "time", "datetime", "shutil", "tempfile"}
        imported = {n.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for n in node.names}
        imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
        self.assertFalse(imported & banned_modules)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                mode = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "r"
                self.assertEqual(mode, "rb")


if __name__ == "__main__":
    unittest.main()
