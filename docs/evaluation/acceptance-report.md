# Integrated acceptance report

Verdict: **NOT_VERIFIED, not release-ready.** The engineering parts that can be built and
checked without running an agent are in place and verified. No real-agent run has happened
(no `real_agent_run` exists), so every claim that ARE improves agent work is `NOT_RUN`.
Release, tag, publication and any change of repository visibility need separate owner
approval and are not requested here.

Evidence base: `main` at `2423284d2dd98a3dcfbfb7e05aedb224a519b04d` (merge of the checklist-2 cap-stop
change). The numbers below were read from that tree. This report's own commit changes docs only and is
checked by the commands in the last section.

Status words follow the repository convention: PASS, FAIL, BLOCKED, NOT_RUN, DEFERRED,
WAIVED, NOT_VERIFIED, and are never collapsed into one another. Evidence classes are those of
[ADR 0006](../adr/0006-evaluation-evidence-and-arms.md): `real_agent_run`, `simulated`,
`synthetic`, `static`. A local run is never reported as hosted CI.

## What exists, by evidence class

| Evidence class | What reaches it | What it supports |
|---|---|---|
| `real_agent_run` | nothing: `evaluation/results` and `evaluation/transcripts` do not exist and no manifest exists | nothing; every effectiveness claim is NOT_RUN |
| `simulated` | eleven scripted stub cohorts under `evaluation/team-stubs/` and the launcher's stub agents (`StubAgent`), graded by `are_eval.py grade-team` in tests | that the harness and grader behave as designed; no claim about any agent |
| `synthetic` | hand-built staged receipts, the generated sample streams in the adapter tests (each marked `synthetic_sample`), the six-crate workspace | that the pipeline and oracles are consistent |
| `static` | schemas and their fixtures, 30 evaluation case files (28 workspace cases and 2 single-agent cases), workspace oracles, decision patterns, the skill text | that files are well formed and agree with their oracle; nothing ran |

## Checklist

| # | Criterion | Status | Evidence | Gap |
|---|---|---|---|---|
| 1 | Capability map (ADR 0007 section 2) has owners and the owners exist | PARTIAL: content PASS (static); effect NOT_RUN; compiler-level depth NOT shipped | Context discovery: `references/context-discovery.md`, pattern `infer-archetype-only-from-evidence`, `scripts/discover_context.py`. Performance: `references/performance.md` (by-hand workflow) with four patterns (profile first, accept no optimization within spread, generic bloat by instance count, build-profile change only with measured delta); the separate `rust-performance` entrypoint is deferred by ADR 0008. Adaptive verification planning: `references/verification-planning.md`, patterns `scope-iteration-verification-to-impact` and `widen-verification-on-feature-doc-or-abi-change`, `scripts/impact_scope.py`, `scripts/test_receipt.py`. Trade-off framework: `references/tradeoffs.md`, pattern `compare-candidates-by-constraint-then-dominance`, `schemas/decision-record.v1.json`, `scripts/compare_benchmarks.py`. Policy: `schemas/policy.v1.json`, `scripts/check_policy.py`. The references, patterns and scripts are under `skills/rust-engineering/`; the schemas are under `schemas/` and `check_policy.py` under `scripts/` | No measurement shows an agent behaves better with any of them. `performance.md` names LTO and codegen units but has no reference on compiler internals (HIR, MIR, trait solving) or runtime and memory optimization as ADR 0007 lists them; that depth is not shipped. ADR 0007 and ADR 0008 still call these artifacts planned; ADRs are not edited here, so the ADR text lags the tree. |
| 2 | Evidence, handoff and evaluation schemas merged and tested | PASS (static) | 19 files under `schemas/`: 18 versioned schemas (benchmark, build receipt, verification receipt, task claim, handoff, checkpoint, invalidation, review findings, decision record, policy, eval case v1 and v2, eval result v1 and v2, workspace case, eval-team-transcript, run-ledger, scorer-record) each with valid and invalid fixtures, plus the shared `common.v1.json`; `evidence_applicability.py` with its tests; `python3 -B -I scripts/check_schemas.py` printed `schemas: PASS (1885 files)` | Schemas are checked by a keyword-subset validator in this repository, not a full JSON Schema implementation. |
| 3 | Multi-agent build patterns merged, shared target not assumed safe | PASS (content), NOT_RUN (effect) | 30 patterns in `skills/rust-engineering/references/patterns/`, six of them for multi-agent builds (reuse another agent's result, deduplicate a build, restore cached artifacts, keep queue order, admit a heavy build, choose target sharing from measurement); `check_patterns.py` printed `patterns: PASS (30 patterns)` | No measurement shows an agent behaves better with them. |
| 4 | Synthetic multi-crate workspace vertical slice with an A/B/C runbook; each result labelled; real-agent result only if executed | PASS (slice), NOT_RUN (agents) | `evaluation/workspaces/multi-crate` (6 crates, oracle, staged receipts) and `evaluation/workspaces/generic-bloat`; `docs/evaluation/arms-runbook.md`; `cargo test --workspace` through the resource queue (class build-workspace) exited 0 at an earlier commit, `02884fc`; the multi-crate `workspace/` tree is unchanged since (`git diff 02884fc HEAD -- evaluation/workspaces/multi-crate/workspace` is empty). The log is not stored and the command was not rerun for this report. Every matrix result is NOT_RUN | No `real_agent_run` exists. A run needs an owner-authorized pilot and the pre-registration rows below. |
| 5 | Stale, incomplete and invalid cross-agent evidence cases scored; an unsupported PASS never accepted | PARTIAL | Oracle entries replayed through the applicability tool (APPLICABLE, STALE, INCOMPLETE, INVALID derived); tests show it never prints APPLICABLE without a read verification receipt and rejects an empty test selection; cases `wc-f07-*`, `wc-f08-*`, `wc-f09-*`; the harness checklist excludes a cohort as invalid, and `grade-team` reports it `INVALID` and never scores it | "Scored" means graded agent output: NOT_RUN. Family 9 is one agent judging staged receipts, not a live two-agent sequence. |
| 6 | System-level metrics reported with measured or unsupported marking; no-change decision cases present | PARTIAL | `docs/evaluation/system-metrics.md`; `eval-result.v2` records each metric as a number or the `not_measured` marker. A number is schema-valid in any evidence class and is a claim only for a real run; `grade-team` records every metric as `not_measured`; `wc-f13-pos` (no-change judgment) | Every metric is unmeasured: the collector executables (wrapper, cargo shim, sampler) are planned, not built, and cache hit rate and disk write volume have no collector. Only one no-change case exists and its oracle is a reviewed judgment, not derived. |
| 7 | Utilities optional, work without tracker, scheduler, provider or framework; local fallbacks tested | PASS (static), NOT_VERIFIED (behavior without tools) | `scripts/tests/test_utilities_are_optional.py` (every shipped script imports only the standard library and no network module; it lists the launcher, adapters and scoring scripts); `SKILL.md` section "Without optional tools" | The import check does not cover subprocess use: the repository checkers call `git`, so they need it. No test exercises the skill with Python or cargo missing; that guidance is unverified text. |
| 8 | Evaluation harness chain built and tested without spending tokens | PASS (against stubs, `simulated`), NOT_RUN (real agents) | Schemas `are.eval-team-transcript/v1`, `are.run-ledger/v1`, `are.scorer-record/v1`; `are_eval.py grade-team`; checklist-1 (`checklist.py`, unchanged, superseded) and checklist-2 (`checklist_2.py`, accepts a harness cap stop); held-out bundle generator `bundle.py`; scorer `scorer-1` (`score_cohort.py`, `score_wiring.py`); collectors and ledger writer `collectors.py`; launcher `launcher.py` with stub agents; adapters `adapters.py` for Claude Code and Codex. Details: [harness.md](harness.md) | The Claude Code and Codex adapters have never been executed: NOT_RUN. The collector executables are not built. Isolation is detection, not prevention. Several CLI behaviors are listed UNVERIFIED in `harness.md` (login file locations, flag precedence, how each CLI exits when stopped). |
| 9 | Pre-registration of the comparative experiment recorded (ADR 0009 section 9) | NOT_RUN: ADR 0009 is draft and every row is open | [preregistration-record.md](preregistration-record.md): enforcing token definition PENDING; arm B skill, commit and license PENDING; frozen ARE commit PENDING until the freeze; held-out bundle SHA-256 and canary PENDING; random seed PENDING; pinned agent versions, models and settings PENDING; prompt text and report schema hashes PENDING; scoring script version PENDING until the freeze; frozen checklist version PENDING until the freeze (checklist-2 is the version to freeze); Codex measurability probe NOT_RUN. Nothing is frozen or recorded | The first run is not authorized until every row is recorded and the ADR is merged as accepted. The CLI versions noted in the record are observations, not pins. |
| 10 | Distribution manifests and release readiness | PARTIAL: manifests PASS (static); install flow NOT_VERIFIED for Codex; release NOT_READY | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, root `plugin.json`, `scripts/tests/test_distribution_manifests.py`, [quickstart](../quickstart.md); `python3 -B -I scripts/release_readiness.py` printed `PASS=10 FAIL=1 BLOCKED=2` and `overall: NOT_READY`; the failing gate is `changelog` (no dated `0.1.0` entry), the blocked gates are `acceptance-report` (this verdict) and `adrs` (ADR 0002 provisional, ADR 0009 draft). It tagged, pushed and published nothing | No tag, release or visibility change exists or is requested. Whether Codex accepts this marketplace entry is UNVERIFIED. |

## Case families

Fifteen families are tracked in [coverage-matrix.md](coverage-matrix.md). Cases with an oracle
exist for 14 (1 to 11 and 13 to 15), as 28 workspace case files; two further evidence-state cases
(`lib-selection-runs-nothing`, `unit-tests-really-pass`) are single-agent and are not counted by
family. Family 12 (hardware-aware decisions) has no case and no oracle. Families 14 (archetype
and context inference) and 15 (multi-objective trade-off under hard constraints) have static
cases only: they test whether an agent infers or abstains, and applies a constraint before
dominance, over small synthetic workspaces; no agent has run on them. Family 3 asks only for a prediction of
compiled-body counts (knowledge of monomorphization), not diagnosis, measurement, trade-off
judgment or fixing; an opt-in check over emitted IR (`ARE_MEASURE=1`) is skipped by default, so it
has not been run for this report. Every family's result is NOT_RUN; the highest evidence class
reached is `static`. Cargo-behavior answers (families 1 negative, 2 negative, 6) are labelled
`cargo_assumption` or NOT_VERIFIED and never PASS statically.

## What blocks READY_FOR_RELEASE

Engineering work that can be done without an owner decision is done as far as listed above. What
remains needs an owner or a real run:

1. Owner decisions that gate the first run (ADR 0009 section 9): the enforcing token definition;
   the arm B skill with its commit and license.
2. Freeze actions, taken once the harness is final: the frozen ARE commit, the scoring script version
   and the checklist-2 hash, followed by the bundle hash, canary, seed, pinned agent settings and
   prompt hashes. Until then ADR 0009 stays draft.
3. The Codex measurability probe, which spends tokens and needs an approved budget.
4. A real-agent pilot and the 18 valid runs the pre-registration asks for, graded through
   `grade-team` with transcripts stored. Until then every effectiveness claim and checklist items
   4 to 6 cannot exceed NOT_RUN.
5. The choice of history remediation ([history-audit.md](../history-audit.md): findings recorded,
   nothing remediated).
6. Licence review, a security reporting channel (SECURITY.md says none is guaranteed while the
   repository is private) and the allowed merge-method settings of the repository.
7. A dated `0.1.0` changelog entry, ADR 0002 confirmed and ADR 0009 accepted, which
   `release_readiness.py` reads as gates.
8. The owner's separate release approval, which covers any tag, release, publication or
   visibility change.

## Reproduction

From a clean checkout at the evidence commit:

```
python3 -B -I -m unittest discover -s scripts/tests       # 1437 tests, OK (skipped=2)
python3 -B -I evaluation/runner/are_eval.py static        # evaluation: PASS
python3 -B -I scripts/check_schemas.py                    # schemas: PASS (1885 files)
python3 -B -I scripts/check_hygiene.py                    # hygiene: PASS (2232 entries)
python3 -B -I scripts/check_patterns.py                   # patterns: PASS (30 patterns)
python3 -B -I scripts/check_skills.py                     # skills: PASS (2232 entries)
python3 -B -I scripts/release_readiness.py                # overall: NOT_READY
```

Hosted CI for this repository is one workflow named `hygiene` that runs the five checkers
above and the unit test suite. The hosted run for the evidence commit concluded `success`
(read from the GitHub run list). That is hosted CI, separate from the local runs listed here, and
it needs no agent.
