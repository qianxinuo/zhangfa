/**
 * 章法 v3 数据契约（详见 V3_CONTRACT.md）。
 * 旧 v1/v2 报告缺 v3 字段，Report 页的 normalizeReport 负责兼容补齐。
 */

/** 旧 3 桶聚合（仅用于兼容旧报告、三桶辅助统计）。 */
export type Sentiment = 'positive' | 'negative' | 'neutral';
export type Polarity = 'strong_positive' | 'weak_positive' | 'neutral' | 'weak_negative' | 'strong_negative';
export type PolarityBucket = 'positive' | 'neutral' | 'negative';
export type SpeechAct = '疑问' | '肯定' | '否定' | '感叹';

export type ElementKey = 'dialogue' | 'narration' | 'action' | 'modality' | 'scene';
export type EntryCategory =
  | 'emotion'
  | 'action'
  | 'expression'
  | 'psyche'
  | 'appearance'
  | 'scene'
  | 'imagery';
export type WordClass = '动词' | '形容词' | '副词' | '名词' | '量词' | '代词' | '介词/方位词' | '拟声词';

export type EmotionTag =
  | '喜悦'
  | '爱意'
  | '期待'
  | '平静'
  | '愤怒'
  | '悲伤'
  | '恐惧'
  | '厌恶'
  | '愧疚'
  | '焦虑'
  | '惊讶'
  | '怅然'
  | '羞耻/尴尬'
  | '轻蔑/鄙视'
  | '感动/感激'
  | '孤独/疏离'
  | '希望/憧憬'
  | '自豪/骄傲'
  | '嫉妒/羡慕'
  | '同情/怜悯'
  | '敬畏/震撼'
  | '好奇/兴趣'
  | '委屈'
  | '矛盾/纠结'
  | '麻木/空洞';

export type BodyPart = '头部' | '面部' | '眼神' | '颈肩' | '手臂手部' | '躯干' | '下肢';
export type ExpressionRegion = '眉部' | '眼部' | '口唇' | '面部整体';
export type PsycheDimension = '认知' | '意志' | '动机' | '感知';
export type AppearanceKind = '容貌' | '体型' | '服饰' | '气质' | '伤残/特征';
export type SceneKind = '天象气候' | '时间节律' | '地理空间' | '光线色彩' | '声响环境' | '氛围基调';
export type ImageryKind = '暗黑意象' | '哥特意象' | '宗教意象';

export type CheckStatus = 'pass' | 'warn' | 'fail';
export type IssueSeverity = 'error' | 'warning' | 'info';
/** v4：句首锚点（段落开头先出现的是角色名、人称代词、引号对白，还是其他）。 */
export type OpeningAnchor = 'character' | 'pronoun' | 'quoted' | 'other';

export interface Character {
  id: string;
  name: string;
  /**
   * v4：逐角色倾向判定开关。缺省按「启用」处理（旧项目载入时由 storage 补齐）。
   * 有效的角色判定开关 = polarityRequirement.character.enabled && polarityEnabled。
   */
  polarityEnabled?: boolean;
  /** v4：逐角色正 / 中 / 负目标（合计 100）；缺省沿用 polarityRequirement.character.targets。 */
  polarityTargets?: PolarityTargets;
}

export interface LexiconEntry {
  id: string;
  word: string;
  category: EntryCategory;
  wordClass: WordClass;
  /** 带极性类目必填；emotion / psyche / imagery 必须为 null。 */
  polarity: Polarity | null;
  emotionTag?: EmotionTag;
  bodyPart?: BodyPart;
  compositeAction?: boolean;
  expressionRegion?: ExpressionRegion;
  psycheDimension?: PsycheDimension;
  appearanceKind?: AppearanceKind;
  sceneKind?: SceneKind;
  imageryKind?: ImageryKind;
  /** 语境敏感词：按默认极性入统计，同时给出偏正 / 偏负两种用法示例供复核。 */
  contextSensitive?: boolean;
  contextPositive?: string;
  contextNegative?: string;
  /** 言语行为标签（附加在动词 / 神态动作上；语气不再是独立词库）。 */
  speechAct?: SpeechAct;
  builtin: boolean;
  note?: string;
}

export interface ProjectRules {
  pureDialogue: boolean;
  nameTag: boolean;
  namePosition: 'before' | 'after';
  attachAction: boolean;
  attachAdjective: boolean;
  allowInformal: boolean;
}

export interface ElementShares {
  dialogue: number;
  narration: number;
  action: number;
  modality: number;
  scene: number;
}

export interface SentimentRequirement {
  enabled: { positive: boolean; neutral: boolean; negative: boolean };
  targets: { positive: number; neutral: number; negative: number };
}

export interface PolarityTargets {
  positive: number;
  neutral: number;
  negative: number;
}

export interface PolarityGroupRequirement {
  enabled: boolean;
  targets: PolarityTargets;
}

export interface PolarityRequirement {
  /**
   * v4：character.targets 作为新建角色的默认目标；character.enabled 仍是组级总闸，
   * 每个角色是否判定由 Character.polarityEnabled 决定（两者都为真才判定）。
   */
  character: PolarityGroupRequirement;
  scene: PolarityGroupRequirement;
}

export interface SentenceDiversityRequirement {
  enabled: boolean;
  windowSize: number;
  maxRepeat: number;
}

export interface RepetitionRequirement {
  shareEnabled: boolean;
  shareLimit: number;
  countEnabled: boolean;
  countLimit: number;
}

export interface Project {
  title: string;
  chapterLabel: string;
  article: string;
  characters: Character[];
  toggles: { narration: boolean; action: boolean; modality: boolean; scene: boolean };
  shares: ElementShares;
  rules: ProjectRules;
  sentimentRequirement: SentimentRequirement;
  polarityRequirement: PolarityRequirement;
  repetition: RepetitionRequirement;
  sentenceDiversity: SentenceDiversityRequirement;
  /** v5：多维标签分析选项。旧项目缺省时按关闭处理。 */
  analysisOptions?: AnalysisOptions;
  updatedAt?: string;
}

export interface AnalysisOptions {
  /** “AI 语境分析”开关；实现为离线本地规则候选，不调用外部模型，也不改旧评分。 */
  contextAi: boolean;
}

/* ------------------------------------------------------------------ */
/* 要素 / 角色 / 规则                                                   */
/* ------------------------------------------------------------------ */

export interface ElementShareResult {
  key: ElementKey;
  label: string;
  enabled: boolean;
  target: number;
  actual: number;
  diff: number;
  status: CheckStatus;
  matchedChars: number;
  /** 真正命中词库的字数（4.2.0 起记录；旧报告无此字段）。覆盖字数含未命中词库的字。 */
  hitWordChars?: number;
  note?: string;
}

export interface CharacterResult {
  name: string;
  appearance: number;
  dialogueCount: number;
  found: boolean;
  status: CheckStatus;
  note: string;
}

export interface RuleCheck {
  key: string;
  label: string;
  enabled: boolean;
  status: CheckStatus;
  detail: string;
  passedCount?: number;
  totalCount?: number;
}

/* ------------------------------------------------------------------ */
/* 词性占比（三桶）与用词复用                                            */
/* ------------------------------------------------------------------ */

export interface SentimentShareRowResult {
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

export interface SentimentCheckResult {
  rows: SentimentShareRowResult[];
  countedHits: number;
  totalHits: number;
  status: CheckStatus;
  detail: string;
}

export interface RepetitionShareScope {
  wordClass: WordClass;
  totalHits: number;
  evaluated: boolean;
}

export interface RepetitionShareItem {
  word: string;
  category: EntryCategory;
  wordClass: WordClass;
  count: number;
  categoryHits: number;
  share: number;
  over: boolean;
  alternatives: string[];
}

export interface RepetitionShareResult {
  enabled: boolean;
  limit: number;
  status: CheckStatus;
  items: RepetitionShareItem[];
  scopes: RepetitionShareScope[];
  detail: string;
}

export interface RepetitionCountItem {
  word: string;
  category: EntryCategory;
  wordClass: WordClass;
  count: number;
  over: boolean;
  alternatives: string[];
}

export interface RepetitionCountResult {
  enabled: boolean;
  limit: number;
  minWordLength: number;
  status: CheckStatus;
  items: RepetitionCountItem[];
  overCount: number;
  detail: string;
}

export interface RepetitionResult {
  share: RepetitionShareResult;
  count: RepetitionCountResult;
}

/* ------------------------------------------------------------------ */
/* 语言校验：欧化 / 非正式                                              */
/* ------------------------------------------------------------------ */

export type EuropeanizedPatternKey =
  | 'long_attributive'
  | 'de_chain'
  | 'dang_shi'
  | 'empty_verb'
  | 'zhi_yi';

export interface EuropeanizedOccurrence {
  paragraphIndex: number;
  start: number;
  end: number;
  text: string;
  note: string;
}

export interface EuropeanizedPatternResult {
  key: EuropeanizedPatternKey;
  label: string;
  description: string;
  status: CheckStatus;
  count: number;
  occurrences: EuropeanizedOccurrence[];
  suggestion: string;
}

export interface EuropeanizedResult {
  enabled: boolean;
  penalized: boolean;
  status: CheckStatus;
  total: number;
  patterns: EuropeanizedPatternResult[];
  detail: string;
  methodNote: string;
}

export interface InformalFeature {
  key: string;
  label: string;
  count: number;
  examples: string[];
}

export interface InformalResult {
  enabled: boolean;
  status: 'allowed' | 'strict';
  note: string;
  features: InformalFeature[];
  suggestions: string[];
}

/* ------------------------------------------------------------------ */
/* 角色 / 场景倾向（逐词 5 级 → 汇总）                                   */
/* ------------------------------------------------------------------ */

export interface PolarityShareRow {
  key: PolarityBucket;
  label: string;
  target: number;
  actual: number;
  diff: number;
  count: number;
  status: CheckStatus;
}

export interface PolarityWordStat {
  word: string;
  count: number;
  polarity: Polarity | null;
  polarityLabel: string;
  category: EntryCategory;
  categoryLabel: string;
  wordClass: WordClass;
  contextSensitive: boolean;
  contextPositive?: string;
  contextNegative?: string;
}

export type PolarityTendency = 'positive' | 'negative' | 'neutral' | 'none';

export interface PolarityProfile {
  key: string;
  kind: 'character' | 'scene';
  name: string;
  enabled: boolean;
  totalHits: number;
  counts: Record<Polarity, number>;
  buckets: { positive: number; neutral: number; negative: number };
  actual: { positive: number; neutral: number; negative: number };
  target: { positive: number; neutral: number; negative: number };
  diff: { positive: number; neutral: number; negative: number };
  rows: PolarityShareRow[];
  dominant: Polarity | null;
  tendency: PolarityTendency;
  tendencyLabel: string;
  status: CheckStatus;
  topWords: PolarityWordStat[];
  source: { dialogue: number; attribution: number; narration: number };
  paragraphIndexes: number[];
  excerpt?: string;
  detail: string;
}

export interface PolarityCheckResult {
  enabled: boolean;
  status: CheckStatus;
  characterEnabled: boolean;
  sceneEnabled: boolean;
  characters: PolarityProfile[];
  scenes: PolarityProfile[];
  unattributed: number;
  detail: string;
  methodNote: string;
}

/* ------------------------------------------------------------------ */
/* 句式多样性                                                           */
/* ------------------------------------------------------------------ */

export interface DiversityPatternStat {
  key: string;
  label: string;
  count: number;
  lines: number[];
}

export interface DiversityLineInfo {
  index: number;
  lineNumber: number;
  speaker: string | null;
  patternKey: string;
  patternLabel: string;
  text: string;
  /** v4：该句在所属段落中的句首锚点。 */
  openingAnchor?: OpeningAnchor;
  openingLabel?: string;
  openingWord?: string;
}

export interface DiversityViolation {
  /** v4：pattern = 对白句式滑窗违规；opening = 段落句首人物/代词锚点违规（旧报告缺省视为 pattern）。 */
  kind?: 'pattern' | 'opening';
  startIndex: number;
  endIndex: number;
  windowSize: number;
  patternKey: string;
  patternLabel: string;
  count: number;
  limit: number;
  lineIndexes: number[];
  detail: string;
  /** v4：opening 违规额外给出涉及段落索引与锚点标签；pattern 违规不填。 */
  anchor?: 'person' | OpeningAnchor;
  anchorLabel?: string;
  paragraphIndexes?: number[];
}

export interface OpeningAnchorStat {
  key: OpeningAnchor;
  label: string;
  count: number;
  paragraphIndexes: number[];
}

export interface SentenceDiversityResult {
  enabled: boolean;
  windowSize: number;
  maxRepeat: number;
  status: CheckStatus;
  totalLines: number;
  patternCount: number;
  patterns: DiversityPatternStat[];
  lines: DiversityLineInfo[];
  /** v4：全部违规（pattern + opening）合并，旧报告只有 pattern。 */
  violations: DiversityViolation[];
  patternViolations?: DiversityViolation[];
  openingViolations?: DiversityViolation[];
  openingStats?: OpeningAnchorStat[];
  /** v4：按非空段落统计的句首锚点总览（与对白行滑窗分开检查）。 */
  totalParagraphs?: number;
  personOpeningCount?: number;
  detail: string;
  methodNote: string;
}

/* ------------------------------------------------------------------ */
/* 问题 / 标注 / 报告                                                   */
/* ------------------------------------------------------------------ */

export interface Issue {
  id: string;
  severity: IssueSeverity;
  code: string;
  title: string;
  detail: string;
  suggestion: string;
  excerpt?: string;
  paragraphIndex?: number;
  start?: number;
  end?: number;
}

export interface AnnotationMark {
  start: number;
  end: number;
  word: string;
  category: EntryCategory;
  /** v3：5 级极性；非极性类目为 null。 */
  polarity: Polarity | null;
  polarityLabel: string;
  label: string;
  wordClass: WordClass;
  contextSensitive?: boolean;
  speechAct?: SpeechAct;
  /** 仅旧 v1/v2 报告兼容字段。 */
  sentiment?: Sentiment;
}

export interface AnnotationSpan {
  start: number;
  end: number;
  kind: ElementKey;
  marks: AnnotationMark[];
}

export interface AnnotatedParagraph {
  index: number;
  text: string;
  spans: AnnotationSpan[];
  /** v4：标注正文的句首锚点提示（旧报告无此字段）。 */
  openingAnchor?: OpeningAnchor;
  openingLabel?: string;
  openingWord?: string;
}

export interface DialogueLine {
  index: number;
  speaker: string | null;
  text: string;
  raw: string;
  paragraphIndex: number;
  start: number;
  end: number;
  namePosition: 'before' | 'after' | 'both' | 'none';
  attribution: string;
  attributionAction: boolean;
  attributionAdjective: boolean;
  speechAct: SpeechAct;
  speechActSource: 'verb' | 'punctuation' | 'default';
  patternKey: string;
  patternLabel: string;
  /** v4：句首锚点（取所属段落开头；旧报告无此字段）。 */
  openingAnchor?: OpeningAnchor;
  openingLabel?: string;
  openingWord?: string;
}

export interface TagWordStat {
  word: string;
  count: number;
  category: EntryCategory;
  wordClass: WordClass;
  polarity: Polarity | null;
  polarityLabel: string;
  contextSensitive?: boolean;
  label?: string;
  /** 仅旧报告兼容字段。 */
  sentiment?: Sentiment;
}

export interface TagCategoryStat {
  category: EntryCategory;
  label: string;
  hits: number;
  words: TagWordStat[];
}

export interface ReportStats {
  pass: number;
  warn: number;
  fail: number;
  /** 三桶聚合计数（兼容旧 UI 与辅助统计）。 */
  sentiment: { positive: number; negative: number; neutral: number };
  polarity: Record<Polarity, number>;
  polarityHits: number;
  totalHits: number;
  categoryHits: Record<EntryCategory, number>;
  dialogueCount: number;
  dialogueChars: number;
  nonDialogueChars: number;
}

/** 旧报告的五级质量分判定（只用于尚无作者工作台的旧存档）。 */
export type LegacyVerdict = 'excellent' | 'good' | 'needs_work' | 'off_track';
/** 新报告的作者目标达成度判定，不与旧质量分档位混用。 */
export type AuthorVerdict = 'author_aligned' | 'author_close' | 'author_apart' | 'author_unset';
export type Verdict = LegacyVerdict | AuthorVerdict;

export interface Report {
  id: string;
  createdAt: string;
  /** 生成该报告的引擎版本（旧报告可能缺省）。 */
  engineVersion?: string;
  generatedAt?: string;
  projectTitle: string;
  chapterLabel: string;
  articleSnapshot: string;
  score: number;
  verdict: Verdict;
  verdictLabel: string;
  summary: string;
  wordCount: number;
  paragraphCount: number;
  stats: ReportStats;
  shares: ElementShareResult[];
  characters: CharacterResult[];
  ruleChecks: RuleCheck[];
  languageChecks: RuleCheck[];
  sentimentCheck: SentimentCheckResult;
  repetition: RepetitionResult;
  europeanized: EuropeanizedResult;
  informal: InformalResult;
  polarityCheck: PolarityCheckResult;
  sentenceDiversity: SentenceDiversityResult;
  issues: Issue[];
  tags: TagCategoryStat[];
  dialogueLines: DialogueLine[];
  paragraphs: AnnotatedParagraph[];
  strengths: string[];
  suggestions: string[];
  aiPrompt: string;
  markdown: string;
  /** v5：多维标签报告层。旧报告没有该字段，界面按“未生成”处理。 */
  facets?: FacetReport | null;
  meta: { engine: string; version: string; methodNote: string };
}

/* ------------------------------------------------------------------ */
/* v5 多维标签（Facets）                                                */
/* ------------------------------------------------------------------ */

export type FacetDimensionKey =
  | 'pos'
  | 'descriptionObjects'
  | 'domains'
  | 'domainSubdomains'
  | 'imageryFunctions'
  | 'aestheticTones'
  | 'polarityValue'
  | 'phraseStructures';

export interface FacetValueDef {
  code: string;
  label: string;
  group?: string;
}

export interface FacetDimensionDef {
  key: FacetDimensionKey;
  label: string;
  kind: string;
  scope: string;
  description: string;
  values: FacetValueDef[];
}

export interface FacetVector {
  pos: string[];
  descriptionObjects: string[];
  domains: string[];
  domainSubdomains: string[];
  imageryFunctions: string[];
  aestheticTones: string[];
  /** null = 未标注；绝不当作中性 0。 */
  polarityValue: number | null;
  polarityBasis: string;
}

export interface FacetEntry extends FacetVector {
  word: string;
  category: EntryCategory;
}

export interface FacetCatalog {
  schemaVersion: string;
  dimensions: FacetDimensionDef[];
  entries: Record<string, FacetEntry>;
  stats: {
    entryCount: number;
    values: Record<string, Record<string, number>>;
    polarity: {
      distribution: Record<Polarity, number>;
      average: number | null;
      rated: number;
      unrated: number;
    };
  };
}

export interface FacetStatRow {
  code: string;
  label: string;
  count: number;
  share?: number;
}

export interface FacetPolarityDistributionRow {
  code: Polarity;
  label: string;
  value: number;
  count: number;
}

export interface FacetContextItem {
  word: string;
  category: EntryCategory;
  label: string;
  paragraphIndex: number;
  start: number;
  end: number;
  clause: string;
  baseValue: number;
  suggestedValue: number;
  suggestedLabel: string;
  delta: number;
  direction: string;
  basis: string;
  positiveCues: string[];
  negativeCues: string[];
  exampleSimilarity?: { positive?: number; negative?: number };
  contrast?: boolean;
  confidence: number;
  reviewRequired: boolean;
}

export interface FacetPhraseItem {
  start: number;
  end: number;
  text: string;
  kind: string;
  label: string;
  paragraphIndex: number;
  sentenceIndex?: number;
  confidence: number;
  rule: string;
  needsReview: boolean;
}

export interface FacetReport {
  schemaVersion: string;
  dimensions: FacetDimensionDef[];
  words: Record<string, { count: number; category: EntryCategory; facets: FacetVector }>;
  summary: {
    markCount: number;
    uniqueWords: number;
    pos: FacetStatRow[];
    descriptionObjects: FacetStatRow[];
    domains: FacetStatRow[];
    domainSubdomains: FacetStatRow[];
    imageryFunctions: FacetStatRow[];
    aestheticTones: FacetStatRow[];
    polarity: {
      distribution: FacetPolarityDistributionRow[];
      average: number | null;
      rated: number;
      unrated: number;
      effective: {
        distribution: FacetPolarityDistributionRow[];
        average: number | null;
        adjusted: number;
        contextEnabled: boolean;
      };
    };
  };
  phrases: {
    note: string;
    total: number;
    counts: { code: string; label: string; count: number }[];
    items: FacetPhraseItem[];
    truncated?: boolean;
  };
  context: {
    enabled: boolean;
    mode: string;
    methodNote: string;
    candidateCount: number;
    appliedCount: number;
    items: FacetContextItem[];
    truncated?: boolean;
  };
  note: string;
}

export interface ReportSummary {
  id: string;
  title: string;
  chapterLabel: string;
  createdAt: string;
  /** 新报告为作者目标达成度；作者尚未启用任何可计算目标时为 null，不当作 0 分。 */
  score: number | null;
  verdict: Report['verdict'];
  verdictLabel: string;
  wordCount: number;
  issueCount: number;
  excerpt: string;
}

export interface BootstrapData {
  project: Project;
  lexicon: LexiconEntry[];
  reports: ReportSummary[];
  /** v5：内置词库的可枚举多维标签目录（旧服务可能无此字段）。 */
  facets?: FacetCatalog;
  meta: {
    dataDir: string;
    lexiconCount: number;
    reportCount: number;
    /** 应用版本，不是引擎版本。 */
    version: string;
    /** 当前引擎版本（来自 engine.ENGINE_VERSION；用于旧报告提示，缺省时可回退）。 */
    engineVersion?: string;
  };
  /** 数据版本号（单调递增）；所有变更请求都必须以 If-Match 携带当前版本。 */
  revision: number;
}

export interface ApiErrorShape {
  error?: string;
  code?: string;
  revision?: number;
}
