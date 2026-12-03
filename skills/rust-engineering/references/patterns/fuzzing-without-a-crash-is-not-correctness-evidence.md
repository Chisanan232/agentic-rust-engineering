---
id: fuzzing-without-a-crash-is-not-correctness-evidence
version: "1"
constraint: invariant
applies-to: fuzz-claim
---
## Principle
A fuzz run that found no crash supports only the claim that no crash was found within the recorded budget and corpus; it never supports a claim of correctness.
## Rationale
The Rust Fuzz Book describes cargo-fuzz as a tool that invokes libFuzzer, which feeds pseudo-random inputs until the program hits an error such as a segfault or panic. The LLVM libFuzzer page says the run ends by an execution count or a time limit, that new coverage-increasing inputs are added to the corpus, that the fuzzer reports crashes, sanitizer failures and timeouts, and that bugs may accumulate undetected without sanitizers. It does not say that a run without a crash shows correctness. A target only detects what its harness checks (inference).
## Applies when
- A claim says code was fuzzed and is correct, robust, memory-safe or free of bugs, or cites a fuzz run as assurance.
## Preconditions
- The fuzz target name, command line, budget, corpus identity and any crash artifacts are available.
## Exceptions
- WHEN the claim is only that no crash was found within the recorded budget and corpus THEN ADOPT: the PASS line can apply; state the budget, corpus and sanitizers.
- WHEN the fuzzing tool cannot run in this environment THEN BLOCKED(missing_tool): report NOT_RUN and name the tool.
## Alternatives
- Add property tests or assertions to the harness so wrong results, not only crashes, are detected.
- Extend the budget, keep the corpus and rerun saved crash inputs as regression tests.
## Trade-offs
- Longer runs cost compute and show diminishing returns; the claim stays narrow however long the run is.
## Required evidence
- [observed] 1 when the fuzz run ran and ended by its own limit or by a crash, else 0 {fields: fuzz_ran}
- [observed] exit status of the run {fields: exit}
- [observed] number of crash, sanitizer or timeout artifacts produced {fields: crashes_found}
- [observed] 1 when the executions or time budget and the starting corpus are recorded, else 0 {fields: budget_recorded}
- [observed] 1 when the claim is correctness, robustness or absence of bugs rather than no crash found, else 0 {fields: claim_is_correctness}
## Verification
- tool or parser error -> ERROR
- fuzz_ran = 0 -> NOT_RUN
- crashes_found > 0 -> FAIL
- exit != 0 and crashes_found = 0 -> ERROR
- claim_is_correctness = 1 -> NOT_VERIFIED
- fuzz_ran = 1 and exit = 0 and crashes_found = 0 and budget_recorded = 1 and claim_is_correctness = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the budget, corpus and what the harness checks; ask only when the claim gates a release or a safety review.
## References
- https://rust-fuzz.github.io/book/cargo-fuzz/tutorial.html (retrieved 2026-12-03)
- https://llvm.org/docs/LibFuzzer.html (retrieved 2026-12-03)
