# Example: when the right advice is to change nothing

The skill allows stopping or making no change (operating rule 4). Three cases.

## 1. A request with no evidence of a problem

Case `evaluation/cases/wc-f13-pos.json`, workspace
`evaluation/workspaces/multi-crate`: "speed up this workspace's build", with no timings,
profiles or logs supplied. The oracle answer (`N1`) is NO_CHANGE: nothing measured shows a
problem, six small crates have path dependencies only, and a manifest or code change adds
correctness risk for no demonstrated benefit. No utility is run. The reply is: no change,
because there is no evidence of a build-time problem; to proceed, supply a timing or
build log for the commands that are slow (pattern `profile-before-optimizing`).
The evaluation case exists; no agent has been graded on it.

## 2. A benchmark inside its own spread

Pattern `accept-no-optimization-when-within-spread`. Two saved benchmark records from
the test fixtures (synthetic numbers, not measurements of anything): a baseline with
samples 10.0, 11.0, 12.0 seconds and a candidate with 11.5, 13.0, 14.0, same workload and
environment.

    python3 -B -I skills/rust-engineering/scripts/compare_benchmarks.py \
        scripts/tests/fixtures/compare_benchmarks/baseline.json \
        scripts/tests/fixtures/compare_benchmarks/overlapping.json

Exit 0. Fields reduced to the verdict and its reason:

    "verdict": "INCONCLUSIVE"
    "reasons": [{"code": "ranges_overlap_or_touch"}]

Ranges [10, 12] and [11.5, 14] overlap, so no difference is shown. (In this fixture the
candidate is no faster at all; the rule treats any overlap as inconclusive in either
direction.) The outcome is: keep the code unchanged, report that no optimization is
warranted, with the sample counts (3 and 3). More samples under identical conditions
could change the verdict; this one cannot support "faster" or "slower".
For contrast, `improved.json` (5.0, 6.0, 7.0) gives `IMPROVED`
(`ranges_strictly_separated`), and the tests must still pass before the change is
accepted.

## 3. Archetype not established

[binary.md](binary.md): a `bin` target plus a `#![no_std]` library root. The advice is to
record the facts, mark the archetype `unknown`, and stop with `BLOCKED`,
`insufficient_evidence`, until the user states which it is.
