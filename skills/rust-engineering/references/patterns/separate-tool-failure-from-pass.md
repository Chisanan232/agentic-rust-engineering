---
id: separate-tool-failure-from-pass
version: "1"
constraint: invariant
applies-to: tool-failure
---
## Principle
A run counts as clean only when the tool ran to completion and its result was read; a tool, parser, signal, timeout or cancellation failure is never PASS.
## Rationale
Cargo's page documents a `build-finished` message with a `success` field but does not say when it is emitted or how it relates to the exit status, so a parser cannot assume it exists. The absence of a result line is not evidence of success, and a killed or timed-out process has no exit status of its own to trust.
## Applies when
- A command's output or exit status is about to support a claim of success.
## Preconditions
- The command line, exit status and complete output are available.
- For a test claim, verify-empty-test-selection must also give PASS; the zero_tests field carries that check here.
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
- [observed] 1 when the result shows zero executed tests (filtered runs count), else 0; 0 for a command that runs no tests {fields: zero_tests}
- [observed] 1 when the runner documents the exit status as a no-tests advisory (nextest exit 4), else 0 {fields: advisory_empty}
## Verification
- tool or parser error -> ERROR
- completed = 0 -> ERROR
- parsed = 0 -> ERROR
- result_found = 0 -> ERROR
- zero_tests = 1 and exit = 0 -> EMPTY_SELECTION
- zero_tests = 1 and advisory_empty = 1 -> EMPTY_SELECTION
- zero_tests = 1 -> ERROR
- failures > 0 -> FAIL
- exit != 0 -> FAIL
- completed = 1 and parsed = 1 and result_found = 1 and exit = 0 and failures = 0 and zero_tests = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the exit status, what failed to parse and the raw output location; ask only when the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/reference/external-tools.html (retrieved 2026-11-27)
