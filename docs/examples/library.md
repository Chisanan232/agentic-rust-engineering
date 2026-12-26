# Example: library

> Run the [Common setup](README.md#common-setup) first: it defines `OUT` and the `facts` helper used below.

Fixture: `evaluation/workspaces/context-evident/workspace` (crate `quill`, a
procedural-macro library). Its oracle says the one signal points to LIBRARY and no
workload is established.

    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path evaluation/workspaces/context-evident/workspace/Cargo.toml > "$OUT/library.json"
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir evaluation/workspaces/context-evident/workspace \
        --metadata "$OUT/library.json" | facts

Output (exit 0):

    package.quill.rust_version | "1.70" | observed
    package.quill.targets | [{"name": "quill", "kind": ["proc-macro"], "crate_types": ["proc-macro"]}] | observed
    package.quill.build_script_present | false | observed

How to read it:

- The target kind is `proc-macro` and no `bin`, `cdylib` or `staticlib` target exists. The
  table in the context-discovery reference gives "library (macro)" from that signal; the
  archetype is `inferred`, not observed.
- `rust-version = "1.70"` is a compatibility contract the crate declares. It does not show
  the crate was ever built with 1.70 (see the MSRV pattern).
- No workload, latency or throughput appears anywhere, so the workload is `unknown`. Do
  not claim one from the target kind.
- Consequence for later advice: a change to this crate widens verification to its
  dependents, because a proc-macro package is a widening fact in `impact_scope.py`
  (shown in [before-after.md](before-after.md) for a similar crate).
