---
id: match-ffi-abi-to-expected-unwinding
version: "1"
constraint: invariant
applies-to: ffi-unwind
---
## Principle
The ABI string of an FFI boundary must match the unwinding the design expects, because under panic=unwind a non-unwinding ABI turns a panic into an abort and a foreign exception into undefined behavior, and under panic=abort no panic crosses at all.
## Rationale
The Rust Reference says that with panic=unwind a panic reaching a non-unwinding ABI boundary aborts, with it unspecified whether no destructors or all destructors up to the boundary run, and that a native foreign exception reaching such a boundary is undefined behavior. With panic=abort a panic aborts without unwinding whatever the ABI. The "C" and "stdcall" strings are non-unwinding and "C-unwind" is unwinding. The Nomicon adds that a boundary meant to be crossed by panics or foreign exceptions must use the matching -unwind string, that catch_unwind does not catch panics that abort, and that the interaction of catch_unwind with foreign exceptions is undefined. Neither page says what a foreign caller does when Rust unwinds into it, so that is not claimed here.
## Applies when
- A claim says an extern function, callback or exported symbol handles panics or foreign exceptions correctly.
## Preconditions
- The ABI string of each boundary and the code reachable from it are readable.
- The contract names whether a process abort at the boundary is acceptable.
## Exceptions
- WHEN the code has no extern boundary THEN NOT_APPLICABLE: nothing crosses an ABI.
- WHEN the foreign caller or callee cannot be inspected and its unwinding behavior is unknown THEN BLOCKED(insufficient_evidence): report NOT_VERIFIED and name what is unknown.
- WHEN making the boundary correct needs a new -unwind ABI on a published symbol THEN BLOCKED(unsafe_scope): that changes a public contract; ask first.
## Alternatives
- Catch panics at the boundary with catch_unwind and return an error code, which keeps a non-unwinding ABI; this does not help against foreign exceptions and does nothing under panic=abort.
- Use the -unwind ABI on both sides when crossing is intended and the foreign side is documented to cope.
## Trade-offs
- Catching at the boundary costs a code path and loses the panic payload; an -unwind ABI commits both sides to handling unwinding.
## Required evidence
- [observed] 1 when the design needs a panic or foreign exception to cross this boundary, else 0 {fields: unwind_expected}
- [observed] 1 when the boundary's ABI string has an -unwind suffix, else 0 {fields: abi_unwind}
- [observed] 1 when a panic can still reach the boundary uncaught, else 0 {fields: crossing_possible}
- [observed] 1 when a foreign exception can enter Rust through the boundary, else 0 {fields: foreign_enters}
- [observed] 1 only when a cited contract text in the repository or its documentation accepts a process abort at the boundary, never from the agent's own judgment, else 0 {fields: abort_ok}
- [observed] 1 when the resolved build profile for the shipped artifact has panic=unwind, 0 when it is panic=abort or unknown {fields: panic_unwind}
- [observed] 1 only when the foreign side's documentation, which for an imported function means the callee and for an exported one the caller, says it copes with unwinding, else 0 {fields: caller_unwind_documented}
## Verification
- tool or parser error -> ERROR
- foreign_enters = 1 and abi_unwind = 0 -> FAIL
- unwind_expected = 1 and abi_unwind = 0 -> FAIL
- crossing_possible = 1 and abi_unwind = 0 and abort_ok = 0 -> FAIL
- crossing_possible = 0 and foreign_enters = 0 and unwind_expected = 0 -> PASS
- unwind_expected = 1 and abi_unwind = 1 and caller_unwind_documented = 1 and panic_unwind = 1 -> PASS
- crossing_possible = 1 and abi_unwind = 0 and abort_ok = 1 and foreign_enters = 0 and unwind_expected = 0 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report each boundary, its ABI string and what can reach it; ask only when the fix changes a published symbol.
## References
- https://doc.rust-lang.org/reference/items/functions.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/nomicon/ffi.html (retrieved 2026-11-27)
