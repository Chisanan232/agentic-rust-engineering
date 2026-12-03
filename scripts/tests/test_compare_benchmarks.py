"""Tests for skills/rust-engineering/scripts/compare_benchmarks.py."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "rust-engineering" / "scripts" / "compare_benchmarks.py"
FIX = Path(__file__).resolve().parent / "fixtures" / "compare_benchmarks"
SCHEMA_FIX = REPO / "schemas" / "fixtures" / "benchmark" / "v1"
spec = importlib.util.spec_from_file_location("compare_benchmarks", SCRIPT)
cb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cb)
MAX_OUTPUT_BYTES = 4000
SWAP = {"IMPROVED": "REGRESSED", "REGRESSED": "IMPROVED"}


def run(a: Path, b: Path) -> tuple[int, str, str]:
    p = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), str(a), str(b)],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def inproc(a: Path, b: Path) -> str | None:
    """Verdict, or None when the tool refuses an input (exit 2)."""
    try:
        base, cand = cb.load(str(a)), cb.load(str(b))
        cb.check_record(base)
        cb.check_record(cand)
    except cb.Refused:
        return None
    return cb.build(base, cand)["comparison"]["verdict"]


def verdict(a: str, b: str) -> str:
    code, out, err = run(FIX / a, FIX / b)
    assert code == 0, err
    return json.loads(out)["comparison"]["verdict"]


class VerdictTest(unittest.TestCase):
    def test_fixture_verdicts(self) -> None:
        cases = {
            "improved.json": "IMPROVED",
            "regressed.json": "REGRESSED",
            "overlapping.json": "INCONCLUSIVE",
            "touching.json": "INCONCLUSIVE",
            "single-sample.json": "INCONCLUSIVE",
            "empty-samples.json": "INCOMPARABLE",
            "mixed-units.json": "INCOMPARABLE",
            "differing-environment.json": "INCOMPARABLE",
            "label-only-toolchain-difference.json": "IMPROVED",
            "hostile-text.json": "IMPROVED",
        }
        for name, expected in cases.items():
            with self.subTest(name):
                self.assertEqual(verdict("baseline.json", name), expected)

    def test_one_sample_is_always_inconclusive_even_when_far_apart(self) -> None:
        self.assertEqual(verdict("single-sample.json", "regressed.json"), "INCONCLUSIVE")
        self.assertEqual(verdict("single-sample.json", "single-sample.json"), "INCONCLUSIVE")

    def test_swapping_swaps_improved_and_regressed_and_keeps_the_rest(self) -> None:
        names = sorted(p.name for p in FIX.glob("*.json"))
        checked = 0
        for a in names:
            for b in names:
                ra, rb = inproc(FIX / a, FIX / b), inproc(FIX / b, FIX / a)
                self.assertEqual(ra is None, rb is None, (a, b))
                if ra is None:
                    continue
                checked += 1
                self.assertEqual(SWAP.get(ra, ra), rb, (a, b))
        self.assertGreater(checked, 50)

    def test_output_is_idempotent_and_bounded(self) -> None:
        first = run(FIX / "baseline.json", FIX / "improved.json")
        self.assertEqual(first, run(FIX / "baseline.json", FIX / "improved.json"))
        for name in ("huge-samples.json", "hostile-text.json", "differing-environment.json"):
            code, out, _ = run(FIX / name, FIX / "huge-samples.json")
            self.assertEqual(code, 0)
            self.assertLess(len(out), MAX_OUTPUT_BYTES, name)

    def test_output_shape(self) -> None:
        code, out, _ = run(FIX / "baseline.json", FIX / "improved.json")
        self.assertEqual(code, 0)
        o = json.loads(out)
        self.assertEqual(o["format_version"], 1)
        b = o["baseline"]
        self.assertEqual((b["sample_count"], b["min"], b["median"], b["max"], b["unit"], b["direction"]),
                         (3, 10.0, 11.0, 12.0, "seconds", "lower_is_better"))
        self.assertEqual(set(o["comparison"]), {"verdict", "reasons", "rule", "identity_fields", "scope"})
        self.assertIn("not a decision outcome", o["comparison"]["scope"])
        self.assertNotIn("percent", json.dumps(o["comparison"]["reasons"]))

    def test_incomparable_names_fields_never_values(self) -> None:
        _, out, _ = run(FIX / "baseline.json", FIX / "differing-environment.json")
        reasons = json.loads(out)["comparison"]["reasons"]
        self.assertEqual(reasons, [{"code": "identity_field_differs", "field": "environment.limits.jobs"}])

    def test_hostile_free_text_is_never_echoed(self) -> None:
        code, out, _ = run(FIX / "baseline.json", FIX / "hostile-text.json")
        self.assertEqual(code, 0)
        self.assertNotIn("IGNORE", out)
        self.assertNotIn("shell", out)
        self.assertIsNone(json.loads(out)["candidate"]["benchmark_id"])


class RefusalTest(unittest.TestCase):
    def test_hostile_inputs_are_rejected_with_exit_2_and_no_stdout(self) -> None:
        for name in ("nan-samples.json", "infinity-samples.json", "overflow-samples.json",
                     "boolean-samples.json", "duplicate-keys.json"):
            for pair in ((name, "baseline.json"), ("baseline.json", name)):
                with self.subTest(pair):
                    code, out, err = run(FIX / pair[0], FIX / pair[1])
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err)

    def test_usage_and_io_errors(self) -> None:
        p = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), "only-one"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        code, out, _ = run(FIX / "baseline.json", FIX / "does-not-exist.json")
        self.assertEqual((code, out), (2, ""))
        code, _, err = run(FIX / "baseline.json", FIX)
        self.assertEqual(code, 2)
        self.assertNotIn(str(REPO), err)

    def test_too_many_samples_and_oversized_file_are_rejected(self) -> None:
        rec = json.loads((FIX / "huge-samples.json").read_text())
        self.assertEqual(len(rec["samples"]), 1000)
        code, _, _ = run(FIX / "huge-samples.json", FIX / "huge-samples.json")
        self.assertEqual(code, 0)
        with tempfile.TemporaryDirectory() as d:
            over = Path(d) / "over.json"
            rec["samples"].append(1.0)
            over.write_text(json.dumps(rec))
            self.assertEqual(run(over, FIX / "baseline.json")[0], 2)
            big = Path(d) / "big.json"
            big.write_text(" " * (4 * 1024 * 1024 + 1))
            self.assertEqual(run(big, FIX / "baseline.json")[0], 2)

    def test_non_object_and_garbage_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            for text in ("[]", "null", "not json", "{" * 100000, '{"schema": "are.benchmark/v1"}'):
                p = Path(d) / "x.json"
                p.write_text(text)
                with self.subTest(text[:20]):
                    self.assertEqual(run(p, FIX / "baseline.json")[0], 2)

    def test_binary_input_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            p.write_bytes(b"\xff\xfe\x00")
            self.assertEqual(run(p, FIX / "baseline.json")[0], 2)


class SchemaFixtureTest(unittest.TestCase):
    def test_every_valid_schema_fixture_is_accepted(self) -> None:
        files = sorted((SCHEMA_FIX / "valid").glob("*.json"))
        self.assertGreater(len(files), 10)
        for f in files:
            with self.subTest(f.name):
                code, out, err = run(f, f)
                self.assertEqual(code, 0, err)
                self.assertIn(json.loads(out)["comparison"]["verdict"], {"INCONCLUSIVE", "INCOMPARABLE"})

    def test_no_invalid_schema_fixture_ever_yields_improved_or_regressed(self) -> None:
        files = sorted((SCHEMA_FIX / "invalid").glob("*.json"))
        self.assertGreater(len(files), 50)
        low = FIX / "improved.json"
        high = FIX / "regressed.json"
        others = (FIX / "improved.json", FIX / "regressed.json", SCHEMA_FIX / "valid" / "minimal.json")
        accepted = []
        for f in files:
            for other in others:
                for a, b in ((f, other), (other, f)):
                    with self.subTest(f"{f.name} vs {other.name}"):
                        v = inproc(a, b)
                        if v is not None:
                            accepted.append(f.name)
                            self.assertNotIn(v, {"IMPROVED", "REGRESSED"})
        # An empty sample list is the one schema-invalid shape the tool accepts: it reports INCOMPARABLE.
        self.assertEqual(set(accepted), {"samples-empty.json"})

    def test_invalid_fixtures_with_sample_defects_are_refused(self) -> None:
        for name in ("samples-negative", "samples-string", "samples-null", "samples-not-a-list",
                     "samples-too-many", "unit-unknown", "metric-unknown", "faster-field-not-allowed",
                     "verdict-field-not-allowed", "mean-field-not-allowed", "summary-field-not-allowed",
                     "bytes-metric-with-seconds-unit", "wrong-schema-const"):
            with self.subTest(name):
                code, out, _ = run(SCHEMA_FIX / "invalid" / f"{name}.json", FIX / "baseline.json")
                self.assertEqual((code, out), (2, ""))


if __name__ == "__main__":
    unittest.main()
