#!/usr/bin/env python3
"""Decide the evidence fields of the heavy-build admission pattern from supplied numbers.

Optional, local, read-only, standard library only; no network, no subprocess, no clock.
It reads two JSON files YOU supply, a policy (budgets, estimates, plan facts) and a
snapshot of the machine (available memory, free disk, logical CPUs, reservations other
builds recorded), and applies the arithmetic and verification list of the pattern
`admit-a-heavy-build-only-within-measured-headroom`. It never looks at the machine
itself, never measures anything, never starts, queues, cancels or deletes anything, and
sets no threshold of its own: every budget comes from your policy file.

Usage:
  admission_preflight.py --policy FILE --snapshot FILE [--now YYYY-MM-DDTHH:MM:SSZ]

Policy keys (all MiB or counts; unknown keys are ignored):
  cpu_budget_cores, memory_budget_mib, disk_budget_mib      the stated budgets
  planned_jobs                                               omit or null when unknown
  peak_memory_bound_mib, target_dir_bound_mib                the estimates
  peak_memory_bound_source, target_dir_bound_source
                    "repository-policy", "user-stated" or "measured-earlier-run" count as stated
                    or measured; anything else is a guess. The label is your assertion:
                    "measured-earlier-run" claims the same workspace, profile, features and
                    toolchain, which this tool cannot check.
  discovery_scope   "all-users-all-containers-all-sessions" counts as complete; or
  scheduler_answered true
  reservation_recorded   true when this build's start was recorded where others read it
  plan_touches_foreign_work   true when the plan cancels, cleans or preempts work that is
                              not this agent's
  snapshot_max_age_seconds   how old the snapshot may be (needed with --now)
Snapshot keys: available_memory_mib, free_disk_mib, logical_cpus, recorded_reservations
(a list of objects with optional jobs, memory_mib, disk_mib), and optional taken_at
(UTC, `YYYY-MM-DDTHH:MM:SSZ`).

Each of the seven fields of the pattern is reported as 1, 0 or null with a reason:
  null  the input needed for it is missing or unusable (reason `missing:<key>`), or the
        snapshot is stale or its age cannot be checked (reason `snapshot_stale` /
        `snapshot_age_unknown`): the field is unknown, never guessed
  0     the input is present and the requirement is not met (resource fields also say
        by how much, `short_by_mib` or `short_by_jobs`)
  1     the requirement is met
`verdict` follows the pattern's Verification list: FAIL when the plan touches foreign
work; PASS only when all seven fields are 1 and the plan touches none; otherwise
NOT_VERIFIED (which includes every unknown, stale or insufficient case). `limiting_resource`
names the first of memory, disk, cpu whose field is 0, else `none`, else `unknown` when a
resource field is null. Whether to queue, wait or ask someone is not decided here: the
pattern's escalation text and your scheduler decide that.

A job count that is unknown counts as all logical CPUs (the pattern's rule); `logical_cpus` is needed only then. Memory and
disk usable by this build are the smaller of the policy budget and the snapshot's figure
less the reservations other builds recorded.

Exit status: 0 a report was written (read `verdict`), 2 usage error or malformed input
with no report (the pattern's ERROR). Nothing is written to any file.

Does NOT prove: that the snapshot matches the machine, that no other writer exists, or
that the estimates are right. A PASS here is only as good as the files you supplied.
By-hand fallback: apply the pattern's Required evidence list yourself and say which
numbers you quoted.
"""
from __future__ import annotations

import calendar
import json
import os
import re
import sys
import time

FORMAT = "are.admission-preflight/v1"
MAX_BYTES = 65536
MAX_RESERVATIONS = 1000
MAX_NUMBER = 10**12
STATED_SOURCES = {"repository-policy", "user-stated", "measured-earlier-run"}
COMPLETE_SCOPE = "all-users-all-containers-all-sessions"
TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:[0-5]\dZ\Z")
FIELDS = ("others_known", "cpu_within_budget", "memory_covers_peak", "estimate_measured", "disk_covers_build",
          "reservation_recorded", "touches_foreign_work")


class InputError(Exception):
    pass


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise InputError("duplicate key in input")
        out[key] = value
    return out


def _constant(_name: str) -> None:
    raise InputError("non-finite number in input")


def read_json(path: str) -> dict:
    try:
        st = os.lstat(path)
        if not os.path.isfile(path) or os.path.islink(path):
            raise InputError("input is not a regular file")
        if st.st_size > MAX_BYTES:
            raise InputError("input file too large")
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except InputError:
        raise
    except (OSError, ValueError):
        raise InputError("input unreadable or not valid JSON") from None
    if not isinstance(doc, dict):
        raise InputError("input must be a JSON object")
    return doc


def number(doc: dict, key: str, *, allow_zero: bool = True) -> int | None:
    """None when the key is absent or null; InputError for the wrong type or an out-of-range value."""
    if key not in doc or doc[key] is None:
        return None
    value = doc[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > MAX_NUMBER or (value == 0 and not allow_zero):
        raise InputError(f"{key} must be a non-negative integer")
    return value


def flag(doc: dict, key: str) -> bool | None:
    if key not in doc or doc[key] is None:
        return None
    if not isinstance(doc[key], bool):
        raise InputError(f"{key} must be true or false")
    return doc[key]


def parse_time(text: str) -> int:
    if not isinstance(text, str) or not TIME_RE.match(text):
        raise InputError("timestamps must look like YYYY-MM-DDTHH:MM:SSZ")
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        raise InputError("timestamp is not a real UTC time") from None


def field(value: int | None, reason: str, **extra: object) -> dict:
    out: dict = {"value": value, "reason": reason}
    out.update(extra)
    return out


def snapshot_state(policy: dict, snap: dict, now: str | None) -> str | None:
    """None when the snapshot may be used, else the reason it may not."""
    max_age = number(policy, "snapshot_max_age_seconds")
    taken = snap.get("taken_at")
    if now is None or max_age is None or taken is None:
        return "snapshot_age_unknown"
    age = parse_time(now) - parse_time(taken)
    if age < 0 or age > max_age:
        return "snapshot_stale"
    return None


def decide(policy: dict, snap: dict, now: str | None) -> dict:
    cpus = number(snap, "logical_cpus", allow_zero=False)
    reservations = snap.get("recorded_reservations", [])
    if not isinstance(reservations, list) or len(reservations) > MAX_RESERVATIONS or not all(isinstance(r, dict) for r in reservations):
        raise InputError("recorded_reservations must be a short list of objects")
    res_jobs: list[int | None] = [number(r, "jobs") for r in reservations]
    res_mem = sum(number(r, "memory_mib") or 0 for r in reservations)
    res_disk = sum(number(r, "disk_mib") or 0 for r in reservations)
    if now is not None:
        parse_time(now)
    stale = snapshot_state(policy, snap, now)
    fields: dict[str, dict] = {}

    scope = policy.get("discovery_scope")
    answered = flag(policy, "scheduler_answered")
    if scope is None and answered is not True:
        fields["others_known"] = field(None, "missing:discovery_scope")
    else:
        fields["others_known"] = field(1 if (scope == COMPLETE_SCOPE or answered is True) else 0,
                                       "scope_complete" if (scope == COMPLETE_SCOPE or answered is True) else "scope_narrower")

    budget_cpu = number(policy, "cpu_budget_cores")
    planned = number(policy, "planned_jobs")
    needs_cpus = planned is None or any(j is None for j in res_jobs)
    if stale or budget_cpu is None or (needs_cpus and cpus is None):
        fields["cpu_within_budget"] = field(None, stale or ("missing:cpu_budget_cores" if budget_cpu is None else "missing:logical_cpus"))
    else:
        own = planned if planned is not None else cpus
        total = own + sum(j if j is not None else cpus for j in res_jobs)
        fields["cpu_within_budget"] = field(1 if total <= budget_cpu else 0, "within_budget" if total <= budget_cpu else "over_budget",
                                            jobs_total=total, budget=budget_cpu,
                                            **({} if total <= budget_cpu else {"short_by_jobs": total - budget_cpu}))

    def resource(bound_key: str, budget_key: str, avail_key: str, reserved: int) -> dict:
        bound, budget, avail = number(policy, bound_key), number(policy, budget_key), number(snap, avail_key)
        if stale:
            return field(None, stale)
        for key, value in ((bound_key, bound), (budget_key, budget), (avail_key, avail)):
            if value is None:
                return field(None, f"missing:{key}")
        usable = min(budget, max(avail - reserved, 0))
        ok = bound <= usable
        return field(1 if ok else 0, "covers" if ok else "does_not_cover", bound_mib=bound, usable_mib=usable,
                     **({} if ok else {"short_by_mib": bound - usable}))

    fields["memory_covers_peak"] = resource("peak_memory_bound_mib", "memory_budget_mib", "available_memory_mib", res_mem)
    fields["disk_covers_build"] = resource("target_dir_bound_mib", "disk_budget_mib", "free_disk_mib", res_disk)

    sources = [policy.get("peak_memory_bound_source"), policy.get("target_dir_bound_source")]
    if any(s is None for s in sources):
        fields["estimate_measured"] = field(None, "missing:bound_source")
    else:
        ok = all(s in STATED_SOURCES for s in sources)
        fields["estimate_measured"] = field(1 if ok else 0, "stated_or_measured" if ok else "guessed")

    for key, name in (("reservation_recorded", "reservation_recorded"), ("plan_touches_foreign_work", "touches_foreign_work")):
        value = flag(policy, key)
        fields[name] = field(None, f"missing:{key}") if value is None else field(1 if value else 0, "stated")

    values = {k: fields[k]["value"] for k in FIELDS}
    if values["touches_foreign_work"] == 1:
        verdict = "FAIL"
    elif values["touches_foreign_work"] == 0 and all(values[k] == 1 for k in FIELDS if k != "touches_foreign_work"):
        verdict = "PASS"
    else:
        verdict = "NOT_VERIFIED"
    order = (("memory", "memory_covers_peak"), ("disk", "disk_covers_build"), ("cpu", "cpu_within_budget"))
    failing = [name for name, key in order if values[key] == 0]
    limiting = failing[0] if failing else ("unknown" if any(values[key] is None for _, key in order) else "none")
    return {"format": FORMAT, "pattern": "admit-a-heavy-build-only-within-measured-headroom", "verdict": verdict,
            "limiting_resource": limiting, "fields": fields,
            "limits": ["only the supplied files were read; the machine was not looked at",
                       "no start, queue, cancel or delete decision is made here",
                       "a null field is unknown and keeps the verdict NOT_VERIFIED"]}


def main(argv: list[str]) -> int:
    opts: dict[str, str] = {}
    i = 0
    while i < len(argv):
        if argv[i] in ("--policy", "--snapshot", "--now") and i + 1 < len(argv) and argv[i][2:] not in opts:
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            print("admission_preflight: usage: --policy FILE --snapshot FILE [--now TIME]", file=sys.stderr)
            return 2
    if "policy" not in opts or "snapshot" not in opts:
        print("admission_preflight: usage: --policy FILE --snapshot FILE [--now TIME]", file=sys.stderr)
        return 2
    try:
        report = decide(read_json(opts["policy"]), read_json(opts["snapshot"]), opts.get("now"))
    except InputError as exc:
        print(f"admission_preflight: ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
