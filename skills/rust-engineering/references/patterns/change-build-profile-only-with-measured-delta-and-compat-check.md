---
id: change-build-profile-only-with-measured-delta-and-compat-check
version: "2"
constraint: approval-gated
applies-to: build-profile-change
---
## Principle
Changing a Cargo profile key such as opt-level, codegen-units, lto, debug, strip or panic is adopted only with a measured delta strictly beyond the spread on the claimed metric, the cost on the other side of the build-time and run-time trade recorded, tests passing, and a compatibility check; a change to panic, overflow-checks or debug-assertions also needs the user's quoted approval because it changes behavior, and panic = abort also needs a run of the abort artifact.
## Rationale
The Cargo profiles page says higher opt-level may give faster code at longer compile times, more codegen units may reduce compile time but give slower code, and LTO can optimize better at the cost of longer linking. It says the panic key selects unwind or abort, and that tests, benchmarks, build scripts and proc macros ignore the panic setting because the test harness needs unwind. A passing test run therefore says nothing about abort behavior. The standard library page says catch_unwind cannot catch a panic that aborts. The Performance Book says panic = abort suits only code that does not need unwinding such as catch_unwind users, strip = symbols makes debugging and profiling harder, and quotes example speed-ups only from its authors' projects. The same page says overflow-checks makes integer overflow panic when enabled, and debug-assertions switches cfg(debug_assertions) code and debug_assert! on or off, so each changes what the program does. Requiring approval for these three keys, and an abort run for a panic change, is this pattern's own rule.
## Applies when
- A change edits a profile in a Cargo manifest to gain speed, size or build time, or a claim says such a setting is better.
## Preconditions
- The keys changed with their old and new values are quoted from the manifest diff. A field below is reported only after the observation was made; an unreported field gives NOT_VERIFIED. The three fields behavior_key_changed, panic_changed and unwind_reliance are always reported as 0 or 1.
## Exceptions
- WHEN no profile key is changed THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
- WHEN panic is changed and the crate is published for others or exposes an extern boundary with an unwinding ABI THEN BLOCKED(unsafe_scope): this exception is this pattern's own rule; it changes a public contract, so ask first.
- WHEN the claimed metric cannot be measured on this machine THEN BLOCKED(insufficient_evidence): say what is missing.
## Alternatives
- Keep the profile and change code instead, or set the key for one profile or one package only, with the same measured evidence.
## Trade-offs
- LTO and fewer codegen units can slow builds; abort removes unwinding and catch_unwind; strip and reduced debug info make backtraces and profiles less useful.
## Required evidence
- [observed] 1 when each changed key with old and new value is recorded from the manifest diff, else 0 {fields: change_declared}
- [observed] 1 when the comparison verdict on the claimed metric is IMPROVED, else 0 {fields: verdict_improved}
- [observed] 1 when the verdict is REGRESSED, else 0 {fields: verdict_regressed}
- [observed] 1 when the verdict is INCONCLUSIVE, else 0 {fields: verdict_inconclusive}
- [observed] 1 when the verdict is INCOMPARABLE, else 0 {fields: verdict_incomparable}
- [observed] 1 when the cost on the other side (build time for a run-time claim, run time for a build-time claim) was measured and recorded, else 0 {fields: other_side_measured}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision and are PASS under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
- [observed] 1 when the code and its dependencies were searched for catch_unwind and for extern boundaries relying on unwinding, with the result recorded, else 0 {fields: compat_checked}
- [observed] 1 when that search found reliance on unwinding, else 0 {fields: unwind_reliance}
- [observed] 1 when overflow-checks, debug-assertions or panic is changed, else 0 {fields: behavior_key_changed}
- [observed] 1 when the panic key is changed, else 0 {fields: panic_changed}
- [observed] 1 when the user's approval of the behavior-key change is quoted verbatim from the user's message, else 0 {fields: approval_quoted}
- [observed] 1 when the artifact built with panic = abort was run on the workload and its panic behavior was checked, else 0 {fields: abort_run_checked}
## Verification
- tool or parser error -> ERROR
- panic_changed = 1 and unwind_reliance = 1 -> FAIL
- verdict_regressed = 1 -> FAIL
- change_declared = 1 and verdict_improved = 1 and verdict_regressed = 0 and verdict_inconclusive = 0 and verdict_incomparable = 0 and other_side_measured = 1 and tests_pass = 1 and compat_checked = 1 and unwind_reliance = 0 and behavior_key_changed <= 1 and (behavior_key_changed = 0 or approval_quoted = 1) and panic_changed <= 1 and (panic_changed = 0 or (behavior_key_changed = 1 and abort_run_checked = 1)) -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL means the setting is slower or the code relies on unwinding: do not adopt it. NOT_VERIFIED means adoption is not shown; keep the current profile and report the missing item. Ask the user only for the approval of a behavior-key change.
## References
- https://doc.rust-lang.org/cargo/reference/profiles.html (retrieved 2026-12-03)
- https://nnethercote.github.io/perf-book/build-configuration.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/std/panic/fn.catch_unwind.html (retrieved 2026-12-03)
