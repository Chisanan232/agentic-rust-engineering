# Publication audit: licence, NOTICE, security and history

Status: findings recorded; nothing has been remediated. No setting was changed, no
history was rewritten, nothing was force-pushed, no tag or release was created and the
repository visibility is unchanged. Section 5 is a recommendation to the repository
owner, not a decision.

This record is public-safe by design: it reports categories and counts, reproduces no
matched text, and is checked by `scripts/check_hygiene.py`. It extends
[history-audit.md](history-audit.md), which holds the original history method and the
options; the counts below refresh that method.

## Scope and evidence base

- Audited revision: `main` at `bff5a427d777fc765e67dd16812263199d7f3909`, 2026-12-08.
  Counts change as commits land; rerun the commands to refresh them.
- Read-only throughout: `git`, `gitleaks` 8.30.1, read-only `gh` API calls and a
  fetch of the canonical Apache-2.0 text. Result labels: PASS, FAIL, NOT_VERIFIED.
- Not covered: CI run logs and artifacts, hidden objects GitHub may retain, comments
  and review bodies of pull requests (not re-read; see section 4), and any legal
  judgement. Nothing here is legal advice.

## 1. Licence

| Check | Result | Evidence |
|---|---|---|
| `LICENSE` is the unmodified Apache-2.0 text | PASS | Fetched the canonical text from the Apache Software Foundation. Both files are 11,358 bytes. After trimming leading and trailing whitespace they are identical (sha256 `283ea6cc2997a1a7...` for both); the only byte difference is one blank line at the start of the canonical copy against one at the end of `LICENSE`. |
| Release gate pins the file | PASS | `scripts/release_readiness.py` compares the whole-file sha256 (`c95bae1d1ce0...`) with a constant. The constant pins the committed file, not the canonical download, so the check above is what ties it to the standard text. |
| Declared licence agrees everywhere | PASS | `plugin.json`, `.claude-plugin/plugin.json` and the marketplace entry say `Apache-2.0`; `README.md`, `CONTRIBUTING.md` and `CHANGELOG.md` say the same; the hosting platform detects `Apache-2.0`. |
| Contribution terms | PASS | `CONTRIBUTING.md` states contributions are licensed under Apache-2.0 per section 5 of the licence, with no additional terms. No contributor agreement or sign-off requirement exists. |
| Third-party code vendored | PASS (none found) | 2,270 tracked files: 2,070 `.json`, 62 `.py`, 61 `.md`, 22 `.rs`, 22 `.toml`, 16 `.txt`, 7 `.lock`, 5 `.jsonl`, 4 without extension, 1 `.yml`. No vendored or third-party directory exists. |
| Python dependencies | Observation: not strictly stdlib-only | An import scan of all 62 `.py` files found one non-stdlib module family: `jsonschema` (and its `referencing` registry). It is used only in a unit test that skips when the package is absent, and ADR 0005 records the decision not to depend on it. The shipped utilities and CI need the standard library only. The shipped utilities and CI need the standard library only; a wording of "stdlib-only" is accurate for them, not for the optional cross-check test. |
| Rust dependencies in fixtures | PASS | Seven `Cargo.lock` files list only the workspace's own path crates; none has a registry or git `source`. Declared dependencies are path dependencies only. Fixture manifests set `publish = false`. |
| Copied text and fixtures | PASS with one gap | Skills, ADRs and research notes cite third-party sources by link or name; no block quotes were found in the landscape survey. Test-receipt fixtures imitate `cargo test` and `nextest` output with generic crate and test names. The repository does not state their provenance, so "synthetic" is an inference from content: NOT_VERIFIED as a recorded claim. |

Licence-header policy:

- No tracked source file carries a licence or copyright header; there is no `SPDX-License-Identifier`
  line anywhere. `LICENSE` and `NOTICE` are the only files with a copyright line.
- No document states a header policy. The practice is consistent (no headers in any file
  type), and Apache-2.0 does not require per-file headers, so this is a recorded fact, not a
  defect. An owner choice is open: keep the root-level licence only, or add short SPDX
  identifiers. Adding them would touch about 85 source files and must follow the holder
  decision below.

Copyright holder and NOTICE:

- `NOTICE` reads "Copyright 2026 The ARE authors". It names a collective, not a legal
  person or organisation, and gives no contact. The same string is the `author` and
  marketplace `owner` in the manifests.
- Missing, owner decision: whether the holder is an individual, an organisation or the
  collective; the legal name to use; whether a year range is wanted. This audit does not
  propose or invent a name.
- The release gate only checks that `NOTICE` is non-empty and names the licence, so it
  would pass with any holder text.
- `NOTICE` says the product includes no third-party source text. This agrees with the scans above.

Trademark and name (facts only):

- The project name contains the word "Rust", and the repository describes Claude Code
  and Codex plugin manifests. Documents and harness code name vendor products and link to
  their documentation. No logo or vendor mark is shipped.
- No trademark search was made. NOT_VERIFIED whether any name in the project needs
  clearance.

## 2. Security

| Check | Result | Evidence |
|---|---|---|
| Secret scan, history | PASS | `gitleaks git` with redaction: 493 commits scanned, 0 findings. |
| Secret scan, working tree | PASS | `gitleaks dir`: about 8 MB scanned, 0 findings. |
| Tracked content hygiene | PASS | `scripts/check_hygiene.py` exit 0 over 2,270 entries. |
| Workflow permissions | PASS | One workflow, `ci.yml`. Triggers are `pull_request` and `push` to `main`. There is no `pull_request_target` and no `workflow_run`; the workflow reads no secrets. Top-level `permissions: contents: read`. Checkout sets `persist-credentials: false`. The only action is pinned by full commit SHA. The job has a 15 minute timeout. Concurrency never cancels runs on `main`. |
| Repository-level workflow policy | Observation | Default workflow token is read-only and workflows cannot approve pull requests. Allowed actions are "all" and SHA pinning is not enforced by the platform, so pinning relies on review. |
| `CODEOWNERS` | Observation | One catch-all rule naming the repository owner account. |
| Reporting channel | Gap, owner decision | `SECURITY.md` states that no channel is guaranteed while the repository is private. Private vulnerability reporting is not available on a private repository, and the vulnerability-alerts endpoint returns not found. |

Options for the reporting channel after publication (none taken):

1. Enable private vulnerability reporting on the public repository and name it in `SECURITY.md`.
2. Publish a monitored security mailbox, with a stated expectation of response and no promise of a deadline.
3. Both, with the platform channel primary. This is the common choice and the one the
   file already anticipates.

`SECURITY.md` must be edited in the same change that makes the repository public, since
its pre-release paragraph would then be wrong.

Branch protection and merge method (read-only API):

- Branch protection and repository rulesets cannot be read or created on this plan while
  the repository is private (the API answers that a paid plan or a public repository is
  needed). So the default branch has no platform-enforced required checks, required
  reviews or force-push block today: NOT_VERIFIED as protected, and treated as unprotected.
  After publication these features become available; enabling them is an owner action.
- Merge methods allowed: squash, rebase and merge commit are all still enabled. Auto-merge
  is off. Deleting head branches on merge is off. Another session is migrating the merge
  policy; this audit changes nothing and records the state at the audit time only.

## 3. Release-readiness gates affected

`scripts/release_readiness.py` gates `license`, `notice`, `community-files`, `changelog`,
six checkers, `acceptance-report`, `history-audit` and `adrs`.

- `license`: unaffected; PASS and consistent with section 1.
- `notice`: passes on any non-empty text naming the licence, so it does not detect the
  open holder question. The holder decision is a human gate.
- `history-audit`: passes on file presence only. It does not know whether an option was
  chosen or executed; this document and the owner decision are outside that gate.
- `community-files`: `SECURITY.md` is present but its channel text becomes wrong at
  publication. A person must update it; the gate cannot see that.
- No gate covers branch protection, merge methods, the reporting channel or the
  committed-history exposure. They are human gates for the owner.

## 4. History: refreshed counts

Method as in [history-audit.md](history-audit.md), steps 1 to 6, repeated read-only at the
revision above. Only the commit, branch, pull-request and identity counts were refreshed;
blob-level and comment-level counts were not rerun and keep their earlier values.

| Category | Earlier audit | Now |
|---|---|---|
| Commits reachable from remote branches | 440 | 671 (3,524 blobs, 2,412 trees) |
| Merge commits | 111 | 177 |
| Remote branch heads | 66 | 89 |
| Tags | 0 | 0 |
| Pull requests | 68 (67 merged, 1 open) | 92 (91 merged, 1 closed) |
| Hidden pull-request refs | 69 | 92 |
| Commits with a private agent-session URL and trailer | 242 | 243 |
| Pull-request bodies with a session URL | 48 of 68 | 48 of 92 |
| Commits with a private tracker key | 94 | 166 |
| Merge commit subjects with a tracker key | 94 of 111 | 155 of 177 |
| Remote branch names with a tracker key | 65 of 66 | 88 of 89 |
| Pull-request titles with a tracker key | 68 of 68 | 92 of 92 |
| Pull-request head branch names with a tracker key | 68 of 68 | 92 of 92 |
| Pull-request bodies with a tracker key | 35 | 47 |
| Secrets by `gitleaks` | 0 | 0 |
| Author identities | 1 | 2 display names; every author and committer address is a platform no-reply address or the platform's web-merge identity |
| Co-author trailers | 340 | 508, all the same vendor no-reply identity |

Reading:

- The session-URL exposure has stopped growing: one added commit across 231 new commits,
  and none among the 30 commits on `main` since 2026-12-04. The tracker-key exposure keeps growing
  because it follows branch naming and pull-request title convention.
- The current tree is clean of both (hygiene PASS). All exposure is in history, branch
  names and pull-request pages.
- The sentence in the arms runbook that names a local helper script outside this
  repository, flagged by the earlier audit, is still present.
- The two author display names include a personal first name next to a no-reply address.
  Whether that is acceptable to publish is an owner decision; it is not a secret.

## 5. Recommendation (not a decision)

Recommended to the owner: Option 3 from the history audit, a fresh squashed public
repository from the reviewed tree, after the open owner decisions below.

Evidence that supports Option 3 over Option 2:

1. Option 2 (rewrite with a history filter) cleans commits and branch names only. The
   exposure also sits in pull-request pages: all 92 titles and head branch names carry a
   tracker key, 47 bodies carry one, 48 bodies carry a session URL, and 92 hidden
   pull-request refs keep the old commits reachable. Pull requests cannot be bulk edited
   or deleted through the normal interface, so a rewritten public repository would still
   publish them. Reaching the same outcome as Option 3 would need the repository to be
   deleted and recreated anyway.
2. The exposure grows with each commit and merge (commit messages with a tracker key rose
   from 94 to 166 between the two audits), so the longer history is kept, the larger the
   rewrite and the more stale ids it leaves.
3. Option 2 needs force-push authority and changes every commit id; Option 3 touches
   nothing in the existing private repository and is reversible.
4. No secret was found (0 by pattern and 0 by `gitleaks`), so nothing forces a rewrite
   for safety. The case is about tidiness and privacy of internal workflow, which a clean
   start achieves with the least risk.

Evidence that supports Option 2 (or 1):

- Option 1 or 2 keeps review history, commit ids and authorship credit. If the owner
  values public provenance of the evaluation work more than hiding the workflow, Option 1
  is the lowest-effort route, but it publishes the 243 session URLs and tracker numbering.

What Option 3 costs:

- Pull-request numbers, review discussion and every commit id do not carry over. The
  acceptance report names the evidence commit by id (a 40-character id on its evidence
  line), and any similar reference must be updated or reworded.
- Authorship credit and contribution history reduce to what the new commit records.
- The new repository needs its own settings from the start: merge method, branch
  protection, `CODEOWNERS`, reporting channel and a fresh audit of the result.
- Evaluation artefacts that cite pull requests or ids elsewhere need a reference sweep.

Open owner decisions this audit cannot make:

1. Choice among history options 1, 2 and 3.
2. Copyright holder and legal name for `NOTICE` and the manifests.
3. Whether to add per-file SPDX identifiers.
4. Security contact and vulnerability-reporting channel.
5. Allowed merge methods and branch protection after publication.
6. Whether the author display names, and vendor co-author trailers, are acceptable to publish.
7. The fixture provenance statement and whether any name needs trademark clearance.

## Reproducing

Run from the repository root; none of these writes anything but a scratch report file:

- `python3 -I scripts/check_hygiene.py`
- `gitleaks git --redact --no-banner -r <scratch-report> .`, then `gitleaks dir --redact --no-banner .`
- `git rev-list --remotes=origin` for commits, `--merges` for merges, `git ls-remote --heads origin` for branches
- `gh pr list --state all --limit 500 --json number,state,title,body,headRefName`
- `gh api repos/<owner>/<repo>` for visibility and the merge-method flags
- Compare `LICENSE` with the canonical Apache-2.0 text after trimming outer whitespace.
