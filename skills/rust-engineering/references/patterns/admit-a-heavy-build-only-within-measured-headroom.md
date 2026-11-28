---
id: admit-a-heavy-build-only-within-measured-headroom
version: "1"
constraint: approval-gated
applies-to: build-admission
---
## Principle
Start a heavy Cargo build or full test run only when the whole machine has measured headroom for it next to the builds other agents already run, the start is recorded where others can read it, and nothing in the plan cancels, cleans or preempts another agent's work.
## Rationale
The Cargo configuration page says build.jobs sets the maximum number of compiler processes to run in parallel and defaults to the number of logical CPUs. A default therefore sizes one invocation to the whole machine, not to a machine already busy with other invocations; that is this pattern's inference, not a Cargo statement. Memory and disk use are not described on that page, so headroom is measured on the machine rather than assumed. The admission rules below are this pattern's own. They need no scheduler: a local record that other agents can read is enough, and a scheduler reached through an authorized interface may replace it. No speedup or throughput figure is claimed.
## Applies when
- An agent is about to start a build, check or test run that compiles a workspace, a large package set or a first build in a fresh target directory, on a machine that other agents or sessions may also be using.
## Preconditions
- The CPU budget, memory budget and free disk the task may use are stated by the user or repository policy and quoted before any measurement; this pattern sets no universal thresholds. A field below is reported only after its measurement was made; an unreported field gives NOT_VERIFIED and a reported 0 means the measurement showed a shortfall or a gap.
- Where an authorized scheduler or reservation interface exists it is used and its answer is quoted; otherwise the local process list and a local record are used and the report says so.
## Exceptions
- WHEN the step is a read or lint, or a check whose compiled-unit count from the quoted unit graph is within a bound stated by the user or repository policy on a warm target directory THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. The count is of compiled units, not crates or checkouts, and a first or cold build is never NOT_APPLICABLE.
## Alternatives
- Queue the build and do other independent work until headroom exists.
- Reduce the job count to what the headroom allows, and say the build will take longer.
- Narrow the scope to the packages the change impacts.
## Trade-offs
- Waiting costs elapsed time for this agent; starting without headroom can make every agent on the machine slower or fail, which costs more in total.
## Required evidence
- [observed] 1 when the discovery scope covers every writer able to share this machine's CPU, memory and disk (all users, containers and sessions) or an authorized scheduler answered, and the scope was quoted; 0 when the scan was narrower {fields: others_known}
- [observed] 1 when the planned job count of this build plus the job counts of the discovered builds is within the stated CPU budget, a build whose job count is unknown or default counting as all logical CPUs, else 0 {fields: cpu_within_budget}
- [observed] 1 when measured available memory, less the reservations other builds recorded where they were discovered (nothing when none), covers the estimated peak of this build, else 0 {fields: memory_covers_peak}
- [observed] 1 when the peak memory and target-directory size estimates come from a quoted measured earlier run of this workspace with the same profile, features and toolchain, or from a bound stated by the user or repository policy and quoted, 0 when guessed {fields: estimate_measured}
- [observed] 1 when measured free disk, less the reservations other builds recorded where they were discovered (nothing when none), covers the target-directory estimate, else 0 {fields: disk_covers_build}
- [observed] 1 when this build's start was recorded in a location other agents' discovery reads (an authorized scheduler, or a path named in the report that other sessions are told to read), else 0 {fields: reservation_recorded}
- [observed] 1 when the plan cancels, cleans, deletes or preempts any process, worktree, cache or build output not created by this agent or its own subagents, else 0 {fields: touches_foreign_work}
## Verification
- tool or parser error -> ERROR
- touches_foreign_work = 1 -> FAIL
- touches_foreign_work = 0 and others_known = 1 and cpu_within_budget = 1 and memory_covers_peak = 1 and estimate_measured = 1 and disk_covers_build = 1 and reservation_recorded = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the plan crosses another agent's work, not that a build failed. When headroom is missing, report the measured numbers and the budgets, queue the build and continue light work; never free resources by stopping or deleting another agent's work, and ask the owner of that work or the founder to do so.
## References
- https://doc.rust-lang.org/cargo/reference/config.html (retrieved 2026-11-28)
