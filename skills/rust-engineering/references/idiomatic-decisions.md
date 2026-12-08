# Idiomatic Rust and type-system decisions

Use this when a change or review turns on a language-level choice: how a value is
owned or borrowed, which form varies behavior, how errors are shaped, which loop
form is used, or how a public API is shaped. It routes to six decision patterns.

## Honest limits

This is knowledge guidance, not measured. The sources are the Rust Book, the Rust
Reference, the standard library documentation and the Rust API guidelines. Each
pattern's decision rule is the pattern's own inference from them, and no
measurement here shows that following a rule improves outcomes. What a pattern
verifies is that a decision rests on observed facts and that tests ran and passed
at the changed revision. It never verifies that the choice is the best one.
Repository conventions and lint configuration outrank this reference.

## Decision routes

| Question | Pattern | Evidence the pattern asks for |
|---|---|---|
| Enum, trait object or generic? | [choose-dispatch-form-from-the-variant-set](patterns/choose-dispatch-form-from-the-variant-set.md) | The listed variants or implementors and who may extend them. |
| Add or remove a clone, an owned parameter or an Rc or Arc? | [justify-an-ownership-change-by-a-named-need](patterns/justify-an-ownership-change-by-a-named-need.md) | The line that needs a second owner, not a vanished compiler error. |
| Explicit lifetimes or elision? | [use-explicit-lifetimes-only-when-elision-cannot-state-the-contract](patterns/use-explicit-lifetimes-only-when-elision-cannot-state-the-contract.md) | The elided form checked and the relation of output to input named. |
| Typed error, opaque error or panic? | [choose-the-error-shape-from-the-caller-need](patterns/choose-the-error-shape-from-the-caller-need.md) | What callers do with the failure and a count of unexplained panics. |
| Iterator chain or loop? | [rewrite-between-iterator-and-loop-only-with-equivalence-evidence](patterns/rewrite-between-iterator-and-loop-only-with-equivalence-evidence.md) | Laziness, early exit and side-effect order compared, tests passing. |
| Newtype, builder or new constructor? | [add-a-newtype-or-builder-only-for-a-named-need](patterns/add-a-newtype-or-builder-only-for-a-named-need.md) | The named need and, for a public item, a semver tool result. |

Speed is never a sufficient reason on its own: a claim that a form is faster goes
through [performance](performance.md), and choosing between passing forms through
[tradeoffs](tradeoffs.md).

## Topics with no pattern here

Visibility, documentation, macros, pattern matching and general style have no
checkable evidence gate that repository tooling does not already provide, so no
pattern is added. Follow the repository's lint and format configuration and the
semver and MSRV patterns for public-surface claims; do not invent a rule.

## Small compiled examples

These compiled with rustc 1.99.1 (edition 2021, warnings denied, library crate; this exact block) on
2026-12-08. They show shapes, not a recommendation to use them everywhere.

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

Retrieved 2026-12-08; the Rust documentation pages are the stable channel pages as
served on that date. Each pattern lists its own references.

- https://doc.rust-lang.org/book/
- https://doc.rust-lang.org/reference/
- https://rust-lang.github.io/api-guidelines/
