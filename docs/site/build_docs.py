"""Stage the public-safe ARE user documentation for VitePress.

Standard library only. Copies an explicit allowlist of the repository's existing
Markdown (plus hand-written pages in docs/site/content) into docs/site/.staged, generates one
page per shipped utility from its module docstring, rewrites links, and refuses to
stage anything that looks like a private path. Nothing outside the allowlist is
published: adding a page to the site means adding it here, in a reviewed change.
"""
import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent.parent
OUT = SITE / ".staged"

# source (relative to the repository root) -> destination (relative to the site root)
PAGES = {
    "docs/quickstart.md": "getting-started/quickstart.md",
    "docs/codex-install-check.md": "getting-started/codex-install-check.md",
    "docs/adopting.md": "guides/adopting.md",
    "docs/troubleshooting.md": "troubleshooting.md",
    "docs/security-and-privacy.md": "security-and-privacy.md",
    "docs/policies-and-versioning.md": "policies-and-versioning.md",
    "skills/rust-engineering/SKILL.md": "skill/overview.md",
}
for p in sorted((ROOT / "docs/examples").glob("*.md")):
    PAGES[f"docs/examples/{p.name}"] = f"recipes/{p.name.lower().replace('readme', 'index')}"
for p in sorted((ROOT / "skills/rust-engineering/references").glob("*.md")):
    PAGES[f"skills/rust-engineering/references/{p.name}"] = f"skill/references/{p.name}"
for p in sorted((ROOT / "skills/rust-engineering/references/patterns").glob("*.md")):
    PAGES[f"skills/rust-engineering/references/patterns/{p.name}"] = f"skill/patterns/{p.name}"
TOOLS = sorted((ROOT / "skills/rust-engineering/scripts").glob("*.py"))

PRIVATE = re.compile(r"/Users/|/Volumes/|/private/|/home/[a-z]|C:\\Users|BEGIN [A-Z ]*PRIVATE KEY|[A-Za-z0-9._-]+@[A-Za-z0-9-]+\.[a-z]{2,}|\b(?:HORO|AAASM|CONCLAW|GMAI|HVDL|FORNX)-\d+\b")
REPO_URL = "https://github.com/Chisanan232/agentic-rust-engineering"
# Real verification records only: page (destination) -> evidence file, date and revision. A page
# without an entry never shows "Last verified". Optional date overrides live in page-dates.json.
VERIFICATION = SITE / "verification.json"
DATE_OVERRIDES = SITE / "page-dates.json"
LABELS = {
    "en": dict(created="Created", updated="Updated", edit="Edit this page", history="History", report="Report an issue",
               verified="Last verified {date} at revision {rev}", record="record",
               since="; this page has changed {n} time(s) since"),
    "zh": dict(created="建立", updated="更新", edit="編輯此頁", history="修改紀錄", report="回報問題",
               verified="最後驗證 {date}（版本 {rev}）", record="紀錄", since="；此頁之後已變更 {n} 次"),
}


def git(*args: str) -> str | None:
    """Output of a git command in the repository, or None when it fails (no git, no history)."""
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def history_is_complete() -> bool:
    return (git("rev-parse", "--is-shallow-repository") or "").strip() == "false"


def page_dates(src: str) -> tuple[str, str] | None:
    """(created, updated) author dates of the file, following renames; None without full history."""
    if not history_is_complete():
        return None
    days = (git("log", "--follow", "--format=%as", "--", src) or "").split()
    return (days[-1], days[0]) if days else None


def load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.is_file() else {}


def verified_entry(dest: str, table: dict) -> dict | None:
    entry = table.get(dest)
    if entry is None:
        return None
    evidence = entry.get("evidence", "")
    if not evidence or not (ROOT / evidence).is_file() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry.get("date", "")):
        raise SystemExit(f"verification entry for {dest} has no real evidence file or date")
    return entry


def meta_line(src: str, dest: str, overrides: dict | None = None, table: dict | None = None) -> str:
    """The trust line under a page: dates from git history, links, and a real verification record if any."""
    lang = LABELS["zh" if dest.startswith("zh-TW/") else "en"]
    parts: list[str] = []
    dates = (overrides if overrides is not None else load_json(DATE_OVERRIDES)).get(dest)
    dates = (dates["created"], dates["updated"]) if dates else page_dates(src)
    if dates:
        parts += [f"{lang['created']} {dates[0]}", f"{lang['updated']} {dates[1]}"]
    parts += [
        f"[{lang['edit']}]({REPO_URL}/edit/main/{src})",
        f"[{lang['history']}]({REPO_URL}/commits/main/{src})",
        f"[{lang['report']}]({REPO_URL}/issues/new?title=Docs%3A+{dest.removesuffix('.md')})",
    ]
    entry = verified_entry(dest, table if table is not None else load_json(VERIFICATION))
    if entry:
        text = lang["verified"].format(date=entry["date"], rev=entry["revision"])
        scope = entry.get("scope", {}).get("zh" if dest.startswith("zh-TW/") else "en")
        if scope:
            text += f" — {scope}"
        text += f" ([{lang['record']}]({REPO_URL}/blob/main/{entry['evidence']}))"
        if history_is_complete():
            n = (git("rev-list", "--count", f"{entry['revision']}..HEAD", "--", src) or "").strip()
            if n.isdigit() and int(n):
                text += lang["since"].format(n=n)
        parts.append(text)
    return "\n\n---\n\n" + " · ".join(parts) + "\n"


LINK = re.compile(r"(?<!\!)\[([^\]]+)\]\(([^)\s]+)\)")
FENCE = re.compile(r"^(```|~~~|    )")


def strip_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    meta = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"')
    return meta, body


def rewrite_links(text: str, src: str, dest: str) -> str:
    """Point links at staged pages; show any other repository path as plain text."""
    out, in_fence = [], False
    for line in text.split("\n"):
        if line.startswith(("```", "~~~")):
            in_fence = not in_fence
        if in_fence or FENCE.match(line) and not line.strip().startswith(("-", "*")):
            out.append(line)
            continue

        def sub(m: re.Match) -> str:
            label, target = m.group(1), m.group(2)
            if re.match(r"[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                return m.group(0)
            path, _, frag = target.partition("#")
            resolved = (Path(src).parent / path).as_posix()
            resolved = str(Path(re.sub(r"/\./", "/", resolved)))
            parts: list[str] = []
            for seg in resolved.split("/"):
                if seg == "..":
                    if parts:
                        parts.pop()
                elif seg not in ("", "."):
                    parts.append(seg)
            key = "/".join(parts)
            if key in PAGES:
                rel = Path(PAGES[key])
                here = Path(dest).parent
                up = len(here.parts)
                link = ("../" * up) + rel.as_posix()
                return f"[{label}]({link}{'#' + frag if frag else ''})"
            return label  # not a published page: no link, no repository path
        out.append(LINK.sub(sub, line))
    return "\n".join(out)


def pattern_page(meta: dict, body: str) -> str:
    facts = ", ".join(f"{k}: {v}" for k, v in meta.items() if k != "id")
    return f"# {meta.get('id', 'Pattern')}\n\n*Decision pattern. {facts}.*\n\n" + body


def tool_page(path: Path) -> str:
    doc = ast.get_docstring(ast.parse(path.read_text())) or "No documentation string."
    first, _, rest = doc.partition("\n")
    return (
        f"# {path.stem}\n\n{first}\n\nThe text below is the script's own header, as shipped. "
        f"Run `python3 -B -I skills/rust-engineering/scripts/{path.name} --help` for the options.\n\n"
        f"```text\n{rest.strip()}\n```\n"
    )


def stage() -> list[str]:
    if OUT.exists():
        shutil.rmtree(OUT)
    written: list[str] = []

    def write(rel: str, text: str, src: str | None = None) -> None:
        if src and not text.lstrip().startswith("---"):
            text += meta_line(src, rel)
        bad = PRIVATE.search(text)
        if bad:
            raise SystemExit(f"refusing to stage {rel}: matches a private-content pattern ({bad.group(0)[:12]!r})")
        target = OUT / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        written.append(rel)

    for src, dest in PAGES.items():
        text = (ROOT / src).read_text()
        meta, body = strip_frontmatter(text)
        if "/patterns/" in src:
            body = pattern_page(meta, body)
        write(dest, rewrite_links(body, src, dest), src)
    for tool in TOOLS:
        write(f"tools/{tool.stem}.md", tool_page(tool), tool.relative_to(ROOT).as_posix())
    for p in sorted((SITE / "content").rglob("*")):
        if p.is_file():
            write(p.relative_to(SITE / "content").as_posix(), p.read_text(), p.relative_to(ROOT).as_posix())
    # The language switcher links every page to the same path under /zh-TW/. Without a
    # translation that link is a 404, so each untranslated page gets a pointer to English.
    for rel in [w for w in written if not w.startswith("zh-TW/")]:
        if f"zh-TW/{rel}" not in written:
            url = "/" + rel.removesuffix(".md").removesuffix("index")
            write(f"zh-TW/{rel}", f"# 尚未翻譯\n\n這一頁目前只有英文版。 [Read the English page]({url})\n")
    return written


if __name__ == "__main__":
    files = stage()
    print(f"staged {len(files)} pages into {OUT.relative_to(ROOT)}")
    sys.exit(0)
