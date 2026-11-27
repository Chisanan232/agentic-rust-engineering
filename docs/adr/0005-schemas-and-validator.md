# ADR 0005: Machine-readable schemas and a restricted validator

Status: accepted for M0.

## Context

ARE exchanges small records between agents, tools and people: verification
receipts first, later decision records, handoffs and evaluation results. They
must be checkable by anything that speaks JSON Schema, and a malformed record
must never pass as a good one. The repository has a standard-library-only
tooling rule, so CI cannot depend on a third-party validator.

## Decision

### Layout and versioning

- Schemas live in `schemas/<name>.v<N>.json`, dialect JSON Schema 2020-12, with
  `$id` equal to the file name. The major version is in the file name and the
  `schema` const of the instance (`are.<name>/v<N>`). A breaking change adds a
  new file; the old one stays until nothing references it.
- Objects are closed (`additionalProperties: false`) and carry an optional
  `extensions` object for host-specific data, so a typo is an error and
  extension is explicit.
- `schemas/common.v1.json` is the single source of shared vocabularies:
  verification states, evidence kinds, decision outcomes, reason codes, hashes,
  tool invocations and test counts. Other schemas reference it with
  `common.v1.json#/$defs/<name>`; they never copy a vocabulary. It holds only
  `$defs`, so it needs no fixtures.
- Every other schema has fixtures under
  `schemas/fixtures/<name>/v<N>/{valid,invalid}/`. Valid fixtures must validate
  and invalid ones must be rejected; both directories must be non-empty.

### Rules the schema can and cannot express

The verification receipt makes the main false-PASS shapes unrepresentable:
PASS needs an invocation with exit 0, counts with at least one executed test
and no failures, only `observed` evidence and an empty unverified scope.
EMPTY_SELECTION needs zero executed tests. NOT_RUN, NOT_VERIFIED, ERROR and
EMPTY_SELECTION need a reason.

JSON Schema cannot do arithmetic, so `passed + failed = ran` is not enforced by
the schema. A producer that needs it must check it itself; PASS therefore also
requires a `raw_output_ref` so a reader can. The schema also cannot read what
free text says: evidence `text` and `claim` are only required to be non-blank,
and only the `kind` of evidence is constrained. Further rules in the receipt:
FAIL needs a non-zero exit or at least one failed test, NOT_RUN carries neither
counts nor an invocation, EMPTY_SELECTION needs exit 0 or the no-tests advisory
4 with observed evidence, and PASS needs at least one passed test.

### Validator: a restricted subset that fails closed

`scripts/check_schemas.py` implements only the keywords listed in its header and
treats any other keyword as a finding, so a schema can never rely on a rule the
validator silently ignores. `$ref` resolves only to `#/$defs/<name>` and
`<file>#/$defs/<name>` inside `schemas/`. It reads the git index, ignores the
working tree, refuses duplicate keys, `NaN` and oversize files, bounds nesting
depth, and exits 2 on any environment error. Depth overflow during validation
raises instead of returning an error string, because `not` and `anyOf` would turn
an error string into a pass. The scan reports such an error as
`fixture-validation-error` and never skips the fixture: a skipped fixture would
let a schema be gutted unnoticed. A local `$ref` resolves against the file that
contains it, not against the schema being validated.

Patterns use ECMA-262 syntax in the schemas and Python `re` in the validator.
The validator refuses patterns with `\A`, `\Z`, `\z` or inline flags such as
`(?i)`, and schemas bound lengths where `$` could accept a trailing newline.

### Cross-check

When the optional `jsonschema` package is installed, a test compares its verdict
with ours on every fixture. When it is absent the test is skipped and reported
as NOT_RUN; it is never counted as agreement.

## Alternatives considered

- Depend on `jsonschema` in CI: rejected, it breaks the standard-library-only
  rule and adds supply-chain surface to a safety check.
- Implement all of JSON Schema: rejected, a larger surface means more bugs in a
  gate. Unsupported keywords are refused loudly instead.
- No schemas, prose only: rejected, a receipt a tool cannot check cannot back a
  PASS.

## Consequences

- Adding a keyword is a validator change with its own positive and negative
  tests, not a schema-only edit.
- The subset can lag behind what other validators accept; the cross-check shows
  disagreement where it matters.
