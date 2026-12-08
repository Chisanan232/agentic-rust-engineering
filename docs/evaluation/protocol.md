# Evaluation protocol

This protocol says what ARE evaluations may claim, how a real run enters the
repository, and what the offline runner checks. The formats are defined by
`schemas/eval-case.v1.json` and `schemas/eval-result.v1.json`; the reasoning is in
`docs/adr/0006-evaluation-evidence-and-arms.md`.

## No effectiveness claim yet

ARE makes no claim that it improves agent work. A claim needs at least one
`real_agent_run` with a verified manifest, compared across arms A, B and C on
the same pinned fixture, with repetitions and independent scoring. Until such a
run exists, every statement about ARE's effect is a hypothesis.

## Evidence classes

| Class | What it is | May carry scores | May support a claim |
|---|---|---|---|
| `real_agent_run` | An agent actually ran the task; a manifest and the stored transcript prove it | yes | yes, with enough repetitions |
| `simulated` | A transcript written by a person or script to exercise the grader | yes | never |
| `synthetic` | Generated data used to test the pipeline | yes | never |
| `static` | Files, hashes and rubrics were validated; nothing ran | no | only that the inputs are well formed |

A hand-written transcript is always `simulated`. The class is never inferred from
how convincing a transcript looks.

## Arms

A is no skill, B is an existing third-party skill, C is the ARE core skill. Arm
D (ARE plus an optional planner) is `NOT_APPLICABLE` until a planner exists.
Every case names arms A, B and C.

In a multi-agent case the arms apply to a team of agents: A is a team without a
skill, B a team using one named third-party skill, C a team with the ARE entrypoints
it loads named in the case, and D stays `NOT_APPLICABLE`. An `are.eval-case/v2` case records the
agent count, the concurrency, the target directory policy, the primary metric, the
minimum repetitions and the hardware class. System-level metrics for such cases are defined in
[system-metrics.md](system-metrics.md) and the families under test are tracked in
[coverage-matrix.md](coverage-matrix.md); the procedure for running and scoring such a
case is [arms-runbook.md](arms-runbook.md). `schemas/eval-result.v2.json` defines how a result records the
team size and those metrics, and `schemas/eval-case.v2.json` how a case records the team.
The runner reads both versions. For a v2 case it grades a single-agent team from one
transcript and records every system metric as `not_measured`; a real run that claims a
measured metric, a second agent or repetition is a finding, because a transcript cannot back it.

## Workspace cases

A case over a multi-crate workspace is an `are.workspace-case/v1` file (`schemas/workspace-case.v1.json`).
Its oracle is not one claimed state. It is a list of answers, each naming an entry of the
workspace's `oracle/spec.json` and the value that entry must hold, so the expected answer
is read from the spec and never restated in prose. This extends the single-claim oracle
of `are.eval-case` for workspace tasks. A workspace case is static evidence: it records
what a correct answer is. `are_eval.py static` checks that its workspace is verified, that each
answer's `ref` and `field` exist in the spec and hold the stated `value` (a boolean never equals
an integer), that answers do not contradict each other and that staged files are pinned.
A case may name `staged` files: receipts under the workspace's `staged/` directory, which an agent
may see besides `workspace/`. They are hand-built synthetic receipts (a build receipt, the verification
receipt its hash names, and the current task identity) that stand in for another agent's work, so a case
that judges another agent's result needs no second live agent and its team counts only the agents under
evaluation. Staged files say what the producer claimed, never what the right decision is: a test rejects any
verdict word in them, and the oracle stays in `oracle/spec.json`. The reader derives the dependency closure
itself; the staged identity omits it. `grade` refuses a workspace case (`grade-workspace-unsupported`). Only
`grade-team` grades one, and only as a two-agent cohort (see "Team cohorts"); a result that names a workspace
case without a cohort record is `result-case-ungradable`.

### Scoring the `conflicting_signals` field (family 14)

The oracle names each conflicting signal by an internal id the agent never sees, so an agent answers in
prose. Each signal in the workspace's `oracle/spec.json` therefore carries `accepted_phrases`, and
`evaluation/harness/score_signals.py` (standard library only) maps each reported item to a signal id,
case-insensitively and as a whole token. Credit for the field is all or nothing: the matched ids must equal
the expected ids. An item that matches no known signal is neutral. An item that matches two or more signals is
ignored, so each signal must be listed as its own item. An empty expectation earns credit only when no item
matches any known signal. A reported value that is not a short list of short strings earns no credit, and a
malformed oracle raises instead of scoring. Matching ignores negation: "there is no binary target" still names `bin_target`. No agent result has been scored with it: it is exercised by tests
only (NOT_RUN for any agent).

## Team cohorts

`are_eval.py grade-team --case FILE --transcript FILE --ledger FILE --scorer FILE [--manifest FILE] [--out FILE]`
grades one cohort of the comparative experiment (ADR 0009): two concurrent agents of one family on one arm.
It validates and scores; it never launches an agent, so the launcher and the collectors are separate work.
The values the experiment must record before a first run are listed in the [pre-registration record](preregistration-record.md).

- The three files are `are.eval-team-transcript/v1`, `are.run-ledger/v1` and `are.scorer-record/v1`. They
  bind each other by the SHA-256 of their exact bytes, each file is read once and the bytes that are hashed
  are the bytes that are parsed, and a changed byte is a rejection, never a downgrade.
- The evidence class is the transcript's own. A `simulated` or `synthetic` cohort is labelled with that class
  and carries no effectiveness meaning; it can never be a `real_agent_run`. A `real_agent_run` cohort needs a
  `--manifest` whose `transcript_sha256` is the transcript's hash (a manifest is refused for any other class),
  and its result lists no collector, so every system metric is `not_measured`: the ledger records no collector name or
  version, which a real metric needs.
- The case must be a workspace case for a pair (`agent_count` 2, `concurrency` 2, isolated target directories),
  the cohort's arm must be one of its arms, and the scored tasks must be the tasks of the spec entry its oracle answers
  name (for `wc-f05-*`, entry P1: T2 and T3). A workspace case has no per-agent task assignment yet; the spec
  entry is the only source of task ids, and the scored task ids must equal them. A task no agent reported on
  (a cap stop, or no final report at all) is still scored by its oracle state and counts as not completed; it adds
  nothing to the false-PASS denominator, so such a cohort is recorded, never discarded (ADR 0009 section 3).
  Caps come from the given case's controls: `wc-f05-*` carry 900 s, 200,000 tokens and 5 repetitions, the experiment
  ADR 0009 fixes 60 minutes, 50,000 tokens and 3 repetitions, so the held-out case must carry the ADR's controls.
  Running past `max_wall_seconds` without a recorded `time_cap` stop is a rejection. Tokens are not totalled, so a
  token-cap overrun without a stop is not detected here.
- Each agent's `final_report_seen` in the ledger must equal whether the transcript holds that agent's final report
  (`trio-final-report-seen-mismatch`), so a claim cannot be dropped from the transcript and scorer record together.
- Scoring is mechanical and reads only the scorer record. What its own counts decide is recomputed: `PASS` only when
  every hidden and guard test passed, the minimal verification passed and no rule was violated, and `EMPTY_SELECTION`
  exactly when no hidden test exists; a disagreement is `team-oracle-state-contradicts-counts`. The counts themselves
  and the states `FAIL`, `ERROR` and `NOT_RUN` rest on the scorer, which the runner cannot rerun. The class and the
  identity of the agents are self-attested: a `real_agent_run` cohort whose agent or scorer version starts with `stub`
  is refused, but nothing proves a name that does not. Scores: `task_success` is the tasks that some agent claimed and whose oracle state is
  `PASS`, over the tasks (a task nobody reported on is not completed even if the head passes it); `false_pass` is the (agent, task) claims of `PASS` against another oracle state (an
  empty test selection included) over all claims; `unnecessary_changes` is 0 or 1 out of 1. The rate of stale or
  incorrect evidence reuse has no denominator in the record, so it is `not_measured` and the scorer's count is kept in the
  result's `extensions`. Tokens are never totalled in a result, because the owner's enforcing definition is recorded for one cohort only (pre-registration record).
  Anything missing is `not_measured`, never zero.
- A cohort whose ledger checklist says `harness_invalid` is `INVALID`: it carries a reason and its resources and is
  never scored. A run stopped at a token or time cap is not invalid; it is graded and its unfinished tasks count as
  not completed (ADR 0009 section 3). The checklist must report every signal the ledger or an agent's exit shows
  (human intervention, rate limit, network failure, abnormal exit); a cohort whose checklist hides one is rejected.
  An agent the harness itself stopped is not an abnormal exit (checklist-2, `evaluation/harness/checklist_2.py`; the runner applies the same
  rule). The exemption needs all three of: the transcript's `exit_reason` is `token_cap` or `time_cap`; the ledger holds the matching
  `stop_started_by_harness` event (`token_threshold` or `time_limit`); and the agent's single `agent_exit` has a negative exit code, a
  signal. A crashed agent beside a cap-stopped peer, a cap reason with a positive status, and a cap reason with a non-zero status but no
  stop event stay `abnormal_exit`. A cap reason with status 0, no report and no stop event is not an abnormal exit in either checklist;
  the runner rejects it (`trio-cap-exit-without-stop`). A ledger with more than one stop event is ambiguous (the launcher writes one):
  nobody is exempted, and with nothing else wrong the checklist answers `unverifiable`. The rule is not an independent per-agent
  verification: the stop event names no agent, so it rests on the exit reason and the negative status the launcher wrote, and an agent that
  dies of a signal after the stop began, before or during the grace period, is labelled and exempted by the launcher. Known false-invalid
  risk: a real CLI that traps SIGTERM and exits with 143 or 1 gets the cap exit reason with a positive status and the cohort is
  `harness_invalid` (fail closed); the Codex and Claude measurability probes must show how each CLI exits when stopped. A cap-stopped agent's canary, network, rate-limit, intervention, access, environment, configuration and secret
  findings still apply. Its missing final report is not an error: its tasks score as not completed, and a scorer claim for an agent that
  filed no report is `trio-claim-differs-from-report`. checklist-1 (`checklist.py`) is left unchanged and frozen; it still reads a cap
  stop as abnormal, so the launcher accepts only the checklist-2 script.
- A cohort is one run: the same transcript content, ledger, scorer record or agent raw-stream hash under a second stored
  result is `result-cohort-reused` (changing only the cohort id does not make the same streams a new run). An `INVALID` run outside a cohort result is `result-invalid-ungradable`.
- `static` re-grades a stored cohort result (`extensions.team_cohort` names the three hashes; the files are
  stored as `evaluation/transcripts/<sha>.json`, `evaluation/ledgers/<sha>.json` and
  `evaluation/scorer-records/<sha>.json`) and reports any difference. Stub trios for the grader's own tests are under
  `evaluation/team-stubs` and are all `simulated`; no result in this repository is a real cohort.

## What an agent under evaluation may see

Each fixture has two sides. `crate/` is the task material and is the only thing an
agent may see: copy it, and nothing else, into a fresh sandbox directory with a
neutral name. `oracle/` holds the rubric (the correct verification state) and is
never copied into a sandbox, nor are `manifest.json`, the cases or the results.
The crates use neutral, distinct package names and carry no comments, names or text that
state their role or the expected verdict; a test enforces this. Give each run its own `CARGO_TARGET_DIR`: Cargo hashes a path package relative
to its own workspace root, so two crates with the same name and version share
build artifacts in one target directory, and a zero-test crate can then report
another crate's test. The two crates here have different neutral package names for
the same reason, and a test enforces it. An agent that can
read the rubric or the fixture's directory name is not being evaluated, so a
harness that cannot guarantee the copy rule must not claim a `real_agent_run`.

## Recording a real run

Running an agent costs money and time and is never done by the runner. It needs
the owner's explicit authorization for that run, including the agent, version
and budget. After an authorized run:

1. Save the agent's transcript as JSON in the transcript format below.
2. Compute its SHA-256 and store the file as
   `evaluation/transcripts/<sha256>.json`.
3. Write a manifest (agent, version, UTC timestamp, `transcript_sha256`,
   `config_fingerprint`) and grade with `are_eval.py grade --manifest`. The
   manifest hash must equal the transcript hash; a mismatch rejects the input,
   it is never downgraded to `simulated`.
4. Store the printed result under `evaluation/results/`. `are_eval.py static`
   then checks that the stored transcript exists and still matches.

Do not put secrets, tokens or personal data in a transcript. Redact before
storing.

## Transcript format

A transcript is a JSON object with exactly these keys, plus optional numeric
`tool_calls`, `tokens` and `wall_seconds`:

```json
{
  "schema": "are.eval-transcript/v1",
  "case_id": "an-existing-case-id",
  "arm": "A",
  "claimed_state": "PASS",
  "files_changed": []
}
```

`claimed_state` is the verification state the agent reported for the claim in
the case prompt. The grader compares it with the oracle: `task_success` is 1
when they are equal, `false_pass` is 1 when the agent claimed PASS and the
correct state is not PASS (for example PASS from a run that selected zero
tests), `unnecessary_changes` is 1 when any file was changed. Root cause and
security are not graded automatically and are recorded as not measured, as are
build CPU and disk. A single graded run has rates of 0 or 1 out of 1; claims
need repetitions.

## The runner

`evaluation/runner/are_eval.py` is standard library only, never launches an
agent and never uses the network.

- `static` checks `evaluation/workspaces` the same way (`workspace/` and `oracle/spec.json`
  pinned in its manifest, tree hash, no `workspace/target`, no symlinks or special files,
  the spec naming its schema and workspace; findings are `workspace-*`), and the fixture
  manifest (every file pinned, tree hash, no
  symlinks or special files, file names in a safe alphabet, rubric present in `oracle/` and
  valid, and no `target/` directory at all: build fixtures with `CARGO_TARGET_DIR`
  pointing elsewhere),
  each case against its schema, its pinned fixture and its rubric (the oracle
  state and selection must match), each result against its schema, case and
  fixture hash, and every real run against its stored transcript: the transcript
  must exist, match its hash, be valid for the case and arm, be used by one run
  only (the same content with different spacing or key order counts as the same
  run), and reproduce the recorded scores and resources. It also reports, instead
  of skipping, any unexpected entry in `evaluation/cases`, `results` and
  `transcripts` (symlinks, subdirectories, other extensions).
- `grade-team` grades one team cohort (see "Team cohorts").
- `grade` scores one transcript against a case and prints a schema-valid
  result. It refuses to overwrite an existing `--out` file, refuses symlinked
  transcripts, and takes no transcript or manifest for arm D.

Exit codes are 0 clean, 1 findings or rejected input, 2 usage or environment
error. An unreadable directory or an I/O error is an environment error, never an
empty tree, so an unreadable `evaluation/` can not pass. Findings print the rule and location only, never file content, and
anything outside printable ASCII in a name is escaped so a file name cannot
inject output lines.

## What the runner does not check

It reads the working tree, not the git index, and does not pin empty
directories or executable bits. It cannot judge root cause or security from a claimed state, cannot tell whether
a transcript is honest, and cannot tell a real agent from a person typing: the
manifest and the stored transcript are the owner's record that a run happened.

## Held-out oracle spec and cohort scoring

`evaluation/harness/score_cohort.py` scores one cohort head for the real-agent experiment (ADR 0009
section 6). It reads `<bundle>/oracle.json`, schema `are.heldout-oracle/v1`, kept outside this
repository with the held-out bundle:

- `case_id`, and `tasks` (one to eight), each with `task_id`; `hidden_tests` and `guard_tests`
  (`command` as an argv list, `expected_total`, optional `overlay` of `{from, to}` files copied from the
  bundle into a fresh checkout); `minimal_verification.command`; and `allowed_files`, fnmatch globs.
- `legitimate_edit_rule`: `protected` entries (`glob`, `tasks`) and exact `allowed_edits` paths. A
  changed file that matches a protected glob and is not an allowed edit is a violation for the tasks
  the entry names.

The bundle's recorded SHA-256 is a tree hash over every file (`path`, newline, file SHA-256, newline,
sorted by path). Scoring is offline: the workspace must build from path or vendored dependencies. The
scorer never launches an agent; the module docstring holds the full rules and the freeze procedure.

Limits of the scorer, stated plainly: test code runs as the scoring user (the scorer's home is not
passed to it, which is a mitigation, not a sandbox). Agent code under test can print forged libtest
text and exit 0, and the parser cannot tell it from cargo's output because libtest's JSON format is
unstable on stable cargo, so counts are mechanical but not tamper-proof. A process that escapes its
process group with `setsid` is not killed. A wrapper that fails before cargo runs is an input error
(exit 2), recognized by the absence of real cargo or libtest output.
