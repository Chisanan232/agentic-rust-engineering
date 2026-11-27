# ADR 0004: Decision pattern format

Status: accepted for M0.

## Context

Best practices are conditional. A pattern must say when it applies, when it does
not, what evidence is needed and how to verify, in a form a checker can
validate. Prose catalogues cannot be linted for missing exceptions, and a
pattern format that adds only headings could be boilerplate with no effect on
agent behavior.

## Decision

One pattern per file at `skills/<skill>/references/<id>.md`, linked from the
skill's route table, at most 60 lines.

Front matter is a strict subset parsed by the checker itself (the standard
library has no YAML parser): flat `key: value` lines, plain or double-quoted
values, no block scalars, anchors or flow collections. Required keys: `id`,
`version`, `constraint` (a class from ADR 0003), `applies-to`. Anything else
fails closed.

Required H2 sections, in this order: Principle, Rationale, Applies when,
Preconditions, Exceptions, Alternatives, Trade-offs, Required evidence,
Verification, Escalation, References.

Machine-checked line shapes:

- Exceptions: `- WHEN <condition> THEN <ADOPT|REJECT|NOT_APPLICABLE|BLOCKED>: <why>`.
- Required evidence: starts with a kind tag `[observed]`, `[inferred]`,
  `[user_reported]`, `[assumed]` or `[unknown]`.
- Verification: `- <condition> -> <STATE>` using the shared state vocabulary.
- References: a URL plus a version or retrieval date.

Worked example:

```
---
id: verify-empty-test-selection
version: "1"
constraint: invariant
applies-to: test-verification
---
## Principle
A run that executed zero tests verifies nothing.
## Rationale
`cargo test` exits 0 with "0 passed" on an empty selection; cargo-nextest exits
4 by default and 0 with `--no-tests=pass` or `--no-tests=warn` (observed with
cargo 1.99.1 and nextest 0.9.148). Exit status alone cannot tell verified from
unverified.
## Applies when
- A test run is cited as evidence for a claim.
## Preconditions
- Runner output is available.
## Exceptions
- WHEN the claim is only "tests compile" THEN NOT_APPLICABLE: cite a no-run build.
## Alternatives
- Widen the selection and rerun, or leave the claim unverified.
## Trade-offs
- A wider selection costs build and run time.
## Required evidence
- [observed] runner, version, arguments, exit status
- [observed] parsed executed, passed and failed counts
## Verification
- ran>0 and failed=0 and exit=0 -> PASS
- ran=0 -> EMPTY_SELECTION
- counts unparseable -> NOT_VERIFIED
## Escalation
- Attach the complete raw output; ask the user only if the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved at authoring)
```

## Alternatives considered

- Free prose references: rejected; exceptions and evidence cannot be checked.
- A full YAML or TOML front matter: rejected; adds a parser dependency or a
  version floor for little gain.
- One large rules file: rejected; loads in full and cannot be routed.

## Consequences

- Authors write more structure; the 60-line cap forces focus.
- The format must be shown to change behavior, not only look rigorous.

## What would falsify this

- An ablation that gives the agent the same content as plain prose scores the
  same on the evaluation fixtures, so the structure is overhead.
- Authors routinely cannot express a real exception in the `WHEN ... THEN` shape.
