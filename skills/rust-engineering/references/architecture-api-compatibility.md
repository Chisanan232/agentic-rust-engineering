# Architecture, API and compatibility boundaries

Use this when a change or review turns on where a boundary sits: splitting or
merging crates, what a crate exposes publicly, feature flags, the minimum
supported Rust version, `no_std` or target support, an FFI boundary, or an error
or trait-object type that crosses a crate.

## Honest limits

This is knowledge guidance, not measured. It paraphrases the Rust API Guidelines,
the Cargo book, the Rust Reference and the rustc book (retrieved 2026-12-08,
stable pages; the fetched pages are listed under Sources). Evidence kinds: a
statement taken from a cited page is `[source]`; a "when" condition or advice
written here is `[inferred]`; no command was run to write this file, so there is
no `[observed]` content and no number. No measurement here shows that following
this guidance improves outcomes. Repository conventions, the manifest and the
project's stated compatibility policy outrank this reference. Correctness,
safety and published compatibility contracts are constraints, never trade-offs.
A decision pattern form for these topics is deferred until a measurable gate or a
recorded failure case exists. Where a gate with tool output already exists, use
the pattern named in the section. Choosing between passing designs is covered by
[tradeoffs](tradeoffs.md); a claim that one is faster needs a measurement, see
[performance](performance.md).

## Workspace and crate boundaries

- `[source]` A workspace is a set of member packages that share one `Cargo.lock`
  and one output directory. Shared metadata (`version`, `edition`,
  `rust-version`, `license` and others) goes in `[workspace.package]` and shared
  dependency requirements in `[workspace.dependencies]`; members opt in with
  `key.workspace = true`. Entries in the `[workspace.dependencies]` table cannot be
  `optional`; the page does not say more about optional inherited dependencies,
  so check the resolved manifest. Features a member adds extend the inherited ones. A manifest with `[workspace]` and no
  `[package]` is a virtual manifest and must set `resolver` explicitly. The Cargo
  book suggests a flat `crates/*` layout.
- `[inferred]` A crate is the unit of compilation, of versioning and of
  publishing. A boundary is worth a crate when the two sides need different
  versions, features, dependencies, `no_std` status or MSRV, or when one side
  must be published without the other. Otherwise a module keeps the same
  separation without a second public contract to maintain.
- `[inferred]` Each crate boundary adds a public API that something else may
  depend on. Prefer an acyclic, one-directional dependency graph and keep the
  types that cross a boundary few and stable.
- `[source]` With a root package, running commands in the root selects only that
  package; with a virtual manifest, all members. `default-members` changes that
  default. A narrower selection is therefore not the same as the whole workspace;
  see [scope-iteration-verification-to-impact](patterns/scope-iteration-verification-to-impact.md).

## Public API surface and semver

- `[source]` The API Guidelines say a type from a dependency that appears in a
  public signature is part of your public API, and that a crate at 1.0.0 or later
  needs those dependencies to be stable too (C-STABLE). Private types that
  implement conversions can also expose a dependency.
- `[source]` C-STRUCT-PRIVATE: struct fields should generally be private, because
  public fields fix the representation. C-NEWTYPE-HIDE: a newtype can hide a
  complex return type so the representation can change. C-SEALED: a trait meant
  to be implemented only in its own crate can be sealed, which keeps later
  additions non-breaking. C-STRUCT-BOUNDS: do not repeat derivable trait bounds
  on the data structure, since adding a bound is breaking.
- `[source]` Cargo's semver reference classifies, among other items: adding a
  public item as minor (a rare glob-import ambiguity is the exception); adding an
  enum variant as major unless the enum is `#[non_exhaustive]`; adding
  `#[non_exhaustive]` to an existing enum, variant or struct without private
  fields as major; adding a non-defaulted trait item as major, and a defaulted
  one as possibly breaking; adding a private field as minor only if the struct
  already has one; removing a feature as major. The page does not mention a
  semver-checking tool.
- `[inferred]` `#[non_exhaustive]` and sealing are cheapest when applied on first
  release, since adding them later is itself a change the page lists as breaking
  (for `#[non_exhaustive]`).
- Claiming that a change is compatible needs tool output, not this table:
  [claim-semver-compatibility-only-from-tool-output](patterns/claim-semver-compatibility-only-from-tool-output.md).
  The table above tells you which changes to expect to be flagged; it is not a
  substitute for the check.

## Feature flags and additive features

- `[source]` Enabling a feature should never disable functionality or introduce a
  semver-incompatible change, and enabling any combination should be safe.
  Mutually exclusive features should be avoided; if unavoidable the book shows a
  `compile_error!` guard, and lists alternatives (separate packages, runtime
  options).
- `[source]` Cargo builds a shared dependency once with the union of the features
  every dependent requests (feature unification). Resolver 2 (version- and edition-dependent: check the manifest's `resolver` or edition) stops unifying across
  three cases (inactive platform targets, build-dependencies and proc-macros
  versus normal dependencies, dev-dependencies for non-test builds) and applies
  `--features` to all selected workspace members; a dependency can then be built
  more than once, which `cargo tree --duplicates` shows.
- `[source]` An `optional = true` dependency creates an implicit feature of the
  same name; naming it as `dep:name` in `[features]` suppresses that implicit
  feature. Cargo's semver page lists adding a feature as minor and removing one as
  major, and removing an optional dependency as possibly breaking, which `dep:`
  avoids exposing. `dep:` and `"package?/feature"` need Rust 1.60 or later
  (version-dependent).
- `[inferred]` Because features are public API and unify across the whole graph,
  a feature that changes behaviour, rather than adding to it, is a compatibility
  risk for every other crate in the graph. Test the feature set the claim is
  about, not only defaults; widening is covered by
  [widen-verification-on-feature-doc-or-abi-change](patterns/widen-verification-on-feature-doc-or-abi-change.md).

## MSRV

- `[source]` `rust-version` is an optional bare-version `[package]` key stating
  the minimum toolchain. Cargo reports a build on an older toolchain as an error
  unless `--ignore-rust-version` is passed; `cargo add` and the resolver can
  consider it (resolver behaviour is configurable and version-dependent; the
  page points to the Config and Resolver chapters). Cargo does not verify that
  the crate actually works on that version; the page leaves that to the
  maintainer's CI. The semver page calls an MSRV change possibly breaking and
  recommends treating it as minor and setting the field; the rust-version page
  recommends choosing and publishing an MSRV policy.
- `[inferred]` Declaring `rust-version` is a statement of intent. Whether it is
  true is a separate fact: [claim-msrv-only-from-a-build-with-that-toolchain](patterns/claim-msrv-only-from-a-build-with-that-toolchain.md).
  Raising it affects every downstream crate; in a workspace with several
  policies the shared dependencies must satisfy the oldest one (per the page).

## no_std and target support

- `[source]` `#![no_std]` applies to the crate root, stops `std` being linked
  automatically and switches the prelude from `std` to `core`. It does not forbid
  linking `std`: `extern crate std` still works in the crate or a dependency.
  That means `no_std` on your crate does not show the whole dependency graph is
  `no_std`.
- `[source]` The Cargo book advises against a `no_std` feature and for a `std`
  feature that adds std support, so the feature stays additive (guarded with
  `#[cfg(feature = "std")]`).
- `[source]` The rustc platform-support page defines Tier 1 as guaranteed to work
  (built and tested), Tier 2 as guaranteed to build (tests not always run) and
  Tier 3 as supported in the code base but not built or tested by the project; a
  `*` marks a target that supports only `no_std`. Tiers can change over time and
  the page carries no date, so read the current page for the target.
- `[inferred]` Tier says what the Rust project builds for a target, not what
  your crate does there. A platform claim about a crate needs a build of the crate
  for that target: [claim-target-support-only-from-a-build-for-that-target](patterns/claim-target-support-only-from-a-build-for-that-target.md).
  A `cargo check` for the target is weaker than a link and run; see the
  completion gate in the skill.

## FFI boundaries

- `[source]` Items in an `extern` block are declared, not defined, in the current
  crate; the ABI string after `extern` sets the calling convention, and the page
  says a bare `extern` is being phased out in favour of writing the ABI.
  `"C-unwind"` and `"system-unwind"` differ from `"C"` and `"system"` only in
  behaviour when the callee unwinds. Calling an unsafe extern function needs an
  `unsafe` context. Functions in an extern block are implicitly unsafe unless
  marked `safe`. Edition-dependent: in the 2024 edition the block itself must be
  written `unsafe extern`; before 2024 it is optional. The `safe` and `unsafe`
  item qualifiers go on items inside such an extern block.
- `[inferred]` An FFI boundary is a compatibility contract the compiler cannot
  check on the other side: layout, ownership, nullability, threading and
  unwinding are conventions you document and test. Keep the unsafe surface small
  and wrap it in a safe API whose preconditions are written down, so the rest of
  the workspace depends on the wrapper and not on raw declarations.
- Whether a panic or foreign exception is handled correctly at the boundary is
  decided by the ABI string and the other side, not by this table:
  [match-ffi-abi-to-expected-unwinding](patterns/match-ffi-abi-to-expected-unwinding.md).
  Soundness claims about the unsafe code are covered by
  [miri-evidence-is-not-soundness](patterns/miri-evidence-is-not-soundness.md).

## Error and trait-object boundaries across crates

- `[source]` C-GOOD-ERR: error types should implement `std::error::Error`, be
  `Send` and `Sync`, and have a meaningful `Display`; never use `()` as an error
  type; for trait objects `Error + Send + Sync + 'static` is usually the most
  useful form. C-SEND-SYNC: types should be `Send` and `Sync` where safe, and a
  regression test (such as an `assert_send` helper) can catch a lost auto trait.
- `[source]` C-OBJECT: a trait with generic methods or `Self` outside the
  receiver is not usable as a trait object; add `where Self: Sized` to exclude a
  method, and decide early whether the trait is a bound or an object. Cargo's
  semver page lists adding an item that makes a trait non-object-safe as major.
- `[inferred]` A concrete error enum in a library lets callers match; an opaque
  boxed error is easier to evolve but gives callers less to act on. Marking a
  public error enum `#[non_exhaustive]` leaves room to add variants. Choosing
  between them is a trade-off to record, not a rule; the language-level
  comparison is in [idiomatic-decisions](idiomatic-decisions.md).
- `[inferred]` Auto traits (`Send`, `Sync`) and object safety are observable
  properties of the public API, so a private field change can alter them. Treat
  them as part of the contract when judging whether a change is compatible.

## Rules for using this guidance in a claim

- A source statement above is a model for forming a prediction. The claim "this
  change is compatible", "this builds for target T", "this supports MSRV X" or
  "this boundary is sound" needs command output at the exact revision, features,
  target and toolchain, per the patterns named in each section.
- Label what you rely on: `[observed]` for command output, `[inferred]` for
  reasoning, `[source]` for a cited page. An opinion is neither observed nor a
  measurement.
- Nothing here assumes a nightly toolchain. If a check needs one, report it as
  nightly-only and keep the stable claim NOT_VERIFIED.

## Not verified in this reference

- No command was run. Page content was read through a fetch tool that
  summarizes pages, so exact wording and rarely used cases were not checked
  against the full text; re-read the cited page before relying on a specific
  rule.
- The pages cover stable behaviour as of the retrieval date. Resolver version,
  edition and `rust-version` behaviour change by release; confirm against the
  project's resolved toolchain and manifest.
- No effectiveness, performance or size claim is made.

## Sources

- https://rust-lang.github.io/api-guidelines/necessities.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/future-proofing.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/interoperability.html (retrieved 2026-12-08)
- https://rust-lang.github.io/api-guidelines/flexibility.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/reference/workspaces.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/reference/features.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/reference/semver.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/cargo/reference/rust-version.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/reference/names/preludes.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/reference/items/external-blocks.html (retrieved 2026-12-08)
- https://doc.rust-lang.org/rustc/platform-support.html (retrieved 2026-12-08)
