---
id: check-write-errors-before-claiming-saved
version: "1"
constraint: invariant
applies-to: write-durability
---
## Principle
A claim that data was saved, durably persisted or atomically replaced is supported only by code that propagates write and flush errors, never relies on drop, and uses the documented sync call and a documented atomicity guarantee where the claim needs them.
## Rationale
The std documentation says errors detected when a File is closed are ignored by its Drop implementation and that sync_all is the way to handle them, and that sync_all attempts to ensure that all in-memory data reaches the filesystem; sync_data may skip metadata and some platforms implement it as sync_all. It says dropping a BufWriter attempts a flush but ignores any errors, so flush must be called. A write may write fewer bytes than given without being an error, and write_all keeps calling write until the data is written or an error other than Interrupted occurs. The page for fs::rename describes replacing an existing target and platform-specific behavior but does not say the rename is atomic. This pattern's PASS means the documented calls were made and their results checked; it does not say data survives power loss, and it makes no claim about filesystems or hardware.
## Applies when
- A claim, message or return value says data was written, saved, flushed, persisted, durable or atomically replaced.
## Preconditions
- The write path is readable: each write, flush, close, sync and rename call and what happens to its result.
## Exceptions
- WHEN the claim involves no file or stream output THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict.
- WHEN the write path is behind code that cannot be read THEN BLOCKED(insufficient_evidence): leave the claim unverified and name what is missing.
## Alternatives
- Narrow the claim to what the code does: "handed to the operating system" needs checked write and flush, and needs no sync.
- Write to a temporary file, check and sync it, then rename, and say that the rename's atomicity is not established by the std documentation.
## Trade-offs
- sync_all costs time on each save; narrowing the claim avoids it where durability is not needed.
## Required evidence
- [observed] 1 when every write, write_all, flush and close result on the path is propagated or handled, 0 when any is ignored {fields: write_errors_checked}
- [observed] 1 when the path leaves flushing or closing of a File or BufWriter to drop, else 0 {fields: relied_on_drop}
- [observed] 1 when the claim is durability or crash survival, 0 when it is only that data was handed to the operating system {fields: claim_is_durable}
- [observed] 1 when sync_all, or sync_data where metadata is not needed, is called after the last write and its result is checked {fields: sync_checked}
- [observed] 1 when the claim is that a replacement is atomic, else 0 {fields: claim_is_atomic}
- [observed] 1 only when a cited document for the target platform and filesystem states the atomicity, never from the std rename page {fields: atomicity_documented}
## Verification
- tool or parser error -> ERROR
- relied_on_drop = 1 -> FAIL
- write_errors_checked = 0 -> FAIL
- write_errors_checked = 1 and relied_on_drop = 0 and claim_is_durable = 0 and claim_is_atomic = 0 -> PASS
- write_errors_checked = 1 and relied_on_drop = 0 and claim_is_durable = 1 and sync_checked = 1 and claim_is_atomic = 0 -> PASS
- write_errors_checked = 1 and relied_on_drop = 0 and claim_is_durable = 0 and claim_is_atomic = 1 and atomicity_documented = 1 -> PASS
- write_errors_checked = 1 and relied_on_drop = 0 and claim_is_durable = 1 and sync_checked = 1 and claim_is_atomic = 1 and atomicity_documented = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the unchecked call sites and what each claim would need; ask only when the data is irrecoverable.
## References
- https://doc.rust-lang.org/std/fs/struct.File.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/std/fs/fn.rename.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/std/io/trait.Write.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/std/io/struct.BufWriter.html (retrieved 2026-11-27)
