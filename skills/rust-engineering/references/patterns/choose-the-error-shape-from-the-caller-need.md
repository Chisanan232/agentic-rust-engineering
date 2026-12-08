---
id: choose-the-error-shape-from-the-caller-need
version: "1"
constraint: default
applies-to: error-shape
---
## Principle
Choose a typed error, an opaque error or a panic from what callers must do with the failure, and count every unwrap, expect and panic in the changed non-test code that has no stated invariant; a bare unwrap on input the program does not control is not verified.
## Rationale
The Rust Book says to prefer a Result when failure is expected and the caller may recover, and a panic for states the code cannot continue from or that break a stated contract; it also says unwrap and expect are acceptable in examples, prototypes and tests, and when the code knows more than the compiler. The Rust API guidelines ask that error types be meaningful and well-behaved, and the standard library documents `Error` as the trait for such types. Whether callers match on a cause or only report it decides typed versus opaque; that rule is this pattern's own inference. This is knowledge guidance, not measured: no measurement here shows which shape reduces defects.
## Applies when
- A change adds an error type, changes a function's return type to or from Result, or adds or removes unwrap, expect or panic in non-test code.
## Preconditions
- What the callers in the workspace do with the failure was read from the code, and the changed non-test code can be searched for unwrap, expect, panic and unchecked indexing.
## Exceptions
- WHEN the code is a test, an example or a throwaway prototype THEN NOT_APPLICABLE: the Book allows unwrap and expect there.
- WHEN an unwrap or expect is justified by a stated invariant the code just established THEN ADOPT: keep it and put the invariant in the expect message or a comment.
- WHEN callers must branch on the cause THEN ADOPT: a typed error that names each cause.
- WHEN a library public error type changes its variants THEN BLOCKED(unsafe_scope): that is a compatibility change for the user to approve.
## Alternatives
- An opaque error with context when callers only report or log the failure.
- A panic for a broken invariant instead of threading an error nobody can handle.
## Trade-offs
- A typed error is a public contract and a breaking change to extend unless marked non-exhaustive; an opaque error loses the ability to match; a panic ends the thread or process.
## Required evidence
- [observed] 1 when what callers do with the failure was read from the code, else 0 {fields: caller_need_named}
- [observed] the count of unwrap, expect or panic sites in changed non-test code with no stated invariant {fields: unjustified_panics}
- [observed] 1 when every new public error type implements Display and std::error::Error, or none was added, else 0 {fields: error_trait_ok}
- [observed] 1 when the tests that exercise the changed code ran at the changed revision, else 0 {fields: check_ran}
- [observed] 1 when those tests pass under verify-empty-test-selection and separate-tool-failure-from-pass, else 0 {fields: tests_pass}
## Verification
- tool or parser error -> ERROR
- check_ran = 0 -> NOT_RUN
- check_ran = 1 and tests_pass = 0 -> FAIL
- unjustified_panics > 0 -> FAIL
- caller_need_named = 1 and unjustified_panics = 0 and error_trait_ok = 1 and check_ran = 1 and tests_pass = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- A count above zero means: state the invariant, return an error, or ask the user. PASS never shows the errors are handled correctly, only that none is unexplained.
## References
- https://doc.rust-lang.org/book/ch09-03-to-panic-or-not-to-panic.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/interoperability.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/std/error/trait.Error.html (retrieved 2026-12-08)
