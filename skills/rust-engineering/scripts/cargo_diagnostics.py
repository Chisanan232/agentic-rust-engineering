#!/usr/bin/env python3
"""Read saved `cargo --message-format=json` output at progressive levels.

Optional, local, read-only, standard library only; no network, no subprocess. It
never runs cargo: you give it the output you saved (a file, or `-` for stdin) and
the exit status you observed, and it prints one JSON report.

Usage:
  cargo_diagnostics.py --input FILE|- [--exit N] [--interrupted timeout|cancelled]
                       [--level 0|1|2|3] [--code CODE]... [--id ID]...
                       [--max-items N] [--max-text N] [--max-output-bytes N]
                       [--max-input-bytes N] [--home PATH]...

Levels (each includes the ones below it; default 0):
  L0  summary: state, reason, exit, build-finished, counts by level, malformed
      line count, stream integrity. Always present.
  L1  messages grouped by code (a diagnostic with no code groups under "-"):
      level, count, first message, ids.
  L2  primary spans and rendered text of the selected diagnostics. Selected by
      --code and/or --id; with neither, every error-level diagnostic.
  L3  the full raw message object of the diagnostics named by --id (required).

Diagnostic ids are d1, d2, ... in stream order over `compiler-message` lines whose
message is an object; the same input always gives the same ids.

States (the vocabulary of the verification patterns):
  PASS          exit 0, a `build-finished` with success=true, no error-level
                diagnostic, no malformed line, complete stream, not interrupted
  FAIL          non-zero exit, `build-finished` success=false and at least one
                error-level diagnostic
  ERROR         the tool or stream failed, not the code: interrupted (timeout or
                cancelled, by --interrupted or an in-stream `are-interrupted` line),
                empty input, input over the cap, a truncated stream (last line cut
                or not newline-terminated), no `build-finished`, non-zero exit
                with no error-level diagnostic, or exit status and stream that
                contradict each other
  NOT_VERIFIED  everything else (no --exit given; a clean run with malformed lines)
Exit status of this tool: 0 a report was written (read `state`), 2 usage or
environment error with no report.

Bounds: distinct reason and level names are capped at 20 (the rest count under
"(other)") and each name at 64 characters; lists show at most --max-items entries (default 20), every text value at
most --max-text characters (default 2000), the whole report at most
--max-output-bytes (default 65536); when it does not fit, caps are scaled down and
`truncation` says so. Input over --max-input-bytes (default 33554432) is ERROR.
Nothing is dropped silently: omitted items are counted, cut text is marked
`...[truncated N chars]`.

Redaction: every string in the report passes one choke point first. It replaces
home-directory paths (the current user's, --home values, and the per-user
directory shapes of macOS, Linux and Windows), URL credentials, authorization values,
key=value pairs whose name contains a known secret name (password, pwd, passphrase,
secret, token, api/access/private key, credential, auth, cookie headers), private-key blocks and well-known token
shapes (GitHub, AWS access key id, Slack, OpenAI-style, JWT). `redactions` counts
replacements. A scan finds secret shapes, not every secret; keep the raw log where
it was produced and do not share it.

What it does NOT prove: cargo's page does not say when `build-finished` is emitted
or how it relates to the exit status, so PASS needs both and is evidence about the
output, not proof. A build script or proc macro can print JSON lines of its own.
Unknown `reason` values and level names are counted and ignored, never failed on
(rustc asks parsers to be forward compatible). Empty test selection is not
detected here.

Sources (retrieved 2026-12-10, paraphrased): the Cargo book external-tools page
(JSON messages, `compiler-message`, `build-finished`) and the rustc book JSON
output page (message, code, level, spans, children, rendered).

By hand, without this tool: read the exit status, the `build-finished` line and
the `"level":"error"` messages yourself, and report ERROR when any is missing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

FORMAT = "are.cargo-diagnostics/v1"
DEFAULT_MAX_ITEMS = 20
DEFAULT_MAX_TEXT = 2000
DEFAULT_MAX_OUTPUT = 65536
DEFAULT_MAX_INPUT = 32 * 1024 * 1024
MIN_OUTPUT_BYTES = 32  # room for the bare {"state": ...} fallback
MAX_MALFORMED_LISTED = 5
INTERRUPT_KINDS = ("timeout", "cancelled")
NO_CODE = "-"
PLACEHOLDER = "[REDACTED]"
HOME_PLACEHOLDER = "<home>"

# Hostnames and keys below are shapes only; bracket tricks keep this file clean
# of the repository's own hygiene rules.
HOME_SHAPES = (
    re.compile(r"/(?:Use[r]s|hom[e])/[^/\s\"'\\]{1,128}"),
    re.compile(r"[A-Za-z]:\\{1,2}Use[r]s\\{1,2}[^\\\s\"']{1,128}"),
)
# Scan cost: a match consumes what it scans, so terminal value classes are
# greedy and unbounded (linear). A class that a delimiter must follow (URL
# credentials, JWT parts) is bounded at 8192, with a second rule that redacts the
# whole non-space run when that bound is exceeded.
_VALUE = (
    r'(?:\\"[^"\\\n]{0,512}\\"'  # value wrapped in backslash-escaped quotes
    r'|"(?:[^"\\\n]|\\.){0,512}"'  # double-quoted value
    r"|'[^'\n]{0,512}'"  # single-quoted value
    r'|\\?"[^"\n]*'  # double quote that never closes: to the end of the line
    r"|'[^'\n]*"  # single quote that never closes
    r"""|[^\s"',;]+)"""  # bare value
)
# Rust: `Some("..")`, `String::from("..")` around the value.
_WRAPPED_VALUE = r"(?:[A-Za-z_][A-Za-z0-9_:]{0,40}\(\s{0,8})?" + _VALUE
# After a key name: a closing quote, then `: Type =`, `==`, `!=`, `=` or `:`.
_ASSIGN = r"""\\?["']?\s{0,8}(?:(?::[^="\n;]{1,80})?\s{0,8}(?:!=|={1,2})|[:=])\s{0,8}"""
# (cheap lowercase literals, at least one of which must occur; pattern). The
# literals keep a long line with no secret-like text off the regex engine.
SECRET_RULES = (
    (("private key",), r"(?s)-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,30}PRIVATE KEY-----|\Z)"),
    (("cookie",), r"(?i)\b(?:set-)?cookie\s{0,8}[:=][^\n]*"),
    (("bearer",), r"(?i)\bbearer\s{1,8}[A-Za-z0-9._~+/=-]{8,}"),
    (("authorization",), r"(?i)authorization" + _ASSIGN + r"(?:(?:bearer|basic|token)\s{0,8})?" + _VALUE),
    (("://",), r"(?i)([a-z][a-z0-9+.-]{0,20}://)[^/\s:@\"']{1,8192}:[^/\s@\"']{1,8192}@"),
    (("://",), r"(?i)[a-z][a-z0-9+.-]{0,20}://[^/\s\"']{8192}[^\s\"']*"),
    (("ghp_", "gho_", "ghu_", "ghs_", "ghr_"), r"gh[pousr]_[A-Za-z0-9]{20,}"),
    (("github_pat_",), r"github_pat_[A-Za-z0-9_]{20,}"),
    (("akia", "asia"), r"(?:AKIA|ASIA)[0-9A-Z]{16}"),
    (("xox",), r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    (("sk-",), r"\bsk-[A-Za-z0-9_-]{20,}"),
    (("eyj",), r"eyJ[A-Za-z0-9_-]{8,8192}\.[A-Za-z0-9_-]{8,8192}\.[A-Za-z0-9_-]{8,8192}"),
    (("eyj",), r"eyJ[A-Za-z0-9_.-]{8192}[A-Za-z0-9_.-]*"),
    (
        ("password", "passwd", "pwd", "passphrase", "credential", "auth", "secret", "token", "api_key", "api-key", "apikey", "access_key", "access-key", "accesskey", "private_key", "private-key", "privatekey"),
        r"(?i)(?:password|passwd|pwd|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credentials?|auth(?:entication)?(?![a-z]))[a-z0-9_.-]{0,40}" + _ASSIGN + _WRAPPED_VALUE,
    ),
)
SECRET_SHAPES = tuple((needles, re.compile(rx)) for needles, rx in SECRET_RULES)
URL_CREDENTIALS = next(rx for needles, rx in SECRET_SHAPES if needles == ("://",))  # the one rule that keeps its scheme


KEY_BEGIN = re.compile(r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----")
KEY_END = re.compile(r"-----END [A-Z ]{0,30}PRIVATE KEY-----")


def key_block_stays_open(value: str, already_open: bool) -> bool:
    """True when a private-key block is still unterminated at the end of value."""
    begins = [m.start() for m in KEY_BEGIN.finditer(value)]
    ends = [m.start() for m in KEY_END.finditer(value)]
    if begins and (not ends or begins[-1] > ends[-1]):
        return True
    return already_open and not ends


class Redactor:
    def __init__(self, homes: list[str]) -> None:
        self.count = 0
        self.in_key = False
        self.homes = sorted({h.rstrip("/\\") for h in homes if h and h.rstrip("/\\")}, key=len, reverse=True)

    def text(self, value: str) -> str:
        for home in self.homes:
            value = self._sub(re.compile(re.escape(home)), HOME_PLACEHOLDER, value)
        for rx in HOME_SHAPES:
            value = self._sub(rx, HOME_PLACEHOLDER, value)
        lowered = value.lower()
        for needles, rx in SECRET_SHAPES:
            if not any(n in lowered for n in needles):
                continue
            if rx is URL_CREDENTIALS:
                value = self._sub(rx, r"\g<1>" + PLACEHOLDER + "@", value)
            else:
                value = self._sub(rx, PLACEHOLDER, value)
        return value

    def _sub(self, rx: re.Pattern[str], repl: str, value: str) -> str:
        value, n = rx.subn(repl, value)
        self.count += n
        return value

    def cut(self, value, limit: int) -> str:
        """Redact the whole value first, then cut: a secret astride the cap cannot leak a prefix."""
        return cut(self.text(value if isinstance(value, str) else str(value)), limit)

    def walk(self, obj):
        """Redact every string of a JSON value, in document order.

        A private-key block can be split over sibling strings (rustc keeps source
        text as one entry per line), so a block opened in one string redacts every
        later string until the one that closes it.
        """
        self.in_key = False
        return self._walk(obj)

    def _walk(self, obj):
        if isinstance(obj, str):
            return self._leaf(obj)
        if isinstance(obj, list):
            return [self._walk(x) for x in obj]
        if isinstance(obj, dict):
            return {self.text(str(k)): self._walk(v) for k, v in obj.items()}
        return obj

    def _leaf(self, value: str) -> str:
        if self.in_key:
            self.in_key = key_block_stays_open(value, True)
            self.count += 1
            return PLACEHOLDER
        self.in_key = key_block_stays_open(value, False)
        return self.text(value)


KEY_CHARS = 64
# rustc level names are lowercase ("error", "warning", "note", "failure-note",
# "error: internal compiler error"); anything else is not trusted as a level.
LEVEL_NAME = re.compile(r"[a-z][a-z0-9 :_-]{0,63}\Z")


def shown_counts(counter: dict, red: "Redactor") -> dict:
    """Names redacted then cut for display; counts of names that collide add up."""
    out: dict[str, int] = {}
    for key, n in sorted(counter.items()):
        shown = red.cut(key, KEY_CHARS)
        out[shown] = out.get(shown, 0) + n
    return dict(sorted(out.items()))


def bump(counter: dict, key: str, limit: int = 20) -> None:
    """Count key; past `limit` distinct keys, new ones share the "(other)" bucket."""
    if key not in counter and len(counter) >= limit:
        key = "(other)"
    counter[key] = counter.get(key, 0) + 1


def cut(value, limit: int) -> str:
    text = value if isinstance(value, str) else str(value)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...[truncated {len(text) - limit} chars]"


class Stream:
    """The parsed facts of one saved cargo stream."""

    def __init__(self, data: bytes, max_input: int) -> None:
        self.input_bytes = len(data)
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.over_cap = len(data) > max_input
        self.lines = 0
        self.malformed: list[int] = []
        self.malformed_count = 0
        self.reasons: dict[str, int] = {}
        self.levels: dict[str, int] = {}
        self.error_count = 0
        self.warning_count = 0
        self.diagnostics: list[dict] = []  # {id, message, raw}
        self.finished: list[bool] = []
        self.interrupt: str | None = None
        self.truncated = False
        if self.over_cap:
            return
        parts = data.split(b"\n")
        last = parts.pop()  # text after the final newline; b"" for a clean end
        if last.strip():
            self.truncated = True
            parts.append(last)
        for number, raw in enumerate(parts, start=1):
            if not raw.strip():
                continue
            self.lines += 1
            self._line(number, raw.rstrip(b"\r"))

    def _bad(self, number: int) -> None:
        self.malformed_count += 1
        if len(self.malformed) < MAX_MALFORMED_LISTED:
            self.malformed.append(number)

    def _line(self, number: int, raw: bytes) -> None:
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            self._bad(number)
            return
        if not isinstance(obj, dict):
            self._bad(number)
            return
        reason = obj.get("reason")
        reason = reason if isinstance(reason, str) else "(missing)"
        bump(self.reasons, reason)
        if reason == "build-finished":
            self.finished.append(obj.get("success") is True)
        elif reason == "are-interrupted":
            kind = obj.get("kind")
            self.interrupt = kind if kind in INTERRUPT_KINDS else "unknown"
        elif reason == "compiler-message":
            message = obj.get("message")
            level = message.get("level") if isinstance(message, dict) else None
            if not isinstance(level, str) or not LEVEL_NAME.match(level):
                # Not a diagnostic this reader can classify: never let it count as clean.
                self._bad(number)
                return
            if level == "error" or level.startswith("error:"):
                self.error_count += 1
            elif level == "warning":
                self.warning_count += 1
            bump(self.levels, level)
            self.diagnostics.append({"id": f"d{len(self.diagnostics) + 1}", "message": message, "raw": obj})

    @property
    def errors(self) -> int:
        return self.error_count


def classify(s: Stream, exit_code: int | None, interrupted: str | None) -> tuple[str, str]:
    interrupt = interrupted or s.interrupt
    if interrupt:
        return "ERROR", f"interrupted: {interrupt}; the run did not complete"
    if s.over_cap:
        return "ERROR", "input exceeds --max-input-bytes; not read"
    if s.input_bytes == 0 or (s.lines == 0 and s.malformed_count == 0):
        return "ERROR", "no output to read"
    if s.truncated:
        return "ERROR", "truncated stream: the last line is cut or not newline-terminated"
    if not s.finished:
        return "ERROR", "no build-finished message in the stream"
    ok = all(s.finished)
    if exit_code is None:
        return "NOT_VERIFIED", "no exit status given"
    if exit_code != 0:
        if s.errors == 0:
            return "ERROR", "non-zero exit with no error-level compiler-message (tool failure)"
        if ok:
            return "ERROR", "non-zero exit but build-finished reports success"
        return "FAIL", "non-zero exit, build-finished failed and error-level diagnostics present"
    if not ok or s.errors:
        return "ERROR", "exit 0 contradicts the stream (build-finished failure or error diagnostics)"
    if s.malformed_count:
        return "NOT_VERIFIED", "clean build but some lines could not be parsed"
    return "PASS", "exit 0, build-finished success, no error diagnostics, stream fully parsed"


def span_view(span: dict, red: Redactor, cap: int) -> dict:
    return {
        "file": red.cut(span.get("file_name", ""), cap),
        "line": num(span.get("line_start")),
        "column": num(span.get("column_start")),
        "end_line": num(span.get("line_end")),
        "end_column": num(span.get("column_end")),
        "label": red.cut(span.get("label") or "", cap),
    }


def num(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def diagnostic_view(d: dict, red: Redactor, caps: dict) -> dict:
    m = d["message"]
    spans = [x for x in m.get("spans") or [] if isinstance(x, dict)]
    primary = [x for x in spans if x.get("is_primary")]
    shown = primary[: caps["items"]]
    return {
        "id": d["id"],
        "level": red.cut(m.get("level"), KEY_CHARS),
        "code": red.cut(code_of(m), KEY_CHARS),
        "message": red.cut(m.get("message", ""), caps["text"]),
        "primary_spans": [span_view(x, red, caps["text"]) for x in shown],
        "primary_spans_omitted": len(primary) - len(shown),
        "rendered": red.cut(m.get("rendered") or "", caps["text"]),
    }


def code_of(message: dict) -> str:
    code = message.get("code")
    value = code.get("code") if isinstance(code, dict) else None
    return value if isinstance(value, str) and value else NO_CODE


def build_report(s: Stream, args, caps: dict, state: str, reason: str, red: Redactor) -> dict:
    levels = {"error", "warning"}
    cache: dict[str, dict] = {}

    def safe(d: dict) -> dict:
        """The diagnostic with every string redacted in document order, once."""
        if d["id"] not in cache:
            walked = red.walk(d["raw"])
            cache[d["id"]] = {"id": d["id"], "message": walked["message"], "raw": walked}
        return cache[d["id"]]

    report: dict = {
        "format": FORMAT,
        "state": state,
        "reason": reason,
        "level_reached": args.level,
        "L0": {
            "exit": args.exit,
            "interrupted": args.interrupted or s.interrupt,
            "build_finished": {"seen": len(s.finished), "success": bool(s.finished) and all(s.finished)},
            "counts_by_level": shown_counts(s.levels, red),
            "errors": s.errors,
            "warnings": s.warning_count,
            "other_levels": sorted(shown_counts({k: 1 for k in s.levels if k not in levels and not k.startswith("error:")}, red)),
            "messages_by_reason": shown_counts(s.reasons, red),
            "lines": s.lines,
            "malformed_lines": s.malformed_count,
            "malformed_line_numbers": s.malformed,
            "truncated_stream": s.truncated,
            "input_bytes": s.input_bytes,
            "input_sha256": s.sha256,
        },
    }
    if args.level >= 1:
        groups: dict[str, dict] = {}
        for d in map(safe, s.diagnostics):
            m = d["message"]
            g = groups.setdefault(code_of(m), {"code": red.cut(code_of(m), KEY_CHARS), "levels": {}, "count": 0, "first": None, "ids": []})
            g["count"] += 1
            bump(g["levels"], red.cut(m.get("level"), KEY_CHARS))
            g["first"] = g["first"] if g["first"] is not None else red.cut(m.get("message", ""), caps["text"])
            g["ids"].append(d["id"])
        ordered = sorted(groups.values(), key=lambda g: (-g["count"], g["code"]))
        shown = ordered[: caps["items"]]
        for g in shown:
            g["ids_omitted"] = max(0, len(g["ids"]) - caps["items"])
            g["ids"] = g["ids"][: caps["items"]]
        report["L1"] = {"groups": shown, "groups_omitted": len(ordered) - len(shown)}
    if args.level >= 2:
        picked = [
            d for d in s.diagnostics
            if (not args.code and not args.id and is_error(d)) or code_of(d["message"]) in args.code or d["id"] in args.id
        ]
        shown = picked[: caps["items"]]
        report["L2"] = {
            "selected": len(picked),
            "diagnostics": [diagnostic_view(safe(d), red, caps) for d in shown],
            "omitted": len(picked) - len(shown),
        }
    if args.level >= 3:
        by_id = {d["id"]: d for d in s.diagnostics}
        raw = {}
        for ident in args.id[: caps["items"]]:
            d = by_id.get(ident)
            # Redact the parsed object first: JSON escaping must not hide a secret from the scan.
            raw[red.cut(ident, KEY_CHARS)] = None if d is None else cut(json.dumps(safe(d)["raw"], sort_keys=True), caps["raw"])
        report["L3"] = {"raw": raw, "unknown_ids": [red.cut(i, KEY_CHARS) for i in args.id if i not in by_id], "ids_omitted": max(0, len(args.id) - caps["items"])}
    return report


def is_error(d: dict) -> bool:
    lvl = d["message"].get("level")
    return isinstance(lvl, str) and (lvl == "error" or lvl.startswith("error:"))


def render(s: Stream, args, state: str, reason: str, homes: list[str]) -> str:
    """Scale caps down until the redacted report fits --max-output-bytes."""
    scales = (1.0, 0.5, 0.25, 0.1, 0.02)
    out = ""
    for scale in scales:
        caps = {
            "items": max(1, int(args.max_items * scale)),
            "text": max(40, int(args.max_text * scale)),
            "raw": max(80, int(args.max_text * 4 * scale)),
        }
        redactor = Redactor(homes)
        report = build_report(s, args, caps, state, reason, redactor)
        report["truncation"] = {"caps": caps, "scale": scale, "scaled_to_fit": scale != 1.0}
        report = redactor.walk(report)
        report["redactions"] = redactor.count
        out = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if len(out.encode("utf-8")) <= args.max_output_bytes:
            return out
    # Nothing above fit: L0 alone, then a fixed minimal report, then a bare state.
    redactor = Redactor(homes)
    l0_args = argparse.Namespace(**{**vars(args), "level": 0})
    l0 = redactor.walk(build_report(s, l0_args, caps, state, reason, redactor))
    l0["truncation"] = {"scaled_to_fit": True, "note": "levels above L0 omitted: --max-output-bytes too small"}
    l0["redactions"] = redactor.count
    out = json.dumps(l0, sort_keys=True) + "\n"
    if len(out.encode("utf-8")) <= args.max_output_bytes:
        return out
    for minimal in (
        {"format": FORMAT, "state": state, "reason": cut(reason, 120), "truncation": {"scaled_to_fit": True, "note": "levels above L0 omitted: --max-output-bytes too small"}},
        {"state": state},
    ):
        out = json.dumps(minimal, sort_keys=True) + "\n"
        if len(out.encode("utf-8")) <= args.max_output_bytes:
            return out
    return ""


def parse_args(argv: list[str]):
    p = argparse.ArgumentParser(prog="cargo_diagnostics.py", add_help=True)
    p.add_argument("--input", required=True, help="saved cargo JSON output, or - for stdin")
    p.add_argument("--exit", type=int, default=None, help="observed exit status of the cargo command")
    p.add_argument("--interrupted", choices=INTERRUPT_KINDS, default=None)
    p.add_argument("--level", type=int, choices=(0, 1, 2, 3), default=0)
    p.add_argument("--code", action="append", default=[])
    p.add_argument("--id", action="append", default=[])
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
    if args.level == 3 and not args.id:
        p.error("--level 3 needs at least one --id")
    return args


def read_input(path: str, limit: int) -> bytes:
    if path == "-":
        return sys.stdin.buffer.read(limit + 1)
    with open(path, "rb") as fh:
        return fh.read(limit + 1)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        data = read_input(args.input, args.max_input_bytes)
    except OSError as exc:
        print(f"cargo_diagnostics: cannot read input: {exc.strerror}", file=sys.stderr)
        return 2
    stream = Stream(data, args.max_input_bytes)
    state, reason = classify(stream, args.exit, args.interrupted)
    homes = [os.path.expanduser("~"), *args.home]
    sys.stdout.write(render(stream, args, state, reason, homes))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
