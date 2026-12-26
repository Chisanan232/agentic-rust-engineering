# Example: FFI

> Run the [Common setup](README.md#common-setup) first: it defines `OUT` and the `facts` helper used below.

Fixture: `docs/examples/fixtures/ffi-cdylib` (synthetic; one `extern "C"` function).

    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path docs/examples/fixtures/ffi-cdylib/Cargo.toml > "$OUT/ffi.json"
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir docs/examples/fixtures/ffi-cdylib --metadata "$OUT/ffi.json" | facts

Output (exit 0):

    package.ffi-demo.rust_version | null | observed
    package.ffi-demo.targets | [{"name": "ffi_demo", "kind": ["cdylib", "rlib"], "crate_types": ["cdylib", "rlib"]}] | observed
    package.ffi-demo.build_script_present | false | observed

How to read it:

- `cdylib` among the crate types is the reference's FFI signal: the archetype is
  `inferred` from an observed field.
- It does not say that the `extern` code is sound or who the foreign caller is.
- Before any claim that a panic or unwind across the boundary is handled, read the
  pattern `match-ffi-abi-to-expected-unwinding`; before any claim the unsafe code is
  sound, `miri-evidence-is-not-soundness`. A `cargo check` of this crate shows only
  that it type-checks, never linking or foreign-call behavior.
