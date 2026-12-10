"""Tests for skills/rust-engineering/scripts/cargo_diagnostics.py."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "cargo_diagnostics.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cargo_diagnostics"

spec = importlib.util.spec_from_file_location("cargo_diagnostics", SCRIPT)
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


def read(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def run(data: bytes, *flags: str, exit_code: int | None = 0) -> dict:
    """Run the script as a user would and return its parsed report."""
    cmd = [sys.executable, "-I", str(SCRIPT), "--input", "-", *flags]
    if exit_code is not None:
        cmd += ["--exit", str(exit_code)]
    proc = subprocess.run(cmd, input=data, capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr.decode()
    return json.loads(proc.stdout)


def diag(level: str, message: str, code: str | None = None) -> bytes:
    msg = {"level": level, "message": message, "code": {"code": code} if code else None, "spans": [], "rendered": message}
    return json.dumps({"reason": "compiler-message", "message": msg}).encode() + b"\n"


FINISHED_OK = b'{"reason":"build-finished","success":true}\n'
FINISHED_BAD = b'{"reason":"build-finished","success":false}\n'


class StateTest(unittest.TestCase):
    def test_every_fixture_gives_the_expected_state(self) -> None:
        table = [
            ("clean-build.jsonl", 0, "PASS"),
            ("warnings-only.jsonl", 0, "PASS"),
            ("errors.jsonl", 101, "FAIL"),
            ("malformed-lines.jsonl", 0, "NOT_VERIFIED"),
            ("truncated-stream.jsonl", 101, "ERROR"),
            ("no-output.jsonl", 101, "ERROR"),
            ("huge-message.jsonl", 101, "FAIL"),
            ("secret-in-message.jsonl", 101, "FAIL"),
            ("timeout-marker.jsonl", 101, "ERROR"),
            ("cancelled-marker.jsonl", 101, "ERROR"),
        ]
        for name, code, state in table:
            with self.subTest(name):
                self.assertEqual(run(read(name), exit_code=code)["state"], state)
        self.assertEqual({p.name for p in FIXTURES.iterdir()}, {t[0] for t in table})

    def test_pass_needs_build_finished_success_and_exit_zero(self) -> None:
        clean = read("clean-build.jsonl")
        self.assertEqual(run(clean)["state"], "PASS")
        self.assertNotEqual(run(clean, exit_code=None)["state"], "PASS")
        for code in (1, 101, -9):
            self.assertNotEqual(run(clean, exit_code=code)["state"], "PASS")
        no_finish = clean.replace(FINISHED_OK, b"")
        self.assertEqual(run(no_finish)["state"], "ERROR")
        self.assertEqual(run(clean.replace(b"true", b"false"))["state"], "ERROR")

    def test_nonzero_exit_without_error_diagnostic_is_tool_failure(self) -> None:
        r = run(diag("warning", "w", "unused") + FINISHED_BAD, exit_code=101)
        self.assertEqual(r["state"], "ERROR")
        r = run(FINISHED_BAD, exit_code=1)
        self.assertEqual(r["state"], "ERROR")

    def test_contradictions_are_errors_not_pass_or_fail(self) -> None:
        self.assertEqual(run(diag("error", "e") + FINISHED_BAD, exit_code=0)["state"], "ERROR")
        self.assertEqual(run(FINISHED_OK, exit_code=101)["state"], "ERROR")

    def test_unknown_reasons_and_levels_are_counted_and_ignored(self) -> None:
        data = b'{"reason":"future-thing","x":1}\n' + diag("failure-note", "n") + FINISHED_OK
        r = run(data)
        self.assertEqual(r["state"], "PASS")
        self.assertEqual(r["L0"]["messages_by_reason"]["future-thing"], 1)
        self.assertEqual(r["L0"]["other_levels"], ["failure-note"])


class UnitTest(unittest.TestCase):
    def test_diagnostic_ids_are_stable(self) -> None:
        a = cd.Stream(read("errors.jsonl"), 1 << 20)
        b = cd.Stream(read("errors.jsonl"), 1 << 20)
        self.assertEqual([d["id"] for d in a.diagnostics], ["d1", "d2", "d3", "d4"])
        self.assertEqual([d["id"] for d in a.diagnostics], [d["id"] for d in b.diagnostics])


class StreamIntegrityTest(unittest.TestCase):
    def test_malformed_lines_are_counted_and_located(self) -> None:
        r = run(read("malformed-lines.jsonl"))
        self.assertEqual(r["L0"]["malformed_lines"], 2)
        self.assertEqual(r["L0"]["malformed_line_numbers"], [2, 3])
        self.assertEqual(r["L0"]["counts_by_level"], {"warning": 1})

    def test_non_object_json_is_malformed(self) -> None:
        r = run(b"42\n[]\n" + FINISHED_OK)
        self.assertEqual(r["L0"]["malformed_lines"], 2)
        self.assertEqual(r["state"], "NOT_VERIFIED")

    def test_invalid_utf8_line_is_malformed(self) -> None:
        r = run(b"\xff\xfe\n" + FINISHED_OK)
        self.assertEqual(r["L0"]["malformed_lines"], 1)

    def test_truncated_stream_is_error_even_if_cut_line_parses(self) -> None:
        r = run(FINISHED_OK.rstrip(b"\n"))
        self.assertEqual(r["state"], "ERROR")
        self.assertTrue(r["L0"]["truncated_stream"])

    def test_empty_and_blank_input_is_error(self) -> None:
        for data in (b"", b"\n\n  \n"):
            self.assertEqual(run(data)["state"], "ERROR")

    def test_in_stream_and_flag_interruption_are_error_even_with_clean_stream(self) -> None:
        clean = read("clean-build.jsonl")
        self.assertEqual(run(clean, "--interrupted", "timeout")["state"], "ERROR")
        marker = b'{"reason":"are-interrupted","kind":"cancelled"}\n'
        r = run(clean + marker)
        self.assertEqual(r["state"], "ERROR")
        self.assertEqual(r["L0"]["interrupted"], "cancelled")

    def test_input_over_cap_is_error(self) -> None:
        r = run(read("clean-build.jsonl"), "--max-input-bytes", "50")
        self.assertEqual(r["state"], "ERROR")
        self.assertIn("exceeds", r["reason"])

    def test_crlf_lines_parse(self) -> None:
        r = run(read("clean-build.jsonl").replace(b"\n", b"\r\n"))
        self.assertEqual(r["state"], "PASS")


if __name__ == "__main__":
    unittest.main()
