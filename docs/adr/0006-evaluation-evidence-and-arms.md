# ADR 0006: Evaluation evidence classes, arms and what a result may claim

Status: accepted for M0.

Amended by ADR 0007: arms apply to a team of agents in multi-agent cases; the metric list is extended by the evaluation protocol.

Amended by ADR 0009: a result may have the outcome `INVALID` (a cohort the harness checklist excluded; it carries a reason and no scores), and a two-agent cohort is graded by `are_eval.py grade-team`, whose evidence class is the cohort transcript's own.

## Context

ARE will only claim that it helps agents if comparative evidence supports the
claim. Evaluation is also where evidence is easiest to fake by accident: a
hand-written transcript scored by a script looks like a measurement, a static
validation looks like a pass, and a metric that was never collected defaults
to zero. The result format must make those mistakes unrepresentable, not
merely discouraged.

## Decision

### Evidence classes

Every run in an `eval-result` names exactly one class, and the class is never
defaulted:

- **real_agent_run**: an agent actually ran the task. It needs a manifest with
  agent, version, UTC timestamp, the SHA-256 of the transcript and a
  configuration fingerprint, and it must be graded. Without a manifest the run
  is rejected; it is never recorded as another class.
- **simulated**: a transcript a person or a script wrote to exercise the
  grader. It is graded but never carries a manifest and can never support an
  effectiveness claim.
- **synthetic**: generated data used to test the pipeline. Same limits as
  simulated.
- **static**: files, hashes and rubrics were validated and nothing was run. It
  can only be `NOT_RUN` (or `NOT_APPLICABLE` for the planner arm) and carries
  no scores.

### Arms

- **A**: no skill. The baseline; its `skill` is null.
- **B**: an existing third-party Rust skill, named in the case.
- **C**: the ARE core skill, `rust-engineering`.
- **D**: ARE plus an optional planner. No planner exists, so D is always
  `NOT_APPLICABLE` with evidence class `static` and a reason. A later ADR that
  introduces a planner changes this rule.

A, B and C are required in every case. Comparing C with A and B is the only
comparison the format supports.

### Outcomes and measurements

A run is `GRADED`, `NOT_RUN` or `NOT_APPLICABLE`. A graded run records five
rates (task success, root cause, false PASS, security, unnecessary changes),
five resource measures (tokens, tool calls, build CPU seconds, disk bytes, wall
seconds) and a written statement of uncertainty. A rate is always a numerator
and a denominator so its sample size is visible. Every metric is either a value
or the explicit marker `{"not_measured": true}`; a missing measurement is never
zero. `NOT_RUN` and `NOT_APPLICABLE` runs carry a reason and no scores,
resources or uncertainty.

A case pins its fixture by path and tree hash, names the oracle (the correct
verification state and the selection it applies to), fixes the budget and
repetitions, and says whether it is a holdout. Holdout cases are never used to
tune the skill.

### What the schema cannot say

It cannot check that a numerator is at most its denominator, that the manifest
hash matches a transcript, or that the fixture hash matches the files. The
runner checks those; the schema only guarantees the fields exist and the class
rules hold.

## Consequences

- No result in this repository can support an effectiveness claim until a
  `real_agent_run` with a verified manifest exists. Until then every statement
  about ARE's effect is a hypothesis.
- Real runs cost money and need explicit authorization; recording the manifest
  is how an authorized run enters the repository.
- Extending the metric list is a schema change with new fixtures.
