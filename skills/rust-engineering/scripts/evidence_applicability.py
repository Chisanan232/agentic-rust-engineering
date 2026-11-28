#!/usr/bin/env python3
"""Decide whether another agent's build receipt applies to the current task.

Optional, local, read-only, standard library only; no network, no tracker, no
scheduler. A build receipt (schema `are.build-receipt/v1`) is a claim by its
producer. This tool compares its identity fields with the identity of the
current task and prints one bounded JSON object:

  verdict  APPLICABLE | STALE | INCOMPLETE | INVALID
  reasons  list of {"code": ..., "detail": ...}

Precedence: INVALID > STALE > INCOMPLETE > APPLICABLE.
  INVALID     the receipt is malformed or contradicts itself.
  STALE       an identity field differs from the current task (source,
              dependency lock, toolchain, profile, flags, features).
  INCOMPLETE  something needed to decide is missing: current identity not
              given, packages or scope not covered, verification receipt not
              supplied or not PASS, reused artifacts without provenance.
  APPLICABLE  every checked field matches and the verification receipt was
              read, hashes to the value the build receipt names, and says PASS.

Without `--verification` the verdict can never be APPLICABLE: a PASS state in
the build receipt is only a claim until the receipt it names has been read.
This tool does not run builds and does not prove the producer told the truth;
`reused` and the hashes are producer-attested. Full schema validation is
`scripts/check_schemas.py` in the ARE repository.

Usage:
  evidence_applicability.py --receipt BUILD.json --current TASK.json
                            [--verification VERIFICATION.json]
                            [--producer PRODUCER_BUILD.json]

TASK.json fields (all required except `changed_since_receipt`, `diff_sha256`,
`submodules_sha256`):
  commit, dirty (bool; `diff_sha256` required when true), run_kind (the kind of
  run the claim relies on), submodules_sha256 (omit when none), lockfile_sha256,
  build_flags_sha256, build_flags_recipe, profile, toolchain {rustc_commit_hash,
  channel, host, target}, features [..] (resolved for the claim's package
  selection), packages [..] (non-empty: the exact package or target names the
  claim covers; each must be named in the receipt and none may be in its
  unverified_scope), and changed_since_receipt {changed_packages [..],
  receipt_closure [..], closure_complete true}, needed only when the commit
  differs and only when both trees are clean: `receipt_closure` is the receipt
  packages plus everything they transitively depend on, `changed_packages` every
  package with a changed path, and closure_complete=true asserts that
  workspace-level, config, toolchain, patch and build-input file changes were
  counted as changes to every package. Reuse is allowed only when the two sets
  are disjoint.

The verification receipt must be `are.verification-receipt/v1` with state PASS,
invocation exit 0, counts ran >= 1, passed >= 1 and failed = 0, an empty
unverified_scope, a raw_output_ref and observed evidence only; otherwise the
verdict is INCOMPLETE (a PASS with no tests run is not evidence). The tool does
not bind the receipt's `claim` text to your claim; read it (it is echoed as
`verification_claim`). If the build receipt says artifacts were reused, supply
`--producer`: the producer's build receipt must hash to the named value, show no
reuse itself, carry the same source, lock, toolchain, flags and features,
name every package of the receipt, cover its run kind, leave none of those
packages unverified, and itself report PASS (a gap otherwise).
Comparison is exact and case-sensitive. The run-kind table (test covers build and
check, build covers check, clippy covers check, bench covers build and check)
is this tool's own rule.

Exit: 0 APPLICABLE, 1 any other verdict, 2 usage or environment error.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys

MAX_BYTES = 1_000_000
MAX_REASONS = 50
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
CHANNELS = {"stable", "beta", "nightly", "other"}
KINDS = {"build", "check", "test", "clippy", "bench", "other"}
SUBSUMES = {"test": {"test", "build", "check"}, "build": {"build", "check"}, "clippy": {"clippy", "check"},
            "check": {"check"}, "bench": {"bench", "build", "check"}, "other": {"other"}}
HASH = HEX64
STATES = {"PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR"}
MODES = {"none", "private_target", "shared_target", "readonly_shared", "remote"}


class UsageError(Exception):
    pass


def read_bytes(path: str) -> bytes:
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError as exc:
        raise UsageError(f"cannot read {path}: {exc.strerror}") from None
    if len(data) > MAX_BYTES:
        raise UsageError(f"{path} exceeds {MAX_BYTES} bytes")
    return data


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def parse(data: bytes, name: str):
    def bad_const(_):
        raise ValueError("non-finite number")

    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_no_dups, parse_constant=bad_const)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise UsageError(f"{name} is not valid JSON (UTF-8, no duplicate keys)") from None


def in_set(v, allowed) -> bool:
    return isinstance(v, str) and v in allowed


def is_hex(v, pattern) -> bool:
    return isinstance(v, str) and pattern.match(v) is not None


def nonneg_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def is_str(v, maxlen=200):
    return isinstance(v, str) and 0 < len(v) <= maxlen and v.strip() != ""


def str_list(v, maxitems=500):
    return isinstance(v, list) and len(v) <= maxitems and all(is_str(x, 500) for x in v)


def check_receipt(r) -> list[dict]:
    """Structural checks only: enough to trust the fields this tool compares."""
    out: list[dict] = []

    def bad(code, detail):
        out.append({"code": code, "detail": detail})

    if not isinstance(r, dict):
        return [{"code": "receipt_not_object", "detail": "receipt must be a JSON object"}]
    if r.get("schema") != "are.build-receipt/v1":
        bad("receipt_schema", "schema must be are.build-receipt/v1")
    src = r.get("source")
    if not isinstance(src, dict) or not isinstance(src.get("commit"), str) or not HEX40.match(src["commit"]) \
            or not isinstance(src.get("dirty"), bool):
        bad("receipt_source", "source needs a 40-hex commit and a boolean dirty")
    elif src["dirty"] and not (isinstance(src.get("diff_sha256"), str) and HEX64.match(src["diff_sha256"])):
        bad("receipt_dirty_without_diff", "dirty source needs diff_sha256")
    if isinstance(src, dict) and "submodules_sha256" in src and not is_hex(src["submodules_sha256"], HEX64):
        bad("receipt_submodules", "submodules_sha256 must be a lowercase 64-hex SHA-256")
    tc = r.get("toolchain")
    if not isinstance(tc, dict) or not isinstance(tc.get("rustc_commit_hash"), str) \
            or not HEX40.match(tc["rustc_commit_hash"]) or not in_set(tc.get("channel"), CHANNELS) \
            or not is_str(tc.get("host")) or not is_str(tc.get("target")):
        bad("receipt_toolchain", "toolchain needs rustc_commit_hash, channel, host and target")
    for key in ("lockfile_sha256", "build_flags_sha256"):
        if not (isinstance(r.get(key), str) and HEX64.match(r[key])):
            bad("receipt_hash", f"{key} must be a lowercase 64-hex SHA-256")
    for key in ("build_flags_recipe", "profile"):
        if not is_str(r.get(key)):
            bad("receipt_field", f"{key} must be a non-blank string")
    if not in_set(r.get("run_kind"), KINDS):
        bad("receipt_run_kind", "run_kind is missing or unknown")
    if not str_list(r.get("features")) or len(set(r["features"])) != len(r["features"]):
        bad("receipt_features", "features must be a unique list of strings")
    if not str_list(r.get("packages")) or not r["packages"] or len(set(r["packages"])) != len(r["packages"]):
        bad("receipt_packages", "packages must be a non-empty unique list of strings")
    if not str_list(r.get("unverified_scope"), 100):
        bad("receipt_unverified_scope", "unverified_scope must be a list of strings")
    cache = r.get("cache")
    if not isinstance(cache, dict) or not in_set(cache.get("mode"), MODES) or not isinstance(cache.get("reused"), bool):
        bad("receipt_cache", "cache needs a known mode and a boolean reused")
    elif cache["reused"] and not (isinstance(cache.get("producer_receipt_sha256"), str)
                                  and HEX64.match(cache["producer_receipt_sha256"])):
        bad("receipt_reuse_without_producer", "reused artifacts need producer_receipt_sha256")
    ver = r.get("verification")
    if not isinstance(ver, dict) or not isinstance(ver.get("state"), str) \
            or not (isinstance(ver.get("receipt_sha256"), str) and HEX64.match(ver["receipt_sha256"])):
        bad("receipt_verification", "verification needs a state and receipt_sha256")
    elif ver["state"] not in STATES:
        bad("receipt_verification_state", "verification.state is not a known state")
    elif ver["state"] in ("NOT_VERIFIED", "NOT_RUN") and isinstance(r.get("unverified_scope"), list) \
            and not r["unverified_scope"]:
        bad("receipt_empty_scope_contradiction", "NOT_VERIFIED or NOT_RUN with an empty unverified_scope")
    return out


def check_task(t) -> list[dict]:
    """Missing current identity makes the verdict INCOMPLETE, never a guess."""
    out: list[dict] = []
    if not isinstance(t, dict):
        return [{"code": "task_not_object", "detail": "current task identity must be a JSON object"}]
    if not isinstance(t.get("dirty"), bool):
        out.append({"code": "task_missing", "detail": "current dirty flag not given"})
    elif t["dirty"] and not (isinstance(t.get("diff_sha256"), str) and HEX64.match(t["diff_sha256"])):
        out.append({"code": "task_missing", "detail": "current tree is dirty and diff_sha256 not given"})
    if not in_set(t.get("run_kind"), KINDS):
        out.append({"code": "task_missing", "detail": "current run_kind not given or unknown"})
    for k, pat in (("commit", HEX40), ("lockfile_sha256", HEX64), ("build_flags_sha256", HEX64)):
        if not is_hex(t.get(k), pat):
            out.append({"code": "task_missing", "detail": f"current {k} not given or not lowercase hex"})
    for k in ("build_flags_recipe", "profile"):
        if not is_str(t.get(k)):
            out.append({"code": "task_missing", "detail": f"current {k} not given"})
    if "submodules_sha256" in t and not is_hex(t["submodules_sha256"], HEX64):
        out.append({"code": "task_missing", "detail": "current submodules_sha256 is not lowercase 64-hex"})
    tc = t.get("toolchain")
    if not isinstance(tc, dict) or not is_hex(tc.get("rustc_commit_hash"), HEX40) \
            or not in_set(tc.get("channel"), CHANNELS) or not is_str(tc.get("host")) or not is_str(tc.get("target")):
        out.append({"code": "task_missing", "detail": "current toolchain not given or malformed"})
    if not str_list(t.get("features")):
        out.append({"code": "task_missing", "detail": "current features not given"})
    if not str_list(t.get("packages")) or not t["packages"]:
        out.append({"code": "task_missing", "detail": "current packages not given or empty"})
    return out


def compare(r: dict, t: dict, verification) -> tuple[list[dict], list[dict]]:
    stale: list[dict] = []
    incomplete: list[dict] = []

    def diff(code, detail):
        stale.append({"code": code, "detail": detail})

    def gap(code, detail):
        incomplete.append({"code": code, "detail": detail})

    rs = r["source"]
    if rs["commit"] != t["commit"]:
        ch = t.get("changed_since_receipt")
        usable = (isinstance(ch, dict) and str_list(ch.get("changed_packages")) and ch["changed_packages"]
                  and str_list(ch.get("receipt_closure")) and ch.get("closure_complete") is True
                  and rs["dirty"] is False and t["dirty"] is False)
        if not usable:
            gap("changed_since_unknown",
                "commit differs and a complete changed_since_receipt over clean trees was not given")
        else:
            hit = sorted(set(ch["changed_packages"]) & (set(ch["receipt_closure"]) | set(r["packages"])))
            if hit:
                diff("commit_impacted", "changed packages overlap the receipt closure: " + ", ".join(hit[:10]))
    if rs["dirty"] != t["dirty"] or (t["dirty"] and rs.get("diff_sha256") != t.get("diff_sha256")):
        diff("source_state_differs", "working-tree state differs (dirty flag or uncommitted diff hash)")
    if rs.get("submodules_sha256") != t.get("submodules_sha256"):
        diff("submodules_differ", "submodule state differs")
    if t["run_kind"] not in SUBSUMES.get(r["run_kind"], set()):
        gap("run_kind_not_covering", f"receipt run_kind {r['run_kind']} does not cover claimed {t['run_kind']}")
    if r["lockfile_sha256"] != t["lockfile_sha256"]:
        diff("lock_differs", "dependency lock hash differs")
    rt, tt = r["toolchain"], t["toolchain"]
    for k in ("rustc_commit_hash", "channel", "host", "target"):
        if rt[k] != tt[k]:
            diff("toolchain_differs", f"toolchain {k} differs")
    if r["profile"] != t["profile"]:
        diff("profile_differs", "profile differs")
    if r["build_flags_recipe"] != t["build_flags_recipe"]:
        gap("flags_recipe_differs", "flags hashes come from different recipes and are not comparable")
    elif r["build_flags_sha256"] != t["build_flags_sha256"]:
        diff("flags_differ", "build flags hash differs")
    if set(r["features"]) != set(t["features"]):
        diff("features_differ", "resolved feature set differs")
    missing = sorted(set(t["packages"]) - set(r["packages"]))
    if missing:
        gap("packages_not_covered", "receipt lacks: " + ", ".join(missing[:10]))
    scope = sorted(set(t["packages"]) & set(r["unverified_scope"]))
    if scope:
        gap("scope_unverified", "claimed but unverified by the producer: " + ", ".join(scope[:10]))
    if r["verification"]["state"] != "PASS":
        gap("producer_state_not_pass", "producer state is " + r["verification"]["state"])
    if verification is None:
        gap("verification_not_read", "no --verification receipt supplied; a PASS state is only a claim")
    return stale, incomplete


def verification_problem(v) -> dict | None:
    """Why a hash-bound verification receipt does not back a PASS, or None."""
    if not isinstance(v, dict) or v.get("schema") != "are.verification-receipt/v1":
        return {"code": "verification_not_pass", "detail": "verification receipt is not are.verification-receipt/v1"}
    if v.get("state") == "EMPTY_SELECTION":
        return {"code": "verification_empty_selection", "detail": "the verification selected no tests"}
    if not is_str(v.get("claim"), 1000):
        return {"code": "verification_not_pass", "detail": "verification receipt has no claim"}
    inv, counts, ev = v.get("invocation"), v.get("counts"), v.get("evidence")
    if v.get("state") != "PASS" or not isinstance(inv, dict) or not isinstance(inv.get("exit"), int) \
            or isinstance(inv.get("exit"), bool) or inv["exit"] != 0:
        return {"code": "verification_not_pass", "detail": "verification state is not PASS with exit 0"}
    if not isinstance(counts, dict) or not all(nonneg_int(counts.get(k)) for k in ("ran", "passed", "failed")) \
            or counts["ran"] < 1 or counts["passed"] < 1 or counts["failed"] != 0 or counts["passed"] > counts["ran"]:
        return {"code": "verification_empty_selection", "detail": "counts do not show at least one test run, passed, none failed"}
    if v.get("unverified_scope") != [] or not is_str(v.get("raw_output_ref"), 500) \
            or not isinstance(ev, list) or not ev \
            or not all(isinstance(e, dict) and e.get("kind") == "observed" for e in ev):
        return {"code": "verification_not_pass",
                "detail": "PASS needs empty unverified_scope, a raw_output_ref and observed evidence only"}
    return None


def check_verification(raw: bytes, parsed, r: dict) -> list[dict]:
    out: list[dict] = []
    if hashlib.sha256(raw).hexdigest() != r["verification"]["receipt_sha256"]:
        out.append({"code": "verification_hash_mismatch",
                    "detail": "verification receipt bytes do not hash to the value the build receipt names"})
    else:
        problem = verification_problem(parsed)
        if problem:
            out.append(problem)
    return out


def check_producer(raw, parsed, r: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """(invalid, stale, incomplete) for the receipt that filled the cache this receipt reused."""
    if raw is None:
        return [], [], [{"code": "producer_not_read",
                         "detail": "artifacts were reused; supply --producer to read the producing receipt"}]
    if hashlib.sha256(raw).hexdigest() != r["cache"]["producer_receipt_sha256"]:
        return [{"code": "producer_hash_mismatch", "detail": "producer receipt does not hash to the named value"}], [], []
    bad = check_receipt(parsed)
    if bad:
        return [{"code": "producer_invalid", "detail": "producer receipt is malformed: " + bad[0]["code"]}], [], []
    if parsed["cache"]["reused"]:
        return [], [], [{"code": "producer_reused", "detail": "producer itself reused artifacts; provenance chain not followed"}]
    gaps = []
    if not set(r["packages"]) <= set(parsed["packages"]):
        gaps.append({"code": "producer_packages_not_covered", "detail": "producer receipt does not name every package of the receipt"})
    if r["run_kind"] not in SUBSUMES.get(parsed["run_kind"], set()):
        gaps.append({"code": "producer_run_kind_not_covering", "detail": f"producer run_kind {parsed['run_kind']} does not cover {r['run_kind']}"})
    if set(r["packages"]) & set(parsed["unverified_scope"]):
        gaps.append({"code": "producer_scope_unverified", "detail": "producer left a package of the receipt unverified"})
    if parsed["verification"]["state"] != "PASS":
        gaps.append({"code": "producer_not_pass", "detail": "producer state is " + parsed["verification"]["state"]})
    stale = []
    pairs = (("commit", parsed["source"]["commit"], r["source"]["commit"]),
             ("dirty", (parsed["source"]["dirty"], parsed["source"].get("diff_sha256")),
              (r["source"]["dirty"], r["source"].get("diff_sha256"))),
             ("submodules", parsed["source"].get("submodules_sha256"), r["source"].get("submodules_sha256")),
             ("lock", parsed["lockfile_sha256"], r["lockfile_sha256"]),
             ("toolchain", parsed["toolchain"], r["toolchain"]), ("profile", parsed["profile"], r["profile"]),
             ("flags recipe", parsed["build_flags_recipe"], r["build_flags_recipe"]),
             ("flags", parsed["build_flags_sha256"], r["build_flags_sha256"]),
             ("features", set(parsed["features"]), set(r["features"])))
    for name, a, b in pairs:
        if a != b:
            stale.append({"code": "producer_identity_differs", "detail": f"producer {name} differs from the receipt"})
    return [], stale, gaps


def decide(receipt, task, ver_raw=None, ver_parsed=None, prod_raw=None, prod_parsed=None) -> dict:
    invalid = check_receipt(receipt)
    if invalid:
        return finish("INVALID", invalid)
    incomplete = check_task(task)
    if incomplete:
        return finish("INCOMPLETE", incomplete)
    stale, gaps = compare(receipt, task, ver_raw)
    if ver_raw is not None:
        v = check_verification(ver_raw, ver_parsed, receipt)
        # A verification receipt that does not hash to the named value contradicts the receipt.
        bad_hash = [x for x in v if x["code"] == "verification_hash_mismatch"]
        if bad_hash:
            return finish("INVALID", bad_hash)
        gaps += v
    if receipt["cache"]["reused"]:
        p_invalid, p_stale, p_gaps = check_producer(prod_raw, prod_parsed, receipt)
        if p_invalid:
            return finish("INVALID", p_invalid)
        stale += p_stale
        gaps += p_gaps
    if stale:
        return finish("STALE", stale + gaps)
    if gaps:
        return finish("INCOMPLETE", gaps)
    return finish("APPLICABLE", [])


def finish(verdict: str, reasons: list[dict], claim=None) -> dict:
    out = {"verdict": verdict, "reasons": reasons[:MAX_REASONS], "truncated": len(reasons) > MAX_REASONS}
    if claim is not None:
        out["verification_claim"] = claim
    return out


def main(argv: list[str]) -> int:
    opts: dict[str, str] = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--receipt", "--current", "--verification", "--producer") and i + 1 < len(argv) and a not in opts:
            opts[a] = argv[i + 1]
            i += 2
        else:
            print(__doc__.split("Usage:")[1].split("TASK.json")[0].strip(), file=sys.stderr)
            return 2
    if "--receipt" not in opts or "--current" not in opts:
        print("usage: evidence_applicability.py --receipt BUILD.json --current TASK.json [--verification V.json]",
              file=sys.stderr)
        return 2
    try:
        receipt = parse(read_bytes(opts["--receipt"]), "receipt")
        task = parse(read_bytes(opts["--current"]), "current")
        ver_raw = ver_parsed = prod_raw = prod_parsed = None
        if "--producer" in opts:
            prod_raw = read_bytes(opts["--producer"])
            try:
                prod_parsed = parse(prod_raw, "producer")
            except UsageError:
                prod_parsed = None
        if "--verification" in opts:
            ver_raw = read_bytes(opts["--verification"])
            try:
                ver_parsed = parse(ver_raw, "verification")
            except UsageError:
                ver_parsed = None
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        result = decide(receipt, task, ver_raw, ver_parsed, prod_raw, prod_parsed)
    except Exception:  # a future bug must not print a traceback or look like a verdict
        print("error: internal failure while deciding", file=sys.stderr)
        return 2
    if isinstance(ver_parsed, dict) and isinstance(ver_parsed.get("claim"), str):
        result["verification_claim"] = ver_parsed["claim"][:200]
    print(json.dumps(result, indent=2))
    return 0 if result["verdict"] == "APPLICABLE" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
