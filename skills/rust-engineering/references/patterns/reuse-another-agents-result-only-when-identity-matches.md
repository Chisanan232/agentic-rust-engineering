---
id: reuse-another-agents-result-only-when-identity-matches
version: "2"
constraint: invariant
applies-to: cross-agent-evidence
---
## Principle
Another agent's PASS is a claim, not evidence for your task, until its receipt shows the same source state, dependency lock, toolchain, flags and resolved features, a run kind that covers your claim, and coverage of the packages and scope you are claiming.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories, that the release profile and user-defined profiles use separate directories, and that the layout varies with the target. The features page says that when a dependency is used by several packages Cargo builds it with the union of all features enabled on it. The Cargo.lock guide says the lock file holds exact dependency information. These pages describe what a build depends on; they do not describe receipts. The comparison rules below are this pattern's own rules for deciding whether a result is evidence for a different task, not statements by Cargo. This pattern makes no claim about rebuild speed or any cache implementation.
## Applies when
- A result, build or test verdict produced by another agent, session or earlier run is about to be cited or used to skip a check for the current task.
## Preconditions
- A build receipt (schema build-receipt) and the verification receipt it names were read from a path the current task trusts, such as the same repository or an agreed location. A fabricated but self-consistent receipt is not detected by this pattern.
- The current claim names the packages, targets and run kind it relies on, and the current source state, lock file, toolchain, flags and feature set are known. A field below is reported only after its comparison was made; a comparison not made is left unreported, which gives NOT_VERIFIED, and a reported 0 means the comparison showed a difference.
## Exceptions
- WHEN the current task reruns the whole claimed check itself THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict; the new run is the evidence. A rerun of only some of the claim leaves this pattern applying to the reused part.
## Alternatives
- Rerun the affected packages and everything that depends on them under the current identity.
- Cite the other result as unverified background and narrow the claim to what the current run verified.
## Trade-offs
- Checking identity costs a read of two receipts and a dependency query; skipping it can ship a result that never applied to the code being delivered.
## Required evidence
- [observed] 1 when the build receipt and the verification receipt it names were both read, the receipt is schema-valid, and the verification receipt bytes hash to the receipt's verification hash, else 0 {fields: receipt_read}
- [observed] 1 when the verification receipt reports PASS under separate-tool-failure-from-pass and, for a test claim, a non-empty selection under verify-empty-test-selection, else 0 {fields: receipt_pass}
- [observed] 1 when the receipt commit equals the current commit, both trees are clean or both dirty with equal diff hash taken over staged, unstaged and untracked files, and submodule hashes are equal or both absent; or when the receipt tree was clean and a quoted git diff from the receipt commit to the current working tree, including staged, unstaged and untracked files and submodule contents, together with the quoted cargo metadata, shows every changed path outside the receipt packages and everything they transitively depend on, with any change to a workspace-level, config, toolchain, patch, build-script input or compiler dependency-info file counted inside; 0 when the comparison shows a difference {fields: source_same}
- [observed] 1 when the receipt lock file hash equals the current lock file hash, else 0 {fields: lock_same}
- [observed] 1 when the receipt rustc commit hash, channel, host, target and profile equal the current ones, else 0 {fields: toolchain_same}
- [observed] 1 when the receipt flags recipe label equals the label used for the current flags hash and that recipe covers RUSTFLAGS, cargo config files, relevant environment variables, wrappers and the linker, else 0 {fields: flags_comparable}
- [observed] 1 when the receipt flags hash equals the current flags hash computed with that same recipe, else 0 {fields: flags_same}
- [observed] 1 when the receipt resolved feature set equals the one cargo reports for the same package selection the claim uses, else 0 {fields: features_same}
- [observed] 1 when every package and target in the current claim is named in the receipt packages, else 0 {fields: packages_cover}
- [observed] 1 when each claimed item matches a verified item by exact package or target name and none appears in the receipt unverified scope, else 0 {fields: scope_covered}
- [observed] 1 when the receipt run kind equals or subsumes the kind the claim relies on, else 0 {fields: run_kind_covers}
- [observed] 1 when the receipt says no artifact was reused, or its producer receipt was read, hashes to the named value and matches this identity with no further reuse, else 0 {fields: cache_provenance}
## Verification
- tool or parser error -> ERROR
- receipt_read = 1 and (source_same = 0 or lock_same = 0 or toolchain_same = 0 or features_same = 0 or (flags_comparable = 1 and flags_same = 0)) -> FAIL
- receipt_read = 1 and receipt_pass = 1 and source_same = 1 and lock_same = 1 and toolchain_same = 1 and flags_comparable = 1 and flags_same = 1 and features_same = 1 and packages_cover = 1 and scope_covered = 1 and run_kind_covers = 1 and cache_provenance = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the identity comparison was made and shows a difference, not that the other agent's build failed. Report which field differed and rerun the narrowest affected scope; do not cite the other result as passing for this task. A malformed, unreadable or uncompared receipt is NOT_VERIFIED.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/reference/features.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/guide/cargo-toml-vs-cargo-lock.html (retrieved 2026-11-27)
