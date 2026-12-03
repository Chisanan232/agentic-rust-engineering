#!/usr/bin/env python3
"""Map changed paths to Cargo workspace members and report candidate verification-scope facts.

Optional, local, read-only, standard library only; no network. Reads a `cargo metadata`
JSON file (`--metadata`) and a list of changed paths (`--changed`, repeatable, and/or
`--changed-file`, one path per line) and prints one bounded JSON object
(`format_version` 1) with, per changed path:

  - the owning workspace member (the member whose manifest directory contains the path;
    the deepest one wins; real paths are compared, so symlinked roots are handled),
  - the reverse-dependency closure of affected members (the owner plus every member that
    depends on it, directly or transitively, over normal, build AND dev edges; all three
    are stated in `edges_considered`),
  - widening facts when the path is a Cargo.toml, Cargo.lock, build script, rust-toolchain
    file, `.cargo/config(.toml)`, a file under `.github/workflows/`, or lies in a
    proc-macro package or a package with a `links` key,

and a `candidate_scope`: the union of the closures, or the whole workspace with the
widening reasons when any widening fact exists. A path inside the workspace root that
belongs to no member is `kind: workspace_file`; it is listed under `unresolved_paths`
and the scope is marked `complete: false` (never guessed). A path outside the workspace
root is `kind: outside` and also unresolved. Every fact carries `source` and `status`
(observed | inferred | assumed | unknown, as in schemas/common.v1.json).

Usage:
  impact_scope.py --metadata METADATA.json (--changed PATH ... | --changed-file FILE)

Relative paths are relative to the workspace root recorded in the metadata (strip your
VCS prefix first when the workspace is in a subdirectory, or pass absolute paths).
The script never runs cargo. Produce the metadata yourself, in a checkout you trust (cargo
honours the checkout's toolchain and config files, which can run code):
`cargo metadata --offline --locked --format-version 1 > metadata.json`.

Exit codes: 0 the scope was computed and every changed path resolved to a member or to a
widening fact; 1 the scope was printed but at least one path is unresolved (unknown or
outside); 2 usage or invalid input (unreadable, symlinked or oversized input, malformed
or deeply nested JSON, metadata without the fields read here, a path with a NUL byte),
and any internal failure (message on stderr, nothing on stdout).

Bounds: inputs are refused over 64 MiB (metadata) or 4 MiB (changed-file), more than 500
changed paths, a path over 4096 characters, more than 2000 workspace members. Echoed paths
are cut at 160 characters (`path_truncated`); a per-path closure lists at most 25 names
(`reverse_closure_count` is exact). Path text is data and is never interpreted.

This is facts-only. It does not say what to run, it never reads CI configuration, and the
final gate stays whatever the repository defines. What it does NOT prove: that the metadata
matches the checkout, that a path is really compiled (cfg, excluded or generated files),
that a doc, public-API or ABI change is absent (see references/verification-planning.md
section 2), or that a dependency outside the workspace did not change. Member names are
assumed unique. Cargo's case-insensitive filesystems are not modelled.

By-hand fallback: run `cargo metadata --format-version 1`, find the member whose directory
contains each changed file, collect every member that depends on it (any kind) transitively,
and widen to the whole workspace for the files listed above
(references/verification-planning.md section 5).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys

FORMAT_VERSION = 1
MAX_METADATA_BYTES = 64 * 1024 * 1024
MAX_LIST_BYTES = 4 * 1024 * 1024
MAX_PATHS = 500
MAX_PATH_CHARS = 4096
MAX_MEMBERS = 2000
MAX_PACKAGES = 50000
ECHO_CHARS = 160
CLOSURE_LISTED = 25
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
EDGES = ("normal", "build", "dev")
CONFIG_NAMES = {"config", "config.toml"}
TOOLCHAIN_NAMES = {"rust-toolchain", "rust-toolchain.toml"}
ANCESTOR_REASONS = {"toolchain_file", "cargo_config", "ci_workflow"}


class Refused(Exception):
    """Usage or invalid input: exit 2."""


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _bad_const(_):
    raise ValueError("non-finite number")


def read_regular(path: str, limit: int, what: str) -> bytes:
    """Read a regular, non-symlink file of at most `limit` bytes."""
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise Refused(f"{what} must be a regular file, not a symlink or special file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as fh:
            data = fh.read(limit + 1)
    except OSError as exc:
        raise Refused(f"cannot read {what}: {exc.strerror}") from None
    if len(data) > limit:
        raise Refused(f"{what} exceeds {limit} bytes")
    return data


def parse_json(data: bytes):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_no_dups, parse_constant=_bad_const)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise Refused("metadata is not valid JSON (UTF-8, no duplicate keys, bounded nesting)") from None


def is_str(v, limit=MAX_PATH_CHARS) -> bool:
    return isinstance(v, str) and 0 < len(v) <= limit and "\x00" not in v


def real(path: str) -> str:
    return os.path.realpath(path)


def contains(directory: str, path: str) -> bool:
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def load_workspace(meta) -> dict:
    """Validate the fields read here and return the member model (real paths, names, edges)."""
    def fail(what):
        raise Refused(f"metadata is not usable: {what}")

    if not isinstance(meta, dict):
        fail("not an object")
    root, packages, member_ids = meta.get("workspace_root"), meta.get("packages"), meta.get("workspace_members")
    if not is_str(root):
        fail("workspace_root")
    if not isinstance(packages, list) or len(packages) > MAX_PACKAGES:
        fail("packages")
    if not isinstance(member_ids, list) or not member_ids or len(member_ids) > MAX_MEMBERS:
        fail("workspace_members")
    if not all(isinstance(m, str) for m in member_ids):
        fail("workspace_members entries")
    wanted = set(member_ids)
    members: dict[str, dict] = {}
    for pkg in packages:
        if not isinstance(pkg, dict) or not isinstance(pkg.get("id"), str):
            fail("package entry")
        if pkg["id"] not in wanted:
            continue
        name, manifest = pkg.get("name"), pkg.get("manifest_path")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            fail("member name")
        if not is_str(manifest):
            fail("member manifest_path")
        targets = pkg.get("targets", [])
        if not isinstance(targets, list):
            fail("targets")
        proc_macro, build_scripts = False, set()
        for t in targets:
            kinds = t.get("kind") if isinstance(t, dict) else None
            if not isinstance(kinds, list):
                fail("target kind")
            if "proc-macro" in kinds:
                proc_macro = True
            if "custom-build" in kinds and is_str(t.get("src_path")):
                build_scripts.add(real(t["src_path"]))
        members[pkg["id"]] = {
            "name": name,
            "dir": real(os.path.dirname(manifest)),
            "manifest": real(manifest),
            "proc_macro": proc_macro,
            "build_scripts": build_scripts,
            "links": isinstance(pkg.get("links"), str),
            "dependencies": pkg.get("dependencies"),
        }
    if set(members) != wanted:
        fail("a workspace member is missing from packages")
    names = [m["name"] for m in members.values()]
    if len(set(names)) != len(names):
        fail("member names are not unique")
    dependents, edge_source = build_edges(meta.get("resolve"), members)
    return {"root": real(root), "members": members, "dependents": dependents, "edge_source": edge_source}


def build_edges(resolve, members: dict) -> tuple[dict[str, set[str]], str]:
    """Return (dependents map: member id -> ids of members depending on it, source label)."""
    dependents: dict[str, set[str]] = {i: set() for i in members}
    if isinstance(resolve, dict) and isinstance(resolve.get("nodes"), list):
        for node in resolve["nodes"]:
            if not isinstance(node, dict) or node.get("id") not in members:
                continue
            for dep in node.get("deps") or []:
                if isinstance(dep, dict) and dep.get("pkg") in members:
                    dependents[dep["pkg"]].add(node["id"])
        return dependents, "cargo_metadata resolve graph"
    by_dir = {m["dir"]: i for i, m in members.items()}
    for ident, m in members.items():
        deps = m["dependencies"]
        if not isinstance(deps, list):
            raise Refused("metadata is not usable: dependencies")
        for dep in deps:
            path = dep.get("path") if isinstance(dep, dict) else None
            target = by_dir.get(real(path)) if is_str(path) else None
            if target is not None:
                dependents[target].add(ident)
    return dependents, "cargo_metadata package dependencies (no resolve graph)"


def closure(start: str, dependents: dict[str, set[str]]) -> set[str]:
    seen, stack = {start}, [start]
    while stack:
        for nxt in dependents.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def fact(name, value, source, status):
    return {"fact": name, "value": value, "source": source, "status": status}


def path_rule_reasons(rel_parts: list[str]) -> list[str]:
    """Widening reasons decided from the path text alone (relative to the workspace root)."""
    base = rel_parts[-1] if rel_parts else ""
    reasons = []
    if base == "Cargo.toml":
        reasons.append("manifest_or_feature_change")
    if base == "Cargo.lock":
        reasons.append("lock_file_change")
    if base == "build.rs":
        reasons.append("build_script")
    if base in TOOLCHAIN_NAMES:
        reasons.append("toolchain_file")
    if len(rel_parts) >= 2 and rel_parts[-2] == ".cargo" and base in CONFIG_NAMES:
        reasons.append("cargo_config")
    if len(rel_parts) >= 3 and rel_parts[0] == ".github" and rel_parts[1] == "workflows":
        reasons.append("ci_workflow")
    return reasons


def echo(path: str) -> tuple[str, bool]:
    return (path[:ECHO_CHARS], len(path) > ECHO_CHARS)


def analyse_path(index: int, raw: str, model: dict) -> dict:
    root, members = model["root"], model["members"]
    dependents = model["dependents"]
    text, truncated = echo(raw)
    entry = {"index": index, "path": text, "path_truncated": truncated}
    joined = raw if os.path.isabs(raw) else os.path.join(root, raw)
    resolved = real(joined)
    if not contains(root, resolved):
        entry.update(kind="outside", package=None, reverse_closure=[], reverse_closure_count=0,
                     reverse_closure_truncated=False, widening=[])
        entry["facts"] = [fact("outside_workspace_root", True, "path containment", "inferred")]
        if set(path_rule_reasons(resolved.split(os.sep)[-3:])) & ANCESTOR_REASONS:
            entry["facts"].append(fact(
                "ancestor_config_may_apply", "toolchain, cargo config or workflow files above the workspace root can affect it",
                "path rule", "unknown"))
        return entry
    rel_parts = [p for p in os.path.relpath(resolved, root).split(os.sep) if p not in ("", ".")]
    owner = None
    for ident, m in members.items():
        if contains(m["dir"], resolved) and (owner is None or len(m["dir"]) > len(members[owner]["dir"])):
            owner = ident
    reasons = [(r, "path rule", "observed") for r in path_rule_reasons(rel_parts)]
    if resolved in {m["manifest"] for m in members.values()} and not reasons:
        reasons.append(("manifest_or_feature_change", "cargo_metadata manifest_path", "observed"))
    if any(resolved in m["build_scripts"] for m in members.values()):
        reasons.append(("build_script", "cargo_metadata custom-build target", "observed"))
    facts = []
    closure_names: list[str] = []
    if owner is None:
        entry.update(kind="workspace_file", package=None)
        facts.append(fact("owning_package", None, "cargo_metadata manifest_path containment", "unknown"))
    else:
        m = members[owner]
        entry.update(kind="package", package=m["name"])
        facts.append(fact("owning_package", m["name"], "cargo_metadata manifest_path containment", "inferred"))
        closure_names = sorted(members[i]["name"] for i in closure(owner, dependents))
        if m["proc_macro"]:
            reasons.append(("proc_macro_package", "cargo_metadata targets", "observed"))
        if m["links"]:
            reasons.append(("links_key_package", "cargo_metadata links", "observed"))
    entry["reverse_closure"] = closure_names[:CLOSURE_LISTED]
    entry["reverse_closure_count"] = len(closure_names)
    entry["reverse_closure_truncated"] = len(closure_names) > CLOSURE_LISTED
    if owner is not None:
        facts.append(fact("reverse_closure_count", len(closure_names),
                          "reverse dependency walk over normal, build and dev edges", "inferred"))
    for code, source, status in dict.fromkeys(reasons):
        facts.append(fact("widens_scope_to_whole_workspace", code, source, status))
    entry["widening"] = sorted({r[0] for r in reasons})
    entry["facts"] = facts
    return entry


def build_output(model: dict, entries: list[dict], metadata_source: str, edge_source: str) -> dict:
    members = model["members"]
    all_names = sorted(m["name"] for m in members.values())
    reasons = sorted({r for e in entries for r in e["widening"]})
    unresolved = [e["index"] for e in entries if e["kind"] != "package" and not e["widening"]]
    widened = [e["index"] for e in entries if e["widening"]]
    if reasons:
        packages = all_names
        basis = "whole workspace: widening facts present"
    else:
        by_name = {m["name"]: i for i, m in members.items()}
        union: set[str] = set()
        for e in entries:
            if e["package"] is not None:
                union |= {members[i]["name"] for i in closure(by_name[e["package"]], model["dependents"])}
        packages = sorted(union)
        basis = "union of reverse-dependency closures of the owning members"
    return {
        "format_version": FORMAT_VERSION,
        "tool": "impact_scope",
        "metadata_source": {"value": metadata_source, "status": "observed"},
        "edges_considered": {"value": list(EDGES), "source": edge_source, "status": "observed"},
        "workspace_member_count": len(all_names),
        "changed_path_count": len(entries),
        "paths": entries,
        "candidate_scope": {
            "whole_workspace": bool(reasons),
            "packages": packages,
            "packages_count": len(packages),
            "widening_reasons": reasons,
            "widening_path_indexes": widened,
            "unresolved_path_indexes": unresolved,
            "complete": not unresolved,
            "basis": basis,
            "source": "reverse dependency walk and path rules",
            "status": "inferred",
        },
        "limits": [
            "facts only: this output does not say what to run; the repository's own commands and CI are the final gate",
            "doc, public API and ABI changes are not detected here (references/verification-planning.md section 2)",
            "a path outside the workspace root, or inside it but in no member, is unresolved, never guessed",
        ],
    }


def read_changed(args) -> list[str]:
    paths = list(args.changed or [])
    if args.changed_file:
        text = read_regular(args.changed_file, MAX_LIST_BYTES, "changed-file").decode("utf-8", "replace")
        paths += [ln.rstrip("\r") for ln in text.split("\n") if ln.rstrip("\r") != ""]
    if not paths:
        raise Refused("give at least one changed path (--changed or --changed-file)")
    if len(paths) > MAX_PATHS:
        raise Refused(f"more than {MAX_PATHS} changed paths")
    for p in paths:
        if "\x00" in p or len(p) > MAX_PATH_CHARS:
            raise Refused("a changed path contains NUL or is too long")
    return paths


def run(argv: list[str]) -> tuple[int, dict | None]:
    parser = argparse.ArgumentParser(prog="impact_scope.py", add_help=True)
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--changed", action="append")
    parser.add_argument("--changed-file")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return (0 if exc.code in (0, None) else 2), None
    paths = read_changed(args)
    data, label = read_regular(args.metadata, MAX_METADATA_BYTES, "metadata file"), "metadata_file"
    model = load_workspace(parse_json(data))
    entries = [analyse_path(i, p, model) for i, p in enumerate(paths)]
    out = build_output(model, entries, label, model["edge_source"])
    return (0 if out["candidate_scope"]["complete"] else 1), out


def main(argv: list[str]) -> int:
    try:
        code, out = run(argv)
    except Refused as exc:
        print(f"impact_scope: {exc}", file=sys.stderr)
        return 2
    except Exception:  # internal failure must never look like a clean result
        print("impact_scope: internal error", file=sys.stderr)
        return 2
    if out is not None:
        json.dump(out, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
