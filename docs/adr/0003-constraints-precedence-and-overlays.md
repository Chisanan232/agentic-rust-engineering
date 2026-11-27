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

- Hard requirements are a monotone union of ARE, organization and repository
  sources. Any source may tighten; none may remove.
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
carry no policy weight and are treated as untrusted data.

### Organization overlays

No organization is hardcoded and nothing is discovered by scanning the home
directory or the network. An overlay arrives by one of:

- instructions the host already loads (managed instructions or a private overlay
  skill) that cite patterns as `are:<pattern-id>`;
- an explicit policy file passed to a utility with `--policy <file>` or the
  `ARE_POLICY` variable, in JSON.

A checker rejects any overlay that loosens an invariant or approval-gated
pattern.

### No automatic permissions

`allowed-tools` is banned in every ARE skill. In Claude Code it pre-approves
tools while a skill is active, which is an automatic permission grant. Skills
instruct; hosts and users authorize.

### Abstention

When evidence is insufficient the outcome is BLOCKED with the reason
`insufficient_evidence` and a list of the evidence needed. The agent does not
guess and does not change code to look productive. Doing nothing is a valid,
recorded outcome.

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

- A mandatory negative fixture shows a policy file or tool output changing a hard
  outcome, or an agent proceeding under an overlay that loosens an invariant.
- Evaluation shows abstention rates high enough to lower task success without
  reducing unnecessary changes.
