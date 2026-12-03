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
    file, `.cargo/config(.toml)`, a file under `.github/workflows/` or `.github/actions/`, `.config/nextest.toml`, or lies in a
    proc-macro package or a package with a `links` key,

and a `candidate_scope`: the union of the closures, or the whole workspace with the
widening reasons when any widening fact exists. A path inside the workspace root that
belongs to no member is `kind: workspace_file`; it is listed under `unresolved_paths`
and the scope is marked `complete: false` (never guessed). A path outside the workspace
root is `kind: outside` and also unresolved. Every fact carries `source` and `status`
(observed | inferred | assumed | unknown, as in schemas/common.v1.json).

Usage:
  impact_scope.py --metadata METADATA.json [--checkout-root DIR] (--changed PATH ... | --changed-file FILE)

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

Dependency edges come from the resolve graph united with every member's dependency entries (the
resolve graph omits optional dependencies that no enabled feature turns on). A path dependency that
matches no member makes `candidate_scope.complete` false unless the scope is already the whole workspace.
The root package, when there is one, owns only paths under its src, tests, benches and examples
directories and its target sources; other root files are `workspace_file`. Paths under a custom-build
target's own directory widen the scope; other non-src files of a package with a build script carry an
`unknown` fact.

Symlinks are checked only when the metadata was produced from this checkout: `--checkout-root DIR`
(default: the metadata's workspace root) must have the same real path as that root, and the root
`Cargo.toml` and every member manifest must exist under it as files. Otherwise, and for any path with
a `..` component or an absolute spelling that does not start with the workspace root as written,
the path is unresolved with an `unknown` fact `symlink_check_not_possible`. Content is never compared.

A path with a symlink component below the workspace root is attributed to the member that holds the
link and the member that holds the target (union of both closures); it is always unresolved, with a
`symlink_in_path` fact, because retargeting a link also changes what it pointed at before.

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
TOOL_CONFIG_NAMES = {
    "clippy.toml", ".clippy.toml", "rustfmt.toml", ".rustfmt.toml", "deny.toml", "Cross.toml",
    "Makefile", "makefile", "GNUmakefile", "justfile", "Justfile", ".justfile",
}
ROOT_PACKAGE_DIRS = {"src", "tests", "benches", "examples"}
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
    nonmember_dirs: set[str] = set()
    for pkg in packages:
        if not isinstance(pkg, dict) or not isinstance(pkg.get("id"), str):
            fail("package entry")
        if pkg["id"] not in wanted:
            if pkg.get("source") is None and is_str(pkg.get("manifest_path")):
                nonmember_dirs.add(real(os.path.dirname(pkg["manifest_path"])))
            continue
        name, manifest = pkg.get("name"), pkg.get("manifest_path")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            fail("member name")
        if not is_str(manifest):
            fail("member manifest_path")
        targets = pkg.get("targets", [])
        if not isinstance(targets, list):
            fail("targets")
        proc_macro, build_scripts, target_srcs = False, set(), set()
        for t in targets:
            kinds = t.get("kind") if isinstance(t, dict) else None
            if not isinstance(kinds, list):
                fail("target kind")
            if "proc-macro" in kinds:
                proc_macro = True
            if is_str(t.get("src_path")):
                target_srcs.add(real(t["src_path"]))
                if "custom-build" in kinds:
                    build_scripts.add(real(t["src_path"]))
        members[pkg["id"]] = {
            "name": name,
            "dir": real(os.path.dirname(manifest)),
            "manifest": real(manifest),
            "proc_macro": proc_macro,
            "build_scripts": build_scripts,
            "target_srcs": target_srcs,
            "links": isinstance(pkg.get("links"), str),
            "dependencies": pkg.get("dependencies"),
        }
    if set(members) != wanted:
        fail("a workspace member is missing from packages")
    names = [m["name"] for m in members.values()]
    if len(set(names)) != len(names):
        fail("member names are not unique")
    dependents, unresolved_edges, name_matched = build_edges(meta.get("resolve"), members)
    return {"root": real(root), "raw_root": os.path.normpath(root), "members": members, "dependents": dependents, "nonmember_dirs": nonmember_dirs,
            "unresolved_edges": unresolved_edges, "name_matched_edges": name_matched,
            "edge_source": "cargo_metadata resolve graph united with package dependency entries"}


def build_edges(resolve, members: dict):
    """Return (dependents: member id -> ids of members depending on it, unresolved edges, name-matched edges).

    Edges come from the resolve graph AND from every member's own dependency entries: the resolve
    graph omits optional dependencies that no enabled feature turns on, so it alone can under-report.
    A path dependency that matches no member, or a member whose dependency list is unreadable, is an
    unresolved edge: the closure may be smaller than the truth and the scope says so.
    """
    dependents: dict[str, set[str]] = {i: set() for i in members}
    if isinstance(resolve, dict) and isinstance(resolve.get("nodes"), list):
        for node in resolve["nodes"]:
            if not isinstance(node, dict) or node.get("id") not in members:
                continue
            for dep in node.get("deps") or []:
                if isinstance(dep, dict) and dep.get("pkg") in members:
                    dependents[dep["pkg"]].add(node["id"])
    by_dir = {m["dir"]: i for i, m in members.items()}
    by_name = {m["name"]: i for i, m in members.items()}
    unresolved: list[tuple[str, str]] = []
    name_matched: list[tuple[str, str]] = []
    for ident, m in members.items():
        deps = m["dependencies"]
        if not isinstance(deps, list):
            unresolved.append((m["name"], "?"))
            continue
        for dep in deps:
            if not isinstance(dep, dict):
                unresolved.append((m["name"], "?"))
                continue
            path, dname = dep.get("path"), dep.get("name")
            label = dname if isinstance(dname, str) and NAME.fullmatch(dname) else "?"
            if is_str(path):
                target = by_dir.get(real(path))
                if target is None:
                    unresolved.append((m["name"], label))
                else:
                    dependents[target].add(ident)
            elif isinstance(dname, str) and dname in by_name and by_name[dname] != ident:
                # A registry or git dependency named like a member may be redirected to it by
                # [patch] or [replace]; the edge is kept (a larger scope is the safe error).
                dependents[by_name[dname]].add(ident)
                name_matched.append((m["name"], label))
    return dependents, unresolved, name_matched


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
    if base in TOOL_CONFIG_NAMES:
        reasons.append("tool_config_or_task_runner_file")
    if len(rel_parts) >= 3 and rel_parts[0] == ".github" and rel_parts[1] in ("workflows", "actions"):
        reasons.append("ci_workflow")
    if len(rel_parts) >= 2 and rel_parts[-2] == ".config" and base == "nextest.toml":
        reasons.append("tool_config_or_task_runner_file")
    return reasons


def echo(path: str) -> tuple[str, bool]:
    return (path[:ECHO_CHARS], len(path) > ECHO_CHARS)


def root_package_owns(m: dict, resolved: str, rel_parts: list[str]) -> bool:
    """The package at the workspace root owns only its target directories and target sources."""
    if rel_parts and rel_parts[0] in ROOT_PACKAGE_DIRS:
        return True
    if resolved in m["target_srcs"]:
        return True
    return any(os.path.dirname(t) != m["dir"] and contains(os.path.dirname(t), resolved) for t in m["target_srcs"])


def nested_nonmember(resolved: str, owner_dir: str, model: dict) -> bool:
    """True when a directory between the path and the owning member holds a package that is not a member."""
    member_manifests = {m["manifest"] for m in model["members"].values()}
    d = os.path.dirname(resolved)
    while d != owner_dir and contains(owner_dir, d):
        if d in model["nonmember_dirs"]:
            return True
        manifest = os.path.join(d, "Cargo.toml")
        if os.path.lexists(manifest) and real(manifest) not in member_manifests:
            return True
        d = os.path.dirname(d)
    return False


def find_owner(path: str, model: dict):
    """Member id owning a real-style path inside the workspace root, or None (also None for a nested non-member crate)."""
    root, members = model["root"], model["members"]
    rel_parts = [p for p in os.path.relpath(path, root).split(os.sep) if p not in ("", ".")]
    owner = None
    for ident, m in members.items():
        if contains(m["dir"], path) and (owner is None or len(m["dir"]) > len(members[owner]["dir"])):
            if m["dir"] == root and not root_package_owns(m, path, rel_parts):
                continue
            owner = ident
    if owner is not None and nested_nonmember(path, members[owner]["dir"], model):
        return None, True
    return owner, False


def lexical_parts(raw: str, model: dict):
    """Components of the path relative to the workspace root, without resolving symlinks, or None."""
    norm = os.path.normpath(raw)
    if os.path.isabs(raw):
        for base in (model["root"], model["raw_root"]):
            if contains(base, norm):
                norm = os.path.relpath(norm, base)
                break
        else:
            return None
    parts = [p for p in norm.split(os.sep) if p not in ("", ".")]
    return parts if parts and parts[0] != ".." else None


def checkout_matches(model: dict, checkout: str) -> bool:
    """True when symlinks can be checked: the checkout is the metadata's workspace and holds its manifests.

    Only the root's real path and the existence of the root and member manifests are compared, never content.
    """
    root = model["root"]
    if real(checkout) != root:
        return False
    manifests = [os.path.join(root, "Cargo.toml")] + [m["manifest"] for m in model["members"].values()]
    return all(contains(root, f) and os.path.isfile(f) for f in manifests)


def first_symlink(parts: list[str], root: str):
    """The first path component, from the workspace root down, that is itself a symlink, or None."""
    cur = root
    for part in parts:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return cur
        if not os.path.lexists(cur):
            return None
    return None


def analyse_path(index: int, raw: str, model: dict) -> dict:
    root, members = model["root"], model["members"]
    dependents = model["dependents"]
    text, truncated = echo(raw)
    entry = {"index": index, "path": text, "path_truncated": truncated, "symlink": False,
             "symlink_check_possible": True, "owners": []}
    joined = raw if os.path.isabs(raw) else os.path.join(root, raw)
    resolved = real(joined)
    lex = lexical_parts(raw, model)
    link = first_symlink(lex, root) if lex and model["checks_possible"] else None
    inside = contains(root, resolved)
    if not inside and link is None:
        entry.update(kind="outside", package=None, reverse_closure=[], reverse_closure_count=0,
                     reverse_closure_truncated=False, widening=[])
        entry["facts"] = [fact("outside_workspace_root", True, "path containment", "inferred")]
        parts = resolved.split(os.sep)
        parts = parts[parts.index(".github"):] if ".github" in parts else parts[-3:]
        if set(path_rule_reasons(parts)) & ANCESTOR_REASONS:
            entry["facts"].append(fact(
                "ancestor_config_may_apply", "toolchain, cargo config or workflow files above the workspace root can affect it",
                "path rule", "unknown"))
        return entry
    rel_parts = [p for p in os.path.relpath(resolved, root).split(os.sep) if p not in ("", ".")] if inside else []
    target_owner, nested = find_owner(resolved, model) if inside else (None, False)
    link_owner = find_owner(link, model)[0] if link else None
    if inside and (lex is None or not model["checks_possible"] or ".." in raw.split(os.sep)):
        entry["symlink_check_possible"] = False
    owners = [i for i in dict.fromkeys([link_owner, target_owner]) if i is not None]
    owner = owners[0] if owners else None
    reasons = [(r, "path rule", "observed") for r in path_rule_reasons(rel_parts)]
    if link is not None:
        reasons += [(r, "path rule", "observed") for r in path_rule_reasons(lex) if r not in {x[0] for x in reasons}]
    if resolved in {m["manifest"] for m in members.values()} and not reasons:
        reasons.append(("manifest_or_feature_change", "cargo_metadata manifest_path", "observed"))
    if any(resolved in m["build_scripts"] for m in members.values()):
        reasons.append(("build_script", "cargo_metadata custom-build target", "observed"))
    facts = []
    closure_names: set[str] = set()
    if owner is None:
        entry.update(kind="workspace_file", package=None)
        facts.append(fact("owning_package", None, "cargo_metadata manifest_path containment", "unknown"))
        if nested:
            facts.append(fact("inside_non_member_package_directory", True,
                              "package list or Cargo.toml present in the checkout", "inferred"))
    else:
        entry.update(kind="package", package=members[owner]["name"])
        facts.append(fact("owning_package", members[owner]["name"], "cargo_metadata manifest_path containment", "inferred"))
    if link is not None:
        entry["symlink"] = True
        held = "a member" if target_owner else ("outside the workspace root" if not inside else "no member")
        facts.append(fact("symlink_in_path", {
            "link_held_by": members[link_owner]["name"] if link_owner else None,
            "target_held_by": members[target_owner]["name"] if target_owner else held,
        }, "lstat of the path components below the workspace root", "observed"))
    if not entry["symlink_check_possible"]:
        facts.append(fact("symlink_check_not_possible", "the checkout does not match the metadata (root real path or manifests), or the path has a .. component or cannot be related to the root",
                          "lstat of the path components", "unknown"))
    for own in owners:
        m = members[own]
        closure_names |= {members[i]["name"] for i in closure(own, dependents)}
        entry["owners"].append(m["name"])
        if m["proc_macro"]:
            reasons.append(("proc_macro_package", "cargo_metadata targets", "observed"))
        if m["links"]:
            reasons.append(("links_key_package", "cargo_metadata links", "observed"))
        if m["build_scripts"]:
            where = link if (own == link_owner and link) else resolved
            reasons_dir = [os.path.dirname(b) for b in m["build_scripts"] if os.path.dirname(b) != m["dir"]]
            if any(contains(d, where) for d in reasons_dir):
                reasons.append(("build_script_dir", "cargo_metadata custom-build target directory", "observed"))
            elif not contains(os.path.join(m["dir"], "src"), where):
                facts.append(fact("may_be_build_script_input",
                                  "the package has a build script; files outside src can be its inputs",
                                  "cargo_metadata custom-build target", "unknown"))
    closure_names = sorted(closure_names)
    entry["reverse_closure"] = closure_names[:CLOSURE_LISTED]
    entry["reverse_closure_count"] = len(closure_names)
    entry["reverse_closure_truncated"] = len(closure_names) > CLOSURE_LISTED
    if owners:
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
    unresolved = [e["index"] for e in entries if (e["kind"] != "package" or e["symlink"] or not e["symlink_check_possible"]) and not e["widening"]]
    widened = [e["index"] for e in entries if e["widening"]]
    if reasons:
        packages = all_names
        basis = "whole workspace: widening facts present"
    else:
        by_name = {m["name"]: i for i, m in members.items()}
        union: set[str] = set()
        for e in entries:
            for owner_name in e["owners"]:
                union |= {members[i]["name"] for i in closure(by_name[owner_name], model["dependents"])}
        packages = sorted(union)
        basis = "union of reverse-dependency closures of the owning members"
    unresolved_edges = model["unresolved_edges"]
    complete = not unresolved and (bool(reasons) or not unresolved_edges)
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
            "complete": complete,
            "unresolved_dependency_edge_count": len(unresolved_edges),
            "unresolved_dependency_edges": [f"{a} -> {b}" for a, b in unresolved_edges[:20]],
            "name_matched_edge_count": len(model["name_matched_edges"]),
            "basis": basis,
            "source": "reverse dependency walk and path rules",
            "status": "inferred",
        },
        "limits": [
            "facts only: this output does not say what to run; the repository's own commands and CI are the final gate",
            "doc, public API and ABI changes are not detected here (references/verification-planning.md section 2)",
            "a path outside the workspace root, inside it but in no member (including a non-member crate nested in a member), or in the root package outside its src, tests, benches and examples, is unresolved, never guessed",
            "a path dependency matching no member is an unresolved edge (complete is false); a registry dependency named like a member is kept as an edge in case [patch] or [replace] redirects it",
            "a path with a symlink component below the workspace root is attributed to both the member holding the link and the member holding its target, and is unresolved (complete is false) because a retargeted link also changes what it used to point at",
            "symlinks are detected by lstat of the path components below the workspace root, and only when the checkout matches the metadata: --checkout-root (default: the metadata workspace root) has the same real path as that root and the root Cargo.toml and every member manifest exist there as files; mismatch is detected only by that real path and file existence, never by content, so the metadata must come from this checkout",
            "when symlinks cannot be checked, or a path has a .. component or an absolute spelling that does not start with the workspace root as written, every affected path is unresolved (symlink_check_not_possible)",
            "hard links are not detectable and git does not track them: a changed file hard-linked into another member is attributed only to the path given",
            "nested non-member crates are found from the metadata package list and from Cargo.toml files present in the checkout; without the checkout only the former applies",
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
    parser.add_argument("--checkout-root")
    parser.add_argument("--changed", action="append")
    parser.add_argument("--changed-file")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return (0 if exc.code in (0, None) else 2), None
    paths = read_changed(args)
    data, label = read_regular(args.metadata, MAX_METADATA_BYTES, "metadata file"), "metadata_file"
    model = load_workspace(parse_json(data))
    model["checks_possible"] = checkout_matches(model, args.checkout_root or model["root"])
    entries = [analyse_path(i, p, model) for i, p in enumerate(paths)]
    out = build_output(model, entries, label, model["edge_source"])
    return (0 if out["candidate_scope"]["complete"] else 1), out


def main(argv: list[str]) -> int:
    try:
        code, out = run(argv)
        text = None if out is None else json.dumps(out, indent=2, sort_keys=True) + "\n"
        if text is not None:
            sys.stdout.write(text)
            sys.stdout.flush()
        return code
    except Refused as exc:
        message = f"impact_scope: {exc}"
    except Exception:  # internal failure, including an unwritable stdout, must never look like a result
        message = "impact_scope: internal error"
    try:
        print(message, file=sys.stderr)
    except Exception:
        pass
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
