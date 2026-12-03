#!/usr/bin/env python3
"""Compare two benchmark records (schema `are.benchmark/v1`) by their sample ranges.

Optional, local, read-only, standard library only; no network, no subprocess.
Prints one bounded JSON object (`format_version` 1) with, per record, the sample
count, min, median, max, unit and direction, and a `comparison` verdict:

  IMPROVED      the two sample ranges [min, max] are strictly separated and the
                candidate is on the better side of the baseline.
  REGRESSED     strictly separated, candidate on the worse side.
  INCONCLUSIVE  either side has fewer than 2 samples (one sample is ALWAYS
                inconclusive), or the ranges overlap or touch (min == max of the
                other side counts as touching).
  INCOMPARABLE  the records do not measure the same thing (see below).

Precedence: INCOMPARABLE > INCONCLUSIVE > IMPROVED / REGRESSED.

Comparability. Two records are comparable only when these fields are equal:
`task_id`, `subject` (packages, command_kind), `metric`, `unit`, `cache_state`
and the whole `environment` block except the human-readable labels
`toolchain.rustc_version` and `toolchain.cargo_version` (identity is
`toolchain.rustc_commit_hash`): hardware_class, toolchain.{host, target,
rustc_commit_hash, channel}, profile, features_sha256, build_flags_sha256,
lockfile_sha256, target_dir_policy, limits.{jobs, memory_cap_bytes}. `source`
commits are expected to differ (they are what is being compared); warmup count,
collector and free text are not identity. Differing fields are reported by
name, never by value.

Direction. The schema has no direction field: every metric it allows
(elapsed_seconds, total_build_cpu_seconds, queue_wait_seconds,
aggregate_peak_memory_bytes, disk_size_bytes, disk_write_bytes) is a cost, so
`lower_is_better` is derived from the metric and reported per record.

The verdict compares two sample sets. It is NOT a decision outcome (ADR 0004:
ADOPT/REJECT) and NOT an applicability verdict (ADR 0007: APPLICABLE/STALE).
There is no percentage threshold, no statistic beyond min/median/max and no
p-value; the median is reported for the reader and never used for the verdict.

Usage:
  compare_benchmarks.py BASELINE.json CANDIDATE.json

Exit codes: 0 a comparison object was printed (whatever the verdict);
2 usage, I/O or parse error, or a record that is not valid for the fields this
script reads (message on stderr, nothing on stdout). Never 1.

Validation is by hand and covers every field of the schema (shape, enums, patterns, bounds); full schema validation is
`scripts/check_schemas.py` in the ARE repository. Duplicate keys, NaN,
Infinity, booleans or non-numbers as samples, negative samples, an empty or
more than 1000-long sample list and files over 4 MiB are rejected. Free text of the records is never
echoed; only `benchmark_id` is, and only when it is a short plain identifier.

What it does NOT prove: that either measurement was run, that the collector or
environment is what the record says, or that a difference is significant in a
statistical sense. Separated ranges of a handful of runs are evidence, not proof.

By-hand fallback: compare `[min, max]` of the two `samples` arrays yourself;
call it better or worse only when the ranges do not overlap or touch and both
records have at least 2 samples and identical environment blocks.
"""
from __future__ import annotations

import json
import math
import re
import statistics
import sys

MAX_BYTES = 4 * 1024 * 1024
MAX_SAMPLES = 1000
FORMAT_VERSION = 1

METRIC_UNIT = {
    "elapsed_seconds": "seconds",
    "total_build_cpu_seconds": "seconds",
    "queue_wait_seconds": "seconds",
    "aggregate_peak_memory_bytes": "bytes",
    "disk_size_bytes": "bytes",
    "disk_write_bytes": "bytes",
}
# Every sampleable metric is a cost. Explicit on purpose: a new metric must be given a direction here.
DIRECTION = {
    "elapsed_seconds": "lower_is_better",
    "total_build_cpu_seconds": "lower_is_better",
    "queue_wait_seconds": "lower_is_better",
    "aggregate_peak_memory_bytes": "lower_is_better",
    "disk_size_bytes": "lower_is_better",
    "disk_write_bytes": "lower_is_better",
}

TOP_REQUIRED = (
    "schema", "benchmark_id", "agent_id", "task_id", "source", "subject", "metric", "unit",
    "samples", "warmup_discarded", "cache_state", "environment", "collector",
    "unverified_scope", "created_at",
)
TOP_ALLOWED = set(TOP_REQUIRED) | {"baseline_id"}
ENV_KEYS = {
    "hardware_class", "toolchain", "profile", "features_sha256", "build_flags_sha256",
    "lockfile_sha256", "target_dir_policy", "limits",
}
TOOLCHAIN_REQUIRED = {"rustc_version", "host", "target", "rustc_commit_hash", "channel"}
TOOLCHAIN_ALLOWED = TOOLCHAIN_REQUIRED | {"cargo_version"}
# Labels that are not identity (see module docstring).
NON_IDENTITY_TOOLCHAIN = {"rustc_version", "cargo_version"}
CACHE_STATES = {"cold", "warm", "incremental", "unknown"}
POLICIES = {"isolated_per_agent", "shared_unmanaged", "shared_coordinated"}
CHANNELS = {"stable", "beta", "nightly", "other"}
COMMAND_KINDS = {"build", "check", "test", "clippy", "doc", "other"}
SHA256 = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
TIMESTAMP = re.compile(
    r"[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,9})?Z"
)
PLAIN_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")
IDENTITY_FIELDS = (
    "task_id", "subject", "metric", "unit", "cache_state",
    "environment (except toolchain.rustc_version, toolchain.cargo_version)",
)


class Refused(Exception):
    """Usage, I/O, parse or record-validity error: exit 2."""


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _bad_const(_):
    raise ValueError("non-finite number")


def load(path: str):
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError as exc:
        raise Refused(f"cannot read input file: {exc.strerror}") from None
    if len(data) > MAX_BYTES:
        raise Refused(f"input exceeds {MAX_BYTES} bytes")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_no_dups, parse_constant=_bad_const)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise Refused("input is not valid JSON (UTF-8, no duplicate keys, no NaN/Infinity)") from None


def is_label(v) -> bool:
    return (
        isinstance(v, str) and 1 <= len(v) <= 200 and v.strip() != ""
        and not any(ord(c) < 0x20 for c in v)
    )


def is_number(v) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(v) and v >= 0
    except OverflowError:
        return False


def is_int(v, lo, hi=None) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= lo and (hi is None or v <= hi)


def keys_ok(d, required, allowed) -> bool:
    return isinstance(d, dict) and required <= set(d) and set(d) <= allowed


def check_record(rec) -> None:
    """Raise Refused unless the fields this script reads have the schema's shape."""
    def fail(what):
        raise Refused(f"record is not a valid are.benchmark/v1 for this tool: {what}")

    if not isinstance(rec, dict):
        fail("not an object")
    if not keys_ok(rec, set(TOP_REQUIRED), TOP_ALLOWED):
        fail("missing or unknown top-level field")
    if rec["schema"] != "are.benchmark/v1":
        fail("schema")
    for k in ("benchmark_id", "agent_id", "task_id"):
        if not is_label(rec[k]):
            fail(k)
    metric = rec["metric"]
    if not isinstance(metric, str) or metric not in METRIC_UNIT:
        fail("metric")
    if rec["unit"] != METRIC_UNIT[metric]:
        fail("unit")
    samples = rec["samples"]
    if not isinstance(samples, list) or not 1 <= len(samples) <= MAX_SAMPLES:
        fail("samples")
    if not all(is_number(s) for s in samples):
        fail("samples must be finite non-negative numbers")
    if rec["cache_state"] not in CACHE_STATES:
        fail("cache_state")
    src = rec["source"]
    if not keys_ok(src, {"commit", "worktree_id", "dirty"}, {"commit", "worktree_id", "dirty", "diff_sha256"}):
        fail("source")
    if not (isinstance(src["commit"], str) and COMMIT.fullmatch(src["commit"])):
        fail("source.commit")
    if not is_label(src["worktree_id"]) or not isinstance(src["dirty"], bool):
        fail("source")
    if src["dirty"] != ("diff_sha256" in src) or (
            "diff_sha256" in src and not (isinstance(src["diff_sha256"], str) and SHA256.fullmatch(src["diff_sha256"]))):
        fail("source.diff_sha256")
    if "baseline_id" in rec and not is_label(rec["baseline_id"]):
        fail("baseline_id")
    if not is_int(rec["warmup_discarded"], 0, 100):
        fail("warmup_discarded")
    col = rec["collector"]
    if not (keys_ok(col, {"name", "version", "platform"}, {"name", "version", "platform"})
            and all(is_label(v) for v in col.values())):
        fail("collector")
    scope = rec["unverified_scope"]
    if not (isinstance(scope, list) and len(scope) <= 100 and all(
            isinstance(x, str) and 1 <= len(x) <= 500 and x.strip() for x in scope)):
        fail("unverified_scope")
    if not (isinstance(rec["created_at"], str) and TIMESTAMP.fullmatch(rec["created_at"])):
        fail("created_at")
    sub = rec["subject"]
    if not keys_ok(sub, {"packages", "command_kind"}, {"packages", "command_kind"}):
        fail("subject")
    pk = sub["packages"]
    if not (isinstance(pk, list) and 1 <= len(pk) <= 500 and all(is_label(p) for p in pk)
            and len(set(pk)) == len(pk)):
        fail("subject.packages")
    if sub["command_kind"] not in COMMAND_KINDS:
        fail("subject.command_kind")
    env = rec["environment"]
    if not keys_ok(env, ENV_KEYS, ENV_KEYS):
        fail("environment")
    if not (is_label(env["hardware_class"]) and is_label(env["profile"])):
        fail("environment labels")
    for k in ("features_sha256", "build_flags_sha256", "lockfile_sha256"):
        if not (isinstance(env[k], str) and SHA256.fullmatch(env[k])):
            fail(f"environment.{k}")
    if env["target_dir_policy"] not in POLICIES:
        fail("environment.target_dir_policy")
    tc = env["toolchain"]
    if not keys_ok(tc, TOOLCHAIN_REQUIRED, TOOLCHAIN_ALLOWED):
        fail("environment.toolchain")
    if not all(is_label(tc[k]) for k in tc if k != "channel" and k != "rustc_commit_hash"):
        fail("environment.toolchain labels")
    if tc["channel"] not in CHANNELS or not (
            isinstance(tc["rustc_commit_hash"], str) and COMMIT.fullmatch(tc["rustc_commit_hash"])):
        fail("environment.toolchain identity")
    lim = env["limits"]
    if not keys_ok(lim, {"jobs", "memory_cap_bytes"}, {"jobs", "memory_cap_bytes"}):
        fail("environment.limits")
    cap = lim["memory_cap_bytes"]
    if not (is_int(lim["jobs"], 1, 4096) and (is_int(cap, 1) or (isinstance(cap, dict) and set(cap) == {"none"} and cap["none"] is True))):
        fail("environment.limits values")


def identity_view(rec) -> dict:
    env = dict(rec["environment"])
    env["toolchain"] = {k: v for k, v in env["toolchain"].items() if k not in NON_IDENTITY_TOOLCHAIN}
    return {
        "task_id": rec["task_id"], "subject": rec["subject"], "metric": rec["metric"],
        "unit": rec["unit"], "cache_state": rec["cache_state"], "environment": env,
    }


def differing(a, b, prefix="") -> list[str]:
    """Dotted names of the fields that differ; names come from the validated key sets."""
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for k in sorted(set(a) | set(b)):
            path = f"{prefix}.{k}" if prefix else k
            if k not in a or k not in b:
                out.append(path)
            else:
                out.extend(differing(a[k], b[k], path))
        return out
    return [prefix] if a != b else []


def summary(rec) -> dict:
    s = rec["samples"]
    out = {
        "benchmark_id": rec["benchmark_id"] if PLAIN_ID.fullmatch(rec["benchmark_id"]) else None,
        "metric": rec["metric"],
        "unit": rec["unit"],
        "direction": DIRECTION[rec["metric"]],
        "sample_count": len(s),
        "min": min(s) if s else None,
        "median": statistics.median(s) if s else None,
        "max": max(s) if s else None,
    }
    return out


def compare(base, cand) -> tuple[str, list[dict]]:
    reasons: list[dict] = []
    for field in differing(identity_view(base), identity_view(cand)):
        reasons.append({"code": "identity_field_differs", "field": field})
    if reasons:
        return "INCOMPARABLE", reasons
    nb, nc = len(base["samples"]), len(cand["samples"])
    if nb < 2 or nc < 2:
        if nb < 2:
            reasons.append({"code": "fewer_than_2_samples", "record": "baseline"})
        if nc < 2:
            reasons.append({"code": "fewer_than_2_samples", "record": "candidate"})
        return "INCONCLUSIVE", reasons
    bmin, bmax = min(base["samples"]), max(base["samples"])
    cmin, cmax = min(cand["samples"]), max(cand["samples"])
    lower_better = DIRECTION[base["metric"]] == "lower_is_better"
    if cmax < bmin:
        return ("IMPROVED" if lower_better else "REGRESSED"), [{"code": "ranges_strictly_separated"}]
    if cmin > bmax:
        return ("REGRESSED" if lower_better else "IMPROVED"), [{"code": "ranges_strictly_separated"}]
    return "INCONCLUSIVE", [{"code": "ranges_overlap_or_touch"}]


def build(base, cand) -> dict:
    verdict, reasons = compare(base, cand)
    return {
        "format_version": FORMAT_VERSION,
        "baseline": summary(base),
        "candidate": summary(cand),
        "comparison": {
            "verdict": verdict,
            "reasons": reasons,
            "rule": (
                "INCOMPARABLE if an identity field differs; "
                "else INCONCLUSIVE if either side has fewer than 2 samples or the sample "
                "ranges [min,max] overlap or touch; else IMPROVED or REGRESSED by range "
                "separation in the metric's direction. No percentage, statistic or p-value."
            ),
            "identity_fields": list(IDENTITY_FIELDS),
            "scope": (
                "A comparison of two sample sets. It is not a decision outcome "
                "(ADOPT/REJECT) and not an applicability verdict (APPLICABLE/STALE)."
            ),
        },
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0].startswith("-") or argv[1].startswith("-"):
        print("usage: compare_benchmarks.py BASELINE.json CANDIDATE.json", file=sys.stderr)
        return 2
    try:
        base, cand = load(argv[0]), load(argv[1])
        check_record(base)
        check_record(cand)
    except Refused as exc:
        print(f"compare_benchmarks: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(build(base, cand), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
