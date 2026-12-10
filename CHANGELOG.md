# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Project status: pre-release. No version has been tagged or published. One
real-agent cohort (Arm C, single run) has been made; it was truncated at 37.6 s
with no final reports, was not scored and measured no cost, so every claim that
ARE improves agent work is NOT_RUN or NOT_VERIFIED and unsupported.

### Added

- Publication preparation: `scripts/build_publication_tree.py` (read-only export of a
  commit into a new directory with a manifest), `docs/publication-tree.md` and
  `docs/license-compliance.md`; `SECURITY.md` names GitHub private vulnerability reporting.
  No repository, tag or release was created.
- Result record of the single Arm C cohort
  (`docs/evaluation/arm-c-cohort-result.md`), with the pre-registration record and
  the acceptance report updated; no comparative claim.
- Repository governance: Apache-2.0 license with a NOTICE file, security policy,
  contribution rules, public-hygiene scan and CI workflow.
- Architecture decision records 0001 to 0008: skill taxonomy, canonical source
  and layout, constraint precedence and overlays, decision-pattern format,
  schemas and validator, evaluation evidence and arms, agentic performance
  engineering, and the planned form of the four core capabilities.
- The `rust-engineering` skill with 18 decision patterns, including six for
  multi-agent build coordination (reusing another agent's result, deduplicating
  a build, restoring cached artifacts, keeping queue order, admitting a heavy
  build, choosing target sharing from measurement), checked by
  `scripts/check_skills.py` and `scripts/check_patterns.py`.
- Fourteen JSON schemas (one is shared definitions without fixtures; the
  others each have valid and invalid fixtures) for build and verification receipts, task claims, handoffs,
  checkpoints, invalidation, benchmarks, review findings, evaluation cases
  (v1 and v2), evaluation results (v1 and v2) and workspace cases, checked by a
  standard-library keyword-subset validator (`scripts/check_schemas.py`).
- `evidence_applicability.py`, an optional standard-library utility that decides
  whether another agent's evidence applies to the current state and never
  reports it as applicable without a read verification receipt.
- An evaluation runner (`evaluation/runner/are_eval.py`) that validates cases
  statically and refuses to grade workspace cases.
- A synthetic six-crate evaluation workspace with an oracle and staged receipts,
  workspace cases for eleven of thirteen case families, a coverage matrix, an
  arms runbook, system-metrics documentation and an integrated acceptance report
  whose verdict is NOT_VERIFIED, not release-ready.
- Plugin manifests (`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`
  and a root `plugin.json`) with offline distribution tests and
  `docs/quickstart.md`. Nothing is published; Codex acceptance of the
  marketplace file is UNVERIFIED.

### Changed

- `eval-result` v2 gained the outcome `INVALID` (a cohort the harness checklist excluded; it carries a
  reason and no scores). A reader written before this change must handle it. The runner gained
  `grade-team`, which grades a simulated or real two-agent cohort; no real cohort exists.
- The license is Apache-2.0 only.
- Evaluation result and case schemas gained a second version with team and
  primary-metric support and system metrics; every system metric is currently
  unmeasured.
- ADR 0008 amends ADR 0001 and ADR 0007: the `rust-performance` entrypoint is
  deferred until its split trigger is met.

### Not yet built

- Context discovery utility, `rust-performance` entrypoint and its compiler and
  runtime references, adaptive verification planning and the trade-off
  framework are planned, not shipped.
- The case family for hardware-aware decisions has a static pair over a stated
  memory budget (staged numbers only); no hardware was measured and hardware
  measurement is not covered. The generic
  code bloat family has a counted oracle; its measured cross-check over emitted
  IR is opt-in and has not been run in CI.
