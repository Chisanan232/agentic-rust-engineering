# ADR 0002 discovery probe record

Executed 2026-12-24 on macOS 27.0.1 (arm64) with Claude Code 2.1.352 and Codex CLI 0.170.0,
from probe layouts produced by `scripts/prepare_discovery_probes.py` at main `f75294a`.
Each probe is a throwaway directory outside the checkout holding one skill named
`probe-<nonce>`; a fresh non-interactive session was started and asked which skills it had.
Real sessions ran; these are `real_agent_run`-class host observations, not simulations.
The raw transcripts name the operator's installed plugins and skills, so they are kept
outside the repository; this file records their SHA-256 values only.

Each probe that reports "absent" has a positive control: the same skill at a location the
host is known to read, in the same kind of session, was listed.

| Fact | Result | Evidence (transcript SHA-256) |
|---|---|---|
| 1. Claude Code reads `.agents/skills` | NO. The skill was absent from the session's skill list and from the model's own answer. Control: the identical skill under `.claude/skills` was listed. | probe `c1369207c3d9532f9f603738ec385d319563828ae9bec37e38c565b082436d8f`; control `12c78b33f1172099d7c34d9f37088fb8b259e57dc18b3e1d3ce5846ee7de545b` |
| 2. Claude Code follows symlinks in a plugin | YES. A skill reached only through a relative symlink `skills/<n> -> ../_shared/<n>` was listed, both from the marketplace source and from a copy of the host's own plugin-cache directory loaded as a plugin. Installing preserved the symlink in the cache. Limit: for a directory-source marketplace this host loads the plugin from its source path, so the cache-copy case was exercised by loading the cache directory with `--plugin-dir`, not by the install loader itself. | source `185fa09344789353f14d87f38ebf8cfd4a3ed38d661d20c357d0d24a531553ce`; cache copy `e675c55132f55c12168162df9287200728400f152b2664dd75c5b4c5dce3b97c` |
| 3. Codex CLI reads `.claude-plugin/marketplace.json` | YES. `codex plugin marketplace add` accepted a root holding only that file, `codex plugin list` showed the plugin, `codex plugin add` installed it and a fresh `codex exec` session listed its skill. | session `73f6367459fd583c90971f408d8bfffcdb5decba3ad214e42745b402feda3ac3`; marketplace add and plugin list output `ce9e4a79afbb273511a40062f2118a9a5dea629e94fe4018528c9386aa99ab37` |
| 4. Codex CLI accepts `.claude-plugin/plugin.json` alone | NO. `codex plugin marketplace add` refuses a root holding only that manifest ("marketplace root does not contain a supported manifest"). A session started inside a directory with that manifest and `skills/` did not list the skill from its own catalog, same as the control with `skills/` and no manifest, using one identical prompt that forbade commands and file reads. (An earlier run that allowed commands answered from a file search, not from the catalog, and is not counted.) | add output `6d496778cc1a867cce30dcd6819bb11472ad75cee5a39ef06d2252edd0383544`; session `9660ca5a07d42f41bd7da4d5ea0a16f9ab96bbbe7f4f14fbdaf938a8f1df2823`; control `32286152fc6b845ae97a0917c1a5d26cb7dec50697eb18d703f0d86d3d66af5c` |
| 5. Codex handling of optional front matter keys | The skill with `license`, `compatibility` and `metadata` was in the catalog without error. Its 1,602-character description was shown to the model cut off with an ellipsis after about 640 characters (measured on the model's quotation of the catalog, prompt forbade commands, no other probe plugin installed). The repository's description budget is 600 characters, under that. | `73b37ce6cb306c64f8b74d0fc7cdd0d7af92f804390eec7e2ad021d62c451f24` |

## The real plugin

The repository root was also installed as a plugin on both hosts from a fresh clone of main.
Claude Code listed `agentic-rust-engineering:rust-engineering` (`--plugin-dir`; transcript
`78e70d2b12beece12100fd1a8f8ba88fa67e2db5b32b19ef3226bcc3a62e7355`) and
`claude plugin validate` passed, with warnings only for the missing `version` fields. Codex
installed it through `codex plugin marketplace add` and `codex plugin add`, a fresh session listed
the same skill (`88422a0b3dea58c450e808426c602dd9d36ca2e306664fc71cebe01d6fcc4447`), and the plugin
and marketplace were then removed.

## Scope and limits

- One session per probe; no repetition. Results describe these two CLI versions only.
- Non-interactive sessions (`claude -p`, `codex exec`) were used, not the interactive UI.
- Probes used the operator's existing host logins; no API key was involved.
- The second falsification condition of ADR 0002 (manifest consistency over the first five
  release preparations) is not evaluated here; no release preparation has happened.
