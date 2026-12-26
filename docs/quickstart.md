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
probes. A static file-shape check is in
[codex-install-check.md](codex-install-check.md).

Manual copy works on any agent that reads Agent Skills. Copy or symlink
`skills/rust-engineering` into the host's skill directory yourself: Codex
documents `.agents/skills` (repository) and `$HOME/.agents/skills` (user).
For Claude Code, `.claude/skills` is documented on the skills page (ADR 0002).
Nothing in this repository edits your configuration.

## First use

Ask the agent to change Rust code, or to diagnose a failing Cargo build or test.
The skill tells it to discover the project first and never to report a check as
passed unless counts show it ran. Whether the agent loads it is not measured.

## Optional utilities

Standard library only, local, no network (Python 3). From a clone:

    python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run --manifest-dir /path/to/your/project
    cargo metadata --offline --locked --format-version 1 --manifest-path /path/to/your/project/Cargo.toml > metadata.json
    python3 -B -I skills/rust-engineering/scripts/impact_scope.py \
        --metadata metadata.json --changed src/lib.rs

Run them on a Rust project you trust, not on this clone (it has no `Cargo.toml`); `--locked` needs a `Cargo.lock` (see context-discovery.md). Also present: `test_receipt.py`, `cargo_diagnostics.py`,
`cargo_tree_reader.py`, `cargo_timings_reader.py` (build durations NOT_VERIFIED),
`evidence_applicability.py`, `compare_benchmarks.py`, `artifact_accounting.py` (directory
sizes, read-only) and `admission_preflight.py` (a verdict, PASS, FAIL or NOT_VERIFIED, over a
policy file and a machine snapshot you supply); each prints its usage in its header.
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

Read [codex-install-check.md](codex-install-check.md) before `check_codex_install.py`. Organizations: [adopting.md](adopting.md).

## Evidence classes

`real_agent_run` (a manifested agent run), `simulated`, `synthetic` and `static` (files
validated, nothing run), defined in ADR 0006 and `docs/evaluation/protocol.md`.
Everything here today is `static` or unit-tested; real runs are `NOT_RUN`.
