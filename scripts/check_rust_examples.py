#!/usr/bin/env python3
"""Compile every ```rust fence in the skill and docs, so a printed example cannot rot.

Each fence is compiled alone as a library crate with `rustc --edition 2021 -D warnings
--emit=metadata`. A fence tagged `rust,ignore` or `rust,no_run` is reported NOT_RUN, never PASS.
Without rustc on PATH every fence is NOT_RUN and the exit code is 3: a missing tool is not a pass.
It reads and compiles text only; nothing is executed and no network is used.

Usage: check_rust_examples.py [--rustc PATH] [ROOT ...]   (default roots: skills docs)
Exit:  0 every fence compiled, 1 a fence failed, 2 usage error, 3 rustc not available.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FENCE = re.compile(r"^```(?P<info>[^\n`]*)\n(?P<body>.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
SKIP_TAGS = {"ignore", "no_run", "compile_fail", "should_panic"}


def fences(text: str):
    for m in FENCE.finditer(text):
        tags = [t for t in re.split(r"[,\s]+", m["info"].strip()) if t]
        if tags and tags[0] == "rust":
            yield text.count("\n", 0, m.start()) + 1, set(tags[1:]), m["body"]


def check(root: Path, rustc: str | None) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for path in sorted(root.rglob("*.md")):
        for line, tags, body in fences(path.read_text(encoding="utf-8")):
            where = f"{root.name}/{path.relative_to(root)}:{line}"
            if tags & SKIP_TAGS:
                rows.append((where, "NOT_RUN", "tagged " + ",".join(sorted(tags & SKIP_TAGS))))
            elif rustc is None:
                rows.append((where, "NOT_RUN", "rustc not available"))
            else:
                with tempfile.TemporaryDirectory() as tmp:
                    src = Path(tmp) / "example.rs"
                    src.write_text(body, encoding="utf-8")
                    done = subprocess.run(
                        [rustc, "--edition", "2021", "--crate-type", "lib", "--crate-name", "example", "-D", "warnings",
                         "--emit=metadata", "--out-dir", tmp, str(src)],
                        capture_output=True, text=True, timeout=120, check=False)
                    detail = (done.stderr.strip().splitlines() or ["compiled"])[0] if done.returncode else "compiled"
                    rows.append((where, "PASS" if done.returncode == 0 else "FAIL", detail.replace(tmp, "<tmp>")))
    return rows


def main(argv: list[str]) -> int:
    args = argv[1:]
    rustc: str | None = shutil.which("rustc")
    if args[:1] == ["--rustc"]:
        if len(args) < 2:
            print("usage: check_rust_examples.py [--rustc PATH] [ROOT ...]", file=sys.stderr)
            return 2
        rustc, args = args[1], args[2:]
    repo = Path(__file__).resolve().parent.parent
    roots = [repo / r for r in (args or ["skills", "docs"])]
    if not all(r.is_dir() for r in roots):
        print("usage: check_rust_examples.py [--rustc PATH] [ROOT ...]", file=sys.stderr)
        return 2
    rows = [row for root in roots for row in check(root, rustc)]
    for where, status, detail in rows:
        print(f"{status:8} {where}  {detail}")
    counts = {s: sum(1 for r in rows if r[1] == s) for s in ("PASS", "FAIL", "NOT_RUN")}
    print("summary: " + " ".join(f"{k}={v}" for k, v in counts.items()))
    if counts["FAIL"]:
        return 1
    if rustc is None and rows:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
