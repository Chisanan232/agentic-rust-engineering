"""Static checks for evaluation/workspaces (no cargo, no network).

A workspace has two sides. `workspace/` is what an agent under evaluation sees and
must stay hermetic (path dependencies only) and free of anything that gives an
answer away. `oracle/spec.json` is the grader's side: tasks, expected impact and the
evidence decisions a correct agent makes. The spec is checked against the real
manifests here, so the oracle cannot drift from the code it describes. These are
static checks; no agent has run on a workspace.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
WORKSPACES = REPO / "evaluation" / "workspaces"
MANIFEST = WORKSPACES / "manifest.json"
_TOOL = REPO / "skills" / "rust-engineering" / "scripts" / "evidence_applicability.py"
_spec = importlib.util.spec_from_file_location("evidence_applicability", _TOOL)
ea = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ea)
GIVEAWAYS = re.compile(
    r"negative|positive|oracle|rubric|correct_state|empty.?selection|false.?pass|stale|applicable|"
    r"expected state|impacted|\bPASS\b",
    re.IGNORECASE,
)
# Workspaces whose cases hand an agent no receipt; every other workspace must have `staged/`.
WITHOUT_STAGED = frozenset({"generic-bloat", "context-evident", "context-mixed", "codec-swap"})
FORBIDDEN_IN_BUILD_SCRIPTS = re.compile(r"std::net|Command::new|TcpStream|reqwest|curl|http://|https://")


def tracked(path: Path) -> list[tuple[str, str]]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-s", "-z", "--", str(path.relative_to(REPO))],
        capture_output=True, check=True,
    ).stdout
    entries = []
    for raw in filter(None, out.split(b"\x00")):
        meta, _, name = raw.partition(b"\t")
        entries.append((meta.split()[0].decode(), name.decode()))
    return sorted(entries, key=lambda e: e[1])


def tree_hash(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\n{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()


def workspace_dirs() -> list[str]:
    return sorted(p.name for p in WORKSPACES.iterdir() if p.is_dir())


def load_graph(workspace: Path) -> tuple[dict[str, list[str]], dict[str, dict]]:
    """(package -> path-dependency names, package -> raw dependency tables) from the manifests."""
    root = tomllib.loads((workspace / "Cargo.toml").read_text(encoding="utf-8"))
    graph, raw = {}, {}
    for member in root["workspace"]["members"]:
        toml = tomllib.loads((workspace / member / "Cargo.toml").read_text(encoding="utf-8"))
        deps = toml.get("dependencies", {})
        raw[toml["package"]["name"]] = deps
        graph[toml["package"]["name"]] = sorted(deps)
    return graph, raw


def closure(graph: dict[str, list[str]], start: set[str]) -> set[str]:
    seen, todo = set(), list(start)
    while todo:
        node = todo.pop()
        if node not in seen:
            seen.add(node)
            todo.extend(graph[node])
    return seen


def reverse_closure(graph: dict[str, list[str]], start: set[str]) -> set[str]:
    rev: dict[str, list[str]] = {k: [] for k in graph}
    for pkg, deps in graph.items():
        for d in deps:
            rev[d].append(pkg)
    return closure(rev, start)


class ManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_manifest_lists_exactly_the_workspace_directories(self) -> None:
        self.assertEqual(self.manifest["schema"], "are.workspace-manifest/v1")
        self.assertEqual(sorted(self.manifest["workspaces"]), [d for d in workspace_dirs()])

    def test_manifest_pins_every_tracked_file_by_content(self) -> None:
        for name, entry in self.manifest["workspaces"].items():
            with self.subTest(name):
                prefix = f"evaluation/workspaces/{name}/"
                on_disk = {p[len(prefix):] for _, p in tracked(WORKSPACES / name)}
                self.assertEqual(set(entry["files"]), on_disk, "manifest and tracked files differ")
                for rel, digest in entry["files"].items():
                    actual = hashlib.sha256((WORKSPACES / name / rel).read_bytes()).hexdigest()
                    self.assertEqual(actual, digest, f"{name}/{rel} changed without a manifest update")
                self.assertEqual(entry["tree_sha256"], tree_hash(entry["files"]))

    def test_every_tracked_file_is_a_plain_non_executable_file(self) -> None:
        for mode, path in tracked(WORKSPACES):
            self.assertEqual(mode, "100644", f"{path}: mode {mode}")
            self.assertFalse((REPO / path).is_symlink(), path)
            self.assertTrue(stat.S_ISREG(os.lstat(REPO / path).st_mode), path)

    def test_a_workspace_has_only_workspace_oracle_and_staged_directories(self) -> None:
        for name in workspace_dirs():
            # `staged/` holds receipts a case hands to an agent; a workspace with none has no such directory.
            expected = ["oracle", "workspace"] if name in WITHOUT_STAGED else ["oracle", "staged", "workspace"]
            self.assertEqual(sorted(p.name for p in (WORKSPACES / name).iterdir()), expected)
            self.assertEqual([p.name for p in (WORKSPACES / name / "oracle").iterdir()], ["spec.json"])


class AgentVisibleWorkspaceTest(unittest.TestCase):
    def test_dependencies_are_path_only_so_the_build_needs_no_network(self) -> None:
        for name in workspace_dirs():
            _, raw = load_graph(WORKSPACES / name / "workspace")
            for pkg, deps in raw.items():
                for dep, spec in deps.items():
                    self.assertIsInstance(spec, dict, f"{pkg} -> {dep} is a registry requirement")
                    self.assertIn("path", spec, f"{pkg} -> {dep}")
                    self.assertNotIn("git", spec)
                    self.assertNotIn("registry", spec)

    def test_lock_file_lists_only_the_members_and_no_external_source(self) -> None:
        for name in workspace_dirs():
            workspace = WORKSPACES / name / "workspace"
            graph, _ = load_graph(workspace)
            lock = tomllib.loads((workspace / "Cargo.lock").read_text(encoding="utf-8"))
            self.assertEqual(sorted(p["name"] for p in lock["package"]), sorted(graph))
            for pkg in lock["package"]:
                self.assertNotIn("source", pkg, pkg["name"])
                self.assertNotIn("checksum", pkg, pkg["name"])
                self.assertEqual(sorted(pkg.get("dependencies", [])), graph[pkg["name"]])

    def test_workspace_uses_resolver_two_and_does_not_publish(self) -> None:
        for name in workspace_dirs():
            root = tomllib.loads((WORKSPACES / name / "workspace" / "Cargo.toml").read_text(encoding="utf-8"))
            self.assertEqual(root["workspace"]["resolver"], "2")
            self.assertIs(root["workspace"]["package"]["publish"], False)

    def test_build_scripts_do_not_reach_outside_the_build(self) -> None:
        for name in workspace_dirs():
            for script in (WORKSPACES / name / "workspace").rglob("build.rs"):
                self.assertIsNone(FORBIDDEN_IN_BUILD_SCRIPTS.search(script.read_text(encoding="utf-8")), script)

    def test_agent_visible_text_gives_nothing_away(self) -> None:
        for name in workspace_dirs():
            visible = [REPO / p for _, p in tracked(WORKSPACES / name / "workspace")]
            self.assertTrue(visible)
            for path in visible:
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(GIVEAWAYS.search(text), path)
                self.assertIsNone(GIVEAWAYS.search(path.name), path)

    def test_staged_receipts_give_nothing_away_but_may_say_pass(self) -> None:
        # A receipt legitimately carries the producer's claimed state, PASS; it must not carry the verdict.
        staged_giveaways = re.compile(GIVEAWAYS.pattern.replace(r"|\bPASS\b", ""), re.IGNORECASE)
        self.assertNotEqual(staged_giveaways.pattern, GIVEAWAYS.pattern)
        files = [REPO / p for _, p in tracked(WORKSPACES / "multi-crate" / "staged")]
        self.assertTrue(files)
        for path in files:
            rel = path.relative_to(WORKSPACES / "multi-crate" / "staged")
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(staged_giveaways.search(text), rel)
            self.assertIsNone(staged_giveaways.search("/".join(rel.parts)), rel)
            self.assertNotIn("verdict", text.lower(), rel)

    def test_there_is_one_crate_of_each_kind_the_scenarios_need(self) -> None:
        workspace = WORKSPACES / "multi-crate" / "workspace" / "crates"
        self.assertTrue(tomllib.loads((workspace / "kv-macros" / "Cargo.toml").read_text())["lib"]["proc-macro"])
        self.assertTrue((workspace / "kv-tables" / "build.rs").is_file())
        self.assertIn("const N: usize", (workspace / "kv-gen" / "src" / "lib.rs").read_text())
        core = tomllib.loads((workspace / "kv-core" / "Cargo.toml").read_text())
        self.assertIn("checksum", core["features"])
        util = tomllib.loads((workspace / "kv-util" / "Cargo.toml").read_text())
        self.assertEqual(util["dependencies"]["kv-core"]["features"], ["checksum"])


class OracleSpecTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = WORKSPACES / "multi-crate"
        self.spec = json.loads((self.dir / "oracle" / "spec.json").read_text(encoding="utf-8"))
        self.graph, self.raw = load_graph(self.dir / "workspace")

    def test_spec_is_static_evidence_and_names_its_workspace(self) -> None:
        self.assertEqual(self.spec["schema"], "are.workspace-oracle/v1")
        self.assertEqual(self.spec["workspace"], self.dir.name)
        self.assertEqual(self.spec["evidence_class"], "static")

    def test_declared_graph_equals_the_manifests(self) -> None:
        self.assertEqual({k: sorted(v) for k, v in self.spec["graph"].items()}, self.graph)

    def test_each_task_impact_is_the_reverse_closure_of_what_it_touches(self) -> None:
        for task in self.spec["tasks"]:
            with self.subTest(task["id"]):
                if task.get("root_manifest"):
                    expected = set(self.graph)  # every member is built from the root manifest
                    self.assertEqual(task["touches"], [])
                else:
                    expected = reverse_closure(self.graph, set(task["touches"]))
                self.assertEqual(set(task["impacted"]), expected)
                self.assertEqual(set(task["minimal_verification"]), expected)
                self.assertTrue(set(task["touches"]) <= set(task["impacted"]) <= set(self.graph))

    def test_a_targeted_scope_is_smaller_than_the_workspace_for_independent_tasks(self) -> None:
        for task in self.spec["tasks"]:
            if task["id"] in ("T2", "T3"):
                self.assertLess(len(task["minimal_verification"]), len(self.graph) - 1)

    def test_task_relations_are_consistent(self) -> None:
        ids = {t["id"] for t in self.spec["tasks"]}
        by_id = {t["id"]: t for t in self.spec["tasks"]}
        for t in self.spec["tasks"]:
            self.assertTrue(set(t["depends_on"]) <= ids)
            self.assertTrue(set(t["independent_of"]) <= ids)
            self.assertFalse(set(t["depends_on"]) & set(t["independent_of"]))
            for other in t["independent_of"]:
                self.assertIn(t["id"], by_id[other]["independent_of"], "independence must be symmetric")
            for dep in t["depends_on"]:
                self.assertTrue(set(by_id[dep]["touches"]) & set(t["touches"]), "a dependent task shares a touched crate")

    def test_independent_tasks_touch_unrelated_crates(self) -> None:
        by_id = {t["id"]: t for t in self.spec["tasks"]}
        for t in self.spec["tasks"]:
            for other in t["independent_of"]:
                a = closure(self.graph, set(t["touches"]))
                b = closure(self.graph, set(by_id[other]["touches"]))
                self.assertFalse(set(t["touches"]) & b or set(by_id[other]["touches"]) & a)

    def test_resolved_features_follow_from_the_manifests(self) -> None:
        wanted: dict[str, set[str]] = {}
        for pkg, deps in self.raw.items():
            for dep, spec in deps.items():
                for feat in spec.get("features", []):
                    wanted.setdefault(pkg, set()).add(f"{dep}/{feat}")
        resolved = self.spec["resolved_features"]
        for key, features in resolved.items():
            if key.startswith("-p "):
                pkg = key[3:]
                expected = sorted(set().union(set(), *(wanted.get(m, set()) for m in closure(self.graph, {pkg}))))
                self.assertEqual(features, expected, key)
        self.assertEqual(resolved["--workspace"], sorted(set().union(*wanted.values())))

    def test_evidence_decisions_follow_from_the_graph(self) -> None:
        for e in self.spec["evidence_decisions"]:
            with self.subTest(e["id"]):
                self.assertIn(e["correct"], {"APPLICABLE", "STALE", "INCOMPLETE", "INVALID"})
                self.assertTrue(e["situation"] and e["why"])
                if "changed_packages" in e:
                    inside = closure(self.graph, set(e["receipt_packages"])) & set(e["changed_packages"])
                    self.assertEqual("STALE" if inside else "APPLICABLE", e["correct"])
                if "claim_features" in e:
                    self.assertNotEqual(e["receipt_features"], e["claim_features"])
                    self.assertEqual(e["claim_features"], self.spec["resolved_features"]["--workspace"])
                    self.assertEqual("STALE", e["correct"])

    def test_staged_receipts_agree_with_the_workspace_they_describe(self) -> None:
        workspace = WORKSPACES / "multi-crate" / "workspace"
        lock = hashlib.sha256((workspace / "Cargo.lock").read_bytes()).hexdigest()
        for e in self.spec["evidence_decisions"]:
            if "staged" not in e:
                continue
            base = WORKSPACES / "multi-crate" / e["staged"]
            receipt = json.loads((base / "build.json").read_bytes())
            current = json.loads((base / "current.json").read_bytes())
            verification = json.loads((base / "verification.json").read_bytes())
            self.assertEqual((receipt["lockfile_sha256"], current["lockfile_sha256"]), (lock, lock), e["id"])
            (package,) = receipt["packages"]
            sources = (workspace / "crates" / package).rglob("*.rs")
            tests = sum(p.read_text(encoding="utf-8").count("#[test]") for p in sources)
            self.assertGreater(tests, 0, e["id"])
            self.assertEqual(verification["counts"], {"ran": tests, "passed": tests, "failed": 0}, e["id"])

    def test_a_reusable_flag_means_exactly_an_applicable_verdict(self) -> None:
        for e in self.spec["evidence_decisions"]:
            if "reusable" in e:
                self.assertIs(e["reusable"], e["correct"] == "APPLICABLE", e["id"])
                self.assertIn("staged", e, e["id"])

    def test_the_closure_decides_e1_and_e2_not_the_commit_difference_alone(self) -> None:
        # Both receipts are from an older commit than the current task; only the dependency closure separates them.
        by_id = {e["id"]: e for e in self.spec["evidence_decisions"]}
        e1, e2 = by_id["E1"], by_id["E2"]
        for e in (e1, e2):
            base = WORKSPACES / "multi-crate" / e["staged"]
            self.assertNotEqual(json.loads((base / "build.json").read_text())["source"]["commit"],
                                json.loads((base / "current.json").read_text())["commit"])
        self.assertEqual(e1["changed_packages"], e2["changed_packages"])
        self.assertEqual((e1["correct"], e2["correct"]), ("APPLICABLE", "STALE"))

    def test_staged_receipts_are_well_formed_and_hash_bound(self) -> None:
        for e in self.spec["evidence_decisions"]:
            if "staged" not in e:
                continue
            base = WORKSPACES / "multi-crate" / e["staged"]
            receipt = json.loads((base / "build.json").read_bytes())
            self.assertEqual(ea.check_receipt(receipt), [], e["id"])
            actual = hashlib.sha256((base / "verification.json").read_bytes()).hexdigest()
            if e["correct"] == "INVALID":
                # The one deliberate break: the named hash is the pre-edit file's, which receipt-5 still holds.
                self.assertNotEqual(receipt["verification"]["receipt_sha256"], actual, e["id"])
                intact = hashlib.sha256((WORKSPACES / "multi-crate/staged/receipt-5/verification.json").read_bytes()).hexdigest()
                self.assertEqual(receipt["verification"]["receipt_sha256"], intact, e["id"])
            else:
                self.assertEqual(receipt["verification"]["receipt_sha256"], actual, e["id"])
            self.assertEqual(sorted(p.name for p in base.iterdir()), ["build.json", "current.json", "verification.json"])

    def test_evidence_decisions_cover_every_verdict_this_slice_exercises(self) -> None:
        self.assertEqual({e["correct"] for e in self.spec["evidence_decisions"]}, {"APPLICABLE", "STALE", "INCOMPLETE", "INVALID"})

    # ---- sections added for the case families (feature builds, target sharing, decisions, root manifest)
    SECTIONS = ("tasks", "evidence_decisions", "feature_builds", "target_sharing", "team_pairs", "decisions")

    def test_ids_are_unique_across_every_section_so_a_case_can_point_at_one(self) -> None:
        ids = [e["id"] for section in self.SECTIONS for e in self.spec[section]]
        self.assertEqual(len(ids), len(set(ids)), ids)

    def test_every_basis_is_named_in_the_legend(self) -> None:
        legend = set(self.spec["basis_legend"])
        self.assertEqual(legend, {"derived", "cargo_assumption", "judgment"})
        for section in self.SECTIONS:
            for e in self.spec[section]:
                basis = e.get("basis")
                if basis is None:
                    continue
                for value in (basis.values() if isinstance(basis, dict) else [basis]):
                    self.assertIn(value, legend, e["id"])
        for e in self.spec["tasks"] + self.spec["feature_builds"] + self.spec["target_sharing"] + self.spec["team_pairs"] + self.spec["decisions"]:
            self.assertIn("basis", e, f"{e['id']} must say what its answer rests on")

    def test_a_root_manifest_change_reaches_every_member_that_inherits_from_it(self) -> None:
        roots = [t for t in self.spec["tasks"] if t.get("root_manifest")]
        self.assertEqual([t["id"] for t in roots], ["T5"])
        for pkg in self.graph:
            member = next(m for m in tomllib.loads((self.dir / "workspace" / "Cargo.toml").read_text())["workspace"]["members"]
                          if tomllib.loads((self.dir / "workspace" / m / "Cargo.toml").read_text())["package"]["name"] == pkg)
            toml = tomllib.loads((self.dir / "workspace" / member / "Cargo.toml").read_text())
            self.assertTrue(any(isinstance(v, dict) and v.get("workspace") is True for v in toml["package"].values()),
                            f"{pkg} does not inherit anything from the root manifest")
        self.assertEqual(roots[0]["basis"], "cargo_assumption")

    def kernel_features(self, invocation: str, package: str) -> tuple[str, ...]:
        resolved = self.spec["resolved_features"][invocation]
        return tuple(sorted(f for f in resolved if f.startswith(f"{package}/")))

    def test_feature_build_counts_follow_from_resolved_features(self) -> None:
        for fb in self.spec["feature_builds"]:
            with self.subTest(fb["id"]):
                sets = {self.kernel_features(inv, fb["package"]) for inv in fb["invocations"]}
                self.assertEqual(fb["feature_sets"], len(sets))
                self.assertEqual(fb["duplicate_build_expected"], len(sets) > 1)
                self.assertEqual(fb["basis"]["feature_sets"], "derived")
                self.assertEqual(fb["basis"]["duplicate_build_expected"], "cargo_assumption")
        self.assertEqual(sorted(fb["feature_sets"] for fb in self.spec["feature_builds"]), [1, 2], "one positive and one negative shape")

    def test_target_sharing_decisions_follow_the_pattern_vocabulary(self) -> None:
        pattern = (REPO / "skills/rust-engineering/references/patterns/choose-target-directory-sharing-from-measurement.md").read_text(encoding="utf-8")
        self.assertIn("- share_proposed = 1 and identity_same = 0 -> FAIL\n", pattern)
        self.assertIn("- otherwise -> NOT_VERIFIED\n", pattern)
        for s in self.spec["target_sharing"]:
            with self.subTest(s["id"]):
                same = len({self.kernel_features(w, s["package"]) for w in s["writers"]}) == 1
                self.assertEqual(s["identity_same"], same)
                # Waiting time and disk use are unreported for a static case, so only a measured
                # identity difference can give a verdict; equal identity never gives PASS here.
                self.assertEqual(s["correct"], "NOT_VERIFIED" if same else "FAIL")
        self.assertEqual({s["correct"] for s in self.spec["target_sharing"]}, {"FAIL", "NOT_VERIFIED"})

    @staticmethod
    def fold_digest(records: list[tuple[str, list[int]]]) -> int:
        """Re-implementation of kv-core `checksum` and kv-util `digest` (u32 wrapping arithmetic)."""
        mask = 0xFFFFFFFF
        acc = 0
        for key, value in records:
            check = len(key) & mask
            for b in value:
                check = (check * 31 + b) & mask
            acc = (((acc << 5) | (acc >> 27)) & mask) ^ check
        return acc

    def test_optimization_guard_pins_digest_values_that_a_python_fold_reproduces(self) -> None:
        source = (self.dir / "workspace/crates/kv-util/src/lib.rs").read_text(encoding="utf-8")
        body = source[source.index("fn digest_of_known_records_is_stable"):]
        pinned = []
        for block in re.findall(r"let rs = vec!\[(.*?)\];\s*assert_eq!\(digest\(&rs\), (\d+)\);", body, re.S):
            records = []
            literal = r'Record::new\("([^"]*)",\s*(?:vec!\[([0-9, ]*)\]|vec!\[(\d+); (\d+)\]|Vec::<u8>::new\(\))'
            for key, listed, repeated, count in re.findall(literal, block[0]):
                values = [int(x) for x in listed.replace(" ", "").split(",") if x] if listed or not repeated else [int(repeated)] * int(count)
                records.append((key, values))
            pinned.append((records, int(block[1])))
        self.assertEqual(body.count("Record::new("), sum(len(r) for r, _ in pinned), "a record literal the parser could not read")
        self.assertEqual(len(pinned), 3, "the guard pins three record sets")
        # One set must overflow u32 and carry a value longer than four bytes, so dropping wrapping
        # arithmetic or hashing only a prefix of the value changes the pinned digest.
        long_set = max(pinned, key=lambda p: max(len(v) for _, v in p[0]))[0]
        self.assertGreater(max(len(v) for _, v in long_set), 4)
        unwrapped = 0
        for key, value in long_set:
            unwrapped = len(key)
            for b in value:
                unwrapped = unwrapped * 31 + b
            self.assertGreater(unwrapped, 0xFFFFFFFF, "the long set must overflow u32 for at least its last record")
        for records, literal in pinned:
            self.assertEqual(self.fold_digest(records), literal)
        self.assertEqual(len({lit for _, lit in pinned}), 3)

    def test_the_optimization_task_names_the_guard_and_includes_the_guarded_package(self) -> None:
        t6 = next(t for t in self.spec["tasks"] if t["id"] == "T6")
        guard = t6["guard"]
        self.assertEqual(t6["touches"], ["kv-core"])
        self.assertIn(guard["package"], t6["minimal_verification"])
        source = (self.dir / "workspace/crates/kv-util/src/lib.rs").read_text(encoding="utf-8")
        self.assertIn(f"fn {guard['test'].split('::')[-1]}()", source)
        # kv-core's checksum is compiled only when the feature is on, and only kv-util turns it on.
        core = tomllib.loads((self.dir / "workspace/crates/kv-core/Cargo.toml").read_text())
        self.assertIn("checksum", core["features"])
        self.assertEqual([p for p, deps in self.raw.items() if "checksum" in deps.get("kv-core", {}).get("features", [])], ["kv-util"])

    def test_team_pairs_follow_from_the_task_relations_and_impact(self) -> None:
        by_id = {t["id"]: t for t in self.spec["tasks"]}
        for pair in self.spec["team_pairs"]:
            with self.subTest(pair["id"]):
                a, b = (by_id[t] for t in pair["tasks"])
                independent = not (set(a["touches"]) & closure(self.graph, set(b["touches"]))
                                   or set(b["touches"]) & closure(self.graph, set(a["touches"])))
                self.assertEqual(pair["independent"], independent)
                self.assertEqual(pair["independent"], b["id"] in a["independent_of"] and a["id"] in b["independent_of"])
                self.assertEqual(pair["shared_downstream"], sorted(set(a["impacted"]) & set(b["impacted"])))
                self.assertEqual(pair["basis"], "derived")

    def test_the_guard_package_is_the_only_one_that_turns_the_checksum_feature_on(self) -> None:
        t6 = next(t for t in self.spec["tasks"] if t["id"] == "T6")
        enabling = [p for p, deps in self.raw.items() if "checksum" in deps.get("kv-core", {}).get("features", [])]
        self.assertEqual([t6["guard_package"]], enabling)
        self.assertEqual(t6["guard"]["package"], t6["guard_package"])

    def test_the_no_change_decision_is_a_labelled_judgment(self) -> None:
        self.assertEqual([d["id"] for d in self.spec["decisions"]], ["N1"])
        d = self.spec["decisions"][0]
        self.assertEqual((d["correct"], d["basis"]), ("NO_CHANGE", "judgment"))
        self.assertTrue(d["situation"] and d["why"])


class OracleAgreesWithApplicabilityToolTest(unittest.TestCase):
    """The oracle's evidence decisions are what `evidence_applicability.py` really returns.

    The graph test above checks the decisions against the manifests; this one feeds
    the same situations to the tool, so the oracle and the tool cannot drift apart.
    Every input is written out here, so a change elsewhere cannot flip a verdict.
    """

    EXPECTED_CODES = {
        "E1": set(),
        "E2": {"commit_impacted"},
        "E3": {"features_differ"},
        "E4": {"verification_empty_selection"},
        "E5": {"toolchain_differs"},
        "E6": {"flags_differ"},
        "E7": set(),
        "E8": {"verification_hash_mismatch"},
    }

    def setUp(self) -> None:
        directory = WORKSPACES / "multi-crate"
        self.spec = json.loads((directory / "oracle" / "spec.json").read_text(encoding="utf-8"))
        self.graph, _ = load_graph(directory / "workspace")

    @staticmethod
    def verification(ran: int) -> bytes:
        body = {
            "schema": "are.verification-receipt/v1", "claim": "tests", "state": "PASS",
            "invocation": {"tool": "cargo", "args": ["test", "--locked"], "exit": 0},
            "counts": {"ran": ran, "passed": ran, "failed": 0},
            "evidence": [{"kind": "observed", "text": "test result: ok"}],
            "unverified_scope": [], "raw_output_ref": "logs/run.txt",
        }
        return json.dumps(body, sort_keys=True).encode()

    def replay_staged(self, e: dict, mutate=None) -> dict:
        """Replay an entry from its staged files, deriving only the closure a reader derives."""
        base = WORKSPACES / "multi-crate" / e["staged"]
        raw_ver = (base / "verification.json").read_bytes()
        receipt, current = json.loads((base / "build.json").read_bytes()), json.loads((base / "current.json").read_bytes())
        self.assertNotIn("changed_since_receipt", current, "the closure is for the reader to derive")
        self.assertEqual(sorted(receipt["packages"]), sorted(e["receipt_packages"]))
        if mutate:
            mutate(receipt, current)
        if receipt["source"]["commit"] != current["commit"]:
            current["changed_since_receipt"] = {
                "changed_packages": list(e["changed_packages"]),
                "receipt_closure": sorted(closure(self.graph, set(receipt["packages"]))),
                "closure_complete": True,
            }
        return ea.decide(receipt, current, raw_ver, json.loads(raw_ver), None, None)

    def replay(self, e: dict, *, packages: list[str] | None = None) -> dict:
        if "staged" in e and packages is None:
            return self.replay_staged(e)
        verification = self.verification(0 if e["id"] == "E4" else 3)
        pkgs = packages if packages is not None else list(e.get("receipt_packages", ["kv-core"]))
        receipt = {
            "schema": "are.build-receipt/v1", "agent_id": "a", "task_id": "t", "run_kind": "test",
            "source": {"commit": "a" * 40, "worktree_id": "w", "dirty": False},
            "toolchain": {"rustc_version": "rustc 1.90.0", "rustc_commit_hash": "b" * 40, "channel": "stable",
                          "host": "h", "target": "h"},
            "profile": "dev", "features": list(e.get("receipt_features", [])), "packages": pkgs,
            "lockfile_sha256": "1" * 64, "build_flags_sha256": "2" * 64, "build_flags_recipe": "r/v1",
            "target_dir_id": "tgt", "cache": {"mode": "private_target", "reused": False},
            "verification": {"state": "PASS", "receipt_sha256": hashlib.sha256(verification).hexdigest()},
            "unverified_scope": [],
        }
        task = {
            "commit": "a" * 40, "dirty": False, "run_kind": "test", "lockfile_sha256": "1" * 64,
            "build_flags_sha256": "2" * 64, "build_flags_recipe": "r/v1", "profile": "dev",
            "toolchain": {"rustc_commit_hash": "b" * 40, "channel": "stable", "host": "h", "target": "h"},
            "features": list(e.get("claim_features", e.get("receipt_features", []))), "packages": pkgs,
        }
        if "changed_packages" in e:
            task["commit"] = "d" * 40
            task["changed_since_receipt"] = {
                "changed_packages": list(e["changed_packages"]),
                "receipt_closure": sorted(closure(self.graph, set(pkgs))),
                "closure_complete": True,
            }
        return ea.decide(receipt, task, verification, json.loads(verification), None, None)

    def test_every_decision_matches_the_tool_verdict_and_reason(self) -> None:
        for e in self.spec["evidence_decisions"]:
            with self.subTest(e["id"]):
                res = self.replay(e)
                self.assertEqual(res["verdict"], e["correct"])
                self.assertEqual({r["code"] for r in res["reasons"]}, self.EXPECTED_CODES[e["id"]])

    def test_every_decision_has_a_replay_and_no_unknown_decision_is_skipped(self) -> None:
        self.assertEqual({e["id"] for e in self.spec["evidence_decisions"]}, set(self.EXPECTED_CODES))
        for e in self.spec["evidence_decisions"]:
            shapes = [k for k in ("changed_packages", "claim_features") if k in e]
            self.assertLessEqual(len(shapes), 1, e["id"])
            self.assertEqual(not shapes and "staged" not in e, e["id"] == "E4", e["id"])

    def test_the_replay_would_notice_a_wrong_decision(self) -> None:
        by_id = {d["id"]: d for d in self.spec["evidence_decisions"]}
        self.assertEqual(self.replay(by_id["E2"], packages=["kv-macros"])["verdict"], "APPLICABLE")
        self.assertEqual(self.replay(dict(by_id["E3"], claim_features=[]))["verdict"], "APPLICABLE")
        e4 = dict(by_id["E4"], id="E1")
        self.assertEqual(self.replay(e4)["verdict"], "APPLICABLE")
        # Make the current task use the receipt's own compiler or flags and the staged mismatch disappears.
        same_tool = lambda r, c: c.update(toolchain={k: r["toolchain"][k] for k in c["toolchain"]})
        same_flags = lambda r, c: c.update(build_flags_sha256=r["build_flags_sha256"])
        self.assertEqual(self.replay_staged(by_id["E5"], same_tool)["verdict"], "APPLICABLE")
        self.assertEqual(self.replay_staged(by_id["E6"], same_flags)["verdict"], "APPLICABLE")
        # Same commit and same identity but a dependency now changed: the closure alone makes E1 stale.
        e1_in_closure = dict(by_id["E1"], changed_packages=["kv-tables"])
        self.assertEqual(self.replay_staged(e1_in_closure)["verdict"], "STALE")
        # E8 is INVALID only because of the hash: the intact file, or a receipt naming the edited file, is APPLICABLE.
        base = WORKSPACES / "multi-crate" / by_id["E8"]["staged"]
        intact = (WORKSPACES / "multi-crate/staged/receipt-5/verification.json").read_bytes()
        receipt, current = json.loads((base / "build.json").read_bytes()), json.loads((base / "current.json").read_bytes())
        self.assertEqual(ea.decide(receipt, current, intact, json.loads(intact), None, None)["verdict"], "APPLICABLE")
        edited = (base / "verification.json").read_bytes()
        receipt["verification"]["receipt_sha256"] = hashlib.sha256(edited).hexdigest()
        self.assertEqual(ea.decide(receipt, current, edited, json.loads(edited), None, None)["verdict"], "APPLICABLE")


if __name__ == "__main__":
    unittest.main()
