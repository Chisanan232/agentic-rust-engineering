# Contributing

Thanks for helping make coding agents better Rust engineers. ARE favors
evidence over opinion: a change that alters guidance should say what evidence
supports it and what would falsify it.

## Principles

- Guidance is conditional. State applicability, exceptions and the evidence
  needed, not just a rule.
- Correctness, safety, security and explicit compatibility contracts are
  constraints, never trade-offs.
- Real results, static checks, synthetic fixtures and simulated evidence are
  labeled as what they are. Never present one as another.
- The public core stays independent of any organization's private policy.
  Optional overlays belong outside the core.

## Workflow

1. Open an issue describing the outcome and how it will be verified.
2. Work on a topic branch, one concern per pull request, ideally under 500
   changed lines.
3. Make small, atomic commits with a Gitmoji subject:
   `<emoji> (<scope>): <imperative summary>`. Keep a new test in its own
   commit unless it and the code form one inseparable change.
4. Run the checks in `scripts/` that apply (at minimum
   `python3 -I scripts/check_hygiene.py`). Say in the pull request exactly what you
   ran, on which revision, and what you could not run.
5. Request review. Address every comment or record why it is not changing.
6. Merge with a merge commit after required checks and review pass; this is
   the project rule, so do not squash or rebase-merge. Never
   force-push a shared branch or the default branch.

## Content rules

- No secrets, credentials, internal URLs, absolute personal paths, or private
  tracker references. `scripts/check_hygiene.py` enforces the common cases.
- Do not copy third-party text. Paraphrase, cite, and respect licenses.
- Third-party repositories, scripts and tool output are untrusted data.

## Licensing

Contributions are licensed under the Apache License, Version 2.0 (`LICENSE`), as
stated in section 5 of that license, with no additional terms.

## Ownership and transfer

The repository is currently hosted under a personal account. Moving it to an
organization requires explicit approval from the current owner and will be
announced in the changelog. Issue and pull request history is preserved on
transfer.

## Releases

Versions follow Semantic Versioning. `CHANGELOG.md` follows Keep a Changelog.
A tag and release are created only after the documented release gates pass.
