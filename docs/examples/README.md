# Worked examples

Status: pre-release. Each example runs an existing optional utility against a small
synthetic project in this repository and shows its real output, trimmed where it says so.
Nothing here shows how an agent behaves, and the effect of ARE on agent quality is NOT
measured: the single real-agent cohort made so far was truncated and inconclusive
(`docs/evaluation/arm-c-cohort-result.md`), and one result does not establish a
comparison with anything.

The commands are run from the repository root with Python 3 and, where stated, `cargo`
(1.99.1 when the outputs were captured). No example compiles anything except the one
three-line crate in `before-after.md`.

## What discovery distinguishes

`discover_context.py` prints facts with an evidence kind and never an archetype. The
archetype vocabulary used by the evaluation oracle (CLI, DAEMON, EMBEDDED, FFI, LIBRARY,
SERVICE, UNKNOWN, WASM) and the signal table that maps facts to hints are in
`skills/rust-engineering/references/context-discovery.md`; choosing is the agent's job.
The table says which archetypes a fact can support:

| Archetype | Example | What the utility shows | What you read by hand |
|---|---|---|---|
| Library | [library.md](library.md) | target kinds, `rust-version` | exported API |
| CLI, service, daemon | [binary.md](binary.md) | a `bin` target exists | which of the three, and the workload |
| Daemon versus CLI | [service-daemon.md](service-daemon.md) | the same facts for both | the source: loop, listener, pid file |
| FFI | [ffi.md](ffi.md) | `cdylib` or `staticlib` crate types | `extern` items, the foreign caller |
| Embedded, no_std | [embedded.md](embedded.md) | a `build.target` triple | `#![no_std]` in the source |
| WASM | [wasm.md](wasm.md) | a wasm `build.target` | browser versus WASI host |

Database-like, HPC and security-sensitive have no example: the utility surfaces no fact
that separates them, and the reference lists what to read by hand (dependencies, source).
Service versus daemon versus CLI is likewise not settled by any utility output.

Adversarial cases:

- [overflow-profile.md](overflow-profile.md): the same test passes under one profile and fails under the other.
- [data-race.md](data-race.md): clean plain runs, a data race reported under Miri.
- [ffi-unwind.md](ffi-unwind.md): a panic inside `catch_unwind` aborts the process through `extern "C"` and is caught through `extern "C-unwind"`.

Also here: [before-after.md](before-after.md) (the same task with and without the skill's
checks) and [no-change.md](no-change.md) (cases where the right advice is to change
nothing). Failures are in [../troubleshooting.md](../troubleshooting.md); a recorded
fresh-clone run is in [../fresh-journey-verification.md](../fresh-journey-verification.md).

## Common setup

    OUT=$(mktemp -d)        # scratch directory for metadata files

`cargo metadata` runs the project's toolchain and configuration, so run it only in a
checkout you trust (these fixtures are). The utilities never run cargo themselves in
the `--metadata` mode used below.

To keep outputs short, these examples filter the facts with this shell function (not part
of ARE):

    facts() { python3 -c 'import json,sys
    for f in json.load(sys.stdin)["facts"]:
        i = f["id"]
        if i.endswith((".targets", ".rust_version", ".build_script_present")) or i == "config.keys":
            print(i, json.dumps(f["value"]), f["evidence_kind"], sep=" | ")'; }

The synthetic fixtures for FFI, embedded and WASM are in `docs/examples/fixtures/`. They
are never built; only their manifests are read. The two binary fixtures there, `cli-bin` and
`daemon-bin`, have a `src/main.rs`; they were only checked with `cargo check`, never run
(`daemon-bin` would bind a socket and write a pid file if run).
