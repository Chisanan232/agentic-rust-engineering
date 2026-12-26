"""The shipped utilities need nothing beyond the Python standard library and never reach the network.

ADR 0007 section 7: utilities are optional and work without a tracker, scheduler, provider
or agent framework. This checks the imports of the utility and the repository checkers
statically, so adding a third-party or network dependency fails here.
"""
from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
UTILITIES = (
    "skills/rust-engineering/scripts/compare_benchmarks.py",
    "skills/rust-engineering/scripts/evidence_applicability.py",
    "skills/rust-engineering/scripts/impact_scope.py",
    "skills/rust-engineering/scripts/discover_context.py",
    "skills/rust-engineering/scripts/test_receipt.py",
    "skills/rust-engineering/scripts/cargo_diagnostics.py",
    "skills/rust-engineering/scripts/cargo_tree_reader.py",
    "skills/rust-engineering/scripts/cargo_timings_reader.py",
    "skills/rust-engineering/scripts/artifact_accounting.py",
    "skills/rust-engineering/scripts/admission_preflight.py",
    "skills/rust-engineering/scripts/build_log_metrics.py",
    "scripts/check_rust_examples.py",
    "evaluation/runner/are_eval.py",
    "evaluation/harness/bundle.py",
    "evaluation/harness/checklist.py",
    "evaluation/harness/checklist_2.py",
    "evaluation/harness/launcher.py",
    "evaluation/harness/real_run.py",
    "evaluation/harness/adapters.py",
    "evaluation/harness/collectors.py",
    "evaluation/harness/cargo_shim.py",
    "evaluation/harness/score_cohort.py",
    "evaluation/harness/score_wiring.py",
    "evaluation/harness/score_signals.py",
    "scripts/build_publication_tree.py",
    "scripts/check_schemas.py",
    "scripts/check_codex_install.py",
    "scripts/check_api_key_shape.py",
    "scripts/prepare_discovery_probes.py",
    "scripts/check_hygiene.py",
    "scripts/check_patterns.py",
    "scripts/check_policy.py",
    "scripts/check_skills.py",
    "scripts/release_readiness.py",
)
NETWORK = {"socket", "ssl", "urllib", "http", "ftplib", "smtplib", "xmlrpc", "asyncio", "requests", "httpx"}


# urllib.parse only splits strings; it opens no connection.
OFFLINE_NETWORK_NAMESPACE = {"urllib.parse"}


def imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def imported_modules(path: Path) -> set[str]:
    return {name.split(".")[0] for name in imported_names(path)}


def network_imports(path: Path) -> set[str]:
    return {n for n in imported_names(path) if n.split(".")[0] in NETWORK and n not in OFFLINE_NETWORK_NAMESPACE}


class UtilitiesAreOptionalTest(unittest.TestCase):
    def test_every_utility_imports_only_the_standard_library(self) -> None:
        for rel in UTILITIES:
            with self.subTest(rel):
                modules = imported_modules(REPO / rel)
                self.assertTrue(modules <= set(sys.stdlib_module_names) | {"__future__"}, modules - set(sys.stdlib_module_names))

    def test_no_utility_imports_a_network_module(self) -> None:
        for rel in UTILITIES:
            with self.subTest(rel):
                self.assertEqual(network_imports(REPO / rel), set())

    def test_the_list_covers_every_script_the_repository_ships(self) -> None:
        shipped = {
            str(p.relative_to(REPO))
            for root in ("skills", "evaluation/runner", "evaluation/harness", "scripts")
            for p in (REPO / root).rglob("*.py")
            if "tests" not in p.relative_to(REPO).parts
        }
        self.assertEqual(shipped, set(UTILITIES))

    def test_the_check_would_notice_a_third_party_import(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            sample = Path(d) / "x.py"
            sample.write_text("import requests\nfrom urllib.request import urlopen\nimport json\n", encoding="utf-8")
            self.assertEqual(imported_modules(sample), {"requests", "urllib", "json"})
            self.assertEqual(network_imports(sample), {"requests", "urllib.request"})
            sample.write_text("from urllib.parse import unquote\n", encoding="utf-8")
            self.assertEqual(network_imports(sample), set())


if __name__ == "__main__":
    unittest.main()
