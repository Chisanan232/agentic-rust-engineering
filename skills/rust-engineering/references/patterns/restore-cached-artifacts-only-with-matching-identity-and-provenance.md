---
id: restore-cached-artifacts-only-with-matching-identity-and-provenance
version: "2"
constraint: default
applies-to: cache-reuse
---
## Principle
An agent builds on artifacts restored from a compiler cache, a shared or pre-seeded target directory or another run's output only when, for every restored entry, the entry's source, toolchain, lockfile, features, profile and comparable flags equal the current build's, its producer's receipt was read and is intact, its content matches the hash in that receipt, and its producer and its cache's writers are on a list fixed beforehand. Otherwise it rebuilds the affected scope in a private directory.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories and that release and user-defined profiles use separate directories. The sccache README says crates that invoke the system linker (bin, dylib, cdylib, proc-macro) cannot be cached and incrementally compiled crates are not cached by default. Neither page states how a cache entry is keyed against source, toolchain, flags, features or lockfile, so a matching key or directory name is not taken as evidence and identity is compared field by field instead. The compared fields, the producer-receipt reading, the integrity rule and the writer list are this pattern's own rules and use the identity and cache fields of this repository's build receipt (a restore corresponds to cache.reused being true, the producer receipt to producer_receipt_sha256). No speedup is claimed.
## Applies when
- A build, test or verification step restores any artifact from a compiler cache, a shared or pre-seeded target directory, or another run's output, including this agent's own earlier session, and the result will be relied on. A restore counts even if part of it is rebuilt afterwards, unless the restored outputs were deleted before the build and that deletion is shown; for a partial restore the pattern applies to the restored part.
## Preconditions
- The current build's identity is known from the build-receipt fields and the list of permitted producers and writers was fixed by the user or repository policy before the check. Every field below is about every restored entry: a check made on only some entries is unreported. An unreported field gives NOT_VERIFIED and a reported 0 means the check was made and showed a gap or a difference. Crates the cache tool cannot cache are built, not restored, and are outside the restored set.
## Exceptions
- WHEN nothing is restored in this build THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict, and Verification below is consulted only when entry_reused is 1.
## Alternatives
- Rebuild the affected scope from source in a private target directory.
- Restore only entries whose producer receipt was read and compared field by field.
- Use a cache that was created fresh, or is read-only, for this task so its write history is known.
## Trade-offs
- The checks cost a little time per restore; skipping them risks building on artifacts compiled from other source or with a different toolchain, features or flags, or planted by an unlisted writer, which no later test result reveals.
## Required evidence
- [observed] 1 when any artifact is restored under the rule in Applies when, 0 when everything was built from source in this build {fields: entry_reused}
- [observed] 1 when every restored entry's source commit, working-tree state and diff hash equal the current build's, 0 when a comparison showed a difference {fields: source_same}
- [observed] 1 when rustc commit hash, channel, host and target equal for every restored entry, 0 when a comparison showed a difference {fields: toolchain_same}
- [observed] 1 when the lockfile hash equals for every restored entry, 0 when a comparison showed a difference {fields: lock_same}
- [observed] 1 when the resolved features of the restored packages equal, 0 when a comparison showed a difference {fields: features_same}
- [observed] 1 when profile and the target subdirectory equal, 0 when a comparison showed a difference {fields: profile_same}
- [observed] 1 when each entry's flags recipe label equals the current one so the flags hashes can be compared, 0 when the labels differ {fields: flags_comparable}
- [observed] 1 when comparable flags hashes are equal, 0 when comparable hashes differ; not reported when flags_comparable is 0 {fields: flags_same}
- [observed] 1 when each entry's producer receipt was read, hashes to the recorded value, matches this identity and records no reuse of a further cache entry, 0 when a read receipt showed a gap {fields: producer_receipt_verified}
- [observed] 1 when each entry's recorded producer is on the list fixed beforehand and that list covers the cache's whole write history or the cache was created fresh or is read-only for this task, else 0 {fields: producer_listed}
- [observed] 1 when each entry's content hash was recomputed and equals the hash in its producer receipt (held outside the cache), 0 when recomputed and different; not reported when not recomputed {fields: integrity_equal}
- [observed] 1 when the cache's write permissions were read (ACL, directory ownership or the remote cache's configuration, named in the report) and only listed writers can write, 0 when the read showed an unlisted writer can write {fields: write_access_listed}
## Verification
- tool or parser error -> ERROR
- entry_reused = 1 and source_same = 0 -> FAIL
- entry_reused = 1 and toolchain_same = 0 -> FAIL
- entry_reused = 1 and lock_same = 0 -> FAIL
- entry_reused = 1 and features_same = 0 -> FAIL
- entry_reused = 1 and profile_same = 0 -> FAIL
- entry_reused = 1 and flags_comparable = 1 and flags_same = 0 -> FAIL
- entry_reused = 1 and integrity_equal = 0 -> FAIL
- entry_reused = 1 and source_same = 1 and toolchain_same = 1 and lock_same = 1 and features_same = 1 and profile_same = 1 and flags_comparable = 1 and flags_same = 1 and producer_receipt_verified = 1 and producer_listed = 1 and integrity_equal = 1 and write_access_listed = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means a comparison or hash showed a restored entry does not match this build, not that a build failed. Rebuild the affected scope, report which fields differed, and never present the restored result as verified. An unlisted producer or writer, or provenance that cannot be established, stays NOT_VERIFIED until the owner decides whether to trust that cache. Evidence from this build offered to another agent carries cache.reused true and the producer receipt hash read here.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
- https://github.com/mozilla/sccache/blob/main/README.md (retrieved 2026-11-28)
