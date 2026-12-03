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
`login_type: subscription`; the host (description, arch, OS name and version, CPU count, memory); and `expected_config_files`, the owner's pinned list of every
instruction or settings file that may exist (scope, path, SHA-256). The digest of the file is passed on the command line, so the content is bound: an edited file is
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
removes one**, not even after a failure before any spend (the result file then says `no_spend: true` so that the owner can decide). A refusal that happens before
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
the instruction and settings files it found that are not exactly what `expected_config_files` pins (in the clones, in every directory above a clone, the
evaluation home, managed settings locations, plugin directories), scanned before the markers are written (a mismatch refuses the launch for free) and again at the end
of the run. A symlink is never followed, login state files (`.claude.json`) are never read, and `checklist-record.json` states that both inputs were launcher-sourced.
Everywhere else an unreported value stays not checkable. What this does not see: user-level MCP servers that live in `.claude.json` (the agent's own init report of
`mcp_servers` is the only check), and a Claude Code version that reads configuration from a place not listed here.

Stop: the token stop is evaluated on every usage event as it is read (not only on the poll cadence), so no new call is allowed once the aggregate reaches 42,500.
(An event that arrives before both agents have started is not acted on at once; the poll loop, which runs from the moment both exist, decides then.) Agents are ended
with SIGKILL of their process group, so their recorded status is negative whatever the CLI would have done on SIGTERM (a CLI that traps it and exits 143 would otherwise
read as a crash, and the cohort would be voided under checklist-2); the real exit status is recorded, never invented. `real-run-result.json` records the final aggregate,
the aggregate at the stop decision, `overshoot_tokens = max(0, final - 42,500)`, the per-component and per-agent totals, the start and end times, the duration, model,
effort, CLI version and the host. The overshoot is probably understated: `output_tokens` in a stream message can be partial, and calls in flight when the agents are
ended are never seen. It is written beside the ledger on success and on abort once the markers were consumed; it is not a frozen schema and the ledger and transcript schemas are unchanged.

Weekly usage: `--usage-before` is required at launch; the after value is added with `record-usage`. Both are typed by the operator and write-once (a recorded value is
never replaced), with a limitations note (rounding by the provider, account-wide scope, no per-agent attribution). The harness never captures them.

### How a subscription login works under the evaluation home (offline findings, UNVERIFIED where marked)

Observed with `claude --help`, `claude auth --help` and `claude auth login --help` only (no model call; `claude auth status` was not run because nothing shows it makes no
network call): `claude auth login` signs in with the Claude subscription by default (`--claudeai`; `--console` is API billing and must not be used). The CLI keeps its
state under `$HOME/.claude*`; the launcher starts the agents with `HOME` set to the evaluation home and checks only that `.claude.json` exists there. UNVERIFIED: where the
OAuth token is stored when `HOME` is changed (a file under that home, or the macOS login keychain, which is shared by the user and would then not follow `HOME`). The owner
must therefore confirm the login works under the evaluation home before the run, with a command the owner judges free of model calls, and that the account is the intended
subscription. If the token lives in the keychain, the same subscription is used, which is the intent; the per-home separation then protects configuration, not credentials.

### Operator runbook (every step is an owner action; nothing here is run by the repository's tests)

1. Create the private marker directory once: `mkdir -m 0700 ~/.are-real-run`. It must not exist inside the repository, run root, output, workspace or evaluation home.
2. Log in under the evaluation home with the subscription (`HOME=<eval-home> claude auth login --claudeai`) and confirm it as described above. Leave no `settings*.json` there
   unless it is listed in `expected_config_files`.
3. Write the canary to a file and `chmod 600` it. Never pass it on a command line.
4. Compute the pins: `shasum -a 256 "$(readlink -f "$(command -v claude)")"` for `cli_sha256`; `claude --version` for the version line; `git rev-parse HEAD` for the frozen
   commit; `python3 -B -I evaluation/harness/score_cohort.py version` and `python3 -B -I evaluation/harness/checklist_2.py version` for the scorer and checklist hashes; the
   scorer's tree hash (`score_cohort.tree_hash`) of the bundle directory and of the workspace directory. For `expected_config_files`, hash every instruction and settings file
   you intend to leave in place (`shasum -a 256 <file>`); leave the list empty if there are none.
5. Write the authorization JSON (keys as listed above), `chmod 600` it, and take its digest: `shasum -a 256 authorization.json`. Pass that digest on the command line.
6. Choose an output directory that does not exist; type the weekly usage percentage you see now.
7. Run: `python3 -B -I evaluation/harness/real_run.py run --authorization authorization.json --authorization-sha256 <digest> --config config.json --canary-file canary.txt --out-dir <new-dir> --usage-before <percent>`.
8. Afterwards read `real-run-result.json`, then add the after percentage once: `real_run.py record-usage --result <out-dir>/real-run-result.json --after <percent>`.
   The files produced are the ledger, the transcript, the checklist inputs and record, `real-run-result.json`, and on abort an `abort-record.json`. Scoring is a separate step.
9. The markers now exist. If the run spent nothing (`no_spend: true`: a login or CLI error before any usage), only the owner decides whether to remove them
   (`rm ~/.are-real-run/authorization-<digest>.used ~/.are-real-run/single-cohort.used`). Otherwise leave them: that is what stops a second cohort.

Not covered: the seed file is not read; the stream-based count has not been compared with the provider's billing; a deliberately hostile agent running as the same
user can still tamper with files the launcher trusts (see the isolation limits); the binary is hashed and then executed by path, so a swap between the two is not excluded.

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
