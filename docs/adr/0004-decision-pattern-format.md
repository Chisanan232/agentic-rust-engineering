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
skill's route table, at most 60 lines counting the whole file (front matter,
headings and blank lines). A pattern checker, `scripts/check_patterns.py`
(separate from the layout checker), validates everything in this ADR.

Front matter is a strict subset parsed by the checker itself (the standard
library has no YAML parser): flat `key: value` lines, plain or double-quoted
values, no block scalars, anchors or flow collections. Required keys: `id`,
`version`, `constraint` (a class from ADR 0003), `applies-to`. Anything else
fails closed. `id` is lowercase kebab-case and equals the file name; `version` is
a quoted positive integer incremented on any change to a Verification or
Exceptions line; `applies-to` is one lowercase kebab-case token from the list in
the skill's route table. Quoted values use double quotes and no escapes.

Required H2 sections, in this order: Principle, Rationale, Applies when,
Preconditions, Exceptions, Alternatives, Trade-offs, Required evidence,
Verification, Escalation, References.

Machine-checked line shapes:

- Exceptions: `- WHEN <condition> THEN <ADOPT|REJECT|NOT_APPLICABLE>: <why>` or
  `- WHEN <condition> THEN BLOCKED(<reason_code>): <why>`; the code must be in the
  reason-code table below.
- Required evidence: starts with the minimum acceptable kind tag, one of
  `[observed]`, `[inferred]` or `[user_reported]`. `[assumed]` and `[unknown]` are
  not valid required kinds.
- Verification: `- <condition> -> <STATE>` using the vocabulary below. A
  condition is built from comparisons (`field = n`, `field > n`, `field != n`),
  `and`, `or`, parentheses, the phrase `tool or parser error`, and `otherwise`;
  fields are those named in the pattern's Required evidence. The list is
  evaluated top to bottom and the first matching line wins. It must be total:
  its last line is `- otherwise -> NOT_VERIFIED`, so no input falls through to a
  pass.
- References: a URL plus a version or an ISO retrieval date.

### Shared vocabularies (normative)

Evidence kinds, and their effect on verification:

| Tag | Meaning | Maps to landscape label | Effect |
|---|---|---|---|
| `[observed]` | read from a tool run or file in this session | OBSERVED | may support PASS |
| `[inferred]` | derived from observed facts | INFERENCE | may support a decision, not PASS |
| `[user_reported]` | stated by the user | (none) | may support a decision, not PASS |
| `[assumed]` | taken as true without checking | UNVERIFIED | cannot satisfy a required item |
| `[unknown]` | not available | UNVERIFIED | cannot satisfy a required item |

If any required evidence item cannot be supplied at its tag's kind or better, the
state is NOT_VERIFIED before the Verification list is evaluated.

Verification states: `PASS` (every required observation present and satisfied),
`FAIL` (a required observation shows failure, for example ran>0 with failed>0 or
a non-zero exit), `EMPTY_SELECTION` (nothing executed), `NOT_VERIFIED` (evidence
missing, assumed or unparseable), `NOT_RUN` (the check could not be run, with the
reason), `ERROR` (the tool or parser failed). One state is never reported as
another.

Decision outcomes: `ADOPT`, `REJECT`, `NOT_APPLICABLE`, `BLOCKED`. `BLOCKED`
carries a reason code from the table below. A claim with insufficient evidence has
state NOT_VERIFIED; a decision with insufficient evidence is BLOCKED with
`insufficient_evidence`; a decision that depends on a NOT_VERIFIED claim is
therefore BLOCKED.

| Reason code | Use |
|---|---|
| `insufficient_evidence` | required evidence is missing or not at its required kind |
| `conflicting_policy` | two sources at the same precedence level disagree (ADR 0003) |
| `missing_tool` | a needed tool is unavailable and no safe fallback exists |
| `unsafe_scope` | the change would cross an approval-gated boundary without approval |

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
- tool or parser error -> ERROR
- ran=0 -> EMPTY_SELECTION
- ran>0 and failed=0 and exit=0 -> PASS
- ran>0 and (failed>0 or exit!=0) -> FAIL
- otherwise -> NOT_VERIFIED
## Escalation
- Attach the complete raw output; ask the user only if the claim gates a release.
## References
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved 2026-11-27)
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

Initial thresholds, to be confirmed before the first run (changing one after
seeing results must be recorded with the reason):

- An ablation that gives the agent the same content as plain prose scores within
  run-to-run variance (at least 3 runs on the same fixtures) of the structured
  version, so the structure is overhead.
- More than 20% of the first 10 authored patterns contain a real exception that
  cannot be expressed in the `WHEN ... THEN` shape.
