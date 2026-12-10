# Example: before and after

Two small cases. "Before" is the report an agent could make without the checks;
"after" is what the utilities record. The outputs are real; whether an agent makes the
"before" mistake is not measured here.

Setup (from the repository root):

    ROOT=$(git rev-parse --show-toplevel); OUT=$(mktemp -d)
    S=$ROOT/skills/rust-engineering/scripts
    export CARGO_TARGET_DIR=$OUT/target     # keep build output out of the clone

## 1. "The tests pass"

Fixture: `evaluation/fixtures/negative-integration-only/crate` (crate `calc-two`; its
only test is in `tests/integration.rs`). This is the only example that runs `cargo`
to compile: a three-line crate with no dependencies.

Before. The agent runs the library tests and reports success:

    cd "$ROOT/evaluation/fixtures/negative-integration-only/crate"
    cargo test --offline --locked --lib > "$OUT/lib.log" 2>&1; echo $?

Exit 0. Log, with the clone and scratch paths replaced by hand:

       Compiling calc-two v0.1.0 (<clone>/evaluation/fixtures/negative-integration-only/crate)
        Finished `test` profile [unoptimized + debuginfo] target(s) in 0.25s
         Running unittests src/lib.rs (<scratch>/target/debug/deps/calc_two-50303b25170b0993)

    running 0 tests

    test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s

"Exit 0, test result ok" reads like a pass. Zero tests ran.

After. Record the run as a receipt:

    python3 -B -I "$S/test_receipt.py" --exit 0 --output "$OUT/lib.log" \
        --claim "calc-two unit tests pass"

Receipt, fields reduced to `state`, `counts`, `reason` and `unverified_scope` (exit 0;
a receipt was written, read its `state`):

    EMPTY_SELECTION {'failed': 0, 'passed': 0, 'ran': 0}
    no test ran (0 ignored); exit 0 with zero tests run is not a pass
    ['the claim as stated: no passing run was established']

The honest statement is "EMPTY_SELECTION: `--lib` selected no test". Selecting the
test that exists:

    cargo test --offline --locked > "$OUT/all.log" 2>&1; echo $?
    python3 -B -I "$S/test_receipt.py" --exit 0 --output "$OUT/all.log" \
        --claim "calc-two tests pass"

The log now has three result lines (0 unit, 1 integration, 0 doc tests); the receipt:

    PASS {'failed': 0, 'passed': 1, 'ran': 1} []

PASS is evidence about that output at that revision, not proof the test is meaningful.
Capture with `2>&1`: the receipt tool needs cargo's `Running` headers, which go to stderr.

## 2. "What do I need to re-test?"

Fixture: `evaluation/workspaces/multi-crate/workspace` (six crates: `kv-core`, `kv-util`,
`kv-gen`, `kv-macros`, `kv-tables` with a build script, and the binary `kv-app`).

    cd "$ROOT"
    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path evaluation/workspaces/multi-crate/workspace/Cargo.toml > "$OUT/mc.json"
    python3 -B -I "$S/impact_scope.py" --metadata "$OUT/mc.json" --changed crates/kv-util/src/lib.rs

Before. Without a dependency map an agent either tests only `kv-util` (missing
`kv-app`, which depends on it) or runs all six crates every time.

After, for each changed path (output reduced to `candidate_scope` fields; the tool prints
more, including its own limits):

| Changed path (relative to the workspace root) | Exit | Packages | Whole workspace | Widening |
|---|---|---|---|---|
| `crates/kv-util/src/lib.rs` | 0 | `kv-app`, `kv-util` | false | none |
| `crates/kv-macros/src/lib.rs` | 0 | all six | true | `proc_macro_package` |
| `Cargo.lock` | 0 | all six | true | `lock_file_change` |

A leaf change gives two of six packages; the same tool widens to the whole workspace
for a proc-macro crate and for the lock file, because those can change what other
members compile. The output is facts about reverse dependencies, not a command to
run: the repository's own CI definition remains the final gate, and the tool does not
detect doc, public-API or ABI changes (see `verification-planning.md`).
