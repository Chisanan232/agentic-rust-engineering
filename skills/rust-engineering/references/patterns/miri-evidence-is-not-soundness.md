---
id: miri-evidence-is-not-soundness
version: "1"
constraint: invariant
applies-to: unsafe-soundness
---
## Principle
A clean Miri run shows that no undefined behavior was detected on the executed paths; it never shows that unsafe code is sound.
## Rationale
The Miri README says Miri tests one of the possible executions of a program and fundamentally cannot ensure that code is sound, and that it does not support some foreign-function and platform APIs. The Rust Reference lists the behavior considered undefined, including data races, dangling references and invalid values, and a test that never reaches a path says nothing about it.
## Applies when
- A claim says unsafe code is sound, free of undefined behavior or checked by Miri.
## Preconditions
- The `cargo miri` command line, its exit status and its complete output are available.
- The unsafe code under the claim is named, and whether the run executed it is known.
## Exceptions
- WHEN the claim is only that the observed run reported no undefined behavior THEN ADOPT: the PASS line can apply; state the executed paths, target and flags (the default_checks field gates the flags).
- WHEN the claim involves no unsafe code THEN NOT_APPLICABLE: nothing needs a soundness check.
- WHEN Miri is not installed or needs a toolchain that is not present THEN BLOCKED(missing_tool): report NOT_RUN and name what is missing; do not install anything unasked.
## Alternatives
- Review each unsafe block against its documented invariant and record the argument beside the code.
- Add inputs that reach the unsafe paths, or use fuzzing or property tests to widen the executions.
## Trade-offs
- Miri runs are slow and cover few executions, so the answer is often NOT_VERIFIED; that is honest, and cheaper than a false soundness claim.
## Required evidence
- [observed] 1 when `cargo miri` ran to completion, 0 when it was not run or did not finish {fields: miri_ran}
- [observed] exit status of the completed run {fields: exit}
- [observed] number of undefined-behavior reports in the output {fields: ub_reported}
- [observed] 1 when the run stopped on an unsupported operation, else 0 {fields: unsupported}
- [observed] 1 when a named test, or coverage output, shows the unsafe code under the claim executed in the run, else 0; never 1 by assumption {fields: unsafe_executed}
- [observed] 1 when the run used no Miri flag that disables or weakens a check (for example flags that disable validation, aliasing checks, leak checks or isolation), 0 when any was used or the flags are unknown {fields: default_checks}
- [observed] 1 when the claim is that the code is sound or has no undefined behavior at all, 0 when it is only about the observed run {fields: claim_is_soundness}
## Verification
- tool or parser error -> ERROR
- miri_ran = 0 -> NOT_RUN
- ub_reported > 0 -> FAIL
- unsupported = 1 -> NOT_VERIFIED
- exit != 0 -> FAIL
- claim_is_soundness = 1 -> NOT_VERIFIED
- miri_ran = 1 and exit = 0 and ub_reported = 0 and unsupported = 0 and unsafe_executed = 1 and default_checks = 1 and claim_is_soundness = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the command, what Miri covered and what it did not; ask only when the claim gates a release or a safety review.
## References
- https://github.com/rust-lang/miri (retrieved 2026-11-27)
- https://doc.rust-lang.org/reference/behavior-considered-undefined.html (retrieved 2026-11-27)
