# Successor pre-registration record

Status: rows open; nothing is recorded as frozen and nothing is authorized to run. This record belongs to [ADR 0011](../adr/0011-forward-only-successor-to-adr-0009.md), which supersedes ADR 0009 going forward. The earlier [pre-registration record](preregistration-record.md) is kept unchanged as the history of the first launches; none of its rows or launches counts toward the stages below.

Rules (ADR 0011 section 1): a row counts for a stage only if it was merged to `main` before the stage's first data collection, and its merge commit is its timestamp. A value is recorded once and never edited; a later change is a dated entry in the deviation log of ADR 0011 that names the runs it affects. Nothing is backdated.

Status words: `OPEN` (not yet recorded), `RECORDED` (recorded with its evidence, merged before the stage), `NOT_RUN` (a check that has not been performed), `NOT_AUTHORIZED`. `OPEN` and `NOT_RUN` are not results.

## Stage 0 rows (no cost, no credential)

| Item | Needed by | Owner | Status | How it is recorded |
|---|---|---|---|---|
| Enforcing token definition and spend stop | Stage 1 | owner | OPEN | Which components count toward each limit, the stop threshold, the USD stop, the wall clock; chosen after a worked example for a two-agent cohort; never revised after a run. The first and second launches' `option_b` and `option_c` profiles are history, not defaults. |
| Pilot task and its oracle | Stage 1 | agent proposes, owner approves | OPEN | An eligible task (ADR 0011 section 3): not the held-out pair, hidden acceptance tests, legitimate-edit rule, mechanical scoring, no private data, not used to develop ARE. Recorded as hashes; the task text stays private until scores are sealed. |
| Pilot arms and cohort count | Stage 1 | owner | OPEN | See "Pilot cap proposal" below: one Claude Code cohort per arm at most. |
| Frozen ARE commit | Stage 1 (when the pilot runs arm C) and Stage 2 | agent | OPEN | Full 40-character SHA, recorded before the first cohort that uses it; the Stage 2 value may differ only through the pilot-defect rule of ADR 0011 section 3. |
| Held-out bundle SHA-256 and canary hash | Stage 2 | agent | OPEN | Bundle kept outside the repository; hashes recorded; the canary itself stays private. |
| Arm B skill, commit and license | Stage 1 (when the pilot runs arm B) and Stage 2 | owner approves | OPEN | An existing, conventional, public Rust agent skill with a permissive license, pinned to a commit. None is chosen or fetched here. |
| Pinned agent versions, models and settings per family | Stage 1 (Claude Code), Stage 2 (each family) | agent records, owner confirms | OPEN | CLI version and hash, model id, effort, tools, skills, plugins, no MCP servers, permission mode, billing source. |
| Prompt text and report-schema hashes | Stage 2 | agent | OPEN | Hashes only; text private until scores are sealed. |
| Scoring script version and checklist version | Stage 1 and Stage 2 | agent | OPEN | The frozen scorer files and the checklist file, with combined hashes; unchanged from the pilot to the comparison unless a dated deviation says otherwise. |
| Random seed for cell order | Stage 2 | agent | OPEN | Generated once, committed before the first Stage 2 cohort. |
| Codex measurability result | Stage 2 (Codex only) | owner approves any budget; agent runs | NOT_RUN | Without it Stage 2 covers Claude Code only (nine cohorts). |
| Stub end-to-end run at the frozen commit | Stage 1 and Stage 2 | agent | NOT_RUN at the frozen commit | The harness chain against stub agents, no tokens. |
| Credential readiness | Stage 1 | owner | NOT_AUTHORIZED | A valid credential must exist and be approved for use; this record and ADR 0011 authorize no read, validation or provisioning of any credential. |

## Pilot cap proposal (a proposal, not an approval)

Proposed for the owner to approve, change or refuse. Nothing here spends anything.

| Item | Proposal | Basis |
|---|---|---|
| Total pilot spend target | USD 3.00 | An owner figure for a small first look. There is no measured cost basis: the first cohort's cost was not measured and the other two launches used no tokens, so the figure bounds the risk and is not an estimate of cost. |
| Best-effort stop | USD 2.55 (85% of the target) | The 85% rule of ADR 0009 section 3, kept. The provider's own limit is not verified, so this is a harness stop, not a provider cap. |
| Cohorts | at most three, one per arm, Claude Code only | One look at each arm's path (no skill, a conventional skill, ARE), not a comparison. |
| Per-cohort sub-limit | USD 1.00 target, stop at USD 0.85 | If the first cohort's measured cost reaches the sub-limit the pilot stops and reports. |
| Token and wall limits | to be recorded under the enforcing definition above | They stay the owner's decision. |
| If the cap is too small | the pilot reports "not passed" with the measured costs | The cap is not raised during the pilot; a new proposal needs a new approval. |

To use it the owner must approve, in writing and separately: the amount, Stage 1, the pilot arms, and the credential to be used. Until then no credential is read and no run starts.

The code profile for the Stage 1 limits exists and is not in effect (`harness.md`, "Stage 1 pilot profile"); it records no row. The owner decisions for Stage 1 are collected, with recommended values and their basis, in [pilot-owner-packet.md](pilot-owner-packet.md); it is a proposal and records no row.

## Stage 2 budget

Not proposed here. It is derived from the pilot's measured costs and approved separately. The eighteen valid comparisons are not started until Stage 1 has passed and every Stage 0 row it needs is `RECORDED`.

## Deviation log

Empty.
