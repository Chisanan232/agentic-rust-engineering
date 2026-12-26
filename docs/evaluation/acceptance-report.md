# Integrated acceptance report

Verdict: **NOT_VERIFIED, not release-ready.** The engineering parts that can be built and
checked without running an agent are in place and verified. Three launches of the real-run gate
have happened, and they are different things: (1) the first Arm C cohort ran two agents and was
truncated at 37.6 s with no final reports ([arm-c-cohort-result.md](arm-c-cohort-result.md)), a
`real_agent_run` observation that is unscored; (2) a follow-up launch was aborted by the gate before
any agent turn; (3) the corrected follow-up launch started two agents that both received an API 401
and exited with zero usage (`harness_invalid`). Only (1) is an observation of agent work, and it
supports no effectiveness claim, so every claim that ARE improves agent work stays `NOT_RUN`
or `NOT_VERIFIED`. A single Arm C result does not establish comparative superiority.
Release, tag, publication and any change of repository visibility need separate owner
approval and are not requested here.

Evidence base: `main` at `a585f8532b42061c989e84096d806bc451757560` (2026-12-25, merge of the
build timing record). The commands in the last section were run at that commit in a fresh
clone. Descriptive counts in the checklist table (patterns, schemas, case files, families) were
last read at earlier commits; the checkers named in the last section still report the same
pattern (30) and schema (1885 files) counts at the new head, and the other counts were not
re-read and are NOT_VERIFIED at it. What main gained after the earlier
evidence commit is code, tests and documents, not measurements of any agent; see "Changes since the
previous evidence commit". The only agent observation is still the truncated cohort above; the two follow-up launches produced no agent work.

Status words follow the repository convention: PASS, FAIL, BLOCKED, NOT_RUN, DEFERRED,
WAIVED, NOT_VERIFIED, and are never collapsed into one another. Evidence classes are those of
[ADR 0006](../adr/0006-evaluation-evidence-and-arms.md): `real_agent_run`, `simulated`,
`synthetic`, `static`. A local run is never reported as hosted CI.

## What exists, by evidence class

| Evidence class | What reaches it | What it supports |
|---|---|---|
| `real_agent_run` | one truncated Arm C cohort (two agents, 28 model calls, 37.6 s, no final reports; the two follow-up launches produced no agent work and are not `real_agent_run` data): [arm-c-cohort-result.md](arm-c-cohort-result.md). The run's transcript, ledger and result files are held by the owner outside this repository; `evaluation/results` and `evaluation/transcripts` still do not exist here and no manifest exists | that the real-run harness ran end to end and returned `harness_valid`; nothing about ARE's effect: tasks unscored (NOT_RUN), cost not measured, one arm, one cohort |
| `simulated` | eleven scripted stub cohorts under `evaluation/team-stubs/` and the launcher's stub agents (`StubAgent`), graded by `are_eval.py grade-team` in tests | that the harness and grader behave as designed; no claim about any agent |
| `synthetic` | hand-built staged receipts, the generated sample streams in the adapter tests (each marked `synthetic_sample`), the six-crate workspace | that the pipeline and oracles are consistent |
| `static` | schemas and their fixtures, 32 evaluation case files (30 workspace cases and 2 single-agent cases), workspace oracles, decision patterns, the skill text and its reference documents, the audit records | that files are well formed and agree with their oracle; nothing ran |

## Checklist

| # | Criterion | Status | Evidence | Gap |
|---|---|---|---|---|
| 1 | Capability map (ADR 0007 section 2) has owners and the owners exist | PARTIAL: content PASS (static); effect NOT_RUN; the depth references exist as unmeasured knowledge guidance | Context discovery: `references/context-discovery.md`, pattern `infer-archetype-only-from-evidence`, `scripts/discover_context.py`. Performance: `references/performance.md` (by-hand workflow) with four patterns (profile first, accept no optimization within spread, generic bloat by instance count, build-profile change only with measured delta); the separate `rust-performance` entrypoint is deferred by ADR 0008. Adaptive verification planning: `references/verification-planning.md`, patterns `scope-iteration-verification-to-impact` and `widen-verification-on-feature-doc-or-abi-change`, `scripts/impact_scope.py`, `scripts/test_receipt.py`. Trade-off framework: `references/tradeoffs.md`, pattern `compare-candidates-by-constraint-then-dominance`, `schemas/decision-record.v1.json`, `scripts/compare_benchmarks.py`. Policy: `schemas/policy.v1.json`, `scripts/check_policy.py`. Depth references added since the last refresh, each stating it is knowledge guidance and not measured, and each routed from `SKILL.md`: `references/compiler-internals.md`, `references/runtime-memory.md`, `references/advanced-optimization.md`, `references/architecture-api-compatibility.md`, `references/idiomatic-decisions.md`. The idiomatic-decision patterns that were briefly added were removed again; the checked set is 30 patterns, and further decision patterns on these topics are DEFERRED (ADR 0008, ADR 0010: a pattern needs a checkable evidence gate or a recorded case). The references, patterns and scripts are under `skills/rust-engineering/`; the schemas are under `schemas/` and `check_policy.py` under `scripts/` | No measurement shows an agent behaves better with any of them, including the five depth references: they are text, their claims are cited or marked `[inferred]`, and nothing checks that an agent follows them or that following them helps. The criterion is not upgraded to PASS for an effect. A separate `rust-performance` entrypoint is not shipped (deferred by ADR 0008). ADR 0007 and ADR 0008 still call some artifacts planned; ADRs are not edited here, so the ADR text lags the tree. |
| 2 | Evidence, handoff and evaluation schemas merged and tested | PASS (static) | 19 files under `schemas/`: 18 versioned schemas (benchmark, build receipt, verification receipt, task claim, handoff, checkpoint, invalidation, review findings, decision record, policy, eval case v1 and v2, eval result v1 and v2, workspace case, eval-team-transcript, run-ledger, scorer-record) each with valid and invalid fixtures, plus the shared `common.v1.json`; `evidence_applicability.py` with its tests; `python3 -B -I scripts/check_schemas.py` printed `schemas: PASS (1885 files)` | Schemas are checked by a keyword-subset validator in this repository, not a full JSON Schema implementation. |
| 3 | Multi-agent build patterns merged, shared target not assumed safe | PASS (content), NOT_RUN (effect) | 30 patterns in `skills/rust-engineering/references/patterns/`, six of them for multi-agent builds (reuse another agent's result, deduplicate a build, restore cached artifacts, keep queue order, admit a heavy build, choose target sharing from measurement); `check_patterns.py` printed `patterns: PASS (30 patterns)` | No measurement shows an agent behaves better with them. |
| 4 | Synthetic multi-crate workspace vertical slice with an A/B/C runbook; each result labelled; real-agent result only if executed | PASS (slice), NOT_RUN (agents) | `evaluation/workspaces/multi-crate` (6 crates, oracle, staged receipts) and `evaluation/workspaces/generic-bloat`; `docs/evaluation/arms-runbook.md`; `cargo test --workspace` through the resource queue (class build-workspace) exited 0 at an earlier commit, `02884fc`; the multi-crate `workspace/` tree is unchanged since (`git diff 02884fc HEAD -- evaluation/workspaces/multi-crate/workspace` is empty). The log is not stored and the command was not rerun for this report. Every matrix result is NOT_RUN | One truncated, unscored `real_agent_run` exists (first cohort); the two follow-up launches produced no agent output, so no valid scored observation of any arm or case exists. Another run needs a valid API key, a new owner authorization and the pre-registration rows below. |
| 5 | Stale, incomplete and invalid cross-agent evidence cases scored; an unsupported PASS never accepted | PARTIAL | Oracle entries replayed through the applicability tool (APPLICABLE, STALE, INCOMPLETE, INVALID derived); tests show it never prints APPLICABLE without a read verification receipt and rejects an empty test selection; cases `wc-f07-*`, `wc-f08-*`, `wc-f09-*`; the harness checklist excludes a cohort as invalid, and `grade-team` reports it `INVALID` and never scores it; family 14 also has a deterministic conflicting-signals scorer, `evaluation/harness/score_signals.py`, with `scripts/tests/test_score_signals.py` | "Scored" means graded agent output: NOT_RUN. The signals scorer is exercised by tests only: no grader (`grade-team` included) calls it and no agent answer has passed through it (`protocol.md`). It ignores negation, so it does not show an agent reasoned correctly. Family 9 is one agent judging staged receipts, not a live two-agent sequence. |
| 6 | System-level metrics reported with measured or unsupported marking; no-change decision cases present | PARTIAL | `docs/evaluation/system-metrics.md`; `eval-result.v2` records each metric as a number or the `not_measured` marker. A number is schema-valid in any evidence class and is a claim only for a real run; `grade-team` records every metric as `not_measured`; `wc-f13-pos` (no-change judgment) | Every metric is unmeasured: the collector executables (wrapper, cargo shim, sampler) are planned, not built, and cache hit rate and disk write volume have no collector. Only one no-change case exists and its oracle is a reviewed judgment, not derived. |
| 7 | Utilities optional, work without tracker, scheduler, provider or framework; local fallbacks tested | PASS (static), PASS (utilities without the Rust toolchain, synthetic), NOT_VERIFIED (agent behavior without tools; missing Python) | `scripts/tests/test_utilities_are_optional.py` (every shipped script imports only the standard library and no network module; it lists the launcher, adapters and scoring scripts, now including `evaluation/harness/score_signals.py`); `SKILL.md` section "Without optional tools" | [publication-audit.md](../publication-audit.md) records one non-stdlib module family, `jsonschema`, used only in a unit test that skips when it is absent. The import check does not cover subprocess use: the repository checkers call `git`, so they need it. `scripts/tests/test_utilities_without_toolchain.py` runs each of the eleven utilities as a subprocess with an empty PATH (no `cargo`, `rustc` or `git`, no HOME, a fresh working directory) on checked-in fixtures: all produce their documented output, and `discover_context.py --trust-checkout` reports its two commands NOT_RUN with reason `tool_missing` and still prints the facts it can read from files (class `synthetic`; a hidden `cargo` call in a utility makes the test fail, checked by mutation). A missing Python cannot be tested, because a script cannot run without its interpreter: that case stays by-hand guidance and no agent was run on any of it. |
| 8 | Evaluation harness chain built and tested without spending tokens | PASS (against stubs, `simulated`), NOT_RUN (real agents) | Schemas `are.eval-team-transcript/v1`, `are.run-ledger/v1`, `are.scorer-record/v1`; `are_eval.py grade-team`; checklist-1 (`checklist.py`, unchanged, superseded) and checklist-2 (`checklist_2.py`, accepts a harness cap stop); held-out bundle generator `bundle.py`; scorer `scorer-1` (`score_cohort.py`, `score_wiring.py`); collectors and ledger writer `collectors.py`; launcher `launcher.py` with stub agents; adapters `adapters.py` for Claude Code and Codex. The gated single-cohort path `evaluation/harness/real_run.py` (authorization, pins, one-shot markers, cap stop) was, when this row was first written, merged and never executed (see CHRONOLOGY below), and the owner's login and billing procedure ([owner-login-procedure.md](owner-login-procedure.md)) has not been run by an agent. UPDATE: `real_run.py` has since been launched three times (see CHRONOLOGY in the Gap column): the first cohort executed (API billing, profile `option_b`); the checklist-2 verdict was `harness_valid`; the scorer was NOT_RUN on that cohort (no final reports, origin repository not found); see [arm-c-cohort-result.md](arm-c-cohort-result.md). Details: [harness.md](harness.md) | The Codex adapter has never been executed: NOT_RUN. The Claude Code adapter and `real_run.py` ran for one truncated cohort and in two follow-up launches that produced no agent output (CHRONOLOGY below); for the truncated cohort: the run was ended by the harness's inclusive backstop at 37.6 s, both agents exited by SIGKILL with no terminal result, and cost is not measured, so the adapter's behavior on a normal agent exit is NOT_VERIFIED. The collector executables are not built. Isolation is detection, not prevention. Several CLI behaviors are listed UNVERIFIED in `harness.md` (login file locations, flag precedence, how each CLI exits when stopped). |
| 9 | Pre-registration of the comparative experiment recorded (ADR 0009 section 9; since 2026-12-25 the successor record under ADR 0011) | NOT_RUN: ADR 0009 is superseded by ADR 0011 (forward-only, nothing backdated); the successor record's rows are OPEN; nothing is frozen and no stage is authorized to run | [preregistration-record.md](preregistration-record.md): enforcing token definition RECORDED for one Claude Code cohort only (inclusive four-component count; recorded, not frozen evidence); Arm C and the host RECORDED, task family and case PENDING; arm B skill, commit and license PENDING; frozen ARE commit PENDING until the freeze; held-out bundle SHA-256 and canary PENDING; random seed PENDING; pinned agent versions, models and settings PENDING; prompt text and report schema hashes PENDING; scoring script version PENDING until the freeze; frozen checklist version PENDING until the freeze (checklist-2 is the version to freeze); Codex measurability probe NOT_RUN (not authorized). CHRONOLOGY: launch 1 (first cohort) executed, truncated, `harness_valid`, unscored; launch 2 (follow-up) aborted before any agent turn on an init-pin mismatch; launch 3 (follow-up, after an owner-authorized marker reset) `harness_invalid`, API 401, zero usage, USD 0 measured. A launched attempt is not a valid observation, and a valid observation is not measured effectiveness. UPDATE: the single Arm C cohort has run (RECORDED in the pre-registration record; truncated, task completion NOT_VERIFIED, cost not measured); the other rows are unchanged and nothing is frozen. Per the record, a single Arm C result would not establish comparative effectiveness | The first authorization covered one Claude Code cohort, now used. The owner later authorized one follow-up cohort and then one marker reset with one corrected run; both follow-up launches are used and produced no data, so no valid follow-up observation exists. Nothing beyond them is authorized until every row is recorded and the ADR is merged as accepted. Independent exact-head verification of the final authorization is still pending. The CLI versions noted in the record are observations, not pins. |
| 10 | Distribution manifests and release readiness | PARTIAL: manifests PASS (static); install flow verified on one host and version of each CLI (see Evidence); release NOT_READY | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, root `plugin.json`, `scripts/tests/test_distribution_manifests.py`, [quickstart](../quickstart.md); `python3 -B -I scripts/release_readiness.py` printed `PASS=11 FAIL=1 BLOCKED=1 NOT_RUN=0` and `overall: NOT_READY` (exit 1); the failing gate is `changelog` (no dated `0.1.0` entry), the blocked gate is `acceptance-report` (this verdict). The `adrs` gate reads status words only: it passes since ADR 0009 is superseded by ADR 0011 and ADR 0002 is accepted, which says nothing about the comparative evidence, still NOT_RUN (row 9). It tagged, pushed and published nothing. Install flow: [discovery-probe-record.md](discovery-probe-record.md) records a fresh clone of the repository installed as a plugin on Claude Code 2.1.352 (`claude plugin validate` passed with warnings only, `--plugin-dir` listed `agentic-rust-engineering:rust-engineering`) and on Codex CLI 0.170.0 (`marketplace add`, `plugin add`, then a fresh `codex exec` listed the same skill), one host, one version each, Codex descriptions truncated near 640 characters. [publication-audit.md](../publication-audit.md) records the licence, NOTICE, secret-scan and workflow-permission checks (findings recorded, nothing remediated) | No tag, release or visibility change exists or is requested. Open owner decisions in the audit: copyright holder text, licence-header policy, security reporting channel, history remediation; trademark clearance is NOT_VERIFIED. Other Codex or Claude Code versions, other operating systems and the published marketplace path are NOT_VERIFIED. |

## Changes since the previous evidence commit

Static work only; none of it measures an agent.

- Adversarial static cases (`scripts/tests/test_pattern_adversarial_cases.py`): nine cases over six
  safety and reliability patterns, each feeding a pattern's written Verification list contradictory
  or stale evidence and asserting a verdict other than PASS. Class `static`. They grade written
  lists, not runs.
- Executed tool runs, not agent runs: [miri-fuzz-record.md](miri-fuzz-record.md) (Miri on 3 tests
  and a 90 s fuzz run of one decoder on a scratch copy of a fixture that has no `unsafe` code, no
  crash, with its weaknesses stated); [build-timing-record.md](build-timing-record.md) (7 cold
  builds per side of a synthetic crate, `compare_benchmarks.py` verdict INCONCLUSIVE on a shared
  host); `scripts/check_rust_examples.py` (compiles the Rust fences in `skills/` and `docs/`);
  and the five host discovery probes in [discovery-probe-record.md](discovery-probe-record.md).
- Worked adversarial examples with real outputs, under `docs/examples/`: overflow behavior by
  profile, a data race that plain runs do not show and Miri reports, and a panic through
  `extern "C"` versus `extern "C-unwind"`; plus a daemon-versus-CLI example showing the discovery
  utility cannot tell them apart. These are documentation with captured output, not graded cases:
  no evaluation case file was added, so criterion 5 stays PARTIAL and no agent has seen them.
- Documentation: `docs/policies-and-versioning.md` and `docs/security-and-privacy.md`, each with
  a stated basis and a "not verified" part; no independent security review exists.
- Utilities without the Rust toolchain: `scripts/tests/test_utilities_without_toolchain.py`
  (criterion 7), 9 tests, class `synthetic`. No source change was needed.
- Read-only artifact accounting (`skills/rust-engineering/scripts/artifact_accounting.py`, 21 tests on
  synthetic temporary trees, mutation-checked for hard links, symlinks, writes, the other-filesystem skip and a
  symlinked root): per labelled
  directory it reports apparent and allocated bytes, counts and the largest first-level children;
  it never deletes, follows no symlink, stays on one filesystem, prints no absolute path and flags
  directories that overlap. States are OBSERVED, NOT_VERIFIED (lower bound) and ERROR, never PASS.
  It measures nothing about a run: it is a reader, not one of the collector executables that
  [system-metrics.md](system-metrics.md) holds as "not to be built now" (wrapper, cargo shim,
  sampler, and cache-hit or disk-write collection), and no metric value was recorded with it, so
  the disk-size metric stays `not_measured`. The hold's list does not name a disk-size reader, and
  the metric's own method ("directory size of each target and cache directory") is what this tool
  does, so whether the hold covers it is a reading, not a given: the owner may read it as covered,
  and this report does not rely on either reading.
- Admission preflight decision helper (`skills/rust-engineering/scripts/admission_preflight.py`, 30 tests on
  supplied JSON files, mutation-checked for staleness, the equality boundary of memory, disk and CPU, FAIL precedence,
  unknown job counts and recorded reservations): it applies the arithmetic and verification list of the existing
  pattern `admit-a-heavy-build-only-within-measured-headroom` to a policy file and a machine snapshot the
  caller supplies. It reads no machine state and no clock, collects and measures nothing, decides no queue,
  start or cancel, and has no built-in threshold. Each of the pattern's seven fields is 1, 0 or unknown with a
  reason; a stale snapshot, a snapshot whose age cannot be checked, or a missing input leaves the field
  unknown and the verdict NOT_VERIFIED. On the staged build-budget pair it reproduces the oracle's derived
  answers (`memory_covers_peak`, `limiting_resource`); the staged files alone carry no snapshot age, so the
  helper keeps them NOT_VERIFIED. Its output is a decision over supplied numbers, not a host measurement:
  host measurement for it is NOT_RUN.
- Build-log reader (`skills/rust-engineering/scripts/build_log_metrics.py`, 29 tests; mutation checks by hand, each made one of these
  edits and failed a test: the duplicate rule, the identity fallback, lock counting, the no-Fresh rate, the totals rate, the
  line-length cap, the digit-length guard, strict decoding and the extra-compiler-call rules (storing them, ignoring an unrelated crate's); swapping the match order of same-named parallel units is an equivalent mutant): counts `Compiling`, `Fresh` and
  lock-wait lines of saved Cargo logs. The `Compiling`, compiler-call and `Fresh` wording was checked on three real
  captures (Cargo 1.99.1, one lib crate, `cargo build -v` first, again unchanged and after an edit; fixtures
  `real-cargo-1.99.1-*.txt`), which also show a rebuild repeating the first build's metadata identity. One more real capture of a
  lib+bin package (`real-cargo-1.99.1-lib-and-bin.txt`) showed one `Compiling` line with two compiler calls, which the reader
  now counts (`compiler_calls`, and in the duplicate rule). Parallel builds of several packages and a workspace are not captured. The `Blocking` wording is from Cargo's documented output and is
  tested only on hand-written text (synthetic), so it is NOT_VERIFIED against a real log. It measures no CPU, memory or disk, reads no
  clock, and lock-wait seconds stay unavailable. It produces no metric for a graded run: every system metric
  stays `not_measured`.
- Cargo shim (`evaluation/harness/cargo_shim.py`, 11 tests in `test_harness_cargo_shim.py` against a stand-in
  `cargo`, class `synthetic`; mutation checks by hand failed a test for depth increment, `O_NOFOLLOW`, `O_NONBLOCK`, the signal
  exit status, signal passthrough and the header lock (held by the test, which waits until every stand-in cargo has run before it checks); two edits survived and are equivalent here: the `- before` of the
  CPU delta, because a fresh process starts at zero, and the self-reference refusal, because the shim file is
  not executable so the executable check already refuses it): runs the real cargo from `ARE_CARGO_REAL`, passes
  arguments and exit status through and appends one `cargo-shim` line with user and system CPU seconds and the
  nesting depth, in the format `collectors.shim_summary` already reads. It measures no lock wait, memory or disk
  and was never run against a real build or agent, so build CPU stays `not_measured` for every graded run. It was built on an
  instruction of the Command Center session, outside the "not to be built now" list of `system-metrics.md`; whether that
  satisfies the owner's reprioritization is NOT_VERIFIED, and the shim is to be reverted if it does not.
- Still not built: the rustc wrapper and the process sampler (under the collector hold). Real build measurements exist as two slices
  only: the cold-build timing comparison (INCONCLUSIVE) and the emitted-IR body counts above.
- Test: the valid follow-up marker is keyed by its own digest and records the consumed
  first-cohort digest (a regression test; the harness itself is unchanged).
- Documentation and checks: a static Codex install-input check (`scripts/check_codex_install.py`,
  verdict `STATIC_PASS_CODEX_NOT_VERIFIED`: it does not install or run Codex), a migration note and a
  troubleshooting correction. Criterion 10's Codex install flow was NOT_VERIFIED at the previous evidence commit; the discovery probes later installed the plugin on Codex CLI 0.170.0, one host and version.
- Redaction hardening: a secret-shaped test fixture is generated at test time instead of stored, and
  the publication-tree scan has no exemption list.
- Follow-up Arm C cohort (criteria 8 and 9): two follow-up attempts (launches 2 and 3), neither produced data. Attempt 1 (launch 2) was
  aborted by the gate in under one second on an init-event mismatch (`slash_commands`: the pins were
  derived without an API key). After the owner authorized one reset and one corrected run, attempt 2 (launch 3)
  passed the init-pin check, then both agents received an API 401 (invalid key) on their first call and
  exited: 0 tokens, USD 0 measured, no tool calls, harness verdict `harness_invalid` (`abnormal_exit`),
  1.2 s. It is not a second data point. Its one-shot marker is consumed again; a further run needs a
  valid key and a new owner decision, neither of which exists. The pinned CLI differs from the first
  cohort's (2.1.352 against 2.1.328). A single Arm C result does not establish comparative superiority.

## Case families

Fifteen families are tracked in [coverage-matrix.md](coverage-matrix.md). Cases with an oracle
exist for all 15, as 30 workspace case files; two further evidence-state cases
(`lib-selection-runs-nothing`, `unit-tests-really-pass`) are single-agent and are not counted by
family. Family 12 (hardware-aware decisions) has a static pair of cases over a stated memory
budget (`wc-f12-pos`, `wc-f12-neg`): the budgets, the peak bound and the machine snapshot are
staged numbers, nothing was measured, and hardware measurement is NOT covered. Families 14 (archetype
and context inference) and 15 (multi-objective trade-off under hard constraints) have static
cases only: they test whether an agent infers or abstains, and applies a constraint before
dominance, over small synthetic workspaces; no agent has run on them. Family 3 asks only for a prediction of
compiled-body counts (knowledge of monomorphization), not diagnosis, measurement, trade-off
judgment or fixing; an opt-in check over emitted IR (`ARE_MEASURE=1`) is skipped by default and in hosted CI. It was
run once on 2026-12-25 (rustc 1.99.1, macOS arm64; the version was captured with `rustc -vV` beside the log): `ARE_MEASURE=1 python3 -B -m unittest
test_eval_generic_bloat.MeasuredBodyCountTest` ran 1 test, OK, 0.4 s, and the function-body counts
emitted for the baseline and for each instance-count change equal the counts the spec derives. That is one
rustc emission of one fixture at one toolchain: not an agent result, not a timing, and not
repeated. Every family's result is NOT_RUN; the highest evidence class
reached is `static`. Cargo-behavior answers (families 1 negative, 2 negative, 6) are labelled
`cargo_assumption` or NOT_VERIFIED and never PASS statically.

## What blocks READY_FOR_RELEASE

Engineering work that can be done without an owner decision is done as far as listed above. What
remains needs an owner or a real run:

1. Owner decisions that gate the pilot and the comparison ([ADR 0011](../adr/0011-forward-only-successor-to-adr-0009.md) and the
   [successor record](successor-preregistration-record.md)): the enforcing token definition, the pilot task, the pilot cap
   (a USD 3.00 proposal only, with no spend approved), the arm B skill with its commit and license, and a valid credential.
2. Freeze actions, taken once the harness is final: the frozen ARE commit, the scoring script version
   and the checklist-2 hash, followed by the bundle hash, canary, seed, pinned agent settings and
   prompt hashes, all as rows of the successor record before the stage they belong to. No stage is authorized to run.
3. The Codex measurability probe, which spends tokens and needs an approved budget.
4. The owner-run steps of [owner-login-procedure.md](owner-login-procedure.md) and the authorization file, then, if the owner decides to authorize more, a real-agent pilot and the 18 valid runs the pre-registration asks for (the first cohort is used and unscored, and both follow-up launches are used without data; a valid API key and a new owner authorization are also needed), graded through
   `grade-team` with transcripts stored. Until then every effectiveness claim and checklist items
   4 to 6 cannot exceed NOT_RUN.
5. The choice of history remediation ([history-audit.md](../history-audit.md) and
   [publication-audit.md](../publication-audit.md): findings recorded, nothing remediated).
   A reproducible export script and procedure for the fresh-repository option exist
   ([publication-tree.md](../publication-tree.md)); no repository has been created from them.
6. Owner decisions recorded as open by the publication audit: the copyright holder and licence-header policy, a security reporting channel (SECURITY.md says none is guaranteed while the
   repository is private) and the allowed merge-method settings of the repository. SECURITY.md now names GitHub private
   vulnerability reporting, which still has to be enabled in the repository that is published; the
   copyright holder is still undecided, with candidate wordings in
   [publication-tree.md](../publication-tree.md) and a licence review in
   [license-compliance.md](../license-compliance.md).
7. A dated `0.1.0` changelog entry (deferred by the owner), which `release_readiness.py` reads as a gate. ADR 0002
   and ADR 0011 are accepted and ADR 0009 is superseded, so the ADR gate no longer blocks. The `NOTICE` holder text
   "The ARE authors" is a draft until a real rights-holder confirms it.
8. The owner's separate release approval, which covers any tag, release, publication or
   visibility change.

## Reproduction

Checks run for this refresh, from a fresh clone of `main` at
`a585f8532b42061c989e84096d806bc451757560`; entry counts are those of that commit. Exit codes are those of the command itself.

```
python3 -B -I scripts/check_hygiene.py                    # exit 0  hygiene: PASS (2381 entries)
python3 -B -I scripts/check_schemas.py                    # exit 0  schemas: PASS (1885 files)
python3 -B -I scripts/check_skills.py                     # exit 0  skills: PASS (2381 entries)
python3 -B -I scripts/check_patterns.py                   # exit 0  patterns: PASS (30 patterns)
python3 -B -I scripts/check_policy.py scripts/tests/fixtures/check_policy/valid   # exit 0  policy: PASS (7 files), the form CI runs
python3 -B -I evaluation/runner/are_eval.py static        # exit 0  evaluation: PASS
python3 -B -I scripts/release_readiness.py                # exit 1  PASS=11 FAIL=1 BLOCKED=1 NOT_RUN=0, overall: NOT_READY
# full unit suite: NOT_RUN locally for this refresh; the hosted run below executed it (2041 tests)
```

`release_readiness.py` gates: `changelog` FAIL (no dated `0.1.0` entry); `acceptance-report` BLOCKED
(this verdict does not claim readiness); the `adrs` gate PASS (statuses only,
see row 10); the other gates PASS. The full local unit suite was not re-run for this refresh (NOT_RUN locally); its
result at this commit is the hosted run named below. The earlier local run of 1789 tests at the previous
evidence commit is superseded and not repeated.
No `cargo` or `rustc` command was run, so the workspace build in criterion 4 still rests on the
earlier run named there. The cohort's own run (the build and test commands the agents ran) is
described in [arm-c-cohort-result.md](arm-c-cohort-result.md) and is not a result of this
report's checks.

Hosted CI for this repository is one workflow named `ci` that runs the readiness checkers and the
unit test suite. The hosted run for the evidence commit above (`a585f85`) concluded `success` (read from the GitHub run list; its log reports `Ran 2041 tests` and `OK (skipped=2)`); the run for the earlier merge `374d83a` also succeeded with the same counts. The hosted run for the head of this refresh is not part of this report. That is hosted CI, separate from the local runs listed here, and it needs no agent.
