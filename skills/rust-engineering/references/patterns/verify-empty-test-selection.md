---
id: verify-empty-test-selection
version: "1"
constraint: invariant
applies-to: test-verification
---
## Principle
A run that executed zero tests verifies nothing.
## Rationale
`cargo test` exits 0 with "0 passed" on an empty selection. cargo-nextest exits with the advisory code 4 by default and 0 with `--no-tests=pass` or `--no-tests=warn` (observed with cargo 1.99.1 and nextest 0.9.148). Exit status alone cannot tell verified from unverified.
## Applies when
- A test run is cited as evidence for a claim.
## Preconditions
- The runner output is available.
## Exceptions
- WHEN the claim is only that the tests compile THEN NOT_APPLICABLE: cite a no-run build instead.
- WHEN the runner output cannot be obtained THEN BLOCKED(missing_tool): report the claim unverified and say what was missing.
## Alternatives
- Widen the selection (for example drop `--lib`) and rerun, or leave the claim unverified.
## Trade-offs
- A wider selection costs build and run time.
## Required evidence
- [observed] runner, version, arguments and exit status {fields: exit}
- [observed] whether any result line was printed, 1 or 0 {fields: counts_found}
- [observed] executed, passed and failed counts from one `test result:` line per cargo target and doctest, or from the single nextest `Summary` line (never both), summed, ignored tests excluded {fields: ran, passed, failed}
- [observed] whether the runner documents the exit status as a no-tests advisory (nextest exit 4), 1 or 0 {fields: advisory_empty}
## Verification
- tool or parser error -> ERROR
- counts_found = 0 -> ERROR
- ran = 0 and exit = 0 -> EMPTY_SELECTION
- ran = 0 and advisory_empty = 1 -> EMPTY_SELECTION
- ran = 0 -> ERROR
- ran > 0 and failed = 0 and exit = 0 -> PASS
- ran > 0 and (failed > 0 or exit != 0) -> FAIL
- otherwise -> NOT_VERIFIED
## Escalation
- Attach the complete raw output; ask the user only if the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved 2026-11-27)
- https://nexte.st/docs/running/ (retrieved 2026-11-27)
