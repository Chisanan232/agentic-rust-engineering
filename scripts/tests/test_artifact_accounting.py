"""artifact_accounting.py reads sizes and counts of directories and changes nothing.

Every case builds its own small directory tree in a temporary directory (class `synthetic`),
so no build output, cache or other agent's data is read.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent.parent / "skills" / "rust-engineering" / "scripts" / "artifact_accounting.py"


def run(*argv: str) -> tuple[int, dict | None, str]:
    p = subprocess.run([sys.executable, "-B", "-I", str(SCRIPT), *argv], capture_output=True, text=True, timeout=60)
    return p.returncode, (json.loads(p.stdout) if p.stdout else None), p.stderr


def snapshot(root: Path) -> dict[str, tuple]:
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames + filenames:
            p = os.path.join(dirpath, n)
            st = os.lstat(p)
            out[p] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return out


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.t = self.root / "target"
        (self.t / "debug" / "deps").mkdir(parents=True)
        (self.t / "release").mkdir()
        (self.t / "debug" / "deps" / "a.rlib").write_bytes(b"x" * 1000)
        (self.t / "debug" / "b.bin").write_bytes(b"y" * 300)
        (self.t / "release" / "c.bin").write_bytes(b"z" * 50)
        (self.t / "top.txt").write_bytes(b"w" * 7)

    def report(self, *extra: str, label: str = "t") -> dict:
        code, out, err = run("--dir", f"{label}={self.t}", *extra)
        self.assertEqual(code, 0, err)
        return out["directories"][0]


class Counts(Tree):
    def test_sizes_and_counts_of_a_known_tree(self) -> None:
        d = self.report()
        self.assertEqual((d["state"], d["apparent_bytes"], d["files"], d["directories"]), ("OBSERVED", 1357, 4, 3))
        self.assertEqual([x["name"] for x in d["largest_first_level"]], ["debug", "release", "top.txt"])
        self.assertEqual(d["largest_first_level"][0]["apparent_bytes"], 1300)
        self.assertTrue(d["completeness"]["unreadable"] == 0)

    def test_allocated_bytes_are_reported_or_marked_unsupported(self) -> None:
        d = self.report()
        if d["allocated_supported"]:
            self.assertGreaterEqual(d["allocated_bytes"], d["apparent_bytes"] - 0)
        else:
            self.assertIsNone(d["allocated_bytes"])

    def test_a_hard_link_is_counted_once(self) -> None:
        os.link(self.t / "debug" / "b.bin", self.t / "release" / "b-link.bin")
        d = self.report()
        self.assertEqual((d["apparent_bytes"], d["files"], d["hardlink_duplicates"]), (1357, 4, 1))

    def test_symlinks_are_counted_and_never_followed(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "big.bin").write_bytes(b"q" * 5000)
        os.symlink(outside, self.t / "to-outside")
        os.symlink(self.t, self.t / "debug" / "loop")
        d = self.report()
        self.assertEqual((d["apparent_bytes"], d["symlinks"]), (1357, 2))
        self.assertEqual(d["state"], "OBSERVED")

    def test_special_files_are_counted_not_sized(self) -> None:
        if not hasattr(os, "mkfifo"):
            self.skipTest("no fifo support on this platform")
        os.mkfifo(self.t / "pipe")
        d = self.report()
        self.assertEqual((d["other_files"], d["apparent_bytes"]), (1, 1357))


class Limits(Tree):
    def test_max_entries_gives_a_lower_bound_marked_not_verified(self) -> None:
        d = self.report("--max-entries", "3")
        self.assertEqual(d["state"], "NOT_VERIFIED")
        self.assertTrue(d["completeness"]["stopped_at_max_entries"])
        self.assertLess(d["apparent_bytes"], 1357)

    def test_an_unreadable_subdirectory_is_reported_not_hidden(self) -> None:
        if os.geteuid() == 0 or sys.platform.startswith("win"):
            self.skipTest("permission bits do not stop this user")
        locked = self.t / "locked"
        locked.mkdir()
        (locked / "f").write_bytes(b"k" * 40)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        d = self.report()
        self.assertEqual(d["state"], "NOT_VERIFIED")
        self.assertEqual(d["completeness"]["unreadable"], 1)
        self.assertEqual(d["apparent_bytes"], 1357)

    def test_usage_limits(self) -> None:
        for bad in (["--max-entries", "0"], ["--max-entries", "2000001"], ["--top", "21"], ["--top", "x"]):
            code, out, _ = run("--dir", f"t={self.t}", *bad)
            self.assertEqual((code, out), (2, None), bad)

    def test_top_zero_lists_nothing(self) -> None:
        self.assertEqual(self.report("--top", "0")["largest_first_level"], [])


class Unsupported(Tree):
    def test_missing_not_a_directory_and_symlinked_roots_are_errors_without_sizes(self) -> None:
        link = self.root / "link"
        os.symlink(self.t, link)
        code, out, _ = run("--dir", f"m={self.root / 'nope'}", "--dir", f"f={self.t / 'top.txt'}", "--dir", f"l={link}")
        self.assertEqual(code, 0)
        reasons = {d["label"]: (d["state"], d["reason"]) for d in out["directories"]}
        self.assertEqual(reasons, {"m": ("ERROR", "missing"), "f": ("ERROR", "not_a_directory"), "l": ("ERROR", "path_is_symlink")})
        self.assertTrue(all("apparent_bytes" not in d for d in out["directories"]))

    def test_a_trailing_separator_does_not_hide_a_symlinked_root(self) -> None:
        link = self.root / "link"
        os.symlink(self.t, link)
        for spelled in (f"{link}/", f"{link}//", f"{link}/.", f"{link}/./", f"{link}/./.", f"{link}/.//"):
            code, out, _ = run("--dir", f"l={spelled}")
            self.assertEqual((code, out["directories"][0]["state"], out["directories"][0]["reason"]), (0, "ERROR", "path_is_symlink"), spelled)

    def test_an_unreadable_root_is_an_error_without_sizes(self) -> None:
        if os.geteuid() == 0 or sys.platform.startswith("win"):
            self.skipTest("permission bits do not stop this user")
        locked = self.root / "lockedroot"
        locked.mkdir()
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        code, out, _ = run("--dir", f"r={locked}")
        d = out["directories"][0]
        self.assertEqual((code, d["state"], d["reason"], "apparent_bytes" in d), (0, "ERROR", "unreadable", False))

    def test_bad_arguments_exit_2_with_no_report(self) -> None:
        for argv in ([], ["--dir"], ["--dir", "nolabel"], ["--dir", "bad label=/x"], ["--dir", "t="], ["--dir", f"t={self.t}", "--dir", f"t={self.t}"],
                     ["--wat"], ["--dir", f"../x={self.t}"]):
            code, out, err = run(*argv)
            self.assertEqual((code, out), (2, None), argv)
            self.assertTrue(err.startswith("artifact_accounting:"), argv)

    def test_too_many_directories(self) -> None:
        argv = [a for i in range(33) for a in ("--dir", f"d{i}={self.t}")]
        self.assertEqual(run(*argv)[0], 2)


class OtherFilesystem(Tree):
    """A directory on another device is skipped and the result says so (simulated: no second mount is needed)."""

    def test_a_subdirectory_with_a_different_device_is_skipped_and_marks_the_result_not_verified(self) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("artifact_accounting_under_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        real_scandir = os.scandir

        class Entry:
            def __init__(self, inner):
                self._inner, self.name, self.path = inner, inner.name, inner.path

            def stat(self, follow_symlinks=True):
                st = self._inner.stat(follow_symlinks=follow_symlinks)
                if self.name == "release":
                    fields = list(st)
                    fields[2] = st.st_dev + 1
                    return os.stat_result(fields)
                return st

        class Scan:
            def __init__(self, path):
                self._it = real_scandir(path)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._it.close()

            def __iter__(self):
                return self

            def __next__(self):
                return Entry(next(self._it))

        mod.os = type("OsProxy", (), {})()
        for name in dir(os):
            if not name.startswith("__"):
                setattr(mod.os, name, getattr(os, name))
        mod.os.scandir = Scan
        result = mod.account("t", str(self.t), 1000, 5)
        self.assertEqual(result["state"], "NOT_VERIFIED")
        self.assertEqual(result["completeness"]["skipped_other_filesystem_directories"], 1)
        self.assertEqual(result["apparent_bytes"], 1307)


class Overlap(Tree):
    def test_nested_and_identical_directories_are_flagged_as_double_counting(self) -> None:
        code, out, _ = run("--dir", f"all={self.t}", "--dir", f"deb={self.t / 'debug'}", "--dir", f"rel={self.t / 'release'}",
                           "--dir", f"same={self.t}")
        self.assertEqual(code, 0)
        pairs = sorted(sorted(p) for p in out["overlaps"])
        self.assertEqual(pairs, sorted([["all", "deb"], ["all", "rel"], ["all", "same"], ["deb", "same"], ["rel", "same"]]))

    def test_sibling_directories_do_not_overlap(self) -> None:
        code, out, _ = run("--dir", f"deb={self.t / 'debug'}", "--dir", f"rel={self.t / 'release'}")
        self.assertEqual((code, out["overlaps"]), (0, []))


class SafetyAndOutput(Tree):
    def test_nothing_is_written_changed_or_removed(self) -> None:
        before = snapshot(self.root)
        self.report()
        self.assertEqual(snapshot(self.root), before)

    def test_no_absolute_path_and_no_raw_hostile_name_reaches_the_output(self) -> None:
        hostile = "evil\n\x1b[31mname"
        try:
            (self.t / hostile).write_bytes(b"h" * 9000)
        except OSError:
            self.skipTest("filesystem rejects this name")
        code, out, _ = run("--dir", f"t={self.t}")
        text = json.dumps(out)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("evil", text)
        self.assertEqual(out["directories"][0]["largest_first_level"][0]["name"], "<name withheld #0>")

    def test_the_source_has_no_call_that_deletes_moves_or_writes(self) -> None:
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        forbidden = {"remove", "unlink", "rmdir", "rename", "replace", "mkdir", "makedirs", "rmtree", "write", "write_text",
                     "write_bytes", "symlink", "link", "chmod", "truncate", "system", "popen", "Popen", "run"}
        called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree)
                  if isinstance(n, ast.Call)}
        self.assertEqual(called & forbidden, set())
        modes = [n.args[1].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "open"
                 and len(n.args) > 1 and isinstance(n.args[1], ast.Constant)]
        self.assertEqual(modes, [])

    def test_report_shape_and_limits_are_stated(self) -> None:
        code, out, _ = run("--dir", f"t={self.t}")
        self.assertEqual((out["format"], out["read_only"]), ("are.artifact-accounting/v1", True))
        self.assertEqual(out["limits"], {"max_entries": 200000, "top": 5})
        self.assertTrue(out["caveats"])
        self.assertNotIn("PASS", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
