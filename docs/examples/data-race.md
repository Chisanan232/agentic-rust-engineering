# Example: a data race that ordinary runs do not show

Pattern: `separate-data-races-from-race-conditions`. A program that prints the expected
result on repeated runs has not been shown free of a data race; a tool that models memory
accesses can detect one. This example is synthetic and shows one detection with one tool and
one toolchain. It does not show how an agent behaves, and one detection does not show the
absence of other races.

Setup: a throwaway binary crate in an empty directory (`cargo new --bin race-demo` or an
equivalent `Cargo.toml` with edition 2021 and no dependencies), with this `src/main.rs`:

    // src/main.rs
    use std::thread;

    static mut COUNTER: u32 = 0;

    fn main() {
        let a = thread::spawn(|| unsafe { COUNTER += 1 });
        let b = thread::spawn(|| unsafe { COUNTER += 1 });
        a.join().unwrap();
        b.join().unwrap();
        println!("done");
    }

Two threads do a non-atomic read-modify-write on the same `static mut` with no
synchronization. That is a data race, which is undefined behavior in Rust.

Plain runs (`cargo run --offline`, rustc and cargo 1.99.1, five runs): each printed `done`.
Nothing failed, and the program never prints the counter, so the output could not show a
lost update even if one happened.

Under Miri, trimmed. Miri is a component of a nightly toolchain, so the toolchain and the
component have to be installed first (`rustup toolchain install nightly-2026-08-21` and
`rustup component add miri --toolchain nightly-2026-08-21`; this installs software and
needs the network, so it is outside the offline commands here). Run
`cargo +nightly-2026-08-21 miri run --offline` (miri 0.1.0 8925ea358a 2026-08-20):

    error: Undefined Behavior: Data race detected between (1) non-atomic write on thread
    `unnamed-1` and (2) non-atomic read on thread `unnamed-2` at alloc1
     --> src/main.rs:7:39
    ...
    help: and (1) occurred earlier here
     --> src/main.rs:6:39
    ...
    error: aborting due to 1 previous error        (exit 1)

How to read it:

- Five clean plain runs are not evidence of absence. A race that corrupts nothing visible in
  those runs is still undefined behavior, and a compiler may assume it never happens.
- Miri reports the race on an execution it explored. It is dynamic: it finds races on the
  paths and schedules it ran, so a clean Miri run on a test suite is not a soundness proof
  (see pattern `miri-evidence-is-not-soundness`).
- A data race is not the same thing as a race condition. A program using `Mutex` or atomics
  can have no data race and still give a wrong answer that depends on thread ordering; Miri
  would not flag that, and this example does not cover it.
- The fix is a design choice, not a tool result: an `AtomicU32`, a `Mutex<u32>`, or removing
  the sharing. Which one is right depends on the invariants and cost, and this example does
  not choose.

Not shown: that the fixed variants run clean under Miri (they were not run), any timing or
overhead measurement, ThreadSanitizer, `loom`, and behavior on other targets or toolchains.
