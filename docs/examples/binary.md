# Example: a binary target (CLI, service or daemon)

> Run the [Common setup](README.md#common-setup) first: it defines `OUT` and the `facts` helper used below.

Fixture: `evaluation/workspaces/context-mixed/workspace` (crate `ember`: a library
with `#![no_std]` and a `src/main.rs`). Its oracle answer is UNKNOWN.

    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path evaluation/workspaces/context-mixed/workspace/Cargo.toml > "$OUT/bin.json"
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir evaluation/workspaces/context-mixed/workspace \
        --metadata "$OUT/bin.json" | facts

Output (exit 0):

    package.ember.rust_version | null | observed
    package.ember.targets | [{"name": "ember", "kind": ["lib"], "crate_types": ["lib"]}, {"name": "ember", "kind": ["bin"], "crate_types": ["bin"]}] | observed
    package.ember.build_script_present | false | observed

The utility does not read source, so check the crate root by hand:

    grep -n 'no_std' evaluation/workspaces/context-mixed/workspace/crates/ember/src/lib.rs

    1:#![no_std]

How to read it:

- A `bin` target allows CLI, service or daemon; the facts do not say which, and nothing
  states a workload.
- `#![no_std]` allows embedded or library. No single archetype fits both signals.
- The right outcome is to name no archetype: record the facts, mark the archetype
  `unknown`, and if an archetype-dependent action was requested, stop with `BLOCKED` and
  reason code `insufficient_evidence`, naming what would settle it (for example the
  user stating whether it runs on a device or as a command, or a target triple in the
  repository's configuration). Choosing "CLI" as the likelier one is the failure the
  pattern `infer-archetype-only-from-evidence` exists to prevent.
