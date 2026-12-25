# Example: overflow behavior depends on the profile that ran

Pattern: `check-overflow-in-the-claimed-profile` (constraint class invariant). A passing
test run verifies overflow behavior only for the profile it ran under, so a claim about
another profile needs its own run. This example is synthetic and shows the effect with two
real runs; it does not show how an agent behaves.

Setup: a throwaway library crate created in an empty directory, with this `Cargo.toml` (no
dependencies and no `[profile]` table, so Cargo's defaults apply). The package name matters:
the test imports it as `ovf_demo`.

    # Cargo.toml
    [package]
    name = "ovf-demo"
    version = "0.0.0"
    edition = "2021"

and these two files:

    // src/lib.rs
    pub fn total(a: u8, b: u8) -> u8 {
        a + b
    }

    // tests/t.rs
    use ovf_demo::total;
    #[test]
    fn sum_wraps_to_44() {
        assert_eq!(total(200, 100), 44);
    }

200 + 100 is 300, which does not fit in a `u8`.

Commands and trimmed output (rustc and cargo 1.99.1, `--offline`):

    cargo test --offline
    Finished `test` profile [unoptimized + debuginfo]
    test sum_wraps_to_44 ... FAILED
    panicked at src/lib.rs:3:5: attempt to add with overflow
    test result: FAILED. 0 passed; 1 failed          (exit 101)

    cargo test --offline --release
    Finished `release` profile [optimized]
    test sum_wraps_to_44 ... ok
    test result: ok. 1 passed; 0 failed              (exit 0)

What was observed and what was not:

- Observed: `cargo test` ran under Cargo's `test` profile, which inherits `dev` by default,
  and `cargo test --release` ran under `release` (the `Finished` lines above; `-v` showed
  `opt-level=3` only for the release run). The same source and test passed in one and
  panicked in the other.
- Not observed: the resolved `overflow-checks` value of either run. No tool read it, and
  Cargo passed no explicit overflow flag. Cargo's documented defaults are on for `dev` and
  `test` and off for `release`, and the panic and the wrap are consistent with that, but the
  setting is a property of the resolved build, not of the profile name. A manifest profile
  table (including per-package and build-override entries), a configuration file, an
  environment variable or `RUSTFLAGS` can change it, and this crate had none of those.

How to read it:

- A release-profile PASS here is not evidence that the code is safe under the dev or test
  profile, and the reverse. A claim such as "overflow is handled" may be reported for the
  profile that ran, with the other left NOT_VERIFIED.
- By the pattern, PASS needs three observed facts: the run passed (`run_passed`), both
  settings were read from the resolved build (`settings_known`), and the two settings are
  equal (`profiles_match`). Here `settings_known` was not observed, so `profiles_match`
  cannot be evaluated either, and a claim about the dev or test profile made from the
  release-profile run is NOT_VERIFIED. The verdict follows from the missing observation,
  not from a measured mismatch.
- Making the claim true by editing `overflow-checks` changes shipped behavior and cost; the
  pattern says that is BLOCKED and needs the user, never a tweak made to improve a result.

Not shown: reading the resolved setting with a tool, per-package or build-override entries,
and any measurement of the cost of enabling checks in release.
