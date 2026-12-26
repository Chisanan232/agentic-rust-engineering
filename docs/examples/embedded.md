# Example: embedded or no_std

> Run the [Common setup](README.md#common-setup) first: it defines `OUT` and the `facts` helper used below.

Fixture: `docs/examples/fixtures/embedded-thumb` (synthetic; `#![no_std]` library with
`build.target = "thumbv7em-none-eabihf"` in `.cargo/config.toml`).

    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path docs/examples/fixtures/embedded-thumb/Cargo.toml > "$OUT/embedded.json"
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir docs/examples/fixtures/embedded-thumb --metadata "$OUT/embedded.json" | facts

Output (exit 0):

    package.embedded-demo.rust_version | null | observed
    package.embedded-demo.targets | [{"name": "embedded_demo", "kind": ["lib"], "crate_types": ["lib"]}] | observed
    package.embedded-demo.build_script_present | false | observed
    config.keys | {"build.target": "thumbv7em-none-eabihf", "other_top_level_tables_count": 0} | observed

How to read it:

- A bare-metal `build.target` is the reference's embedded signal; it is `inferred`.
  The utility reads only the manifest directory's `.cargo/`, not parent directories or
  `CARGO_HOME`, so a target set elsewhere would not appear (`config.search_scope` says so).
- `#![no_std]` is not reported by the utility; confirm it by hand with
  `grep -n no_std docs/examples/fixtures/embedded-thumb/src/lib.rs`.
- Neither fact names the board. A claim that the crate builds for the target needs a build
  for that triple (pattern `claim-target-support-only-from-a-build-for-that-target`); this
  example ran none, so target support is `NOT_RUN`.
