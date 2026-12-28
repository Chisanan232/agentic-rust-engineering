# Fresh user journey verification

Status: executed locally on 2026-12-11 and again on 2026-12-28 (see "Re-run" below). This
records what was run; it is not a claim that a user on another machine or host will see the
same.

## Scope

Verified: from a clean clone, run the hygiene check and then one utility of each kind
described in [examples/README.md](examples/README.md) (discovery, impact scope, test
receipt), using the commands as written in the docs.

NOT run:

- Host discovery by Claude Code or Codex. The skill was never installed into either
  host and no agent loaded it; whether a host discovers `skills/rust-engineering` is
  `NOT_RUN` here. The plugin install commands in [quickstart.md](quickstart.md) were not
  executed.
- A clone from the hosted remote. The clone source was a local copy of the repository
  (the repository is private), so network and credential steps are untested.
- Other platforms, Python versions, or a machine without `cargo`
  (see [troubleshooting.md](troubleshooting.md) for that case).
- The effect on any agent's work (not measured).

## Environment

macOS on arm64, Python 3.14.7, cargo 1.99.1 (2026-08-27), a throwaway directory created
with `mktemp -d`. Tested revision: `df60e3c`, the head that held every file this record
describes except this record itself; later commits add this file and a one-sentence wording
correction in `docs/examples/README.md`, and nothing else.

## Steps and results

`<repo>` stands for the local path of the repository the clone was taken from.

| # | Command (in the throwaway directory unless noted) | Exit | Observed |
|---|---|---|---|
| 1 | `git clone --quiet --branch <branch> <repo> are` | 0 | clone made |
| 2 | `git rev-parse --short HEAD` (in `are`) | 0 | `df60e3c` |
| 3 | `python3 --version` | 0 | `Python 3.14.7` |
| 4 | `cargo --version` | 0 | `cargo 1.99.1 (5f94df478 2026-08-27)` |
| 5 | `python3 -B -I scripts/check_hygiene.py` | 0 | `hygiene: PASS (2329 entries)` |
| 6 | `python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run` | 0 | JSON, `mode` `files_only`; the repository itself is not a Rust project, so the facts are mostly `unknown` |
| 7 | `cargo metadata --format-version 1 --offline --locked --no-deps --manifest-path docs/examples/fixtures/ffi-cdylib/Cargo.toml > "$OUT/ffi.json"` | 0 | file written |
| 8 | `discover_context.py --manifest-dir docs/examples/fixtures/ffi-cdylib --metadata "$OUT/ffi.json"`, filtered with the `facts` function from [examples/README.md](examples/README.md) | 0 | `package.ffi-demo.targets` shows `crate_types` `["cdylib", "rlib"]`, `observed`, as in [examples/ffi.md](examples/ffi.md) |
| 9 | `cargo metadata ...` for `evaluation/workspaces/multi-crate/workspace`, then `impact_scope.py --metadata "$OUT/mc.json" --changed crates/kv-util/src/lib.rs` | 0 | `candidate_scope.packages` is `['kv-app', 'kv-util']`, as in [examples/before-after.md](examples/before-after.md) |
| 10 | `test_receipt.py --exit 0 --output scripts/tests/fixtures/test_receipt/libtest-zero-tests.txt` | 0 | `state` is `EMPTY_SELECTION` |
| 11 | `grep -n 'no_std' evaluation/workspaces/context-mixed/workspace/crates/ember/src/lib.rs` | 0 | `1:#![no_std]`, as in [examples/binary.md](examples/binary.md) |
| 12 | `git status --short \| wc -l` (in `are`) | 0 | `0`: no step wrote into the clone |

`$OUT` is a second `mktemp -d` directory. Exit status 0 on a utility means it produced a
report; the state inside it is what to read.

## Result

Steps 1 to 12: exit 0, outputs as documented. The remaining examples
(library, binary, embedded, WASM, no-change, troubleshooting tables) were produced by
running their commands in the working copy before this clone was made; they were not
re-run in the clone.

## Re-run, 2026-12-28

Why: PR 150 changed the quickstart utilities block (`--manifest-dir`, `cargo metadata
--locked`, then `impact_scope.py`), after the run above.

Same environment (macOS arm64, Python 3.14.7, cargo 1.99.1), a fresh local clone of the
repository checked out at `636fd98` (the merge of PR 150), a throwaway directory. Still a
local clone, one machine, no host discovery; the NOT run list above is unchanged.

| # | Command | Exit | Observed |
|---|---|---|---|
| 1 | `python3 -B -I scripts/check_hygiene.py` | 0 | `hygiene: PASS (2391 entries)` |
| 2 | `discover_context.py --no-run` | 0 | JSON, `mode` `files_only` |
| 3 | `cargo metadata --offline --locked --format-version 1 --manifest-path <clone>/docs/examples/fixtures/ffi-cdylib/Cargo.toml > m.json` | 0 | file written; the fixture has a `Cargo.lock` |
| 4 | `discover_context.py --no-run --manifest-dir <clone>/docs/examples/fixtures/ffi-cdylib` | 0 | `package.ffi-demo.*` facts, `observed` |
| 5 | `impact_scope.py --metadata m.json --changed src/lib.rs` | 0 | `candidate_scope`, `complete` true |
| 6 | `git status --short \| wc -l` (in the clone) | 0 | `0`: no step wrote into the clone |

Steps 1 to 6: exit 0. Step 3 needs the `Cargo.lock` the fixture ships, as the quickstart
now says.
