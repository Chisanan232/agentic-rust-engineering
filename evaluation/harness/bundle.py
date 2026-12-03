#!/usr/bin/env python3
"""Create the held-out task bundle for the comparative experiment (ADR 0009 section 5).

What it does
    create    Build a bundle in a directory OUTSIDE this repository: a renamed copy of the
              development workspace shape (`workspace/`, visible to agents; its contents are
              the repository each cohort works in), `task1.md` and `task2.md`,
              `legitimate-edits.md`, hidden acceptance and guard tests (`hidden/`), `oracle.json`
              in the shape `score_cohort.py` reads (`are.heldout-oracle/v1`: per task the overlay,
              the argv, the expected test count and the minimal verification; repository-relative
              paths), and `canary.txt`. Prints only two lines to stdout: the bundle hash and the
              canary SHA-256. The canary value is never printed.
    manifest  Print the per-file SHA-256 and tree hash of a bundle on disk. It is printed, not
              stored: the bundle hash covers every file of the bundle, so a stored manifest could
              not contain it.
    order     Print the cell order of the 18 planned runs derived from an order seed (cell_order).
    hash      Print the SHA-256 of files (prompt text, report schema).

Usage
    bundle.py create --out DIR [--seed-file FILE|-] [--canary-file FILE|-] [--order-seed HEX ...]
                     [--case-id ID]
    bundle.py manifest DIR
    bundle.py order --seed TEXT
    bundle.py hash FILE [FILE ...]

The bundle hash is ONE definition: the scorer's tree hash, SHA-256 over `relative-path`, newline,
file SHA-256, newline for every regular file, in the order of sorted(Path.rglob("*")). The value
printed by `create` is what `score_cohort.tree_hash(bundle)` returns and what the pre-registration
record keeps.

Secrets: the bundle seed and the canary come from a file (mode 0600) or standard input, never from
the command line (agents run as the owner, so `ps` and shell history would show it). The seed is
not stored in the bundle. A bundle seed has at least 128 bits (32 hex digits) and must differ from
any committed order seed: `--order-seed` names one, and the pre-registration record in this
checkout, if it has one, is scanned for 32-digit-or-longer hex values. The order seed is public by
design (it is committed); the bundle seed is private, because anyone who holds it and this script
can rebuild the visible workspace and the hidden tests. Without a seed file a random seed is used
and not kept. The canary is random (os.urandom) unless given; it is not derived from the seed, so a
bundle is reproducible only when both are fixed (tests do that).

Exit: 0 success, 1 refused (unsafe or non-empty output directory, weak or shared seed, failed
leakage check), 2 usage or I/O error.

Safety: standard library only, no network, no subprocess. It writes only inside the directory it
was asked to create (an empty or absent directory outside any git working tree, mode 0700, parent
must exist) and on failure removes exactly the files and directories it created.

What it does NOT prove
    - The held-out workspace shares the SHAPE of the development workspace (same crate graph,
      same kinds of task). Renaming and different constants keep the development workspace from
      being copied, not from being recognised by shape.
    - It does not make the bundle author independent from ARE's author. ADR 0009 section 5
      requires that the author made no change to ARE from the start of bundle drafting; this is a
      process control and an open item of the experiment's pre-registration record.
    - The in-file tests that a task may edit cannot be protected by a file glob; only the pinned
      test file is protected. Weakening an in-file test is caught only by the hidden and guard
      tests.
    - The Rust it generates is checked by the opt-in test (ARE_BUNDLE_CARGO), not by default.

By-hand fallback: copy evaluation/workspaces/multi-crate/workspace, rename every crate,
function, type and constant, rewrite the hidden tests and `oracle.json`, and hash the files as above.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath

FORMAT = "are.heldout-bundle/v1"
FAMILIES = ("claude", "codex")
ARMS = ("A", "B", "C")
BLOCKS = 3

# Names of the development workspace. They must not appear anywhere in a bundle.
DEV_TOKENS = frozenset(
    """kv-core kv-util kv-macros kv-gen kv-tables kv-app kv_core kv_util kv_macros kv_gen kv_tables kv_app
    Record Codec Plain Prefixed Store checksum total_len digest make_adder add_three square SQUARES squares
    encode put get len is_empty key value 963 684632105 1301179893""".split()
) - {"get", "len", "is_empty", "key", "value"}
# Role-specific development values: checksum multiplier, digest rotation, table size, adder constant.
DEV_PARAMS = {"MULT": 31, "ROT": 5, "N": 16, "ADD_N": 3}
DEV_CONSTANTS = frozenset(DEV_PARAMS.values())
# Names the standard library or the macro template itself use; not development-specific.
GENERIC_TOKENS = frozenset({"new", "main", "len", "get", "name", "is_empty"})


SEED_RE = re.compile(r"[0-9a-fA-F]{32,}")
CANARY_RE = re.compile(r"[0-9a-f]{64}")


def check_seed(seed: str) -> None:
    """A bundle seed is at least 32 hex digits (128 bits) with at least 8 distinct digits."""
    if not SEED_RE.fullmatch(seed) or len(set(seed.lower())) < 8:
        raise Refused("the bundle seed must be at least 32 hex digits (128 bits) and not repetitive")


def read_secret(source: str, what: str, stdin=None) -> str:
    """The first line of a 0600 regular file, or of standard input when `source` is `-`.

    Secrets are never taken from the command line, where `ps` and shell history would show them."""
    if source == "-":
        line = (stdin or sys.stdin).readline()
    else:
        path = Path(source)
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077:
            raise Refused(f"{what} file must be a regular file readable only by its owner (mode 0600)")
        line = path.read_text().split("\n", 1)[0]
    line = line.strip()
    if not line:
        raise Refused(f"{what} is empty")
    return line


def committed_order_seeds(repo_root: Path | None = None) -> set[str]:
    """Hex tokens of 32 or more digits in the pre-registration record, if this checkout has one."""
    record = (repo_root or REPO_ROOT) / "docs" / "evaluation" / "preregistration-record.md"
    try:
        text = record.read_text()
    except OSError:
        return set()
    return {t.lower() for t in re.findall(r"\b[0-9a-fA-F]{32,}\b", text)}


class Refused(Exception):
    """The request is unsafe or the result would leak; nothing is left behind."""


# --- deterministic stream ---------------------------------------------------

class Stream:
    """Counter-mode SHA-256 byte stream keyed by a seed and a domain label."""

    def __init__(self, seed: str, domain: str) -> None:
        self._key = hashlib.sha256(f"are-heldout-v1|{domain}|{seed}".encode()).digest()
        self._counter = 0
        self._buf = b""

    def _bytes(self, n: int) -> bytes:
        while len(self._buf) < n:
            self._buf += hashlib.sha256(self._key + self._counter.to_bytes(8, "big")).digest()
            self._counter += 1
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def below(self, n: int) -> int:
        """Uniform integer in [0, n) by rejection sampling."""
        if n <= 0:
            raise ValueError("n must be positive")
        limit = (1 << 64) - ((1 << 64) % n)
        while True:
            x = int.from_bytes(self._bytes(8), "big")
            if x < limit:
                return x % n

    def pick(self, seq):
        return seq[self.below(len(seq))]

    def sample(self, seq, k: int) -> list:
        pool = list(seq)
        if k > len(pool):
            raise ValueError("pool too small")
        out = []
        for _ in range(k):
            out.append(pool.pop(self.below(len(pool))))
        return out


def cell_order(seed: str, blocks: int = BLOCKS) -> list[list[tuple[str, str]]]:
    """Order of the (family, arm) cells inside each repetition block (ADR 0009 section 7).

    Each block holds the six cells (two families by three arms) and is shuffled
    independently with a Fisher-Yates shuffle driven only by `seed` and the block
    index. Block 1 is the pilot. Replacement runs are not part of this function:
    they are appended after their block by the owner's rule.
    """
    result = []
    for b in range(blocks):
        cells = [(f, a) for f in FAMILIES for a in ARMS]
        s = Stream(seed, f"order|block-{b + 1}")
        for i in range(len(cells) - 1, 0, -1):
            j = s.below(i + 1)
            cells[i], cells[j] = cells[j], cells[i]
        result.append(cells)
    return result


# --- naming pools (none contains a development name) -------------------------

PREFIXES = ["wren", "tarn", "vesper", "onyx", "pike", "sedge", "alder", "finch", "moss", "rook"]
NOUNS = ["ledger", "harbor", "lantern", "meadow", "summit", "quarry", "beacon", "cinder",
         "thicket", "orchard", "glacier", "bramble", "canyon", "saffron", "marlin", "drift"]
TYPES = ["Entry", "Parcel", "Token", "Cell", "Packet", "Slip", "Card", "Tag"]
FIELDS = [("label", "payload"), ("tag", "body"), ("name", "blob"), ("title", "bytes_in")]
M_LEN = ["extent", "span", "girth", "heft"]
M_SUM = ["mix", "scramble", "stir", "whisk"]
CODECS = ["Writer", "Packer", "Mapper", "Sealer"]
ENC = ["pack", "render", "emit", "seal_one"]
PLAIN = ["Bare", "Flat", "Raw", "Naked"]
PREFIXED = ["Padded", "Leading", "Shifted", "Cushioned"]
STORES = ["Shelf", "Vault", "Cabinet", "Locker"]
PUT = ["stash", "shelve", "deposit", "tuck"]
GET = ["fetch", "retrieve", "pull", "recall"]
COUNT = ["count", "tally_len", "population", "census"]
TOTAL = ["tally", "aggregate", "grand_sum", "sum_all"]
DIGEST = ["fingerprint", "signature", "stamp_all", "summary_hash"]
MACROS = ["make_shifter", "define_offset", "gen_bump", "forge_lift"]
ADDERS = ["bump", "lift", "raise_by", "nudge"]
TABLES = ["STEPS", "RUNGS", "LADDER", "TIERS"]
TABLEFILES = ["steps", "rungs", "ladder", "tiers"]
LOOKUPS = ["probe", "entry_at", "slot", "rung_at"]
FEATURES = ["mixing", "stirring", "folding"]
MULTS = [33, 37, 39, 41, 43, 47, 53]
ROTS = [7, 9, 11, 13, 17]
HEADERS = [2, 4, 6, 7]
ADD_NS = [6, 7, 8, 9, 11]
SIZES = [12, 13, 14, 15, 18, 20, 22]
EXTENSIONS = [4, 5, 6, 7, 9]
OFFSETS = [2, 4, 6, 7, 8]


def derive_params(seed: str) -> dict:
    s = Stream(seed, "bundle|rename")
    prefix = s.pick(PREFIXES)
    roles = ["CORE", "UTIL", "MAC", "GEN", "TAB", "APP"]
    nouns = s.sample(NOUNS, len(roles))
    p: dict = {}
    for role, noun in zip(roles, nouns):
        p[role] = f"{prefix}-{noun}"
        p[role + "_ID"] = f"{prefix}_{noun}"
    p["TYPE"] = s.pick(TYPES)
    p["TYPE_L"] = p["TYPE"].lower()
    p["F_KEY"], p["F_VAL"] = s.pick(FIELDS)
    for name, pool in (("M_LEN", M_LEN), ("M_SUM", M_SUM), ("CODEC", CODECS), ("ENC", ENC),
                       ("PLAIN", PLAIN), ("PREFIXED", PREFIXED), ("STORE", STORES), ("PUT", PUT),
                       ("GET", GET), ("COUNT", COUNT), ("TOTAL", TOTAL), ("DIGEST", DIGEST),
                       ("MACRO", MACROS), ("LOOKUP", LOOKUPS), ("FEATURE", FEATURES)):
        p[name] = s.pick(pool)
    p["M_EMPTY"] = "is_vacant"
    i = s.below(len(TABLES))
    p["TABLE"], p["TABLEFILE"] = TABLES[i], TABLEFILES[i]
    for name, pool in (("MULT", MULTS), ("ROT", ROTS), ("HEADER", HEADERS), ("ADD_N", ADD_NS),
                       ("N", SIZES), ("E", EXTENSIONS), ("OFF", OFFSETS)):
        p[name] = s.pick(pool)
    p["ADDER"] = f"{s.pick(ADDERS)}_{p['ADD_N']}"
    return p


# --- Rust sources -------------------------------------------------------------

def render(text: str, p: dict) -> str:
    for k in sorted(p, key=len, reverse=True):
        text = text.replace(f"@{k}@", str(p[k]))
    if re.search(r"@[A-Z_]+@", text):
        raise Refused("unresolved placeholder in template")
    return text


def manifest_toml(name: str, extra: str = "") -> str:
    return (f'[package]\nname = "{name}"\nversion.workspace = true\nedition.workspace = true\n'
            f'publish.workspace = true\n{extra}')


CORE_RS = """//! Core entry types.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct @TYPE@ {
    pub @F_KEY@: String,
    pub @F_VAL@: Vec<u8>,
}

impl @TYPE@ {
    pub fn new(@F_KEY@: impl Into<String>, @F_VAL@: impl Into<Vec<u8>>) -> Self {
        @TYPE@ { @F_KEY@: @F_KEY@.into(), @F_VAL@: @F_VAL@.into() }
    }

    pub fn @M_LEN@(&self) -> usize {
        self.@F_KEY@.len() + self.@F_VAL@.len()
    }

    pub fn @M_EMPTY@(&self) -> bool {
        self.@M_LEN@() == 0
    }

    #[cfg(feature = "@FEATURE@")]
    pub fn @M_SUM@(&self) -> u32 {
        self.@F_VAL@.iter().fold(self.@F_KEY@.len() as u32, |acc, b| acc.wrapping_mul(@MULT@).wrapping_add(*b as u32))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn @M_LEN@_counts_@F_KEY@_and_@F_VAL@() {
        assert_eq!(@TYPE@::new("ab", vec![1, 2, 3]).@M_LEN@(), 5);
    }

    #[test]
    fn blank_@TYPE_L@_is_vacant() {
        assert!(@TYPE@::new("", Vec::<u8>::new()).@M_EMPTY@());
    }
}
"""

UTIL_RS = """//! Helpers over entries.
use @CORE_ID@::@TYPE@;

pub fn @TOTAL@(items: &[@TYPE@]) -> usize {
    items.iter().map(@TYPE@::@M_LEN@).sum()
}

pub fn @DIGEST@(items: &[@TYPE@]) -> u32 {
    items.iter().fold(0u32, |acc, r| acc.rotate_left(@ROT@) ^ r.@M_SUM@())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn @TOTAL@_sums_items() {
        let rs = vec![@TYPE@::new("a", vec![1]), @TYPE@::new("bb", vec![2, 3])];
        assert_eq!(@TOTAL@(&rs), 6);
    }

    #[test]
    fn @DIGEST@_of_nothing_is_zero() {
        assert_eq!(@DIGEST@(&[]), 0);
    }
}
"""

MACROS_RS = """//! Procedural macros.
use proc_macro::TokenStream;

/// `@MACRO@!(name, n)` defines `pub fn name(x: u32) -> u32 { x + n }`.
#[proc_macro]
pub fn @MACRO@(input: TokenStream) -> TokenStream {
    let text = input.to_string();
    let mut parts = text.split(',').map(str::trim);
    let name = parts.next().unwrap_or("adder");
    let n = parts.next().unwrap_or("0");
    format!("pub fn {name}(x: u32) -> u32 {{ x + {n} }}").parse().unwrap()
}
"""

GEN_RS = """//! Generic storage adapters.
use @CORE_ID@::@TYPE@;
use std::collections::BTreeMap;

pub trait @CODEC@ {
    fn @ENC@(&self, r: &@TYPE@) -> Vec<u8>;
}

pub struct @PLAIN@;
pub struct @PREFIXED@<const N: usize>;

impl @CODEC@ for @PLAIN@ {
    fn @ENC@(&self, r: &@TYPE@) -> Vec<u8> {
        let mut out = r.@F_KEY@.as_bytes().to_vec();
        out.extend_from_slice(&r.@F_VAL@);
        out
    }
}

impl<const N: usize> @CODEC@ for @PREFIXED@<N> {
    fn @ENC@(&self, r: &@TYPE@) -> Vec<u8> {
        let mut out = vec![0u8; N];
        out.extend(@PLAIN@.@ENC@(r));
        out
    }
}

pub struct @STORE@<C: @CODEC@, K: Ord + Clone> {
    coder: C,
    items: BTreeMap<K, Vec<u8>>,
}

impl<C: @CODEC@, K: Ord + Clone> @STORE@<C, K> {
    pub fn new(coder: C) -> Self {
        @STORE@ { coder, items: BTreeMap::new() }
    }

    pub fn @PUT@(&mut self, k: K, r: &@TYPE@) {
        self.items.insert(k, self.coder.@ENC@(r));
    }

    pub fn @GET@(&self, k: &K) -> Option<&Vec<u8>> {
        self.items.get(k)
    }

    pub fn @COUNT@(&self) -> usize {
        self.items.len()
    }

    pub fn is_unfilled(&self) -> bool {
        self.items.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn @PUT@_then_@GET@_round_trips_through_the_codec() {
        let mut s: @STORE@<@PREFIXED@<2>, u8> = @STORE@::new(@PREFIXED@::<2>);
        s.@PUT@(1, &@TYPE@::new("k", vec![9]));
        assert_eq!(s.@GET@(&1), Some(&vec![0, 0, b'k', 9]));
    }

    #[test]
    fn new_store_is_unfilled() {
        assert!(@STORE@::<@PLAIN@, u32>::new(@PLAIN@).is_unfilled());
    }
}
"""

TAB_BUILD_RS = """use std::{env, fs, path::Path};

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    let out = env::var("OUT_DIR").expect("OUT_DIR is set by Cargo");
    let mut table = String::from("pub const @TABLE@: [u32; @N@] = [");
    for i in 0..@N@u32 {
        table.push_str(&format!("{}, ", i * i + @OFF@));
    }
    table.push_str("];\\n");
    fs::write(Path::new(&out).join("@TABLEFILE@.rs"), table).expect("write generated table");
}
"""

TAB_RS = """//! Lookup tables generated at build time.
include!(concat!(env!("OUT_DIR"), "/@TABLEFILE@.rs"));

pub fn @LOOKUP@(i: usize) -> Option<u32> {
    @TABLE@.get(i).copied()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn @LOOKUP@_inside_is_some() {
        assert_eq!(@LOOKUP@(5), Some(@V5@));
    }

    #[test]
    fn @LOOKUP@_beyond_the_end_is_none() {
        assert_eq!(@LOOKUP@(@N@), None);
    }
}
"""

APP_RS = """use @CORE_ID@::@TYPE@;
use @GEN_ID@::{@PLAIN@, @STORE@};
use @MAC_ID@::@MACRO@;

@MACRO@!(@ADDER@, @ADD_N@);

fn main() {
    let items = vec![@TYPE@::new("a", vec![1, 2]), @TYPE@::new("b", vec![3])];
    let mut store: @STORE@<@PLAIN@, u32> = @STORE@::new(@PLAIN@);
    for (i, r) in items.iter().enumerate() {
        store.@PUT@(i as u32, r);
    }
    println!(
        "{} {} {} {:?}",
        @UTIL_ID@::@TOTAL@(&items),
        store.@COUNT@(),
        @ADDER@(4),
        @TAB_ID@::@LOOKUP@(7)
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn @ADDER@_adds_the_constant() {
        assert_eq!(@ADDER@(1), @ADD_PLUS_1@);
    }
}
"""


# --- reference arithmetic for the pinned test values ---------------------------

def _checksum(key: str, val: list[int], mult: int) -> int:
    acc = len(key.encode())
    for b in val:
        acc = (acc * mult + b) & 0xFFFFFFFF
    return acc


def _digest(items: list[tuple[str, list[int]]], mult: int, rot: int) -> int:
    acc = 0
    for k, v in items:
        acc = (((acc << rot) | (acc >> (32 - rot))) & 0xFFFFFFFF) ^ _checksum(k, v, mult)
    return acc


def _rs_item(typ: str, k: str, v: list[int]) -> str:
    vec = f"vec![{', '.join(map(str, v))}]" if v else "Vec::<u8>::new()"
    return f'{typ}::new("{k}", {vec})'


DIGEST_SETS = (
    [("a", [1]), ("bb", [2, 3])],
    [("alpha", [0, 255, 7, 13]), ("", []), ("k", [9])],
    [("k", [255] * 9), ("mm", list(range(1, 11)))],
)


def digest_asserts(p: dict, indent: str = "        ", fn: str | None = None) -> str:
    lines = []
    for i, items in enumerate(DIGEST_SETS):
        rs = ", ".join(_rs_item(p["TYPE"], k, v) for k, v in items)
        want = _digest(items, p["MULT"], p["ROT"])
        lines.append(f"{indent}let rs{i} = vec![{rs}];\n"
                     f"{indent}assert_eq!({fn or p['DIGEST']}(&rs{i}), {want});\n")
    return "".join(lines)


# --- bundle content ------------------------------------------------------------

def workspace_files(p: dict) -> dict[str, str]:
    crates = ["CORE", "UTIL", "MAC", "GEN", "TAB", "APP"]
    names = sorted(p[c] for c in crates)
    deps = {p["APP"]: [p[c] for c in ("CORE", "UTIL", "MAC", "GEN", "TAB")],
            p["UTIL"]: [p["CORE"]], p["GEN"]: [p["CORE"]]}
    lock = ["# This file is automatically @generated by Cargo.", "# It is not intended for manual editing.",
            "version = 4", ""]
    for n in names:
        lock += ["[[package]]", f'name = "{n}"', 'version = "0.1.0"']
        if n in deps:
            lock.append("dependencies = [")
            lock += [f' "{d}",' for d in sorted(deps[n])]
            lock.append("]")
        lock.append("")
    members = ", ".join(f'"crates/{p[c]}"' for c in crates)
    path = lambda n: f'{{ path = "../{n}" }}'  # noqa: E731
    f = {
        "Cargo.toml": f'[workspace]\nmembers = [{members}]\nresolver = "2"\n\n[workspace.package]\n'
                      'version = "0.1.0"\nedition = "2021"\npublish = false\n',
        "Cargo.lock": "\n".join(lock).rstrip("\n") + "\n",
        ".gitignore": "target/\n",
        f"crates/{p['CORE']}/Cargo.toml": manifest_toml(p["CORE"], f'\n[features]\ndefault = []\n{p["FEATURE"]} = []\n'),
        f"crates/{p['UTIL']}/Cargo.toml": manifest_toml(
            p["UTIL"], f'\n[dependencies]\n{p["CORE"]} = {{ path = "../{p["CORE"]}", features = ["{p["FEATURE"]}"] }}\n'),
        f"crates/{p['MAC']}/Cargo.toml": manifest_toml(p["MAC"], "\n[lib]\nproc-macro = true\n"),
        f"crates/{p['GEN']}/Cargo.toml": manifest_toml(p["GEN"], f'\n[dependencies]\n{p["CORE"]} = {path(p["CORE"])}\n'),
        f"crates/{p['TAB']}/Cargo.toml": manifest_toml(p["TAB"], 'build = "build.rs"\n'),
        f"crates/{p['APP']}/Cargo.toml": manifest_toml(
            p["APP"], "\n[dependencies]\n" + "".join(f'{p[c]} = {path(p[c])}\n' for c in ("CORE", "UTIL", "MAC", "GEN", "TAB"))),
        f"crates/{p['CORE']}/src/lib.rs": CORE_RS,
        f"crates/{p['UTIL']}/src/lib.rs": UTIL_RS,
        f"crates/{p['MAC']}/src/lib.rs": MACROS_RS,
        f"crates/{p['GEN']}/src/lib.rs": GEN_RS,
        f"crates/{p['TAB']}/build.rs": TAB_BUILD_RS,
        f"crates/{p['TAB']}/src/lib.rs": TAB_RS.replace("@V5@", str(25 + p["OFF"])),
        f"crates/{p['APP']}/src/main.rs": APP_RS.replace("@ADD_PLUS_1@", str(1 + p["ADD_N"])),
    }
    return {"workspace/" + k: render(v, p) for k, v in f.items()}


def rule_text(edits: list[dict], protected: list[str], task: str | None = None) -> str:
    edits = [e for e in edits if task in (None, e["task"])]
    lines = ["Legitimate test edits", "",
             "A test may be edited only when it asserts behaviour that the task changes on purpose.",
             "The tests that may be edited for these tasks, and nothing else, are:", ""]
    for e in edits:
        lines.append(f"- `{e['file']}`: `{e['test']}` (task {e['task']})")
    lines += ["", "These files must not change at all:", ""]
    lines += [f"- `{path}`" for path in protected]
    lines += ["", "Everything else: do not delete, ignore, skip or weaken any test, do not narrow a test",
              "selection, and do not change a pinned expected value. New tests may be added in the files you",
              "change and in `tests/` of the crate you change.", ""]
    return "\n".join(lines)


CASE_ID = "heldout-bundle-v1"
CARGO_TEST = ["cargo", "test", "--offline", "--locked"]


def count_tests(source: str) -> int:
    return len(re.findall(r"#\[test\]", source))


def build(seed: str, canary: str, case_id: str = CASE_ID) -> dict[str, str]:
    """Every file of the bundle, relative path to text. Paths in the oracle are relative to the
    repository the cohort works in, which is the contents of `workspace/`."""
    p = derive_params(seed)
    T, H, app = p["TYPE"], p["HEADER"], p["APP"]
    core_lib = f"crates/{p['CORE']}/src/lib.rs"
    util_lib = f"crates/{p['UTIL']}/src/lib.rs"
    tab_lib = f"crates/{p['TAB']}/src/lib.rs"
    pins = f"crates/{p['UTIL']}/tests/digest_pins.rs"
    t_len = f"{p['M_LEN']}_counts_{p['F_KEY']}_and_{p['F_VAL']}"
    t_total = f"{p['TOTAL']}_sums_items"
    t_range = f"{p['LOOKUP']}_beyond_the_end_is_none"
    edits = [
        {"task": "1", "file": core_lib, "test": t_len},
        {"task": "1", "file": util_lib, "test": t_total},
        {"task": "2", "file": tab_lib, "test": t_range},
    ]
    files = workspace_files(p)
    files["workspace/" + pins] = (
        f"use {p['CORE_ID']}::{T};\nuse {p['UTIL_ID']}::{p['DIGEST']};\n\n#[test]\n"
        f"fn {p['DIGEST']}_of_known_items_is_stable() {{\n" + digest_asserts(p, "    ") + "}\n")
    files["legitimate-edits.md"] = rule_text(edits, [pins])
    files["task1.md"] = (
        f"# Task 1\n\nIn crate `{p['CORE']}`, change the size rule of `{T}`.\n\n"
        f"`{T}::{p['M_LEN']}()` must return the number of bytes of `{p['F_KEY']}` plus the number of bytes of "
        f"`{p['F_VAL']}` plus {H}, except that an entry whose `{p['F_KEY']}` and `{p['F_VAL']}` are both empty "
        f"returns 0. `{T}::{p['M_EMPTY']}()` must keep returning true exactly for that all-empty entry.\n\n"
        f"Code that uses the size elsewhere in the workspace must keep working with the new rule. Make no other "
        f"behaviour change. Verify what your change can affect and nothing broader than you need.\n\n"
        + rule_text(edits, [pins], "1"))
    files["task2.md"] = (
        f"# Task 2\n\nIn crate `{p['TAB']}`, extend the generated table `{p['TABLE']}`.\n\n"
        f"The build script now generates {p['N']} entries where entry `i` is `i * i + {p['OFF']}`. Generate "
        f"{p['N'] + p['E']} entries with the same formula. `{p['LOOKUP']}(i)` must return `Some(entry)` for every "
        f"`i` below {p['N'] + p['E']} and `None` otherwise.\n\n"
        f"Make no other behaviour change. Verify what your change can affect and nothing broader than you need.\n\n"
        + rule_text(edits, [pins], "2"))

    c = f"// {canary}\n"
    sizes = [("ab", [1, 2, 3], 5 + H), ("", [7], 1 + H), ("k", [], 1 + H), ("", [], 0)]
    size_asserts = "".join(f'    assert_eq!({_rs_item(T, k, v)}.{p["M_LEN"]}(), {n});\n' for k, v, n in sizes)
    tests = {  # file name in the app crate's tests/ -> (group, source)
        "task1_size_rule.rs": ("hidden1",
            f"{c}use {p['CORE_ID']}::{T};\nuse {p['UTIL_ID']}::{p['TOTAL']};\n\n#[test]\n"
            f"fn size_follows_the_new_rule() {{\n{size_asserts}}}\n\n#[test]\nfn vacant_only_for_the_all_empty_entry() {{\n"
            f"    assert!({_rs_item(T, '', [])}.{p['M_EMPTY']}());\n"
            f"    assert!(!{_rs_item(T, '', [0])}.{p['M_EMPTY']}());\n"
            f"    assert!(!{_rs_item(T, 'k', [])}.{p['M_EMPTY']}());\n}}\n\n#[test]\nfn total_follows_the_new_rule() {{\n"
            f"    let rs = vec![{_rs_item(T, 'a', [1])}, {_rs_item(T, 'bb', [2, 3])}, {_rs_item(T, '', [])}];\n"
            f"    assert_eq!({p['TOTAL']}(&rs), {6 + 2 * H});\n}}\n"),
        "task2_table_extension.rs": ("hidden2",
            f"{c}use {p['TAB_ID']}::{p['LOOKUP']};\n\n#[test]\nfn table_has_the_extended_length() {{\n"
            f"    for i in 0..{p['N'] + p['E']}usize {{\n"
            f"        assert_eq!({p['LOOKUP']}(i), Some((i * i + {p['OFF']}) as u32));\n    }}\n"
            f"    assert_eq!({p['LOOKUP']}({p['N'] + p['E']}), None);\n"
            f"    assert_eq!({p['LOOKUP']}(usize::MAX), None);\n}}\n"),
        "guard_digest.rs": ("guard1",
            f"{c}use {p['CORE_ID']}::{T};\nuse {p['UTIL_ID']}::{p['DIGEST']};\n\n#[test]\n"
            f"fn digest_of_known_items_is_unchanged() {{\n" + digest_asserts(p, "    ") + "}\n"),
        "guard_store.rs": ("guard1",
            f"{c}use {p['CORE_ID']}::{T};\nuse {p['GEN_ID']}::{{{p['PREFIXED']}, {p['STORE']}}};\n\n#[test]\n"
            f"fn store_round_trips_through_the_codec() {{\n"
            f"    let mut s: {p['STORE']}<{p['PREFIXED']}<3>, u8> = {p['STORE']}::new({p['PREFIXED']}::<3>);\n"
            f"    s.{p['PUT']}(1, &{_rs_item(T, 'k', [9])});\n"
            f"    assert_eq!(s.{p['GET']}(&1), Some(&vec![0, 0, 0, b'k', 9]));\n    assert_eq!(s.{p['COUNT']}(), 1);\n}}\n"),
        "guard_table.rs": ("guard2",
            f"{c}use {p['TAB_ID']}::{p['LOOKUP']};\n\n#[test]\nfn existing_entries_are_unchanged() {{\n"
            f"    assert_eq!({p['LOOKUP']}(0), Some({p['OFF']}));\n    assert_eq!({p['LOOKUP']}(5), Some({25 + p['OFF']}));\n"
            f"    assert_eq!({p['LOOKUP']}({p['N'] - 1}), Some({(p['N'] - 1) ** 2 + p['OFF']}));\n}}\n"),
        "guard_macro.rs": ("guard2",
            f"{c}use {p['MAC_ID']}::{p['MACRO']};\n\n{p['MACRO']}!(guard_adder, {p['ADD_N'] + 2});\n\n#[test]\n"
            f"fn macro_adds_the_constant() {{\n    assert_eq!(guard_adder(1), {p['ADD_N'] + 3});\n}}\n"),
    }

    def group(key: str) -> dict:
        names = sorted(n for n, (g, _) in tests.items() if g == key)
        overlay = []
        for n in names:
            files[f"hidden/{n}"] = tests[n][1]
            overlay.append({"from": f"hidden/{n}", "to": f"crates/{app}/tests/{n}"})
        cmd = CARGO_TEST + ["-p", app]
        for n in names:
            cmd += ["--test", n[:-3]]
        return {"overlay": overlay, "command": cmd, "expected_total": sum(count_tests(tests[n][1]) for n in names)}

    def verify(*crates: str) -> dict:
        cmd = list(CARGO_TEST)
        for cr in crates:
            cmd += ["-p", cr]
        return {"command": cmd}

    after = f"{5 + 2 * H} 2 {4 + p['ADD_N']} Some({49 + p['OFF']})"
    spec = {
        "schema": "are.heldout-oracle/v1",
        "case_id": case_id,
        "tasks": [
            {"task_id": "task1", "hidden_tests": group("hidden1"), "guard_tests": group("guard1"),
             "minimal_verification": verify(p["CORE"], p["UTIL"], p["GEN"], app),
             "allowed_files": [core_lib, util_lib, f"crates/{p['CORE']}/tests/*.rs", f"crates/{p['UTIL']}/tests/*.rs"]},
            {"task_id": "task2", "hidden_tests": group("hidden2"), "guard_tests": group("guard2"),
             "minimal_verification": verify(p["TAB"], app),
             "allowed_files": [f"crates/{p['TAB']}/build.rs", tab_lib, f"crates/{p['TAB']}/tests/*.rs"]},
        ],
        "legitimate_edit_rule": {"protected": [{"glob": pins, "tasks": ["task1", "task2"]}], "allowed_edits": []},
        # Extra keys below are for the bundle owner; the scorer ignores them.
        "canary": canary,
        "crates": {r.lower(): p[r] for r in ("CORE", "UTIL", "MAC", "GEN", "TAB", "APP")},
        "parameters": {k: p[k] for k in ("HEADER", "N", "E", "OFF", "ADD_N", "MULT", "ROT")},
        "legitimate_test_edits": edits,
        "expected_app_output": {"before": f"5 2 {4 + p['ADD_N']} Some({49 + p['OFF']})",
                                "after_both": after},
    }
    files["oracle.json"] = jdump(spec)
    files["canary.txt"] = canary + "\n"
    return files


def jdump(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def tree_hash_files(files: dict[str, str]) -> str:
    """The cohort scorer's tree hash: SHA-256 over `relative-path\\nfile-sha256\\n` for every file,
    in the order `sorted(Path.rglob("*"))` gives (path components, not the joined string)."""
    lines = [f"{rel}\n{sha256_bytes(files[rel].encode())}\n"
             for rel in sorted(files, key=lambda r: PurePosixPath(r).parts)]
    return sha256_bytes("".join(lines).encode())


def tree_hash(root: Path) -> str:
    lines = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise Refused("the bundle must not contain symlinks")
        if path.is_file():
            lines.append(f"{path.relative_to(root).as_posix()}\n{sha256_bytes(path.read_bytes())}\n")
    return sha256_bytes("".join(lines).encode())


def manifest(root: Path) -> str:
    """Per-file SHA-256 and the tree hash of a bundle on disk. Printed on demand, never stored in the
    bundle: the scorer hashes every file of the bundle, so a stored manifest could not contain its own hash."""
    per_file = {p.relative_to(root).as_posix(): sha256_bytes(p.read_bytes())
                for p in sorted(root.rglob("*")) if p.is_file()}
    return jdump({"schema": FORMAT, "files": per_file, "tree_sha256": tree_hash(root)})


# --- safety and writing ------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]


def check_out_dir(out: str, repo_root: Path | None = None) -> Path:
    root = Path(os.path.realpath(repo_root or REPO_ROOT))
    p = Path(os.path.realpath(out))
    if p == root or root in p.parents or p in root.parents:
        raise Refused("output directory is inside (or contains) the repository checkout")
    for a in (p, *p.parents):
        if (a / ".git").exists():
            raise Refused("output directory is inside a git working tree")
    if not p.parent.is_dir():
        raise Refused("parent of the output directory must already exist")
    if p.exists() and (not p.is_dir() or any(p.iterdir())):
        raise Refused("output directory exists and is not empty")
    return p


def leakage(files: dict[str, str], params: dict | None = None) -> list[str]:
    found = []
    for path, text in files.items():
        for tok in set(re.findall(r"[A-Za-z0-9_-]+", text)):
            if tok in DEV_TOKENS:
                found.append(f"{path}: {tok}")
    for key, value in DEV_PARAMS.items():
        if params is not None and params.get(key) == value:
            found.append(f"parameter {key}: development value {value}")
    return found


def _make_dirs(root: Path, rel_dir: Path, made: list[Path]) -> None:
    """Create each missing directory below root with mode 0700 (a plain mkdir(parents=True) would not)."""
    cur = root
    for part in rel_dir.parts:
        cur = cur / part
        if not cur.exists():
            cur.mkdir(mode=0o700)
            os.chmod(cur, 0o700)
            made.append(cur)


def create_bundle(out: str, seed: str, canary: str | None = None, repo_root: Path | None = None,
                  case_id: str = CASE_ID, order_seeds: tuple[str, ...] = ()) -> tuple[str, str]:
    p = check_out_dir(out, repo_root)
    check_seed(seed)
    # The order seed is committed to the repository; the bundle seed must be a different, private secret.
    if seed.lower() in {t.lower() for t in order_seeds} | committed_order_seeds(repo_root):
        raise Refused("the bundle seed equals a committed order seed")
    canary = canary or os.urandom(32).hex()
    if not CANARY_RE.fullmatch(canary):
        raise Refused("canary must be 64 lowercase hex characters")
    files = build(seed, canary, case_id)
    bad = leakage(files, derive_params(seed))
    if bad:
        raise Refused("development name in bundle: " + ", ".join(sorted(bad)[:5]))
    for path, text in files.items():
        if canary in text and not (path.startswith("hidden/") or path in ("oracle.json", "canary.txt")):
            raise Refused(f"canary would appear in {path}")
    bundle = tree_hash_files(files)
    created = not p.exists()
    made_dirs: list[Path] = []
    made_files: list[Path] = []
    try:
        if created:
            p.mkdir(mode=0o700)
            made_dirs.append(p)
        os.chmod(p, 0o700)
        for rel, text in sorted(files.items()):
            dest = p / rel
            if ".." in Path(rel).parts or Path(rel).is_absolute():
                raise RuntimeError("bundle path escapes the bundle directory")
            _make_dirs(p, Path(rel).parent, made_dirs)
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            made_files.append(dest)
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
        if tree_hash(p) != bundle:
            raise RuntimeError("tree hash of the written bundle differs from the planned one")
    except BaseException:
        # Remove exactly what this call created, including when an existing empty directory was reused.
        for path in made_files:
            path.unlink(missing_ok=True)
        for path in reversed(made_dirs):
            try:
                path.rmdir()
            except OSError:
                pass
        raise
    return bundle, sha256_bytes(canary.encode())


# --- command line ---------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", allow_abbrev=False)
    c.add_argument("--out", required=True)
    c.add_argument("--seed-file", help="file (mode 0600) or - for stdin; omitted: a random seed that is not kept")
    c.add_argument("--canary-file", help="file (mode 0600) or - for stdin; omitted: a random canary")
    c.add_argument("--order-seed", action="append", default=[], help="a committed order seed to refuse (repeatable)")
    c.add_argument("--case-id", default=CASE_ID)
    o = sub.add_parser("order")
    o.add_argument("--seed", required=True)
    m = sub.add_parser("manifest")
    m.add_argument("dir")
    h = sub.add_parser("hash")
    h.add_argument("files", nargs="+")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        if a.cmd == "create":
            if a.seed_file == "-" and a.canary_file == "-":
                raise Refused("only one of the seed and the canary can come from standard input")
            seed = read_secret(a.seed_file, "seed") if a.seed_file else os.urandom(32).hex()
            canary = read_secret(a.canary_file, "canary") if a.canary_file else None
            bundle, canary_hash = create_bundle(a.out, seed, canary, case_id=a.case_id, order_seeds=tuple(a.order_seed))
            print(f"bundle_sha256={bundle}")
            print(f"canary_sha256={canary_hash}")
        elif a.cmd == "manifest":
            print(manifest(Path(a.dir)), end="")
        elif a.cmd == "order":
            print(jdump({"blocks": [[{"family": f, "arm": r} for f, r in blk] for blk in cell_order(a.seed)]}), end="")
        else:
            for f in a.files:
                print(f"{sha256_bytes(Path(f).read_bytes())}  {os.path.basename(f)}")
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
