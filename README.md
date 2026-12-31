# Agentic Rust Engineering (ARE)

> Beyond coding. Towards engineering intelligence.

**Documentation:** [English](https://chisanan232.github.io/agentic-rust-engineering/) · [繁體中文](https://chisanan232.github.io/agentic-rust-engineering/zh-TW/)

ARE is an Agent Skill and a set of small local utilities that help a coding agent
engineer Rust software instead of only writing it: discover the real project and
workload first, weigh alternatives under hard correctness and security constraints,
verify with evidence, and abstain when the evidence is not enough.

**Who it is for:** people who run Claude Code, Codex or another agent that reads
[Agent Skills](https://agentskills.io) on Rust code, and teams that want agent
claims such as "tests pass" to be backed by counts and exit codes.

## Status

Pre-release. Plugin manifests exist for Claude Code and Codex, but nothing is
published or released, and no claim that ARE improves agent work has been
evaluated. The documentation says `NOT_RUN` or `NOT_VERIFIED` wherever evidence is
missing.

## Quickstart

Python 3 and git are enough; no network access or Rust toolchain is needed.
This was run in a fresh clone of this repository and exited 0.

```sh
git clone https://github.com/Chisanan232/agentic-rust-engineering.git
cd agentic-rust-engineering
python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run \
    --manifest-dir evaluation/workspaces/context-evident/workspace
```

The utility reads the project's manifests and prints a JSON document of facts,
each tagged `observed` or `unknown`, without running any build.

## A minimal real example

Trimmed output of the command above (`id | value | evidence`):

```text
workspace.members_declared | ["crates/quill"] | observed
resolver                   | "2"                | observed
cargo_lock.present         | true               | observed
toolchain.rustc            | "rustc not run (--no-run)" | unknown
```

The tool says what it could not know (`unknown`) instead of guessing. More worked
examples, with real output for libraries, binaries, FFI, embedded and WASM crates,
are in [docs/examples](docs/examples/README.md).

## Install the skill in your agent

The repository root is the plugin. Install steps for Claude Code, Codex and manual
copy, with what is and is not verified for each, are in
[docs/quickstart.md](docs/quickstart.md). For an organization, see
[docs/adopting.md](docs/adopting.md).

## Learn more

- [Documentation site](https://chisanan232.github.io/agentic-rust-engineering/) (search, dark mode, English and 繁體中文)
- [Troubleshooting](docs/troubleshooting.md) · [Policies and versioning](docs/policies-and-versioning.md) · [Security and privacy](docs/security-and-privacy.md)
- [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md)

## Independence

ARE is a generic open-source project. It requires no particular organization,
tracker, scheduler, model provider or agent framework. Organization-specific
policy belongs in optional overlays, never in the core.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE),
[CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
