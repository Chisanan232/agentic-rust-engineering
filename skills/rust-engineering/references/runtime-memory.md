# Runtime, algorithm and memory decisions

Use this when a change or review turns on how a program spends time or memory at
run time: the choice of algorithm or collection, allocation and type layout,
cloning versus borrowing, input and output buffering, or how work is queued and
bounded in concurrent or async code. It lists the options and what each costs.
It does not say which option is faster for your program.

## Honest limits

This is knowledge guidance, not measured. It paraphrases the pages listed under
Sources, all read on 2026-12-08 on the stable channel. No command was run to
produce a number, and none is quoted as an expectation: the one Performance Book
figure that appears (a type-size threshold) is stated as that book's threshold,
and percentages the book gives are examples from its authors' projects, so none
is repeated here.

Evidence kinds used below:

- `[sourced]` states what a named page says.
- `[inferred]` is this reference's own reading or combination. Nobody measured it.
- Nothing here is `[observed]`. A claim about your code is `[observed]` only when
  a command's output at the exact revision, workload and toolchain supports it.

Correctness, safety, security and compatibility contracts are constraints, never
trade-offs. Repository conventions outrank this reference. A decision pattern
form for these topics is deferred (ADR 0008, ADR 0010): the patterns that gate a
measured performance claim already exist and are linked, not repeated, here:
[profile-before-optimizing](patterns/profile-before-optimizing.md),
[accept-no-optimization-when-within-spread](patterns/accept-no-optimization-when-within-spread.md) and, for profile keys,
[change-build-profile-only-with-measured-delta-and-compat-check](patterns/change-build-profile-only-with-measured-delta-and-compat-check.md).
The measuring workflow is [performance](performance.md); choose between passing
candidates with [tradeoffs](tradeoffs.md). Language-level shape choices
(ownership, dispatch form, iterators) are in
[idiomatic-decisions](idiomatic-decisions.md).

## Algorithm and data structure before micro-optimization

- `[sourced]` The `std::collections` page says to "probably just use `Vec` or
  `HashMap`" and lists, per collection, when to pick it: `Vec` for a sequence
  appended at the end, `VecDeque` for insertion at both ends or a queue,
  `BTreeMap` for sorted keys, range queries or smallest/largest entries,
  `BinaryHeap` for a priority queue, `LinkedList` only when you are certain you
  want a doubly linked list.
- `[sourced]` The same page gives costs in Big-O form: for example `Vec` indexing
  is O(1) and mid-sequence insertion O(n-i); `HashMap` operations are O(1) with an
  expected (`~`) cost; `BTreeMap` operations are O(log n). Where costs tie it says
  `Vec` is generally faster than `VecDeque`, which is generally faster than
  `LinkedList`. It marks hash costs as expected, not guaranteed: a worse case is
  "theoretically possible, though very unlikely".
- `[sourced]` The page says collections never shrink automatically, so removal
  operations are not amortized.
- `[inferred]` A complexity class decides how cost grows with input size, not how
  long a run takes at the sizes you have. A better class can lose on small inputs,
  and an equal class can differ in constants and cache behavior. Use the class to
  rule out an approach that cannot scale to the stated workload, then measure
  between the remaining candidates. State the input size the decision assumes.
- `[inferred]` Fix an algorithmic problem before tuning around it. A change that
  moves a quadratic loop to a linear one is a different kind of change from a
  rewrite of a loop body, and it needs the same measured evidence before it is
  called an improvement.
- `[sourced]` The Performance Book's hashing page says the default hasher is
  SipHash 1-3 (and that the algorithm is not formally specified), that it is high
  quality and slow for short keys, and that alternative hashers are worthwhile
  only if profiling shows hashing is hot and HashDoS is not a concern. It says
  results vary between hashers and that mixing standard and alternative types by
  accident is easy; a Clippy lint can forbid the standard types.
  `[inferred]` Hash-flooding resistance is a security property: giving it up is a
  security decision for the user, not a speed tweak.

## Allocation

- `[sourced]` The Performance Book's heap allocations page says to profile
  allocation (it names DHAT) when `malloc` and `free` appear hot, and that
  reducing the allocation rate or trying an alternative allocator are the
  options. Allocator choice is a build-level decision with its own compatibility
  checks and is not covered here.
- `[sourced]` `Vec` documentation: capacity is space allocated for future
  elements and is separate from length; pushing past capacity reallocates and "can
  be slow"; `with_capacity` is recommended when the size is known. Guaranteed:
  `push` and `insert` never reallocate while capacity suffices, and `capacity()`
  is accurate. Not guaranteed: the growth strategy (only O(1) amortized `push`
  is), and bulk insertion may reallocate even when not necessary. A `Vec` never
  shrinks by itself; `shrink_to_fit` asks it to, and may reallocate.
  Version-dependent: the growth factor may change between releases, so do not
  depend on a specific capacity sequence.
- `[sourced]` The `std::collections` page says to use `with_capacity` when you
  know how many elements will be inserted or have a reasonable upper bound, and to
  use `reserve` to hint at a large influx.
- `[sourced]` Reusing collections (Performance Book): keep a collection outside a
  loop and `clear()` it each iteration to keep its capacity; pass `&mut Vec` into a
  function instead of returning a new one; read lines into a reused `String` with
  `read_line` instead of `lines()` when the body can work on `&str`. Its caveat: a
  reused collection can hide that iterations are independent.
- `[sourced]` `format!` allocates a `String`, so a string literal avoids an
  allocation where one would do. `[sourced]` `clone_from` can reuse the
  destination's existing allocation where `a = b.clone()` cannot.
- `[sourced]` Small-vector types such as `SmallVec` keep a few elements inline.
  The book's caveats: slightly slower than `Vec` for normal operations, and a large
  inline size or a large element type can make the type bigger and slower to copy;
  `ArrayVec` never falls back to the heap and needs a known maximum length.
  These are third-party crates, not std: adding one is a dependency decision.
- `[inferred]` Pre-sizing is cheap to apply and bounded in what it can break, but
  an over-large capacity held for a long time is memory the process keeps. Record
  peak memory as well as time when the change is claimed to help.

## Layout and type size

- `[sourced]` The Performance Book's type sizes page says to shrink only types
  that are hot in profiles, since shrinking cold types rarely helps. It says types
  larger than 128 bytes are copied with `memcpy` rather than inline code, and
  describes boxing the fields of a rare, much larger enum variant, smaller index
  integers (`u32`, `u16`, `u8`), `Box<[T]>` (two words against a `Vec`'s three), and
  size assertions gated by `cfg` because sizes vary by platform.
  `[inferred]` The 128-byte figure is the book's statement about its tested
  compiler; re-check it against the toolchain in use before relying on it.
- `[sourced]` The same page says the compiler reorders fields to minimize size
  unless `#[repr(C)]` is used, so manual field reordering is usually unnecessary.
  `[inferred]` `#[repr(C)]` is a layout contract, often for FFI; do not add or
  drop it to save bytes.
- `[sourced]` Boxing and thin-vector types trade size for an extra allocation or
  indirection, so they help most on rarely used or often-empty paths.
- Observing size: `std::mem::size_of` works on stable. `-Zprint-type-sizes`
  shows full layout including padding but is nightly-only (the page says it needs
  a nightly compiler); a nightly result is about that nightly and never supports a
  stable-toolchain claim. See [compiler-internals](compiler-internals.md), which
  lists the nightly-only items and how to report them.
- `[inferred]` A smaller type shows a gain only through the cost it removes
  (copies, cache lines, allocation size). Name which one, and measure it.

## Cloning versus borrowing

- `[sourced]` `Rc` and `Arc` clone only increments a reference count and does not
  allocate (Performance Book); sharing can reduce memory, but if values are rarely
  shared the wrapper can add allocations that would not otherwise occur.
- `[sourced]` `Cow` holds borrowed or owned data and clones lazily: `to_mut`
  "clones the data if it is not already owned", and conversions from `&str`,
  `String` and slices are stated not to allocate or copy. The Performance Book
  calls it fiddly to get working but often worth the effort. The std page gives no
  complexity bound for the clone itself.
- `[sourced]` Storing references instead of calling `to_owned` can avoid
  allocation but needs lifetime annotations; the book says to do it only when
  profiling justifies it. It says unnecessary hot `clone` calls can be removed.
- `[inferred]` Cloning a small `Copy` value or an `Arc` and cloning a large owned
  structure are different costs under the same word. Count what the `clone`
  duplicates, and how often it runs on the workload, before changing it.
- `[inferred]` Borrowing is a design constraint on lifetimes and API shape. A
  borrow that forces a lifetime parameter through a public type changes the
  compatibility surface; weigh that under [tradeoffs](tradeoffs.md) and
  [idiomatic-decisions](idiomatic-decisions.md), not as a free speed-up.

## Iterators and I/O

- `[sourced]` Iterators (Performance Book): `collect` usually allocates a new
  collection, so avoid it when the result is only iterated again; return
  `impl Iterator` where a `Vec` is not needed; use `extend` instead of collecting
  then appending; a correct `size_hint` lets `collect` and `extend` allocate less;
  `chain` may be slower than a single iterator in hot loops; `chunks_exact` can be
  faster than `chunks`. The page advises checking generated machine code for the
  `copied` technique.
- `[sourced]` I/O (Performance Book): `print!` and `println!` lock stdout on every
  call, so lock once for repeated writes; file I/O is unbuffered by default, so
  many small reads or writes cause many system calls and `BufReader` / `BufWriter`
  reduce them; buffering matters most for repeated small operations. Dropping a
  `BufWriter` flushes but ignores a flush error, so call `flush()` to see the
  error. `[inferred]` For "data saved" claims, a flush error that is dropped means
  the claim is unverified: see
  [check-write-errors-before-claiming-saved](patterns/check-write-errors-before-claiming-saved.md).
- `[sourced]` `String` validates UTF-8 on input; reading raw bytes skips that, at
  the price of byte-oriented handling.

## Concurrency, async and backpressure basics

- `[sourced]` `std::sync::mpsc::sync_channel(bound)` has an internal buffer of the
  given size; when it is full, further sends block until space opens; a bound of 0
  is a rendezvous channel where each send waits for a paired receive; a send
  returns an error if the receiver is gone. `[inferred]` A bounded queue turns
  overload into waiting at the producer, an unbounded queue turns it into memory
  growth. Which is acceptable is a reliability decision with the workload's
  failure mode in view, and the bound itself is a tuning value that needs a
  measurement to justify.
- `[sourced]` `Future` documentation: futures are inert until polled, and a future
  may stand for a value computed by another task that proceeds independently.
  The page does not describe dropping a pending future or cancellation. `[inferred]`
  Cancellation behavior is therefore a property of each future's code, and of the
  runtime's documentation, which this reference does not cover. Check what is left
  half-done when a future is dropped before relying on cancellation.
- `[inferred]` Blocking calls inside async code, lock hold times and queue bounds
  change latency and throughput in ways that depend on the runtime in use. Runtime
  and executor specifics are outside the official sources read here and are not
  advised; treat any such advice as NOT_VERIFIED until measured on the project.
- `[inferred]` Thread-safety claims have their own pattern:
  [separate-data-races-from-race-conditions](patterns/separate-data-races-from-race-conditions.md).
  A speed-up that changes synchronization needs that evidence as well.

## Measure before claiming

- Follow [performance](performance.md): one metric and one workload, profile in an
  optimized build, a baseline with several samples, one change at a time, the
  same sample count after, then compare the ranges. The two linked patterns decide
  whether the profile or the spread supports the claim.
- Pick the metric the claim is about: run time, throughput, latency, peak memory
  or allocation count. A change that lowers one can raise another (a larger
  capacity, a bounded queue, an `Arc`), so record the others too.
- `[sourced]` The Performance Book's profiling page presents profilers such as
  `perf`, samply, flamegraph, Cachegrind, Callgrind and DHAT; which are
  available depends on the operating system. A profiler you did not run is
  NOT_RUN. The page says shipped standard library builds lack debug info, so
  std code stays opaque in a profile. Allocation profilers show allocation sites; they do not show that
  removing one speeds the program up.
- Tests that exercise the changed code run at the changed revision, under
  [verify-empty-test-selection](patterns/verify-empty-test-selection.md). A faster
  result with a failing test is a failed claim.
- No-op is a valid outcome. When the measurement sits within the spread, report
  that no difference was measured and keep the simpler code.
- A result is about its hardware, operating system, toolchain and load. Do not
  carry it to another machine.

## Not verified in this reference

- No timing, size, allocation count or memory figure is stated as an expectation.
- Async runtime behavior, executor tuning, lock implementations and
  work-stealing are not covered: no official page on them was read.
- Whether any choice above helps a given program is NOT_VERIFIED until measured
  on that program.

## Sources

Each page was fetched and read on 2026-12-08 (stable channel pages; the
Performance Book is the publicly hosted current version).

- https://nnethercote.github.io/perf-book/heap-allocations.html
- https://nnethercote.github.io/perf-book/type-sizes.html
- https://nnethercote.github.io/perf-book/io.html
- https://nnethercote.github.io/perf-book/iterators.html
- https://nnethercote.github.io/perf-book/hashing.html
- https://nnethercote.github.io/perf-book/profiling.html
- https://doc.rust-lang.org/std/collections/index.html
- https://doc.rust-lang.org/std/vec/struct.Vec.html (capacity and guarantees sections only; later parts of the page were not read)
- https://doc.rust-lang.org/std/borrow/enum.Cow.html (first part of the page; the remainder was not read)
- https://doc.rust-lang.org/std/sync/mpsc/fn.sync_channel.html
- https://doc.rust-lang.org/std/future/trait.Future.html
