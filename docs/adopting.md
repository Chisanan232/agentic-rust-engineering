# Adopting ARE in an organization

ARE is a generic, local-first project: a skill, optional standard-library
utilities and an evaluation harness. It requires no particular organization,
tracker, scheduler, model provider or agent framework. This page describes how
an organization can use it with its own rules without changing the public core.
An organization can keep its policy private; nothing about it belongs in this
repository.

Status: pre-release. No released installation exists (the unreleased local-clone options are in [quickstart.md](quickstart.md)), and no claim that ARE
improves agent work has been measured (see `docs/evaluation/acceptance-report.md`
and ADR 0006). Evaluate from a pinned commit.

## What stays outside this repository

Keep these in your own private repository, secret store or agent host, never in
a pull request here:

- private policy overlays and the reasons for them,
- evidence from your own runs (transcripts, receipts, benchmark data, logs),
- tracker links, internal URLs, credentials and personal data,
- any pattern or guidance that depends on your private code or infrastructure.

`scripts/check_hygiene.py` blocks the common accidental cases in this
repository. It is a backstop, not a substitute for review.

If you are replacing an earlier internal Rust skill, see
`docs/migration-from-earlier-work.md` for a capability map.

## Policy overlay

An overlay can only tighten ARE's rules (ADR 0003): promote a pattern's
constraint class, add required evidence, state hard constraints and ordered
preferences, and name checks your repository already defines. It cannot waive an
invariant, grant a permission or remove anything. Free text in it is data for
the agent, not authorization, so treat an overlay from an untrusted source as an
injection channel.

1. Write a JSON file that conforms to `schemas/policy.v1.json` (instance tag
   `are.policy/v1`). Keep it in your private repository.
2. Check it against a checkout of ARE:
   `python3 -B -I scripts/check_policy.py path/to/overlay.json` (or a directory
   of `*.json` overlays). Exit 0 is clean, 1 means findings, 2 means a usage or
   environment error. Findings name the rule and location, never the content.
3. ADR 0003 designs two ways to apply a checked overlay: a `--policy <file>` /
   `ARE_POLICY` input to a utility, and `are:<pattern-id>` citations in
   instructions your host already loads. No shipped utility reads the policy
   input yet, so today only the checker and the advisory host channel exist. The
   host channel can never relax an invariant or approval-gated pattern.

The checker validates shape and a set of loosening and secret-shaped-text rules.
It does not prove that an overlay is wise; review it like code.

## Adding organization-specific patterns privately

Patterns follow ADR 0004 and are checked by `scripts/check_patterns.py`. To add
one that must not become public, keep the pattern file in a private fork or a
private overlay skill, in the same format, and run the checkers from that
checkout so they see it. The policy checker resolves pattern ids against the
patterns of the checkout it runs from, so an overlay that names a private
pattern validates only there. Do not contribute a pattern that embeds private
facts; contribute a generic version with its own evidence and exceptions.

## Updating and pinning

- There is no release yet. Until one exists, pin a full commit id of this
  repository, never a branch.
- After a release, pin an exact version or commit and read `CHANGELOG.md` before
  moving it. Re-run `check_policy.py` on your overlays after every update,
  because pattern ids and classes can change.
- Run the repository checkers (`check_hygiene.py`, `check_skills.py`,
  `check_patterns.py`, `check_schemas.py`, `check_policy.py`,
  `evaluation/runner/are_eval.py static`)
  on your copy before relying on it.

## Evidence classes

When you record or cite a result, use the classes of ADR 0006 and do not
relabel one as another:

- `real_agent_run`: an agent ran the task; needs a manifest and grading.
- `simulated` and `synthetic`: written or generated to test the pipeline; never
  support an effectiveness claim.
- `static`: files and rubrics validated, nothing run; only NOT_RUN.

Individual evidence items also carry a kind: observed, inferred, user_reported,
assumed or unknown. A result of an organization's own runs is evidence for that
organization's context, not for ARE in general.

## Reporting problems

Use the process in `SECURITY.md` for anything security-sensitive and
`CONTRIBUTING.md` for everything else. Use synthetic data only; never attach
private evidence to an issue.
