---
id: claim-msrv-only-from-a-build-with-that-toolchain
version: "1"
constraint: invariant
applies-to: msrv-claim
---
## Principle
A minimum supported Rust version holds only where the crate was built and tested with that toolchain on the locked dependency set; the rust-version field is a declaration, not evidence.
## Rationale
The Cargo book says rust-version declares the oldest toolchain a package supports, that Cargo then reports a clear error on an older one, and that declaring it commits the author to functionality that works on that version under every feature and is tested there, ideally in CI. It also points to third-party cargo-msrv for finding the actual minimum. Setting the field without testing undermines that promise. The field alone proves neither compilation nor passing tests.
## Applies when
- A claim states the minimum supported Rust version, says the crate builds on an older toolchain, or relies on a rust-version value.
## Preconditions
- The toolchain version output, the command line and its exit status are quoted.
- For a test claim, separate-tool-failure-from-pass must give PASS; the run_passed field carries that check here.
## Exceptions
- WHEN the project declares no rust-version and the claim names none THEN NOT_APPLICABLE: this pattern issues no verdict.
- WHEN the named toolchain is not installed and installing needs approval THEN BLOCKED(missing_tool): report NOT_RUN and name the toolchain.
## Alternatives
- Narrow the claim to the toolchain that was used, quoting its version.
- Run the check in CI on the declared version and cite that run.
## Trade-offs
- An extra toolchain build costs time and disk; dependencies may force a higher floor than the manifest says, which is exactly what the run finds.
## Required evidence
- [observed] 1 when the rust-version in the manifest equals the version being claimed, else 0 {fields: declared_matches}
- [observed] 1 when the quoted toolchain version output matches the claimed version, else 0 {fields: toolchain_matches}
- [observed] 1 when the quoted command line contains --locked or --frozen on the committed Cargo.lock, else 0 {fields: locked_flag}
- [observed] 1 when the run covered every feature and target the claim covers, 0 when unknown {fields: scope_covered}
- [observed] 1 when the build and the tests ran under that toolchain, else 0 {fields: toolchain_run}
- [observed] 1 when the run passed under separate-tool-failure-from-pass, else 0 {fields: run_passed}
## Verification
- tool or parser error -> ERROR
- toolchain_run = 0 -> NOT_RUN
- toolchain_matches = 1 and locked_flag = 1 and scope_covered = 1 and run_passed = 0 -> FAIL
- declared_matches = 1 and toolchain_matches = 1 and locked_flag = 1 and scope_covered = 1 and toolchain_run = 1 and run_passed = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the toolchain, flags and failing output; ask before changing the declared version or the dependency set.
## References
- https://doc.rust-lang.org/cargo/reference/rust-version.html (retrieved 2026-12-03)
