import { defineConfig } from 'vitepress'
import versions from '../versions.json'

// BASE is set by the deploy workflow (for a project page it is /<repo>/); local builds use /.
const base = process.env.DOCS_BASE ?? '/'

// One entry for the development line, then one per real release (see versions.json; none yet).
const versionNav = (zh: boolean) => ({
  text: zh ? versions.next.label_zh : versions.next.label,
  items: [
    { text: zh ? versions.next.label_zh : versions.next.label, link: zh ? '/zh-TW/versions' : '/versions' },
    ...versions.released.map((v: { label: string; link: string }) => ({ text: v.label, link: v.link })),
    { text: zh ? '所有版本' : 'All versions', link: zh ? '/zh-TW/versions' : '/versions' },
  ],
})

const patterns = [
  'verify-empty-test-selection', 'separate-tool-failure-from-pass', 'read-diagnostics-by-level',
  'redact-before-storing-output', 'retry-only-with-a-changed-cause', 'scope-iteration-verification-to-impact',
  'verify-against-the-locked-dependency-set', 'widen-verification-on-feature-doc-or-abi-change',
  'infer-archetype-only-from-evidence', 'compare-candidates-by-constraint-then-dominance',
  'profile-before-optimizing', 'accept-no-optimization-when-within-spread',
]
const tools = [
  'discover_context', 'impact_scope', 'test_receipt', 'cargo_diagnostics', 'cargo_tree_reader',
  'cargo_timings_reader', 'evidence_applicability', 'compare_benchmarks', 'artifact_accounting', 'admission_preflight',
]
const recipes = ['library', 'binary', 'service-daemon', 'ffi', 'ffi-unwind', 'embedded', 'wasm', 'data-race', 'overflow-profile', 'before-after', 'no-change']
const refs = [
  'verification-planning', 'context-discovery', 'tradeoffs', 'architecture-api-compatibility', 'idiomatic-decisions',
  'performance', 'runtime-memory', 'advanced-optimization', 'compiler-internals', 'collaboration',
]

const cap = (s: string) => s.replace(/-/g, ' ')
const items = (dir: string, names: string[]) => names.map((n) => ({ text: cap(n), link: `${dir}/${n}` }))

const sidebarEn = [
  { text: 'Get started', items: [
    { text: 'Quickstart', link: '/getting-started/quickstart' },
    { text: 'Choose your install', link: '/getting-started/choose-your-install' },
    { text: 'Tutorial: three checks in five minutes', link: '/guides/tutorial' },
    { text: 'Use cases by project type', link: '/guides/use-cases' },
    { text: 'Compatibility matrix', link: '/getting-started/compatibility' },
    { text: 'Codex install check', link: '/getting-started/codex-install-check' },
    { text: 'Adopting in an organization', link: '/guides/adopting' } ] },
  { text: 'The skill', items: [
    { text: 'Overview', link: '/skill/overview' },
    { text: 'How it works', link: '/skill/how-it-works' },
    { text: 'References', collapsed: true, items: items('/skill/references', refs) },
    { text: 'Decision patterns (30)', collapsed: true, items: [
      ...items('/skill/patterns', patterns),
      { text: 'All other patterns: see the search', link: '/skill/patterns/miri-evidence-is-not-soundness' } ] } ] },
  { text: 'Tools', items: [{ text: 'All tools', link: '/tools/' }, ...items('/tools', tools)] },
  { text: 'Recipes', items: [{ text: 'Overview', link: '/recipes/' }, ...items('/recipes', recipes)] },
  { text: 'Trust', items: [
    { text: 'Benchmarks and limits', link: '/benchmarks-and-limits' },
    { text: 'Build timing chart', link: '/benchmarks/build-timing' },
    { text: 'Security and privacy', link: '/security-and-privacy' },
    { text: 'Troubleshooting', link: '/troubleshooting' },
    { text: 'Policies and versioning', link: '/policies-and-versioning' },
    { text: 'Versions', link: '/versions' } ] },
]

const sidebarZh = [
  { text: '開始使用', items: [{ text: '快速開始', link: '/zh-TW/getting-started/quickstart' }] },
  { text: '信任', items: [
    { text: '效能數據與限制', link: '/zh-TW/benchmarks-and-limits' },
    { text: '安全與隱私', link: '/zh-TW/security-and-privacy' } ] },
  { text: '其餘內容（English）', items: [
    { text: 'Skill overview', link: '/skill/overview' },
    { text: 'Tools', link: '/tools/' },
    { text: 'Recipes', link: '/recipes/' },
    { text: 'Troubleshooting', link: '/troubleshooting' },
    { text: 'Versions', link: '/versions' } ] },
]

export default defineConfig({
  title: 'Agentic Rust Engineering',
  description: 'Evidence-driven Rust engineering skill and optional utilities for coding agents.',
  srcDir: '.staged',
  base,
  cleanUrls: true,
  // Pages serves the site under the repository path, so the host carries the base.
  sitemap: { hostname: `https://chisanan232.github.io${base}` },
  appearance: true, // follows the system setting; the toggle is in the navigation bar
  lastUpdated: false,
  // Dead links fail the build (VitePress default); keep it explicit.
  ignoreDeadLinks: false,
  themeConfig: {
    search: {
      provider: 'local',
      options: {
        locales: {
          'zh-TW': {
            translations: {
              button: { buttonText: '搜尋', buttonAriaLabel: '搜尋' },
              modal: {
                noResultsText: '找不到結果',
                resetButtonTitle: '清除',
                footer: { selectText: '選擇', navigateText: '切換', closeText: '關閉' },
              },
            },
          },
        },
      },
    },
    outline: [2, 3],
    footer: { message: 'Pre-release. Effect on agent quality is NOT_RUN.', copyright: 'Apache-2.0' },
  },
  locales: {
    root: {
      label: 'English', lang: 'en',
      themeConfig: {
        nav: [
          { text: 'Quickstart', link: '/getting-started/quickstart' },
          { text: 'Catalog', link: '/catalog' },
          { text: 'Tools', link: '/tools/' },
          { text: 'Limits', link: '/benchmarks-and-limits' },
          versionNav(false),
        ],
        sidebar: sidebarEn,
      },
    },
    'zh-TW': {
      label: '繁體中文', lang: 'zh-TW', link: '/zh-TW/',
      themeConfig: {
        nav: [
          { text: '快速開始', link: '/zh-TW/getting-started/quickstart' },
          { text: '限制', link: '/zh-TW/benchmarks-and-limits' },
          versionNav(true),
        ],
        sidebar: sidebarZh,
        outlineTitle: '本頁內容', darkModeSwitchLabel: '外觀', returnToTopLabel: '回到頂端',
        sidebarMenuLabel: '選單', langMenuLabel: '語言',
      },
    },
  },
})
