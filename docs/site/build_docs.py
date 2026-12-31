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
import math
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


BUILD_TIMING = "docs/evaluation/build-timing-record.md"


def parse_build_timing(text: str) -> dict:
    """Read the recorded samples from the build timing record and check its own summary against them."""
    sides = {}
    for name in ("baseline", "candidate"):
        row = re.search(rf"^\| {name} \| ([0-9., ]+) \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \|$", text, re.M)
        if not row:
            raise SystemExit(f"{BUILD_TIMING}: no samples row for {name}")
        samples = [float(x) for x in row.group(1).split(",")]
        low, mid, high = (float(row.group(i)) for i in (2, 3, 4))
        ordered = sorted(samples)
        median = ordered[len(ordered) // 2] if len(ordered) % 2 else sum(ordered[len(ordered) // 2 - 1:len(ordered) // 2 + 1]) / 2
        if (min(samples), max(samples)) != (low, high) or abs(median - mid) > 1e-9:
            raise SystemExit(f"{BUILD_TIMING}: the {name} summary does not match its samples")
        sides[name] = {"samples": samples, "min": low, "median": mid, "max": high}
    verdict = re.search(r'"verdict": "([A-Z_]+)"', text)
    reason = re.search(r"reason code `([a-z_]+)`", text)
    if not verdict or not reason:
        raise SystemExit(f"{BUILD_TIMING}: no verdict or reason code")
    return {"sides": sides, "verdict": verdict.group(1), "reason": reason.group(1)}


def ranges_overlap(sides: dict) -> bool:
    return sides["baseline"]["min"] <= sides["candidate"]["max"] and sides["candidate"]["min"] <= sides["baseline"]["max"]


def timing_svg(sides: dict) -> str:
    """A strip chart: one dot per sample, a bar for the min-max range, a tick for the median. Text-first, no scripts."""
    every = [v for s in sides.values() for v in s["samples"]]
    lo = math.floor((min(every) - 0.01) * 20) / 20
    hi = math.ceil((max(every) + 0.01) * 20) / 20
    left, right, width = 110, 610, 640
    x = lambda v: round(left + (v - lo) / (hi - lo) * (right - left), 1)
    relation = "overlap" if ranges_overlap(sides) else "do not overlap"
    parts = [f'<svg viewBox="0 0 {width} 250" role="img" aria-labelledby="bt-title bt-desc" xmlns="http://www.w3.org/2000/svg" '
             'style="max-width:100%;height:auto" font-family="inherit" font-size="13">',
             '<title id="bt-title">Cold build time per sample, baseline and candidate</title>',
             f'<desc id="bt-desc">{len(sides["baseline"]["samples"])} and {len(sides["candidate"]["samples"])} samples, in seconds. '
             f'The baseline ranges from {sides["baseline"]["min"]} to {sides["baseline"]["max"]}; the candidate from '
             f'{sides["candidate"]["min"]} to {sides["candidate"]["max"]}. The two ranges {relation}. '
             'The table below lists every value.</desc>']
    steps = round((hi - lo) / 0.05)
    for i in range(steps + 1):
        tick = lo + i * 0.05
        parts.append(f'<line x1="{x(tick)}" y1="40" x2="{x(tick)}" y2="190" stroke="currentColor" opacity="0.15"/>')
        parts.append(f'<text x="{x(tick)}" y="210" text-anchor="middle" fill="currentColor">{tick:.2f}</text>')
    parts.append(f'<text x="{(left + right) // 2}" y="236" text-anchor="middle" fill="currentColor">seconds (cold build, lower is faster)</text>')
    for name, y, shape in (("baseline", 85, "circle"), ("candidate", 150, "diamond")):
        side = sides[name]
        parts.append(f'<text x="8" y="{y + 4}" fill="currentColor">{name}</text>')
        parts.append(f'<rect x="{x(side["min"])}" y="{y - 14}" width="{round(x(side["max"]) - x(side["min"]), 1)}" height="28" '
                     'fill="currentColor" opacity="0.12"/>')
        parts.append(f'<line x1="{x(side["median"])}" y1="{y - 20}" x2="{x(side["median"])}" y2="{y + 20}" stroke="currentColor" stroke-width="2"/>')
        for v in side["samples"]:
            cx = x(v)
            if shape == "circle":
                parts.append(f'<circle cx="{cx}" cy="{y}" r="4.5" fill="var(--vp-c-brand-1)"/>')
            else:
                parts.append(f'<path d="M{cx} {y - 6} L{cx + 6} {y} L{cx} {y + 6} L{cx - 6} {y} Z" fill="var(--vp-c-text-2)"/>')
    parts.append("</svg>")
    return "\n".join(parts)


def build_timing_page(text: str, record_commit: str | None) -> str:
    data = parse_build_timing(text)
    sides = data["sides"]
    rows = "\n".join(
        f"| {n} | {', '.join(f'{v:.3f}' for v in s['samples'])} | {s['min']:.3f} | {s['median']:.3f} | {s['max']:.3f} |"
        for n, s in sides.items())
    revision = f"`{record_commit}`" if record_commit else "not available in this build (no git history)"
    lower = sides["candidate"]["median"] < sides["baseline"]["median"]
    if data["verdict"] == "INCONCLUSIVE":
        verdict_note = (f"The candidate's median is {'lower' if lower else 'not lower'}, but the two ranges "
                        f"{'overlap' if ranges_overlap(sides) else 'do not overlap'}, and the tool never decides on the median. "
                        "No improvement is claimed.")
    else:
        verdict_note = "Read the reason code and the data above; this page makes no claim beyond the tool's verdict."
    return f"""# Build timing: one synthetic crate

Status: pre-release. This is the only timing measurement ARE has, taken once on one machine. It measures a code change
under one tool. It is not a measurement of ARE's guidance and not an agent result.

<figure>

{timing_svg(sides)}

<figcaption>Each marker is one cold build. Circles are the baseline, diamonds the candidate; the shaded bar is the
min to max range and the vertical line is the median.</figcaption>
</figure>

## Data

All values are seconds. They are read from the project's own record, and the build fails if the record's summary does not
match its samples.

| Side | Samples | Min | Median | Max |
|---|---|---|---|---|
{rows}

## Verdict

`compare_benchmarks.py` reported **{data['verdict']}** with reason code `{data['reason']}`. {verdict_note}

## Method

- Crate `bloat-demo`: the baseline is one generic function instantiated for 8 numeric types; the candidate is one
  non-generic function called 8 times with the same numbers. Both print the same value.
- Each sample is one cold `cargo build --offline --locked -j1` in the `dev` profile with a fresh, empty target directory,
  timed by a wall clock around the process. One warm-up pair was discarded, then 7 samples per side, alternating which side
  ran first.
- To repeat it: run the build on a crate of your own the same way and compare the two sample lists with
  `compare_benchmarks.py` ([tool page](/tools/compare_benchmarks)). The original crate and raw records are kept outside this
  repository, so this exact run cannot be repeated from here.

## Environment and revision

- Executed 2026-12-25 on macOS arm64 (Apple M3 Max, 16 cores, 128 GiB), rustc and cargo 1.99.1.
- Record last changed in commit {revision}. The revision of ARE used to run the script is not stated in the record, so it is
  `NOT_VERIFIED`.

## Limits

- The host was shared with other work: the load average was about 80 on 16 cores. A quiet-host rerun was not done.
- One tiny crate, one profile, one target, cold builds only, 7 samples. Nothing here applies to incremental or release
  builds, larger crates, linker time, runtime speed or binary size.
- A single result does not establish a comparison. See [Benchmarks and honest limits](/benchmarks-and-limits) for
  everything that was never run.

Source record: [build-timing-record.md]({REPO_URL}/blob/main/{BUILD_TIMING}).
"""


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
    record_commit = (git("log", "-1", "--format=%h", "--", BUILD_TIMING) or "").strip() if history_is_complete() else None
    write("benchmarks/build-timing.md", build_timing_page((ROOT / BUILD_TIMING).read_text(), record_commit or None))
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
