# Advanced build and resource optimization

Use this when a task or claim proposes a build-level or hardware-level change to
gain speed, size or resource use: link-time optimization (LTO), profile-guided
optimization (PGO), codegen units, an alternative allocator, SIMD or a target
CPU, binary size settings, or a build for a constrained machine. For each item it
says what must be measured and what compatibility check it needs. It does not say
which setting is better for your program.

## Honest limits

This is knowledge guidance, not measured. It paraphrases the pages listed under
Sources, read on 2026-12-08 (stable pages unless a nightly page is named). No
command was run to produce a number and none is quoted as an expectation. Every
percentage the Performance Book gives is an example from its authors' projects
and is not repeated here as something to expect.

Evidence kinds: `[sourced]` states what a named page says; `[inferred]` is this
reference's own reading, unmeasured. Nothing here is `[observed]`: a claim about
your build is `[observed]` only when a command's output at the exact revision,
resolved profile, target and toolchain supports it.

Correctness, safety, security and compatibility contracts are constraints, never
trade-offs. Unsafe or behavior-changing settings need the user's explicit
approval. A decision pattern form is deferred (ADR 0008, ADR 0010); the patterns
that already gate these claims are linked, not repeated:
[profile-before-optimizing](patterns/profile-before-optimizing.md),
[accept-no-optimization-when-within-spread](patterns/accept-no-optimization-when-within-spread.md),
[change-build-profile-only-with-measured-delta-and-compat-check](patterns/change-build-profile-only-with-measured-delta-and-compat-check.md),
[claim-target-support-only-from-a-build-for-that-target](patterns/claim-target-support-only-from-a-build-for-that-target.md) and
[verify-against-the-locked-dependency-set](patterns/verify-against-the-locked-dependency-set.md).
Measuring workflow: [performance](performance.md); choosing between candidates:
[tradeoffs](tradeoffs.md); what the compiler generates: [compiler-internals](compiler-internals.md).
Application-level choices (collections, allocation, buffering) belong to the
runtime and memory reference, which is a separate delivery.

## Rules common to every item

- Measure the same workload before and after, with several samples per side and
  the environment identity recorded, and compare the ranges (see
  [performance](performance.md)). A candidate whose range overlaps the baseline
  is no measured difference; keeping the current setting is a valid outcome.
- Record the build cost as well as the run cost. These settings mostly trade
  compile time, size or portability for run time.
- State the resolved profile values and flags of the run, not the profile name.
  `[sourced]` Cargo reads profile settings only from the workspace root manifest
  and ignores them in dependencies (Performance Book), so they matter mostly for
  the final binary crate.
- Run the tests that exercise the changed code on the optimized artifact, under
  [verify-empty-test-selection](patterns/verify-empty-test-selection.md). A passing
  debug-profile test run says nothing about a release artifact built differently.
- Workload representativeness is part of the claim: say what input and
  concurrency the samples used, and do not carry the result to another workload,
  machine or toolchain.
- `[inferred]` Release and dev builds serve different goals: a setting that
  helps a distributed release binary can slow every developer rebuild. Scope the
  change to a named profile or package when only one needs it.

## Stable-toolchain items

### LTO

- `[sourced]` Cargo profiles: `lto` takes `"fat"` or `true` (across the whole
  dependency graph), `"thin"` (similar, "substantially less time"), `false`
  (thin local LTO on the local crate across its codegen units; none if codegen
  units is 1 or `opt-level` is 0) and `"off"`. The release default is `false`.
  The rustc book's `-C lto` entry says the same defaults, and that for larger
  projects ThinLTO can even beat fat LTO. The Performance Book says LTO can
  improve speed and reduce size at the cost of compile time, and that `false` and
  `"off"` are distinct.
- Measure: run-time metric on the claimed workload; link and total build time;
  binary size if size is claimed. Compare `"thin"` and `"fat"` separately.
- Compatibility check: `[sourced]` profile overrides cannot specify `lto`, so it
  is set at the profile level. If the build mixes C or other-language code, or uses
  linker-plugin LTO (`-C linker-plugin-lto`, which makes rustc emit LLVM bitcode for
  the native linker to load), the linker and its LLVM compatibility are part of
  the check: `[inferred]` build the real artifact with the real linker. Re-run
  tests on that artifact.

### Codegen units

- `[sourced]` rustc book: more units may speed compilation and may give slower
  code; one unit may improve generated code and be slower to compile. Defaults 16
  (non-incremental) and 256 (incremental). The Performance Book says
  `codegen-units = 1` can improve speed and reduce size at the cost of compile
  time.
- Measure: run-time metric, build time and, for a CI claim, build memory.
- Compatibility check: none for behavior; `[inferred]` the cost is build time on
  every machine that builds the project, so note any CI time budget.

### PGO

- `[sourced]` rustc book: instrumented build with `-Cprofile-generate=<dir>`, run
  the program, merge with `llvm-profdata`, rebuild with `-Cprofile-use=<file>`.
  Optimization level 2 or above is recommended; all other `rustc` flags have to be
  the same between the profile-generating setup and the use build; `llvm-profdata`
  is installed via the `llvm-tools-preview` rustup component or a recent LLVM
  distribution; leftover profile data should be removed first. The page does not
  say how stale profile data behaves or how representative runs must be, and
  `rustc`'s PGO "relies entirely on LLVM's implementation". The Performance Book
  says PGO is advanced, `cargo-pgo` simplifies it, and it is not supported for
  binaries distributed through `cargo install` from crates.io.
- Version-dependent: the page does not label the flags stable or unstable and
  does not state a release; check the pinned toolchain's own documentation.
- Measure: baseline and PGO build on a workload that was not the training run
  (or the same training workload, stated as such), run time, and build pipeline
  time including the profiling run. `[inferred]` The profile describes the
  training workload; a different production mix may not benefit, and a PGO result
  is stale once the code changes.
- Compatibility check: tests on the final artifact; the toolchain and flags of
  the profile-use build identical to the generating setup; adding `llvm-tools` or
  a Cargo subcommand needs the user's approval to install (otherwise NOT_RUN).

### Alternative allocator

- `[sourced]` Performance Book: replacing the system allocator can improve speed
  and reduce memory use, depending on program and platform, and may increase
  binary size and compile time. It names jemalloc via the `tikv-jemallocator`
  crate (Linux and macOS) and mimalloc via the `mimalloc` crate, each registered
  with `#[global_allocator]`. The `GlobalAlloc` documentation says the trait is
  `unsafe` to implement, that an allocator that unwinds is undefined behavior,
  and that an allocator should avoid constructs that themselves allocate.
- Measure: run time, peak resident memory and allocation behavior on the workload
  (see allocation profiling in [performance](performance.md)); binary size.
- Compatibility check: supported platforms and targets for the crate, including
  every target the project ships; a new third-party dependency to be reviewed and
  locked ([verify-against-the-locked-dependency-set](patterns/verify-against-the-locked-dependency-set.md));
  memory handed across an FFI boundary must be freed by the allocator that made
  it, `[inferred]`, so check extern code that frees Rust-allocated memory or the
  reverse. Environment tuning knobs the book mentions (transparent huge pages)
  depend on the running system and can raise memory use.

### Target CPU and SIMD

- `[sourced]` rustc book: `-C target-cpu` generates code for a particular
  processor and `native` means the host machine's processor; `generic` is a
  minimal-feature target. `-C target-feature` enables or disables features and
  the page says using it "is unsafe and might result in undefined runtime
  behavior". The Performance Book says `target-cpu=native` may enable newer
  instructions such as AVX and help vectorization, and is only appropriate if the
  binary need not run on older or different processors.
- `[sourced]` `std::arch` documentation: `is_x86_feature_detected!` does runtime
  detection on x86 and is a compile error on other architectures; the intrinsics
  are not portable, and calling one on a CPU without the feature is unsafe, so the
  caller must ensure the CPU supports it.
- `[sourced]` Rust Reference, `target_feature` attribute: it enables code
  generation for specific features in one function. Calling a function compiled
  with a feature the running CPU does not support is undefined behavior (except
  where the platform documents otherwise; on x86 and x86_64, aarch64 and the other
  non-Wasm platforms it lists, the restrictions below apply). A safe
  `#[target_feature]` function can be called safely only from a caller that
  enables all the same features; any other caller needs an `unsafe` block, and the
  feature must be verified as available first, for example with runtime
  detection. Version-dependent: the `std::arch` page read alongside says the
  attribute currently requires the function to be `unsafe`, which conflicts with
  the Reference; the Reference page states no release, so check the pinned
  toolchain before writing a safe `#[target_feature]` function and treat the
  `unsafe` form as the conservative one.
- Stable-toolchain route: runtime detection with a scalar fallback, or a build
  targeting a specific named CPU for a known fleet.
- Measure: the run-time metric on every CPU class the binary will run on, since a
  result on the build machine is not a claim about another processor; build
  identity includes the CPU flags.
- Compatibility check: every deployment target supports the instructions used (a
  build for the wrong CPU can fail at run time); a fallback path exists and is
  tested; the `unsafe` obligation is reviewed. `native` ties the artifact to the
  build machine, so it is a portability change and needs the user's approval; a
  binary built on one machine and run on another is unverified until run there.
- `[sourced]` The Performance Book says to compare `rustc --print cfg` with and
  without the flag to see what detection changes.
- `std::simd` (portable SIMD) is nightly-only: see below.

### Binary size and symbols

- `[sourced]` Cargo profiles: `opt-level` `"s"` and `"z"` optimize for size and
  "there may be surprising results" such as `"s"` and `"z"` not necessarily
  being smaller; `strip` takes `"none"`, `"debuginfo"`, `"symbols"` (default
  `"none"`); `debug` ranges from `none` through `line-tables-only` to `full`.
  rustc book: `"z"` "often results in larger binaries than `s`"; `-C strip=symbols` should usually
  be avoided for anything wanting crash reporting, and strip is not a security or
  obfuscation measure. Performance Book: `strip = "symbols"` can make debugging
  and profiling harder; `panic = "abort"` may slightly reduce size.
- Measure: file size of the final artifact in the shipped form, run time (size
  settings can slow code), and build time. Report size and speed together.
- Compatibility check for symbolication: `[inferred]` confirm that crash reports
  and profiles from the stripped artifact can still be mapped to source, keeping
  separate debug files if the release process needs them, and that
  `panic = "abort"` is not used if the code or dependencies rely on `catch_unwind`
  (the existing profile-change pattern requires a search and an abort run).
  `[sourced]` Cargo says the `panic` setting is ignored for tests, benchmarks,
  build scripts and proc macros, so a passing test run does not exercise abort.

### Resource-constrained builds and linkers

- `[sourced]` Performance Book: the parallel front end and the Cranelift backend
  are nightly-only (see below); a faster linker (lld, mold, wild) can reduce link
  time with no stated trade-off beyond the linker working for the program, lld
  being the default on Linux since Rust 1.90 (version-dependent) and mold and
  wild being Linux only; `debug = false` or `"line-tables-only"` in the dev
  profile cut dev build time, with the loss of source detail the book names.
  Cargo profiles: `[profile.<name>.build-override]` controls build scripts and
  proc macros (default `opt-level = 0`).
- Measure: wall time, CPU time and peak memory of the build on the constrained
  machine itself, cold and warm, since lower codegen-unit counts or LTO can raise
  one resource while lowering another.
- Compatibility check: a linker change must link the real artifact on every
  supported platform; installing a linker or tool needs the user's approval
  (otherwise NOT_RUN); parallelism limits belong to the project's build
  scheduling patterns, such as
  [admit-a-heavy-build-only-within-measured-headroom](patterns/admit-a-heavy-build-only-within-measured-headroom.md).

### Items the sources do not cover

- Startup time, idle wakeups, energy and disk writes appear in the ticket scope
  but none of the official pages read here gives guidance on them. Treat any
  claim about them as NOT_VERIFIED until measured with a tool you ran, and name
  the tool and operating system. Bring the existing benchmark-record metric
  limits from [performance](performance.md) into the report.

## Nightly-only items: never assume them

- `[sourced]` The `std::simd` documentation page carries a "nightly-only
  experimental API" banner (feature `portable_simd`). The Performance Book names
  `-Zthreads=N` (parallel front end) and `-Zcodegen-backend=cranelift` as
  nightly-only. `-Zprint-type-sizes` is nightly-only per the same book and
  [compiler-internals](compiler-internals.md). The sampling-based PGO workflow in the
  rustc book relies on the unstable `-Zdebuginfo-for-profiling` option.
- A nightly result is about that nightly. It never supports a claim about the
  project's stable toolchain, which stays NOT_VERIFIED. Installing a nightly
  toolchain or component needs the user's approval; without it the check is
  NOT_RUN. Setting an environment variable to unlock `-Z` flags on stable is not
  a supported route and this skill never uses it.
- Names and output of nightly features can change without notice.

## What to report

- For each candidate: the setting changed, old and new value, resolved flags,
  `rustc -vV`, target triple, workload and sample counts, the metric and the
  comparison verdict, the build-time cost, the test result on the optimized
  artifact, and the compatibility check done or NOT_RUN.
- Say which claims are NOT_VERIFIED (other machines, other workloads,
  nightly-only items, items the sources do not cover).
- Rollback is reverting the manifest or flags diff; record it with the change.

## Not verified in this reference

- No timing, size, memory or energy figure is stated as an expectation.
- Whether any setting helps a given program is NOT_VERIFIED until measured on it.
- LLVM version matching for PGO profile data, linker behavior and platform
  specifics beyond what the cited pages state were not checked.

## Sources

Each page was fetched and read on 2026-12-08.

- https://nnethercote.github.io/perf-book/build-configuration.html (including its "Minimizing Binary Size" section)
- https://doc.rust-lang.org/cargo/reference/profiles.html
- https://doc.rust-lang.org/rustc/codegen-options/index.html
- https://doc.rust-lang.org/rustc/profile-guided-optimization.html
- https://doc.rust-lang.org/std/alloc/trait.GlobalAlloc.html
- https://doc.rust-lang.org/std/arch/index.html
- https://doc.rust-lang.org/reference/attributes/codegen.html (target_feature section)
- https://doc.rust-lang.org/std/simd/index.html (stability banner only)
