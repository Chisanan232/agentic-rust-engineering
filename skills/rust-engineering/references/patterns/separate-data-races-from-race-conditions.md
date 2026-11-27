---
id: separate-data-races-from-race-conditions
version: "1"
constraint: invariant
applies-to: thread-safety
---
## Principle
A thread-safety claim names what it covers: data races, which safe Rust excludes, or broader race conditions such as deadlock, which a passing test run does not exclude.
## Rationale
The Nomicon says safe Rust guarantees an absence of data races, that a data race is undefined behavior and impossible to perform in safe Rust, and that Rust does not prevent general race conditions: it is considered safe for a program to deadlock or do something nonsensical with incorrect synchronization. It also says incorrectly implementing Send or Sync can cause undefined behavior, and that other unsafe code may assume those traits are implemented correctly. The Nomicon also says a race condition cannot violate memory safety on its own, only together with other unsafe code; treating races over unsafe code as the dangerous combination is this pattern's inference. The Rust Reference lists data races among the behavior considered undefined.
## Applies when
- A claim says code is thread-safe, race-free, deadlock-free or correctly synchronized.
## Preconditions
- The claim states its scope: data races only, or races, ordering or deadlock more broadly, and any bound on threads or steps.
- The code under the claim, including its build scripts and macro expansions, is readable, so unsafe code can be searched for.
- Soundness of dependencies' unsafe code is assumed, not verified, and the claim says so.
- A broad claim states the bound on threads or steps that an exploration must cover.
## Exceptions
- WHEN the claim involves no shared state or threads THEN NOT_APPLICABLE: there is nothing to check.
- WHEN the code under the claim cannot be read THEN BLOCKED(insufficient_evidence): leave the claim unverified and name what is missing.
## Alternatives
- Narrow the claim to data-race freedom for the code under the claim, which holds while the unsafe code that it calls is sound.
- Review each unsafe impl of Send or Sync against the type's ownership and bounds, and apply miri-evidence-is-not-soundness to the unsafe code.
- Run a tool that explores interleavings of the code under a stated bound.
## Trade-offs
- Exploring interleavings is slow and bounded, so a broad claim is often reported NOT_VERIFIED; stress tests that pass many times raise confidence and are never PASS here.
## Required evidence
- [observed] 1 when the code under the claim built successfully, else 0 {fields: build_ok}
- [observed] 1 when the code under the claim contains any unsafe block, unsafe fn, unsafe impl (including of Send or Sync), `static mut`, extern item or raw-pointer sharing between threads, in the source, its macro expansions or its build scripts, else 0; 0 only when forbid(unsafe_code) holds for the crate or a search covering those forms found none {fields: unsafe_present}
- [observed] 1 when the claim covers data races only, 0 when it covers races, ordering, deadlock or thread-safety in general {fields: claim_is_data_race}
- [observed] 1 when an interleaving explorer ran to completion within a bound written in the claim, 0 when it did not complete or no bound was stated {fields: exploration_complete}
- [observed] 1 when the explorer ran on the code under the claim itself, 0 when it ran on a model, a reduced copy or a toy harness {fields: explored_real_code}
- [observed] number of failing interleavings or deadlocks the exploration reported {fields: interleaving_failures}
## Verification
- tool or parser error -> ERROR
- interleaving_failures > 0 -> FAIL
- build_ok = 1 and unsafe_present = 0 and claim_is_data_race = 1 -> PASS
- build_ok = 1 and unsafe_present = 0 and explored_real_code = 1 and exploration_complete = 1 and interleaving_failures = 0 and claim_is_data_race = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the claim's scope, unsafe code found and any bound; ask only when the claim gates a release.
## References
- https://doc.rust-lang.org/nomicon/races.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/nomicon/send-and-sync.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/reference/behavior-considered-undefined.html (retrieved 2026-11-27)
