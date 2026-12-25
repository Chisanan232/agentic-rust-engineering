# Pin freeze checklist: the single Arm C cohort

Status: procedure only. No pin is frozen, nothing here is a value, and no run has been made. This is the working list for freezing the pins of [ADR 0009](../adr/0009-preregistration-of-the-comparative-experiment.md) section 9, as amended for one Claude Code Arm C cohort billed to API credits (amendment 2 of section 9). The authority for what the code does is [harness.md](harness.md) and `evaluation/harness/real_run.py`; the authority for what is recorded is [preregistration-record.md](preregistration-record.md). Where this list and the code differ, the code wins and this list is wrong.

Nothing real is committed: no authorization file, canary, bundle seed, bundle, API key, prompt text or marker. Placeholders are written `<like-this>` and stand for an owner-held path or value.

## 1. The pins

"Gate" means `real_run.py preflight` and `run` refuse when the pin is missing or does not match. "Record" means ADR 0009 section 9 wants it recorded before the run, whether or not the gate reads it.

| Pin | Where the value comes from | Held where | Gate | Record |
|---|---|---|---|---|
| Frozen ARE commit (`frozen_are_commit`) | `git rev-parse HEAD` in a clean checkout at the freeze commit M1 | committed hash (this record, in M2) and the authorization | HEAD must equal it, tracked files clean | yes |
| Scorer hash (`scorer_sha256`) | `python3 -B -I evaluation/harness/score_cohort.py version` (the combined hash) | committed hash | must equal the file on disk | yes, with the per-file hashes |
| Checklist hash (`checklist_sha256`) | `python3 -B -I evaluation/harness/checklist_2.py version` | committed hash | must equal the file on disk and the launcher pin | yes |
| CLI SHA-256 (`cli_sha256`) | `shasum -a 256 "$(readlink -f "$(command -v claude)")"` | committed hash | binary hashed before it is executed | yes |
| CLI version (`cli_version`) | first word of `claude --version` | committed value | must equal the live `--version` line | yes |
| Model, effort | the owner's choice: a full model id, never an alias; one of low, medium, high, xhigh, max | committed value | model compared with the init event; effort is passed as a flag and not compared | yes |
| Tools, skills, plugins, agents, slash commands, permission mode | the offline pin-derivation command in [harness.md](harness.md) (scratch home, no credentials, no model call), read from the `system/init` line | committed lists | init event compared on arrival; a difference ends both agents | yes |
| `api_key_source` | the `apiKeySource` the init event reports for an environment key; expected `ANTHROPIC_API_KEY`, UNOBSERVED | committed value | first init event must equal it exactly | yes |
| Bundle tree hash (`bundle_sha256`) | `python3 -B -I evaluation/harness/real_run.py tree-hash --dir <bundle>` (equal to the line `bundle.py create` prints) | committed hash | re-hashed at preflight and again at spawn | yes |
| Workspace tree hash (`workspace_tree_sha256`) | `python3 -B -I evaluation/harness/real_run.py tree-hash --dir <bundle>/workspace` | committed hash | re-hashed at preflight and again at spawn | yes |
| Canary SHA-256 | printed by `bundle.py create` as `canary_sha256`, or `shasum -a 256 <canary-file>` | committed hash; the canary file is owner-held | the gate reads the canary file (mode 0600) | yes |
| Prompt hash | `python3 -B -I evaluation/harness/bundle.py hash <prompt-file>` | committed hash; the prompt file is owner-held | none beyond the authorization digest, which binds the prompt text | yes |
| Report schema hash | hash of the exact `schema_json` string, no trailing newline: `printf '%s' '<schema-json>' \| shasum -a 256` | committed hash | shape checked by the gate | yes |
| Task family, case id (`task_family`, `case_id`) | the bundle's case id is `heldout-bundle-v1` unless `--case-id` was passed; the family is the owner's name for it | committed values | identifier shape only | yes |
| Authorization digest | `shasum -a 256 <authorization.json>` | committed hash after the file is final; the file is owner-held | an edited file is refused | yes |
| Limits and USD stops | constants `OPTION_B_PRIMARY`, `OPTION_B_BACKSTOP`, `API_SPEND_CAP_USD`, `API_SPEND_STOP_USD` in `real_run.py`; the file must equal them | the code at M1 | equality with the constants | yes (by the commit) |
| Host record (`host`) | the host the cohort runs on (arch, OS, CPU count, memory) | committed description | arch and OS name must equal the observed ones | yes |
| `expected_config_files` | `real_run.py scan --print-pins --config <config.json>` | owner-held in the authorization | the instruction and settings scan must match it exactly | no |
| API key file (`api_key_file`) | the owner's private key file | owner-held, outside git, mode 0600, never opened by the checks | metadata only at preflight, read once at spawn | no value, ever |
| Bundle seed | drawn by the owner into a mode 0600 file | owner-held, never committed, never recorded | not read by the gate | no |
| Spend control (`api_spend_control`) | the owner's choice: `console_limit_attested`, or `owner_waiver` (the owner waived the Console confirmation, 2026-12-09) | owner-held in the authorization | one of the two values | recorded with the result |
| Credit balance before (`api_credit_balance_before_usd`) | only under `console_limit_attested`: the owner reads it in the Console. Under `owner_waiver`: no owner step, the field is null or absent | owner-held in the authorization | a number, or null/absent under the waiver | recorded with the result |
| Console spend limit attestation | only under `console_limit_attested`: the owner sets a workspace spend limit at or below USD 5.00. Under `owner_waiver`: no owner step; `console_spend_limit_attested` is `false` and `owner_waiver_record` names the owner decision | owner attestation, or the waiver record, in the authorization | `true` (attested) or `false` plus the record (waiver); the harness cannot see the Console either way | yes |

Not pinned for this cohort, by the amendment: a cell-order seed (NOT_APPLICABLE), the Arm B skill, any Codex pin or probe (NOT_AUTHORIZED).

### Authorization file in API mode

`real-run-authorization.template.json` is the subscription-mode template and does not validate in API mode. For the API pair (`billing_mode` `api`, `limits_profile` `option_b`) the key set is exactly: the subscription template's keys, minus `login_type`, `paid_overage_disabled` and `observed_auth_method`, plus the following. The key set was checked against `validate_authorization`; placeholder values are not validated, and preflight validates the real values.

```json
{
  "billing_mode": "api",
  "limits_profile": "option_b",
  "token_components": ["cache_creation", "input", "output"],
  "token_cap": 100000,
  "stop_threshold": 85000,
  "backstop_components": ["cache_creation", "cache_read", "input", "output"],
  "backstop_cap": 450000,
  "backstop_stop_threshold": 380000,
  "wall_cap_s": 3600,
  "api_key_file": "<absolute path of the owner's private key file>",
  "api_spend_cap_usd": 5.0,
  "api_spend_control": "<console_limit_attested or owner_waiver>",
  "console_spend_limit_attested": "<true under console_limit_attested; false under owner_waiver>",
  "api_credit_balance_before_usd": "<number: the owner-read balance; omit or null under owner_waiver>",
  "owner_waiver_record": "<only under owner_waiver: one line naming the owner decision, at most 300 characters>",
  "api_key_source": "<the apiKeySource an environment key reports>"
}
```

## 2. Ordered freeze steps

M1 is the freeze commit: the commit on `main` that holds everything the run executes (the harness, the scorer and checklist, the skill, this checklist). M2 is a later, documentation-only commit that records the pin values. The launch must run from M1 because the authorization pins `frozen_are_commit` and the gate requires HEAD to equal it; a commit cannot contain its own hash, so the record of the values has to come after M1 and cannot be part of it.

1. Land every code and documentation change the run depends on, then stop. Anything merged after M1 that touches `skills/`, `.claude-plugin/`, `plugin.json` or `evaluation/harness/` changes a pin.
2. Owner actions, nothing in git: create `~/.are-real-run` (mode 0700), the run root outside `$HOME` and this repository, and the evaluation home as its own directory. Confirm the key file is mode 0600, owned by the owner and non-empty, by metadata only. Under `console_limit_attested`: set the Console workspace spend limit at or below USD 5.00, read the credit balance and confirm auto-purchase is off. Under `owner_waiver` these Console steps are not performed and not claimed.
3. Note the commit D0 at which bundle drafting starts: `git rev-parse HEAD`.
4. Draw the bundle seed and the canary into two mode 0600 files outside any git tree. Create the bundle: `python3 -B -I evaluation/harness/bundle.py create --out <bundle-dir> --seed-file <seed-file> --canary-file <canary-file>`. It prints `bundle_sha256` and `canary_sha256`.
5. Check that the workspace compiles and the hidden and guard tests behave (see blocker 6) before spending the one shot.
6. Compose the prompt from the bundle's task texts and write it to an owner-held file. Hash it with `bundle.py hash`. Hash the report schema string.
7. Choose M1 (`git rev-parse origin/main` after step 1). Check the ARE freeze: `git diff --stat <D0> <M1> -- skills/ .claude-plugin/ plugin.json evaluation/harness/bundle.py` prints nothing (the bundle was built with the code at D0; if bundle code changed, rebuild the bundle at M1).
8. Make a clean detached checkout at M1 and work only from it: `git worktree add --detach <launch-dir> <M1>`, then `git -C <launch-dir> status --short` prints nothing.
9. In that checkout compute every pin of section 1: `git rev-parse HEAD`, the scorer and checklist versions, `tree-hash` of the bundle and its `workspace/`, the CLI hash and version, the init-event lists, and `scan --print-pins`.
10. Fill the authorization and configuration files (owner-held), `chmod 600` the authorization, take its digest.
11. Run preflight until it reports `ok` (command below). Preflight writes no marker and starts no agent; it does run `claude --version`.
12. Record the values in M2: add them to the pre-registration record, (historical step, written under ADR 0009: since 2026-12-25 ADR 0009 is superseded by [ADR 0011](../adr/0011-forward-only-successor-to-adr-0009.md), and new rows go in the [successor record](successor-preregistration-record.md)) mark ADR 0009 accepted only when every required row of amendment 2 is recorded, and merge M2 by pull request. M2 must not touch `skills/`, `.claude-plugin/`, `plugin.json` or `evaluation/harness/`. The launch checkout stays at M1 and M2 is not in it.
13. Launch from the M1 checkout (command below). Afterwards read `real-run-result.json`; under `console_limit_attested` read the credit balance and run `record-api-balance`; under `owner_waiver` `record-api-balance` is optional (`--after-usd` may be omitted).

## 3. Commands

Every path in angle brackets is an owner path. Run from the root of the clean detached checkout at M1.

```
# preflight: every gate check, no marker, no agent
env -i PATH=/usr/bin:/bin HOME=<owner-home> LANG=C python3 -B -I evaluation/harness/real_run.py preflight \
  --authorization <authorization.json> --authorization-sha256 <digest> \
  --config <config.json> --canary-file <canary-file> --out-dir <new-output-dir> --api-billing

# launch: consumes the one-shot markers; run it in a supervised terminal
env -i PATH=/usr/bin:/bin HOME=<owner-home> LANG=C caffeinate -dimsu python3 -B -I evaluation/harness/real_run.py run \
  --authorization <authorization.json> --authorization-sha256 <digest> \
  --config <config.json> --canary-file <canary-file> --out-dir <new-output-dir> --api-billing

# after the run
python3 -B -I evaluation/harness/real_run.py record-api-balance --result <new-output-dir>/real-run-result.json --after-usd <dollars>
```

`--api-billing` replaces `--usage-before`; exactly one of the two is accepted, and it must agree with the authorization's `billing_mode`. The output directory must not exist. The launcher's own environment must hold no credential or billing variable, which is what `env -i` is for; the key reaches only the two agent processes, read from the key file at spawn. The configuration file names `workspace_dir` (the bundle's `workspace/`), `run_root`, `eval_home`, `bundle_dir` and `watch_dirs`.

## 4. Remaining blockers

"Gate" means the code refuses without it. "Interpretation" means the run can start but the result is weaker or a claim is unavailable. Status is as of the commit this page was written against.

| # | Blocker | Gate or interpretation | Detail |
|---|---|---|---|
| 1 | `apiKeySource` for an environment key has never been observed | Gate (a pin is required); a wrong pin ends both agents at the first init event and consumes the one shot | The init event is emitted before authentication, so the string may be readable offline with a placeholder that is not a real key. That is an owner decision because it makes an authentication attempt; it was not done here. |
| 2 | The first init event with an environment key is unobserved, as is whether the CLI prefers it over a login in the evaluation home | Gate (init comparison) and interpretation | The init `apiKeySource` check is the only guard against a silent subscription fallback. |
| 3 | The owner's written confirmation of the `option_b` numbers and the derived USD 4.25 stop is not recorded; the record's `option_b` row is `PENDING` | Process; the gate does not read it | ADR 0009 amendment 2 states the numbers. The row must be recorded before the ADR is marked accepted. |
| 4 | No grading case exists for the held-out bundle (`heldout-bundle-v1`) under `evaluation/cases` | Interpretation; not needed to launch | `are_eval.py grade-team --case` needs one, so no eval-result v2 can be produced until a case is added after the run. The scorer record does not need it. |
| 5 | The real Claude adapter does not report evidence uses, so there is no stale-evidence collector for it | Interpretation; not needed to launch | Stale-evidence reuse is `not_measured` for this cohort and that hypothesis is unaddressed. The record's scorer row names the collector as part of the frozen set; it is incomplete and must be recorded as such. |
| 6 | The compile and test check of the generated bundle is `NOT_RUN` | Not required by the gate; strongly advised | It is an opt-in test (`ARE_BUNDLE_CARGO=1`) that runs cargo, so it needs resource admission and `ARE_BUNDLE_CARGO_RUNNER`. A bundle that does not build or whose hidden tests cannot pass wastes the one shot and the result cannot be read. |
| 7 | The CLI flags `--effort`, `--disallowedTools Task` and `--json-schema` structured output, and the init lists of a run that can reach the model, are unverified | Gate (init comparison) and interpretation | A mismatch ends both agents. The risk list is in the record and in [harness.md](harness.md). |
| 8 | `total_cost_usd` being cumulative for a whole run is unverified, and the USD stop acts only after an agent's terminal result | Interpretation | The token limits are the live protection; 85,000 primary tokens is not proven to be under USD 5. Under `console_limit_attested` the Console spend limit and the balance read after the run are the real bound and the gate requires only the attestation; under `owner_waiver` there is no verified bound and the USD stop is best-effort. |
| 9 | Bundle authorship independence from the author of ARE, and who writes the prompt | Process | Nothing in the code enforces it; the owner decides before the bundle is drafted. |
| 10 | Host admission confirmation, the evaluation home, the run root, the Console spend limit and the credit balance (owner actions not yet confirmed here, or waived by the owner under `owner_waiver`) | Gate for the paths and the attestation; process for the rest | Confirm each by metadata only; the key file's content is never read. |
| 11 | No helper that prints all pins in one run exists | Neither | Each pin has a one-line command above, and preflight compares every one with the file or command that exists at that moment, so a mistyped value is refused rather than recorded. A helper was judged unnecessary. |

Not a blocker, and stated so it is not rediscovered: the Arm B skill, the Codex probe and the cell-order seed are not needed (amendment 2).
