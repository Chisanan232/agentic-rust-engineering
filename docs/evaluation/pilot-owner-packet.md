# Pilot owner packet (Stage 1 decisions, one proposal)

Status: a proposal for the owner to approve, change or refuse. It records no value, freezes nothing
and authorizes nothing: no spend, no credential read, no run (ADR 0011 section 7). A row of the
[successor record](successor-preregistration-record.md) becomes `RECORDED` only when the owner's
decision is merged there. Dated 2026-12-26.

Everything the pilot needs from the owner is in the table below; each recommendation states its
basis, and says so where the basis is an extrapolation. There is no measured cost for any real
cohort, so every cost figure is a bound, not an estimate.

## Decisions requested

| # | Decision | Recommended value | Basis |
|---|---|---|---|
| 1 | Billing source for the pilot | The owner's subscription login, started with `--claudeai` and verified by [owner-login-procedure.md](owner-login-procedure.md); paid extra usage off | A subscription has no per-call USD, so a USD stop cannot be enforced; the stops below are tokens and wall time. The first cohort ran under API billing with `owner_waiver` and its cost was never measured |
| 2 | Enforcing token definition | The stop is the **primary count** (fresh input + cache creation + output) summed over the cohort, each message id counted once. Cache reads are recorded and reported, with a **backstop** that is a safety net, not the stop condition | In the first cohort cache reads were 359,141 of 395,341 inclusive tokens (90.8%) over 28 calls: they grow with calls times prefix length, not with new work, and a count that includes them stopped a normal two-agent session at 37.6 s |
| 3 | Per-cohort limits | Primary count cap 400,000, stop at 340,000 (85%). Backstop (inclusive) cap 6,000,000, stop at 5,100,000. Wall clock 45 minutes. No paid overage. At most three cohorts, one per arm, no retry of a stopped cohort | First cohort: 1,293 primary tokens and 12,827 cache-read tokens per call. These limits correspond to roughly 260 calls at the primary rate and 400 at the cache-read rate. That call count is **not measured**: it is a guess that a real task takes a few hundred calls, so the pilot may end "not passed" at a limit, which is an allowed outcome (ADR 0011 section 3) |
| 4 | Spend cap | Keep the owner's figures from the successor record: USD 3.00 total, stop at 2.55, 1.00 per cohort with stop at 0.85, **applied only if the owner approves API billing instead of decision 1**. Under a subscription the USD cap is not enforceable and is replaced by the token and weekly-usage rows | The USD figures have no measured basis. If 1.00 per cohort is too small the pilot reports "not passed" with the measured cost and the cap is not raised during the pilot |
| 5 | Subscription usage record | Capture the weekly usage percentage immediately before and after each cohort in a quiet window away from the weekly reset; report its rounding and that other use of the subscription cannot be separated out | Already the rule for the single cohort in the earlier record; the harness does not capture it, so it is an owner-run step |
| 6 | Pilot arms | A: no skill. B: one conventional public Rust skill (decision 7). C: ARE at a frozen commit. One Claude Code cohort of two agents each; no Codex | One look at each path, not a comparison. Codex has no measurability result and the launcher refuses mid-run Codex caps |
| 7 | Arm B skill | `leonardomso/rust-skills`, MIT, default branch `master`, commit `0e94a9e517cb2539bfd30694f5d785f610c27374` as seen on 2026-12-26 | Observed through the public GitHub metadata API only (license, push date 2026-11-26, not archived, 895 stars); no file was fetched. Installed as the skill directory only: its `CLAUDE.md` and `AGENTS.md` must not be loaded, so the arm is a skill and not extra host instructions. License text and the commit to be re-read at freeze |
| 8 | Pilot task | A new, small Rust task written for this pilot: a library crate with a failing behaviour, a visible test, hidden acceptance tests, and a stated legitimate-edit rule (the visible and hidden tests must not be edited or weakened). Agent builds it offline; its text and hidden tests stay outside the repository and only hashes are recorded | ADR 0011 section 3 eligibility: not the held-out pair, hidden tests, mechanical scoring, no private data, not used to develop ARE (it is written after this packet and no pattern is derived from it). The owner approves the description and the eligibility check, not the hidden tests |
| 9 | Pinned agent settings | The Claude Code version and hash, model id and effort that the evaluation home reports at freeze, no MCP servers, permission mode per the real-run template. The agent records them, the owner confirms them | Values cannot be known before the login exists; recorded at freeze, not guessed |
| 10 | Credential | The evaluation-home login in decision 1, created by the owner interactively; no agent reads, validates or provisions it | The last launch received an API 401 and is `harness_invalid` |

## What each approval unlocks

Approving 1 to 10 in writing lets the agent do the Stage 0 rows without any cost: build the pilot
task and its hidden tests, freeze the ARE commit, record the pinned settings and hashes, and repeat
the stub end-to-end run at the frozen commit. The pilot itself starts only after the owner also
approves, separately and in writing, the amount (or the token budget), Stage 1 and the credential,
as ADR 0011 section 7 requires. This packet does not request a launch.

## Reply format

Reply with one line per decision: `1 approve`, `3 change: <value>`, `7 refuse`. Anything not
answered stays `OPEN` and blocks only the rows that need it.

## What this packet does not say

- Nothing here measures whether ARE improves agent work; that claim stays `NOT_RUN`.
- The call-count and cost figures in decision 3 are extrapolations from one truncated cohort of
  two agents that produced no final report; they are not a cost estimate.
- Decision 7 is an observation of a public repository on one date, not a review of the skill's quality.
