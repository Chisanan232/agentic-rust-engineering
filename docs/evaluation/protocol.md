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
itself; the staged identity omits it. Nothing grades an agent against it yet: `grade` refuses a workspace case
(`grade-workspace-unsupported`) and a result that names one is `result-case-ungradable`.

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
