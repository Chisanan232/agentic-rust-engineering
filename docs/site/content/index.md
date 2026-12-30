---
layout: home
hero:
  name: Agentic Rust Engineering
  text: Evidence-driven Rust work for coding agents
  tagline: A portable skill and a few optional utilities. Discover the project first, weigh changes under constraints, and never report a check as passed unless counts show it ran.
  actions:
    - theme: brand
      text: Quickstart
      link: /getting-started/quickstart
    - theme: alt
      text: What is measured, and what is not
      link: /benchmarks-and-limits
features:
  - title: One skill, no required tools
    details: The skill is Markdown that an agent reads. The utilities are optional, local, read-only Python scripts using only the standard library.
    link: /skill/overview
  - title: Counted evidence
    details: A claim is PASS only when observed counts say tests ran. A zero-test run is EMPTY_SELECTION, a check you could not run is NOT_RUN.
    link: /skill/patterns/verify-empty-test-selection
  - title: Honest about limits
    details: No result shows that ARE improves agent work. The page on limits lists what was run, what was inconclusive and what was never run.
    link: /benchmarks-and-limits
---

::: warning Pre-release
No version is tagged or published. Install commands take a local clone. Anything this
documentation says about effect on agent quality is `NOT_RUN`.
:::

## Where to start

| You want to | Read |
|---|---|
| Install for Claude Code or Codex | [Quickstart](/getting-started/quickstart) |
| See what the skill tells an agent | [Skill overview](/skill/overview) and the [decision patterns](/skill/patterns/verify-empty-test-selection) |
| Run a utility | [Tools](/tools/) |
| Copy a worked example | [Recipes](/recipes/) |
| Judge how far to trust the claims | [Benchmarks and limits](/benchmarks-and-limits) |
| Understand what it reads and writes | [Security and privacy](/security-and-privacy) |
| Fix a failure | [Troubleshooting](/troubleshooting) |

This site is [also available in Traditional Chinese](/zh-TW/); pages not yet translated link to the English original.
