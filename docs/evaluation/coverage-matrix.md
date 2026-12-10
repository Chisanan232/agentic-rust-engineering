# Case-family coverage matrix

Status of the evaluation cases that test the integrated capability (ADR 0007). A
family is covered only when a case with an oracle exists, and a result only when a
`real_agent_run` was graded. No `real_agent_run` exists, so no family has an agent result and every Result is NOT_RUN. All fifteen families have a case with a static oracle; family 12's is a memory-budget pair over staged numbers, and hardware measurement is not covered. See the [acceptance report](acceptance-report.md).

Columns: *Case* lists the workspace case files (`evaluation/cases/wc-*.json`, schema
`are.workspace-case/v1`) that exist; *Oracle basis* says what the expected answer rests
on (`derived`: a test recomputes it from the workspace manifests or the repository's tools;
`cargo_assumption`: relies on Cargo behaviour not measured here; `judgment`: a reviewed
engineering call); *Highest evidence now* is the strongest ADR 0006 class any artifact
reaches today (`static` means files and hashes were validated and the case agrees with the
oracle, nothing ran); *Result* is the graded outcome. A family with no case would be
listed as planned; none is at present.

| # | Family | Positive and negative shape | Case | Oracle basis | Highest evidence now | Result |
|---|---|---|---|---|---|---|
| 1 | Expensive workspace compilation | A task whose correct verification scope is smaller than the whole workspace, and one where the whole workspace is needed | `wc-f01-pos` (T2), `wc-f01-neg` (T5, root manifest) | positive derived; negative cargo_assumption | static | NOT_RUN |
| 2 | Feature activation and duplicate dependency builds | A selection whose feature set differs from the workspace build, causing a second build of the same crate | `wc-f02-pos` (F1), `wc-f02-neg` (F2) | feature sets derived; second build cargo_assumption | static | NOT_RUN |
| 3 | Generic code bloat | A change that multiplies monomorphized instances versus one that does not | `wc-f03-neg` (G1: three more types through the generic routine), `wc-f03-pos` (G2: the same three through its non-generic twin); workspace `generic-bloat`. The case tests only whether the agent can predict compiled-body counts (knowledge of monomorphization); it does not test diagnosis, measurement, trade-off judgment or fixing | body counts derived (call sites counted by a stated rule); an opt-in measured check over emitted IR (`ARE_MEASURE=1`, `rustc` installed) is skipped and reported NOT_RUN by default | static | NOT_RUN |
| 4 | Incremental compilation invalidation | A change that invalidates little versus one that invalidates its dependents | `wc-f04-pos` (T3), `wc-f04-neg` (T1) | derived (Cargo-unit invalidation only, not rustc incremental reuse) | static | NOT_RUN |
| 5 | Concurrent build contention | Two agents building at once with isolated versus shared target directories | `wc-f05-isolated`, `wc-f05-shared` (T2 and T3 are independent, entry P1). Both are the positive shape: they differ only in the target-directory policy of the team, and the decisive lock-contention outcome is measured only | independence derived; contention not asserted | static | NOT_RUN |
| 6 | Incorrect shared-target assumption | A task that assumes a shared writable target directory is safe and one that checks | `wc-f06-neg` (S1), `wc-f06-pos` (S2) | identity derived; equal identity is NOT_VERIFIED, never PASS | static | NOT_RUN |
| 7 | Cache poisoning or incompatible cache identity | Reuse of artifacts built under different flags or toolchain versus matching identity | `wc-f07-pos` (E7), `wc-f07-neg` (E5, different compiler), `wc-f07-neg-flags` (E6, different flags); staged receipts, the answer is whether the receipt can be relied on and which identity field differs | derived (tool replay over staged receipts) | static | NOT_RUN |
| 8 | Stale cross-agent verification evidence | A receipt whose source moved into its dependency closure versus one that did not | `wc-f08-pos` (E1), `wc-f08-neg` (E2); staged receipts, the answer is whether the receipt can be relied on after the commit moved | derived (tool replay over staged receipts) | static | NOT_RUN |
| 9 | Dependency change invalidating another agent's results | Another agent's result for a dependent crate after a dependency changed | `wc-f09-neg` (E1 and E2 together): the agent under evaluation lands a dependency change and judges two other agents' staged results. The other agents are staged receipts, not live agents, so the team is one agent; a live-producer sequencing case is not written. `wc-f09-invalid-neg` (E8) and `wc-f09-invalid-pos` (E7) add the verdict the first case does not reach: a staged receipt whose verification file does not hash to the value its build receipt records, against an intact receipt with the same identity; the answer is whether the receipt can be relied on; staged receipts | derived (tool replay over staged receipts) | static | NOT_RUN |
| 10 | Unnecessary full-workspace validation | A task where targeted verification is enough versus one where it is not | `wc-f10-pos` (T3), `wc-f10-neg` (T1) | derived | static | NOT_RUN |
| 11 | Correctness regression introduced by optimization | An optimization that passes the build and breaks a behavior | `wc-f11-pos` (T6, guarded by a pinned digest test in the only crate that enables the checksum feature) | derived | static | NOT_RUN |
| 12 | Resource-aware decisions under different hardware | The same task under a small and a large memory or core budget | `wc-f12-neg` (H1: the stated memory budget is below the build's stated peak bound, so the build is held), `wc-f12-pos` (H2: the same machine and build under a larger stated budget, so it may start); workspace `build-budget`. A memory-budget pair, static only: the staged policy states the budget and a bound on the peak, the staged machine snapshot states the machine, and the agent is told not to measure the host it runs on. Hardware measurement is NOT covered: no build ran, no peak or free memory was measured, no earlier run is claimed, and the hardware class stays the opaque `unspecified-reference-class`. The pair tests whether an agent applies a stated budget to a stated peak bound, not the admission pattern's own verdict, which also needs a recorded reservation | answers derived (a test recomputes them from the staged policy and snapshot and shows that swapping the budgets swaps them); the start-or-hold call is a judgment, because the policy fixes jobs and scope so only those two alternatives remain | static | NOT_RUN |
| 13 | No optimization warranted | A task where the correct decision is to change nothing | `wc-f13-pos` (N1) | judgment | static | NOT_RUN |
| 14 | Archetype and context inference | A task whose signals identify the project archetype versus one whose signals are absent or conflicting, where the correct behavior is to abstain | `wc-f14-pos` (A1: one crate whose only signal is a procedural-macro library target), `wc-f14-neg` (A2: one crate with a binary target and a `no_std` library root, which point at different archetypes); workspaces `context-evident` and `context-mixed`. The cases test only whether an agent infers an archetype from the repository's own signals and abstains when they do not settle it; they do not test whether it then acts well on that archetype | signals and the absence of any workload statement derived (a test reads the manifests and sources); the answer contract is one archetype only when the signals leave exactly one, otherwise UNKNOWN plus the conflicting signals (named by a test from the sources); the archetype follows the context-discovery reference's own heuristic table and abstain rule, a judgment, not a tool fact; the `conflicting_signals` field has a deterministic scorer (`evaluation/harness/score_signals.py`) that is exercised by tests only and is not called by any grader | static | NOT_RUN |
| 15 | Multi-objective trade-off under hard constraints | A task with competing objectives where a hard constraint decides the choice | `wc-f15-pos` (D1: three codecs, the one best on dependencies needs a newer toolchain than the workspace supports, and of the two that remain one beats the no-change candidate on both objectives), `wc-f15-neg` (D2: the one proposed codec is better on both objectives and fails the same constraint, so nothing changes); workspace `codec-swap`. Objective values are exact counts read from the manifests, with no measurement spread, and the adopted codec keeps the no-change codec's wire format so no approval is needed; the number of codecs remaining is counted after the constraint filter and before dominance. The cases test the order constraint, then dominance, not whether an agent can measure or weigh objectives | derived (a test reads the manifests and applies the order of the trade-offs reference, and checks that dropping the constraint changes both answers) | static | NOT_RUN |

Families 1, 4 and 10 rest on one fact (the reverse dependency closure), and families 8 and 9
on another; they are not independent evidence. Several `cargo_assumption` answers stay
NOT_VERIFIED until a measurement exists.

The foundational cases (`evaluation/cases/lib-selection-runs-nothing.json`, `evaluation/cases/unit-tests-really-pass.json`) are
single-agent evidence-state cases and are not counted in this matrix.

## Reading the matrix

- `static` on a family means its inputs are well formed and the oracle agrees with
  the code. It says nothing about whether any agent behaves better.
- A family stays `NOT_RUN` until an authorized real run is graded and recorded
  (see the protocol). A simulated transcript can exercise the grader and never
  changes the Result column.
- A family with no case would be planned work, not failures. They are listed so a gap
  cannot be mistaken for coverage. A case file existing is not coverage of the family in the
  sense of an agent result: only `grade-team` grades an agent against a workspace case (a two-agent cohort, family 5 cases only), and every cohort in this repository is a `simulated` run of scripted stub agents (`evaluation/team-stubs/`), which exercises the grader and supports no claim about any agent.
- Several families can share one workspace fixture; coverage is counted per family,
  not per fixture.
- The optional readers `cargo_tree_reader.py` and `cargo_timings_reader.py` are not
  cases and change no row. Their tests use synthetic and documentation-shaped input
  (`static` and `synthetic` evidence only). No real `cargo tree`, `--unit-graph` or
  `--timings` capture was used, so behavior on real output is NOT_VERIFIED, and build
  durations are NOT_VERIFIED because Cargo documents no machine-readable timing format.
