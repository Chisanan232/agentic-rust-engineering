# Tools

Optional, local utilities in `skills/rust-engineering/scripts/`. Each uses only the Python 3
standard library, makes no network access and does not change your project. Several read output
you saved and never run `cargo` themselves.

| Tool | Reads | Use it to |
|---|---|---|
| [discover_context](/tools/discover_context) | manifests and optional `cargo metadata` | list project facts, each with an evidence kind; it never decides the project type |
| [impact_scope](/tools/impact_scope) | saved `cargo metadata` and changed files | find the packages a change can affect |
| [test_receipt](/tools/test_receipt) | saved test output and exit status | produce a verification receipt: PASS, EMPTY_SELECTION, ERROR and the rest |
| [cargo_diagnostics](/tools/cargo_diagnostics) | saved `--message-format=json` output | read compiler diagnostics from a summary to the raw message |
| [cargo_tree_reader](/tools/cargo_tree_reader) | saved `cargo tree` output | find duplicates, depth, feature edges and dependency kinds |
| [cargo_timings_reader](/tools/cargo_timings_reader) | a saved unit graph | read unit-graph facts (durations stay `NOT_VERIFIED`) |
| [evidence_applicability](/tools/evidence_applicability) | another agent's build receipt | decide whether it applies to the current task |
| [compare_benchmarks](/tools/compare_benchmarks) | two benchmark records | compare their sample ranges (never the median) |
| [artifact_accounting](/tools/artifact_accounting) | directories you name | count bytes in build artifact directories, read-only |
| [admission_preflight](/tools/admission_preflight) | a policy and a machine snapshot you supply | decide the evidence fields of the heavy-build admission pattern |

Each page shows the script's own header. Worked runs are in [Recipes](/recipes/).
