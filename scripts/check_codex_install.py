#!/usr/bin/env python3
"""Static, offline check of the Codex install inputs this repository ships.

It reads files only. It never runs Codex or any agent, makes no network call
and no model call, and edits no host configuration. Each check reports one of
PASS, FAIL or NOT_VERIFIED. PASS means a stated static property of the files
holds; it never means Codex accepts, installs or discovers the skill. Anything
that needs a real Codex run is reported NOT_VERIFIED, never PASS.

Checks (the manual-copy check copies the skill into a throwaway directory
laid out like a repository skill location and verifies the copy):
  manifest, marketplace, skill-layout, no-host-dirs, manual-copy,
  codex-marketplace-accepts, codex-skill-discovery, codex-install-behavior.

Output names the check, the state and a fixed reason code; file content is
never printed. A path is printed (JSON-quoted when unusual) because it is the
location.

Usage: check_codex_install.py [--json] [repo-root]
Exit:  0 no FAIL (NOT_VERIFIED entries are expected and do not mean success),
       1 at least one FAIL, 2 usage or environment error.

Limits: link checking covers inline Markdown links only; the front matter
reader is a flat key reader, not a YAML parser (scripts/check_skills.py is the
strict checker). Host behavior is documented in docs/quickstart.md and ADR 0002.
"""
from __future__ import annotations

import json
import posixpath
import re
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

PASS, FAIL, NOT_VERIFIED = "PASS", "FAIL", "NOT_VERIFIED"
HOST_DIRS = (".agents", ".codex", ".claude")
LOADER_KEYS = {
    "hooks", "mcpServers", "lspServers", "agents", "commands", "monitors",
    "dependencies", "channels", "userConfig", "experimental", "skills",
}
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/@+-]+\Z")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1)[\s\S])+?\1")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
MAX_COPY_BYTES = 8 * 1024 * 1024  # fixtures ship to users (ADR 0002)

Result = tuple[str, str, str, str]  # (check, state, code, location)


def show(path: str) -> str:
    return path if SAFE_PATH.match(path) else json.dumps(path)


def read_json_object(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def front_matter(path: Path) -> dict[str, str] | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if not lines or lines[0] != "---":
        return None
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
    if end is None:
        return None
    out: dict[str, str] = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" ") and key.strip():
            out[key.strip()] = value.strip().strip("\"'")
    return out


def link_targets(text: str) -> list[str]:
    kept: list[str] = []
    fence = ""
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if m:
            if not fence:
                fence = m.group(1)[0]
            elif m.group(1)[0] == fence:
                fence = ""
            continue
        if not fence:
            kept.append(CODE_SPAN_RE.sub("", line))
    return LINK_RE.findall("\n".join(kept))


def broken_links(skill_dir: Path) -> list[str]:
    """Relative links that do not resolve to a file inside skill_dir."""
    bad: list[str] = []
    root = skill_dir.resolve()
    for md in sorted(skill_dir.rglob("*.md")):
        try:
            text = md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            bad.append(md.relative_to(skill_dir).as_posix())
            continue
        for target in link_targets(text):
            if SCHEME_RE.match(target) or target.startswith(("#", "/")):
                if target.startswith("/"):
                    bad.append(md.relative_to(skill_dir).as_posix())
                continue
            rel = unquote(target.split("#", 1)[0])
            if not rel:
                continue
            joined = posixpath.normpath(posixpath.join(md.parent.relative_to(skill_dir).as_posix(), rel))
            dest = (root / joined).resolve()
            if joined.startswith("..") or root not in (dest, *dest.parents) or not dest.is_file():
                bad.append(md.relative_to(skill_dir).as_posix())
    return sorted(set(bad))


def symlinks_in(path: Path) -> list[str]:
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_symlink())


def check_manifest(root: Path) -> list[Result]:
    out: list[Result] = []
    docs = {rel: read_json_object(root / rel) for rel in ("plugin.json", ".claude-plugin/plugin.json")}
    for rel, doc in docs.items():
        if doc is None:
            out.append(("manifest", FAIL, "missing-or-invalid-json-object", show(rel)))
        elif not isinstance(doc.get("name"), str) or not NAME_RE.match(doc["name"]):
            out.append(("manifest", FAIL, "invalid-name", show(rel)))
        elif LOADER_KEYS & set(doc):
            out.append(("manifest", FAIL, "component-loading-key", show(rel)))
    if not out:
        if docs["plugin.json"] != docs[".claude-plugin/plugin.json"]:
            out.append(("manifest", FAIL, "manifests-differ", "plugin.json"))
        else:
            out.append(("manifest", PASS, "root-and-claude-manifests-valid-and-equal", "plugin.json"))
    return out


def check_marketplace(root: Path) -> list[Result]:
    rel = ".claude-plugin/marketplace.json"
    doc = read_json_object(root / rel)
    plugin = read_json_object(root / "plugin.json")
    if doc is None or plugin is None:
        return [("marketplace", FAIL, "missing-or-invalid-json-object", show(rel))]
    entries = doc.get("plugins")
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        return [("marketplace", FAIL, "expected-exactly-one-entry", show(rel))]
    entry = entries[0]
    source = entry.get("source")
    if not isinstance(source, str):
        return [("marketplace", FAIL, "source-not-a-string", show(rel))]
    if entry.get("name") != plugin.get("name"):
        return [("marketplace", FAIL, "entry-name-differs-from-plugin", show(rel))]
    target = (root / source).resolve()
    if root.resolve() not in (target, *target.parents) or not (target / "plugin.json").is_file():
        return [("marketplace", FAIL, "source-does-not-resolve-to-plugin-root", show(rel))]
    return [("marketplace", PASS, "entry-resolves-to-plugin-root", show(rel))]


def skill_dirs(root: Path) -> list[Path]:
    base = root / "skills"
    return sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


def check_skill_layout(root: Path) -> list[Result]:
    dirs = skill_dirs(root)
    if not dirs:
        return [("skill-layout", FAIL, "no-skill-found", "skills/")]
    out: list[Result] = []
    for d in dirs:
        loc = show(f"skills/{d.name}/SKILL.md")
        fm = front_matter(d / "SKILL.md")
        if fm is None:
            out.append(("skill-layout", FAIL, "front-matter-missing-or-unterminated", loc))
        elif fm.get("name") != d.name or not NAME_RE.match(d.name):
            out.append(("skill-layout", FAIL, "name-differs-from-directory", loc))
        elif not fm.get("description"):
            out.append(("skill-layout", FAIL, "description-empty", loc))
        else:
            out.append(("skill-layout", PASS, "name-matches-directory-and-description-present", loc))
    return out


def check_no_host_dirs(root: Path) -> list[Result]:
    found = [d for d in HOST_DIRS if (root / d).exists()]
    if found:
        return [("no-host-dirs", FAIL, "host-config-directory-present", show(found[0]))]
    return [("no-host-dirs", PASS, "no-committed-host-directories", ".")]


def check_manual_copy(root: Path) -> list[Result]:
    out: list[Result] = []
    for d in skill_dirs(root):
        loc = show(f"skills/{d.name}")
        links = symlinks_in(d)
        if links:
            out.append(("manual-copy", FAIL, "symlink-inside-skill", show(f"skills/{d.name}/{links[0]}")))
            continue
        size = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        if size > MAX_COPY_BYTES:
            out.append(("manual-copy", FAIL, "skill-over-size-cap", loc))
            continue
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / ".agents" / "skills" / d.name
            shutil.copytree(d, dest, symlinks=True)
            bad = broken_links(dest)
            if bad:
                out.append(("manual-copy", FAIL, "link-broken-or-leaves-skill-in-copy", show(f"skills/{d.name}/{bad[0]}")))
            elif front_matter(dest / "SKILL.md") is None:
                out.append(("manual-copy", FAIL, "copy-has-no-valid-front-matter", loc))
            else:
                out.append(("manual-copy", PASS, "isolated-copy-is-self-contained", loc))
    return out or [("manual-copy", FAIL, "no-skill-found", "skills/")]


def not_verified() -> list[Result]:
    return [
        ("codex-marketplace-accepts", NOT_VERIFIED, "requires-running-codex",
         ".claude-plugin/marketplace.json"),
        ("codex-skill-discovery", NOT_VERIFIED, "requires-fresh-codex-session", "skills/"),
        ("codex-install-behavior", NOT_VERIFIED, "requires-running-codex", "."),
    ]


def run_checks(root: Path) -> list[Result]:
    return [
        *check_manifest(root), *check_marketplace(root), *check_skill_layout(root),
        *check_no_host_dirs(root), *check_manual_copy(root), *not_verified(),
    ]


def summarize(results: list[Result]) -> str:
    if any(r[1] == FAIL for r in results):
        return FAIL
    return "STATIC_PASS_CODEX_NOT_VERIFIED" if any(r[1] == NOT_VERIFIED for r in results) else PASS


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--json"]
    as_json = "--json" in argv
    if len(args) > 1:
        print("usage: check_codex_install.py [--json] [repo-root]", file=sys.stderr)
        return 2
    root = Path(args[0] if args else Path(__file__).resolve().parent.parent)
    if not root.is_dir():
        print("error: repo-root is not a directory", file=sys.stderr)
        return 2
    try:
        results = run_checks(root)
    except OSError as exc:
        print(f"error: cannot read repository ({type(exc).__name__})", file=sys.stderr)
        return 2
    verdict = summarize(results)
    if as_json:
        print(json.dumps({
            "verdict": verdict,
            "checks": [dict(zip(("check", "state", "code", "location"), r)) for r in results],
        }, indent=2))
    else:
        for check, state, code, loc in results:
            print(f"{state} {check} {code} {loc}")
        print(f"verdict {verdict}")
    return 1 if verdict == FAIL else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
