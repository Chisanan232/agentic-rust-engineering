---
id: use-explicit-lifetimes-only-when-elision-cannot-state-the-contract
version: "1"
constraint: default
applies-to: lifetime-choice
---
## Principle
Write explicit lifetime parameters only where the elided signature would not state the relation between inputs and outputs that the code needs, and name that relation; an owned return value is the alternative when no borrow is needed.
## Rationale
The Rust Reference defines lifetime elision as rules the compiler applies to function signatures, and the Rust Book says these rules are not for programmers to follow but encode common patterns, and that they do not give full inference: when ambiguity remains, annotations are required. Each elided output lifetime comes from a specific input by those rules, so an explicit annotation that restates the same relation adds noise, while one that states a different relation changes the contract. This is knowledge guidance, not measured: preferring elision when it states the contract is this pattern's own inference, and no measurement here shows it helps readability or correctness.
## Applies when
- A change adds, removes or widens lifetime parameters in a signature or struct, or recommends returning a reference instead of an owned value.
## Preconditions
- The signature before and after is readable, and the intended relation of each returned reference to the inputs is stated in words.
## Exceptions
- WHEN the elision rules leave the output lifetime ambiguous and the compiler rejects the signature THEN ADOPT: explicit lifetimes, naming the input each output borrows from.
- WHEN the signature is part of a public API and the lifetime change alters what callers may write THEN BLOCKED(unsafe_scope): a compatibility change needs the user's approval and claim-semver-compatibility-only-from-tool-output.
- WHEN the data must outlive the call and no input owns it THEN ADOPT: an owned return value, not a longer lifetime.
## Alternatives
- Return an owned value and accept one allocation or copy.
- Store an index or key instead of a reference in a struct.
## Trade-offs
- A returned reference avoids a copy but ties the caller to the input's lifetime; extra named lifetimes make the relation explicit but lengthen every signature.
## Required evidence
- [observed] 1 when the elided form was compiled or read against the elision rules and the result recorded, else 0 {fields: elision_checked}
- [observed] 1 when the relation of each returned reference to its inputs is stated, else 0 {fields: relation_named}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision, else 0 {fields: check_ran}
- [observed] 1 when those tests pass under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
## Verification
- tool or parser error -> ERROR
- check_ran = 0 -> NOT_RUN
- check_ran = 1 and tests_pass = 0 -> FAIL
- elision_checked = 1 and relation_named = 1 and check_ran = 1 and tests_pass = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- A compile error on the elided form is the evidence for explicit lifetimes; a guess is not. A public signature change goes to the user.
## References
- https://doc.rust-lang.org/reference/lifetime-elision.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/book/ch10-03-lifetime-syntax.html (retrieved 2026-12-08)
