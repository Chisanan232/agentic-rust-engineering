---
id: add-a-newtype-or-builder-only-for-a-named-need
version: "1"
constraint: approval-gated
applies-to: api-shape
---
## Principle
Add a newtype, a builder or a new constructor to a public API only for a named need, such as an invariant it enforces, same-typed arguments that can be swapped, or many optional parameters; for a public item the change also needs a semver result from a tool.
## Rationale
The Rust API guidelines say newtypes provide static distinctions and can encapsulate implementation details, that arguments should convey meaning through types and not through bool or Option, and that builders suit construction of complex values. Each of these adds a public type or function that users depend on, and the Cargo book treats added and removed public items as compatibility questions. This is knowledge guidance, not measured: requiring a named need and a tool result before changing a public surface is this pattern's own inference, and no measurement here shows that these shapes reduce misuse.
## Applies when
- A change or review adds or recommends a newtype, a builder, a constructor, or a type in place of a bool or Option argument.
## Preconditions
- Whether the item is exported from the crate is read from the code, and the need is stated in one sentence.
## Exceptions
- WHEN the item is private to the crate THEN ADOPT: the tests are enough, and no compatibility claim is made.
- WHEN a public item changes and no approval for a compatibility change was given THEN BLOCKED(unsafe_scope): ask the user before changing the public surface.
- WHEN a function has few parameters of distinct types and no invariant THEN REJECT: a plain function is simpler.
## Alternatives
- Keep the plain function and document the parameters.
- A private newtype inside the module, exposing only the validated constructor.
## Trade-offs
- A newtype adds a conversion and a type to learn; a builder adds code and can hide required fields until run time unless the type state enforces them.
## Required evidence
- [observed] 1 when the need is stated as an invariant, a swap risk or a parameter count, else 0 {fields: need_named}
- [observed] 1 when the item is exported from the crate, else 0 {fields: public_item}
- [observed] 1 when a semver comparison on the named baseline reached PASS under claim-semver-compatibility-only-from-tool-output, else 0 {fields: semver_pass}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision, else 0 {fields: check_ran}
- [observed] 1 when those tests pass under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
## Verification
- tool or parser error -> ERROR
- check_ran = 0 -> NOT_RUN
- check_ran = 1 and tests_pass = 0 -> FAIL
- need_named = 1 and public_item = 0 and check_ran = 1 and tests_pass = 1 -> PASS
- need_named = 1 and public_item = 1 and semver_pass = 1 and check_ran = 1 and tests_pass = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- A public change without approval goes to the user with the need and the semver result. PASS never shows the new shape is easier to use.
## References
- https://rust-lang.github.io/api-guidelines/type-safety.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/future-proofing.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/reference/semver.html (retrieved 2026-12-08)
