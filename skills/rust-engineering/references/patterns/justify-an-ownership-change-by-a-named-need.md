---
id: justify-an-ownership-change-by-a-named-need
version: "1"
constraint: default
applies-to: ownership-change
---
## Principle
Adding or removing a clone, an owned parameter or a reference-counted handle is verified only when the code reason a second owner is or is not needed is named; making a borrow-checker error disappear is not a reason, and a speed reason needs a measurement.
## Rationale
The Rust Book presents ownership and borrowing as the rules the compiler enforces so that each value has one owner and references do not outlive it, and the standard library documents `Clone` as an explicit duplication that may be expensive. A clone that only silences a compiler error can hide a design problem such as a value used after it was moved, and removing a clone without that reasoning can break a caller. The Book also notes that the compiler's checks apply at compile time, so the tests are the evidence that behavior is unchanged. This is knowledge guidance, not measured: the requirement to name the need is this pattern's own inference, and no measurement here shows how often clones are wasteful.
## Applies when
- A change or review adds, removes or calls for `clone`, `to_owned`, `to_string`, `Rc` or `Arc` around a value, or changes a parameter between a reference and an owned value.
## Preconditions
- The code that uses the value after the change is readable, so the reason can be tied to a line.
## Exceptions
- WHEN the type is Copy THEN NOT_APPLICABLE: copying is not an ownership decision.
- WHEN the value must move to another thread or into a `'static` context THEN ADOPT: the owned value is the named need.
- WHEN the code is in a test or an example THEN NOT_APPLICABLE: clarity outranks allocation there.
- WHEN removal of a clone is claimed for speed with no measurement THEN BLOCKED(insufficient_evidence): measure under profile-before-optimizing.
## Alternatives
- Borrow instead and let the caller decide where to copy.
- Restructure so the earlier use ends before the move.
## Trade-offs
- A borrowed parameter ties the caller to the value's lifetime; an owned parameter costs an allocation or copy when the caller must clone it.
## Required evidence
- [observed] 1 when the line that needs, or no longer needs, a second owner is named, else 0 {fields: need_named}
- [observed] 1 when the only recorded reason is that a compiler error went away, else 0 {fields: error_only}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision, else 0 {fields: check_ran}
- [observed] 1 when those tests pass under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
- [observed] 1 when the stated reason is speed and no measurement exists, else 0 {fields: speed_unmeasured}
## Verification
- tool or parser error -> ERROR
- check_ran = 0 -> NOT_RUN
- check_ran = 1 and tests_pass = 0 -> FAIL
- error_only = 1 or speed_unmeasured = 1 -> NOT_VERIFIED
- need_named = 1 and error_only = 0 and check_ran = 1 and tests_pass = 1 and speed_unmeasured = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- NOT_VERIFIED means the reason is missing: state it or revert the change. Never present a clone as free or as harmful without a measurement.
## References
- https://doc.rust-lang.org/book/ch04-02-references-and-borrowing.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/std/clone/trait.Clone.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/flexibility.html (retrieved 2026-12-08)
