---
id: deduplicate-an-identical-build-before-starting-another
version: "1"
constraint: default
applies-to: build-deduplication
---
## Principle
Before starting a heavy build or test run on a machine or workspace that other agents also use, an agent looks up in-flight and finished runs by others and either waits for an identical one and reuses it only under the cross-agent reuse rule, or starts its own run with the reason and the start recorded. It never cancels, kills or replaces another agent's run to avoid a duplicate.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories and that release and user-defined profiles use separate directories. It does not say what happens when several processes run the same build at once, so waiting for another run is a measured choice, not an assumed saving. The lookup, the waiting rule, the reuse gate and the recording are this pattern's own rules and rest on the identity fields of this repository's build receipt. No speedup is claimed.
## Applies when
- An agent is about to start a build, check or test run that the resource-admission step classifies as heavy, and at least one other agent or session can run builds on the same machine or workspace.
## Preconditions
- The record that other agents write (reservations, receipts or a process list the user or repository policy names) is known, and the longest acceptable wait was fixed by the user or repository policy before the lookup. A field below is reported only after its check was made; an unreported field gives NOT_VERIFIED and a reported 0 means the check was made and showed a gap or a difference.
## Exceptions
- WHEN only one agent can start builds on this machine and workspace THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. The count is of agents able to start builds, not of checkouts or worktrees.
## Alternatives
- Start the run at once and record it, accepting a possible duplicate.
- Wait for an identical in-flight run, then apply the cross-agent reuse rule to its receipt.
- Queue the run behind the other agent's run through the admission step.
## Trade-offs
- Waiting can cost more than a duplicate run and an identical run may still be wrong to reuse; a duplicate wastes compile time and memory but is always safe. This pattern asks only that the choice is made on the record and is visible to others.
## Required evidence
- [observed] 1 when the plan cancels, kills, replaces or deletes the output of another agent's run, else 0 {fields: touches_foreign_run}
- [observed] 1 when the shared record of in-flight and finished runs by other agents was read for this machine and workspace, 0 when it could not be read {fields: others_discovered}
- [observed] 1 when a run by another agent was found whose source, toolchain, lockfile, features, profile and comparable flags equal the planned run and whose package scope covers it, 0 when the lookup showed none (a differing identity or partial coverage counts as none) {fields: duplicate_found}
- [observed] 1 when the plan is to wait for that run, 0 when the plan is to start its own run {fields: wait_chosen}
- [observed] 1 when the wait, measured from the other run's recorded start, stayed within the longest wait fixed beforehand, else 0 {fields: wait_within_budget}
- [observed] 1 when after that run finished the cross-agent reuse rule returned PASS for its receipt, else 0 {fields: reuse_rule_passed}
- [observed] 1 when the reason for starting a duplicate run is written in the shared record, else 0 {fields: reason_recorded}
- [observed] 1 when this agent's own run was written to the shared record before it started, else 0 {fields: own_run_recorded}
## Verification
- tool or parser error -> ERROR
- touches_foreign_run = 1 -> FAIL
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 0 and own_run_recorded = 1 -> PASS
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 1 and wait_chosen = 1 and wait_within_budget = 1 and reuse_rule_passed = 1 -> PASS
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 1 and wait_chosen = 0 and reason_recorded = 1 and own_run_recorded = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the plan would stop or replace another agent's run, not that a build failed; report it and leave that run alone. A wait over the fixed limit or a reuse rule that did not pass is the owner's trade-off to accept: start a recorded run of your own and report the measured wait. PASS says the choice was recorded soundly, not that it was faster.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
