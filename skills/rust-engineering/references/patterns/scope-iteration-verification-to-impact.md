---
id: scope-iteration-verification-to-impact
version: "1"
constraint: invariant
applies-to: verification-scope
---
## Principle
An iteration step may be verified on the packages its change impacts, but a claim that the integrated change is verified needs a whole-workspace run that executed tests at the exact revision to be delivered; a check that skips code generation is never that evidence. An iteration PASS is scope-limited to the impacted packages and is never evidence for a claim with claim_is_final = 1.
## Rationale
The cargo test page says that with no package selection a virtual workspace selects all its members, that -p tests only the specified packages, that --workspace tests all members, and that the command compiles and executes unit, integration and documentation tests. The cargo check page says it compiles the packages without the final step of code generation, that some diagnostics are only emitted during code generation and so are not reported by it, and does not say it runs tests. The cargo metadata page says its output contains the workspace members and the resolved dependency graph. That the packages to retest are the changed packages plus those depending on them, and that a final claim needs a full run, are this pattern's own rules.
## Applies when
- A claim says that tests pass or behavior is verified for a change, either for one iteration step or for the integrated change, merge or release.
## Preconditions
- The claim is about executed behavior, not only that code type-checks, and the run cited for it is the one the fields below describe; a mixed claim is judged on its behavior part. The changed paths since the base and the cargo metadata dependency graph before and after the change are quoted. A field below is reported only after its observation was made; an unreported field gives NOT_VERIFIED and a reported 0 means the observation showed a gap.
## Exceptions
- WHEN the claim is only that the code type-checks THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. A claim that it builds is not covered by this exception.
## Alternatives
- Widen the package selection to the whole workspace.
- Narrow the claim to the packages and tests that actually ran.
## Trade-offs
- A targeted run saves time during iteration but can miss a dependent package; a full run costs more and is required once, at the integrated head, before the integrated claim.
## Required evidence
- [observed] 1 when the claim is that the integrated change, a merge or a release is verified, 0 when it is a claim for an iteration step {fields: claim_is_final}
- [observed] 1 when the run was cargo check or another run that skips code generation or does not execute tests, else 0 {fields: check_only}
- [observed] 1 when at least one test executed and the run is PASS under separate-tool-failure-from-pass and verify-empty-test-selection, else 0 {fields: tests_executed}
- [observed] 1 when the run has no name filter, skip, target-kind restriction, --no-run or --exclude narrower than the claim, and its features, profile, target triple and --locked equal those the claim states, else 0 {fields: run_matches_claim}
- [observed] 1 when the run's source revision is the revision the claim names, for a final claim the exact merge-result commit that will be delivered with its sha quoted, and the tree was clean, else 0 {fields: run_at_revision}
- [observed] 1 when every changed path maps to a package or counts as workspace-level (a path outside every package does), and the packages to retest are the changed packages plus every package depending on them by any dependency kind in the union of the before and after dependency graphs, else 0 {fields: impact_computed}
- [observed] 1 when the run selected every impacted package, else 0 {fields: scope_covers_impact}
- [observed] 1 when a changed path is a workspace manifest, lock file, toolchain file, Cargo configuration file, build-wide environment setting or a path outside every package, else 0 {fields: workspace_level_changed}
- [observed] 1 when the quoted output lists every workspace member as built or tested; a default selection counts only if the output lists every member, since a non-virtual workspace selects its root package and default-members can be narrower, else 0 {fields: workspace_wide_run}
## Verification
- tool or parser error -> ERROR
- claim_is_final = 1 and check_only = 1 -> FAIL
- claim_is_final = 1 and check_only = 0 and tests_executed = 1 and run_matches_claim = 1 and run_at_revision = 1 and workspace_wide_run = 1 -> PASS
- claim_is_final = 0 and check_only = 0 and tests_executed = 1 and run_matches_claim = 1 and run_at_revision = 1 and impact_computed = 1 and workspace_level_changed = 0 and scope_covers_impact = 1 -> PASS
- claim_is_final = 0 and check_only = 0 and tests_executed = 1 and run_matches_claim = 1 and run_at_revision = 1 and impact_computed = 1 and workspace_level_changed = 1 and workspace_wide_run = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the evidence offered cannot support a final claim, not that a test failed. Report which scope ran, rerun the whole workspace at the integrated head, and state the claim as limited to the packages that ran until then.
## References
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/commands/cargo-check.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/commands/cargo-metadata.html (retrieved 2026-11-28)
