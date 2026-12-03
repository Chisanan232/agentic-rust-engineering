"""Behavioural tests for scripts/check_schemas.py.

Part 1 exercises the validator functions directly: every supported keyword has a
positive and a negative case. Part 2 runs the script against throwaway git repos
and asserts rule and location in the output. Part 3 runs the real repository
schemas and, when `jsonschema` is installed, cross-checks every verdict.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "check_schemas.py"
REPO = SCRIPT.parent.parent
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
DIALECT = "https://json-schema.org/draft/2020-12/schema"

_spec = importlib.util.spec_from_file_location("check_schemas", SCRIPT)
cs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cs)  # type: ignore[union-attr]


def run_git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=ENV)


def no_loader(ref: object, cur: str | None = None) -> object:
    raise cs.SchemaError("no refs in this test")


def valid(schema: object, instance: object) -> bool:
    cs.check_schema(schema, no_loader)
    return not cs.validate(instance, schema, no_loader)


NOBAD = object()  # the case has no instance that must fail

# (keyword, schema, instance that must pass, instance that must fail)
KEYWORD_CASES = [
    ("type", {"type": "string"}, "a", 1),
    ("type-list", {"type": ["string", "null"]}, None, 1),
    ("type-integer-float", {"type": "integer"}, 2.0, 2.5),
    ("type-number-accepts-integer", {"type": "number"}, 2, "2"),
    ("type-bool-not-integer", {"type": "integer"}, 1, True),
    ("enum", {"enum": ["a", 1]}, 1, "b"),
    ("enum-bool-vs-number", {"enum": [1]}, 1, True),
    ("const", {"const": {"a": [1]}}, {"a": [1]}, {"a": [2]}),
    ("const-1-equals-1.0", {"const": 1}, 1.0, 2),
    ("required", {"required": ["a"]}, {"a": 1}, {}),
    ("required-ignores-non-objects", {"required": ["a"]}, 5, NOBAD),
    ("properties", {"properties": {"a": {"type": "integer"}}}, {"a": 1, "b": "x"}, {"a": "x"}),
    ("additionalProperties-false", {"properties": {"a": {}}, "additionalProperties": False}, {"a": 1}, {"a": 1, "b": 2}),
    ("additionalProperties-schema", {"additionalProperties": {"type": "integer"}}, {"x": 1}, {"x": "y"}),
    ("additionalProperties-true", {"properties": {"a": {}}, "additionalProperties": True}, {"b": 1}, NOBAD),
    ("items", {"items": {"type": "integer"}}, [1, 2], [1, "x"]),
    ("minItems", {"minItems": 2}, [1, 2], [1]),
    ("maxItems", {"maxItems": 1}, [1], [1, 2]),
    ("uniqueItems", {"uniqueItems": True}, [1, 2], [1, 1]),
    ("uniqueItems-bool-distinct-from-number", {"uniqueItems": True}, [1, True], [{"a": 1}, {"a": 1}]),
    ("minimum", {"minimum": 3}, 3, 2),
    ("maximum", {"maximum": 3}, 3, 4),
    ("minLength", {"minLength": 2}, "ab", "a"),
    ("maxLength", {"maxLength": 2}, "ab", "abc"),
    ("pattern", {"pattern": "^a+$"}, "aaa", "ab"),
    ("allOf", {"allOf": [{"type": "integer"}, {"minimum": 2}]}, 3, 1),
    ("anyOf", {"anyOf": [{"type": "integer"}, {"type": "string"}]}, "a", None),
    ("oneOf", {"oneOf": [{"type": "integer"}, {"minimum": 0}]}, -1, 1),
    ("not", {"not": {"type": "string"}}, 1, "a"),
    ("if-then", {"if": {"type": "integer"}, "then": {"minimum": 5}}, "text", 1),
    ("if-else", {"if": {"type": "integer"}, "else": {"type": "string"}}, 1, None),
    ("boolean-schema-true", {"properties": {"a": True}}, {"a": 1}, NOBAD),
    ("boolean-schema-false", {"properties": {"a": False}}, {}, {"a": 1}),
]


class ValidatorKeywordTest(unittest.TestCase):
    def test_each_keyword_accepts_and_rejects(self) -> None:
        for name, schema, good, bad in KEYWORD_CASES:
            with self.subTest(name):
                self.assertTrue(valid(schema, good), f"{name}: good instance rejected")
                if bad is not NOBAD:
                    self.assertFalse(valid(schema, bad), f"{name}: bad instance accepted")

    def test_additional_properties_true_accepts_anything(self) -> None:
        self.assertTrue(valid({"properties": {"a": {}}, "additionalProperties": True}, {"b": 1}))

    def test_ref_resolves_defs_in_same_file(self) -> None:
        schemas = {"a.v1.json": {"$defs": {"n": {"type": "integer"}}}}
        loader = cs.make_loader(schemas, "a.v1.json")
        schema = {"$ref": "#/$defs/n"}
        cs.check_schema(schema, loader)
        self.assertEqual(cs.validate(1, schema, loader), [])
        self.assertTrue(cs.validate("x", schema, loader))

    def test_ref_resolves_defs_in_other_file(self) -> None:
        schemas = {"a.v1.json": {}, "common.v1.json": {"$defs": {"n": {"type": "integer"}}}}
        loader = cs.make_loader(schemas, "a.v1.json")
        schema = {"$ref": "common.v1.json#/$defs/n"}
        cs.check_schema(schema, loader)
        self.assertEqual(cs.validate(1, schema, loader), [])
        self.assertTrue(cs.validate("x", schema, loader))

    def test_local_ref_inside_another_file_resolves_against_that_file(self) -> None:
        """A `$ref` in common.v1.json must not be resolved against the referring schema."""
        schemas = {
            "a.v1.json": {"$defs": {}},
            "common.v1.json": {"$defs": {"outer": {"$ref": "#/$defs/inner"}, "inner": {"type": "integer"}}},
        }
        loader = cs.make_loader(schemas, "a.v1.json")
        schema = {"$ref": "common.v1.json#/$defs/outer"}
        cs.check_schema(schema, loader)
        self.assertEqual(cs.validate(1, schema, loader), [])
        self.assertTrue(cs.validate("x", schema, loader))

    def test_ref_cycle_raises_instead_of_passing(self) -> None:
        schemas = {"a.v1.json": {"$defs": {"x": {"$ref": "#/$defs/x"}}}}
        loader = cs.make_loader(schemas, "a.v1.json")
        with self.assertRaises(cs.SchemaError):
            cs.validate(1, {"$ref": "#/$defs/x"}, loader)

    def test_patterns_ecma_262_lacks_are_refused(self) -> None:
        for pattern in ("(?i)^abc$", "^a\\Z", "\\Aabc", "(?s)a"):
            with self.subTest(pattern), self.assertRaises(cs.SchemaError):
                cs.check_schema({"pattern": pattern}, no_loader)
        cs.check_schema({"pattern": "^(?:a|b)+$"}, no_loader)

    def test_unresolved_or_unsupported_refs_are_refused(self) -> None:
        loader = cs.make_loader({"a.v1.json": {"$defs": {}}}, "a.v1.json")
        for ref in ("#/$defs/missing", "other.json#/$defs/x", "#/properties/a", "http://x.invalid/s#/$defs/a", 5):
            with self.subTest(ref=ref), self.assertRaises(cs.SchemaError):
                cs.check_schema({"$ref": ref}, loader)

    def test_unsupported_keywords_are_refused(self) -> None:
        for keyword in ("format", "dependentRequired", "patternProperties", "$dynamicRef", "unevaluatedProperties", "contains", "prefixItems", "multipleOf", "exclusiveMinimum"):
            with self.subTest(keyword), self.assertRaises(cs.SchemaError):
                cs.check_schema({keyword: 1}, no_loader)

    def test_unsupported_keyword_nested_is_refused(self) -> None:
        for schema in (
            {"properties": {"a": {"format": "x"}}},
            {"items": {"format": "x"}},
            {"allOf": [{"format": "x"}]},
            {"$defs": {"d": {"format": "x"}}},
            {"not": {"format": "x"}},
            {"if": {"format": "x"}},
            {"then": {"format": "x"}},
            {"additionalProperties": {"format": "x"}},
        ):
            with self.subTest(schema), self.assertRaises(cs.SchemaError):
                cs.check_schema(schema, no_loader)

    def test_malformed_keyword_values_are_refused(self) -> None:
        for schema in (
            {"type": "text"}, {"type": []}, {"type": [1]}, {"enum": []}, {"enum": "a"},
            {"required": "a"}, {"required": [1]}, {"minItems": -1}, {"minItems": True},
            {"minLength": 1.5}, {"minimum": "1"}, {"maximum": True}, {"uniqueItems": 1},
            {"pattern": "("}, {"pattern": 5}, {"properties": []}, {"$defs": []},
            {"allOf": []}, {"anyOf": {}}, {"oneOf": "x"}, 5, "string", None, [],
        ):
            with self.subTest(schema), self.assertRaises(cs.SchemaError):
                cs.check_schema(schema, no_loader)

    def test_deep_nesting_is_refused_not_crashed(self) -> None:
        schema: object = {"type": "string"}
        for _ in range(cs.MAX_DEPTH + 5):
            schema = {"not": schema}
        with self.assertRaises(cs.SchemaError):
            cs.check_schema(schema, no_loader)

    def test_validation_depth_guard(self) -> None:
        schema: object = {"type": "string"}
        for _ in range(cs.MAX_DEPTH + 5):
            schema = {"not": schema}
        with self.assertRaises(cs.SchemaError):
            cs.validate("x", schema, no_loader)

    def test_load_json_rejects_duplicates_constants_oversize_and_bad_utf8(self) -> None:
        for data in (b'{"a":1,"a":2}', b"NaN", b"Infinity", b"-Infinity", b"\xff", b"{", b"x" * (cs.MAX_JSON_BYTES + 1)):
            with self.subTest(data[:12]), self.assertRaises(ValueError):
                cs.load_json(data)
        self.assertEqual(cs.load_json(b'{"a": [1, 2.5]}'), {"a": [1, 2.5]})


class ScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()
        run_git(self.repo, "init", "-q")
        run_git(self.repo, "config", "user.email", "t@example.invalid")
        run_git(self.repo, "config", "user.name", "t")

    def add(self, name: str, text: str | dict, mode: str | None = None) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
        run_git(self.repo, "add", "--", name)
        if mode:
            run_git(self.repo, "update-index", "--chmod=+x", "--", name)

    def schema(self, name: str = "demo", major: int = 1, **extra: object) -> None:
        body = {"$schema": DIALECT, "$id": f"{name}.v{major}.json", "type": "object", "required": ["a"],
                "properties": {"a": {"type": "integer"}}, **extra}
        self.add(f"schemas/{name}.v{major}.json", body)

    def fixture(self, kind: str, name: str, body: object, schema: str = "demo", major: int = 1) -> None:
        self.add(f"schemas/fixtures/{schema}/v{major}/{kind}/{name}.json", body if isinstance(body, str) else json.dumps(body))

    def good_repo(self) -> None:
        self.schema()
        self.fixture("valid", "ok", {"a": 1})
        self.fixture("invalid", "no", {})

    def scan(self, root: Path | None = None, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-I", str(SCRIPT), str(root or self.repo), *extra],
                              capture_output=True, text=True, check=False, env=ENV)

    def assert_finding(self, rule: str, location: str) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, rf"(?m)^schemas: {re.escape(rule)} at {re.escape(location)}$")

    def test_empty_repository_is_clean(self) -> None:
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("schemas: PASS (0 files)", proc.stdout)

    def test_good_repository_is_clean(self) -> None:
        self.good_repo()
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("schemas: PASS (3 files)", proc.stdout)

    def test_schema_name_invalid(self) -> None:
        self.add("schemas/Bad_Name.json", {})
        self.assert_finding("schema-name-invalid", "schemas/Bad_Name.json")

    def test_schema_version_zero_is_invalid_name(self) -> None:
        self.add("schemas/demo.v0.json", {})
        self.assert_finding("schema-name-invalid", "schemas/demo.v0.json")

    def test_schema_nested_directory_is_invalid_name(self) -> None:
        self.add("schemas/sub/demo.v1.json", {})
        self.assert_finding("schema-name-invalid", "schemas/sub/demo.v1.json")

    def test_schema_unparseable(self) -> None:
        self.add("schemas/demo.v1.json", "{ not json")
        self.assert_finding("schema-unparseable", "schemas/demo.v1.json")

    def test_schema_duplicate_key_is_unparseable(self) -> None:
        self.add("schemas/demo.v1.json", '{"$schema": "x", "$schema": "y"}')
        self.assert_finding("schema-unparseable", "schemas/demo.v1.json")

    def test_schema_executable_mode_is_unparseable(self) -> None:
        self.add("schemas/demo.v1.json", {"$schema": DIALECT, "$id": "demo.v1.json"}, mode="x")
        self.assert_finding("schema-unparseable", "schemas/demo.v1.json")

    def test_schema_dialect_missing(self) -> None:
        self.add("schemas/demo.v1.json", {"$id": "demo.v1.json"})
        self.assert_finding("schema-dialect-missing", "schemas/demo.v1.json")

    def test_schema_dialect_wrong(self) -> None:
        self.add("schemas/demo.v1.json", {"$schema": "http://json-schema.org/draft-07/schema#", "$id": "demo.v1.json"})
        self.assert_finding("schema-dialect-missing", "schemas/demo.v1.json")

    def test_schema_not_an_object(self) -> None:
        self.add("schemas/demo.v1.json", "[]")
        self.assert_finding("schema-dialect-missing", "schemas/demo.v1.json")

    def test_schema_id_mismatch(self) -> None:
        self.schema()
        self.add("schemas/demo.v1.json", {"$schema": DIALECT, "$id": "other.v1.json"})
        self.fixture("valid", "ok", {})
        self.fixture("invalid", "no", 1)
        self.assert_finding("schema-id-mismatch", "schemas/demo.v1.json")

    def test_schema_unsupported_keyword(self) -> None:
        self.schema(format="date")
        self.assert_finding("schema-unsupported", "schemas/demo.v1.json")

    def test_schema_unresolved_ref(self) -> None:
        self.schema(properties={"a": {"$ref": "#/$defs/missing"}})
        self.assert_finding("schema-unsupported", "schemas/demo.v1.json")

    def test_fixture_path_invalid(self) -> None:
        self.good_repo()
        self.add("schemas/fixtures/demo/v1/maybe/x.json", {})
        self.assert_finding("fixture-path-invalid", "schemas/fixtures/demo/v1/maybe/x.json")

    def test_fixture_not_json_extension_is_invalid_path(self) -> None:
        self.good_repo()
        self.add("schemas/fixtures/demo/v1/valid/x.txt", "{}")
        self.assert_finding("fixture-path-invalid", "schemas/fixtures/demo/v1/valid/x.txt")

    def test_fixtures_orphan(self) -> None:
        self.add("schemas/fixtures/ghost/v1/valid/x.json", {})
        self.assert_finding("fixtures-orphan", "schemas/fixtures/ghost/v1/valid/x.json")

    def test_fixture_for_other_major_is_orphan(self) -> None:
        self.good_repo()
        self.fixture("valid", "x", {"a": 1}, major=2)
        self.assert_finding("fixtures-orphan", "schemas/fixtures/demo/v2/valid/x.json")

    def test_fixture_unparseable(self) -> None:
        self.good_repo()
        self.fixture("valid", "broken", "{ nope")
        self.assert_finding("fixture-unparseable", "schemas/fixtures/demo/v1/valid/broken.json")

    def test_valid_fixture_rejected(self) -> None:
        self.good_repo()
        self.fixture("valid", "bad", {"a": "text"})
        self.assert_finding("fixture-valid-rejected", "schemas/fixtures/demo/v1/valid/bad.json")

    def test_invalid_fixture_accepted(self) -> None:
        self.good_repo()
        self.fixture("invalid", "fine", {"a": 1})
        self.assert_finding("fixture-invalid-accepted", "schemas/fixtures/demo/v1/invalid/fine.json")

    def test_valid_fixtures_missing(self) -> None:
        self.schema()
        self.fixture("invalid", "no", {})
        self.assert_finding("fixtures-valid-missing", "schemas/demo.v1.json")

    def test_invalid_fixtures_missing(self) -> None:
        self.schema()
        self.fixture("valid", "ok", {"a": 1})
        self.assert_finding("fixtures-invalid-missing", "schemas/demo.v1.json")

    def test_common_schema_needs_no_fixtures(self) -> None:
        self.add("schemas/common.v1.json", {"$schema": DIALECT, "$id": "common.v1.json", "$defs": {"n": {"type": "integer"}}})
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_other_files_with_common_prefix_need_fixtures(self) -> None:
        self.add("schemas/common-extra.v1.json", {"$schema": DIALECT, "$id": "common-extra.v1.json"})
        self.assert_finding("fixtures-valid-missing", "schemas/common-extra.v1.json")

    def test_cross_file_ref_is_validated(self) -> None:
        self.add("schemas/common.v1.json", {"$schema": DIALECT, "$id": "common.v1.json", "$defs": {"n": {"type": "integer"}}})
        self.schema(properties={"a": {"$ref": "common.v1.json#/$defs/n"}})
        self.fixture("valid", "ok", {"a": 1})
        self.fixture("invalid", "no", {"a": "x"})
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_fixture_hitting_a_ref_cycle_is_reported_not_skipped(self) -> None:
        self.add("schemas/demo.v1.json", {"$schema": DIALECT, "$id": "demo.v1.json", "$ref": "#/$defs/x",
                                           "$defs": {"x": {"$ref": "#/$defs/x"}}})
        self.fixture("valid", "ok", {})
        self.fixture("invalid", "no", 1)
        self.assert_finding("fixture-validation-error", "schemas/fixtures/demo/v1/valid/ok.json")

    def test_fixture_nested_past_the_depth_guard_is_reported_not_skipped(self) -> None:
        self.add("schemas/demo.v1.json", {"$schema": DIALECT, "$id": "demo.v1.json", "type": "object",
                                           "properties": {"n": {"$ref": "#/$defs/node"}},
                                           "$defs": {"node": {"type": "array", "items": {"$ref": "#/$defs/node"}}}})
        self.fixture("valid", "ok", {"n": []})
        self.fixture("invalid", "deep", "{\"n\": " + "[" * 100 + "1" + "]" * 100 + "}")
        self.assert_finding("fixture-validation-error", "schemas/fixtures/demo/v1/invalid/deep.json")

    def test_path_with_unsafe_characters_is_json_escaped(self) -> None:
        self.add("schemas/bad\"name.json", {})
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertIn('schemas: schema-name-invalid at "schemas/bad\\"name.json"', proc.stdout)

    def test_findings_do_not_echo_file_content(self) -> None:
        self.add("schemas/demo.v1.json", "{ SECRET-MARKER-123")
        proc = self.scan()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("SECRET-MARKER-123", proc.stdout + proc.stderr)

    def test_reads_index_not_working_tree(self) -> None:
        self.good_repo()
        (self.repo / "schemas/fixtures/demo/v1/valid/ok.json").write_text('{"a": "text"}', encoding="utf-8")
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_untracked_files_are_ignored(self) -> None:
        self.good_repo()
        (self.repo / "schemas/Untracked_Name.json").write_text("{}", encoding="utf-8")
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_non_schema_files_are_ignored(self) -> None:
        self.add("docs/Weird_Name.json", "{ not json")
        proc = self.scan()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_not_a_repository_is_environment_error(self) -> None:
        with tempfile.TemporaryDirectory() as plain:
            proc = self.scan(Path(plain))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("schemas: ERROR", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_missing_git_is_environment_error(self) -> None:
        env = {**ENV, "PATH": os.devnull}
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.repo)], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)

    def test_too_many_arguments_is_usage_error(self) -> None:
        proc = self.scan(self.repo, "extra")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("usage", proc.stderr)

    def test_hostile_git_environment_does_not_redirect_the_scan(self) -> None:
        self.good_repo()
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        run_git(other, "init", "-q")
        env = {**ENV, "GIT_DIR": str(other / ".git"), "GIT_INDEX_FILE": str(other / "nonexistent-index")}
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.repo)], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(3 files)", proc.stdout)

    def test_deeply_nested_fixture_does_not_crash(self) -> None:
        self.good_repo()
        self.fixture("valid", "deep", "[" * 5000 + "]" * 5000)
        proc = self.scan()
        self.assertIn(proc.returncode, (1, 2))
        self.assertNotIn("Traceback", proc.stderr)


class RepositorySchemasTest(unittest.TestCase):
    """The committed schemas pass the checker, and a second validator agrees."""

    def test_repository_passes_the_checker(self) -> None:
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), str(REPO)], capture_output=True, text=True, check=False, env=ENV)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def _copy_real_schemas_into_repo(self, tmp: str) -> Path:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        run_git(repo, "init", "-q")
        for src in sorted((REPO / "schemas").rglob("*.json")):
            dst = repo / src.relative_to(REPO)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        run_git(repo, "add", "-A")
        return repo

    def _scan_weakened(self, mutate) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._copy_real_schemas_into_repo(tmp)
            path = repo / "schemas" / "verification-receipt.v1.json"
            doc = json.loads(path.read_text(encoding="utf-8"))
            mutate(doc)
            path.write_text(json.dumps(doc), encoding="utf-8")
            run_git(repo, "add", "-A")
            return subprocess.run([sys.executable, "-I", str(SCRIPT), str(repo)], capture_output=True, text=True, check=False, env=ENV)

    def test_copied_real_schemas_pass(self) -> None:
        proc = self._scan_weakened(lambda doc: None)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_gutting_the_receipt_rules_is_caught(self) -> None:
        proc = self._scan_weakened(lambda doc: doc.update(allOf=[True]))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^schemas: fixture-invalid-accepted at schemas/fixtures/verification-receipt/v1/invalid/pass-zero-ran\.json$")

    def test_dropping_each_conditional_rule_is_caught(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            n = len(json.loads((REPO / "schemas" / "verification-receipt.v1.json").read_text(encoding="utf-8"))["allOf"])
        for i in range(n):
            with self.subTest(rule=i):
                proc = self._scan_weakened(lambda doc, i=i: doc["allOf"].pop(i))
                self.assertEqual(proc.returncode, 1, f"rule {i} can be dropped unnoticed")
                self.assertIn("fixture-invalid-accepted", proc.stdout)

    def test_dropping_the_common_vocabulary_check_is_caught(self) -> None:
        proc = self._scan_weakened(lambda doc: doc["properties"].update(state={}))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

    ANNOTATIONS = ("description", "title", "$comment")
    # Dialect and identity keys are checked by the scan itself, not by fixtures.
    SCAN_CHECKED_KEYS = ("$schema", "$id")
    # Known accidental equivalences: deleting the keyword changes no verdict, but only
    # by accident of another rule. Each needs a recorded reason.
    ACCIDENTAL = {
        ("verification-receipt", ("type",)): "a non-object still fails because the NOT_RUN rule's `not` matches it vacuously",
        ("eval-result", ("$defs", "run", "type")): "a non-object run still fails because the `not` in the manifest rule matches it vacuously",
    }
    # Schemas pinned by fixtures, with the common definitions each one depends on.
    PINNED = {
        "verification-receipt": ("evidence_item", "test_counts", "tool_invocation", "evidence_kind", "verification_state"),
        "eval-case": ("sha256", "verification_state"),
        "eval-result": ("sha256",),
        "policy": (),
        "team-transcript": ("sha256", "verification_state"),
        "run-ledger": (),
        "scorer-record": ("sha256", "verification_state"),
    }

    @staticmethod
    def _paths(node: object, prefix: tuple = ()):
        if isinstance(node, dict):
            for key in node:
                yield prefix + (key,)
                yield from RepositorySchemasTest._paths(node[key], prefix + (key,))
        elif isinstance(node, list):
            for i in range(len(node)):
                yield prefix + (i,)
                yield from RepositorySchemasTest._paths(node[i], prefix + (i,))

    @staticmethod
    def _without(doc: dict, path: tuple) -> dict:
        doc = json.loads(json.dumps(doc))
        cur = doc
        for part in path[:-1]:
            cur = cur[part]
        if isinstance(cur, list):
            cur.pop(path[-1])
        else:
            del cur[path[-1]]
        return doc

    @staticmethod
    def _node(doc: object, path: tuple) -> object:
        for part in path:
            doc = doc[part]
        return doc

    def _implied(self, doc: dict, path: tuple) -> bool:
        """True when deleting `path` changes nothing because a sibling keyword already implies it."""
        if path[-1] in self.ANNOTATIONS:
            return True
        if "if" in path and "required" in path:
            return True  # `if.required` is implied by the run or top-level `required` of the same properties
        if path[-1] == "minLength":
            sibling = self._node(doc, path[:-1])
            return isinstance(sibling, dict) and sibling.get("pattern") == "\\S"  # `\S` rejects the empty string
        return False

    def _fixtures_reject_or_accept_correctly(self, schemas: dict, name: str = "verification-receipt") -> bool:
        """True when every fixture of `name` gets its expected verdict from the given schemas."""
        file = f"{name}.v1.json"
        loader = cs.make_loader(schemas, file)
        doc = schemas[file]
        try:
            cs.check_schema(doc, loader)
            for path, expect_valid in self._fixtures():
                if path.parts[-4] != name or path.parts[-3] != "v1":
                    continue  # this helper loads the v1 schema; later versions have their own fixtures
                instance = json.loads(path.read_text(encoding="utf-8"))
                if bool(cs.validate(instance, doc, loader)) == expect_valid:
                    return False
        except cs.SchemaError:
            return False
        return True

    def _unpinned(self, name: str) -> list[str]:
        schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (REPO / "schemas").glob("*.v*.json")}
        self.assertTrue(self._fixtures_reject_or_accept_correctly(schemas, name), f"{name}: unmutated schemas must be consistent")
        doc = schemas[f"{name}.v1.json"]
        out = []
        for path in self._paths(doc):
            if self._implied(doc, path) or path[0] in self.SCAN_CHECKED_KEYS or (name, path) in self.ACCIDENTAL:
                continue
            mutated = {**schemas, f"{name}.v1.json": self._without(doc, path)}
            if self._fixtures_reject_or_accept_correctly(mutated, name):
                out.append(f"{name}:" + "/".join(map(str, path)))
        defs = schemas["common.v1.json"]["$defs"]
        for path in self._paths(defs):
            if path[0] not in self.PINNED[name] or self._implied(defs, path):
                continue
            common = {**schemas["common.v1.json"], "$defs": self._without(defs, path)}
            if self._fixtures_reject_or_accept_correctly({**schemas, "common.v1.json": common}, name):
                out.append("common:" + "/".join(map(str, path)))
        return out

    def test_every_keyword_of_each_schema_is_pinned_by_a_fixture(self) -> None:
        """Deleting any single keyword of a schema, or of the common defs it uses, must change a fixture verdict."""
        for name in self.PINNED:
            with self.subTest(name):
                self.assertEqual(self._unpinned(name), [], "keyword deletions no fixture notices")


    def test_common_vocabularies_accept_and_reject(self) -> None:
        schemas = {"common.v1.json": json.loads((REPO / "schemas" / "common.v1.json").read_text(encoding="utf-8"))}
        loader = cs.make_loader(schemas, "common.v1.json")
        digest = "a" * 64
        cases = [
            ("sha256", digest, ["A" * 64, "a" * 63, digest + "\n", 5]),
            ("decision_outcome", "BLOCKED", ["blocked", "MAYBE"]),
            ("reason_code", "missing_tool", ["unknown_code", ""]),
            ("evidence_kind", "user_reported", ["guessed", "OBSERVED"]),
            ("verification_state", "EMPTY_SELECTION", ["empty", "PASSED"]),
            ("test_counts", {"ran": 1, "passed": 1, "failed": 0}, [{"ran": 1}, {"ran": -1, "passed": 0, "failed": 0}, {"ran": 1, "passed": 1, "failed": 0, "extra": 1}]),
            ("tool_invocation", {"tool": "cargo", "args": ["test"], "exit": 0}, [{"tool": "cargo", "args": ["test"]}, {"tool": "", "args": [], "exit": 0}, {"tool": "cargo", "args": [1], "exit": 0}, {"tool": "cargo", "args": [], "exit": 300}]),
            ("evidence_item", {"kind": "observed", "text": "ok"}, [{"kind": "observed"}, {"kind": "observed", "text": "   "}, {"kind": "x", "text": "ok"}]),
        ]
        for name, good, bad_values in cases:
            schema = {"$ref": f"#/$defs/{name}"}
            with self.subTest(name, value="good"):
                self.assertEqual(cs.validate(good, schema, loader), [])
            for bad in bad_values:
                with self.subTest(name, bad=repr(bad)[:40]):
                    self.assertTrue(cs.validate(bad, schema, loader))

    def _fixtures(self) -> list[tuple[Path, bool]]:
        out = []
        for path in sorted((REPO / "schemas" / "fixtures").glob("*/v*/*/*.json")):
            out.append((path, path.parent.name == "valid"))
        return out

    def test_fixtures_exist_for_every_non_common_schema(self) -> None:
        names = {p.name.rsplit(".v", 1)[0] for p in (REPO / "schemas").glob("*.v*.json") if not p.name.startswith("common.")}
        have = {p.parts[-4] for p, _ in self._fixtures()}
        self.assertEqual(names, have)

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "NOT_RUN: jsonschema is not installed")
    def test_jsonschema_agrees_on_every_fixture(self) -> None:
        import jsonschema
        from referencing import Registry, Resource

        docs = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (REPO / "schemas").glob("*.v*.json")}
        registry = Registry().with_resources([(name, Resource.from_contents(doc)) for name, doc in docs.items()])
        checked = 0
        for path, expect_valid in self._fixtures():
            name, major = path.parts[-4], path.parts[-3]
            schema = docs[f"{name}.{major}.json"]
            validator = jsonschema.Draft202012Validator(schema, registry=registry)
            got = validator.is_valid(json.loads(path.read_text(encoding="utf-8")))
            self.assertEqual(got, expect_valid, f"{path.relative_to(REPO)}: jsonschema says {got}")
            checked += 1
        self.assertGreater(checked, 0)

class PolicySchemaTest(unittest.TestCase):
    """The policy overlay schema cannot express loosening (ADR 0003)."""

    FORBIDDEN = (
        "accept_empty_test_selection", "skip_final_verification", "disable_redaction",
        "permissions", "allowed_tools", "allowed-tools", "allowed_tool_paths",
        "weight", "weights", "priority", "extensions",
    )

    def setUp(self) -> None:
        schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (REPO / "schemas").glob("*.v*.json")}
        self.doc = schemas["policy.v1.json"]
        self.loader = cs.make_loader(schemas, "policy.v1.json")
        valid_dir = REPO / "schemas" / "fixtures" / "policy" / "v1" / "valid"
        self.full = json.loads((valid_dir / "full.json").read_text(encoding="utf-8"))

    def errors(self, instance: object) -> list[str]:
        return cs.validate(instance, self.doc, self.loader)

    def test_full_overlay_is_valid(self) -> None:
        self.assertEqual(self.errors(self.full), [])

    def test_every_documented_forbidden_key_is_named_in_the_schema_description(self) -> None:
        for key in self.FORBIDDEN:
            with self.subTest(key):
                self.assertIn(key, self.doc["description"])

    def test_forbidden_keys_are_rejected_in_every_closed_object(self) -> None:
        def at(path: tuple, key: str) -> dict:
            doc = json.loads(json.dumps(self.full))
            node = doc
            for part in path:
                node = node[part]
            node[key] = True
            return doc

        places = [(), ("scope",), ("hard_constraints", 0), ("preferences", 0),
                  ("required_verification", 0), ("invariants_ack",), ("patterns", "p")]
        for path in places:
            for key in self.FORBIDDEN:
                with self.subTest(path=path, key=key):
                    self.assertTrue(self.errors(at(path, key)))

    def test_invariants_ack_is_required_and_cannot_be_weakened(self) -> None:
        doc = json.loads(json.dumps(self.full))
        del doc["invariants_ack"]
        self.assertTrue(self.errors(doc))
        for flag in self.full["invariants_ack"]:
            for value in (False, None, "true", 1):
                with self.subTest(flag=flag, value=value):
                    doc = json.loads(json.dumps(self.full))
                    doc["invariants_ack"][flag] = value
                    self.assertTrue(self.errors(doc))

    def test_fixture_counts_meet_the_floor(self) -> None:
        base = REPO / "schemas" / "fixtures" / "policy" / "v1"
        self.assertGreaterEqual(len(list((base / "valid").glob("*.json"))), 6)
        self.assertGreaterEqual(len(list((base / "invalid").glob("*.json"))), 30)

    def test_each_forbidden_key_has_an_invalid_fixture(self) -> None:
        names = {p.name for p in (REPO / "schemas" / "fixtures" / "policy" / "v1" / "invalid").glob("*.json")}
        for key in ("accept_empty_test_selection", "skip_final_verification", "disable_redaction", "permissions", "allowed_tools"):
            with self.subTest(key):
                self.assertTrue(any(key.replace("_", "-") in n for n in names), key)


if __name__ == "__main__":
    unittest.main()
