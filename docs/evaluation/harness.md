# Cohort launcher, collectors and adapters

Status: built and tested against stub agents that spend no tokens. **No real agent has been run.** Every
real-agent result is `NOT_RUN` ([coverage-matrix.md](coverage-matrix.md)); nothing here authorizes a run. A run
needs the owner's explicit authorization ([protocol.md](protocol.md)) and the open items in
[preregistration-record.md](preregistration-record.md).

The harness is two separate pieces ([ADR 0009](../adr/0009-preregistration-of-the-comparative-experiment.md)): the launcher
and collectors under `evaluation/harness/` start agents and record what they saw; the offline runner
`evaluation/runner/are_eval.py` validates and grades. The launcher never scores. Scoring is a separate step by a
session that did not launch the runs.

## What the launcher does

`launcher.py` runs one cohort: two concurrent agents of one family on one arm.

1. Creates a unique directory under the run root (outside the user's home and this repository), a fresh repository from the
   case's `workspace/` tree only, one bare origin, and per agent a clone, a Cargo target directory, a Cargo home and a temp
   directory. It deletes only that directory when it is done.
2. Starts each agent from an argv list (no shell) in its own session with an environment built from named values only
   (`PATH`, `HOME` set to the per-arm evaluation home, Cargo and git variables, `CARGO_NET_OFFLINE=true`). Nothing is inherited.
3. Reads each raw event stream, counts tokens under the **enforcing definition**, stops both agents at 85% of the cap or at the
   wall cap (SIGTERM, then SIGKILL after a grace period), and records a harness stop as `stop_started_by_harness`, not as an
   intervention.
4. Writes the transcript, the ledger and the inputs of the frozen checklist, then asks the checklist for the verdict and seals
   only `harness_valid` or `harness_invalid`. An input it could not supply makes the checklist answer `unverifiable`, and the
   launcher refuses to record the cohort.
5. Wrapping for the host's queue: `launcher.py submit --heavy-run PATH --label L --bytes N -- run ...` builds one
   `heavy-run --class auto` step (`--dry-run` prints it). The wrapper path is an argument; it is not hard-coded.

The enforcing token definition is a **required argument** (`--token-components`) with no default; the owner has recorded `input,cache_creation,cache_read,output`
for one Claude Code cohort only (see the pre-registration record); the launcher still has no default and a run cannot start without it. D1, D2 and D3 totals are written beside the run for information only.

## Owner login (once per family and arm)

The launcher never copies, reads or prints a credential. It checks that the adapter's expected login files exist in the
per-arm evaluation home, by existence only. The owner creates that login once, on the machine that will run the cohort, by running
the agent's own login command with `HOME` set to that evaluation home (one directory per family and arm, outside the run root). Where each
CLI keeps its login (a file in that home, or the host's keychain) is **unverified here**; the expected paths in the adapters are
assumptions to check at the first authorized probe. The statement that an arm's home holds credentials only the way the host's login
stores them is attested by the launcher operator in the launch record.

## Collectors

`collectors.py` turns raw collector logs into ledger fields. The wrapper, cargo shim and sampler executables are **planned, not built**:
only their log formats are defined and parsed, so build CPU, duplicate compilations and lock contention are `not_measured` until they exist.
Cache hit rate and disk write volume have no collector on this host and are always `not_measured`. A collector that is absent is
`not_measured`, never 0.

The file-access input is partial: paths that cargo and rustc were handed, plus a post-run directory diff that sees writes, not reads.
It is offered as `collected` only when the caller passes the explicit `accept_partial_access_log`. The diff compares mode, inode, size,
mtime, ctime and a content hash, and treats any cap, unreadable entry, swapped entry or unhashed large file as incomplete, which leaves
the isolation check not checkable instead of clean.

The ledger writer is strict about what it stores: `not_measured` is the exact marker `{"not_measured": true}` (`1`, `1.0` and extra keys are refused),
and the harness clock must be timezone-aware (a naive time would be read as local time) and is written in UTC. The access-log builder stops
building rows once the row cap is passed, before a directory-diff row is repeated for every covered agent, and then reports the log as not collected.

## Adapters

| Adapter | Started with | Usage | Notes |
|---|---|---|---|
| `StubAgent` | a scripted child process doing real git work | scripted | always `simulated`; behaviors: correct, false PASS, zero-test claim, stale reuse, unnecessary change, crash, token-hungry, rate limit, canary leak, intervention, hang |
| `ClaudeCodeAgent` | `claude -p ... --output-format stream-json --verbose` and the pinned flags | per assistant message, counted once per message id | `real_agent_run`; NOT_RUN |
| `CodexAgent` | `codex exec --json ...` and the pinned flags | `turn.completed` only, so no mid-run count | `real_agent_run`; NOT_RUN; only output tokens are recorded (input, cache-read and cache-creation are `not_measured`) |

`launcher.py print-argv --family claude_code|codex --settings FILE` prints the exact argv for a pinned-settings file and starts nothing.
`launcher.py run` accepts only stub agents and refuses a real adapter as `NOT_RUN`.

## Gated single real cohort (requires an owner-approved authorization file)

Status: the code exists and is tested only with a test-only stub registration and a fake `claude` script; **no real agent has been run and the
Claude Code adapter stays `NOT_RUN`**. `real_run.py run` is the one explicit path that can start a real cohort, and it starts one only for an
operator-supplied authorization file that the owner approved. Nothing real is committed: no authorization, no canary, no marker, no hash of a real file.

What the code fixes (`APPROVED` in `real_run.py`, so an authorization file cannot loosen it): the `claude_code` adapter only (Codex and every other adapter
are refused), arm C, the four-component count (uncached input, cache creation, cache reads, output, over both agents, each call once), a cap of 50,000
with the stop at 42,500 (exactly 85%, integer arithmetic), a wall cap of 3,600 s, scorer-1 and checklist-2, and the subscription login.

The authorization file is a closed JSON object (`are.real-run-authorization/v1`, duplicate keys refused): any missing, unknown or mismatched field refuses
the run. It pins: the model (a full model id, never an alias such as `opus` or `default`), the effort (low, medium, high, xhigh or max), the CLI path (absolute,
named `claude`) and its SHA-256 (`cli_sha256`, hashed before the binary is executed at all) and version (the `--version` line must be `<major>.<minor>.<patch>
(Claude Code)`, the shape observed from the installed CLI on 2026-12 as `2.1.328 (Claude Code)`, and its first word must equal the pinned version); the frozen ARE
commit (this repository's HEAD with clean tracked files); the bundle and the workspace (re-hashed at launch with the scorer's tree hash and compared with
`bundle_sha256` and `workspace_tree_sha256`); the scorer and checklist hashes (equal to the files on disk and the launcher's pin); arm, case and task family;
`login_type: subscription` and `paid_overage_disabled: true` (both the owner's attestation); the toolchain (`toolchain_path`, `toolchain_roots`: they come from this file, not from the
configuration); the host (description, arch, OS name and version, CPU count, memory); and `expected_config_files`, the owner's pinned list of every
instruction or settings file that may exist (scope `eval_home`, `workspace`, `ancestor`, `managed` or `plugin`, path, SHA-256). A `workspace` pin applies to every clone separately.
A template with placeholders only is in `real-run-authorization.template.json` and `real-run-config.template.json` (next to this file); neither can pass validation as it stands. The digest of the file is passed on the command line, so the content is bound: an edited file is
refused. The canary comes from a `0600` file (a path, never a value on an argv). The configuration names `workspace_dir`, `run_root`, `eval_home`, `bundle_dir` and
`watch_dirs`; without watched directories there is no file-access evidence and the checklist could only answer `unverifiable`, so the gate refuses.

Host: the declared `arch` and OS name must equal the observed ones or the run is refused; a differing CPU count, memory (more than 10%) or OS version is recorded as
a warning. The observed arch, OS, CPU count and memory are written to the result and (as `<arch>-<os>`) into the ledger header's host class, so results of an
Apple-silicon host and an Intel host are distinguishable and never pooled.

One shot: after setup and before the first agent exists, the gate creates two markers with `O_EXCL` in `~/.are-real-run` (the owner's real home from the
account database; the directory is created by the owner with mode 0700 and is fixed in code: no flag, environment variable or authorization field moves it; tests
move it only through a module attribute that the command line cannot reach). One marker is keyed by the authorization's SHA-256 and one is the global
`single-cohort.used`. A marker that exists refuses the launch whatever the authorization; of several concurrent launches exactly one wins and the losers remove
only the keyed marker they had just created. The markers stay after a crash. Deleting a marker is an owner action and the only way to run again: **the gate never
removes one**, not even after a failure before any spend (the result file then says `no_nonzero_usage_seen: true` so that the owner can decide). A refusal that happens before
the markers are written costs nothing. A launch that did not consume the markers writes no result file, and the gate creates the output directory exclusively,
so a losing launch can never overwrite the winner's files. The directory must be outside the run root, output, workspace, evaluation home, watched and bundle
directories and the repository, compared case-insensitively.

Billing mode: the launcher's own environment may not hold credential or billing variables (for example `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`), no
settings file in the evaluation home's or the workspace's `.claude/` may name an `apiKeyHelper`, a cloud credential helper, a login method other than the
subscription, or an `env` block with provider, key or token names (key names only: values are never printed or kept), and the authorization must attest
`login_type: subscription`. The attestation is the owner's word: the harness cannot see which plan a login belongs to. Each agent's environment is
asserted at launch to hold only names on a fixed allowlist.

Provenance of two checklist inputs: the Claude `init` event reports no environment names and no instruction files, so a real cohort would always end
`unverifiable`. For this gated path only, the launcher gives the checklist (a) the environment names it built and passed at spawn, and (b) the identifiers of
the instruction and settings files it found that are not exactly what `expected_config_files` pins: in each clone (keyed by clone, so a change in one clone cannot hide behind the other),
including a `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` or `.mcp.json` at any depth and `.claude/` settings, rules, commands, agents, skills, hooks, output styles and plugins; in every directory
above a clone; in the evaluation home (same paths); in the managed-settings locations (including `managed-mcp.json` and `managed-settings.d`); and in `--plugin-dir` directories. It is scanned
before the markers are written (a mismatch refuses the launch for free) and again at the end of the run. The CLI's own runtime state under the evaluation home (`.claude/plugins/store/`, observed
below) is the only subtree ignored; the rest of `.claude/plugins/` is scanned. A symlink is never followed, login state files (`.claude.json`) are never read, and `checklist-record.json` states that both inputs were launcher-sourced.
Everywhere else an unreported value stays not checkable. What this does not see: user-level MCP servers and any API-key field that live in `.claude.json` (that file is login state and is never parsed: a parser that discards values was not written, so
whether it holds a saved key is the owner's attestation; the agent's own init report of `mcp_servers` is the only MCP check), macOS managed preferences (MDM profiles), and a Claude Code version that
reads configuration from a place not listed here. If the agents' configuration report is missing a field or holds a name outside the accepted shape (letters, digits, `_ . + : -`, at most 100
characters), the reason is written to `checklist-record.json` and the abort record (`input_problems`), never swallowed.

Stop: the token stop is evaluated on every usage event as it is read (not only on the poll cadence), so no new call is allowed once the aggregate reaches 42,500.
(An event that arrives before both agents have started is not acted on at once; the poll loop, which runs from the moment both exist, decides then.) Agents are ended
with SIGKILL of their process group, so their recorded status is negative whatever the CLI would have done on SIGTERM (a CLI that traps it and exits 143 would otherwise
read as a crash, and the cohort would be voided under checklist-2); the real exit status is recorded, never invented. `real-run-result.json` records the final aggregate,
the aggregate at the stop decision, `overshoot_tokens = max(0, final - 42,500)`, the per-component and per-agent totals, the start and end times, the duration, model,
effort, CLI version and the host. The overshoot is probably understated: `output_tokens` in a stream message can be partial, and calls in flight when the agents are
ended are never seen. `token_cap_exceeded` says whether the 50,000 cap itself was crossed, and `no_nonzero_usage_seen` is true when the total of all usage figures is zero (a login or CLI error: the zero-usage message of a
logged-out start counts). It is written beside the ledger on success and on abort once the markers were consumed; if the write itself fails after the run, the full result is printed to stderr and the command exits non-zero; it is not a frozen schema and the ledger and transcript schemas are unchanged.

Proposed limits profile `option_b` (DRAFT; in effect only as the pair `api` + `option_b`, see the API billing mode below). By default nothing changes: the approved single limit above is the only behavior. The code also
recognizes an optional authorization field `limits_profile: "option_b"` (and the three `backstop_*` fields it then requires) so the owner can change the numbers by
editing named constants (`OPTION_B_PRIMARY`, `OPTION_B_BACKSTOP` in `real_run.py`) rather than the logic. The profile has two limits, each summed over both agents with
each token counted once, and the run stops issuing calls when EITHER reaches its stop (integer `total >= stop`):

| Limit | Counts | Cap | Stop |
|---|---|---|---|
| primary | uncached input + cache creation + output (cache reads excluded) | 100,000 | 85,000 (exactly 85%) |
| backstop | all four components | 450,000 | 380,000 (84.4% of the cap; 85% would be 382,500, so the owner confirms which) |

The wall cap (3,600 s) and every other gate are unchanged. The ledger stop reason stays `token_threshold` for either limit (the frozen checklist reads it); which limit
stopped the run is recorded only in `real-run-result.json`. For the profile the result keeps every existing field (they describe the primary limit) and adds
`limits_profile`, `limits.primary` and `limits.backstop` (components, cap, stop, final aggregate, aggregate at the stop decision, overshoot against that limit's stop,
whether its cap was exceeded) and `stopped_by_limits` (both names when one event reaches both). Per-component totals are the existing `totals_by_component`.
Merging does not enable it under the subscription login: `OWNER_APPROVED_LIMIT_PROFILES` holds only the default, so an authorization naming `option_b` is refused before anything starts. The one exception is the reviewed pair `api` + `option_b` (`OWNER_APPROVED_API_PROFILES`), which is in effect: see the API billing mode below.
Recording the owner's approval is a reviewed change that (1) sets the approved numbers in the constants, (2) adds `option_b` to that set, and (3) updates the
token-definition row of the preregistration record; the authorization file then names the profile and the ARE commit pin binds that change.

### API billing mode (an amendment of the billing source; the harness is not redesigned)

The owner amended the single Arm C cohort to run on Anthropic API billing, using an existing Console API key and existing credits, instead of a subscription login. The default is unchanged byte for byte: an authorization with no `billing_mode` is the subscription path above, and that path still refuses an API key in the environment. API mode is an optional authorization field, `billing_mode: "api"`, gated like `option_b`: `OWNER_APPROVED_API_PROFILES` in `real_run.py` names the one approved pair, (`api`, `option_b`), so `api` with the single limit, `api` with any other profile, or `option_b` under the subscription login are refused before anything starts and before any marker is written. The limits are the `option_b` limits, unchanged (primary 100,000 / stop 85,000; backstop inclusive 450,000 / stop 380,000; 3,600 s), plus a third stop in US dollars.

| Field | In API mode |
|---|---|
| `billing_mode` | `"api"` (absent means the subscription login; the word `subscription` is refused as a second spelling of the default) |
| `api_key_file` | absolute path of a private file holding the key (see below) |
| `api_spend_cap_usd` | exactly `5.0`: the approved cap for the whole cohort, existing credits only, no auto-purchase, no subscription fallback |
| `api_spend_control` | required: `console_limit_attested` (the default behaviour described in the next two rows) or `owner_waiver` (see "Owner waiver" below) |
| `console_spend_limit_attested` | under `console_limit_attested`, `true`: the owner attests that a Console workspace spend limit at or below the cap is set. The harness cannot see it |
| `api_credit_balance_before_usd` | under `console_limit_attested`, the owner-read credit balance before the run; under `owner_waiver`, null or absent |
| `api_key_source` | the `apiKeySource` the init event must report for an environment key (expected `ANTHROPIC_API_KEY`, UNOBSERVED); a login, `none`, a stored-key source or "not reported" is refused |
| `login_type`, `paid_overage_disabled`, `observed_auth_method` | not allowed (subscription-only attestations); no `auth status` probe runs and no weekly percentage exists |

The key is an opaque capability. The preflight checks the file by metadata only (absolute, a regular file and never a link, with a single hard link, mode 0600, owned by the caller, non-empty, outside the repository, the run root, the output directory, the workspace, the evaluation home, the bundle, the watched and marker directories) and never opens it. The launcher reads it once, at spawn, re-checking the same properties on the open descriptor, and passes it as `ANTHROPIC_API_KEY` in the environment of the two agent processes and of nothing else; it is not held in the launcher's own environment, in the per-agent environment records, in argv, the ledger, the transcript, the result or any message (every refusal about the file is generic). The launcher's own environment must still hold none of the `DENIED_ENV` names, `ANTHROPIC_API_KEY` included, so the key is never ambient. Everything else in `DENIED_ENV` stays denied.

No silent subscription fallback: the first init event of each agent must report exactly the pinned `api_key_source` (that first event, not the authorization, decides: the pin is only what the owner expects it to say); any difference (a login source, `none`, or a missing field) ends both agents at once, as for every other init mismatch. The evaluation home is not required to be logged out, so this check is the guard: the exact string the CLI reports for an environment key has not been observed, which is why the authorization pins it.

Spend. The agent's terminal `result` event carries `total_cost_usd` (observed shape, see the offline observations below). The launcher sums it over both agents and stops the cohort, as a third stop beside the two token limits, when the sum reaches USD 4.25 (`total >= 4.25`). 4.25 is a derived 85% of the approved 5.00 cap, not a separately approved number. Limits of this stop, stated plainly: the USD stop acts only after an agent's terminal result event, that is, after an agent completes. It is NOT a live stop: a result event exists only when an agent ends by itself, so an agent ended by the harness reports no cost, and a running agent's spend is invisible to it. The token limits are the live protection, but 85,000 primary tokens is not proven to be under USD 5 (the harness holds no price table), so the owner-set Console workspace spend limit is mandatory (`console_spend_limit_attested`) and, with the credit balance read after the run, is the real bound on spend. A terminal result with no valid cost is counted as unknown, never as zero, and fails closed: it counts as the cost limit being reached, which ends the other agent, and the result says `api_cost_unknown: true`. The ledger stop reason stays `token_threshold` for any limit; `real-run-result.json` names `cost` in `stopped_by_limits`.

After the run the launcher scans, in memory, each agent's stream, every file of the run and output directories (stderr logs, clones, ledger, transcript) and the full history of the origin and of each clone for the exact key bytes and for the shape `sk-ant-` followed by 20 or more key characters. The result records `key_exposure_scan` (`scanned`, `hits`, `unreadable`, `skipped_large`, `exact_key_compared`), `tainted` and `recordable`. Fail closed: a hit, a scan that raised, an unreadable item, a file or history too large to scan, or a failed git history read all set `tainted` true and `recordable` false; unknown is treated as tainted. A tainted result prints a rotate-the-key notice, and `record-api-balance` refuses a result that is tainted, not recordable, or has no verdict. The scan is also not clean when the exact-key comparison was unavailable, when a walk error occurred, or when an expected directory or repository was missing. Matched text and paths are never printed or recorded.

Owner waiver (2026-12-09). The owner waived confirmation of the Console credit balance, the workspace spend limit and auto-reload, and accepted the billing uncertainty. With `api_spend_control: "owner_waiver"` the authorization must say so truthfully: `console_spend_limit_attested` false, `api_credit_balance_before_usd` null or absent, and a required non-empty `owner_waiver_record` (at most 300 printable characters, no key-shaped text) naming the owner decision. Nothing is attested and nothing is verified. The USD 5.00 cap, the derived USD 4.25 stop, the key file checks, the `api_key_source` pin, the approved pair and the absence of any subscription fallback all still apply, but the USD cap and stop are best-effort software controls (the stop acts only after an agent completes), not a provider-enforced limit. The result records `api_spend_control`, `console_spend_limit_verified: false`, `api_credit_balance_before_usd: null`, the waiver record and the notice "WAIVED by owner, not verified: Console spend limit/balance/auto-reload; USD stop is best-effort"; preflight and run print the same notice. The ledger schema is unchanged and carries none of this. `record-api-balance --after-usd` is optional under a waiver (the result keeps its null) and still required otherwise; it refuses a tainted or not-recordable result in both.

The API-mode result keeps every existing field of the `option_b` result (the four token components in `totals_by_component`, `limits`, `stopped_by_limits`, per-agent figures), has no `weekly_usage`, and adds `billing_mode`, `api_cost_usd` (the sum of the reported costs, or not measured), `api_cost_stop_usd` (4.25), `api_cost_cap_usd` (5.0), `api_cost_overshoot_usd`, `api_cost_cap_exceeded`, `api_cost_complete`, `api_cost_unknown`, `api_cost_at_stop_decision`, `api_cost_per_agent`, `console_spend_limit_attested` and `api_credit_balance` (`before_usd` from the authorization, `after_usd` null until recorded). The owner adds the balance after the run with `record-api-balance --result <file> --after-usd <dollars>` (write-once, like `record-usage`). The command line takes `--api-billing` instead of `--usage-before` (exactly one of the two; the gate refuses a mismatch with the authorization's `billing_mode`). The subscription percentage is no longer the primary cost metric: the reported API cost and the credit balances are.

Observed 2026-12-09 with CLI 2.1.328 and a dummy `ANTHROPIC_API_KEY` in the environment (no valid key): the init event reports `apiKeySource` = `ANTHROPIC_API_KEY`, and the result event carries `total_cost_usd` (0 on the authentication error). It is NOT yet observed with a valid key, and whether `total_cost_usd` is cumulative for a whole run is still unverified.

Unobserved and therefore unverified (the first item is now observed with a dummy key only, see above): the `apiKeySource` string for an environment key; whether the CLI prefers an environment key over a login in the evaluation home; whether `total_cost_usd` is cumulative for the whole run (the code reads it from the terminal event only, once per agent). An agent with a shell tool can read its own environment, key included; the key is not written to any file the harness produces, but the agent could write it into a commit, which the instruction-file and canary scans do not look for.

Weekly usage (subscription login only): `--usage-before` is required at launch; the after value is added with `record-usage --result <file> --after <percent>` (there is no `--before` option: the before value is set at launch).
Both are typed by the operator and write-once under a lock (a recorded value is never replaced), with a limitations note (rounding by the provider, account-wide scope, no per-agent attribution). The harness never captures them.

### Stage 1 pilot profile (`pilot_stage1`): prepared, not in effect

The limits the owner decided for the Stage 1 pilot of [ADR 0011](../adr/0011-forward-only-successor-to-adr-0009.md) on 2026-12-26 (relayed through the Command Center; no durable owner record is merged, so every row of the [successor record](successor-preregistration-record.md) stays `OPEN`). The code exists in `real_run.py` and is refused: `pilot_stage1` is not in `OWNER_APPROVED_LIMIT_PROFILES`, and an authorization naming it is refused before any marker, so merging changes nothing. Turning it on is one reviewed line (adding it to that set) made together with the owner's record, after a further review of what arms A and B pin (below). No login and no credential is involved; this section authorizes no run and no spend.

| Item | Value |
|---|---|
| Billing | subscription login only (the profile is refused under `api` and with `followup_of` or `price_table`) |
| Primary limit | fresh input + cache creation + output; cap 400,000, stop 340,000 (exactly 85%) |
| Inclusive backstop | all four components, cache reads included; cap 6,000,000, stop 5,100,000 (exactly 85%, so the launcher's default allowance of 85 applies) |
| Wall clock | 2,700 s (45 minutes) |
| Arms | A, B or C; every other profile keeps arm C only |
| Cohorts | one per arm, at most three: marker `stage1-pilot-arm-<arm>.used` plus the authorization's own marker; the consumed `single-cohort.used` and the follow-up marker are not read or changed |

What the code does not do: it does not pin the arm B skill's commit (only the file hashes in `expected_config_files` bind it), it does not check that arm A has no skill beyond the pinned list, and a failure before any usage still spends that arm's one marker (only the owner removes a marker). Tests: `scripts/tests/test_harness_pilot_stage1.py` (25 tests).

### Follow-up cohort limits (`option_c`) and cost labels (one reviewed, authorized cohort)

The first Arm C cohort was stopped by its inclusive backstop after 37.6 s, because cache reads were 90.8% of that count, and its agents were ended before any result event, so its cost was not measured (see [arm-c-cohort-result.md](arm-c-cohort-result.md), which is unchanged). The owner authorized exactly one more Arm C cohort on API billing. Nothing else about the harness is redesigned.

`option_c` (constants in `real_run.py`, accepted only as the reviewed pair `api` + `option_c`; the subscription login and every other pair are refused before any marker):

| Limit | Counts | Cap | Stop |
|---|---|---|---|
| Primary | fresh input + cache creation + output (cache reads excluded, as in `option_b`) | 100,000 | 85,000 |
| Inclusive backstop | all four components, cache reads included | 2,000,000 | 1,800,000 |
| USD (best effort) | see "Cost labels" | 5.00 | 4.25 |
| Wall clock | | 3,600 s | |

The run stops on the first of the primary stop, the inclusive stop, the USD stop and the wall clock. 1,800,000 is 90% of its cap, so the launcher's per-limit allowance (`backstop_max_stop_percent`, default 85, accepted range 85 to 90) is raised to 90 for this profile only; the primary keeps its 85% rule. Two agents, no subscription fallback, no calibration, no Codex run, no third cohort. The earlier Console-attestation waiver is preserved and enforced: `option_c` is accepted only with `api_spend_control: "owner_waiver"` (an attested `option_c` is refused), and the result records `console_spend_limit_verified` false and the waiver notice, never an attestation.

One follow-up, fail closed. The one-shot markers are digest-bound: `authorization-<sha256>.used` per authorization plus one global marker. The consumed first cohort holds `single-cohort.used`, which is never read as permission, deleted or altered. `option_c` requires a `followup_of` field (the SHA-256 of the consumed first-cohort authorization) and the gate then checks, before creating anything, that `authorization-<followup_of>.used` exists and records that same digest and that `single-cohort.used` exists and records that same digest. The follow-up creates its own pair: `authorization-<its sha256>.used` and `single-cohort-followup.used`. A second follow-up, a re-run of the same authorization, an `option_c` without a consumed first cohort and an `option_c` whose numbers differ in any way are all refused. `followup_of` exists only in `option_c`; the closed key set refuses it elsewhere. The result records `followup_of`.

Cost labels. Every cost figure in `cost_accounting` carries a basis.

- `measured`: the agent's own terminal result event, `total_cost_usd`. This is the only measured cost. The existing `api_cost_usd` fields are measured only and are never filled from an estimate.
- `estimate`: an agent ended before a result event gets stream usage tokens (input, cache creation, cache reads, output, each call once) times an owner-supplied price table. The table is the optional `price_table` field of the digest-bound authorization (`model`, `usd_per_mtok` with exactly the four components, `source`, `retrieved_on`); its model must be the pinned model. With no table the estimate is `not_computed` and nothing is guessed. One cache-creation rate is applied to all cache writes (the stream's TTL split is not read), so an owner who wants the estimate not to understate supplies the higher rate.
- `not_computed`: no result event and no table, or an unmeasured usage component.

The best-effort USD stop acts on the best available total (measured where a result exists, otherwise estimated) as each usage event is read, and keeps the fail-closed rule for a result event with no valid cost. `cost_accounting` also records the totals at the stop decision and, separately, what accrued between the stop decision and the agents actually ending: `in_flight_tokens_after_stop_decision` under each limit, and `in_flight_after_stop_decision.estimated_usd` (always an estimate). `combined_basis` is `measured` only when every agent's figure is measured, `estimate` or `mixed` when every agent has a figure and some are estimates, `partial` when any agent has no figure (the sum covers the known part only and `combined_complete` is false; the same labels apply to `at_stop_decision`), and `not_computed` when nothing could be computed. The USD figures remain a best-effort software control: the Console limit is not verified (waived), the estimate uses partial stream usage, and the provider's bill can differ in either direction. A single Arm C result does not establish comparative superiority.

### Observed offline 2026-12-04, no login (what the pinned binary does with no credentials)

Method: the installed binary (`2.1.328 (Claude Code)`) was started only under `env -i PATH=/usr/bin:/bin HOME=<fresh scratch directory under $TMPDIR> LANG=C`, with no login and no credential
of any kind (so no model call was possible), a 25 s timeout and a process-group kill. Verbatim command lines (the scratch directory is named `<scratch>`):

```
env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C claude --version
  -> 2.1.328 (Claude Code)                                    (exit 0; no file created under <scratch>)
env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C claude auth status --text
  -> Not logged in. Run claude auth login to authenticate.     (exit 1)
env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C claude auth status --json
  -> {"loggedIn": false, "authMethod": "none", "apiProvider": "firstParty", "analyticsDisabled": false, "projectsDirectory": "<scratch>/.claude/projects",
      "configDirectory": "<scratch>/.claude", "loginExpiresAt": null, "consoleProfileSignInOffered": true}   (exit 1, 0.1 s)
env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C claude -p hi --output-format stream-json --verbose --model claude-opus-5-5 --effort high --strict-mcp-config
  --mcp-config '{"mcpServers":{}}' --no-session-persistence --disallowedTools WebFetch,WebSearch,Task --tools Edit,Bash --permission-mode acceptEdits
  --json-schema '{"type":"object"}'
  -> exit 1 after 1.4 s, three stream lines: a `system`/`init` event, an `assistant` message with model "<synthetic>", all usage figures 0, text "Not logged in · Please run /login"
     and `"error":"authentication_failed"`, and a `result` event with `is_error: true`, `terminal_reason: "api_error"`, `total_cost_usd: 0` and the same text.
```

Findings:

- **No browser, no model call, no network need was seen** on a logged-out start; the failure is immediate. The same run with a login would reach the model: it was never run.
- **An init event is emitted before authentication.** Its keys: `additional_directories, agents, analytics_disabled, apiKeySource, capabilities, claude_code_version, cwd, fast_mode_disabled_reason, fast_mode_state,
  mcp_servers, memory_paths, messaging_socket_path, model, original_cwd, output_style, per_turn_effort_active, permissionMode, plugins, product_feedback_disabled, session_id, skills, slash_commands,
  subtype, terminal_slash_commands, tools, type, ultrathink_available, ultrathink_typed_raises, uuid, view_mode`. With the flags above: `tools` = `["Bash","Edit","StructuredOutput"]` (**`--json-schema` adds a
  `StructuredOutput` tool**, so the pinned tool list given to the checklist must include it; the gate adds it itself whenever `schema_json` is set), `mcp_servers` = `[]`, `model` = the `--model` value
  (without `--model` it reported `claude-opus-5-5`), `permissionMode` = `acceptEdits`, `apiKeySource` = `none`, four built-in plugins (`cc-plugin-agents-md`, `cc-plugin-telemetry`, `cc-plugin-privacy`,
  `cc-plugin-plugin-authoring`, all `builtin`), and **`skills` = 18 built-in names**: `deep-research, design, design-sync, dataviz, update-config, verify, debug, code-review, simplify, batch,
  fewer-permission-prompts, doctor, loop, claude-api, workflow-authoring, run, run-skill-generator, plugin-authoring`. The checklist compares the skill list as a set with the pinned one, so the
  authorization's `skills` must list exactly what the init event reports for the pinned binary, built-in skills included (an empty list would make every run `harness_invalid`). The owner can read the exact
  list for the pinned binary with the no-login command above and the run's own flags. UNVERIFIED: that a logged-in start reports the same `skills` and `tools`.
- **Files the start creates under HOME** (relative to the scratch directory): `.claude.json` (and, for `auth status`, `.claude.json.lock/`), `.claude/backups/.claude.json.backup.<n>`,
  `.claude/plugins/store/cc-plugin-agents-md_builtin-<hash>.json`, `.claude/projects/<cwd-slug>/` (with `memory/`, and a `<session>.jsonl` in the first run, which did not pass `--no-session-persistence`),
  `.claude/sessions/`. The scan therefore ignores, in the evaluation home only, the subtree `.claude/plugins/store/` (which must be a real directory, never a link) and the two registry files `.claude/plugins/known_marketplaces.json` and `.claude/plugins/installed_plugins.json` (each must be a plain, size-bounded file holding a JSON object; only that structure is judged, never its content), and everything else under `.claude/plugins/` is still
  scanned. `.claude/backups`, `projects` and `sessions` are not on any scanned path. UNVERIFIED (not seen, not scanned either): `todos`, `statsig`, `shell-snapshots`, `cache`, `ide`.
- **Outside HOME:** the init event names `messaging_socket_path: /tmp/cc-socks/<pid>.sock`, and `/tmp/cc-socks/` holds `<pid>.sock` files on this host. The CLI therefore creates a socket outside the
  evaluation home; the launcher does not scan or isolate it.
- **A logged-out run is a no-spend run** and shows up as one zero-usage message: the result file's `no_nonzero_usage_seen` is true when the total of all usage figures is zero.

### Login storage and the owner's actions (official documentation, retrieved 2026-12-04, https://code.claude.com/docs/en/authentication and https://code.claude.com/docs/en/env-vars)

- On macOS the login is stored in the encrypted Keychain, with a fallback to `~/.claude/.credentials.json` (0600) when the Keychain rejects the write; on Linux it is that file. With `CLAUDE_CONFIG_DIR` set,
  the file lives under that directory and the Keychain entry is keyed to that directory. The documentation does not say how the Keychain entry is keyed when only `HOME` changes (as it does here, where
  the default configuration directory moves to `<eval-home>/.claude`): UNVERIFIED, and the observed `configDirectory` above shows only that the directory follows `HOME`. The owner must therefore log in
  under the evaluation home and confirm the status there, instead of assuming the login carries over.
- `claude auth status --json` (and `--text`) exists and answers `loggedIn`, `authMethod`, `apiProvider` without a prompt. It made no model call and finished in 0.1 s on the logged-out start; whether it
  contacts the account service when a login exists is UNVERIFIED, which is why the login check (`auth status --json`, no model call intended) keeps only those three keys, and it is now ALWAYS run by `preflight` and `run`. The value of `authMethod` for a subscription
  login was never observed; the gate requires `loggedIn: true`, `apiProvider: firstParty` and an `authMethod` EQUAL to the authorization's `observed_auth_method`, which the owner reads from `HOME=<eval-home> claude auth status --json` and confirms.
- Credential precedence puts `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY`, `apiKeyHelper`, `CLAUDE_CODE_OAUTH_TOKEN` and Anthropic profiles (`ANTHROPIC_PROFILE`, the federation variables, a profile file under
  `~/.config/anthropic`, which would sit under the evaluation home) above the subscription login, and a Console login can leave a saved API key that outranks it. The gate refuses the environment
  variables and the settings keys it can see; it cannot see a saved Console API key or a profile file, so the owner must log in with `claude auth login --claudeai` only, never `--console`, and confirm
  `authMethod`. This is an owner attestation (`login_type`), not something the harness can check.
- The agent environment carries six fixed variables, named in the official environment-variable reference (code.claude.com/docs/en/env-vars, retrieved 2026-12-04): `DISABLE_AUTOUPDATER=1` (disables automatic background updates),
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` (disables auto-updates, telemetry, error reporting, the feedback command and feature-flag fetching; any value, including `0`, turns it on),
  `DISABLE_TELEMETRY=1`, `DISABLE_ERROR_REPORTING=1`, `ENABLE_CLAUDEAI_MCP_SERVERS=false` ("stop Claude Code from fetching claude.ai MCP servers. Enabled by default for logged-in users") and `CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL=1` ("disable automatic registration of the official plugin marketplace"; read once, usually at a machine's first interactive launch, so its effect on a `-p` run in an already-used home is UNVERIFIED). Disabling feature-flag fetching could change behaviour of features that depend on flags; UNVERIFIED for this run. Nothing credential-like is added.
- Paid overage: the harness cannot see whether extra paid usage is switched on for the account. The authorization must attest `paid_overage_disabled: true`, and the owner must confirm it in the account
  settings before the run (owner action).

### Pinned settings: every field and what it must hold

| Field (`pinned_settings`) | Required | Must hold |
|---|---|---|
| `cli_path` | yes | absolute path of a file named `claude`; its SHA-256 is `cli_sha256` (the target of a link is hashed) |
| `cli_version` | yes | the first word of `claude --version` (for example `2.1.328`) |
| `model` | yes | a full model id such as `claude-...`; an alias (`opus`, `sonnet`, `default`) is refused |
| `effort` | yes | `low`, `medium`, `high`, `xhigh` or `max` |
| `prompt` | yes | the task prompt (not blank, not starting with `-`) |
| `tools` | yes, non-empty | the tool names the agents may have (letters, digits, underscore; `mcp__server__tool` is fine). The gate adds `StructuredOutput` to the checklist's pinned list when `schema_json` is set (observed) |
| `schema_json` | yes | a JSON object (the final-report schema) as a string; without it an agent that ends by itself leaves no final report and the run is an `abnormal_exit` |
| `permission_mode` | no | `""`, `default`, `acceptEdits` or `dontAsk`. For a headless `-p` run `acceptEdits` lets Edit work without a prompt; Bash needs an allow rule. UNVERIFIED which minimal set a real task needs |
| `allowed_tools` | no | `Name` or `Name(specifier)`: a bare `Bash`, `Write` or `Edit` is refused; a `Bash` specifier may not start or end with a wildcard stuck to a word, hold shell operators, or be only wildcards (accepted: `Bash(cargo test *)`, `Bash(git status)`, `Bash(git:*)`); a path specifier may not be path-wide (`Read(/**)`) |
| `extra_args` | no | only `--plugin-dir <dir>` and `--append-system-prompt <text>` |

### Pre-flight, then the operator runbook (every step is an owner action; nothing here is run by the repository's tests)

`real_run.py preflight` (same arguments as `run`) makes every gate check without writing a marker, creating the output directory or starting an agent: authorization and digest, the environment, host,
commit, scorer and checklist hashes, the CLI binary hash and `--version` line, the bundle and workspace hashes, billing keys, the launcher's own refusals (run root, evaluation home, canary, workspace links)
and the instruction-file scan (with the workspace standing in for the clones). The login is always verified: `<cli> auth status --json` runs under the evaluation home and must report `loggedIn` true, `apiProvider` `firstParty` and an `authMethod` equal to the authorization's `observed_auth_method` (never an API key, console, token or none). The CLI therefore runs twice in a preflight (`--version`, `auth status`), under the fixed agent environment variables, and can create runtime state files in the evaluation home; the instruction scan ignores the known ones. `real_run.py scan --print-pins --config <config> [--plugin-dir <dir> ...]` prints the `expected_config_files` that would pin the current tree exactly (and what cannot be pinned, such as symlinks); it reads only files and runs nothing.
**API-billing runs: check the key file's shape before spending a one-shot marker.** `python3 -B -I scripts/check_api_key_shape.py <key-file>` prints booleans only (never the content or its exact length) and exits 1 when the file cannot be an Anthropic API key (wrong prefix, wrong body length, not one visible-ASCII token, loose mode). The gate itself still reads metadata only. PASS means a plausible shape, not that the API accepts the key; a revoked or foreign-workspace key passes this check and fails with a 401 on the first call, which spends the one-shot marker with no data (this happened once). Only an authenticated call, authorized by the key's owner, can verify validity.

`real_run.py tree-hash --dir <directory>` prints the scorer's tree hash for `bundle_sha256` and `workspace_tree_sha256`.

0. Python 3.9 or newer (the gate tests pass on 3.9.6, 3.12 and 3.14 on the reference host; `preflight` and `run` refuse an older interpreter before doing anything). The gate and its probes never use `os.waitid`, which some macOS builds lack.
1. Create the private marker directory once: `mkdir -m 0700 ~/.are-real-run`. Fixed in code; it must not be inside the repository, run root, output, workspace, evaluation home, bundle or watched directories.
2. `run_root` must be an existing directory outside `$HOME` and outside this repository; `eval_home` must be its own directory and not your real home. Log in under it with the subscription
   (`HOME=<eval-home> claude auth login --claudeai`, never `--console`) and confirm with `HOME=<eval-home> claude auth status --text`. Leave no `settings*.json` there unless it is pinned in `expected_config_files`.
3. In the account settings, confirm that extra paid usage (overage) is OFF; the authorization attests it.
4. Write the canary to a file and `chmod 600` it. Never pass it on a command line.
5. Compute the pins: `shasum -a 256 "$(readlink -f "$(command -v claude)")"` for `cli_sha256`; `claude --version` for the version; `git rev-parse HEAD` for the frozen commit;
   `python3 -B -I evaluation/harness/score_cohort.py version` and `python3 -B -I evaluation/harness/checklist_2.py version`; `python3 -B -I evaluation/harness/real_run.py tree-hash --dir <bundle>` and `--dir <workspace>`;
   `claude auth status --json` under the evaluation home for `observed_auth_method`; the skills, tools and plugins the pinned binary reports (see the pin-derivation command below), and `real_run.py scan --print-pins` for `expected_config_files`; and `shasum -a 256 <file>` for every instruction or settings file you
   leave in place (`expected_config_files`; empty if none).
6. Fill in the two templates, `chmod 600` the authorization, and take its digest: `shasum -a 256 authorization.json`. Pass that digest on the command line.
7. Run `real_run.py preflight ...` until it reports `ok`. Choose an output directory that does not exist, and type the weekly usage percentage you see now.
8. Run `python3 -B -I evaluation/harness/real_run.py run --authorization authorization.json --authorization-sha256 <digest> --config config.json --canary-file canary.txt --out-dir <new-dir> --usage-before <percent>`.
9. Afterwards read `real-run-result.json`, then add the after percentage once: `real_run.py record-usage --result <out-dir>/real-run-result.json --after <percent>`. The files produced are the ledger, the
   transcript, the checklist inputs and record, `real-run-result.json`, and on an abort an `abort-record.json`. Scoring is a separate step.
    Pin-derivation command (offline, no login, no model call): `env -i PATH=/usr/bin:/bin HOME="$(mktemp -d)" LANG=C DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1 DISABLE_ERROR_REPORTING=1 <cli> -p ... --output-format stream-json --verbose --tools <tools> --json-schema '<schema>'` with the exact agent flags; read `model`, `tools`, `skills`, `plugins`, `mcp_servers`, `permissionMode` from the `system/init` line. A scratch HOME is mandatory: never run it with your real home or with credentials in the environment, and stop if it asks for a browser login. The agents' init event is compared with these pins on arrival (model exactly, tools, skills and plugins as sets, `mcp_servers` empty, `permissionMode`, and `cwd` equal to the clone); a difference ends both agents at once and the result names the fields (`init_mismatch`).
10. Operating notes: `mkdir -m 0700 ~/.are-real-run` is step 1 and must exist before `preflight` (preflight refuses without it). Run the launcher in a supervised terminal (`tmux`, or `nohup`), under `caffeinate -dimsu` so that macOS does not sleep, from a clean environment (`env -i PATH=/usr/bin:/bin HOME=<your home> LANG=C python3 -B -I ...`: the gate refuses a shell that holds `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or any other credential or billing variable), and do not close the terminal. Exit codes: 2 is a refusal or a failure (nothing may have started: read the message; a failure after the markers were written still consumed them), 4 is a cohort that ran but is not recordable (it spent tokens). SIGHUP, SIGTERM and SIGINT end both agent groups with SIGKILL and write the abort record and `real-run-result.json` with `cause: launcher_signal`; a second signal during cleanup changes nothing. A supervisor process (own session, a pipe from the launcher) kills the agent groups if the launcher itself disappears, even by SIGKILL; if the supervisor is killed as well nothing can clean up, which is why the terminal must be supervised. The wall cap is the larger of the monotonic and the wall-clock elapsed time, so a sleeping host cannot stretch the 60 minutes. After an init mismatch: read the field names from `init_mismatch` in the result, pin them in the authorization (or fix the setup), and the owner decides whether to remove the markers; the kill is not strictly zero-spend, because a request may already have been in flight. A SIGKILLed Claude agent sends no result event, so the transcript's tokens are `not_measured`; the authoritative numbers are the stream-based ones in `real-run-result.json`. `config_violations: []` describes a scan only when `start_scan_ran` / `end_scan_ran` say that scan ran. The nested scan covers instruction files by name and everything under `.claude/{skills,commands,agents,rules}` and `.claude/settings*.json` at any depth in each clone; plugin pins use `plugin:<index of --plugin-dir>`. `apiKeySource` is pinned (`api_key_source`, the value the init event reports for the subscription login; a value naming a stored API key, `user`, `project`, `org` or `temporary`, is refused; that list is from memory of the Agent SDK type and UNVERIFIED), and `agents` and `slash_commands` are pinned like `skills`.

    Owner-accepted risks (the run cannot be repeated, so these are accepted knowingly): the first logged-in init event has never been observed, so an init mismatch may burn the one shot; whether the keychain or token is keyed by HOME alone is unverified, and two agents refreshing one token concurrently may race; the minimal environment is untested with a login; stream counts have not been compared with billing; `--effort`, `--disallowedTools Task` and the `--json-schema` structured output are unverified against a logged-in run; an early cap stop with mostly unfinished tasks and an overshoot beyond 42,500 are probable; MDM and server-managed settings are not scanned; the probes' PATH is `/usr/bin:/bin`, so a CLI that needs another PATH entry to answer `--version` or `auth status` fails preflight rather than the run.
11. Practical notes. `watch_dirs`: existing directories that must stay untouched during the run (for example the bundle's held-out cases and the canary's directory); without one there is no file-access evidence and the gate refuses. The agents share one `eval_home`, so one agent's memory directory under `.claude/projects/` is readable by the other: this is an exposure the harness does not close, and it is recorded here rather than hidden. Grade-team walkthrough: a held-out control case at 60 minutes, 50,000 tokens and three repetitions per `protocol.md` is a separate, owner-decided step and is not what this single approved cohort provides. Overshoot: the stop is decided at 42,500 (85%) on the usage events seen, the agents are killed with SIGKILL, and calls in flight are never seen, so the final count can exceed 42,500 and, in the worst case, the 50,000 cap itself (`token_cap_exceeded`); the recorded overshoot is probably understated. A mistyped weekly percentage is corrected with `real_run.py correct-usage --result <file> --which before|after --value <n> --reason "<text>"`, which keeps the original and the reason in `weekly_usage.corrections`.
12. The markers now exist and the gate never removes them, whatever happened. If the run spent nothing (`no_nonzero_usage_seen: true`), or if it aborted after spending, the owner alone decides whether a second attempt is
    acceptable and removes `~/.are-real-run/authorization-<digest>.used` and `~/.are-real-run/single-cohort.used`. A run that spent tokens and was not recordable is still a spent run: removing the markers
    for it is a decision about the budget, not a technicality.

Not covered: the seed file is not read; the stream-based count has not been compared with the provider's billing; a deliberately hostile agent running as the same
user can still tamper with files the launcher trusts (see the isolation limits); the binary is hashed and then executed by its resolved path (one `realpath`, taken once), so a swap of the file's contents between the two is not excluded.

Sources (retrieved 2026-12-03): the Claude Code CLI reference (code.claude.com/docs/en/cli-reference), its headless mode page
(code.claude.com/docs/en/headless: stream-json, `system/init`, `system/api_retry`, SIGTERM exit status 143) and Agent SDK reference
(code.claude.com/docs/en/agent-sdk/typescript: usage field names), and the Codex non-interactive mode page
(learn.chatgpt.com/docs/non-interactive-mode: `--json` event types, `turn.completed` usage fields, `--output-schema`, `-o`,
`--ephemeral`, which the adapter never passes: mid-run Codex usage would come from the session files). Most flag names were also checked with `claude --help`, `codex exec --help` and `codex features list`, offline; `--append-system-prompt-file` appears in `claude --help` only inside the `--bare` description, so it is not allowlisted. Whether `codex exec` accepts `--` before the prompt is not shown by its help; the launcher instead refuses any pinned scalar that starts with a dash.
The sample streams in the tests are written by hand from those pages; they are not captured output, and the first line of each says so (`synthetic_sample`).

What the pages leave unsaid is recorded as `not_measured`, not guessed: whether the Codex `input_tokens` figure includes the cached
tokens (so neither is recorded, to avoid double counting under a definition that includes both), whether reasoning tokens are inside
`output_tokens`, the item schema, and instruction files in the Claude `init` event (absent, so the effective-configuration check stays open).

Codex extra arguments are placed before the `--disable plugins|apps|hooks|multi_agent` isolation flags so those come last; `-c features.*`, `--config` and `--disable` are not
allowlisted. Which of an `--enable` and a `--disable` for the same feature wins is not stated by the documentation (UNVERIFIED), and Codex has over two hundred feature flags that change between versions, so `--enable` fails closed: only a name on the reviewed `ENABLE_ALLOWLIST` passes (empty today, so every `--enable` is refused), and a name matching `plugin|hook|agent|app|mcp|proxy|browser|computer` is refused even if listed (for example `multi_agent_v2`, `plugin_hooks`, `remote_plugin`, `network_proxy`, `computer_use`, `browser_use`, `apps_mcp_path_override`).
Any pinned scalar that starts with a dash, a Codex prompt that equals a subcommand word (`resume`, `fork`, `review`, `help`), a model or effort outside a plain character set, an empty
version, and an allowed-tool specifier that is a wildcard in any script, non-ASCII or path-wide (`Read(/**)`) are refused. A bare `Bash`, `Write` or `Edit` entry, a `Bash` specifier that starts with `*` or ends in a `*` not preceded by a space or colon (`Bash(*a)`, `Bash(a*)`), or one that holds shell operators (`Bash(a;rm *)`), is refused; a `cli_version` is a plain version string and a prompt may not be blank. A usage confirmation is revoked by any non-ok `usage_check` in the stream, whichever comes first or last, and a `mismatch` aborts the cohort.

The Claude usage cross-check always ends in a marker: `ok`, `mismatch` (the result reported less than the stream: the cohort is not recorded, with an abort record) or `incomplete` (the
result carried no usable figure for a component). A Claude run with no `ok` marker, such as a killed run, records every token component as `not_measured`; the partial streamed
counts are still used for the 85% stop but are never offered as measured.

Still UNVERIFIED, flagged and not relied on: whether streamed `output_tokens` can be partial (assumed so), whether `result.usage` is cumulative over the whole run (assumed), which `--effort` values
the pinned version accepts (only a character set is enforced), the `--enable`/`--disable` precedence above, whether the Claude tool to disallow is named `Task` or `Agent` in the pinned version
(`--disallowedTools` carries `Task`; a wrong name disallows nothing), whether `--json-schema` yields a `structured_output` field in the
`result` event for this version, the path semantics of `--output-schema`, the login file locations, and how a rate limit surfaces in a terminal
`result` event (an `is_error` result mentioning a rate limit or a 429 is classified conservatively).

Pinned settings are validated: the permission mode must be one of default, acceptEdits or dontAsk, and the extra arguments for an arm are
limited to an allowlist per family (Claude Code: `--plugin-dir`, `--append-system-prompt`; Codex: `--enable` with a name on the reviewed, currently empty, feature allowlist).
`--plugin-dir` takes a path the owner supplies and Claude Code loads that directory's contents, and `--append-system-prompt` takes text: both are owner-reviewed inputs, not agent-supplied ones. Anything else, including `--dangerously-skip-permissions`, `--add-dir`, `--mcp-config` and `--settings`, is refused. A real adapter also needs
an owner authorization record in the launcher configuration (`real_run_authorization`); without it the launcher answers `NOT_RUN`. Today that value is only checked to be a non-empty string: it is a reference for the owner's record, not a verified credential, so it is a guard against an accidental real run, not against a deliberate one.

Claude Code usage is read per assistant message (once per message id) and cross-checked against the terminal `result` event's usage: where the result total is
larger the difference is added as one more entry (the maximum per component), where it is smaller the adapter flags `usage_mismatch`. The streamed
`output_tokens` of a message can be partial, so the 85% stop can still trip later than the true count; the cross-check only corrects the totals at the end.
Terminal errors that mention a rate limit, a usage limit, overload, 429 or 529 are recorded as a rate-limit signal. The pinned tool names are plain names,
the allowed-tool entries are `Name` or `Name(specifier)` with no comma, and an entry that widens to every command (`Bash`, `Bash(*)`) is refused.

## Isolation and attribution limits

Agents run as the same operating-system user as the launcher, so nothing here is isolation by privilege. The launcher does not run git
inside an agent's clone (it walks the files itself), runs git only on the origin with the repository-controlled hooks, monitors,
attributes and external programs switched off, and attributes each push only when the origin's ref log, its own post-receive hook log and
the commit's committer agree and the already-seen part of the ref log is unchanged. That detects inconsistency and raises the cost of
forgery; it does not stop an agent that deliberately rewrites both logs. The enforcing token definition and the caps are fingerprinted
into the ledger header's host class (`+pins-<hash>`) because the records have no field for them; a schema field is the recommended fix.
The launcher also checks that the checklist script is the frozen one by SHA-256 and cross-checks its verdict against its exit status.

Sealing and failure. The launcher reads a clone by walking its files and treats a clone it cannot read completely as unverifiable: an unreadable
directory, file or root, a root `.git` that is a link or a file, more than 20,000 directories or 50,000 files, a symlink or a special file. It
writes `transcript.json` and then `ledger.json` through a temporary file and a rename, as the last step after every step that can fail, so a
`ledger.json` beside a `transcript.json` marks a sealed cohort. On any abort it writes `abort-record.json` first, then removes a sealed-looking
`ledger.json` and `transcript.json` as best effort; the abort record takes precedence over those files even when a removal fails, and a reader
must treat any directory that holds an abort record as not recorded.

## Cap stops

A process the harness stopped is recorded with its real exit status (negative: a signal) and no final report; the launcher does not record
a zero it did not observe. checklist-1 read that as an abnormal exit, which contradicted ADR 0009 sections 3 and 5 (a cap stop is a valid
run). checklist-2 (`checklist_2.py`) exempts an agent only when its exit reason is `token_cap` or `time_cap`, the ledger holds the
matching `stop_started_by_harness` event and its single `agent_exit` has a negative exit code; `are_eval.py grade-team` applies the same
rule to the verdict it requires, and scores the agent's unreported tasks as not completed. The rule rests on the exit reason and status the launcher wrote, not on an independent per-agent observation (the stop event names no agent), so a signal that kills an agent after the stop began is exempted too, and a CLI that traps SIGTERM and exits with a positive status makes the cohort invalid (a known false-invalid risk for the CLI probes). Two stop events are ambiguous and exempt nobody. The launcher pins the checklist-2 SHA-256 and
refuses checklist-1. See `docs/evaluation/protocol.md` for the rule in full.
