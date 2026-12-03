---
id: diagnose-generic-bloat-by-instance-count
version: "1"
constraint: default
applies-to: generic-bloat
---
## Principle
A claim that generic code bloats a build, or that a change reduced that bloat, needs instantiation counts and LLVM IR line counts per function measured at the exact revision in the crate where the generics are instantiated; source size and a guess about which generic is heavy are not evidence.
## Rationale
The cargo-llvm-lines page says it reports, per function, the total LLVM IR lines and the number of copies (instantiations), that generics are monomorphized in the crates that use them, and that by default only the root crate is covered. The Rust Performance Book says generic functions are often the cause of much IR, and that such fixes usually have small compile-time effects, occasionally large ones. The threshold of at least 2 instances for PASS is this pattern's own and unsourced. This pattern therefore judges only the instance and IR counts and never claims a compile-time or size gain. The unstable-book page `print-mono-items` says it has no tracking issue and is likely internal to the compiler; the `-Zprint-mono-items` spelling is inferred from the Unstable Book's compiler-flags section, and it is nightly-only. Emitting LLVM IR with `--emit=llvm-ir` is a documented rustc option, so counting the function definitions in that text by hand is the tool-free fallback.
## Applies when
- A claim or plan says generic code is a cost, or that a refactor reduced instantiations or IR, in compile time, memory, or binary size.
## Preconditions
- The crate that instantiates the generics is identified. A field below is reported only after the measurement was made; an unreported field gives NOT_VERIFIED. A reduction claim also needs the measurement before the change.
## Exceptions
- WHEN the only method available is a nightly-only flag and the project pins a stable toolchain THEN BLOCKED(missing_tool): report the count as NOT_RUN; installing a toolchain or a tool needs the user's approval.
- WHEN the claim is about run time and not about instances or IR THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
## Alternatives
- Count function definitions in the emitted LLVM IR by hand, or the mono items from the nightly flag, and name the method used.
## Trade-offs
- An IR count is not a time or size measurement; a lower count may not change either, and the default output covers only the root crate, so measure a dependency with `-p <dep>`.
## Required evidence
- [observed] 1 when instance and IR line counts per function were produced by a named method at the exact revision, else 0 {fields: count_measured}
- [observed] 1 when the measured scope includes the crate that instantiates the claimed generic, else 0 {fields: scope_covers_instantiating_crate}
- [observed] 1 when the claim is that a change reduced instances or IR, else 0 {fields: claim_is_reduction}
- [observed] the number of instances of the claimed generic function in that output {fields: target_copies}
- [observed] 1 when the same measurement was taken before the change on the same scope, else 0 {fields: before_measured}
- [observed] 1 when the IR line total of the claimed function's instances is lower after the change than before, else 0 {fields: after_lines_lower}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision and are PASS under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
## Verification
- tool or parser error -> ERROR
- count_measured = 1 and scope_covers_instantiating_crate = 1 and claim_is_reduction = 0 and target_copies >= 2 -> PASS
- count_measured = 1 and scope_covers_instantiating_crate = 1 and claim_is_reduction = 0 and target_copies <= 1 -> FAIL
- count_measured = 1 and scope_covers_instantiating_crate = 1 and claim_is_reduction = 1 and before_measured = 1 and after_lines_lower = 1 and tests_pass = 1 -> PASS
- count_measured = 1 and scope_covers_instantiating_crate = 1 and claim_is_reduction = 1 and before_measured = 1 and after_lines_lower = 0 -> FAIL
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL means the counts do not show the claimed bloat or reduction: drop the claim. PASS shows instance counts only; a compile-time or size claim still needs its own measurement under accept-no-optimization-when-within-spread.
## References
- https://github.com/dtolnay/cargo-llvm-lines (retrieved 2026-12-03)
- https://nnethercote.github.io/perf-book/compile-times.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/nightly/unstable-book/compiler-flags/print-mono-items.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/rustc/command-line-arguments.html (retrieved 2026-12-03)
