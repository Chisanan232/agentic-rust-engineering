---
id: keep-queue-order-unless-a-recorded-rule-allows-moving-ahead
version: "1"
constraint: default
applies-to: build-scheduling
---
## Principle
When several parties queue heavy builds, an agent keeps its place in the queue and never edits, removes or reorders an entry it did not create. It moves its own run ahead of an earlier live entry only when the queue's written rule or its scheduler allows that move for a recorded reason, such as a dependency written by the dependent run's owner, and only after checking that no live entry would then wait past the quoted bound. An agent's own claim of priority is never that authority.
## Rationale
The Cargo configuration page says build.jobs defaults to the number of logical CPUs, which schedules work inside one Cargo process only. The page says nothing about ordering builds across several agents, so the ordering rule, the authority rule and the starvation check here are this pattern's own, not Cargo behaviour. No throughput or fairness benefit is claimed: the rule only keeps queue changes visible, authorized and bounded.
## Applies when
- An agent chooses, proposes or changes the order in which queued heavy builds or test runs start, for its own run or for others'.
## Preconditions
- The queue record is known and its written ordering rule, if any, the longest acceptable wait, and who may authorize a move were fixed and quoted before the decision by the user, repository policy or the queue's scheduler. A field below is reported only after its check was made; an unreported field gives NOT_VERIFIED and a reported 0 means the check was made and showed a gap or a difference.
## Exceptions
- WHEN this agent's run is the only live entry and exactly one party can queue builds on this machine THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. The count includes every user, agent session, human shell, CI runner and container able to queue builds, not checkouts or worktrees, and the claim is quoted with how it was established.
## Alternatives
- Wait in the recorded order and start when the queue grants the run.
- Yield this agent's own place to a dependent run by asking its owner or the scheduler to reorder.
- Propose a different order to the scheduler or the user instead of applying it.
## Trade-offs
- Keeping the order can delay a run whose result others need; allowing authorized moves adds a written rule to maintain, and a mistaken dependency record can delay an innocent run. Both are the owner's trade-off to set.
## Required evidence
- [observed] 1 when the queue record was read with a scope that covers every party able to queue builds here (all users, sessions, shells, CI runners and containers) or an authorized scheduler answered, the scope was quoted, and each entry's liveness was checked; 0 when the scan was narrower or a liveness check failed {fields: queue_read}
- [observed] 1 when the plan edits, removes, reorders, delays or starts any queue entry not created by this agent or its own subagents, else 0 {fields: touches_foreign_entry}
- [observed] 1 when the plan starts or positions this agent's run before an earlier live entry, 0 when it keeps its place or yields it {fields: moves_ahead}
- [observed] 1 when the queue's written rule, its scheduler or the user allows this move for this reason and the allowance is quoted from that source, 0 when none does; an agent's own priority claim is not a source {fields: ahead_authorized}
- [observed] 1 when the reason is a needed-by relation written in the dependent entry by its owner or by the scheduler, else 0 {fields: dependency_recorded}
- [observed] 1 when, for the order after the move, the wait of every live entry was computed on the agent's own clock against the quoted bound and none would exceed it, 0 when one would {fields: starvation_checked}
## Verification
- tool or parser error -> ERROR
- touches_foreign_entry = 1 -> FAIL
- moves_ahead = 1 and ahead_authorized = 0 -> FAIL
- touches_foreign_entry = 0 and queue_read = 1 and moves_ahead = 0 -> PASS
- touches_foreign_entry = 0 and queue_read = 1 and moves_ahead = 1 and ahead_authorized = 1 and dependency_recorded = 1 and starvation_checked = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the plan would change another party's entry or jump the queue without an allowance, not that a build failed; leave the queue as it is and report which entry and which missing authority. A move that would push a live entry past the bound stays NOT_VERIFIED until the scheduler or the owner decides. PASS says the order change was authorized and bounded, not that throughput improved.
## References
- https://doc.rust-lang.org/cargo/reference/config.html (retrieved 2026-11-28)
