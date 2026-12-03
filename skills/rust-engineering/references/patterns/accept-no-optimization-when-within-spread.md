---
id: accept-no-optimization-when-within-spread
version: "2"
constraint: default
applies-to: perf-acceptance
---
## Principle
A speed, size or cost improvement is claimed only when two measurements of the same thing have strictly separated sample ranges in the better direction and the tests pass; when the ranges overlap or touch, or cannot be compared, the correct outcome is to keep the code unchanged and report no optimization warranted.
## Rationale
The Rust Performance Book says wall time is noisy and small memory-layout shifts can swing it, so a small difference between two runs is not evidence. The comparison vocabulary IMPROVED, REGRESSED, INCONCLUSIVE and INCOMPARABLE and its separation rule are this project's own (the benchmark comparison script and the trade-offs reference); it is not a significance test. That a failing test makes a faster change a failed claim is this pattern's own rule.
## Applies when
- A claim says a change improved performance, or a candidate is proposed because it is faster, smaller or cheaper.
## Preconditions
- The two sample sets use the same workload, build, cache state and environment, with at least 2 samples each. The comparison is the script's verdict, or the same rule applied by hand and said so. A field below is reported only after the observation was made; an unreported field gives NOT_VERIFIED.
## Exceptions
- WHEN the comparison is INCONCLUSIVE THEN REJECT: keep the code unchanged and report no optimization warranted, with the sample counts.
- WHEN the comparison is INCOMPARABLE THEN BLOCKED(insufficient_evidence): re-measure both sides under identical conditions; do not compare.
- WHEN the change is needed for correctness, security or a compatibility contract and makes no performance claim THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
## Alternatives
- Take more samples under the same conditions and compare again, or use a less noisy metric and say which.
## Trade-offs
- More samples cost time; accepting the spread forgoes a gain that may be real but is not shown.
## Required evidence
- [observed] 1 when the comparison ran, by the script or by hand, and its result was recorded, else 0 {fields: compare_ran}
- [observed] 1 when the verdict is IMPROVED, else 0 {fields: verdict_improved}
- [observed] 1 when the verdict is REGRESSED, else 0 {fields: verdict_regressed}
- [observed] 1 when the verdict is INCONCLUSIVE, else 0 {fields: verdict_inconclusive}
- [observed] 1 when the verdict is INCOMPARABLE, else 0 {fields: verdict_incomparable}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision and are PASS under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
- [observed] 1 when those tests ran and at least one failed, else 0 {fields: tests_failed}
## Verification
- tool or parser error -> ERROR
- tests_failed = 1 -> FAIL
- compare_ran = 1 and verdict_regressed = 1 -> FAIL
- compare_ran = 1 and verdict_improved = 1 and verdict_regressed = 0 and verdict_inconclusive = 0 and verdict_incomparable = 0 and tests_pass = 1 and tests_failed = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL means the change is slower or breaks a test: revert or fix it. NOT_VERIFIED means no improvement is shown: do not report one; report the verdict and the sample counts, or re-measure.
## References
- https://nnethercote.github.io/perf-book/benchmarking.html (retrieved 2026-12-03)
