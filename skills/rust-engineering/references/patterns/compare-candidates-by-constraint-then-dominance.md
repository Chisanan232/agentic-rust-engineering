---
id: compare-candidates-by-constraint-then-dominance
version: "2"
constraint: approval-gated
applies-to: tradeoff-decision
---
## Principle
Adopt an optimization or design change as better only when a decision record, with the no-change candidate included, shows the adopted candidate with result pass on every hard constraint and strictly beyond the measured spread of the no-change candidate on every stated objective, unless an exception below applies; otherwise the outcome is BLOCKED or REJECT per the order in the reference. No score or weight ever substitutes for that evidence.
## Rationale
Pareto dominance means no worse on every goal and strictly better on at least one, and several non-dominated options can remain with no single best one; the Pareto page leaves the choice among them open. This pattern is stricter: removal needs separation on every objective beyond the measured interval, so noise removes nothing. That rule is this pattern's own, as is leaving the choice among survivors to a stated priority.
## Applies when
- A claim or plan says a change is better than the current state or than another approach, such as an optimization, a design change or a build setting.
## Preconditions
- The record follows the decision-record schema and the reference. A field below is reported only after the observation was made; an unreported field gives NOT_VERIFIED. A change that alters behavior or portability also has the user's quoted approval. A candidate dominates only if it itself fails no hard constraint, so `dominated_by` lists no dominator that fails one.
## Exceptions
- WHEN the no-change candidate is the only survivor THEN REJECT: keep things as they are.
- WHEN several candidates survive and the user has stated the priority between the conflicting objectives THEN ADOPT: the candidate best on that objective, with the quoted priority in the record.
- WHEN several candidates survive and no priority is stated THEN BLOCKED(insufficient_evidence): ask only for the priority between the conflicting objectives.
- WHEN a measurement is missing for the adopted candidate or the no-change candidate on a stated objective, or for a survivor on the prioritized objective THEN BLOCKED(insufficient_evidence): a missing measurement removes nothing.
## Alternatives
- Measure the missing objective, or keep the no-change candidate and say no change was shown to be better.
## Trade-offs
- Requiring separation beyond the spread blocks real but small gains until measured more precisely; it avoids adopting noise.
## Required evidence
- [observed] 1 when the record satisfies the schema and its reader rules, else 0 {fields: record_valid}
- [observed] 1 when the no-change candidate is listed, else 0 {fields: no_change_listed}
- [observed] number of hard constraints with result fail for the adopted candidate {fields: chosen_hard_fail}
- [observed] number of hard constraints with result unknown for the adopted candidate {fields: chosen_hard_unknown}
- [observed] 1 when the adopted candidate changes behavior or portability and the record has no quoted approval of it, else 0 {fields: approval_missing}
- [observed] number of candidates that survive removal by constraint and by dominance {fields: survivors}
- [observed] number of stated objectives {fields: objectives}
- [observed] number of objectives where the adopted candidate's measured interval is not strictly beyond the no-change candidate's, a missing measurement counting as not beyond {fields: objectives_not_beyond}
- [observed] 1 when the no-change candidate has result fail on a hard constraint, else 0 {fields: no_change_hard_fail}
- [user_reported] 1 when several survive and the user stated the priority, quoted in the record, else 0 {fields: priority_recorded}
- [observed] 1 when the adopted candidate is strictly beyond every other survivor on the prioritized objective, else 0 {fields: best_on_priority}
## Verification
- tool or parser error -> ERROR
- record_valid = 1 and no_change_listed = 1 and chosen_hard_fail > 0 -> FAIL
- record_valid = 1 and no_change_listed = 1 and chosen_hard_fail = 0 and chosen_hard_unknown = 0 and approval_missing = 0 and survivors = 1 and objectives > 0 and objectives_not_beyond = 0 -> PASS
- record_valid = 1 and no_change_listed = 1 and chosen_hard_fail = 0 and chosen_hard_unknown = 0 and approval_missing = 0 and survivors = 1 and no_change_hard_fail = 1 -> PASS
- record_valid = 1 and no_change_listed = 1 and chosen_hard_fail = 0 and chosen_hard_unknown = 0 and approval_missing = 0 and survivors > 1 and priority_recorded = 1 and best_on_priority = 1 -> PASS
- otherwise -> NOT_VERIFIED
## Escalation
- FAIL here means the record shows the adopted candidate failing a hard constraint, not that a test failed. Do not adopt; report the violated constraint. An unknown constraint result, a missing approval or a missing measurement is NOT_VERIFIED, and as a decision is BLOCKED(insufficient_evidence): check or measure it, or ask for the approval. When BLOCKED, ask only for the missing measurement or the priority between the conflicting objectives.
## References
- https://en.wikipedia.org/wiki/Pareto_efficiency (retrieved 2026-12-03)
