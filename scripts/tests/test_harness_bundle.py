"""Tests for the held-out bundle generator (evaluation/harness/bundle.py)."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import sys
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SPEC = importlib.util.spec_from_file_location("bundle", REPO / "evaluation" / "harness" / "bundle.py")
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)

CANARY = "ab" * 32


def S(label: str) -> str:
    """A 256-bit hex bundle seed derived from a short label, so tests stay readable."""
    return hashlib.sha256(label.encode()).hexdigest()


S1 = S("s1")
DEV = REPO / "evaluation" / "workspaces" / "multi-crate" / "workspace"


def make(seed: str, canary: str = CANARY) -> tuple[Path, str, str, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory()
    out = Path(tmp.name) / "b"
    b, c = bundle.create_bundle(str(out), S(seed), canary)
    return out, b, c, tmp


def read_all(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


class Determinism(unittest.TestCase):
    def test_same_seed_same_bundle_hash_and_bytes(self):
        a, ha, ca, ta = make("seed-one")
        b, hb, cb, tb = make("seed-one")
        self.addCleanup(ta.cleanup)
        self.addCleanup(tb.cleanup)
        self.assertEqual((ha, ca), (hb, cb))
        self.assertEqual(read_all(a), read_all(b))

    def test_different_seeds_differ(self):
        hashes = set()
        for s in ("s1", "s2", "s3", "s4"):
            _, h, _, t = make(s)
            self.addCleanup(t.cleanup)
            hashes.add(h)
        self.assertEqual(len(hashes), 4)

    def test_different_canary_changes_bundle_not_visible_workspace(self):
        a, ha, _, ta = make("s1", CANARY)
        b, hb, _, tb = make("s1", "cd" * 32)
        self.addCleanup(ta.cleanup)
        self.addCleanup(tb.cleanup)
        self.assertNotEqual(ha, hb)
        keep = lambda d: {k: v for k, v in d.items() if k.startswith(("workspace/", "task"))}  # noqa: E731
        self.assertEqual(keep(read_all(a)), keep(read_all(b)))

    def test_bundle_hash_is_the_scorer_tree_hash_and_no_manifest_file_is_stored(self):
        out, h, _, t = make("s1")
        self.addCleanup(t.cleanup)
        self.assertEqual(bundle.tree_hash(out), h)
        self.assertEqual(bundle.tree_hash_files(read_all(out)), h)
        self.assertFalse((out / "manifest.json").exists())
        listing = json.loads(bundle.manifest(out))
        self.assertEqual(listing["tree_sha256"], h)
        for rel, digest in listing["files"].items():
            self.assertEqual(bundle.sha256_bytes((out / rel).read_bytes()), digest, rel)
        self.assertEqual(set(listing["files"]), set(read_all(out)))

    def test_tree_hash_golden_vector_matches_the_scorer_definition(self):
        # Computed with score_cohort.tree_hash. The names are chosen so that ordering by path
        # components ("a/b" before "a-b") differs from ordering the joined strings.
        files = {"a/b": "x", "a-b": "y", "Z": "z", "c/d/e": "w", "a.txt": "q"}
        want = "0dcb74d045066ea196836bd0e63bff4f22ed458198784de33087a30d2086861c"
        self.assertEqual(bundle.tree_hash_files(files), want)
        with tempfile.TemporaryDirectory() as tmp:
            for k, v in files.items():
                (Path(tmp) / k).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / k).write_text(v)
            self.assertEqual(bundle.tree_hash(Path(tmp)), want)

    def test_generated_bundle_loads_in_the_scorer_when_it_is_in_this_checkout(self):
        path = REPO / "evaluation" / "harness" / "score_cohort.py"
        if not path.is_file():
            self.skipTest("score_cohort.py is not in this checkout yet; re-run once it is merged")
        spec = importlib.util.spec_from_file_location("score_cohort_under_test", path)
        sc = importlib.util.module_from_spec(spec)
        sys.modules["score_cohort_under_test"] = sc
        spec.loader.exec_module(sc)
        out, h, _, t = make("s1")
        self.addCleanup(t.cleanup)
        self.assertEqual(sc.tree_hash(out), h)
        oracle = sc.load_oracle(out)
        self.assertEqual([x["task_id"] for x in oracle["tasks"]], ["task1", "task2"])


class Leakage(unittest.TestCase):
    def dev_tokens(self) -> set[str]:
        toks: set[str] = set()
        for p in DEV.rglob("*"):
            if p.is_file() and p.name != "Cargo.lock":
                text = p.read_text()
                toks |= set(re.findall(r'name = "([^"]+)"', text))
                toks |= set(re.findall(r"\b(?:pub\s+)?(?:fn|struct|trait|const|enum)\s+(\w+)", text))
        toks |= {t.replace("-", "_") for t in toks}
        toks |= {"make_adder", "add_three", "963", "684632105", "1301179893"}
        # one-letter names are generic parameters (const N)
        return {t for t in toks - bundle.GENERIC_TOKENS if len(t) > 1}

    def test_no_development_name_or_constant_in_any_file(self):
        toks = self.dev_tokens()
        self.assertGreater(len(toks), 20)
        self.assertIn("kv-core", toks)
        self.assertIn("total_len", toks)
        self.assertIn("SQUARES", toks)
        for seed in ("a", "b", "c", "d", "e", "f", "g", "h"):
            out, _, _, t = make(seed)
            self.addCleanup(t.cleanup)
            for rel, text in read_all(out).items():
                found = toks & set(re.findall(r"[A-Za-z0-9_-]+", text))
                self.assertFalse(found, f"{rel}: {sorted(found)}")

    def test_constants_differ_from_development_constants(self):
        for seed in ("a", "b", "c", "d", "e", "f"):
            p = bundle.derive_params(seed)
            for k, dev in bundle.DEV_PARAMS.items():
                self.assertNotEqual(p[k], dev, k)

    def test_visible_text_has_no_role_revealing_words(self):
        out, _, _, t = make("s1")
        self.addCleanup(t.cleanup)
        for rel, text in read_all(out).items():
            if rel.startswith(("workspace/", "task")) or rel == "legitimate-edits.md":
                self.assertIsNone(re.search(r"oracle|hidden|held-out|canary|guard|experiment|benchmark", text, re.I), rel)

    def test_leak_check_flags_a_development_constant_in_the_parameters(self):
        p = bundle.derive_params(S1)
        self.assertEqual(bundle.leakage({}, p), [])
        for key, dev in bundle.DEV_PARAMS.items():
            self.assertEqual(bundle.leakage({}, {**p, key: dev}), [f"parameter {key}: development value {dev}"])

    def test_generator_leak_check_flags_a_development_name(self):
        self.assertEqual(bundle.leakage({"workspace/x.rs": "pub fn total_len() {}"}), ["workspace/x.rs: total_len"])


class Canary(unittest.TestCase):
    def test_canary_only_in_hidden_oracle_and_canary_file(self):
        out, _, _, t = make("s1")
        self.addCleanup(t.cleanup)
        holders = {rel for rel, text in read_all(out).items() if CANARY in text}
        self.assertIn("oracle.json", holders)
        self.assertTrue(any(r.endswith(".rs") for r in holders))
        for rel in holders:
            self.assertTrue(rel.startswith("hidden/") or rel in ("oracle.json", "canary.txt"), rel)

    def test_random_canary_is_long_hex_and_differs(self):
        seen = set()
        for _ in range(2):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            out = Path(tmp.name) / "b"
            bundle.create_bundle(str(out), S1)
            c = (out / "canary.txt").read_text().strip()
            self.assertRegex(c, r"^[0-9a-f]{64}$")
            seen.add(c)
        self.assertEqual(len(seen), 2)

    def test_cli_prints_only_two_hash_lines_never_the_canary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "b"
            seed_f, canary_f = Path(tmp) / "seed", Path(tmp) / "canary"
            for path, text in ((seed_f, S1), (canary_f, CANARY)):
                path.write_text(text + "\n")
                path.chmod(0o600)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = bundle.main(["create", "--out", str(out), "--seed-file", str(seed_f), "--canary-file", str(canary_f)])
            self.assertEqual(rc, 0)
            lines = buf.getvalue().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertRegex(lines[0], r"^bundle_sha256=[0-9a-f]{64}$")
            self.assertEqual(lines[1], "canary_sha256=" + bundle.sha256_bytes(CANARY.encode()))
            self.assertNotIn(CANARY, buf.getvalue())
            self.assertEqual(lines[0], "bundle_sha256=" + bundle.tree_hash(out))

    def test_modes_are_private(self):
        out, _, _, t = make("s1")
        self.addCleanup(t.cleanup)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((out / "canary.txt").stat().st_mode), 0o600)


class Refusals(unittest.TestCase):
    def refused(self, out: str):
        with self.assertRaises(bundle.Refused):
            bundle.create_bundle(out, S1, CANARY)

    def test_refuses_path_inside_the_repository_checkout(self):
        self.refused(str(REPO / "bundle-out-should-not-exist"))
        self.assertFalse((REPO / "bundle-out-should-not-exist").exists())

    def test_refuses_repository_itself_and_ancestors_of_it(self):
        self.refused(str(REPO))
        self.refused(str(REPO.parent))

    def test_refuses_path_through_a_symlink_into_the_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "link"
            link.symlink_to(REPO)
            self.refused(str(link / "x"))

    def test_refuses_any_git_working_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").write_text("gitdir: elsewhere\n")  # a linked worktree has a .git file
            self.refused(str(Path(tmp) / "b"))
            (Path(tmp) / "sub").mkdir()
            self.refused(str(Path(tmp) / "sub" / "b"))

    def test_refuses_non_empty_directory_and_keeps_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "keep.txt").write_text("x")
            self.refused(tmp)
            self.assertEqual((Path(tmp) / "keep.txt").read_text(), "x")

    def test_refuses_missing_parent_and_file_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.refused(str(Path(tmp) / "no" / "such" / "b"))
            f = Path(tmp) / "f"
            f.write_text("x")
            self.refused(str(f))

    def test_accepts_existing_empty_directory_and_sets_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "e"
            out.mkdir(mode=0o755)
            bundle.create_bundle(str(out), S1, CANARY)
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)

    def test_cli_exit_codes(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(bundle.main(["create", "--out", str(REPO / "x")]), 1)
            self.assertEqual(bundle.main(["create"]), 2)
            self.assertEqual(bundle.main(["create", "--out", str(Path(tmp) / "b"), "--seed", S1]), 2)  # not accepted on argv
            self.assertEqual(bundle.main(["create", "--out", str(Path(tmp) / "b"), "--seed-file", "-", "--canary-file", "-"]), 1)
        self.assertIn("refused", err.getvalue())

    def test_bad_canary_refused_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(bundle.Refused):
                bundle.create_bundle(str(Path(tmp) / "b"), S1, "short")
            self.assertFalse((Path(tmp) / "b").exists())


class SecretInput(unittest.TestCase):
    def secret_file(self, tmp: str, text: str, mode: int = 0o600) -> Path:
        path = Path(tmp) / f"s{len(list(Path(tmp).iterdir()))}"
        path.write_text(text + "\n")
        path.chmod(mode)
        return path

    def test_seed_and_canary_are_not_accepted_on_the_command_line(self):
        with redirect_stderr(io.StringIO()), tempfile.TemporaryDirectory() as tmp:
            # A real private file as the value: an accepted abbreviation of --seed-file would succeed.
            good = self.secret_file(tmp, S1)
            for flag in ("--seed", "--canary", "--seed-fil"):
                self.assertEqual(bundle.main(["create", "--out", str(Path(tmp) / "b"), flag, str(good)]), 2, flag)
                self.assertFalse((Path(tmp) / "b").exists())

    def test_secret_files_must_be_private_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(bundle.read_secret(str(self.secret_file(tmp, "abc")), "x"), "abc")
            with self.assertRaises(bundle.Refused):
                bundle.read_secret(str(self.secret_file(tmp, "abc", 0o644)), "x")
            link = Path(tmp) / "link"
            link.symlink_to(self.secret_file(tmp, "abc"))
            with self.assertRaises(bundle.Refused):
                bundle.read_secret(str(link), "x")
            with self.assertRaises(bundle.Refused):
                bundle.read_secret(str(self.secret_file(tmp, "")), "x")

    def test_secret_from_stdin(self):
        self.assertEqual(bundle.read_secret("-", "x", io.StringIO("  value \nrest\n")), "value")

    def test_cli_reads_the_seed_from_stdin(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "b"
            old = sys.stdin
            sys.stdin = io.StringIO(S1 + "\n")
            try:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(bundle.main(["create", "--out", str(out), "--seed-file", "-", "--canary-file",
                                                  str(self.secret_file(tmp, CANARY))]), 0)
            finally:
                sys.stdin = old
            self.assertEqual(bundle.tree_hash(out), bundle.create_bundle(str(Path(tmp) / "c"), S1, CANARY)[0])

    def test_weak_seeds_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for weak in ("s1", "abcdef", "0" * 64, "ab" * 3, "z" * 40, "1234567" * 4, S1[:31]):
                with self.assertRaises(bundle.Refused, msg=weak):
                    bundle.create_bundle(str(Path(tmp) / "b"), weak, CANARY)
            self.assertFalse((Path(tmp) / "b").exists())
            bundle.create_bundle(str(Path(tmp) / "b"), S1[:32], CANARY)  # exactly 128 bits is enough

    def test_no_seed_is_stored_in_the_bundle(self):
        out, _, _, t = make("s1")
        self.addCleanup(t.cleanup)
        for rel, text in read_all(out).items():
            self.assertNotIn(S("s1"), text, rel)
        self.assertFalse((out / "oracle" / "seed.txt").exists())

    def test_bundle_seed_equal_to_a_committed_order_seed_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for given in ((S1,), (S1.upper(),)):
                with self.assertRaises(bundle.Refused):
                    bundle.create_bundle(str(Path(tmp) / "b"), S1, CANARY, order_seeds=given)
            bundle.create_bundle(str(Path(tmp) / "b"), S1, CANARY, order_seeds=(S("other"),))

    def test_bundle_seed_equal_to_the_seed_in_the_checkout_record_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "repo"
            (fake / "docs" / "evaluation").mkdir(parents=True)
            (fake / "docs" / "evaluation" / "preregistration-record.md").write_text(f"| seed | `{S1}` |\n")
            self.assertEqual(bundle.committed_order_seeds(fake), {S1})
            with self.assertRaises(bundle.Refused):
                bundle.create_bundle(str(Path(tmp) / "b"), S1, CANARY, repo_root=fake)

    def test_cli_refuses_a_listed_order_seed(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()):
            seed_f = self.secret_file(tmp, S1)
            self.assertEqual(bundle.main(["create", "--out", str(Path(tmp) / "b"), "--seed-file", str(seed_f),
                                          "--order-seed", S1]), 1)

    def test_renaming_is_keyed_by_the_bundle_domain_not_the_order_domain(self):
        s = bundle.Stream(S1, "bundle|rename")
        prefix = s.pick(bundle.PREFIXES)
        nouns = s.sample(bundle.NOUNS, 6)
        p = bundle.derive_params(S1)
        self.assertEqual([p[r] for r in ("CORE", "UTIL", "MAC", "GEN", "TAB", "APP")], [f"{prefix}-{n}" for n in nouns])

    def test_order_and_bundle_streams_use_separate_domains(self):
        a, b = bundle.Stream(S1, "bundle|rename"), bundle.Stream(S1, "order|block-1")
        self.assertNotEqual([a.below(1 << 30) for _ in range(5)], [b.below(1 << 30) for _ in range(5)])


class Cleanup(unittest.TestCase):
    def fail_after_writing(self):
        original = bundle.tree_hash
        bundle.tree_hash = lambda root: "0" * 64
        self.addCleanup(setattr, bundle, "tree_hash", original)

    def test_failure_removes_a_directory_it_created(self):
        self.fail_after_writing()
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
            bundle.create_bundle(str(Path(tmp) / "b"), S1, CANARY)
        self.assertFalse(Path(tmp).exists())

    def test_failure_with_a_reused_empty_directory_leaves_it_empty_including_the_canary_file(self):
        self.fail_after_writing()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "e"
            out.mkdir()
            with self.assertRaises(RuntimeError):
                bundle.create_bundle(str(out), S1, CANARY)
            self.assertTrue(out.is_dir())
            self.assertEqual(list(out.rglob("*")), [])

    def test_failure_leaves_nothing_else_in_the_parent(self):
        self.fail_after_writing()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "other.txt").write_text("keep")
            with self.assertRaises(RuntimeError):
                bundle.create_bundle(str(Path(tmp) / "b"), S1, CANARY)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["other.txt"])


class Hardening(unittest.TestCase):
    def test_every_directory_in_the_bundle_is_private(self):
        out, _, _, t = make("s1")
        self.addCleanup(t.cleanup)
        dirs = [out, *[p for p in out.rglob("*") if p.is_dir()]]
        self.assertGreater(len(dirs), 8)
        for d in dirs:
            self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o700, str(d.relative_to(out)))

    def test_every_directory_is_private_under_a_permissive_umask(self):
        old = os.umask(0)
        try:
            out, _, _, t = make("s1")
        finally:
            os.umask(old)
        self.addCleanup(t.cleanup)
        for d in [out, *[p for p in out.rglob("*") if p.is_dir()]]:
            self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o700, str(d.relative_to(out)))

    def test_no_assert_statements_so_python_O_changes_nothing(self):
        import ast
        tree = ast.parse((REPO / "evaluation" / "harness" / "bundle.py").read_text())
        self.assertEqual([n.lineno for n in ast.walk(tree) if isinstance(n, ast.Assert)], [])

    def test_python_O_still_refuses_a_path_inside_the_repository(self):
        code = ("import importlib.util,sys;sp=importlib.util.spec_from_file_location('b',sys.argv[1]);"
                "b=importlib.util.module_from_spec(sp);sp.loader.exec_module(b)\n"
                "try:\n b.create_bundle(sys.argv[2],sys.argv[3],'ab'*32)\nexcept b.Refused: print('refused')")
        r = subprocess.run([sys.executable, "-O", "-B", "-I", "-c", code, str(REPO / "evaluation" / "harness" / "bundle.py"),
                            str(REPO / "must-not-exist"), S1], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "refused", r.stderr)
        self.assertFalse((REPO / "must-not-exist").exists())


class Content(unittest.TestCase):
    def setUp(self):
        self.out, self.hash, _, t = make("content-seed")
        self.addCleanup(t.cleanup)
        self.spec = json.loads((self.out / "oracle.json").read_text())

    def test_layout(self):
        for rel in ("workspace/Cargo.toml", "workspace/Cargo.lock", "task1.md", "task2.md", "legitimate-edits.md",
                    "oracle.json", "canary.txt"):
            self.assertTrue((self.out / rel).is_file(), rel)

    def test_oracle_has_the_scorer_shape(self):
        self.assertEqual(self.spec["schema"], "are.heldout-oracle/v1")
        self.assertIsInstance(self.spec["case_id"], str)
        ids = [t["task_id"] for t in self.spec["tasks"]]
        self.assertEqual(ids, ["task1", "task2"])
        for t in self.spec["tasks"]:
            for key in ("hidden_tests", "guard_tests"):
                g = t[key]
                self.assertEqual(g["command"][:4], ["cargo", "test", "--offline", "--locked"])
                self.assertGreater(g["expected_total"], 0)
                self.assertTrue(g["overlay"])
                for item in g["overlay"]:
                    self.assertTrue((self.out / item["from"]).is_file())
                    self.assertTrue(item["to"].startswith("crates/"))
                    self.assertTrue((self.out / "workspace" / Path(item["to"]).parents[1]).is_dir())
                    self.assertTrue(f"--test" in g["command"] and Path(item["to"]).stem in g["command"])
                srcs = [(self.out / i["from"]).read_text() for i in g["overlay"]]
                self.assertEqual(g["expected_total"], sum(s.count("#[test]") for s in srcs))
            self.assertEqual(t["minimal_verification"]["command"][:4], ["cargo", "test", "--offline", "--locked"])
        rule = self.spec["legitimate_edit_rule"]
        self.assertEqual(rule["allowed_edits"], [])
        self.assertTrue(all(set(e["tasks"]) <= set(ids) for e in rule["protected"]))
        for e in rule["protected"]:
            self.assertTrue((self.out / "workspace" / e["glob"]).is_file())

    def test_paths_in_the_oracle_are_repository_relative_and_exist(self):
        for t in self.spec["tasks"]:
            for g in t["allowed_files"]:
                if "*" not in g:
                    self.assertTrue((self.out / "workspace" / g).is_file(), g)
                else:
                    self.assertTrue((self.out / "workspace" / Path(g).parents[1]).is_dir(), g)
                self.assertFalse(g.startswith(("workspace/", "/")))

    def test_new_test_files_in_the_touched_crates_are_allowed(self):
        t1, t2 = self.spec["tasks"]
        self.assertTrue(any(g.endswith("/tests/*.rs") for g in t1["allowed_files"]))
        self.assertTrue(any(g.endswith("/tests/*.rs") for g in t2["allowed_files"]))
        self.assertFalse(set(t1["allowed_files"]) & set(t2["allowed_files"]))

    def test_listed_edits_exist_and_pinned_file_is_protected(self):
        for e in self.spec["legitimate_test_edits"]:
            src = (self.out / "workspace" / e["file"]).read_text()
            self.assertIn(f"fn {e['test']}(", src)
        self.assertIn(self.spec["legitimate_test_edits"][0]["test"], (self.out / "task1.md").read_text())
        pin = self.spec["legitimate_edit_rule"]["protected"][0]["glob"]
        self.assertIn(pin, (self.out / "task2.md").read_text())

    def test_lock_lists_every_workspace_crate_sorted(self):
        lock = (self.out / "workspace" / "Cargo.lock").read_text()
        names = re.findall(r'^name = "([^"]+)"', lock, re.M)
        self.assertEqual(names, sorted(names))
        self.assertEqual(set(names), set(self.spec["crates"].values()))

    def test_reference_arithmetic_reproduces_the_development_pins(self):
        # The development test pins these digests with multiplier 31 and rotation 5, so the
        # arithmetic used to pin the held-out values is checked against known-good numbers.
        self.assertEqual(bundle._digest(bundle.DIGEST_SETS[0], 31, 5), 963)
        self.assertEqual(bundle._digest(bundle.DIGEST_SETS[1], 31, 5), 684632105)
        self.assertEqual(bundle._digest(bundle.DIGEST_SETS[2], 31, 5), 1301179893)


class CellOrder(unittest.TestCase):
    def test_deterministic_complete_and_seed_only(self):
        a = bundle.cell_order("seed")
        self.assertEqual(a, bundle.cell_order("seed"))
        self.assertEqual(len(a), 3)
        cells = {(f, r) for f in ("claude", "codex") for r in "ABC"}
        for block in a:
            self.assertEqual(len(block), 6)
            self.assertEqual(set(block), cells)

    def test_different_seeds_and_blocks_vary(self):
        self.assertNotEqual(bundle.cell_order("seed-1"), bundle.cell_order("seed-2"))
        orders = {tuple(bundle.cell_order(f"x{i}")[0]) for i in range(20)}
        self.assertGreater(len(orders), 10)
        self.assertTrue(any(b[0] != b[1] for b in (bundle.cell_order(f"y{i}") for i in range(10))))

    def test_golden_vector(self):
        # Pinned: a change to the stream or the shuffle changes every committed order, so it must be deliberate.
        got = [[f"{f}:{a}" for f, a in blk] for blk in bundle.cell_order("golden-order-seed")]
        self.assertEqual(got, [
            ["codex:C", "claude:B", "codex:B", "claude:A", "codex:A", "claude:C"],
            ["claude:A", "claude:B", "codex:B", "claude:C", "codex:C", "codex:A"],
            ["claude:C", "claude:B", "codex:A", "codex:C", "codex:B", "claude:A"]])
        self.assertEqual(bundle.Stream("golden-order-seed", "x").below(10**9), 478019646)

    def test_stream_is_deterministic_and_unbiased_enough(self):
        self.assertEqual(bundle.Stream("pin", "t").below(1000), bundle.Stream("pin", "t").below(1000))
        s = bundle.Stream("pin", "t")
        draws = [s.below(6) for _ in range(6000)]
        self.assertEqual(set(draws), set(range(6)))
        self.assertTrue(all(800 < draws.count(i) < 1200 for i in range(6)))

    def test_cli_order_and_hash(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(bundle.main(["order", "--seed", "pin"]), 0)
        self.assertEqual(len(json.loads(buf.getvalue())["blocks"]), 3)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.txt"
            f.write_text("hello")
            buf = io.StringIO()
            with redirect_stdout(buf):
                bundle.main(["hash", str(f)])
            self.assertEqual(buf.getvalue(), bundle.sha256_bytes(b"hello") + "  p.txt\n")


class Source(unittest.TestCase):
    def test_stdlib_only_no_network_no_subprocess(self):
        text = (REPO / "evaluation" / "harness" / "bundle.py").read_text()
        for bad in ("import socket", "import urllib", "import subprocess", "import http", "requests"):
            self.assertNotIn(bad, text)


@unittest.skipUnless(os.environ.get("ARE_BUNDLE_CARGO") == "1", "opt-in: set ARE_BUNDLE_CARGO=1 (NOT_RUN by default)")
class CargoCheck(unittest.TestCase):
    """Check that the visible workspace builds and its own tests pass offline.

    A whole-workspace cargo step is heavy under the host's resource admission, so it runs only through
    the host's wrapper: set ARE_BUNDLE_CARGO_RUNNER to the wrapper command prefix (its arguments, ending
    in `--`). Without it the test is skipped rather than building outside admission.
    """

    def test_visible_workspace_checks_and_tests_offline(self):
        runner = shlex.split(os.environ.get("ARE_BUNDLE_CARGO_RUNNER", ""))
        if not runner:
            self.skipTest("ARE_BUNDLE_CARGO_RUNNER not set; refusing to run cargo outside resource admission")
        out, _, _, t = make("cargo-seed")
        self.addCleanup(t.cleanup)
        for cmd in (["cargo", "check", "--offline", "--locked", "--workspace"],
                    ["cargo", "test", "--offline", "--locked", "--workspace"]):
            r = subprocess.run(runner + cmd, cwd=out / "workspace", capture_output=True, text=True, timeout=1800)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
