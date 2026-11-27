#!/usr/bin/env python3
"""Offline evaluation runner for ARE: validate cases and results, grade a transcript.

It never launches an agent, never uses the network and never calls a paid
service. Running an agent is a separate, explicitly authorized step; its result
enters this repository as a transcript plus a manifest that this runner checks.
See docs/evaluation/protocol.md.

Modes:
  static [--root DIR]
      Validate evaluation/fixtures (manifest hashes, rubrics), evaluation/cases,
      evaluation/results and the stored transcripts of real runs.
  grade --case FILE --arm A|B|C|D [--transcript FILE] [--manifest FILE]
        [--root DIR] [--out FILE]
      Score one transcript against a case and print a schema-valid eval-result.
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
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
SCHEMAS_DIR = REPO / "schemas"
STATES = ("PASS", "FAIL", "EMPTY_SELECTION", "NOT_VERIFIED", "NOT_RUN", "ERROR")
ARMS = ("A", "B", "C", "D")
MAX_BYTES = 1_000_000
SHA256_RE = re.compile(r"[0-9a-f]{64}")
METRICS_MEASURE = ("tokens", "tool_calls", "build_cpu_seconds", "disk_bytes", "wall_seconds")
NOT_MEASURED = {"not_measured": True}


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


def read_json(path: Path) -> object:
    """Read bounded UTF-8 JSON, refusing duplicate keys and NaN. Raises ValueError."""
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("too large")
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError("unreadable") from exc
    try:
        return CS.load_json(data)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("unparseable") from exc


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_hash(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\n{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()


def load_schemas() -> dict[str, object]:
    schemas: dict[str, object] = {}
    try:
        for path in sorted(SCHEMAS_DIR.glob("*.v*.json")):
            schemas[path.name] = read_json(path)
    except (OSError, ValueError) as exc:
        raise EnvError(f"cannot read the schemas: {exc}") from exc
    for needed in ("eval-case.v1.json", "eval-result.v1.json", "common.v1.json"):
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


def list_json(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.is_file() and not p.is_symlink() and p.suffix == ".json")


# ------------------------------------------------------------------ fixtures


def fixture_files(root: Path, name: str) -> tuple[dict[str, str], list[str]]:
    """Hash every regular file of a fixture crate (skipping `target/`); report symlinks."""
    base = root / "evaluation" / "fixtures" / name
    files: dict[str, str] = {}
    symlinks: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != "target")
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            rel = full.relative_to(base).as_posix()
            if full.is_symlink():
                symlinks.append(rel)
            else:
                files[rel] = sha256_file(full)
        for d in list(dirnames):
            if (Path(dirpath) / d).is_symlink():
                symlinks.append(((Path(dirpath) / d).relative_to(base)).as_posix())
                dirnames.remove(d)
    return files, symlinks


def check_fixtures(root: Path, findings: list[str]) -> dict[str, dict]:
    """Return {fixture name: rubric} for fixtures that verified; report the rest."""
    manifest_path = root / "evaluation" / "fixtures" / "manifest.json"
    if not manifest_path.exists():
        return {}
    where = "evaluation/fixtures/manifest.json"
    try:
        manifest = read_json(manifest_path)
    except ValueError:
        findings.append(f"evaluation: fixture-manifest-unparseable at {where}")
        return {}
    if not (isinstance(manifest, dict) and manifest.get("schema") == "are.fixture-manifest/v1" and isinstance(manifest.get("fixtures"), dict)):
        findings.append(f"evaluation: fixture-manifest-invalid at {where}")
        return {}
    verified: dict[str, dict] = {}
    fixtures_dir = root / "evaluation" / "fixtures"
    on_disk = sorted(p.name for p in fixtures_dir.iterdir() if p.is_dir() and not p.is_symlink())
    for name in on_disk:
        if name not in manifest["fixtures"]:
            findings.append(f"evaluation: fixture-not-in-manifest at evaluation/fixtures/{name}")
    for name, entry in sorted(manifest["fixtures"].items()):
        loc = f"evaluation/fixtures/{name}"
        if not (isinstance(entry, dict) and isinstance(entry.get("files"), dict) and isinstance(entry.get("tree_sha256"), str)):
            findings.append(f"evaluation: fixture-manifest-invalid at {where}")
            continue
        if name not in on_disk:
            findings.append(f"evaluation: fixture-missing at {loc}")
            continue
        files, symlinks = fixture_files(root, name)
        ok = True
        for rel in symlinks:
            findings.append(f"evaluation: fixture-symlink at {loc}/{show(rel)}")
            ok = False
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
        rubric_path = root / "evaluation" / "fixtures" / name / "rubric.json"
        try:
            rubric = read_json(rubric_path)
        except ValueError:
            findings.append(f"evaluation: rubric-unparseable at {loc}/rubric.json")
            continue
        if not (isinstance(rubric, dict) and rubric.get("fixture") == name and rubric.get("correct_state") in STATES
                and all(isinstance(rubric.get(k), str) and rubric[k].strip() for k in ("claim", "selection", "why"))):
            findings.append(f"evaluation: rubric-invalid at {loc}/rubric.json")
            continue
        if ok:
            verified[name] = {**rubric, "tree_sha256": entry["tree_sha256"]}
    return verified


# --------------------------------------------------------------------- cases


def check_case(case: object, where: str, schemas: dict[str, object], fixtures: dict[str, dict], findings: list[str]) -> bool:
    errors = schema_errors(case, schemas, "eval-case.v1.json")
    if errors:
        findings.append(f"evaluation: case-schema-invalid at {where}")
        return False
    assert isinstance(case, dict)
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


def load_cases(root: Path, schemas: dict[str, object], fixtures: dict[str, dict], findings: list[str]) -> dict[str, dict]:
    cases: dict[str, dict] = {}
    for path in list_json(root / "evaluation" / "cases"):
        where = f"evaluation/cases/{show(path.name)}"
        try:
            case = read_json(path)
        except ValueError:
            findings.append(f"evaluation: case-unparseable at {where}")
            continue
        if check_case(case, where, schemas, fixtures, findings):
            assert isinstance(case, dict)
            if case["id"] in cases:
                findings.append(f"evaluation: case-duplicate-id at {where}")
            else:
                cases[case["id"]] = case
    return cases


# ------------------------------------------------------------------- results


def check_result(result: object, where: str, root: Path, schemas: dict[str, object], cases: dict[str, dict], findings: list[str]) -> None:
    if schema_errors(result, schemas, "eval-result.v1.json"):
        findings.append(f"evaluation: result-schema-invalid at {where}")
        return
    assert isinstance(result, dict)
    case = cases.get(result["case_id"])
    if case is None:
        findings.append(f"evaluation: result-case-unknown at {where}")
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
        if run["evidence_class"] == "real_agent_run":
            digest = run["manifest"]["transcript_sha256"]
            stored = root / "evaluation" / "transcripts" / f"{digest}.json"
            if not stored.is_file() or stored.is_symlink():
                findings.append(f"evaluation: result-transcript-missing at {loc}")
            elif sha256_file(stored) != digest:
                findings.append(f"evaluation: result-transcript-hash-mismatch at {loc}")


def check_results(root: Path, schemas: dict[str, object], cases: dict[str, dict], findings: list[str]) -> None:
    for path in list_json(root / "evaluation" / "results"):
        where = f"evaluation/results/{show(path.name)}"
        try:
            result = read_json(path)
        except ValueError:
            findings.append(f"evaluation: result-unparseable at {where}")
            continue
        check_result(result, where, root, schemas, cases, findings)


def run_static(root: Path) -> list[str]:
    schemas = load_schemas()
    findings: list[str] = []
    fixtures = check_fixtures(root, findings)
    cases = load_cases(root, schemas, fixtures, findings)
    check_results(root, schemas, cases, findings)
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
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0 or value != value or value in (float("inf"),):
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
    return run


def run_grade(root: Path, case_path: Path, arm: str, transcript_path: Path | None, manifest_path: Path | None) -> tuple[list[str], dict | None]:
    schemas = load_schemas()
    findings: list[str] = []
    fixtures = check_fixtures(root, findings)
    if findings:
        return findings, None
    try:
        case = read_json(case_path)
    except ValueError:
        return ["evaluation: case-unparseable at case"], None
    if not check_case(case, "case", schemas, fixtures, findings):
        return findings, None
    assert isinstance(case, dict)
    if arm not in ARMS:
        return ["evaluation: arm-unknown at arm"], None
    if arm not in case["arms"]:
        return ["evaluation: arm-not-in-case at arm"], None
    base = {"schema": "are.eval-result/v1", "case_id": case["id"], "fixture_tree_sha256": case["fixture"]["tree_sha256"]}
    if arm == "D":
        run = {"arm": "D", "evidence_class": "static", "outcome": "NOT_APPLICABLE", "reason": "No planner exists yet, so arm D is not applicable."}
        return [], {**base, "runs": [run]}
    if transcript_path is None:
        return ["evaluation: transcript-missing at transcript"], None
    try:
        transcript = read_json(transcript_path)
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
        if schema_errors(manifest, schemas, "eval-result.v1.json", "manifest"):
            return ["evaluation: manifest-invalid at manifest"], None
        assert isinstance(manifest, dict)
        if manifest["transcript_sha256"] != sha256_file(transcript_path):
            return ["evaluation: manifest-hash-mismatch at manifest"], None
    assert isinstance(transcript, dict)
    result = {**base, "runs": [build_run(case, transcript, arm, manifest)]}
    if schema_errors(result, schemas, "eval-result.v1.json"):
        raise EnvError("the runner produced a result that does not match its own schema")
    return [], result


# ------------------------------------------------------------------------ CLI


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
        print("usage: are_eval.py static [--root DIR] | grade --case FILE --arm A|B|C|D "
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
    for line in findings:
        print(line)
    if findings:
        print(f"evaluation: FAIL ({len(findings)} findings)", file=sys.stderr)
        return 1
    if result is not None:
        text = json.dumps(result, indent=2) + "\n"
        if "--out" in opts:
            try:
                Path(opts["--out"]).write_text(text, encoding="utf-8")
            except OSError:
                print("evaluation: ERROR cannot write the output file", file=sys.stderr)
                return 2
        else:
            sys.stdout.write(text)
        return 0
    print("evaluation: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
