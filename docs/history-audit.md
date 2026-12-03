# Git history audit

Status: findings recorded; no remediation has been performed. No history was rewritten
and nothing was force-pushed. Whether and how to remediate before the repository becomes
public is a decision for the repository owner; this document gives the facts and the
options, not the decision.

This record is public-safe by design and checked with the repository hygiene script: it
describes findings by category and count and reproduces no matched text, URL, tracker key,
identifier or secret.

## Scope and evidence base

- Audited revision: `main` at `06c94b953f2c751eb10d21fd0ff1149f6fb812f8`, 2026-12-03. The
  audit was read-only. Counts change as commits land; rerun the method to refresh them.
- Surfaces: every commit reachable from any remote branch (440 commits, 111 of them merge
  commits), 66 remote branch names, 0 tags, all commit messages and the author, committer
  and co-author identities, every distinct file version in that history (3,145 blobs),
  68 pull requests (67 merged, 1 open) with their titles, head branch names and bodies,
  78 conversation comments and review bodies, 0 inline review comments, 0 issues, 0
  releases.
- Repository settings observed (a fact, not a remediation): the repository is private,
  still allows squash, rebase and merge-commit merges, and offers no private
  vulnerability-reporting channel while private. Before the repository becomes public,
  a security-reporting channel and the allowed merge methods need an owner decision.
- Not covered: CI run logs and artifacts, repository settings outside the listed API
  reads, large-blob inventory, GitHub's hidden `refs/pull/*` refs (69 exist; they point at commits already
  counted when their branches were scanned), content that GitHub has deleted but still
  retains, and any non-UTF-8, compressed or encrypted blob (see the hygiene checker's
  documented limits).
- The repository is private. Everything below describes what would become visible if the
  existing history were made public as is.

## Method

All steps read only; no matched value was printed, only counts, categories and
commit ids when a reviewer must locate one.

1. Enumerate commits with `git rev-list --remotes=origin`; read each message with
   `git show -s --format=%B`.
2. Match each message, branch name, pull request title, body and comment against
   category patterns (below). Count items with at least one match, and also lines
   matched, so that one item with many lines is not mistaken for many items.
3. Enumerate every blob with `git rev-list --objects --remotes=origin`, read it through
   `git cat-file --batch`, and match the same patterns. Map hits back to path names to
   decide whether a hit is a real reference or a synthetic test fixture.
4. Read pull requests with `gh pr list --state all --json ...` and comments with
   read-only `gh api` calls to the pulls, issues and issue-comments listings.
5. Run an independent secret scanner (`gitleaks git`, 328 non-merge commits scanned,
   output redacted) in addition to the shape patterns.
6. Check author and committer identities with `git log --format`.

Categories and patterns: private agent-session URLs; trailer lines that carry them;
tracker keys (uppercase project prefix, hyphen, digits) and tracker URLs; absolute home
paths; e-mail addresses; the name of a private organization; operator-environment
governance vocabulary (names of private review or admission tooling); secret shapes
(cloud and platform key prefixes, private-key blocks, JWT shape, `key=value` assignments
with a long value); file names typical of key material.

## Findings

| Category | Where | Count |
|---|---|---|
| Private agent-session URL, with its trailer line | commit messages | 242 of 440 commits |
| Same, in pull request bodies | PR bodies | 48 of 68 PRs |
| Private tracker key | commit messages | 94 commits, 161 lines |
| Private tracker key | merge commit subjects | 94 of 111 merges |
| Private tracker key | remote branch names | 65 of 66 branches (all but the default branch) |
| Private tracker key | PR titles / head branch names | 68 of 68 / 68 of 68 |
| Private tracker key | PR bodies | 35 of 68 (all of them also among the 48 with a session URL) |
| Private tracker key | PR conversation comments | 2 of 78 |
| Operator-environment governance vocabulary | PR conversation comments (merge-review evidence) | 76 of 78 comments, on 67 PRs |
| Operator-environment governance vocabulary | PR bodies | 2 of 68 |
| Tracker key in a file | file versions in history | 1 version (a test docstring, since removed) |
| Tracker-URL-shaped text | file versions in history | 3 versions across 2 test paths, synthetic fixtures built to exercise the hygiene checker |
| Operator-environment governance vocabulary | file versions in history | 5 versions of 1 path, still present at the audited revision (see below) |
| Secrets, credentials, key material | commits, blobs, PRs, comments | 0 by pattern; 0 by `gitleaks`; 0 key-material file names |
| Absolute home paths | commits, blobs, PRs, comments | 0 |
| Private organization name | commits, blobs, PRs, comments | 0 |
| E-mail addresses other than a no-reply identity | commit messages, blobs | 0 in commits; 20 blob versions contain only reserved example domains |
| Author and committer identities | all commits | 1 author identity (a platform no-reply address); committer is that identity or the platform's own no-reply identity for web merges |
| Co-author trailers | commit messages | 340, all the vendor no-reply address |

Interpretation:

- The session URLs are the clearest public-release concern: they point at private
  agent sessions that no outside reader can or should open, and they identify tooling
  use. They are confined to commit messages and PR bodies; no file in the history
  contains one.
- Tracker keys are inert identifiers without the private tracker, but they expose the
  existence and numbering of an internal tracker and of internal project names. The
  repository owner has recorded that existing keys alone do not justify a rewrite.
- The merge-review comments describe a private operator workflow (admission and review
  evidence). They contain no secrets or personal data. They are visible through PR
  pages, not through the git history, so they are unaffected by a history rewrite.
- File-version hits: the tracker-URL hits are test fixtures that build such strings on
  purpose to prove the hygiene checker catches them; the one tracker key in a file was
  a docstring that a later commit removed. The governance-vocabulary hit is one tracked
  document today:
  the arms runbook names a local helper script that is not part of this repository.
  The hygiene checker does not flag it. Replace that sentence with a generic statement
  (for example "check available memory and disk before heavy work") in a separate small
  change; this audit does not make that edit.
- No real secret, credential, private key, personal path or personal e-mail address was
  found. If one is found when the audit is rerun, do not copy it into any issue, pull
  request or commit: report it privately and rotate it.

## Remediation options

No option below has been taken. Each states what it would change for existing links.

### 1. Leave history as is

Make the repository public with the 440 commits and 68 pull requests unchanged.

- Keeps every commit id, PR number and link stable; review history stays intact.
- Publishes the 242 session URLs (as dead or access-controlled links), the tracker
  keys, and the merge-review comments. Not recommended without an explicit owner
  decision that this exposure is acceptable.

### 2. Rewrite history before the first public push

Rewrite commit messages (strip the session trailer and URL, rewrite or drop tracker
keys) and branch names, for example with `git filter-repo`, then replace the remote
refs.

- Requires explicit owner authorization for the rewrite and for force-pushing; it is
  destructive to the current commit ids and cannot be done by a routine contribution.
- Every commit id changes from the first rewritten commit onward. References to ids in
  documents, in the acceptance report evidence line and in any PR text become stale.
- PR pages, titles, bodies, comments and head branch names live on the hosting platform
  and are not changed by a git rewrite; GitHub also retains `refs/pull/*` refs and may
  keep old objects reachable by id until garbage collection. Those would need separate
  editing, or deletion and recreation of the repository.
- Needs a backup of the old state first, a rerun of all checks on the rewritten tree,
  and a fresh audit of the result.

### 3. Publish a fresh squashed public repository from the current tree

Create a new repository containing one initial commit (or a small curated series) of the
reviewed tree, with a clean message and the license and notices already present.

- Leaves the existing private repository and its history untouched; nothing is
  force-pushed and no id changes in the private one.
- Existing PR numbers, links, review discussion and commit ids do not carry over; the
  public project starts with no history. Documents that cite commit ids (such as the
  acceptance report evidence) must be updated or reworded.
- Contribution history and authorship credit are reduced to what the new commit records.
- Simplest way to guarantee the public repository holds none of the categories above,
  because there is nothing earlier to contain them. Verify with the hygiene checker and
  a fresh audit of the new repository.

### Going forward (independent of the choice)

New commits and PR bodies already omit session URLs and trailers. Branch names and PR
titles still carry tracker keys by workflow convention; if the repository becomes
public, either change that convention for public work or accept that those names
reveal the tracker's numbering.

## Decision and next step

The decision between the options belongs to the repository owner. Until it is made,
A release-readiness check is intended to treat this document's presence as a gate but
not to treat any option as chosen, and no tag, release or visibility change is implied by
this record.

To refresh the numbers, repeat the method on the then-current default branch and update
this page in the same change that records the owner's decision.
