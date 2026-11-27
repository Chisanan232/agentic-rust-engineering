# ADR 0002: Canonical source, repository-as-plugin and drift checks

Status: provisional. Accepted for M0 implementation; confirmed only after the
probes below. Several host discovery facts are UNVERIFIED.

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
evaluation/{cases,fixtures,runner,results}       harness (not "evals/")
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
- a root entry outside an explicit allowlist: `README.md`, `LICENSE-MIT`,
  `LICENSE-APACHE`, `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`,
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
