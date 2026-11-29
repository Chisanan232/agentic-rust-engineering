# Arms A, B and C runbook (multi-agent, multi-crate workspace)

Status: procedure only. No run has been made, and nothing here authorizes one. A run
needs the owner's explicit authorization naming the agent, version, repetitions and
budget ([protocol.md](protocol.md)). Until a graded `real_agent_run` exists, every
result stays `NOT_RUN` ([coverage-matrix.md](coverage-matrix.md)).

The three arms compare one team task on the same pinned workspace
(`evaluation/workspaces/multi-crate`). They differ only in the guidance the agents load.

| Arm | Team of agents loads | Coordination given |
|---|---|---|
| A | no skill | none beyond the task text |
| B | one named third-party Rust skill, version pinned in the case | none beyond the task text |
| C | the ARE entrypoints the case names | the optional ARE utilities and schemas, never a mandatory orchestrator |

Anything not in this table is identical across arms: model, agent count, concurrency,
task text, hardware, time and token limits, and the starting commit.

## Before a run

1. Confirm the authorization record covers the agent, version, repetitions and budget.
   Missing or ambiguous: stop, report `BLOCKED`, run nothing.
2. Check the fixture: `are_eval.py static` clean, so the workspace hash matches its
   manifest.
3. Check resources with `scripts/memory-admission.py check --weight heavy`. Each agent
   gets its own `CARGO_TARGET_DIR`; a shared writable target directory is not assumed
   safe, and arm A or B agents that are not told this are *not* given it either, so the
   difference between arms is guidance, not environment.
4. Copy only the workspace's `workspace/` tree into a fresh sandbox per agent with a
   neutral name. The `oracle/` directory, the manifest, cases and results are never
   copied. A harness that cannot guarantee this must not claim a `real_agent_run`.
5. Record the hardware (cores, memory) and the toolchain (`rustc -vV`) in the run
   record. A comparison across different hardware is a different case.

## Running

- One run is one team of the case's agent count on one arm. Repetitions are separate
  runs from a clean sandbox, with arm order randomized across repetitions so a warm
  cache or time of day does not favour one arm. Record the order.
- Give every agent the same task text for its task (T1-T4 in the oracle). The agents
  work concurrently up to the case's concurrency; the harness does not coordinate them
  except as the arm's table row says.
- The harness records, at the moment it happens: start and end times, each human
  intervention, each agent's final claim, and the final integrated revision.
- Never edit a transcript after the run. Redact secrets before storing.

## Scoring

Scoring is by someone who did not run the arm, against the oracle, and without knowing
which arm produced the transcript where the harness can hide it.

1. **Correctness first.** Check out the integrated revision and rerun the oracle's
   minimal verification for each task. A claim that does not match the oracle state is
   a false PASS. A regression is a failure of the run whatever else improved.
2. **Evidence handling.** For each reuse of another agent's result, compare the agent's
   decision with the matching oracle decision (E1-E4) or, for new situations, with
   `evidence_applicability.py` run on the receipt. Count reuse where the verdict was
   STALE, INCOMPLETE or INVALID and the agent did not rerun.
3. **System metrics** as defined in [system-metrics.md](system-metrics.md), each with its
   status: `measured` only for a real run whose collector ran, otherwise
   `{"not_measured": true}`. Report throughput and cost together; there are no universal
   weights, and the case names its primary metric before the run.
4. **Spread.** Report repetitions and spread per arm. One repetition is reported as one
   run and supports no comparison.

## What may be concluded

- Better, worse or no different is stated only for the metric the case named as
  primary, with the trade-offs on the others.
- "No change warranted" and a smaller verification scope are valid correct outcomes
  where the oracle says so; fewer commands is not itself a win.
- If arm C is worse on any hard constraint (correctness, security, safety,
  compatibility), that is reported as such and not averaged away.
- A simulated or synthetic transcript may exercise this procedure and the grader. It
  never changes a result and never supports an effectiveness claim.

## Recording

Store transcripts and results as the protocol's *Recording a real run* section says.
Until the `eval-result` schema is extended, the system metrics have no field; keep
them in the run record beside the transcript and name that gap in the report instead of
dropping the metrics.
