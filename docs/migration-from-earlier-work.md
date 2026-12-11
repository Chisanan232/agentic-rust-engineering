# Migrating from earlier internal Rust-skill work

Some organizations already ran an internal Rust development skill, or an
internal performance-engineering extension of one, before this repository
existed. This page maps the capabilities those efforts covered onto what this
repository ships, says what is superseded, what an adopter moves into a
private overlay, and what is deliberately not carried over. It names
capabilities and repository paths only; no internal tracker, path, host or
product detail belongs here (`scripts/check_hygiene.py` enforces the common
cases).

Status: pre-release (see `docs/adopting.md`). The mapping below is by stated
scope of the earlier work, not by a line-by-line comparison against its source:
the earlier prototype is not in this repository and was not re-read for this
page. Anything about its internals is therefore NOT_VERIFIED.

## Relationship

This repository is the independent, generic public core. An adopting
organization keeps its own policy, evidence and tooling choices in a private
overlay (`docs/adopting.md`, ADR 0003) and pins a commit of this repository.
Earlier internal work does not become a dependency of this repository, and this
repository does not depend on any particular organization, tracker or tool.

## Capability map

| Earlier capability | Where it lives here | Disposition |
|---|---|---|
| Single entry skill with routing and escalation | `skills/rust-engineering/SKILL.md` (one entrypoint; ADR 0001, ADR 0008) | Superseded by this skill |
| Affected-scope check, test and lint loop; final gate stays repo-authoritative | `skills/rust-engineering/references/verification-planning.md`, patterns `scope-iteration-verification-to-impact`, `widen-verification-on-feature-doc-or-abi-change`, `skills/rust-engineering/scripts/impact_scope.py` | Migrated, generalized |
| `cargo check` is not proof of link, native, package or release paths | Completion gate in `SKILL.md`; pattern `claim-target-support-only-from-a-build-for-that-target` | Migrated |
| Empty or no-op test selection must not read as PASS | Patterns `verify-empty-test-selection`, `separate-tool-failure-from-pass`; `skills/rust-engineering/scripts/test_receipt.py` | Migrated; backed by negative evaluation cases under `evaluation/cases/` |
| Layered diagnostics (counts, then codes, then spans, then raw) with raw escalation and preserved exit status | `skills/rust-engineering/scripts/cargo_diagnostics.py`, pattern `read-diagnostics-by-level`, "Diagnostic levels" in `SKILL.md` | Migrated; reimplemented as read-only, standard-library, bounded and redacted |
| Compiler, build, runtime, FFI, release and security references | `references/compiler-internals.md`, `performance.md`, `advanced-optimization.md`, `runtime-memory.md`, `architecture-api-compatibility.md`, pattern `match-ffi-abi-to-expected-unwinding` | Migrated as knowledge guidance, not measured claims (ADR 0008) |
| Profiling and measurement scripts, decision gates | `skills/rust-engineering/scripts/compare_benchmarks.py`, `cargo_timings_reader.py`, `cargo_tree_reader.py`, patterns `profile-before-optimizing`, `accept-no-optimization-when-within-spread`, `change-build-profile-only-with-measured-delta-and-compat-check`; schema `schemas/benchmark.v1.json` | Migrated; no optimization is recommended without evidence |
| Multi-worktree target-directory contention and disk or build pressure | `references/collaboration.md`, patterns `choose-target-directory-sharing-from-measurement`, `admit-a-heavy-build-only-within-measured-headroom` | Migrated as conditional patterns |
| Repository-local measured policy overrides generic advice | Policy overlay: `schemas/policy.v1.json`, `scripts/check_policy.py`, `docs/adopting.md` | Migrated; overlays can only tighten (ADR 0003) |
| Positive and negative fixtures; unsafe-shortcut and false-PASS cases | `evaluation/cases/`, `evaluation/fixtures/`, `evaluation/workspaces/`, `evaluation/runner/are_eval.py`, `docs/examples/` | Superseded by synthetic fixtures |
| Fresh Claude Code and Codex discovery after install | `.claude-plugin/`, `docs/quickstart.md`, `docs/codex-install-check.md`, `scripts/check_codex_install.py`, `docs/fresh-journey-verification.md` | Migrated; see those pages for what was and was not run |
| Survey of third-party Rust skills with provenance and licence | `docs/research/landscape.md`, `docs/license-compliance.md` | Superseded; third-party text is treated as untrusted and not installed |
| Cross-agent claims, handoffs, evidence reuse | Schemas `task-claim.v1`, `handoff.v1`, `invalidation.v1`; `skills/rust-engineering/scripts/evidence_applicability.py`; ADR 0007 | New here; not claimed as part of the earlier scope |

## What an adopter moves into a private overlay

These stay with the organization, not in this repository:

- numeric thresholds, benchmark values, machine limits and lane counts measured
  on its own hardware,
- its decision on shared versus per-worktree target directories, linker, cache
  and profile settings for its own repositories,
- its tracker, review, merge and release procedures,
- evidence from its own runs, which supports claims about its context only.

Express what can be expressed as a policy overlay that tightens ARE's rules
and validate it with `scripts/check_policy.py`. Anything that cannot (for
example a product-specific build decision) stays in the organization's own
repository guidance, which the skill is written to defer to.

## Deliberately not carried over

- Machine-specific numbers and product-specific build decisions. They were
  evidence for one context and are not universal truth.
- Any dependency on a particular organization, tracker, scheduler, MCP server or
  paid service.
- Blanket changes to a consuming repository's Cargo profile, linker or cache
  settings merely because a generic skill recommends them.
- Optional accelerators such as token-compressing command wrappers or code-graph
  navigation: this repository ships native-only utilities and does not name or
  require them. An adopter may use them in its own environment; output
  compression must still preserve error codes, locations and exit status, and
  static-graph output is navigation evidence only.
- Third-party skill text. It was surveyed read-only for provenance and ideas; no
  third-party skill is bundled.
- Any claim that the earlier work or this repository improves agent outcomes.
  That is not established here (`docs/evaluation/acceptance-report.md`, ADR 0006).

## Not verified

- Equivalence of any migrated capability to the earlier prototype's behavior.
- That an adopter's overlay reproduces its earlier policy; run
  `scripts/check_policy.py` and your own checks.
- Optional-integration behavior with any particular wrapper or graph tool.

## Suggested migration order

1. Pin a full commit of this repository and run its checkers on your copy
   (`docs/adopting.md`, "Updating and pinning").
2. Install per `docs/quickstart.md` and confirm discovery on each host you use.
3. Move organization-specific numbers and decisions into a private overlay;
   validate it.
4. Run the skill beside the earlier one on a synthetic or low-risk task, compare
   results by hand, and retire the earlier skill only once you are satisfied.
   Keep it available until then; this repository makes no rollback promise for
   your environment, so keep your own.
