# Pilot owner packet (Stage 1 decisions, one proposal)

Status: a proposal for the owner to approve, change or refuse. It records no value, freezes nothing
and authorizes nothing: no spend, no credential read, no run (ADR 0011 section 7). A row of the
[successor record](successor-preregistration-record.md) becomes `RECORDED` only when the owner's
decision is merged there. Dated 2026-12-26.

Everything the pilot needs from the owner is in the table below; each recommendation states its
basis, and says so where the basis is an extrapolation. There is no measured cost for any real
cohort, so every cost figure is a bound, not an estimate.

## Decisions requested

Every value in the Decision column is a proposal, not a decision taken.

| # | Decision | Recommended value | Basis |
|---|---|---|---|
| 1 | Billing source for the pilot | The owner's subscription login, started with `--claudeai` and verified by [owner-login-procedure.md](owner-login-procedure.md); paid extra usage off | Assumption, not sourced in this repository: a subscription login reports no per-call USD, so a USD stop could not be enforced; the stops below are tokens and wall time. The first cohort ran under API billing with `owner_waiver` and its cost was never measured. **Consequence the owner must accept or reject:** ADR 0011 section 3 passes the pilot only if every agent that ended normally ended with a terminal result and a *measured cost* (an end started by a harness limit is exempt). If a subscription login yields no cost figure, that criterion would be reported `DEFERRED` (never PASS) and the pilot could not be called passed in full; whether it does is NOT_VERIFIED. The alternative is API billing, where cost is measurable (when an agent ends normally) and decision 4 applies |
| 2 | Enforcing token definition | The stop is the **primary count** (fresh input + cache creation + output) summed over the cohort, each message id counted once. Cache reads are recorded and reported, with a **backstop**, a second stop on the inclusive count that also ends the cohort and is reported separately | In the first cohort cache reads were 359,141 of 395,341 inclusive tokens (90.8%) over 28 calls: they grow with calls times prefix length, not with new work, and a count that includes them stopped that two-agent session at 37.6 s. **This rule is proposed after seeing that result**, so it is post-hoc (ADR 0011 section 1 warns against that); if the owner approves it, it would be recorded before any pilot data and never revised after a pilot run |
| 3 | Per-cohort limits | Primary count cap 400,000, stop at 340,000 (85%). Backstop (inclusive) cap 6,000,000, stop at 5,100,000. Wall clock 45 minutes. No paid overage. At most three cohorts, one per arm, no retry of a stopped cohort | These figures appear in no earlier source; they are proposed new values, not yet owner choices. Against the `option_b` profile the 28-call cohort ran under (primary cap 100,000, stop 85,000; inclusive backstop cap 450,000, stop 380,000) the new primary cap (400,000) and stop (340,000) are each 4 times the earlier cap (100,000) and stop (85,000), and the new backstop cap (6,000,000) is about 13 times the earlier 450,000. Basis: the first cohort averaged 1,293 primary tokens and 14,119 inclusive tokens per call (36,200 and 395,341 over 28 calls), so the stops correspond to roughly 260 calls at the primary rate and 361 at the inclusive rate. The number of calls a real task needs is **not measured**; if it is larger the pilot ends "not passed" at a limit, which ADR 0011 section 3 allows |
| 4 | Spend cap | Proposed: the USD figures of the successor record (its row is `OPEN`, so they are a proposal, not an owner choice): USD 3.00 total, stop at 2.55, 1.00 per cohort with stop at 0.85, **applied only if the owner approves API billing instead of decision 1**. Under a subscription the USD cap would not be enforceable (the unsourced assumption of decision 1) and would be replaced by the token and weekly-usage rows | The USD figures have no measured basis. If 1.00 per cohort is too small the pilot reports "not passed" with the measured cost and the cap is not raised during the pilot |
| 5 | Subscription usage record | Capture the weekly usage percentage immediately before and after each cohort in a quiet window away from the weekly reset; report its rounding and that other use of the subscription cannot be separated out | The quiet-window rule is step 8 of [owner-login-procedure.md](owner-login-procedure.md); the harness does not capture the percentage, so it is an owner-run step |
| 6 | Pilot arms | A: no skill. B: one conventional public Rust skill (decision 7). C: ARE at a frozen commit. One Claude Code cohort of two agents each; no Codex | One look at each path, not a comparison; ADR 0011 section 3 does not say which arms the pilot must cover, so covering all three (rather than ARE alone) is part of this recommendation. Codex has no measurability result and the launcher refuses mid-run Codex caps |
| 7 | Arm B skill | `leonardomso/rust-skills`, MIT, default branch `master`, commit `0e94a9e517cb2539bfd30694f5d785f610c27374` as seen on 2026-12-26 | Observed through the public GitHub API only, the repository metadata (license, push date 2026-11-26, not archived, 895 stars) and the head-commit endpoint (the SHA); no file was fetched. To be installed as the skill directory only: its `CLAUDE.md` and `AGENTS.md` must not be loaded, so the arm is a skill and not extra host instructions. License text and the commit to be re-read at freeze |
| 8 | Pilot task | A new, small Rust task written for this pilot: a library crate with a failing behaviour, a visible test, hidden acceptance tests, and a stated legitimate-edit rule (the visible and hidden tests must not be edited or weakened). Agent builds it offline; its text and hidden tests stay outside the repository and only hashes are recorded | ADR 0011 section 3 eligibility: not the held-out pair, hidden tests, mechanical scoring, no private data, not used to develop ARE (it is written after this packet and no pattern is derived from it). The owner approves the description and the eligibility check, not the hidden tests |
| 9 | Pinned agent settings | The Claude Code version and hash, model id and effort that the evaluation home reports at freeze, no MCP servers, permission mode per the real-run template. The agent records them, the owner confirms them | Values cannot be known before the login exists; recorded at freeze, not guessed |
| 10 | Credential | The evaluation-home login in decision 1, created by the owner interactively; no agent reads, validates or provisions it | The last launch received an API 401 and is `harness_invalid` |

## What each approval unlocks

Approving decisions 2 to 8 in writing lets the agent do the Stage 0 rows that need no login without any cost (decisions 1, 9 and 10 depend on the login and credential, are **not** Stage 0 approvals, and authorize no credential read, validation or provisioning): build the pilot
task and its hidden tests, freeze the ARE commit, record the prompt, scorer and checklist hashes, and repeat
the stub end-to-end run at the frozen commit. The pilot itself starts only after the owner also
approves, separately and in writing, the amount, Stage 1 and the credential (under a subscription there is no USD amount, so naming a token budget in its place is a deviation from the wording of ADR 0011 section 7 that the owner must accept),
as ADR 0011 section 7 requires. This packet does not request a launch.

## Code prerequisite (prepared, not in effect)

Approval alone does not make the pilot runnable. `real_run.py` fixes the real-run path to the
`claude_code` adapter, arm C, the four-component count with cap 50,000 and stop 42,500, a 3,600 s
wall cap and the subscription login; `option_b` is refused under a subscription (`harness.md`,
"What the code fixes"). Decisions 2, 3, 4 (`real_run.py` refuses any API spend cap other than its fixed USD 5.00) and 6 therefore need a reviewed code change that sets the
approved numbers and admits arms A and B, plus the matching update of the token-definition row.
That change is now prepared as the `pilot_stage1` profile (see `harness.md`, "Stage 1 pilot profile"), refused until a reviewed one-line change approves it; decision 4's USD cap is not part of it (no API billing). The successor-record rows stay `OPEN`.

## Reply format

Reply with one line per decision: `1 approve`, `3 change: <value>`, `7 refuse`. Anything not
answered stays `OPEN` and blocks only the rows that need it.

## What this packet does not say

- Nothing here measures whether ARE improves agent work; that claim stays `NOT_RUN`.
- The call-count and cost figures in decision 3 are extrapolations from one truncated cohort of
  two agents that produced no final report; they are not a cost estimate.
- Decision 7 is an observation of a public repository on one date, not a review of the skill's quality.
