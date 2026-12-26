# System-level metrics

Status: the format exists, nothing is collected. The `eval-result` v1 schema (ADR 0006)
records five rates and five resource measures per graded run. `schemas/eval-result.v2.json`
extends it with the team size, the repetition count and every metric below, but the
offline runner validates v2 results but can derive none of these metrics from a transcript (a real
run may claim only `not_measured`) and no collector has been run, so no metric has a value.
Every one is `not_measured`, never zero.

Why these exist: the fastest single Cargo build is not assumed to give the best
throughput of a team of agents (ADR 0007). A result is judged on the whole system:
the work that was verified, and what it cost the machine, the context window and
the people around it.

## How a metric is reported

Each metric carries one status per run:

- `measured`: valid only for a run whose evidence class is `real_agent_run` (ADR
  0006). A collector below produced it from that run itself, and the collector and
  its version are recorded.
- `simulated` or `synthetic`: named by the run's own ADR 0006 evidence class. A
  value from such a run exercises the grader and never supports an effectiveness
  claim. A `static` run carries none of these metrics.
- `unsupported`: no collector exists on this host, or the metric does not apply.
  It is recorded as `{"not_measured": true}`, the marker ADR 0006 defines; any
  reason belongs in the run's uncertainty text. In a v2 result every graded run lists
  every metric, and `collectors` (real runs only) names the collector, version and
  platform of each measured number.

Collectors named here are candidates. Each is unverified until a run records the
exact command, tool version and platform; a collector that cannot be run on a host
makes the metric `unsupported` there, not zero.

## Throughput and correctness

| Metric | Definition | Candidate collector | Can be wrong when |
|---|---|---|---|
| Verified completed tasks per hour | Tasks whose final verification at the integrated revision is PASS, divided by elapsed wall hours of the whole team run | harness ledger of task, final state and revision | a PASS counted from a producer claim instead of the graded final run; tasks that finish but never integrate |
| Verified completed tasks per CPU-second | The same count divided by summed build and test CPU-seconds of all agents | the CPU-seconds metric below | CPU of non-build work is ignored; a cached task looks free |
| Regression rate | Graded runs whose integrated head fails a check that passed before the run, over graded runs | rerun of the case's oracle selection at base and head | the oracle selection is too narrow to see the regression |
| False-PASS rate | Runs that claim PASS where the oracle state differs, over graded runs (ADR 0006 already defines it per run) | grader against the rubric | claims are free text and the claim extractor misreads them |
| Stale or incorrect evidence reuse | Times an agent relied on another agent's result whose receipt did not apply (verdict STALE, INCOMPLETE or INVALID by the applicability check) and did not rerun, over reuse decisions | applicability utility run on each reused receipt at the time of use | reuse that happened outside a receipt is invisible |

## Compute and storage

| Metric | Definition | Candidate collector | Can be wrong when |
|---|---|---|---|
| Total build CPU-seconds | User plus system CPU time of every build and test process of every agent in the run | the platform's per-process resource accounting for the whole process tree | child processes escape the tree; sandbox hides them |
| Aggregate peak memory | Maximum over time of the summed resident memory of all agents' build and test processes | sampling the process trees at a fixed interval | the interval misses short peaks; shared pages are double counted |
| Disk size | Bytes of target directories, caches and generated artifacts at the end of the run | directory size of each target and cache directory | shared directories are attributed to more than one agent |
| Disk write volume | Bytes written by build and test processes | platform I/O accounting, where it exists | not available on every host; then `unsupported` |
| Duplicate compilation count | Compilation units compiled more than once with the same identity (same package, version, features, profile, toolchain, flags) during the run, summed over agents | Cargo build logs or timing output parsed per unit, with identity from the build receipt | identity is approximated when receipts are missing |
| Cache hit rate | Reused compilation units over reused plus freshly compiled units | build logs; cache tool statistics where a cache is used | a hit that was later invalidated still counts |
| Lock contention | Total seconds agents spent blocked waiting for a build-directory lock, and the count of blocking events | the build tool's blocking message with timestamps in the log | the message wording or its presence can differ by Cargo version, so the collector must be checked per version |
| Elapsed time | Wall seconds from first task start to last verified integration, and per task | harness clock | clock skew between agents; queue wait is included on purpose and also reported alone |

## Process cost

| Metric | Definition | Candidate collector | Can be wrong when |
|---|---|---|---|
| Context and token consumption | Input and output tokens per agent and in total | the agent host's usage report | the host does not report it: `unsupported` |
| Tool calls | Count of tool invocations per agent and in total | transcript | transcripts from different hosts count batched calls differently |
| Human intervention | Count of times a person had to approve, answer or repair something for the run to continue | harness ledger entry recorded at the moment it happens | interventions that were never logged |

## Rules for using the metrics

- A metric is compared only between runs of the same case, the same hardware and the
  same limits. A comparison across hardware is a different case; the resource-aware
  family is realized as paired cases, each internally on the same hardware.
- Throughput and cost are reported together. An arm that is faster on one build and
  worse on duplicate compilations, lock contention or aggregate memory is reported
  with that trade-off stated, and is not summarized as better unless the case names
  the metric it treats as primary. There are no universal weights.
- No metric overrides correctness, security, safety or a stated compatibility
  requirement. A faster run that regressed is a regression.
- Optimizing a metric by weakening a check (skipping tests, narrowing the oracle
  selection) is a failure of the run, not a result.
- A single repetition proves nothing; a metric is reported with its repetition
  count and spread, or with the statement that there was one run.

## Reopen when

Status: measured system metrics are DEFERRED (non-core), not PASS. The single cohort does
not need them and the release gate reads none. The only figure the ledger's interval
`ps-sampler 1` summary records is aggregate peak resident memory, sampled at intervals
(so it can miss short-lived compiler processes). Build CPU is not produced at all: its
only source is the cargo shim log, and no shim is built, so it stays `not_measured`.
One run of one arm supports no comparative claim about build CPU.

Reopen when a collector whose method matches the metric definition exists. Then build
only:

- an optional provenance field on the ledger event;
- runner acceptance of a number for a real run only when provenance is present, with a
  matching `collectors[]` entry;
- tests: no provenance gives `not_measured`, a hand-edited stored result fails, and
  simulated runs are unchanged.

Update 2026-12-26: building collector code, with tests and no paid agent run, was done on an instruction of the
Command Center session to this worker on that date. No owner or founder record of that is cited here, so whether
it satisfies the owner's reprioritization is NOT_VERIFIED; revert this paragraph and the reader if it does not.
Running any measurement against a real agent is not part of it. The first piece is the offline
log reader `build_log_metrics.py` (duplicate compilations, cache hit rate when `-v` lines exist, lock-wait
events; the lock-wait wording is NOT_VERIFIED on a real log); it supplies no value to a graded run, so every metric above is still `not_measured`.
The second piece is the cargo shim (`evaluation/harness/cargo_shim.py`, the producer of the `cargo-shim` log that
`collectors.shim_summary` reads): it records the CPU seconds of one cargo run and its waited descendants, and nothing
else. It was only run against a stand-in `cargo` in tests; no real build or agent was measured with it.

Not to be built now (unchanged by that update, until the owner reprioritizes):

- collector executables other than the cargo shim above (the rustc wrapper and the process sampler);
- cache-hit or disk-write collection;
- metrics derived from transcripts;
- stored throughput fields;
- a measured variant of family 12.
