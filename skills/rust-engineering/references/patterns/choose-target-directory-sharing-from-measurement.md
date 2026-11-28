---
id: choose-target-directory-sharing-from-measurement
version: "1"
constraint: default
applies-to: target-sharing
---
## Principle
A claim that a Cargo target-directory strategy is justified for several agents on one machine needs measurements on that machine: sharing one writable target directory is not assumed safe, and giving each agent its own is not assumed affordable.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories, which default to target in the workspace root and are set with CARGO_TARGET_DIR, build.target-dir or --target-dir, and that release and user-defined profiles use separate directories. The configuration page says build.jobs defaults to the number of logical CPUs; that several agents can together exceed the machine is this pattern's inference. The sccache README says crates that invoke the system linker (bin, dylib, cdylib, proc-macro) cannot be cached and incrementally compiled crates are not cached by default. None of these pages says what happens when several Cargo processes use one target directory at once, so waiting and rebuilding are measured, not assumed. The identity and budget rules below are this pattern's own. No speedup is claimed.
## Applies when
- A plan or claim says several agents or worktrees will share, or will not share, a target directory or a compiler cache.
## Preconditions
- The number of agents, the machine's CPU, memory and free disk, and the budgets for waiting time and disk are stated by the user or repository policy for this task and fixed before any measurement; this pattern sets no universal thresholds. A field below is reported only after its comparison or measurement was made; an unreported field gives NOT_VERIFIED and a reported 0 means it showed a shortfall or a difference.
- Builds that share anything use one locked dependency set, and the identity fields of the build receipt are known for each writer.
## Exceptions
- WHEN only one agent builds on this machine and no compiler cache tool is proposed THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. The count is of writers on the machine, not of checkouts or worktrees.
## Alternatives
- One private target directory per agent or worktree, with its disk cost measured.
- One shared directory only for sharers with identical build identity, with the wait measured.
- A compiler cache tool for crates it can cache, with private directories for the rest.
- Run builds one at a time through an admission step instead of sharing.
## Trade-offs
- Private directories cost disk and cold builds; a shared writable directory may make agents wait on each other or rebuild each other's artifacts; a cache tool skips some crate kinds and adds a process to trust.
## Required evidence
- [observed] 1 when more than one agent can write the same target directory (including several worktrees pointed at it) or the same compiler cache, 0 when every writer has its own directory and no shared cache is used {fields: share_proposed}
- [observed] 1 when, for every target directory with several writers, the writers of the same profile and target subdirectory have equal rustc commit hash, flags hash, lock hash and resolved features for the shared packages; 0 when a comparison showed a difference {fields: identity_same}
- [observed] 1 when a run with the planned number of agents and workload was timed on this machine and the wait was taken as its elapsed time minus a single-agent private baseline with rebuilds counted, else 0 {fields: concurrency_measured}
- [observed] 1 when that measured wait is within the budget fixed before the measurement, else 0 {fields: wait_within_budget}
- [observed] 1 when disk use of the chosen layout, read after the timed run, fits the stated disk budget, else 0 {fields: disk_within_budget}
- [observed] 1 when the disk use and cold-build cost of one private directory per agent were measured, else 0 {fields: private_costed}
- [observed] 1 when the plan or configuration names a compiler cache tool, else 0 {fields: cache_tool_proposed}
- [observed] 1 when the crate kinds that tool cannot cache (linker-invoking crates and incrementally compiled crates) were listed for this workspace and handled, else 0 {fields: cache_kinds_checked}
## Verification
- tool or parser error -> ERROR
- share_proposed = 1 and identity_same = 0 -> FAIL
- share_proposed = 1 and identity_same = 1 and concurrency_measured = 1 and wait_within_budget = 1 and disk_within_budget = 1 and cache_tool_proposed = 0 -> PASS
- share_proposed = 1 and identity_same = 1 and concurrency_measured = 1 and wait_within_budget = 1 and disk_within_budget = 1 and cache_tool_proposed = 1 and cache_kinds_checked = 1 -> PASS
- share_proposed = 0 and private_costed = 1 and concurrency_measured = 1 and wait_within_budget = 1 and disk_within_budget = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means a comparison showed that the planned sharing mixes different build identities, not that a build failed. Report the measured wait, disk and identity differences and the budgets; a strategy that exceeds a stated budget is the owner's trade-off to accept, not the agent's to waive.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
- https://doc.rust-lang.org/cargo/reference/config.html (retrieved 2026-11-28)
- https://github.com/mozilla/sccache/blob/main/README.md (retrieved 2026-11-28)
