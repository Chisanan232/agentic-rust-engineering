---
id: check-overflow-in-the-claimed-profile
version: "1"
constraint: invariant
applies-to: overflow-profile
---
## Principle
A test run verifies arithmetic overflow behavior only for the profile settings it ran with, so a claim about another profile needs a run under that profile.
## Rationale
The Cargo book gives `overflow-checks` a default of on for the dev profile and off for the release profile, and lets a manifest or configuration change either. A suite that passes with checks on says little about a build that wraps silently, and the reverse. The effective setting is read from the resolved profile, not assumed from the profile's name.
## Applies when
- A test or build result is cited for a claim about arithmetic overflow, panics on overflow or release behavior.
## Preconditions
- The profile each command used and the profile the claim is about are known.
- For a test claim, separate-tool-failure-from-pass must give PASS; the run_passed field carries that check here.
## Exceptions
- WHEN the claim says nothing about arithmetic overflow THEN NOT_APPLICABLE: this pattern does not constrain it.
- WHEN making the claim true would need a change to a profile's `overflow-checks` THEN BLOCKED(unsafe_scope): that changes shipped behavior and cost; ask, and never change it only to improve a result.
## Alternatives
- Rerun the same tests under the profile the claim is about and compare.
- State the claim for the profile that was run and leave the other unverified.
## Trade-offs
- Another profile means another build and run, which costs time and disk; the claim can instead be narrowed.
## Required evidence
- [observed] 1 when the run passed under separate-tool-failure-from-pass, else 0 {fields: run_passed}
- [observed] 1 when the overflow-checks setting of the run and of the claimed profile were both read from the resolved build (manifest profile tables including per-package and build-override entries, configuration, environment and RUSTFLAGS), 0 when either was assumed or only the top-level profile table was read {fields: settings_known}
- [observed] 1 when those two settings are equal, else 0 {fields: profiles_match}
## Verification
- tool or parser error -> ERROR
- run_passed = 0 -> NOT_VERIFIED
- settings_known = 0 -> NOT_VERIFIED
- profiles_match = 0 -> NOT_VERIFIED
- run_passed = 1 and settings_known = 1 and profiles_match = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report both settings and which profile was run; ask only when the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/reference/profiles.html (retrieved 2026-11-27)
