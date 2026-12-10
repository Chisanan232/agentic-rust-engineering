# Publication tree: preparing a fresh repository

Status: preparation only. This page and `scripts/build_publication_tree.py` produce and
check a directory; they create no repository, push nothing, tag nothing and change no
visibility. Creating the repository, attribution wording, visibility and any tag or
release are separate owner decisions, listed in the last section.

It implements Option 3 of [history-audit.md](history-audit.md) as recommended by
[publication-audit.md](publication-audit.md): a new repository that starts from the
reviewed tree, so none of the history exposure recorded there (private session URLs,
tracker keys in commit messages, branch names and pull-request pages) carries over. The
existing private repository is left unchanged and remains the record of the work.

Public-safe by design: no matched text, account name, URL or identifier is reproduced.

## Procedure

1. Pick the commit to publish: a reviewed commit of the default branch, named by full sha.
2. Export into a new, empty directory outside the source repository:

   ```
   python3 -I scripts/build_publication_tree.py --commit <sha> --output <new-dir>
   ```

   Add `--json` for a machine-readable manifest. Exit 0 means exported and verified,
   1 means verification findings (the directory is left for inspection and must not be
   published), 2 means a usage or environment error. The script refuses an output that
   exists and is not empty, that is a symlink, or that lies inside the source repository
   (or the repository it is a worktree of). It only reads the source (`rev-parse`,
   `ls-tree`, `cat-file`), reads committed content rather than the working tree, and
   refuses symlinks and submodules.
3. The script excludes the paths in `EXCLUDED_PATHS` (one today: `.github/CODEOWNERS`,
   which names the old repository's owner account; the new repository needs its own file,
   chosen by its owner). The publication audit lists no other exclusions. Add a path to
   the constant, with a reason, if a later audit finds one.
4. It then verifies the output with the exported commit's own rules: the hygiene
   patterns (private tracker keys and URLs, private organization name, absolute home
   paths, private-key blocks), publication markers (private agent-session URLs and
   trailers, and the name of an operator tool that is not part of this repository),
   exact match of the output file set to the manifest, and the `license`, `notice` and
   `community-files` gates of `scripts/release_readiness.py`. Per-file licence headers are
   not required (see [license-compliance.md](license-compliance.md)).
5. Record the printed manifest: source commit, source tree id, file count, one sha256 line
   per file, and a digest of those lines. Re-running with the same commit and script
   gives the same manifest, so a reviewer can reproduce it.
6. Outside this script, in the new directory, the owner: runs `git init` on a branch
   named after the default branch, commits the tree, and inside that new repository runs
   `python3 -I scripts/check_hygiene.py` and `python3 -I scripts/release_readiness.py`
   and the unit suite. The hygiene checker needs a git repository, so it cannot run
   inside the export itself; the release gates `changelog`, `acceptance-report` and
   `adrs` report on release state and are expected to stay NOT_READY until the open
   items in the acceptance report are closed. A fresh gitleaks scan of the new
   repository's single history is advised.
7. Update text that cites old commit ids or pull-request numbers. The acceptance report
   names its evidence commit by id; that id exists only in the old repository. Reword or
   re-run the evidence in the new one before publication.

Secret shapes: the verification also scans every exported file for common secret shapes
(GitHub tokens, `sk-` and `sk-ant-` keys, AWS access key ids, Slack tokens, Google API keys,
private-key blocks, `Bearer` values, and quoted `password`/`token`/`secret`/`api_key`
assignments with a long literal). Each pattern is a literal prefix plus one flat character run,
so scanning is linear in line length. A finding names the rule and location and never prints
the matched text. One reviewed synthetic fixture that deliberately holds such strings (a
redaction test) is exempt from these rules only while its sha256 is exactly the reviewed one;
a dedicated scanner on the new repository may still flag it, so the owner must either keep a
scanner allowlist entry for it or replace the fixture before publication.

Limits:

- The scan is a shape check, not a secret scanner. A dedicated scanner (for example
  gitleaks) must still run on the new repository before it is published.
- Base64, hex, URL-encoded or otherwise transformed forms of a secret or a private
  identifier (for example an encoded tracker key) are not detected.
- The verification runs the exported commit's own `check_hygiene.py` and
  `release_readiness.py` (it imports them from the output). It is therefore a consistency
  check of that commit against its own rules, not an independent trust anchor: a commit
  whose checkers were weakened would verify against the weakened rules. Review the
  checkers in the source commit, and run the same checkers from a trusted base in the new
  repository.

What the export proves: the exported files are exactly the listed blobs, free of the
categories above by pattern. What it does not prove: absence of personal data or private
facts that match no pattern, non-UTF-8 or compressed content, or anything about legal
rights (see [license-compliance.md](license-compliance.md)).

## Copyright holder wording (NOTICE)

Evidence in the repository: `NOTICE`, both plugin manifests and the marketplace entry say
"Copyright 2026 The ARE authors" / author "The ARE authors". All commits carry one
individual author identity (a platform account) with a vendor co-author trailer; the
repository sits under a personal account, and `CONTRIBUTING.md` says so. Nothing in the
repository names a legal person or organization, records an employer, an assignment or a
contributor agreement, or states who holds the rights to AI-assisted material.

`NOTICE` is therefore left unchanged: "The ARE authors" claims no specific owner, it is
true on the evidence (the work has authors), and it is a recognised collective form. It is
accurate but not a legal person. No wording below is applied; each states the evidence it
needs.

| Candidate wording | Needs before use |
|---|---|
| Keep: `Copyright 2026 The ARE authors` | Nothing new. Owner confirms a collective notice is wanted. Weakest for enforcement, since no person is named. |
| Individual: `Copyright 2026 <full legal or public name of the individual>` | The individual states which name to use and that they hold the rights in the committed work (no employer or client claim on it, no third-party material). Update the same string in `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and `plugin.json`. |
| Organization: `Copyright 2026 <organization legal name>` | The organization exists as a legal person; its legal name; and a written assignment or work-for-hire basis from the author to it. Without that, naming it would assert ownership the evidence does not show. Update the three manifests too. |

A year range (`2026-<year>`) is optional. Apache-2.0 does not require a copyright line in
`NOTICE`; the file's duty is to carry attributions that must travel with the work.

Single founder decision required: choose one of the three wordings (and, for the second
and third, supply the name and confirm the basis). Do not publish a placeholder.

## Vulnerability reporting channel

Recommended for the new repository: GitHub private vulnerability reporting (security
advisories). `SECURITY.md` now names it and states its dependency honestly: it exists only
after a maintainer enables it in the repository settings, and the file says that without
that option no private channel is guaranteed. No e-mail address or private contact is
published. Enabling the setting is an owner action performed in the new repository; this
change does not do it. A monitored mailbox may be added later by the owner.

## Merge method recommendation

Recommendation for the new repository: allow only **merge commits**; disable squash merge
and rebase merge.

- It matches the standing project rule in `CONTRIBUTING.md` (merge commit; no squash or
  rebase) and the owner's merge-commit policy.
- The project asks for small, atomic Gitmoji commits and a new test in its own commit.
  Squash would collapse that structure into one commit per pull request; rebase merge
  rewrites commit ids, so recorded evidence that cites a commit id would no longer match
  what is on the default branch.
- The history audit found that a merge commit subject and the branch name appear in
  history. That is the cost of this choice: with merge commits, head branch names become
  part of the default branch history. Mitigation, not a reason to switch: do not put
  private tracker keys in branch names or pull-request titles of the public repository
  (the history audit's "going forward" note), and set the merge-commit default message to
  the pull-request title.

Exact settings to apply in the new repository (the owner applies them; this change does
not, and none has been verified against the hosting platform's current screens):

1. General, Pull Requests: allow merge commits ON, default message "Pull request title";
   allow squash merging OFF; allow rebase merging OFF; automatically delete head branches
   ON; auto-merge at the owner's choice.
2. Default branch protection or ruleset (available once the repository is public, per the
   publication audit): require a pull request; require the `hygiene` status check of the
   `ci` workflow to pass; block force pushes; block deletion; do not require linear
   history, which would forbid merge commits. Required review count is an owner choice:
   with one owner account a mandatory approval cannot be met by the author.
3. Actions: workflow token read-only by default; workflows may not approve pull requests;
   restrict allowed actions to those pinned by commit sha (the platform does not enforce
   pinning itself).
4. Security: enable private vulnerability reporting; secret scanning and push protection
   on.
5. Add a `CODEOWNERS` file naming the new repository's owner.

Applying these is not done by this change or by the export script.

## Founder decisions and actions still required

1. Confirm Option 3 (fresh repository) is the path; this page assumes it.
2. Create the new repository (name, owning account) and push the checked tree. Out of scope here.
3. Choose the copyright wording above and supply the name and basis if not the collective form.
4. Attribution: the new repository's first commit message and README must state how it relates
   to the original private repository and keep the required attribution. Candidate wording to
   adapt, not applied: "Initial public snapshot of the Agentic Rust Engineering project,
   exported from source commit `<sha>` (tree `<tree-id>`, manifest digest `<digest>`).
   Development history is kept in the original private repository." The author identity
   and any co-author trailer on that commit are the owner's choice; the two author
   display names found by the audit remain an open decision.
5. Visibility, and any tag or release: separate approvals, not implied by this page.
6. Merge settings, branch protection, reporting channel and `CODEOWNERS` above.
7. The `Ownership and transfer` paragraph of `CONTRIBUTING.md` describes the current
   personal-account hosting; confirm or reword it for the new repository's owner.
8. Per-file SPDX identifiers: yes or no (the recommendation is no; see the compliance review).
9. Fixture provenance statement and any trademark clearance (not verified).
