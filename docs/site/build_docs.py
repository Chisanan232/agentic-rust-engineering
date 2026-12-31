"""Stage the public-safe ARE user documentation for VitePress.

Standard library only. Copies an explicit allowlist of the repository's existing
Markdown (plus hand-written pages in docs/site/content) into docs/site/.staged, generates one
page per shipped utility from its module docstring, rewrites links, and refuses to
stage anything that looks like a private path. Nothing outside the allowlist is
published: adding a page to the site means adding it here, in a reviewed change.
"""
import ast
import datetime
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent.parent
REPO = ROOT  # tests point ROOT at a throwaway tree; the tool and content paths stay under the real repository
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
COMPATIBILITY = SITE / "compatibility.json"
STATUSES = {"PASS", "PARTIAL", "NOT_RUN", "NOT_VERIFIED", "FAIL"}
LABELS = {
    "en": dict(created="Created", updated="Updated", edit="Edit this page", history="History", report="Report an issue",
               verified="Last verified {date} at revision {rev}", record="record",
               since="; this page has changed {n} time(s) since", minutes="{n} min read",
               stale="The English page changed on {en}, after this translation was last updated ({zh}). It may be out of date; the English page is authoritative.",
               current="The English page has not changed since this translation was last updated ({zh})."),
    "zh": dict(created="建立", updated="更新", edit="編輯此頁", history="修改紀錄", report="回報問題",
               verified="最後驗證 {date}（版本 {rev}）", record="紀錄", since="；此頁之後已變更 {n} 次", minutes="約 {n} 分鐘閱讀",
               stale="英文版於 {en} 更新，晚於本頁翻譯的最後更新（{zh}），內容可能已過時，以英文版為準。",
               current="自本頁翻譯最後更新（{zh}）後，英文版沒有變更。"),
}


def git(*args: str) -> str | None:
    """Output of a git command in the repository, or None when it fails (no git, no history)."""
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def compatibility_page(rows: list[dict]) -> str:
    """The compatibility matrix. A row is accepted only with a known status and an evidence file that exists."""
    lines = ["# Compatibility matrix", "",
             "Each row says what was checked, the result, and where the evidence is. `NOT_RUN` means nobody ran it;",
             "`NOT_VERIFIED` means the evidence does not settle it. Neither is a pass.", "",
             "| Host or platform | What | Status | Note | Evidence |", "|---|---|---|---|---|"]
    for row in rows:
        if row["status"] not in STATUSES or not (ROOT / row["evidence"]).is_file():
            raise SystemExit(f"compatibility row {row.get('host')!r} needs a known status and an existing evidence file")
        cell = lambda s: s.replace("|", "\\|")
        lines.append(f"| {cell(row['host'])} | {cell(row['what'])} | `{row['status']}` | {cell(row['note'])} | "
                     f"[record]({REPO_URL}/blob/main/{row['evidence']}) |")
    return "\n".join(lines) + "\n"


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


CJK = re.compile(r"[\u4e00-\u9fff]")
WORDS = re.compile(r"[A-Za-z0-9_`'-]+")


def reading_minutes(text: str) -> int:
    """Whole minutes at 200 words or 400 CJK characters a minute, never less than one; fenced code is skipped."""
    prose = re.sub(r"```.*?```", "", text, flags=re.S)
    return max(1, round(len(WORDS.findall(prose)) / 200 + len(CJK.findall(prose)) / 400))


def translation_note(dest: str, zh: tuple[int, str] | None, english: tuple[int, str] | None) -> str | None:
    """Whether the English page changed after this translation, compared by commit time; None when unknown."""
    if not (dest.startswith("zh-TW/") and zh and english):
        return None
    lang = LABELS["zh"]
    if english[0] > zh[0]:
        return lang["stale"].format(en=english[1], zh=zh[1])
    return lang["current"].format(zh=zh[1])


def updated_stamp(src: str, dest: str, overrides: dict) -> tuple[int, str] | None:
    """(commit time, day) of the last change; an override date counts as midnight UTC of that day."""
    given = overrides.get(dest)
    if given:
        day = given["updated"]
        return int(datetime.datetime.fromisoformat(day).replace(tzinfo=datetime.timezone.utc).timestamp()), day
    if not history_is_complete():
        return None
    stamp = (git("log", "-1", "--format=%ct", "--", src) or "").strip()
    if not stamp.isdigit():
        return None
    moment = datetime.datetime.fromtimestamp(int(stamp), datetime.timezone.utc)
    return int(stamp), moment.strftime("%Y-%m-%d %H:%M UTC")


def dates_for(src: str, dest: str, overrides: dict) -> tuple[str, str] | None:
    given = overrides.get(dest)
    return (given["created"], given["updated"]) if given else page_dates(src)


def meta_line(src: str, dest: str, overrides: dict | None = None, table: dict | None = None,
              body: str = "", english_src: str | None = None) -> str:
    """The trust line under a page: dates from git history, links, and a real verification record if any."""
    lang = LABELS["zh" if dest.startswith("zh-TW/") else "en"]
    parts: list[str] = []
    overrides = overrides if overrides is not None else load_json(DATE_OVERRIDES)
    dates = dates_for(src, dest, overrides)
    if dates:
        parts += [f"{lang['created']} {dates[0]}", f"{lang['updated']} {dates[1]}"]
    if body:
        parts.append(lang["minutes"].format(n=reading_minutes(body)))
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
    note = None
    if english_src:
        note = translation_note(dest, updated_stamp(src, dest, overrides),
                                updated_stamp(english_src, dest.removeprefix("zh-TW/"), overrides))
    return "\n\n---\n\n" + " · ".join(parts) + "\n" + (f"\n> {note}\n" if note else "")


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


def first_paragraph(text: str, limit: int = 180) -> str:
    """First prose paragraph of Markdown (no headings, quotes or fences), cut at a word boundary."""
    for block in re.split(r"\n\s*\n", re.sub(r"```.*?```", "", text, flags=re.S)):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if lines and not lines[0].startswith(("#", ">", "|", "-", "*", "---", "<")):
            para = " ".join(lines)
            return para if len(para) <= limit else para[:limit].rsplit(" ", 1)[0] + "…"
    return ""


def catalog_entries() -> list[dict]:
    """One entry per tool, decision pattern and reference, read from the shipped files themselves."""
    entries = []
    for tool in TOOLS:
        doc = ast.get_docstring(ast.parse(tool.read_text())) or ""
        entries.append({"kind": "tool", "name": tool.stem, "summary": doc.partition("\n")[0].strip(),
                        "tags": "", "link": f"/tools/{tool.stem}"})
    for src, dest in PAGES.items():
        if "/patterns/" in src:
            meta, body = strip_frontmatter((ROOT / src).read_text())
            principle = body.split("## Principle", 1)[-1].strip().splitlines()[0] if "## Principle" in body else ""
            entries.append({"kind": "pattern", "name": Path(src).stem, "summary": principle.strip(),
                            "tags": " · ".join(str(meta[k]) for k in ("constraint", "applies-to") if k in meta),
                            "link": "/" + dest.removesuffix(".md")})
        elif "/references/" in src:
            body = (ROOT / src).read_text()
            title = re.search(r"^# (.+)$", body, re.M)
            entries.append({"kind": "reference", "name": title.group(1).strip() if title else Path(src).stem,
                            "summary": first_paragraph(body), "tags": "", "link": "/" + dest.removesuffix(".md")})
    return sorted(entries, key=lambda e: (e["kind"], e["name"]))


CATALOG_PAGE = """<script setup>
import { ref, computed } from 'vue'
import { withBase } from 'vitepress'
import entries from './catalog.json'

const query = ref('')
const kind = ref('all')
const shown = computed(() => {
  const q = query.value.trim().toLowerCase()
  return entries.filter((e) => (kind.value === 'all' || e.kind === kind.value)
    && (!q || `${e.name} ${e.summary} ${e.tags}`.toLowerCase().includes(q)))
})
</script>

# Catalog

Every tool, decision pattern and reference in the skill, read from the shipped files. Type to filter by name,
summary or tag; without JavaScript the full list below is shown.

<div class="catalog-controls">
  <label>Filter <input v-model="query" type="search" placeholder="e.g. benchmark, invariant, cargo" /></label>
  <label>Kind
    <select v-model="kind">
      <option value="all">All</option>
      <option value="tool">Tools</option>
      <option value="pattern">Decision patterns</option>
      <option value="reference">References</option>
    </select>
  </label>
</div>

<p aria-live="polite"><strong>{{ shown.length }}</strong> of {{ entries.length }} entries</p>

<table>
  <thead><tr><th>Kind</th><th>Name</th><th>What it is</th><th>Tags</th></tr></thead>
  <tbody>
    <tr v-for="e in shown" :key="e.kind + e.name">
      <td>{{ e.kind }}</td>
      <td><a :href="withBase(e.link)">{{ e.name }}</a></td>
      <td>{{ e.summary }}</td>
      <td>{{ e.tags }}</td>
    </tr>
  </tbody>
</table>
"""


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

    sources: dict[str, str] = {dest: src for src, dest in PAGES.items()}
    sources.update({f"tools/{tool.stem}.md": tool.relative_to(REPO).as_posix() for tool in TOOLS})
    sources.update({p.relative_to(SITE / "content").as_posix(): p.relative_to(REPO).as_posix()
                    for p in (SITE / "content").rglob("*") if p.is_file()})

    def write(rel: str, text: str, src: str | None = None) -> None:
        if src and not text.lstrip().startswith("---"):
            english = sources.get(rel.removeprefix("zh-TW/")) if rel.startswith("zh-TW/") else None
            text += meta_line(src, rel, body=text, english_src=english)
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
        write(f"tools/{tool.stem}.md", tool_page(tool), tool.relative_to(REPO).as_posix())
    catalog = catalog_entries()
    write("catalog.json", json.dumps(catalog, ensure_ascii=False, indent=1))
    write("catalog.md", CATALOG_PAGE)
    write("getting-started/compatibility.md", compatibility_page(json.loads(COMPATIBILITY.read_text())),
          COMPATIBILITY.relative_to(REPO).as_posix())
    for p in sorted((SITE / "content").rglob("*")):
        if p.is_file():
            write(p.relative_to(SITE / "content").as_posix(), p.read_text(), p.relative_to(REPO).as_posix())
    # The language switcher links every page to the same path under /zh-TW/. Without a
    # translation that link is a 404, so each untranslated page gets a pointer to English.
    for rel in [w for w in written if w.endswith(".md") and not w.startswith("zh-TW/")]:
        if f"zh-TW/{rel}" not in written:
            url = "/" + rel.removesuffix(".md").removesuffix("index")
            write(f"zh-TW/{rel}", f"# 尚未翻譯\n\n這一頁目前只有英文版。 [Read the English page]({url})\n")
    return written


if __name__ == "__main__":
    files = stage()
    print(f"staged {len(files)} pages into {OUT.relative_to(ROOT)}")
    sys.exit(0)
