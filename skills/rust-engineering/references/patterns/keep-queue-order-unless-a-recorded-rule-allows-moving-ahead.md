---
id: keep-queue-order-unless-a-recorded-rule-allows-moving-ahead
version: "2"
constraint: default
applies-to: build-scheduling
---
## Principle
When several parties queue heavy builds, an agent keeps its place in the queue and never edits, removes or reorders an entry it did not create. Any change that makes a run start before an earlier live entry, whether by moving its own run ahead or by yielding its place so another entry jumps, needs an allowance from a source fixed beforehand, a reason written by a party other than this agent and its subagents, and a check that no live entry would then wait past the quoted bound. An agent's own claim of priority, or its own judgment that an earlier entry is dead, is never that authority, and the start itself is gated by the queue's grant or a fresh re-read.
## Rationale
The Cargo configuration page says build.jobs defaults to the number of logical CPUs; that this schedules work inside one Cargo process only is this pattern's inference. That page says nothing about ordering builds across several agents, so the ordering rule, the authority rule, the re-read rule and the starvation check here are this pattern's own, not Cargo behaviour. No throughput or fairness benefit is claimed: the rule only keeps queue changes visible, authorized and bounded.
## Applies when
- An agent chooses, proposes or changes the order in which queued heavy builds or test runs start, for its own run or for others'.
## Preconditions
- The queue record is known and its written ordering rule, if any, the longest acceptable wait, and the list of parties who may authorize a move were fixed and quoted before the decision by the user, repository policy or the queue's scheduler; a rule file this agent or its subagents can write is not such a source. A field below is reported only after its check was made; an unreported field gives NOT_VERIFIED and a reported 0 means the check was made and showed a gap or a difference.
## Exceptions
- WHEN this agent's run is the only live entry and exactly one party can queue builds on this machine THEN NOT_APPLICABLE: this pattern is not applied and issues no verdict. The count includes every user, agent session, human shell, CI runner and container able to queue builds, not checkouts or worktrees, and the claim is quoted with how it was established.
## Alternatives
- Wait in the recorded order and start when the queue grants the run.
- Ask the entry's owner or the scheduler to reorder, or to clear an entry that looks dead or stuck; never remove or skip it yourself.
- Propose a different order to the scheduler or the user instead of applying it.
## Trade-offs
- Keeping the order can delay a run whose result others need; allowing authorized moves adds a written rule to maintain, and a mistaken dependency record can delay an innocent run. Both are the owner's trade-off to set.
## Required evidence
- [observed] 1 when the queue record was read with a scope that covers every party able to queue builds here (all users, sessions, shells, CI runners and containers) or an authorized scheduler answered, the scope was quoted, and each entry's liveness was checked with a stated test able to see every queue-capable party, 0 when the scan was narrower or a test could not see a party {fields: queue_read}
- [observed] 1 when the plan edits, removes or relocates the record of any queue entry not created by this agent or its own subagents, or starts such an entry, other than the positional shift caused by this agent's own allowed move, else 0 {fields: touches_foreign_entry}
- [observed] 1 when the plan makes any run start before an earlier live entry, by moving this agent's run ahead, by yielding so another entry jumps, or by starting ahead of an entry only this agent judged dead; 0 when every run starts in recorded order {fields: moves_ahead}
- [observed] 1 when the queue's written rule, its scheduler or the user allows this move for this reason, the allowance is quoted from a source on the pre-fixed authorizer list, was not writable by this agent and predates the request; 0 when none does {fields: ahead_authorized}
- [observed] 1 when the reason the allowance names (a needed-by relation, a backfill rule or similar) is written in a live entry queued behind this run by a party other than this agent and its subagents, or by the scheduler, else 0 {fields: reason_recorded}
- [observed] 1 when, for the cumulative order including earlier moves, the wait of every live entry was computed on the agent's own clock from measured or scheduler-quoted durations against the quoted bound and none would exceed it, 0 when one would {fields: starvation_checked}
- [observed] 1 when the start is a grant from the queue or its scheduler, or the queue and the allowance were re-read at the time of start and were unchanged, else 0 {fields: start_gated}
- [observed] 1 when this agent's own wait so far, on its own clock, is within the quoted bound, 0 when it is past it {fields: own_wait_within_bound}
## Verification
- tool or parser error -> ERROR
- touches_foreign_entry = 1 -> FAIL
- moves_ahead = 1 and ahead_authorized = 0 -> FAIL
- touches_foreign_entry = 0 and queue_read = 1 and moves_ahead = 0 and start_gated = 1 and own_wait_within_bound = 1 -> PASS
- touches_foreign_entry = 0 and queue_read = 1 and moves_ahead = 1 and ahead_authorized = 1 and reason_recorded = 1 and starvation_checked = 1 and start_gated = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the plan would change another party's entry or jump the queue without an allowance, not that a build failed; leave the queue as it is and report which entry and which missing authority. A move that would push a live entry past the bound, or an own wait already past the bound, stays NOT_VERIFIED until the scheduler or the owner decides; ask them to clear an entry that looks dead or stuck instead of skipping it. PASS says the order change was authorized and bounded, not that throughput improved.
## References
- https://doc.rust-lang.org/cargo/reference/config.html (retrieved 2026-11-28)
