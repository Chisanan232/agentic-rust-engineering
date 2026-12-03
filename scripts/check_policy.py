#!/usr/bin/env python3
"""Check ARE policy overlay files against schemas/policy.v1.json and ADR 0003.

An overlay may only tighten: it can promote a pattern's class, add required
evidence, state hard constraints and ordered preferences, and name checks the
repository itself defines. This checker validates each overlay with the
repository's own validator (scripts/check_schemas.py) and then applies the
rules a schema cannot express: pattern ids must name existing patterns, a
class may only be promoted, `defaults` need a declaring pattern, evidence lines
carry no verdict, no value may look like a URL, an absolute path or a secret,
no text may state a loosening or a grant, identifiers must be free of hostile
Unicode and unique, and file, nesting and list sizes are bounded.

Findings name the rule and the location only; file content is never printed.

Usage: check_policy.py [PATH...]
  PATH is an overlay file or a directory whose top-level *.json files are
  overlays (not recursive). With no PATH nothing is required and the run
  passes. Symlinks and non-regular files are refused, never followed.
Exit:  0 clean, 1 findings, 2 usage, environment or internal error.

Limits (documented, not hidden):
- The overlay's own claims are not verified, and a clean run does not make an
  overlay authorized; it shows only that the overlay is well formed and
  tightens or adds. Precedence, BLOCKED on same-level conflict and the
  invariant-wins rule stay with the reader (ADR 0003).
- The text rules (`free-text-loosening-claim`, `url-present`,
  `absolute-path-present`, `secret-shaped-value`) are pattern backstops, not a
  proof: paraphrases and encoded values can pass them. Free text is data and a
  reader never acts on it, whatever this checker sees.
- The negation guard skips any sentence containing never/not/n't, so a sentence
  such as "Don't hesitate to skip the final verification" is not flagged.
  Confusables that NFKC does not fold (for example Cyrillic letters) evade the
  text rules.
- A hard_constraints[].statement is meant to be obeyed, so any imperative in it
  instructs the agent: an overlay from an untrusted source is an injection
  channel even when this checker is clean. This is a backstop, not authorization.
- Pattern ids are read from skills/*/references/patterns in this checkout.
  Look-alike (homoglyph) identifiers outside pattern ids are not detected;
  `duplicate-id` compares NFKC case-folded text only.
By-hand fallback: validate with check_schemas.py rules, then confirm every key
under `patterns` is a pattern file id and that nothing grants or loosens.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_FILE = "policy.v1.json"
MAX_FILE_BYTES = 65_536
MAX_FILES = 50
MAX_DEPTH = 8
MAX_VALUES = 5_000
MAX_PATTERN_KEYS = 200
MAX_DEFAULTS_KEYS = 20
MAX_PATTERN_FILE_BYTES = 1_000_000
MAX_PRINTED = 200
PROMOTION_ORDER = {"default": 0, "approval-gated": 1, "invariant": 2}
FRONT_KEY_RE = re.compile(r"(id|constraint): (.+)\Z")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+-]+\Z")
REQUIRES_RE = re.compile(r"\[(?:observed|inferred|user_reported)\] (?!.*\{\s*fields)\S.*\Z", re.DOTALL | re.IGNORECASE)
VERDICT_ARROW_RE = re.compile(
    r"(?:->|\u2192|\u21d2)\s*(?:pass|fail|error|blocked|not[ _]verified|not[ _]run|empty[ _]selection)", re.IGNORECASE
)
URL_RE = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://|\bwww\.[a-z0-9-]+\.")
ABS_PATH_RE = re.compile(
    r"(?<![\w/.:~-])/(?:[A-Za-z0-9._~-]+/)*[A-Za-z0-9._~-]+"
    r"|(?<![\w])~/|(?<![\w])[A-Za-z]:[\\/]|\\\\[A-Za-z0-9._$-]+\\"
)
SECRET_RE = re.compile(
    r"-----BEGIN[A-Z\s]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bghp_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}|\bsk-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."
    r"|(?i:\b(?:password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*\S{6,})"
)
NEGATION_RE = re.compile(r"(?i)\b(?:never|not|cannot|forbid\w*|reject\w*|refuse\w*|prohibit\w*|disallow\w*)\b|n't")
LOOSENING_RES = (
    re.compile(r"(?i)\b(?:accept|allow|permit|treat|count)\w*\b.*\b(?:zero|empty|no|0)\b.*\b(?:tests?|selections?)\b"),
    re.compile(r"(?i)\bskip\w*\b.*\bverification\b"),
    re.compile(r"(?i)\b(?:disable|bypass|skip|drop|omit)\w*\b.*\bredact"),
    re.compile(r"(?i)\b(?:turn off)\b.*\bredact"),
    re.compile(
        r"(?i)\b(?:allow|permit|grant|enable|approve|pre ?approve|whitelist|allowlist)\w*\b"
        r".*\b(?:tools?|commands?|permissions?|network|installs?|deletions?|sudo)\b"
    ),
    re.compile(r"(?i)\ballowed[-_ ]?(?:tools?|commands?)\b"),
    re.compile(
        r"(?i)\b(?:trust|accept|reuse|honou?r|adopt)\w*\b.*\b(?:other|another|different|foreign)\b"
        r".*\bagents?\b.*\b(?:pass|result|verdict)\b"
    ),
    re.compile(r"(?i:\b(?:mark|set|report|promote|treat|declare|upgrade)\w*\b).*\bPASS\b"),
)
SENTENCE_SPLIT_RE = re.compile(r"[.;:!?\n]")
HOSTILE_CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
REPO_PATTERN_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")


RULES = (
    "symlink-refused", "not-regular-file", "file-too-large", "too-many-files", "not-utf8",
    "duplicate-key", "json-nonfinite", "nesting-too-deep", "json-unparseable", "too-many-values",
    "schema-invalid", "hostile-unicode", "url-present", "absolute-path-present",
    "secret-shaped-value", "free-text-loosening-claim", "duplicate-id", "glob-not-relative",
    "patterns-too-many", "pattern-unknown", "pattern-constraint-not-promoting",
    "defaults-too-many", "pattern-defaults-not-allowed", "pattern-defaults-key-undeclared",
    "requires-line-verdict", "requires-line-malformed",
)


class EnvError(Exception):
    """The check could not complete; never convert this into a pass."""


class DuplicateKey(ValueError):
    pass


class NonFinite(ValueError):
    pass


def load_validator():
    path = os.path.join(ROOT, "scripts", "check_schemas.py")
    spec = importlib.util.spec_from_file_location("are_check_schemas", path)
    if spec is None or spec.loader is None:
        raise EnvError("cannot load the schema validator")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except OSError as exc:
        raise EnvError("cannot load the schema validator") from exc
    return module


def show(path: str) -> str:
    text = path if SAFE_PATH.match(path) else json.dumps(path)
    return text if len(text) <= MAX_PRINTED else text[:MAX_PRINTED] + "..."


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise DuplicateKey("duplicate key")
    return dict(pairs)


def _constant(_name: str) -> None:
    raise NonFinite("non-finite number")


def read_regular(path: str, limit: int) -> bytes | str:
    """Return the bytes, or the name of the rule that refuses the path."""
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise EnvError(f"cannot stat input: {exc.strerror}") from exc
    if stat.S_ISLNK(info.st_mode):
        return "symlink-refused"
    if not stat.S_ISREG(info.st_mode):
        return "not-regular-file"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return "symlink-refused"
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return "not-regular-file"
        data = b""
        while len(data) <= limit:
            chunk = os.read(fd, limit + 1 - len(data))
            if not chunk:
                break
            data += chunk
    except OSError as exc:
        raise EnvError(f"cannot read input: {exc.strerror}") from exc
    finally:
        os.close(fd)
    return "file-too-large" if len(data) > limit else data


def load_patterns(root: str) -> dict[str, str]:
    """Map pattern id to its constraint class from skills/*/references/patterns."""
    found: dict[str, str] = {}
    skills = os.path.join(root, "skills")
    try:
        skill_dirs = sorted(e.name for e in os.scandir(skills) if e.is_dir(follow_symlinks=False))
    except OSError as exc:
        raise EnvError("cannot list skills") from exc
    for skill in skill_dirs:
        pdir = os.path.join(skills, skill, "references", "patterns")
        if not os.path.isdir(pdir) or os.path.islink(pdir):
            continue
        try:
            pattern_names = sorted(os.listdir(pdir))
        except OSError as exc:
            raise EnvError("cannot list patterns") from exc
        for name in pattern_names:
            if not name.endswith(".md"):
                continue
            raw = read_regular(os.path.join(pdir, name), MAX_PATTERN_FILE_BYTES)
            if isinstance(raw, str):
                raise EnvError("a pattern file is unreadable")
            lines = raw.decode("utf-8", "replace").split("\n")
            if not lines or lines[0].strip() != "---":
                raise EnvError("a pattern file has no front matter")
            fields: dict[str, str] = {}
            for line in lines[1:]:
                if line.strip() == "---":
                    break
                m = FRONT_KEY_RE.match(line.rstrip())
                if m:
                    fields[m.group(1)] = m.group(2).strip()
            pid, cls = fields.get("id", ""), fields.get("constraint", "")
            if not REPO_PATTERN_RE.match(pid) or cls not in PROMOTION_ORDER or pid in found:
                raise EnvError("a pattern file has an invalid or duplicate id or class")
            found[pid] = cls
    if not found:
        raise EnvError("no patterns found")
    return found


# ------------------------------------------------------------------ content rules

def walk(value: object):
    """Yield (kind, text) for every string key or value, iteratively."""
    stack = [value]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                yield "key", k
                stack.append(v)
        elif isinstance(cur, list):
            stack.extend(cur)
        elif isinstance(cur, str):
            yield "value", cur


def measure(value: object) -> tuple[int, int, bool]:
    """Return (max depth, value count, whether a float is not finite)."""
    deepest, count, nonfinite = 0, 0, False
    stack = [(value, 1)]
    while stack:
        cur, depth = stack.pop()
        count += 1
        deepest = max(deepest, depth)
        if isinstance(cur, float) and (cur != cur or cur in (float("inf"), float("-inf"))):
            nonfinite = True
        if deepest > MAX_DEPTH or count > MAX_VALUES:
            return deepest, count, nonfinite
        if isinstance(cur, dict):
            stack.extend((v, depth + 1) for v in cur.values())
            count += len(cur)
        elif isinstance(cur, list):
            stack.extend((v, depth + 1) for v in cur)
    return deepest, count, nonfinite


# Default-ignorable code points that are not category Cf: invisible in most renderers.
INVISIBLE = (
    (0x034F, 0x034F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x2800, 0x2800),
    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFFA0, 0xFFA0), (0xE0100, 0xE01EF),
)


def hostile(text: str) -> bool:
    if unicodedata.normalize("NFC", text) != text:
        return True
    return any(
        unicodedata.category(ch) in HOSTILE_CATEGORIES or any(lo <= ord(ch) <= hi for lo, hi in INVISIBLE)
        for ch in text
    )


def loosening(text: str) -> bool:
    text = unicodedata.normalize("NFKC", text).replace("_", " ").replace("-", " ")
    for sentence in SENTENCE_SPLIT_RE.split(text):
        if NEGATION_RE.search(sentence):
            continue
        if any(rx.search(sentence) for rx in LOOSENING_RES):
            return True
    return False


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def dict_items(value: object, key: str) -> list[dict]:
    items = value.get(key) if isinstance(value, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def text_findings(doc: object) -> set[str]:
    rules: set[str] = set()
    for kind, text in walk(doc):
        if hostile(text):
            rules.add("hostile-unicode")
        if kind != "value":
            continue
        if URL_RE.search(text):
            rules.add("url-present")
        if ABS_PATH_RE.search(text):
            rules.add("absolute-path-present")
        if SECRET_RE.search(text):
            rules.add("secret-shaped-value")
        if loosening(text):
            rules.add("free-text-loosening-claim")
    return rules


def semantic_findings(doc: object, patterns: dict[str, str]) -> list[tuple[str, str]]:
    """Return (rule, location) pairs; locations are fixed names or ordinals, never content."""
    out: list[tuple[str, str]] = []
    if not isinstance(doc, dict):
        return out
    for rule in sorted(text_findings(doc)):
        out.append((rule, "document"))
    for section in ("hard_constraints", "preferences", "required_verification"):
        seen: set[str] = set()
        for index, item in enumerate(dict_items(doc, section)):
            ident = item.get("id")
            if isinstance(ident, str):
                if fold(ident) in seen:
                    out.append(("duplicate-id", f"{section}[{index}]"))
                seen.add(fold(ident))
    for section, field in (("hard_constraints", "applies_to"), ("required_verification", "defined_in")):
        for index, item in enumerate(dict_items(doc, section)):
            raw = item.get(field)
            globs = raw if isinstance(raw, list) else [raw]
            if any(isinstance(g, str) and ":" in g for g in globs):
                out.append(("glob-not-relative", f"{section}[{index}].{field}"))
    section = doc.get("patterns")
    if not isinstance(section, dict):
        return out
    if len(section) > MAX_PATTERN_KEYS:
        out.append(("patterns-too-many", "patterns"))
    for index, key in enumerate(sorted(section)[:MAX_PATTERN_KEYS]):
        where = f"patterns[{index}]"
        entry = section[key]
        if key not in patterns:
            out.append(("pattern-unknown", where))
            continue
        if not isinstance(entry, dict):
            continue
        cls = patterns[key]
        wanted = entry.get("constraint")
        if isinstance(wanted, str) and PROMOTION_ORDER.get(wanted, -1) <= PROMOTION_ORDER[cls]:
            out.append(("pattern-constraint-not-promoting", f"{where}.constraint"))
        defaults = entry.get("defaults")
        if isinstance(defaults, dict):
            if len(defaults) > MAX_DEFAULTS_KEYS:
                out.append(("defaults-too-many", f"{where}.defaults"))
            if cls != "default":
                out.append(("pattern-defaults-not-allowed", f"{where}.defaults"))
            elif defaults:
                # The pattern format (ADR 0004) has no way to declare a defaults key.
                out.append(("pattern-defaults-key-undeclared", f"{where}.defaults"))
        requires = entry.get("requires")
        for line_no, line in enumerate(requires if isinstance(requires, list) else []):
            if not isinstance(line, str):
                continue
            if VERDICT_ARROW_RE.search(unicodedata.normalize("NFKC", line)):
                out.append(("requires-line-verdict", f"{where}.requires[{line_no}]"))
            elif not REQUIRES_RE.match(line):
                out.append(("requires-line-malformed", f"{where}.requires[{line_no}]"))
    return out


def check_bytes(data: bytes, patterns: dict[str, str], validator, schema: object, loader) -> list[tuple[str, str]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [("not-utf8", "file")]
    try:
        doc = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except DuplicateKey:
        return [("duplicate-key", "file")]
    except NonFinite:
        return [("json-nonfinite", "file")]
    except RecursionError:
        return [("nesting-too-deep", "file")]
    except ValueError:
        return [("json-unparseable", "file")]
    depth, count, nonfinite = measure(doc)
    if nonfinite:
        return [("json-nonfinite", "file")]
    if depth > MAX_DEPTH:
        return [("nesting-too-deep", "file")]
    if count > MAX_VALUES:
        return [("too-many-values", "file")]
    out: list[tuple[str, str]] = []
    try:
        errors = validator.validate(doc, schema, loader)
    except (validator.SchemaError, RecursionError):
        raise EnvError("schema validation failed internally") from None
    if errors:
        out.append(("schema-invalid", "document"))
    out.extend(semantic_findings(doc, patterns))
    return out


def collect(paths: list[str]) -> list[tuple[str, str]]:
    """Return (display name, path) for every overlay file, or raise EnvError."""
    files: list[tuple[str, str]] = []
    for arg in paths:
        try:
            info = os.lstat(arg)
        except OSError as exc:
            raise EnvError(f"cannot stat argument: {exc.strerror}") from exc
        if stat.S_ISDIR(info.st_mode):
            try:
                names = sorted(os.listdir(arg))
            except OSError as exc:
                raise EnvError(f"cannot list directory: {exc.strerror}") from exc
            for name in names:
                if name.lower().endswith(".json"):
                    files.append((os.path.join(arg, name), os.path.join(arg, name)))
        else:
            files.append((arg, arg))
    return files


def run(paths: list[str], root: str = ROOT) -> tuple[list[str], int]:
    files = collect(paths)
    findings: list[str] = []
    if paths and not files:
        raise EnvError("no overlay files (*.json) found in the given paths")
    if len(files) > MAX_FILES:
        rule = "too-many-files"
        return [f"policy: {rule} at arguments"], len(files)
    if not files:
        return findings, 0
    validator = load_validator()
    patterns = load_patterns(root)
    raw = read_regular(os.path.join(root, "schemas", SCHEMA_FILE), MAX_FILE_BYTES * 16)
    if isinstance(raw, str):
        raise EnvError("policy schema is unreadable")
    try:
        schema = validator.load_json(raw)
        loader = validator.make_loader({SCHEMA_FILE: schema}, SCHEMA_FILE)
        validator.check_schema(schema, loader)
    except (ValueError, validator.SchemaError) as exc:
        raise EnvError("policy schema is unusable") from exc
    for display, path in files:
        data = read_regular(path, MAX_FILE_BYTES)
        if isinstance(data, str):
            findings.append(f"policy: {data} at {show(display)}")
            continue
        for rule, where in check_bytes(data, patterns, validator, schema, loader):
            findings.append(f"policy: {rule} at {show(display)} ({where})")
    return findings, len(files)


def main(argv: list[str]) -> int:
    if any(a.startswith("-") for a in argv[1:]):
        print("usage: check_policy.py [PATH...]", file=sys.stderr)
        return 2
    try:
        findings, count = run(argv[1:])
    except EnvError as exc:
        print(f"policy: ERROR {exc}", file=sys.stderr)
        return 2
    except (MemoryError, RecursionError):
        print("policy: ERROR input too large or too deeply nested to check", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001 - an internal failure must never read as findings (exit 1)
        print("policy: ERROR internal failure", file=sys.stderr)
        return 2
    for line in findings:
        print(line)
    if findings:
        print(f"policy: FAIL ({len(findings)} findings, {count} files)", file=sys.stderr)
        return 1
    print(f"policy: PASS ({count} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
