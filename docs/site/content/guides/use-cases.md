# Use cases by project type

Every case below is a worked example on a small synthetic project kept in this repository, run with the real utilities.
Where a utility applies, the example runs it for real; the no-change case runs none and the data-race case uses a race
detector instead. They show what the tools report and how the skill says to read it. They are not field reports: no production case
study exists, and none of them shows how an agent behaves.

| If the work involves | What ARE has you check first | Worked example |
|---|---|---|
| A library crate | Target kinds and the declared minimum Rust version; no workload is assumed | [library](/recipes/library) |
| A crate with a binary target | A `bin` target is a fact; which kind of program it is stays `unknown`, and the advice is to stop until someone says | [binary](/recipes/binary) |
| A command-line tool versus a daemon | The same facts for both; the difference is read from the source (a loop, a listener, a pid file) | [service and daemon](/recipes/service-daemon) |
| An FFI boundary | Crate types such as `cdylib`, and which ABI string decides what a panic does | [FFI](/recipes/ffi), [unwinding](/recipes/ffi-unwind) |
| Embedded or `no_std` code | The build target triple, and `#![no_std]` in the source | [embedded](/recipes/embedded) |
| WebAssembly | The wasm build target; whether the host is a browser or WASI stays `unknown` until the user or repository says | [WASM](/recipes/wasm) |
| Concurrency | A passing run is not evidence against a data race; a tool that models memory accesses can detect one | [data race](/recipes/data-race) |
| Arithmetic and build profiles | Overflow behavior is only verified for the profile that ran | [overflow and profile](/recipes/overflow-profile) |
| Reporting that a change is done | A report with counts and exit status, compared with one without | [before and after](/recipes/before-after) |
| A request with no evidence of a problem | Making no change, or stopping when the evidence is insufficient | [when to change nothing](/recipes/no-change) |

Start with the [tutorial](/guides/tutorial) if you want to run something first, or the
[catalog](/catalog) to see every tool and decision pattern.
