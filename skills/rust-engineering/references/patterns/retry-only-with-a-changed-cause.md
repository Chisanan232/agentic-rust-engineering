---
id: retry-only-with-a-changed-cause
version: "1"
constraint: invariant
applies-to: retry-policy
---
## Principle
Report a rerun honestly: a pass that needed an unchanged retry is NOT_VERIFIED, not clean, and a failed command is rerun only after something that could change the outcome has changed.
## Rationale
An unchanged rerun either repeats the failure or hides nondeterminism. nextest marks a test that passes on a retry as flaky, and by default treats flaky tests as ultimately successful, so a run with a flaky test can exit 0 unless `--flaky-result fail` is set.
## Applies when
- A build, test, lint or fetch command failed and a rerun is considered.
## Preconditions
- The first failure's output is kept.
- A rerun repeats no side effect such as a publish, a deploy or a deletion.
## Exceptions
- WHEN the command publishes, deploys or deletes THEN REJECT: never retry without the user's approval.
- WHEN the failure is a documented transient wait and the command is read-only THEN NOT_APPLICABLE: one bounded retry with a delay is acceptable and is still reported.
## Alternatives
- Reproduce with a narrower selection, read the first failure's output, or change the suspected cause before rerunning.
## Trade-offs
- Fewer blind retries cost an investigation step; a cause-driven retry still may not fix a flaky test.
## Required evidence
- [observed] attempts made, counting retries a runner performed or reported (a test marked flaky is a retry), 0 when the command never ran {fields: attempts}
- [observed] whether something that could change the outcome changed before every retry, 1 or 0 {fields: changed_cause}
- [observed] exit status of the last attempt {fields: exit}
## Verification
- tool or parser error -> ERROR
- attempts = 0 -> NOT_RUN
- attempts = 1 and exit = 0 -> PASS
- attempts = 1 and exit != 0 -> FAIL
- attempts > 1 and changed_cause = 1 and exit = 0 -> PASS
- attempts > 1 and changed_cause = 0 and exit = 0 -> NOT_VERIFIED
- attempts > 1 and exit != 0 -> FAIL
- otherwise -> NOT_VERIFIED
## Escalation
- Report every attempt and what changed; a pass that needed an unchanged retry is reported as flaky.
## References
- https://nexte.st/docs/features/retries/ (retrieved 2026-11-27)
