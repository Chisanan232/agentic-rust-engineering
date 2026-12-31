# Choose your install

Pick the agent you use. The commands are the ones in the [Quickstart](/getting-started/quickstart); what has and has
not been verified for each is in the [compatibility matrix](/getting-started/compatibility). Replace `/path/to/clone`
with the folder you cloned this repository into.

::: code-group

```sh [Claude Code]
claude plugin marketplace add /path/to/clone
claude plugin install agentic-rust-engineering@agentic-rust-engineering
```

```sh [Codex]
# Documented for local roots. Whether Codex accepts this repository's marketplace entry
# is UNVERIFIED and NOT_RUN.
codex plugin marketplace add /path/to/clone
```

```sh [Other Agent Skills hosts]
# Copy or symlink skills/rust-engineering into your host's skill directory yourself.
# Nothing in this repository edits your configuration.
```

:::

## Run an optional utility

Python 3 and git are enough. The first command was run on macOS; Linux and Windows are `NOT_RUN`.

::: code-group

```sh [macOS (tested)]
python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run \
    --manifest-dir evaluation/workspaces/context-evident/workspace
```

```sh [Linux (not run)]
python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run \
    --manifest-dir evaluation/workspaces/context-evident/workspace
```

:::
