# Pre-registration record

Status: procedure and open rows only (the harness code, including the gated real-run path, is merged but unfrozen; see "Harness status on main" and "Arm C, host and launch status"). Three launches of the real-run gate have occurred (see "Executed cohort" and "Follow-up outcome"): the first cohort (truncated, unscored), a follow-up aborted before any agent turn, and a follow-up with an invalid API key (no data). None is a scored or valid comparative observation, and no further run is authorized; nothing else here authorizes a run.
Note (2026-12-25): [ADR 0009](../adr/0009-preregistration-of-the-comparative-experiment.md) is superseded by [ADR 0011](../adr/0011-forward-only-successor-to-adr-0009.md), and later runs are registered in the [successor record](successor-preregistration-record.md). This record is kept unchanged as the history of the first launches; its open rows will not be completed and no row below counts toward a later stage.

Original text: [ADR 0009](../adr/0009-preregistration-of-the-comparative-experiment.md) stays **draft** until
every row below is recorded and the record is merged with the ADR marked accepted (ADR 0009
section 9). A value is recorded here once, before the first run, and is never edited
afterwards; a later change is a dated entry in the deviation log (ADR 0009 section 10), not an
edit of a row.

Status words: `PENDING` (not yet recorded), `RECORDED` (the owner's decision is recorded, with its stated scope and limits, but the row is not yet frozen evidence), `READY` (recorded, with its evidence), `NOT_RUN`
(a check that has not been performed). `PENDING` and `NOT_RUN` are not results.

## Rows (ADR 0009 section 9)

| Item | Owner | Status | Procedure | Evidence location |
|---|---|---|---|---|
| Enforcing token definition | owner | RECORDED (single Claude Code cohort only) | The owner approved one limited experiment and this definition for it alone: the **inclusive four-component count**, uncached input + cache creation + cache reads + output, summed across both agents of the cohort, each token counted once (the Claude adapter counts per assistant message id). Limits as approved: one formal Claude Code cohort of two agents, run under the owner's existing subscription; a 50,000-token budget; stop issuing calls at 42,500 tokens (85% of 50,000), checked against the cohort aggregate while the cohort runs, with any overshoot by the final in-flight call recorded; a 60-minute maximum; no paid overage; no additional trial, no extra calibration run and no second cohort; the preregistered ordering is preserved. Before execution the model and effort must be pinned (see the pinned-settings row). The weekly usage percentage is captured immediately before and after the cohort, in a naturally quiet window that avoids the weekly reset; the rounding and attribution limits of that percentage (it is rounded, and other use of the subscription cannot be separated from the cohort) are reported with it. The cohort result, tokens, model, effort, duration and change in weekly percentage points are recorded. A cap stop is graded by `checklist-2` as unfinished tasks, not as an invalid run. Work pauses for owner review before any further cohort. **Not authorized, and still `NOT_RUN`/`PENDING`:** any Codex run and the Codex measurability probe, the 6-run pilot, the 18 valid runs, the 900,000-token total beyond this one cohort, and any other token definition. This row records a definition for one cohort, not for the three-block design of ADR 0009. **Code gaps observed on main (not assumed away):** (1) `launcher.py run` refuses every real agent as `NOT_RUN` (stub agents only), so the single Claude cohort cannot be started from the launcher until real-run wiring is merged and reviewed; (2) the launcher takes the definition as `--token-components input,cache_creation,cache_read,output` and the Claude adapter measures all four components, but the stop is evaluated on the launcher's poll cadence against the aggregate of usage events already read, not at each call boundary, so a call in flight can overshoot 42,500 and the launcher writes no dedicated overshoot field (the informational totals in `definition.json` and the raw streams are the record); (3) the harness does not capture the weekly usage percentage, enforce a no-overage rule, or pin or verify the effort beyond what the pinned-settings file carries; those are owner-run procedure steps. Mid-run Codex caps are refused by the launcher, which is why no Codex run is possible under any definition here. Never revised after any run. | This row; the owner's recorded approval (private tracker, not linked) |
| Real-run limits profile `option_b` | owner | PENDING (draft change, held) | A proposal to replace the single 50,000 / 42,500 count with two limits (primary: input + cache creation + output, cap 100,000, stop 85,000; backstop: all four components, cap 450,000, stop 380,000; either stops the run), wall cap unchanged. Not approved and not in effect under the subscription login: the code refuses it there until the owner approves the numbers and a reviewed change adds the profile to `OWNER_APPROVED_LIMIT_PROFILES` (see the AMENDMENT below for API billing); the RECORDED row above is not edited by the draft. See [harness.md](harness.md), section on the proposed limits profile. **AMENDMENT (2026-12-09, owner):** the single Arm C cohort's billing source changes from the subscription login to Anthropic API credits (an existing Console key, existing credits only, no auto-purchase, no subscription fallback). The token limits above are unchanged. Added: an API spend cap of USD 5.00 for the cohort and a USD 4.25 stop, which is a derived 85% of the cap and not a separately approved number; the owner attests a Console workspace spend limit at or below the cap, which is mandatory: the USD stop acts only after an agent's terminal result event (after an agent completes), is not a live stop, and 85,000 primary tokens is not proven to be under USD 5 (the harness has no price table), so the Console limit and the credit balance read after the run are the real spend bound. The weekly subscription percentage is no longer the primary cost metric: actual API usage and spend (the agents' reported cost and the credit balance before and after) are. The earlier text of this row and of the RECORDED rows is kept as written. The pair (`api`, `option_b`) is named in `OWNER_APPROVED_API_PROFILES` by this change, so once merged the code accepts exactly that pair (API billing with these limits) and still refuses `option_b` under the subscription login; this row stays PENDING because the owner's written confirmation of the numbers, including the derived USD 4.25 stop, is not yet recorded here. See [harness.md](harness.md), section on the API billing mode. **AMENDMENT (2026-12-09, owner, waiver):** the owner waived confirmation of the Console credit balance, the workspace spend limit and auto-reload and accepted the billing uncertainty. This is recorded truthfully as `api_spend_control: owner_waiver` with the Console attestation false and no balance; nothing is attested or verified. The USD 5.00 target and the USD 4.25 stop are best-effort software controls, not a provider-enforced hard cap. The earlier amendment text above is kept as written and applies to the `console_limit_attested` path. | Decision recorded in this row when made |
| Arm B skill, commit and license | owner (agent proposes candidates) | PENDING | Candidates are existing, conventional, public Rust agent skills. None is chosen or fetched here. Selection criteria: (1) a permissive license that allows use and quoting; (2) a single commit that can be pinned by full SHA; (3) conventional Rust engineering guidance, not a tool for one framework or product; (4) its scripts, if any, make no network call; (5) small enough to load in full under the 50,000-token cap without crowding out the task. The agent lists candidates against these criteria; the owner picks. Record name, source, full SHA, license identifier. | Decision recorded in this row when made |
| Frozen ARE commit | agent | PENDING until the freeze | Record the full 40-character SHA. Freeze means no edit to `skills/`, to any reference it loads, or to any script that ships, from the moment the bundle drafting starts to the end of the experiment. Verify with `git diff --stat <sha> HEAD -- skills/ .claude-plugin/ plugin.json` printing nothing. | This row, plus the sealed score record |
| Held-out bundle SHA-256 and canary | agent | PENDING | The recorded bundle hash is the cohort scorer's tree hash: SHA-256 over `relative-path`, newline, file SHA-256, newline for every regular file of the bundle, in the order of `sorted(Path.rglob("*"))`. It is the value `python3 evaluation/harness/bundle.py create` prints, and the value `score_cohort.tree_hash(bundle)` returns; there is one definition and no stored manifest (`bundle.py manifest DIR` prints per-file hashes on demand). Creation: (1) draw a bundle seed of at least 128 bits and a canary (64 lowercase hex digits) into two files of mode 0600 (or pass one of them on standard input; the generator refuses both on standard input), never on the command line; (2) the order seed is committed separately in the seed row and the bundle seed is never committed and must differ from it (`--order-seed` names it; the generator refuses equality); (3) run `bundle.py create --out <directory outside any git working tree> --seed-file <file> --canary-file <file>`, which prints only the bundle hash and the SHA-256 of the canary; (4) record those two hashes here. This repository never records the canary, the bundle seed or the bundle. The canary-bearing files stay under `hidden/`, `oracle.json` and `canary.txt` of the bundle. | This row |
| Random seed (cell order) | agent | PENDING | Generated once, with `os.urandom`, by the agent that runs the launch, and committed in this row before the pilot. The order of the six cells (two families by three arms) in each of three blocks is derived from it by `cell_order` in `evaluation/harness/bundle.py` (Fisher-Yates per block, keyed only by the seed and the block number). `bundle.py order --seed <seed>` prints the full order. Replacement runs are appended after their block per ADR 0009 section 7 and are not part of the function. | This row; function and its tests in the repository |
| Pinned agent versions, models and settings (both families) | agent records, owner confirms | PENDING | Pin each family's CLI version, model identifier, tool list, skill list, no MCP servers, no instruction files, and effective configuration reported at start. Versions observed on the build host on 2026-12-03, only by running the version flags: Claude Code `2.1.328`, Codex CLI `0.170.0`. These are observations, not pins: they are re-observed and recorded again at freeze. Models and settings are PENDING. | This row |
| Prompt text and report schema hashes | agent | PENDING | Hash the final prompt text and the final-report schema with `python3 evaluation/harness/bundle.py hash <file> ...`; record the SHA-256 values. Prompts and the schema are identical across arms except for the skill itself. | This row |
| Scoring script version | agent | PENDING until the freeze | The frozen set is `score_cohort.py` and `score_wiring.py`, plus the stale-evidence collector whose output `score_cohort.py` reads with `--evidence-uses`; the collector is part of the frozen set, not an optional extra. Record the repository commit that holds the set, the SHA-256 of each file, and the version `score_cohort.py version` prints. The scorer is merged (version label `scorer-1`; `python3 -B -I evaluation/harness/score_cohort.py version` prints a combined hash and one hash per file). The value is PENDING until the freeze: any edit to either file changes the hash, so a value printed now is an observation of the current files, not the recorded one. Observed on the merged files, **current, not frozen**: combined `a983be3455bada1909fbf6c9b64a6913979fd6a64be2e8e5ccdfe2bb891f57cf`. The stale-evidence side is only partly built: `collectors.py` builds the `--evidence-uses` document (`evidence_uses_doc`), but the standalone collector executables named in its header (process sampler, rustc wrapper, cargo shim) are planned, not built, so the collector part of the frozen set is not yet complete. | This row |
| Frozen mechanical checklist version | agent | PENDING until the freeze | The checklist script merged first as `checklist-1` (`evaluation/harness/checklist.py`, left unchanged; observed sha256 of that file `db458819c0063f76eff96b317afe9671f33b806e56608ca9ae32ba1f1c37e5d2`). `checklist-1` is **not** the checklist to freeze: under it a harness-stopped run is graded INVALID, contradicting ADR 0009 sections 3 and 5. The version to freeze is `checklist-2` (`evaluation/harness/checklist_2.py`), which exempts an agent the harness stopped at a cap, and the launcher pins its SHA-256 (`FROZEN_CHECKLIST_SHA256`). The recorded SHA-256 of `checklist_2.py` is PENDING until the freeze: a value is recorded here only with the freeze commit, and a hash read from the repository now is an observation, not the recorded one. Every following sentence applies to `checklist_2.py`. Its frozen identity is the SHA-256 of the file at the checklist's recorded commit, printed by `python3 evaluation/harness/checklist_2.py version` together with the version label; record the full commit id with it, taken from the committed bytes. Any edit to the file changes the hash, including a version bump, a whitelist change or a comment, so an edit after the freeze is a deviation. The checklist freezes at its own recorded commit: the ARE freeze diff in the frozen-commit row covers `skills/`, `.claude-plugin/` and `plugin.json`, not `evaluation/harness/`, so the harness files are frozen by their recorded hashes, not by that diff. The value is PENDING until the freeze: a value printed now is an observation of the current file, not the recorded one. The hash covers the script only; the launcher input contract below is part of what the recorded version means. | This row |
| Codex measurability probe result | owner approves budget; agent runs | NOT_RUN (not authorized: the owner's approval covers one Claude Code cohort only) | The Codex and Claude Code adapters are merged (`evaluation/harness/adapters.py`) and tested only against stub agents; at the time of writing (2026-12-03) the real adapters had never been executed; the Claude Code adapter has since been launched (see "Follow-up outcome"), the Codex adapter has not. The probe must show that Codex usage is measurable under the enforcing token definition before the pilot (ADR 0009 section 7). It runs one trivial prompt per component question: does each Codex call report input, cache-creation, cache-read and output tokens, and can the harness read them from its own stream without parsing prose? It records, per call, which components were present and which were absent. The probe spends tokens, so its budget needs the owner's approval first; whether the probe's tokens count toward the 900,000 is an owner decision, not a rule of ADR 0009. If a component is absent the result is `NOT_MEASURABLE` for it, never zero. Fallback (ADR 0009 section 7): if Codex usage is not measurable under the enforcing definition, Codex runs happen only if the owner approves a different cap such as time only; the unmeasured metrics are reported as unsupported, never as zero; and the unmeasured run counts toward the total at its stopped estimate. | This row |
| System metrics for the single cohort | agent | DEFERRED (non-core; not PASS) | Every system metric in the `eval-result` of the single cohort is `not_measured`. Success, false PASS, unnecessary changes, and the `resources` fields for tool calls and wall time come from the team grader, and the release gate reads no system metric. If the ledger's sampler figure is ever quoted, it is aggregate peak resident memory only and must be labelled descriptive, with the ledger hash and "ps-sampler 1, interval-sampled"; build CPU is not produced at all (no cargo shim is built), as stated in [system-metrics.md](system-metrics.md). Reopen conditions are in that file. | [system-metrics.md](system-metrics.md) |
| Enforcing token definition, as run (appended 2026-12-10) | owner | RECORDED (single cohort, executed) | The cohort ran under profile `option_b` with API billing: primary count (input + cache creation + output) 36,200 of a stop of 85,000; inclusive backstop count 395,341 of a stop of 380,000, which stopped both agents at 37.6 s. The backstop, not the primary limit, was the stop reason. The rows above are kept as written. | [arm-c-cohort-result.md](arm-c-cohort-result.md) |
| Single Arm C cohort outcome (appended 2026-12-10) | agent | RECORDED: harness `harness_valid`, recordable, truncated; task completion NOT_VERIFIED; cost not measured; scoring NOT_RUN | Both agents were ended by the harness with no final reports after 28 model calls. No second cohort is authorized. A single Arm C result does not establish comparative superiority. | [arm-c-cohort-result.md](arm-c-cohort-result.md) |

## Executed cohort (appended 2026-12-10)

The single authorized Claude Code Arm C cohort has run once; the one-shot is used. The status
lines above ("No run has been made", "never run: `NOT_RUN`") describe the record as it stood
before the run and are kept as written. The result, with exact token components, stop reason,
cost status, scoring status and limitations, is in
[arm-c-cohort-result.md](arm-c-cohort-result.md). It does not freeze the other open rows, it
does not authorize a second cohort, and the Codex probe, the pilot and the 18 valid runs remain
`NOT_RUN`.

## Follow-up cohort (appended 2026-12-10, recorded before execution)

The owner authorized exactly one additional Claude Code Arm C cohort, API billing, after the first cohort was inconclusive. The first cohort's record above is unchanged and its interpretation stands: its inclusive count (cache reads included, 90.8% of the count) reached its 380,000 stop at 37.6 s, both agents were ended before any result event, and cost and task completion were not measured. The inclusive definition with cache reads made the backstop reachable almost at once; that, not the primary limit, is why the revision is made. This section records the revised limits before the follow-up runs.

| Row | Owner | Status | Value | Evidence |
|---|---|---|---|---|
| Follow-up limits profile `option_c` | owner | RECORDED (before execution) | Primary 100,000 with stop 85,000 over fresh input + cache creation + output (cache reads excluded, as before); inclusive backstop 2,000,000 with stop 1,800,000 over all four components; USD target 5.00 with best-effort stop 4.25; wall clock 3,600 s; two agents; first of the four stops ends the run. Accepted only as the pair `api` + `option_c` with `followup_of` naming the consumed first-cohort authorization | [harness.md](harness.md), [ADR 0009](../adr/0009-preregistration-of-the-comparative-experiment.md) amendment 3 |
| Console-attestation waiver | owner | RECORDED, preserved | Still waived and still reported as not verified, never as attested | [harness.md](harness.md) |
| Cost accounting labels | agent | RECORDED | `measured` (terminal result `total_cost_usd`), `estimate` (stream usage times the owner price table, with source and date) or `not_computed`; an estimate is never presented as measured | [harness.md](harness.md) |
| Price table for the pinned model (claude-opus-5-5, USD per million tokens) | agent proposal, pending owner confirmation in the digest-bound authorization | PROPOSED | Input 4.00; output 20.00; cache reads 0.20; cache creation 8.00 (the 1-hour-TTL rate, deliberately the higher of 5.00 for 5 minutes and 8.00, so the estimate does not understate). Source: the Anthropic pricing page, https://platform.claude.com/docs/en/about-claude/pricing (Claude Opus 5.5 row: base input 4, 5-minute cache writes 5, 1-hour cache writes 8, cache hits 0.20, output 20, all per million tokens), fetched 2026-12-10. The authorization carries the table, so its digest binds whatever the owner confirms | [harness.md](harness.md) |
| Not authorized | owner | RECORDED | A third cohort, a calibration run, a Codex run, a subscription fallback | |

A single Arm C result does not establish comparative superiority. The follow-up, as authorized, would have been one Arm C observation; it produced none (see "Follow-up outcome"). Neither it nor the first cohort supports a comparative claim.

### Follow-up outcome (appended 2026-12-24)

| Row | Status | Value |
|---|---|---|
| Follow-up attempt 1 (launch 2) | RECORDED, aborted before any agent turn | init-event mismatch on `slash_commands` (pins derived without an API key); no usage, cost not computed; record preserved |
| Owner decision | RECORDED | one reset of the follow-up marker and one corrected run under the original authorization; the marker was archived, not deleted |
| Follow-up attempt 2 (launch 3) | RECORDED, `harness_invalid` (`abnormal_exit`) | init pins matched; both agents got an API 401 (invalid key) on the first call; 0 tokens, USD 0 measured, 1.2 s; no task data; CLI 2.1.352 |
| Further runs | NOT AUTHORIZED | the reset and the run were both used; a valid key and a new owner decision are needed |

Neither attempt is an observation of any agent's work.

## Arm C, host and launch status

Status of the items below: `RECORDED` where the owner's decision is stated, `PENDING` where a value or action is still missing, `NOT_RUN` where a check has not been performed. Nothing here widens the owner's approval, which is one Claude Code cohort and nothing else (see the token-definition row).

**Arm and interpretation limit (`RECORDED`).** The owner confirmed Arm C (ARE) as the arm of the single approved Claude Code cohort. The cohort runs one task family and one case, both to be named at the freeze; until then the family and the case are `PENDING`. The owner stated this interpretation limit, and every report of the cohort must repeat it: "A single Arm C result does not establish comparative superiority".

**Host (`RECORDED`).** The cohort and any heavy runs run on a MacBook Pro M3 Max (ARM64, 128 GB). An older x86_64 Intel MacBook exists; results from any other host must never be pooled with these without distinguishing them. The real-run authorization records the declared and the observed arch, OS, CPU count and memory, and the observed values are written to the result and into the ledger header's host class. Host admission confirmation is `PENDING`.

**Gated real-run path (merged; launched three times, see "Follow-up outcome"; as of 2026-12-03 it had never run).** `evaluation/harness/real_run.py` is merged; [harness.md](harness.md) is the authority and this list states only what the code does:

- one-shot `O_EXCL` markers in a fixed owner-private directory, created by the owner; the gate never removes a marker an earlier launch left, and removing one is an owner decision (a launch removes only the marker it has just created when it loses a race);
- a digest-bound authorization file (an edited file is refused) and approved constants that the file cannot loosen (adapter, arm, four-component count, 50,000 cap, stop at 42,500, wall cap, scorer and checklist versions, subscription login);
- a pinned CLI path, SHA-256 and version, and a pinned full model id (compared with the init event) and a pinned effort (passed as a flag; the init event does not report it, so it is not compared);
- a subscription-only attestation, a billing-key scan of the environment and settings files, a login verification against an observed auth method, and a pinned `apiKeySource`;
- the launcher's own observed environment, passed to the checklist, with each agent's environment held to a fixed allowlist;
- pinned expected configuration files, scanned before the markers are written and again at the end;
- an init-event comparison against the pins, with an immediate kill on mismatch;
- a stop evaluated on every usage event at 42,500 aggregate, with the overshoot recorded;
- a SIGKILL of both agents' process groups at a cap stop, and a signal handler that kills both agent groups and writes the abort record;
- a result file that includes `no_nonzero_usage_seen`;
- weekly usage percentages that the operator types: the harness never captures them.

This supersedes the two code gaps (1) and (2) listed in the token-definition row, which describe `main` before this path was merged; that row is not edited. Gap (3) still holds.

**Still `PENDING` before launch.**

- the ADR 0009 section 9 pins to freeze: frozen ARE commit, seed, bundle hash and canary, pinned Claude Code version, model and effort, prompt and report-schema hashes, scorer-1 and checklist-2 hashes, and the task family and case;
- independent exact-head verification of the final authorization;
- host admission confirmation;
- creation of the marker directory (owner action);
- the login of the evaluation home (owner action);
- the attestation that paid overage is off (owner action, `paid_overage_disabled`);
- filling the authorization and configuration templates (canary file, toolchain pin, `observed_auth_method`, `api_key_source`, `expected_config_files`) and a clean `preflight` result, as the runbook in [harness.md](harness.md) describes;
- the ordered freeze steps, the pin sources and the remaining blockers are listed in [pin-freeze-checklist.md](pin-freeze-checklist.md), which follows ADR 0009 amendment 2 of section 9;
- not required for this single Arm C cohort and therefore not pending here: the arm B skill and the Codex measurability probe (both stay `PENDING` or `NOT_RUN` in their own rows for any later cohort, which this record does not authorize).

Observed on the files on `main` while writing this entry, **current, not frozen** (any edit changes them): scorer-1 combined `a983be3455bada1909fbf6c9b64a6913979fd6a64be2e8e5ccdfe2bb891f57cf`, from `python3 -B -I evaluation/harness/score_cohort.py version`; checklist-2 `76ce78b5ac83e19c53b2f03f17a0d230c4111b8e34ae550169268cbb1d4cc8bb`, from `python3 -B -I evaluation/harness/checklist_2.py version`.

**Known risks of the single run (listed for the owner; the owner's instruction is to proceed once the gates pass, and no separate acceptance of this list is recorded, so acceptance is `PENDING`; the full list is in the runbook of [harness.md](harness.md), including that `--effort`, `--disallowedTools Task` and `--json-schema` are unverified against a logged-in run).** The run cannot be repeated, and it carries these risks: the first logged-in init event is unobserved, so an init mismatch can burn the one shot with almost no spend; the keychain being keyed by HOME is unverified, and the two agents may race on a token refresh; the minimal environment is untested against the real CLI; stream counts have not been compared with billing; an early cap stop with mostly unfinished tasks and an overshoot beyond 42,500 are probable; MDM and server-managed settings are not scanned.

## Harness status on main

Merged and tested only with stub agents that spend no tokens: the launcher (`evaluation/harness/launcher.py`),
the collectors and ledger writer (`collectors.py`), the agent adapters (`adapters.py`), the held-out bundle
generator (`bundle.py`), the mechanical checklist (`checklist_2.py`, `checklist-2`; `checklist.py`, `checklist-1`, is superseded and unchanged) and the cohort scorer
(`score_cohort.py`, `score_wiring.py`, `scorer-1`). The real Claude Code adapter has since been launched three times (the first cohort, truncated and unscored; a follow-up aborted before any agent turn; a follow-up with an invalid API key and no data); the Codex adapter has never been
executed: status `NOT_RUN`. No pilot has been made, and no row of ADR 0009 section 9 other
than the open rows above has changed status because of this code.

## Checklist input contract and launcher attestations

The checklist decides harness validity from files the launcher must supply (its own header is the
authority; this is a summary for the launch record). For each cohort: the run ledger and team
transcript with an `agent_exit` event per agent; both agents' raw event streams, byte for byte; the
canary file; the produced-files list and the produced files themselves; a collected file access
log with the run directory, the toolchain roots and at least one access per agent; an environment
report of variable names only, never values; and each agent's effective configuration with the pinned
configuration. A missing, uncollected or empty input makes the cohort `unverifiable` when no invalid reason is found (a cohort with an invalid reason stays `harness_invalid`), which is a finding
and is never published as valid and never recorded in the ledger. A secret-shaped string in a log is
`stop`, not a normal invalid run.

One item is attested by the launcher because the checklist cannot see it, and the checklist reports it
as `attested_by_launcher` in every result: a separate home per arm that holds credentials only in the
way the host's login stores them. The launcher states it in the launch record for each cohort; the
checklist's file-access rule covers only access outside the run directory and the toolchain roots.
Residual risk, from the checklist's own header: a whitelisted ADR path is checked by path only, so an
agent that writes the canary into a file at exactly that path is not seen.

## Open items

These are known gaps. They are recorded, not solved by code.

1. **Bundle authorship.** The bundle generator renames the development workspace and changes its
   constants, so the held-out workspace and the development workspace share a shape: the same
   crate graph and the same kinds of task. Renaming keeps the development workspace from being
   copied; it does not hide the shape. ADR 0009 section 5 also requires that the bundle author
   made no change to ARE from the start of bundle drafting. A real experiment needs the author of
   the bundle to be as different as possible from the author of ARE. Nothing in `bundle.py` can
   enforce that. It is a process control, and the owner decides who authors the bundle and the
   two task texts before any run.
2. **Bundle seed and canary are private.** The bundle seed drives the renaming and the hidden
   tests; anyone who holds it and the generator can rebuild the visible workspace and the hidden
   tests. It is never committed. The canary is drawn from `os.urandom` and is not derived from a
   seed, so a bundle is reproducible from its seed only when the canary is also fixed. The
   canary check in the mechanical checklist relies on the canary staying out of this repository.
3. **Compilation of the generated workspace** is checked by an opt-in test, not by default. The
   result of a run of that test is recorded with the bundle hash, or the row says `NOT_RUN`.
4. **Token cap tightness.** The 50,000-token aggregate cap (stop at 42,500) covers both agents of
   a cohort and may be too tight for two agents; this is unknown until the pilot. The cap and the
   enforcing definition are frozen before the first run (the owner approved one Claude Code cohort only, with no pilot: the 6-run pilot and the 18 valid runs are not authorized), and changing either afterwards makes earlier
   runs non-counting (ADR 0009 section 7), with a rerun needing a new owner decision on budget. The
   ADR's only slack is the stop at 85% (about 135,000 tokens over eighteen runs, about three
   replacements, ADR section 7), and the experiment stops and reports if four or more of the six
   pilot cohorts hit a cap without integrating either task. A result of "too tight" is reported as
   such, not worked around.
5. **Residual risks of a shared host** are those stated in ADR 0009 section 5: agents run as the
   owner's user and isolation relies on detection, not prevention.

## Deviation log

The log is section 10 of the ADR. It is empty. This record has no log of its own; a deviation is
added to the ADR with its date, reason and the earlier runs it affects.
