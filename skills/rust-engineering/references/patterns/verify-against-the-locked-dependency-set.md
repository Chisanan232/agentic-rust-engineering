---
id: verify-against-the-locked-dependency-set
version: "1"
constraint: invariant
applies-to: dependency-set
---
## Principle
A result counts for a dependency set only when the run was held to the committed Cargo.lock with --locked or --frozen.
## Rationale
The Cargo book says Cargo.lock contains exact information about the dependencies and that, when in doubt, it should be checked into version control. A bare requirement such as 1.2.3 is a caret requirement that allows semver-compatible updates. Without a lock, Cargo takes the latest matching versions on the first build, and `cargo update` moves locked dependencies to the latest versions. The page for `cargo build` says --locked asserts that the exact same dependencies and versions are used as when the lock file was generated and exits with an error when the lock is missing or Cargo would change it, that --frozen means --locked plus --offline, and that --offline alone may resolve differently from online mode. This pattern makes no claim about vulnerabilities, audit tools or registry trust.
## Applies when
- A claim says a build, test or check holds for specific dependency versions, or that a build is reproducible or deterministic.
## Preconditions
- The verifying command line, its exit status and whether it changed Cargo.lock are available.
- For a test claim, separate-tool-failure-from-pass must give PASS; the run_passed field carries that check here.
## Exceptions
- WHEN the project deliberately does not commit Cargo.lock THEN NOT_APPLICABLE: the claim cannot name exact versions; report the versions resolved at run time instead.
- WHEN the claim involves no dependency versions THEN NOT_APPLICABLE: nothing depends on the lock.
## Alternatives
- Rerun the same command with --locked, and with --frozen where the network must not be used.
- Narrow the claim to the versions the unlocked run resolved, and list them.
## Trade-offs
- A lock error stops the check until the lock is regenerated on purpose, which changes the dependency set and needs its own review.
## Required evidence
- [observed] 1 when Cargo.lock is tracked by version control in the verified revision, else 0 {fields: lock_tracked}
- [observed] 1 when the verifying command ran with --locked or --frozen, 0 for --offline alone or neither {fields: locked_flag}
- [observed] 1 when Cargo exited because the lock file was missing or would have to change, else 0 {fields: lock_error}
- [observed] 1 when the run passed under separate-tool-failure-from-pass, else 0 {fields: run_passed}
## Verification
- tool or parser error -> ERROR
- locked_flag = 1 and lock_error = 1 -> FAIL
- lock_tracked = 1 and locked_flag = 1 and lock_error = 0 and run_passed = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- Report the command flags, whether the lock changed and the resolved versions; ask before regenerating the lock to make a check pass.
## References
- https://doc.rust-lang.org/cargo/guide/cargo-toml-vs-cargo-lock.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/cargo/commands/cargo-build.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/cargo/commands/cargo-update.html (retrieved 2026-11-27)
- https://doc.rust-lang.org/cargo/reference/specifying-dependencies.html (retrieved 2026-11-27)
