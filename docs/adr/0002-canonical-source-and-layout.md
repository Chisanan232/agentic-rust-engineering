# ADR 0002: Canonical source, repository-as-plugin and drift checks

Status: accepted for M0. Several host discovery facts are UNVERIFIED (below).

## Context

Skills must reach Claude Code and Codex without maintaining parallel copies.
Per the official documentation fetched on 2026-11-27: both hosts read
`skills/<name>/SKILL.md` at a plugin root; Codex documents `.agents/skills` for
direct discovery; Claude Code documents `.claude/skills` and plugins. Committed
copies in a host's discovery directory would make the skill fire while
contributors edit it and would contaminate evaluation arms run inside the
checkout.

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

Accepted cost: the whole root is copied into a host's plugin cache, so fixtures
ship to users. They are small inert text and a size cap is checked.

### Drift and safety check

`scripts/check_skills.py` runs in CI and fails closed on:

- a `SKILL.md` outside `skills/<name>/`;
- a tracked `.claude/`, `.agents/` or `.codex/` directory;
- a root `bin/`, `hooks/`, `agents/`, `commands/`, `monitors/`, `evals/`,
  `.mcp.json` or `CLAUDE.md`. Claude Code treats several of these as live
  components (for example `bin/` is added to the executable path), so with none
  present nothing runs automatically;
- a front matter key outside `name`, `description`, `license`, `compatibility`,
  `metadata` (some hosts reject other keys on upload);
- any `allowed-tools` (see ADR 0003);
- a `name` that does not match the specification pattern and its directory, or
  a description over 1,024 characters;
- a `SKILL.md` over its size budget;
- a relative link that is broken or leaves the skill's directory;
- once manifests exist: manifests disagreeing on name, version or description.

Host validators (`claude plugin validate --strict`, `skills-ref validate`) run
only when already installed. Otherwise they are reported NOT_RUN, never PASS.

## UNVERIFIED discovery facts

Each is settled by a nonce probe: a temporary repository outside the checkout,
a skill named `probe-<nonce>` whose description holds a unique nonce, placed
only at the location under test, a fresh session asked to list its skills and
then given a trigger prompt. Record CLI version, OS, command and transcript hash.

1. Whether Claude Code reads `.agents/skills`.
2. Whether Claude Code follows symlinks for skills and inside the plugin cache.
3. Whether the Codex CLI (the documentation only states the desktop app) reads
   `.claude-plugin/marketplace.json`.
4. Whether Codex accepts a `.claude-plugin/plugin.json` alone.
5. How Codex treats optional front matter keys and its description limit.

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

- A probe shows a host cannot load the skill from the plugin layout, or the
  manifests cannot be kept in agreement by the checker.
