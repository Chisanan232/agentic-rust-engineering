#!/usr/bin/env python3
"""Validate ARE schemas and their fixtures (see docs/adr/0005). Fails closed.

Schemas are `schemas/<name>.v<N>.json` (JSON Schema 2020-12, restricted to the
keyword subset below). Fixtures are `schemas/fixtures/<name>/v<N>/valid/*.json`
and `.../invalid/*.json`; every valid fixture must validate and every invalid
fixture must be rejected. Reads the git index, not the working tree. Findings
name the rule and location only.

Supported keywords: $schema $id $comment title description $defs $ref type enum
const required properties additionalProperties items minItems maxItems
uniqueItems minimum maximum minLength maxLength pattern allOf anyOf oneOf not
if then else. Any other keyword in a schema is a finding, so a schema can never
rely on a rule this validator silently ignores. `$ref` resolves only to
`#/$defs/<name>` or `<file>#/$defs/<name>` inside `schemas/`.

Usage: check_schemas.py [repo-root]
Exit:  0 clean, 1 findings, 2 usage or environment error.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_FILE_RE = re.compile(r"schemas/([a-z][a-z0-9-]*)\.v([1-9][0-9]*)\.json\Z")
FIXTURE_RE = re.compile(r"schemas/fixtures/([^/]+)/v([1-9][0-9]*)/(valid|invalid)/([^/]+\.json)\Z")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+-]+\Z")
KEYWORDS = {
    "$schema", "$id", "$comment", "title", "description", "$defs", "$ref", "type", "enum",
    "const", "required", "properties", "additionalProperties", "items", "minItems",
    "maxItems", "uniqueItems", "minimum", "maximum", "minLength", "maxLength", "pattern",
    "allOf", "anyOf", "oneOf", "not", "if", "then", "else",
}
TYPES = {"null", "boolean", "object", "array", "string", "number", "integer"}
MAX_DEPTH = 64
MAX_JSON_BYTES = 1_000_000
REPO_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT",
    "GIT_EXTERNAL_DIFF",
)


class EnvError(Exception):
    """The check could not complete; never convert this into a pass."""


class SchemaError(Exception):
    """A schema uses something outside the supported subset."""


def git(root: str, *args: str) -> bytes:
    try:
        env = {
            k: v for k, v in os.environ.items()
            if k not in REPO_ENV and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
        }
        proc = subprocess.run(
            ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", root, *args],
            capture_output=True, check=False, env=env,
        )
    except OSError as exc:
        raise EnvError(f"cannot run git: {exc.strerror}") from exc
    if proc.returncode != 0:
        raise EnvError(f"git {args[0]} failed with exit {proc.returncode}")
    return proc.stdout


def show(path: str) -> str:
    return path if SAFE_PATH.match(path) else json.dumps(path)


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate key")
    return dict(pairs)


def _reject_constant(name: str) -> None:
    raise ValueError(name)


def load_json(data: bytes) -> object:
    if len(data) > MAX_JSON_BYTES:
        raise ValueError("too large")
    return json.loads(
        data.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_reject_constant,
    )


# ---------------------------------------------------------------- validation

def type_of(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "integer" if value.is_integer() else "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def is_number(value: object) -> bool:
    return type_of(value) in ("integer", "number")


def json_equal(a: object, b: object) -> bool:
    """JSON equality: booleans never equal numbers, 1 equals 1.0."""
    ta, tb = type_of(a), type_of(b)
    if ta in ("integer", "number") and tb in ("integer", "number"):
        return a == b
    if ta != tb:
        return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    return a == b


def check_schema(schema: object, loader, where: str = "#", depth: int = 0) -> None:
    """Raise SchemaError unless `schema` stays inside the supported subset."""
    if depth > MAX_DEPTH:
        raise SchemaError(f"{where}: nesting too deep")
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise SchemaError(f"{where}: schema must be an object or boolean")
    for key in schema:
        if key not in KEYWORDS:
            raise SchemaError(f"{where}: unsupported keyword {key!r}")
    if "type" in schema:
        t = schema["type"]
        names = t if isinstance(t, list) else [t]
        if not names or not all(isinstance(n, str) and n in TYPES for n in names):
            raise SchemaError(f"{where}: invalid type")
    if "enum" in schema and not (isinstance(schema["enum"], list) and schema["enum"]):
        raise SchemaError(f"{where}: enum must be a non-empty array")
    if "required" in schema and not (
        isinstance(schema["required"], list) and all(isinstance(r, str) for r in schema["required"])
    ):
        raise SchemaError(f"{where}: required must be an array of strings")
    for key in ("minItems", "maxItems", "minLength", "maxLength"):
        if key in schema and not (isinstance(schema[key], int) and not isinstance(schema[key], bool) and schema[key] >= 0):
            raise SchemaError(f"{where}: {key} must be a non-negative integer")
    for key in ("minimum", "maximum"):
        if key in schema and not is_number(schema[key]):
            raise SchemaError(f"{where}: {key} must be a number")
    if "uniqueItems" in schema and not isinstance(schema["uniqueItems"], bool):
        raise SchemaError(f"{where}: uniqueItems must be a boolean")
    if "pattern" in schema:
        try:
            re.compile(schema["pattern"])
        except (re.error, TypeError) as exc:
            raise SchemaError(f"{where}: invalid pattern") from exc
        if re.search(r"\\[AZz]|\(\?[A-Za-z-]", schema["pattern"]):
            raise SchemaError(f"{where}: pattern uses a construct ECMA-262 lacks")
    if "$ref" in schema:
        loader(schema["$ref"], None)  # raises SchemaError when unresolved
    for key in ("properties", "$defs"):
        if key in schema:
            if not isinstance(schema[key], dict):
                raise SchemaError(f"{where}: {key} must be an object")
            for name, sub in schema[key].items():
                check_schema(sub, loader, f"{where}/{key}/{name}", depth + 1)
    for key in ("additionalProperties", "items", "not", "if", "then", "else"):
        if key in schema:
            check_schema(schema[key], loader, f"{where}/{key}", depth + 1)
    for key in ("allOf", "anyOf", "oneOf"):
        if key in schema:
            if not (isinstance(schema[key], list) and schema[key]):
                raise SchemaError(f"{where}: {key} must be a non-empty array")
            for i, sub in enumerate(schema[key]):
                check_schema(sub, loader, f"{where}/{key}/{i}", depth + 1)


def validate(instance: object, schema: object, loader, depth: int = 0, cur: str | None = None) -> list[str]:
    """Return a list of error strings; empty means valid. `schema` must be checked."""
    if depth > MAX_DEPTH:
        # Raise instead of returning an error string: `not`, `if` and `anyOf` would
        # otherwise turn the guard's error into a pass.
        raise SchemaError("nesting too deep")
    if schema is True:
        return []
    if schema is False:
        return ["false schema"]
    assert isinstance(schema, dict)
    errors: list[str] = []
    if "$ref" in schema:
        target, target_file = loader(schema["$ref"], cur)
        errors += validate(instance, target, loader, depth + 1, target_file)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        actual = type_of(instance)
        if not any(actual == n or (n == "number" and actual == "integer") for n in names):
            errors.append("type")
    if "enum" in schema and not any(json_equal(instance, e) for e in schema["enum"]):
        errors.append("enum")
    if "const" in schema and not json_equal(instance, schema["const"]):
        errors.append("const")
    if isinstance(instance, dict):
        for name in schema.get("required", []):
            if name not in instance:
                errors.append(f"required:{name}")
        props = schema.get("properties", {})
        for name, sub in props.items():
            if name in instance:
                errors += [f"{name}/{e}" for e in validate(instance[name], sub, loader, depth + 1, cur)]
        if "additionalProperties" in schema:
            extra = schema["additionalProperties"]
            for name in instance:
                if name not in props:
                    if extra is False:
                        errors.append(f"additional:{name}")
                    elif extra is not True:
                        errors += [f"{name}/{e}" for e in validate(instance[name], extra, loader, depth + 1, cur)]
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append("minItems")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append("maxItems")
        if schema.get("uniqueItems"):
            for i, a in enumerate(instance):
                if any(json_equal(a, b) for b in instance[i + 1:]):
                    errors.append("uniqueItems")
                    break
        if "items" in schema:
            for i, item in enumerate(instance):
                errors += [f"{i}/{e}" for e in validate(item, schema["items"], loader, depth + 1, cur)]
    if is_number(instance):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append("minimum")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append("maximum")
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append("minLength")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append("maxLength")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append("pattern")
    for sub in schema.get("allOf", []):
        errors += validate(instance, sub, loader, depth + 1, cur)
    if "anyOf" in schema and not any(not validate(instance, s, loader, depth + 1, cur) for s in schema["anyOf"]):
        errors.append("anyOf")
    if "oneOf" in schema:
        matches = sum(1 for s in schema["oneOf"] if not validate(instance, s, loader, depth + 1, cur))
        if matches != 1:
            errors.append("oneOf")
    if "not" in schema and not validate(instance, schema["not"], loader, depth + 1, cur):
        errors.append("not")
    if "if" in schema:
        branch = "then" if not validate(instance, schema["if"], loader, depth + 1, cur) else "else"
        if branch in schema:
            errors += validate(instance, schema[branch], loader, depth + 1, cur)
    return errors


# ------------------------------------------------------------------- repo scan

def make_loader(schemas: dict[str, object], current: str):
    """Resolve `#/$defs/x` and `<file>#/$defs/x`; return (schema, file that holds it).

    A local ref resolves against the file that contains the `$ref`, so `cur` must
    follow every hop; defaulting to `current` is only right for the root schema.
    """
    def load(ref: object, cur: str | None = None) -> tuple[object, str]:
        if not isinstance(ref, str) or "#/$defs/" not in ref:
            raise SchemaError(f"unsupported $ref {ref!r}")
        file, _, name = ref.partition("#/$defs/")
        file = file or cur or current
        doc = schemas.get(file)
        if not isinstance(doc, dict) or not isinstance(doc.get("$defs"), dict) or name not in doc["$defs"]:
            raise SchemaError(f"unresolved $ref {ref!r}")
        return doc["$defs"][name], file
    return load


def scan(root: str) -> tuple[list[str], int]:
    if git(root, "rev-parse", "--is-inside-work-tree").strip() != b"true":
        raise EnvError("not inside a git work tree")
    top = git(root, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    root = top or root
    entries: dict[str, tuple[str, str]] = {}
    for raw in filter(None, git(root, "ls-files", "-s", "-z").split(b"\x00")):
        meta, _, raw_path = raw.partition(b"\t")
        parts = meta.split()
        entries[raw_path.decode("utf-8", "replace")] = (parts[0].decode(), parts[1].decode())
    findings: list[str] = []

    def report(rule: str, path: str) -> None:
        findings.append(f"schemas: {rule} at {show(path)}")

    def read(path: str) -> object:
        mode, sha = entries[path]
        if mode != "100644":
            raise ValueError("not a regular file")
        return load_json(git(root, "cat-file", "blob", sha))

    schemas: dict[str, object] = {}
    names: dict[str, tuple[str, str]] = {}
    for path in sorted(entries):
        if not path.startswith("schemas/") or path.startswith("schemas/fixtures/"):
            continue
        m = SCHEMA_FILE_RE.match(path)
        if not m:
            report("schema-name-invalid", path)
            continue
        file = path.rsplit("/", 1)[-1]
        try:
            doc = read(path)
        except (ValueError, UnicodeDecodeError):
            report("schema-unparseable", path)
            continue
        schemas[file] = doc
        names[file] = (m.group(1), m.group(2))
    for file, doc in schemas.items():
        path = f"schemas/{file}"
        if not isinstance(doc, dict) or doc.get("$schema") != DIALECT:
            report("schema-dialect-missing", path)
            continue
        if doc.get("$id") != file:
            report("schema-id-mismatch", path)
        try:
            check_schema(doc, make_loader(schemas, file))
        except SchemaError:
            report("schema-unsupported", path)
    count = 0
    seen: set[tuple[str, str]] = set()
    for path in sorted(entries):
        if not path.startswith("schemas/fixtures/"):
            continue
        m = FIXTURE_RE.match(path)
        if not m:
            report("fixture-path-invalid", path)
            continue
        name, major, kind, _ = m.groups()
        file = f"{name}.v{major}.json"
        if file not in schemas:
            report("fixtures-orphan", path)
            continue
        count += 1
        seen.add((file, kind))
        try:
            instance = read(path)
        except (ValueError, UnicodeDecodeError):
            report("fixture-unparseable", path)
            continue
        doc = schemas[file]
        if not isinstance(doc, dict) or doc.get("$schema") != DIALECT:
            continue
        loader = make_loader(schemas, file)
        try:
            check_schema(doc, loader)
        except SchemaError:
            continue  # already reported as schema-unsupported
        try:
            errors = validate(instance, doc, loader)
        except SchemaError:
            report("fixture-validation-error", path)
            continue
        if kind == "valid" and errors:
            report("fixture-valid-rejected", path)
        elif kind == "invalid" and not errors:
            report("fixture-invalid-accepted", path)
    for file, doc in sorted(schemas.items()):
        if file.startswith("common."):
            continue
        for kind in ("valid", "invalid"):
            if (file, kind) not in seen:
                report(f"fixtures-{kind}-missing", f"schemas/{file}")
    return findings, count + len(schemas)


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print("usage: check_schemas.py [repo-root]", file=sys.stderr)
        return 2
    root = argv[1] if len(argv) == 2 else "."
    try:
        findings, count = scan(root)
    except EnvError as exc:
        print(f"schemas: ERROR {exc}", file=sys.stderr)
        return 2
    except (MemoryError, RecursionError):
        print("schemas: ERROR input too large or too deeply nested to check", file=sys.stderr)
        return 2
    for line in findings:
        print(line)
    if findings:
        print(f"schemas: FAIL ({len(findings)} findings, {count} files)", file=sys.stderr)
        return 1
    print(f"schemas: PASS ({count} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
