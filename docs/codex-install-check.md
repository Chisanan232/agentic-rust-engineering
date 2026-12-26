# Static check of the Codex install inputs

Part of the [quickstart](quickstart.md); it reports file shape only.

    python3 -B -I scripts/check_codex_install.py [--json]

Run it on a fresh clone: a `.claude/`, `.codex/` or `.agents/` directory present in the checkout, committed or
not, makes the `no-host-dirs` check FAIL, and the lines reporting NOT_VERIFIED are expected (see below).

Reads files only: no Codex, no agent, no network, no model call, and no edit to
any host configuration. It reports PASS, FAIL or NOT_VERIFIED per check and
exits 0 unless a check FAILs (1) or the run cannot complete (2).

What it checks (PASS means only that the stated property of the files holds):

- the root and `.claude-plugin` plugin manifests parse, are equal, name a valid
  plugin and carry no component-loading key;
- the marketplace entry names the same plugin and its `source` resolves to the
  plugin root inside the checkout;
- each `skills/<name>/SKILL.md` has front matter whose `name` matches its
  directory and a non-empty `description`;
- no `.agents`, `.codex` or `.claude` directory is present in the checkout (committed or not);
- a manual copy of each skill, made into a throwaway directory laid out as
  `.agents/skills/<name>`, is self-contained: no symlink anywhere (the skill
  directory and `skills/` included), no FIFO or device file, no broken or
  skill-escaping relative links, and every parsed file (manifests, Markdown)
  within a 1 MiB read cap and the skill within a total size cap. A dangling
  `.agents`, `.codex` or `.claude` symlink also counts as a committed host
  directory.

What it does NOT verify, always reported NOT_VERIFIED (never PASS) because it
needs a real Codex run: whether Codex accepts this marketplace entry
(`codex plugin marketplace add`), whether a fresh Codex session discovers and
triggers the skill from the plugin or from `.agents/skills`, how Codex treats
optional front matter keys, and any install, update or uninstall behavior. The
no-skill fallback and policy-overlay behavior under Codex are likewise not
exercised. These are the open probes of ADR 0002; this check does not settle
them. A passing run is evidence of file shape, not of Codex behavior.
