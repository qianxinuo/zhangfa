import type {
  AppearanceKind,
  BodyPart,
  ElementKey,
  EmotionTag,
  EntryCategory,
  ExpressionRegion,
  ImageryKind,
  LexiconEntry,
  OpeningAnchor,
  Polarity,
  PolarityBucket,
  PsycheDimension,
  SceneKind,
  SpeechAct,
  AuthorVerdict,
  Verdict,
  WordClass,
} from './types';

export interface ElementMeta {
  key: ElementKey;
  label: string;
  shortLabel: string;
  hint: string;
  color: string;
  soft: string;
}

export const ELEMENTS: ElementMeta[] = [
  {
    key: 'dialogue',
    label: '人物对话',
    shortLabel: '对话',
    hint: '角色说出口的话，是文章的骨架',
    color: 'var(--el-dialogue)',
    soft: 'var(--el-dialogue-soft)',
  },
  {
    key: 'narration',
    label: '旁白',
    shortLabel: '旁白',
    hint: '不属于动作、情态、场景的叙述句',
    color: 'var(--el-narration)',
    soft: 'var(--el-narration-soft)',
  },
  {
    key: 'action',
    label: '动作描写',
    shortLabel: '动作',
    hint: '人物的举止与身体动作',
    color: 'var(--el-action)',
    soft: 'var(--el-action-soft)',
  },
  {
    key: 'modality',
    label: '情态描写',
    shortLabel: '情态',
    hint: '神态表情与心理活动，人物的情态底色',
    color: 'var(--el-modality)',
    soft: 'var(--el-modality-soft)',
  },
  {
    key: 'scene',
    label: '场景描写',
    shortLabel: '场景',
    hint: '天象、时令、空间、光影、声响与氛围',
    color: 'var(--el-scene)',
    soft: 'var(--el-scene-soft)',
  },
];

export const ELEMENT_MAP: Record<ElementKey, ElementMeta> = Object.fromEntries(
  ELEMENTS.map((e) => [e.key, e]),
) as Record<ElementKey, ElementMeta>;

export const TOGGLEABLE_ELEMENTS: ElementKey[] = ['narration', 'action', 'modality', 'scene'];

export type CategoryTagField =
  | 'emotionTag'
  | 'bodyPart'
  | 'expressionRegion'
  | 'psycheDimension'
  | 'appearanceKind'
  | 'sceneKind'
  | 'imageryKind';

export interface CategoryMeta {
  key: EntryCategory;
  label: string;
  english: string;
  description: string;
  color: string;
  soft: string;
  tagField: CategoryTagField;
  tagLabel: string;
  /** 是否使用五级极性；false 的库极性为 null（类目定性）。 */
  polarityBearing: boolean;
}

export const CATEGORIES: CategoryMeta[] = [
  {
    key: 'emotion',
    label: '情感词库',
    english: 'EMOTION',
    description: '写人物心里翻涌的情绪。类目本身即定性，不再重复标注极性。',
    color: 'var(--cat-emotion)',
    soft: 'var(--cat-emotion-soft)',
    tagField: 'emotionTag',
    tagLabel: '情感标签',
    polarityBearing: false,
  },
  {
    key: 'action',
    label: '动作词库',
    english: 'ACTION',
    description: '让角色的一举一动落在具体的身体部位上，画面才会成立。',
    color: 'var(--cat-action)',
    soft: 'var(--cat-action-soft)',
    tagField: 'bodyPart',
    tagLabel: '身体部位',
    polarityBearing: true,
  },
  {
    key: 'expression',
    label: '神态表情库',
    english: 'EXPRESSION',
    description: '外在可观察的面部神态，按眉、眼、口唇与面部整体细分。',
    color: 'var(--cat-expression)',
    soft: 'var(--cat-expression-soft)',
    tagField: 'expressionRegion',
    tagLabel: '表情区域',
    polarityBearing: true,
  },
  {
    key: 'psyche',
    label: '心理状态库',
    english: 'PSYCHE',
    description: '内在不可观察的心理活动，与情感词库互补，不标极性。',
    color: 'var(--cat-psyche)',
    soft: 'var(--cat-psyche-soft)',
    tagField: 'psycheDimension',
    tagLabel: '心理维度',
    polarityBearing: false,
  },
  {
    key: 'appearance',
    label: '外貌描写库',
    english: 'APPEARANCE',
    description: '容貌、体型、服饰、气质与伤残特征，是人物出场的第一眼。',
    color: 'var(--cat-appearance)',
    soft: 'var(--cat-appearance-soft)',
    tagField: 'appearanceKind',
    tagLabel: '外貌类目',
    polarityBearing: true,
  },
  {
    key: 'scene',
    label: '场景词库',
    english: 'SCENE',
    description: '从天象气候到氛围基调，按“客观环境 → 主观感受”层层铺开。',
    color: 'var(--cat-scene)',
    soft: 'var(--cat-scene-soft)',
    tagField: 'sceneKind',
    tagLabel: '场景类目',
    polarityBearing: true,
  },
  {
    key: 'imagery',
    label: '比喻/意象库',
    english: 'IMAGERY',
    description: '暗黑、哥特与宗教意象——比喻与象征是氛围的另一种写法。',
    color: 'var(--cat-imagery)',
    soft: 'var(--cat-imagery-soft)',
    tagField: 'imageryKind',
    tagLabel: '意象类目',
    polarityBearing: false,
  },
];

export const CATEGORY_MAP: Record<EntryCategory, CategoryMeta> = Object.fromEntries(
  CATEGORIES.map((c) => [c.key, c]),
) as Record<EntryCategory, CategoryMeta>;

export const POLARITY_CATEGORIES: EntryCategory[] = ['action', 'expression', 'appearance', 'scene'];
export const NON_POLARITY_CATEGORIES: EntryCategory[] = ['emotion', 'psyche', 'imagery'];

/** 旧 3 桶（词性占比的三行、以及倾向汇总的三桶）。 */
export interface SentimentMeta {
  key: PolarityBucket;
  label: string;
  shortLabel: string;
  description: string;
  color: string;
  soft: string;
}

export const SENTIMENTS: SentimentMeta[] = [
  {
    key: 'positive',
    label: '正面',
    shortLabel: '正',
    description: '强正与弱正合并后的正向倾向',
    color: 'var(--sent-positive)',
    soft: 'var(--sent-positive-soft)',
  },
  {
    key: 'negative',
    label: '负面',
    shortLabel: '负',
    description: '强负与弱负合并后的负向倾向',
    color: 'var(--sent-negative)',
    soft: 'var(--sent-negative-soft)',
  },
  {
    key: 'neutral',
    label: '中性',
    shortLabel: '中',
    description: '只作描述，不带明显褒贬色彩',
    color: 'var(--sent-neutral)',
    soft: 'var(--sent-neutral-soft)',
  },
];

/** 顺序保持 正 → 中 → 负，便于滑条与表格一致。 */
export const SENTIMENT_MAP: Record<PolarityBucket, SentimentMeta> = Object.fromEntries(
  SENTIMENTS.map((s) => [s.key, s]),
) as Record<PolarityBucket, SentimentMeta>;

export interface PolarityMeta {
  key: Polarity;
  label: string;
  shortLabel: string;
  description: string;
  color: string;
  soft: string;
  bucket: PolarityBucket;
  /** -2 强负、-1 弱负、0 中性、1 弱正、2 强正。 */
  sign: number;
}

export const POLARITIES: PolarityMeta[] = [
  {
    key: 'strong_positive',
    label: '强正面',
    shortLabel: '强正',
    description: '强烈褒义、鲜明正向',
    color: 'var(--pol-strong-positive)',
    soft: 'var(--pol-strong-positive-soft)',
    bucket: 'positive',
    sign: 2,
  },
  {
    key: 'weak_positive',
    label: '弱正面',
    shortLabel: '弱正',
    description: '轻微褒义、温和正向',
    color: 'var(--pol-weak-positive)',
    soft: 'var(--pol-weak-positive-soft)',
    bucket: 'positive',
    sign: 1,
  },
  {
    key: 'neutral',
    label: '中性',
    shortLabel: '中性',
    description: '无可辨褒贬，仅作描述',
    color: 'var(--pol-neutral)',
    soft: 'var(--pol-neutral-soft)',
    bucket: 'neutral',
    sign: 0,
  },
  {
    key: 'weak_negative',
    label: '弱负面',
    shortLabel: '弱负',
    description: '轻微贬义、不适或迟疑',
    color: 'var(--pol-weak-negative)',
    soft: 'var(--pol-weak-negative-soft)',
    bucket: 'negative',
    sign: -1,
  },
  {
    key: 'strong_negative',
    label: '强负面',
    shortLabel: '强负',
    description: '强烈贬义、压迫或破坏感',
    color: 'var(--pol-strong-negative)',
    soft: 'var(--pol-strong-negative-soft)',
    bucket: 'negative',
    sign: -2,
  },
];

export const POLARITY_MAP: Record<Polarity, PolarityMeta> = Object.fromEntries(
  POLARITIES.map((p) => [p.key, p]),
) as Record<Polarity, PolarityMeta>;

export const POLARITY_BY_BUCKET: Record<PolarityBucket, Polarity[]> = {
  positive: ['strong_positive', 'weak_positive'],
  neutral: ['neutral'],
  negative: ['weak_negative', 'strong_negative'],
};

/** v4：句首锚点（人物 / 代词 / 引号 / 其他）。 */
export interface OpeningAnchorMeta {
  key: OpeningAnchor;
  label: string;
  shortLabel: string;
  description: string;
}

export const OPENING_ANCHORS: OpeningAnchorMeta[] = [
  {
    key: 'character',
    label: '人物名开头',
    shortLabel: '人物名',
    description: '段首直接出现主要对话人物的名字',
  },
  {
    key: 'pronoun',
    label: '人称代词开头',
    shortLabel: '代词',
    description: '段首以「她 / 他 / 它 / 我 / 你」等代词起句',
  },
  {
    key: 'quoted',
    label: '引号开头',
    shortLabel: '引号',
    description: '段首直接进入引语或对白',
  },
  {
    key: 'other',
    label: '其他开头',
    shortLabel: '其他',
    description: '以环境、动作、名词或其他词语起句',
  },
];

export const OPENING_ANCHOR_MAP: Record<OpeningAnchor, OpeningAnchorMeta> = Object.fromEntries(
  OPENING_ANCHORS.map((a) => [a.key, a]),
) as Record<OpeningAnchor, OpeningAnchorMeta>;

export const WORD_CLASSES: WordClass[] = [
  '动词',
  '形容词',
  '副词',
  '名词',
  '量词',
  '代词',
  '介词/方位词',
  '拟声词',
];

export const BODY_PARTS: BodyPart[] = ['头部', '面部', '眼神', '颈肩', '手臂手部', '躯干', '下肢'];
export const COMPOSITE_ACTION_LABEL = '复合动作';
export const EXPRESSION_REGIONS: ExpressionRegion[] = ['眉部', '眼部', '口唇', '面部整体'];
export const PSYCHE_DIMENSIONS: PsycheDimension[] = ['认知', '意志', '动机', '感知'];
export const APPEARANCE_KINDS: AppearanceKind[] = ['容貌', '体型', '服饰', '气质', '伤残/特征'];
export const SCENE_KINDS: SceneKind[] = ['天象气候', '时间节律', '地理空间', '光线色彩', '声响环境', '氛围基调'];
export const IMAGERY_KINDS: ImageryKind[] = ['暗黑意象', '哥特意象', '宗教意象'];

export const SPEECH_ACTS: SpeechAct[] = ['疑问', '肯定', '否定', '感叹'];

export interface EmotionTagMeta {
  tag: EmotionTag;
  hint: string;
}

export const EMOTION_TAGS: EmotionTagMeta[] = [
  { tag: '喜悦', hint: '轻快、明亮、发自内心的欢喜' },
  { tag: '爱意', hint: '温柔、眷恋、想要靠近的心意' },
  { tag: '期待', hint: '对尚未发生之事怀着盼望' },
  { tag: '平静', hint: '安稳、松弛、不惊不扰' },
  { tag: '愤怒', hint: '被冒犯或受阻时的炽烈情绪' },
  { tag: '悲伤', hint: '失落、哀恸、无力挽回' },
  { tag: '恐惧', hint: '面对危险或未知时的退缩与紧绷' },
  { tag: '厌恶', hint: '排斥、反感、不愿接近' },
  { tag: '愧疚', hint: '因自己的言行而自责不安' },
  { tag: '焦虑', hint: '悬而未决的担忧与坐立难安' },
  { tag: '惊讶', hint: '意料之外的短暂震动' },
  { tag: '怅然', hint: '淡淡的失落与若有所失' },
  { tag: '羞耻/尴尬', hint: '面子受损、无地自容或进退失据' },
  { tag: '轻蔑/鄙视', hint: '居高临下地看轻、瞧不上' },
  { tag: '感动/感激', hint: '被善意触动，心怀谢意' },
  { tag: '孤独/疏离', hint: '与人群隔开，无人可依的冷清' },
  { tag: '希望/憧憬', hint: '朝着未来亮起的一点光' },
  { tag: '自豪/骄傲', hint: '因自身或所爱而生的挺立感' },
  { tag: '嫉妒/羡慕', hint: '看见别人拥有而心生酸涩或向往' },
  { tag: '同情/怜悯', hint: '对他人苦难的柔软与不忍' },
  { tag: '敬畏/震撼', hint: '面对宏大、神圣或可怖之物的屏息' },
  { tag: '好奇/兴趣', hint: '被未知吸引，想要靠近打探' },
  { tag: '委屈', hint: '被误解、被亏待却难辩白的酸楚' },
  { tag: '矛盾/纠结', hint: '两种心思拉扯，难以取舍' },
  { tag: '麻木/空洞', hint: '情绪退潮，心口只剩一片钝然' },
];

export const EMOTION_TAG_NAMES = EMOTION_TAGS.map((t) => t.tag);

export const CATEGORY_TAG_OPTIONS: Record<EntryCategory, readonly string[]> = {
  emotion: EMOTION_TAG_NAMES,
  action: BODY_PARTS,
  expression: EXPRESSION_REGIONS,
  psyche: PSYCHE_DIMENSIONS,
  appearance: APPEARANCE_KINDS,
  scene: SCENE_KINDS,
  imagery: IMAGERY_KINDS,
};

export const CATEGORY_TAG_FIELD: Record<EntryCategory, CategoryTagField> = {
  emotion: 'emotionTag',
  action: 'bodyPart',
  expression: 'expressionRegion',
  psyche: 'psycheDimension',
  appearance: 'appearanceKind',
  scene: 'sceneKind',
  imagery: 'imageryKind',
};

export function bodyPartOf(entry: { bodyPart?: BodyPart }): BodyPart | undefined {
  return entry.bodyPart;
}

export function polarityLabelOf(entry: Pick<LexiconEntry, 'polarity'>): string {
  return entry.polarity ? POLARITY_MAP[entry.polarity].label : '不标极性';
}

export const VERDICT_LABELS: Record<Verdict, string> = {
  author_aligned: '贴近预期',
  author_close: '尚有偏差',
  author_apart: '偏离预期',
  author_unset: '未设目标',
  excellent: '优秀',
  good: '良好',
  needs_work: '待打磨',
  off_track: '未达标',
};

export const VERDICT_TONE: Record<
  Verdict,
  'gold' | 'positive' | 'warning' | 'danger' | 'success' | 'neutral'
> = {
  author_aligned: 'success',
  author_close: 'warning',
  author_apart: 'danger',
  author_unset: 'neutral',
  excellent: 'gold',
  good: 'positive',
  needs_work: 'warning',
  off_track: 'danger',
};

export const AUTHOR_VERDICTS: AuthorVerdict[] = [
  'author_aligned',
  'author_close',
  'author_apart',
  'author_unset',
];

export function isAuthorVerdict(value: unknown): value is AuthorVerdict {
  return typeof value === 'string' && (AUTHOR_VERDICTS as string[]).includes(value);
}

export const SEVERITY_META: Record<'error' | 'warning' | 'info', { label: string; tone: 'danger' | 'warning' | 'info' }> = {
  error: { label: '必须处理', tone: 'danger' },
  warning: { label: '建议打磨', tone: 'warning' },
  info: { label: '提示', tone: 'info' },
};

export const VIEW_META: Record<'workbench' | 'report' | 'lexicon' | 'history', { label: string; eyebrow: string; subtitle: string }> = {
  workbench: {
    label: '审校工作台',
    eyebrow: 'WORKBENCH · 起笔',
    subtitle: '先定下这一章的配比、角色与场景倾向、行文规矩和句式边界，再让七维词库逐项照见实际落点。',
  },
  report: {
    label: '审校报告',
    eyebrow: 'REVIEW · 校阅',
    subtitle: '把七维词库的实测结果，放回你亲手定下的比例、倾向与行文规矩里逐项核对。',
  },
  lexicon: {
    label: '词库与标签',
    eyebrow: 'LEXICON · 藏书',
    subtitle: '维护七库叙事词书——情感、动作、神态、心理、外貌、场景与意象。',
  },
  history: {
    label: '历史记录',
    eyebrow: 'ARCHIVE · 存档',
    subtitle: '每一次审校都在这里留存，可随时回看、对比与导出。',
  },
};
