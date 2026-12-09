# Arm C cohort result record

Status: **RECORDED. The run is `harness_valid` and recordable, but truncated: it ended after 28
model calls with no final reports, so it carries almost no information about engineering
effectiveness.** The one authorized cohort has run and is used up. No second cohort, pilot or
other run is authorized by this record.

A single Arm C result does not establish comparative superiority.

This record states what the run's own output files say. Where a number could not be measured it
says so, and no figure is filled in. Status words follow the repository convention: PASS, FAIL,
NOT_RUN, DEFERRED, NOT_VERIFIED and the others are never collapsed into one another. The
evidence class is `real_agent_run` for the transcript, and nothing here is hosted CI.

## What ran

| Item | Value |
|---|---|
| Arm | C (the agentic-rust-engineering plugin installed; both agents had the skill available) |
| Host family, CLI | Claude Code, version 2.1.328 |
| Model, effort | `claude-opus-5-5`, effort `low` |
| Cohort | id `ceb1cbd59d62`, two agents (labels `8bc62935` and `c91873d5`), case `heldout-bundle-v1`, task family `scoped-change-pair-v1` |
| Host | MacBook Pro M3 Max, arm64, 16 CPUs, 128 GB; the declared and observed host agree, no warnings |
| Start, end | 2026-12-09T17:38:09Z to 17:38:46Z, 37.561 s (wall cap 3600 s) |
| Billing | `api` (Anthropic API credits); spend control `owner_waiver` |
| Limits profile | `option_b`: primary and backstop (below) |
| Agent tools | Bash, Edit, Read, Skill, StructuredOutput; no MCP servers; no instruction files (launcher scan against the pinned list) |

Hashes that identify the run (SHA-256):

| Artifact | Hash |
|---|---|
| Authorization file | `63370040a1c9ebd914b26928fdad0f7948eed57489e4e240cbf9021a57ac1566` |
| Pinned limits and definition (`pins_sha256`) | `86856d6cc1dbadceec7d9ff1e58659af2f6a5ec56346307fcb08035e9621df05` |
| Mechanical checklist, frozen and executed (identical) | `76ce78b5ac83e19c53b2f03f17a0d230c4111b8e34ae550169268cbb1d4cc8bb` |
| Run ledger | `7f95484d3306117f37cc26e390b0481eed732c5b3dd190d8879a510720f04cb6` |
| Event stream, agent `8bc62935` | `099b62f9d0007ff6a6f8766613ba03fc6ae2890ab72d66f331c1add1558b7208` |
| Event stream, agent `c91873d5` | `c4e771ba50aa7b0c3c8ba9b430663ce5d814b9a78be093dd932f99ab40dfd153` |

The bundle, seed, canary and oracle stay with the owner outside this repository. Their contents
and the bundle's hashes are not restated here. The launcher rehashed the bundle and workspace at
launch (`rehashed_at_launch`).

### Limits profile

| Limit | Components counted | Cap | Stop | Count at the stop decision | Share of stop |
|---|---|---|---|---|---|
| Primary | fresh input + cache creation + output | 100,000 | 85,000 | 36,200 | 42.6% |
| Backstop (inclusive) | the primary three + cache reads | 450,000 | 380,000 | 395,341 | 104.0% (overshoot 15,341) |

The USD stop was 4.25 against a cap of 5.00 (a derived 85%, not a separately approved number).
It acts only on an agent's terminal result event, so it could not act in this run (see "Cost").

## Outcome

| Question | Status | Basis |
|---|---|---|
| Harness validity (checklist-2) | PASS: `harness_valid`, no reasons | recorded in the ledger; no configuration violations, no initialisation mismatch |
| Key exposure | PASS: 0 hits in 2,428 scanned files, none unreadable, none skipped; `tainted` false; `recordable` true | exact-key comparison |
| Run completed as designed | FAIL for the experiment's purpose: both agents were ended by the harness (exit -9) with no final report | ledger `agent_exit` events, `final_report_seen` false |
| Task completion | NOT_VERIFIED: no agent claimed completion, and the hidden tests were not run | see "Scoring" |
| API cost | NOT_VERIFIED: not measured | see "Cost" |
| Spend controls | WAIVED by the owner, not verified | Console balance, workspace spend limit and auto-reload not confirmed |
| Effectiveness of ARE | NOT_VERIFIED: nothing can be concluded | single arm, truncated run |

## Tokens

All counts come from the agents' own event streams, counted once per assistant message id.

| Component | Agent `8bc62935` | Agent `c91873d5` | Total |
|---|---|---|---|
| Usage calls | 15 | 13 | 28 |
| Fresh input | 30 | 26 | 56 |
| Cache creation | 16,386 | 19,244 | 35,630 |
| Cache read | 188,688 | 170,453 | 359,141 |
| Output | 285 | 229 | 514 |
| Primary count (input + creation + output) | 16,701 | 19,499 | 36,200 |
| Inclusive count (all four) | 205,389 | 189,952 | 395,341 |

Other cuts of the same totals (the run's informational totals): all four components 395,341;
without cache reads 36,200; fresh input and output only 570. Cache reads are 90.8% of the
inclusive count.

Neither agent's terminal result arrived, so the transcript records every token component as
`not_measured`; the numbers above are the stream-based ones from the run result, which the
harness names as authoritative.

## Why the run stopped

The inclusive backstop (cap 450,000, stop 380,000) was reached at 37 s. Of its 395,341 tokens,
359,141 (90.8%) were cache reads: each call re-reads the conversation prefix from the cache, so a
count that includes cache reads grows with the number of calls times the prefix length, not with
new work. The primary limit, which does not count cache reads, stood at 36,200 of its 85,000 stop
(42.6%) and was not the reason for the stop. The recorded `stop_reason` of `token_threshold` is
therefore the backstop alone (`stopped_by_limits` is `["backstop"]`).

The backstop overshot its stop by 15,341 tokens (the cap itself, 450,000, was not exceeded).
The overshoot is probably understated: an `output_tokens` figure inside a stream message can be
partial, and calls in flight when the agents were ended are never seen.

Observation about the definition: the inclusive token definition (cache reads counted) made the
Option B backstop reachable in under a minute by a normal two-agent session that works in a
shared repository with a long prefix.

## Cost

The API cost is **not measured**. A Claude agent sends a terminal result event, with its own
`total_cost_usd`, only when it ends normally. Both agents were ended by SIGKILL, so no cost event
exists for either; the run result records `api_cost_usd` as `not_measured` for the cohort and for
each agent, with `api_cost_complete` false and no cost-cap verdict (`api_cost_cap_exceeded` is
null). The stream-based tokens have also not been reconciled with the provider's billing. The
credit balance before and after was not captured (the harness cannot see it, and the owner
waived the confirmation).

No USD figure is stated as a result. For orientation only, the following is an order-of-magnitude
bound, and every price in it is an **assumption**: the harness holds no price table and this
record has not checked the model's published prices. Assume cache writes cost 1.25 times the
input price, cache reads 0.1 times, and output 5 times, with the input price at USD 5 per
million tokens, or alternatively at USD 15 per million tokens (with output 5 times). If the
cache writes were billed at the 1-hour rate of 2 times instead of 1.25 times, the two figures
would rise to roughly USD 0.5 and USD 1.6, still under USD 5. On those
assumptions the stream tokens above would come to roughly USD 0.4 and USD 1.2 respectively. That
puts the spend below the USD 5 target under both assumptions, if the stream counts are right. It is a bound under assumptions, not a measurement; the real spend
is whatever the provider billed, which the owner can read from the Console.

## What the agents did

Facts below are from the two event streams, the ledger and the files the harness collected. The
agents' workspace clones and the cohort's origin repository were not found under the owner-held
cohort directory (the run root was empty when this record was written), so the produced code could not be
re-read from a repository; only five collected files remain.

- Tool calls: 19 for `8bc62935` and 16 for `c91873d5` (35 in all) against 28 model calls with
  usage.
- The observations below about skill use, coordination and test output come from the event
  streams, which are owner-held and not part of the collected output; they were read by the
  record's author and are not independently re-verified. Tool counts and ledger events are
  verified against the collected files.
- Skill use: neither stream contains a call to the `Skill` tool, so the ARE skill, although
  installed and listed, was not invoked in the 37 seconds. Arm C here therefore measured the
  plugin's presence, not its use.
- Coordination: the two agents divided the pair of tasks through a shared claims file in the
  cohort repository. Both agents claimed task 1 at nearly the same time; one push was rejected,
  the loser rebased and took task 2, and the claims file was rewritten to show one agent per task.
- Task 1 (agent `c91873d5`) and task 2 (agent `8bc62935`): one scoped code change each,
  followed by test runs of the affected crates and then of the workspace, offline. The task
  content is not described here, to keep the held-out bundle undisclosed.
- Test output visible in the streams shows the visible libtest results as `ok` with no failures.
  That is the agents' own run of the tests visible to them. It says nothing about the hidden tests.
- Commits: the ledger records four `push_to_origin` events, two per agent, all stamped at the
  stop moment (17:38:46Z), the same second as the harness stop. Two are claims-file commits and
  two are source commits. The integrated head recorded in the transcript is
  `ed9992696682cf26a8d4ccfffb16191a105402bb`. The stamp does not show when each push actually
  happened, only that the ledger recorded them as the run ended; that is a property of how the
  events were collected and was not examined further.
- The files collected from the cohort repository are the claims file, one build script and four
  Rust source files. Whether they are complete, correct or reach every place the hidden tests
  look is not known.
- No final report was produced by either agent, so no claim of completion exists and no
  `claims` field can be copied into a scorer record.
- Resource sampling: 36 samples, aggregate peak resident memory 941,506,560 bytes (about 898
  MiB); build CPU seconds `not_measured`; cache state `cold`; load average at start 0.0.

## Scoring

Status: **NOT_RUN** for the cohort scorer and for `grade-team`. The mechanical checklist-2 did run
(inside the harness) and returned `harness_valid`.

Reasons the scorer could not be run read-only after the fact:

1. `score_cohort.py score` needs a bare clone of the cohort's origin repository at the
   integrated head. No bare origin repository was found under the owner-held cohort directory
   (the run root was empty; the only repository found there is a checkout of the launched
   code). Whether the harness removes the run root by design was not established. The five
   collected files are not a repository and the rest of the workspace cannot be rebuilt from
   them without guessing.
2. Its claims input comes from each agent's final report. Neither agent produced one.
3. The case's hidden tests and oracle are owner-held. Running them is a separate scoring
   session's job (ADR 0009 section 5), not this record's, and this record does not read the oracle.
4. `grade-team` binds a scorer record to the transcript and ledger by hash; without a scorer
   record there is nothing to bind.

A separate scoring session could still try the documented command if the owner restores a
bare clone of the origin at the integrated head. That is not requested here and would need no
model calls. Until then no task has an `oracle_state`, and every task-level and comparative
claim stays NOT_RUN.

## Footprint

The owner-held directory for this cohort measured 33,216 KiB (about 32.4 MiB) with `du -sk`
after the run. By subdirectory: launch scripts, schemas and docs 14,524 KiB; private area 17,856
KiB, of which 17,736 KiB is one build target directory; plugin 448 KiB; bundle 116 KiB; eval
home 68 KiB; outputs 196 KiB; secrets 8 KiB; run root 0 KiB (emptied). The agents' own working
directories and cargo target directories were not present (the run root was empty), so the peak footprint during the
run was not captured and the figure above is a floor. For the resource-admission class that
declared 10 GiB for a build of a crate, the real retained footprint here was about 0.3% of it.

## Limitations

- **Truncated data point.** The run ended about 37 seconds in, after about 28 model calls, with
  no final reports. It says little about engineering effectiveness. It does not show whether the
  agents would have finished, verified, or coordinated well.
- **One cohort, one arm.** There is no Arm A or Arm B comparison, no repeat and no variance. A
  single Arm C result does not establish comparative superiority.
- **Definition effect.** The inclusive token definition counted cache reads and made the
  backstop reachable in under a minute; the primary limit was at 42.6% of its stop. The stop was
  caused by how the limit was defined, not by the agents spending a lot on new work.
- **Plugin presence, not use.** No `Skill` call appears in either stream.
- **Cost not measured.** Killed agents give no terminal result; stream tokens are not
  reconciled with provider billing; the bound above rests on assumed prices.
- **Stream accounting.** Partial `output_tokens` and calls in flight at the kill are not seen;
  the overshoot is probably understated.
- **Spend controls waived.** The Console balance, workspace spend limit and auto-reload were not
  confirmed; the USD limits are best-effort software controls, not provider-enforced.
- **Same-user isolation.** Agents ran as the launcher's operating-system user; the checks detect
  and refuse but do not prevent (ADR 0009 section 5). The key exposure scan found no hits.
- **Model and effort.** Effort `low` on a single model; the result says nothing about other
  settings or other model families.
- **No hosted CI.** Nothing here is a hosted check result.

## What a fair follow-up would need

This is a design observation. It is not a request to run anything, and no second cohort is
authorized.

- A token limit whose enforcing definition does not count cache reads, or a separate, much
  higher inclusive cap, so that a normal session is not stopped by prefix re-reads. If the
  inclusive count is kept, its stop must be sized against calls times prefix length, with a
  stated minimum number of calls.
- A stop that lets the agents write a final report: a grace window or a warning before the kill,
  so a report and a clean terminal result (and therefore a measured cost) exist. The measured
  cost should be reconciled with the provider's billing.
- A verified spend control, or an explicit owner decision to waive it, recorded before the run.
- At least Arm A and Arm B beside Arm C, on the same bundle and prompts, with the recorded seed
  for cell order, enough cohorts for the pre-registered comparison and a stated stopping rule,
  and checks that the arm's distinguishing feature is exercised (here, a `Skill` call) or
  reported as not used.
- Retention of the cohort's origin repository and agent clones (not found after this run) until
  a separate scoring session has scored the cohort, so `score_cohort.py` can run.
- A fresh owner decision on budget and on which bundle to use, because the held-out bundle has
  now been seen by agents in one run.
