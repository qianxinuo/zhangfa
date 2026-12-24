import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, ReactNode } from 'react';
import {
  Archive,
  ArrowLeft,
  ArrowUp,
  BadgeCheck,
  BookOpen,
  BookOpenText,
  Bot,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  CircleAlert,
  CircleCheck,
  CircleX,
  Clock3,
  Copy,
  Feather,
  FileJson,
  FileText,
  Gauge,
  Heart,
  Highlighter,
  History,
  Info,
  Languages,
  Lightbulb,
  ListChecks,
  ListTree,
  MessageSquareText,
  PenLine,
  Pilcrow,
  Printer,
  Quote,
  Repeat2,
  Scale,
  ScanText,
  ScrollText,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  Users,
} from 'lucide-react';
import { useApp } from '../lib/app-context';
import { api } from '../lib/api';
import {
  CATEGORIES,
  CATEGORY_MAP,
  ELEMENTS,
  ELEMENT_MAP,
  OPENING_ANCHORS,
  OPENING_ANCHOR_MAP,
  POLARITIES,
  POLARITY_MAP,
  SEVERITY_META,
  SENTIMENTS,
  SENTIMENT_MAP,
  SPEECH_ACTS,
  VERDICT_LABELS,
  VERDICT_TONE,
  WORD_CLASSES,
} from '../lib/constants';
import type {
  AnnotatedParagraph,
  AnnotationMark,
  AnnotationSpan,
  CheckStatus,
  DiversityLineInfo,
  DiversityPatternStat,
  DiversityViolation,
  ElementKey,
  ElementShareResult,
  EntryCategory,
  FacetCatalog,
  FacetContextItem,
  FacetEntry,
  FacetPhraseItem,
  FacetReport,
  FacetStatRow,
  FacetVector,
  Issue,
  IssueSeverity,
  OpeningAnchor,
  Polarity,
  PolarityBucket,
  PolarityCheckResult,
  PolarityProfile,
  PolarityShareRow,
  PolarityWordStat,
  Report,
  ReportStats,
  ReportSummary,
  SentenceDiversityResult,
  Sentiment,
  SpeechAct,
  TagCategoryStat,
  TagWordStat,
  WordClass,
} from '../lib/types';
import { Badge, Button, EmptyState, Notice, Spinner } from '../components/ui';
import type { BadgeTone } from '../components/ui';
import { clamp, cn, formatDateTime } from '../lib/utils';
import './report.css';
import TaxonomyReportSection from './TaxonomyReportSection';
import WorkbenchReportSection from './WorkbenchReportSection';
import type { WbWorkbench } from './WorkbenchReportSection';

type Verdict = Report['verdict'];

/* ------------------------------------------------------------------ */
/* Constants & small helpers                                           */
/* ------------------------------------------------------------------ */

const SECTIONS = [
  { id: 'report-overview', label: '总评' },
  { id: 'report-workbench', label: '工作台对照' },
  { id: 'report-balance', label: '配比对照' },
  { id: 'report-language', label: '语言校验' },
  { id: 'report-polarity', label: '角色与场景倾向' },
  { id: 'report-rules', label: '角色与规则' },
  { id: 'report-tags', label: '标签与极性' },
  { id: 'report-facets', label: '多维标签' },
  { id: 'report-annotations', label: '标注正文' },
  { id: 'report-issues', label: '问题与建议' },
  { id: 'report-prompt', label: 'AI 提示词' },
] as const;

type SectionId = (typeof SECTIONS)[number]['id'];
// v1.6 起，报告只导航到不依赖旧七库/五级极性的章节。
const V16_SECTION_IDS = new Set<SectionId>([
  'report-overview', 'report-workbench', 'report-language', 'report-facets', 'report-annotations', 'report-issues', 'report-prompt',
]);
type ExportFormat = 'md' | 'json';
type IssueFilter = 'all' | IssueSeverity;

const VERDICT_COPY: Record<Verdict, { headline: string; ornament: string }> = {
  author_aligned: { headline: '贴近预期，仍可精修', ornament: '合' },
  author_close: { headline: '与约定尚有偏差', ornament: '差' },
  author_apart: { headline: '离你的预期还有距离', ornament: '偏' },
  author_unset: { headline: '尚未设尺，先立目标', ornament: '空' },
  excellent: { headline: '章法老到，笔力可观', ornament: '优' },
  good: { headline: '骨架已立，尚可精进', ornament: '良' },
  needs_work: { headline: '章法初具，仍需打磨', ornament: '磨' },
  off_track: { headline: '偏离章法，重理骨架', ornament: '改' },
};

const VERDICT_EN: Record<Verdict, string> = {
  author_aligned: 'ALIGNED WITH YOUR TARGETS',
  author_close: 'SLIGHTLY OFF YOUR TARGETS',
  author_apart: 'APART FROM YOUR TARGETS',
  author_unset: 'NO TARGET SET',
  excellent: 'EXCELLENT',
  good: 'GOOD',
  needs_work: 'NEEDS WORK',
  off_track: 'OFF TRACK',
};

interface StatusMeta {
  label: string;
  tone: BadgeTone;
  Icon: typeof CircleCheck;
}

const STATUS_META: Record<CheckStatus, StatusMeta> = {
  pass: { label: '通过', tone: 'positive', Icon: CircleCheck },
  warn: { label: '提醒', tone: 'warning', Icon: TriangleAlert },
  fail: { label: '未通过', tone: 'danger', Icon: CircleX },
};

const SHARE_STATUS: Record<CheckStatus, { label: string; tone: BadgeTone }> = {
  pass: { label: '达标', tone: 'positive' },
  warn: { label: '略偏', tone: 'warning' },
  fail: { label: '未达标', tone: 'danger' },
};

const ISSUE_SEVERITY_ORDER: Record<IssueSeverity, number> = { error: 0, warning: 1, info: 2 };

/* Polarity (5 levels) is the v3 vocabulary; three buckets stay as the goal ledger. */
type PolarityTendencyKey = 'positive' | 'negative' | 'neutral' | 'none';

const TENDENCY_META: Record<
  PolarityTendencyKey,
  { label: string; hint: string; color: string; soft: string }
> = {
  positive: {
    label: '偏正',
    hint: '正面 − 负面 ≥ +10 个百分点',
    color: 'var(--pol-strong-positive)',
    soft: 'var(--pol-strong-positive-soft)',
  },
  negative: {
    label: '偏负',
    hint: '正面 − 负面 ≤ −10 个百分点',
    color: 'var(--pol-strong-negative)',
    soft: 'var(--pol-strong-negative-soft)',
  },
  neutral: {
    label: '中性',
    hint: '正负相差不足 10 个百分点',
    color: 'var(--pol-neutral)',
    soft: 'var(--pol-neutral-soft)',
  },
  none: {
    label: '暂无倾向',
    hint: '本组还没有带极性的命中，暂不着色',
    color: 'var(--faint)',
    soft: 'var(--paper-warm)',
  },
};

const POLARITY_STATUS: Record<CheckStatus, { label: string; tone: BadgeTone }> = {
  pass: { label: '达标', tone: 'positive' },
  warn: { label: '略偏', tone: 'warning' },
  fail: { label: '未达标', tone: 'danger' },
};

const BUCKET_ORDER: PolarityBucket[] = ['positive', 'neutral', 'negative'];

const SPEECH_ACT_CLASS: Record<SpeechAct, string> = {
  疑问: 'question',
  肯定: 'affirm',
  否定: 'deny',
  感叹: 'exclaim',
};

const SPEECH_ACT_SOURCE_LABEL: Record<string, string> = {
  verb: '据言说动词',
  punctuation: '据句末标点',
  default: '默认语气',
};

/* v4：句首锚点（人物名 / 代词 / 引号 / 其他）与「通过 / 提醒 / 未通过」分档。 */
const OPENING_ANCHOR_KEYS: OpeningAnchor[] = ['character', 'pronoun', 'quoted', 'other'];

function isOpeningAnchor(value: unknown): value is OpeningAnchor {
  return typeof value === 'string' && (OPENING_ANCHOR_KEYS as string[]).includes(value);
}

const POLARITY_VERDICT: Record<CheckStatus, { label: string; tone: BadgeTone }> = {
  pass: { label: '通过', tone: 'positive' },
  warn: { label: '提醒', tone: 'warning' },
  fail: { label: '未通过', tone: 'danger' },
};

/** v4：从原始段落/对白行中读取 opening 三字段；缺字段或非法值时返回空，绝不伪造。 */
function readOpeningMeta(raw: Record<string, unknown> | null): {
  anchor: OpeningAnchor | '';
  label: string;
  word: string;
} {
  if (!raw) return { anchor: '', label: '', word: '' };
  const anchor = isOpeningAnchor(raw.openingAnchor) ? raw.openingAnchor : '';
  const label = text(raw.openingLabel).trim() || (anchor ? OPENING_ANCHOR_MAP[anchor].label : '');
  return { anchor, label, word: text(raw.openingWord).trim() };
}

/* Language checks: defaults used for older reports and partial payloads. */
const EUROPEANIZED_PATTERN_ORDER = [
  'long_attributive',
  'de_chain',
  'dang_shi',
  'empty_verb',
  'zhi_yi',
] as const;

type EuropeanizedPatternKey = (typeof EUROPEANIZED_PATTERN_ORDER)[number];

const EUROPEANIZED_PATTERN_FALLBACK: Record<
  EuropeanizedPatternKey,
  { label: string; description: string; suggestion: string }
> = {
  long_attributive: {
    label: '长定语前置',
    description: '名词前叠了多层修饰语，定语拖得太长，中心语迟迟不出现。',
    suggestion: '把长定语拆成短句，先说中心语，再补修饰；能省的“的”就省。',
  },
  de_chain: {
    label: '“的 / 得 / 地”连用',
    description: '一句话里“的 / 得 / 地”反复出现，节奏发黏，读起来费力。',
    suggestion: '删掉可有可无的“的”，把一部分定语改成短句或主谓结构。',
  },
  dang_shi: {
    label: '“当……时”',
    description: '“当……的时候 / 当……时”是英语 when 从句的直译腔。',
    suggestion: '改成“……时”“……之后”“一面……一面……”，或按动作先后直接写。',
  },
  empty_verb: {
    label: '万能动词 + 抽象名词',
    description: '“进行 / 作出 / 加以 / 给以 + 抽象名词”，把本来有力的动词稀释成了名词。',
    suggestion: '把抽象名词还原成动词：“进行讨论”改成“讨论”，“作出决定”改成“决定”。',
  },
  zhi_yi: {
    label: '“……之一”',
    description: '“最……之一 / ……之一”是英语 one of the... 的常见直译。',
    suggestion: '改成“……中很……的一个”，或直接去掉“之一”，把话说得更肯定。',
  },
};

const DEFAULT_EUROPEANIZED_METHOD_NOTE =
  '以上为启发式句式检测：命中的是可疑的欧化句式，需人工复核，不替代语法分析；段落与偏移可定位到原文。';

const DEFAULT_INFORMAL_NOTE: Record<'allowed' | 'strict', string> = {
  allowed:
    '已允许非正式表达：可以省略主语、使用语气词与口头禅、结构适度松散，欧化句式仅作提示、不计分；但对话要素、角色名、纯对话等硬规则仍照常检查。',
  strict:
    '当前按正式书面语口径审校：语气词、口头禅、省略主语等口语痕迹会作提示，可在工作台开启“允许非正式表达”。',
};

const REP_PANEL_STATUS: Record<CheckStatus, { label: string; tone: BadgeTone }> = {
  pass: { label: '未超限', tone: 'positive' },
  warn: { label: '有超限', tone: 'warning' },
  fail: { label: '未通过', tone: 'danger' },
};

function num(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function int(value: unknown, fallback = 0): number {
  return Math.round(num(value, fallback));
}

function count(value: unknown, fallback = 0): number {
  return Math.max(0, int(value, fallback));
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of value) {
    if (typeof item !== 'string') continue;
    const clean = item.trim();
    if (!clean || seen.has(clean)) continue;
    seen.add(clean);
    out.push(clean);
  }
  return out;
}

function isVerdict(value: unknown): value is Verdict {
  return (
    value === 'author_aligned' ||
    value === 'author_close' ||
    value === 'author_apart' ||
    value === 'author_unset' ||
    value === 'excellent' ||
    value === 'good' ||
    value === 'needs_work' ||
    value === 'off_track'
  );
}

function isSentiment(value: unknown): value is Sentiment {
  return value === 'positive' || value === 'negative' || value === 'neutral';
}

function isPolarity(value: unknown): value is Polarity {
  return typeof value === 'string' && POLARITIES.some((item) => item.key === value);
}

function isPolarityBucket(value: unknown): value is PolarityBucket {
  return value === 'positive' || value === 'neutral' || value === 'negative';
}

function isSpeechAct(value: unknown): value is SpeechAct {
  return typeof value === 'string' && (SPEECH_ACTS as string[]).includes(value);
}

function isTendency(value: unknown): value is PolarityTendencyKey {
  return value === 'positive' || value === 'negative' || value === 'neutral' || value === 'none';
}

/** 旧报告只有 3 级 sentiment；按契约映射到 5 级：正→弱正、负→弱负、中→中性。 */
function polarityFromSentiment(value: unknown): Polarity | null {
  if (value === 'positive') return 'weak_positive';
  if (value === 'negative') return 'weak_negative';
  if (value === 'neutral') return 'neutral';
  return null;
}

function emptyPolarityCounts(): Record<Polarity, number> {
  return {
    strong_positive: 0,
    weak_positive: 0,
    neutral: 0,
    weak_negative: 0,
    strong_negative: 0,
  };
}

function emptyBucketRecord(): Record<PolarityBucket, number> {
  return { positive: 0, neutral: 0, negative: 0 };
}

function deriveBucketStatus(actual: number, target: number, diff: number): CheckStatus {
  if (target > 0 && actual <= 0) return 'fail';
  const gap = Math.abs(diff);
  if (gap <= 5) return 'pass';
  if (gap <= 12) return 'warn';
  return 'fail';
}

function isElementKey(value: unknown): value is ElementKey {
  return ELEMENTS.some((element) => element.key === value);
}

function isCategory(value: unknown): value is EntryCategory {
  return CATEGORIES.some((category) => category.key === value);
}

function isWordClass(value: unknown): value is WordClass {
  return WORD_CLASSES.some((wordClass) => wordClass === value);
}

function isCheckStatus(value: unknown): value is CheckStatus {
  return value === 'pass' || value === 'warn' || value === 'fail';
}

function isSeverity(value: unknown): value is IssueSeverity {
  return value === 'error' || value === 'warning' || value === 'info';
}

function resolveVerdict(value: unknown, score: number): Verdict {
  if (isVerdict(value)) return value;
  if (score >= 88) return 'excellent';
  if (score >= 75) return 'good';
  if (score >= 60) return 'needs_work';
  return 'off_track';
}

function fmtInt(value: number): string {
  return Math.round(num(value, 0)).toLocaleString('zh-CN');
}

function fmtPct(value: number): string {
  const safe = clamp(num(value, 0), 0, 100);
  const rounded = Math.round(safe * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

function fmtAbs(value: number): string {
  const rounded = Math.round(Math.abs(num(value, 0)) * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

/** 当前引擎版本的回退值：仅当 bootstrap.meta.engineVersion 暂缺时使用；后端就绪后以 meta 为准。 */
const FALLBACK_ENGINE_VERSION = '4.5.0';

/**
 * 档案编号展示格式：rep_20261221_213721_3465ea → REP-20261221-3465EA。
 * 保留生成日期与完整短码，不再把 id 截成 ``REP20261``；无法识别的 id 原样大写展示。
 */
function formatReportSerial(rawId: unknown): { display: string; raw: string } {
  const raw = text(rawId).trim();
  if (!raw) return { display: '', raw: '' };
  const matched = /^rep[_-]?(\d{8})[_-]?(\d{6})?[_-]?([0-9a-z]+)$/i.exec(raw);
  if (!matched) return { display: raw.toUpperCase(), raw };
  const [, date, , suffix] = matched;
  return {
    display: suffix ? `REP-${date}-${suffix.toUpperCase()}` : `REP-${date}`,
    raw,
  };
}

/* ------------------------------------------------------------------ */
/* Normalised report data                                              */
/* ------------------------------------------------------------------ */

interface NormalizedShare {
  key: ElementKey;
  label: string;
  shortLabel: string;
  hint: string;
  color: string;
  soft: string;
  enabled: boolean;
  target: number;
  actual: number;
  diff: number;
  status: CheckStatus;
  matchedChars: number;
  /** 词库命中字数；旧报告未记录时为 null。 */
  hitWordChars: number | null;
  note: string;
}

interface NormalizedCharacter {
  key: string;
  name: string;
  appearance: number;
  dialogueCount: number;
  found: boolean;
  status: CheckStatus;
  note: string;
}

interface NormalizedRule {
  key: string;
  label: string;
  enabled: boolean;
  status: CheckStatus;
  detail: string;
  passedCount: number | null;
  totalCount: number | null;
  order: number;
}

interface IssueLocation {
  position: number;
  matchedBy: 'index' | 'excerpt';
}

interface NormalizedIssue {
  no: number;
  key: string;
  severity: IssueSeverity;
  code: string;
  title: string;
  detail: string;
  suggestion: string;
  excerpt: string;
  location: IssueLocation | null;
  order: number;
}

/** `modality` only appears in legacy v1/v2 reports; it is kept so old tags still render. */
type TagKey = EntryCategory | 'modality';

interface NormalizedTagGroup {
  key: TagKey;
  label: string;
  english: string;
  description: string;
  color: string;
  soft: string;
  hits: number;
  words: TagWordStat[];
  available: boolean;
  legacyOnly: boolean;
  polarityBearing: boolean;
}

interface NormalizedSentimentCheckRow {
  key: Sentiment;
  label: string;
  enabled: boolean;
  target: number;
  actual: number;
  diff: number;
  count: number;
  inside: boolean;
  status: CheckStatus;
  note: string;
}

interface NormalizedSentimentCheck {
  available: boolean;
  rows: NormalizedSentimentCheckRow[];
  countedHits: number;
  totalHits: number;
  status: CheckStatus;
  detail: string;
}

interface NormalizedRepetitionScope {
  wordClass: WordClass;
  totalHits: number;
  evaluated: boolean;
}

interface NormalizedRepetitionShareItem {
  key: string;
  word: string;
  category: EntryCategory | null;
  wordClass: WordClass | null;
  count: number;
  categoryHits: number;
  share: number;
  over: boolean;
  alternatives: string[];
}

interface NormalizedRepetitionShare {
  available: boolean;
  enabled: boolean;
  limit: number;
  status: CheckStatus;
  items: NormalizedRepetitionShareItem[];
  scopes: NormalizedRepetitionScope[];
  detail: string;
}

interface NormalizedRepetitionCountItem {
  key: string;
  word: string;
  category: EntryCategory | null;
  wordClass: WordClass | null;
  count: number;
  over: boolean;
  alternatives: string[];
}

interface NormalizedRepetitionCount {
  available: boolean;
  enabled: boolean;
  limit: number;
  minWordLength: number;
  status: CheckStatus;
  items: NormalizedRepetitionCountItem[];
  overCount: number;
  detail: string;
}

interface NormalizedRepetition {
  share: NormalizedRepetitionShare;
  count: NormalizedRepetitionCount;
}

interface NormalizedOccurrence {
  paragraphIndex: number;
  start: number;
  end: number;
  text: string;
  note: string;
}

interface NormalizedEuropeanizedPattern {
  key: string;
  label: string;
  description: string;
  status: CheckStatus;
  count: number;
  occurrences: NormalizedOccurrence[];
  suggestion: string;
}

interface NormalizedEuropeanized {
  available: boolean;
  enabled: boolean;
  penalized: boolean;
  status: CheckStatus;
  total: number;
  patterns: NormalizedEuropeanizedPattern[];
  detail: string;
  methodNote: string;
}

interface NormalizedInformalFeature {
  key: string;
  label: string;
  count: number;
  examples: string[];
}

interface NormalizedInformal {
  available: boolean;
  enabled: boolean;
  status: 'allowed' | 'strict';
  note: string;
  features: NormalizedInformalFeature[];
  suggestions: string[];
}

interface NormalizedPolarityProfile {
  key: string;
  kind: 'character' | 'scene';
  name: string;
  enabled: boolean;
  totalHits: number;
  counts: Record<Polarity, number>;
  buckets: Record<PolarityBucket, number>;
  actual: Record<PolarityBucket, number>;
  target: Record<PolarityBucket, number>;
  diff: Record<PolarityBucket, number>;
  rows: PolarityShareRow[];
  dominant: Polarity | null;
  tendency: PolarityTendencyKey;
  tendencyLabel: string;
  status: CheckStatus;
  topWords: PolarityWordStat[];
  source: { dialogue: number; attribution: number; narration: number };
  paragraphIndexes: number[];
  excerpt: string;
  detail: string;
}

interface NormalizedPolarityCheck {
  available: boolean;
  enabled: boolean;
  status: CheckStatus;
  characterEnabled: boolean;
  sceneEnabled: boolean;
  characters: NormalizedPolarityProfile[];
  scenes: NormalizedPolarityProfile[];
  unattributed: number;
  detail: string;
  methodNote: string;
}

interface NormalizedDiversityPattern {
  key: string;
  label: string;
  count: number;
  lines: number[];
}

interface NormalizedDiversityLine {
  index: number;
  lineNumber: number;
  speaker: string;
  patternKey: string;
  patternLabel: string;
  text: string;
  speechAct: SpeechAct | '';
  openingAnchor: OpeningAnchor | '';
  openingLabel: string;
  openingWord: string;
}

interface NormalizedDiversityViolation {
  startIndex: number;
  endIndex: number;
  windowSize: number;
  kind: 'pattern' | 'opening';
  patternKey: string;
  patternLabel: string;
  anchor: 'person' | OpeningAnchor | '';
  anchorLabel: string;
  count: number;
  limit: number;
  lineIndexes: number[];
  paragraphIndexes: number[];
  detail: string;
}

interface NormalizedOpeningStat {
  key: OpeningAnchor;
  label: string;
  count: number;
  paragraphIndexes: number[];
}

interface NormalizedDiversity {
  available: boolean;
  enabled: boolean;
  windowSize: number;
  maxRepeat: number;
  status: CheckStatus;
  totalLines: number;
  patternCount: number;
  patterns: NormalizedDiversityPattern[];
  lines: NormalizedDiversityLine[];
  violations: NormalizedDiversityViolation[];
  patternViolations: NormalizedDiversityViolation[];
  openingViolations: NormalizedDiversityViolation[];
  openingStats: NormalizedOpeningStat[];
  openingAvailable: boolean;
  totalParagraphs: number;
  personOpeningCount: number;
  detail: string;
  methodNote: string;
}

interface NormalizedDialogueLine {
  index: number;
  speaker: string;
  text: string;
  raw: string;
  paragraphIndex: number;
  start: number;
  end: number;
  speechAct: SpeechAct | '';
  speechActSource: string;
  patternKey: string;
  patternLabel: string;
  openingAnchor: OpeningAnchor | '';
  openingLabel: string;
  openingWord: string;
}

interface NormalizedReport {
  score: number;
  verdict: Verdict;
  verdictLabel: string;
  summary: string;
  strengths: string[];
  suggestions: string[];
  prompt: string;
  articleSnapshot: string;
  paragraphs: AnnotatedParagraph[];
  shares: NormalizedShare[];
  characters: NormalizedCharacter[];
  rules: NormalizedRule[];
  issues: NormalizedIssue[];
  tagGroups: NormalizedTagGroup[];
  sentiment: Record<Sentiment, number>;
  categoryHits: Record<EntryCategory, number>;
  stats: {
    wordCount: number;
    paragraphCount: number;
    dialogueCount: number;
    dialogueChars: number;
    nonDialogueChars: number;
    totalHits: number;
    pass: number;
    warn: number;
    fail: number;
  };
  ruleCounts: Record<CheckStatus, number> & { enabled: number };
  languageRules: NormalizedRule[];
  languageCounts: Record<CheckStatus, number> & { enabled: number };
  sentimentCheck: NormalizedSentimentCheck;
  repetition: NormalizedRepetition;
  europeanized: NormalizedEuropeanized;
  informal: NormalizedInformal;
  languageLegacy: boolean;
  isV3: boolean;
  polarityStats: Record<Polarity, number>;
  polarityLegacy: boolean;
  polarityHits: number;
  polarityCheck: NormalizedPolarityCheck;
  sentenceDiversity: NormalizedDiversity;
  dialogueLines: NormalizedDialogueLine[];
  issueCounts: { total: number; error: number; warning: number; info: number };
  methodNote: string;
  engine: string;
  version: string;
  facets: FacetReport | null;
  workbench: WbWorkbench | null;
}

/**
 * Find which paragraph (array position) an issue points at.
 * The engine can store either the paragraph's own `index` or its array position;
 * we accept both, then fall back to locating the quoted excerpt in the text.
 */
function locateIssue(paragraphs: AnnotatedParagraph[], issue: Issue): IssueLocation | null {
  if (!Array.isArray(paragraphs) || paragraphs.length === 0) return null;
  const rawIndex = issue?.paragraphIndex;
  if (typeof rawIndex === 'number' && Number.isFinite(rawIndex)) {
    const idx = Math.trunc(rawIndex);
    const exact = paragraphs.findIndex((p) => p && p.index === idx);
    if (exact >= 0) return { position: exact, matchedBy: 'index' };
    if (idx >= 0 && idx < paragraphs.length) return { position: idx, matchedBy: 'index' };
    if (idx - 1 >= 0 && idx - 1 < paragraphs.length) return { position: idx - 1, matchedBy: 'index' };
  }
  const excerpt = text(issue?.excerpt).trim();
  if (excerpt.length >= 4) {
    const found = paragraphs.findIndex((p) => p && typeof p.text === 'string' && p.text.includes(excerpt));
    if (found >= 0) return { position: found, matchedBy: 'excerpt' };
  }
  return null;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function normalizeRuleList(value: unknown): NormalizedRule[] {
  const list: unknown[] = Array.isArray(value) ? value : [];
  return list
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null)
    .map((raw, i) => ({
      key: text(raw.key).trim() || `rule-${i}`,
      label: text(raw.label).trim() || '未命名规矩',
      enabled: raw.enabled !== false,
      status: isCheckStatus(raw.status) ? raw.status : 'warn',
      detail: text(raw.detail).trim(),
      passedCount:
        typeof raw.passedCount === 'number' && Number.isFinite(raw.passedCount)
          ? Math.max(0, Math.round(raw.passedCount))
          : null,
      totalCount:
        typeof raw.totalCount === 'number' && Number.isFinite(raw.totalCount)
          ? Math.max(0, Math.round(raw.totalCount))
          : null,
      order: i,
    }));
}

function tallyRules(rules: NormalizedRule[]): Record<CheckStatus, number> & { enabled: number } {
  return rules.reduce<Record<CheckStatus, number> & { enabled: number }>(
    (acc, rule) => {
      if (!rule.enabled) return acc;
      acc.enabled += 1;
      acc[rule.status] += 1;
      return acc;
    },
    { enabled: 0, pass: 0, warn: 0, fail: 0 },
  );
}

function normalizeSentimentCheck(raw: unknown): NormalizedSentimentCheck {
  const source = asRecord(raw);
  const rawRows: unknown[] = source && Array.isArray(source.rows) ? source.rows : [];
  const rowRecords = rawRows.map(asRecord).filter((row): row is Record<string, unknown> => row !== null);
  const rows: NormalizedSentimentCheckRow[] = SENTIMENTS.map((meta) => {
    const hit = rowRecords.find((row) => row.key === meta.key);
    const enabled = hit ? hit.enabled !== false : false;
    const target = Math.round(num(hit?.target, 0) * 10) / 10;
    const actual = Math.round(num(hit?.actual, 0) * 10) / 10;
    const diff = Math.round(num(hit?.diff, actual - target) * 10) / 10;
    const inside = typeof hit?.inside === 'boolean' ? hit.inside : Math.abs(diff) <= 5;
    const fallbackStatus: CheckStatus = !enabled
      ? 'pass'
      : actual === 0 && target > 0
        ? 'fail'
        : inside
          ? 'pass'
          : Math.abs(diff) <= 12
            ? 'warn'
            : 'fail';
    return {
      key: meta.key,
      label: text(hit?.label).trim() || meta.label,
      enabled,
      target,
      actual,
      diff,
      count: count(hit?.count, 0),
      inside,
      status: isCheckStatus(hit?.status) ? hit.status : fallbackStatus,
      note: text(hit?.note).trim(),
    };
  });
  const enabledRows = rows.filter((row) => row.enabled);
  const derivedStatus: CheckStatus = enabledRows.some((row) => row.status === 'fail')
    ? 'fail'
    : enabledRows.some((row) => row.status === 'warn')
      ? 'warn'
      : 'pass';
  return {
    available: !!source && rowRecords.length > 0,
    rows,
    countedHits: count(source?.countedHits, enabledRows.reduce((sum, row) => sum + row.count, 0)),
    totalHits: count(source?.totalHits, rows.reduce((sum, row) => sum + row.count, 0)),
    status: isCheckStatus(source?.status) ? source.status : derivedStatus,
    detail: text(source?.detail).trim(),
  };
}

function normalizeRepetition(raw: unknown): NormalizedRepetition {
  const source = asRecord(raw);
  const rawShare = asRecord(source?.share);
  const rawCount = asRecord(source?.count);

  const shareLimit = Math.max(1, count(rawShare?.limit, 25));
  const countLimit = Math.max(1, count(rawCount?.limit, 10));
  const minWordLength = Math.max(1, count(rawCount?.minWordLength, 2));

  const rawScopes: unknown[] = rawShare && Array.isArray(rawShare.scopes) ? rawShare.scopes : [];
  const scopeRecords = rawScopes.map(asRecord).filter((scope): scope is Record<string, unknown> => scope !== null);
  const scopes: NormalizedRepetitionScope[] = WORD_CLASSES.map((wordClass) => {
    const hit = scopeRecords.find((scope) => scope.wordClass === wordClass);
    const totalHits = count(hit?.totalHits, 0);
    return {
      wordClass,
      totalHits,
      evaluated: typeof hit?.evaluated === 'boolean' ? hit.evaluated : totalHits >= 4,
    };
  });

  const rawShareItems: unknown[] = rawShare && Array.isArray(rawShare.items) ? rawShare.items : [];
  const shareItems: NormalizedRepetitionShareItem[] = rawShareItems
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null)
    .map((item, i) => {
      const word = text(item.word).trim();
      const category = isCategory(item.category) ? item.category : null;
      const share = Math.round(num(item.share, 0) * 10) / 10;
      return {
        key: `${word || 'word'}-${category ?? 'cat'}-${i}`,
        word: word || '—',
        category,
        wordClass: isWordClass(item.wordClass) ? item.wordClass : null,
        count: count(item.count, 0),
        categoryHits: count(item.categoryHits, 0),
        share,
        over: typeof item.over === 'boolean' ? item.over : share > shareLimit,
        alternatives: stringList(item.alternatives),
      };
    });

  const rawCountItems: unknown[] = rawCount && Array.isArray(rawCount.items) ? rawCount.items : [];
  const countItems: NormalizedRepetitionCountItem[] = rawCountItems
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null)
    .map((item, i) => {
      const word = text(item.word).trim();
      const category = isCategory(item.category) ? item.category : null;
      const wordCount = count(item.count, 0);
      return {
        key: `${word || 'word'}-${category ?? 'cat'}-${i}`,
        word: word || '—',
        category,
        wordClass: isWordClass(item.wordClass) ? item.wordClass : null,
        count: wordCount,
        over: typeof item.over === 'boolean' ? item.over : wordCount > countLimit,
        alternatives: stringList(item.alternatives),
      };
    });

  const shareEnabled = !!rawShare && rawShare.enabled !== false;
  const countEnabled = !!rawCount && rawCount.enabled !== false;
  const shareOverCount = shareItems.filter((item) => item.over).length;
  const countOverCount = countItems.filter((item) => item.over).length;

  return {
    share: {
      available: !!rawShare,
      enabled: shareEnabled,
      limit: shareLimit,
      status: isCheckStatus(rawShare?.status) ? rawShare.status : shareEnabled && shareOverCount > 0 ? 'warn' : 'pass',
      items: shareItems,
      scopes,
      detail: text(rawShare?.detail).trim(),
    },
    count: {
      available: !!rawCount,
      enabled: countEnabled,
      limit: countLimit,
      minWordLength,
      status: isCheckStatus(rawCount?.status) ? rawCount.status : countEnabled && countOverCount > 0 ? 'warn' : 'pass',
      items: countItems,
      overCount: count(rawCount?.overCount, countOverCount),
      detail: text(rawCount?.detail).trim(),
    },
  };
}

function normalizeEuropeanized(raw: unknown, allowInformal: boolean): NormalizedEuropeanized {
  const source = asRecord(raw);
  const rawPatterns: unknown[] = source && Array.isArray(source.patterns) ? source.patterns : [];
  const patternRecords = rawPatterns.map(asRecord).filter((p): p is Record<string, unknown> => p !== null);
  const patterns: NormalizedEuropeanizedPattern[] = EUROPEANIZED_PATTERN_ORDER.map((key) => {
    const fallback = EUROPEANIZED_PATTERN_FALLBACK[key];
    const hit = patternRecords.find((p) => p.key === key);
    const rawOccurrences: unknown[] = hit && Array.isArray(hit.occurrences) ? hit.occurrences : [];
    const occurrences: NormalizedOccurrence[] = rawOccurrences
      .map(asRecord)
      .filter((o): o is Record<string, unknown> => o !== null)
      .map((o) => ({
        paragraphIndex: Math.max(0, Math.round(num(o.paragraphIndex, 0))),
        start: Math.max(0, Math.round(num(o.start, 0))),
        end: Math.max(0, Math.round(num(o.end, 0))),
        text: text(o.text),
        note: text(o.note).trim(),
      }));
    const hitCount = Math.max(count(hit?.count, 0), occurrences.length);
    return {
      key,
      label: text(hit?.label).trim() || fallback.label,
      description: text(hit?.description).trim() || fallback.description,
      status: isCheckStatus(hit?.status) ? hit.status : hitCount === 0 ? 'pass' : 'warn',
      count: hitCount,
      occurrences,
      suggestion: text(hit?.suggestion).trim() || fallback.suggestion,
    };
  });
  const total = Math.max(count(source?.total, 0), patterns.reduce((sum, pattern) => sum + pattern.count, 0));
  const enabled = !!source && source.enabled !== false;
  const penalized = typeof source?.penalized === 'boolean' ? source.penalized : !allowInformal;
  const derivedStatus: CheckStatus = total === 0 || !penalized ? 'pass' : total >= 5 ? 'fail' : 'warn';
  return {
    available: !!source && (patternRecords.length > 0 || total > 0),
    enabled,
    penalized,
    status: isCheckStatus(source?.status) ? source.status : derivedStatus,
    total,
    patterns,
    detail: text(source?.detail).trim(),
    methodNote: text(source?.methodNote).trim() || DEFAULT_EUROPEANIZED_METHOD_NOTE,
  };
}

function normalizeInformal(raw: unknown): NormalizedInformal {
  const source = asRecord(raw);
  const rawStatus = source?.status;
  const status: 'allowed' | 'strict' =
    rawStatus === 'allowed' || rawStatus === 'strict'
      ? rawStatus
      : source?.enabled === true
        ? 'allowed'
        : 'strict';
  const rawFeatures: unknown[] = source && Array.isArray(source.features) ? source.features : [];
  const features: NormalizedInformalFeature[] = rawFeatures
    .map(asRecord)
    .filter((f): f is Record<string, unknown> => f !== null)
    .map((f, i) => ({
      key: text(f.key).trim() || `feature-${i}`,
      label: text(f.label).trim() || '口语特征',
      count: count(f.count, 0),
      examples: stringList(f.examples).slice(0, 3),
    }));
  return {
    available: !!source,
    enabled: status === 'allowed',
    status,
    note: text(source?.note).trim() || DEFAULT_INFORMAL_NOTE[status],
    features,
    suggestions: source ? stringList(source.suggestions) : [],
  };
}

const DEFAULT_POLARITY_METHOD_NOTE =
  '带极性类目（动作 / 神态 / 外貌 / 场景）按 5 级极性统计；中性不计入正负倾向。语境敏感词按默认极性入统计，仅代表默认倾向，需结合双例句人工复核。';

const DEFAULT_DIVERSITY_METHOD_NOTE =
  '按对话句的句末标点与语气归入句式；同一滑动窗口内同一句式超过上限即记为一次违规。';

const round1 = (value: number): number => Math.round(num(value, 0) * 10) / 10;

function normalizePolarityProfile(
  raw: unknown,
  kind: 'character' | 'scene',
  index: number,
): NormalizedPolarityProfile {
  const item = asRecord(raw) ?? {};
  const rawName = text(item.name).trim();
  const name =
    kind === 'scene'
      ? rawName && rawName.includes('场景')
        ? rawName
        : `场景 ${index + 1}${rawName ? ` · ${rawName}` : ''}`
      : rawName || '未命名角色';
  const key = text(item.key).trim() || `${kind}-${index + 1}`;
  const enabled = item.enabled !== false;

  const rawCounts = asRecord(item.counts);
  const counts = emptyPolarityCounts();
  for (const meta of POLARITIES) counts[meta.key] = count(rawCounts?.[meta.key], 0);
  const bucketFromCounts = (bucket: PolarityBucket): number =>
    POLARITIES.filter((meta) => meta.bucket === bucket).reduce((sum, meta) => sum + counts[meta.key], 0);

  const rawBuckets = asRecord(item.buckets);
  const buckets: Record<PolarityBucket, number> = {
    positive: count(rawBuckets?.positive, bucketFromCounts('positive')),
    neutral: count(rawBuckets?.neutral, bucketFromCounts('neutral')),
    negative: count(rawBuckets?.negative, bucketFromCounts('negative')),
  };
  const totalHits = count(item.totalHits, buckets.positive + buckets.neutral + buckets.negative);

  const rawRows: unknown[] = Array.isArray(item.rows) ? item.rows : [];
  const rowRecords = rawRows.map(asRecord).filter((row): row is Record<string, unknown> => row !== null);
  const rawActual = asRecord(item.actual);
  const rawTarget = asRecord(item.target);
  const rawDiff = asRecord(item.diff);

  const rows: PolarityShareRow[] = BUCKET_ORDER.map((bucket) => {
    const hit = rowRecords.find((row) => row.key === bucket);
    const fallbackActual = totalHits > 0 ? (buckets[bucket] / totalHits) * 100 : 0;
    const target = round1(num(hit?.target, num(rawTarget?.[bucket], 0)));
    const actual = round1(num(hit?.actual, num(rawActual?.[bucket], fallbackActual)));
    const diff = round1(num(hit?.diff, num(rawDiff?.[bucket], actual - target)));
    const fallbackStatus: CheckStatus = enabled ? deriveBucketStatus(actual, target, diff) : 'pass';
    return {
      key: bucket,
      label: text(hit?.label).trim() || SENTIMENT_MAP[bucket]?.label || bucket,
      target,
      actual,
      diff,
      count: count(hit?.count, buckets[bucket]),
      status: isCheckStatus(hit?.status) ? hit.status : fallbackStatus,
    };
  });

  const actual = emptyBucketRecord();
  const target = emptyBucketRecord();
  const diff = emptyBucketRecord();
  for (const row of rows) {
    actual[row.key] = row.actual;
    target[row.key] = row.target;
    diff[row.key] = row.diff;
  }

  const computedTendency: PolarityTendencyKey =
    totalHits === 0
      ? 'none'
      : actual.positive - actual.negative >= 10
        ? 'positive'
        : actual.positive - actual.negative <= -10
          ? 'negative'
          : 'neutral';
  const tendency: PolarityTendencyKey = isTendency(item.tendency) ? item.tendency : computedTendency;

  let dominant: Polarity | null = isPolarity(item.dominant) ? item.dominant : null;
  if (!dominant) {
    let bestCount = 0;
    for (const meta of POLARITIES) {
      if (counts[meta.key] > bestCount) {
        bestCount = counts[meta.key];
        dominant = meta.key;
      }
    }
  }

  const derivedStatus: CheckStatus = !enabled
    ? 'pass'
    : rows.some((row) => row.status === 'fail')
      ? 'fail'
      : rows.some((row) => row.status === 'warn')
        ? 'warn'
        : 'pass';

  const rawTopWords: unknown[] = Array.isArray(item.topWords) ? item.topWords : [];
  const topWords: PolarityWordStat[] = rawTopWords
    .map(asRecord)
    .filter((word): word is Record<string, unknown> => word !== null && text(word.word).trim() !== '')
    .map((word) => {
      const rawPolarity = isPolarity(word.polarity) ? word.polarity : null;
      const category: EntryCategory = isCategory(word.category) ? word.category : 'emotion';
      return {
        word: text(word.word).trim(),
        count: count(word.count, 0),
        polarity: rawPolarity,
        polarityLabel: text(word.polarityLabel).trim() || (rawPolarity ? POLARITY_MAP[rawPolarity].label : '不标极性'),
        category,
        categoryLabel: text(word.categoryLabel).trim() || CATEGORY_MAP[category].label,
        wordClass: isWordClass(word.wordClass) ? word.wordClass : '名词',
        contextSensitive: word.contextSensitive === true,
        contextPositive: text(word.contextPositive).trim(),
        contextNegative: text(word.contextNegative).trim(),
      };
    })
    .sort((a, b) => b.count - a.count)
    .slice(0, 12);

  const rawSource = asRecord(item.source);
  const source = {
    dialogue: count(rawSource?.dialogue, 0),
    attribution: count(rawSource?.attribution, num(rawSource?.attributionAction, 0) + num(rawSource?.attributionAdjective, 0)),
    narration: count(rawSource?.narration, 0),
  };

  const paragraphIndexes: number[] = Array.from(
    new Set(
      (Array.isArray(item.paragraphIndexes) ? item.paragraphIndexes : [])
        .filter((value): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0)
        .map((value) => Math.trunc(value)),
    ),
  ).sort((a, b) => a - b);

  return {
    key,
    kind,
    name,
    enabled,
    totalHits,
    counts,
    buckets,
    actual,
    target,
    diff,
    rows,
    dominant,
    tendency,
    tendencyLabel: text(item.tendencyLabel).trim() || TENDENCY_META[tendency].label,
    status: isCheckStatus(item.status) ? item.status : derivedStatus,
    topWords,
    source,
    paragraphIndexes,
    excerpt: text(item.excerpt).trim(),
    detail: text(item.detail).trim(),
  };
}

function normalizePolarityCheck(raw: unknown): NormalizedPolarityCheck {
  const source = asRecord(raw);
  const empty: NormalizedPolarityCheck = {
    available: false,
    enabled: false,
    status: 'pass',
    characterEnabled: false,
    sceneEnabled: false,
    characters: [],
    scenes: [],
    unattributed: 0,
    detail: '',
    methodNote: DEFAULT_POLARITY_METHOD_NOTE,
  };
  if (!source) return empty;

  const enabled = source.enabled !== false;
  const characterEnabled = typeof source.characterEnabled === 'boolean' ? source.characterEnabled : enabled;
  const sceneEnabled = typeof source.sceneEnabled === 'boolean' ? source.sceneEnabled : enabled;
  const characters: NormalizedPolarityProfile[] = (Array.isArray(source.characters) ? source.characters : [])
    .filter((item) => !!item && typeof item === 'object')
    .map((item, i) => normalizePolarityProfile(item, 'character', i));
  const scenes: NormalizedPolarityProfile[] = (Array.isArray(source.scenes) ? source.scenes : [])
    .filter((item) => !!item && typeof item === 'object')
    .map((item, i) => normalizePolarityProfile(item, 'scene', i));

  const active = [...characters, ...scenes].filter((profile) => profile.enabled);
  const derivedStatus: CheckStatus = !enabled
    ? 'pass'
    : active.some((profile) => profile.status === 'fail')
      ? 'fail'
      : active.some((profile) => profile.status === 'warn')
        ? 'warn'
        : 'pass';

  return {
    available: true,
    enabled,
    status: isCheckStatus(source.status) ? source.status : derivedStatus,
    characterEnabled,
    sceneEnabled,
    characters,
    scenes,
    unattributed: count(source.unattributed, 0),
    detail: text(source.detail).trim(),
    methodNote: text(source.methodNote).trim() || DEFAULT_POLARITY_METHOD_NOTE,
  };
}

function normalizeDiversity(raw: unknown, dialogue: NormalizedDialogueLine[] = []): NormalizedDiversity {
  const source = asRecord(raw);
  const windowSize = Math.max(1, count(source?.windowSize, 5));
  const maxRepeat = Math.max(1, count(source?.maxRepeat, 2));
  // 句式多样性的 line 自带 index（对白序号）。engine 3.x 的 sentenceDiversity.lines 不带
  // speechAct，语气标注挂在 dialogueLines 上；旧/新数据都可能任一携带，这里按 index 合并。
  const speechActByIndex = new Map<number, SpeechAct>();
  const dialogueByIndex = new Map<number, NormalizedDialogueLine>();
  for (const line of dialogue) {
    if (line.speechAct && !speechActByIndex.has(line.index)) speechActByIndex.set(line.index, line.speechAct);
    if (!dialogueByIndex.has(line.index)) dialogueByIndex.set(line.index, line);
  }
  const emptyOpeningStats: NormalizedOpeningStat[] = OPENING_ANCHORS.map((meta) => ({
    key: meta.key,
    label: meta.label,
    count: 0,
    paragraphIndexes: [],
  }));
  const empty: NormalizedDiversity = {
    available: false,
    enabled: false,
    windowSize,
    maxRepeat,
    status: 'pass',
    totalLines: 0,
    patternCount: 0,
    patterns: [],
    lines: [],
    violations: [],
    patternViolations: [],
    openingViolations: [],
    openingStats: emptyOpeningStats,
    openingAvailable: false,
    totalParagraphs: 0,
    personOpeningCount: 0,
    detail: '',
    methodNote: DEFAULT_DIVERSITY_METHOD_NOTE,
  };
  if (!source) return empty;

  const indexList = (value: unknown): number[] =>
    Array.from(
      new Set(
        (Array.isArray(value) ? value : [])
          .filter((n): n is number => typeof n === 'number' && Number.isFinite(n) && n >= 0)
          .map((n) => Math.trunc(n)),
      ),
    ).sort((a, b) => a - b);

  const patterns: NormalizedDiversityPattern[] = (Array.isArray(source.patterns) ? source.patterns : [])
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null)
    .map((item, i) => {
      const key = text(item.key).trim() || `pattern-${i + 1}`;
      return {
        key,
        label: text(item.label).trim() || key,
        count: count(item.count, 0),
        lines: indexList(item.lines),
      };
    });

  const lines: NormalizedDiversityLine[] = (Array.isArray(source.lines) ? source.lines : [])
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null)
    .map((item, i): NormalizedDiversityLine => {
      const lineIndex = int(item.index, i);
      const patternKey = text(item.patternKey).trim();
      const ownSpeechAct: SpeechAct | '' = isSpeechAct(item.speechAct) ? item.speechAct : '';
      const speechAct: SpeechAct | '' = ownSpeechAct || speechActByIndex.get(lineIndex) || '';
      // v4：opening 三字段优先取自身，缺省时回退到所属 dialogueLine（旧报告两者都没有 → 空，不伪造）。
      const ownOpening = readOpeningMeta(item);
      const fallbackLine = dialogueByIndex.get(lineIndex);
      const opening =
        ownOpening.anchor || ownOpening.label
          ? ownOpening
          : fallbackLine
            ? {
                anchor: fallbackLine.openingAnchor,
                label: fallbackLine.openingLabel,
                word: fallbackLine.openingWord,
              }
            : ownOpening;
      return {
        index: lineIndex,
        lineNumber: int(item.lineNumber, i + 1),
        speaker: text(item.speaker).trim(),
        patternKey,
        patternLabel: text(item.patternLabel).trim() || patternKey || '未归类句式',
        text: text(item.text).trim() || text(item.raw).trim(),
        speechAct,
        openingAnchor: opening.anchor,
        openingLabel: opening.label,
        openingWord: opening.word,
      };
    })
    .sort((a, b) => a.index - b.index);

  const parseViolation = (
    item: Record<string, unknown>,
    i: number,
    forcedKind: 'pattern' | 'opening' | null,
  ): NormalizedDiversityViolation => {
    const startIndex = Math.max(0, int(item.startIndex, 0));
    const endIndex = Math.max(startIndex, int(item.endIndex, startIndex + windowSize - 1));
    const patternKey = text(item.patternKey).trim();
    const listed = indexList(item.lineIndexes);
    const listedParagraphs = indexList(item.paragraphIndexes);
    // v4：合并后的 violations 用 kind 分流；旧 v3 报告没有 kind，一律按 pattern 展示。
    const kind: 'pattern' | 'opening' = forcedKind ?? (item.kind === 'opening' ? 'opening' : 'pattern');
    const rawAnchor = text(item.anchor).trim();
    const anchor: 'person' | OpeningAnchor | '' =
      rawAnchor === 'person' ? 'person' : isOpeningAnchor(rawAnchor) ? rawAnchor : '';
    const fallbackLines = Array.from(
      { length: Math.max(1, endIndex - startIndex + 1) },
      (_, k) => startIndex + k,
    );
    const lineIndexes = listed.length > 0 ? listed : fallbackLines;
    // opening 违规的 lineIndexes 是「report.paragraphs 的索引」，绝不能拿去对白列表里找句子；
    // 若数据没给 paragraphIndexes，才退回等长的 lineIndexes（与 opening 序列窗口一一对应）。
    const paragraphIndexes =
      kind === 'opening' ? (listedParagraphs.length > 0 ? listedParagraphs : lineIndexes) : listedParagraphs;
    return {
      startIndex,
      endIndex,
      windowSize: Math.max(1, count(item.windowSize, windowSize)),
      kind,
      patternKey,
      patternLabel:
        text(item.patternLabel).trim() ||
        patternKey ||
        (kind === 'opening' ? '人物/代词开头式' : '未归类句式'),
      anchor: kind === 'opening' && !anchor ? 'person' : anchor,
      anchorLabel: text(item.anchorLabel).trim() || (kind === 'opening' ? '人物/代词开头' : ''),
      count: count(item.count, 0),
      limit: Math.max(1, count(item.limit, maxRepeat)),
      lineIndexes,
      paragraphIndexes,
      detail: text(item.detail).trim(),
    };
  };

  const rawViolations = Array.isArray(source.violations) ? source.violations : [];
  const rawPatternViolations = Array.isArray(source.patternViolations) ? source.patternViolations : [];
  const rawOpeningViolations = Array.isArray(source.openingViolations) ? source.openingViolations : [];
  let violations: NormalizedDiversityViolation[];
  if (rawViolations.length > 0) {
    violations = rawViolations
      .map(asRecord)
      .filter((item): item is Record<string, unknown> => item !== null)
      .map((item, i) => parseViolation(item, i, null));
  } else if (rawPatternViolations.length > 0 || rawOpeningViolations.length > 0) {
    // 兼容：只给了 patternViolations / openingViolations 子集、没给合并 violations 的数据。
    const patternPart = rawPatternViolations
      .map(asRecord)
      .filter((item): item is Record<string, unknown> => item !== null)
      .map((item, i) => parseViolation(item, i, 'pattern'));
    const openingPart = rawOpeningViolations
      .map(asRecord)
      .filter((item): item is Record<string, unknown> => item !== null)
      .map((item, i) => parseViolation(item, patternPart.length + i, 'opening'));
    violations = [...patternPart, ...openingPart];
  } else {
    violations = [];
  }
  const patternViolations = violations.filter((item) => item.kind === 'pattern');
  const openingViolations = violations.filter((item) => item.kind === 'opening');

  const rawOpeningStats = (Array.isArray(source.openingStats) ? source.openingStats : [])
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null);
  const openingStats: NormalizedOpeningStat[] = OPENING_ANCHORS.map((meta) => {
    const found = rawOpeningStats.find((entry) => entry.key === meta.key);
    return {
      key: meta.key,
      label: text(found?.label).trim() || meta.label,
      count: count(found?.count, 0),
      paragraphIndexes: indexList(found?.paragraphIndexes),
    };
  });
  // 旧 v3/v2 报告没有句首锚点数据：不展示、不伪造（openingAvailable=false）。
  const openingAvailable = Array.isArray(source.openingStats) || Array.isArray(source.openingViolations);
  const openingSum = openingStats.reduce((sum, stat) => sum + stat.count, 0);
  const openingPersonSum = openingStats[0].count + openingStats[1].count;
  const personOpeningCount = openingAvailable ? count(source.personOpeningCount, openingPersonSum) : 0;
  const totalParagraphs = openingAvailable ? count(source.totalParagraphs, openingSum) : 0;

  const enabled = source.enabled !== false;
  const derivedStatus: CheckStatus = !enabled ? 'pass' : violations.length > 0 ? 'fail' : 'pass';

  return {
    available: true,
    enabled,
    windowSize,
    maxRepeat,
    status: isCheckStatus(source.status) ? source.status : derivedStatus,
    totalLines: count(source.totalLines, lines.length),
    patternCount: count(source.patternCount, patterns.length),
    patterns,
    lines,
    violations,
    patternViolations,
    openingViolations,
    openingStats,
    openingAvailable,
    totalParagraphs,
    personOpeningCount,
    detail: text(source.detail).trim(),
    methodNote: text(source.methodNote).trim() || DEFAULT_DIVERSITY_METHOD_NOTE,
  };
}

function normalizeDialogueLines(raw: unknown): NormalizedDialogueLine[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .map(asRecord)
    .filter((item): item is Record<string, unknown> => item !== null)
    .map((item, i) => {
      const lineText = text(item.text).trim();
      const opening = readOpeningMeta(item);
      return {
        index: int(item.index, i),
        speaker: text(item.speaker).trim(),
        text: lineText,
        raw: text(item.raw) || lineText,
        paragraphIndex: Math.max(0, int(item.paragraphIndex, 0)),
        start: Math.max(0, int(item.start, 0)),
        end: Math.max(0, int(item.end, 0)),
        speechAct: isSpeechAct(item.speechAct) ? item.speechAct : '',
        speechActSource: text(item.speechActSource).trim(),
        patternKey: text(item.patternKey).trim(),
        patternLabel: text(item.patternLabel).trim(),
        openingAnchor: opening.anchor,
        openingLabel: opening.label,
        openingWord: opening.word,
      };
    });
}

function normalizeReport(report: Report): NormalizedReport {
  const paragraphs: AnnotatedParagraph[] = (Array.isArray(report.paragraphs) ? report.paragraphs : []).filter(
    (p): p is AnnotatedParagraph => !!p && typeof p === 'object',
  ).map((p) => {
    // v4：段落句首锚点三字段（可选）。旧报告没有 → 原样透传，不补造字段。
    const opening = readOpeningMeta(p as unknown as Record<string, unknown>);
    if (!opening.anchor && !opening.label) return p;
    return {
      ...p,
      openingAnchor: opening.anchor || undefined,
      openingLabel: opening.label || undefined,
      openingWord: opening.word || undefined,
    };
  });
  const rawStats = report.stats as ReportStats | null | undefined;
  const rawSentiment = rawStats?.sentiment;
  const rawCategoryHits = rawStats?.categoryHits;
  const rawMeta = report.meta as Report['meta'] | null | undefined;
  const rawVersion = text(rawMeta?.version).trim();

  /* ---- tag groups ---- */
  const rawTags = (Array.isArray(report.tags) ? report.tags : []).filter(
    (t): t is TagCategoryStat => !!t && typeof t === 'object',
  );
  const tagByKey = new Map<string, TagCategoryStat>();
  for (const tag of rawTags) {
    if (typeof tag.category === 'string') tagByKey.set(tag.category, tag);
  }

  const buildTagWords = (raw: TagCategoryStat | undefined, fallback: EntryCategory): TagWordStat[] => {
    const rawWords = raw && Array.isArray(raw.words) ? raw.words : [];
    return rawWords
      .filter((w): w is TagWordStat => !!w && typeof w === 'object' && typeof w.word === 'string' && w.word.trim() !== '')
      .map((w) => {
        /* v3 用 5 级 polarity；旧报告只有 3 级 sentiment，按契约映射到弱正 / 弱负 / 中性。 */
        const mapped = polarityFromSentiment(w.sentiment);
        const rawPolarity = isPolarity(w.polarity) ? w.polarity : null;
        const polarity = rawPolarity ?? mapped;
        return {
          word: w.word.trim(),
          count: count(w.count, 0),
          wordClass: isWordClass(w.wordClass) ? w.wordClass : ('名词' as WordClass),
          category: isCategory(w.category) ? w.category : fallback,
          label: text(w.label),
          polarity,
          polarityLabel: text(w.polarityLabel).trim() || (polarity ? POLARITY_MAP[polarity].label : '不标极性'),
          contextSensitive: w.contextSensitive === true,
        };
      })
      .sort((a, b) => b.count - a.count);
  };

  const tagGroups: NormalizedTagGroup[] = CATEGORIES.map((meta) => {
    const raw = tagByKey.get(meta.key);
    const words = buildTagWords(raw, meta.key);
    const wordsSum = words.reduce((sum, w) => sum + w.count, 0);
    return {
      key: meta.key,
      label: text(raw?.label).trim() || meta.label,
      english: meta.english,
      description: meta.description,
      color: meta.color,
      soft: meta.soft,
      hits: raw ? count(raw.hits, wordsSum) : 0,
      words,
      available: !!raw,
      legacyOnly: false,
      polarityBearing: meta.polarityBearing,
    };
  });

  /* 旧版第 4 类「情态词库」没有 v3 对应，若旧报告带它则原样插回 action 之后。 */
  const modalityRaw = tagByKey.get('modality');
  if (modalityRaw) {
    const words = buildTagWords(modalityRaw, 'emotion');
    const wordsSum = words.reduce((sum, w) => sum + w.count, 0);
    tagGroups.splice(2, 0, {
      key: 'modality',
      label: text(modalityRaw.label).trim() || '情态词库',
      english: 'MODALITY',
      description: '旧版第四类词库：情态动词与语气副词，记录说话的口吻与力度。',
      color: 'var(--cat-modality)',
      soft: 'var(--cat-modality-soft)',
      hits: count(modalityRaw.hits, wordsSum),
      words,
      available: true,
      legacyOnly: true,
      polarityBearing: true,
    });
  }

  const categoryHits: Record<EntryCategory, number> = {
    emotion: 0,
    action: 0,
    expression: 0,
    psyche: 0,
    appearance: 0,
    scene: 0,
    imagery: 0,
  };
  for (const group of tagGroups) {
    if (group.key === 'modality') continue;
    categoryHits[group.key] = count(rawCategoryHits?.[group.key], group.hits);
  }
  const tagTotalHits = tagGroups.reduce((sum, group) => sum + group.hits, 0);

  const sentiment: Record<Sentiment, number> = {
    positive: count(rawSentiment?.positive, 0),
    negative: count(rawSentiment?.negative, 0),
    neutral: count(rawSentiment?.neutral, 0),
  };

  /* ---- v3 polarity stats: 5 levels; legacy 3 levels map onto weak / neutral ---- */
  const rawPolarity = rawStats?.polarity as Partial<Record<Polarity, number>> | null | undefined;
  const hasPolarityStat = !!rawPolarity && typeof rawPolarity === 'object';
  const polarityStats = emptyPolarityCounts();
  if (hasPolarityStat) {
    for (const meta of POLARITIES) polarityStats[meta.key] = count(rawPolarity?.[meta.key], 0);
  } else {
    polarityStats.weak_positive = sentiment.positive;
    polarityStats.weak_negative = sentiment.negative;
    polarityStats.neutral = sentiment.neutral;
  }
  const polarityHits = POLARITIES.reduce((sum, meta) => sum + polarityStats[meta.key], 0);

  /* ---- shares ---- */
  const rawShares = Array.isArray(report.shares) ? report.shares : [];
  const shares: NormalizedShare[] = ELEMENTS.map((meta) => {
    const raw = rawShares.find((s): s is ElementShareResult => !!s && s.key === meta.key);
    const enabled = raw ? raw.enabled !== false : false;
    const target = clamp(num(raw?.target, 0), 0, 100);
    const actual = clamp(num(raw?.actual, 0), 0, 100);
    const diff = raw && typeof raw.diff === 'number' && Number.isFinite(raw.diff) ? raw.diff : actual - target;
    const derivedStatus: CheckStatus = Math.abs(diff) <= 5 ? 'pass' : Math.abs(diff) <= 12 ? 'warn' : 'fail';
    const status = raw && isCheckStatus(raw.status) ? raw.status : derivedStatus;
    return {
      key: meta.key,
      label: text(raw?.label).trim() || meta.label,
      shortLabel: meta.shortLabel,
      hint: meta.hint,
      color: meta.color,
      soft: meta.soft,
      enabled,
      target,
      actual,
      diff,
      status,
      matchedChars: count(raw?.matchedChars, 0),
      hitWordChars:
        raw && typeof raw.hitWordChars === 'number' && Number.isFinite(raw.hitWordChars)
          ? Math.max(0, raw.hitWordChars)
          : null,
      note: text(raw?.note).trim(),
    };
  });

  /* ---- characters ---- */
  const characters: NormalizedCharacter[] = (Array.isArray(report.characters) ? report.characters : [])
    .filter((c) => !!c && typeof c === 'object')
    .map((raw, i) => {
      const name = text(raw.name).trim() || '未命名角色';
      const appearance = count(raw.appearance, 0);
      const dialogueCount = count(raw.dialogueCount, 0);
      const found = typeof raw.found === 'boolean' ? raw.found : appearance > 0;
      const derivedStatus: CheckStatus = found ? 'pass' : 'fail';
      return {
        key: `${name}-${i}`,
        name,
        appearance,
        dialogueCount,
        found,
        status: isCheckStatus(raw.status) ? raw.status : derivedStatus,
        note: text(raw.note).trim(),
      };
    });

  /* ---- rule checks ---- */
  const rules = normalizeRuleList(report.ruleChecks);
  const ruleCounts = tallyRules(rules);

  /* ---- language checks (optional on reports generated before v2) ----
   * v1.6 no longer presents checks that depend on the retired seven-library
   * categories or the five-grade polarity model. Keep only the independent
   * sentence-level checks whose evidence can still be read from the text.
   */
  const legacyLanguageKeys = new Set([
    'sentiment_share',
    'word_repeat_share',
    'word_repeat_count',
    'polarity',
  ]);
  const languageRules = normalizeRuleList(report.languageChecks).filter(
    (rule) => !legacyLanguageKeys.has(rule.key),
  );
  const languageCounts = tallyRules(languageRules);
  const informal = normalizeInformal(report.informal);
  const languageLegacy =
    !asRecord(report.sentimentCheck) &&
    !asRecord(report.repetition) &&
    !asRecord(report.europeanized) &&
    !asRecord(report.informal) &&
    languageRules.length === 0;
  const sentimentCheck = normalizeSentimentCheck(report.sentimentCheck);
  const repetition = normalizeRepetition(report.repetition);
  const europeanized = normalizeEuropeanized(report.europeanized, informal.status === 'allowed');
  const polarityCheck = normalizePolarityCheck(report.polarityCheck);
  const dialogueLines = normalizeDialogueLines(report.dialogueLines);
  const sentenceDiversity = normalizeDiversity(report.sentenceDiversity, dialogueLines);

  /* ---- issues ---- */
  const legacyIssueCodes = /^(?:share_[a-z_]+|sentiment_share|word_repeat_(?:share|count)|polarity_character|polarity_scene)$/;
  const rawIssues = (Array.isArray(report.issues) ? report.issues : []).filter(
    (issue) => !!issue && typeof issue === 'object' && !legacyIssueCodes.test(text(issue.code).trim()),
  );
  const issues: NormalizedIssue[] = rawIssues
    .map((raw, i) => {
      const severity: IssueSeverity = isSeverity(raw.severity) ? raw.severity : 'info';
      return {
        key: text(raw.id).trim() || `issue-${i}`,
        no: 0,
        severity,
        code: text(raw.code).trim(),
        title: text(raw.title).trim() || '未命名问题',
        detail: text(raw.detail).trim(),
        suggestion: text(raw.suggestion).trim(),
        excerpt: text(raw.excerpt),
        location: locateIssue(paragraphs, raw),
        order: i,
      };
    })
    .sort((a, b) => ISSUE_SEVERITY_ORDER[a.severity] - ISSUE_SEVERITY_ORDER[b.severity] || a.order - b.order)
    .map((issue, i) => ({ ...issue, no: i + 1 }));

  const issueCounts = issues.reduce(
    (acc, issue) => {
      acc.total += 1;
      acc[issue.severity] += 1;
      return acc;
    },
    { total: 0, error: 0, warning: 0, info: 0 },
  );

  /* ---- stats & meta ---- */
  const paragraphChars = paragraphs.reduce((sum, p) => sum + text(p.text).length, 0);
  const dialogueLinesCount = dialogueLines.length;
  const computedTotalHits = tagTotalHits;

  const stats = {
    wordCount: count(report.wordCount, paragraphChars),
    paragraphCount: count(report.paragraphCount, paragraphs.length),
    dialogueCount: count(rawStats?.dialogueCount, dialogueLinesCount),
    dialogueChars: count(rawStats?.dialogueChars, 0),
    nonDialogueChars: count(rawStats?.nonDialogueChars, 0),
    totalHits: count(rawStats?.totalHits, computedTotalHits),
    pass: count(rawStats?.pass, 0),
    warn: count(rawStats?.warn, 0),
    fail: count(rawStats?.fail, 0),
  };

  const score = Math.round(clamp(num(report.score, 0), 0, 100));
  const verdict = resolveVerdict(report.verdict, score);
  const isV3 =
    !!asRecord(report.polarityCheck) ||
    !!asRecord(report.sentenceDiversity) ||
    hasPolarityStat ||
    /^v?3(\.|$)/i.test(rawVersion);

  return {
    score,
    verdict,
    verdictLabel: text(report.verdictLabel).trim() || VERDICT_LABELS[verdict],
    summary: text(report.summary).trim() || '这份报告没有留下总评文字，请结合下方逐项结果阅读。',
    strengths: stringList(report.strengths),
    suggestions: stringList(report.suggestions),
    prompt: text(report.aiPrompt),
    articleSnapshot: text(report.articleSnapshot),
    paragraphs,
    shares,
    characters,
    rules,
    issues,
    tagGroups,
    sentiment,
    categoryHits,
    stats,
    ruleCounts,
    languageRules,
    languageCounts,
    sentimentCheck,
    repetition,
    europeanized,
    informal,
    languageLegacy,
    isV3,
    polarityStats,
    polarityLegacy: !hasPolarityStat,
    polarityHits,
    polarityCheck,
    sentenceDiversity,
    dialogueLines,
    issueCounts,
    methodNote: text(rawMeta?.methodNote).trim(),
    engine: text(rawMeta?.engine).trim(),
    version: rawVersion,
    facets: report.facets && typeof report.facets === 'object' ? report.facets : null,
    workbench: (report as Report & { workbench?: WbWorkbench | null }).workbench && typeof (report as Report & { workbench?: unknown }).workbench === 'object'
      ? (report as Report & { workbench?: WbWorkbench | null }).workbench ?? null
      : null,
  };
}

/* ------------------------------------------------------------------ */
/* Annotation renderer                                                 */
/* ------------------------------------------------------------------ */

interface RenderMark {
  start: number;
  end: number;
  word: string;
  category: EntryCategory | null;
  categoryLabel: string;
  sentiment: Sentiment | null;
  polarity: Polarity | null;
  polarityLabel: string;
  contextSensitive: boolean;
  speechAct: SpeechAct | '';
  wordClass: string;
  label: string;
  order: number;
  key: string;
}

interface RenderSegment {
  text: string;
  marks: RenderMark[];
}

interface RenderPart {
  start: number;
  end: number;
  kind: ElementKey | null;
  segments: RenderSegment[];
  key: string;
}

interface ParagraphView {
  text: string;
  parts: RenderPart[];
  markCount: number;
}

/**
 * Turn one annotated paragraph into a gapless, non-overlapping list of parts and
 * word-level segments. Everything is derived in paragraph-absolute coordinates:
 *  - spans are clamped, sorted, and gaps between them become plain runs;
 *  - marks are collected from every span, so a mark that crosses a span boundary
 *    (or starts/ends slightly out of bounds) still paints the correct characters;
 *  - overlapping / nested / duplicate / zero-length marks are handled;
 *  - the concatenation of every segment is always exactly the paragraph text.
 */
function buildParagraphView(paragraph: AnnotatedParagraph | null | undefined): ParagraphView {
  const rawText = text(paragraph?.text);
  const len = rawText.length;
  if (!paragraph || len === 0) return { text: rawText, parts: [], markCount: 0 };

  const rawSpans: AnnotationSpan[] = (Array.isArray(paragraph.spans) ? paragraph.spans : []).filter(
    (span): span is AnnotationSpan => !!span && typeof span === 'object',
  );

  /* 1. Spans → ordered, gapless partition of [0, len). */
  const spanCandidates = rawSpans
    .map((span) => ({ start: num(span.start, NaN), end: num(span.end, NaN), span }))
    .filter((item) => Number.isFinite(item.start) && Number.isFinite(item.end))
    .map((item) => ({
      start: clamp(Math.trunc(item.start), 0, len),
      end: clamp(Math.trunc(item.end), 0, len),
      span: item.span,
    }))
    .filter((item) => item.end > item.start)
    .sort((a, b) => a.start - b.start || b.end - a.end);

  const spans: Array<{ start: number; end: number; kind: ElementKey | null; rawMarks: unknown }> = [];
  let cursor = 0;
  for (const item of spanCandidates) {
    if (item.end <= cursor) continue;
    const start = Math.max(cursor, item.start);
    const end = Math.min(len, item.end);
    if (end <= start) continue;
    if (start > cursor) spans.push({ start: cursor, end: start, kind: null, rawMarks: [] });
    spans.push({
      start,
      end,
      kind: isElementKey(item.span.kind) ? item.span.kind : null,
      rawMarks: item.span.marks,
    });
    cursor = end;
  }
  if (cursor < len) spans.push({ start: cursor, end: len, kind: null, rawMarks: [] });

  /* 2. Collect every mark globally, clamped to this paragraph. */
  const marks: RenderMark[] = [];
  const seenMarks = new Set<string>();
  let order = 0;
  for (const span of rawSpans) {
    const rawMarks = Array.isArray(span.marks) ? span.marks : [];
    for (const raw of rawMarks) {
      if (!raw || typeof raw !== 'object') continue;
      const mark = raw as AnnotationMark;
      const startRaw = num(mark.start, NaN);
      const endRaw = num(mark.end, NaN);
      if (!Number.isFinite(startRaw) || !Number.isFinite(endRaw)) continue;
      let start = Math.trunc(startRaw);
      let end = Math.trunc(endRaw);
      if (start > end) [start, end] = [end, start];
      start = clamp(start, 0, len);
      end = clamp(end, 0, len);
      if (end <= start) continue;
      const category: EntryCategory | null = isCategory(mark.category) ? mark.category : null;
      const sentimentValue: Sentiment | null = isSentiment(mark.sentiment) ? mark.sentiment : null;
      const mappedPolarity = polarityFromSentiment(sentimentValue);
      const rawPolarity = isPolarity(mark.polarity) ? mark.polarity : null;
      const polarity: Polarity | null = rawPolarity ?? mappedPolarity;
      const speechAct: SpeechAct | '' = isSpeechAct(mark.speechAct) ? mark.speechAct : '';
      const word = text(mark.word).trim() || rawText.slice(start, end);
      const wordClass = text(mark.wordClass).trim();
      const label =
        text(mark.label).trim() || (category ? CATEGORY_MAP[category].label : '词级标记');
      const key = `${start}|${end}|${word}|${category ?? ''}|${polarity ?? ''}|${speechAct}|${wordClass}|${label}`;
      if (seenMarks.has(key)) continue;
      seenMarks.add(key);
      marks.push({
        start,
        end,
        word,
        category,
        categoryLabel: category ? CATEGORY_MAP[category].label : '词级标记',
        sentiment: sentimentValue,
        polarity,
        polarityLabel: text(mark.polarityLabel).trim() || (polarity ? POLARITY_MAP[polarity].label : '不标极性'),
        contextSensitive: mark.contextSensitive === true,
        speechAct,
        wordClass,
        label,
        order,
        key,
      });
      order += 1;
    }
  }

  /* 3. Split each span at every mark boundary that touches it. */
  const parts: RenderPart[] = spans.map((span, spanIndex) => {
    const overlapping = marks.filter((mark) => mark.start < span.end && mark.end > span.start);
    const boundaries = new Set<number>([span.start, span.end]);
    for (const mark of overlapping) {
      boundaries.add(clamp(mark.start, span.start, span.end));
      boundaries.add(clamp(mark.end, span.start, span.end));
    }
    const points = Array.from(boundaries).sort((a, b) => a - b);
    const segments: RenderSegment[] = [];
    for (let i = 0; i < points.length - 1; i += 1) {
      const a = points[i];
      const b = points[i + 1];
      if (b <= a) continue;
      const active = overlapping
        .filter((mark) => mark.start <= a && mark.end >= b)
        // Later start wins, then the shorter range, then source order.
        .sort((x, y) => y.start - x.start || x.end - y.end || x.order - y.order);
      segments.push({ text: rawText.slice(a, b), marks: active });
    }
    return {
      start: span.start,
      end: span.end,
      kind: span.kind,
      segments,
      key: `${span.start}-${span.end}-${spanIndex}`,
    };
  });

  return { text: rawText, parts, markCount: marks.length };
}

function describeMark(mark: RenderMark): string {
  const polarityText = mark.polarity
    ? mark.polarityLabel || POLARITY_MAP[mark.polarity].label
    : '不标极性（类目定性）';
  const parts = [
    mark.word,
    `${polarityText}${mark.contextSensitive ? ' · 语境敏感，需复核' : ''}`,
    mark.wordClass || '未标词性',
    mark.label || mark.categoryLabel || '词级标记',
  ];
  if (mark.speechAct) parts.push(`语气 ${mark.speechAct}`);
  return parts.join(' · ');
}

/* ------------------------------------------------------------------ */
/* Copy / export helpers                                               */
/* ------------------------------------------------------------------ */

function copyWithTextarea(value: string): boolean {
  if (typeof document === 'undefined' || !document.body) return false;
  const textarea = document.createElement('textarea');
  const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  textarea.value = value;
  textarea.setAttribute('readonly', '');
  textarea.setAttribute('aria-hidden', 'true');
  textarea.tabIndex = -1;
  textarea.style.position = 'fixed';
  textarea.style.top = '0';
  textarea.style.left = '-9999px';
  textarea.style.width = '1px';
  textarea.style.height = '1px';
  textarea.style.opacity = '0';
  document.body.appendChild(textarea);
  let copied = false;
  try {
    textarea.focus({ preventScroll: true });
    textarea.select();
    textarea.setSelectionRange(0, textarea.value.length);
    copied = document.execCommand('copy');
  } catch {
    copied = false;
  } finally {
    if (textarea.parentNode) textarea.parentNode.removeChild(textarea);
    previousFocus?.focus({ preventScroll: true });
  }
  return copied;
}

async function copyTextToClipboard(value: string): Promise<boolean> {
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch {
      // Permission denied or an insecure context: fall through to the legacy path.
    }
  }
  return copyWithTextarea(value);
}

/* ------------------------------------------------------------------ */
/* Score ring                                                          */
/* ------------------------------------------------------------------ */

const RING_RADIUS = 84;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;
const RING_TICKS = Array.from({ length: 48 }, (_, i) => {
  const angle = (i / 48) * Math.PI * 2 - Math.PI / 2;
  const major = i % 4 === 0;
  const inner = major ? 91.5 : 94;
  const outer = major ? 98 : 96.5;
  return {
    x1: 100 + Math.cos(angle) * inner,
    y1: 100 + Math.sin(angle) * inner,
    x2: 100 + Math.cos(angle) * outer,
    y2: 100 + Math.sin(angle) * outer,
    major,
  };
});

function ScoreRing({
  score,
  label = '审校得分',
  unit = '/ 100',
  ariaLabel,
}: {
  score: number;
  label?: string;
  unit?: string;
  ariaLabel?: string;
}) {
  const safeScore = Math.round(clamp(num(score, 0), 0, 100));
  const dash = (safeScore / 100) * RING_CIRCUMFERENCE;
  return (
    <div className="report-ring" role="img" aria-label={ariaLabel ?? `审校得分 ${safeScore} 分，满分 100 分`}>
      <svg viewBox="0 0 200 200" aria-hidden="true" focusable="false">
        {RING_TICKS.map((tick, i) => (
          <line
            key={i}
            x1={tick.x1}
            y1={tick.y1}
            x2={tick.x2}
            y2={tick.y2}
            className={tick.major ? 'report-ring__tick is-major' : 'report-ring__tick'}
          />
        ))}
        <circle className="report-ring__track" cx="100" cy="100" r={RING_RADIUS} />
        <circle
          className="report-ring__value"
          cx="100"
          cy="100"
          r={RING_RADIUS}
          strokeDasharray={`${dash} ${RING_CIRCUMFERENCE}`}
          transform="rotate(-90 100 100)"
        />
        <circle className="report-ring__inner" cx="100" cy="100" r="73" />
      </svg>
      <div className="report-ring__center" aria-hidden="true">
        <span className="report-ring__label">{label}</span>
        <span className="report-ring__num">{safeScore}</span>
        <span className="report-ring__unit">{unit}</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Shared section header                                               */
/* ------------------------------------------------------------------ */

function SectionHead({
  id,
  no,
  kicker,
  title,
  description,
  icon,
  aside,
}: {
  id: SectionId;
  no: string;
  kicker: string;
  title: string;
  description?: ReactNode;
  icon?: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <header className="report-sec-head">
      <div className="report-sec-head__main">
        <div className="report-sec-head__kicker">
          <span className="report-sec-head__no" aria-hidden="true">
            {no}
          </span>
          <span className="report-sec-head__rule" aria-hidden="true" />
          <span>{kicker}</span>
        </div>
        <h2 className="report-sec-head__title" id={`${id}-title`}>
          {icon && (
            <span className="report-sec-head__icon" aria-hidden="true">
              {icon}
            </span>
          )}
          <span>{title}</span>
        </h2>
        {description && <p className="report-sec-head__desc">{description}</p>}
      </div>
      {aside && <div className="report-sec-head__aside">{aside}</div>}
    </header>
  );
}

function MiniKicker({ children }: { children: ReactNode }) {
  return <div className="report-mini-kicker">{children}</div>;
}

/* ------------------------------------------------------------------ */
/* Header                                                              */
/* ------------------------------------------------------------------ */

function ReportHeader({
  report,
  exporting,
  onExport,
  onPrint,
  onBack,
}: {
  report: Report;
  exporting: ExportFormat | null;
  onExport: (format: ExportFormat) => void;
  onPrint: () => void;
  onBack: () => void;
}) {
  const { toast } = useApp();
  const title = text(report.projectTitle).trim() || '未命名审校';
  const chapter = text(report.chapterLabel).trim();
  const createdAt = text(report.createdAt);
  const serial = formatReportSerial(report.id);
  const wordCount = count(report.wordCount, 0);
  const paragraphCount = count(report.paragraphCount, 0);

  const handleCopySerial = useCallback(async () => {
    if (!serial.raw) return;
    try {
      const copied = await copyTextToClipboard(serial.raw);
      if (copied) {
        toast(`已复制档案编号 ${serial.raw}，可用于对照导出文件与历史记录。`, { tone: 'success' });
      } else {
        toast('没能自动复制档案编号，请手动选中复制。', { tone: 'error' });
      }
    } catch {
      toast('复制失败，请手动选中档案编号复制。', { tone: 'error' });
    }
  }, [serial.raw, toast]);

  return (
    <header className="report-head">
      <div className="report-head__top">
        <div className="report-head__eyebrow">
          <span className="report-head__eyebrow-line" aria-hidden="true" />
          <span>REVIEW REPORT · 审校报告</span>
        </div>
        {serial.display && (
          <div className="report-head__serial-row">
            <span className="report-head__serial" title={`完整档案编号：${serial.raw}`}>
              档案编号 · {serial.display}
            </span>
            <button
              type="button"
              className="report-head__serial-copy"
              onClick={() => void handleCopySerial()}
              aria-label={`复制完整档案编号 ${serial.raw}`}
              title={`复制完整编号：${serial.raw}`}
            >
              <Copy size={12} aria-hidden="true" />
              复制编号
            </button>
          </div>
        )}
      </div>
      <div className="report-head__main">
        <div className="report-head__titles">
          <h1 className="report-head__title" id="report-title">
            {title}
          </h1>
          <div className="report-head__meta">
            {chapter && (
              <span className="report-head__meta-item report-head__chapter">
                <span className="report-head__meta-mark" aria-hidden="true" />
                {chapter}
              </span>
            )}
            {createdAt && (
              <span className="report-head__meta-item">
                <Clock3 size={13} aria-hidden="true" />
                {formatDateTime(createdAt)}
              </span>
            )}
            <span className="report-head__meta-item">
              <span className="report-head__meta-num">{fmtInt(wordCount)}</span> 字
            </span>
            <span className="report-head__meta-item">
              <span className="report-head__meta-num">{fmtInt(paragraphCount)}</span> 段
            </span>
          </div>
        </div>
        <div className="report-head__actions" role="group" aria-label="报告操作">
          <Button variant="secondary" size="md" icon={<ArrowLeft size={15} aria-hidden="true" />} onClick={onBack}>
            返回修改
          </Button>
          <Button
            variant="primary"
            size="md"
            icon={<FileText size={15} aria-hidden="true" />}
            loading={exporting === 'md'}
            disabled={exporting !== null}
            onClick={() => onExport('md')}
          >
            {exporting === 'md' ? '导出中…' : '导出 Markdown'}
          </Button>
          <Button
            variant="secondary"
            size="md"
            icon={<FileJson size={15} aria-hidden="true" />}
            loading={exporting === 'json'}
            disabled={exporting !== null}
            onClick={() => onExport('json')}
          >
            {exporting === 'json' ? '导出中…' : '导出 JSON'}
          </Button>
          <Button variant="ghost" size="md" icon={<Printer size={15} aria-hidden="true" />} onClick={onPrint}>
            打印
          </Button>
        </div>
      </div>
    </header>
  );
}

/* ------------------------------------------------------------------ */
/* D-07 · Old report notice                                            */
/* ------------------------------------------------------------------ */

function OldReportNotice({
  report,
  reportVersion,
  currentVersion,
  onRecheck,
}: {
  report: Report;
  reportVersion: string;
  currentVersion: string;
  onRecheck: () => void;
}) {
  const score = count(report.score, 0);
  return (
    <aside className="report-old-note" role="status" aria-label="旧报告提示">
      <span className="report-old-note__icon" aria-hidden="true">
        <History size={16} />
      </span>
      <div className="report-old-note__body">
        <p className="report-old-note__title">旧规则生成 · 评分仅供参考 · 建议重新审校</p>
        <p className="report-old-note__text">
          {reportVersion ? (
            <>
              本报告由引擎 <strong>v{reportVersion}</strong> 生成，当前引擎为 <strong>v{currentVersion}</strong>。
            </>
          ) : (
            <>
              本报告未记录生成时的引擎版本，当前引擎为 <strong>v{currentVersion}</strong>。
            </>
          )}{' '}
          原分数 <strong>{fmtInt(score)}</strong> 分与问题清单按生成时规则保留，评分仅供参考，不会自动重算，也不会静默改分；重新审校会按当前规则生成一份新报告，不修改这份旧报告。
        </p>
      </div>
      <button type="button" className="report-old-note__action" onClick={onRecheck}>
        返回工作台重新审校
      </button>
    </aside>
  );
}

/* ------------------------------------------------------------------ */
/* Sticky section nav                                                  */
/* ------------------------------------------------------------------ */

function ReportNav({ active, onJump }: { active: SectionId; onJump: (id: SectionId) => void }) {
  const trackRef = useRef<HTMLDivElement>(null);
  const [canPrev, setCanPrev] = useState(false);
  const [canNext, setCanNext] = useState(false);

  const updateArrows = useCallback(() => {
    const track = trackRef.current;
    if (!track) return;
    const max = Math.max(0, track.scrollWidth - track.clientWidth);
    setCanPrev(track.scrollLeft > 2);
    setCanNext(max > 2 && track.scrollLeft < max - 2);
  }, []);

  useEffect(() => {
    const track = trackRef.current;
    if (!track) return undefined;
    updateArrows();
    track.addEventListener('scroll', updateArrows, { passive: true });
    window.addEventListener('resize', updateArrows);
    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(updateArrows);
      observer.observe(track);
    }
    return () => {
      track.removeEventListener('scroll', updateArrows);
      window.removeEventListener('resize', updateArrows);
      observer?.disconnect();
    };
  }, [updateArrows]);

  /* 窄屏下当前章节被滚动出目录视口时，把它带回可见范围（居中）。 */
  useEffect(() => {
    const track = trackRef.current;
    if (!track || track.scrollWidth <= track.clientWidth + 2) return;
    const activeItem = track.querySelector<HTMLElement>('.report-nav__item.is-active');
    if (!activeItem) return;
    const trackRect = track.getBoundingClientRect();
    const itemRect = activeItem.getBoundingClientRect();
    const margin = 14;
    if (itemRect.left >= trackRect.left + margin && itemRect.right <= trackRect.right - margin) return;
    const reduce =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const targetLeft =
      track.scrollLeft + (itemRect.left - trackRect.left) - (trackRect.width - itemRect.width) / 2;
    track.scrollTo({ left: Math.max(0, targetLeft), behavior: reduce ? 'auto' : 'smooth' });
  }, [active]);

  const scrollTrack = useCallback((direction: -1 | 1) => {
    const track = trackRef.current;
    if (!track) return;
    const amount = Math.max(120, Math.round(track.clientWidth * 0.72));
    const reduce =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    track.scrollBy({ left: direction * amount, behavior: reduce ? 'auto' : 'smooth' });
  }, []);

  return (
    <nav className="report-nav" aria-label="报告章节">
      <span className="report-nav__mark" aria-hidden="true">
        <ListTree size={14} />
        目录
      </span>
      <div className="report-nav__track-wrap">
        <button
          type="button"
          className="report-nav__arrow report-nav__arrow--prev"
          aria-label="向前查看章节"
          aria-controls="report-nav-track"
          disabled={!canPrev}
          onClick={() => scrollTrack(-1)}
        >
          <ChevronLeft size={16} aria-hidden="true" />
        </button>
        <div
          className="report-nav__track"
          id="report-nav-track"
          ref={trackRef}
          role="group"
          aria-label="章节列表"
        >
          {SECTIONS.filter((section) => V16_SECTION_IDS.has(section.id)).map((section, index) => {
            const isActive = active === section.id;
            return (
              <button
                key={section.id}
                type="button"
                className={cn('report-nav__item', isActive && 'is-active')}
                aria-current={isActive ? 'location' : undefined}
                onClick={() => onJump(section.id)}
              >
                <span className="report-nav__no" aria-hidden="true">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span>{section.label}</span>
              </button>
            );
          })}
        </div>
        <button
          type="button"
          className="report-nav__arrow report-nav__arrow--next"
          aria-label="向后查看章节"
          aria-controls="report-nav-track"
          disabled={!canNext}
          onClick={() => scrollTrack(1)}
        >
          <ChevronRight size={16} aria-hidden="true" />
        </button>
      </div>
    </nav>
  );
}

/* ------------------------------------------------------------------ */
/* 01 · Hero                                                           */
/* ------------------------------------------------------------------ */

function ReportHero({ data }: { data: NormalizedReport }) {
  const facetSummary = data.facets?.summary as any;
  const coverage = facetSummary?.coverage ?? null;
  const polarity = facetSummary?.polarity ?? null;
  const workbench = data.workbench;
  const workbenchScore = workbench && typeof workbench.score === 'number' ? workbench.score : null;
  const hasWorkbenchScore = workbenchScore !== null;
  const workbenchHeadline =
    workbench?.verdict === 'good'
      ? '贴近预期，仍可精修'
      : workbench?.verdict === 'ok'
        ? '与约定尚有偏差'
        : '离你的预期还有距离';
  const hitCount = Number.isFinite(Number(coverage?.markCount))
    ? Number(coverage.markCount)
    : data.stats.totalHits;
  const mappedHits = Number(coverage?.mappedHits ?? 0);
  const unmappedHits = Number(coverage?.unmappedHits ?? 0);
  const taggedRate = hitCount > 0 ? Math.round((mappedHits / hitCount) * 1000) / 10 : 0;
  const ratedCount = Number(polarity?.rated ?? 0);
  const unratedCount = Number(polarity?.unrated ?? 0);
  const polarityAverage = polarity?.average == null ? '—' : String(polarity.average);
  const paragraphNote = data.paragraphs.length > 0 ? `已标注 ${data.paragraphs.length} 段` : '暂无逐段标注';
  const highlights: string[] = [];
  const slices: Array<[string, string]> = [
    ['domains', '客观领域'],
    ['descriptionObjects', '描写对象'],
    ['aestheticTones', '美学基调'],
    ['pos', '词性'],
  ];
  for (const [key, title] of slices) {
    const rows = facetSummary?.[key];
    if (!Array.isArray(rows)) continue;
    for (const row of rows.slice(0, 2)) {
      if (row?.label) highlights.push(`${title} · ${row.label} ${fmtInt(row.count ?? 0)} 次`);
    }
  }

  const items: Array<{ label: string; value: string; unit: string; note: string }> = [
    {
      label: '正文字数',
      value: fmtInt(data.stats.wordCount),
      unit: '字',
      note: `对话 ${fmtInt(data.stats.dialogueChars)} 字 · 非对话 ${fmtInt(data.stats.nonDialogueChars)} 字`,
    },
    { label: '段落', value: fmtInt(data.stats.paragraphCount), unit: '段', note: paragraphNote },
    { label: '七维命中', value: fmtInt(hitCount), unit: '次', note: `${fmtInt(facetSummary?.uniqueWords ?? 0)} 个不同词` },
    { label: '已标定极性', value: fmtInt(ratedCount), unit: '次', note: `均值 ${polarityAverage} · 仅计已标定项` },
    { label: '未标注极性', value: fmtInt(unratedCount), unit: '次', note: 'null 不按 0 计 · 不参与均值' },
    { label: '映射覆盖', value: `${taggedRate}`, unit: '%', note: `未命中 ${fmtInt(unmappedHits)} 次 · 可补录登记表` },
  ];
  const ringScore = hasWorkbenchScore ? workbenchScore : taggedRate;
  const ringLabel = hasWorkbenchScore ? '综合达成度' : '词库映射';
  const ringUnit = hasWorkbenchScore ? '/ 100' : '%';
  const ringNote = hasWorkbenchScore
    ? `由 ${fmtInt(workbench?.enabledRuleCount ?? 0)} 项启用规则等权合成 · 达标 ${fmtInt(workbench?.passCount ?? 0)} / 有偏差 ${fmtInt(workbench?.warnCount ?? 0)} / 未达标 ${fmtInt(workbench?.failCount ?? 0)}`
    : `已映射 ${fmtInt(mappedHits)} / ${fmtInt(hitCount)} 处 · 只展示可复算的映射结果`;

  return (
    <section
      id="report-overview"
      className="report-hero report-hero--v16"
      aria-labelledby="report-hero-title"
    >
      <div className="report-hero__wash" aria-hidden="true" />
      <div className="report-hero__ornament" aria-hidden="true">
        七
      </div>
      <div className="report-hero__top">
        <div className="report-hero__kicker">
          <span className="report-hero__kicker-no" aria-hidden="true">
            01
          </span>
          <span className="report-hero__kicker-line" aria-hidden="true" />
          <span>作者工作台 × 七维词库 · AUTHOR WORKBENCH</span>
        </div>
        <span className="report-hero__stamp">
          {data.facets?.schemaVersion?.startsWith('2.0') ? '七维口径 · v1.7' : '旧版快照 · 建议重新审校'}
        </span>
      </div>

      <div className="report-hero__grid">
        <div className="report-hero__score">
          <ScoreRing
            score={ringScore}
            label={ringLabel}
            unit={ringUnit}
            ariaLabel={hasWorkbenchScore ? `综合达成度 ${workbenchScore} 分，按作者自设目标计算` : `七维标签映射覆盖 ${taggedRate}%`}
          />
          <p className="report-hero__score-cap">
            {ringNote}
          </p>
        </div>
        <div className="report-hero__verdict">
          <div className="report-hero__badge-row">
            <Badge tone="info" dot size="md">
              作者工作台对照 · Taxonomy 2.0
            </Badge>
            <span className="report-hero__badge-sep" aria-hidden="true" />
            <span className="report-hero__verdict-en">YOUR SCALE, YOUR EXPECTATIONS</span>
          </div>
          <h2 className="report-hero__headline" id="report-hero-title">
            {data.facets ? (workbench ? (hasWorkbenchScore ? workbenchHeadline : '尚未设定可计分目标') : '从七维词库看这一章') : '这份报告还没有七维快照'}
          </h2>
          <p className="report-hero__summary">
            {data.facets
              ? workbench
                ? `本篇共 ${fmtInt(data.stats.wordCount)} 字、${fmtInt(data.stats.paragraphCount)} 段。七维词库命中 ${fmtInt(hitCount)} 次，涉及 ${fmtInt(facetSummary?.uniqueWords ?? 0)} 个不同词；已标定极性 ${fmtInt(ratedCount)} 处，未标注 ${fmtInt(unratedCount)} 处（不按 0 计，均值为 ${polarityAverage}）。综合达成度对照的是你在工作台设定的目标：${workbench.summary}`
                : `本篇共 ${fmtInt(data.stats.wordCount)} 字、${fmtInt(data.stats.paragraphCount)} 段。七维词库命中 ${fmtInt(hitCount)} 次，涉及 ${fmtInt(facetSummary?.uniqueWords ?? 0)} 个不同词；已标定极性 ${fmtInt(ratedCount)} 处，未标注 ${fmtInt(unratedCount)} 处（不按 0 计，均值为 ${polarityAverage}）。这份报告生成于作者工作台对照之前，请返回审校台重新审校以查看自设目标达成度。`
              : '旧版报告没有保存七维标签、极性与画像，也没有按七维口径计算的工作台对照。请回到审校台重新审校；旧七库与旧五级评语不会在这里继续展示。'}
          </p>
          {highlights.length > 0 && (
            <div className="report-strengths">
              <div className="report-strengths__title">
                <Sparkles size={13} aria-hidden="true" />
                <span>本次词库速写 · 仅列命中靠前的切片</span>
              </div>
              <ul className="report-strengths__list">
                {highlights.map((item, index) => (
                  <li key={`${index}-${item.slice(0, 12)}`}>
                    <CircleCheck size={15} aria-hidden="true" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>

      <div className="report-hero__stats" role="group" aria-label="关键数据">
        {items.map((item) => (
          <div className="report-hero__stat" key={item.label}>
            <span className="report-hero__stat-label">{item.label}</span>
            <span className="report-hero__stat-value">
              {item.value}
              <small>{item.unit}</small>
            </span>
            <span className="report-hero__stat-note">{item.note}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 02 · Element shares                                                 */
/* ------------------------------------------------------------------ */

function ShareRow({ share, index }: { share: NormalizedShare; index: number }) {
  const status = SHARE_STATUS[share.status];
  const roundedDiff = Math.round(share.diff * 10) / 10;
  const deltaKind = Math.abs(roundedDiff) < 0.05 ? 'even' : roundedDiff > 0 ? 'above' : 'below';
  const deltaText =
    deltaKind === 'even'
      ? '与目标持平'
      : `${deltaKind === 'above' ? '高于' : '低于'}目标 ${fmtAbs(roundedDiff)} 个百分点`;

  return (
    <li
      className={cn('share-row', `share-row--${share.status}`, !share.enabled && 'share-row--off')}
      style={{ '--el-color': share.color, '--el-soft': share.soft } as CSSProperties}
    >
      <span className="share-row__no" aria-hidden="true">
        {String(index + 1).padStart(2, '0')}
      </span>
      <div className="share-row__head">
        <span className="share-row__swatch" aria-hidden="true" />
        <div className="share-row__titles">
          <h3 className="share-row__label">{share.label}</h3>
          <p className="share-row__hint">{share.hint}</p>
        </div>
        {share.enabled ? (
          <Badge tone={status.tone} dot>
            {status.label}
          </Badge>
        ) : (
          <Badge tone="neutral">未开启</Badge>
        )}
      </div>

      {share.enabled ? (
        <>
          <div className="share-row__chart">
            <div className="share-row__ruler" aria-hidden="true">
              <span />
              <span className="share-row__ruler-track">
                <span>0</span>
                <span>25</span>
                <span>50</span>
                <span>75</span>
                <span>100%</span>
              </span>
              <span />
            </div>
            <div className="share-bar">
              <span className="share-bar__label">目标</span>
              <span className="share-bar__track">
                <span className="share-bar__fill share-bar__fill--target" style={{ width: `${share.target}%` }} />
              </span>
              <span className="share-bar__value">{fmtPct(share.target)}%</span>
            </div>
            <div className="share-bar">
              <span className="share-bar__label">实际</span>
              <span className="share-bar__track">
                <span className="share-bar__fill share-bar__fill--actual" style={{ width: `${share.actual}%` }} />
              </span>
              <span className="share-bar__value share-bar__value--actual">{fmtPct(share.actual)}%</span>
            </div>
          </div>
          <div className="share-row__meta">
            <span className={cn('share-row__delta', `share-row__delta--${deltaKind}`)}>{deltaText}</span>
            <span
              className="share-row__chars"
              title="覆盖字数：归属本要素的全部字数，含未命中词库的字；不等于命中字数。"
            >
              覆盖 <strong>{fmtInt(share.matchedChars)}</strong> 字
            </span>
            {share.hitWordChars !== null && (
              <span
                className="share-row__hits"
                title="词库命中字数：归属本要素且真正命中词库的字数。"
              >
                词库命中 <strong>{fmtInt(share.hitWordChars)}</strong> 字
              </span>
            )}
            {share.note && <span className="share-row__note">{share.note}</span>}
          </div>
        </>
      ) : (
        <div className="share-row__off">
          <p>本篇未开启「{share.label}」，不设目标、不计偏差。</p>
          {share.note && <p className="share-row__note">{share.note}</p>}
        </div>
      )}
    </li>
  );
}

function SharesSection({ data }: { data: NormalizedReport }) {
  const enabledShares = data.shares.filter((share) => share.enabled);
  const actualSum = enabledShares.reduce((sum, share) => sum + Math.max(0, share.actual), 0);
  const visibleSegments = enabledShares.filter((share) => share.actual > 0);
  const hasHitWordChars = enabledShares.some((share) => share.hitWordChars !== null);

  return (
    <section id="report-balance" className="report-section" aria-labelledby="report-balance-title">
      <SectionHead
        id="report-balance"
        no="02"
        kicker="ELEMENT BALANCE · 配比对照"
        icon={<Scale size={20} />}
        title="五要素配比对照"
        description="写之前的约定，和写出来之后的样子，放在同一把尺上量一量。"
        aside={
          <span className="report-sec-count">
            已开启 <strong>{enabledShares.length}</strong> / 5 项
          </span>
        }
      />
      <div className="shares-board">
        <div className="shares-overview">
          <div className="shares-overview__head">
            <div className="shares-overview__title">
              <MiniKicker>实际配比构成</MiniKicker>
              <span className="shares-overview__hint">实心为实际占比 · 斜纹为目标占比</span>
            </div>
            {enabledShares.length > 0 && (
              <ul className="shares-overview__legend">
                {enabledShares.map((share) => (
                  <li key={share.key}>
                    <i aria-hidden="true" style={{ background: share.color }} />
                    <span>{share.shortLabel}</span>
                    <strong>{fmtPct(share.actual)}%</strong>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {actualSum > 0 ? (
            <div
              className="shares-overview__bar"
              role="img"
              aria-label={`实际配比构成：${visibleSegments
                .map((share) => `${share.label} ${fmtPct(share.actual)}%`)
                .join('，')}`}
            >
              {visibleSegments.map((share) => (
                <span
                  key={share.key}
                  style={{
                    width: `${(Math.max(0, share.actual) / actualSum) * 100}%`,
                    background: share.color,
                  }}
                />
              ))}
            </div>
          ) : (
            <p className="shares-overview__empty">这份报告没有记录到可用的实际配比数据。</p>
          )}
        </div>

        <ul className="share-list">
          {data.shares.map((share, index) => (
            <ShareRow key={share.key} share={share} index={index} />
          ))}
        </ul>

        <p className="shares-note" role="note">
          <Info size={13} aria-hidden="true" />
          <span>
            <strong>口径说明：</strong>“覆盖”是归属该要素的全部字数（含未命中词库的字）；
            {hasHitWordChars
              ? '“词库命中”才是其中真正命中词库的字数；'
              : '本报告未记录词库命中字数，仅显示覆盖字数；'}
            占比按覆盖字数 ÷ 全文非空白字数计算。
          </span>
        </p>

        <p className="report-section__foot">
          <Info size={13} aria-hidden="true" />
          <span>
            {data.methodNote && <span>{data.methodNote} </span>}
            占比按非空白字符数计算；实际与目标相差 5 个百分点以内为达标，12 以内为略偏，超过 12 为未达标。
          </span>
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 03 · Language checks                                                */
/* ------------------------------------------------------------------ */

function LangBlockHead({
  no,
  kicker,
  title,
  titleId,
  badge,
  extra,
}: {
  no: string;
  kicker: string;
  title: string;
  titleId: string;
  badge?: ReactNode;
  extra?: ReactNode;
}) {
  return (
    <div className="lang-block__head">
      <div className="lang-block__titles">
        <span className="lang-block__no" aria-hidden="true">
          {no}
        </span>
        <div className="lang-block__heading">
          <MiniKicker>{kicker}</MiniKicker>
          <h3 className="lang-block__title" id={titleId}>
            {title}
          </h3>
        </div>
      </div>
      <div className="lang-block__badges">
        {extra}
        {badge}
      </div>
    </div>
  );
}

function LangUnavailable({ legacy, what }: { legacy: boolean; what: string }) {
  return (
    <div className="report-inline-empty lang-unavailable">
      <History size={18} aria-hidden="true" />
      <p>
        {legacy
          ? `这份旧报告没有记录「${what}」数据，无法还原当时的校验结果。重新审校一次即可生成。`
          : `这份报告没有记录「${what}」数据，本次无法展示该项结果。重新审校一次即可生成。`}
      </p>
    </div>
  );
}

function OccurrenceQuote({
  occurrence,
  paragraphs,
}: {
  occurrence: NormalizedOccurrence;
  paragraphs: AnnotatedParagraph[];
}) {
  const paragraph =
    paragraphs.find((p) => p && typeof p.index === 'number' && p.index === occurrence.paragraphIndex) ??
    paragraphs[occurrence.paragraphIndex];
  const source = text(paragraph?.text);
  let hitStart = clamp(Math.round(occurrence.start), 0, source.length);
  let hitEnd = clamp(Math.round(occurrence.end), 0, source.length);
  if (hitEnd < hitStart) hitEnd = hitStart;
  let hit = source.slice(hitStart, hitEnd);
  if (!hit && occurrence.text) {
    const found = source.indexOf(occurrence.text);
    if (found >= 0) {
      hit = occurrence.text;
      hitStart = found;
      hitEnd = found + occurrence.text.length;
    } else {
      hit = occurrence.text;
    }
  }
  if (!hit) hit = '……';
  const before = source ? source.slice(Math.max(0, hitStart - 22), hitStart) : '';
  const after = source ? source.slice(hitEnd, hitEnd + 30) : '';
  const clippedBefore = source.length > 0 && hitStart > 22;
  const clippedAfter = source.length > 0 && hitEnd + 30 < source.length;
  return (
    <p className="lang-occ__quote">
      {clippedBefore && <span aria-hidden="true">…</span>}
      {before}
      <mark>{hit}</mark>
      {after}
      {clippedAfter && <span aria-hidden="true">…</span>}
    </p>
  );
}

function SentimentCheckBlock({
  check,
  legacy,
}: {
  check: NormalizedSentimentCheck;
  legacy: boolean;
}) {
  const overall = STATUS_META[check.status];
  const OverallIcon = overall.Icon;
  const enabledRows = check.rows.filter((row) => row.enabled);
  const actualSum = enabledRows.reduce((sum, row) => sum + Math.max(0, row.actual), 0);
  const visibleRows = enabledRows.filter((row) => row.actual > 0);

  return (
    <article className="lang-block report-panel" aria-labelledby="lang-sentiment-title">
      <LangBlockHead
        no="3.1"
        kicker="SENTIMENT SHARE"
        title="词性占比要求"
        titleId="lang-sentiment-title"
        badge={
          check.available ? (
            <Badge tone={overall.tone} icon={<OverallIcon size={12} aria-hidden="true" />}>
              {overall.label}
            </Badge>
          ) : (
            <Badge tone="neutral">未记录</Badge>
          )
        }
      />
      {!check.available ? (
        <LangUnavailable legacy={legacy} what="词性占比要求" />
      ) : (
        <>
          <p className="lang-lead">
            按<strong>已启用</strong>的情感倾向归一；<strong>中性始终计入</strong>。未启用的倾向不参与占比与评分，但仍保留命中数。
          </p>
          {actualSum > 0 ? (
            <div
              className="lang-bar"
              role="img"
              aria-label={`实际情感占比：${visibleRows
                .map((row) => `${row.label} ${fmtPct(row.actual)}%`)
                .join('，')}`}
            >
              {visibleRows.map((row) => (
                <span
                  key={row.key}
                  style={{
                    width: `${(Math.max(0, row.actual) / actualSum) * 100}%`,
                    background: SENTIMENT_MAP[row.key].color,
                  }}
                />
              ))}
            </div>
          ) : (
            <p className="lang-lead lang-lead--muted">全文暂无情感词命中，实际占比均按 0% 计。</p>
          )}
          <div className="lang-table-wrap">
            <table className="lang-table lang-sentiment">
              <caption className="sr-only">词性占比要求：目标、实际、偏差、命中数与状态</caption>
              <thead>
                <tr>
                  <th scope="col">情感倾向</th>
                  <th scope="col">目标</th>
                  <th scope="col">实际</th>
                  <th scope="col">偏差</th>
                  <th scope="col">命中</th>
                  <th scope="col">状态</th>
                </tr>
              </thead>
              <tbody>
                {check.rows.map((row) => {
                  const meta = STATUS_META[row.status];
                  const RowIcon = meta.Icon;
                  const delta =
                    Math.abs(row.diff) < 0.05
                      ? '±0'
                      : `${row.diff > 0 ? '+' : '−'}${fmtAbs(row.diff)}`;
                  return (
                    <tr
                      key={row.key}
                      className={cn(
                        !row.enabled && 'is-off',
                        row.enabled && row.status === 'warn' && 'is-warn',
                        row.enabled && row.status === 'fail' && 'is-fail',
                      )}
                    >
                      <th scope="row">
                        <span className="lang-sentiment__label">
                          <i
                            className="lang-sentiment__dot"
                            aria-hidden="true"
                            style={{ background: SENTIMENT_MAP[row.key].color }}
                          />
                          <span>{row.label}</span>
                        </span>
                        {row.note && <span className="lang-sentiment__note">{row.note}</span>}
                      </th>
                      <td className="lang-num">{row.enabled ? `${fmtPct(row.target)}%` : '—'}</td>
                      <td className="lang-num">{row.enabled ? `${fmtPct(row.actual)}%` : '—'}</td>
                      <td className="lang-num">
                        {row.enabled ? (
                          <span
                            className={cn(
                              'lang-diff',
                              Math.abs(row.diff) < 0.05 ? 'is-even' : row.diff > 0 ? 'is-up' : 'is-down',
                            )}
                          >
                            {delta}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="lang-num">{fmtInt(row.count)} 次</td>
                      <td>
                        {row.enabled ? (
                          <Badge tone={meta.tone} icon={<RowIcon size={11} aria-hidden="true" />}>
                            {meta.label}
                          </Badge>
                        ) : (
                          <Badge tone="neutral">未启用</Badge>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {check.detail && (
            <p className="lang-detail">
              <Info size={13} aria-hidden="true" />
              <span>{check.detail}</span>
            </p>
          )}
          <p className="lang-footnote">
            偏差 = 实际占比 − 目标占比（百分点）。相差 5 个百分点以内为通过，12 以内为提醒，超过 12 为未通过；目标大于 0 却零命中记未通过。
          </p>
        </>
      )}
    </article>
  );
}

function RepetitionSharePanel({ share }: { share: NormalizedRepetitionShare }) {
  const status = REP_PANEL_STATUS[share.status];
  const StatusIcon = share.status === 'fail' ? CircleX : share.status === 'warn' ? TriangleAlert : CircleCheck;

  return (
    <div className="lang-rep__panel">
      <div className="lang-rep__head">
        <div className="lang-rep__heading">
          <MiniKicker>SHARE BY WORD CLASS</MiniKicker>
          <h4 className="lang-rep__title">单类词频占比</h4>
          <p className="lang-rep__rule">同一词性类别里，单个词的占比 ≤ {fmtPct(share.limit)}%</p>
        </div>
        {share.enabled ? (
          <Badge tone={status.tone} icon={<StatusIcon size={12} aria-hidden="true" />}>
            {status.label}
          </Badge>
        ) : (
          <Badge tone="neutral">未启用</Badge>
        )}
      </div>

      {!share.enabled ? (
        <p className="lang-lead lang-lead--muted">
          单类词频占比校验未启用：在工作台开启后，这里会列出各类别占比最高的词与超限情况。
        </p>
      ) : (
        <>
          {share.detail && (
            <p className="lang-detail">
              <Info size={13} aria-hidden="true" />
              <span>{share.detail}</span>
            </p>
          )}
          <ul className="lang-scopes" aria-label="词性类别命中与评估情况">
            {share.scopes.map((scope) => (
              <li key={scope.wordClass} className={cn('lang-scope', !scope.evaluated && 'is-silent')}>
                <span className="lang-scope__class">{scope.wordClass}</span>
                <span className="lang-scope__hits">
                  <strong>{fmtInt(scope.totalHits)}</strong>
                  <span className="lang-scope__unit"> 次命中</span>
                </span>
                <span className={cn('lang-scope__flag', scope.evaluated && 'is-on')}>
                  {scope.evaluated ? '参与评估' : '不足 4 次 · 不触发'}
                </span>
              </li>
            ))}
          </ul>
          {share.items.length === 0 ? (
            <p className="report-inline-empty lang-empty">
              <CircleCheck size={17} aria-hidden="true" />
              <span>
                {share.scopes.some((scope) => scope.evaluated)
                  ? `已评估的类别里，没有词的占比超过 ${fmtPct(share.limit)}%，未超限。`
                  : '各类别总命中都不足 4 次，占比校验暂不触发，未超限。'}
              </span>
            </p>
          ) : (
            <div className="lang-table-wrap">
              <table className="lang-table lang-rep__table">
                <caption className="sr-only">
                  单类词频占比：各词性类别中占比最高的词（上限 {fmtPct(share.limit)}%）
                </caption>
                <thead>
                  <tr>
                    <th scope="col">词</th>
                    <th scope="col">次数</th>
                    <th scope="col">占比</th>
                    <th scope="col">判定</th>
                    <th scope="col">相近词替换</th>
                  </tr>
                </thead>
                <tbody>
                  {share.items.map((item) => (
                    <tr key={item.key} className={cn(item.over && 'is-over')}>
                      <td>
                        <span className="lang-item__term">{item.word}</span>
                        <span className="lang-item__meta">
                          {[item.wordClass, item.category ? CATEGORY_MAP[item.category].label : null]
                            .filter(Boolean)
                            .join(' · ') || '—'}
                        </span>
                      </td>
                      <td className="lang-num">{fmtInt(item.count)} 次</td>
                      <td className="lang-num">{fmtPct(item.share)}%</td>
                      <td>
                        <span className={cn('lang-flag', item.over && 'lang-flag--over')}>
                          {item.over ? '超限' : '未超限'}
                        </span>
                      </td>
                      <td>
                        <span className="lang-item__alt">
                          {item.alternatives.length > 0 ? (
                            item.alternatives.map((alt) => (
                              <span className="lang-chip" key={alt}>
                                {alt}
                              </span>
                            ))
                          ) : (
                            <span className="lang-item__none">—</span>
                          )}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="lang-footnote">
            占比 = 该词命中次数 ÷ 所属词性类别总命中。类别总命中不足 4 次时不触发占比校验；仅列出占比最高的一批词。
          </p>
        </>
      )}
    </div>
  );
}

function RepetitionCountPanel({ count }: { count: NormalizedRepetitionCount }) {
  const status = REP_PANEL_STATUS[count.status];
  const StatusIcon = count.status === 'fail' ? CircleX : count.status === 'warn' ? TriangleAlert : CircleCheck;

  return (
    <div className="lang-rep__panel">
      <div className="lang-rep__head">
        <div className="lang-rep__heading">
          <MiniKicker>REPEATED WORDS</MiniKicker>
          <h4 className="lang-rep__title">单词重复次数</h4>
          <p className="lang-rep__rule">同一个词全文出现 ≤ {fmtInt(count.limit)} 次</p>
        </div>
        {count.enabled ? (
          <Badge tone={status.tone} icon={<StatusIcon size={12} aria-hidden="true" />}>
            {status.label}
          </Badge>
        ) : (
          <Badge tone="neutral">未启用</Badge>
        )}
      </div>

      {!count.enabled ? (
        <p className="lang-lead lang-lead--muted">
          单词重复次数校验未启用：在工作台开启后，这里会列出重复次数最多的词与超限情况。
        </p>
      ) : (
        <>
          {count.detail && (
            <p className="lang-detail">
              <Info size={13} aria-hidden="true" />
              <span>{count.detail}</span>
            </p>
          )}
          {count.items.length === 0 ? (
            <p className="report-inline-empty lang-empty">
              <CircleCheck size={17} aria-hidden="true" />
              <span>没有出现超过 {fmtInt(count.limit)} 次的词，未超限。</span>
            </p>
          ) : (
            <div className="lang-table-wrap">
              <table className="lang-table lang-rep__table lang-rep__table--count">
                <caption className="sr-only">
                  单词重复次数：出现次数最多的词（上限 {fmtInt(count.limit)} 次）
                </caption>
                <thead>
                  <tr>
                    <th scope="col">词</th>
                    <th scope="col">次数</th>
                    <th scope="col">判定</th>
                    <th scope="col">相近词替换</th>
                  </tr>
                </thead>
                <tbody>
                  {count.items.map((item) => (
                    <tr key={item.key} className={cn(item.over && 'is-over')}>
                      <td>
                        <span className="lang-item__term">{item.word}</span>
                        <span className="lang-item__meta">
                          {item.category ? CATEGORY_MAP[item.category].label : '—'}
                        </span>
                      </td>
                      <td className="lang-num">{fmtInt(item.count)} 次</td>
                      <td>
                        <span className={cn('lang-flag', item.over && 'lang-flag--over')}>
                          {item.over ? '超限' : '未超限'}
                        </span>
                      </td>
                      <td>
                        <span className="lang-item__alt">
                          {item.alternatives.length > 0 ? (
                            item.alternatives.map((alt) => (
                              <span className="lang-chip" key={alt}>
                                {alt}
                              </span>
                            ))
                          ) : (
                            <span className="lang-item__none">—</span>
                          )}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="lang-footnote">
            {count.overCount > 0
              ? `共有 ${fmtInt(count.overCount)} 个词超过 ${fmtInt(count.limit)} 次上限。`
              : `共 ${fmtInt(count.items.length)} 个词上榜，均在 ${fmtInt(count.limit)} 次上限以内。`}
            同一个词在不同类别里分开计数。
          </p>
        </>
      )}
    </div>
  );
}

function RepetitionBlock({
  repetition,
  legacy,
}: {
  repetition: NormalizedRepetition;
  legacy: boolean;
}) {
  const { share, count } = repetition;
  const available = share.available || count.available;
  const enabledStatuses = [share, count]
    .filter((panel) => panel.available && panel.enabled)
    .map((panel) => panel.status);
  const enabledPanels = enabledStatuses.length;
  const anyOver = share.items.some((item) => item.over) || count.items.some((item) => item.over);
  let badge: ReactNode = <Badge tone="neutral">未记录</Badge>;
  if (available) {
    if (enabledPanels === 0) {
      badge = <Badge tone="neutral">未启用</Badge>;
    } else if (enabledStatuses.includes('fail')) {
      badge = (
        <Badge tone="danger" icon={<CircleX size={12} aria-hidden="true" />}>
          未通过
        </Badge>
      );
    } else if (anyOver || enabledStatuses.includes('warn')) {
      badge = (
        <Badge tone="warning" icon={<TriangleAlert size={12} aria-hidden="true" />}>
          有超限
        </Badge>
      );
    } else {
      badge = (
        <Badge tone="positive" icon={<CircleCheck size={12} aria-hidden="true" />}>
          未超限
        </Badge>
      );
    }
  }

  return (
    <article className="lang-block report-panel" aria-labelledby="lang-repetition-title">
      <LangBlockHead
        no="3.2"
        kicker="WORD REPETITION"
        title="用词复用"
        titleId="lang-repetition-title"
        extra={available ? <span className="lang-block__meta">已启用 {enabledPanels} / 2 项</span> : undefined}
        badge={badge}
      />
      {!available ? (
        <LangUnavailable legacy={legacy} what="用词复用" />
      ) : (
        <>
          <p className="lang-lead">
            看两类“用词偷懒”：一种是在同一词性类别里过度依赖某个词，一种是同一个词反复出现。只统计{' '}
            {count.minWordLength} 字及以上的词，同形词跨类别分开计数。
          </p>
          <p className="lang-rep__print-note">
            <Info size={13} aria-hidden="true" />
            <span>
              {anyOver
                ? '打印版仅列示超限词条，未超限词条已省略；完整词频明细请在报告页查看。'
                : '本次用词复用未发现超限词条：打印版省略两张词频明细表，仅保留上述校验摘要；完整明细请在报告页查看。'}
            </span>
          </p>
          <div className="lang-rep">
            {share.available ? (
              <RepetitionSharePanel share={share} />
            ) : (
              <div className="lang-rep__panel">
                <LangUnavailable legacy={legacy} what="单类词频占比" />
              </div>
            )}
            {count.available ? (
              <RepetitionCountPanel count={count} />
            ) : (
              <div className="lang-rep__panel">
                <LangUnavailable legacy={legacy} what="单词重复次数" />
              </div>
            )}
          </div>
        </>
      )}
    </article>
  );
}

function EuropeanizedBlock({
  result,
  paragraphs,
  legacy,
}: {
  result: NormalizedEuropeanized;
  paragraphs: AnnotatedParagraph[];
  legacy: boolean;
}) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const overall = STATUS_META[result.status];
  const OverallIcon = overall.Icon;
  const detected = result.patterns.filter((pattern) => pattern.count > 0);
  const expandable = detected.filter((pattern) => pattern.occurrences.length > 0);
  const allOpen = expandable.length > 0 && expandable.every((pattern) => !collapsed[pattern.key]);
  const someOpen = expandable.some((pattern) => !collapsed[pattern.key]);
  const toggleAll = () => {
    if (allOpen) {
      const next: Record<string, boolean> = {};
      expandable.forEach((pattern) => {
        next[pattern.key] = true;
      });
      setCollapsed(next);
    } else {
      setCollapsed({});
    }
  };

  return (
    <article className="lang-block report-panel" aria-labelledby="lang-europeanized-title">
      <LangBlockHead
        no="3.3"
        kicker="EUROPEANIZED SYNTAX"
        title="欧化句式校验"
        titleId="lang-europeanized-title"
        extra={
          result.available ? (
            <span className="lang-block__meta">
              {result.total > 0 ? `共检出 ${fmtInt(result.total)} 处` : '未检出'}
            </span>
          ) : undefined
        }
        badge={
          !result.available ? (
            <Badge tone="neutral">未记录</Badge>
          ) : (
            <Badge tone={overall.tone} icon={<OverallIcon size={12} aria-hidden="true" />}>
              {overall.label}
            </Badge>
          )
        }
      />
      {!result.available ? (
        <LangUnavailable legacy={legacy} what="欧化句式校验" />
      ) : (
        <>
          {!result.penalized && (
            <div className="lang-allow-banner" role="note">
              <BadgeCheck size={18} aria-hidden="true" />
              <div>
                <strong>已允许非正式表达 · 仅作提示，不计分</strong>
                <p>当前开启了“允许非正式表达”，下列欧化句式只作提示，不参与评分与通过判定。</p>
              </div>
            </div>
          )}
          {result.detail && (
            <p className="lang-detail">
              <Info size={13} aria-hidden="true" />
              <span>{result.detail}</span>
            </p>
          )}
          {detected.length > 0 && expandable.length > 1 && (
            <div className="lang-pattern-tools">
              <button type="button" className="report-mini-btn lang-toggle-all" onClick={toggleAll}>
                {allOpen ? '全部收起引用' : '全部展开引用'}
              </button>
              <span className="lang-pattern-tools__hint">
                {someOpen ? '已展开的引用可逐卡收起' : '引用已全部收起'}
              </span>
            </div>
          )}
          <div className="lang-patterns">
            {result.patterns.map((pattern, index) => {
              const detectedPattern = pattern.count > 0;
              const open = pattern.occurrences.length > 0 && !collapsed[pattern.key];
              const patternMeta = STATUS_META[pattern.status];
              const PatternIcon = patternMeta.Icon;
              return (
                <article
                  key={pattern.key}
                  className={cn(
                    'lang-pattern',
                    detectedPattern ? 'is-detected' : 'is-clear',
                    detectedPattern && !result.penalized && 'is-hint',
                  )}
                >
                  <div className="lang-pattern__head">
                    <span className="lang-pattern__no" aria-hidden="true">
                      {String(index + 1).padStart(2, '0')}
                    </span>
                    <div className="lang-pattern__titles">
                      <h4 className="lang-pattern__name">{pattern.label}</h4>
                      <p className="lang-pattern__desc">{pattern.description}</p>
                    </div>
                    {!detectedPattern ? (
                      <Badge tone="positive" icon={<CircleCheck size={12} aria-hidden="true" />}>
                        未检出
                      </Badge>
                    ) : !result.penalized ? (
                      <Badge tone="info" icon={<Info size={12} aria-hidden="true" />}>
                        提示 · {fmtInt(pattern.count)} 处
                      </Badge>
                    ) : (
                      <Badge tone={patternMeta.tone} icon={<PatternIcon size={12} aria-hidden="true" />}>
                        检出 {fmtInt(pattern.count)} 处
                      </Badge>
                    )}
                  </div>
                  <p className="lang-pattern__suggestion">
                    <Lightbulb size={13} aria-hidden="true" />
                    <span>
                      <strong>改法</strong> · {pattern.suggestion}
                    </span>
                  </p>
                  {detectedPattern && pattern.occurrences.length > 0 && (
                    <>
                      <button
                        type="button"
                        className={cn('lang-pattern__toggle', open && 'is-open')}
                        aria-expanded={open}
                        aria-controls={`lang-occ-${pattern.key}`}
                        onClick={() =>
                          setCollapsed((prev) => ({ ...prev, [pattern.key]: !prev[pattern.key] }))
                        }
                      >
                        {open ? '收起引用' : `展开 ${pattern.occurrences.length} 处引用`}
                        <ChevronDown size={13} aria-hidden="true" />
                      </button>
                      <div id={`lang-occ-${pattern.key}`} className="lang-occ" hidden={!open}>
                        <ul className="lang-occ__list">
                          {pattern.occurrences.map((occurrence, i) => (
                            <li key={`${pattern.key}-${i}`} className="lang-occ__item">
                              <div className="lang-occ__meta">
                                <span className="lang-occ__para">第 {occurrence.paragraphIndex + 1} 段</span>
                                {occurrence.note && <span className="lang-occ__note">{occurrence.note}</span>}
                              </div>
                              <OccurrenceQuote occurrence={occurrence} paragraphs={paragraphs} />
                            </li>
                          ))}
                        </ul>
                      </div>
                    </>
                  )}
                  {detectedPattern && pattern.occurrences.length === 0 && (
                    <p className="lang-footnote lang-footnote--in-card">
                      检出 {fmtInt(pattern.count)} 处，但本次结果未附可定位的引用，请回到原文人工复核。
                    </p>
                  )}
                </article>
              );
            })}
          </div>
          <p className="lang-method">
            <Info size={13} aria-hidden="true" />
            <span>{result.methodNote}</span>
          </p>
        </>
      )}
    </article>
  );
}

function InformalBlock({
  informal,
  legacy,
}: {
  informal: NormalizedInformal;
  legacy: boolean;
}) {
  const allowed = informal.status === 'allowed';
  const allZero = informal.features.length > 0 && informal.features.every((feature) => feature.count === 0);

  return (
    <article className="lang-block report-panel" aria-labelledby="lang-informal-title">
      <LangBlockHead
        no="3.4"
        kicker="INFORMAL EXPRESSION"
        title="非正式表达"
        titleId="lang-informal-title"
        badge={
          !informal.available ? (
            <Badge tone="neutral">未记录</Badge>
          ) : allowed ? (
            <Badge tone="positive" icon={<BadgeCheck size={12} aria-hidden="true" />}>
              已允许非正式表达
            </Badge>
          ) : (
            <Badge tone="neutral" icon={<ShieldCheck size={12} aria-hidden="true" />}>
              严格 · 按正式书面语
            </Badge>
          )
        }
      />
      {!informal.available ? (
        <LangUnavailable legacy={legacy} what="非正式表达" />
      ) : (
        <>
          <div className={cn('lang-informal__banner', allowed ? 'is-allowed' : 'is-strict')}>
            <span className="lang-informal__banner-icon" aria-hidden="true">
              {allowed ? <BadgeCheck size={18} /> : <ShieldCheck size={18} />}
            </span>
            <div className="lang-informal__banner-body">
              <strong>{allowed ? '已允许非正式表达 · 口语痕迹仅作提示' : '当前按正式书面语口径审校'}</strong>
              <p>{informal.note}</p>
            </div>
          </div>

          {informal.features.length === 0 ? (
            <p className="report-inline-empty lang-empty">
              <CircleCheck size={17} aria-hidden="true" />
              <span>未检出明显口语特征。</span>
            </p>
          ) : (
            <>
              <p className="lang-subhead">
                <MessageSquareText size={14} aria-hidden="true" />
                口语特征
              </p>
              <ul className="lang-feats">
                {informal.features.map((feature) => (
                  <li key={feature.key} className={cn('lang-feat', feature.count === 0 && 'is-zero')}>
                    <div className="lang-feat__top">
                      <span className="lang-feat__label">{feature.label}</span>
                      <span className="lang-feat__count">
                        <strong>{fmtInt(feature.count)}</strong> 处
                      </span>
                    </div>
                    {feature.examples.length > 0 && (
                      <p className="lang-feat__examples">
                        {feature.examples.map((example) => `“${example}”`).join('、')}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
              {allZero && <p className="lang-footnote">未检出明显口语特征：以上各类计数均为 0。</p>}
            </>
          )}

          {informal.suggestions.length > 0 && (
            <>
              <p className="lang-subhead">
                <Lightbulb size={14} aria-hidden="true" />
                {allowed ? '表达建议' : '书面化建议'}
              </p>
              <ul className="lang-tips">
                {informal.suggestions.map((suggestion, index) => (
                  <li key={`${index}-${suggestion.slice(0, 10)}`}>
                    <span className="lang-tips__dot" aria-hidden="true" />
                    <span>{suggestion}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </article>
  );
}

function LanguageSection({ data }: { data: NormalizedReport }) {
  const {
    languageRules,
    languageCounts,
    europeanized,
    informal,
    languageLegacy,
    sentenceDiversity,
  } = data;
  const totalChecks = languageCounts.pass + languageCounts.warn + languageCounts.fail;

  return (
    <section
      id="report-language"
      className="report-section report-language"
      aria-labelledby="report-language-title"
    >
      <SectionHead
        id="report-language"
        no="03"
        kicker="LANGUAGE CHECK · 语言校验"
        icon={<Languages size={20} />}
        title="语言校验"
        description="只保留不依赖旧七库分类的句面检查：欧化句式、口语痕迹与句式多样性；不再统计旧五级情绪占比。"
        aside={
          languageRules.length > 0 ? (
            <span className="report-sec-count">
              已启用 <strong>{languageCounts.enabled}</strong> / {languageRules.length} 项
            </span>
          ) : undefined
        }
      />

      {languageLegacy && (
        <Notice tone="info">
          这份报告没有保存句式层面的语言检查数据（欧化句式、口语痕迹、句式多样性）。重新审校一次即可补全；不会恢复旧词性占比、旧分类复用与角色场景倾向。
        </Notice>
      )}

      {languageRules.length > 0 && (
        <div className="lang-tally">
          <div className="lang-tally__aside">
            <MiniKicker>LANGUAGE CHECK</MiniKicker>
            <h3 className="lang-tally__title">语言校验总览</h3>
            <p className="lang-tally__lead">
              共启用 <strong>{languageCounts.enabled}</strong> 项语言检查
              {totalChecks > 0 ? `：通过 ${languageCounts.pass} 项` : '。'}
              {languageCounts.warn > 0 ? `，提醒 ${languageCounts.warn} 项` : ''}
              {languageCounts.fail > 0 ? `，未通过 ${languageCounts.fail} 项` : ''}
              {totalChecks > 0 ? '。' : ''}
            </p>
            <div className="lang-tally__counts" role="group" aria-label="语言检查结果统计">
              {(['pass', 'warn', 'fail'] as CheckStatus[]).map((status) => {
                const meta = STATUS_META[status];
                const Icon = meta.Icon;
                return (
                  <span
                    key={status}
                    className={cn('lang-tally__count', `lang-tally__count--${status}`)}
                  >
                    <Icon size={13} aria-hidden="true" />
                    <strong>{languageCounts[status]}</strong>
                    <small>{meta.label}</small>
                  </span>
                );
              })}
            </div>
          </div>
          <ul className="lang-checks" aria-label="语言检查项">
            {languageRules.map((rule) => {
              const meta = STATUS_META[rule.status];
              const Icon = meta.Icon;
              return (
                <li
                  key={rule.key}
                  className={cn(
                    'lang-check',
                    `lang-check--${rule.status}`,
                    !rule.enabled && 'lang-check--off',
                  )}
                >
                  <span className="lang-check__icon" aria-hidden="true">
                    {rule.enabled ? <Icon size={14} /> : <Archive size={13} />}
                  </span>
                  <div className="lang-check__body">
                    <div className="lang-check__top">
                      <span className="lang-check__label">{rule.label}</span>
                      {rule.enabled ? (
                        <>
                          {rule.totalCount !== null && (
                            <span className="lang-check__tally">
                              {rule.passedCount !== null ? `${fmtInt(rule.passedCount)} / ` : ''}
                              {fmtInt(rule.totalCount)}
                            </span>
                          )}
                          <Badge tone={meta.tone}>{meta.label}</Badge>
                        </>
                      ) : (
                        <Badge tone="neutral">未启用</Badge>
                      )}
                    </div>
                    {rule.detail && <p className="lang-check__detail">{rule.detail}</p>}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <div className="lang-blocks">
        <EuropeanizedBlock result={europeanized} paragraphs={data.paragraphs} legacy={languageLegacy} />
        <InformalBlock informal={informal} legacy={languageLegacy} />
        <DiversitySummaryBlock diversity={sentenceDiversity} />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 04 · Polarity: character & scene tendencies / sentence diversity    */
/* ------------------------------------------------------------------ */

const BUCKET_META: Record<PolarityBucket, { label: string; color: string; soft: string }> = {
  positive: { label: '正面', color: 'var(--sent-positive)', soft: 'var(--sent-positive-soft)' },
  neutral: { label: '中性', color: 'var(--sent-neutral)', soft: 'var(--sent-neutral-soft)' },
  negative: { label: '负面', color: 'var(--sent-negative)', soft: 'var(--sent-negative-soft)' },
};

function scrollToReportSection(id: string) {
  if (typeof document === 'undefined') return;
  const target = document.getElementById(id);
  if (!target) return;
  const reduce =
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
}

function PolarityBadge({
  polarity,
  label,
  className,
}: {
  polarity: Polarity | null;
  label?: string;
  className?: string;
}) {
  const meta = polarity ? POLARITY_MAP[polarity] : null;
  return (
    <span className={cn('pol-badge', `pol-badge--${polarity ?? 'none'}`, className)}>
      {meta ? text(label).trim() || meta.label : text(label).trim() || '不标极性'}
    </span>
  );
}

function tallyPolarityProfiles(list: NormalizedPolarityProfile[]) {
  const active = list.filter((profile) => profile.enabled);
  return {
    total: list.length,
    enabled: active.length,
    disabled: list.length - active.length,
    pass: active.filter((profile) => profile.status === 'pass').length,
    warn: active.filter((profile) => profile.status === 'warn').length,
    fail: active.filter((profile) => profile.status === 'fail').length,
  };
}

function PolaritySummaryBlock({ check }: { check: NormalizedPolarityCheck }) {
  const status = POLARITY_STATUS[check.status];
  const charTally = tallyPolarityProfiles(check.characters);
  const sceneTally = tallyPolarityProfiles(check.scenes);
  const total = charTally.total + sceneTally.total;
  const enabled = charTally.enabled + sceneTally.enabled;
  // v4：逐角色启用；只要有一个启用项就算启用（不再用单一 character 组概括所有角色）。
  const active = check.enabled && enabled > 0;
  return (
    <article className="lang-block report-panel lang-block--link" aria-labelledby="lang-polarity-title">
      <LangBlockHead
        no="3.5"
        kicker="POLARITY TENDENCY"
        title="角色与场景倾向"
        titleId="lang-polarity-title"
        badge={
          check.available ? (
            active ? (
              <Badge tone={status.tone} dot>
                {status.label}
              </Badge>
            ) : (
              <Badge tone="neutral">未启用</Badge>
            )
          ) : (
            <Badge tone="neutral">旧版未包含</Badge>
          )
        }
      />
      {check.available ? (
        <>
          <p className="lang-lead">
            {active ? (
              <>
                已启用 <strong>{enabled}</strong> / {total} 项（角色启用 <strong>{charTally.enabled}</strong> /{' '}
                {charTally.total} 位：通过 {charTally.pass} · 提醒 {charTally.warn} · 未通过 {charTally.fail}；场景启用{' '}
                <strong>{sceneTally.enabled}</strong> / {sceneTally.total} 组：通过 {sceneTally.pass} · 提醒{' '}
                {sceneTally.warn} · 未通过 {sceneTally.fail}）；未归属命中{' '}
                <strong>{fmtInt(check.unattributed)}</strong> 次。
              </>
            ) : (
              <>
                倾向判定未启用，仍保留统计（角色 {charTally.total} 位、场景 {sceneTally.total} 组）；未归属命中{' '}
                <strong>{fmtInt(check.unattributed)}</strong> 次。
              </>
            )}
            {check.detail ? ` ${check.detail}` : ''}
          </p>
          <div className="lang-linkrow">
            <button
              type="button"
              className="lang-linkbtn"
              onClick={() => scrollToReportSection('report-polarity')}
            >
              查看每组的 5 级分布、三桶对照与语境敏感词
              <ChevronDown size={13} aria-hidden="true" />
            </button>
          </div>
        </>
      ) : (
        <p className="lang-lead lang-lead--muted">
          旧版报告未包含「角色与场景倾向」数据，无法还原五级极性与三桶对照；重新审校一次即可生成。
        </p>
      )}
    </article>
  );
}

function DiversitySummaryBlock({ diversity }: { diversity: NormalizedDiversity }) {
  const status = STATUS_META[diversity.status];
  const StatusIcon = status.Icon;
  const patternCount = diversity.patternViolations.length;
  const openingCount = diversity.openingViolations.length;
  return (
    <article className="lang-block report-panel lang-block--link" aria-labelledby="lang-diversity-title">
      <LangBlockHead
        no="3.6"
        kicker="SENTENCE DIVERSITY"
        title="句式多样性"
        titleId="lang-diversity-title"
        badge={
          diversity.available ? (
            diversity.enabled ? (
              <Badge tone={status.tone} dot>
                <StatusIcon size={12} aria-hidden="true" />
                {status.label}
              </Badge>
            ) : (
              <Badge tone="neutral">未启用</Badge>
            )
          ) : (
            <Badge tone="neutral">旧版未包含</Badge>
          )
        }
      />
      {diversity.available ? (
        <>
          <p className="lang-lead">
            共 <strong>{fmtInt(diversity.totalLines)}</strong> 句对白，<strong>{fmtInt(diversity.patternCount)}</strong>{' '}
            种句式；统计窗口 <strong>{fmtInt(diversity.windowSize)}</strong> 句，同句式上限{' '}
             <strong>{fmtInt(diversity.maxRepeat)}</strong> 次，违规窗口{' '}
            <strong>{fmtInt(diversity.violations.length)}</strong> 个（句式 {patternCount} 个
            {diversity.openingAvailable ? `、句首锚点 ${openingCount} 个` : ''}）。
            {!diversity.enabled ? '（检查未启用，仅保留统计）' : ''}
            {diversity.detail ? ` ${diversity.detail}` : ''}
          </p>
          <div className="lang-linkrow">
            <button
              type="button"
              className="lang-linkbtn"
              onClick={() => scrollToReportSection('rp-diversity-card')}
            >
              查看句式分布、句首锚点、违规窗口与每句列表
              <ChevronDown size={13} aria-hidden="true" />
            </button>
          </div>
        </>
      ) : (
        <p className="lang-lead lang-lead--muted">
          旧版报告未包含「句式多样性」数据，无法还原对白句式统计；重新审校一次即可生成。
        </p>
      )}
    </article>
  );
}

function PolarityProfileCard({
  profile,
  kind,
  index,
  onLocate,
}: {
  profile: NormalizedPolarityProfile;
  kind: 'character' | 'scene';
  index: number;
  onLocate: (position: number) => void;
}) {
  const tendency = TENDENCY_META[profile.tendency];
  const status = POLARITY_STATUS[profile.status];
  const total = Math.max(0, profile.totalHits);
  const visibleParagraphs = profile.paragraphIndexes.filter((value) => Number.isFinite(value));
  const kindLabel = kind === 'character' ? '角色' : '场景';
  const titleId = `rp-profile-${kind}-${index}`;
  const targetText = `${fmtPct(profile.target.positive)} / ${fmtPct(profile.target.neutral)} / ${fmtPct(profile.target.negative)}`;
  // 引擎对未启用组会把“未启用、不计分”的话同时写进 detail；卡头已有同义提示条，不再复读。
  const showDetail =
    Boolean(profile.detail) &&
    !(!profile.enabled && /未启用/.test(profile.detail) && /不计分/.test(profile.detail));

  return (
    <article
      className={cn(
        'rp-card',
        `rp-card--${profile.tendency}`,
        kind === 'scene' && 'rp-card--scene',
        !profile.enabled && 'rp-card--off',
      )}
      aria-labelledby={titleId}
      style={{ '--rp-color': tendency.color, '--rp-soft': tendency.soft } as CSSProperties}
      data-tendency={profile.tendency}
      data-enabled={profile.enabled ? 'true' : 'false'}
    >
      <header className="rp-card__head">
        <div className="rp-card__who">
          <span className="rp-card__kind">
            {kindLabel} {String(index + 1).padStart(2, '0')}
          </span>
          <h4 className="rp-card__name" id={titleId}>
            {profile.name}
          </h4>
          <div className="rp-card__badges">
            {profile.enabled ? (
              <Badge tone={status.tone} dot>
                {status.label}
              </Badge>
            ) : (
              <Badge tone="neutral">未启用 · 仅统计</Badge>
            )}
            {profile.dominant && (
              <PolarityBadge
                polarity={profile.dominant}
                label={`主极性 ${POLARITY_MAP[profile.dominant].label}`}
              />
            )}
            <span className="rp-card__hits">
              带极性命中 <strong>{fmtInt(total)}</strong> 次
            </span>
          </div>
        </div>
        <div className="rp-card__tendency">
          <span className="rp-card__tendency-kicker">主倾向</span>
          <strong className="rp-card__tendency-label">{profile.tendencyLabel || tendency.label}</strong>
          <span className="rp-card__tendency-hint">{tendency.hint}</span>
        </div>
      </header>

      <div className="rp-card__targets">
        <span className="rp-card__verdict">
          <span className="rp-card__verdict-label">判定</span>
          {profile.enabled ? (
            <Badge tone={POLARITY_VERDICT[profile.status].tone} dot>
              {POLARITY_VERDICT[profile.status].label}
            </Badge>
          ) : (
            <Badge tone="neutral">未启用 · 仅统计</Badge>
          )}
          {!profile.enabled && (
            <span className="rp-card__verdict-note">不计分、不参与总览，仅展示统计与倾向</span>
          )}
        </span>
        <span className="rp-card__targets-values">
          目标 正/中/负 = <strong>{targetText}</strong>
        </span>
      </div>

      {!profile.enabled && (
        <p className="rp-card__off-note">
          <Info size={13} aria-hidden="true" />
          <span>
            本{kindLabel}在写前设定中<b>未启用</b>倾向要求（未启用 · 仅统计），不计分、不参与总览；以下统计与倾向仍按实际文本展示，仅供参考。
          </span>
        </p>
      )}

      {(showDetail || profile.excerpt) && (
        <div className="rp-card__brief">
          {showDetail && <p className="rp-card__detail">{profile.detail}</p>}
          {profile.excerpt && (
            <blockquote className="rp-card__excerpt">
              <Quote size={12} aria-hidden="true" />
              <span>{profile.excerpt}</span>
            </blockquote>
          )}
        </div>
      )}

      <div className="rp-card__grid">
        <div className="rp-card__dist">
          <div className="rp-block-head">
            <span className="rp-block-head__label">5 级极性分布</span>
            <span className="rp-block-head__meta">
              共 {fmtInt(total)} 次带极性命中
              {profile.dominant ? ` · 主极性 ${POLARITY_MAP[profile.dominant].label}` : ''}
            </span>
          </div>
          {total > 0 ? (
            <>
              <div
                className="rp-dist"
                role="img"
                aria-label={`五级极性分布：${POLARITIES.map(
                  (meta) => `${meta.label} ${fmtInt(profile.counts[meta.key])} 次`,
                ).join('，')}`}
              >
                {POLARITIES.map((meta) => {
                  const value = profile.counts[meta.key];
                  if (value <= 0) return null;
                  return (
                    <span
                      key={meta.key}
                      style={{ width: `${(value / total) * 100}%`, background: meta.color }}
                      title={`${meta.label} ${fmtInt(value)} 次`}
                    />
                  );
                })}
              </div>
              <ul className="rp-dist-legend">
                {POLARITIES.map((meta) => {
                  const value = profile.counts[meta.key];
                  return (
                    <li key={meta.key} className="rp-dist-legend__item">
                      <span
                        className="rp-dist-legend__dot"
                        style={{ background: meta.color }}
                        aria-hidden="true"
                      />
                      <span className="rp-dist-legend__label">{meta.label}</span>
                      <strong>{fmtInt(value)}</strong>
                      <span className="rp-dist-legend__pct">
                        {total > 0 ? `${fmtPct((value / total) * 100)}%` : '0%'}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </>
          ) : (
            <p className="rp-empty">本组暂无带极性的命中，未着色；三桶配比按 0 计。</p>
          )}
        </div>

        <div className="rp-card__buckets">
          <div className="rp-block-head">
            <span className="rp-block-head__label">三桶实际 vs 目标</span>
            <span className="rp-block-head__meta">实心 = 实际占比 · 竖线 = 目标占比</span>
          </div>
          <ul className="rp-rows">
            {profile.rows.map((row) => {
              const meta = BUCKET_META[row.key] ?? BUCKET_META.neutral;
              const rowStatus = POLARITY_STATUS[row.status];
              const actualPct = clamp(row.actual, 0, 100);
              const targetPct = clamp(row.target, 0, 100);
              const diffText = `${row.diff > 0 ? '+' : ''}${row.diff.toFixed(1)}`;
              return (
                <li
                  key={row.key}
                  className={cn('rp-row', `rp-row--${row.key}`)}
                  style={
                    { '--rp-bucket': meta.color, '--rp-bucket-soft': meta.soft } as CSSProperties
                  }
                >
                  <div className="rp-row__top">
                    <span className="rp-row__dot" aria-hidden="true" />
                    <span className="rp-row__label">{row.label || meta.label}桶</span>
                    <span className="rp-row__count">{fmtInt(row.count)} 次</span>
                    <span className="rp-row__nums">
                      <span>
                        目标 <strong>{fmtPct(row.target)}%</strong>
                      </span>
                      <span>
                        实际 <strong>{fmtPct(row.actual)}%</strong>
                      </span>
                      <span
                        className={cn(
                          'rp-row__diff',
                          row.diff > 0 && 'is-plus',
                          row.diff < 0 && 'is-minus',
                        )}
                      >
                        偏差 {diffText}
                      </span>
                    </span>
                    {profile.enabled ? (
                      <span className={`rp-row__status rp-row__status--${row.status}`}>
                        {rowStatus.label}
                      </span>
                    ) : (
                      <span
                        className="rp-row__status rp-row__status--off"
                        title="未启用 · 仅统计，不参与达标判定"
                      >
                        仅统计
                      </span>
                    )}
                  </div>
                  <div
                    className="rp-row__track"
                    role="img"
                    aria-label={`${meta.label}桶：实际 ${fmtPct(row.actual)}%，目标 ${fmtPct(row.target)}%，偏差 ${diffText}`}
                  >
                    <span className="rp-row__fill" style={{ width: `${actualPct}%` }} />
                    <span className="rp-row__target" style={{ left: `${targetPct}%` }} />
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      </div>

      <div className="rp-card__meta">
        <div className="rp-meta__item">
          <span className="rp-meta__label">来源计数</span>
          <ul className="rp-source" aria-label="来源计数">
            <li>
              <span>对话</span>
              <strong>{fmtInt(profile.source.dialogue)}</strong>
            </li>
            <li>
              <span>归属</span>
              <strong>{fmtInt(profile.source.attribution)}</strong>
            </li>
            <li>
              <span>旁白</span>
              <strong>{fmtInt(profile.source.narration)}</strong>
            </li>
          </ul>
          {kind === 'scene' && <span className="rp-meta__note">仅说明</span>}
        </div>
        <div className="rp-meta__item rp-meta__item--paras">
          <span className="rp-meta__label">段落定位</span>
          {visibleParagraphs.length > 0 ? (
            <ul className="rp-paras" aria-label="段落定位">
              {visibleParagraphs.map((position) => (
                <li key={position}>
                  <button
                    type="button"
                    className="rp-para-btn"
                    onClick={() => onLocate(position)}
                    title={`跳到标注正文第 ${position + 1} 段并高亮`}
                  >
                    第 {position + 1} 段
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <span className="rp-meta__note">未记录到段落定位</span>
          )}
        </div>
      </div>

      <div className="rp-card__words">
        <div className="rp-block-head">
          <span className="rp-block-head__label">高频词 TOP {profile.topWords.length}</span>
          <span className="rp-block-head__meta">5 级极性徽章 · 语境敏感词可展开双例句</span>
        </div>
        {profile.topWords.length > 0 ? (
          <ul className="rp-words">
            {profile.topWords.map((word, wordIndex) => {
              const polarity = isPolarity(word.polarity) ? word.polarity : null;
              const categoryLabel =
                text(word.categoryLabel).trim() ||
                (word.category ? CATEGORY_MAP[word.category]?.label : '') ||
                '未标类目';
              const wordClass = text(word.wordClass).trim() || '未标词性';
              return (
                <li
                  key={`${word.word}-${wordIndex}`}
                  className={cn('rp-word', word.contextSensitive && 'rp-word--ctx')}
                >
                  <div className="rp-word__main">
                    <span className="rp-word__text">{word.word}</span>
                    <PolarityBadge polarity={polarity} label={word.polarityLabel} />
                    <span className="rp-word__times">×{fmtInt(count(word.count, 0))}</span>
                    <span className="rp-word__meta">
                      {categoryLabel}
                      <span aria-hidden="true"> · </span>
                      {wordClass}
                    </span>
                    {word.contextSensitive && (
                      <span className="rp-word__ctx-flag">
                        <TriangleAlert size={11} aria-hidden="true" />
                        语境敏感 · 待复核
                      </span>
                    )}
                  </div>
                  {word.contextSensitive && (
                    <details className="rp-word__examples">
                      <summary>展开语境双例句，人工复核默认倾向</summary>
                      <div className="rp-word__examples-body">
                        <p className="rp-word__example rp-word__example--pos">
                          <span className="rp-word__example-label">语境偏正</span>
                          <span>{text(word.contextPositive).trim() || '引擎未附正面例句'}</span>
                        </p>
                        <p className="rp-word__example rp-word__example--neg">
                          <span className="rp-word__example-label">语境偏负</span>
                          <span>{text(word.contextNegative).trim() || '引擎未附负面例句'}</span>
                        </p>
                      </div>
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="rp-empty">本组暂无带极性的命中词条。</p>
        )}
      </div>
    </article>
  );
}

function DiversityCard({
  diversity,
  paragraphs,
}: {
  diversity: NormalizedDiversity;
  paragraphs: AnnotatedParagraph[];
}) {
  const [open, setOpen] = useState(false);
  const [onlyViolations, setOnlyViolations] = useState(false);
  const status = STATUS_META[diversity.status];
  const StatusIcon = status.Icon;
  const lines = diversity.lines;
  // v4：violations 合并了 pattern 与 opening 两类；逐句列表/“只看违规相关句”只认 pattern 的
  // lineIndexes，绝不拿 opening 的 lineIndexes（其实是段落索引）去索引对白。
  const patternViolations = diversity.patternViolations;
  const openingViolations = diversity.openingViolations;
  const violationLineSet = useMemo(
    () => new Set(patternViolations.flatMap((violation) => violation.lineIndexes)),
    [patternViolations],
  );
  const patternOverSet = useMemo(
    () => new Set(patternViolations.map((violation) => violation.patternKey)),
    [patternViolations],
  );
  const shownLines = onlyViolations
    ? lines.filter((line) => violationLineSet.has(line.index))
    : lines;
  const maxPattern = Math.max(1, ...diversity.patterns.map((pattern) => pattern.count));
  const openingTotal = diversity.totalParagraphs;
  const personPct = openingTotal > 0 ? (diversity.personOpeningCount / openingTotal) * 100 : 0;

  return (
    <article
      id="rp-diversity-card"
      className="report-panel rp-diversity"
      aria-labelledby="rp-diversity-title"
    >
      <div className="rp-diversity__head">
        <div className="lang-block__titles">
          <span className="lang-block__no" aria-hidden="true">
            4.2
          </span>
          <div className="lang-block__heading">
            <MiniKicker>SENTENCE DIVERSITY · 句式多样性</MiniKicker>
            <h3 className="lang-block__title" id="rp-diversity-title">
              对白是不是在同一个模子里打转
            </h3>
          </div>
        </div>
        <div className="lang-block__badges">
          {diversity.available ? (
            <>
              {diversity.enabled ? (
                <Badge tone={status.tone} dot>
                  <StatusIcon size={12} aria-hidden="true" />
                  {status.label}
                </Badge>
              ) : (
                <Badge tone="neutral">未启用</Badge>
              )}
            </>
          ) : (
            <Badge tone="neutral">旧版未包含</Badge>
          )}
        </div>
      </div>

      {!diversity.available ? (
        <div className="report-inline-empty lang-unavailable">
          <History size={18} aria-hidden="true" />
          <p>
            旧版报告未包含「句式多样性」数据，无法还原对白句式统计；旧报告的其余内容已原样显示。重新审校一次即可生成。
          </p>
        </div>
      ) : (
        <>
          <ul className="rp-diversity__stats" aria-label="句式多样性总览">
            <li>
              <span>状态</span>
              <strong>{diversity.enabled ? status.label : '未启用'}</strong>
            </li>
            <li>
              <span>对话总句数</span>
              <strong>{fmtInt(diversity.totalLines)}</strong>
              <em>句</em>
            </li>
            <li>
              <span>统计窗口</span>
              <strong>{fmtInt(diversity.windowSize)}</strong>
              <em>句</em>
            </li>
            <li>
              <span>同句式上限</span>
              <strong>{fmtInt(diversity.maxRepeat)}</strong>
              <em>次</em>
            </li>
            <li>
              <span>句式种类</span>
              <strong>{fmtInt(diversity.patternCount)}</strong>
              <em>种</em>
            </li>
            <li>
              <span>违规窗口</span>
              <strong>{fmtInt(diversity.violations.length)}</strong>
              <em>个</em>
            </li>
          </ul>
          {!diversity.enabled && (
            <p className="rp-diversity__off-note">
              <Info size={13} aria-hidden="true" />
              <span>
                句式多样性检查未启用（仅保留统计，不计分）。下面的句式分布与每句列表仍按实际对白展示，供参考。
              </span>
            </p>
          )}
          {diversity.detail && <p className="rp-diversity__detail">{diversity.detail}</p>}
          {diversity.openingAvailable && (
            <p className="rp-diversity__breakdown">
              违规窗口 <strong>{fmtInt(diversity.violations.length)}</strong> 个 = 句式违规{' '}
              <strong>{fmtInt(patternViolations.length)}</strong> 个 + 句首锚点违规{' '}
              <strong>{fmtInt(openingViolations.length)}</strong> 个。
            </p>
          )}
          <p className="rp-diversity__print-note">
            <Info size={13} aria-hidden="true" />
            <span>
              打印版保留总览统计、句式分布与句首锚点概览，省略 {fmtInt(diversity.violations.length)}{' '}
              个违规窗口的逐句明细与每句列表；完整明细请在报告页查看。
            </span>
          </p>

          <div className="rp-diversity__section">
            <div className="rp-block-head">
              <span className="rp-block-head__label">句式分布</span>
              <span className="rp-block-head__meta">按出现次数排序 · 共 {fmtInt(diversity.patterns.length)} 种</span>
            </div>
            {diversity.patterns.length > 0 ? (
              <ul className="rp-patterns">
                {diversity.patterns.map((pattern) => {
                  const width = pattern.count > 0 ? Math.max(6, (pattern.count / maxPattern) * 100) : 0;
                  // “超上限”只看被判违规的句式：整篇累计次数超过 maxRepeat 但从未在窗口内超限的句式不算违规。
                  const over = patternOverSet.has(pattern.key);
                  return (
                    <li key={pattern.key} className={cn('rp-pattern', over && 'rp-pattern--over')}>
                      <span className="rp-pattern__label">{pattern.label}</span>
                      <span className="rp-pattern__track" aria-hidden="true">
                        <span style={{ width: `${width}%` }} />
                      </span>
                      <span className="rp-pattern__count">
                        <strong>{fmtInt(pattern.count)}</strong> 句
                      </span>
                      {over && <span className="rp-pattern__flag">超上限</span>}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="rp-empty">
                {diversity.totalLines > 0
                  ? '本篇对白暂未归入任何句式类型。'
                  : '本篇没有可分析的对白句（对话总句数为 0）。'}
              </p>
            )}
          </div>

          <div className="rp-diversity__section rp-diversity__section--pattern">
            <div className="rp-block-head">
              <span className="rp-block-head__label">句式违规窗口</span>
              <span className="rp-block-head__meta">
                任意连续 {fmtInt(diversity.windowSize)} 句内，同一句式出现超过{' '}
                {fmtInt(diversity.maxRepeat)} 次即记违规
                {!diversity.enabled && '（检查未启用，仅展示不计分）'}
              </span>
            </div>
            {patternViolations.length > 0 ? (
              <ul className="rp-violations rp-violations--pattern">
                {patternViolations.map((violation, violationIndex) => (
                  <li
                    key={`pattern-${violation.startIndex}-${violation.patternKey}-${violationIndex}`}
                    className="rp-violation"
                  >
                    <div className="rp-violation__top">
                      <span className="rp-violation__no">
                        #{String(violationIndex + 1).padStart(2, '0')}
                      </span>
                      <span className="rp-violation__range">
                        第 {violation.startIndex + 1}–{violation.endIndex + 1} 句
                      </span>
                      <span className="rp-violation__pattern">{violation.patternLabel}</span>
                      <span className="rp-violation__count">
                        <strong>{fmtInt(violation.count)}</strong> 次
                        <span aria-hidden="true"> &gt; </span>
                        上限 {fmtInt(violation.limit)}
                      </span>
                    </div>
                    {violation.detail && <p className="rp-violation__detail">{violation.detail}</p>}
                    <ul className="rp-violation__lines">
                      {violation.lineIndexes.map((lineIndex) => {
                        const line = lines.find((item) => item.index === lineIndex);
                        return (
                          <li key={lineIndex}>
                            <span className="rp-violation__lineno">
                              第 {line ? line.lineNumber : lineIndex + 1} 句
                            </span>
                            <span className="rp-violation__speaker">
                              {line?.speaker || '未知说话人'}
                            </span>
                            <span className="rp-violation__text">
                              {line?.text || '（未找到对应句子）'}
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="rp-diversity__ok">
                <CircleCheck size={14} aria-hidden="true" />
                <span>
                  {diversity.enabled
                    ? `未发现句式违规窗口：任意连续 ${fmtInt(diversity.windowSize)} 句对白内，同一句式都没有超过 ${fmtInt(diversity.maxRepeat)} 次。`
                    : '未发现句式违规窗口（检查未启用，仅供参考）。'}
                </span>
              </p>
            )}
          </div>

          <div className="rp-diversity__section rp-diversity__section--opening">
            <div className="rp-block-head">
              <span className="rp-block-head__label">句首锚点</span>
              <span className="rp-block-head__meta">
                {diversity.openingAvailable
                  ? `按非空段落统计 · 共 ${fmtInt(openingTotal)} 段 · 人物名 + 人称代词合计 ${fmtInt(diversity.personOpeningCount)} 次（${fmtPct(personPct)}%）`
                  : '旧版报告未包含'}
              </span>
            </div>
            {diversity.openingAvailable ? (
              <>
                <ul className="rp-anchors" aria-label="句首锚点统计">
                  {diversity.openingStats.map((stat) => {
                    const pct = openingTotal > 0 ? (stat.count / openingTotal) * 100 : 0;
                    const paraList = stat.paragraphIndexes.map((idx) => `第 ${idx + 1} 段`).join('、');
                    return (
                      <li
                        key={stat.key}
                        className={`rp-anchor rp-anchor--${stat.key}`}
                        title={paraList ? `${stat.label}：${paraList}` : `${stat.label}：暂无`}
                      >
                        <span className="rp-anchor__head">
                          <span className="rp-anchor__label">
                            <span className="rp-anchor__dot" aria-hidden="true" />
                            {stat.label}
                          </span>
                          <span className="rp-anchor__count">
                            <strong>{fmtInt(stat.count)}</strong> 段
                            <span className="rp-anchor__pct">{fmtPct(pct)}%</span>
                          </span>
                        </span>
                        <span className="rp-anchor__track" aria-hidden="true">
                          <span style={{ width: `${clamp(pct, 0, 100)}%` }} />
                        </span>
                      </li>
                    );
                  })}
                </ul>
                <p className="rp-anchors__note">
                  <Info size={12} aria-hidden="true" />
                  <span>
                    人物名开头与人称代词开头同属「人物锚点」，合计{' '}
                    <strong>{fmtInt(diversity.personOpeningCount)}</strong> 次 / 共 {fmtInt(openingTotal)} 段（
                    {fmtPct(personPct)}%）；引号开头与其他开头不触发句首锚点违规。
                    {!diversity.enabled && ' 检查未启用，以下仅为实际文本的参考统计。'}
                  </span>
                </p>

                <div className="rp-opening-violations">
                <div className="rp-block-head rp-block-head--sub">
                  <span className="rp-block-head__label">句首锚点违规窗口</span>
                  <span className="rp-block-head__meta">
                    任意连续 {fmtInt(diversity.windowSize)} 段内，人物名或人称代词开头超过{' '}
                    {fmtInt(diversity.maxRepeat)} 次即记违规
                    {!diversity.enabled && '（检查未启用，仅展示不计分）'}
                  </span>
                </div>
                {openingViolations.length > 0 ? (
                  <ul className="rp-violations rp-violations--opening">
                    {openingViolations.map((violation, violationIndex) => {
                      const indexes =
                        violation.paragraphIndexes.length > 0
                          ? violation.paragraphIndexes
                          : violation.lineIndexes;
                      const firstIndex = indexes.length > 0 ? Math.min(...indexes) : violation.startIndex;
                      const lastIndex = indexes.length > 0 ? Math.max(...indexes) : violation.endIndex;
                      return (
                        <li
                          key={`opening-${violation.startIndex}-${violationIndex}`}
                          className="rp-violation rp-violation--opening"
                        >
                          <div className="rp-violation__top">
                            <span className="rp-violation__no">
                              #{String(violationIndex + 1).padStart(2, '0')}
                            </span>
                            <span className="rp-violation__range">
                              第 {firstIndex + 1}–{lastIndex + 1} 段
                            </span>
                            <span className="rp-violation__pattern">
                              {violation.anchorLabel || violation.patternLabel || '人物/代词开头'}
                            </span>
                            <span className="rp-violation__count">
                              <strong>{fmtInt(violation.count)}</strong> 次
                              <span aria-hidden="true"> &gt; </span>
                              上限 {fmtInt(violation.limit)}
                            </span>
                          </div>
                          {violation.detail && <p className="rp-violation__detail">{violation.detail}</p>}
                          <ul className="rp-violation__lines">
                            {indexes.map((paragraphIndex) => {
                              const paragraph =
                                paragraphs.find((item) => item.index === paragraphIndex) ??
                                paragraphs[paragraphIndex];
                              const opening = paragraph
                                ? readOpeningMeta(paragraph as unknown as Record<string, unknown>)
                                : { anchor: '' as const, label: '', word: '' };
                              const openingText = opening.label
                                ? `${opening.label}${opening.word ? ` · ${opening.word}` : ''}`
                                : '';
                              return (
                                <li key={paragraphIndex}>
                                  <span className="rp-violation__lineno">第 {paragraphIndex + 1} 段</span>
                                  <span className="rp-violation__speaker">
                                    {openingText || `段落 ${paragraphIndex + 1}`}
                                  </span>
                                  <span className="rp-violation__text">
                                    {paragraph?.text?.trim() || '（未找到对应段落）'}
                                  </span>
                                </li>
                              );
                            })}
                          </ul>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="rp-diversity__ok">
                    <CircleCheck size={14} aria-hidden="true" />
                    <span>
                      {diversity.enabled
                        ? `未发现句首锚点违规窗口：任意连续 ${fmtInt(diversity.windowSize)} 段内，人物名或人称代词开头都没有超过 ${fmtInt(diversity.maxRepeat)} 次。`
                        : '未发现句首锚点违规窗口（检查未启用，仅供参考）。'}
                    </span>
                  </p>
                )}
                </div>
              </>
            ) : (
              <p className="rp-diversity__legacy-note">
                <History size={13} aria-hidden="true" />
                <span>
                  旧版报告未包含「句首锚点」数据（旧版报告未包含此项）：不展示四类锚点统计与句首违规窗口，上方仍按旧版数据展示句式违规窗口。
                </span>
              </p>
            )}
          </div>

          <div className="rp-diversity__section rp-diversity__section--lines">
            <div className="rp-diversity__toggle-row">
              <button
                type="button"
                className="rp-toggle"
                aria-expanded={open}
                aria-controls="rp-diversity-lines"
                onClick={() => setOpen((value) => !value)}
              >
                {open ? (
                  <ChevronUp size={14} aria-hidden="true" />
                ) : (
                  <ChevronDown size={14} aria-hidden="true" />
                )}
                {open
                  ? `收起每句列表（${fmtInt(lines.length)} 句）`
                  : `展开每句列表（${fmtInt(lines.length)} 句）`}
              </button>
              {open && patternViolations.length > 0 && (
                <label className="rp-check">
                  <input
                    type="checkbox"
                    checked={onlyViolations}
                    onChange={(event) => setOnlyViolations(event.target.checked)}
                  />
                  <span>只看违规相关句</span>
                </label>
              )}
            </div>
            {open && (
              <div id="rp-diversity-lines" className="rp-lines-wrap">
                {shownLines.length > 0 ? (
                  <ol className="rp-lines">
                    {shownLines.map((line) => {
                      const isViolation = violationLineSet.has(line.index);
                      return (
                        <li
                          key={line.index}
                          className={cn('rp-line', isViolation && 'rp-line--violation')}
                        >
                          <span className="rp-line__no" title={`第 ${line.lineNumber} 句对白`}>
                            {String(line.lineNumber).padStart(2, '0')}
                          </span>
                          <div className="rp-line__body">
                            <div className="rp-line__meta">
                              <span className="rp-line__speaker">{line.speaker || '未知说话人'}</span>
                              <span className="rp-line__pattern">{line.patternLabel}</span>
                              {line.openingAnchor && (
                                <span
                                  className={`opening-badge opening-badge--${line.openingAnchor}`}
                                  title={`句首锚点：${line.openingLabel || OPENING_ANCHOR_MAP[line.openingAnchor].label}`}
                                >
                                  {line.openingLabel || OPENING_ANCHOR_MAP[line.openingAnchor].label}
                                  {line.openingWord && (
                                    <strong className="opening-badge__word">：{line.openingWord}</strong>
                                  )}
                                </span>
                              )}
                              <span
                                className={`speech-act speech-act--${line.speechAct ? SPEECH_ACT_CLASS[line.speechAct] : 'unknown'}`}
                              >
                                {line.speechAct || '语气未标注'}
                              </span>
                              {isViolation && <span className="rp-line__flag">违规相关</span>}
                            </div>
                            <p className="rp-line__text">{line.text}</p>
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                ) : (
                  <p className="rp-empty">没有符合筛选条件的句子。</p>
                )}
              </div>
            )}
          </div>

          {diversity.methodNote && (
            <p className="rp-method">
              <Lightbulb size={14} aria-hidden="true" />
              <span>{diversity.methodNote}</span>
            </p>
          )}
        </>
      )}
    </article>
  );
}

function PolaritySection({
  data,
  onLocate,
}: {
  data: NormalizedReport;
  onLocate: (position: number) => void;
}) {
  const { polarityCheck, sentenceDiversity } = data;
  const status = POLARITY_STATUS[polarityCheck.status];
  const charTally = tallyPolarityProfiles(polarityCheck.characters);
  const sceneTally = tallyPolarityProfiles(polarityCheck.scenes);
  const enabledProfiles = charTally.enabled + sceneTally.enabled;
  const totalProfiles = charTally.total + sceneTally.total;
  const disabledProfiles = totalProfiles - enabledProfiles;
  const hasAnyProfiles = totalProfiles > 0;
  const polarityActive = polarityCheck.enabled && enabledProfiles > 0;

  return (
    <section
      id="report-polarity"
      className="report-section report-polarity"
      aria-labelledby="report-polarity-title"
    >
      <SectionHead
        id="report-polarity"
        no="04"
        kicker="TENDENCY & RHYTHM · 角色与场景倾向"
        icon={<Gauge size={20} />}
        title="谁偏暖，谁带刺，谁在用同一种句式说话"
        description="看每个角色与场景片段的五级极性往哪边倾斜，再检查对白句式有没有落进同一个模子。"
        aside={
          hasAnyProfiles || sentenceDiversity.available ? (
            <span className="report-sec-count">
              已启用 <strong>{enabledProfiles}</strong> / {totalProfiles} 项
            </span>
          ) : undefined
        }
      />

      {!polarityCheck.available && (
        <Notice tone="info">
          这份报告没有记录「角色与场景倾向」数据（旧版报告未包含此项）。下方句式多样性只展示旧报告中可用的部分；重新审校一次即可生成完整的五级极性与倾向分析。
        </Notice>
      )}

      {polarityCheck.available && (
      <div className="report-panel rp-overview">
        <div className="rp-overview__head">
          <div>
            <MiniKicker>POLARITY TENDENCY · 倾向总览</MiniKicker>
            <h3 className="rp-overview__title">角色与场景倾向总览</h3>
          </div>
          <div className="rp-overview__badges">
            {polarityActive ? (
              <Badge tone={status.tone} dot>
                {status.label}
              </Badge>
            ) : (
              <Badge tone="neutral">未启用 · 仅统计</Badge>
            )}
          </div>
        </div>
        <ul className="rp-overview__stats">
          <li>
            <span className="rp-overview__stat-label">角色</span>
            <strong>{fmtInt(charTally.total)}</strong>
            <span className="rp-overview__stat-unit">位</span>
            <span
              className={cn(
                'rp-overview__stat-tag',
                charTally.enabled > 0 ? 'is-on' : 'is-off',
              )}
            >
              启用 {fmtInt(charTally.enabled)} / {fmtInt(charTally.total)}
            </span>
          </li>
          <li>
            <span className="rp-overview__stat-label">场景</span>
            <strong>{fmtInt(sceneTally.total)}</strong>
            <span className="rp-overview__stat-unit">组</span>
            <span
              className={cn(
                'rp-overview__stat-tag',
                sceneTally.enabled > 0 ? 'is-on' : 'is-off',
              )}
            >
              启用 {fmtInt(sceneTally.enabled)} / {fmtInt(sceneTally.total)}
            </span>
          </li>
          <li>
            <span className="rp-overview__stat-label">已启用</span>
            <strong>{fmtInt(enabledProfiles)}</strong>
            <span className="rp-overview__stat-unit">/ {fmtInt(totalProfiles)} 项</span>
          </li>
          <li>
            <span className="rp-overview__stat-label">未归属命中</span>
            <strong>{fmtInt(polarityCheck.unattributed)}</strong>
            <span className="rp-overview__stat-unit">次</span>
          </li>
        </ul>
        {disabledProfiles > 0 && (
          <p className="rp-overview__off-note">
            <Info size={13} aria-hidden="true" />
            <span>
              {enabledProfiles === 0
                ? '倾向判定未启用：角色与场景均未启用（未启用 · 仅统计），不计分、不参与总览；各组的统计与倾向仍按实际文本展示，供参考。'
                : `有 ${fmtInt(disabledProfiles)} 项未启用（未启用 · 仅统计）：不计分、不参与总览与整体判定；其统计与倾向仍按实际文本展示，供参考。`}
            </span>
          </p>
        )}
        {polarityCheck.unattributed > 0 && (
          <p className="rp-overview__unattr">
            <Info size={13} aria-hidden="true" />
            <span>
              另有 <strong>{fmtInt(polarityCheck.unattributed)}</strong>{' '}
              处带极性命中未能归属到具体角色或场景（未归属），没有计入任何一组的倾向与三桶配比。
            </span>
          </p>
        )}
        {polarityCheck.detail && <p className="rp-overview__detail">{polarityCheck.detail}</p>}
        {polarityCheck.methodNote && (
          <p className="rp-method rp-method--strong">
            <Lightbulb size={15} aria-hidden="true" />
            <span>{polarityCheck.methodNote}</span>
          </p>
        )}
        <div className="rp-ctx-warning" role="note">
          <TriangleAlert size={16} aria-hidden="true" />
          <div>
            <strong>语境敏感词只按默认倾向计入，必须人工复核</strong>
            <p>
              带「语境敏感」标记的词，引擎仅以默认极性纳入分布与三桶统计——它们的褒贬会随上下文翻转，倾向大字只代表默认倾向。请点开词条的双例句逐条复核，不要直接把本页标签当作定论。
            </p>
          </div>
        </div>
      </div>
      )}

      {polarityCheck.available ? (
        hasAnyProfiles ? (
          <>
            {polarityCheck.characters.length > 0 && (
              <div className="rp-group">
                <div className="rp-group__head">
                  <h3 className="rp-group__title">
                    角色倾向 <span>{fmtInt(polarityCheck.characters.length)} 位</span>
                  </h3>
                  <span className="rp-group__meta">
                    按说话人归属统计对白、归属区与旁白中的带极性词；每角色按各自目标判定
                  </span>
                </div>
                <div className="rp-cards">
                  {polarityCheck.characters.map((profile, index) => (
                    <PolarityProfileCard
                      key={profile.key || `character-${index}`}
                      profile={profile}
                      kind="character"
                      index={index}
                      onLocate={onLocate}
                    />
                  ))}
                </div>
              </div>
            )}
            {polarityCheck.scenes.length > 0 && (
              <div className="rp-group">
                <div className="rp-group__head">
                  <h3 className="rp-group__title">
                    场景倾向 <span>{fmtInt(polarityCheck.scenes.length)} 组</span>
                  </h3>
                  <span className="rp-group__meta">
                    连续含场景类带极性词的段落合并为一个片段；来源计数仅作说明
                  </span>
                </div>
                <div className="rp-cards">
                  {polarityCheck.scenes.map((profile, index) => (
                    <PolarityProfileCard
                      key={profile.key || `scene-${index}`}
                      profile={profile}
                      kind="scene"
                      index={index}
                      onLocate={onLocate}
                    />
                  ))}
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="report-inline-empty rp-empty-groups">
            <Users size={20} aria-hidden="true" />
            <p>
              本篇没有可分析的「角色」或「场景」倾向组：写前未定义角色，也未检出连续的场景类带极性词。若本意就是极简，可忽略。
            </p>
          </div>
        )
      ) : (
        <div className="report-inline-empty rp-empty-groups">
          <History size={20} aria-hidden="true" />
          <p>旧版报告未包含角色与场景倾向数据；未归属命中、三桶目标与语境敏感词均无法还原。</p>
        </div>
      )}

      <DiversityCard diversity={sentenceDiversity} paragraphs={data.paragraphs} />
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 05 · Cast & rules                                                   */
/* ------------------------------------------------------------------ */

function CharacterCard({ character }: { character: NormalizedCharacter }) {
  const meta = STATUS_META[character.status];
  const StatusIcon = meta.Icon;
  const initial = Array.from(character.name)[0] ?? '角';
  return (
    <li className={cn('cast-card', `cast-card--${character.status}`)}>
      <span className="cast-card__avatar" aria-hidden="true">
        {initial}
      </span>
      <div className="cast-card__main">
        <div className="cast-card__top">
          <h4 className="cast-card__name">{character.name}</h4>
          <div className="cast-card__badges">
            <Badge tone={character.found ? 'positive' : 'neutral'} dot>
              {character.found ? '已登场' : '未登场'}
            </Badge>
            <Badge tone={meta.tone} icon={<StatusIcon size={12} aria-hidden="true" />}>
              {meta.label}
            </Badge>
          </div>
        </div>
        <div className="cast-card__facts">
          <span>
            出现 <strong>{fmtInt(character.appearance)}</strong> 次
          </span>
          <span className="cast-card__dot" aria-hidden="true" />
          <span>
            对话 <strong>{fmtInt(character.dialogueCount)}</strong> 句
          </span>
        </div>
        {character.note && <p className="cast-card__note">{character.note}</p>}
      </div>
    </li>
  );
}

function RuleList({ rules }: { rules: NormalizedRule[] }) {
  return (
    <ul className="rule-list">
      {rules.map((rule) => {
        const meta: StatusMeta = rule.enabled
          ? STATUS_META[rule.status]
          : { label: '未启用', tone: 'neutral', Icon: CircleAlert };
        const Icon = meta.Icon;
        const hasCounts = rule.passedCount !== null && rule.totalCount !== null;
        const total = rule.totalCount ?? 0;
        const passed = Math.min(rule.passedCount ?? 0, total);
        const pct = total > 0 ? clamp((passed / total) * 100, 0, 100) : 0;
        return (
          <li key={rule.key} className={cn('rule-row', rule.enabled ? `rule-row--${rule.status}` : 'rule-row--off')}>
            <span className="rule-row__icon" aria-hidden="true">
              <Icon size={17} />
            </span>
            <div className="rule-row__main">
              <div className="rule-row__top">
                <h4 className="rule-row__title">{rule.label}</h4>
                {hasCounts && (
                  <span className="rule-row__count" title="通过数 / 总数">
                    <strong>{fmtInt(rule.passedCount ?? 0)}</strong> / {fmtInt(total)}
                  </span>
                )}
                <Badge tone={meta.tone}>{meta.label}</Badge>
              </div>
              {rule.detail && <p className="rule-row__detail">{rule.detail}</p>}
              {hasCounts && total > 0 && (
                <div
                  className="rule-row__bar"
                  role="img"
                  aria-label={`${fmtInt(rule.passedCount ?? 0)} / ${fmtInt(total)} 项通过`}
                >
                  <span style={{ width: `${pct}%` }} />
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function CastSection({ data }: { data: NormalizedReport }) {
  const hasRules = data.rules.length > 0;
  return (
    <section id="report-rules" className="report-section" aria-labelledby="report-rules-title">
    <SectionHead
      id="report-rules"
      no="05"
        kicker="CAST & RULES · 角色与规则"
        icon={<Users size={20} />}
        title="谁在场上，规则守了几成"
        description="核对被点名的人物有没有登场、说上话，也逐条回看写之前定下的硬规矩。"
      />
      <div className="report-cast">
        <div className="report-panel report-cast__panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>登场角色</MiniKicker>
              <h3 className="report-panel__title">点名核验</h3>
            </div>
            <span className="report-panel__count">{data.characters.length} 位</span>
          </div>
          {data.characters.length === 0 ? (
            <div className="report-inline-empty">
              <Users size={22} aria-hidden="true" />
              <p>这份稿子没有设置需要核验的角色。若想追踪谁在场上、谁说了多少话，可回工作台补上角色名。</p>
            </div>
          ) : (
            <ul className="cast-list">
              {data.characters.map((character) => (
                <CharacterCard key={character.key} character={character} />
              ))}
            </ul>
          )}
        </div>

        <div className="report-panel report-cast__panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>规矩核验</MiniKicker>
              <h3 className="report-panel__title">硬规矩逐条过</h3>
            </div>
            {data.ruleCounts.enabled > 0 ? (
              <div className="rule-tally" aria-label="规矩核验统计">
                <span className="rule-tally__item rule-tally__item--pass">通过 {fmtInt(data.ruleCounts.pass)}</span>
                <span className="rule-tally__item rule-tally__item--warn">提醒 {fmtInt(data.ruleCounts.warn)}</span>
                <span className="rule-tally__item rule-tally__item--fail">未通过 {fmtInt(data.ruleCounts.fail)}</span>
              </div>
            ) : (
              <span className="report-panel__count">已启用 {data.ruleCounts.enabled} 条</span>
            )}
          </div>
          {hasRules ? (
            <RuleList rules={data.rules} />
          ) : (
            <div className="report-inline-empty">
              <ShieldCheck size={22} aria-hidden="true" />
              <p>本次没有启用对话格式、动作依附之类的硬规矩。要素配比与角色仍已核验，这儿留白不代表放水。</p>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 05 · Sentiment & tags                                               */
/* ------------------------------------------------------------------ */

function TagWord({
  word,
  categoryColor,
  categorySoft,
  categoryLabel,
  polarityBearing,
  isLegacy,
}: {
  word: TagWordStat;
  categoryColor: string;
  categorySoft: string;
  categoryLabel: string;
  polarityBearing: boolean;
  isLegacy: boolean;
}) {
  // 旧版报告只有 3 级情感：带极性类目照常映射；情感 / 心理 / 意象类目只作类目定性，
  // 不再逐词标极性（v3 里这些词的 polarity 是引擎给的 neutral，不能冒充“中性”）。
  const polarity = polarityBearing || isLegacy ? (isPolarity(word.polarity) ? word.polarity : null) : null;
  const meta = polarity ? POLARITY_MAP[polarity] : null;
  const bucket = meta?.bucket ?? 'none';
  const label = text(word.label).trim() || categoryLabel;
  const wordClass = text(word.wordClass).trim() || '未标词性';
  const wordCount = count(word.count, 0);
  const polarityLabel = polarity
    ? text(word.polarityLabel).trim() || meta!.label
    : polarityBearing
      ? '不标极性'
      : '不标极性 · 类目定性';
  const title = [
    word.word,
    polarityLabel,
    wordClass,
    label,
    word.contextSensitive ? '语境敏感：按默认倾向统计，需结合例句人工复核' : '',
    `命中 ${fmtInt(wordCount)} 次`,
  ]
    .filter(Boolean)
    .join(' · ');
  return (
    <li>
      <span
        className={cn('tag-word', `tag-word--${bucket}`, word.contextSensitive && 'tag-word--ctx')}
        style={
          {
            '--tag-sent': meta?.color ?? 'var(--ink-4)',
            '--tag-sent-soft': meta?.soft ?? 'var(--paper-2)',
            '--cat-color': categoryColor,
            '--cat-soft': categorySoft,
          } as CSSProperties
        }
        title={title}
        data-polarity={polarity ?? 'none'}
      >
        <span className="tag-word__dot" aria-hidden="true" />
        <span className="tag-word__text">{word.word}</span>
        <span className="tag-word__times">×{fmtInt(wordCount)}</span>
        {polarity ? (
          <span className={`pol-badge pol-badge--${polarity} tag-word__pol`}>{meta!.label}</span>
        ) : (
          <span
            className="pol-badge pol-badge--none tag-word__pol"
            title={polarityBearing ? '该词条未记录极性' : '非极性类目，只作类目定性、不标极性'}
          >
            {polarityBearing ? '不标极性' : '类目定性'}
          </span>
        )}
        {word.contextSensitive && (
          <span className="tag-word__ctx" title="语境敏感词：按默认倾向统计，需结合例句人工复核">
            语境敏感
          </span>
        )}
        <span className="tag-word__meta">
          {wordClass}
          <span aria-hidden="true"> · </span>
          {label}
        </span>
      </span>
    </li>
  );
}

function ToneSection({ data }: { data: NormalizedReport }) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {};
    for (const group of data.tagGroups) initial[group.key] = group.words.length > 0;
    return initial;
  });

  const toggle = (key: TagKey) => setExpanded((previous) => ({ ...previous, [key]: !previous[key] }));
  const expandAll = () =>
    setExpanded(Object.fromEntries(data.tagGroups.map((group) => [group.key, true])));
  const collapseAll = () =>
    setExpanded(Object.fromEntries(data.tagGroups.map((group) => [group.key, false])));
  const allOpen = data.tagGroups.every((group) => expanded[group.key]);
  const allClosed = data.tagGroups.every((group) => !expanded[group.key]);

  const polarityTotal = POLARITIES.reduce((sum, item) => sum + data.polarityStats[item.key], 0);
  const maxHits = Math.max(1, ...CATEGORIES.map((category) => data.categoryHits[category.key]));
  const legacyModality = data.tagGroups.find((group) => group.legacyOnly);

  return (
    <section id="report-tags" className="report-section" aria-labelledby="report-tags-title">
    <SectionHead
      id="report-tags"
      no="06"
        kicker="VOICE & TAGS · 标签与极性"
        icon={<Heart size={20} />}
        title="极性底色与用词指纹"
        description="词是有体温的。看看这一章的五级极性偏向哪一边，七类词库又反复留下了哪些词。"
        aside={
          <div className="report-mini-actions">
            <button type="button" className="report-mini-btn" onClick={expandAll} disabled={allOpen}>
              全部展开
            </button>
            <button type="button" className="report-mini-btn" onClick={collapseAll} disabled={allClosed}>
              全部收起
            </button>
          </div>
        }
      />

      <div className="report-tone">
        <div className="report-panel report-tone__panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>极性底色 · 5 级</MiniKicker>
              <h3 className="report-panel__title">整章的情绪温度</h3>
            </div>
            {polarityTotal > 0 && (
              <span className="report-panel__count">带极性命中 {fmtInt(polarityTotal)} 次</span>
            )}
          </div>
          {polarityTotal > 0 ? (
            <>
              <div
                className="sent-bar sent-bar--polarity"
                role="img"
                aria-label={`五级极性构成：${POLARITIES.map(
                  (item) => `${item.label} ${fmtPct((data.polarityStats[item.key] / polarityTotal) * 100)}%`,
                ).join('，')}`}
              >
                {POLARITIES.map((item) => {
                  const value = data.polarityStats[item.key];
                  if (value <= 0) return null;
                  return (
                    <span
                      key={item.key}
                      style={{ width: `${(value / polarityTotal) * 100}%`, background: item.color }}
                    />
                  );
                })}
              </div>
              <ul className="sent-legend sent-legend--polarity">
                {POLARITIES.map((item) => {
                  const value = data.polarityStats[item.key];
                  const pct = (value / polarityTotal) * 100;
                  return (
                    <li key={item.key} className={`sent-legend__item sent-legend__item--pol-${item.key}`}>
                      <span className="sent-legend__dot" aria-hidden="true" style={{ background: item.color }} />
                      <span className="sent-legend__label">{item.label}</span>
                      <span className="sent-legend__count">
                        <strong>{fmtInt(value)}</strong> 次
                      </span>
                      <span className="sent-legend__pct">{fmtPct(pct)}%</span>
                    </li>
                  );
                })}
              </ul>
              <ul className="bucket-chips" aria-label="三桶辅助统计">
                {SENTIMENTS.map((item) => (
                  <li key={item.key} className={`bucket-chip bucket-chip--${item.key}`}>
                    <span className="bucket-chip__dot" aria-hidden="true" style={{ background: item.color }} />
                    <span className="bucket-chip__label">{item.label}桶</span>
                    <strong>{fmtInt(data.sentiment[item.key])}</strong>
                    <span className="bucket-chip__unit">次</span>
                  </li>
                ))}
              </ul>
              {data.polarityLegacy ? (
                <p className="report-panel__note report-panel__note--legacy">
                  旧版报告未包含 5 级极性，这里按旧版 3 级情感映射：positive → 弱正、negative → 弱负、neutral → 中性。三桶数字为旧版原始统计。
                </p>
              ) : (
                <p className="report-panel__note">
                  极性取自带极性类目（动作 / 神态 / 外貌 / 场景）的命中词条；中性不计入正负倾向，只作底色参考。三桶为辅助口径：正 = 强正 + 弱正，负 = 强负 + 弱负。
                </p>
              )}
            </>
          ) : (
            <div className="report-inline-empty">
              <Heart size={22} aria-hidden="true" />
              <p>
                {data.polarityLegacy
                  ? '旧版报告只记录了 3 级情感，当前可映射到 5 级极性的命中为 0。若需要 5 级分辨力，请用新版引擎重新生成报告。'
                  : '本篇还没有命中带极性的词条。若本意就是克制、留白，可以忽略；若想让人物情绪更可感，不妨添一两处贴身的描写。'}
              </p>
            </div>
          )}
        </div>

        <div className="report-panel report-tone__panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>七库命中</MiniKicker>
              <h3 className="report-panel__title">词库都在哪里起了作用</h3>
            </div>
            <span className="report-panel__count">合计 {fmtInt(data.stats.totalHits)} 次</span>
          </div>
          <ul className="cat-hits">
            {CATEGORIES.map((meta) => {
              const hits = data.categoryHits[meta.key];
              const width = hits > 0 ? Math.max(4, (hits / maxHits) * 100) : 0;
              return (
                <li
                  key={meta.key}
                  className="cat-hits__item"
                  style={{ '--cat-color': meta.color, '--cat-soft': meta.soft } as CSSProperties}
                >
                  <span className="cat-hits__dot" aria-hidden="true" />
                  <span className="cat-hits__label">{meta.label.replace('词库', '')}</span>
                  <span className="cat-hits__track" aria-hidden="true">
                    <span style={{ width: `${width}%` }} />
                  </span>
                  <span className="cat-hits__value">
                    <strong>{fmtInt(hits)}</strong> 次
                  </span>
                </li>
              );
            })}
          </ul>
          <p className="report-panel__note">
            条形长度相对本篇命中最多的一类；同一词条反复出现，按次数累计。带极性类目为动作、神态、外貌、场景；情感、心理、意象三类只作类目定性、不标极性。
            {legacyModality && legacyModality.hits > 0 && (
              <> 旧版报告另有「情态词库」命中 {fmtInt(legacyModality.hits)} 次，已原样保留在下方标签分组中。</>
            )}
          </p>
        </div>
      </div>

      <div className="tag-groups">
        {data.tagGroups.map((group, groupIndex) => {
          const open = expanded[group.key];
          const hasWords = group.words.length > 0;
          return (
            <section
              key={group.key}
              className={cn('tag-group', open && 'is-open')}
              style={{ '--cat-color': group.color, '--cat-soft': group.soft } as CSSProperties}
            >
              <h3 className="tag-group__heading">
                <button
                  type="button"
                  className="tag-group__toggle"
                  aria-expanded={open}
                  aria-controls={`report-tag-panel-${group.key}`}
                  onClick={() => toggle(group.key)}
                >
                  <span className="tag-group__no" aria-hidden="true">
                    {String(groupIndex + 1).padStart(2, '0')}
                  </span>
                  <span className="tag-group__mark" aria-hidden="true" />
                  <span className="tag-group__name">{group.label}</span>
                  <span className="tag-group__en" aria-hidden="true">
                    {group.english}
                  </span>
                  <span className="tag-group__summary">
                    {!group.available ? (
                      '旧版未收录'
                    ) : hasWords ? (
                      <>
                        命中 <strong>{fmtInt(group.hits)}</strong> 次 · <strong>{group.words.length}</strong> 个词条
                      </>
                    ) : (
                      '未命中'
                    )}
                  </span>
                  <ChevronDown size={16} className="tag-group__chev" aria-hidden="true" />
                </button>
              </h3>
              <div id={`report-tag-panel-${group.key}`} className="tag-group__panel" hidden={!open}>
                <div className="tag-group__chips">
                  {!data.isV3 ? (
                    <span className="tag-group__chip tag-group__chip--legacy">旧版 3 级情感 · 映射为 5 级徽章</span>
                  ) : group.polarityBearing ? (
                    <span className="tag-group__chip tag-group__chip--pol">带极性类目 · 5 级极性</span>
                  ) : (
                    <span className="tag-group__chip">类目定性 · 不标极性</span>
                  )}
                  {group.legacyOnly && (
                    <span className="tag-group__chip tag-group__chip--legacy">旧版 v2 类目 · 原样保留</span>
                  )}
                </div>
                <p className="tag-group__desc">
                  {!data.isV3 && !group.polarityBearing
                    ? '旧版报告沿用 3 级情感逐词标注：positive → 弱正面、negative → 弱负面、neutral → 中性；v3 起这一类目只作类目定性、不标极性。'
                    : group.description}
                </p>
                {!group.available ? (
                  <p className="tag-group__empty">
                    旧版报告未包含「{group.label.replace('词库', '')}」这一类目，因此没有可展示的词条；其余旧数据已原样保留。
                  </p>
                ) : hasWords ? (
                  <ul className="tag-words">
                    {group.words.map((word, wordIndex) => (
                      <TagWord
                        key={`${word.word}-${wordIndex}`}
                        word={word}
                        categoryColor={group.color}
                        categorySoft={group.soft}
                        categoryLabel={group.label}
                        polarityBearing={group.polarityBearing}
                        isLegacy={!data.isV3}
                      />
                    ))}
                  </ul>
                ) : (
                  <p className="tag-group__empty">
                    本篇没有命中这一类词条。若此处本意是留白，可忽略；若想加重笔触，可回词库找几个合手的词。
                  </p>
                )}
              </div>
            </section>
          );
        })}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 06 · Annotated text                                                 */
/* ------------------------------------------------------------------ */

function describeTaxonomyMark(word: string, facets: FacetReport | null): string {
  const facet = (facets?.words?.[word] as any)?.facets;
  if (!facet) return `${word}：未匹配 v1.6 七维词条（不代表无标记）`;
  const dims: [string, string, string][] = [
    ['pos', '词性', 'pos'], ['descriptionObjects', '描写对象', 'descriptionObjects'],
    ['domains', '客观领域', 'domains'], ['domainSubdomains', '领域细分', 'domainSubdomains'],
    ['imageryFunctions', '意象功能', 'imageryFunctions'], ['aestheticTones', '美学基调', 'aestheticTones'],
  ];
  const label = (key: string, code: string) => {
    const value = facets?.dimensions?.find((dim) => dim.key === key)?.values?.find((item) => item.code === code);
    return (value as any)?.label ?? code;
  };
  const parts = dims.map(([key, name, dataKey]) => {
    const codes = Array.isArray(facet[key]) ? (facet[key] as string[]) : [];
    return `${name}：${codes.length ? codes.map((code) => label(dataKey, code)).join('、') : '不适用'}`;
  });
  const value = facet.polarityValue;
  parts.push(`数值极性：${typeof value === 'number' ? `${value > 0 ? '+' : ''}${value}` : '未标注（不按 0 计）'}`);
  const tags = Array.isArray(facet.polarityTags) ? (facet.polarityTags as string[]) : [];
  if (tags.length) parts.push(`极性特征：${tags.map((tag) => label('polarityValue', tag)).join('、')}`);
  const statusLabels: Record<string, string> = {
    reviewed: '已逐词复核', provisional: '初标待审', context_dependent: '语境依赖', not_applicable: '不适用', unrated: '未标注',
  };
  parts.push(`复核状态：${statusLabels[facet.annotationStatus] ?? facet.annotationStatus ?? '未知'}`);
  return `${word}｜${parts.join('；')}`;
}

function AnnotatedParagraphBlock({
  paragraph,
  position,
  highlighted,
  facets,
}: {
  paragraph: AnnotatedParagraph;
  position: number;
  highlighted: boolean;
  facets: FacetReport | null;
}) {
  const view = useMemo(() => buildParagraphView(paragraph), [paragraph]);
  return (
    <div
      id={`report-para-${position}`}
      className={cn('report-para', highlighted && 'is-located', view.text.length === 0 && 'report-para--empty')}
      data-para-index={typeof paragraph?.index === 'number' ? paragraph.index : position}
    >
      <span className="report-para__no" aria-hidden="true">
        {String(position + 1).padStart(2, '0')}
      </span>
      <div className="report-para__main">
        {paragraph.openingAnchor && (
          <div className="report-para__opening">
            <span className="report-para__opening-label">句首锚点</span>
            <span
              className={`opening-badge opening-badge--${paragraph.openingAnchor}`}
              title={`句首锚点：${paragraph.openingLabel || OPENING_ANCHOR_MAP[paragraph.openingAnchor].label}${paragraph.openingWord ? `（${paragraph.openingWord}）` : ''}`}
            >
              {paragraph.openingLabel || OPENING_ANCHOR_MAP[paragraph.openingAnchor].label}
              {paragraph.openingWord && <strong className="opening-badge__word">：{paragraph.openingWord}</strong>}
            </span>
          </div>
        )}
        {view.text.length === 0 ? (
        <p className="report-para__text report-para__empty">（本段没有正文）</p>
      ) : (
        <p className="report-para__text">
          {view.parts.map((part) => {
            const content = part.segments.map((segment, segmentIndex) => {
              if (segment.marks.length === 0) {
                return <span key={`t-${segmentIndex}`}>{segment.text}</span>;
              }
              const primary = segment.marks[0];
              const facet = (facets?.words?.[primary.word] as any)?.facets ?? null;
              const title = describeTaxonomyMark(primary.word, facets);
              const value = facet?.polarityValue;
              const tone = typeof value === 'number' ? (value > 0 ? 'positive' : value < 0 ? 'negative' : 'neutral') : 'none';
              const sensitive = Array.isArray(facet?.polarityTags)
                && facet.polarityTags.some((tag: string) => tag === 'trait_context_reversal' || tag === 'trait_dependent');
              return (
                <mark
                  key={`m-${segmentIndex}`}
                  className={cn(
                    'report-mark',
                    `report-mark--${tone}`,
                    sensitive && 'report-mark--sensitive',
                  )}
                  style={
                    {
                      '--mark-cat': 'var(--gold)',
                      '--mark-cat-soft': 'var(--gold-soft)',
                    } as CSSProperties
                  }
                  title={title}
                  aria-label={title}
                  data-taxonomy="v16"
                  data-polarity-value={typeof value === 'number' ? value : 'unrated'}
                  data-annotation-status={facet?.annotationStatus ?? 'unmatched'}
                  data-context-sensitive={sensitive ? 'true' : undefined}
                >
                  {segment.text}
                </mark>
              );
            });
            return (
              <span key={part.key} className="report-span report-span--plain">
                {content}
              </span>
            );
          })}
        </p>
      )}
      </div>
    </div>
  );
}

type FacetBrowseKey =
  | 'domains'
  | 'domainSubdomains'
  | 'aestheticTones'
  | 'imageryFunctions'
  | 'descriptionObjects'
  | 'pos';

const FACET_BROWSE_TABS: { key: FacetBrowseKey; label: string }[] = [
  { key: 'domains', label: '客观领域' },
  { key: 'domainSubdomains', label: '领域子类' },
  { key: 'aestheticTones', label: '美学基调' },
  { key: 'imageryFunctions', label: '意象功能' },
  { key: 'descriptionObjects', label: '描写对象' },
  { key: 'pos', label: '词性' },
];

const FACET_POLARITY_NUMBER: { value: number; label: string }[] = [
  { value: -2, label: '强负' },
  { value: -1, label: '弱负' },
  { value: 0, label: '中性' },
  { value: 1, label: '弱正' },
  { value: 2, label: '强正' },
];

const FACET_POLARITY_BASIS_LABEL: Record<string, string> = {
  lexicon: '原五级极性',
  tag: '情绪标签',
  curated: '词义精选',
  unrated: '未标注',
};

function facetTextLabel(facets: FacetReport, key: string, code: string): string {
  const dimension = facets.dimensions.find((item) => item.key === key);
  return dimension?.values.find((item) => item.code === code)?.label ?? code;
}

function facetStatMax(rows: FacetStatRow[]): number {
  return Math.max(1, ...rows.map((row) => row.count));
}

function FacetsSection({
  data,
  onLocate,
}: {
  data: NormalizedReport;
  onLocate: (position: number) => void;
}) {
  const facets = data.facets;
  const [browseDim, setBrowseDim] = useState<FacetBrowseKey>('domains');
  const [facetFilter, setFacetFilter] = useState<{ dim: FacetBrowseKey; code: string } | null>(null);
  const [selectedWord, setSelectedWord] = useState<string | null>(null);

  const wordRows = useMemo(() => {
    if (!facets) return [];
    return Object.entries(facets.words).sort(
      (a, b) => b[1].count - a[1].count || a[0].localeCompare(b[0], 'zh-Hans-CN'),
    );
  }, [facets]);

  if (!facets) {
    return (
      <section id="report-facets" className="report-section" aria-labelledby="report-facets-title">
        <SectionHead
          id="report-facets"
          no="07"
          kicker="MULTI-FACET TAGS · 多维标签"
          icon={<ListTree size={20} />}
          title="一词多面，旧库也不退场"
          description="同一份审校结果，既保留七库分类，也给每个命中词补上词性、描写对象、可确认的客观领域、美学基调与已标定数值极性等第二层索引；意象功能是语境功能，不预填到静态词库里。"
        />
        <div className="report-panel">
          <Notice tone="info">
            这份报告生成时还没有多维标签快照。回到工作台重新审校，即可生成各维分布、词画像、语境候选与短语结构初筛；旧报告的分数、七库分类、逐段批注不会改变。
          </Notice>
        </div>
      </section>
    );
  }

  const browseRows = facets.summary[browseDim] ?? [];
  const browseMax = facetStatMax(browseRows);
  const filteredRows = facetFilter
    ? wordRows.filter(([, stat]) => (stat.facets[facetFilter.dim] ?? []).includes(facetFilter.code))
    : wordRows;
  const currentWord =
    (selectedWord && filteredRows.some(([word]) => word === selectedWord) ? selectedWord : null) ??
    filteredRows[0]?.[0] ??
    null;
  const currentStat = currentWord ? facets.words[currentWord] : null;
  const currentEntry = currentStat?.facets ?? null;
  const basePolarity = facets.summary.polarity;
  const effectivePolarity = basePolarity.effective;
  const polarityMax = Math.max(1, ...basePolarity.distribution.map((item) => item.count));

  const toggleFilter = (dim: FacetBrowseKey, code: string) => {
    setSelectedWord(null);
    setFacetFilter((previous) =>
      previous && previous.dim === dim && previous.code === code ? null : { dim, code },
    );
  };

  const profileGroups: { key: string; label: string; codes: string[]; emptyLabel: string }[] = currentEntry
    ? [
        { key: 'pos', label: '词性', codes: currentEntry.pos, emptyLabel: '未标注' },
        { key: 'descriptionObjects', label: '描写对象', codes: currentEntry.descriptionObjects, emptyLabel: '未标注' },
        { key: 'domains', label: '客观领域', codes: currentEntry.domains, emptyLabel: '未标注' },
        { key: 'domainSubdomains', label: '领域子类', codes: currentEntry.domainSubdomains, emptyLabel: '未标注' },
        { key: 'imageryFunctions', label: '意象功能', codes: currentEntry.imageryFunctions, emptyLabel: '待语境标注' },
        { key: 'aestheticTones', label: '美学基调', codes: currentEntry.aestheticTones, emptyLabel: '未标注' },
      ]
    : [];

  return (
    <section id="report-facets" className="report-section" aria-labelledby="report-facets-title">
      <SectionHead
        id="report-facets"
        no="07"
        kicker="MULTI-FACET TAGS · 多维标签"
        icon={<ListTree size={20} />}
        title="一词多面，旧库也不退场"
        description="七库是创作视角，不是互相排斥的抽屉。同一个词可同时有多个词性、领域或美学基调；意象功能跟语境走，静态词库不预设；数值极性只统计已标定词次。点击分布条可筛词，点“定位原文”可跳回对应段落。"
      />

      <div className="facets-overview" aria-label="多维标签命中概览">
        <div className="facets-stat">
          <span className="facets-stat__label">命中词次</span>
          <strong className="facets-stat__value">{fmtInt(facets.summary.markCount)}</strong>
          <span className="facets-stat__hint">逐段批注不变</span>
        </div>
        <div className="facets-stat">
          <span className="facets-stat__label">不重复词</span>
          <strong className="facets-stat__value">{fmtInt(facets.summary.uniqueWords)}</strong>
          <span className="facets-stat__hint">每个词的多维画像</span>
        </div>
        <div className="facets-stat">
          <span className="facets-stat__label">维度</span>
          <strong className="facets-stat__value">{fmtInt(facets.dimensions.length)}</strong>
          <span className="facets-stat__hint">含短语结构初筛</span>
        </div>
        <div className="facets-stat">
          <span className="facets-stat__label">语境候选</span>
          <strong className="facets-stat__value">{fmtInt(facets.context.candidateCount)}</strong>
          <span className="facets-stat__hint">{facets.context.enabled ? '已参与有效极性' : '当前关闭，仅显示基础极性'}</span>
        </div>
      </div>

      <div className="report-tone facets-top">
        <div className="report-panel facets-panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>FACET DISTRIBUTION · 多维分布</MiniKicker>
              <h3 className="report-panel__title">同一批词，换了六种看法</h3>
            </div>
            <span className="report-panel__count">各维度内独立占比</span>
          </div>
          <div className="facets-tabs" role="tablist" aria-label="选择要浏览的维度">
            {FACET_BROWSE_TABS.map((tab) => (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={browseDim === tab.key}
                className={cn('facets-tab', browseDim === tab.key && 'is-active')}
                onClick={() => {
                  setBrowseDim(tab.key);
                  setFacetFilter(null);
                  setSelectedWord(null);
                }}
              >
                {tab.label}
              </button>
            ))}
          </div>
          {browseRows.length > 0 ? (
            <div className="facets-bars" role="list">
              {browseRows.map((row) => {
                const isActive = facetFilter?.dim === browseDim && facetFilter.code === row.code;
                return (
                  <button
                    key={row.code}
                    type="button"
                    role="listitem"
                    aria-pressed={isActive}
                    className={cn('facets-bar', isActive && 'is-active')}
                    onClick={() => toggleFilter(browseDim, row.code)}
                    title={isActive ? '取消筛选' : '用这个标签筛选词画像'}
                  >
                    <span className="facets-bar__label">{row.label}</span>
                    <span className="facets-bar__track" aria-hidden="true">
                      <span
                        className="facets-bar__fill"
                        style={{ width: `${Math.max(4, (row.count / browseMax) * 100)}%` }}
                      />
                    </span>
                    <span className="facets-bar__num">
                      {fmtInt(row.count)}
                      {typeof row.share === 'number' && (
                        <span className="facets-bar__share">{fmtPct(row.share)}</span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="report-inline-empty">
              {browseDim === 'imageryFunctions'
                ? '意象功能是语境功能，静态词库不预设；本稿可在下方「语境候选」中结合原文复核，不在这里凭词形凑数。'
                : '这一维度暂无命中词。'}
            </p>
          )}
          <p className="report-panel__note">
            同一维度内一个词可有多个值（多词性、跨领域、多基调），不同维度也互不排斥；各维度分母不同，不能跨维度相加为 100%。{facetFilter ? '再次点击已选标签可取消筛选。' : '点击任意分布条，可筛选下方词画像。'}
          </p>
        </div>

        <div className="report-panel facets-panel facets-polarity-panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>NUMERIC POLARITY · 数值极性</MiniKicker>
              <h3 className="report-panel__title">把情绪浓度写成 −2 到 +2</h3>
            </div>
            <span className="report-panel__count">
              已标定 {fmtInt(basePolarity.rated)} 次 · 未标注 {fmtInt(basePolarity.unrated ?? 0)} 次
            </span>
          </div>
          <div className="facets-pol" aria-label="五级极性数值分布">
            {basePolarity.distribution.map((row) => (
              <div className="facets-pol__cell" key={row.code} data-polarity={row.code}>
                <span className="facets-pol__value">{row.value > 0 ? `+${row.value}` : row.value}</span>
                <span className="facets-pol__label">{row.label}</span>
                <span
                  className="facets-pol__bar"
                  aria-hidden="true"
                  style={{ height: `${Math.max(5, (row.count / polarityMax) * 42)}px` }}
                />
                <strong className="facets-pol__num">{fmtInt(row.count)}</strong>
              </div>
            ))}
          </div>
          <div className="facets-pol-summary">
            <div>
              <span>基础均值</span>
              <strong>{basePolarity.average != null ? basePolarity.average.toFixed(2) : '—'}</strong>
              <small>仅按已标定词次计算；未标注 {fmtInt(basePolarity.unrated ?? 0)} 次不按 0 计入</small>
            </div>
            <div>
              <span>语境后有效均值</span>
              <strong>{effectivePolarity.contextEnabled && effectivePolarity.average != null ? effectivePolarity.average.toFixed(2) : '—'}</strong>
              <small>
                {effectivePolarity.contextEnabled
                  ? `已调整 ${fmtInt(effectivePolarity.adjusted)} 处候选`
                  : '开启 AI 语境分析并重新审校后计算'}
              </small>
            </div>
          </div>
          <p className="report-panel__note">
            {effectivePolarity.contextEnabled
              ? (effectivePolarity.adjusted > 0
                  ? '有效均值在已标定基础值上计入语境候选的修正，未标定词次不参与；原始五级极性、各词命中与总分 / 结论不写回、不改分。'
                  : '语境分析已开启，本次没有候选需要调整；有效均值与基础均值相同；不写回五级极性、不改分。')
              : '未开启 AI 语境分析：这里只对已标定词次做 −2…+2 的数值化读法，未标注不按 0 计入，也不改变原五级极性统计；可在工作台开启后重新审校。'}
          </p>
        </div>
      </div>

      <div className="facets-lower">
        <div className="report-panel facets-words-panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>WORD PROFILE · 词画像</MiniKicker>
              <h3 className="report-panel__title">选择一个词，看它的多维身份</h3>
            </div>
            <span className="report-panel__count">
              {filteredRows.length === wordRows.length
                ? `${fmtInt(wordRows.length)} 个命中词`
                : `筛选出 ${fmtInt(filteredRows.length)} / ${fmtInt(wordRows.length)} 个词`}
            </span>
          </div>
          {facetFilter && (
            <div className="facets-filter-chip">
              <span>当前筛选：{facetTextLabel(facets, facetFilter.dim, facetFilter.code)}</span>
              <button type="button" onClick={() => setFacetFilter(null)} aria-label="清除词画像筛选">
                清除
              </button>
            </div>
          )}
          <div className="facets-word-tabs" role="group" aria-label="命中的不重复词">
            {filteredRows.map(([word, stat]) => (
              <button
                key={word}
                type="button"
                className={cn('facets-word-tab', currentWord === word && 'is-active')}
                aria-pressed={currentWord === word}
                onClick={() => setSelectedWord(word)}
              >
                <span>{word}</span>
                <small>{stat.count}</small>
              </button>
            ))}
            {filteredRows.length === 0 && <p className="report-inline-empty">没有符合这个标签的命中词。</p>}
          </div>
          {currentWord && currentStat && currentEntry && (
            <div className="facet-word-card" data-facet-word={currentWord}>
              <div className="facet-word-card__head">
                <div>
                  <strong className="facet-word-card__word">{currentWord}</strong>
                  <span className="facet-word-card__category">
                    {CATEGORY_MAP[currentStat.category]?.label ?? currentStat.category} · 命中 {fmtInt(currentStat.count)} 次
                  </span>
                </div>
                <span className="facet-word-card__basis">
                  极性依据：{FACET_POLARITY_BASIS_LABEL[currentEntry.polarityBasis] ?? currentEntry.polarityBasis}
                </span>
              </div>
              <div className="facet-profile">
                {profileGroups.map((group) => (
                  <div className="facet-profile__row" key={group.key}>
                    <span className="facet-profile__label">{group.label}</span>
                    <span className="facet-profile__values">
                      {group.codes.length > 0 ? (
                        group.codes.map((code) => (
                          <span className="facet-chip" key={code}>
                            {facetTextLabel(facets, group.key, code)}
                          </span>
                        ))
                      ) : (
                        <span className="facet-chip facet-chip--empty">{group.emptyLabel}</span>
                      )}
                    </span>
                  </div>
                ))}
                <div className="facet-profile__row">
                  <span className="facet-profile__label">数值极性</span>
                  <span
                    className="facet-profile__polarity"
                    aria-label={`数值极性 ${currentEntry.polarityValue === null ? '未标注' : currentEntry.polarityValue}`}
                  >
                    <span className="facet-polarity-scale" aria-hidden="true">
                      {FACET_POLARITY_NUMBER.map((item) => (
                        <span
                          key={item.value}
                          className={cn('facet-polarity-dot', item.value === currentEntry.polarityValue && 'is-active')}
                        >
                          {item.value > 0 ? `+${item.value}` : item.value}
                        </span>
                      ))}
                    </span>
                    <strong>
                      {FACET_POLARITY_NUMBER.find((item) => item.value === currentEntry.polarityValue)?.label ??
                        '未标注'}
                    </strong>
                  </span>
                </div>
              </div>
            </div>
          )}
          <p className="report-panel__note">
            词性为基于词形的启发式初标；客观领域只收可由词条确认的归属，无合适领域时留空（未标注）；领域子类只在有依据时标注，不做单字联想。美学基调是创作向的多标签，与数值极性互不推导。
            数值极性只保留明确标定的词条（原五级极性、情绪标签或词义精选），其余为 null（未标注），不按 0 计入均值；只作创作参考，不写回旧五级极性统计或评分。
            意象功能是语境功能，同一个词在不同上下文里可能变化；静态词库不预设，需结合原文复核。
          </p>
        </div>

        <div className="report-panel facets-context-panel">
          <div className="report-panel__head">
            <div>
              <MiniKicker>CONTEXT CANDIDATES · 语境候选</MiniKicker>
              <h3 className="report-panel__title">这个词落在这里，还作数吗？</h3>
            </div>
            <span className="report-panel__count">
              {facets.context.enabled
                ? `${fmtInt(facets.context.candidateCount)} 个候选`
                : '语境分析未开启'}
            </span>
          </div>
          {facets.context.enabled ? (
            facets.context.items.length > 0 ? (
              <ul className="facets-context-list">
                {facets.context.items.map((item, index) => (
                  <li
                    className="facets-context-item"
                    key={`${item.paragraphIndex}-${item.start}-${index}`}
                    data-context-word={item.word}
                  >
                    <div className="facets-context-item__top">
                      <strong>{item.word}</strong>
                      <span className="facet-chip">{CATEGORY_MAP[item.category]?.label ?? item.category}</span>
                      <span className="facets-shift">
                        {item.baseValue > 0 ? `+${item.baseValue}` : item.baseValue} →{' '}
                        {item.suggestedValue > 0 ? `+${item.suggestedValue}` : item.suggestedValue}
                        <small>{item.suggestedLabel}</small>
                      </span>
                      <span className="facets-confidence">可信度 {Math.round(item.confidence * 100)}%</span>
                    </div>
                    <blockquote className="facets-context-item__clause">“{item.clause}”</blockquote>
                    <div className="facets-context-item__meta">
                      {item.positiveCues.length > 0 && <span>正向线索：{item.positiveCues.join('、')}</span>}
                      {item.negativeCues.length > 0 && <span>负向线索：{item.negativeCues.join('、')}</span>}
                      {item.contrast && <span>转折让步</span>}
                      {item.reviewRequired && <span>建议人工复核</span>}
                    </div>
                    <div className="facets-context-item__foot">
                      <span>{item.basis}</span>
                      <button
                        type="button"
                        className="report-mini-btn"
                        onClick={() => onLocate(item.paragraphIndex)}
                        aria-label={`定位第 ${item.paragraphIndex + 1} 段的 ${item.word}`}
                      >
                        定位第 {item.paragraphIndex + 1} 段
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="report-inline-empty">
                已开启语境分析，但本稿没有发现“基础极性与局部线索相冲突”的候选。基础极性保持不变。
              </p>
            )
          ) : (
            <p className="report-inline-empty">
              语境分析当前关闭。回到工作台打开“AI 语境分析（本地候选）”后重新审校，可查看基础极性在局部转折 / 程度 / 例证线索下是否应下调或上调。
            </p>
          )}
          {facets.context.truncated && (
            <p className="report-panel__note">候选较多，此处仅展示前 {facets.context.items.length} 条。</p>
          )}
          <p className="report-panel__note">{facets.context.methodNote}</p>
        </div>
      </div>

      <div className="report-panel facets-phrase-panel">
        <div className="report-panel__head">
          <div>
            <MiniKicker>PHRASE STRUCTURE · 短语结构</MiniKicker>
            <h3 className="report-panel__title">短语不是词的另一枚标签，而是一道边界</h3>
          </div>
          <span className="report-panel__count">{fmtInt(facets.phrases.total)} 条候选 · 规则初筛</span>
        </div>
        <div className="facets-phrase-counts" aria-label="短语结构候选类型">
          {facets.phrases.counts.map((item) => (
            <span className="facet-chip" key={item.code}>
              {item.label} {fmtInt(item.count)}
            </span>
          ))}
        </div>
        {facets.phrases.items.length > 0 ? (
          <>
            <div className="facets-phrase-list">
              {facets.phrases.items.slice(0, 12).map((item) => (
                <div className="facets-phrase" key={`${item.paragraphIndex}-${item.start}-${item.end}-${item.kind}`}>
                  <span className="facet-chip facets-phrase__label">{item.label}</span>
                  <span className="facets-phrase__text">{item.text}</span>
                  <span className="facets-phrase__where">第 {item.paragraphIndex + 1} 段</span>
                  <button
                    type="button"
                    className="report-mini-btn"
                    onClick={() => onLocate(item.paragraphIndex)}
                    aria-label={`定位第 ${item.paragraphIndex + 1} 段的短语 ${item.text}`}
                  >
                    定位原文
                  </button>
                </div>
              ))}
            </div>
            {facets.phrases.items.length > 12 && (
              <details className="facets-phrase-more">
                <summary>展开其余 {fmtInt(facets.phrases.items.length - 12)} 条短语候选</summary>
                <div className="facets-phrase-list">
                  {facets.phrases.items.slice(12).map((item) => (
                    <div className="facets-phrase" key={`${item.paragraphIndex}-${item.start}-${item.end}-${item.kind}`}>
                      <span className="facet-chip facets-phrase__label">{item.label}</span>
                      <span className="facets-phrase__text">{item.text}</span>
                      <span className="facets-phrase__where">第 {item.paragraphIndex + 1} 段</span>
                      <button
                        type="button"
                        className="report-mini-btn"
                        onClick={() => onLocate(item.paragraphIndex)}
                        aria-label={`定位第 ${item.paragraphIndex + 1} 段的短语 ${item.text}`}
                      >
                        定位原文
                      </button>
                    </div>
                  ))}
                </div>
              </details>
            )}
          </>
        ) : (
          <p className="report-inline-empty">本稿未匹配到高置信短语结构模板；规则初筛不代表句法分析。</p>
        )}
        <p className="report-panel__note">{facets.phrases.note}</p>
      </div>
      <p className="facets-footnote">{facets.note}</p>
    </section>
  );
}

function TextSection({ data, located }: { data: NormalizedReport; located: number | null }) {
  const hasParagraphs = data.paragraphs.length > 0;
  const hasSnapshot = data.articleSnapshot.trim().length > 0;

  return (
    <section id="report-annotations" className="report-section" aria-labelledby="report-annotations-title">
    <SectionHead
      id="report-annotations"
      no="08"
        kicker="ANNOTATED TEXT · 标注正文"
        icon={<BookOpenText size={20} />}
        title="把批注，写回原文里"
        description="词下划线对应 v1.6 的数值极性 −3～+3；悬停任一词，可看七维标签、极性特征与复核状态。"
        aside={
          hasParagraphs ? (
            <span className="report-sec-count">
              共 <strong>{data.paragraphs.length}</strong> 段
            </span>
          ) : undefined
        }
      />

      {hasParagraphs ? (
        <>
          <div className="report-legend" role="group" aria-label="标注图例">
            <div className="report-legend__row">
              <span className="report-legend__label">七维标签</span>
              <ul className="report-legend__marks report-legend__cats">
                {['词性', '描写对象', '客观领域', '领域细分', '意象功能', '美学基调', '数值极性'].map((label) => (
                  <li key={label}>{label}</li>
                ))}
              </ul>
              <span className="report-legend__hint">
                <Highlighter size={12} aria-hidden="true" />
                同词可同时命中多维；悬停查看各维标签
              </span>
            </div>
            <div className="report-legend__row">
              <span className="report-legend__label">数值极性</span>
              <ul className="report-legend__marks">
                <li><span className="report-legend__sample report-mark report-mark--negative">−3～−1</span> 偏负</li>
                <li><span className="report-legend__sample report-mark report-mark--neutral">0</span> 中性</li>
                <li><span className="report-legend__sample report-mark report-mark--positive">+1～+3</span> 偏正</li>
                <li><span className="report-legend__sample report-mark report-mark--none">未标注</span> 不计入均值，不等于 0</li>
              </ul>
            </div>
            <div className="report-legend__row">
              <span className="report-legend__label">下划线</span>
              <ul className="report-legend__marks">
                <li>
                  <span className="report-legend__sample report-mark report-mark--positive">词</span>
                  正数值 · 实线
                </li>
                <li>
                  <span className="report-legend__sample report-mark report-mark--neutral">词</span>
                  零值 · 点线
                </li>
                <li>
                  <span className="report-legend__sample report-mark report-mark--negative">词</span>
                  负数值 · 波浪线
                </li>
                <li>
                  <span className="report-legend__sample report-mark report-mark--none">词</span>
                  未标注 · 细灰线
                </li>
                <li>
                  <span className="report-legend__sample report-mark report-mark--sensitive">词</span>
                  虚线框 · 语境依赖／混合极性标签
                </li>
              </ul>
            </div>
          </div>

          <div className="report-reading">
            <div className="report-reading__top">
              <div className="report-reading__label">
                <BookOpenText size={15} aria-hidden="true" />
                原文 · 逐段标注
              </div>
              <div className="report-reading__meta">
                共 {data.paragraphs.length} 段 · {fmtInt(data.stats.wordCount)} 字
              </div>
            </div>
            <div className="report-reading__body">
              {data.paragraphs.map((paragraph, position) => (
                <AnnotatedParagraphBlock
                  key={`${paragraph.index}-${position}`}
                  paragraph={paragraph}
                  position={position}
                  highlighted={located === position}
                  facets={data.facets}
                />
              ))}
            </div>
            <div className="report-reading__foot">
              标注以段落为单位；在「问题与建议」里点「在正文中定位」，可跳回对应段落。词级标记悬停可看详情。
            </div>
          </div>
        </>
      ) : hasSnapshot ? (
        <>
          <Notice tone="info">这份报告没有留下逐段标注，下面显示的是审校时的正文快照，原文请以工作台为准。</Notice>
          <div className="report-reading report-reading--plain">
            <div className="report-reading__top">
              <div className="report-reading__label">
                <BookOpen size={15} aria-hidden="true" />
                正文快照 · 未附标注
              </div>
              <div className="report-reading__meta">{fmtInt(data.stats.wordCount)} 字</div>
            </div>
            <div className="report-reading__snapshot">{data.articleSnapshot}</div>
          </div>
        </>
      ) : (
        <div className="report-inline-empty report-inline-empty--card">
          <BookOpenText size={24} aria-hidden="true" />
          <p>
            这份报告既没有逐段标注，也没有留下正文快照，无法在报告内回看原文。可以到工作台重新审校一次，或在历史记录里找到上一份带正文的报告。
          </p>
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 07 · Issues & suggestions                                           */
/* ------------------------------------------------------------------ */

function IssueCard({ issue, onLocate }: { issue: NormalizedIssue; onLocate: (position: number) => void }) {
  const meta = SEVERITY_META[issue.severity];
  const location = issue.location;
  return (
    <article className={cn('issue-card', `issue-card--${issue.severity}`)} aria-labelledby={`report-issue-${issue.no}`}>
      <div className="issue-card__rail" aria-hidden="true">
        <span className="issue-card__no">{String(issue.no).padStart(2, '0')}</span>
      </div>
      <div className="issue-card__body">
        <div className="issue-card__top">
          <Badge tone={meta.tone} dot>
            {meta.label}
          </Badge>
          <h3 className="issue-card__title" id={`report-issue-${issue.no}`}>
            {issue.title}
          </h3>
          {location && <span className="issue-card__ref">第 {location.position + 1} 段</span>}
        </div>
        {issue.detail && <p className="issue-card__detail">{issue.detail}</p>}
        {issue.excerpt && (
          <blockquote className="issue-card__excerpt">
            <Quote size={15} className="issue-card__quote-icon" aria-hidden="true" />
            <div className="issue-card__excerpt-body">
              <span className="issue-card__excerpt-label">原文摘句</span>
              <p>{issue.excerpt}</p>
            </div>
          </blockquote>
        )}
        {issue.suggestion && (
          <div className="issue-card__suggestion">
            <div className="issue-card__suggestion-head">
              <Lightbulb size={14} aria-hidden="true" />
              <span>修改建议</span>
            </div>
            <p>{issue.suggestion}</p>
          </div>
        )}
        {(location || issue.code) && (
          <div className="issue-card__foot">
            {location && (
              <button type="button" className="report-link-btn" onClick={() => onLocate(location.position)}>
                <Highlighter size={13} aria-hidden="true" />
                在正文中定位
              </button>
            )}
            {issue.code && <span className="issue-card__code">依据 · {issue.code}</span>}
          </div>
        )}
      </div>
    </article>
  );
}

function IssuesSection({
  data,
  onLocate,
}: {
  data: NormalizedReport;
  onLocate: (position: number) => void;
}) {
  const [filter, setFilter] = useState<IssueFilter>('all');
  const { issues, issueCounts } = data;
  const filterOptions: Array<{ key: IssueFilter; label: string; count: number }> = [
    { key: 'all', label: '全部', count: issueCounts.total },
    { key: 'error', label: SEVERITY_META.error.label, count: issueCounts.error },
    { key: 'warning', label: SEVERITY_META.warning.label, count: issueCounts.warning },
    { key: 'info', label: SEVERITY_META.info.label, count: issueCounts.info },
  ];
  const visibleIssues = filter === 'all' ? issues : issues.filter((issue) => issue.severity === filter);

  return (
    <section id="report-issues" className="report-section" aria-labelledby="report-issues-title">
      <SectionHead
        id="report-issues"
        no="09"
        kicker="MARKS & REVISIONS · 问题与建议"
        icon={<PenLine size={20} />}
        title="该改的地方，一处不落"
        description="先处理必须处理的硬伤，再考虑锦上添花的提醒；每一条都附原文摘句与可执行的改法。"
        aside={
          <span className="report-sec-count">
            共 <strong>{issueCounts.total}</strong> 项
          </span>
        }
      />

      {issues.length === 0 ? (
        <div className="report-issues-clear">
          <span className="report-issues-clear__icon" aria-hidden="true">
            <CircleCheck size={28} />
          </span>
          <div>
            <MiniKicker>ALL CLEAR · 通篇清朗</MiniKicker>
            <h3 className="report-issues-clear__title">这一稿没有需要处理的问题</h3>
            <p className="report-issues-clear__text">
              要素配比与既定规矩都守住了，也没有检出越界或失衡的地方。下面的建议可以当作锦上添花的参考。
            </p>
          </div>
        </div>
      ) : (
        <>
          <div className="report-issue-tools">
            <div className="issue-filters" role="group" aria-label="按严重级别筛选问题">
              {filterOptions.map((option) => {
                const disabled = option.count === 0 && option.key !== 'all';
                return (
                  <button
                    key={option.key}
                    type="button"
                    className={cn(
                      'issue-filter',
                      `issue-filter--${option.key}`,
                      filter === option.key && 'is-active',
                    )}
                    aria-pressed={filter === option.key}
                    disabled={disabled}
                    onClick={() => setFilter(option.key)}
                  >
                    <span>{option.label}</span>
                    <span className="issue-filter__count">{fmtInt(option.count)}</span>
                  </button>
                );
              })}
            </div>
            <span className="report-issue-tools__hint">按严重程度排序</span>
          </div>

          {visibleIssues.length > 0 ? (
            <div className="issue-list">
              {visibleIssues.map((issue) => (
                <IssueCard key={issue.key} issue={issue} onLocate={onLocate} />
              ))}
            </div>
          ) : (
            <div className="report-inline-empty report-inline-empty--card">
              <CircleAlert size={22} aria-hidden="true" />
              <p>这个级别下暂时没有条目。可以切回「全部」查看其余问题。</p>
              <button type="button" className="report-link-btn" onClick={() => setFilter('all')}>
                查看全部问题
              </button>
            </div>
          )}
        </>
      )}

      <div className="report-suggestions">
        <div className="report-suggestions__head">
          <div>
            <MiniKicker>EDITOR&apos;S NOTES</MiniKicker>
            <h3 className="report-suggestions__title">给下一稿的修改建议</h3>
          </div>
          <span className="report-suggestions__count">{data.suggestions.length} 条</span>
        </div>
        {data.suggestions.length > 0 ? (
          <ol className="report-suggestions__list">
            {data.suggestions.map((item, index) => (
              <li key={`${index}-${item.slice(0, 12)}`}>
                <span className="report-suggestions__no" aria-hidden="true">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <p>{item}</p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="report-suggestions__empty">
            这份报告没有留下额外的修改建议，可先从上面的问题清单逐条处理。
          </p>
        )}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* 08 · AI prompt                                                      */
/* ------------------------------------------------------------------ */

function PromptSection({ prompt }: { prompt: string }) {
  const { toast } = useApp();
  const [open, setOpen] = useState(false);
  const [copying, setCopying] = useState(false);
  const hasPrompt = prompt.trim().length > 0;

  const handleCopy = useCallback(async () => {
    if (copying) return;
    if (!hasPrompt) {
      toast('这份报告没有可复制的 AI 提示词。', { tone: 'error' });
      return;
    }
    setCopying(true);
    try {
      const copied = await copyTextToClipboard(prompt);
      if (copied) {
        toast('已复制 AI 提示词，可以粘贴给另一个 AI 复检改写了。', { tone: 'success' });
      } else {
        toast('没能自动复制，请展开提示词后手动选中复制。', { tone: 'error' });
      }
    } catch {
      toast('复制失败，请展开提示词后手动选中复制。', { tone: 'error' });
    } finally {
      setCopying(false);
    }
  }, [copying, hasPrompt, prompt, toast]);

  return (
    <section id="report-prompt" className="report-section" aria-labelledby="report-prompt-title">
      <SectionHead
        id="report-prompt"
        no="10"
        kicker="HANDOFF · 交给另一个 AI"
        icon={<Bot size={20} />}
        title="复检与改写提示词"
        description="把这一章交给另一个 AI 复检时，可以直接用这份写好的提示词——它带着你的配比、规矩与问题清单。"
      />

      {!hasPrompt ? (
        <Notice tone="info">
          这份报告没有生成 AI 提示词。可以回到工作台重新审校，或直接复制正文与上面的问题清单，交给另一个 AI。
        </Notice>
      ) : (
        <div className="prompt-card">
          <div className="prompt-card__head">
            <div className="prompt-card__title-wrap">
              <span className="prompt-card__icon" aria-hidden="true">
                <Bot size={18} />
              </span>
              <div>
                <MiniKicker>READY TO HAND OFF</MiniKicker>
                <h3 className="prompt-card__title">审校复检提示词</h3>
              </div>
            </div>
            <div className="prompt-card__actions">
              <button
                type="button"
                className="report-more-btn prompt-card__toggle"
                aria-expanded={open}
                aria-controls="report-prompt-sheet"
                onClick={() => setOpen((value) => !value)}
              >
                {open ? (
                  <>
                    <ChevronUp size={15} aria-hidden="true" />
                    收起提示词
                  </>
                ) : (
                  <>
                    <ChevronDown size={15} aria-hidden="true" />
                    展开全部提示词
                  </>
                )}
              </button>
              <Button
                variant="ink"
                size="sm"
                icon={<Copy size={14} aria-hidden="true" />}
                loading={copying}
                disabled={copying}
                onClick={() => void handleCopy()}
              >
                {copying ? '复制中…' : '复制 AI 提示词'}
              </Button>
            </div>
          </div>
          <p className="prompt-card__hint">
            只读 · 共 {fmtInt(prompt.length)} 字符 · 已包含正文、审校要求与问题清单；复制后可直接粘贴给另一个 AI。
          </p>
          <p className="prompt-card__print-note">
            打印版仅保留提示词说明，未输出全文（共 {fmtInt(prompt.length)} 字符）。请在报告页展开查看，或导出 Markdown / JSON 获取完整提示词。
          </p>
          <div
            id="report-prompt-sheet"
            className={cn('prompt-sheet', open ? 'is-open' : 'is-collapsed')}
          >
            <pre
              className="prompt-sheet__pre"
              tabIndex={open ? 0 : undefined}
              aria-label="AI 提示词（只读）"
            >
              {prompt}
            </pre>
            {!open && <div className="prompt-sheet__fade" aria-hidden="true" />}
          </div>
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* CTA & colophon                                                      */
/* ------------------------------------------------------------------ */

function ReportCta({
  reportTitle,
  onEdit,
  onHistory,
  onTop,
}: {
  reportTitle: string;
  onEdit: () => void;
  onHistory: () => void;
  onTop: () => void;
}) {
  return (
    <section className="report-cta" aria-labelledby="report-cta-title">
      <div className="report-cta__ornament" aria-hidden="true">
        改
      </div>
      <div className="report-cta__main">
        <div className="report-cta__kicker">
          <Feather size={14} aria-hidden="true" />
          <span>REVISE · 改稿</span>
        </div>
        <h2 className="report-cta__title" id="report-cta-title">
          文章不厌百回改，得失寸心知。
        </h2>
        <p className="report-cta__text">
          带着这份审校报告回到工作台。先处理「必须处理」的硬伤，再逐条打磨提醒项；改完重新校一遍，看看分数会怎样回应你的修改。
        </p>
        {reportTitle && (
          <p className="report-cta__subject">
            当前稿件 · <span>{reportTitle}</span>
          </p>
        )}
      </div>
      <div className="report-cta__actions">
        <Button
          variant="primary"
          size="lg"
          icon={<PenLine size={16} aria-hidden="true" />}
          onClick={onEdit}
        >
          回到工作台修改
        </Button>
        <Button
          variant="secondary"
          size="lg"
          icon={<History size={16} aria-hidden="true" />}
          onClick={onHistory}
        >
          查看历史记录
        </Button>
        <button type="button" className="report-cta__top" onClick={onTop}>
          <ArrowUp size={14} aria-hidden="true" />
          回到顶部
        </button>
      </div>
    </section>
  );
}

function ReportColophon({ data, createdAt }: { data: NormalizedReport; createdAt: string }) {
  const engineLabel = [data.engine, data.version].filter(Boolean).join(' ');
  return (
    <footer className="report-colophon">
      <div className="report-colophon__brand">
        <span className="report-colophon__seal" aria-hidden="true">
          章
        </span>
        <div className="report-colophon__brand-text">
          <strong>章法 · 叙事要素审校台</strong>
          <span>以法度，量文章。</span>
        </div>
      </div>
      <div className="report-colophon__meta">
        {engineLabel && <span>审校引擎 · {engineLabel}</span>}
        {createdAt && <span>报告生成于 {formatDateTime(createdAt)}</span>}
        <span>本地生成 · 数据仅存此机</span>
      </div>
    </footer>
  );
}

/* ------------------------------------------------------------------ */
/* Report document (scrolling, spy nav, locating)                      */
/* ------------------------------------------------------------------ */

function ReportDocument({
  report,
  currentEngineVersion,
  exporting,
  onExport,
  onPrint,
  onEdit,
  onHistory,
}: {
  report: Report;
  currentEngineVersion: string;
  exporting: ExportFormat | null;
  onExport: (format: ExportFormat) => void;
  onPrint: () => void;
  onEdit: () => void;
  onHistory: () => void;
}) {
  const data = useMemo(() => normalizeReport(report), [report]);
  const docRef = useRef<HTMLElement>(null);
  const [activeSection, setActiveSection] = useState<SectionId>('report-overview');
  const [located, setLocated] = useState<number | null>(null);
  const locateTimer = useRef<number | null>(null);
  const locateFrame = useRef<number | null>(null);

  const reducedMotion = () =>
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const scrollToTop = useCallback(() => {
    const scroller = docRef.current?.closest<HTMLElement>('.page-scroll') ?? null;
    const behavior: ScrollBehavior = reducedMotion() ? 'auto' : 'smooth';
    if (scroller) scroller.scrollTo({ top: 0, behavior });
    else window.scrollTo({ top: 0, behavior });
  }, []);

  const jumpToSection = useCallback((id: SectionId) => {
    const root = docRef.current;
    const target = root?.querySelector<HTMLElement>(`#${id}`);
    if (!root || !target) return;
    setActiveSection(id);
    const behavior: ScrollBehavior = reducedMotion() ? 'auto' : 'smooth';
    const scroller = root.closest<HTMLElement>('.page-scroll');
    if (!scroller) {
      target.scrollIntoView({ behavior, block: 'start' });
      return;
    }
    /* Sticky nav is out of flow: subtract its height when present so the
       heading lands just below it on every breakpoint (nowrap or wrapped). */
    const nav = root.querySelector<HTMLElement>('.report-nav');
    const navStyle = nav ? window.getComputedStyle(nav) : null;
    const navSticky = Boolean(nav && navStyle && (navStyle.position === 'sticky' || navStyle.position === 'fixed'));
    const scrollerTop = scroller.getBoundingClientRect().top;
    /* Use the nav's sticky inset, not its current in-flow position: when the
       page is still at the top the nav has not stuck yet, and subtracting its
       in-flow offset would undershoot and leave the target under the sticky bar. */
    const stickyTop = navStyle ? Number.parseFloat(navStyle.top) : 0;
    const offset = navSticky && nav ? (Number.isFinite(stickyTop) ? stickyTop : 0) + nav.offsetHeight + 14 : 14;
    const targetTop = target.getBoundingClientRect().top - scrollerTop + scroller.scrollTop;
    const maxScroll = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
    const top = Math.min(maxScroll, Math.max(0, targetTop - offset));
    scroller.scrollTo({ top, behavior });
  }, []);

  const handleLocate = useCallback((position: number) => {
    if (locateTimer.current !== null) window.clearTimeout(locateTimer.current);
    if (locateFrame.current !== null) window.cancelAnimationFrame(locateFrame.current);
    // Reset first so the highlight can replay when the same issue is clicked twice.
    setLocated(null);
    locateFrame.current = window.requestAnimationFrame(() => {
      locateFrame.current = null;
      setLocated(position);
      const target = document.getElementById(`report-para-${position}`);
      if (target) {
        target.scrollIntoView({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'center' });
      }
      locateTimer.current = window.setTimeout(() => {
        setLocated(null);
        locateTimer.current = null;
      }, 2800);
    });
  }, []);

  useEffect(
    () => () => {
      if (locateTimer.current !== null) window.clearTimeout(locateTimer.current);
      if (locateFrame.current !== null) window.cancelAnimationFrame(locateFrame.current);
    },
    [],
  );

  useEffect(() => {
    const root = docRef.current;
    if (!root) return undefined;
    const scroller = root.closest<HTMLElement>('.page-scroll');
    const target: EventTarget = scroller ?? window;
    let frame = 0;

    const computeActive = () => {
      frame = 0;
      const threshold = (scroller ? scroller.getBoundingClientRect().top : 0) + 140;
      let current: SectionId = SECTIONS[0].id;
      let bestTop = -Infinity;
      for (const section of SECTIONS) {
        const element = root.querySelector<HTMLElement>(`#${section.id}`);
        if (!element) continue;
        const top = element.getBoundingClientRect().top;
        if (top <= threshold && top >= bestTop) {
          bestTop = top;
          current = section.id;
        }
      }
      const nearBottom = scroller
        ? scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 12
        : window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 12;
      if (nearBottom) current = SECTIONS[SECTIONS.length - 1].id;
      setActiveSection((previous) => (previous === current ? previous : current));
    };

    const onScroll = () => {
      if (frame === 0) frame = window.requestAnimationFrame(computeActive);
    };

    computeActive();
    target.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      if (frame !== 0) window.cancelAnimationFrame(frame);
      target.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, []);

  const reportTitle = text(report.projectTitle).trim() || '未命名审校';
  const createdAt = text(report.createdAt);
  const reportEngineVersion =
    text(report.engineVersion).trim() || text(report.meta?.version).trim();
  const isOldEngine = reportEngineVersion !== currentEngineVersion;

  return (
    <article className="report-doc" ref={docRef} aria-labelledby="report-title">
      <ReportHeader
        report={report}
        exporting={exporting}
        onExport={onExport}
        onPrint={onPrint}
        onBack={onEdit}
      />
      <ReportNav active={activeSection} onJump={jumpToSection} />
      {isOldEngine && (
        <OldReportNotice
          report={report}
          reportVersion={reportEngineVersion}
          currentVersion={currentEngineVersion}
          onRecheck={onEdit}
        />
      )}
      <ReportHero data={data} />
      <WorkbenchReportSection data={data} />
      <LanguageSection data={data} />
      <TaxonomyReportSection data={data} onLocate={handleLocate} />
      <TextSection data={data} located={located} />
      <IssuesSection data={data} onLocate={handleLocate} />
      <PromptSection prompt={data.prompt} />
      <ReportCta reportTitle={reportTitle} onEdit={onEdit} onHistory={onHistory} onTop={scrollToTop} />
      <ReportColophon data={data} createdAt={createdAt} />
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* Picker & empty states                                               */
/* ------------------------------------------------------------------ */

function ReportPicker({
  reports,
  openingId,
  onOpen,
  onHistory,
  onWorkbench,
}: {
  reports: ReportSummary[];
  openingId: string | null;
  onOpen: (id: string) => void;
  onHistory: () => void;
  onWorkbench: () => void;
}) {
  const recent = reports.slice(0, 4);
  const latest = reports[0];
  const latestOpening = !!latest && openingId === latest.id;

  return (
    <div className="report-picker">
      <div className="report-picker__ornament" aria-hidden="true">
        阅
      </div>
      <div className="report-picker__head">
        <div className="report-head__eyebrow">
          <span className="report-head__eyebrow-line" aria-hidden="true" />
          <span>REVIEW REPORT · 审校报告</span>
        </div>
        <h1 className="report-picker__title">选一份报告，接着读下去</h1>
        <p className="report-picker__text">
          审校报告会自动从本地档案中展开。若它还没有出现在眼前，可以从最近一份继续，或去历史记录里翻找。
        </p>
        <div className="report-picker__actions">
          <Button
            variant="primary"
            size="md"
            icon={<BookOpenText size={16} aria-hidden="true" />}
            loading={latestOpening}
            disabled={openingId !== null}
            onClick={() => {
              if (latest) onOpen(latest.id);
            }}
          >
            {latestOpening ? '正在翻开…' : '打开最近一份'}
          </Button>
          <Button variant="secondary" size="md" icon={<Archive size={15} aria-hidden="true" />} onClick={onHistory}>
            浏览全部历史
          </Button>
          <Button variant="ghost" size="md" icon={<PenLine size={15} aria-hidden="true" />} onClick={onWorkbench}>
            回到工作台
          </Button>
        </div>
      </div>

      <div className="report-picker__recent">
        <div className="report-picker__recent-head">
          <MiniKicker>最近存档</MiniKicker>
          <span className="report-picker__rule" aria-hidden="true" />
        </div>
        <ul className="report-picker__list">
          {recent.map((item) => {
            const isOpening = openingId === item.id;
            const verdict = resolveVerdict(item.verdict, num(item.score, 0));
            const subtitle = [
              text(item.chapterLabel).trim(),
              `${fmtInt(count(item.wordCount, 0))} 字`,
              `${fmtInt(count(item.issueCount, 0))} 项待改进`,
            ]
              .filter(Boolean)
              .join(' · ');
            return (
              <li key={item.id}>
                <button
                  type="button"
                  className={cn('report-picker__row', isOpening && 'is-opening')}
                  onClick={() => onOpen(item.id)}
                  disabled={openingId !== null}
                >
                  <span className="report-picker__row-date">{formatDateTime(item.createdAt)}</span>
                  <span className="report-picker__row-main">
                    <span className="report-picker__row-title">{text(item.title).trim() || '未命名审校'}</span>
                    <span className="report-picker__row-sub">{subtitle}</span>
                  </span>
                  <span className={cn('report-picker__row-score', `report-picker__row-score--${verdict}`)}>
                    {isOpening && <Spinner label="正在打开报告" size={15} />}
                    {typeof item.score === 'number' && Number.isFinite(item.score) ? fmtInt(item.score) : '—'}
                  </span>
                  <ChevronRight size={16} className="report-picker__row-chev" aria-hidden="true" />
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

function NoReportState({
  onWorkbench,
  onDemo,
  demoLoading,
}: {
  onWorkbench: () => void;
  onDemo: () => void;
  demoLoading: boolean;
}) {
  return (
    <div className="report-empty">
      <div className="report-empty__ornament" aria-hidden="true">
        <span>待</span>
        <small>阅</small>
      </div>
      <EmptyState
        icon={<ScrollText size={30} />}
        eyebrow="NO REPORT YET · 案头待阅"
        title="还没有可读的审校报告"
        description={
          <>
            <p>
              报告是稿子的一面镜子。把一章正文放进工作台，定好要素配比与用语规矩，发起一次审校，这里就会多出一份带着批注的长评。
            </p>
            <p className="report-empty__sub">
              报告只保存在这台电脑上；每一份审校都会同时进入历史记录。
            </p>
          </>
        }
        action={
          <div className="report-empty__actions">
            <Button
              variant="primary"
              size="md"
              icon={<PenLine size={15} aria-hidden="true" />}
              onClick={onWorkbench}
            >
              去工作台起笔
            </Button>
            <Button
              variant="secondary"
              size="md"
              icon={<Sparkles size={15} aria-hidden="true" />}
              loading={demoLoading}
              disabled={demoLoading}
              onClick={onDemo}
            >
              载入示例文章
            </Button>
          </div>
        }
      />
      <ol className="report-empty__steps">
        <li>
          <span className="report-empty__step-no">01</span>
          <div>
            <strong>备稿</strong>
            <p>在工作台粘贴或载入一章正文，确认章节名。</p>
          </div>
        </li>
        <li>
          <span className="report-empty__step-no">02</span>
          <div>
            <strong>定规矩</strong>
            <p>调好五要素配比，写下角色、对话与描写的要求。</p>
          </div>
        </li>
        <li>
          <span className="report-empty__step-no">03</span>
          <div>
            <strong>起笔审校</strong>
            <p>拿到分数、逐段标注、问题清单与改写提示词。</p>
          </div>
        </li>
      </ol>
    </div>
  );
}

function LoadingReport() {
  return (
    <div className="report-loading" role="status" aria-live="polite">
      <Spinner label="正在整理审校报告" size={26} />
      <p>正在整理审校报告…</p>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Page                                                                */
/* ------------------------------------------------------------------ */

export default function ReportPage() {
  const { activeReport, reports, openReport, navigate, toast, loadDemo, loading, meta } = useApp();
  const rootRef = useRef<HTMLDivElement>(null);
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [demoLoading, setDemoLoading] = useState(false);
  const activeReportId = activeReport?.id ?? null;

  /* When another archived report is opened, land on its top. */
  useEffect(() => {
    if (!activeReportId) return;
    const scroller = rootRef.current?.closest<HTMLElement>('.page-scroll');
    if (scroller) scroller.scrollTo({ top: 0, behavior: 'auto' });
    else window.scrollTo({ top: 0, behavior: 'auto' });
  }, [activeReportId]);

  const openExportsFolder = useCallback(() => {
    void api
      .openFolder('exports')
      .then((result) => {
        if (result && result.ok === false) {
          toast('没能打开导出目录，请稍后再试。', { tone: 'error' });
        }
      })
      .catch(() => {
        toast('没能打开导出目录，请稍后再试。', { tone: 'error' });
      });
  }, [toast]);

  const handleExport = useCallback(
    async (format: ExportFormat) => {
      if (!activeReport || exporting) return;
      const reportId = activeReport.id;
      const baseTitle = text(activeReport.projectTitle).trim() || '审校报告';
      setExporting(format);
      try {
        const result = await api.exportReport(reportId, format);
        const filename = text(result?.filename).trim() || `${baseTitle}.${format === 'md' ? 'md' : 'json'}`;
        toast(`已导出「${filename}」到本地导出目录。`, {
          tone: 'success',
          action: { label: '打开文件夹', onClick: openExportsFolder },
        });
      } catch (error) {
        toast(
          error instanceof Error && error.message
            ? error.message
            : `导出 ${format === 'md' ? 'Markdown' : 'JSON'} 失败，请稍后再试。`,
          { tone: 'error' },
        );
      } finally {
        setExporting(null);
      }
    },
    [activeReport, exporting, openExportsFolder, toast],
  );

  const handlePrint = useCallback(() => {
    try {
      window.print();
    } catch {
      toast('当前环境不支持直接打印，请使用浏览器菜单打印。', { tone: 'error' });
    }
  }, [toast]);

  const handleOpen = useCallback(
    async (id: string) => {
      if (!id || openingId) return;
      setOpeningId(id);
      try {
        await openReport(id);
      } finally {
        setOpeningId((current) => (current === id ? null : current));
      }
    },
    [openReport, openingId],
  );

  const handleOpenClick = useCallback(
    (id: string) => {
      void handleOpen(id);
    },
    [handleOpen],
  );

  const handleLoadDemo = useCallback(async () => {
    if (demoLoading) return;
    setDemoLoading(true);
    try {
      await loadDemo();
    } finally {
      setDemoLoading(false);
    }
  }, [demoLoading, loadDemo]);

  const handleDemoClick = useCallback(() => {
    void handleLoadDemo();
  }, [handleLoadDemo]);

  const goWorkbench = useCallback(() => navigate('workbench'), [navigate]);
  const goHistory = useCallback(() => navigate('history'), [navigate]);
  const currentEngineVersion = text(meta?.engineVersion).trim() || FALLBACK_ENGINE_VERSION;

  return (
    <div className="report-page" ref={rootRef}>
      {activeReport ? (
        <ReportDocument
          key={activeReport.id}
          report={activeReport}
          currentEngineVersion={currentEngineVersion}
          exporting={exporting}
          onExport={handleExport}
          onPrint={handlePrint}
          onEdit={goWorkbench}
          onHistory={goHistory}
        />
      ) : loading ? (
        <LoadingReport />
      ) : reports.length > 0 ? (
        <ReportPicker
          reports={reports}
          openingId={openingId}
          onOpen={handleOpenClick}
          onHistory={goHistory}
          onWorkbench={goWorkbench}
        />
      ) : (
        <NoReportState onWorkbench={goWorkbench} onDemo={handleDemoClick} demoLoading={demoLoading} />
      )}
    </div>
  );
}
