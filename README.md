# Agentic Rust Engineering (ARE)

> Beyond coding. Towards engineering intelligence.

Context-aware, evidence-driven, resource-conscious Rust engineering for coding
agents. The aim is not another list of Rust coding rules; it is to help an
agent engineer Rust software: discover the real project and workload, weigh
alternatives under hard correctness and security constraints, verify with
evidence, and abstain when evidence is insufficient.

## Status

Pre-release. Plugin manifests exist for Claude Code and Codex, but nothing is
published or released, and no claim about effectiveness has been evaluated.
See [docs/quickstart.md](docs/quickstart.md) for the install options, which
are verified against official documentation only where it says so, then
[docs/adopting.md](docs/adopting.md) (for an organization), [docs/examples](docs/examples/README.md), [docs/policies-and-versioning.md](docs/policies-and-versioning.md) and [docs/troubleshooting.md](docs/troubleshooting.md).

## Intended shape

- Concise [Agent Skills](https://agentskills.io) entrypoints with progressive
  references.
- Conditional decision patterns: principle, applicability, exceptions,
  alternatives, trade-offs, required evidence, verification.
- Optional, local, read-only utilities with versioned, bounded, machine-readable
  output.
- Synthetic fixtures and an evaluation harness that separates real agent runs
  from static and simulated evidence.

## Independence

ARE is a generic open-source project. It requires no particular organization,
tracker, scheduler, model provider or agent framework. Organization-specific
policy belongs in optional overlays, never in the core.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE), [CONTRIBUTING.md](CONTRIBUTING.md)
and [SECURITY.md](SECURITY.md).
