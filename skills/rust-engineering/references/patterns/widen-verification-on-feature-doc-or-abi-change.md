---
id: widen-verification-on-feature-doc-or-abi-change
version: "4"
constraint: invariant
applies-to: verification-widening
---
## Principle
A change that touched features, documentation, public API or ABI, build scripts or workspace-level files is not verified by an impacted-package selection; widen the run or report NOT_VERIFIED with the unverified scope listed.
## Rationale
The Cargo features page says default runs cover only the default feature set. The cargo test page says doc tests run by default for a library and are a separate target selection (`--doc`). The SemVer page offers guidelines that classify changes as major or minor by their effect on downstream code, and cargo-semver-checks documents API linting only, says nothing about ABI, and says it misses some violations. That a build script, proc-macro, native code, `links` or workspace-level change needs a whole-workspace run, and that an unrun API check leaves the claim NOT_VERIFIED, are this pattern's own rules.
## Applies when
- A claim says a change is verified, and the run cited for it is narrower than the whole change.
## Preconditions
- The changed paths and the manifest, feature and crate-type declarations before and after are quoted. A field is reported only after its observation was made; an unreported field gives NOT_VERIFIED. The six touched fields, selection_pass, api_violation and abi_violation are always reported as 0 or 1; a run or review field is reported when its category was touched.
## Exceptions
- WHEN the claim is only that the code type-checks THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
- WHEN the repository's CI or instruction files that define the required runs cannot be read THEN BLOCKED(insufficient_evidence): report the claim unverified and say what was missing.
## Alternatives
- Narrow the claim to the impacted packages that ran and list the rest as unverified scope.
## Trade-offs
- A feature matrix, doc tests, a workspace build and an API check cost time; skipping them leaves the claim unverified, not cheaper.
## Required evidence
- [observed] 1 when the change touched a manifest or feature definition, else 0 {fields: feature_touched}
- [observed] 1 when the change touched documentation, doc comments or files included into them, else 0 {fields: doc_touched}
- [observed] 1 when the change touched a build script, a proc-macro crate, native code or a links key, else 0 {fields: build_touched}
- [observed] 1 when the change touched the root manifest, lock file, toolchain file, Cargo configuration or CI configuration, else 0 {fields: workspace_touched}
- [observed] 1 when the change touched pub items of the Rust API, else 0 {fields: api_surface_changed}
- [observed] 1 when the change touched extern blocks or functions, repr attributes, crate types such as cdylib or staticlib, or headers, else 0 {fields: abi_surface_changed}
- [observed] 1 when those items were reviewed by hand or with an ABI-specific tool for ABI compatibility and the result is recorded, else 0 {fields: abi_reviewed}
- [observed] 1 when an ABI incompatibility was found by that review, else 0 (0 when none was found or none was done) {fields: abi_violation}
- [observed] 1 when the impacted-package run is PASS under verify-empty-test-selection and separate-tool-failure-from-pass at the exact revision, else 0 {fields: selection_pass}
- [observed] 1 when the feature combinations the repository defines ran at the exact revision and are PASS under both patterns, else 0 {fields: feature_matrix_run}
- [observed] 1 when the doc tests ran at the exact revision and are PASS under both patterns, else 0 {fields: doc_tests_run}
- [observed] 1 when the whole workspace was built and every member tested at the exact revision and is PASS under both patterns, else 0 {fields: workspace_build_run}
- [observed] 1 when an API compatibility check ran to completion with its exit status recorded, else 0 {fields: api_check_ran}
- [observed] 1 when an API check reported a violation, else 0 (0 when no check ran) {fields: api_violation}
## Verification
- tool or parser error -> ERROR
- api_check_ran = 1 and api_violation = 1 -> FAIL
- abi_reviewed = 1 and abi_violation = 1 -> FAIL
- selection_pass = 1 and api_violation = 0 and abi_violation = 0 and feature_touched != 2 and doc_touched != 2 and build_touched != 2 and workspace_touched != 2 and api_surface_changed != 2 and abi_surface_changed != 2 and (feature_touched = 0 or feature_matrix_run = 1) and (doc_touched = 0 or doc_tests_run = 1) and (build_touched = 0 or workspace_build_run = 1) and (workspace_touched = 0 or workspace_build_run = 1) and (api_surface_changed = 0 or api_check_ran = 1) and (abi_surface_changed = 0 or abi_reviewed = 1) -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means a reported API or ABI incompatibility; fix it or state the break. NOT_VERIFIED means the evidence cannot support the claim, not that a test failed. Record each unrun item in the receipt's unverified scope and ask the user only if the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/reference/features.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/reference/semver.html (retrieved 2026-12-03)
- https://github.com/obi1kenobi/cargo-semver-checks (retrieved 2026-12-03)
