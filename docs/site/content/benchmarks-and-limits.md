# Benchmarks and honest limits

Status: pre-release. This page says what was measured, what it can and cannot show, and
what was never run. A measurement here is a statement about one fixture on one machine,
not about your project and not about how much an agent improves.

## The short version

| Question | Answer |
|---|---|
| Does ARE improve an agent's Rust work? | `NOT_RUN`. The one real-agent run made was cut short by its harness and carries almost no information. A single run would not establish a comparison anyway. |
| Does the guidance make builds faster? | `NOT_VERIFIED`. One timing comparison exists and is inconclusive (below). |
| Do the utilities work? | They are covered by unit tests and fixtures (`static` and unit-tested evidence). That is evidence about the tools, not about agents. |
| Are system-level costs (tokens, CPU, memory, disk, wall time) measured? | No. The format exists and every value is `not_measured`, never zero. |

## What was run

- **Build timing, one synthetic crate.** A generic function instantiated for eight types
  against a non-generic version, seven cold builds per side with a discarded warm-up.
  `compare_benchmarks.py` printed `INCONCLUSIVE` (the ranges overlap). The candidate's median
  was lower, but the tool never decides on the median, so no improvement is claimed. The host
  was busy with other work (load average about 80 on 16 cores), one crate, one profile, one
  target, cold builds only. It says nothing about incremental builds, release builds,
  larger crates, binary size or runtime speed.
  The samples are charted, with a data table, in [Build timing](/benchmarks/build-timing).
- **Miri and fuzzing, one fixture.** Three unit tests passed under Miri and a 90-second fuzz run
  of one decoder found no crash. The fixture has no `unsafe` code, so a clean Miri run carries
  little weight, and a fuzz run without a crash is not correctness evidence.
- **Static checks.** Schemas, patterns, skill layout, evaluation cases and the checkers are run
  as files; these are `static`, nothing is executed against an agent.
- **Install flow.** Installed from a fresh clone on one version each of Claude Code and Codex
  CLI. Other versions, other operating systems and a published marketplace are `NOT_VERIFIED`.

## What was never run

- A comparison of agents with and without the skill, on held-out tasks, at a useful size.
- Any measurement of cost to the machine, the context window or the people around it.
- Compiler-emit measurements, profiler artifacts and candidate comparisons across project types.
- Contention between several agents sharing one machine.

## How to read results you produce

Use the same vocabulary this project uses: PASS, FAIL, EMPTY_SELECTION, NOT_VERIFIED, NOT_RUN or
ERROR. If the ranges of two benchmark samples overlap, report `INCONCLUSIVE` and keep the
current code. See the patterns
[accept-no-optimization-when-within-spread](/skill/patterns/accept-no-optimization-when-within-spread)
and [profile-before-optimizing](/skill/patterns/profile-before-optimizing).
