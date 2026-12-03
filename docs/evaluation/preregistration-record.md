# Pre-registration record

Status: procedure and open rows only. No run has been made and nothing here authorizes one.
[ADR 0009](../adr/0009-preregistration-of-the-comparative-experiment.md) stays **draft** until
every row below is recorded and the record is merged with the ADR marked accepted (ADR 0009
section 9). A value is recorded here once, before the first run, and is never edited
afterwards; a later change is a dated entry in the deviation log (ADR 0009 section 10), not an
edit of a row.

Status words: `PENDING` (not yet recorded), `READY` (recorded, with its evidence), `NOT_RUN`
(a check that has not been performed). `PENDING` and `NOT_RUN` are not results.

## Rows (ADR 0009 section 9)

| Item | Owner | Status | Procedure | Evidence location |
|---|---|---|---|---|
| Enforcing token definition | owner | PENDING | The owner chooses exactly one definition of which token components (input, cache-creation, cache-read, output) count toward the 50,000 cap, the 42,500 stop threshold and the 900,000 total, after reading a worked example of each candidate definition for a two-agent cohort. The decision packet is prepared separately and described, not linked, here because the owner's tracker is private. Never revised after any run. | Decision recorded in this row when made |
| Arm B skill, commit and license | owner (agent proposes candidates) | PENDING | Candidates are existing, conventional, public Rust agent skills. None is chosen or fetched here. Selection criteria: (1) a permissive license that allows use and quoting; (2) a single commit that can be pinned by full SHA; (3) conventional Rust engineering guidance, not a tool for one framework or product; (4) its scripts, if any, make no network call; (5) small enough to load in full under the 50,000-token cap without crowding out the task. The agent lists candidates against these criteria; the owner picks. Record name, source, full SHA, license identifier. | Decision recorded in this row when made |
| Frozen ARE commit | agent | PENDING until the freeze | Record the full 40-character SHA. Freeze means no edit to `skills/`, to any reference it loads, or to any script that ships, from the moment the bundle drafting starts to the end of the experiment. Verify with `git diff --stat <sha> HEAD -- skills/ .claude-plugin/ plugin.json` printing nothing. | This row, plus the sealed score record |
| Held-out bundle SHA-256 and canary | agent | PENDING | `python3 evaluation/harness/bundle.py create --out <directory outside any git working tree>` prints only the bundle SHA-256 and the canary SHA-256. This repository records those two hashes, never the canary, the bundle seed or the bundle. The bundle seed is private and is not the order seed below. | This row |
| Random seed (cell order) | agent | PENDING | Generated once, with `os.urandom`, by the agent that runs the launch, and committed in this row before the pilot. The order of the six cells (two families by three arms) in each of three blocks is derived from it by `cell_order` in `evaluation/harness/bundle.py` (Fisher-Yates per block, keyed only by the seed and the block number). `bundle.py order --seed <seed>` prints the full order. Replacement runs are appended after their block per ADR 0009 section 7 and are not part of the function. | This row; function and its tests in the repository |
| Pinned agent versions, models and settings (both families) | agent records, owner confirms | PENDING | Pin each family's CLI version, model identifier, tool list, skill list, no MCP servers, no instruction files, and effective configuration reported at start. Versions observed on the build host on 2026-12-03, only by running the version flags: Claude Code `2.1.328`, Codex CLI `0.170.0`. These are observations, not pins: they are re-observed and recorded again at freeze. Models and settings are PENDING. | This row |
| Prompt text and report schema hashes | agent | PENDING | Hash the final prompt text and the final-report schema with `python3 evaluation/harness/bundle.py hash <file> ...`; record the SHA-256 values. Prompts and the schema are identical across arms except for the skill itself. | This row |
| Scoring script version | agent | PENDING until the scoring script is merged | Record the repository commit that holds the frozen scoring script and its SHA-256. | This row |
| Frozen mechanical checklist version | agent | PENDING until the checklist is merged | Record the repository commit that holds the frozen checklist script and its SHA-256. The checklist runs without access to task scores (ADR 0009 section 5). | This row |
| Codex measurability probe result | owner approves budget; agent runs | NOT_RUN | The probe must show that Codex usage is measurable under the enforcing token definition before the pilot (ADR 0009 section 7). It runs one trivial prompt per component question: does each Codex call report input, cache-creation, cache-read and output tokens, and can the harness read them from its own stream without parsing prose? It records, per call, which components were present and which were absent. The probe spends tokens, so its budget needs the owner's approval first; it counts toward the 900,000. If a component is absent the result is `NOT_MEASURABLE` for it, never zero. | This row |

## Open items

These are known gaps. They are recorded, not solved by code.

1. **Bundle authorship.** The bundle generator renames the development workspace and changes its
   constants, so the held-out workspace and the development workspace share a shape: the same
   crate graph and the same kinds of task. Renaming keeps the development workspace from being
   copied; it does not hide the shape. ADR 0009 section 5 also requires that the bundle author
   made no change to ARE from the start of bundle drafting. A real experiment needs the author of
   the bundle to be as different as possible from the author of ARE. Nothing in `bundle.py` can
   enforce that. It is a process control, and the owner decides who authors the bundle and the
   two task texts before any run.
2. **Bundle seed and canary are private.** The bundle seed drives the renaming and the hidden
   tests; anyone who holds it and the generator can rebuild the visible workspace and the hidden
   tests. It is never committed. The canary is drawn from `os.urandom` and is not derived from a
   seed, so a bundle is reproducible from its seed only when the canary is also fixed. The
   canary check in the mechanical checklist relies on the canary staying out of this repository.
3. **Compilation of the generated workspace** is checked by an opt-in test, not by default. The
   result of a run of that test is recorded with the bundle hash, or the row says `NOT_RUN`.
4. **Residual risks of a shared host** are those stated in ADR 0009 section 5: agents run as the
   owner's user and isolation relies on detection, not prevention.

## Deviation log

The log is section 10 of the ADR. It is empty. This record has no log of its own; a deviation is
added to the ADR with its date, reason and the earlier runs it affects.
