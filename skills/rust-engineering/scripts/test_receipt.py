#!/usr/bin/env python3
"""Turn a test runner's exit status and captured output into a verification receipt.

Optional, local, read-only, standard library only; no network, no subprocess. It
does not run anything: you give it the exit status you observed and the file that
holds the runner's output, and it writes one JSON object that conforms to
`schemas/verification-receipt.v1.json` (`are.verification-receipt/v1`).

Usage:
  test_receipt.py --exit N --output LOG [--runner libtest|nextest]
                  [--claim TEXT] [--raw-output-ref REF] [--out FILE]

  --exit N           exit status of the test command, -255..255 (required)
  --output LOG       file holding the unmodified output of that command (required)
  --runner R         `libtest` (cargo test, default) or `nextest` (cargo nextest run)
  --claim TEXT       the claim the receipt is about (default: a generic sentence)
  --raw-output-ref   where the unmodified output is kept (default: the --output
                     value as given; a PASS receipt must name its raw output)
  --out FILE         write the receipt here instead of stdout; refuses to overwrite

States produced (a subset of the schema's vocabulary):
  PASS             exit 0, at least one test ran, none failed, and every line of the
                   output is accounted for (see below)
  EMPTY_SELECTION  the runner ran no test (libtest: exit 0 and zero tests ran;
                   nextest: exit 4, documented as no tests to run, or exit 0 with
                   zero tests run)
  FAIL             non-zero exit and the output reports at least one failed test
                   (libtest: any exit != 0; nextest: exit 100)
  ERROR            anything else; `reason` says which condition could not be
                   established. The tool never guesses and never reports PASS for
                   output it does not recognize.

libtest rules: every line starting with `test result:` must match the exact shape
`test result: ok|FAILED. N passed; M failed; K ignored; J measured; F filtered out[; finished in Xs]`;
passed, failed and ignored are summed over all lines (ran = passed + failed;
ignored tests are excluded from ran and quoted in the evidence). Each
`running N tests` line must be followed by exactly one result line whose counts add
up to N; with more than one such block every block must be preceded by a distinct
`Running ...` or `Doc-tests ...` header, so a doubled, spliced or cut log is
rejected instead of summed. The log must end with a newline (a last line cut
mid-line is a truncation) and is limited to 8 MiB.

nextest rules: exactly one `Summary [ T] N tests run: P passed[ (S slow)][, F failed][, K skipped]`
line with N = P + F; exit 0 with zero tests run is EMPTY_SELECTION; any exit other
than 0, 4 and 100 is ERROR (for example 101, the build failed).

Receipt fields: `invocation.tool` is the runner name, not a command line; it records empty `args` (this
tool is not told the command line) and the exit status you gave. `evidence` holds
`observed` items only: the parsed summary lines quoted verbatim (at most 40, then a
count of the rest), the exit status as supplied, and the byte length and SHA-256 of
the log. No other text of the log is echoed: the log is untrusted data, and
instruction-like text inside it is never interpreted. `unverified_scope` is empty
only for PASS; any other state lists that the claim is not established.

Exit codes of this tool: 0 a receipt was written (state FAIL, ERROR and
EMPTY_SELECTION are successful tool runs; read the `state`), 2 usage or environment
error (bad arguments, unreadable log, existing --out file, write failure) with no
receipt. 1 is not used: a failing test is not a failing tool.

What it does NOT prove: the log is produced partly by the code under test. A test
(or a build script) that prints a complete, well-formed result line and exits 0 can
forge a PASS, so PASS is evidence about the output, not proof that the tests ran.
Capture with `2>&1`: cargo prints the `Running` and `Doc-tests` headers to stderr,
and without them a log of several blocks is rejected. It also does not prove that a log cut cleanly between two complete result blocks
is complete (the lost blocks are invisible), that the command ran against the revision you claim, that
the exit status you passed is the real one, or that the tests are meaningful. Name
the revision in the claim. Only the repository's own CI or commands are the final
gate; a receipt from here is a local record, never reported as that result.

Not a stable interface: the human-readable libtest and nextest output is not a
guaranteed format (the rustc book shows the `test result:` line only as an example
and promises nothing about its wording), which is why anything unrecognized fails
closed to ERROR. The test fixtures are modeled on the output of a Rust 1.9x stable
toolchain with `--color never` (colored output is rejected on purpose) and on
nextest 0.9.x; they were written by hand to that shape, not captured, and are pinned
to that stated shape only.

Sources (retrieved 2026-12-03, paraphrased, none copied):
  https://doc.rust-lang.org/rustc/tests/index.html  libtest output formats; the
      `test result:` line appears as an example, with no stability promise.
  https://docs.rs/nextest-metadata/latest/nextest_metadata/enum.NextestExitCode.html
      documented nextest exit codes: 0 OK, 4 NO_TESTS_RUN, 100 TEST_RUN_FAILED,
      101 BUILD_FAILED.
  https://nexte.st/docs/running/  `--no-tests` and exit code 4; example Summary line.
  (https://nexte.st/docs/documentation/exit-codes/ answered 404 on retrieval.)

By hand, without this tool: read the runner's final summary lines yourself, sum
passed and failed over every `test result:` line, write the receipt as JSON per the
schema, and use ERROR when you cannot read the counts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

MAX_LOG_BYTES = 8 * 1024 * 1024
MAX_SUMMARY_EVIDENCE = 40
FORMAT = "are.verification-receipt/v1"
DEFAULT_CLAIM = "The recorded test invocation passes"

LIBTEST_RESULT = re.compile(
    r"^test result: (ok|FAILED)\. ([0-9]+) passed; ([0-9]+) failed; ([0-9]+) ignored; ([0-9]+) measured; "
    r"([0-9]+) filtered out(?:; finished in [0-9]+(?:\.[0-9]+)?s)?$",
    re.ASCII,
)
LIBTEST_RUNNING = re.compile(r"^running ([0-9]+) tests?$", re.ASCII)
LIBTEST_HEADER = re.compile(r"^ *(?:Running|Doc-tests) (\S.*)$")
LIBTEST_TEST_FAILED = re.compile(r"^test .+ \.\.\. FAILED$")
NEXTEST_SUMMARY = re.compile(
    r"^ *Summary \[ *[0-9]+(?:\.[0-9]+)?s\] ([0-9]+) tests? run: ([0-9]+) passed(?: \(([0-9]+) slow\))?"
    r"(?:, ([0-9]+) failed)?(?:, ([0-9]+) skipped)?$",
    re.ASCII,
)
NEXTEST_NO_TESTS = 4
NEXTEST_FAILED = 100


class Unrecognized(Exception):
    """The output cannot be positively understood; the receipt state is ERROR."""


def parse_libtest(lines: list[str]) -> dict:
    results: list[tuple[int, str, int, int, int]] = []  # line no, text, passed, failed, ignored
    pending: tuple[int, int] | None = None  # (declared count, line no)
    header: str | None = None
    headers: list[str | None] = []
    failed_status = False
    saw_failed_test_line = False
    for no, line in enumerate(lines, 1):
        m = LIBTEST_HEADER.match(line)
        if m:
            header = m.group(1)
            continue
        m = LIBTEST_RUNNING.match(line)
        if m:
            if pending is not None:
                raise Unrecognized(f"'running' at line {no} before the result of line {pending[1]}")
            pending = (int(m.group(1)), no)
            headers.append(header)
            header = None
            continue
        if LIBTEST_TEST_FAILED.match(line):
            saw_failed_test_line = True
        if not line.startswith("test result:"):
            continue
        m = LIBTEST_RESULT.match(line)
        if not m:
            raise Unrecognized(f"unrecognized 'test result:' line shape at line {no}")
        if pending is None:
            raise Unrecognized(f"'test result:' at line {no} without a preceding 'running' line")
        status, p, f, i, meas = m.group(1), *(int(m.group(k)) for k in range(2, 6))
        if pending[0] != p + f + i + meas:
            raise Unrecognized(f"counts at line {no} do not add up to the {pending[0]} tests declared")
        if (status == "ok") != (f == 0):
            raise Unrecognized(f"status and failed count contradict each other at line {no}")
        failed_status = failed_status or status == "FAILED"
        results.append((no, line, p, f, i))
        pending = None
    if pending is not None:
        raise Unrecognized(f"'running' at line {pending[1]} has no result line (truncated or crashed run)")
    if not results:
        raise Unrecognized("no 'test result:' line found")
    if len(results) > 1:
        if any(h is None for h in headers):
            raise Unrecognized("several result blocks, at least one without a Running/Doc-tests header")
        if len(set(headers)) != len(headers):
            raise Unrecognized("duplicate Running/Doc-tests headers: the log looks repeated or spliced")
    return {
        "lines": [(n, t) for n, t, *_ in results],
        "passed": sum(r[2] for r in results),
        "failed": sum(r[3] for r in results),
        "ignored": sum(r[4] for r in results),
        "failed_status": failed_status,
        "failed_test_line": saw_failed_test_line,
    }


def parse_nextest(lines: list[str]) -> dict:
    found = []
    for no, line in enumerate(lines, 1):
        if not re.match(r"^ *Summary \[", line):
            continue
        m = NEXTEST_SUMMARY.match(line)
        if not m:
            raise Unrecognized(f"unrecognized Summary line shape at line {no}")
        run, passed = int(m.group(1)), int(m.group(2))
        failed = int(m.group(4) or 0)
        if run != passed + failed:
            raise Unrecognized(f"tests-run count at line {no} is not passed + failed")
        found.append((no, line, passed, failed))
    if len(found) > 1:
        raise Unrecognized("more than one Summary line: the log looks repeated or spliced")
    if not found:
        return {"lines": [], "passed": None, "failed": None, "ignored": 0}
    no, line, passed, failed = found[0]
    return {"lines": [(no, line)], "passed": passed, "failed": failed, "ignored": 0}


def decide_libtest(exit_code: int, parsed: dict) -> tuple[str, str | None]:
    passed, failed, ignored = parsed["passed"], parsed["failed"], parsed["ignored"]
    if exit_code == 0:
        if failed > 0 or parsed["failed_status"] or parsed["failed_test_line"]:
            raise Unrecognized("exit status 0 contradicts a reported failure")
        if passed >= 1:
            return "PASS", None
        return "EMPTY_SELECTION", f"no test ran ({ignored} ignored); exit 0 with zero tests run is not a pass"
    if failed >= 1 and parsed["failed_status"]:
        return "FAIL", f"{failed} test(s) failed and the runner exited {exit_code}"
    raise Unrecognized(f"exit status {exit_code} is non-zero but the output reports no failed test")


def decide_nextest(exit_code: int, parsed: dict) -> tuple[str, str | None]:
    passed, failed = parsed["passed"], parsed["failed"]
    if exit_code == NEXTEST_NO_TESTS:
        if passed:
            raise Unrecognized("exit 4 (no tests to run) contradicts a Summary line with tests run")
        return "EMPTY_SELECTION", "nextest exited 4, its documented code for no tests to run"
    if exit_code == 0:
        if passed is None:
            raise Unrecognized("exit 0 but no Summary line found")
        if failed > 0:
            raise Unrecognized("exit status 0 contradicts a reported failure")
        if passed >= 1:
            return "PASS", None
        return "EMPTY_SELECTION", "nextest exited 0 with zero tests run"
    if exit_code == NEXTEST_FAILED:
        if passed is not None and failed >= 1:
            return "FAIL", f"{failed} test(s) failed and nextest exited 100"
        raise Unrecognized("exit 100 (test run failed) but no Summary line reports a failure")
    raise Unrecognized(f"exit status {exit_code} is not one of nextest's documented test-result codes (0, 4, 100)")


def build_receipt(runner: str, exit_code: int, data: bytes, claim: str, raw_ref: str) -> dict:
    if len(data) > MAX_LOG_BYTES:
        log_fact = f"log is larger than {MAX_LOG_BYTES} bytes; not read, hash not computed"
    else:
        log_fact = f"log is {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}"
    base_evidence = [
        {"kind": "observed", "text": f"runner exit status {exit_code}, as supplied by the caller"},
        {"kind": "observed", "text": log_fact},
        {"kind": "observed", "text": f"invocation.tool is the runner name '{runner}', not a command line; args are empty because none was supplied"},
    ]
    receipt: dict = {
        "schema": FORMAT,
        "claim": claim,
        "invocation": {"tool": runner, "args": [], "exit": exit_code},
        "raw_output_ref": raw_ref,
    }

    def error(reason: str) -> dict:
        receipt.update(
            state="ERROR", reason=reason[:500], evidence=base_evidence,
            unverified_scope=["the claim as stated: the output could not be read as a result"],
        )
        return receipt

    if len(data) > MAX_LOG_BYTES:
        return error(f"log larger than {MAX_LOG_BYTES} bytes; not read")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return error("log is not valid UTF-8")
    if not text.endswith("\n"):
        return error("log does not end with a newline: empty or cut mid-line")
    lines = text.split("\n")[:-1]
    try:
        if runner == "libtest":
            parsed = parse_libtest(lines)
            state, reason = decide_libtest(exit_code, parsed)
        else:
            parsed = parse_nextest(lines)
            state, reason = decide_nextest(exit_code, parsed)
    except Unrecognized as exc:
        return error(str(exc))
    shown = parsed["lines"][:MAX_SUMMARY_EVIDENCE]
    evidence = [{"kind": "observed", "text": f"log line {n}: {t[:300]}"} for n, t in shown]
    if len(parsed["lines"]) > len(shown):
        evidence.append({"kind": "observed", "text": f"{len(parsed['lines']) - len(shown)} further summary lines not quoted"})
    if parsed["ignored"]:
        evidence.append({"kind": "observed", "text": f"{parsed['ignored']} ignored tests, excluded from the ran count"})
    evidence += base_evidence
    receipt.update(state=state, evidence=evidence)
    if parsed["passed"] is not None:
        receipt["counts"] = {
            "ran": parsed["passed"] + parsed["failed"],
            "passed": parsed["passed"],
            "failed": parsed["failed"],
        }
        if parsed["ignored"]:
            receipt["counts"]["ignored"] = parsed["ignored"]
    elif state == "EMPTY_SELECTION":
        receipt["counts"] = {"ran": 0, "passed": 0, "failed": 0}
    if reason:
        receipt["reason"] = reason[:500]
    receipt["unverified_scope"] = [] if state == "PASS" else ["the claim as stated: no passing run was established"]
    return receipt


def exit_status(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("not an integer") from None
    if not -255 <= n <= 255:
        raise argparse.ArgumentTypeError("must be within -255..255")
    return n


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="test_receipt.py", description="Write a verification receipt from a test exit status and output.")
    ap.add_argument("--exit", dest="exit_code", type=exit_status, required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--runner", choices=("libtest", "nextest"), default="libtest")
    ap.add_argument("--claim", default=DEFAULT_CLAIM)
    ap.add_argument("--raw-output-ref")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    raw_ref = args.raw_output_ref if args.raw_output_ref is not None else args.output
    if not args.claim.strip() or len(args.claim) > 500:
        ap.error("--claim must be 1..500 characters and not blank")
    if not raw_ref.strip() or len(raw_ref) > 500:
        ap.error("--raw-output-ref (default: --output) must be 1..500 characters and not blank")
    try:
        with open(args.output, "rb") as fh:
            data = fh.read(MAX_LOG_BYTES + 1)
    except OSError as exc:
        print(f"test_receipt: cannot read --output: {exc.strerror}", file=sys.stderr)
        return 2
    receipt = build_receipt(args.runner, args.exit_code, data, args.claim, raw_ref)
    body = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    if args.out is None:
        sys.stdout.write(body)
        return 0
    return write_new(args.out, body)


def write_new(path: str, body: str) -> int:
    """Write `body` to a file that must not exist yet; leave no partial file behind.

    The text goes to a temporary sibling first and is hard-linked into place, which
    fails if `path` exists, so a failed or interrupted write never leaves a truncated
    receipt under the final name and an existing file is never replaced.
    """
    tmp = f"{path}.tmp-{os.getpid()}"
    try:
        with open(tmp, "x", encoding="utf-8") as fh:
            fh.write(body)
        os.link(tmp, path)
    except OSError as exc:
        print(f"test_receipt: cannot write --out: {exc.strerror}", file=sys.stderr)
        return 2
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
