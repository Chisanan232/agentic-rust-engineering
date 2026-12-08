---
id: rewrite-between-iterator-and-loop-only-with-equivalence-evidence
version: "1"
constraint: default
applies-to: iterator-or-loop
---
## Principle
Rewriting a loop as an iterator chain, or the reverse, is verified by tests that ran on the rewritten code and by a recorded check of laziness, early exit and side-effect order; a claim that one form is faster or clearer needs its own evidence.
## Rationale
The standard library documents iterators as lazy: adapters do nothing until a consumer drives them, so a chain that is built but not consumed does no work and side effects in closures may run in a different order or number of times than in a loop. The Rust Book compares an iterator version and a loop version of a search in its performance chapter, reports similar results in that benchmark, and calls iterators a zero-cost abstraction; that is one benchmark in one version, not a rule for any code. This is knowledge guidance, not measured: the equivalence check is this pattern's own inference, and no measurement here shows either form is clearer.
## Applies when
- A change rewrites a for or while loop as an iterator chain or an iterator chain as a loop, or a review asks for that rewrite.
## Preconditions
- The code before and after is readable, and any closure that has side effects or can return early is identified.
## Exceptions
- WHEN the rewrite changes only formatting and no control flow THEN NOT_APPLICABLE: no behavior question arises.
- WHEN a loop must break, continue or return from inside nested control flow that an adapter chain would obscure THEN ADOPT: keep or restore the loop.
- WHEN the rewrite is claimed for speed with no measurement THEN BLOCKED(insufficient_evidence): measure under accept-no-optimization-when-within-spread.
## Alternatives
- Keep the existing form when both are correct; unchanged code is a valid outcome.
- Extract the body into a named function and call it from either form.
## Trade-offs
- A chain states intent compactly but hides ordering and early exit; a loop makes control flow explicit and is longer; neither is shown here to be faster.
## Required evidence
- [observed] 1 when laziness, early exit and side-effect order of the old and new forms were compared and recorded, else 0 {fields: semantics_compared}
- [observed] 1 when the tests that exercise the rewritten code ran at the changed revision, else 0 {fields: check_ran}
- [observed] 1 when those tests pass under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
- [observed] 1 when the stated reason is speed and no measurement exists, else 0 {fields: speed_unmeasured}
## Verification
- tool or parser error -> ERROR
- check_ran = 0 -> NOT_RUN
- check_ran = 1 and tests_pass = 0 -> FAIL
- speed_unmeasured = 1 -> NOT_VERIFIED
- semantics_compared = 1 and check_ran = 1 and tests_pass = 1 and speed_unmeasured = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- PASS shows equivalence on the tests that ran only. If no test reaches the rewritten code, add one first or report NOT_VERIFIED.
## References
- https://doc.rust-lang.org/std/iter/index.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/book/ch13-04-performance.html (retrieved 2026-12-08)
