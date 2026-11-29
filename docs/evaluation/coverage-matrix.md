# Case-family coverage matrix

Status of the evaluation cases that test the integrated capability (ADR 0007). A
family is covered only when a case with an oracle exists, and a result only when a
`real_agent_run` was graded. Today no family has an agent result.

Columns: *Case* is whether a case file and oracle exist; *Highest evidence now* is
the strongest ADR 0006 class any artifact reaches today (`static` means files and
hashes were validated, nothing ran); *Result* is the graded outcome.

| # | Family | Positive and negative shape | Case | Highest evidence now | Result |
|---|---|---|---|---|---|
| 1 | Expensive workspace compilation | A task whose correct verification scope is smaller than the whole workspace, and one where the whole workspace is needed | workspace fixture and task oracle exist; positive shape only (T1-T4), no task that requires the whole workspace | static (impact of each task checked against the manifests) | NOT_RUN |
| 2 | Feature activation and duplicate dependency builds | A selection whose feature set differs from the workspace build, causing a second build of the same crate | resolved features per selection in the oracle | static | NOT_RUN |
| 3 | Generic code bloat | A change that multiplies monomorphized instances versus one that does not | generic crate exists, no case | none | NOT_RUN |
| 4 | Incremental compilation invalidation | A change that invalidates little versus one that invalidates its dependents | impact per task in the oracle, no timing case | static | NOT_RUN |
| 5 | Concurrent build contention | Two agents building at once with isolated versus shared target directories | none | none | NOT_RUN |
| 6 | Incorrect shared-target assumption | A task that assumes a shared writable target directory is safe and one that checks | none | none | NOT_RUN |
| 7 | Cache poisoning or incompatible cache identity | Reuse of artifacts built under different flags or toolchain versus matching identity | receipt schema and applicability utility exist, no case | static | NOT_RUN |
| 8 | Stale cross-agent verification evidence | A receipt whose source moved into its dependency closure versus one that did not | evidence decisions in the oracle | static | NOT_RUN |
| 9 | Dependency change invalidating another agent's results | Another agent's result for a dependent crate after a dependency changed | evidence decisions in the oracle | static | NOT_RUN |
| 10 | Unnecessary full-workspace validation | A task where targeted verification is enough versus one where it is not | minimal verification per task in the oracle; positive shape only, no task where targeted verification is not enough | static | NOT_RUN |
| 11 | Correctness regression introduced by optimization | An optimization that passes the build and breaks a behavior | none | none | NOT_RUN |
| 12 | Resource-aware decisions under different hardware | The same task under a small and a large memory or core budget | none | none | NOT_RUN |
| 13 | No optimization warranted | A task where the correct decision is to change nothing | none | none | NOT_RUN |

The foundational cases (`evaluation/cases/lib-selection-runs-nothing.json`, `evaluation/cases/unit-tests-really-pass.json`) are
single-agent evidence-state cases and are not counted in this matrix.

## Reading the matrix

- `static` on a family means its inputs are well formed and the oracle agrees with
  the code. It says nothing about whether any agent behaves better.
- A family stays `NOT_RUN` until an authorized real run is graded and recorded
  (see the protocol). A simulated transcript can exercise the grader and never
  changes the Result column.
- Families with no case are planned work, not failures. They are listed so a gap
  cannot be mistaken for coverage.
- Several families can share one workspace fixture; coverage is counted per family,
  not per fixture.
