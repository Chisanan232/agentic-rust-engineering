---
id: widen-verification-on-feature-doc-or-abi-change
version: "1"
constraint: invariant
applies-to: verification-widening
---
## Principle
A change that touched features, documentation, public API or ABI, build scripts or workspace-level files is not verified by an impacted-package selection; widen the run or report NOT_VERIFIED with the unverified scope listed.
## Rationale
The Cargo documentation says default runs cover only the default feature set, that `cargo test` runs doc tests by default, and that a SemVer-relevant change is judged on the public API, not on whether the edited package's tests pass. cargo-semver-checks documents API linting only and says it misses some violations. That a build script, proc-macro, native code or workspace-level change needs a wider run is this pattern's own rule.
## Applies when
- A claim says a change is verified, and the run cited for it is narrower than the whole change.
## Preconditions
- The changed paths and the manifest, feature and crate-type declarations before and after are quoted. A field is reported only after its observation was made; an unreported field gives NOT_VERIFIED.
## Exceptions
- WHEN the claim is only that the code type-checks THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
- WHEN the repository's CI or instruction files that define the required runs cannot be read THEN BLOCKED(insufficient_evidence): report the claim unverified and say what was missing.
## Alternatives
- Narrow the claim to the impacted packages that ran and list the rest as unverified scope.
## Trade-offs
- A feature matrix, doc tests, a workspace build and an API check cost time; skipping them leaves the claim unverified, not cheaper.
## Required evidence
- [observed] 1 when the change touched a manifest or feature, a documentation path, public API or ABI surface, a build script, proc-macro, native code or links key, or a workspace-level file, else 0 {fields: trigger_touched}
- [observed] 1 when the change touched pub items, crate types, extern blocks, repr attributes or headers, else 0 {fields: api_surface_changed}
- [observed] 1 when the impacted-package run is PASS under verify-empty-test-selection and separate-tool-failure-from-pass at the exact revision, else 0 {fields: selection_pass}
- [observed] 1 when a run covered every widening the touched categories require (the feature combinations the repository defines, doc tests, a whole-workspace build, every member) at the exact revision, and is PASS under both patterns, else 0 {fields: wider_run_pass}
- [observed] 1 when an API compatibility check ran to completion with its exit status recorded, else 0 {fields: api_check_ran}
- [observed] 1 when that check reported a violation, else 0 {fields: api_violation}
## Verification
- tool or parser error -> ERROR
- trigger_touched = 1 and api_surface_changed = 1 and api_check_ran = 1 and api_violation = 1 -> FAIL
- trigger_touched = 0 and api_surface_changed = 0 and selection_pass = 1 -> PASS
- trigger_touched = 1 and api_surface_changed = 0 and wider_run_pass = 1 -> PASS
- trigger_touched = 1 and api_surface_changed = 1 and wider_run_pass = 1 and api_check_ran = 1 and api_violation = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- NOT_VERIFIED here means the evidence cannot support the claim, not that a test failed. Record each unrun item in the receipt's unverified scope and ask the user only if the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/reference/features.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/reference/semver.html (retrieved 2026-12-03)
- https://github.com/obi1kenobi/cargo-semver-checks (retrieved 2026-12-03)
