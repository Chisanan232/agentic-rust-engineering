# Idiomatic Rust and type-system decisions

Use this when a change or review turns on a language-level choice: ownership,
lifetimes, enum versus trait object versus generic, error shape, iterator versus
loop, or newtype and builder API shape.

## Honest limits

This is knowledge guidance, not measured. It paraphrases the Rust Book, the Rust
Reference, the standard library documentation and the Rust API guidelines
(retrieved 2026-12-08, stable channel pages). The "when" conditions below are
this reference's own inferences from those sources, and no measurement here shows
that following them improves outcomes. Repository conventions and lint
configuration outrank this reference. Correctness, safety and compatibility
contracts are constraints, never trade-offs. A decision pattern form for these
topics is deferred until a measurable gate or a recorded failure case exists. A
claim that one form is faster needs a measurement; see [performance](performance.md),
and choose between passing forms with [tradeoffs](tradeoffs.md).

## Enum, trait object or generic

An enum fits a set of cases that is closed inside one crate: the compiler checks
that a match covers every variant, and adding a variant is one change that shows
every match to update. A trait object (`dyn Trait`) fits a set that downstream code
or run-time configuration must extend, and it lets one collection hold values of
different types; the cost is dynamic dispatch and the need for the trait to be
object-safe. A generic bound keeps static dispatch and one monomorphized copy per
instantiation, but a single collection cannot hold mixed types, and a generic
bound is also open to downstream implementations unless the trait is sealed. A
sealed trait closes the set while keeping trait-style code. List the current
variants or implementors by search and read whether outside code may extend them
before choosing. Sources: Rust Book ch. 18.2 and the API guidelines flexibility
and future-proofing pages (C-OBJECT, C-SEALED).

## Ownership: clone, owned parameter, shared handle

Name the code reason a second owner is needed: the value is used after a move, is
stored beyond the borrow, or crosses a thread or `'static` boundary. A clone added
only because a borrow-checker error disappeared can hide a design problem, and a
clone removed without that reasoning can break a caller. `Clone` is documented as
explicit and possibly expensive; a Copy type raises no ownership question. Whether
a clone costs anything that matters is a measurement, not an opinion. Sources:
Rust Book ch. 4.2, `std::clone::Clone`, API guideline C-CALLER-CONTROL.

## Lifetimes: elision or explicit

The elision rules are in the Reference; the Book says they encode common patterns
and do not give full inference. Prefer the elided signature when it already states
the relation you intend, and write explicit lifetimes where it cannot (for example
two reference inputs and a reference output). Exception: a struct or enum that
holds a reference must name the lifetime in its definition, because elision does
not apply to type definitions; when the data need not be borrowed, an owned field
or an index avoids the parameter. Changing a public signature's lifetimes can
break callers; see the semver pattern. Sources: Reference "Lifetime elision" and
Rust Book ch. 10.3.

## Error shape: typed, opaque or panic

Use a typed error that names each cause when callers must branch on it, and an
opaque error with context when callers only report it. A public error type should
implement `Display` and `std::error::Error`. The Book allows `unwrap` and `expect`
in examples, prototypes and tests and where code knows more than the compiler;
state the invariant in the `expect` message. A panic is for a broken invariant, not
for expected failure that a caller could handle. Extending a public error type is a
compatibility change. Sources: Rust Book ch. 9.3, API guideline C-GOOD-ERR,
`std::error::Error`.

## Iterator or loop

Iterators are lazy: an adapter chain that is never consumed does nothing, and
closures with side effects may run in a different order or number of times than in
a loop. When rewriting either way, compare laziness, early exit and side-effect
order, and keep a test that reaches the rewritten code. A loop is often clearer
for early return or nested control flow. The Book reports one benchmark where the
two forms were close; that is one case, not a rule. Sources: `std::iter` and Rust
Book ch. 13.4.

## Newtype, builder or constructor

A newtype fits an invariant enforced at construction, same-typed arguments that
can be swapped, or hiding a representation. A builder fits many optional
parameters. Both add public items that users depend on, so for an exported item
get a semver result from a tool (see
[claim-semver-compatibility-only-from-tool-output](patterns/claim-semver-compatibility-only-from-tool-output.md))
and ask before changing a public surface. A plain function with few distinct-typed
parameters is simpler. Sources: API guidelines C-NEWTYPE, C-CUSTOM-TYPE,
C-BUILDER and C-NEWTYPE-HIDE (the last is on the future-proofing page).

## Topics with no guidance here

Visibility, documentation, macros, pattern matching and general style: follow the
repository's lint and format configuration. No rule is added here.

## Small compiled examples

These compiled with rustc 1.99.1 (edition 2021, warnings denied, library crate;
this exact block) on 2026-12-08. They show shapes, not a recommendation.

```rust
// Elision states the contract: the output borrows from the only input.
pub fn first_word(s: &str) -> &str { s.split_whitespace().next().unwrap_or("") }
// Two inputs: elision cannot choose, so the relation is written down.
pub fn longer<'a>(a: &'a str, b: &'a str) -> &'a str { if a.len() >= b.len() { a } else { b } }
// A closed set in one crate: the compiler checks that the match is complete.
pub enum Shape { Circle(f64), Square(f64) }
// An open set: downstream crates may implement the trait.
pub trait Draw { fn draw(&self) -> String; }
// A newtype that enforces an invariant at construction.
pub struct Port(u16);
impl Port { pub fn new(n: u16) -> Result<Port, &'static str> { if n == 0 { Err("port 0") } else { Ok(Port(n)) } } }
impl Port { pub fn get(&self) -> u16 { self.0 } }
```

## Sources

- https://doc.rust-lang.org/book/
- https://doc.rust-lang.org/reference/lifetime-elision.html
- https://doc.rust-lang.org/std/
- https://rust-lang.github.io/api-guidelines/
