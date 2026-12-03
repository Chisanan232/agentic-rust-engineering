---
id: profile-before-optimizing
version: "1"
constraint: default
applies-to: perf-profiling
---
## Principle
A claim that a change targets a performance hot spot needs a profile or measurement of the stated workload, taken before the change on an optimized build of the same revision, that shows the changed code among the costly parts; code that is merely suspected to be slow is not a target.
## Rationale
The Rust Performance Book profiling page says you need a way to determine which parts of a program are hot, presents profiling as that way, and says that profiling a release build with source lines needs debug info such as `debug = "line-tables-only"`. The Cargo profiles page gives the dev profile `opt-level` 0 and the release profile 3, so a profile of a dev build describes different code. That a change must wait for a profile, and that the profile must be from the same revision and workload as the change is this pattern's own rule.
## Applies when
- A plan or claim says a change makes a program faster, smaller in memory or cheaper, and names where the cost is.
## Preconditions
- The metric and the workload command are stated by the user or the repository before profiling. A field below is reported only after the observation was made; an unreported field gives NOT_VERIFIED.
## Exceptions
- WHEN the change is needed for correctness, security or a compatibility contract and makes no performance claim THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
- WHEN no workload command is stated and none can be found in the repository THEN BLOCKED(insufficient_evidence): ask for the workload.
- WHEN every available profiler needs a tool that is not installed and the policy forbids installing it THEN BLOCKED(missing_tool): report the profile as NOT_RUN.
## Alternatives
- Count calls or time sections by hand with temporary output when no profiler is available, and say so.
## Trade-offs
- Profiling needs an optimized build with debug info, which costs build time and a larger binary; skipping it leaves the target a guess.
## Required evidence
- [observed] 1 when a profile or measurement of the stated workload ran and its tool and command were recorded, else 0 {fields: profile_ran}
- [observed] 1 when the workload is the one the user or repository named, else 0 {fields: workload_stated}
- [observed] 1 when the profile was taken at the revision the change is based on, else 0 {fields: profile_at_revision}
- [observed] 1 when the profiled build was optimized in the way the claim is about, else 0 (0 for a dev build) {fields: optimized_build}
- [observed] 1 when the code to be changed appears among the costly entries of that profile, else 0 {fields: target_costly}
## Verification
- tool or parser error -> ERROR
- profile_ran = 1 and workload_stated = 1 and profile_at_revision = 1 and optimized_build = 1 and target_costly = 0 -> FAIL
- profile_ran = 1 and workload_stated = 1 and profile_at_revision = 1 and optimized_build = 1 and target_costly = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL means the profile does not support the target: choose another target or report that no optimization is warranted. NOT_VERIFIED means no usable profile exists yet; take one, or say what blocks it.
## References
- https://nnethercote.github.io/perf-book/profiling.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/reference/profiles.html (retrieved 2026-12-03)
