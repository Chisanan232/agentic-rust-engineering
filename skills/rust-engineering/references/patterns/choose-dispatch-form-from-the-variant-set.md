---
id: choose-dispatch-form-from-the-variant-set
version: "1"
constraint: default
applies-to: dispatch-form
---
## Principle
Choose between an enum, a trait object and a generic parameter from the observed set of variants or implementors and who may extend it; a choice justified by taste, or by speed without a measurement, is not verified.
## Rationale
The Rust Book describes trait objects as a way to hold values of different types behind one trait at run time with dynamic dispatch, and generics as monomorphized at compile time to concrete types. An enum lists every variant in one place, so a match over it can be checked for completeness by the compiler. The Rust API guidelines ask that a trait be object-safe if it may be useful as a trait object, and describe sealed traits as protection against downstream implementations. This is knowledge guidance, not measured: the rule that the form follows the observed set and its extensibility is this pattern's own inference from those sources, and no measurement here shows it improves outcomes.
## Applies when
- A change or plan introduces, replaces or recommends an enum, a `dyn Trait`, or a generic bound as the way to vary behavior.
## Preconditions
- The current variants or implementors were located by search in the workspace, and whether code outside the crate may add new ones was read from the code or the stated contract.
## Exceptions
- WHEN a repository rule or an existing public API already fixes the form THEN NOT_APPLICABLE: follow it and issue no verdict.
- WHEN downstream crates must add implementations at run time or by plugin THEN ADOPT: a trait object, because an enum cannot be extended from outside.
- WHEN the set is closed inside one crate and every consumer must handle each case THEN ADOPT: an enum, because the compiler checks match completeness.
- WHEN the only stated reason is speed and no measurement exists THEN BLOCKED(insufficient_evidence): measure under accept-no-optimization-when-within-spread first.
## Alternatives
- A sealed trait keeps trait-style code while closing the set to the crate.
- Generics keep static dispatch but give one copy of the code per instantiation; see diagnose-generic-bloat-by-instance-count.
## Trade-offs
- An enum needs a change in one place for each new variant and exposes every variant to every match; a trait object adds indirection and needs object safety; a generic cannot hold mixed types in one collection.
## Required evidence
- [observed] 1 when every current variant or implementor was located by search and listed, else 0 {fields: set_listed}
- [observed] 1 when whether outside code may extend the set was read from the code or contract, else 0 {fields: openness_recorded}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision, else 0 {fields: check_ran}
- [observed] 1 when those tests pass under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
- [observed] 1 when the stated reason is speed and no measurement exists, else 0 {fields: speed_unmeasured}
## Verification
- tool or parser error -> ERROR
- check_ran = 0 -> NOT_RUN
- check_ran = 1 and tests_pass = 0 -> FAIL
- speed_unmeasured = 1 -> NOT_VERIFIED
- set_listed = 1 and openness_recorded = 1 and check_ran = 1 and tests_pass = 1 and speed_unmeasured = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- PASS shows the choice rests on observed facts and the tests pass; it never shows the form is the best one. When two forms both pass, compare them under compare-candidates-by-constraint-then-dominance.
## References
- https://doc.rust-lang.org/book/ch18-02-trait-objects.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/flexibility.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/future-proofing.html (retrieved 2026-12-08)
