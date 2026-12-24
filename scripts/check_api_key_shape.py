#!/usr/bin/env python3
"""Offline shape check of an API key file, run BEFORE a one-shot real-run marker is spent.

It answers one question: could this file hold an Anthropic API key? It reports booleans and a length
class only. The content, any fragment of it and its exact length are never printed, logged or put in
an error. It makes no network call and no model call, so it cannot say whether a well-formed key is
valid, revoked or for another workspace: PASS means "plausible shape", never "the API accepts it".
A real validity check needs an authenticated call that only the key's owner may authorize.

Usage: check_api_key_shape.py <key-file>
Exit:  0 shape plausible, 1 shape not plausible or file unusable, 2 usage error.
"""
from __future__ import annotations

import os
import re
import stat
import sys

MAX_BYTES = 4096
SHAPE = re.compile(r"sk-ant-[A-Za-z0-9_-]{32,}\Z")


def inspect(path: str) -> dict[str, bool | str]:
    out: dict[str, bool | str] = {"file_ok": False, "ascii_single_token": False, "anthropic_prefix": False, "body_length_plausible": False}
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return out
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.getuid() or st.st_nlink != 1 or not 0 < st.st_size <= MAX_BYTES:
            return out
        data = os.read(fd, MAX_BYTES + 1)
    finally:
        os.close(fd)
    out["file_ok"] = len(data) <= MAX_BYTES
    try:
        key = data.decode("ascii").strip()
    except UnicodeDecodeError:
        return out
    out["ascii_single_token"] = bool(key) and re.fullmatch(r"[\x21-\x7e]+", key) is not None
    out["anthropic_prefix"] = key.startswith("sk-ant-")
    out["body_length_plausible"] = SHAPE.match(key) is not None
    del key, data
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_api_key_shape.py <key-file>", file=sys.stderr)
        return 2
    result = inspect(argv[1])
    ok = all(result.values())
    for name, value in result.items():
        print(f"{name}: {'yes' if value else 'no'}")
    print("shape: " + ("PASS (plausible shape only; validity NOT_VERIFIED)" if ok else "FAIL (cannot be an Anthropic API key; do not spend a one-shot marker on it)"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
