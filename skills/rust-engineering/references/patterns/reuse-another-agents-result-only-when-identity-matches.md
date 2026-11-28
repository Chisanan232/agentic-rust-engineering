---
id: reuse-another-agents-result-only-when-identity-matches
version: "1"
constraint: invariant
applies-to: cross-agent-evidence
---
## Principle
Another agent's PASS is a claim, not evidence for your task, until its receipt shows the same source revision, dependency lock, toolchain, flags and resolved features, and covers the packages and scope you are claiming.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories, that the release profile and user-defined profiles use separate directories, and that the layout varies with the target. The features page says that when a dependency is used by several packages Cargo builds it with the union of all features enabled on it, so the features a result was built with depend on which packages were selected. The Cargo.lock guide says the lock file holds exact dependency information. None of these pages says a result transfers between runs that differ in these inputs, so the reader must compare the inputs instead of trusting the verdict. This pattern makes no claim about how fast a rebuild is or about any cache implementation.
## Applies when
- A result, build or test verdict produced by another agent, session or earlier run is about to be cited or used to skip a check for the current task.
## Preconditions
- A build receipt (schema build-receipt) and the verification receipt it points to were read, and the current source revision, lock file, toolchain, flags and feature set are known.
- The current claim names the packages and the scope it covers.
## Exceptions
- WHEN the current task reruns the check itself THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict; the new run is the evidence.
## Alternatives
- Rerun only the affected packages and their dependents under the current identity.
- Cite the other result as unverified background and narrow the claim to what the current run verified.
## Trade-offs
- Rechecking identity costs a read of two receipts; skipping it can ship a result that never applied to the code being delivered.
## Required evidence
- [observed] 1 when the build receipt and the verification receipt it names were both read and are schema-valid, else 0 {fields: receipt_read}
- [observed] 1 when the verification receipt reports PASS under separate-tool-failure-from-pass, else 0 {fields: receipt_pass}
- [observed] 1 when the receipt commit equals the current commit, or the files changed since lie outside the receipt packages and everything depending on them, else 0 {fields: commit_current}
- [observed] 1 when the receipt lock file hash equals the current lock file hash, else 0 {fields: lock_same}
- [observed] 1 when the receipt rustc version, host, target and profile equal the current ones, else 0 {fields: toolchain_same}
- [observed] 1 when the receipt build flags hash equals the current one, else 0 {fields: flags_same}
- [observed] 1 when the receipt resolved feature set equals the one the current task would build, else 0 {fields: features_same}
- [observed] 1 when the receipt packages include every package in the current claim, else 0 {fields: packages_cover}
- [observed] 1 when nothing in the current claim appears in the receipt unverified scope, else 0 {fields: scope_covered}
- [observed] 1 when the receipt cache mode is none or private, or its producer receipt was read and itself passes this pattern, else 0 {fields: cache_provenance}
## Verification
- tool or parser error -> ERROR
- receipt_read = 1 and (commit_current = 0 or lock_same = 0 or toolchain_same = 0 or flags_same = 0 or features_same = 0) -> FAIL
- receipt_read = 1 and receipt_pass = 1 and commit_current = 1 and lock_same = 1 and toolchain_same = 1 and flags_same = 1 and features_same = 1 and packages_cover = 1 and scope_covered = 1 and cache_provenance = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report which identity field differed or was unknown and rerun the narrowest affected scope; do not cite the other result as passing for this task.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/reference/features.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/guide/cargo-toml-vs-cargo-lock.html (retrieved 2026-11-27)
