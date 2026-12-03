# ADR 0004: Decision pattern format

Status: accepted for M0.

## Context

Best practices are conditional. A pattern must say when it applies, when it does
not, what evidence is needed and how to verify, in a form a checker can
validate. Prose catalogues cannot be linted for missing exceptions, and a
pattern format that adds only headings could be boilerplate with no effect on
agent behavior.

## Decision

One pattern per file at `skills/<skill>/references/patterns/<id>.md`, linked from
the skill's route table (other reference files are free-form; anything else under a
`references/patterns/` directory is a finding, so no pattern can be silently
skipped). A pattern file is at most 60 lines counting the whole file (front
matter, headings and blank lines) and no line exceeds 1,000 characters. It
contains no code fences, HTML comments, NUL bytes or non-UTF-8 text, and no text between the
front matter and the first section. A pattern checker, `scripts/check_patterns.py`
(separate from the layout checker), validates the syntax and structure rules in
this ADR.

Front matter is a strict subset parsed by the checker itself (the standard
library has no YAML parser): flat `key: value` lines, plain or double-quoted
values, no block scalars, anchors or flow collections. Required keys: `id`,
`version`, `constraint` (a class from ADR 0003), `applies-to`. Anything else
fails closed. `id` is lowercase kebab-case, equals the file name and is unique across all skills; `version` is
a quoted positive integer incremented on any change to a Verification or
Exceptions line; `applies-to` is one lowercase kebab-case token, and the route-table line that
links the pattern must contain it. Quoted values use double quotes and no escapes.

Required H2 sections, in this order: Principle, Rationale, Applies when,
Preconditions, Exceptions, Alternatives, Trade-offs, Required evidence,
Verification, Escalation, References.

Machine-checked line shapes:

- Exceptions: `- WHEN <condition> THEN <ADOPT|REJECT|NOT_APPLICABLE>: <why>` or
  `- WHEN <condition> THEN BLOCKED(<reason_code>): <why>`; the code must be in the
  reason-code table below.
- Required evidence: starts with the minimum acceptable kind tag, one of
  `[observed]`, `[inferred]` or `[user_reported]`; kinds are ordered
  observed > inferred > user_reported, and a required item is satisfied by its
  tag's kind or a higher one. `[assumed]` and `[unknown]` are not valid required
  kinds. A line may end with `{fields: a, b}` declaring the field names it makes
  available to Verification conditions.
- Verification: `- <condition> -> <STATE>` using the vocabulary below. A
  condition is built from comparisons (`field = n`, `field != n`, `field > n`,
  `field < n`, `field >= n`, `field <= n`; the checker `scripts/check_patterns.py` accepts
  exactly these six, and an absent field makes any comparison false),
  `and`, `or`, parentheses, the phrase `tool or parser error`, and `otherwise`;
  fields must be declared by a `{fields: ...}` suffix in the pattern's Required
  evidence. The list is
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
state is NOT_VERIFIED. This pre-check runs after a `tool or parser error` line
has had its chance to match, so a failing tool yields ERROR, not NOT_VERIFIED.
PASS requires the pattern's PASS-gating items to be `[observed]`.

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

### Not machine-checked

The checker covers syntax and structure. These rules need review and are not
enforced by it:

- Whether a verification condition is semantically sound, for example that a
  PASS line excludes failures and is gated by `[observed]` items.
- That the missing-evidence pre-check runs after the `tool or parser error` line.
- That `version` is incremented on any change to Verification or Exceptions.
- That the evidence kinds are honest and the references support the pattern.

Worked example: `skills/rust-engineering/references/patterns/verify-empty-test-selection.md`.
It is validated by `scripts/check_patterns.py` in CI, so the example cannot drift
from the rules above.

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
