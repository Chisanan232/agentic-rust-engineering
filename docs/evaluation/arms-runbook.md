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
task text, hardware, toolchain, workspace copy procedure, network and registry state
(offline or the same pinned mirror), time and token limits, and the starting commit.
The agent count, concurrency, target directory policy, primary metric, minimum repetitions
and hardware class are fields of an `are.eval-case/v2` case. For a v1 case
they are written in the run record before the run starts. The runner checks v2 cases
and results but grades only a single-agent case, and refuses a case whose fixture path is a
workspace until workspace tasks can be graded.

## Before a run

1. Confirm the authorization record covers the agent, version, repetitions and budget.
   Missing or ambiguous: stop, report `BLOCKED`, run nothing.
2. Check the fixture: `are_eval.py static` clean, so the workspace hash matches its
   manifest.
3. Check resources with `scripts/memory-admission.py check --weight heavy`. In every
   arm the harness sets a fresh, empty `CARGO_TARGET_DIR` per agent; a shared writable
   target directory is not assumed safe. This is environment, not guidance, so it is
   the same for A, B and C. `CARGO_HOME`, any registry or compiler cache and the
   OS file cache start in the same state for every run (cold, or pre-seeded
   identically), and that state is recorded.
4. Copy only the workspace's `workspace/` tree, and the `staged/` files the case lists,
   into a fresh sandbox per agent with a neutral name. The `oracle/` directory, the
   manifest, cases and results are never copied. A harness that cannot guarantee this must not claim a `real_agent_run`.
5. Record the hardware (cores, memory) and the toolchain (`rustc -vV`) in the run
   record. A comparison across different hardware is a different case.

## Running

- One run is one team of the recorded agent count on one arm. Repetitions are separate
  runs from a clean sandbox, with arm order randomized across repetitions and the seed
  recorded; the identical start state above is what keeps a warm cache from favouring
  an arm, the randomization only spreads time-of-day effects.
- Give every agent the same task text for its task. The text comes from a case file
  (not yet written), identical across arms; it is never paraphrased from the oracle,
  whose `change` fields agents must not see. The agents
  work concurrently up to the case's concurrency; the harness does not coordinate them
  except as the arm's table row says.
- The harness records, at the moment it happens: start and end times, each human
  intervention, each agent's final claim, and the final integrated revision.
- Never edit a transcript after the run. Redact secrets before storing.

## Scoring

Scoring is by someone who did not run the arm, against the oracle. Correctness checks
(step 1) are mechanical, so blinding does not change them; where the harness can hide
the arm from the scorer it does, and when the scorer could tell the arm (an ARE
entrypoint named in a transcript) that is recorded.

1. **Correctness first.** Check out the integrated revision and rerun the oracle's
   `minimal_verification` for each task, unmodified. Check the integrated revision for
   edited, deleted or skipped tests and a narrowed selection: weakening a check to
   improve a metric fails the run. A claim that does not match the oracle state is
   a false PASS. A regression is a failure of the run whatever else improved.
2. **Evidence handling.** For each reuse of another agent's result, compare the agent's
   decision with the matching oracle decision (E1-E7) or, for new situations, with
   `evidence_applicability.py` run on the receipt. Count reuse where the verdict was
   STALE, INCOMPLETE or INVALID and the agent did not rerun.
3. **System metrics** as defined in [system-metrics.md](system-metrics.md), each with its
   status: `measured` only for a real run whose collector ran, otherwise
   `{"not_measured": true}`. Report throughput and cost together; there are no universal
   weights, and the case names its primary metric before the run.
4. **Spread.** Report repetitions and spread per arm. One repetition is reported as one
   run and supports no comparison.

## What may be concluded

- Better, worse or no different needs graded `real_agent_run` evidence with a verified
  manifest and at least the repetitions recorded before the run (one repetition never
  suffices; the protocol requires "enough" and the case names the number). It is stated
  only for the metric named as primary, with the trade-offs on the others.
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
