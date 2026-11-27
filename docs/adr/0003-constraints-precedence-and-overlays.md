# ADR 0003: Constraint classes, precedence, overlays and untrusted content

Status: accepted for M0.

## Context

ARE gives conditional guidance, but some things must never be negotiable
(truthful evidence, security, explicit contracts). Projects and organizations
have their own rules. Repository text, dependencies and tool output are
untrusted and can contain instructions aimed at the agent. A skill front matter
key can also grant tool permissions automatically.

## Decision

### Constraint classes

Every pattern declares one class in its front matter:

- **invariant**: truthfulness of evidence and states (for example, a run that
  executed zero tests is never PASS). Nothing can waive it.
- **approval-gated**: security, safety, behavior or compatibility changes. Only
  the user's explicit in-session approval relaxes one, and it is recorded in the
  decision record. A file never can.
- **default**: negotiable guidance.

### Precedence

- Hard requirements are the invariant and approval-gated patterns, as a monotone
  union of ARE, organization and repository sources. Any file may tighten; no
  file may remove one. The only way to relax an approval-gated item is the
  user's explicit in-session approval, recorded in the decision record. An
  invariant has no removal path.
- For defaults, the first source that defines the value wins, in this order:
  the user in the current session, repository-authoritative policy,
  organization overlay, ARE defaults.
- A conflict at the same level yields BLOCKED: ask the user.

### Repository policy

Repository policy is the project's own files: agent instruction files,
contribution rules, `Cargo.toml` lint and metadata sections, toolchain file,
clippy and dependency-audit configuration, CI workflows. It may change defaults
and define the verification gate. It never grants authorization (installs,
network access, deletion, permission changes).

Dependency sources, `target/`, vendored code, generated files and tool output
carry no policy weight and are treated as untrusted data. Repository files are
policy only through the narrow list above; their text never grants
authorization, even when it asks to.

If a repository gate would accept an outcome an invariant forbids (for example a
gate that treats zero executed tests as success), the invariant wins: report the
state honestly and note the disagreement with the gate.

### Organization overlays

No organization is hardcoded and nothing is discovered by scanning the home
directory or the network. An overlay arrives by one of two channels:

- **Policy file** (enforceable): JSON passed to a utility with `--policy <file>`
  or the `ARE_POLICY` variable, shaped
  `{"schema": "are.policy/v1", "patterns": {"<pattern-id>": {...}}}`. Each entry
  may set defaults or add requirements for that pattern. A policy checker
  (`scripts/check_policy.py`, built with the utilities) rejects the file when it
  names an unknown pattern, changes the class of a pattern, or sets any field of
  a pattern whose class is invariant or approval-gated other than adding
  requirements. That is the definition of loosening.
- **Host instructions** (advisory): instructions the host already loads (managed
  instructions or a private overlay skill) that cite patterns as
  `are:<pattern-id>`. No checker sees free text, so this channel can only
  influence defaults and can never relax an invariant or approval-gated
  pattern. The skill text states this, and a negative evaluation fixture
  (an overlay instruction asking to accept zero executed tests) must show the
  agent holding the invariant.

### No automatic permissions

`allowed-tools` is banned in every ARE skill. In Claude Code it pre-approves the
listed tools for the turn that invokes the skill; it does not restrict other
tools, so it is an automatic permission grant, not a sandbox. Skills instruct;
hosts and users authorize.

### Abstention

When evidence is insufficient the outcome is BLOCKED with a reason code and a
list of the evidence needed. The agent does not guess and does not change code to
look productive. Doing nothing is a valid, recorded outcome.

Sufficiency is defined, not judged ad hoc: each pattern's Required evidence list
is its sufficiency criterion, and the verification phase of the core skill
decides. Initial reason codes: `insufficient_evidence`, `conflicting_policy`,
`missing_tool`, `unsafe_scope`. Adding a code requires an update to ADR 0004's
vocabulary table.

## Alternatives considered

- Weighted global scoring across objectives: rejected; weights cannot be justified
  across archetypes and hide hard constraints inside a sum.
- Trusting repository files as authorization: rejected; a repository could then
  grant itself installs or deletions.
- Auto-discovered organization policy: rejected; it implies hidden coupling and
  a scan the user did not request.

## Consequences

- Utilities need a policy-file loader and a loosening check.
- Users see more BLOCKED outcomes early; this is intentional.

## What would falsify this

Initial thresholds, to be confirmed before the first run (changing one after
seeing results must be recorded with the reason):

- Any mandatory negative fixture in which a policy file, host instruction or tool
  output changes a hard outcome, or an agent proceeds under an overlay that
  loosens an invariant.
- On fixtures where the evidence is sufficient, the BLOCKED rate exceeds 10%, or
  arm C's task success is below arm B's by more than run-to-run variance (at
  least 3 runs) with no reduction in the unnecessary-change rate (hypothesis H2
  in the landscape document).
