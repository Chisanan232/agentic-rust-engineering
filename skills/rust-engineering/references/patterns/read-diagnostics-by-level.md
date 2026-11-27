---
id: read-diagnostics-by-level
version: "1"
constraint: default
applies-to: build-diagnostics
---
## Principle
Read build and test output at the cheapest level that answers the question, and go deeper only when it does not.
## Rationale
Exit status and counts say whether anything succeeded; codes and primary spans say what failed; surrounding context explains why; raw output settles disputes. Cargo with `--message-format=json` prints one JSON object per line on stdout, and rustc diagnostics carry message, code, level, spans with a primary span, children and an optional rendered text. rustc's page asks parsers to be forwards-compatible with new fields and new level values, so a reader should ignore what it does not know instead of failing or passing on it.
## Applies when
- A Cargo or rustc command failed or printed warnings and the next step depends on why.
## Preconditions
- The raw output is kept where it can be read again, so a deeper level stays reachable.
## Exceptions
- WHEN the whole output fits in one screen THEN NOT_APPLICABLE: read all of it.
- WHEN the raw output was not kept THEN BLOCKED(insufficient_evidence): say which level was reached and what is missing.
## Alternatives
- Read the human-readable output with no JSON parsing; the levels still apply to lines, codes and spans.
## Trade-offs
- Deeper levels cost context and time; stopping at the first error can miss a second, independent one.
## Required evidence
- [observed] exit status of the command {fields: exit}
- [observed] whether a summary or result line was found, 1 or 0 {fields: summary_found}
- [observed] whether the output could be read or parsed, 1 or 0 {fields: parsed}
- [observed] number of errors counted {fields: errors}
## Verification
- tool or parser error -> ERROR
- summary_found = 0 -> ERROR
- parsed = 0 -> ERROR
- exit != 0 and errors = 0 -> NOT_VERIFIED
- exit != 0 and errors > 0 -> FAIL
- exit = 0 and errors = 0 and parsed = 1 and summary_found = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Say which level was reached, what was truncated and where the raw output is; ask only when the raw output is gone.
## References
- https://doc.rust-lang.org/cargo/reference/external-tools.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/rustc/json.html (retrieved 2026-11-27)
