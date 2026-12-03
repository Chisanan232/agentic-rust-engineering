# Comparing candidate approaches

Use this when a change is proposed because it is "better" (an optimization, a
design change, a different setting) and more than one approach is possible. It
is the by-hand procedure behind the decision pattern
[compare-candidates-by-constraint-then-dominance](patterns/compare-candidates-by-constraint-then-dominance.md).
No script is needed; the record format is
`schemas/decision-record.v1.json` in the ARE repository.

## Hard constraints and negotiable objectives

- A hard constraint is a condition a candidate must meet: correctness, safety,
  security, an explicit compatibility contract, a stated resource budget. It is
  never traded against a gain. Each candidate gets `pass`, `fail` or `unknown`.
- An objective is something to improve and measure, such as run time, binary
  size or build time. Each has a direction (`min` or `max`) and a measured
  interval `[lo, hi]` per candidate that cites the benchmark record it came
  from, or the marker `not_measured`. An interval is the measured spread, not a
  single number.
- Do not turn objectives into a score or give them weights. The record has no
  field for either, and a priority between objectives comes only from the user
  or repository policy.

## Candidates

List two to four candidates. Always include the no-change candidate: keeping
things as they are is a valid outcome and the baseline every change is compared
with. Name it in `no_change_candidate`.

## The order

1. Remove every candidate with a hard constraint result of `fail`. A result of
   `unknown` removes nothing and also disqualifies the candidate from adoption
   until it is measured or checked.
2. Remove every candidate dominated beyond measured spread. D dominates C only
   when, on every objective, D's interval lies strictly beyond C's in the
   objective's direction: for `min`, D's upper end is below C's lower end; for
   `max`, D's lower end is above C's upper end. Touching or overlapping
   intervals are not separated, so they do not dominate. A candidate with any
   measurement missing or `not_measured` cannot be dominated and cannot
   dominate. A dominator that itself fails a hard constraint does not dominate:
   list a candidate in `dominated_by` only for dominators that fail no hard
   constraint. The schema description does not state this rule yet, so the
   writer enforces it.
3. If exactly one candidate survives, adopt it (ADOPT) only if it has `pass` on
   every hard constraint; with any `unknown` result the outcome is BLOCKED with
   `insufficient_evidence` until that constraint is checked. If the survivor is
   the no-change candidate, the proposed change is rejected (REJECT).
4. If several survive and the user has stated a priority, quote it as an
   approval in the record and adopt the survivor best on the prioritized
   objective. Otherwise, and whenever a missing measurement concerns the adopted
   candidate, the no-change candidate or the prioritized objective, the outcome is
   BLOCKED with `insufficient_evidence`. Ask only for the
   priority between the conflicting objectives, or for the missing measurement.
   Do not ask the user to pick a candidate or to weigh everything.

## Approvals

A candidate that changes behavior or affects portability (a changed numeric,
panic or unwinding behavior, a feature or target restriction, a CPU-specific
build setting) needs the user's approval before adoption, quoted verbatim in
the record. Measured speed is not approval.

## Recording the decision

Write one record with the decision-record schema: candidates, the
`no_change_candidate`, constraints with a result per candidate, objectives with
direction and a measurement per candidate, `dominated_by` per candidate, the
`outcome` (and `chosen` for ADOPT, `reason_code` for BLOCKED), approvals and
evidence. The schema documents the rules it cannot enforce (unique labels,
references, interval order, that the chosen candidate passes every hard
constraint and is not dominated); check them by hand. Free text in the record
is never read as an outcome.

## Optional script

`scripts/compare_benchmarks.py BASELINE.json CANDIDATE.json` compares two
`are.benchmark/v1` records and prints one JSON object with each side's sample
count, min, median and max plus a comparison verdict. IMPROVED or REGRESSED
means the two sample ranges are strictly separated (not even touching) in the
metric's direction, with at least 2 samples on each side and identical
environment identity. INCONCLUSIVE means one side has fewer than 2 samples or
the ranges overlap or touch. INCOMPARABLE means the
task, subject, metric, unit, cache state or environment differ. The verdict is
a comparison of two sample sets (a record with no samples is refused), not a decision outcome and not a significance
claim. Without the script, compare the `[min, max]` of the two sample lists
yourself under the same rules.

## Sources

- Pareto dominance (no worse on every goal and strictly better on at least one)
  and the point that several non-dominated options can remain with no single
  best: https://en.wikipedia.org/wiki/Pareto_efficiency (retrieved 2026-12-03).
  The page was read only up to its first 100,000 characters.
- This procedure is stricter than Pareto dominance on purpose: it requires
  separation on every objective and beyond the measured spread, so noise cannot
  remove a candidate. That rule is this project's own; no standard reference for
  interval dominance was fetched, so it is not claimed to follow one.

## Maintainer note

Worked contrasting scenarios are held-out evaluation cases and are kept out of
skill text on purpose; do not add them here.
