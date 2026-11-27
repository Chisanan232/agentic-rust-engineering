---
id: check-write-errors-before-claiming-saved
version: "1"
constraint: invariant
applies-to: write-durability
---
## Principle
A claim that data was saved, durably persisted or atomically replaced is supported only by code that propagates every create, write, flush, sync and rename error, never leaves buffered data to be flushed by drop, and uses the documented sync call and a documented atomicity guarantee where the claim needs them.
## Rationale
The std documentation says a File's Drop ignores close errors and that sync_all is the way to handle them; sync_all attempts to get all in-memory data to the filesystem, and sync_data may skip metadata. Dropping a BufWriter attempts a flush but ignores errors, so flush must be called. A File has no close method, so a claim limited to handing data to the operating system accepts unobserved close errors and a durability claim does not. A write may write fewer bytes without error; write_all loops until done or a non-Interrupted error. The fs::rename page describes replacing an existing target but does not say it is atomic. PASS here means the documented calls were made and checked, not that data survives power loss; nothing is claimed about filesystems or hardware.
## Applies when
- A claim, message or return value says data was written, saved, flushed, persisted, durable or atomically replaced.
## Preconditions
- The write path is readable: each write, flush, close, sync and rename call and what happens to its result.
## Exceptions
- WHEN the claim involves no file or stream output THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
- WHEN the write path is behind code that cannot be read THEN BLOCKED(insufficient_evidence): leave the claim unverified and name what is missing.
## Alternatives
- Narrow the claim to what the code does: "handed to the operating system" needs checked create, write and flush and needs no sync, and says nothing about close errors.
- Write to a temporary file in the same directory, flush and sync it, then check the result of fs::rename, which fails across mount points, and say that the rename's atomicity is not established by the std documentation.
## Trade-offs
- sync_all costs time on each save; narrowing the claim avoids it where durability is not needed.
- Syncing the parent directory after a rename is not covered by the std pages and is not required here, so the pattern does not claim the rename itself survives a crash.
## Required evidence
- [observed] 1 when the result of every create, write, write_all, flush, sync and rename call on the path is propagated or handled, 0 when any is ignored {fields: write_errors_checked}
- [observed] 1 when a BufWriter or other buffering writer on the path is dropped without an explicit checked flush or into_inner, so drop is the only thing that flushes it, else 0 {fields: buffered_flush_on_drop}
- [observed] 1 unless the claim text itself says it is limited to handing data to the operating system, so words such as saved, persisted, durable or survives count as 1 {fields: claim_is_durable}
- [observed] 1 when sync_all, or sync_data where metadata is not needed, is called on the same File that received the writes, after the last write and after any BufWriter was flushed, and its result is checked {fields: sync_checked}
- [observed] 1 when the claim is that a replacement is atomic, else 0 {fields: claim_is_atomic}
- [observed] 1 when the new content is written, flushed and synced to a temporary file in the same directory before a checked fs::rename over the target, 0 for an in-place overwrite {fields: atomic_path_used}
- [observed] 1 only when a cited document for the target platform and filesystem states the atomicity, never from the std rename page {fields: atomicity_documented}
## Verification
- tool or parser error -> ERROR
- buffered_flush_on_drop = 1 -> FAIL
- write_errors_checked = 0 -> FAIL
- write_errors_checked = 1 and buffered_flush_on_drop = 0 and claim_is_durable = 0 and claim_is_atomic = 0 -> PASS
- write_errors_checked = 1 and buffered_flush_on_drop = 0 and claim_is_durable = 1 and sync_checked = 1 and claim_is_atomic = 0 -> PASS
- write_errors_checked = 1 and buffered_flush_on_drop = 0 and claim_is_durable = 0 and claim_is_atomic = 1 and atomic_path_used = 1 and atomicity_documented = 1 -> PASS
- write_errors_checked = 1 and buffered_flush_on_drop = 0 and claim_is_durable = 1 and sync_checked = 1 and claim_is_atomic = 1 and atomic_path_used = 1 and atomicity_documented = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the unchecked call sites and what each claim would need; ask only when the data is irrecoverable.
## References
- https://doc.rust-lang.org/std/fs/struct.File.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/std/fs/fn.rename.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/std/io/trait.Write.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/std/io/struct.BufWriter.html (retrieved 2026-11-27)
