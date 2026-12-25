# Example: overflow behavior depends on the profile that ran

Pattern: `check-overflow-in-the-claimed-profile` (constraint class invariant). A passing
test run verifies overflow behavior only for the profile it ran under, so a claim about
another profile needs its own run. This example is synthetic and shows the effect with two
real runs; it does not show how an agent behaves.

Setup (a throwaway crate, edition 2021, no dependencies, no `[profile]` table, so Cargo's
defaults apply):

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
    test sum_wraps_to_44 ... FAILED
    panicked at src/lib.rs:3:5: attempt to add with overflow
    test result: FAILED. 0 passed; 1 failed          (exit 101)

    cargo test --offline --release
    test sum_wraps_to_44 ... ok
    test result: ok. 1 passed; 0 failed              (exit 0)

How to read it:

- The same source and the same test give opposite results. Cargo's documented defaults are
  `overflow-checks` on for the dev profile and off for release; the two runs match that, but
  the setting is a property of the resolved profile, not of its name. A manifest, a
  configuration file, an environment variable or `RUSTFLAGS` can change it.
- A release-profile PASS here is not evidence that the code is safe under the dev profile,
  and the reverse. A claim such as "overflow is handled" may be reported for the profile that
  ran, with the other profile left NOT_VERIFIED.
- By the pattern, PASS needs three observed facts: the run passed, both settings were read
  from the resolved build, and the two settings are equal. Here the run that passed (release)
  and a dev-profile claim differ, so `profiles_match` is 0 and the verdict is NOT_VERIFIED.
- Making the claim true by editing `overflow-checks` changes shipped behavior and cost; the
  pattern says that is BLOCKED and needs the user, never a tweak made to improve a result.

Not shown: reading the resolved setting with a tool (this example did not run one, so
`settings_known` was not observed here), per-package or build-override entries, and any
measurement of the cost of enabling checks in release.
