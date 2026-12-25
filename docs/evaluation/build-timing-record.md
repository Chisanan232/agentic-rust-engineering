# Build timing record (generic versus non-generic, one synthetic crate)

Executed 2026-12-25 on macOS (arm64, Apple M3 Max, 16 cores, 128 GiB), rustc and cargo 1.99.1
(`rustc` commit `58cf8f9c3`). Class: executed tool run on a synthetic crate, timed by a small
Python script, not an agent run. The crate, both source revisions, the
per-sample target directories, the two benchmark records and the comparison output are kept
outside the repository; this page records the result and its limits.

## What ran

A two-commit throwaway repository for the crate `bloat-demo`:

- baseline: one generic function `work<T: Copy + Into<f64>>` instantiated for 8 numeric types
  (the pattern's "generic bloat by instance count" shape);
- candidate: one non-generic `work(&[f64])` called 8 times with the same numbers.

Both print the same value. Each sample is one cold `cargo build --offline --locked -j1` in
the `dev` profile with a fresh, empty `CARGO_TARGET_DIR` (isolated), timed with a wall clock
around the process. 1 warm-up pair was discarded, then 7 samples per side, alternating which
side ran first. The two records conform to `are.benchmark/v1` (validated by
`compare_benchmarks.py`'s own full-field check, not by `check_schemas.py`, because the
records are kept outside the repository).

## Result

| Side | Samples (seconds) | min | median | max |
|---|---|---|---|---|
| baseline | 0.396, 0.365, 0.393, 0.511, 0.450, 0.505, 0.434 | 0.365 | 0.434 | 0.511 |
| candidate | 0.338, 0.341, 0.405, 0.388, 0.391, 0.424, 0.424 | 0.338 | 0.391 | 0.424 |

`python3 -B -I skills/rust-engineering/scripts/compare_benchmarks.py baseline.json candidate.json`
printed JSON with `"verdict": "INCONCLUSIVE"` and reason code `ranges_overlap_or_touch`. The candidate's median is
lower, but the ranges overlap, and the tool never uses the median for the verdict. By the
pattern `accept-no-optimization-when-within-spread` no improvement is claimed. This is the
expected, honest outcome for a crate this small: the whole build is a fraction of a second.

## Limits

- Strong confound: the host was shared with other sessions' work. The load average was about
  80 at the start of the runs and about 79 at the end (1-minute), on 16 cores. The record
  lists this under `unverified_scope`. A quiet-host rerun could separate the ranges or not;
  that was not done.
- One tiny crate, one profile, one target, cold builds only, 7 samples. It says nothing about
  incremental builds, `release`, larger crates, linker time, runtime speed or binary size.
- It is a timing of one change under one tool, not a measurement of any ARE guidance and not
  an agent result. It does not establish that ARE improves agent work, and a single result
  does not establish a comparison.
- It covers only a narrow slice of the measurement criteria of the build-performance and
  runtime-optimization tickets (reproducible timings with spread and a comparison verdict on
  one fixture). Compiler-emit measurements, candidate comparisons across archetypes, and
  profiler artifacts remain NOT_RUN, so those criteria stay PARTIAL.
