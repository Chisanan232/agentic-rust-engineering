# Example: telling a daemon from a CLI

> Run the [Common setup](README.md#common-setup) first: it defines `OUT` and the `facts` helper used below.

Fixtures (synthetic): `docs/examples/fixtures/cli-bin` and `docs/examples/fixtures/daemon-bin`.
Both are one-binary crates with no dependencies. The first prints a greeting and exits. The
second binds a TCP listener, writes a pid file, and loops forever. They are checked with
`cargo check` only; neither is run, and the daemon fixture opens no socket in these examples.

    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path docs/examples/fixtures/cli-bin/Cargo.toml > "$OUT/cli.json"
    cargo metadata --format-version 1 --offline --locked --no-deps \
        --manifest-path docs/examples/fixtures/daemon-bin/Cargo.toml > "$OUT/daemon.json"
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir docs/examples/fixtures/cli-bin --metadata "$OUT/cli.json" | facts
    python3 -B -I skills/rust-engineering/scripts/discover_context.py \
        --manifest-dir docs/examples/fixtures/daemon-bin --metadata "$OUT/daemon.json" | facts

Output for each (exit 0), apart from the package name; the `facts` function from the examples
README, extended here to also print `dependency_counts`:

    package.cli-bin-demo.rust_version | null | observed
    package.cli-bin-demo.dependency_counts | {"normal": 0, "dev": 0, "build": 0} | observed
    package.cli-bin-demo.targets | [{"name": "cli-bin-demo", "kind": ["bin"], "crate_types": ["bin"]}] | observed
    package.cli-bin-demo.build_script_present | false | observed

    package.daemon-bin-demo.rust_version | null | observed
    package.daemon-bin-demo.dependency_counts | {"normal": 0, "dev": 0, "build": 0} | observed
    package.daemon-bin-demo.targets | [{"name": "daemon-bin-demo", "kind": ["bin"], "crate_types": ["bin"]}] | observed
    package.daemon-bin-demo.build_script_present | false | observed

How to read it:

- The two outputs are the same apart from the name. The utility reports target kinds,
  dependency counts and configuration keys; it does not read source, and it names no
  dependency, so it cannot tell a service or daemon from a CLI. Per the reference table, a
  `bin` target is `observed`, and "CLI, service or daemon" is `inferred` and unresolved.
- Reading `daemon-bin/src/main.rs` by hand shows an unbounded `loop`, a bound listener and a
  pid file. Those are source observations that support "long-running network process",
  labeled `inferred` for the archetype. They do not say whether it is a request-serving
  service or a background daemon, and they say nothing about load. The fixture's behavior
  was not run.
- `cli-bin/src/main.rs` reads an argument, prints and returns, which supports a short-lived
  command. A short-lived `main` is also what a service looks like before it starts serving, so
  this is again an inference, not a measurement.
- Workload, latency and throughput stay `unknown` for both. A request that depends on them
  (a timeout budget, a shutdown grace period, a benchmark target) gets `BLOCKED` with reason
  code `insufficient_evidence`, naming what would settle it: the user stating the expected
  load and shutdown contract, or the repository documenting it.
- The reference table also lists an async runtime in `resolve` as a service or daemon signal.
  That signal needs a resolved dependency graph, which `--no-deps` metadata does not give, and
  it is not shown here; these fixtures have no dependencies. It is NOT_RUN in this example.

Not shown: a real service with dependencies, signal handling, graceful shutdown, a process
manager, and any measurement of either program.
