# Agentic Rust Engineering (ARE)

> Beyond coding. Towards engineering intelligence.

Context-aware, evidence-driven, resource-conscious Rust engineering for coding
agents. The aim is not another list of Rust coding rules; it is to help an
agent engineer Rust software: discover the real project and workload, weigh
alternatives under hard correctness and security constraints, verify with
evidence, and abstain when evidence is insufficient.

## Status

Pre-release. Nothing here is installable or usable yet, and no claim about
effectiveness has been evaluated. This section will state exactly what is
supported, and on which agents and platforms, once that is verified.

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

Licensed under either of [Apache License 2.0](LICENSE-APACHE) or
[MIT license](LICENSE-MIT) at your option. See [CONTRIBUTING.md](CONTRIBUTING.md)
and [SECURITY.md](SECURITY.md).
