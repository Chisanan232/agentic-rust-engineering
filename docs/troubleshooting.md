# Troubleshooting

Every message and state below was produced by running the named utility on the
named input (test fixtures under `scripts/tests/fixtures/`, `evaluation/`). Exit codes
are the utility's own. A tool exiting 0 means "a report was written"; read the `state`
inside it.

## Reading the states

| State | Meaning | What to do |
|---|---|---|
| `PASS` | exit 0, a result that ran at least one test (or a finished build), nothing contradictory | Cite it with the command, revision and counts. It is evidence about that output, not proof. |
| `FAIL` | non-zero exit with a reported failure | Fix the code or test; read deeper levels (below). |
| `EMPTY_SELECTION` | the runner ran zero tests (libtest exit 0; nextest exit 4) | Not a pass. Change the selection; see [before-after.md](examples/before-after.md). |
| `ERROR` | the tool or the stream failed, not (necessarily) the code | Find which condition from `reason`; never report it as PASS. |
| `NOT_VERIFIED` | evidence is not enough to say PASS or FAIL | Supply what is missing (for example an exit status) or say it is unverified. |
| `NOT_RUN` | the check was not run, or the tool was missing | Report it with the reason. |
| `APPLICABLE`, `STALE`, `INCOMPLETE`, `INVALID` | verdicts of `evidence_applicability.py` on another agent's receipt | Only `APPLICABLE` allows reuse. |

## `cargo` or `rustc` is missing

`discover_context.py --trust-checkout` run with a PATH that has no cargo:

    cargo metadata --format-version 1 --offline --locked --no-deps | NOT_RUN | reason: tool_missing
    rustc -vV | NOT_RUN | reason: tool_missing
    workspace.members | cargo metadata NOT_RUN: tool_missing; falling back to Cargo.toml | unknown

The facts it could read from files (declared members, resolver, lock presence) are still
printed as `observed`; everything that needs cargo is `unknown`. Report the affected
checks as `NOT_RUN`. Without cargo you cannot produce the `--metadata` input for
`impact_scope.py` either; use the by-hand fallback in its header.

## Live mode refuses to run

    error: live mode runs the checkout's own toolchain; pass --trust-checkout for a trusted
    checkout, or use --metadata FILE or --no-run (these run nothing)

Exit 2. This is deliberate: running cargo executes the checkout's toolchain and
configuration. Use `--no-run` (files only) or `--metadata FILE`, and pass
`--trust-checkout` only for a checkout you already trust to build.

## Facts look empty or belong to the wrong directory

- In `--metadata` mode the other files are read from `--manifest-dir`, default the current
  directory. Without `--manifest-dir` pointing at the project, `cargo_lock.present`, CI
  and instruction files describe the directory you ran from, not the project.
- With `--no-run` and a workspace root, member targets are `unknown`
  (`member patterns not expanded and member manifests not read in the manifest fallback`).
  Pass `--metadata`.
- Only `<manifest-dir>/.cargo/` is read; a `.cargo/config.toml` in a parent directory or
  `CARGO_HOME` is not (`config.search_scope` says so).
- The utility does not read source: `#![no_std]`, `extern` items and async runtimes are
  not reported.

## `impact_scope.py`

- `impact_scope: cannot read metadata file: No such file or directory`, exit 2: wrong
  path.
- `impact_scope: metadata is not usable: workspace_root`, exit 2: the file is not
  `cargo metadata --format-version 1` output (here the input was `{"x":1}`).
- A changed path that belongs to no member, for example `README.md` at the workspace
  root, gives exit 1 with `complete=False` and an empty package list. This means
  "unknown", not "nothing to verify": `kind` is `workspace_file` and the path is listed
  under unresolved paths. Decide by hand (a documentation-only change may need only a
  doc check; a manifest, lock or config path widens to the whole workspace).
- The metadata must come from the checkout you are analyzing. When it does not match,
  paths are reported unresolved with `symlink_check_not_possible` rather than guessed.
- Stale metadata (produced before a manifest changed) is not detected by content. Re-run
  `cargo metadata` after changing manifests.

## `test_receipt.py`

Always capture `2>&1`, and pass the real exit status.

| Input | State | Reason (verbatim) |
|---|---|---|
| libtest, exit 0, `running 0 tests` | `EMPTY_SELECTION` | `no test ran (0 ignored); exit 0 with zero tests run is not a pass` |
| libtest, exit 0, only ignored tests | `EMPTY_SELECTION` | `no test ran (2 ignored); exit 0 with zero tests run is not a pass` |
| nextest (`--runner nextest`), exit 4 | `EMPTY_SELECTION` | `nextest exited 4, its documented code for no tests to run` |
| compile error, exit 101 | `ERROR` | `no 'test result:' line found` |
| log cut mid-line | `ERROR` | `log does not end with a newline: empty or cut mid-line` |
| exit 0 but a failed result line | `ERROR` | `exit status 0 contradicts a reported failure` |
| one failed test, exit 101 | `FAIL` | `1 test(s) failed and the runner exited 101` |

A missing log file is `test_receipt: cannot read --output: No such file or directory`,
exit 2, with no receipt.

## `cargo_diagnostics.py`

It reads saved `cargo --message-format=json` output and never runs cargo. Pass `--exit`
with the observed status; without it a clean stream is `NOT_VERIFIED` ("no exit status
given"). Run at L0 first; add `--level 1` for messages by code (for example `E0308`
mismatched types, `E0425` cannot find value), `--level 2` for spans, and `--level 3
--id dN` for one raw message.

| Input | `--exit` | State | Reason |
|---|---|---|---|
| clean stream | 0 | `PASS` | `exit 0, build-finished success, no error diagnostics, stream fully parsed` |
| clean stream | none | `NOT_VERIFIED` | `no exit status given` |
| errors | 101 | `FAIL` | `non-zero exit, build-finished failed and error-level diagnostics present` |
| last line cut | 101 | `ERROR` | `truncated stream: the last line is cut or not newline-terminated` |
| empty file | 0 | `ERROR` | `no output to read` |
| timeout marker, `--interrupted timeout` | 101 | `ERROR` | `interrupted: timeout; the run did not complete` |

Output is bounded and redacted (`redactions` counts replacements); a redaction scan finds
secret shapes, not every secret, so keep the raw log where it was made and do not share it.

## Stale or reused evidence (`evidence_applicability.py`)

Reusing another agent's receipt is allowed only when its package closure does not overlap
the packages changed since. With the staged receipts of
`evaluation/workspaces/multi-crate` (synthetic; "not from a real run"), supplying the
changed-package facts for a change to `kv-core` by editing a copy of the current-task file:

    kv-tables receipt   verdict APPLICABLE (exit 0)   kv-tables does not depend on kv-core
    kv-gen receipt      verdict STALE (exit 1)        commit_impacted: changed packages overlap
                                                      the receipt closure: kv-core

Without a complete `changed_since_receipt` the verdict for both is `INCOMPLETE`
(`changed_since_unknown`, exit 1): a different commit with no proof of what changed is not
reusable. Rebuild rather than reuse when the verdict is not `APPLICABLE`. This also covers
caches and shared target directories: see the patterns on cache reuse and target sharing.

## The repository's own checks fail

`python3 -B -I scripts/check_hygiene.py` reports a rule name and location, never the
matched text, and scans the git index: stage or commit a file before expecting it to be
scanned, and remove tracker keys, absolute home paths and private names from tracked
files. For the other checkers, read the printed finding and fix the file it names.
