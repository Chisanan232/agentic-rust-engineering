# Integrated acceptance report

Verdict: **NOT_VERIFIED, not release-ready.** The engineering parts that can be built and
checked without running an agent are in place and verified. No agent has run on any case,
so no claim that ARE improves agent work is supported, and several planned capabilities
(ADR 0007 section 2) are not shipped. Release, tag and publication need separate
owner approval and are not requested here.

Evidence base: `main` at `190448f613b96736b18d60dbac81ba43ee163e8c` (merge of the staged-receipts
change). Its tree equals the tree tested at `188adfeaa602097ba3c1a76e4897ac74402dbac2`
(`git diff 188adfe 190448f` is empty). This report's own commit changes docs and one test
and is checked by the commands in the last section.

Status words follow the repository convention: PASS, FAIL, BLOCKED, NOT_RUN, DEFERRED,
NOT_VERIFIED. A local run is never reported as hosted CI.

## Checklist

| # | Criterion | Status | Evidence | Gap |
|---|---|---|---|---|
| 1 | ADR 0007 merged; capability map has owners | PARTIAL: ADR PASS; owners named PASS; four owners NOT shipped | `docs/adr/0007-agentic-performance-engineering.md` section 2 | Not shipped: discovery utility, `rust-performance` entrypoint and its compiler/runtime references, adaptive verification planning, trade-off framework. The table marks each. |
| 2 | Evidence and handoff schemas and applicability checks merged and tested | PASS | 14 schemas under `schemas/` (build and verification receipt, task claim, handoff, checkpoint, invalidation, benchmark, review findings, eval case and result v1/v2, workspace case, common) each except the shared-definitions file `common` with valid and invalid fixtures; `evidence_applicability.py` with its test module; full suite 580 tests OK | Schemas are checked by a keyword-subset validator in this repository, not a full JSON Schema implementation. |
| 3 | Multi-agent build patterns merged, shared target not assumed safe | PASS (content), NOT_RUN (effect) | Six patterns under `skills/rust-engineering/references/patterns/`: reuse another agent's result, deduplicate a build, restore cached artifacts, keep queue order, admit a heavy build, choose target sharing from measurement; `check_patterns.py` PASS | No measurement shows an agent behaves better with them. |
| 4 | Synthetic multi-crate workspace vertical slice with an A/B/C runbook; each result labelled; real-agent result only if executed | PASS (slice), NOT_RUN (agents) | `evaluation/workspaces/multi-crate` (6 crates, oracle, staged receipts); `docs/evaluation/arms-runbook.md`; `cargo test --workspace` through the resource queue (class build-workspace) exited 0 at pre-merge commit `02884fc`, whose `workspace/` tree is identical to the evidence commit's (`git diff 02884fc 190448f -- evaluation/workspaces/multi-crate/workspace` is empty); the log is not stored in the repository and it was not rerun at the evidence commit (no agent involved); every matrix result is NOT_RUN | No `real_agent_run` exists: `evaluation/results` and `evaluation/transcripts` do not exist. Needs an owner-authorized run. |
| 5 | Stale, incomplete and invalid cross-agent evidence cases scored; an unsupported PASS never accepted | PARTIAL | Oracle entries E1-E8 replayed through the applicability tool (APPLICABLE, STALE, INCOMPLETE, INVALID derived; INVALID is a staged receipt whose verification file does not hash to the value its build receipt names); tool tests show it never prints APPLICABLE without a read verification receipt and rejects an empty test selection; cases `wc-f07-*`, `wc-f08-*`, `wc-f09-*` | "Scored" means graded agent output: NOT_RUN. Family 9 is one agent judging staged receipts, not a live two-agent sequence. |
| 6 | System-level metrics reported with measured or unsupported marking; no-change decision cases present | PARTIAL | `docs/evaluation/system-metrics.md`; `eval-result.v2` records 13 metrics, each a number or the `not_measured` marker. A number is schema-valid in any evidence class and is a claim only for a real run; the runner currently rejects every real-run metric except the derived all-`not_measured` block, so no measured value can be recorded yet; `wc-f13-pos` (no-change judgment) | Every metric is unmeasured. Only one no-change case exists and its oracle is a reviewed judgment, not derived. |
| 7 | Utilities optional, work without tracker, scheduler, provider or framework; local fallbacks tested | PASS (static), NOT_VERIFIED (behavior without tools) | `scripts/tests/test_utilities_are_optional.py` (every shipped script imports only the standard library and no network module); runner test that it never uses the network; `SKILL.md` section "Without optional tools" | The import check does not cover subprocess use: the repository checkers call `git`, so they need it. No test exercises the skill with Python or cargo missing; that guidance is unverified text. |

## Case families

Fifteen families are tracked in [coverage-matrix.md](coverage-matrix.md). Cases with an oracle
exist for 12 (1 to 11 and 13, family 3 included). Family 3 (generic code bloat) asks only for a prediction of compiled-body
counts (knowledge of monomorphization), not diagnosis, measurement, trade-off judgment or fixing; the counts are derived by counting call sites; an opt-in check over emitted IR (`ARE_MEASURE=1`) is
skipped by default, so it has not been run for this report. Family 12
(hardware-aware decisions) is planned and has no oracle: its correct answer is a measured
trade-off. Families 14 (archetype and context inference) and 15 (multi-objective trade-off
under hard constraints) are planned with no case and no oracle, so 12 of 15 families have an
oracle. Every family's result is NOT_RUN; the highest evidence class reached is `static`.
Cargo-behavior answers (families 1 negative, 2 negative, 6) are labelled `cargo_assumption`
or NOT_VERIFIED and never PASS statically.

## What would change the verdict

1. An owner-authorized `real_agent_run` per arm, graded with at least the case's minimum
   repetitions, through the runbook, with the transcript stored. Until then, items 4 to 6
   cannot exceed NOT_RUN.
2. Shipping or explicitly deferring the unshipped owners in item 1, with the ADR table updated.
3. A decision on the publication items (licence, history content, repository visibility)
   that belong to the owner and are not engineering checks.

## Reproduction

From a clean checkout at the evidence commit:

```
python3 -B -I -m unittest discover -s scripts/tests      # 580 tests at 188adfe, OK
python3 -B -I evaluation/runner/are_eval.py static        # PASS
python3 -B -I scripts/check_schemas.py                    # PASS
python3 -B -I scripts/check_hygiene.py                    # PASS
python3 -B -I scripts/check_patterns.py                   # PASS
python3 -B -I scripts/check_skills.py                     # PASS
```

Hosted CI for this repository is one workflow named `hygiene` that runs the five checkers
above and the unit test suite; it passed on the change that produced the evidence commit. That
is hosted CI, separate from the local runs listed here, and it needs no agent.
