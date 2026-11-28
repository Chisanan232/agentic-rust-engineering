---
id: restore-cached-artifacts-only-with-matching-identity-and-provenance
version: "1"
constraint: default
applies-to: cache-reuse
---
## Principle
An agent builds on artifacts restored from a shared compiler cache or from another writer's output only when the entry's recorded identity equals the current build's identity, the entry names who produced it, its content matches its recorded hash, and only authorized writers can put entries in that cache. Otherwise it rebuilds or isolates.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories and that release and user-defined profiles use separate directories; the sccache README says crates that invoke the system linker and incrementally compiled crates are not cached by default. Neither page states how a cache entry is keyed against the toolchain, flags, features or lockfile, so a matching key is not assumed to mean a matching build. The identity fields (rustc commit hash, flags hash, lock hash, resolved features, target, profile), the producer record and the integrity check below are this pattern's own rules, matching the cache fields of the build receipt in this repository. No speedup is claimed.
## Applies when
- A build, test or verification step restores artifacts from a compiler cache, a shared or pre-seeded target directory, or another agent's build output, and the result will be relied on.
## Preconditions
- The identity of the current build is known from the build-receipt fields, and the cache or directory's writers are listed by the user or repository policy for this task. A field below is reported only after its check was made; an unreported field gives NOT_VERIFIED and a reported 0 means the check showed a gap or a difference.
## Exceptions
- WHEN no artifact is restored from a cache or from another writer's output in this build THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
## Alternatives
- Rebuild the affected scope from source in a private target directory.
- Restore only entries that carry a producer receipt whose identity was compared field by field.
- Disable the cache for the crate kinds it cannot cache and for any entry whose provenance is missing.
## Trade-offs
- Checking identity, provenance and integrity costs a little time per restore; skipping the checks risks building on artifacts compiled with a different toolchain, features or flags, or planted by an unauthorized writer, which no later test result reveals.
## Required evidence
- [observed] 1 when at least one artifact is restored from a cache or another writer's output and relied on, 0 when everything was built from source in this build {fields: entry_reused}
- [observed] 1 when the current build's rustc commit hash, flags hash, lock hash, resolved features, target and profile were each compared with the entry's recorded values and all are equal; 0 when a comparison showed a difference {fields: identity_same}
- [observed] 1 when the cache key or directory name used for lookup includes every one of those identity fields, 0 when any field is not part of it {fields: key_covers_identity}
- [observed] 1 when the entry records its producer (agent or session, run and receipt hash), else 0 {fields: producer_recorded}
- [observed] 1 when the entry's content hash was recomputed and equals the recorded hash, else 0 {fields: integrity_checked}
- [observed] 1 when every process or agent able to write the cache is on the writer list the user or repository policy fixed for this task, 0 when an unlisted or unknown writer can write {fields: writers_authorized}
## Verification
- tool or parser error -> ERROR
- entry_reused = 1 and identity_same = 0 -> FAIL
- entry_reused = 1 and identity_same = 1 and key_covers_identity = 1 and producer_recorded = 1 and integrity_checked = 1 and writers_authorized = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means a comparison showed the restored entry was built under a different identity, not that a build failed. Rebuild the affected scope, report which identity fields differed, and never present the restored result as verified. An entry whose provenance or writer authorization cannot be established stays NOT_VERIFIED until the owner decides whether to trust that cache.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
- https://github.com/mozilla/sccache/blob/main/README.md (retrieved 2026-11-28)
