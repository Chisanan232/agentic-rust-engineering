# Example: WASM

> Run the [Common setup](README.md#common-setup) first: it defines `OUT` and the `facts` helper used below.

Fixture: `docs/examples/fixtures/wasm-lib` (synthetic; `build.target =
"wasm32-unknown-unknown"` in `.cargo/config.toml`).

    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path docs/examples/fixtures/wasm-lib/Cargo.toml > "$OUT/wasm.json"
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir docs/examples/fixtures/wasm-lib --metadata "$OUT/wasm.json" | facts

Output (exit 0):

    package.wasm-demo.rust_version | null | observed
    package.wasm-demo.targets | [{"name": "wasm_demo", "kind": ["lib"], "crate_types": ["lib"]}] | observed
    package.wasm-demo.build_script_present | false | observed
    config.keys | {"build.target": "wasm32-unknown-unknown", "other_top_level_tables_count": 0} | observed

How to read it:

- A wasm `build.target` is the reference's WASM signal, `inferred`. The triple
  `wasm32-unknown-unknown` does not say browser versus WASI host; that stays `unknown`
  until the user or the repository states it.
- No build for the wasm target was run here: target support is `NOT_RUN`.
