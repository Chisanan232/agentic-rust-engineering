# User documentation site

VitePress site built from the repository's existing public-safe Markdown. Nothing outside
the allowlist in `build_docs.py` is published.

    cd docs/site
    npm ci
    npm run build      # stages pages, then builds; a dead link fails the build
    npm run dev        # local preview with search and the dark-mode toggle

How it works: `build_docs.py` copies the allowlisted pages and the hand-written pages in
`content/` into `.staged/` (not committed), generates one page per utility from its script
header, rewrites links so a repository path that is not a published page becomes plain text,
and refuses to stage any page matching a private-content pattern (home paths, key blocks,
e-mail addresses). Add a page to the site by adding it to `PAGES` in a reviewed change.

Translations live in `content/zh-TW/`. A page without a translation links to the English page.

## Publishing (off until the owner acts)

The workflow `.github/workflows/docs.yml` builds on every change. It deploys to GitHub Pages
only when the repository variable `DOCS_DEPLOY` is `true`, and uses `DOCS_BASE` (for example
`/agentic-rust-engineering/`) as the site base path. GitHub Pages is not available on a
private repository without a paid plan, and the owner has not approved exposing this
repository, so no deployment exists. The missing owner action is to name a free, public,
docs-only target, enable Pages with source "GitHub Actions" there, and set the two variables.
