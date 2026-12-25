# Example: the ABI string decides what a panic does at an FFI boundary

Pattern: `match-ffi-abi-to-expected-unwinding` (constraint class invariant). Under
`panic=unwind`, a panic that reaches an `extern "C"` function aborts the process; under
`extern "C-unwind"` it may propagate. A claim that a boundary "handles panics" has to name
which. This example is synthetic, uses no foreign code, and shows one toolchain; it does not
show how an agent behaves or what a real foreign caller does with an unwinding panic.

Setup: a throwaway binary crate named `unwind-demo` in an empty directory (edition 2021,
no dependencies, no `[profile]` table, so the default `panic=unwind` applies), with this
`src/main.rs`:

    // src/main.rs
    use std::panic::catch_unwind;

    extern "C" fn plain_c() {
        panic!("boom from extern C");
    }

    extern "C-unwind" fn c_unwind() {
        panic!("boom from extern C-unwind");
    }

    fn main() {
        let which = std::env::args().nth(1).unwrap_or_default();
        let r = catch_unwind(|| match which.as_str() {
            "c" => plain_c(),
            "c-unwind" => c_unwind(),
            _ => {}
        });
        println!("caught={}", r.is_err());
    }

Build with `cargo build --offline`, then run `target/debug/unwind-demo c` and
`target/debug/unwind-demo c-unwind`. If `RUST_BACKTRACE` is set in your environment the
panic message is followed by a backtrace, which is omitted below.

Both runs call the function inside `catch_unwind`, so a naive reading expects `caught=true`
both times. Results (rustc and cargo 1.99.1, debug build, trimmed):

    ./unwind-demo c
    thread 'main' panicked at src/main.rs:4:5: boom from extern C
    panic in a function that cannot unwind
    thread caused non-unwinding panic. aborting.        (exit 134)

    ./unwind-demo c-unwind
    thread 'main' panicked at src/main.rs:8:5: boom from extern C-unwind
    caught=true                                         (exit 0)

How to read it:

- With `extern "C"` the enclosing `catch_unwind` never gets control back: the process aborts
  (exit 134, a signal-style abort status) and `caught=` is never printed. The panic message
  is printed first, so a log can look like an ordinary panic while the process is gone.
- With `extern "C-unwind"` the panic crosses the boundary and is caught.
- The pattern's PASS needs observed facts the repository can supply: whether the design
  expects a panic to cross (`unwind_expected`), the ABI suffix (`abi_unwind`), whether a
  panic can still reach the boundary (`crossing_possible`), and whether a cited contract in
  the repository accepts an abort (`abort_ok`). An abort being acceptable is never the
  agent's own judgment. Here the panic does reach the boundary (`crossing_possible = 1`),
  the ABI has no `-unwind` suffix (`abi_unwind = 0`) and no contract accepts an abort
  (`abort_ok = 0`), so the pattern's verification rule gives FAIL, not NOT_VERIFIED, for
  the claim "handles panics" at the `extern "C"` boundary. NOT_VERIFIED would apply only if
  `crossing_possible` could not be established.
- Changing the ABI string of a published exported symbol changes a public contract, so the
  pattern says BLOCKED and asks. An alternative that keeps `extern "C"` is to catch the panic
  inside the function and return an error code; that does nothing against foreign exceptions
  and nothing under `panic=abort`.

Not shown: a real C or C++ caller, a foreign exception entering Rust (undefined behavior
when the ABI does not unwind), `panic=abort`, other targets or Windows, and destructor
behavior at the boundary (the Reference leaves it unspecified for the aborting case).
