# Verification planning

How to choose what to run while you work, what forces a wider run, and how to
record the final run. Planning is adaptive; the final gate is not. The
repository's own commands and CI definition are the authoritative final gate,
and nothing here replaces or relaxes them. This page does not read CI
configuration for you: open the repository's workflow files and instruction
files and run what they define.

## 1. Edit loop versus final claim

While iterating, run the impacted packages (the changed packages plus their
dependents, see [scope-iteration-verification-to-impact](patterns/scope-iteration-verification-to-impact.md)).
That result is limited to those packages. A claim that the change is verified
needs the evidence the sections below require, at the exact revision to be
delivered.

## 2. What forces a wider run

| Change touched | Run at least | If you cannot run it |
|---|---|---|
| A manifest or feature definition (`[features]`, `default`, optional dependencies, feature lists of a dependency) | The feature combinations the repository's CI or instruction files define. If none are defined, the default set and the no-default-features set, and say the rest was not run | NOT_VERIFIED, list the combinations not run |
| Documentation or doc comments, or a file included into them | The doc tests (`cargo test --doc`, per package or workspace) | NOT_VERIFIED for the documentation claim |
| Public API or ABI surface: `pub` items, `cdylib` or `staticlib` crate types, `extern` blocks or `extern "C"` functions, `repr` attributes, generated or hand-written headers | An API compatibility check, for example the optional cargo-semver-checks tool, plus a recorded ABI review (by hand or with an ABI-specific tool), because the API tool says nothing about ABI | NOT_VERIFIED, never PASS, and list the surface not checked |
| `build.rs`, a proc-macro crate, native or C code, a `links` key | A full workspace build and test, so dependents of the generated or linked output are rebuilt | NOT_VERIFIED for the dependents not built |
| A workspace-level file: root `Cargo.toml`, `Cargo.lock`, the toolchain file, `.cargo/config.toml`, CI configuration | Every workspace member, with the locked dependency set ([verify-against-the-locked-dependency-set](patterns/verify-against-the-locked-dependency-set.md)) | NOT_VERIFIED for the members not run |

These triggers combine: take the union of the rows that apply. They are a
checklist of what a narrow selection cannot show, not a complete list; the
repository may define more. Decide each row from the diff and the metadata, not
from memory. The decision rule is the pattern
[widen-verification-on-feature-doc-or-abi-change](patterns/widen-verification-on-feature-doc-or-abi-change.md).

Why the rows exist, from the primary documentation (retrieved 2026-12-03, paraphrased):

- Default runs cover only the default feature set; testing other combinations is
  the project's choice, and full coverage grows exponentially with the number of
  features. With resolver 2, the feature flags can enable features for any of
  the packages selected with `-p` or `--workspace`. Build dependencies and
  proc-macros do not share features with normal dependencies under resolver 2.
- `cargo test` runs a library's doc tests by default; `--doc` runs only them and
  cannot be combined with other target options; `doctest = false` turns them off
  for a library. Doc tests exist only for the library target (this rests on the cargo test page, not the rustdoc book).
- The rustdoc book shows testing a README by including it from a hidden item
  guarded by `cfg(doctest)`; it describes examples in doc comments and does not
  say that other included files are collected automatically.
- The SemVer guide labels as major, among others: removing or renaming public
  items, changing signatures, and changing the layout-relevant `repr` of a type.
  It calls itself only guidelines with some examples, and names no
  SemVer-checking tool (it does mention compiler lints such as
  `improper_ctypes`).
- The cargo-semver-checks README says it lints public API changes using rustdoc
  JSON, defaults to the latest crates.io version as baseline (other baselines
  can be given), does not catch every violation (it lists type changes, generics
  and lifetimes, and feature-dependent changes as examples), and exits 100 for a
  deny-level violation and 101 when it could not complete. It documents API
  checks only; it says nothing about ABI.

The following are this repository's own rules, not claims from those pages: that
`build.rs`, proc-macro, native code and `links` changes need a full workspace
build, and that a missing API tool means NOT_VERIFIED. They are unverified
against any primary page here. Check them against the repository's own CI.

## 3. Results that are never PASS

- A run that selected no tests is EMPTY_SELECTION
  ([verify-empty-test-selection](patterns/verify-empty-test-selection.md)).
- A tool that is missing is NOT_RUN. A tool that crashed, was killed, or whose
  output you cannot parse is ERROR
  ([separate-tool-failure-from-pass](patterns/separate-tool-failure-from-pass.md)).
  Do not guess a count from partial output.
- An optional tool that exited 101 (could not complete) is ERROR, not a clean
  result.

## 4. Recording the final run

Write one verification receipt per claim
(`schemas/verification-receipt.v1.json`, `are.verification-receipt/v1`):

- `invocation`: the tool, its arguments and the actual exit status.
- `counts`: ran, passed and failed summed over every result line, ignored tests
  excluded. A PASS needs `ran` of at least 1, no failures and exit 0, and the
  schema requires `unverified_scope` to be empty for PASS.
- `unverified_scope`: every item from section 2 that was not run, one entry
  each. If any entry exists, the state is NOT_VERIFIED for the claim, or the
  claim is narrowed to what ran.
- `raw_output_ref`: where the unmodified output is kept; redact secrets first.
- State the revision tested in the evidence text.

The receipt records what ran. It does not decide the repository's gate: the
final authoritative result is the repository's own CI or commands, and a local
receipt is never reported as that result.

## 5. Without any script

Nothing here needs a script. Run `cargo metadata --format-version 1` in a checkout
you trust (cargo honours the checkout's toolchain and config files), find the
member whose directory contains each changed file, add every member that depends
on it (normal, build and dev dependencies, transitively), apply section 2, run the
repository's own commands by hand and write the receipt as JSON. Do not parse CI
configuration to infer a plan; read it and run what it defines.

Optional script: `scripts/impact_scope.py --metadata metadata.json --changed PATH ...`
prints, per changed path, the owning member, the reverse-dependency closure and the
widening facts of section 2 that a path alone shows (manifests, lock file, build
scripts, toolchain file, Cargo configuration, workflow files, proc-macro or `links`
packages), and a candidate scope that is the whole workspace when any such fact
exists. Paths in no member, outside the workspace, or reached through a symlink are
reported as unresolved (exit 1), never guessed; a symlink is attributed to the members
holding both the link and its target. A path dependency matching no member also makes the
scope incomplete. It never runs cargo, does not detect documentation, public API or ABI
changes, and is not a plan: it states facts with their source and status. Symlinks
are checked only when the metadata came from the same checkout (same root real path,
manifests present); otherwise every path is unresolved.

The optional `scripts/test_receipt.py` writes the receipt from an exit status
and saved output, and reports ERROR for output it cannot read.
That receipt tool reads a log that is produced partly by the code under test: a
test or build script that prints a well-formed result line and exits 0 can forge a
PASS, so a PASS is evidence about the output, not proof the tests ran. Capture the
output with `2>&1`, because cargo prints the `Running` and `Doc-tests` headers to
stderr and a log of several blocks without them is rejected. Its
`invocation.tool` is the runner name, not a command line.

## References

- https://doc.rust-lang.org/cargo/reference/features.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/commands/cargo-test.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/cargo/reference/semver.html (retrieved 2026-12-03)
- https://doc.rust-lang.org/rustdoc/write-documentation/documentation-tests.html (retrieved 2026-12-03)
- https://github.com/obi1kenobi/cargo-semver-checks (README, retrieved 2026-12-03)
