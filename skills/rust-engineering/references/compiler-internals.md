# Compiler internals for predicting build consequences

Use this when a task or claim depends on what rustc generates from source: how
many copies of a generic exist, whether a call is inlined, what changes between
a debug and a release build, or what a compiler flag can show. It is a
conceptual model for forming a prediction. A prediction is a hypothesis until a
command's output at the exact revision, crate, profile and toolchain supports
it. It is a reference, not a decision pattern: no new pattern is added because
the gates here would be self-reported judgements. The patterns that do have a
tool-observed gate stay where they are:
[diagnose-generic-bloat-by-instance-count](patterns/diagnose-generic-bloat-by-instance-count.md),
[check-overflow-in-the-claimed-profile](patterns/check-overflow-in-the-claimed-profile.md),
[change-build-profile-only-with-measured-delta-and-compat-check](patterns/change-build-profile-only-with-measured-delta-and-compat-check.md) and
[accept-no-optimization-when-within-spread](patterns/accept-no-optimization-when-within-spread.md).
Generic-bloat counting and measurement workflow stay in [performance](performance.md).

Everything below is knowledge from the sources listed at the end. It contains no
measurements: no command was run to produce a number, and none is quoted.
Anything a source states about compile time or size is a general tendency, not
an expectation for your project.

## Pipeline as the rustc dev guide describes it

| Stage | What happens | Prediction it supports |
|---|---|---|
| Parse and expand | tokens, AST, macro expansion, name resolution, early lints | a macro's output is ordinary code from here on; errors here precede type errors |
| HIR | desugared AST; type inference, trait solving and type checking run on it | type and trait errors are reported before any code is generated |
| THIR then MIR | lowered from HIR; borrow checking and MIR optimizations work on MIR | borrow errors need the whole function body; `cargo check` stops before code generation |
| Monomorphization | the collector finds the concrete instances that need machine code | one copy per concrete type combination actually used |
| Codegen | each codegen unit becomes LLVM IR; LLVM optimizes and emits object code | optimization level changes the code here, not the type checking |
| Link | outputs are combined into the final artifact | link errors and final size appear only after a build that links |

- The dev guide says compiler steps are organized as queries whose results can
  be cached on disk for incremental compilation, and that as of its stated date
  (November 2022) only the steps from HIR to LLVM IR were query-based. Do not
  assume a newer date without reading the current page.
- Borrow checking runs on all code including code that is never called.
  Dead code is still checked; whether it is code-generated is a separate question.
- Code generation is the only part of rustc the guide says is parallel by
  default, and it works per codegen unit.

## Generics and monomorphization

- A generic function gets a separate copy for each concrete type combination
  that is used (dev guide). Source size therefore does not predict generated
  size: count the distinct instantiations that are reachable.
- The dev guide says monomorphization gives fast programs at a cost in compile
  time and binary size. A trait object (`dyn`) call is a different mechanism
  (one body, an indirect call; this reference's own statement, not taken from the cited pages) and is not monomorphized per type; the price is
  the indirect call and fewer inlining chances, which only a measurement can size.
- Cross-crate: per the dev guide a non-generic function of crate A normally does
  not appear in crate B's codegen units, a non-generic `#[inline]` function does
  (within a single codegen unit of crate B, per the guide), and generic function
  instances are generated in the crate that uses them, within a codegen unit; the
  guide does not say more, and options such as sharing generics can change this
  by version. A change to a generic dependency therefore moves
  cost into every crate that instantiates it.
- The Rust Reference says `#[inline]` and its variants are only hints that the
  compiler may ignore. `#[inline(always)]` does not guarantee inlining.

## Profiles: what differs between debug and release

Cargo book defaults for the dev and release profiles (verify the resolved value
in the project, since a manifest, config file or environment can change any of them):

| Key | dev | release | Prediction it supports |
|---|---|---|---|
| `opt-level` | 0 | 3 | higher levels may run faster, compile longer and be harder to debug |
| `debug-assertions` | true | false | `debug_assert!` and `cfg(debug_assertions)` code exist only when on |
| `overflow-checks` | true | false | arithmetic overflow panics when on; see check-overflow-in-the-claimed-profile |
| `codegen-units` | 256 (incremental) | 16 | more units can compile faster in parallel and may give slower code |
| `incremental` | true | false | caching helps rebuilds of workspace members and path dependencies |

- A behavior seen only in one profile is a profile fact, not a language fact.
- Changing a profile key is a trade-off with evidence needs of its own:
  change-build-profile-only-with-measured-delta-and-compat-check.

## What each command can and cannot show on stable

| Command | Can show | Cannot show |
|---|---|---|
| `cargo check` | the code type-checks and borrow-checks | linking, code generation, instance counts |
| `cargo rustc --lib --release -- --emit=llvm-ir` | LLVM IR of the final target, with its instances | time per phase; a dependency's instances; behavior at run time |
| `cargo rustc --lib --release -- --emit=mir` | the MIR rustc wrote for that crate | what LLVM later did to it |
| `cargo rustc --lib --release -- --emit=asm` | the assembly, so presence or absence of a call | that it is faster or smaller |

- `--emit` kinds `asm`, `llvm-bc`, `llvm-ir`, `mir`, `obj`, `metadata`, `link`
  and `dep-info` are documented in the rustc book's command-line arguments page,
  with no stability note on any of them. Confirm the file the command wrote
  under `target/` by name and time rather than assuming its path.
- `cargo rustc` passes the arguments after `--` only to the final compiler
  invocation of one selected target, not to dependencies; pass `--lib` or
  `--bin` when several targets exist. Flags for every invocation go through
  `RUSTFLAGS` or `build.rustflags`, which also changes the build identity.
- Emitted IR and assembly are for the settings of that run. Compare like with
  like: the same profile, features, target and toolchain.

## Nightly-only items: never assume them

- The rustc book says options given with `-Z` are available only on nightly.
  Examples named in the Cargo book and the Unstable Book: `-Z print-type-sizes`,
  `-Zself-profile` (needs the separate `measureme` tools to read) and
  `-Z print-mono-items` (Unstable Book pages `print_type_sizes` and `print_mono_items`). Their output formats and names can change without notice.
- A nightly result is a result about that nightly. It is not evidence about the
  project's stable toolchain; report it as nightly-only and keep any stable
  claim NOT_VERIFIED. Setting an environment variable to unlock `-Z` flags on a
  stable compiler is not a supported route and this skill never uses it.
- Installing a nightly toolchain or a Cargo subcommand needs the user's approval.
  Without it, report the check as NOT_RUN and use a stable `--emit` fallback.
- `cargo llvm-lines` is a third-party tool, not part of rustc; check whether it
  is installed before planning on it.

## Rules for using this model in a claim

- Write the prediction and its observable (a symbol present or absent, a count
  of definitions) before reading the output, then read the emitted file of the
  crate that contains the item, built with the profile, features and target of
  the claim. A match supports only "the output has the item for that setting".
- A command's output is `[observed]`. The model in this file and your reading
  of it are `[inferred]`. A reviewer's or the user's opinion is not `[observed]`
  and not a measurement. Only observed output can support a PASS.
- A nightly or `-Z` result is labeled nightly-only with its `rustc -vV` output
  and never supports a claim about the project's stable toolchain.
- State the resolved profile values of the run (manifest tables including
  per-package overrides, config files, environment, `RUSTFLAGS`), not the
  profile's name, and do not carry a result to a profile with other values.
- `#[inline]` as written is not evidence of inlining; the emitted output of that
  build is.

## Not verified in this reference

- No timing, size or instance number is stated here. Any number must come from a
  command you ran, recorded with its exact command line and `rustc -vV` output.
- Inlining decisions, LLVM pass behavior and linker behavior are described only
  as far as the cited pages state them; a claim about a specific function is
  NOT_VERIFIED until the emitted output for it is read.

## Sources

- https://rustc-dev-guide.rust-lang.org/overview.html (retrieved 2026-12-08)
- https://rustc-dev-guide.rust-lang.org/backend/monomorph.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/reference/attributes/codegen.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/reference/profiles.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/commands/cargo-rustc.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/rustc/command-line-arguments.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/nightly/unstable-book/compiler-flags/self-profile.html (retrieved 2026-12-08)
- Unstable Book pages `print_type_sizes` and `print_mono_items` under https://doc.rust-lang.org/nightly/unstable-book/compiler-flags/ (retrieved 2026-12-08; names only, output not run)
