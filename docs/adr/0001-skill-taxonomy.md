# ADR 0001: Skill taxonomy and entrypoint criteria

Status: accepted for M0. Revisit when trigger evaluation data exists.

Amended by ADR 0007: the deferred `rust-agent-collaboration` is an entrypoint decision only; the collaboration capability is not deferred.

Amended by ADR 0008: the performance entrypoint is deferred until the split trigger there is met.

## Context

ARE must help an agent engineer Rust software, not only write it. Existing Rust
skills ship either one large catalogue or several thin skills (see
`docs/research/landscape.md`). Each skill entrypoint costs context in every
session because its name and description are always listed, and a skill only
helps if the agent chooses to load it at the right moment.

Verification is the sharpest case. False PASS happens exactly when the agent is
about to claim success. A separate verification skill depends on the agent
deciding to invoke it at that moment.

## Decision

Ship at most two entrypoints in `v0.1.0`:

- **`rust-engineering`** (core, built first). Covers context discovery, decision
  patterns, diagnostics and verification. The completion gate (evidence states,
  empty-selection handling, never PASS without counts) is inline in `SKILL.md`.
  Diagnostic levels L0 to L3 are summarized inline in `SKILL.md` and move to
  reference files reached from the route table when their detail outgrows the
  budget.
- **`rust-performance`** (built with the performance work). A distinct intent
  (slow, faster, binary size, profile, benchmark), a large reference set that
  should not load during ordinary edits, and its own evidence rules
  (measurement and variance). It refers to the core skill by name, never by path.

Deferred: `rust-agent-collaboration`. A multi-agent setting is a condition the
agent finds itself in, not a request, so a description cannot trigger on it
reliably, and most of the protocol is not Rust-specific. The Rust-specific part
(target directory and build-lock contention, isolation per worktree) becomes a
core reference; ADR 0007 widens this to the whole collaboration capability.

Not separate skills: verification and diagnostics. They are phases of every
change, and a separate diagnostics skill would compete with the core skill for
the same prompts ("fix this error in my crate").

Budgets are project choices, not host limits, enforced by `scripts/check_skills.py`:
`SKILL.md` at most 250 lines and 16 KiB (a proxy for about 4,000 tokens, under
the specification's recommended 5,000; no tokenizer is used); description at
most 600 characters. The Agent Skills specification allows 1,024 characters;
Claude Code truncates a listing entry (the description, plus `when_to_use`,
which ARE does not use) at 1,536 characters and Codex shortens descriptions
under a shared listing budget; 600 keeps room in that budget.

Rule for adding any skill: it needs a distinct trigger and a trigger-evaluation
result showing no collision with existing skills.

Single owner per concern, to prevent overlapping work:

| Concern | Owner |
|---|---|
| Project and workload discovery (what is true about this repository) | core skill context references and the discovery utility |
| Build and dependency inspection (how the project builds) | inspection utilities |
| Diagnostics (what a failure says) | core skill, levels L0 to L3 |
| Verification (what can be claimed as done) | core skill completion gate |
| Evaluation harness (how a run is scored) | `evaluation/runner` |
| Comparative evaluation (which arm is better) | the published comparative run |

## Alternatives considered

- Five skills (core, performance, diagnostics, verification, collaboration):
  rejected for trigger collisions and listing cost.
- One monolithic skill: rejected; the performance reference set would load on
  every edit.
- Verification as a separate skill: rejected for the false-PASS timing reason
  above.

## Consequences

- Fewer, broader descriptions to tune; trigger quality of the core skill is the
  main risk.
- Performance guidance cannot lean on core text by path, so shared vocabulary
  lives in schemas and the core skill name.

## What would falsify this

Initial thresholds, to be confirmed before the first run (changing one after
seeing results must be recorded with the reason):

- Trigger evaluation with at least 20 prompts per intent, on each supported host,
  repeated at least 3 times: core recall more than 10 percentage points below a
  split-skill variant's.
- `rust-performance` fires on more than 10% of ordinary, non-performance prompts
  or takes prompts that core handled correctly: merge it back.
- Core median loaded tokens exceed the budget, or arm C costs more tokens per
  successful task than arm B without a rubric gain of at least one level (the
  rubric is defined with the evaluation harness).
