# Miri and fuzz run record (codec-swap fixture)

Executed 2026-12-24 on macOS (arm64), toolchain `nightly-2026-08-21` with the `miri` component,
`cargo-fuzz` 0.13.2. Both ran through the repository's heavy-work admission queue on a scratch
copy of `evaluation/workspaces/codec-swap/workspace`; the tracked fixture was not touched, so the
evaluation arms are not contaminated. Class: executed tool runs on a fixture, not agent runs.

Versions behind the pin `nightly-2026-08-21`, queried after the runs on the same machine (the run
logs themselves do not print them): `rustc 1.100.0-nightly (8925ea358 2026-08-20)`,
`miri 0.1.0 (8925ea358a 2026-08-20)`, `cargo-fuzz 0.13.2` (the last also appears in the install
log). A later query is not a record of what ran, but a dated nightly pin resolves to one build.

## What ran

| Run | Command (in the scratch copy) | Result |
|---|---|---|
| Miri | `cargo +nightly-2026-08-21 miri test -p varint -p codec-plus` after adding 3 unit tests (value round-trip at the edges, truncated and overlong input, `codec-plus` encode shape) | 3 passed, 0 failed, no undefined behaviour reported |
| Fuzz | `cargo +nightly-2026-08-21 fuzz run fuzz_target_1 -- -max_total_time=90 -seed=1` | 55,735,775 executions in 91 s, no crash, no assertion failure; coverage stopped growing early (74 edges, 108 features, corpus of 33 inputs) |

The fuzz target asserted that `varint::decode` never panics, that its byte count is between 1 and
min(10, input length), and that a decoded value re-encodes to bytes that decode to the same value.

## What this does and does not show

- The fixture crates contain no `unsafe` code, so a clean Miri run is expected and carries little
  weight. It shows these three tests have no undefined behaviour under Miri's checks, nothing about
  soundness in general.
- A fuzz run without a crash is not correctness evidence (see the pattern of that name). It covers
  one decoder, one seed, 90 seconds.
- The decoder is not canonical. It accepts padded encodings (`[0x80, 0x00]` decodes to `0` using
  2 bytes) and it silently drops the bits of a tenth byte that do not fit in 64 bits (a tenth
  byte of `0x7f` and of `0x01` both give `u64::MAX`). Both were checked afterwards on a copy of
  the decoder (`Some((0, 2))` and `Some((18446744073709551615, 10))` twice). The fuzz property
  above does not forbid either, and no claim of canonical decoding is made.
- These are neither real-agent results nor part of the comparative evaluation. FFI, unwind,
  data-race and overflow adversarial cases are outside this record, and the ticket that asks for
  executed Miri and fuzz evidence on code with `unsafe` stays unmet: no such code is in scope here.

## Reproduce

Copy the fixture workspace outside the checkout, add the unit tests and a `fuzz/` crate whose
dependency is `varint`, and run the two commands above. The fuzz crate needs an empty `[workspace]`
table so it is not absorbed by the fixture workspace.
