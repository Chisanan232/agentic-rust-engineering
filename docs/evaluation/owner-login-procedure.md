# Owner procedure: evaluation-home login and billing checks

Status: a procedure for the repository owner. No step here has been run by an agent, no
credential is held by this repository, and no model call is made by any step. It prepares the
inputs that the gated single-cohort path (`docs/evaluation/harness.md`, "Gated single real
cohort") asks the owner to attest or pin. It does not authorize a run.

Everything in angle brackets is a local value the owner chooses. Nothing below is to be copied
into a pull request, ticket or log: the observed values go only into the owner-held
authorization file.

## What the procedure establishes, and what it cannot

| Claim | How it is checked | Strength |
|---|---|---|
| The evaluation home holds a login | `claude auth status --json` with `HOME=<eval-home>` | observed |
| The login is a subscription login, not Console/API billing | the observed `authMethod` and `apiProvider` fields, plus how the login was started (`--claudeai`) | observed for the fields, owner attestation for the plan |
| No API key or token reaches the agents | launcher environment scan, settings scan, `api_key_source` pin | partly observed by the launcher |
| Paid extra usage is off | the owner's account settings page | owner attestation only: the harness cannot see it |
| Weekly usage before and after | the owner reads the percentage from the account usage page | owner-supplied, rounded by the provider, account-wide |

## Steps

1. **One-shot marker directory.** Create it once, as the owner, with a private mode:
   `mkdir -m 0700 ~/.are-real-run`. The gate refuses to run if it is missing, not owner-owned
   or not mode 0700. Never delete a marker file inside it to re-run; that is a separate
   owner decision.
2. **Evaluation home.** Create one private directory for the cohort, outside the repository,
   the run root, the output directory, the workspace and the bundle: `mkdir -m 0700 <eval-home>`.
   Leave it empty before login (the CLI's own runtime state appears there afterwards; the
   launcher scan ignores that subtree). Do not place a `.claude/` settings file, `CLAUDE.md` or `.mcp.json` in it.
3. **Clean shell.** Use a shell that does not export `ANTHROPIC_API_KEY`,
   `CLAUDE_CODE_OAUTH_TOKEN`, a cloud-provider switch or any other credential variable. The
   simplest way is to run each command below under `env -i` as shown.
4. **Log in with the subscription.** Run it yourself, interactively; an agent must not:

   ```
   env -i PATH=/usr/bin:/bin:<dir-of-claude> HOME=<eval-home> LANG=C TERM="$TERM" \
     claude auth login --claudeai
   ```

   Never pass `--console`, which selects API-usage billing. Complete the sign-in in the browser
   with the subscription account. Do not copy files from another home, do not paste a token and
   do not run a prompt: signing in is an authentication action, not a model call.
5. **Verify what the login is.** Still under `env -i` and the same `HOME`:

   ```
   env -i PATH=/usr/bin:/bin:<dir-of-claude> HOME=<eval-home> LANG=C \
     claude auth status --json
   ```

   Read only three fields: `loggedIn` (must be `true`), `apiProvider` (must be `firstParty`; the
   launcher refuses any other value) and `authMethod`. Write
   the exact `authMethod` string you see into the authorization file as
   `observed_auth_method`; do not guess its spelling, because the launcher compares it with
   its own observation and refuses a mismatch; it also refuses a method string that names an API
   key, console or token path. That check is a denylist, so it cannot prove the plan: the plan
   remains your attestation. `claude auth status` makes no model call. Do
   not share the rest of the output, which can identify the account.
6. **API-key source.** `api_key_source` is the `apiKeySource` that the agent's `init` event
   reports; no logged-in `init` event has been observed yet, so it cannot be read before the
   run. Pin the value the template allows for a subscription login (never a user, project,
   organization or temporary key source; pin the not-reported marker only if the event is
   expected to omit the field, since the launcher requires an exact match either way). The
   launcher compares the first `init` event with the pin and ends both agents at once on a
   mismatch. That can consume the one-shot marker with almost no spend; removing a marker is
   then an owner decision. Also confirm no API key is saved in the account's own settings.
7. **Paid extra usage off.** In the account's usage or billing settings, confirm that extra
   (pay-as-you-go) usage is switched off and that no API-billing credit applies to this login.
   Then set `paid_overage_disabled` to true in the authorization file. This is your attestation;
   if the page cannot be reached or the setting is unclear, leave the attestation false and the
   run stays refused.
8. **Weekly usage window.** Choose a quiet window that does not cross the weekly reset. Just
   before launch read the weekly usage percentage and pass it as `--usage-before`; after the
   run read it again and record it with `record-usage`. Both values are yours; the harness never
   reads them.
9. **Undo.** To discard the login: `env -i ... HOME=<eval-home> claude auth logout`, then remove
   `<eval-home>` yourself after checking that nothing else uses it.

## API mode (existing Console API key instead of the subscription login)

Owner waiver (2026-12-09): steps 2 and 3 below (Console spend limit, credit balance) apply only with `api_spend_control: console_limit_attested`. Under `owner_waiver` they are not performed and not claimed; see harness.md, "Owner waiver".

The owner amended the single cohort to run on API credits. The subscription procedure above is unchanged and stays the default; this section replaces steps 3 to 8 only for an
authorization with `billing_mode: "api"`. Nothing here has been run by an agent, and the key never goes into chat, a ticket, a pull request, a shell argument or a log.

1. **Key file.** Put an existing Console API key into a file outside the repository, the run root, the output directory, the workspace, the evaluation home, the bundle and
   the watched directories, with a method that does not echo it and does not put it on a command line: for example create the file private first
   (`umask 077; : > <key-file>`), then paste the key into your editor and save, or pipe it from a password manager's command that writes to stdin. Then
   `chmod 600 <key-file>` and check `ls -l <key-file>`: a regular file (never a link), mode `-rw-------`, owned by you, non-empty. The harness checks only these properties at
   preflight and reads the content once, at spawn.
2. **Spend limit.** In the Console, set a workspace spend limit at or below USD 5 for the workspace the key belongs to, and confirm it is the key's workspace. This is the real
   bound on spend: the harness cannot see it, and it can only stop agents that report a cost when they finish. Set `console_spend_limit_attested` to `true` only after doing this.
3. **Credits.** Use existing credits only: no auto-reload or auto-purchase, and no subscription fallback. Read the credit balance before the run from the Console billing page
   and write it, in US dollars, as `api_credit_balance_before_usd`.
4. **Environment.** Make sure none of the denied variables (`ANTHROPIC_API_KEY` included) is set in the shell that starts the gate: the key is not ambient.
5. **Authorization.** The API-mode authorization carries `billing_mode`, `limits_profile: "option_b"` with its `backstop_*` fields, `api_key_file`, `api_spend_cap_usd: 5.0`,
   `console_spend_limit_attested`, `api_credit_balance_before_usd`, and `api_key_source` pinned to the value the CLI reports for an environment key (expected
   `ANTHROPIC_API_KEY`; not yet observed). It has no `login_type`, `paid_overage_disabled` or `observed_auth_method`. Run `real_run.py preflight` with `--api-billing` instead of `--usage-before`.
6. **After the run.** Read the credit balance again and record it: `python3 evaluation/harness/real_run.py record-api-balance --result <result> --after-usd <dollars>`.
   The difference of the two balances is the actual spend; compare it with the result's `api_cost_usd`.
7. **Afterwards.** Revoke or rotate the key if it was ever exposed, and delete the key file when the cohort is done.

## Known unverified points (carried into the run record)

- Where the CLI stores a login for a non-default `HOME` (a file or the host keychain) was not
  observed with a real login. The first `auth status` in step 5 is the first observation; if it
  reports `loggedIn: false` after a successful sign-in, stop and do not work around it by
  copying credentials.
- A token refresh during the run could write to a location the launcher scan does not cover.
- Managed or MDM settings are not scanned; confirm none apply to this account.

The preregistration record lists the other accepted risks. Authorization for the single cohort
is recorded elsewhere and is unchanged by this document.
