"""Tests for skills/rust-engineering/scripts/cargo_diagnostics.py."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "cargo_diagnostics.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cargo_diagnostics"

spec = importlib.util.spec_from_file_location("cargo_diagnostics", SCRIPT)
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


GENERATED_NAMES = frozenset({"secret-in-message.jsonl"})
_generated_dir = tempfile.TemporaryDirectory()
GENERATED = Path(_generated_dir.name)


def secret_in_message_fixture() -> bytes:
    """The redaction fixture, assembled from pieces so no source line holds a secret shape.

    Tracking this stream as a file would put secret-shaped strings in the repository,
    so the test writes it to a temporary directory instead.
    """
    message = (
        "request failed with tok" + "en=Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9 and header Authorization: Bear" + "er abc123abc123abc123abc123"
    )
    rendered = (
        "error: fetch https://ci-user:hunter2pw@example.invalid/x using gh" + "p_A1b2C3d4E5f6G7h8I9j0A1b2C3d4E5f6G7h8I9j0"
        + " key AK" + "IAABCDEFGHIJKLMNOP\\n"
    )
    first = '{"reason":"compiler-artifact","package_id":"demo 0.1.0 (path+file:///ws/demo)","target":{"name":"demo","kind":["lib"]},"fresh":false}'
    second = (
        '{"reason": "compiler-message", "package_id": "demo 0.1.0 (path+file:///ws/demo)", "target": {"name": "demo", "kind": ["lib"]}, '
        '"message": {"$message_type": "diagnostic", "message": "' + message + '", "code": {"code": "E0308", "explanation": "..."}, '
        '"level": "error", "spans": [{"file_name": "src/lib.rs", "line_start": 7, "line_end": 7, "column_start": 18, "column_end": 23, '
        '"is_primary": true, "label": "expected `u32`, found `&str`", "text": []}, {"file_name": "src/lib.rs", "line_start": 6, '
        '"line_end": 6, "column_start": 12, "column_end": 15, "is_primary": false, "label": "expected due to this", "text": []}], '
        '"children": [], "rendered": "' + rendered + '"}}'
    )
    third = '{"reason":"build-finished","success":false}'
    return "\n".join((first, second, third)).encode() + b"\n"


def setUpModule() -> None:
    (GENERATED / "secret-in-message.jsonl").write_bytes(secret_in_message_fixture())


def tearDownModule() -> None:
    _generated_dir.cleanup()


def read(name: str) -> bytes:
    return ((GENERATED if name in GENERATED_NAMES else FIXTURES) / name).read_bytes()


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
        self.assertEqual({p.name for p in FIXTURES.iterdir()}, {t[0] for t in table} - GENERATED_NAMES)
        self.assertEqual({p.name for p in GENERATED.iterdir()}, GENERATED_NAMES)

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


class LevelsTest(unittest.TestCase):
    ERR = read("errors.jsonl")

    def test_default_is_l0_only(self) -> None:
        r = run(self.ERR, exit_code=101)
        self.assertEqual(r["level_reached"], 0)
        self.assertNotIn("L1", r)
        self.assertEqual(r["L0"]["counts_by_level"], {"error": 3, "warning": 1})
        self.assertFalse(r["L0"]["build_finished"]["success"])

    def test_l1_groups_by_code_with_ids(self) -> None:
        r = run(self.ERR, "--level", "1", exit_code=101)
        groups = {g["code"]: g for g in r["L1"]["groups"]}
        self.assertEqual(set(groups), {"E0308", "E0425", "unused_variables", "-"})
        self.assertEqual(groups["E0308"]["ids"], ["d2"])
        self.assertEqual(groups["-"]["first"], "aborting due to 2 previous errors")
        self.assertNotIn("L2", r)

    def test_l2_defaults_to_errors_with_primary_spans_only(self) -> None:
        r = run(self.ERR, "--level", "2", exit_code=101)
        shown = r["L2"]["diagnostics"]
        self.assertEqual([d["id"] for d in shown], ["d2", "d3", "d4"])
        spans = shown[0]["primary_spans"]
        self.assertEqual(len(spans), 1)
        self.assertEqual((spans[0]["file"], spans[0]["line"], spans[0]["column"]), ("src/lib.rs", 7, 18))
        self.assertIn("error[E0308]", shown[0]["rendered"])

    def test_l2_selects_by_code_and_by_id(self) -> None:
        r = run(self.ERR, "--level", "2", "--code", "unused_variables", "--id", "d3", exit_code=101)
        self.assertEqual([d["id"] for d in r["L2"]["diagnostics"]], ["d1", "d3"])

    def test_l3_returns_raw_only_for_named_ids(self) -> None:
        r = run(self.ERR, "--level", "3", "--id", "d3", "--id", "d99", exit_code=101)
        self.assertEqual(set(r["L3"]["raw"]), {"d3", "d99"})
        self.assertIsNone(r["L3"]["raw"]["d99"])
        self.assertEqual(r["L3"]["unknown_ids"], ["d99"])
        self.assertEqual(json.loads(r["L3"]["raw"]["d3"])["message"]["code"]["code"], "E0425")

    def test_l3_without_id_is_a_usage_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--input", "-", "--level", "3"],
            input=self.ERR, capture_output=True, check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, b"")


class BoundsTest(unittest.TestCase):
    def test_huge_message_is_cut_and_marked(self) -> None:
        r = run(read("huge-message.jsonl"), "--level", "2", "--max-text", "200", exit_code=101)
        d = r["L2"]["diagnostics"][0]
        self.assertIn("...[truncated", d["message"])
        self.assertIn("...[truncated", d["rendered"])
        self.assertLess(len(d["message"]), 300)

    def test_default_output_fits_the_byte_cap(self) -> None:
        out = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--input", str(FIXTURES / "huge-message.jsonl"), "--exit", "101",
             "--level", "3", "--id", "d1", "--max-output-bytes", "3000"],
            capture_output=True, check=True,
        ).stdout
        self.assertLessEqual(len(out), 3000)
        self.assertTrue(json.loads(out)["truncation"]["scaled_to_fit"])

    def test_cap_too_small_for_levels_keeps_l0_and_says_so(self) -> None:
        out = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--input", str(FIXTURES / "errors.jsonl"), "--exit", "101",
             "--level", "2", "--max-output-bytes", "1200"],
            capture_output=True, check=True,
        ).stdout
        r = json.loads(out)
        self.assertLessEqual(len(out), 1200)
        self.assertIn("L0", r)
        self.assertNotIn("L2", r)
        self.assertIn("omitted", r["truncation"]["note"])

    def test_tiny_cap_still_holds_and_keeps_the_state(self) -> None:
        for cap in (32, 64, 300):
            out = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "--input", str(FIXTURES / "errors.jsonl"), "--exit", "101",
                 "--level", "2", "--max-output-bytes", str(cap)],
                capture_output=True, check=True,
            ).stdout
            with self.subTest(cap=cap):
                self.assertLessEqual(len(out), cap)
                self.assertEqual(json.loads(out)["state"], "FAIL")

    def test_cap_below_the_floor_is_a_usage_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--input", "-", "--max-output-bytes", "8"],
            input=b"", capture_output=True, check=False,
        )
        self.assertEqual(proc.returncode, 2)

    def test_item_cap_counts_what_it_omits(self) -> None:
        data = b"".join(diag("warning", f"w{i}", f"code{i}") for i in range(30)) + FINISHED_OK
        r = run(data, "--level", "1", "--max-items", "5")
        self.assertEqual(len(r["L1"]["groups"]), 5)
        self.assertEqual(r["L1"]["groups_omitted"], 25)
        self.assertEqual(r["L0"]["counts_by_level"], {"warning": 30})

    def test_many_ids_in_one_group_are_counted(self) -> None:
        data = b"".join(diag("warning", "w", "same") for _ in range(12)) + FINISHED_OK
        g = run(data, "--level", "1", "--max-items", "4")["L1"]["groups"][0]
        self.assertEqual((g["count"], len(g["ids"]), g["ids_omitted"]), (12, 4, 8))


class RedactionTest(unittest.TestCase):
    # Built from pieces so this file holds no home path or secret-shaped literal.
    HOME_MAC = "/Use" + "rs/alice/proj/src/lib.rs"
    HOME_LINUX = "/ho" + "me/bob/.cargo/registry/x.rs"
    HOME_WIN = "C:\\Use" + "rs\\carol\\proj\\lib.rs"
    SECRETS = [
        "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1",
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "sk-" + "abcdefghijklmnopqrstuvwx",
        "xoxb-" + "1234567890-abcdefghij",
        "eyJhbGciOi.eyJzdWIiOiIx.c2lnbmF0dXJl",
        "hunter2pw",
        "Zq9Zq9Zq9Zq9",
    ]

    def report_text(self, data: bytes, *flags: str) -> str:
        return json.dumps(run(data, "--level", "3", "--id", "d1", *flags, exit_code=101))

    def test_fixture_secrets_never_reach_any_level(self) -> None:
        text = self.report_text(read("secret-in-message.jsonl"))
        for needle in self.SECRETS:
            self.assertNotIn(needle, text)
        self.assertNotIn("Bearer abc123", text)
        self.assertGreaterEqual(json.loads(text)["redactions"], 5)

    def test_home_paths_are_replaced_in_all_fields_and_raw(self) -> None:
        for path, user in ((self.HOME_MAC, "alice"), (self.HOME_LINUX, "bob"), (self.HOME_WIN, "carol")):
            with self.subTest(user):
                text = self.report_text(diag("error", "cannot read " + path, "E0432") + FINISHED_BAD)
                self.assertNotIn(user, text)
                self.assertIn("<home>", text)

    def test_extra_home_flag_is_redacted(self) -> None:
        data = diag("error", "see /opt/ci-agent-7/work/src/lib.rs") + FINISHED_BAD
        self.assertNotIn("ci-agent-7", self.report_text(data, "--home", "/opt/ci-agent-7"))

    def test_private_key_block_is_redacted(self) -> None:
        block = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEabc\n-----END " + "RSA PRIVATE KEY-----"
        text = self.report_text(diag("error", block) + FINISHED_BAD)
        self.assertNotIn("MIIEabc", text)

    def test_redaction_applies_to_dict_keys_and_other_levels(self) -> None:
        data = diag("error", "k", "tok" + "en=Zq9Zq9Zq9Zq9") + FINISHED_BAD
        text = json.dumps(run(data, "--level", "1", exit_code=101))
        self.assertNotIn("Zq9Zq9", text)

    def test_ordinary_text_is_left_alone(self) -> None:
        data = diag("error", "expected `u32`, found `&str` in module::path", "E0308") + FINISHED_BAD
        r = run(data, "--level", "2", exit_code=101)
        self.assertEqual(r["L2"]["diagnostics"][0]["message"], "expected `u32`, found `&str` in module::path")
        self.assertEqual(r["redactions"], 0)


class RedactBeforeCutTest(unittest.TestCase):
    TOKEN = "ghp_" + "Q1w2E3r4T5y6U7i8O9p0"  # secret-shaped, synthetic

    def straddling(self, cap_text: int) -> bytes:
        # The token starts a few characters before the cap, so a cut-then-scan order leaves "ghp_Q1w".
        pad = "x" * (cap_text - 7)
        return diag("error", pad + self.TOKEN + " tail", "E0001") + FINISHED_BAD

    def test_secret_straddling_the_text_cap_leaks_no_prefix(self) -> None:
        for cap in (100, 200, 413):
            with self.subTest(cap=cap):
                text = json.dumps(run(self.straddling(cap), "--level", "2", "--max-text", str(cap), exit_code=101))
                self.assertNotIn("ghp_", text)
                self.assertNotIn("Q1w2", text)

    def test_secret_straddling_the_l1_first_message_cap(self) -> None:
        text = json.dumps(run(self.straddling(100), "--level", "1", "--max-text", "100", exit_code=101))
        self.assertNotIn("ghp_", text)

    def test_secret_straddling_the_l3_raw_cap_leaks_no_prefix(self) -> None:
        for cap in range(20, 60, 7):
            with self.subTest(cap=cap):
                data = diag("error", "y" * 40 + self.TOKEN, "E0001") + FINISHED_BAD
                text = json.dumps(run(data, "--level", "3", "--id", "d1", "--max-text", str(cap), exit_code=101))
                self.assertNotIn("ghp_", text)

    def test_l3_raw_is_redacted_for_nested_and_escaped_values(self) -> None:
        msg = {"level": "error", "message": "m", "spans": [{"label": "see " + self.TOKEN, "file_name": "a.rs"}],
               "children": [{"message": "k " + self.TOKEN}], "rendered": "r\n" + self.TOKEN}
        data = json.dumps({"reason": "compiler-message", "message": msg}).encode() + b"\n" + FINISHED_BAD
        text = json.dumps(run(data, "--level", "3", "--id", "d1", exit_code=101))
        self.assertNotIn("Q1w2", text)
        self.assertNotIn("ghp_", text)


class QuotedAndSplitSecretsTest(unittest.TestCase):
    def text_for(self, message: str) -> str:
        return json.dumps(run(diag("error", message, "E0001") + FINISHED_BAD, "--level", "3", "--id", "d1", exit_code=101))

    def test_quoted_assignments_are_redacted_whole(self) -> None:
        cases = [
            'token="abc def ghi"',
            "api_key='k1 k2 k3'",
            '{"password": "pw one two"}',
            'config: \\"secret\\": \\"s1 s2 s3\\"',
            'Authorization: "Bearer zz yy xx"',
            'secret="never closed here',
            "db_password = spaced out",
        ]
        for case in cases:
            with self.subTest(case):
                out = self.text_for("before " + case + " after")
                for word in ("abc", "k1", "pw one", "s1", "zz", "never", "spaced"):
                    self.assertNotIn(word, out)
                self.assertIn("before", out)

    def test_pem_block_split_over_sibling_strings_is_redacted(self) -> None:
        begin = "-----BEGIN " + "RSA PRIVATE KEY-----"
        end = "-----END " + "RSA PRIVATE KEY-----"
        text = [{"text": "let a = 1;"}, {"text": begin}, {"text": "MIIEsplitbody1"}, {"text": "MIIEsplitbody2"}, {"text": end}, {"text": "let b = 2;"}]
        msg = {"level": "error", "message": "m", "code": None, "rendered": "r",
               "spans": [{"file_name": "a.rs", "is_primary": True, "text": text}]}
        data = json.dumps({"reason": "compiler-message", "message": msg}).encode() + b"\n" + FINISHED_BAD
        out = json.dumps(run(data, "--level", "3", "--id", "d1", exit_code=101))
        self.assertNotIn("MIIEsplit", out)
        self.assertIn("let a = 1;", out)
        self.assertIn("let b = 2;", out)

    def test_pem_block_split_over_a_plain_list_and_never_closed(self) -> None:
        begin = "-----BEGIN " + "PRIVATE KEY-----"
        msg = {"level": "error", "message": "m", "code": None, "rendered": "r", "children": [{"message": begin}, {"message": "MIIEopenbody"}]}
        data = json.dumps({"reason": "compiler-message", "message": msg}).encode() + b"\n" + FINISHED_BAD
        out = json.dumps(run(data, "--level", "3", "--id", "d1", exit_code=101))
        self.assertNotIn("MIIEopen", out)


class AdversarialInputTest(unittest.TestCase):
    def test_long_adversarial_lines_finish_quickly(self) -> None:
        import time

        begin = "-----BEGIN " + "RSA PRIVATE KEY-----"
        lines = ["a-" * 200_000, "password" * 40_000, "://" * 100_000, begin * 10_000, 'token=\\"' * 50_000,
                 "x" * 400_000 + "password", " " * 400_000 + "token=", "authorization" * 30_000, "ghp_" * 100_000]
        for line in lines:
            with self.subTest(line[:20]):
                started = time.monotonic()
                run(diag("error", line, "E0001") + FINISHED_BAD, "--level", "2", exit_code=101)
                self.assertLess(time.monotonic() - started, 20)


class DistinctNameCapTest(unittest.TestCase):
    def test_many_reasons_and_levels_are_bucketed_not_listed(self) -> None:
        lines = b"".join(json.dumps({"reason": f"r{i}-" + "z" * 500}).encode() + b"\n" for i in range(200))
        lines += b"".join(diag(f"lvl{i}", "m") for i in range(200))
        r = run(lines + diag("error", "e") + diag("warning", "w") + FINISHED_BAD, exit_code=101)
        l0 = r["L0"]
        self.assertLessEqual(len(l0["messages_by_reason"]), 21)
        self.assertEqual(sum(l0["messages_by_reason"].values()), 200 + 202 + 1)
        self.assertIn("(other)", l0["messages_by_reason"])
        self.assertTrue(all(len(k) < 100 for k in l0["messages_by_reason"]))
        self.assertLessEqual(len(l0["counts_by_level"]), 21)
        self.assertEqual(sum(l0["counts_by_level"].values()), 202)

    def test_error_and_warning_counts_survive_bucketing(self) -> None:
        many = b"".join(diag(f"lvl{i}", "m") for i in range(50))
        r = run(many + diag("error", "e") + diag("warning", "w") + FINISHED_BAD, exit_code=101)
        self.assertEqual((r["L0"]["errors"], r["L0"]["warnings"]), (1, 1))
        self.assertEqual(r["state"], "FAIL")

    def test_group_level_names_are_capped_too(self) -> None:
        data = b"".join(diag(f"lvl{i}", "m", "same") for i in range(60)) + FINISHED_OK
        g = run(data, "--level", "1")["L1"]["groups"][0]
        self.assertLessEqual(len(g["levels"]), 21)
        self.assertEqual(sum(g["levels"].values()), 60)


class RustAndSchemeSecretsTest(unittest.TestCase):
    def out(self, message: str) -> str:
        return json.dumps(run(diag("error", message, "E0001") + FINISHED_BAD, "--level", "3", "--id", "d1", exit_code=101))

    def test_rust_assignments_are_redacted(self) -> None:
        cases = [
            'const API_KEY: &str = "apik1 apik2";',
            'let token: String = "tok1 tok2";',
            'if password == "pw1 pw2" {',
            'if password != "pw3 pw4" {',
            'let secret = Some("sec1 sec2");',
            'let secret = String::from("sec3 sec4");',
            "let api_key: &'static str = 'ak5 ak6';",
        ]
        for case in cases:
            with self.subTest(case):
                out = self.out("note " + case)
                for word in ("apik", "tok1", "tok2", "pw1", "pw2", "pw3", "pw4", "sec1", "sec2", "sec3", "sec4", "ak5", "ak6"):
                    self.assertNotIn(word, out)

    def test_unclosed_quotes_redact_to_end_of_line(self) -> None:
        out = self.out('secret="never closed\nnext line stays')
        self.assertNotIn("never", out)
        self.assertNotIn("closed", out)
        self.assertIn("next line stays", out)
        self.assertNotIn("open1", self.out("password='open1 open2"))

    def test_authorization_forms(self) -> None:
        cases = ('Authorization: "Bearer zqa1 zqb2"', "Authorization: Bearer zqa1zqb2zqc3", "authorization = Basic zqdXNlcjpwdw== x",
                 'Authorization: "Bearer zqa1 zqb2')
        for case in cases:
            with self.subTest(case):
                out = self.out(case)
                for word in ("zqa1", "zqb2", "zqdXN"):
                    self.assertNotIn(word, out)

    def test_overlong_credentials_and_jwt_are_redacted_whole(self) -> None:
        long_url = "https://user:" + "p" * 9000 + "@example.invalid/x"
        long_jwt = "eyJ" + "a" * 9000 + ".bbbbbbbbbb.cccccccccc"
        for case in (long_url, long_jwt):
            with self.subTest(case[:12]):
                out = self.out("see " + case)
                self.assertNotIn("pppppppp", out)
                self.assertNotIn("aaaaaaaa", out)


class KeyCapRedactionTest(unittest.TestCase):
    def test_secret_straddling_the_name_cap_leaks_no_prefix(self) -> None:
        token = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0"
        reason = "r" * (cd.KEY_CHARS - 7) + token
        data = json.dumps({"reason": reason}).encode() + b"\n" + diag(("l" * (cd.KEY_CHARS - 7)) + token, "m") + FINISHED_BAD
        out = json.dumps(run(data, "--level", "1", exit_code=101))
        self.assertNotIn("ghp_", out)
        self.assertNotIn("Z9y8", out)

    def test_colliding_redacted_names_add_up(self) -> None:
        a = json.dumps({"reason": "tok" + "en=aaaa1"}).encode() + b"\n"
        b = json.dumps({"reason": "tok" + "en=bbbb2"}).encode() + b"\n"
        r = run(a + b + FINISHED_OK)
        self.assertEqual(sum(r["L0"]["messages_by_reason"].values()), 3)
        self.assertNotIn("aaaa1", json.dumps(r))


class UnclassifiableMessageTest(unittest.TestCase):
    def test_non_object_message_is_malformed_not_pass(self) -> None:
        data = b'{"reason":"compiler-message","message":"error: boom"}\n' + FINISHED_OK
        r = run(data)
        self.assertEqual(r["L0"]["malformed_lines"], 1)
        self.assertEqual(r["L0"]["malformed_line_numbers"], [1])
        self.assertEqual(r["state"], "NOT_VERIFIED")

    def test_unrecognised_level_is_malformed_not_pass(self) -> None:
        bad_levels = ["Error", "ERROR", "", "  ", "7", "err\u0000or"]
        for level in bad_levels:
            with self.subTest(level=level):
                msg = {"level": level, "message": "m", "code": None, "spans": [], "rendered": "m"}
                data = json.dumps({"reason": "compiler-message", "message": msg}).encode() + b"\n" + FINISHED_OK
                r = run(data)
                self.assertNotEqual(r["state"], "PASS")
                self.assertEqual(r["L0"]["malformed_lines"], 1)

    def test_missing_level_and_missing_message_are_malformed(self) -> None:
        for body in ({"reason": "compiler-message"}, {"reason": "compiler-message", "message": {"message": "m"}},
                     {"reason": "compiler-message", "message": {"level": 3}}):
            with self.subTest(body=body):
                r = run(json.dumps(body).encode() + b"\n" + FINISHED_OK)
                self.assertNotEqual(r["state"], "PASS")

    def test_unknown_lowercase_levels_stay_forward_compatible(self) -> None:
        for level in ("failure-note", "error: internal compiler error", "future level"):
            with self.subTest(level=level):
                r = run(diag(level, "m") + FINISHED_OK, exit_code=0 if not level.startswith("error") else 101)
                self.assertEqual(r["L0"]["malformed_lines"], 0)

    def test_internal_compiler_error_level_counts_as_error(self) -> None:
        r = run(diag("error: internal compiler error", "ice") + FINISHED_BAD, exit_code=101)
        self.assertEqual((r["state"], r["L0"]["errors"]), ("FAIL", 1))


class KnownSecretNamesTest(unittest.TestCase):
    def out(self, message: str) -> str:
        return json.dumps(run(diag("error", message, "E0001") + FINISHED_BAD, "--level", "3", "--id", "d1", exit_code=101))

    def test_each_known_name_is_redacted(self) -> None:
        cases = ["pwd=zqv1", 'passphrase: "zqv1 zqv2"', "credential = zqv1", 'credentials: "zqv1"', "auth=zqv1",
                 "auth_token: zqv1", "authentication = zqv1", "let pwd: String = \"zqv1\";", "DB_PWD=zqv1"]
        for case in cases:
            with self.subTest(case):
                self.assertNotIn("zqv", self.out("x " + case))

    def test_cookie_header_form_redacts_the_rest_of_the_line(self) -> None:
        out = self.out("Cookie: sid=zqv1; theme=zqv2\nnext line stays")
        self.assertNotIn("zqv", out)
        self.assertIn("next line stays", out)
        self.assertNotIn("zqv", self.out("Set-Cookie: session=zqv3; Path=/"))

    def test_names_that_merely_start_with_auth_are_left_alone(self) -> None:
        out = self.out("author: zqv1 and authority=zqv2")
        self.assertIn("zqv1", out)
        self.assertIn("zqv2", out)


if __name__ == "__main__":
    unittest.main()
