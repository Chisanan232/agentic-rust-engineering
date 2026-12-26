"""cargo_shim.py runs a stand-in for cargo and appends its CPU to a cargo-shim log.

The `cargo` here is a small Python script (class `synthetic`): the tests show the log format, the CPU
delta, the exit status passthrough and the refusals, not anything about the real cargo.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "evaluation" / "harness"))
import collectors  # noqa: E402

SHIM = REPO / "evaluation" / "harness" / "cargo_shim.py"
BURN = "import time\nt=time.process_time()\nwhile time.process_time()-t<0.15: pass\n"


class Shim(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.log = self.root / "shim.log"

    def fake_cargo(self, body: str) -> Path:
        path = self.root / "fakecargo"
        path.write_text(f"#!{sys.executable}\nimport sys\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def run_shim(self, real: Path | str, *args: str, depth: str | None = None, log: object = ...) -> subprocess.CompletedProcess:
        env = {"PATH": os.environ.get("PATH", ""), "ARE_CARGO_REAL": str(real)}
        env["ARE_CARGO_SHIM_LOG"] = str(self.log) if log is ... else str(log)
        if depth is not None:
            env["ARE_CARGO_SHIM_DEPTH"] = depth
        return subprocess.run([sys.executable, "-B", "-I", str(SHIM), *args], capture_output=True, text=True, env=env, timeout=60)

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_cpu_is_logged_in_the_format_the_reader_summarises(self) -> None:
        proc = self.run_shim(self.fake_cargo(BURN), "build")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        header, rec = self.records()
        self.assertEqual(header, {"collector": "cargo-shim", "version": 1})
        self.assertEqual(rec["depth"], 0)
        self.assertGreaterEqual(rec["user_seconds"] + rec["system_seconds"], 0.1)
        summary = collectors.shim_summary(self.log.read_text())
        self.assertGreaterEqual(summary["build_cpu_seconds"], 0.1)
        self.assertEqual(summary["invocations"], 1)
        self.assertEqual(summary["lock_events"], collectors.NOT_MEASURED)  # the shim measures no lock wait

    def test_cpu_of_a_waited_descendant_is_counted(self) -> None:
        child = f"import subprocess,sys\nsubprocess.run([sys.executable,'-c',{BURN!r}])"
        proc = self.run_shim(self.fake_cargo(child))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertGreaterEqual(collectors.shim_summary(self.log.read_text())["build_cpu_seconds"], 0.1)

    def test_arguments_and_exit_status_pass_through(self) -> None:
        proc = self.run_shim(self.fake_cargo("sys.stdout.write(' '.join(sys.argv[1:]))\nsys.exit(7)"), "test", "-p", "a b")
        self.assertEqual((proc.returncode, proc.stdout), (7, "test -p a b"))
        self.assertEqual(self.records()[1]["depth"], 0)

    def test_death_by_signal_is_128_plus_the_signal(self) -> None:
        proc = self.run_shim(self.fake_cargo("import os,signal\nos.kill(os.getpid(), signal.SIGTERM)"))
        self.assertEqual(proc.returncode, 128 + 15)

    def test_nested_run_is_logged_with_its_depth_and_ignored_for_cpu(self) -> None:
        # The outer cargo starts the shim again, as a cargo started by cargo would.
        inner = ("import subprocess,sys,os\nif os.environ.get('ARE_CARGO_SHIM_DEPTH') == '1':\n"
                 f"    subprocess.run([sys.executable,'-B','-I',{str(SHIM)!r},'x'])")
        outer = self.run_shim(self.fake_cargo(inner))
        self.assertEqual(outer.returncode, 0, outer.stderr)
        records = self.records()[1:]
        self.assertEqual(sorted(r["depth"] for r in records), [0, 1])
        self.assertEqual(collectors.shim_summary(self.log.read_text())["invocations"], 1)

    def test_parallel_runs_wait_for_the_lock_and_write_one_header(self) -> None:
        import fcntl
        import time
        marks = self.root / "marks"
        marks.mkdir()
        cargo = self.fake_cargo(f"import os\nopen(os.path.join({str(marks)!r}, str(os.getpid())), 'w')")
        self.log.write_text("")
        holder = os.open(self.log, os.O_WRONLY)
        fcntl.flock(holder, fcntl.LOCK_EX)
        try:
            procs = [subprocess.Popen([sys.executable, "-B", "-I", str(SHIM)], env={"ARE_CARGO_REAL": str(cargo), "ARE_CARGO_SHIM_LOG": str(self.log)}) for _ in range(6)]
            for _ in range(300):  # every stand-in cargo has run, so every shim is at or past the lock
                if len(list(marks.iterdir())) == 6:
                    break
                time.sleep(0.1)
            self.assertEqual(len(list(marks.iterdir())), 6)
            time.sleep(0.5)
            self.assertEqual(self.log.stat().st_size, 0, "a shim wrote while the lock was held")
        finally:
            os.close(holder)  # releases the lock
        self.assertEqual([p.wait(timeout=60) for p in procs], [0] * 6)
        lines = self.records()
        self.assertEqual(sum(1 for r in lines if "collector" in r), 1)
        self.assertEqual(len(lines), 7)

    def test_a_signal_sent_to_the_shim_reaches_cargo_and_the_run_is_still_recorded(self) -> None:
        import signal
        import time
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                self.log.unlink(missing_ok=True)
                ready = self.root / f"ready-{number.name}"
                handler = f"signal.signal(signal.{number.name}, lambda *a: sys.exit(5))"
                cargo = self.fake_cargo(f"import signal,time\n{handler}\nopen({str(ready)!r}, 'w')\ntime.sleep(30)")
                env = {"ARE_CARGO_REAL": str(cargo), "ARE_CARGO_SHIM_LOG": str(self.log)}
                proc = subprocess.Popen([sys.executable, "-B", "-I", str(SHIM)], env=env)
                for _ in range(100):
                    if ready.exists():
                        break
                    time.sleep(0.1)
                self.assertTrue(ready.exists())
                proc.send_signal(number)
                self.assertEqual(proc.wait(timeout=30), 5)
                self.assertEqual(len(self.records()), 2)

    def test_a_fifo_log_is_refused_without_hanging(self) -> None:
        os.mkfifo(self.log)
        proc = self.run_shim(self.fake_cargo("pass"))
        self.assertEqual(proc.returncode, 0)
        self.assertIn("could not write the log", proc.stderr)

    def test_refusals_run_nothing_and_exit_2(self) -> None:
        marker = self.root / "ran"
        cargo = self.fake_cargo(f"open({str(marker)!r}, 'w')")
        cases = [
            self.run_shim(cargo, log="relative.log"),
            self.run_shim("cargo"),
            self.run_shim(self.root),
            self.run_shim(SHIM),
            self.run_shim(cargo, depth="x"),
            self.run_shim(cargo, depth="101"),
            self.run_shim(cargo, depth="²"),
        ]
        self.assertEqual([c.returncode for c in cases], [2] * 7, [c.stderr for c in cases])
        self.assertFalse(marker.exists())
        self.assertFalse(self.log.exists())

    def test_a_symlinked_log_is_not_followed(self) -> None:
        target = self.root / "victim"
        target.write_text("keep")
        os.symlink(target, self.log)
        proc = self.run_shim(self.fake_cargo("pass"))
        self.assertEqual(proc.returncode, 0)  # cargo's own status still comes back
        self.assertIn("could not write the log", proc.stderr)
        self.assertEqual(target.read_text(), "keep")

    def test_the_log_is_created_private(self) -> None:
        self.run_shim(self.fake_cargo("pass"))
        self.assertEqual(stat.S_IMODE(self.log.stat().st_mode) & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
