#!/usr/bin/env python3
"""Read a saved Cargo unit graph; build timings (durations) stay NOT_VERIFIED.

Optional, local, read-only, standard library only; no network, no subprocess. It
never runs cargo: you give it saved text (a file, or `-` for stdin) and the exit
status you observed, and it prints one JSON report.

Why this is not a timings parser: the Cargo book says the `--timings` report
`cargo-timing.html` is "suitable for human consumption only" and provides no
machine-readable timing data, and the unstable machine-readable `--timings=json`
was removed in 1.94 nightly. There is no documented machine format for durations,
and no real capture was available, so this tool reads none and guesses none. What
it reads is the documented unit graph (`cargo +nightly build --unit-graph
-Z unstable-options`, nothing is built), which holds no durations but shows what
a build would compile: units by mode, target kind and profile, dependency edges,
and units built more than once with different features.

Usage:
  cargo_timings_reader.py --input FILE|- [--exit N] [--command TEXT]
                          [--tool-missing] [--max-items N] [--max-text N]
                          [--max-output-bytes N] [--max-input-bytes N] [--home PATH]...

Input kinds (decided from the content, not the file name):
  unit-graph JSON   one JSON object with integer `version`, a `units` array and a
                    `roots` array; read as described below
  timings HTML      starts with an HTML doctype or `<html`; NOT parsed. State
                    NOT_VERIFIED, with only its size and sha256, never a duration
  anything else     ERROR

State (a fact reader: it never prints PASS):
  PARSED        exit 0, a unit graph of `version` 1 read in full, every unit and
                every dependency index valid, at least one unit
  NOT_VERIFIED  HTML report (never parsed); no --exit given; unit-graph `version`
                other than 1; units or dependency indices this reader could not
                use
  NOT_RUN       --tool-missing (input may be absent or empty)
  ERROR         empty input, non-zero --exit, input over --max-input-bytes (JSON
                cannot be read in part), invalid or truncated JSON, an object with a repeated key, a JSON value
                that is not a unit graph
`durations` is always present and always `{"available": false, "state":
"NOT_VERIFIED"}`: PARSED never speaks for timing.
Exit status of this tool: 0 a report was written (read `state`), 2 usage or
environment error with no report.

Unit-graph fields read, from the Cargo book unstable-features page (retrieved
2026-12-11, paraphrased; it shows the structure but no real output): `version`;
`units[]` with `pkg_id` (opaque string), `target` (`name`, `kind`), `profile`
(`name`, `opt_level`), `platform` (null means host), `mode` (build, check, test,
doc, doctest, run-custom-build), `features`, `is_std`, `dependencies[]` (`index`
into `units`); and `roots[]` (indices into `units`). Other fields are ignored.
A unit missing a field this reader needs is counted as unusable, not guessed.
`src_path` is never printed and `path+file://` locations in `pkg_id` are replaced.

Bounds: lists show at most --max-items entries (default 20), every text value at
most --max-text characters (default 2000), the whole report at most
--max-output-bytes (default 65536); when it does not fit, caps are scaled down and
`truncation` says so. Distinct mode, kind, profile and platform names are capped at 20 each
(the rest count under "(other)"); each name is redacted, then cut to 64 characters, for display. Input over --max-input-bytes (default 33554432)
is ERROR. Redaction uses the redactor of cargo_diagnostics.py before any cut.

Evidence: unit tests on synthetic input shaped from the documentation only; no
real `--unit-graph` capture. Behavior on real output is NOT_VERIFIED.

By hand, without this tool: read the `Finished` line and the wall-clock time you
measured yourself, and report build duration as NOT_VERIFIED when you did not.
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

FORMAT = "are.cargo-unit-graph/v1"
DEFAULT_MAX_ITEMS = 20
DEFAULT_MAX_TEXT = 2000
DEFAULT_MAX_OUTPUT = 65536
DEFAULT_MAX_INPUT = 32 * 1024 * 1024
MIN_OUTPUT_BYTES = 32
NAME_CHARS = 64
MAX_TRACKED = 50000
LOCATION = re.compile(r"path\+file://[^\s)#]{0,2048}")
DURATIONS = {"available": False, "state": "NOT_VERIFIED", "note": "no documented machine-readable timing format; HTML report is human-only"}


def load_redaction():
    """Reuse the redaction of the sibling diagnostics reader instead of copying it."""
    path = Path(__file__).resolve().with_name("cargo_diagnostics.py")
    spec = importlib.util.spec_from_file_location("_are_cargo_diagnostics", path)
    if spec is None or spec.loader is None:
        raise OSError("cargo_diagnostics.py is not next to this script")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bump(counter: dict, key: str, limit: int = 20) -> None:
    if key not in counter and len(counter) >= limit:
        key = "(other)"
    counter[key] = counter.get(key, 0) + 1


def cut(value, limit: int) -> str:
    text = value if isinstance(value, str) else str(value)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...[truncated {len(text) - limit} chars]"


class DuplicateKey(ValueError):
    pass


def reject_duplicate_keys(pairs: list) -> dict:
    """A JSON object with a repeated key reads differently in different parsers."""
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise DuplicateKey("duplicate key")
    return dict(pairs)


def is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class Graph:
    def __init__(self, data: bytes, max_input: int) -> None:
        self.input_bytes = min(len(data), max_input)
        self.sha256 = hashlib.sha256(data[:max_input]).hexdigest()
        self.over_cap = len(data) > max_input
        self.empty = not data.strip()
        self.kind = "none"
        self.error: str | None = None
        self.version: int | None = None
        self.units = 0
        self.unusable = 0
        self.bad_indices = 0
        self.roots = 0
        self.edges = 0
        self.std_units = 0
        self.feature_units = 0
        self.by_mode: dict[str, int] = {}
        self.by_target_kind: dict[str, int] = {}
        self.by_profile: dict[str, int] = {}
        self.by_platform: dict[str, int] = {}
        self.multiply: list[tuple[str, int]] = []
        self.multiply_count = 0
        if self.over_cap or self.empty:
            return
        head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if head.startswith((b"<!doctype html", b"<html")):
            self.kind = "html"
            return
        try:
            doc = json.loads(data.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
        except DuplicateKey:
            self.error = "JSON repeats an object key; parsers disagree on which value wins, so nothing was read"
            return
        except (UnicodeDecodeError, ValueError, RecursionError):
            self.error = "input is not valid JSON (truncated, or neither a unit graph nor an HTML report)"
            return
        units = doc.get("units") if isinstance(doc, dict) else None
        roots = doc.get("roots") if isinstance(doc, dict) else None
        if not isinstance(units, list) or not isinstance(roots, list) or not is_int(doc.get("version")):
            self.error = "JSON is not a unit graph (needs integer version, units array and roots array)"
            return
        self.kind = "unit-graph"
        self.version = doc["version"]
        self._read(units, roots)

    def _read(self, units: list, roots: list) -> None:
        self.units = len(units)
        self.roots = len(roots)
        self.bad_indices += sum(1 for r in roots if not is_int(r) or not 0 <= r < len(units))
        builds: dict[tuple, set] = {}
        for unit in units:
            ok = self._unit(unit, len(units), builds)
            self.unusable += not ok
        grouped = sorted(((key[0], len(variants)) for key, variants in builds.items() if len(variants) > 1), key=lambda kv: (-kv[1], kv[0]))
        self.multiply_count = len(grouped)
        self.multiply = grouped

    def _unit(self, unit, size: int, builds: dict) -> bool:
        target = unit.get("target") if isinstance(unit, dict) else None
        profile = unit.get("profile") if isinstance(unit, dict) else None
        kinds = target.get("kind") if isinstance(target, dict) else None
        features = unit.get("features") if isinstance(unit, dict) else None
        deps = unit.get("dependencies") if isinstance(unit, dict) else None
        if not (
            isinstance(unit, dict)
            and isinstance(unit.get("pkg_id"), str)
            and isinstance(unit.get("mode"), str)
            and isinstance(target, dict)
            and isinstance(target.get("name"), str)
            and isinstance(kinds, list)
            and all(isinstance(k, str) for k in kinds)
            and isinstance(features, list)
            and all(isinstance(f, str) for f in features)
            and isinstance(deps, list)
        ):
            return False
        bump(self.by_mode, unit["mode"])
        bump(self.by_target_kind, "+".join(kinds) or "(none)")
        pname = profile.get("name") if isinstance(profile, dict) else None
        bump(self.by_profile, pname if isinstance(pname, str) else "(missing)")
        platform = unit.get("platform")
        bump(self.by_platform, platform if isinstance(platform, str) else "host")
        self.std_units += unit.get("is_std") is True
        self.feature_units += bool(features)
        for dep in deps:
            index = dep.get("index") if isinstance(dep, dict) else None
            if is_int(index) and 0 <= index < size:
                self.edges += 1
            else:
                self.bad_indices += 1
        key = (unit["pkg_id"], target["name"], tuple(kinds), unit["mode"], platform if isinstance(platform, str) else None)
        if key in builds or len(builds) < MAX_TRACKED:
            builds.setdefault(key, set()).add(tuple(sorted(features)))
        return True


def classify(g: Graph, exit_code: int | None, tool_missing: bool) -> tuple[str, str]:
    if tool_missing:
        return "NOT_RUN", "cargo was reported missing; nothing was read"
    if g.empty:
        return "ERROR", "no output to read"
    if exit_code not in (None, 0):
        return "ERROR", "non-zero exit status: the saved text is not a complete unit graph"
    if g.over_cap:
        return "ERROR", "input exceeds --max-input-bytes; not read"
    if g.kind == "html":
        return "NOT_VERIFIED", "timings HTML is human-only per the Cargo book; not parsed, no duration reported"
    if g.error:
        return "ERROR", g.error
    problems = []
    if exit_code is None:
        problems.append("no exit status given")
    if g.version != 1:
        problems.append("unit-graph version is not 1")
    if g.units == 0:
        problems.append("no units")
    if g.unusable or g.bad_indices:
        problems.append("some units or indices could not be used")
    if problems:
        return "NOT_VERIFIED", "; ".join(problems)
    return "PARSED", "exit 0, unit graph version 1 read in full; durations are not part of it"


def shown(counter: dict, red) -> dict:
    out: dict[str, int] = {}
    for key, n in sorted(counter.items()):
        label = red.cut(key, NAME_CHARS)
        out[label] = out.get(label, 0) + n
    return dict(sorted(out.items()))


def build_report(g: Graph, args, caps: dict, state: str, reason: str, red) -> dict:
    items, text = caps["items"], caps["text"]
    top = g.multiply[:items]
    return {
        "format": FORMAT,
        "state": state,
        "reason": reason,
        "durations": dict(DURATIONS),
        "command": None if args.command is None else red.cut(args.command, text),
        "exit": args.exit,
        "tool_missing": args.tool_missing,
        "input": {"kind": g.kind, "bytes": g.input_bytes, "sha256": g.sha256},
        "unit_graph": {
            "version": g.version,
            "units": g.units,
            "roots": g.roots,
            "dependency_edges": g.edges,
            "unusable_units": g.unusable,
            "invalid_indices": g.bad_indices,
            "std_units": g.std_units,
            "units_with_features": g.feature_units,
            "by_mode": shown(g.by_mode, red),
            "by_target_kind": shown(g.by_target_kind, red),
            "by_profile": shown(g.by_profile, red),
            "by_platform": shown(g.by_platform, red),
            "built_with_different_features": {
                "count": g.multiply_count,
                "list": [{"pkg_id": red.cut(LOCATION.sub("path+file://<path>", pkg), text), "variants": n} for pkg, n in top],
                "omitted": g.multiply_count - len(top),
            },
        },
    }


def render(g: Graph, args, state: str, reason: str, homes: list[str], diag) -> str:
    for scale in (1.0, 0.5, 0.25, 0.1, 0.02):
        caps = {"items": max(1, int(args.max_items * scale)), "text": max(40, int(args.max_text * scale))}
        red = diag.Redactor(homes)
        report = build_report(g, args, caps, state, reason, red)
        report["truncation"] = {"caps": caps, "scale": scale, "scaled_to_fit": scale != 1.0}
        report = red.walk(report)
        report["redactions"] = red.count
        out = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if len(out.encode("utf-8")) <= args.max_output_bytes:
            return out
    for minimal in (
        {"format": FORMAT, "state": state, "reason": cut(reason, 120), "durations": {"state": "NOT_VERIFIED"}, "truncation": {"scaled_to_fit": True}},
        {"state": state},
    ):
        out = json.dumps(minimal, sort_keys=True) + "\n"
        if len(out.encode("utf-8")) <= args.max_output_bytes:
            return out
    return ""


def parse_args(argv: list[str]):
    p = argparse.ArgumentParser(prog="cargo_timings_reader.py")
    p.add_argument("--input", default=None, help="saved unit-graph JSON (or timings HTML), or - for stdin")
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
        print(f"cargo_timings_reader: redaction unavailable: {exc}", file=sys.stderr)
        return 2
    data = b""
    if args.input is not None:
        try:
            data = read_input(args.input, args.max_input_bytes)
        except OSError as exc:
            if not args.tool_missing:
                print(f"cargo_timings_reader: cannot read input: {exc.strerror}", file=sys.stderr)
                return 2
    graph = Graph(data, args.max_input_bytes)
    state, reason = classify(graph, args.exit, args.tool_missing)
    homes = [os.path.expanduser("~"), *args.home]
    sys.stdout.write(render(graph, args, state, reason, homes, diag))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
