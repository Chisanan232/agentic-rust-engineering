# Quickstart

Status: pre-release. No version is tagged or published, and the only real-agent
run made was one truncated, unscored cohort, so any claim that ARE improves agent
work is `NOT_RUN`. The repository is private today; the install commands below
take a local clone.

Official documentation used, retrieved 2026-12-03:
Claude Code plugins <https://code.claude.com/docs/en/plugins-reference> and
marketplaces <https://code.claude.com/docs/en/plugin-marketplaces>; Codex
<https://developers.openai.com/codex/plugins/build> and
<https://developers.openai.com/codex/skills> (redirects to learn.chatgpt.com).

## Install

The repository root is the plugin: `.claude-plugin/plugin.json`,
`.claude-plugin/marketplace.json` and a root `plugin.json` name it
`agentic-rust-engineering`, and the skill is `skills/rust-engineering/SKILL.md`.
The manifests carry no `version` because `CHANGELOG.md` has no release.

Claude Code (documented flow; `claude plugin validate .` passes on Claude Code
2.1.328, with warnings for the missing `version` and `icon`; `--strict` fails):

    claude plugin marketplace add /path/to/clone
    claude plugin install agentic-rust-engineering@agentic-rust-engineering

Codex: `codex plugin marketplace add /path/to/clone` is documented for local
roots, and the Codex docs list `.claude-plugin/marketplace.json` as a
legacy-compatible marketplace path. Whether Codex accepts this repository's marketplace entry
(its documented entry also has `policy`, which the repository's manifest
allowlist does not permit yet) is UNVERIFIED and NOT_RUN. ADR 0002 lists the open
probes.

Manual copy works on any agent that reads Agent Skills. Copy or symlink
`skills/rust-engineering` into the host's skill directory yourself: Codex
documents `.agents/skills` (repository) and `$HOME/.agents/skills` (user).
For Claude Code, `.claude/skills` is documented on the skills page (ADR 0002).
Nothing in this repository edits your configuration.

## Static check of the Codex install inputs

    python3 -B -I scripts/check_codex_install.py [--json]

Reads files only: no Codex, no agent, no network, no model call, and no edit to
any host configuration. It reports PASS, FAIL or NOT_VERIFIED per check and
exits 0 unless a check FAILs (1) or the run cannot complete (2).

What it checks (PASS means only that the stated property of the files holds):

- the root and `.claude-plugin` plugin manifests parse, are equal, name a valid
  plugin and carry no component-loading key;
- the marketplace entry names the same plugin and its `source` resolves to the
  plugin root inside the checkout;
- each `skills/<name>/SKILL.md` has front matter whose `name` matches its
  directory and a non-empty `description`;
- no `.agents`, `.codex` or `.claude` directory is committed;
- a manual copy of each skill, made into a throwaway directory laid out as
  `.agents/skills/<name>`, is self-contained: no symlink anywhere (the skill
  directory and `skills/` included), no FIFO or device file, no broken or
  skill-escaping relative links, and every parsed file (manifests, Markdown)
  within a 1 MiB read cap and the skill within a total size cap. A dangling
  `.agents`, `.codex` or `.claude` symlink also counts as a committed host
  directory.

What it does NOT verify, always reported NOT_VERIFIED (never PASS) because it
needs a real Codex run: whether Codex accepts this marketplace entry
(`codex plugin marketplace add`), whether a fresh Codex session discovers and
triggers the skill from the plugin or from `.agents/skills`, how Codex treats
optional front matter keys, and any install, update or uninstall behavior. The
no-skill fallback and policy-overlay behavior under Codex are likewise not
exercised. These are the open probes of ADR 0002; this check does not settle
them. A passing run is evidence of file shape, not of Codex behavior.

## First use

Ask the agent to change Rust code, or to diagnose a failing Cargo build or test.
The skill tells it to discover the project first and never to report a check as
passed unless counts show it ran. Whether the agent loads it is not measured.

## Optional utilities

Standard library only, local, no network (Python 3). From a clone:

    python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run
    python3 -B -I skills/rust-engineering/scripts/impact_scope.py \
        --metadata metadata.json --changed src/lib.rs

`metadata.json` is the output of `cargo metadata --offline --locked
--format-version 1`. Also present: `test_receipt.py`, `cargo_diagnostics.py`,
`cargo_tree_reader.py`, `cargo_timings_reader.py` (build durations NOT_VERIFIED),
`evidence_applicability.py` and `compare_benchmarks.py`; each prints its usage in its header.
Run-through examples are in [examples/README.md](examples/README.md); failure modes are in
[troubleshooting.md](troubleshooting.md).

## Checkers

    python3 -B -I scripts/check_hygiene.py
    python3 -B -I scripts/check_codex_install.py
    python3 -B -I scripts/check_skills.py
    python3 -B -I scripts/check_patterns.py
    python3 -B -I scripts/check_schemas.py
    python3 -B -I scripts/check_policy.py path/to/overlay.json
    python3 -B -I evaluation/runner/are_eval.py static

## Evidence classes

`real` (a manifested agent run), `simulated`, `synthetic` and `static` (files
validated, nothing run), defined in ADR 0006 and `docs/evaluation/protocol.md`.
Everything here today is `static` or unit-tested; real runs are `NOT_RUN`.
