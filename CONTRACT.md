# 章法 · 叙事要素审校台 — 开发契约 (v1)

> Desktop app for writers/AI to configure narrative requirements, inspect articles against them, tag words with emotion/sentiment/word-class metadata, and export an AI-review prompt. All UI copy is Simplified Chinese. Offline, local-first (data in `%LOCALAPPDATA%\Zhangfa`, override with env `ZHANGFA_DATA_DIR`).

## Stack / layout

- Project root: `zhangfa`.
- Frontend: Vite + React 18 + TypeScript + plain CSS + `lucide-react`. Source `web/src`, build to `web/dist`. API base is same-origin `/api` (Vite dev proxies to `http://127.0.0.1:8787`).
- Backend: Python 3.12, standard library only. HTTP server (ThreadingHTTPServer) on `127.0.0.1`. Serves `web/dist` in production. Analysis is a deterministic local Chinese narrative engine.
- Launcher: `app.py` starts the server and opens Edge in app mode with a dedicated profile (fallback: default browser), waits, shuts down. No pywebview / no third-party Python runtime deps.
- Packaging: PyInstaller one-file exe, output `release/章法.exe` (or `Zhangfa.exe` + Chinese display name; keep an ASCII launcher if helpful) and README.

### File ownership (avoid write conflicts)

| Owner | Files |
|---|---|
| engine | `backend/engine.py`, `backend/lexicon_seed.py`, `backend/samples.py`, `backend/tests/test_engine.py` |
| backend | `backend/storage.py`, `backend/server.py`, `backend/__init__.py`, `backend/tests/test_server.py`, `app.py`, `build.ps1` |
| lead | `CONTRACT.md`, `README.md`, `web/package.json`, `web/vite.config.ts`, `web/tsconfig*.json`, `web/index.html`, `web/src/main.tsx`, `web/src/App.tsx`, `web/src/styles/*`, `web/src/lib/*`, `web/src/components/*`, `web/src/pages/History.tsx`, `web/src/pages/history.css`, `web/public/*`, `assets/*` |
| workbench | `web/src/pages/Workbench.tsx`, `web/src/pages/workbench.css` |
| lexicon | `web/src/pages/Lexicon.tsx`, `web/src/pages/lexicon.css` |
| report | `web/src/pages/Report.tsx`, `web/src/pages/report.css` |

Do not edit files outside your ownership. If a shared change is needed, tell the lead via message. Read `CONTRACT.md`, `web/src/lib/types.ts`, `web/src/lib/api.ts`, `web/src/styles/global.css`, and `web/src/App.tsx` before writing UI.

## Product surfaces

Top-level state-based navigation in `App.tsx` (no URL router): `workbench` (审校工作台), `report` (审校报告), `lexicon` (词库与标签 / 设置), `history` (历史记录).

1. **审校工作台**: left article editor + right requirements panel. Requirements: main dialogue characters (chips + add input), element switches & percentage sliders (dialogue is the base/remainder; narration/action/modality/scene can be toggled, their sliders hidden when off), and writing rules (纯对话模式, 角色名标注 + 句前/句后, 名字附加动作/形容词, 环境描写 synced with scene). Header actions: import `.txt`, load demo, start check. Autosave. After check -> navigate to report.
2. **审校报告**: score + verdict, target vs actual shares, character & dialogue rule checks, keyword/sentiment analysis, annotated article, issues/suggestions, copy AI prompt, export Markdown/JSON, back to edit.
3. **词库与标签**: sidebar tree (全部词条 / 情感词库 / 动作词库 / 情态词库 / 场景词库 / 词性分类 + child groups), right detail list with grouping/sorting/search/sentiment filter, collapsible groups, chips with × delete, add/edit, right-click entry context menu (edit, set sentiment, change tag, word class, body part, delete), right-click blank menu (add, sort, collapse/expand, restore), undo delete, restore built-in lexicon.
4. **历史记录**: list saved reports, open/delete; empty state. (Lead builds.)

## Shared TypeScript types (`web/src/lib/types.ts`)

```ts
export type Sentiment = 'positive' | 'negative' | 'neutral';
export type ElementKey = 'dialogue' | 'narration' | 'action' | 'modality' | 'scene';
export type EntryCategory = 'emotion' | 'action' | 'modality' | 'scene';
export type WordClass = '动词' | '形容词' | '副词' | '名词';
export type BodyPart = '面部' | '眼神' | '手部' | '躯干' | '全身' | '发声';
export type ModalityKind = '神态' | '语气' | '心理';
export type SceneKind = '天气' | '时间' | '空间' | '自然' | '氛围';
export type CheckStatus = 'pass' | 'warn' | 'fail';
export type IssueSeverity = 'error' | 'warning' | 'info';

export interface Character { id: string; name: string; }
export interface LexiconEntry {
  id: string; word: string; category: EntryCategory; sentiment: Sentiment; wordClass: WordClass;
  emotionTag?: string; bodyPart?: BodyPart; modalityKind?: ModalityKind; sceneKind?: SceneKind;
  builtin: boolean; note?: string;
}
export interface ProjectRules {
  pureDialogue: boolean;
  nameTag: boolean;
  namePosition: 'before' | 'after';
  attachAction: boolean;
  attachAdjective: boolean;
}
export interface ElementShares { dialogue: number; narration: number; action: number; modality: number; scene: number; }
export interface Project {
  title: string; chapterLabel: string; article: string; characters: Character[];
  toggles: { narration: boolean; action: boolean; modality: boolean; scene: boolean };
  shares: ElementShares; rules: ProjectRules; updatedAt?: string;
}
export interface ElementShareResult {
  key: ElementKey; label: string; enabled: boolean; target: number; actual: number; diff: number;
  status: CheckStatus; matchedChars: number; note?: string;
}
export interface CharacterResult {
  name: string; appearance: number; dialogueCount: number; found: boolean; status: CheckStatus; note: string;
}
export interface RuleCheck {
  key: string; label: string; enabled: boolean; status: CheckStatus; detail: string;
  passedCount?: number; totalCount?: number;
}
export interface Issue {
  id: string; severity: IssueSeverity; code: string; title: string; detail: string; suggestion: string;
  excerpt?: string; paragraphIndex?: number; start?: number; end?: number;
}
export interface AnnotationMark {
  start: number; end: number; word: string; category: EntryCategory; sentiment: Sentiment;
  label: string; wordClass: WordClass;
}
export interface AnnotationSpan {
  start: number; end: number; // offsets in paragraph text; spans partition the paragraph
  kind: ElementKey; marks: AnnotationMark[]; // mark offsets also relative to paragraph text
}
export interface AnnotatedParagraph { index: number; text: string; spans: AnnotationSpan[]; }
export interface DialogueLine {
  index: number; speaker: string | null; text: string; raw: string;
  paragraphIndex: number; start: number; end: number;
  namePosition: 'before' | 'after' | 'both' | 'none';
  attribution: string; attributionAction: boolean; attributionAdjective: boolean;
}
export interface TagWordStat {
  word: string; count: number; sentiment: Sentiment; wordClass: WordClass;
  category: EntryCategory; label?: string;
}
export interface TagCategoryStat {
  category: EntryCategory; label: string; hits: number; words: TagWordStat[];
}
export interface ReportStats {
  pass: number; warn: number; fail: number;
  sentiment: { positive: number; negative: number; neutral: number };
  totalHits: number; categoryHits: Record<EntryCategory, number>;
  dialogueCount: number; dialogueChars: number; nonDialogueChars: number;
}
export interface Report {
  id: string; createdAt: string; // ISO local time
  projectTitle: string; chapterLabel: string; articleSnapshot: string;
  score: number; verdict: 'excellent' | 'good' | 'needs_work' | 'off_track'; verdictLabel: string;
  summary: string;
  wordCount: number; paragraphCount: number;
  stats: ReportStats;
  shares: ElementShareResult[];
  characters: CharacterResult[];
  ruleChecks: RuleCheck[];
  issues: Issue[];
  tags: TagCategoryStat[];
  dialogueLines: DialogueLine[];
  paragraphs: AnnotatedParagraph[];
  strengths: string[];
  suggestions: string[];
  aiPrompt: string;
  markdown: string;
  meta: { engine: string; version: string; methodNote: string };
}
export interface ReportSummary {
  id: string; title: string; chapterLabel: string; createdAt: string; score: number;
  verdict: Report['verdict']; verdictLabel: string; wordCount: number;
  issueCount: number; excerpt: string;
}
export interface BootstrapData {
  project: Project; lexicon: LexiconEntry[]; reports: ReportSummary[];
  meta: { dataDir: string; lexiconCount: number; reportCount: number; version: string };
}
```

## Lexicon rules

- Built-in lexicon: **at least 170 entries**, high-quality contemporary Chinese narrative vocabulary, deduplicated by `(word, category)`. All entries have `sentiment` (positive/negative/neutral) **and** `wordClass` (动词/形容词/副词/名词).
- Categories:
  - `emotion` (≥55): emotion/feeling words; `emotionTag` one of built-in tags: 喜悦, 爱意, 期待, 平静 (positive-leaning); 愤怒, 悲伤, 恐惧, 厌恶, 愧疚, 焦虑 (negative); 惊讶, 怅然, 复杂 (neutral). Each word has sentiment; words may vary. `wordClass` usually 形容词/动词.
  - `action` (≥55): physical actions/gestures; `bodyPart` ∈ 面部, 眼神, 手部, 躯干, 全身, 发声. `wordClass` 动词 mostly.
  - `modality` (≥35): manner/tone/expression/psychology; `modalityKind` ∈ 神态, 语气, 心理; `wordClass` 形容词/副词/动词.
  - `scene` (≥35): environment/weather/time/place/ambience; `sceneKind` ∈ 天气, 时间, 空间, 自然, 氛围; `wordClass` 名词/形容词.
- Engine matching should prefer longer words when matches overlap. All words also belong to the POS view by `wordClass`.
- Built-in IDs stable strings (`em_001`, `act_001`, …). `builtin: true`; custom entries `builtin: false`.

## Engine contract (`backend/engine.py`)

`analyze(project: dict, lexicon: list[dict]) -> dict` returns the `Report` shape above (except `markdown` and `aiPrompt` ARE included too). Export `build_ai_prompt(report, project) -> str`, `build_markdown(report) -> str`, `normalize_project(project) -> dict`.

- **Dialogue detection**: Chinese quoted spans `“…”` / `「…」` (also straight `"…"`), multiple per paragraph; plus colon dialogue lines `角色名：内容` (no quote). Each is a `DialogueLine`. Attribution zone = same clause before opening quote (prefix) + after closing quote (suffix). Speaker = configured character name found in attribution zone; namePosition = before / after / both / none. `attributionAction`: any action-lexicon hit in attribution zone. `attributionAdjective`: any adjective-lexicon (`wordClass == 形容词`) hit in attribution zone. Default demo article uses quoted dialogue, name before quote.
- **Rules** (only return enabled checks in `ruleChecks`; all failures/warnings also become `issues`):
  - `pure_dialogue`: when `rules.pureDialogue`, effective toggles are all off, target dialogue=100; article must contain no non-dialogue prose (attribution consisting only of configured names + speech verbs like 说/道/问/答/喊/叫/低语/开口/回答 + punctuation is allowed). Otherwise fail.
  - `name_tag` (enabled when `rules.nameTag`): every dialogue line must have a recognized speaker name at `rules.namePosition` (`before` = name in prefix before quote; `after` = name in suffix after quote). Report passed/total; warn if pass rate ≥ 80%, fail below.
  - `attach_action` (enabled when `rules.nameTag && rules.attachAction`): fully compliant lines need an action word in attribution; warn if pass rate ≥ 80%, fail below.
  - `attach_adjective` (enabled when `rules.nameTag && rules.attachAdjective`): same for adjective words.
  - Character checks in `characters`: configured name appearance count; dialogueLine count; missing -> fail; appears but no dialogue -> warn; otherwise pass.
  - `toggles`/`shares`: unless pureDialogue, use shares for enabled elements (dialogue always); disabled elements have target 0 / not enabled. When all non-dialogue toggles off, dialogue target is 100. If shares are inconsistent, normalize so enabled targets sum to 100 (dialogue takes remainder; engine must be robust).
- **Share measurement** (documented method): every paragraph is partitioned into non-overlapping spans covering the full text: quoted dialogue content = `dialogue`; narrative clauses (split on Chinese/English sentence and clause punctuation `。！？!?；;，,、：:` + newline) classified by max count of action/modality/scene lexicon hits (ties: action > modality > scene), no hits = `narration`. Attribution outside quotes is included as narrative clauses. Per-element `matchedChars` = non-whitespace char count in its spans. `actual` = integer percentage of total non-whitespace chars, largest-remainder rounded so enabled spans sum to 100. `status`: target>0 & actual==0 -> fail; |diff|<=5 -> pass; |diff|<=12 -> warn; else fail. Include `note` like `目标 58% · 实测 61%`.
- **Tag hits**: scan entire article (all paragraphs, including dialogue) using lexicon; produce `tags` for all 4 categories (even zero hits? include categories with hits>0; include all for stable UI maybe categories with 0 too — yes include all 4 with words sorted by count desc), per-word counts and labels; `dialogueLines` includes actual; `paragraphs` annotated spans with marks clipped to spans (offsets relative to paragraph). Spans must partition paragraph text exactly and marks' offsets must be within paragraph.
- **Score** (0–100): combine enabled element ratios, character checks, dialogue format checks, pure dialogue rule; reasonable weighting favoring required elements and rule compliance. Missing required elements/characters and severe rule violations must lower score. Verdict thresholds: ≥88 excellent 优秀; ≥75 good 良好; ≥60 needs_work 待打磨; else off_track 未达标. `summary` 1–2 Chinese sentences.
- **Issues**: every fail/warn rule becomes an actionable issue with Chinese title/detail/suggestion and (where possible) excerpt/paragraphIndex/start/end. Sort errors first. `stats.pass/warn/fail` = counts over shares (enabled) + characters + ruleChecks. `strengths` 2–4 short Chinese bullets; `suggestions` 2–5 actionable bullets. `aiPrompt` = a well-structured Chinese prompt including role, target shares, rules, characters, measured stats, issues, detected tags, and the full article, asking another AI to re-check/repair without inventing facts. `markdown` = polished exportable review report (headings, tables, issues, tags, suggestions, article excerpt or full? include full article optional; reasonable length). `meta.methodNote` explains percentage method in one sentence.
- Empty/whitespace article: raise `ValueError('文章内容为空')`; server returns 400.

`backend/samples.py`: `default_project() -> dict`, `default_lexicon() -> list[dict]` (from lexicon_seed). Default demo article: literary Chinese, 800–1300 chars, title 《雾港来信》, chapter `第一章 · 潮声`, 2 main characters 林夏 & 周予 (both appear and speak), all 4 narrative elements present and richly tagged, mostly name-before dialogue, 1 deliberate small rule miss (e.g. one unnamed line / weak action attachment) so the report has a realistic warning. Choose default `shares` close to measured actual (e.g. dialogue ≈55–65%). Export helpers `build_demo_project()` as canonical; `default_project()` may alias. All sample fields follow `Project`.

## Backend API (`backend/server.py` + `storage.py`)

JSON UTF-8; errors `{ "error": "中文提示" }` with status 400/404/500. Bind 127.0.0.1. CORS `*` (OPTIONS 204) for Vite dev. Static: serve `web/dist`; `/` -> index.html; safe path traversal protection. `create_server(port=0, data_dir=None) -> (server, port)`; `python -m backend.server --port 8787 --data-dir ...`. Storage file `state.json` (atomic write via temp replace, utf-8, ensure_ascii=False), schema `{version, project, lexicon, reports: Report[]}` max 30 reports newest first. On first run seed demo + builtin lexicon. `ZHANGFA_DATA_DIR` override.

- `GET /api/health` -> `{ok:true, name:"章法", version:"1.0.0"}`
- `GET /api/bootstrap` -> `BootstrapData`
- `PUT /api/project` body Project -> `{project}` (validate basic shape, set updatedAt ISO; keep reports).
- `PUT /api/lexicon` body `{entries: LexiconEntry[]}` -> `{lexicon}` (validate entries, ensure unique ids, allowed enums, non-empty word; keep storage clean). Do NOT allow empty? allow empty but UI will confirm.
- `POST /api/lexicon/reset` -> `{lexicon: builtin}`.
- `POST /api/demo` -> `{project: demo}` (does not overwrite lexicon).
- `POST /api/check` body `{project: Project}` -> 400 on empty article; saves project, runs engine with stored lexicon, prepends report to history, returns `{report, project, reports}` (summaries).
- `GET /api/reports` -> `{reports: ReportSummary[]}`; `GET /api/reports/{id}` -> `{report}`; `DELETE /api/reports/{id}` -> `{ok:true, reports}`.
- `POST /api/export` body `{reportId, format?: 'md'|'json'}` -> writes `章法审校报告_<title>_<timestamp>.md/.json` in `data_dir/exports/`, returns `{path, filename}`.
- `POST /api/open-folder` body `{target?: 'exports'|'data'}` -> opens Explorer (best effort), `{ok:true, path}`.

`app.py`: resolve `web/dist` both in source and PyInstaller `_MEIPASS`; pick free port (or `--port`); start server thread; open Edge app window (`msedge.exe --app=URL --user-data-dir=... --window-size=1480,940 --no-first-run --no-default-browser-check`) and wait for it; `--no-window` for tests; `--data-dir`; env. Log to `data_dir/app.log` when bundled. `build.ps1`: uses bundled node/pnpm if on PATH or known DSH path, `pnpm install`, `pnpm build`, `pyinstaller` one-file `--noconsole --name 章法 --add-data web/dist;web/dist` (or robust spec), output in `release/`. Confirm exe launches.

## Visual design brief

- **Mood**: high-end Chinese editorial atelier / literary review desk; warm paper, ink-green, cinnabar accent, fine rules, generous spacing, exquisite typography. No generic SaaS purple, no neon, no dark-mode cliché. Light UI with dark ink-green sidebar.
- Tokens (lead defines in `web/src/styles/global.css`):
  - bg `#F3EEE5`, paper `#FBF8F2`, ink `#202822`, ink-soft `#4F5A52`, muted `#857F74`, line `#E3D9CA`, cinnabar `#BE4B33`, gold `#AD8A4F`, sage `#476E5D`, sidebar `#1E2823`.
  - Element colors: dialogue `#BE4B33`, narration `#5B665E`, action `#B17C32`, modality `#865B7A`, scene `#3E7C72`; soft backgrounds supplied as CSS vars (`--el-dialogue-soft`, etc.).
  - Sentiment: positive `#2F7D62`, negative `#B54A36`, neutral `#8A744A` + soft backgrounds.
  - Font stacks: display/headings serif (`"Source Han Serif SC Heavy"`, `"Source Han Serif SC"`, `"Noto Serif SC"`, `"STSong"`, `"SimSun"`, serif); UI/body sans (`"Noto Sans SC"`, `"Microsoft YaHei UI"`, `"Segoe UI"`, sans-serif). Numerals may use `"Georgia", "Times New Roman"` for editorial figures. All installed locally; do not depend on external network/CDN.
  - Card radius 18–22px, subtle 1px border + soft shadow; buttons height 38–42px, radius 12px; transitions 160ms; visible focus rings; custom scrollbars; subtle paper grain via CSS gradients allowed.
- Use `lucide-react` icons. Shared components in `web/src/components`: `Button`, `IconButton`, `Switch`, `Modal`, `ContextMenu`, `Toast`? Lead provides `ui.tsx` exports; agents may import from `../components/ui` (lead will create early). Page-specific styling lives in each page's CSS, using tokens.

## Testing / acceptance

- Engine tests: minimum 12 meaningful cases (dialogue extraction, attribution, name before/after, attach action/adjective, pure dialogue, ratios, character missing, sentiment/tag summary, annotated spans cover + marks within bounds, empty, demo report sanity, determinism/id stability).
- Backend tests: temp data dir; seed, project save, check, lexicon replace/reset, history, export, static serving, invalid input.
- Frontend: `pnpm build` passes with no TS errors; must be exercised in a real browser (Playwright/Edge) or CUA with screenshots of each page, no console errors, and all primary interactions verified.
- Every requested feature must be reachable in the UI and persist across reload.
