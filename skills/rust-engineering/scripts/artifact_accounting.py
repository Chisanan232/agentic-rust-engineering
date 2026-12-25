#!/usr/bin/env python3
"""Read-only accounting of how many bytes build artifact directories hold.

Optional, local, read-only, standard library only; no network, no subprocess. It
walks each directory you name and prints one JSON report of sizes and counts. It
never deletes, moves, creates or changes anything, never follows a symlink, never
crosses onto another filesystem, and never prints an absolute path (you name each
directory with a label and the report uses the label).

Usage:
  artifact_accounting.py --dir LABEL=PATH [--dir LABEL=PATH]...
                         [--max-entries N] [--top K]

LABEL is 1 to 64 characters from [A-Za-z0-9._-], starting with a letter, digit or
underscore, and unique. At most 32 directories. --max-entries bounds how many
directory entries are visited per directory (default 200000, at most 2000000);
--top is how many of the largest first-level children to list (default 5, at most 20).

Per directory, `state` is:
  OBSERVED      the walk finished and every entry was read
  NOT_VERIFIED  the numbers are a lower bound: the walk stopped at --max-entries, an
                entry or directory could not be read, or a subdirectory on another
                filesystem was skipped (see `completeness`)
  ERROR         the path is missing, is not a directory, is itself a symlink, or
                cannot be read; no sizes are reported
This is a fact reader: it never prints PASS, and it makes no claim about whether the
bytes are needed, reclaimable or safe to remove. Deciding that, and deleting anything,
is outside this tool.

Counting rules: `apparent_bytes` sums regular-file sizes; `allocated_bytes` sums the
blocks the filesystem reports (null where the platform does not report them, with
`allocated_supported` false); a file with several hard links is counted once per
inode, and the extra links are counted in `hardlink_duplicates`; symlinks are counted
but never followed or sized; device files, fifos and other special files are counted in `other_files`.
`overlaps` lists label pairs where one directory is inside the other (or the same),
because adding their sizes would count the same bytes twice (a shared target
directory attributed to several agents is the usual cause).

Exit status of this tool: 0 a report was written (read each `state`), 2 usage error
with no report.

Does NOT prove: that nothing changed while it walked (files can be added or removed
during the walk), that sizes match what `du` or a quota system reports, or anything
about processes using the directory.
By-hand fallback: `du -sk` on each directory, and say it counts hard links and
filesystems by its own rules.
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import time

FORMAT = "are.artifact-accounting/v1"
LABEL_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}\Z")
NAME_RE = re.compile(r"[A-Za-z0-9._+@-]{1,80}\Z")
MAX_DIRS = 32
DEFAULT_ENTRIES, HARD_ENTRIES = 200_000, 2_000_000
DEFAULT_TOP, HARD_TOP = 5, 20
HAS_BLOCKS = hasattr(os.stat_result, "st_blocks")


class UsageError(Exception):
    pass


def parse_args(argv: list[str]) -> tuple[list[tuple[str, str]], int, int]:
    dirs: list[tuple[str, str]] = []
    max_entries, top = DEFAULT_ENTRIES, DEFAULT_TOP
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--dir", "--max-entries", "--top"):
            if i + 1 >= len(argv):
                raise UsageError(f"{arg} needs a value")
            value = argv[i + 1]
            i += 2
            if arg == "--dir":
                label, sep, path = value.partition("=")
                if not sep or not path or not LABEL_RE.match(label):
                    raise UsageError("--dir needs LABEL=PATH with a safe label")
                if "\x00" in path:
                    raise UsageError("a path contains a NUL byte")
                dirs.append((label, path))
            else:
                try:
                    number = int(value)
                except ValueError:
                    raise UsageError(f"{arg} needs an integer") from None
                if arg == "--max-entries":
                    if not 1 <= number <= HARD_ENTRIES:
                        raise UsageError(f"--max-entries must be 1..{HARD_ENTRIES}")
                    max_entries = number
                else:
                    if not 0 <= number <= HARD_TOP:
                        raise UsageError(f"--top must be 0..{HARD_TOP}")
                    top = number
        else:
            raise UsageError(f"unknown argument {arg!r}")
    if not dirs:
        raise UsageError("at least one --dir LABEL=PATH is required")
    if len(dirs) > MAX_DIRS:
        raise UsageError(f"at most {MAX_DIRS} directories")
    labels = [label for label, _ in dirs]
    if len(set(labels)) != len(labels):
        raise UsageError("labels must be unique")
    return dirs, max_entries, top


def error_entry(label: str, reason: str) -> dict:
    return {"label": label, "state": "ERROR", "reason": reason}


def account(label: str, path: str, max_entries: int, top: int) -> dict:
    # a trailing separator or `/.` would make lstat resolve a symlinked root, so strip them first
    seps = os.sep + (os.altsep or "")
    path = path.rstrip(seps) or os.sep
    while len(path) > 1 and path.endswith(os.sep + "."):
        path = path[:-2].rstrip(seps) or os.sep
    try:
        root = os.lstat(path)
    except FileNotFoundError:
        return error_entry(label, "missing")
    except OSError:
        return error_entry(label, "unreadable")
    if stat.S_ISLNK(root.st_mode):
        return error_entry(label, "path_is_symlink")
    if not stat.S_ISDIR(root.st_mode):
        return error_entry(label, "not_a_directory")
    seen_inodes: set[tuple[int, int]] = set()
    child_bytes: dict[str, int] = {}
    totals = {"apparent_bytes": 0, "allocated_bytes": 0, "files": 0, "directories": 0, "symlinks": 0,
              "other_files": 0, "hardlink_duplicates": 0}
    skipped_other_device = unreadable = 0
    visited = 0
    truncated = False
    stack: list[tuple[str, str | None]] = [(path, None)]
    while stack and not truncated:
        current, first = stack.pop()
        try:
            it = os.scandir(current)
        except OSError:
            if current == path:
                return error_entry(label, "unreadable")
            unreadable += 1
            continue
        with it:
            while True:
                try:
                    entry = next(it)
                except StopIteration:
                    break
                except OSError:
                    unreadable += 1
                    break
                visited += 1
                if visited > max_entries:
                    truncated = True
                    break
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    unreadable += 1
                    continue
                top_key = first if first is not None else entry.name
                if stat.S_ISLNK(st.st_mode):
                    totals["symlinks"] += 1
                elif stat.S_ISDIR(st.st_mode):
                    if st.st_dev != root.st_dev:
                        skipped_other_device += 1
                    else:
                        totals["directories"] += 1
                        stack.append((entry.path, top_key))
                elif stat.S_ISREG(st.st_mode):
                    if st.st_nlink > 1:
                        key = (st.st_dev, st.st_ino)
                        if key in seen_inodes:
                            totals["hardlink_duplicates"] += 1
                            continue
                        seen_inodes.add(key)
                    totals["files"] += 1
                    totals["apparent_bytes"] += st.st_size
                    if HAS_BLOCKS:
                        totals["allocated_bytes"] += st.st_blocks * 512
                    child_bytes[top_key] = child_bytes.get(top_key, 0) + st.st_size
                else:
                    totals["other_files"] += 1
    complete = not truncated and not unreadable and not skipped_other_device
    largest = []
    for index, (name, size) in enumerate(sorted(child_bytes.items(), key=lambda kv: (-kv[1], kv[0]))[:top]):
        largest.append({"name": name if NAME_RE.match(name) else f"<name withheld #{index}>", "apparent_bytes": size})
    result = {"label": label, "state": "OBSERVED" if complete else "NOT_VERIFIED", **totals,
              "allocated_supported": HAS_BLOCKS,
              "completeness": {"entries_visited": min(visited, max_entries), "stopped_at_max_entries": truncated,
                               "unreadable": unreadable, "skipped_other_filesystem_directories": skipped_other_device},
              "largest_first_level": largest}
    if not HAS_BLOCKS:
        result["allocated_bytes"] = None
    return result


def overlaps(dirs: list[tuple[str, str]]) -> list[list[str]]:
    resolved = []
    for label, path in dirs:
        try:
            resolved.append((label, os.path.realpath(path)))
        except (OSError, ValueError):
            continue
    pairs: list[list[str]] = []
    for i, (a, pa) in enumerate(resolved):
        for b, pb in resolved[i + 1:]:
            try:
                common = os.path.commonpath([pa, pb])
            except ValueError:
                continue
            if common in (pa, pb):
                pairs.append([a, b])
    return pairs


def main(argv: list[str]) -> int:
    try:
        dirs, max_entries, top = parse_args(argv)
    except UsageError as exc:
        print(f"artifact_accounting: {exc}", file=sys.stderr)
        return 2
    report = {
        "format": FORMAT,
        "read_only": True,
        "observed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "limits": {"max_entries": max_entries, "top": top},
        "directories": [account(label, path, max_entries, top) for label, path in dirs],
        "overlaps": overlaps(dirs),
        "caveats": ["sizes are read during a walk and can change while it runs",
                    "no claim about what is needed, reclaimable or safe to remove",
                    "a pair in overlaps would be double counted if its sizes were added"],
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
