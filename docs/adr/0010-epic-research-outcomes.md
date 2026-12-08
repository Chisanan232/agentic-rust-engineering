# ADR 0010: Research outcomes for candidate verification and best-practice patterns

Status: accepted.

Narrows ADR 0007 (what a pattern is written for) and applies ADR 0008 section 1: a pattern exists only where a checkable evidence gate exists, and a topic that duplicates generic best-practice skills is rejected.

## Context

The research phase produced candidate patterns for verification claims and general Rust practice. Most general practice (style, idioms, error-handling conventions, API design rules) is already covered by public skills recorded in `docs/research/landscape.md`: `rust-strict`, BeautifulRust, the apollographql handbook skill and the leonardomso catalogue. Repeating that content adds size to the entry route and no evidence gate.

## Decision

Each candidate is ADOPT, REJECT or NOT_APPLICABLE for this repository.

### Adopted: five verification patterns

Each turns a claim that agents commonly make from weak evidence into a state that needs observed output, with a PASS line that is deliberately narrow.

| Pattern | Gate the pattern adds | Why adopted |
|---|---|---|
| `claim-semver-compatibility-only-from-tool-output` | A comparison tool must have run on the named baseline and candidate; a clean report never means full compatibility. | The Cargo book gives guidelines only, and the tool's own FAQ says it does not catch every violation. |
| `claim-msrv-only-from-a-build-with-that-toolchain` | Build and tests on the named toolchain, on the locked set, with the claimed features. | The Cargo book calls rust-version a declaration that must be verified. |
| `claim-target-support-only-from-a-build-for-that-target` | A check or build with an explicit target and the claimed features. | The default target is the host; a host build does not exercise another target. |
| `scope-advisory-scan-to-the-locked-set` | The scanned lockfile must be the claimed one and the database date recorded; a clean scan is not proof of safety. | Scanners read Cargo.lock against a database that changes over time. |
| `fuzzing-without-a-crash-is-not-correctness-evidence` | PASS only for no crash within a recorded budget and corpus. | The fuzzer reports crashes and sanitizer failures; absence of one is not a correctness result. |

Sources are cited with retrieval dates in each pattern. Statements marked as inference in a pattern are the author's reasoning, not source text.

### Rejected or not applicable

| Candidate group | Outcome | Reason |
|---|---|---|
| General style, idiom, naming and error-handling conventions | REJECT | Duplicates existing public conventional skills and has no evidence gate. |
| Large rule catalogues in the style of the leonardomso skill | REJECT | A static catalogue is the pattern this repository is measured against, not one to rebuild; it also grows the entry route. |
| Clippy, rustfmt and lint-level rules that a repository already configures | REJECT | The repository's own configuration is the authority (ADR 0003); a pattern would only restate it. |
| Crate-boundary and module-layout advice | REJECT | A design preference with no observable gate; cannot produce a verification state. |
| Dispatch cost and generic code-size topics | NOT_APPLICABLE | Owned by the performance pattern set, where the gate is a measurement. |
| Build-time and linker topics | NOT_APPLICABLE | Owned by the performance pattern set. |
| Additional claim types beyond the five (for example documentation or licence claims) | DEFER | No evidence yet that agents misreport them; add a pattern only when a recorded case shows it. |

## Consequences

- The entry file gains five route rows and no new section.
- Each adopted pattern carries scenarios that a mutation of its PASS line fails.
- A rejected group can be reopened by a recorded case that shows a checkable gate.

## Alternatives considered

- Adopting the rejected groups as plain reference paragraphs: rejected; they would duplicate public skills and enlarge what the agent loads.
- One combined claims pattern: rejected; the evidence fields differ and a combined list could not be validated field by field.

## What would falsify this

- Evaluation cases show agents making one of the rejected claim types with weak evidence at a rate comparable to the adopted five.
- An adopted pattern scores within run-to-run variance of plain prose on the same cases (the ADR 0004 ablation).

## Amendment: language decision patterns (M1)

The M1 scope was authorized after the research phase and asks for patterns on language-level choices (dispatch form, ownership change, lifetimes, error shape, iterator or loop, API shape). This amendment reopens, for exactly those six topics, the group "general style, idiom, naming and error-handling conventions" rejected above, so it narrows the rejection. The basis is that each pattern's PASS line needs observed facts (a listed variant set, a named ownership need, a count of unexplained panics, a semver tool result) plus tests that ran and passed at the changed revision; no recorded case of agents failing on these topics supports it, and that is an open gap. The decision rules are knowledge guidance cited from official Rust sources and are not measured. The ADR 0004 ablation applies unchanged, and a pattern that scores within run-to-run variance of plain prose on the same cases is to be removed. Visibility, documentation, macros and pattern matching stay rejected.
