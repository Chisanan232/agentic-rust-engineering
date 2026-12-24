# ADR 0002: Canonical source, repository-as-plugin and drift checks

Status: accepted. The host discovery facts below were settled by nonce probes
on 2026-12-24; the record is
[the discovery probe record](../evaluation/discovery-probe-record.md).

## Context

Skills must reach Claude Code and Codex without maintaining parallel copies.
Per official documentation retrieved 2026-11-27: both hosts read
`skills/<name>/SKILL.md` at a plugin root; Codex documents `.agents/skills` for
direct discovery; Claude Code documents `.claude/skills` and plugins. Committed
copies in a host's discovery directory would make the skill fire while
contributors edit it and would contaminate evaluation arms run inside the
checkout.

Sources: https://agentskills.io/specification,
https://code.claude.com/docs/en/skills,
https://code.claude.com/docs/en/plugins-reference,
https://developers.openai.com/codex/plugins/build,
https://learn.chatgpt.com/docs/build-skills.

## Decision

One canonical source, no committed projections:

```
skills/<name>/SKILL.md, references/, scripts/    canonical, self-contained
schemas/<name>.v<N>.json, schemas/fixtures/      versioned contracts
evaluation/{cases,fixtures,harness,runner,team-stubs,workspaces}   harness (not "evals/")
docs/adr/                                        decisions
scripts/                                         repository maintenance
```

The repository root is the plugin. Two manifests (`.claude-plugin/plugin.json`
with `marketplace.json`, and a root `plugin.json`) are the only projections and
arrive with the adapter work, not before. No `.claude/skills`, `.agents/skills`
or `.codex` directory is committed. Users who copy skills manually do so
themselves; that path is documented with the adapters.

Tradeoff: Codex's documented repository marketplace path is
`.agents/plugins/marketplace.json`, which this ban also blocks. M0 relies on the
Claude-compatible marketplace file, which the Codex documentation lists as a
legacy-compatible marketplace path; whether the Codex CLI reads it is UNVERIFIED
(below). The adapter work decides whether to exempt `.agents/plugins/`; until
then the ban stands.

Accepted cost: the whole root is copied into a host's plugin cache, so fixtures
ship to users. They are small inert text and a size cap is checked.

### Drift and safety check

`scripts/check_skills.py` runs in CI and fails closed on:

- a `SKILL.md` outside `skills/<name>/`;
- a tracked `.claude/`, `.agents/` or `.codex/` directory;
- a root entry outside an explicit allowlist: `README.md`, `LICENSE`,
  `NOTICE`, `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`,
  `.gitignore`, `.github/`, `.claude-plugin/`, `plugin.json`, `skills/`,
  `schemas/`, `evaluation/`, `docs/`, `scripts/`. An allowlist, not a denylist,
  because hosts add component locations over time (observed in the plugin
  reference: `bin/`, `hooks/`, `agents/`, `commands/`, `monitors/`, `.mcp.json`,
  `.lsp.json`, `output-styles/`, `themes/`, `workflows/`, any of which can run or
  load automatically). Adding a root entry requires changing the checker and
  this ADR;
- a plugin or marketplace manifest key outside an allowlist. Plugin manifests:
  `name`, `version`, `description`, `author`, `license`, `homepage`,
  `repository`, `keywords`. Marketplace file: `name`, `owner`, `plugins`,
  `description`; marketplace entries: `name`, `source`, `description`,
  `version`, `author`, `license`, `homepage`, `repository`, `keywords`,
  `category`. Everything else (including `skills`, `dependencies`, `channels`,
  `hooks`, `mcpServers`, `lspServers`, `monitors`, `agents`, `commands`,
  `workflows`, `outputStyles`, `themes`, `experimental`) fails closed, because a
  key can load components or other plugins. The adapter work may extend an
  allowlist with a recorded reason;
- a front matter key outside `name`, `description`, `license`, `compatibility`,
  `metadata` (claude.ai upload, the Skills API and the packaging script reject
  other keys with a hard error; Claude Code ignores unknown keys);
- any `allowed-tools` (see ADR 0003; this is project policy, the specification
  permits the key);
- a `name` that does not match the specification pattern and its directory, a
  description over 1,024 characters (specification) or 600 characters (ADR 0001
  budget);
- a `SKILL.md` over 250 lines or 16 KiB (ADR 0001 budget);
- a relative link that is broken or leaves the skill's directory;
- once manifests exist: manifests disagreeing on name, version or description.

Host validators (`claude plugin validate --strict`, `skills-ref validate`) run
only when already installed. Otherwise they are reported NOT_RUN, never PASS.

## UNVERIFIED discovery facts

Each is settled by a nonce probe: a temporary repository outside the checkout,
a skill named `probe-<nonce>` whose description holds a unique nonce, placed
only at the location under test, a fresh session asked to list its skills and
then given a trigger prompt. Record CLI version, OS, command and transcript hash.

1. Whether Claude Code reads `.agents/skills`. Not stated in the pages read.
2. Whether Claude Code follows symlinks inside the plugin cache. Documented for
   personal and project skills; the documentation says plugin skills handle
   symlinks differently.
3. Whether the Codex CLI (the documentation names the desktop app) reads
   `.claude-plugin/marketplace.json`. Documented: a root `plugin.json` with
   `skills/` at the plugin root is the portable form, and Claude-compatible
   manifests are accepted.
4. Whether the Codex CLI accepts a `.claude-plugin/plugin.json` alone.
5. How Codex treats optional front matter keys. Documented: `.agents/skills` is
   scanned from the working directory up to the repository root and symlinked
   skill folders are followed; no description maximum is stated.

## Alternatives considered

- Committed `.claude/skills` and `.agents/skills` copies or symlinks: rejected
  for the contamination and self-triggering reasons above.
- Plugin in a subdirectory: rejected; it adds a second source for URL-based
  Codex installs and complicates the checker.
- Generated projections checked in: rejected; drift is only detectable, not
  prevented.

## Consequences

- Installing from a clone requires the plugin path or a manual copy.
- Fixtures travel with the plugin.

## What would falsify this

- A nonce probe on Claude Code or the Codex CLI (record the CLI version) fails to
  list the skill when it is loaded from the plugin layout.
- The manifest consistency check fails CI on more than 1 of the first 5 release
  preparations, or more than 2 manual manifest corrections are needed in that
  period, which would show two manifests cannot be kept in sync without
  generation.

## Status review 2026-12-10

Append-only; the decision text above is unchanged. Reviewed at `main`
`16aa1b15196512a448ad07d371b6e91da63b9b8b`. Outcome: the status stays
**provisional**, because this ADR says the decision is "confirmed only after the
probes below" and none of those probes has been run.

Verified by the repository's own checkers (all run at the commit above):

| Part of the decision | Evidence | Result |
|---|---|---|
| One canonical `skills/<name>/SKILL.md`, no `SKILL.md` elsewhere | `git ls-files` lists exactly one, `skills/rust-engineering/SKILL.md`; `python3 -I -B scripts/check_skills.py` printed `skills: PASS (2296 entries)`, exit 0 | PASS |
| No committed projections (`.claude/`, `.agents/`, `.codex/`) | no tracked path under any of the three; same checker, exit 0 | PASS |
| Root entries limited to the allowlist; manifest and front matter key allowlists; description and size budgets; relative links | same checker, exit 0; `python3 -I -B -m unittest discover -s scripts/tests -p 'test_check_skills.py'`: 95 tests, OK, exit 0 | PASS |
| Two manifests are the only projections and agree | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and root `plugin.json` exist; `python3 -I -B -m unittest discover -s scripts/tests -p 'test_distribution_manifests.py'`: 11 tests, OK, exit 0 | PASS (static) |
| Claude Code's host validator reads the layout | `claude plugin validate .` (Claude Code 2.1.328): exit 0, lists the provided skill `agentic-rust-engineering:rust-engineering`. With `--strict` it exits 1 on warnings only (no `version` in the manifests, no icon) | PASS (non-strict, static); not a discovery probe |

Not verified, so the ADR cannot move to accepted:

1. Discovery facts 1 to 5 above (whether Claude Code reads `.agents/skills`, symlink
   handling in the plugin cache, whether the Codex CLI reads `.claude-plugin/marketplace.json`
   or accepts `.claude-plugin/plugin.json` alone, Codex handling of optional front matter keys).
   No nonce probe has been run and no probe record exists in the repository.
   Status: NOT_RUN.
2. A fresh-session nonce probe that the skill is listed and triggers when loaded from the
   plugin layout (the first falsification condition). NOT_RUN. The host validator above
   reads the manifests statically; it does not start a session.
3. The Codex install flow. `skills-ref validate` is not installed on the reviewing host, so
   it is NOT_RUN; the Codex CLI is present but no install or listing was attempted.
4. The second falsification condition (manifest consistency over the first five release
   preparations) cannot be evaluated: no release preparation has happened.

Drift noted, not a blocker: the layout block above lists `evaluation/` as
`{cases,fixtures,runner,results}`; the tree holds `cases`, `fixtures`, `harness`, `runner`,
`team-stubs` and `workspaces` and no tracked `results`. The checkers allow it, and the
decision (one canonical source, no committed projections) is unaffected. Reword the block
when the status is next changed.

Resume trigger: record the nonce-probe transcripts and CLI versions for the five facts
(a person or an authorized agent run with host CLIs), then change the status line to
`Status: accepted` with a link to that record.

## Status review 2026-12-24

Append-only; the decision text above is unchanged except the layout block, reworded as the
previous review asked. Outcome: status **accepted**. The five nonce probes and a fresh install of
the real plugin on both hosts ran; the results are in
[the discovery probe record](../evaluation/discovery-probe-record.md) with CLI versions and
transcript hashes.

| Fact | Result |
|---|---|
| 1. Claude Code reads `.agents/skills` | No. The decision already bans that directory, so nothing changes. |
| 2. Claude Code follows symlinks in a plugin | Yes, from the marketplace source and from a copy of the plugin-cache directory loaded with `--plugin-dir`; the install loader itself was not exercised (a directory-source marketplace loads from its source path). |
| 3. Codex CLI reads `.claude-plugin/marketplace.json` | Yes: it installs and lists the skill. |
| 4. Codex CLI accepts `.claude-plugin/plugin.json` alone | No: `marketplace add` refuses it and a session in such a directory did not list the skill. The marketplace file is the supported install path, as decided. |
| 5. Codex optional front matter keys | Loaded without error; a long description is shown cut off after about 640 characters. The 600-character budget stays under it. |

The first falsification condition did not occur: both hosts listed the skill from the plugin
layout, for the probe plugins and for the real plugin. The second condition (manifest consistency
over the first five release preparations) is future monitoring and cannot be evaluated before a
release preparation exists; it remains a standing trigger to revisit this ADR, not a condition
that blocks acceptance. Limits: two CLI versions, one non-interactive session per probe.
