---
id: claim-semver-compatibility-only-from-tool-output
version: "1"
constraint: invariant
applies-to: semver-claim
---
## Principle
A semver-compatibility claim needs the output of an API-comparison tool run on the two named versions; reading the diff by eye is not evidence, and even a clean tool report shows only that its checks found nothing.
## Rationale
The Cargo book gives guidelines, not an exhaustive rule set: it lists major, minor and possibly-breaking changes and names no checking tool. The cargo-semver-checks README describes a lint-based tool that reads rustdoc JSON and, by default, compares against the previous crates.io version; its FAQ says it does not catch every violation and lists gaps such as type changes, generics and lifetimes, and breakage visible only under some feature combinations. It also says rustdoc JSON is unstable and that a public API can differ by target, so a run may be needed per target. A clean report therefore supports only a narrow statement about what was checked.
## Applies when
- A claim says a change, release or dependency bump is semver compatible, non-breaking or safe for downstream users.
## Preconditions
- The tool command line, exit status, complete output and both compared versions or revisions are available.
- The claimed baseline is the released version users depend on, not a local copy.
## Exceptions
- WHEN the change is a declared major bump and no compatibility claim is made THEN NOT_APPLICABLE: this pattern issues no verdict.
- WHEN no comparison tool can be run in this environment THEN BLOCKED(missing_tool): report NOT_RUN and name the tool; do not install anything unasked.
## Alternatives
- Review the public API diff against the Cargo book categories and report it as an inference, never as PASS.
- Narrow the claim to what the tool checked: no violation reported against the named baseline.
## Trade-offs
- The tool needs a baseline and a rustdoc build, which costs time; the strongest honest answer is still often NOT_VERIFIED.
## Required evidence
- [observed] 1 when a comparison tool ran to completion and printed its verdict, else 0 {fields: tool_ran}
- [observed] exit status of the completed run {fields: exit}
- [observed] number of breaking changes the output reports {fields: breaking_reported}
- [observed] 1 when the output names both the baseline and the candidate and the baseline is the released version claimed, else 0 {fields: baseline_named}
- [observed] 1 when the run used the feature set and target the claim covers, 0 when either is unknown {fields: scope_covered}
- [observed] 1 when the claim is full compatibility rather than no violation found by this tool, else 0 {fields: claim_is_full}
## Verification
- tool or parser error -> ERROR
- tool_ran = 0 -> NOT_RUN
- breaking_reported > 0 -> FAIL
- exit != 0 and breaking_reported = 0 -> ERROR
- claim_is_full = 1 -> NOT_VERIFIED
- tool_ran = 1 and exit = 0 and breaking_reported = 0 and baseline_named = 1 and scope_covered = 1 and claim_is_full = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the tool, baseline, flags and what it cannot check; ask only when the claim gates a release.
## References
- https://github.com/obi1kenobi/cargo-semver-checks (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/reference/semver.html (retrieved 2026-12-03)
