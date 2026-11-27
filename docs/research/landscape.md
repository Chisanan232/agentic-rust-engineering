# Landscape of Rust agent skills (survey snapshot 2026-11-27)

Purpose: record what already exists, where ARE overlaps, which gaps are
hypotheses to test rather than claims, what ARE will and will not reuse, and
which skills serve as baselines in the evaluation. Nothing here claims ARE is
novel, better or more complete; those are the questions the evaluation answers.

## Method and evidence labels

- Read-only: public repository metadata, file trees and a few top-level files
  through the GitHub API. Nothing was cloned into an executable location,
  installed or run. Third-party text was treated as untrusted data.
- A pattern scan of every fetched `SKILL.md` and README for instruction-like
  phrasing (override requests, pipe-to-shell, exfiltration) found nothing. The
  scan did not cover rule, reference, script or eval bodies, which were not read.
- **OBSERVED**: read from the API or a fetched file. **INFERENCE**: our reading
  of observed facts. **UNVERIFIED**: not checked.
- Star counts and push dates are a popularity and activity signal at survey
  time, not quality evidence. Published eval numbers below are author-run and
  have not been independently replicated.

## Pinned inventory

All pins are default-branch commit SHAs at survey time.

| Project | Commit | License (API / file) | Last push | Role |
|---|---|---|---|---|
| apollographql/skills (skill `rust-best-practices`, v1.1.2) | 9dda1397730370aeb8df4ff8f2015c34c86b5003 | MIT / yes | 2026-11-26 | Rust handbook skill |
| apollographql/apollo-mcp-server | efeeae43e2cde3fe25decff7192033c2f83c1bfd | MIT / yes | 2026-11-26 | Carries v1.1.0 of that skill and a PR-review skill |
| apollographql/rust-best-practices | 0727a45244caa460be11d2c446e9b79a518bd8c4 | Apache-2.0 / yes | 2026-10-15 | Handbook source |
| leonardomso/rust-skills | 0e94a9e517cb2539bfd30694f5d785f610c27374 | MIT / yes | 2026-11-26 | Large rule catalogue |
| morganlinton/BeautifulRust | b9718436d77ee7bcf17cdcb6aa27628feb95d97a | MIT / yes | 2026-11-08 | Write, review and port skills with a published benchmark |
| painhardcore/blazing-rust | e73a0be37443445d50117213537c6919f662395d | MIT / yes | 2026-11-09 | Performance skill with eval cases |
| robinber/agent-skills-rust (skill `rust-strict`) | 69546b109d8b71fe3db05c327f1f6326e816da55 | MIT / yes | 2026-11-12 | Repository-aware strict workflow |
| massimodeluisa/rust-best-practices-skill | 0061c338c48baec1d08c8a5541f0b2698324cb86 | MIT / yes | 2026-09-16 | Handbook skill with an `evals.json` |
| huiali/rust-skills | 947bf77509d9b421035037e983da6662d08cbb8e | MIT / yes | 2026-02-09 | Large mixed-language skill set |
| udapy/rust-agentic-skills | 447eee0e2380c593bfcd14f91211524a57a8db92 | MIT / yes | 2026-02-12 | Small skills with helper scripts |
| actionbook/rust-skills | 5c40d3ad785193231b7d0dbfb8e1eb447e5edd94 | none / no file (README badge only) | 2026-08-23 | Layered mental-model skills |
| mohitmishra786/low-level-dev-skills | 18f29518a47fda070e6ec1268cb577692fae9a10 | MIT / yes | 2026-11-20 | Broad low-level suite, about 15 Rust-relevant |
| Betreazen/rust-knowledge-skill | c4a2617a3f40ec3a03b7faa646bd88764ca002fe | MIT / yes | 2026-10-21 | Toolchain and performance references |
| anthropics/skills | e4bb5d960d87126ff3b3a8af1a104b7db67560ba | none in API (per-skill terms UNVERIFIED) | 2026-11-16 | Official collection, no Rust content observed |
| openai/skills | 49f948faa9258a0c61caceaf225e179651397431 | none in API (UNVERIFIED) | 2026-10-28 | Official collection, no Rust content observed |

Discovery used repository searches across ten queries; code search returned
nothing, so recall is incomplete. Further hits were judged out of scope or not
Rust-specific and were not inspected in depth.

## Comparison

| Project | Shape | Utilities that act on a user project | Eval evidence | Multi-agent content |
|---|---|---|---|---|
| apollo skill | 94-line entrypoint, 9 chapters, `allowed-tools` pre-approves Bash for cargo, rustc, rustfmt and clippy (plus file tools); in Claude Code it does not restrict other tools | none | none observed | none |
| leonardomso | 423-line index (~38 KB), 268 rule files, 26 categories | none (maintainer-side compile checks of rule examples in CI) | none behavioural | none |
| BeautifulRust | 3 skills (write, review, port), best-practices body 511 lines | clippy lint config, an optional server (not inspected) | 8-task, two-agent, with/without, blind-graded benchmark, author-run | none |
| blazing-rust | 57-line entrypoint, 1 reference | none | 4 tasks, 27 checks, 3 models, author-run single runs | none |
| rust-strict | 188-line entrypoint, 15 references, repository contract first | maintainer-side validator | none observed | none |
| massimodeluisa | 92-line entrypoint, 9 references, negative scope in description | maintainer-side validator | `evals.json` present, contents not read | none |
| huiali | 39 skills mirrored per agent, mixed languages | unclear | self-audit report only | routing only |
| udapy | 8 thin skills, non-standard front matter | error-code explainer and init scripts | none | routing only |
| actionbook | 38 skills in three layers | background lookup agents per README | scenario folders, results not read | README mentions background agents, depth UNVERIFIED |

## Overlap and gaps

### Observed

- **Repository contract first.** `rust-strict` makes the repository's own
  instructions, manifest, toolchain, minimum Rust version and CI the source of
  precedence and widens verification only on shared impact. Most others are
  static guidance.
- **Conditional rules.** `rust-strict` grades rule strength (must, should, may)
  and reports material deviations. `blazing-rust` defines lines it will not
  cross and reports a candidate with its measured gain instead of shipping it.
  `leonardomso` has a category priority order.
- **Trade-offs.** `blazing-rust` states speed against behavior, soundness,
  security, resource contract and scope most explicitly.
- **Diagnostics.** No graded diagnostic ladder was found. Observed: flat
  error-code lookups (`udapy`, `huiali`), failure classification by provenance
  (`rust-strict`). No fetched entrypoint or README mentions machine-readable
  compiler output.
- **Collaboration.** No resource-aware multi-agent protocol was found; routers
  dispatch skills, not agents.
- **Evaluation.** Only BeautifulRust and blazing-rust publish with/without
  results; BeautifulRust discloses one regression.

### Inference

- Overlap with ARE's hypotheses is strongest on rule strength and precedence,
  proportional verification, bounded multi-objective optimization and
  with/without evaluation method. ARE must not present these as new.
- Apparent gaps in the sample are a graded diagnostics ladder, machine-readable
  diagnostics, a resource-aware multi-agent protocol and utilities that act on a
  user's project with resource checks. This is limited to what was read.
  "Nobody does X" is not established.
- Large static indexes trade context cost for coverage, so loaded size is a
  metric worth reporting.

## Reuse and build decisions

| Decision | Choice | Reason |
|---|---|---|
| Copy third-party text or rules | No | Licenses differ, provenance is mixed, and ARE's value depends on conditional structure that catalogues lack. Paraphrase and cite. |
| Vendor third-party skills in this repository | No | Baselines are fetched by pinned commit at evaluation time and kept outside the published tree. |
| Install via a package manager | No | Copy reviewed files only; read every file first. |
| Reuse third-party helper scripts, servers or binaries | No | Not reviewed; treat as untrusted. |
| Handbook source | Cite, do not copy | Apache-2.0 requires attribution and a change notice; how the MIT repackaging reconciles with it is UNVERIFIED. |
| `actionbook/rust-skills` | Reference only | No license file; a README badge is not a grant. |
| Rust logos and marks | Do not use | Trademark policy applies. |

## Falsifiable hypotheses

Each hypothesis names a metric, the comparison and what would count against it.
Arms: A no Rust skill, B a strong existing skill, C ARE. Held-out fixtures are
kept out of anything the skills or authors saw.

| ID | Hypothesis | Metric | Falsified if |
|---|---|---|---|
| H1 | Discovering context before advising improves decisions on context-dependent tasks | Decision-quality score on fixtures whose correct answer differs by project archetype | C does not beat B on those fixtures, or only ties on average with higher variance |
| H2 | Conditional patterns with explicit abstention reduce unnecessary changes | Unnecessary-change rate on cases where no optimization is warranted | C changes code on those cases at least as often as B |
| H3 | Graded diagnostics cut context use without losing root-cause accuracy | Tokens per task and root-cause accuracy on build and borrow-check failures | C uses no fewer tokens, or accuracy drops beyond run-to-run variance |
| H4 | Adaptive verification with empty-selection handling lowers false PASS | False-PASS rate on negative fixtures (empty selection, missing tool, malformed output, partial run) | Any false PASS in a mandatory negative fixture, or C is no better than B |
| H5 | A collaboration protocol lowers duplicate work and build contention | Duplicate edits, concurrent builds and verified outcomes per CPU-second in multi-agent fixtures | No reduction versus uncoordinated agents under the same resource limits |
| H6 | The core entrypoint is cheap to load relative to its benefit | Loaded tokens per task against success rate | Cost per successful task is not lower than B's |

Mandatory constraints are not hypotheses: correctness, safety, security and
explicit compatibility contracts are never traded away to win a metric.

## Baseline arms

1. **B-primary: BeautifulRust `rust-best-practices`, with `rust-review` for
   review tasks.** Broadest adoption among dedicated skills, MIT, agent-neutral
   format and a published method to compare against. Its large body is a real
   context cost and is reported as such.
2. **B-context: `rust-strict`.** Closest on repository-contract discovery and
   adaptive verification, so the most demanding baseline for H1 and H4. New and
   unproven; no eval evidence.
3. **B-catalogue: `leonardomso/rust-skills`.** Represents the large static
   catalogue design. Its stated Rust version currency looks inconsistent with
   the survey date (UNVERIFIED); version claims are not relied on.
4. **B-performance (performance fixtures only): `blazing-rust`.**
5. **B-minimal: apollographql `rust-best-practices`.** Small handbook arm.

Rules: fixed commit pins, identical prompts, same model and tool access,
repeated runs with variance reported, reviewed files only.

## Not verified

- Rule, reference, eval and script bodies, CI workflow definitions, and the
  contents of `evals.json` and scenario folders were not read.
- Install commands are as stated in README files; none were run.
- Per-skill terms of the official collections.
- Licenses of the sources the surveyed skills summarize.

Refresh this document, with new pins, before any comparative claim is published.
