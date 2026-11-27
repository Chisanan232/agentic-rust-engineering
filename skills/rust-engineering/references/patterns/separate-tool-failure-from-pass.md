---
id: separate-tool-failure-from-pass
version: "1"
constraint: invariant
applies-to: tool-failure
---
## Principle
A run counts as clean only when the tool ran to completion and its result was read; a tool, parser, signal, timeout or cancellation failure is never PASS.
## Rationale
Cargo's page documents a `build-finished` message with a `success` field but does not say when it is emitted or how it relates to the exit status, so a parser cannot assume it exists. A build that fails before any test runs can leave no result line at all, and no line is not success. A killed or timed-out process has no meaningful exit status.
## Applies when
- A command's output or exit status is about to support a claim of success.
## Preconditions
- The command line, exit status and complete output are available.
- For a test claim, verify-empty-test-selection must also give PASS; this pattern alone never does.
## Exceptions
- WHEN the tool is not installed THEN BLOCKED(missing_tool): report NOT_RUN and name the missing tool.
- WHEN the claim involves no tool result THEN NOT_APPLICABLE: nothing was run.
## Alternatives
- Run the command by hand without the parser and read the exit status and last lines.
## Trade-offs
- Stricter reading gives more ERROR and NOT_VERIFIED answers and more reruns of cheap checks.
## Required evidence
- [observed] whether the process ran to completion, 1 or 0 when it was killed by a signal, timed out or was cancelled {fields: completed}
- [observed] exit status of a completed process {fields: exit}
- [observed] whether the output parsed cleanly, 1 or 0 {fields: parsed}
- [observed] whether a result or summary was present, 1 or 0 {fields: result_found}
- [observed] failures the tool reported {fields: failures}
## Verification
- tool or parser error -> ERROR
- completed = 0 -> ERROR
- parsed = 0 -> ERROR
- result_found = 0 -> ERROR
- failures > 0 -> FAIL
- exit != 0 -> FAIL
- exit = 0 and failures = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the exit status, what failed to parse and the raw output location; ask only when the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/reference/external-tools.html (retrieved 2026-11-27)
