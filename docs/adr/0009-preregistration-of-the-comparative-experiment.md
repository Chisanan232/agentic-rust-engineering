# ADR 0009: Pre-registration of the real-agent comparative experiment

Status: superseded by [ADR 0011](0011-forward-only-successor-to-adr-0009.md) for every run made after ADR 0011 is merged. This ADR was never accepted, because its section 9 conditions were not all recorded before the first run; it is kept unchanged below as the history of why, and nothing below is evidence of an effect. See the deviation log (section 10).

Amends ADR 0006 for team cohorts once a team grading mode exists (section 8); until then ADR 0006 is unchanged.

## Context

ARE makes no claim that it improves agent work (ADR 0006). The project owner authorized a first comparison on real agents with fixed limits (authorization recorded by the owner in the owner's private project tracker on 2026-12-03; the tracker is not public, so this is a statement by the owner, not a link). A comparison can mislead in many quiet ways: a skill tuned on the cases it is later scored on, a baseline that still has a skill installed, a budget stretched after the first results, a run discarded because it went badly, a rule chosen after seeing which choice helps. This ADR fixes the design and the rules before any run, so the result cannot be shaped afterwards. A negative or inconclusive result is an acceptable outcome.

## Decision

### 1. Question and hypotheses

Question: on a small autonomous parallel Rust engineering task, does an agent team that has ARE behave differently from the same team without a skill and from the same team with an existing conventional Rust skill?

Directional hypotheses, stated so that they can fail: with ARE, more tasks are finished with a correct, verified result; fewer false PASS claims; less reuse of another agent's stale result; no more build CPU time. A hypothesis is reported per agent family as a direction with counts (for example "2 of 3 cohorts"), and as "not supported" when the direction is absent or mixed. With three repetitions per cell no comparative or superiority claim is supported, whatever the numbers; results are described, never tested.

### 2. Arms, families and cohorts

- Arm A has no ARE and no Rust skill. Arm B has one existing conventional Rust skill, pinned to a commit and a license that allows use. Arm C has the ARE entrypoint at a frozen commit.
- The agent families are Claude Code and Codex. A family is compared only with itself; Claude against Codex is never a result.
- A run is a cohort of two concurrent agents of one family on one arm. They work in separate clones of one fresh repository with one shared bare origin, each with its own Cargo target directory and Cargo home, and finish by integrating into the origin. The integrated head at the moment the run ends is the result; later pushes are ignored. Aggregate tokens, tool calls, time and resources of both agents are reported for the cohort.
- Because targets are isolated, this experiment does not exercise shared-target coordination, which is part of what ARE teaches. A result here is no evidence for or against that part.
- Cohorts run one at a time, started through the resource-admission queue of the host, with the machine load recorded and the Cargo cache state identical (cold) at the start of every run. Other work on the host adds noise to time measures and is reported.

### 3. Authorized limits

Three repetitions per arm per agent family (eighteen valid runs); a six-run pilot first; at most 50,000 tokens per run and 900,000 in total where measurable; at most 60 minutes per run; existing subscriptions only, no paid service. The 50,000 is the aggregate of both agents of the cohort, not per agent. Because enforcement works one model call at a time, a run is stopped when 85% of the cap (42,500) is reached and any overshoot is recorded; readers should not assume 50,000 tokens were available. A run stopped at a limit is a valid run whose unfinished tasks score as not completed; it is never discarded or replayed. Any larger sample needs documented evidence, a proposed size and a budget, brought to the owner before it starts.

### 4. Token count

Each model call reports input tokens, cache-creation tokens, cache-read tokens and output tokens. The harness records every component for every call. The owner records exactly one enforcing definition (which components count toward the cap, the stop threshold and the 900,000 total) before the first run, after seeing a worked example of what each definition means for a two-agent cohort. That definition is never revised after any run. Other definitions are reported alongside, for information only, and never decide a stop. Tokens of invalid runs count toward the total.

### 5. Held-out task, prompts and leakage controls

- One new held-out task pair is used by all cohorts: a workspace of the same shape as the development workspace, with renamed crates and functions and different constants, two precisely specified tasks, hidden acceptance tests and guard tests, and a stated rule for which test edits are legitimate. The bundle author made no change to ARE from the start of bundle drafting, and ARE is frozen (no edits to the skill, its references or its scripts) for the whole experiment.
- The bundle is kept outside this repository. This repository records its SHA-256, a canary string, and the frozen ARE commit hash before the first run. The bundle is published after all scores are sealed.
- The task text, the final-report schema, the loading mechanism and the caps are identical across arms except for the skill itself; the prompt and the schema are hashed and the hashes recorded. A cohort's false PASS is counted for each agent's final claim about each task against the oracle state, and reported per cohort.
- The existing workspace cases were used to develop ARE; they are not the graded task. They are the answer key for scoring decision questions only.
- Agents run as the owner's user and can read the disk, so isolation relies on detection by a frozen mechanical checklist: the canary string appears nowhere in a transcript or a produced file (the canary in this repository's own oracle files is whitelisted by exact path), no file access outside the run directory other than the toolchain, an environment allowlist, a separate home per arm that holds credentials only in the way the host's login stores them and never in a produced file, and the effective configuration reported by each agent at start (model, tools, skills, no MCP servers, no instruction files). Credentials are never copied into logs; a secret in any log stops the experiment (section 7).
- A run is harness-invalid only when the checklist script says so. Besides the isolation checks above, the checklist covers, from the harness ledger and process exit status only: any recorded human intervention, an agent process that exits abnormally (a non-zero exit with no final report), and a network failure signal. An agent that ends normally with a wrong or failed result is a valid run. A stop started by the harness (85% of the cap, 60 minutes) or by the owner is not an intervention. The script runs without access to task scores, and the verdict is published with every invalid run, its arm and its reason. No judgment-based exclusion exists.

### 6. Scoring and analysis

- Scoring is mechanical: hidden tests applied in a fresh directory with a fresh target; the oracle's minimal verification rerun; the diff checked against the legitimate-edit rule; false PASS from the claimed state in the final report against the oracle; stale-evidence reuse from the recorded commit at each use against the push history (in arms with no receipts this is derived from commit identity only, by a script frozen before the first run); unnecessary changes against the allowed file set. No language model scores anything, so scoring uses no tokens.
- A session that did not launch the runs, and that only runs the frozen scripts, scores them on cohort heads under random identifiers. The launcher records the arm mapping, commits its hash before scoring starts, and does not read or publish outcomes until all scores are sealed. Arms remain partly identifiable from the transcript and the commits (an ARE file, a skill invocation); this residual unblinding is reported.
- Measures with no collector on this host (cache hit rate, disk write volume, lock contention, build CPU) stay `not_measured`; no cargo shim is built, so lock contention is not reported as measured. The build-CPU hypothesis cannot be addressed by a single cohort: one run of one arm supports no comparative claim about build CPU. Root cause and decision rationale need a reviewer and stay `not_measured` unless a reviewer budget is authorized.
- Human intervention is any message, approval, restart or repair given to an agent after launch. It makes the run invalid and is counted. A rate-limit failure ends the run, is recorded as invalid and follows the stop rule in section 7; the pause time is not deducted from the 60 minutes.
- The analysis is descriptive: counts per cell, median and range. No p-values, no claim of superiority. Tool-call counts are not comparable between families.

### 7. Order, pilot, replacement and stop rules

- The pilot is repetition block 1, one run per cell (two families by three arms). A pilot run counts toward the eighteen only if the task, prompts, arms, caps, the enforcing token definition and the harness were already final and are unchanged for the rest of the experiment. A change to any of them after the first run makes earlier runs non-counting, and running them again needs a new owner decision on budget.
- The order of the six cells inside each block is fixed by a random seed committed before the pilot. An incomplete block is reported as incomplete.
- A harness-invalid run may be replaced once, appended after its block in the seeded order of its cell, and only when the remaining total is at least 50,000 tokens at launch and, for a rate-limit failure, the owner approves. Stopping at 85% leaves about 135,000 tokens of slack over eighteen runs, about three replacements; beyond that the owner decides.
- Codex usage must be shown measurable under the enforcing definition by a probe before the pilot. If it is not, Codex runs happen only if the owner approves a different cap such as time only, the unmeasured metrics are reported as unsupported (never zero), and the unmeasured run counts toward the total at its stopped estimate.
- Stop and report to the owner: four or more of the six pilot cohorts hit a cap without integrating either task; fewer tokens remain than a run needs; two contaminated runs; a secret appears in any log (disclose and recommend rotation); a rate-limit failure (pause; replacement needs the owner's approval).

### 8. Relation to ADR 0006 and the runner

ADR 0006's single-claim oracle does not grade a team cohort. The runner has a team grading mode: `are_eval.py grade-team` grades one cohort from a team transcript, run ledger and scorer record bound by SHA-256, and prints an eval-result v2 whose evidence class is the transcript's own. A real_agent_run cohort needs a manifest naming the transcript hash; the transcript names each agent's raw-stream hash and the ledger hash, so the manifest reaches both. A cohort the ledger checklist excluded is INVALID and carries no scores. A run stopped at a cap is graded (section 3). Until the first authorized run, every cohort in this repository is a simulated stub and claims no ADR 0006 effectiveness result. ADR 0006 and ADR 0007 carry amendment lines for this mode.

### 9. Conditions for acceptance

Recorded, and merged as accepted, before the first run: the enforcing token definition; the arm B skill, its commit and license; the frozen ARE commit; the held-out bundle SHA-256 and canary; the random seed; the pinned agent versions, models and settings of both families; the prompt text and report schema hashes; the scoring script version; the frozen mechanical checklist; the Codex measurability probe result.

Amendment note (2026-12-09). The owner amended the billing source of the single Arm C cohort from the subscription login to Anthropic API credits, with an API spend cap of USD 5.00 and a derived USD 4.25 stop, the token limits unchanged. Sections 1 to 9 above are not edited. The amendment is recorded in the pre-registration record (the `option_b` row) and its mechanics in the harness documentation (API billing mode); it adds no acceptance condition beyond the items above, and the section 4 token count is unchanged.

Amendment note (2026-12-09, waiver). The owner waived confirmation of the Console credit balance, the workspace spend limit and auto-reload and accepted the billing uncertainty; the USD 5.00 target and USD 4.25 stop remain as best-effort controls, not a provider-enforced cap. The record states this as a waiver, never as an attestation. Sections 1 to 9 above are not edited.

Amendment 2 to section 9 (2026-12-09, append-only; the conditions above are preserved as written). The owner authorized exactly one cohort: Claude Code, Arm C, two agents, billed to Anthropic API credits. Section 9 as written also demands items that cohort cannot use and that the amended authorization does not allow (an Arm B skill, Codex pins and probe, a cell-order seed). For this cohort the conditions of section 9 are replaced by the set below, which covers the pins section 9 names that this cohort uses (the gated path in `evaluation/harness/real_run.py` additionally reads host fields such as the toolchain path and roots and the pinned-settings CLI path and allowed tools; they are set in the authorization file and checked by preflight); the original list stays in force for any later cohort, which this ADR does not authorize.

Enforcing limits for this cohort (these state which count is enforced, and replace the single count of sections 3 and 4 for this cohort alone; the earlier note's word "unchanged" means unchanged by the billing change): the `option_b` profile, two limits over both agents with each token counted once, and either one stops the run. Primary: uncached input + cache creation + output, cap 100,000, stop 85,000. Backstop: all four components, cap 450,000, stop 380,000. Wall cap 3,600 s. Billing is `api`: an API spend cap of USD 5.00 and a derived stop of USD 4.25, which acts only after an agent's terminal result and is not a live stop; the owner-attested Console workspace spend limit is the real spend bound. Section 3's "existing subscriptions only" is superseded for this cohort by "existing API credits only, no auto-purchase, no subscription fallback". Section 7's pilot, blocks and replacement rules do not apply to a single cohort. The 900,000-token total is not used.

| Section 9 item | Status for the single Arm C cohort |
|---|---|
| Enforcing token definition | REQUIRED: the `option_b` limits and the USD cap and stop above, as constants in the code at the frozen commit |
| Frozen ARE commit | REQUIRED: the full SHA; the launch checkout must equal it with clean tracked files |
| Held-out bundle SHA-256 and canary | REQUIRED: the bundle tree hash, the workspace tree hash and the SHA-256 of the canary; the canary itself stays private |
| Pinned agent version, model and settings, Claude Code only | REQUIRED: CLI SHA-256 and version, full model id, effort, tools, skills, plugins, agents, slash commands, permission mode and `api_key_source` |
| Prompt text and report schema hashes | REQUIRED: recorded as hashes; the prompt text itself contains held-out task text and stays private until scores are sealed |
| Scoring script version | REQUIRED: `scorer-1`, its files and combined hash |
| Frozen mechanical checklist | REQUIRED: `checklist-2` and its SHA-256 |
| Task family and case | REQUIRED: both named at the freeze |
| Random seed (cell order) | NOT_APPLICABLE: a single cohort has no cell order; the private bundle seed is never recorded |
| Arm B skill, commit and license | NOT_AUTHORIZED |
| Codex versions, models and settings | NOT_AUTHORIZED |
| Codex measurability probe result | NOT_AUTHORIZED |

The procedure, the commands and the open blockers are in [the pin freeze checklist](../evaluation/pin-freeze-checklist.md).

Amendment 3 to sections 3, 4 and 9 (2026-12-10, append-only; amendment 2 and the conditions above are preserved as written). Recorded before the execution it describes. The first Arm C cohort ran under the `option_b` limits and was inconclusive: the inclusive count, which includes cache reads, was 90.8% cache reads and reached its stop (380,000) after 37.6 s, so both agents were ended before any result event, task completion was not verified and cost was not measured. The first cohort's record is not edited and its interpretation stands. The owner authorized exactly one additional cohort (Claude Code, Arm C, two agents, API billing, no subscription fallback, no calibration, no Codex run, no third cohort) under the `option_c` limits: the primary limit is unchanged (fresh input + cache creation + output, cap 100,000, stop 85,000, cache reads excluded); the inclusive limit counts all four components with cap 2,000,000 and stop 1,800,000; the USD target is 5.00 with a best-effort stop at 4.25; the wall clock is 3,600 s; the run ends on the first of the four stops. The earlier Console-attestation waiver is preserved: the Console limit, balance and auto-reload remain "not verified" and are never recorded as attested. Cost figures are labelled `measured` (an agent's terminal result `total_cost_usd`) or `estimate` (stream usage times an owner-supplied price table, whose source and date are recorded; with no table the figure is `not_computed`), an estimate is never presented as measured, and the tokens and estimated cost observed between the stop decision and the agents ending are recorded apart from the totals to the decision. The profile is accepted only together with a reference to the consumed first-cohort authorization, uses its own one-shot marker, and leaves the consumed markers untouched. Nothing in this amendment claims comparative superiority. A single Arm C result does not establish comparative superiority. The status of this ADR is not changed by this amendment. Mechanics: [harness documentation](../evaluation/harness.md); record: [pre-registration record](../evaluation/preregistration-record.md).

### 10. Deviation log

2026-12-25. The owner decided to keep this ADR's text and history and to move forward under [ADR 0011](0011-forward-only-successor-to-adr-0009.md): this ADR's status line changed from its original not-yet-accepted state to superseded. Sections 1 to 9 and every amendment are unchanged. The three earlier launches (a truncated unscored cohort, a follow-up aborted before any agent turn, and a follow-up that ended with an API 401 and no usage) are not data for any later comparison, and nothing is registered retroactively. Affects: no run; it changes which ADR governs runs made after ADR 0011 is merged.

## Consequences

- The harness is built before the pilot and tested end to end against stub agents that use no tokens.
- Results are published with raw safe artifacts, this pre-registration and the limits, including failures.

## Alternatives considered

- Running first and choosing the token definition afterwards: rejected; it would let the result choose the rule.
- Comparing the two agent families: rejected; the models and tools differ in too many ways.
- A third integrator agent per cohort: rejected under the conservative token cap.
- A reviewer agent for scoring: rejected for this experiment; it needs its own budget and would add judgment.
