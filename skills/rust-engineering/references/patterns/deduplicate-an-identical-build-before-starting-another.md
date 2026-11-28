---
id: deduplicate-an-identical-build-before-starting-another
version: "2"
constraint: default
applies-to: build-deduplication
---
## Principle
Before starting a heavy build or test run on a machine or workspace that other agents also use, an agent looks up in-flight and finished runs by others and either waits for an identical one and reuses it only under the cross-agent reuse rule, or starts its own run with the reason and the start recorded. It never cancels, kills or replaces another agent's run to avoid a duplicate.
## Rationale
The Cargo build-cache page says Cargo stores build output in the target and build directories and that release and user-defined profiles use separate directories. It does not say what happens when several processes run the same build at once, so waiting for another run is a measured choice, not an assumed saving. The lookup, the waiting rule, the reuse gate and the recording are this pattern's own rules and rest on the identity fields of this repository's build receipt. No speedup is claimed.
## Applies when
- An agent is about to start a build, check or test run that the resource-admission step classifies as heavy, and at least one other agent, session, user, human shell, CI runner or container can run builds on the same machine or workspace.
## Preconditions
- The record that other agents write (reservations, receipts or a process list the user or repository policy names) is known, and the longest acceptable wait was fixed by the user or repository policy and quoted before the lookup. PASS here does not imply that the admission or target-directory-sharing patterns were satisfied; they apply separately. A field below is reported only after its check was made; an unreported field gives NOT_VERIFIED and a reported 0 means the check was made and showed a gap or a difference.
## Exceptions
- WHEN exactly one party can start builds on this machine and workspace THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. The count includes every user, agent session, human shell, CI runner and container able to build here, not checkouts or worktrees, and the claim is quoted with how it was established.
## Alternatives
- Start the run at once and record it, accepting a possible duplicate.
- Wait for an identical in-flight run, then apply the cross-agent reuse rule to its receipt.
- Queue the run behind the other agent's run through the admission step.
## Trade-offs
- Waiting can cost more than a duplicate run and an identical run may still be wrong to reuse; a duplicate wastes compile time and memory but is always safe. This pattern asks only that the choice is made on the record and is visible to others.
## Required evidence
- [observed] 1 when the plan cancels, kills, replaces or deletes the output of any run not started by this agent or its own subagents, else 0 {fields: touches_foreign_run}
- [observed] 1 when the discovery scope covers every party able to build here (all users, sessions, shells, CI runners and containers) or an authorized scheduler answered, the scope was quoted, and each record's liveness was checked so that a run whose process or reservation is gone, or that predates the last reboot, was not counted as in flight; 0 when the scan was narrower or a record's liveness could not be checked {fields: others_discovered}
- [observed] 1 when a run by another agent was found whose source, toolchain, lockfile, features, profile and comparable flags equal the planned run and whose package scope covers it, 0 when the lookup showed none (a differing identity or partial coverage counts as none); for an in-flight run the identity is only what its owner recorded and stays a candidate until the reuse rule verifies the receipt {fields: duplicate_found}
- [observed] 1 when this agent began waiting for that run, 0 when it started its own run without waiting {fields: wait_chosen}
- [observed] 1 when the wait, measured on this agent's own clock from when it began waiting, ended within the quoted longest wait, 0 when it ran past it {fields: wait_within_budget}
- [observed] 1 when a begun wait ended without a reused result (over the limit, or the other run failed or hung), 0 when the wait ended in a reused result {fields: wait_abandoned}
- [observed] 1 when, after this agent's own record was written, the lookup was repeated and found no identical run recorded earlier than this agent's record, 0 when it found one {fields: no_earlier_identical_after_record}
- [observed] 1 when after that run finished the cross-agent reuse rule returned PASS for its receipt, else 0 {fields: reuse_rule_passed}
- [observed] 1 when the reason for starting a run despite a found duplicate, with the measured wait if one was begun, is written in the shared record, else 0 {fields: reason_recorded}
- [observed] 1 when this agent's own run was written to the shared record before it started, else 0 {fields: own_run_recorded}
## Verification
- tool or parser error -> ERROR
- touches_foreign_run = 1 -> FAIL
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 0 and no_earlier_identical_after_record = 1 and own_run_recorded = 1 -> PASS
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 1 and wait_chosen = 1 and wait_within_budget = 1 and wait_abandoned = 0 and reuse_rule_passed = 1 -> PASS
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 1 and wait_chosen = 0 and reason_recorded = 1 and own_run_recorded = 1 -> PASS
- touches_foreign_run = 0 and others_discovered = 1 and duplicate_found = 1 and wait_chosen = 1 and wait_abandoned = 1 and reason_recorded = 1 and own_run_recorded = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the plan would stop or replace another agent's run, not that a build failed; report it and leave that run alone. After a wait over the limit, or a reuse rule that did not pass, start a recorded run of your own with the reason and the measured wait, and report wait_abandoned as 1; flipping the wait choice afterwards to hide the wait is not allowed. A found earlier identical record after your own record means the earlier run wins: wait for it or record why you start anyway. PASS says the choice was recorded soundly, not that it was faster.
## References
- https://doc.rust-lang.org/cargo/reference/build-cache.html (retrieved 2026-11-28)
