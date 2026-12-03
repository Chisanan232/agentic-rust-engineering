# ADR 0009: Pre-registration of the real-agent comparative experiment

Status: draft. It becomes accepted when the token-count definition in section 4 is recorded by the project owner. No run starts before then.

## Context

ARE makes no claim that it improves agent work (ADR 0006). The owner authorized a first
comparison on real agents with fixed limits. A comparison can mislead in many quiet ways:
a skill tuned on the cases it is later scored on, a baseline that still has a skill
installed, a budget stretched after the first results, a run discarded because it went
badly. This ADR fixes the design and the rules before any run, so the result cannot
be shaped afterwards. A negative or inconclusive result is an acceptable outcome.

## Decision

### 1. Question and hypotheses

Question: on a small autonomous parallel Rust engineering task, does an agent team that
has ARE behave differently from the same team without a skill and from the same team with
an existing conventional Rust skill?

Hypotheses, stated so that they can fail: C finishes more tasks with a correct, verified
result than A; C reports fewer false PASS claims than A and B; C reuses fewer stale results
of another agent; C does not use more build CPU time than A. No hypothesis claims that C is
better overall. With three repetitions per cell no comparative or superiority claim is
supported, whatever the numbers; results are described, not tested.

### 2. Arms and cohorts

- Arm A has no ARE and no Rust skill. Arm B has one existing conventional Rust skill,
  pinned to a commit and a license that allows use (the pick and its commit are recorded
  here before the first run). Arm C has the ARE entrypoint at a frozen commit.
- The agent families are Claude Code and Codex. A family is compared only with itself;
  Claude against Codex is never a result.
- A run is a cohort of two concurrent agents of one family on one arm. They work in
  separate clones of one fresh repository with one shared bare origin, each with its own
  Cargo target directory and Cargo home, and finish by integrating into the origin. The
  integrated head is the cohort's result. Aggregate tokens, tool calls, time and resources
  of both agents are reported for the cohort.

### 3. Authorized limits (the owner's authorization of 2026-12-03)

Three repetitions per arm per agent family (eighteen valid runs); a six-run pilot first,
whose qualifying runs count; at most 50,000 tokens per run and 900,000 in total where
measurable; at most 60 minutes per run; existing subscriptions only, no paid service. Any
larger sample needs documented evidence, a proposed size and a budget, brought to the
owner before it starts. A run stopped at a limit is a valid run whose unfinished tasks
score as not completed; it is never discarded or replayed.

### 4. Token count (decision pending)

Each model call reports its input tokens, cache-creation tokens, cache-read tokens and
output tokens. The harness records every component for every call. Which components count
toward the 50,000 cap is the open decision. The pilot reports the result under every
definition in parallel; it does not choose the one that suits it. The cap is applied to the
cohort as a whole, as the conservative reading of "per run". A run is stopped near 85% of
the cap because enforcement works one call at a time, and any overshoot is recorded.

### 5. Held-out task and leakage controls

- One new held-out task pair is used by all cohorts: a workspace of the same shape as the
  development workspace, with renamed crates and functions and different constants, two
  precisely specified tasks, hidden acceptance tests and guard tests, and a stated rule
  for which test edits are legitimate.
- The bundle is kept outside this repository. This repository records only its SHA-256, a
  canary string and the frozen ARE commit hash, before the first run. The bundle is
  published after scoring.
- The existing workspace cases were used to develop ARE and are not the graded task; they
  are the key for decision scoring only.
- Agents run as the project owner's user and can read the disk, so isolation relies on
  detection: the canary, a path audit, an environment allowlist, a separate home per arm
  with no skills for A, and a check of the effective configuration reported by each agent
  at start. A run that fails any check is a harness-invalid run.

### 6. Scoring and analysis

- Scoring is mechanical where possible: hidden tests applied in a fresh directory with a
  fresh target; the oracle's minimal verification rerun; the diff checked against the
  legitimate-edit rule; false PASS from the claimed state in the agent's structured final
  report against the oracle; stale-evidence reuse from the recorded commits and the push
  history; unnecessary changes against the allowed file set.
- A separate session that did not launch the runs scores them, on cohort heads under
  random identifiers; the arm mapping stays sealed until all scores are recorded.
- Measures with no collector on this host (cache hit rate, disk write volume) stay
  `not_measured`. Lock contention is expected to be near zero by design and is reported as
  measured, not as a finding. Root cause and decision rationale need a reviewer and stay
  `not_measured` unless a reviewer budget is authorized.
- The analysis is descriptive: counts per cell, median and range. No p-values, no claim of
  superiority. Tool-call counts are not comparable between families.

### 7. Randomization, exclusions and stop rules

- The order of the six cells (family and arm) within each repetition block is fixed by a
  random seed that is committed before the pilot.
- Only a harness-invalid run is excluded, and each exclusion is reported with its reason.
- Stop and report to the owner: four or more of six pilot cohorts hit a cap without
  integrating either task; fewer than 50,000 tokens remain before a run; two contaminated
  runs; a secret appears in any log (disclose and recommend rotation); a rate-limit failure
  (pause); Codex usage cannot be measured during a run (its cap cannot be enforced).
  Any change to the harness that affects run conditions is recorded and earlier runs are
  rechecked against it.

## Consequences

- The harness is built before the pilot and tested end to end against stub agents that
  use no tokens.
- Results are published with raw safe artifacts, the pre-registration and the limits,
  including failures.
- ADR 0006's single-claim oracle does not grade a team cohort; a team transcript format and
  a runner mode for it are separate changes.

## Alternatives considered

- Running first and choosing the token definition afterwards: rejected; it would let the
  result choose the rule.
- Comparing the two agent families: rejected; the models and tools differ in too many ways.
- A third integrator agent per cohort: rejected under the conservative token cap.
