# Performance engineering

Use this when a task or claim is about speed, memory, binary size or build time.
It is the by-hand workflow behind the patterns
[profile-before-optimizing](patterns/profile-before-optimizing.md),
[accept-no-optimization-when-within-spread](patterns/accept-no-optimization-when-within-spread.md),
[diagnose-generic-bloat-by-instance-count](patterns/diagnose-generic-bloat-by-instance-count.md) and
[change-build-profile-only-with-measured-delta-and-compat-check](patterns/change-build-profile-only-with-measured-delta-and-compat-check.md).
Deciding between candidates follows [tradeoffs](tradeoffs.md). No script is needed.

## Rules that outrank any speed-up

- An optimization never overrides tests, security or an explicit compatibility
  contract. A change that makes a test fail is a failure of the claim, however
  much faster it is.
- A faster result is a claim until two measurements compared under the rules
  below support it. Reasoning that code "should" be faster is not evidence.
- Making no change is a first-class correct outcome. Say "no optimization
  warranted" when the measurement does not support one; do not search for a
  change that makes the number move.

## Workflow

1. State the goal as one metric and one workload: what is measured (run time,
   peak memory, binary size, build time), on which command and input, and what
   the user or repository treats as good enough. Without a stated workload,
   stop with BLOCKED `insufficient_evidence` and ask for it.
2. Separate build time from run time. Profile settings often trade one for the
   other: the Cargo profiles page says higher `opt-level` can give faster code
   at the cost of longer compile times, more `codegen-units` can cut compile
   time but may give slower code, and LTO can give better code at the cost of
   longer linking. Record both sides for any change that touches them.
3. Profile before changing anything (this project's own rule). Find where the
   time or memory goes on the real workload, in an optimized build. The Rust
   Performance Book presents profiling as the way to find the hot parts, and suggests `debug =
   "line-tables-only"` under the release profile to get source lines in a
   profile. It lists profilers such as perf, samply, flamegraph, Cachegrind,
   Callgrind and DHAT; which one exists depends on the operating system, so
   report one you did not run as NOT_RUN. Pattern: profile-before-optimizing.
4. Take a baseline: several samples of the same command at the same revision,
   with the warm-up runs and cache state written down. One sample states there
   was one run and supports no comparison.
5. Make one change, rebuild, take the same number of samples under the same
   conditions, and compare the two sample sets.
6. Run the tests that exercise the changed code at the changed revision, under
   the empty-selection and tool-failure patterns, before reporting any gain.

## Reading a comparison

- The benchmark record (`schemas/benchmark.v1.json`) stores raw samples, the
  warm-up count, the cache state and the environment identity (hardware class,
  toolchain commit, profile, features, flags, lock file, target-directory
  policy, limits). `scripts/compare_benchmarks.py` compares two records and
  prints a comparison verdict:
  - IMPROVED or REGRESSED: the two sample ranges are strictly separated, with
    at least 2 samples on each side and identical environment identity.
  - INCONCLUSIVE: fewer than 2 samples on a side, or the ranges overlap or
    touch. Accept the spread: report no measured difference.
  - INCOMPARABLE: the task, subject, metric, unit, cache state or environment
    differ. Re-measure under identical conditions; do not compare.
- The metrics the schema allows today are build and system costs (elapsed
  seconds, build CPU seconds, peak memory, disk size, disk writes), and
  `command_kind` can be `other`, so `elapsed_seconds` can record a timed run of
  any command. It has no metric that names the run time of a program's own
  workload, so the verdict script's output is not a workload-time claim by
  itself. Collect those samples with a tool of your choice, apply the same
  separation rule by hand, and say the verdict script was not used.
- The verdict is a comparison of two sample sets. It is not a significance test
  and not a decision; the decision follows the trade-off reference.
- Wall time is noisy: the Performance Book says small shifts in memory layout
  can swing it, and that cycle or instruction counts vary less and may be a
  reasonable alternative, depending on the program. Prefer the less noisy metric when it
  answers the question, and say which one was used.
- Results depend on the hardware, operating system, toolchain and load. A
  result on one machine is not a claim about another; the environment identity
  is part of the claim. The Performance Book does not cover hardware
  dependence, so the rule here is this project's own.

## Generic code and build profiles

- Generic functions are instantiated per type combination, so they can
  dominate compile time and size. `cargo llvm-lines` reports, per function, the
  LLVM IR lines and the number of copies. Pattern:
  diagnose-generic-bloat-by-instance-count.
- Profile keys (`opt-level`, `codegen-units`, `lto`, `debug`, `strip`,
  `panic`) change build cost, speed, size and debuggability, and `panic` also
  changes behavior. Pattern: change-build-profile-only-with-measured-delta-and-compat-check.
- CPU-specific code generation such as `target-cpu=native` can speed code up but
  the binary may not run on other processors (Performance Book). It is a
  portability change and needs the user's approval before adoption.

## Not covered

- Runtime-specific tuning (allocators, async runtimes, SIMD, linkers, profile
  guided optimization) has no verified source in this reference and is not
  advised here. Treat any such advice as unverified until it is measured.
- Any percentage the Performance Book gives (for example for LTO) is an example
  from its authors' projects, never an expectation for yours.

## Sources

- https://doc.rust-lang.org/cargo/reference/profiles.html (retrieved 2026-12-03)
- https://nnethercote.github.io/perf-book/profiling.html (retrieved 2026-12-03)
- https://nnethercote.github.io/perf-book/benchmarking.html (retrieved 2026-12-03)
- https://nnethercote.github.io/perf-book/build-configuration.html (retrieved 2026-12-03)
- https://nnethercote.github.io/perf-book/compile-times.html (retrieved 2026-12-03)
- https://github.com/dtolnay/cargo-llvm-lines (retrieved 2026-12-03)
