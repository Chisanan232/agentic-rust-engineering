# Tutorial: three checks in five minutes

This walks through three things ARE's utilities do, using only files that ship in this repository. It needs Python 3
and git. It reads files, makes no network request, writes nothing and asks for no credentials or accounts. Each step
shows the real output fields; a test in this repository runs every command below and compares them, so the page cannot
drift from the tools.

```sh
git clone https://github.com/Chisanan232/agentic-rust-engineering.git
cd agentic-rust-engineering
```

## 1. Discover a project's facts without running it

```sh
python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run \
    --manifest-dir evaluation/workspaces/context-evident/workspace
```

Expect:

```text
mode = files_only
fact workspace.members_declared = ["crates/quill"] | observed
fact resolver = "2" | observed
fact toolchain.rustc = "rustc not run (--no-run)" | unknown
```

Every fact says how it is known. What the tool could not read is `unknown`, never a guess.

## 2. Zero tests is not a pass

A saved `cargo test` log where nothing ran, with exit status 0:

```sh
python3 -B -I skills/rust-engineering/scripts/test_receipt.py --exit 0 \
    --output scripts/tests/fixtures/test_receipt/libtest-zero-tests.txt
```

Expect:

```text
state = EMPTY_SELECTION
reason = no test ran (0 ignored); exit 0 with zero tests run is not a pass
```

The exit status alone would say success. The receipt says nothing was verified.

## 3. A benchmark inside its own spread

Two saved benchmark records with synthetic numbers (not measurements of anything). Samples of 10, 11, 12 seconds
against 11.5, 13, 14:

```sh
python3 -B -I skills/rust-engineering/scripts/compare_benchmarks.py \
    scripts/tests/fixtures/compare_benchmarks/baseline.json \
    scripts/tests/fixtures/compare_benchmarks/overlapping.json
```

Expect:

```text
comparison.verdict = INCONCLUSIVE
comparison.reasons[0].code = ranges_overlap_or_touch
```

The ranges overlap, so no difference is shown and the right outcome is to keep the code unchanged. With clearly
separated samples (`improved.json`) the same tool reports `IMPROVED`:

```sh
python3 -B -I skills/rust-engineering/scripts/compare_benchmarks.py \
    scripts/tests/fixtures/compare_benchmarks/baseline.json \
    scripts/tests/fixtures/compare_benchmarks/improved.json
```

```text
comparison.verdict = IMPROVED
comparison.reasons[0].code = ranges_strictly_separated
```

## Where next

[Worked recipes](/recipes/) show the same tools on libraries, binaries, FFI, embedded and WASM crates, and the
[catalog](/catalog) lists every tool and pattern. What this proves and does not prove about agents is on
[Benchmarks and honest limits](/benchmarks-and-limits).
