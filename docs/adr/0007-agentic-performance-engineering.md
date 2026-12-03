# ADR 0007: Agentic Performance Engineering, capability boundaries and entrypoints

Status: accepted as the architecture for the performance and collaboration milestones (M2 to M4 of the release plan). ADR 0008 fixes the form of the discovery, performance, adaptive-verification and trade-off capabilities; where this table says planned for those, ADR 0008 governs. Owners named below are planned, not shipped, unless stated. Amends ADR 0001 and ADR 0006 (see "Amendments").

## Context

ARE is not a Rust practices catalogue with some performance notes and an
unrelated multi-agent guide. Its defining capability is the combination of Rust
engineering knowledge, compiler and build performance engineering, runtime and
resource optimization, context-aware judgment, autonomous parallel multi-agent
development, evidence-driven verification, and optimization of the engineering
process itself. These must work together: an agent that tunes one build
perfectly can still lower the throughput of five agents sharing one machine,
and an agent that trusts another agent's PASS can ship a stale result.

ADR 0001 chose two skill entrypoints and deferred a `rust-agent-collaboration`
entrypoint. That reasoning (a multi-agent setting is a condition, not a request,
so a description cannot trigger on it) concerns the entrypoint only. ADR 0001 did not state the
capability scope, so this ADR states it and separates the two.

## Decision

### 1. Capability boundaries are not entrypoint taxonomy

An entrypoint is a way the agent is invoked. A capability is something the
product must be able to do. Entrypoints stay at two (`rust-engineering`,
`rust-performance`). Capabilities are owned by references, schemas, utilities
and evaluation, and are reached from those entrypoints. Deferring or omitting an
entrypoint never defers, weakens or omits the capability behind it. Adding an
entrypoint still needs the ADR 0001 trigger evidence.

### 2. Capability map and owners

| Capability | Owner (status) |
|---|---|
| Repository and workload discovery: workspace and dependency graph, change impact, archetype, toolchain, targets, profiles, features, native deps, resources, schedulers, caches, profilers, other agent sessions and worktrees where an authorized interface exposes them | core context references, discovery utility (planned) |
| Compiler-aware reasoning: AST/HIR/THIR/MIR/LLVM IR, trait solving, monomorphization, generic bloat, crate boundaries, incremental, codegen units, feature unification, proc macros, build scripts, linking, profiles, debug info, linker/backend, LTO/PGO | `rust-performance` references and patterns (planned) |
| Runtime and memory optimization | `rust-performance` (planned) |
| Multi-agent build optimization: admission, reservations, aggregate pressure, disk lifecycle, worktree and target isolation, compatible cache reuse and identity, deduplication, lock contention, dependency-aware scheduling, fairness | core build-coordination decision patterns (shipped: admission, deduplication, cache restore, queue order, target sharing, cross-agent reuse); performance depth in `rust-performance` (planned) |
| Cross-agent evidence: ownership, source and worktree identity, changed and impacted crates, receipts, cache provenance, unverified scope, benchmark evidence, invalidation, findings, checkpoint and resume | schemas and validator, applicability utility (shipped: build, verification, task-claim, handoff, checkpoint, invalidation, benchmark and review-findings schemas; `evidence_applicability.py`) |
| Verification: what can be claimed, scoped to risk | core completion gate (exists in `SKILL.md`; adaptive planning planned) |
| Context-aware trade-offs and no-change decisions | core decision patterns (18 exist; trade-off framework planned) |
| System-level measurement and evaluation | `evaluation/runner`, cases (shipped: runner for case and result v2 and workspace cases, system-metric definitions, coverage matrix; no measured value exists) |
| Early integrated demonstration (arms A, B, C on a synthetic multi-crate workspace) | evaluation fixtures (shipped: synthetic multi-crate workspace, oracle, staged receipts, arms runbook; no agent has run) |
| Release acceptance of the integrated capability | [acceptance report](../evaluation/acceptance-report.md) (shipped; its verdict is NOT release-ready, see the report) |

### 3. Hard constraints and judgment

Correctness, security, safety and explicit compatibility requirements are hard
constraints; no optimization trades them away. Within them there are no
universal weights. A CLI, an embedded program, a high-throughput service, a
database, an SDK, a security engine and a daemon differ in what matters, so an
optimization decision first discovers explicit constraints and the actual
workload, and a reasoned no-change outcome is a valid result. ARE never
manufactures an optimization to create work.

### 4. Optimize the whole system, not one build

The unit of value is verified work by the whole set of agents. Single-build
wall-clock is one input. The fastest individual Cargo build can lower system
throughput (more parallel jobs per agent, a cold private target per worktree, a
larger cache) and the agent must reason about that distinction. Metrics are
to be defined as an `eval-result` schema version with fixtures (ADR 0006): verified tasks per hour and per CPU-second, aggregate peak
memory, build CPU-seconds, disk size and write volume, duplicate compilations,
cache hit rate, lock contention, tokens, tool calls, human interventions, stale
evidence reuse, regressions, false PASS. A metric that is not collected is
recorded with the `not_measured` marker, never zero.

### 5. No assumption of a shared writable target directory

Sharing one writable Cargo target directory is not assumed safe. By default, concurrent Cargo invocations on the same target directory block on
the build-directory lock (behaviour may differ by Cargo version). Differing
toolchain, features, profile or flags can cause rebuilds of shared units or
duplicate artifacts, so the effect is measured, not assumed. A
shared directory, a per-worktree directory and a read-only shared cache with
per-worktree writable directories are alternatives that a decision pattern
compares for the discovered resources; none is a default.

### 6. Another agent's PASS is a claim

Evidence from another agent counts only if its receipt shows it applies to the
current task. The applicability verdicts are `APPLICABLE`, `STALE`,
`INCOMPLETE` and `INVALID`, each with reasons. They are a namespace separate
from ADR 0004's `NOT_APPLICABLE` and will be defined by the receipt schemas. An unsupported PASS is never
accepted as authoritative. Receipts are portable data and do not
require any tracker, scheduler, provider or agent framework.

### 7. Optional integration, local fallback, no mandatory platform

Utilities are optional, deterministic and reuse existing tools and supported
interfaces. Where a scheduler, cache, profiler or session registry is
discoverable through an authorized interface, ARE may use it; otherwise a safe
local fallback applies. Utilities stay read-only and advisory; a resource reservation is a record
(data), not an action on another agent. ARE never overrides permission gates, never cancels or
cleans another agent's work, and ships no mandatory orchestration service.

### 8. Early vertical slice

The integrated capability is demonstrated early, not in the last milestone: a reproducible synthetic multi-crate workspace, dependent and
independent tasks, and arms A (uncoordinated agents without ARE), B (agents
with conventional Rust skills) and C (agents with ARE). Evidence classes follow
ADR 0006: simulation, static checks and synthetic data never support a claim of
real multi-agent benefit; that needs an owner-authorized `real_agent_run`.

## Amendments

- **ADR 0001**: the deferral of `rust-agent-collaboration` applies to the
  entrypoint only; the collaboration capability is not limited to one core
  reference (the "becomes a core reference" sentence of ADR 0001 is widened by
  section 2 here). The ownership table in section 2 supersedes overlapping rows
  of the ADR 0001 table.
- **ADR 0009**: team cohorts of the comparative experiment are graded by `are_eval.py grade-team`; a
  cohort excluded by the harness checklist is an `INVALID` result, never a success or a failure, and a
  simulated or synthetic cohort never yields a `real_agent_run` result.
- **ADR 0008**: the entrypoints stay at one (`rust-engineering`) until the split trigger in
  that ADR is met; the performance capability is delivered as references and patterns behind
  it. This amends section 1 and the owner column of section 2.
- **ADR 0006**: arms A, B and C become team-level variants for a multi-agent
  case. A is no skill, B names the third-party skill used, C states which ARE
  entrypoints are loaded, and D stays `NOT_APPLICABLE`. A multi-agent case
  records its agent count and concurrency. `docs/evaluation/protocol.md` is
  updated by the evaluation-metrics issue together with the schema version.

## Alternatives considered

- A third entrypoint `rust-agent-collaboration`: still rejected on trigger
  grounds (ADR 0001); the capability does not need it.
- Collaboration as one Markdown reference: rejected; it would hold no
  deterministic checks, and stale-evidence decisions need validated receipts.
- A scheduler or orchestrator inside ARE: rejected; it would make ARE depend on
  infrastructure the user may not have.

## What would falsify this

- Arm C shows no gain over arm B on duplicate compilations, stale-evidence reuse
  or false PASS in a real multi-agent run: the integrated design is not
  supported and the capability map is revisited.
- Receipt-based applicability checks reject valid evidence often enough that
  agents rebuild everything: loosen the checks only with a recorded reason.
- Optional utilities are not used by agents when available: the entrypoint
  routing, not the capability, is at fault; evaluate routing first.
