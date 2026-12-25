# Apache-2.0 compliance review

Status: findings from inspecting the tracked files of `main` at
`16aa1b15196512a448ad07d371b6e91da63b9b8b`, 2026-12-10. Result labels: PASS, FAIL,
NOT_VERIFIED. This is an engineering review of what the files say, not legal advice, and
it grants or verifies no rights. It refreshes section 1 of
[publication-audit.md](publication-audit.md); the open owner decisions are in
[publication-tree.md](publication-tree.md).

## 1. LICENSE text

| Check | Result | Evidence |
|---|---|---|
| Text equals the canonical Apache License 2.0 | PASS | The canonical text was fetched from the Apache Software Foundation's licence page and compared with `LICENSE` after trimming outer whitespace: both files are 11,358 bytes as stored and 11,323 bytes trimmed, and the trimmed texts are identical (sha256 prefix `283ea6cc2997a1a7`). No carriage returns. It ends at the standard appendix. |
| File is byte-pinned by the release gate | PASS | `scripts/release_readiness.py` compares the whole file's sha256 (`c95bae1d1ce0...`) with a constant (gate `license`). The pin protects against later edits; the comparison above ties it to the standard text. |
| Declared licence agrees across the repository | PASS | `Apache-2.0` in `plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`; the licence is named in `README.md`, `CONTRIBUTING.md` and `CHANGELOG.md`. |

## 2. NOTICE

`NOTICE` has two parts: a copyright line "Copyright 2026 The ARE authors" and a statement that
the product is licensed under Apache-2.0, includes no third-party source text, and names
third-party skills in the evaluation documents by name and link only.

- The third-party statement agrees with the inventory below: PASS.
- Apache-2.0 section 4(d) requires a NOTICE file's attribution content to travel with
  redistributions. The file holds no third-party attributions because none are needed;
  PASS.
- The copyright line names a collective, not a legal person: it is not false on the
  evidence, but the holder is not established. Since 2026-12-25 the owner treats "The ARE authors" as a draft holder text, to stay until a real rights-holder confirms it; the final changelog date, any tag and any release are deferred. This is an owner decision, with candidate
  wordings and the evidence each needs, in [publication-tree.md](publication-tree.md).
  `NOTICE` is deliberately unchanged here.
- The release gate `notice` checks only that the file is non-empty and names the licence;
  it cannot detect the holder question.

## 3. Third-party material inventory

Method: `git ls-files` at the revision above (about 2,300 files), file-type counts, import scan of every
`.py` file, inspection of every `Cargo.toml` and `Cargo.lock`, search for licence or
copyright text and for vendored directories.

| Area | Finding | Result |
|---|---|---|
| Vendored directories (`vendor`, `third_party`, `node_modules`, minified files) | None tracked. | PASS |
| Python code | The shipped utilities and CI use the standard library only. The only non-standard-library modules imported are `jsonschema` and `referencing`, in one optional cross-check test that skips when they are absent (ADR 0005 records not depending on them). Nothing is vendored. | PASS (optional, documented) |
| Rust fixtures | 8 `Cargo.lock` files, none with a registry or git `source` line; manifests declare only path dependencies (inside the same workspace). | PASS |
| Documentation and skills | Third-party sources are cited by name or link. No block quotation of third-party text was found in the research notes; this is a scan, not a line-by-line plagiarism review. | PASS (scan) |
| Test-output fixtures | Files imitating `cargo test` and `nextest` output use generic crate and test names; harness stream samples are documented as written by hand from public documentation (`docs/evaluation/harness.md`). The `test_receipt` fixtures carry no recorded provenance. | NOT_VERIFIED as a stated claim; "synthetic" is inferred from content |
| Embedded licence or copyright text other than `LICENSE` and `NOTICE` | None in tracked files (a search for copyright and SPDX markers outside those two files and documents that discuss them found none). | PASS |

Conclusion: no third-party code or derived text was found that would add an attribution,
a notice or a different licence to redistribute. Absence is established for what the scans
cover; it is not proof that no passage was copied from an unnamed source.

## 4. Per-file header policy

- No tracked source file has a licence or copyright header and none has an SPDX identifier.
  The practice is uniform across file types.
- Apache-2.0 does not require per-file headers; the appendix to the licence suggests one
  as optional boilerplate. The root `LICENSE` and `NOTICE` carry the grant.
- Recommended policy: keep root-level licensing only, and add no headers. A header would
  repeat the unresolved copyright holder in about 85 source files, and any later change of
  wording would need a change to all of them. If the owner prefers SPDX identifiers, add
  `SPDX-License-Identifier: Apache-2.0` only (no holder name) and a checker that enforces
  it. The decision is the owner's; nothing in this change adds headers.
- `scripts/build_publication_tree.py` therefore verifies `LICENSE`, `NOTICE` and the
  community files, not per-file headers.

## 5. Contribution terms, DCO and CLA

- `CONTRIBUTING.md` states that contributions are licensed under Apache-2.0 as section 5
  of the licence provides, with no additional terms. That is the inbound-equals-outbound
  default.
- There is no Developer Certificate of Origin sign-off requirement, no contributor licence
  agreement, and no bot or check enforcing either. No copyright assignment is required of contributors.
- Consequence: the project cannot relicense contributed work without each contributor's
  consent, and there is no recorded assurance that a contributor had the right to
  contribute. Whether to add a DCO or CLA is an owner decision; none is proposed here.

## 6. What is not verified

- Legal ownership of the copyright, and the rights position of material produced with AI
  assistance (the commit history carries a vendor co-author trailer on most commits).
- That no passage is copied from an unnamed third-party source, beyond the scans above.
- Trademark clearance of the project name, or of vendor product names used in documents and
  harness code.
- Provenance of the `test_receipt` fixtures as a recorded claim.
- Licences of any package a user installs when running the optional jsonschema test, and
  of the Rust toolchain or crates a user's own projects use with this guidance.
- The contents of git history, which a fresh repository does not publish; see the history
  audit for its exposure categories.
- Anything outside the files inspected (hosting-platform settings, other repositories).

## Reproducing

```
git ls-files | wc -l
git ls-files '*Cargo.lock' | xargs grep -l '^source'     # expect no output
python3 -I scripts/release_readiness.py                   # gates license, notice, community-files
python3 -I scripts/build_publication_tree.py --commit <sha> --output <new-dir>
```

and compare `LICENSE` with the canonical Apache License 2.0 text after trimming outer
whitespace.
