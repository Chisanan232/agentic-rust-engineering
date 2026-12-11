#!/usr/bin/env python3
"""Read saved `cargo tree` output: duplicates, depth, feature edges, dependency kinds.

Optional, local, read-only, standard library only; no network, no subprocess. It
never runs cargo: you give it the text you saved (a file, or `-` for stdin) and the
exit status you observed, and it prints one JSON report. When you generate the
input yourself, prefer `cargo tree --offline --locked`: without them Cargo may
update Cargo.lock or touch the network, which this tool cannot see or prevent.

Usage:
  cargo_tree_reader.py --input FILE|- [--prefix indent|depth|none] [--exit N]
                       [--command TEXT] [--tool-missing]
                       [--max-items N] [--max-text N] [--max-output-bytes N]
                       [--max-input-bytes N] [--home PATH]...

--prefix names the `cargo tree --prefix` mode the input was saved with (default
indent). With `none` the output has no nesting, so depth, roots and the depth
histogram are reported as null rather than guessed.
--tool-missing records that cargo (or cargo-tree) was unavailable; the input may be
absent or empty and the state is NOT_RUN.

State (a fact reader: it never prints PASS, because reading a tree is not a check):
  PARSED        exit 0, input read in full and newline-terminated, every non-blank
                line recognized, at least one package
  NOT_VERIFIED  something is partial or unproven: no --exit given, input cut at
                --max-input-bytes, last line not newline-terminated, unrecognized
                lines, or the per-report tracking cap reached
  NOT_RUN       --tool-missing
  ERROR         empty input, non-zero --exit, an `error:` line in the input, or no
                recognizable package line
Exit status of this tool: 0 a report was written (read `state`), 2 usage or
environment error with no report.

Facts reported: package lines and distinct name+version pairs; names with more
than one version (duplicates); root count, maximum depth and a depth histogram;
package lines per dependency kind (normal, `[build-dependencies]`,
`[dev-dependencies]` sections); feature edges (`name feature "x"` lines) in total
and per package; `(*)` repeat and `(proc-macro)` markers; source kinds (path,
registry, git) without printing any location; counts of lines this reader could
not recognize with their line numbers only (their text is never echoed).

Bounds: lists show at most --max-items entries (default 20), every text value at
most --max-text characters (default 2000), the whole report at most
--max-output-bytes (default 65536); when it does not fit, caps are scaled down and
`truncation` says so. At most 50000 distinct packages are tracked; over that the
rest are counted as untracked. Input beyond --max-input-bytes (default 33554432)
is not read and the state is NOT_VERIFIED. Lines over 4096 characters are
unrecognized. Nothing is dropped silently: omitted items are counted.

Redaction: every string in the report is passed through the redactor of
cargo_diagnostics.py (home-directory paths, URL credentials, secret-shaped
key=value pairs and token shapes) before it is cut. `redactions` counts
replacements. A scan finds shapes, not every secret.

Evidence: unit tests on synthetic and documentation-shaped input only. No real
`cargo tree` capture was used, so behavior on real output of every Cargo version
is NOT_VERIFIED. Format sources (retrieved 2026-12-11, paraphrased): the Cargo
book `cargo tree` page (indent, depth and none prefixes; `-e` kinds; `--duplicates`;
the `-e features -i` example with `name feature "x"` lines and `(*)` markers).
Section headers are read as flush-left or guide-indented `[dev-dependencies]`,
`[build-dependencies]` and `[dependencies]` lines; that placement is an
assumption from the documentation examples.

By hand, without this tool: run `cargo tree --offline --locked --duplicates` and
read the repeated crate names yourself; report NOT_RUN if cargo is missing.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

FORMAT = "are.cargo-tree/v1"
DEFAULT_MAX_ITEMS = 20
DEFAULT_MAX_TEXT = 2000
DEFAULT_MAX_OUTPUT = 65536
DEFAULT_MAX_INPUT = 32 * 1024 * 1024
MIN_OUTPUT_BYTES = 32
MAX_LINE = 4096
MAX_TRACKED = 50000
MAX_MALFORMED_LISTED = 5
HISTOGRAM_BINS = 32
NAME_CHARS = 64


def load_redaction():
    """Reuse the redaction of the sibling diagnostics reader instead of copying it."""
    path = Path(__file__).resolve().with_name("cargo_diagnostics.py")
    spec = importlib.util.spec_from_file_location("_are_cargo_diagnostics", path)
    if spec is None or spec.loader is None:
        raise OSError("cargo_diagnostics.py is not next to this script")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Guide units are "│   ", "|   " or four spaces; a branch is one of four glyphs.
INDENT_LINE = re.compile(r"((?:[│| ] {3}){0,256})((?:├── |└── |\|-- |`-- )?)(.*)\Z", re.DOTALL)
DEPTH_LINE = re.compile(r"([0-9]{1,4})(.*)\Z", re.DOTALL)
SECTION = re.compile(r"\[(build-|dev-)?dependencies\]\s*\Z")
# Names never start with a digit, which keeps depth-prefixed text ("0name v1") from
# parsing as indent-prefixed text.
PACKAGE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]{0,63}) v([0-9][0-9A-Za-z.+-]{0,63})(.{0,4096})\Z", re.DOTALL)
FEATURE = re.compile(r'([A-Za-z_][A-Za-z0-9_-]{0,63}) feature "([^"\n]{1,128})"(.{0,4096})\Z', re.DOTALL)
TOOL_LINE = re.compile(r"(warning|error)(?:\[[A-Za-z0-9]{1,16}\])?: ")
PATH_SOURCE = re.compile(r"\((?:/|[A-Za-z]:[\\/]|\\\\)")
KINDS = {"": "normal", "build-": "build", "dev-": "dev"}


def iter_lines(data: bytes):
    """Yield what data.split(b"\\n") would, one piece at a time (no list of every line)."""
    pos = 0
    while True:
        end = data.find(b"\n", pos)
        if end < 0:
            yield data[pos:]
            return
        yield data[pos:end]
        pos = end + 1


class Tree:
    def __init__(self, data: bytes, max_input: int, prefix: str) -> None:
        self.prefix = prefix
        self.input_bytes = min(len(data), max_input)
        self.sha256 = hashlib.sha256(data[:max_input]).hexdigest()
        self.capped = len(data) > max_input
        data = data[:max_input]
        self.unterminated = False
        if self.capped:
            data = data[: data.rfind(b"\n") + 1]  # drop the line the cap cut
        elif data and not data.endswith(b"\n"):
            self.unterminated = True
        self.empty = not data.strip()
        self.lines = 0
        self.package_lines = 0
        self.pairs: dict[str, set[str]] = {}
        self.pair_count = 0
        self.untracked = 0
        self.roots = 0
        self.max_depth = 0
        self.histogram: dict[int, int] = {}
        self.sections = {"normal": 0, "build": 0, "dev": 0}
        self.feature_edges = 0
        self.features_by_package: dict[str, int] = {}
        self.repeats = 0
        self.proc_macros = 0
        self.sources = {"path": 0, "registry": 0, "git": 0}
        self.malformed: list[int] = []
        self.malformed_count = 0
        self.tool_errors = 0
        self.tool_warnings = 0
        self._stack: list[tuple[int, str]] = []
        for number, raw in enumerate(iter_lines(data), start=1):
            line = raw.decode("utf-8", "replace").rstrip("\r")
            if line.strip():
                self.lines += 1
                self._line(number, line)

    def _bad(self, number: int) -> None:
        self.malformed_count += 1
        if len(self.malformed) < MAX_MALFORMED_LISTED:
            self.malformed.append(number)

    def _line(self, number: int, line: str) -> None:
        if len(line) > MAX_LINE:
            self._bad(number)
            return
        tool = TOOL_LINE.match(line)
        if tool:
            if tool.group(1) == "error":
                self.tool_errors += 1
            else:
                self.tool_warnings += 1
            return
        if self.prefix == "depth":
            m = DEPTH_LINE.match(line)
            depth, rest = (int(m.group(1)), m.group(2)) if m else (None, "")
        elif self.prefix == "none":
            depth, rest = None, line.lstrip()
        else:
            m = INDENT_LINE.match(line)
            depth, rest = (len(m.group(1)) // 4 + (1 if m.group(2) else 0), m.group(3)) if m else (None, "")
        if self.prefix != "none" and depth is None:
            self._bad(number)
            return
        section = SECTION.match(rest)
        if section:
            if depth is not None:
                self._enter(depth)
                self._stack.append((depth, KINDS[section.group(1) or ""]))
            return
        pkg = PACKAGE.match(rest)
        feat = None if pkg else FEATURE.match(rest)
        if not pkg and not feat:
            self._bad(number)
            return
        kind = "normal"
        if depth is not None:
            self._enter(depth)
            kind = self._stack[-1][1] if self._stack else "normal"
        if feat:
            self.feature_edges += 1
            self._track_feature(feat.group(1))
            return
        self.package_lines += 1
        self.sections[kind] += 1
        self._track(pkg.group(1), pkg.group(2))
        tail = pkg.group(3)
        self.repeats += "(*)" in tail
        self.proc_macros += "(proc-macro)" in tail
        if PATH_SOURCE.search(tail):
            self.sources["path"] += 1
        elif "(registry" in tail or "(sparse+" in tail:
            self.sources["registry"] += 1
        elif "(git+" in tail:
            self.sources["git"] += 1
        if depth is not None:
            self.roots += depth == 0
            self.max_depth = max(self.max_depth, depth)
            self.histogram[depth] = self.histogram.get(depth, 0) + 1

    def _enter(self, depth: int) -> None:
        while self._stack and self._stack[-1][0] >= depth:
            self._stack.pop()

    def _track(self, name: str, version: str) -> None:
        versions = self.pairs.get(name)
        if versions is None:
            if self.pair_count >= MAX_TRACKED:
                self.untracked += 1
                return
            versions = self.pairs[name] = set()
        if version not in versions:
            if self.pair_count >= MAX_TRACKED:
                self.untracked += 1
                return
            versions.add(version)
            self.pair_count += 1

    def _track_feature(self, name: str) -> None:
        if name in self.features_by_package or len(self.features_by_package) < MAX_TRACKED:
            self.features_by_package[name] = self.features_by_package.get(name, 0) + 1
        else:
            self.untracked += 1


def classify(t: Tree, exit_code: int | None, tool_missing: bool) -> tuple[str, str]:
    if tool_missing:
        return "NOT_RUN", "cargo or cargo-tree was reported missing; nothing was read"
    if t.empty:
        return "ERROR", "no output to read"
    if exit_code not in (None, 0):
        return "ERROR", "non-zero exit status: the saved text is not a complete tree"
    if t.tool_errors:
        return "ERROR", "the input contains an error: line from cargo"
    if t.package_lines == 0:
        return "ERROR", "no recognizable package line"
    partial = []
    if exit_code is None:
        partial.append("no exit status given")
    if t.capped:
        partial.append("input cut at --max-input-bytes")
    if t.unterminated:
        partial.append("last line not newline-terminated (possible truncation)")
    if t.malformed_count:
        partial.append("some lines were not recognized")
    if t.untracked:
        partial.append("tracking cap reached")
    if partial:
        return "NOT_VERIFIED", "; ".join(partial)
    return "PARSED", "exit 0, input read in full, every line recognized"


def cut(value, limit: int) -> str:
    text = value if isinstance(value, str) else str(value)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...[truncated {len(text) - limit} chars]"


def build_report(t: Tree, args, caps: dict, state: str, reason: str, red) -> dict:
    items, text = caps["items"], caps["text"]
    dups = sorted((n, sorted(v)) for n, v in t.pairs.items() if len(v) > 1)
    dup_names = sorted(dups, key=lambda d: (-len(d[1]), d[0]))
    shown_dups = dup_names[:items]
    by_pkg = sorted(t.features_by_package.items(), key=lambda kv: (-kv[1], kv[0]))
    flat = t.prefix == "none"
    hist: dict[str, int] | None = None
    if not flat:
        hist = {}
        for depth, n in sorted(t.histogram.items()):
            key = str(depth) if depth < HISTOGRAM_BINS else f"{HISTOGRAM_BINS}+"
            hist[key] = hist.get(key, 0) + n
    return {
        "format": FORMAT,
        "state": state,
        "reason": reason,
        "command": None if args.command is None else red.cut(args.command, text),
        "exit": args.exit,
        "tool_missing": args.tool_missing,
        "prefix": t.prefix,
        "input": {
            "bytes": t.input_bytes,
            "sha256": t.sha256,
            "cut_at_input_cap": t.capped,
            "last_line_unterminated": t.unterminated,
        },
        "lines": t.lines,
        "packages": {
            "lines": t.package_lines,
            "distinct_name_version": t.pair_count,
            "distinct_names": len(t.pairs),
            "untracked": t.untracked,
        },
        "roots": None if flat else t.roots,
        "max_depth": None if flat else t.max_depth,
        "depth_histogram": hist,
        "kinds": dict(t.sections),
        "feature_edges": {
            "count": t.feature_edges,
            "packages": len(by_pkg),
            "top": [{"package": red.cut(n, NAME_CHARS), "edges": c} for n, c in by_pkg[:items]],
            "omitted": max(0, len(by_pkg) - items),
        },
        "markers": {"repeat": t.repeats, "proc_macro": t.proc_macros},
        "sources": dict(t.sources),
        "duplicates": {
            "names": len(dups),
            "list": [
                {
                    "name": red.cut(n, NAME_CHARS),
                    "versions": [red.cut(v, NAME_CHARS) for v in vs[:items]],
                    "versions_omitted": max(0, len(vs) - items),
                }
                for n, vs in shown_dups
            ],
            "omitted": len(dups) - len(shown_dups),
        },
        "malformed_lines": {"count": t.malformed_count, "line_numbers": t.malformed},
        "cargo_messages": {"errors": t.tool_errors, "warnings": t.tool_warnings},
    }


def render(t: Tree, args, state: str, reason: str, homes: list[str], diag) -> str:
    """Scale caps down until the redacted report fits --max-output-bytes."""
    caps = {"items": args.max_items, "text": args.max_text}
    for scale in (1.0, 0.5, 0.25, 0.1, 0.02):
        caps = {"items": max(1, int(args.max_items * scale)), "text": max(40, int(args.max_text * scale))}
        red = diag.Redactor(homes)
        report = build_report(t, args, caps, state, reason, red)
        report["truncation"] = {"caps": caps, "scale": scale, "scaled_to_fit": scale != 1.0}
        report = red.walk(report)
        report["redactions"] = red.count
        out = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if len(out.encode("utf-8")) <= args.max_output_bytes:
            return out
    for minimal in (
        {"format": FORMAT, "state": state, "reason": cut(reason, 120), "truncation": {"scaled_to_fit": True, "note": "--max-output-bytes too small"}},
        {"state": state},
    ):
        out = json.dumps(minimal, sort_keys=True) + "\n"
        if len(out.encode("utf-8")) <= args.max_output_bytes:
            return out
    return ""


def parse_args(argv: list[str]):
    p = argparse.ArgumentParser(prog="cargo_tree_reader.py")
    p.add_argument("--input", default=None, help="saved cargo tree output, or - for stdin")
    p.add_argument("--prefix", choices=("indent", "depth", "none"), default="indent")
    p.add_argument("--exit", type=int, default=None, help="observed exit status of the cargo command")
    p.add_argument("--command", default=None, help="the command that produced the input, echoed redacted")
    p.add_argument("--tool-missing", action="store_true")
    p.add_argument("--max-items", type=int, default=DEFAULT_MAX_ITEMS)
    p.add_argument("--max-text", type=int, default=DEFAULT_MAX_TEXT)
    p.add_argument("--max-output-bytes", type=int, default=DEFAULT_MAX_OUTPUT)
    p.add_argument("--max-input-bytes", type=int, default=DEFAULT_MAX_INPUT)
    p.add_argument("--home", action="append", default=[])
    args = p.parse_args(argv)
    for name in ("max_items", "max_text", "max_input_bytes"):
        if getattr(args, name) < 1:
            p.error(f"--{name.replace('_', '-')} must be positive")
    if args.max_output_bytes < MIN_OUTPUT_BYTES:
        p.error(f"--max-output-bytes must be at least {MIN_OUTPUT_BYTES}")
    if args.exit is not None and not -255 <= args.exit <= 255:
        p.error("--exit must be within -255..255")
    if args.input is None and not args.tool_missing:
        p.error("--input is required unless --tool-missing is given")
    return args


def read_input(path: str, limit: int) -> bytes:
    if path == "-":
        return sys.stdin.buffer.read(limit + 1)
    with open(path, "rb") as fh:
        return fh.read(limit + 1)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        diag = load_redaction()
    except (OSError, ImportError, SyntaxError) as exc:
        print(f"cargo_tree_reader: redaction unavailable: {exc}", file=sys.stderr)
        return 2
    data = b""
    if args.input is not None:
        try:
            data = read_input(args.input, args.max_input_bytes)
        except OSError as exc:
            if not args.tool_missing:
                print(f"cargo_tree_reader: cannot read input: {exc.strerror}", file=sys.stderr)
                return 2
    tree = Tree(data, args.max_input_bytes, args.prefix)
    state, reason = classify(tree, args.exit, args.tool_missing)
    homes = [os.path.expanduser("~"), *args.home]
    sys.stdout.write(render(tree, args, state, reason, homes, diag))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
