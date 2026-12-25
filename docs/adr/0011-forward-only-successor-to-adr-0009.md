# ADR 0011: Forward-only successor to ADR 0009, with a staged real comparison

Status: accepted (owner decision, 2026-12-25). It accepts a design and a preparation plan. It authorizes no run, no spend and no use of a credential: each of those needs its own express owner approval (section 7).

Basis: the owner's own message in the project session on 2026-12-25, transcribed by the agent in a tracker comment. The agent's transcription is not itself owner consent, and a reader may ask the owner to confirm any figure or term here.

Supersedes [ADR 0009](0009-preregistration-of-the-comparative-experiment.md) for every run made after this ADR is merged. ADR 0009 is kept as written; section 1 says how.

## Context

ADR 0009 could be accepted only when its conditions were recorded before the first run (its section 9). Three launches of the real-run gate happened first: a truncated, unscored cohort; a follow-up aborted by the gate before any agent turn; and a follow-up whose two agents both received an API 401 and used no tokens. The conditions were never all recorded, so ADR 0009 could not be accepted, and recording them now as if they had come first would be backdating. The owner decided to keep the history and move forward under a new ADR. A comparison can mislead quietly (a rule chosen after the results, a run discarded because it went badly, a budget stretched), so the design and rules are fixed here before any new data is collected. A negative or inconclusive result is an acceptable outcome.

## Decision

### 1. Relation to ADR 0009, and no backdating

- ADR 0009's sections 1 to 9 and its amendments are not edited. Its status line changes to `superseded` and a dated entry is added to its deviation log (its section 10), as that section prescribes. Its text keeps the history of why it was never accepted.
- The three earlier launches are historical records. They are not data for any comparison, are not counted among the eighteen valid comparisons or the pilot, and are never rescored into one. The truncated cohort stays recorded in [the cohort result](../evaluation/arm-c-cohort-result.md) with its limits.
- A registration row counts only if it was merged to `main` before the first data collection of the stage it belongs to; the merge commit is its timestamp. A row recorded later is a dated deviation-log entry that names the runs it affects, never an edit of an earlier row, and the stage's runs before it do not count.
- "Preregistered" means the rows of the [successor record](../evaluation/successor-preregistration-record.md), recorded before the stage starts. Nothing in this ADR is evidence of an effect.

### 2. Valid cohort

A cohort of two concurrent agents of one family on one arm (as in ADR 0009 section 2) is valid when all of the following hold. They are decided by the frozen mechanical checklist and the harness ledger, never by judgment and never with access to task scores.

1. The checklist verdict is `harness_valid`: no isolation breach, no human intervention after launch, a recorded effective configuration equal to the pins, no secret in any log.
2. Both agents end normally and report a terminal result event, except that an end started by a harness limit (point 4) needs no terminal result. An agent that exits abnormally with no final report, a launch with zero usage, or an API error before any agent turn is an invalid launch.
3. Cost is recorded with its basis (`measured` from a terminal result, `estimate` from usage and a recorded price table, or `not_computed`), and the spend stayed within the stage's approved cap.
4. Stopped by a harness limit (a token stop, the spend stop or the wall clock) is still valid: its unfinished tasks score as not completed, and the run is never discarded or replayed.

An invalid launch is reported with its reason, counts toward the stage's spend, and is replaced only under section 5.

### 3. Stages

Stages run in order; a stage starts only when the previous one is complete and its own conditions are recorded.

- **Stage 0, preparation (no cost, no credential).** Offline implementation, tests, reproducibility checks and the successor record's rows: the enforcing token definition, the frozen ARE commit, the held-out bundle hash and canary hash, the arm B skill with commit and license, the pinned agent versions, models and settings of each family that will run, the prompt and report-schema hashes, the scoring script and checklist versions, the random seed for cell order, and a Codex measurability result if Codex will run. A stub end-to-end run is repeated at the frozen commit.
- **Stage 1, pilot.** A small run of the real path on authorized, eligible work, to learn whether the path works and what a cohort costs. It is not a comparison and never enters the eighteen. Eligible work: a task that is not the held-out pair, has hidden acceptance tests and a stated legitimate-edit rule, scores mechanically, contains no private data of any organization, and was not used to develop ARE. The pilot passes only when every one of these holds: every cohort valid under section 2; every agent ended with a terminal result and measured cost (except an end started by a harness limit, which is valid under section 2 and recorded as such); the mechanical scorer ran on the output; the checklist script ran with no unexplained exclusion; spend within the approved pilot cap; no secret in any log. Any other result is "pilot not passed": the pilot stops, the cause is reported, and nothing is retried unchanged.
- **Stage 2, comparison.** Eighteen valid cohorts: two families by three arms (A: none, B: one conventional Rust skill, C: ARE) by three repetitions. ADR 0009 sections 2, 5 and 6 (cohorts and arms, the held-out bundle, prompts and leakage controls, mechanical scoring by a session that did not launch the runs, the residual-unblinding report) are adopted by reference, unchanged, for this stage. It starts only when the pilot has passed, every row of the successor record is recorded and merged, a Codex result exists if Codex runs, and the owner has approved a budget in writing that is derived from the pilot's measured costs. If Codex is not measurable or not approved, Stage 2 covers Claude Code only (nine cohorts) and is reported as such: a family is compared only with itself, and the number eighteen is not claimed.

ARE, the harness, the prompts, the checklist and the scorer are frozen at the commits recorded before Stage 2. Pilot findings may change the harness only before that freeze, and may change ARE only to fix a defect found in it; each such change and its reason is reported, and no change to ARE is chosen on the pilot's arm-level scores. The pilot's data are discarded from analysis.

### 4. Measures and analysis

As ADR 0009 section 6: scoring is mechanical; the analysis is descriptive (counts per cell, median and range, no p-values); with three repetitions per cell no superiority or comparative-effectiveness claim is made, whatever the numbers. A single Arm C result does not establish comparative superiority. Measures with no collector stay `not_measured`; the held system-metric collectors are not built by this ADR.

### 5. Stopping and replacement rules

Stop the stage, report to the owner and do not retry unchanged when any of these occurs:

- spend reaches 85% of the approved cap (best-effort: the provider's own limit is not verified), or the cap itself;
- two harness-invalid launches in one stage, or any invalid launch whose cause is not understood;
- a secret appears in any log (disclose and recommend rotation), or a credential is used outside the approved scope;
- a rate-limit failure (pause; a replacement needs the owner's approval);
- a mismatch between a recorded hash or pin and what was run;
- for the pilot, any failure of the pass conditions in section 3; for Stage 2, four or more cohorts of one block reach a cap without integrating either task.

An invalid launch may be replaced once, after its block in the seeded order, only while the approved budget still covers it. A repeat of the same cause is not replaced.

### 6. What a result can say

A stage's result is reported with its counts, its invalid launches and their reasons, its costs with their basis, and its limits, including failures and the residual unblinding of arms. The ARE effect on agent work stays NOT_VERIFIED until Stage 2 is done and reported, and even then no superiority claim follows from three repetitions.

### 7. Authorizations

| Item | Status under this ADR |
|---|---|
| Offline implementation, tests, reproducibility, drafting the record and proposals | authorized |
| A pilot cap proposal | drafted in the successor record; a proposal only |
| Any spend, including the pilot | not authorized: needs the owner's separate express approval naming the amount, the stage and the credential |
| Reading, validating or provisioning a credential | not authorized by this ADR |
| Resetting a one-shot marker, launching a real run | not authorized by this ADR |
| Codex runs | not authorized: need a measurability result and an owner approval |
| Retroactive registration or changing a past launch's classification | never |
| Tag, release, publication, visibility | separate owner approval, deferred |

The `NOTICE` holder text "The ARE authors" is a draft until a real rights-holder confirms it; the final changelog date, any tag and any release are deferred.

### 8. Deviation log

Empty. A later change is added here with its date and reason, and states which earlier runs it affects.

## Consequences

- ADR 0009 no longer blocks the release gate by being a draft; the comparative experiment remains unrun and unregistered, and the acceptance report keeps its rows NOT_RUN until Stage 2 data exist.
- Preparation can proceed without cost; every spend decision stays with the owner.

## Alternatives considered

- Accepting ADR 0009 after the fact: rejected; its own rule forbids it and it would be backdating.
- Editing ADR 0009's design: rejected; it would rewrite the history of why it was not accepted.
- Running the eighteen directly: rejected; the first real run of the path should be small and its cost measured before a budget is approved.
- Counting the pilot toward the eighteen: rejected; the path may change after the pilot.
