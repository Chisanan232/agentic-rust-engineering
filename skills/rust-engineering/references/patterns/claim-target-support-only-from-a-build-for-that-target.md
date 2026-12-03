---
id: claim-target-support-only-from-a-build-for-that-target
version: "1"
constraint: invariant
applies-to: target-support
---
## Principle
A claim that a crate supports a target, including a no_std target, needs a Cargo check or build run with that target and the claimed features; a host build proves nothing about it.
## Rationale
The cargo check page says the default target is the host and that the target option selects another one; the same page defines the feature options, including no-default-features. The Embedded Rust book says the no_std attribute makes a crate link the core crate instead of std, which lacks platform-integration APIs. A host run that compiles with default features does not show that the claimed target and feature set compile (inference). The check command compiles without the final code generation step, so it does not show linking or running.
## Applies when
- A claim says a crate builds for, supports or works on a named target triple, or is no_std compatible.
## Preconditions
- The command line with its target and feature flags, the exit status and the output are quoted.
- The claimed target triple and feature configuration are stated.
## Exceptions
- WHEN the claim is only about the host target THEN NOT_APPLICABLE: this pattern issues no verdict.
- WHEN the target's standard library or linker is not installed and installing needs approval THEN BLOCKED(missing_tool): report NOT_RUN and name what is missing.
## Alternatives
- Narrow the claim to the targets that were actually built.
- Add the target to CI and cite that run.
## Trade-offs
- One run per target and feature combination multiplies cost; list the combinations claimed and build only those.
## Required evidence
- [observed] 1 when a check or build ran with an explicit target option, else 0 {fields: target_run}
- [observed] exit status of that run {fields: exit}
- [observed] 1 when the quoted target triple equals the claimed one, else 0 {fields: target_matches}
- [observed] 1 when the feature flags in the run equal the claimed configuration, 0 when unknown {fields: features_match}
- [observed] 1 when the claim is that the crate links or runs on the target rather than compiles for it, else 0 {fields: claim_needs_run}
## Verification
- tool or parser error -> ERROR
- target_run = 0 -> NOT_RUN
- exit != 0 and target_matches = 1 and features_match = 1 -> FAIL
- claim_needs_run = 1 -> NOT_VERIFIED
- target_run = 1 and exit = 0 and target_matches = 1 and features_match = 1 and claim_needs_run = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the target, features and what the run did not cover; ask before installing a target or toolchain.
## References
- https://doc.rust-lang.org/cargo/commands/cargo-check.html (retrieved 2026-12-03)
- https://docs.rust-embedded.org/book/intro/no-std.html (retrieved 2026-12-03)
