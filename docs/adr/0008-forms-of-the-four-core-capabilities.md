# ADR 0008: The form of context discovery, performance engineering, adaptive verification and trade-off decisions

Status: accepted for the v0.1.0 milestone; the artifacts below are planned and are delivered by the performance, context, verification and trade-off milestones, not by this decision.

Amends ADR 0007 (sections 1 and 2: the second entrypoint and the owner column) and ADR 0001 (the `rust-performance` entrypoint is deferred to the split trigger in section 1 below, not shipped with the performance work).

## Context

ADR 0007 names four capabilities that the integrated capability needs and that were
planned, not shipped: discovering the project context, Rust performance engineering,
planning verification to the change, and making trade-offs under constraints. They must
exist in v0.1.0 in some form. They do not each need their own skill or executable. Every added
entrypoint costs trigger evidence (ADR 0001) and every added script costs a maintained
interface, a fallback and tests. The repository already has the parts most of this needs:
the decision-pattern format (ADR 0004), receipt and benchmark schemas (ADR 0005), the
applicability tool and the oracle of the synthetic workspace.

## Decision

### 1. Performance engineering stays behind the existing entrypoint

Performance knowledge ships as references and decision patterns that `rust-engineering`
routes to, not as a second skill. A second skill needs a trigger evaluation on each
supported host (ADR 0001); that cost is out of proportion before any real-run evidence
exists. The capability is delivered in v0.1.0, not deferred; only the separate entrypoint is. The
entry file stays under the limits `scripts/check_skills.py` enforces (250 lines, 16 KiB);
patterns stay one link away from it. Split into a separate skill when the entry file passes
200 lines or 13 KiB, a deliberately earlier trigger that keeps headroom under those limits, or when trigger data exists that shows the core description
mis-routes performance prompts.

A pattern is written only where a checkable evidence gate exists (a measurement, a count,
a receipt field). Where no gate exists the topic is a plain reference paragraph, or it is
rejected as duplicating generic best-practice skills.

### 2. Context discovery: a reference, one pattern, one optional script

- A reference lists the native commands that establish context (`cargo metadata`,
  toolchain and MSRV declarations, Cargo and CI configuration, lint configuration,
  repository instruction files) and a signal table: signal, archetype hint, evidence kind,
  what the signal does not imply. Archetypes are a set; a crate may be several.
- Confidence is the kind of evidence, not a number, using the `evidence_kind` values of
  the common schema: a signal read from a repository file is `observed`, a heuristic is
  `inferred`, a statement by the user is `user_reported`, and `unknown` stays unknown. An
  explicit user or repository constraint overrides inference (ADR 0003). Workload and
  service-level objectives are unknown unless stated.
- A decision that depends on an unknown archetype or workload is BLOCKED with
  `insufficient_evidence`; it is never guessed.
- An optional standard-library script reports facts only (command, exit status, evidence
  kind, bounded output). It never reports an archetype verdict. Without it the agent runs
  the same commands by hand.
- Not built: a classifier, weights, or a project-context schema.

### 3. Adaptive verification: reuse the receipt, add two small tools

- The verification receipt, the empty-selection and tool-failure patterns and the
  scope-iteration pattern already exist. The final repository-defined verification is never
  replaced.
- A reference lists what forces a wider run: a feature change, documentation or doctest
  paths, public API or ABI surface, a build script or native code, workspace-level files.
- Two optional scripts: one computes the impacted packages and the edit-loop selection
  from recorded metadata and a changed-path list (it prints that the final gate is
  repository-defined, and never parses CI); one turns an exit status and test output into a
  verification receipt, failing closed to an error state on any output it does not
  recognize.
- Not built: a planner that runs Cargo itself, or a CI parser.

### 4. Trade-offs: a decision record, a reference and one pattern

- A decision-record schema holds candidates (always including no change), hard
  constraints with pass, fail or unknown per candidate, objectives with measured intervals,
  dominance, the outcome and reason code, and the approvals obtained. It has no score or
  weight field: ADR 0007 forbids universal weights.
- The order of the pattern: remove candidates that violate a hard constraint; remove
  candidates dominated beyond measured spread (a missing or unknown measurement makes a
  candidate unremovable, and with no stated priority leads to BLOCKED with
  `insufficient_evidence`); if one remains, adopt it; if several remain
  and no priority is stated, block and ask only for the priority between the conflicting
  objectives.
- A benchmark comparison script reads two benchmark records and reports improved,
  regressed, inconclusive or incomparable; one sample is always inconclusive. These are
  results of a comparison, a namespace separate from decision outcomes (ADR 0004) and
  applicability verdicts (ADR 0007).
- Not built: a Pareto solver. Two to four candidates are compared by hand.

### 5. Evaluation follows the capabilities

The case-family range widens to fifteen: family 14 is archetype and context inference,
family 15 is a multi-objective trade-off. Family 3 (generic bloat) gets a measured oracle
(instance counts in emitted IR with a pinned toolchain) and family 12 (hardware-aware
decisions) gets paired cases over stated memory and disk budgets. An oracle derived from
a measurement carries the basis `measured` and its test is skipped, and reported NOT_RUN,
unless measurement is opted in. Staged numbers support static evidence only. The case and
oracle schemas, the coverage matrix, the evaluation protocol and the acceptance report are
updated by the changes that add these families, not by this decision.

## Consequences

- ADR 0007 section 2 changes: the discovery utility, the compiler, runtime and
  build-performance references, adaptive verification planning and the trade-off framework
  are to be delivered in the forms above, rather than as separate entrypoints, and stay
  planned until each artifact exists.
- Every script is optional, standard-library only, deterministic, read-only, offline, and
  has a documented by-hand fallback.
- A fixed archetype classifier or a scheduler is not part of ARE.

## Alternatives considered

- A `rust-performance` entrypoint now: rejected until trigger evidence exists; the
  split trigger above says when to revisit.
- One schema for project context: rejected; nothing hands it between agents yet.
- A single planner utility for verification: rejected; it would have to parse CI
  configuration, which is repository-defined and unbounded.
- Scoring candidates with weights: rejected by ADR 0007.
