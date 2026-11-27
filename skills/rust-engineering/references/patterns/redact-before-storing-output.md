---
id: redact-before-storing-output
version: "1"
constraint: approval-gated
applies-to: output-redaction
---
## Principle
Remove secrets from command output before storing, quoting or sharing it, and keep the raw output only where it was produced.
## Rationale
Build and test output can echo environment values, URLs with tokens, paths and text from dependencies. Output that is copied into a ticket or pull request is hard to take back, so treat sharing it as publishing it (an inference, not a claim of the cited page). OWASP's logging guidance lists access tokens, passwords, connection strings, encryption keys and session identifiers as data to remove, mask, sanitize, hash or encrypt, and separately flags file paths and internal network names as needing special treatment before they are recorded. PASS here means the scan found no secret-shaped string that remains, not that none exists.
## Applies when
- Output will leave the working directory, or be quoted in a message, ticket, comment or pull request, or attached as evidence.
## Preconditions
- The destination and who can read it are known.
## Exceptions
- WHEN the output stays in the terminal and is neither stored nor sent THEN NOT_APPLICABLE: nothing leaves.
- WHEN the user explicitly approves sharing this output unredacted for this destination THEN NOT_APPLICABLE: record the approval in the decision record.
- WHEN a secret-shaped string has an unknown owner THEN BLOCKED(unsafe_scope): do not share it and report the exposure.
## Alternatives
- Share the exit status, the L1 codes and primary spans, or a summary instead of the output.
## Trade-offs
- Redaction can hide the line that explains a failure; a scan finds secret shapes, not every secret.
## Required evidence
- [observed] whether the whole output was scanned, 1 or 0 {fields: scanned}
- [observed] number of secret-shaped strings found {fields: secrets_found}
- [observed] whether every one was removed or replaced, 1 or 0 {fields: all_redacted}
## Verification
- tool or parser error -> ERROR
- scanned = 0 -> NOT_VERIFIED
- scanned = 1 and secrets_found = 0 -> PASS
- scanned = 1 and secrets_found > 0 and all_redacted = 1 -> PASS
- secrets_found > 0 and all_redacted = 0 -> FAIL
- otherwise -> NOT_VERIFIED
## Escalation
- If a secret was exposed, say so plainly, do not use it, and recommend rotating it.
## References
- https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html (retrieved 2026-11-27)
