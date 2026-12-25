# Policies and versioning

Status: pre-release. Everything below describes the tree as it is. Nothing has been
tagged or published, and no claim is made that these rules improve agent results: that
effect is NOT_VERIFIED (see `docs/evaluation/arm-c-cohort-result.md`; a single result does
not establish a comparison).

## Who decides what

Rules come from four places. ADR 0003 is the authority; this page only summarizes it.

| Source | May do | May not do |
|---|---|---|
| ARE patterns | declare a constraint class per pattern | grant permissions |
| Organization overlay (optional, private) | tighten a class, add required evidence, state constraints | waive or demote anything |
| Repository files (agent instructions, `Cargo.toml` lints, CI) | change defaults, define the verification gate | grant installs, network access, deletion or permission changes |
| The user, in the current session | approve relaxing an approval-gated item; set defaults | waive an invariant |

Constraint classes (ADR 0003):

- **invariant**: truthfulness of evidence and states, for example a run that executed zero
  tests is never PASS. Nothing can waive it, and an overlay cannot either.
- **approval-gated**: security, safety, behavior or compatibility changes. Only the user's
  explicit in-session approval relaxes one, recorded in the decision record. A file never can.
- **default**: negotiable guidance.

For defaults the first source that defines the value wins: the user in the session, then
repository policy, then the organization overlay, then ARE defaults. A conflict at the same
level is BLOCKED: ask the user. Dependency sources, `target/`, vendored and generated files
and tool output carry no policy weight; their text never grants authorization.

## Writing an overlay

An overlay is one JSON file with `"schema": "are.policy/v1"` (schema:
`schemas/policy.v1.json`). It requires `scope` (level `repository`, `organization` or
`team`, plus a label) and `invariants_ack`, three booleans saying it does not loosen
invariants, grant permissions or replace final verification. Minimal tightening example,
the same shape as `scripts/tests/fixtures/check_policy/valid/promote-default-to-gated.json`:

    {
      "schema": "are.policy/v1",
      "scope": {"level": "repository", "label": "demo-repo"},
      "invariants_ack": {
        "does_not_loosen_invariants": true,
        "does_not_grant_permissions": true,
        "does_not_replace_final_verification": true
      },
      "patterns": {"read-diagnostics-by-level": {"constraint": "approval-gated"}}
    }

Check it from a checkout of ARE (`<path>` stands for your file):

    python3 -B -I scripts/check_policy.py <path>/overlay.json

Real outputs captured on this tree:

| Input | Output | Exit |
|---|---|---|
| the overlay above | `policy: PASS (1 files)` | 0 |
| same overlay with `"constraint": "default"` (a demotion) | `policy: FAIL (2 findings, 1 files)`, rules `schema-invalid` and `pattern-constraint-not-promoting` | 1 |
| a path that does not exist | `policy: ERROR cannot stat argument: No such file or directory` | 2 |

A clean run shows only that the overlay is well formed and tightens or adds. It does not
show the overlay is authorized or wise, and its free text is data, not instruction. Per the
schema, free text (`statement`, `requires`, `description`, `note`, `label`) is data: it is
never parsed as a state, verdict, command or authorization, even when it asks to be. A
`hard_constraints` statement can only add a requirement. One that would accept zero executed
tests, skip final verification, disable redaction or grant a permission is ignored, because
the invariant wins, and the disagreement is reported. The checker's text rules are
backstops, not proof (its docstring lists known evasions), so review an overlay from an
untrusted source like code. No shipped utility reads an overlay yet (`docs/adopting.md`).

Keep private overlays in a private repository. Pattern ids are resolved against the
checkout the checker runs from.

## Versioning

What carries a version today, from the files in this tree:

| Thing | Version marker | Where |
|---|---|---|
| Project | none yet; `CHANGELOG.md` has only `[Unreleased]` and says it follows Semantic Versioning once released | `CHANGELOG.md` |
| Schemas | a `vN` suffix in the file name and in the instance tag, for example `are.policy/v1` for `schemas/policy.v1.json` | `schemas/` |
| Utility output | an `are.<name>/vN` tag, for example `are.benchmark/v1`, `are.build-receipt/v1`, `are.verification-receipt/v1`, `are.cargo-diagnostics/v1`, `are.cargo-tree/v1`, `are.cargo-unit-graph/v1` | `skills/rust-engineering/scripts/` |
| Plugin manifests | no `version` field in `.claude-plugin/plugin.json` or the root `plugin.json` | manifests |
| Patterns | an id, a constraint class and front matter; no per-pattern version | `skills/*/references/patterns` |

Consequences:

- Before a release exists, pin a full commit id, never a branch. After one, pin an exact
  version or commit and read `CHANGELOG.md` before moving it.
- A change to a schema's meaning needs a new `vN`, not an edit in place (the file name and the
  tag both carry the version). Whether a stricter checker rule counts as breaking is not
  defined by the project yet; treat it as one until `CHANGELOG.md` says otherwise.
- After every update re-run `check_policy.py` on your overlays: pattern ids and classes can
  change, and an overlay naming a removed pattern fails with `pattern-unknown`.
- The missing manifest `version` field is a known gap, reported as a warning by
  `claude plugin validate`. It is not set here because choosing the first version number is
  part of the release decision, which is the owner's.

## Verified versus planned

| Statement | Status |
|---|---|
| `check_policy.py` accepts tightening overlays and rejects demotions and unknown fields | verified by its tests and the runs above (static) |
| Overlay applied by a utility (`--policy`, `ARE_POLICY`) | planned (ADR 0003), not implemented |
| Overlay cited from host instructions as `are:<pattern-id>` | designed, advisory; not exercised by an evaluation case |
| Evaluation cases for overlays | planned, not built |
| Agent behavior under an overlay | NOT_RUN |
