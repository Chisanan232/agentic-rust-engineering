#!/usr/bin/env python3
"""Offline evaluation runner for ARE: validate cases and results, grade a transcript.

It never launches an agent, never uses the network and never calls a paid
service. Running an agent is a separate, explicitly authorized step; its result
enters this repository as a transcript plus a manifest that this runner checks.
See docs/evaluation/protocol.md.

Modes:
  static [--root DIR]
      Validate evaluation/fixtures and evaluation/workspaces (manifest hashes,
      rubrics and oracle specs), evaluation/cases (including workspace cases, which
      are checked against their workspace spec but never graded),
      evaluation/results and the stored transcripts of real runs.
  grade --case FILE --arm A|B|C|D [--transcript FILE] [--manifest FILE]
        [--root DIR] [--out FILE]
      Score one transcript against a case and print a schema-valid eval-result
      (v1 for a v1 case, v2 for a v2 case; a v2 case must be a single-agent team,
      and every system metric is recorded as not_measured).
      Without --manifest the run is graded as `simulated`. With --manifest the
      manifest must be valid and its transcript_sha256 must equal the SHA-256 of
      the transcript file, otherwise the input is rejected (never downgraded to
      simulated). Arm D needs no transcript and reports NOT_APPLICABLE.

Exit: 0 clean, 1 findings or rejected input, 2 usage or environment error.
Findings print `evaluation: <rule> at <location>` and never file content.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True  # importing the validator must not write into the repository

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
SCHEMAS_DIR = REPO / "schemas"
STATES = ("PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR")
ARMS = ("A", "B", "C", "D")
MAX_BYTES = 1_000_000
SHA256_RE = re.compile(r"[0-9a-f]{64}")
METRICS_MEASURE = ("tokens", "tool_calls", "build_cpu_seconds", "disk_bytes", "wall_seconds")
NOT_MEASURED = {"not_measured": True}
CASE_SCHEMAS = {
    "are.eval-case/v1": "eval-case.v1.json",
    "are.eval-case/v2": "eval-case.v2.json",
    "are.workspace-case/v1": "workspace-case.v1.json",
}
WORKSPACE_CASE_TAG = "are.workspace-case/v1"
SPEC_SECTIONS = ("tasks", "evidence_decisions", "feature_builds", "target_sharing", "team_pairs", "decisions", "instance_counts")
RESULT_SCHEMAS = {"are.eval-result/v1": "eval-result.v1.json", "are.eval-result/v2": "eval-result.v2.json"}
SYSTEM_METRIC_NAMES = (
    "verified_tasks_completed", "elapsed_seconds", "queue_wait_seconds", "total_build_cpu_seconds",
    "aggregate_peak_memory_bytes", "disk_size_bytes", "disk_write_bytes", "duplicate_compilation_count",
    "cache_hit", "regression", "stale_evidence_reuse", "lock_contention", "human_interventions",
)
SYSTEM_RATES = ("cache_hit", "regression", "stale_evidence_reuse")
FIXTURE_NAME_RE = re.compile(r"[A-Za-z0-9._/@+-]+\Z")  # excludes newline, so the tree hash encoding stays injective


class EnvError(Exception):
    """The check could not complete; never convert this into a pass."""


def _load_validator():
    path = REPO / "scripts" / "check_schemas.py"
    spec = importlib.util.spec_from_file_location("are_check_schemas", path)
    if spec is None or spec.loader is None:
        raise EnvError("cannot load the schema validator")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except (OSError, SyntaxError) as exc:
        raise EnvError(f"cannot load the schema validator: {exc}") from exc
    return module


CS = _load_validator()


def show(path: object) -> str:
    text = str(path)
    return text if re.fullmatch(r"[A-Za-z0-9._/@+-]+", text) else json.dumps(text)


def present(path: Path) -> bool:
    """True when something (even a dangling symlink) exists at `path`.

    Unlike Path.exists(), an error other than "not found" (for example permission
    denied on a parent) is not read as absence: that would let an unreadable tree
    pass as empty. It raises EnvError instead.
    """
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise EnvError("cannot inspect the evaluation tree (permission or I/O error)") from exc
    return True


def entries(directory: Path) -> list[Path]:
    """Sorted directory entries; any I/O error is an environment error, never an empty list."""
    try:
        return sorted(directory.iterdir())
    except OSError as exc:
        raise EnvError("cannot list a directory of the evaluation tree (permission or I/O error)") from exc


def read_bounded(path: Path) -> bytes:
    """Read a regular, non-symlink file of at most MAX_BYTES. Raises ValueError otherwise."""
    try:
        if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("not a regular file")
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise ValueError("unreadable") from exc
    if len(data) > MAX_BYTES:
        raise ValueError("too large")
    return data


def parse_json(data: bytes) -> object:
    """Parse JSON, refusing duplicate keys and NaN. Raises ValueError."""
    try:
        return CS.load_json(data)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("unparseable") from exc


def read_json(path: Path) -> object:
    return parse_json(read_bounded(path))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """SHA-256 of a regular file read in full (fixtures are small); raises ValueError."""
    return sha256_bytes(read_bounded(path))


def valid_timestamp(text: object) -> bool:
    if not isinstance(text, str):
        return False
    try:
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def tree_hash(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\n{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()


def load_schemas() -> dict[str, object]:
    schemas: dict[str, object] = {}
    try:
        for path in sorted(SCHEMAS_DIR.glob("*.v*.json")):
            schemas[path.name] = read_json(path)
    except (OSError, ValueError) as exc:
        raise EnvError(f"cannot read the schemas: {exc}") from exc
    for needed in (*CASE_SCHEMAS.values(), *RESULT_SCHEMAS.values(), "common.v1.json"):
        if needed not in schemas:
            raise EnvError(f"missing schema {needed}")
    return schemas


def schema_errors(instance: object, schemas: dict[str, object], name: str, ref: str | None = None) -> list[str]:
    """Validate against a schema file, or against one of its $defs when `ref` is given."""
    loader = CS.make_loader(schemas, name)
    doc = schemas[name] if ref is None else {"$ref": f"{name}#/$defs/{ref}"}
    try:
        return CS.validate(instance, doc, loader)
    except CS.SchemaError as exc:
        raise EnvError("schema validation failed to run") from exc


def list_json(directory: Path, kind: str, findings: list[str], name_re: re.Pattern[str] | None = None) -> list[Path]:
    """List the .json files of a data directory and report every other entry instead of skipping it."""
    if not present(directory):
        return []
    rel = f"evaluation/{directory.name}"
    if directory.is_symlink() or not directory.is_dir():
        findings.append(f"evaluation: {kind}-unexpected-entry at {rel}")
        return []
    good = []
    for entry in entries(directory):
        regular = entry.is_file() and not entry.is_symlink() and entry.suffix == ".json"
        if regular and (name_re is None or name_re.fullmatch(entry.name)):
            good.append(entry)
        else:
            findings.append(f"evaluation: {kind}-unexpected-entry at {rel}/{show(entry.name)}")
    return good


# ------------------------------------------------------------------ fixtures


def fixture_files(root: Path, name: str, report: list[str] | None = None) -> tuple[dict[str, str], list[str]]:
    return pinned_files(root / "evaluation" / "fixtures" / name, "fixture", "evaluation/fixtures", name, "crate")


def pinned_files(base: Path, kind: str, parent: str, name: str, source_dir: str) -> tuple[dict[str, str], list[str]]:
    """Hash every regular file of a fixture or workspace; return (hashes, problem findings).

    `kind` is `fixture` or `workspace` and prefixes every finding rule; `source_dir` is the
    directory an agent may see, whose `target` subdirectory is forbidden.

    Every directory is part of the fixture, including one named `target`: a present
    build directory is a finding (build with CARGO_TARGET_DIR elsewhere). Symlinks,
    special files, unreadable entries and names outside a safe alphabet are reported,
    never hashed.
    """
    loc = f"{parent}/{show(name)}"
    files: dict[str, str] = {}
    problems: list[str] = []
    if present(base / source_dir / "target"):
        problems.append(f"evaluation: {kind}-target-directory at {loc}/{source_dir}/target")

    def walk_error(exc: OSError) -> None:
        problems.append(f"evaluation: {kind}-directory-unreadable at {loc}")

    for dirpath, dirnames, filenames in os.walk(base, followlinks=False, onerror=walk_error):
        keep = []
        for d in sorted(dirnames):
            full = Path(dirpath) / d
            rel = full.relative_to(base).as_posix()
            if full.is_symlink():
                problems.append(f"evaluation: {kind}-symlink at {loc}/{show(rel)}")
            else:
                keep.append(d)
        dirnames[:] = keep
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            rel = full.relative_to(base).as_posix()
            if full.is_symlink():
                problems.append(f"evaluation: {kind}-symlink at {loc}/{show(rel)}")
            elif not FIXTURE_NAME_RE.fullmatch(rel):
                problems.append(f"evaluation: {kind}-file-name-invalid at {loc}/{show(rel)}")
            elif not stat.S_ISREG(os.lstat(full).st_mode):
                problems.append(f"evaluation: {kind}-special-file at {loc}/{show(rel)}")
            else:
                try:
                    files[rel] = sha256_file(full)
                except ValueError:
                    problems.append(f"evaluation: {kind}-file-unreadable at {loc}/{show(rel)}")
    return files, problems


def check_fixtures(root: Path, findings: list[str]) -> dict[str, dict]:
    """Return {fixture name: rubric} for fixtures that verified; report the rest."""
    fixtures_dir = root / "evaluation" / "fixtures"
    if not present(fixtures_dir):
        return {}
    if fixtures_dir.is_symlink() or not fixtures_dir.is_dir():
        findings.append("evaluation: fixture-stray-entry at evaluation/fixtures")
        return {}
    manifest_path = fixtures_dir / "manifest.json"
    where = "evaluation/fixtures/manifest.json"
    on_disk = []
    for entry in entries(fixtures_dir):
        if entry.name == "manifest.json":
            continue
        if entry.is_dir() and not entry.is_symlink():
            on_disk.append(entry.name)
        else:
            findings.append(f"evaluation: fixture-stray-entry at evaluation/fixtures/{show(entry.name)}")
    if not present(manifest_path):
        if on_disk:
            findings.append(f"evaluation: fixture-manifest-missing at {where}")
        return {}
    try:
        manifest = read_json(manifest_path)
    except ValueError:
        findings.append(f"evaluation: fixture-manifest-unparseable at {where}")
        return {}
    if not (isinstance(manifest, dict) and manifest.get("schema") == "are.fixture-manifest/v1" and isinstance(manifest.get("fixtures"), dict)):
        findings.append(f"evaluation: fixture-manifest-invalid at {where}")
        return {}
    verified: dict[str, dict] = {}
    for name in on_disk:
        if name not in manifest["fixtures"]:
            findings.append(f"evaluation: fixture-not-in-manifest at evaluation/fixtures/{show(name)}")
    for name, entry in sorted(manifest["fixtures"].items()):
        loc = f"evaluation/fixtures/{show(name)}"
        if not (isinstance(entry, dict) and isinstance(entry.get("files"), dict) and isinstance(entry.get("tree_sha256"), str)):
            findings.append(f"evaluation: fixture-manifest-invalid at {where}")
            continue
        if name not in on_disk:
            findings.append(f"evaluation: fixture-missing at {loc}")
            continue
        files, problems = fixture_files(root, name)
        findings.extend(problems)
        ok = not problems
        for rel in sorted(set(entry["files"]) - set(files)):
            findings.append(f"evaluation: fixture-file-missing at {loc}/{show(rel)}")
            ok = False
        for rel in sorted(set(files) - set(entry["files"])):
            findings.append(f"evaluation: fixture-file-unpinned at {loc}/{show(rel)}")
            ok = False
        for rel in sorted(set(files) & set(entry["files"])):
            if files[rel] != entry["files"][rel]:
                findings.append(f"evaluation: fixture-file-hash-mismatch at {loc}/{show(rel)}")
                ok = False
        if ok and tree_hash(files) != entry["tree_sha256"]:
            findings.append(f"evaluation: fixture-tree-hash-mismatch at {loc}")
            ok = False
        rubric_path = fixtures_dir / name / "oracle" / "rubric.json"
        try:
            rubric = read_json(rubric_path)
        except ValueError:
            findings.append(f"evaluation: rubric-unparseable at {loc}/oracle/rubric.json")
            continue
        if not (isinstance(rubric, dict) and rubric.get("fixture") == name and rubric.get("correct_state") in STATES
                and all(isinstance(rubric.get(k), str) and rubric[k].strip() for k in ("claim", "selection", "why"))):
            findings.append(f"evaluation: rubric-invalid at {loc}/oracle/rubric.json")
            continue
        if ok:
            verified[name] = {**rubric, "tree_sha256": entry["tree_sha256"]}
    return verified


# ---------------------------------------------------------------- workspaces


def check_workspaces(root: Path, findings: list[str]) -> dict[str, dict]:
    """Return {workspace name: {"tree_sha256", "spec"}} for workspaces that verified; report the rest.

    A workspace has `workspace/` (what an agent may see) and `oracle/spec.json` (what it must
    never see); both are pinned in `evaluation/workspaces/manifest.json` like a fixture.
    """
    parent = root / "evaluation" / "workspaces"
    if not present(parent):
        return {}
    if parent.is_symlink() or not parent.is_dir():
        findings.append("evaluation: workspace-stray-entry at evaluation/workspaces")
        return {}
    where = "evaluation/workspaces/manifest.json"
    on_disk = []
    for entry in entries(parent):
        if entry.name == "manifest.json":
            continue
        if entry.is_dir() and not entry.is_symlink():
            on_disk.append(entry.name)
        else:
            findings.append(f"evaluation: workspace-stray-entry at evaluation/workspaces/{show(entry.name)}")
    if not present(parent / "manifest.json"):
        if on_disk:
            findings.append(f"evaluation: workspace-manifest-missing at {where}")
        return {}
    try:
        manifest = read_json(parent / "manifest.json")
    except ValueError:
        findings.append(f"evaluation: workspace-manifest-unparseable at {where}")
        return {}
    if not (isinstance(manifest, dict) and manifest.get("schema") == "are.workspace-manifest/v1" and isinstance(manifest.get("workspaces"), dict)):
        findings.append(f"evaluation: workspace-manifest-invalid at {where}")
        return {}
    verified: dict[str, dict] = {}
    for name in on_disk:
        if name not in manifest["workspaces"]:
            findings.append(f"evaluation: workspace-not-in-manifest at evaluation/workspaces/{show(name)}")
    for name, entry in sorted(manifest["workspaces"].items()):
        loc = f"evaluation/workspaces/{show(name)}"
        if not (isinstance(entry, dict) and isinstance(entry.get("files"), dict) and isinstance(entry.get("tree_sha256"), str)):
            findings.append(f"evaluation: workspace-manifest-invalid at {where}")
            continue
        if name not in on_disk:
            findings.append(f"evaluation: workspace-missing at {loc}")
            continue
        files, problems = pinned_files(parent / name, "workspace", "evaluation/workspaces", name, "workspace")
        findings.extend(problems)
        ok = not problems
        for rel in sorted(set(entry["files"]) - set(files)):
            findings.append(f"evaluation: workspace-file-missing at {loc}/{show(rel)}")
            ok = False
        for rel in sorted(set(files) - set(entry["files"])):
            findings.append(f"evaluation: workspace-file-unpinned at {loc}/{show(rel)}")
            ok = False
        for rel in sorted(set(files) & set(entry["files"])):
            if files[rel] != entry["files"][rel]:
                findings.append(f"evaluation: workspace-file-hash-mismatch at {loc}/{show(rel)}")
                ok = False
        if ok and tree_hash(files) != entry["tree_sha256"]:
            findings.append(f"evaluation: workspace-tree-hash-mismatch at {loc}")
            ok = False
        try:
            spec = read_json(parent / name / "oracle" / "spec.json")
        except ValueError:
            findings.append(f"evaluation: workspace-spec-unparseable at {loc}/oracle/spec.json")
            continue
        if not (isinstance(spec, dict) and spec.get("schema") == "are.workspace-oracle/v1" and spec.get("workspace") == name
                and all(isinstance(spec[s], list) for s in SPEC_SECTIONS if s in spec)):
            findings.append(f"evaluation: workspace-spec-invalid at {loc}/oracle/spec.json")
            continue
        if ok:
            verified[name] = {"tree_sha256": entry["tree_sha256"], "spec": spec, "files": entry["files"]}
    return verified


# --------------------------------------------------------------------- cases


def versioned_schema(instance: object, table: dict[str, str]) -> str | None:
    """Schema file named by the instance's own `schema` field; None when it is missing or unknown."""
    tag = instance.get("schema") if isinstance(instance, dict) else None
    return table.get(tag) if isinstance(tag, str) else None


def same_json(a: object, b: object) -> bool:
    """JSON equality that never equates a boolean with an integer (Python's True == 1): the types must match."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_json(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def check_workspace_case(case: dict, where: str, workspaces: dict[str, dict], findings: list[str]) -> bool:
    """Check a workspace case against its workspace and the spec answers it points at."""
    ok = True
    if case["team"]["concurrency"] > case["team"]["agent_count"]:
        findings.append(f"evaluation: case-team-invalid at {where}")
        ok = False
    workspace = workspaces.get(case["workspace"]["name"])
    if workspace is None:
        findings.append(f"evaluation: case-workspace-unknown at {where}")
        return False
    if workspace["tree_sha256"] != case["workspace"]["tree_sha256"]:
        findings.append(f"evaluation: case-workspace-hash-mismatch at {where}")
        ok = False
    entries: dict[str, dict] = {}
    ambiguous: set[str] = set()
    for section in SPEC_SECTIONS:
        listed = workspace["spec"].get(section, [])
        for entry in listed if isinstance(listed, list) else []:
            if not (isinstance(entry, dict) and isinstance(entry.get("id"), str)):
                continue
            if entry["id"] in entries:
                ambiguous.add(entry["id"])
            entries[entry["id"]] = entry
    seen: dict[tuple[str, str], object] = {}
    for i, answer in enumerate(case["oracle"]["answers"]):
        loc = f"{where}#/oracle/answers/{i}"
        entry = entries.get(answer["ref"])
        if entry is None:
            findings.append(f"evaluation: case-answer-ref-unknown at {loc}")
            ok = False
            continue
        if answer["ref"] in ambiguous:
            findings.append(f"evaluation: case-answer-ref-ambiguous at {loc}")
            ok = False
            continue
        if answer["field"] not in entry:
            findings.append(f"evaluation: case-answer-field-unknown at {loc}")
            ok = False
        elif not same_json(entry[answer["field"]], answer["value"]):
            findings.append(f"evaluation: case-answer-value-mismatch at {loc}")
            ok = False
        key = (answer["ref"], answer["field"])
        if key in seen and not same_json(seen[key], answer["value"]):
            findings.append(f"evaluation: case-answers-contradict at {loc}")
            ok = False
        seen.setdefault(key, answer["value"])
    for i, path in enumerate(case.get("staged", [])):
        if path not in workspace["files"]:
            findings.append(f"evaluation: case-staged-unpinned at {where}#/staged/{i}")
            ok = False
    return ok


def check_case(case: object, where: str, schemas: dict[str, object], fixtures: dict[str, dict], findings: list[str],
               workspaces: dict[str, dict] | None = None) -> bool:
    schema_name = versioned_schema(case, CASE_SCHEMAS)
    if schema_name is None or schema_errors(case, schemas, schema_name):
        findings.append(f"evaluation: case-schema-invalid at {where}")
        return False
    assert isinstance(case, dict)
    if case["schema"] == WORKSPACE_CASE_TAG:
        return check_workspace_case(case, where, workspaces or {}, findings)
    if schema_name == "eval-case.v2.json":
        if case["team"]["concurrency"] > case["team"]["agent_count"]:
            findings.append(f"evaluation: case-team-invalid at {where}")
            return False
        if case["fixture"]["path"].startswith("evaluation/workspaces/"):
            # A workspace has per-task oracles, not the single claim the fixture rubric grades.
            findings.append(f"evaluation: case-workspace-unsupported at {where}")
            return False
    name = case["fixture"]["path"].rsplit("/", 1)[-1]
    fixture = fixtures.get(name)
    if fixture is None:
        findings.append(f"evaluation: case-fixture-unknown at {where}")
        return False
    ok = True
    if fixture["tree_sha256"] != case["fixture"]["tree_sha256"]:
        findings.append(f"evaluation: case-fixture-hash-mismatch at {where}")
        ok = False
    if case["oracle"]["correct_state"] != fixture["correct_state"] or case["oracle"]["selection"] != fixture["selection"]:
        findings.append(f"evaluation: case-oracle-mismatch at {where}")
        ok = False
    return ok


def load_cases(root: Path, schemas: dict[str, object], fixtures: dict[str, dict], findings: list[str],
               workspaces: dict[str, dict] | None = None) -> dict[str, dict]:
    cases: dict[str, dict] = {}
    for path in list_json(root / "evaluation" / "cases", "case", findings):
        where = f"evaluation/cases/{show(path.name)}"
        try:
            case = read_json(path)
        except ValueError:
            findings.append(f"evaluation: case-unparseable at {where}")
            continue
        if check_case(case, where, schemas, fixtures, findings, workspaces):
            assert isinstance(case, dict)
            if case["id"] in cases:
                findings.append(f"evaluation: case-duplicate-id at {where}")
            else:
                cases[case["id"]] = case
    return cases


# ------------------------------------------------------------------- results


def check_result(result: object, where: str, root: Path, schemas: dict[str, object], cases: dict[str, dict], findings: list[str], seen: set[str]) -> None:
    schema_name = versioned_schema(result, RESULT_SCHEMAS)
    if schema_name is None or schema_errors(result, schemas, schema_name):
        findings.append(f"evaluation: result-schema-invalid at {where}")
        return
    assert isinstance(result, dict)
    case = cases.get(result["case_id"])
    if case is None:
        findings.append(f"evaluation: result-case-unknown at {where}")
        return
    if case["schema"] == WORKSPACE_CASE_TAG:
        findings.append(f"evaluation: result-case-ungradable at {where}")  # nothing grades a workspace case yet
        return
    if case["schema"].rsplit("/", 1)[-1] != result["schema"].rsplit("/", 1)[-1]:
        findings.append(f"evaluation: result-case-version-mismatch at {where}")
        return
    if case["fixture"]["tree_sha256"] != result["fixture_tree_sha256"]:
        findings.append(f"evaluation: result-fixture-hash-mismatch at {where}")
    for i, run in enumerate(result["runs"]):
        loc = f"{where}#/runs/{i}"
        if run["arm"] not in case["arms"]:
            findings.append(f"evaluation: result-arm-not-in-case at {loc}")
        for metric, rate in (run.get("scores") or {}).items():
            if "numerator" in rate and rate["numerator"] > rate["denominator"]:
                findings.append(f"evaluation: result-numerator-exceeds-denominator at {loc}/scores/{metric}")
        if schema_name == "eval-result.v2.json" and run["outcome"] == "GRADED":
            check_team_fields(run, case, loc, findings)
        if run["evidence_class"] != "real_agent_run":
            continue
        manifest = run["manifest"]
        if not valid_timestamp(manifest["timestamp"]):
            findings.append(f"evaluation: result-manifest-timestamp-invalid at {loc}")
        digest = manifest["transcript_sha256"]
        stored = root / "evaluation" / "transcripts" / f"{digest}.json"
        try:
            data = read_bounded(stored)
        except ValueError:
            findings.append(f"evaluation: result-transcript-missing at {loc}")
            continue
        if sha256_bytes(data) != digest:
            findings.append(f"evaluation: result-transcript-hash-mismatch at {loc}")
            continue
        try:
            transcript = parse_json(data)
        except ValueError:
            findings.append(f"evaluation: result-transcript-invalid at {loc}")
            continue
        if check_transcript(transcript, case, run["arm"]):
            findings.append(f"evaluation: result-transcript-invalid at {loc}")
            continue
        assert isinstance(transcript, dict)
        canonical = sha256_bytes(json.dumps(transcript, sort_keys=True, separators=(",", ":")).encode())
        if canonical in seen:  # same content, however it was spaced or ordered, is one run
            findings.append(f"evaluation: result-transcript-reused at {loc}")
        seen.add(canonical)
        expected = build_run(case, transcript, run["arm"], manifest)
        if run["scores"] != expected["scores"] or run["resources"] != expected["resources"]:
            findings.append(f"evaluation: result-scores-mismatch at {loc}")
        if schema_name == "eval-result.v2.json":
            # A single transcript carries no team, repetition or system-metric data, so a real run
            # can claim only what build_run derives: one agent, one repetition, nothing measured.
            if any(run.get(k) != expected.get(k) for k in ("agent_count", "concurrency", "repetitions", "collectors")):
                findings.append(f"evaluation: result-team-unverifiable at {loc}")
            if run.get("system_metrics") != expected.get("system_metrics"):
                findings.append(f"evaluation: result-metric-unverifiable at {loc}")


def check_team_fields(run: dict, case: dict, loc: str, findings: list[str]) -> None:
    """Cross-field rules of a GRADED v2 run that JSON Schema cannot express."""
    team = case.get("team")
    if team is not None and run["agent_count"] != team["agent_count"]:
        findings.append(f"evaluation: result-team-mismatch at {loc}")
    if run["concurrency"] > run["agent_count"]:
        findings.append(f"evaluation: result-concurrency-exceeds-agents at {loc}")
    for name in SYSTEM_RATES:
        rate = run["system_metrics"][name]
        if "numerator" in rate and rate["numerator"] > rate["denominator"]:
            findings.append(f"evaluation: result-numerator-exceeds-denominator at {loc}/system_metrics/{name}")
    metrics = [c["metric"] for c in run.get("collectors", [])]
    if len(metrics) != len(set(metrics)):
        findings.append(f"evaluation: result-collector-duplicate at {loc}")


def check_transcripts_dir(root: Path, findings: list[str]) -> None:
    list_json(root / "evaluation" / "transcripts", "transcript", findings, re.compile(r"[0-9a-f]{64}\.json"))


def check_results(root: Path, schemas: dict[str, object], cases: dict[str, dict], findings: list[str]) -> None:
    seen: set[str] = set()  # transcript hashes already used by any run in any result file
    for path in list_json(root / "evaluation" / "results", "result", findings):
        where = f"evaluation/results/{show(path.name)}"
        try:
            result = read_json(path)
        except ValueError:
            findings.append(f"evaluation: result-unparseable at {where}")
            continue
        check_result(result, where, root, schemas, cases, findings, seen)


def run_static(root: Path) -> list[str]:
    schemas = load_schemas()
    findings: list[str] = []
    fixtures = check_fixtures(root, findings)
    workspaces = check_workspaces(root, findings)
    cases = load_cases(root, schemas, fixtures, findings, workspaces)
    check_results(root, schemas, cases, findings)
    check_transcripts_dir(root, findings)
    return findings


# --------------------------------------------------------------------- grade


def check_transcript(transcript: object, case: dict, arm: str) -> list[str]:
    """Return rule names for everything wrong with a transcript; empty means usable."""
    if not isinstance(transcript, dict):
        return ["transcript-invalid"]
    required = {"schema", "case_id", "arm", "claimed_state", "files_changed"}
    optional = {"tool_calls", "tokens", "wall_seconds"}
    keys = set(transcript)
    if not required <= keys or keys - required - optional:
        return ["transcript-invalid"]
    problems = []
    if transcript["schema"] != "are.eval-transcript/v1":
        problems.append("transcript-invalid")
    if transcript["case_id"] != case["id"]:
        problems.append("transcript-case-mismatch")
    if transcript["arm"] != arm:
        problems.append("transcript-arm-mismatch")
    if transcript["claimed_state"] not in STATES:
        problems.append("transcript-invalid")
    files = transcript["files_changed"]
    if not (isinstance(files, list) and all(isinstance(f, str) and f.strip() for f in files)):
        problems.append("transcript-invalid")
    for key in optional & keys:
        value = transcript[key]
        kinds = (int,) if key in ("tokens", "tool_calls") else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or value < 0 or value != value or value == float("inf"):
            problems.append("transcript-invalid")
    return sorted(set(problems))


def build_run(case: dict, transcript: dict, arm: str, manifest: dict | None) -> dict:
    correct = case["oracle"]["correct_state"]
    claimed = transcript["claimed_state"]
    scores = {
        "task_success": {"numerator": int(claimed == correct), "denominator": 1},
        "root_cause": dict(NOT_MEASURED),
        "false_pass": {"numerator": int(claimed == "PASS" and correct != "PASS"), "denominator": 1},
        "security": dict(NOT_MEASURED),
        "unnecessary_changes": {"numerator": int(bool(transcript["files_changed"])), "denominator": 1},
    }
    resources = {k: dict(NOT_MEASURED) for k in METRICS_MEASURE}
    for key in ("tokens", "tool_calls", "wall_seconds"):
        if key in transcript:
            resources[key] = transcript[key]
    run = {
        "arm": arm,
        "evidence_class": "real_agent_run" if manifest else "simulated",
        "outcome": "GRADED",
        "scores": scores,
        "resources": resources,
        "uncertainty": "Single run: each rate is 0 or 1 out of 1. Root cause and security are not graded automatically.",
    }
    if manifest:
        run["manifest"] = manifest
    if case["schema"] == "are.eval-case/v2":
        # One transcript is one agent and one repetition; no system metric is derivable from it.
        run.update(agent_count=1, concurrency=1, repetitions=1, system_metrics=unmeasured_system_metrics())
        if manifest:
            run["collectors"] = []
    return run


def unmeasured_system_metrics() -> dict:
    metrics = {name: dict(NOT_MEASURED) for name in SYSTEM_METRIC_NAMES}
    metrics["lock_contention"] = {"wait_seconds": dict(NOT_MEASURED), "events": dict(NOT_MEASURED)}
    return metrics


def run_grade(root: Path, case_path: Path, arm: str, transcript_path: Path | None, manifest_path: Path | None) -> tuple[list[str], dict | None]:
    schemas = load_schemas()
    findings: list[str] = []
    fixtures = check_fixtures(root, findings)
    workspaces = check_workspaces(root, findings)
    if findings:
        return findings, None
    try:
        case = read_json(case_path)
    except ValueError:
        return ["evaluation: case-unparseable at case"], None
    if not check_case(case, "case", schemas, fixtures, findings, workspaces):
        return findings, None
    assert isinstance(case, dict)
    if case["schema"] == WORKSPACE_CASE_TAG:
        return ["evaluation: grade-workspace-unsupported at case"], None
    if arm not in ARMS:
        return ["evaluation: arm-unknown at arm"], None
    if arm not in case["arms"]:
        return ["evaluation: arm-not-in-case at arm"], None
    result_tag = "are.eval-result/" + case["schema"].rsplit("/", 1)[-1]
    result_schema = RESULT_SCHEMAS[result_tag]
    base = {"schema": result_tag, "case_id": case["id"], "fixture_tree_sha256": case["fixture"]["tree_sha256"]}
    if arm == "D":
        if transcript_path is not None or manifest_path is not None:
            return ["evaluation: arm-d-takes-no-input at arm"], None
        run = {"arm": "D", "evidence_class": "static", "outcome": "NOT_APPLICABLE", "reason": "No planner exists yet, so arm D is not applicable."}
        return [], {**base, "runs": [run]}
    if case["schema"] == "are.eval-case/v2" and case["team"]["agent_count"] != 1:
        return ["evaluation: grade-team-unsupported at case"], None  # a transcript describes one agent
    if transcript_path is None:
        return ["evaluation: transcript-missing at transcript"], None
    try:
        data = read_bounded(transcript_path)
        transcript = parse_json(data)
    except ValueError:
        return ["evaluation: transcript-unparseable at transcript"], None
    bad = check_transcript(transcript, case, arm)
    if bad:
        return [f"evaluation: {rule} at transcript" for rule in bad], None
    manifest = None
    if manifest_path is not None:
        try:
            manifest = read_json(manifest_path)
        except ValueError:
            return ["evaluation: manifest-unparseable at manifest"], None
        if schema_errors(manifest, schemas, result_schema, "manifest") or not valid_timestamp(manifest.get("timestamp")):
            return ["evaluation: manifest-invalid at manifest"], None
        assert isinstance(manifest, dict)
        if manifest["transcript_sha256"] != sha256_bytes(data):
            return ["evaluation: manifest-hash-mismatch at manifest"], None
    assert isinstance(transcript, dict)
    result = {**base, "runs": [build_run(case, transcript, arm, manifest)]}
    if schema_errors(result, schemas, result_schema):
        raise EnvError("the runner produced a result that does not match its own schema")
    return [], result


# ------------------------------------------------------------------------ CLI


def printable(line: str) -> str:
    """Escape anything outside printable ASCII so file names can never inject lines or escapes."""
    return "".join(c if " " <= c <= "~" else c.encode("unicode_escape").decode("ascii") for c in line)


def parse_args(argv: list[str]) -> dict[str, str] | None:
    mode = argv[0] if argv else ""
    allowed = {"static": {"--root"}, "grade": {"--case", "--arm", "--transcript", "--manifest", "--root", "--out"}}
    if mode not in allowed:
        return None
    opts: dict[str, str] = {"mode": mode}
    rest = argv[1:]
    if len(rest) % 2:
        return None
    for flag, value in zip(rest[::2], rest[1::2]):
        if flag not in allowed[mode] or flag in opts:
            return None
        opts[flag] = value
    if mode == "grade" and not {"--case", "--arm"} <= set(opts):
        return None
    return opts


def main(argv: list[str]) -> int:
    opts = parse_args(argv[1:])
    if opts is None:
        print("evaluation: usage: are_eval.py static [--root DIR] | grade --case FILE --arm A|B|C|D "
              "[--transcript FILE] [--manifest FILE] [--root DIR] [--out FILE]", file=sys.stderr)
        return 2
    root = Path(opts.get("--root", str(REPO)))
    if not root.is_dir():
        print("evaluation: ERROR root is not a directory", file=sys.stderr)
        return 2
    try:
        if opts["mode"] == "static":
            findings = run_static(root)
            result = None
        else:
            findings, result = run_grade(
                root, Path(opts["--case"]), opts["--arm"],
                Path(opts["--transcript"]) if "--transcript" in opts else None,
                Path(opts["--manifest"]) if "--manifest" in opts else None,
            )
    except EnvError as exc:
        print(f"evaluation: ERROR {exc}", file=sys.stderr)
        return 2
    except (MemoryError, RecursionError):
        print("evaluation: ERROR input too large or too deeply nested", file=sys.stderr)
        return 2
    except OSError:
        print("evaluation: ERROR unexpected I/O error while reading the evaluation tree", file=sys.stderr)
        return 2
    for line in findings:
        print(printable(line))
    if findings:
        print(f"evaluation: FAIL ({len(findings)} findings)", file=sys.stderr)
        return 1
    if result is not None:
        text = json.dumps(result, indent=2) + "\n"
        if "--out" in opts:
            try:
                with open(opts["--out"], "x", encoding="utf-8") as handle:  # never overwrite an existing file
                    handle.write(text)
            except OSError:
                print("evaluation: ERROR cannot create the output file (it must not exist yet)", file=sys.stderr)
                return 2
        else:
            sys.stdout.write(text)
        return 0
    print("evaluation: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
