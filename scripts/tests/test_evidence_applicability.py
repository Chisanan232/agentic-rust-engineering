"""Tests for skills/rust-engineering/scripts/evidence_applicability.py."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "rust-engineering" / "scripts" / "evidence_applicability.py"
spec = importlib.util.spec_from_file_location("evidence_applicability", SCRIPT)
ea = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ea)


def vreceipt(**over):
    v = {
        "schema": "are.verification-receipt/v1", "claim": "unit tests of core", "state": "PASS",
        "invocation": {"tool": "cargo", "args": ["test", "--locked"], "exit": 0},
        "counts": {"ran": 4, "passed": 4, "failed": 0},
        "evidence": [{"kind": "observed", "text": "test result: ok. 4 passed"}],
        "unverified_scope": [], "raw_output_ref": "logs/run-1.txt",
    }
    v.update(over)
    return v


def blob(o) -> bytes:
    return json.dumps(o, sort_keys=True).encode()


VERIFICATION = blob(vreceipt())
VHASH = hashlib.sha256(VERIFICATION).hexdigest()


def receipt():
    return {
        "schema": "are.build-receipt/v1", "agent_id": "a", "task_id": "t", "run_kind": "test",
        "source": {"commit": "a" * 40, "worktree_id": "w", "dirty": False},
        "toolchain": {"rustc_version": "rustc 1.90.0", "rustc_commit_hash": "b" * 40, "channel": "stable",
                      "host": "h", "target": "h"},
        "profile": "dev", "features": ["core/default"], "packages": ["core", "net"],
        "lockfile_sha256": "1" * 64, "build_flags_sha256": "2" * 64, "build_flags_recipe": "r/v1",
        "target_dir_id": "tgt", "cache": {"mode": "private_target", "reused": False},
        "verification": {"state": "PASS", "receipt_sha256": VHASH}, "unverified_scope": ["docs"],
    }


def task():
    return {
        "commit": "a" * 40, "dirty": False, "run_kind": "test", "lockfile_sha256": "1" * 64,
        "build_flags_sha256": "2" * 64, "build_flags_recipe": "r/v1", "profile": "dev",
        "toolchain": {"rustc_commit_hash": "b" * 40, "channel": "stable", "host": "h", "target": "h"},
        "features": ["core/default"], "packages": ["core"],
    }


def verdict(r=None, t=None, ver=VERIFICATION, prod=None):
    parsed = json.loads(ver) if ver is not None else None
    pp = json.loads(prod) if prod is not None else None
    return ea.decide(r or receipt(), t or task(), ver, parsed, prod, pp)


def codes(res):
    return {x["code"] for x in res["reasons"]}


def change(t, **kw):
    t["commit"] = "d" * 40
    t["changed_since_receipt"] = {"changed_packages": ["docs"], "receipt_closure": ["core", "net"],
                                  "closure_complete": True}
    t["changed_since_receipt"].update(kw)
    return t


class Verdicts(unittest.TestCase):
    def test_everything_matches(self):
        self.assertEqual(verdict(), {"verdict": "APPLICABLE", "reasons": [], "truncated": False})

    def test_without_verification_receipt_never_applicable(self):
        res = verdict(ver=None)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("verification_not_read", codes(res))

    def test_verification_hash_mismatch_is_invalid(self):
        res = verdict(ver=blob(vreceipt(claim="other")))
        self.assertEqual(res["verdict"], "INVALID")
        self.assertIn("verification_hash_mismatch", codes(res))

    def assert_verification(self, mutate, code):
        body = blob(vreceipt(**mutate)) if isinstance(mutate, dict) else mutate
        r = receipt()
        r["verification"]["receipt_sha256"] = hashlib.sha256(body).hexdigest()
        res = verdict(r=r, ver=body)
        self.assertEqual(res["verdict"], "INCOMPLETE", mutate)
        self.assertIn(code, codes(res), mutate)

    def test_verification_must_show_a_real_passing_run(self):
        self.assert_verification({"state": "FAIL"}, "verification_not_pass")
        self.assert_verification({"state": "EMPTY_SELECTION"}, "verification_empty_selection")
        self.assert_verification({"counts": {"ran": 0, "passed": 0, "failed": 0}}, "verification_empty_selection")
        self.assert_verification({"counts": {"ran": 3, "passed": 0, "failed": 0}}, "verification_empty_selection")
        self.assert_verification({"counts": {"ran": 3, "passed": 2, "failed": 1}}, "verification_empty_selection")
        self.assert_verification({"counts": {"ran": True, "passed": True, "failed": 0}}, "verification_empty_selection")
        self.assert_verification({"invocation": {"tool": "cargo", "args": [], "exit": 101}}, "verification_not_pass")
        self.assert_verification({"unverified_scope": ["integration"]}, "verification_not_pass")
        self.assert_verification({"evidence": [{"kind": "assumed", "text": "x"}]}, "verification_not_pass")
        self.assert_verification({"evidence": []}, "verification_not_pass")
        self.assert_verification({"raw_output_ref": ""}, "verification_not_pass")
        self.assert_verification({"schema": "other"}, "verification_not_pass")
        self.assert_verification(blob({"state": "PASS"}), "verification_not_pass")
        self.assert_verification(blob(["PASS"]), "verification_not_pass")
        self.assert_verification({"claim": None}, "verification_not_pass")
        self.assert_verification({"counts": {"ran": 1, "passed": 2, "failed": 0}}, "verification_empty_selection")
        self.assert_verification({"raw_output_ref": "x" * 501}, "verification_not_pass")
        self.assert_verification({"invocation": {"tool": "cargo", "args": [], "exit": 0.0}}, "verification_not_pass")

    def test_producer_state_not_pass(self):
        r = receipt()
        r["verification"]["state"] = "NOT_VERIFIED"
        res = verdict(r=r)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("producer_state_not_pass", codes(res))

    def test_each_identity_mismatch_is_stale(self):
        cases = {
            "lock_differs": lambda t: t.update(lockfile_sha256="9" * 64),
            "toolchain_differs": lambda t: t["toolchain"].update(rustc_commit_hash="c" * 40),
            "profile_differs": lambda t: t.update(profile="release"),
            "flags_differ": lambda t: t.update(build_flags_sha256="8" * 64),
            "features_differ": lambda t: t.update(features=["core/default", "core/tls"]),
        }
        for code, mutate in cases.items():
            t = task()
            mutate(t)
            res = verdict(t=t)
            self.assertEqual(res["verdict"], "STALE", code)
            self.assertIn(code, codes(res))

    def test_toolchain_channel_host_target_each_stale(self):
        for k, v in (("channel", "nightly"), ("host", "x"), ("target", "x")):
            t = task()
            t["toolchain"][k] = v
            self.assertEqual(verdict(t=t)["verdict"], "STALE", k)

    def test_different_flags_recipe_is_not_comparable(self):
        t = task()
        t["build_flags_recipe"] = "other/v2"
        t["build_flags_sha256"] = "8" * 64
        res = verdict(t=t)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("flags_recipe_differs", codes(res))
        self.assertNotIn("flags_differ", codes(res))

    def test_commit_differs_without_change_info_is_incomplete(self):
        t = task()
        t["commit"] = "d" * 40
        res = verdict(t=t)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("changed_since_unknown", codes(res))

    def test_commit_differs_outside_receipt_closure_is_applicable(self):
        self.assertEqual(verdict(t=change(task()))["verdict"], "APPLICABLE")

    def test_commit_differs_inside_receipt_closure_is_stale(self):
        for changed in (["net"], ["core"]):
            res = verdict(t=change(task(), changed_packages=changed))
            self.assertEqual(res["verdict"], "STALE", changed)
            self.assertIn("commit_impacted", codes(res))

    def test_dependency_of_a_receipt_package_is_inside_the_closure(self):
        res = verdict(t=change(task(), changed_packages=["util"], receipt_closure=["core", "net", "util"]))
        self.assertEqual(res["verdict"], "STALE")

    def test_changed_since_is_not_trusted_when_incomplete_or_dirty(self):
        bad = [dict(closure_complete=False), dict(changed_packages=[]), dict(receipt_closure="core")]
        for kw in bad:
            res = verdict(t=change(task(), **kw))
            self.assertEqual(res["verdict"], "INCOMPLETE", kw)
            self.assertIn("changed_since_unknown", codes(res))
        t = change(task())
        t["dirty"] = True
        t["diff_sha256"] = "7" * 64
        r = receipt()
        r["source"].update(dirty=True, diff_sha256="7" * 64)
        res = verdict(r=r, t=t)
        self.assertIn("changed_since_unknown", codes(res))
        self.assertNotEqual(res["verdict"], "APPLICABLE")

    def test_commit_must_be_hex(self):
        t = change(task())
        t["commit"] = "zz"
        res = verdict(t=t)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("task_missing", codes(res))

    def test_dirty_state_differences_are_stale(self):
        t = task()
        t["dirty"] = True
        t["diff_sha256"] = "7" * 64
        self.assertIn("source_state_differs", codes(verdict(t=t)))
        r = receipt()
        r["source"].update(dirty=True, diff_sha256="6" * 64)
        self.assertEqual(verdict(r=r)["verdict"], "STALE")
        r2 = receipt()
        r2["source"].update(dirty=True, diff_sha256="7" * 64)
        self.assertEqual(verdict(r=r2, t=t)["verdict"], "APPLICABLE")

    def test_submodule_difference_is_stale(self):
        t = task()
        t["submodules_sha256"] = "5" * 64
        self.assertIn("submodules_differ", codes(verdict(t=t)))

    def test_malformed_submodule_hash_is_not_trusted(self):
        r = receipt()
        r["source"]["submodules_sha256"] = 7
        self.assertEqual(verdict(r=r)["verdict"], "INVALID")
        t = task()
        t["submodules_sha256"] = 7
        self.assertEqual(verdict(t=t)["verdict"], "INCOMPLETE")

    def test_check_receipt_does_not_cover_test_claim(self):
        r = receipt()
        r["run_kind"] = "check"
        res = verdict(r=r)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("run_kind_not_covering", codes(res))
        t = task()
        t["run_kind"] = "check"
        self.assertEqual(verdict(t=t)["verdict"], "APPLICABLE")

    def test_packages_not_covered(self):
        t = task()
        t["packages"] = ["core", "cli"]
        res = verdict(t=t)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("packages_not_covered", codes(res))

    def test_claimed_package_in_unverified_scope(self):
        r = receipt()
        r["unverified_scope"] = ["core"]
        res = verdict(r=r)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("scope_unverified", codes(res))

    def test_stale_beats_incomplete(self):
        t = task()
        t["lockfile_sha256"] = "9" * 64
        t["packages"] = ["cli"]
        self.assertEqual(verdict(t=t)["verdict"], "STALE")

    def test_each_missing_current_field_is_incomplete(self):
        for k in ("commit", "dirty", "run_kind", "lockfile_sha256", "build_flags_sha256", "build_flags_recipe",
                  "profile", "toolchain", "features", "packages"):
            t = task()
            del t[k]
            res = verdict(t=t)
            self.assertEqual(res["verdict"], "INCOMPLETE", k)
            self.assertIn("task_missing", codes(res))

    def test_empty_current_packages_is_incomplete(self):
        t = task()
        t["packages"] = []
        self.assertEqual(verdict(t=t)["verdict"], "INCOMPLETE")

    def test_hostile_types_never_raise(self):
        for bad in ([], {}, 1, None, True):
            for path in (("toolchain", "channel"), ("cache", "mode"), ("run_kind",), ("source", "dirty")):
                r = receipt()
                holder = r
                for k in path[:-1]:
                    holder = holder[k]
                holder[path[-1]] = bad
                self.assertEqual(verdict(r=r)["verdict"], "INVALID", (bad, path))
            t = task()
            t["run_kind"] = bad
            t2 = task()
            t2["toolchain"]["channel"] = bad
            self.assertEqual(verdict(t=t)["verdict"], "INCOMPLETE", bad)
            self.assertEqual(verdict(t=t2)["verdict"], "INCOMPLETE", bad)


class Reuse(unittest.TestCase):
    def reused(self):
        producer = receipt()
        producer["task_id"] = "producer"
        body = blob(producer)
        r = receipt()
        r["cache"] = {"mode": "readonly_shared", "reused": True,
                      "producer_receipt_sha256": hashlib.sha256(body).hexdigest()}
        return r, producer, body

    def test_reused_without_producer_read_is_incomplete(self):
        r, _, _ = self.reused()
        res = verdict(r=r)
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("producer_not_read", codes(res))

    def test_reused_with_matching_producer_is_applicable(self):
        r, _, body = self.reused()
        self.assertEqual(verdict(r=r, prod=body)["verdict"], "APPLICABLE")

    def test_producer_hash_mismatch_is_invalid(self):
        r, producer, _ = self.reused()
        producer["agent_id"] = "forged"
        res = verdict(r=r, prod=blob(producer))
        self.assertEqual(res["verdict"], "INVALID")
        self.assertIn("producer_hash_mismatch", codes(res))

    def test_producer_with_other_identity_is_stale(self):
        r, producer, _ = self.reused()
        producer["lockfile_sha256"] = "9" * 64
        r["cache"]["producer_receipt_sha256"] = hashlib.sha256(blob(producer)).hexdigest()
        res = verdict(r=r, prod=blob(producer))
        self.assertEqual(res["verdict"], "STALE")
        self.assertIn("producer_identity_differs", codes(res))

    def test_producer_that_reused_is_not_followed(self):
        r, producer, _ = self.reused()
        producer["cache"] = {"mode": "remote", "reused": True, "producer_receipt_sha256": "3" * 64}
        r["cache"]["producer_receipt_sha256"] = hashlib.sha256(blob(producer)).hexdigest()
        res = verdict(r=r, prod=blob(producer))
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertIn("producer_reused", codes(res))

    def assert_producer_gap(self, mutate, code):
        r, producer, _ = self.reused()
        mutate(producer)
        r["cache"]["producer_receipt_sha256"] = hashlib.sha256(blob(producer)).hexdigest()
        res = verdict(r=r, prod=blob(producer))
        self.assertEqual(res["verdict"], "INCOMPLETE", code)
        self.assertIn(code, codes(res))

    def test_unrelated_but_valid_producer_is_not_enough(self):
        self.assert_producer_gap(lambda p: p.update(packages=["zzz"]), "producer_packages_not_covered")
        self.assert_producer_gap(lambda p: p.update(run_kind="check"), "producer_run_kind_not_covering")
        self.assert_producer_gap(lambda p: p.update(unverified_scope=["core"]), "producer_scope_unverified")
        self.assert_producer_gap(lambda p: p["verification"].update(state="FAIL"), "producer_not_pass")
        self.assert_producer_gap(lambda p: (p["verification"].update(state="NOT_VERIFIED")), "producer_not_pass")

    def test_malformed_producer_is_invalid(self):
        r, producer, _ = self.reused()
        del producer["packages"]
        r["cache"]["producer_receipt_sha256"] = hashlib.sha256(blob(producer)).hexdigest()
        self.assertEqual(verdict(r=r, prod=blob(producer))["verdict"], "INVALID")


class InvalidReceipts(unittest.TestCase):
    def assert_invalid(self, mutate, code):
        r = receipt()
        mutate(r)
        res = verdict(r=r)
        self.assertEqual(res["verdict"], "INVALID", code)
        self.assertIn(code, codes(res))

    def test_malformed(self):
        self.assert_invalid(lambda r: r.update(schema="x"), "receipt_schema")
        self.assert_invalid(lambda r: r["source"].update(commit="abc"), "receipt_source")
        self.assert_invalid(lambda r: r["source"].update(dirty=True), "receipt_dirty_without_diff")
        self.assert_invalid(lambda r: r["toolchain"].pop("rustc_commit_hash"), "receipt_toolchain")
        self.assert_invalid(lambda r: r.update(lockfile_sha256="zz"), "receipt_hash")
        self.assert_invalid(lambda r: r.pop("run_kind"), "receipt_run_kind")
        self.assert_invalid(lambda r: r.update(packages=[]), "receipt_packages")
        self.assert_invalid(lambda r: r.update(features=["a", "a"]), "receipt_features")
        self.assert_invalid(lambda r: r["cache"].update(reused=True), "receipt_reuse_without_producer")
        self.assert_invalid(lambda r: r["cache"].update(mode="magic"), "receipt_cache")
        self.assert_invalid(lambda r: r["verification"].update(state="MAYBE"), "receipt_verification_state")
        self.assert_invalid(lambda r: r["verification"].pop("receipt_sha256"), "receipt_verification")
        self.assert_invalid(lambda r: (r["verification"].update(state="NOT_RUN"), r.update(unverified_scope=[])),
                            "receipt_empty_scope_contradiction")

    def test_not_an_object(self):
        self.assertEqual(ea.decide([], task())["verdict"], "INVALID")

    def test_reason_list_is_bounded(self):
        res = ea.finish("STALE", [{"code": "x", "detail": "y"}] * 80)
        self.assertEqual(len(res["reasons"]), ea.MAX_REASONS)
        self.assertTrue(res["truncated"])


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *args], capture_output=True, text=True)

    def write(self, d, name, data):
        p = Path(d) / name
        p.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return str(p)

    def test_exit_codes_and_output(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.write(d, "r.json", receipt())
            t = self.write(d, "t.json", task())
            v = self.write(d, "v.json", VERIFICATION)
            ok = self.run_cli("--receipt", r, "--current", t, "--verification", v)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            out = json.loads(ok.stdout)
            self.assertEqual(out["verdict"], "APPLICABLE")
            self.assertEqual(out["verification_claim"], "unit tests of core")
            part = self.run_cli("--receipt", r, "--current", t)
            self.assertEqual(part.returncode, 1)
            self.assertEqual(json.loads(part.stdout)["verdict"], "INCOMPLETE")

    def test_reuse_through_the_cli(self):
        rr, producer, body = Reuse().reused()
        with tempfile.TemporaryDirectory() as d:
            r = self.write(d, "r.json", rr)
            t = self.write(d, "t.json", task())
            v = self.write(d, "v.json", VERIFICATION)
            p = self.write(d, "p.json", body)
            self.assertEqual(self.run_cli("--receipt", r, "--current", t, "--verification", v).returncode, 1)
            self.assertEqual(
                self.run_cli("--receipt", r, "--current", t, "--verification", v, "--producer", p).returncode, 0)

    def test_hostile_json_exits_cleanly(self):
        with tempfile.TemporaryDirectory() as d:
            t = self.write(d, "t.json", task())
            for name, body in (("listchan", receipt()), ("deep", b"[" * 100000), ("hugeint", b'{"a":' + b"9" * 5000 + b"}")):
                if isinstance(body, dict):
                    body["toolchain"]["channel"] = []
                    body["cache"]["mode"] = {}
                p = self.write(d, name + ".json", body)
                res = self.run_cli("--receipt", p, "--current", t)
                self.assertIn(res.returncode, (1, 2), name)
                self.assertNotIn("Traceback", res.stderr, name)

    def test_usage_and_environment_errors_exit_two(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.write(d, "r.json", receipt())
            self.assertEqual(self.run_cli().returncode, 2)
            self.assertEqual(self.run_cli("--receipt", r).returncode, 2)
            self.assertEqual(self.run_cli("--receipt", r, "--current", str(Path(d) / "missing.json")).returncode, 2)
            bad = self.write(d, "bad.json", b"{not json")
            self.assertEqual(self.run_cli("--receipt", bad, "--current", r).returncode, 2)
            dup = self.write(d, "dup.json", b'{"a":1,"a":2}')
            self.assertEqual(self.run_cli("--receipt", dup, "--current", r).returncode, 2)
            nan = self.write(d, "nan.json", b'{"a":NaN}')
            self.assertEqual(self.run_cli("--receipt", nan, "--current", r).returncode, 2)
            big = self.write(d, "big.json", b" " * (ea.MAX_BYTES + 1))
            self.assertEqual(self.run_cli("--receipt", big, "--current", r).returncode, 2)
            self.assertEqual(self.run_cli("--receipt", r, "--receipt", r, "--current", r).returncode, 2)

    def test_unparseable_verification_is_not_applicable(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.write(d, "r.json", receipt())
            t = self.write(d, "t.json", task())
            v = self.write(d, "v.json", b"not json")
            res = self.run_cli("--receipt", r, "--current", t, "--verification", v)
            self.assertEqual(res.returncode, 1)
            self.assertEqual(json.loads(res.stdout)["verdict"], "INVALID")


if __name__ == "__main__":
    unittest.main()
