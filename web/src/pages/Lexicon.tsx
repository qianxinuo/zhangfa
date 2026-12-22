import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
} from 'react';
import {
  ArrowUpDown,
  Brain,
  ChevronRight,
  ChevronsDown,
  ChevronsUp,
  CloudSun,
  Ellipsis,
  Feather,
  FolderOpen,
  Hand,
  Heart,
  Layers,
  LibraryBig,
  LoaderCircle,
  MessageSquare,
  MousePointerClick,
  Pencil,
  Plus,
  Quote,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Smile,
  Sparkles,
  Tags,
  Trash2,
  Type,
  UserRound,
  WandSparkles,
  X,
} from 'lucide-react';
import { useApp } from '../lib/app-context';
import {
  CATEGORIES,
  CATEGORY_MAP,
  CATEGORY_TAG_FIELD,
  CATEGORY_TAG_OPTIONS,
  EMOTION_TAGS,
  POLARITIES,
  POLARITY_MAP,
  SPEECH_ACTS,
  WORD_CLASSES,
  type CategoryTagField,
} from '../lib/constants';
import type { EntryCategory, LexiconEntry, Polarity, SpeechAct, WordClass } from '../lib/types';
import { Badge, Button, ConfirmDialog, ContextMenu, EmptyState, FormField, IconButton, Modal, type ContextMenuItem } from '../components/ui';
import { cn, uid } from '../lib/utils';
import {
  FACET_FILTER_KEYS,
  FacetFilterPanel,
  facetSelectionKey,
  matchesFacets,
  type FacetFilterState,
} from './LexiconFacets';
import './lexicon.css';

/* ------------------------------------------------------------------ */
/* Types & static metadata                                             */
/* ------------------------------------------------------------------ */

type SortKey = 'default' | 'word' | 'wordLength' | 'polarity' | 'tag';
type GroupBy = 'polarity' | 'tag' | 'none';
type PolarityFilter = 'all' | Polarity | 'none';
type BranchKey = EntryCategory | 'pos';
type QuickKind = 'tag' | 'pos' | 'polarity' | 'speech' | 'context';

type Selection =
  | { type: 'all' }
  | { type: 'category'; category: EntryCategory }
  | { type: 'tag'; category: EntryCategory; tag: string }
  | { type: 'composite' }
  | { type: 'pos'; wordClass: WordClass };

interface SelectionInfo {
  title: string;
  eyebrow: string;
  description: string;
  color: string;
  soft: string;
  seal: string;
}

interface EntryGroup {
  key: string;
  label: string;
  sub: string;
  dot: string;
  items: LexiconEntry[];
}

interface FormState {
  word: string;
  category: EntryCategory;
  wordClass: WordClass;
  polarity: Polarity | '';
  tag: string;
  note: string;
  contextSensitive: boolean;
  contextPositive: string;
  contextNegative: string;
  compositeAction: boolean;
  speechAct: SpeechAct | '';
}

interface FormErrors {
  word?: string;
  tag?: string;
  polarity?: string;
  contextPositive?: string;
  contextNegative?: string;
  note?: string;
}

type FormTarget = { mode: 'add' } | { mode: 'edit'; id: string };

interface QuickState {
  kind: QuickKind;
  id: string;
  value: string;
  positive: string;
  negative: string;
}

interface QuickErrors {
  value?: string;
  positive?: string;
  negative?: string;
}

interface MenuState {
  kind: 'entry' | 'blank';
  entryId?: string;
  x: number;
  y: number;
}

interface PickOption {
  value: string;
  label: string;
  hint?: string;
  color?: string;
}

const MAX_WORD = 60;
const MAX_NOTE = 300;
const MAX_EXAMPLE = 160;
const MAX_ENTRIES = 5000;

/**
 * 词库全量有 2378 条：如果一次性把所有卡片挂进 DOM，筛选 / 搜索 / 排序都要为
 * 六万多个不可见节点付出代价。这里按「分组首批预算」截断渲染：每个分组默认只
 * 显示预算均分到的最小一批（2–12 条），总量不超过约 48 张卡；其余词条仍然留在
 * groups 里，可以通过「显示更多 / 显示本组全部」、搜索、筛选或折叠分组立即到达。
 * 该截断只影响首屏 DOM，不改变任何筛选、排序、分组与词条数据本身。
 */
const GROUP_INITIAL_BUDGET = 48;
const GROUP_INITIAL_MIN = 2;
const GROUP_INITIAL_MAX = 12;
const GROUP_REVEAL_STEP = 8;
const FLAT_INITIAL_LIMIT = 48;
const FLAT_REVEAL_STEP = 48;
/** 删除后「撤销」保持可点的时长：用户要先读完确认弹层、再回到提示条，8 秒偏紧。 */
const UNDO_WINDOW_MS = 15000;

const groupInitialLimit = (groupCount: number): number =>
  Math.min(GROUP_INITIAL_MAX, Math.max(GROUP_INITIAL_MIN, Math.floor(GROUP_INITIAL_BUDGET / Math.max(1, groupCount))));

const WORD_COLLATOR = new Intl.Collator('zh-Hans-CN-u-co-pinyin', { sensitivity: 'base', numeric: true });

const TAG_FIELDS: CategoryTagField[] = Array.from(
  new Set(Object.values(CATEGORY_TAG_FIELD)),
) as CategoryTagField[];

const CATEGORY_SEAL: Record<EntryCategory, string> = {
  emotion: '情',
  action: '动',
  expression: '态',
  psyche: '心',
  appearance: '貌',
  scene: '景',
  imagery: '象',
};

const CATEGORY_BADGE: Record<EntryCategory, string> = {
  emotion: '情感',
  action: '动作',
  expression: '神态',
  psyche: '心理',
  appearance: '外貌',
  scene: '场景',
  imagery: '意象',
};

const CATEGORY_ICONS: Record<EntryCategory, ReactNode> = {
  emotion: <Heart size={16} aria-hidden="true" />,
  action: <Hand size={16} aria-hidden="true" />,
  expression: <Smile size={16} aria-hidden="true" />,
  psyche: <Brain size={16} aria-hidden="true" />,
  appearance: <UserRound size={16} aria-hidden="true" />,
  scene: <CloudSun size={16} aria-hidden="true" />,
  imagery: <Sparkles size={16} aria-hidden="true" />,
};

const EMOTION_HINT_MAP: Record<string, string> = Object.fromEntries(
  EMOTION_TAGS.map((item) => [item.tag, item.hint]),
);

const TAG_HINTS: Record<EntryCategory, Record<string, string>> = {
  emotion: EMOTION_HINT_MAP,
  action: {
    头部: '点头、抬头、低头、摇头等头部动作',
    面部: '面颊、嘴角与下巴的细微动作',
    眼神: '目光的落点、停留与流转',
    颈肩: '脖颈与双肩的姿态变化',
    手臂手部: '手臂、手掌与手指的伸展收拢',
    躯干: '胸、腰、背、腹的俯仰与扭转',
    下肢: '腿脚、步伐与重心的移动',
  },
  expression: {
    眉部: '眉头的挑起、蹙拢与低垂',
    眼部: '眼睛的开合、目光与眼周肌肉',
    口唇: '嘴角、双唇与牙齿的形态',
    面部整体: '覆盖整张脸的神色与气色',
  },
  psyche: {
    认知: '思考、判断、记忆与理解',
    意志: '决心、克制、坚持与动摇',
    动机: '欲望、意图与权衡',
    感知: '对内外刺激的觉察与感受',
  },
  appearance: {
    容貌: '五官、肤质与面容特征',
    体型: '身高、体态与身形轮廓',
    服饰: '衣料、配饰与装扮',
    气质: '由内而外散发的气场',
    '伤残/特征': '疤痕、残疾与辨识度高的印记',
  },
  scene: {
    天象气候: '阴晴雨雪、风云雷电',
    时间节律: '晨昏昼夜、四季与时令',
    地理空间: '地形、建筑与空间格局',
    光线色彩: '明暗、色调与光影',
    声响环境: '环境音、人声与寂静',
    氛围基调: '压迫、安宁、荒凉等整体气氛',
  },
  imagery: {
    暗黑意象: '死亡、腐朽、深渊等暗色象征',
    哥特意象: '古堡、乌鸦、枯枝等哥特符号',
    宗教意象: '神祇、十字、祭坛等宗教象征',
  },
};

const POS_HINTS: Record<WordClass, string> = {
  动词: '表示动作、变化或心理活动',
  形容词: '描写性质、状态与样貌',
  副词: '修饰动作、程度或语气',
  名词: '人、物、时、地的名称',
  量词: '挂靠在数词后的计量单位',
  代词: '代替人、事、物的指称',
  '介词/方位词': '引出对象，或表示位置与方向',
  拟声词: '模拟自然与动作的声响',
};

const DEFAULT_POS_BY_CATEGORY: Record<EntryCategory, WordClass> = {
  emotion: '形容词',
  action: '动词',
  expression: '动词',
  psyche: '动词',
  appearance: '形容词',
  scene: '名词',
  imagery: '名词',
};

const DEFAULT_CATEGORY_BY_POS: Record<WordClass, EntryCategory> = {
  动词: 'action',
  形容词: 'appearance',
  副词: 'action',
  名词: 'scene',
  量词: 'scene',
  代词: 'appearance',
  '介词/方位词': 'scene',
  拟声词: 'scene',
};

const SORT_OPTIONS: { key: SortKey; label: string }[] = [
  { key: 'default', label: '默认排序' },
  { key: 'word', label: '按词语排序' },
  { key: 'wordLength', label: '按词长排序' },
  { key: 'polarity', label: '按极性排序' },
  { key: 'tag', label: '按标签排序' },
];

const GROUP_OPTIONS: { key: GroupBy; label: string }[] = [
  { key: 'polarity', label: '按 5 级极性分组' },
  { key: 'tag', label: '按标签分组' },
  { key: 'none', label: '不分组' },
];

const QUICK_TITLES: Record<QuickKind, string> = {
  tag: '修改标签',
  pos: '修改词性',
  polarity: '修改极性',
  speech: '设置言语行为',
  context: '语境敏感 · 双例句',
};

const QUICK_ICONS: Record<QuickKind, ReactNode> = {
  tag: <Tags size={18} aria-hidden="true" />,
  pos: <Type size={18} aria-hidden="true" />,
  polarity: <SlidersHorizontal size={18} aria-hidden="true" />,
  speech: <MessageSquare size={18} aria-hidden="true" />,
  context: <Quote size={18} aria-hidden="true" />,
};

const POLARITY_OPTIONS: PickOption[] = POLARITIES.map((item) => ({
  value: item.key,
  label: item.label,
  hint: item.description,
  color: item.color,
}));

const SPEECH_OPTIONS: PickOption[] = [
  { value: '', label: '无', hint: '不标记言语行为' },
  ...SPEECH_ACTS.map((act) => ({ value: act, label: act, hint: `以${act}的语气说出` })),
];

/* ------------------------------------------------------------------ */
/* Small helpers                                                       */
/* ------------------------------------------------------------------ */

function charCount(text: string): number {
  return Array.from(text).length;
}

function entryTag(entry: LexiconEntry): string {
  const field = CATEGORY_TAG_FIELD[entry.category];
  const value = entry[field];
  return typeof value === 'string' ? value : '';
}

function withoutTag(entry: LexiconEntry): LexiconEntry {
  const next: LexiconEntry = { ...entry };
  for (const field of TAG_FIELDS) {
    const mutable = next as Partial<Record<CategoryTagField, string>>;
    delete mutable[field];
  }
  return next;
}

function withTag(entry: LexiconEntry, tag: string): LexiconEntry {
  const next = { ...withoutTag(entry), [CATEGORY_TAG_FIELD[entry.category]]: tag } as LexiconEntry;
  return next;
}

function tagHint(category: EntryCategory, tag: string): string {
  return TAG_HINTS[category]?.[tag] ?? '';
}

function tagColor(category: EntryCategory): string {
  return CATEGORY_MAP[category].color;
}

function tagSoft(category: EntryCategory): string {
  return CATEGORY_MAP[category].soft;
}

function hasUnsetFlags(entry: LexiconEntry): boolean {
  if (!entry.contextSensitive) return true;
  if (entry.category === 'action' && !entry.compositeAction) return true;
  if ((entry.category === 'action' || entry.category === 'expression') && !entry.speechAct) return true;
  return false;
}

function matchesQuery(entry: LexiconEntry, rawQuery: string): boolean {
  const tokens = rawQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return true;
  const tag = entryTag(entry);
  const meta = CATEGORY_MAP[entry.category];
  const pol = entry.polarity ? POLARITY_MAP[entry.polarity] : null;
  const haystack = [
    entry.word,
    entry.note ?? '',
    tag,
    tagHint(entry.category, tag),
    entry.contextPositive ?? '',
    entry.contextNegative ?? '',
    entry.wordClass,
    meta.label,
    meta.english,
    pol?.label ?? '不标极性',
    pol?.shortLabel ?? '类目定性',
    pol?.description ?? '',
    entry.speechAct ?? '',
    entry.compositeAction ? '复合动作' : '',
    entry.contextSensitive ? '语境敏感' : '',
  ]
    .join('\n')
    .toLowerCase();
  return tokens.every((token) => haystack.includes(token));
}

function matchesSelection(entry: LexiconEntry, selection: Selection): boolean {
  if (selection.type === 'all') return true;
  if (selection.type === 'category') return entry.category === selection.category;
  if (selection.type === 'tag') return entry.category === selection.category && entryTag(entry) === selection.tag;
  if (selection.type === 'composite') return entry.category === 'action' && entry.compositeAction === true;
  return entry.wordClass === selection.wordClass;
}

function matchesPolarity(entry: LexiconEntry, filter: PolarityFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'none') return entry.polarity === null;
  return entry.polarity === filter;
}

function polaritySortRank(entry: LexiconEntry): number {
  return entry.polarity ? POLARITY_MAP[entry.polarity].sign : -99;
}

function tagSortRank(entry: LexiconEntry): number {
  const categoryIndex = CATEGORIES.findIndex((item) => item.key === entry.category);
  const options = CATEGORY_TAG_OPTIONS[entry.category];
  const tagIndex = options.indexOf(entryTag(entry));
  return categoryIndex * 100 + (tagIndex < 0 ? 99 : tagIndex);
}

function sortEntries(entries: LexiconEntry[], sort: SortKey): LexiconEntry[] {
  const indexed = entries.map((entry, index) => ({ entry, index }));
  indexed.sort((a, b) => {
    const x = a.entry;
    const y = b.entry;
    let diff = 0;
    switch (sort) {
      case 'word':
        diff = WORD_COLLATOR.compare(x.word, y.word);
        break;
      case 'wordLength':
        diff = charCount(x.word) - charCount(y.word) || WORD_COLLATOR.compare(x.word, y.word);
        break;
      case 'polarity':
        diff = polaritySortRank(y) - polaritySortRank(x) || WORD_COLLATOR.compare(x.word, y.word);
        break;
      case 'tag':
        diff = tagSortRank(x) - tagSortRank(y) || WORD_COLLATOR.compare(x.word, y.word);
        break;
      default:
        diff = 0;
    }
    return diff || a.index - b.index;
  });
  return indexed.map((item) => item.entry);
}

function groupKeyFor(entry: LexiconEntry, groupBy: GroupBy): string | null {
  if (groupBy === 'none') return null;
  if (groupBy === 'polarity') return entry.polarity ? `p:${entry.polarity}` : 'p:none';
  const tag = entryTag(entry);
  return tag ? `t:${entry.category}:${tag}` : `t:${entry.category}:__none`;
}

function buildGroups(entries: LexiconEntry[], groupBy: GroupBy): EntryGroup[] | null {
  if (groupBy === 'none') return null;
  const buckets = new Map<string, EntryGroup>();
  const order: string[] = [];
  const ensure = (key: string, init: () => Omit<EntryGroup, 'key' | 'items'>) => {
    if (!buckets.has(key)) {
      buckets.set(key, { key, ...init(), items: [] });
      order.push(key);
    }
    return buckets.get(key) as EntryGroup;
  };
  if (groupBy === 'polarity') {
    for (const pol of POLARITIES) {
      const key = `p:${pol.key}`;
      ensure(key, () => ({ label: pol.label, sub: pol.description, dot: pol.color }));
    }
    ensure('p:none', () => ({ label: '不标极性', sub: '类目定性 · 情感 / 心理 / 意象', dot: 'var(--muted)' }));
    for (const entry of entries) {
      const key = entry.polarity && POLARITY_MAP[entry.polarity] ? `p:${entry.polarity}` : 'p:none';
      ensure(key, () => ({ label: '不标极性', sub: '类目定性', dot: 'var(--muted)' })).items.push(entry);
    }
    return order.map((key) => buckets.get(key) as EntryGroup).filter((group) => group.items.length > 0);
  }
  for (const meta of CATEGORIES) {
    for (const tag of CATEGORY_TAG_OPTIONS[meta.key]) {
      const key = `t:${meta.key}:${tag}`;
      ensure(key, () => ({ label: tag, sub: meta.label, dot: meta.color }));
    }
    ensure(`t:${meta.key}:__none`, () => ({ label: '未标注', sub: meta.label, dot: 'var(--muted)' }));
  }
  for (const entry of entries) {
    const tag = entryTag(entry);
    const key = tag ? `t:${entry.category}:${tag}` : `t:${entry.category}:__none`;
    ensure(key, () => ({
      label: tag || '未标注',
      sub: CATEGORY_MAP[entry.category].label,
      dot: tag ? tagColor(entry.category) : 'var(--muted)',
    })).items.push(entry);
  }
  return order.map((key) => buckets.get(key) as EntryGroup).filter((group) => group.items.length > 0);
}

function selectionKeyOf(selection: Selection): string {
  if (selection.type === 'all') return 'all';
  if (selection.type === 'category') return `category:${selection.category}`;
  if (selection.type === 'tag') return `tag:${selection.category}:${selection.tag}`;
  if (selection.type === 'composite') return 'composite';
  return `pos:${selection.wordClass}`;
}

function branchOf(selection: Selection): BranchKey | null {
  if (selection.type === 'all') return null;
  if (selection.type === 'pos') return 'pos';
  if (selection.type === 'composite') return 'action';
  return selection.category;
}

function allSectionsOpen(): Record<BranchKey, boolean> {
  const map = {} as Record<BranchKey, boolean>;
  for (const meta of CATEGORIES) map[meta.key] = true;
  map.pos = true;
  return map;
}

function sectionsWithOnly(key: BranchKey | null): Record<BranchKey, boolean> {
  const map = {} as Record<BranchKey, boolean>;
  for (const meta of CATEGORIES) map[meta.key] = meta.key === key;
  map.pos = key === 'pos';
  return map;
}

function selectionInfo(selection: Selection): SelectionInfo {
  if (selection.type === 'all') {
    return {
      title: '全部词条',
      eyebrow: 'ALL ENTRIES · 七库合览',
      description: '七座词库合在一处翻阅：情感、动作、神态、心理、外貌、场景与意象。点开左侧类目可以逐层翻阅，也可以直接搜索、筛选与排序。',
      color: 'var(--sage)',
      soft: 'var(--sage-soft)',
      seal: '藏',
    };
  }
  if (selection.type === 'composite') {
    const meta = CATEGORY_MAP.action;
    return {
      title: '复合动作',
      eyebrow: 'ACTION · COMPOSITE ACTION',
      description: '由多个身体部位协同完成的连贯动作，不专属于单一部位；可在动作库中单独筛出，也可在编辑时勾选。',
      color: meta.color,
      soft: meta.soft,
      seal: '动',
    };
  }
  if (selection.type === 'pos') {
    return {
      title: selection.wordClass,
      eyebrow: 'WORD CLASS · 词性',
      description: POS_HINTS[selection.wordClass],
      color: 'var(--gold-dark)',
      soft: 'var(--gold-soft)',
      seal: '类',
    };
  }
  const meta = CATEGORY_MAP[selection.category];
  if (selection.type === 'category') {
    return {
      title: meta.label,
      eyebrow: `${meta.english} COLLECTION`,
      description: meta.description,
      color: meta.color,
      soft: meta.soft,
      seal: CATEGORY_SEAL[selection.category],
    };
  }
  const hint = tagHint(selection.category, selection.tag);
  return {
    title: selection.tag,
    eyebrow: `${meta.english} · ${meta.tagLabel}`,
    description: hint ? `${hint}。` : `「${selection.tag}」类词条。`,
    color: tagColor(selection.category),
    soft: tagSoft(selection.category),
    seal: Array.from(selection.tag)[0] ?? '签',
  };
}

function makeAddForm(selection: Selection): FormState {
  let category: EntryCategory = 'emotion';
  let tag = '';
  let compositeAction = false;
  let wordClass: WordClass | undefined;
  if (selection.type === 'category') {
    category = selection.category;
  } else if (selection.type === 'tag') {
    category = selection.category;
    tag = selection.tag;
  } else if (selection.type === 'pos') {
    wordClass = selection.wordClass;
    category = DEFAULT_CATEGORY_BY_POS[wordClass];
  } else if (selection.type === 'composite') {
    category = 'action';
    compositeAction = true;
  }
  if (!tag) tag = CATEGORY_TAG_OPTIONS[category][0] ?? '';
  const meta = CATEGORY_MAP[category];
  return {
    word: '',
    category,
    wordClass: wordClass ?? DEFAULT_POS_BY_CATEGORY[category],
    polarity: meta.polarityBearing ? 'neutral' : '',
    tag,
    note: '',
    contextSensitive: false,
    contextPositive: '',
    contextNegative: '',
    compositeAction: category === 'action' ? compositeAction : false,
    speechAct: '',
  };
}

function formFromEntry(entry: LexiconEntry): FormState {
  const rawTag = entryTag(entry);
  const options = CATEGORY_TAG_OPTIONS[entry.category];
  const meta = CATEGORY_MAP[entry.category];
  return {
    word: entry.word,
    category: entry.category,
    wordClass: entry.wordClass,
    polarity: entry.polarity ?? (meta.polarityBearing ? 'neutral' : ''),
    tag: options.includes(rawTag) ? rawTag : options[0] ?? '',
    note: entry.note ?? '',
    contextSensitive: entry.contextSensitive === true,
    contextPositive: entry.contextPositive ?? '',
    contextNegative: entry.contextNegative ?? '',
    compositeAction: entry.compositeAction === true,
    speechAct: entry.speechAct ?? '',
  };
}

/* ------------------------------------------------------------------ */
/* Card                                                                */
/* ------------------------------------------------------------------ */

interface LexiconCardProps {
  entry: LexiconEntry;
  flash: boolean;
  onDelete: (entry: LexiconEntry) => void;
  onMore: (event: ReactMouseEvent<HTMLButtonElement>, entry: LexiconEntry) => void;
  onContextMenu: (event: ReactMouseEvent<HTMLElement>, entry: LexiconEntry) => void;
  onQuick: (kind: QuickKind, entry: LexiconEntry) => void;
  onToggleComposite: (entry: LexiconEntry) => void;
  onAddFlag: (event: ReactMouseEvent<HTMLButtonElement>, entry: LexiconEntry) => void;
}

function LexiconCard({
  entry,
  flash,
  onDelete,
  onMore,
  onContextMenu,
  onQuick,
  onToggleComposite,
  onAddFlag,
}: LexiconCardProps) {
  const meta = CATEGORY_MAP[entry.category];
  const tag = entryTag(entry);
  const pol = entry.polarity ? POLARITY_MAP[entry.polarity] : null;
  const hint = tagHint(entry.category, tag);
  return (
    <article
      id={`lex-card-${entry.id}`}
      className={cn('lex-card', flash && 'is-flash')}
      aria-label={entry.word}
      data-cat={entry.category}
      onContextMenu={(event) => onContextMenu(event, entry)}
    >
      <div className="lex-card__top">
        <button
          type="button"
          className="lex-card__tag"
          title={`点击修改「${entry.word}」的标签${hint ? `｜${hint}` : ''}`}
          aria-label={`修改「${entry.word}」的标签，当前${tag || '未标注'}`}
          onClick={() => onQuick('tag', entry)}
        >
          <span className="lex-card__tagdot" style={{ background: meta.color }} aria-hidden="true" />
          <span className="lex-card__tagtext">{tag || '未标注'}</span>
        </button>
        <div className="lex-card__actions">
          <button
            type="button"
            className="lex-card__act lex-card__act--more"
            aria-label={`「${entry.word}」更多操作`}
            aria-haspopup="menu"
            title="更多操作"
            onClick={(event) => onMore(event, entry)}
          >
            <Ellipsis size={16} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="lex-card__act lex-card__act--del"
            aria-label={`删除词条「${entry.word}」`}
            title="删除词条"
            onClick={() => onDelete(entry)}
          >
            <X size={15} aria-hidden="true" />
          </button>
        </div>
      </div>

      <h4 className="lex-card__word">{entry.word}</h4>

      <div className="lex-card__flags">
        {pol ? (
          <button
            type="button"
            className="lex-card__pol"
            style={{ '--pol-color': pol.color, '--pol-soft': pol.soft } as CSSProperties}
            title={`${pol.label} · ${pol.description}（点击修改极性）`}
            aria-label={`修改「${entry.word}」的极性，当前${pol.label}`}
            onClick={() => onQuick('polarity', entry)}
          >
            <span className="lex-card__poldot" aria-hidden="true" />
            {pol.label}
          </button>
        ) : (
          <span
            className="lex-card__pol lex-card__pol--none"
            title="本库不标极性，由类目定性；不参与五级极性统计"
          >
            不标极性 · 类目定性
          </span>
        )}

        {entry.contextSensitive && (
          <button
            type="button"
            className="lex-card__flag lex-card__flag--ctx"
            title={`语境敏感｜偏正：${entry.contextPositive ?? ''}｜偏负：${entry.contextNegative ?? ''}（点击编辑例句）`}
            onClick={() => onQuick('context', entry)}
          >
            <Quote size={11} aria-hidden="true" />
            语境敏感
          </button>
        )}

        {entry.compositeAction === true && (
          <button
            type="button"
            className="lex-card__flag lex-card__flag--composite"
            title="复合动作：由多个身体部位协同完成（点击取消）"
            onClick={() => onToggleComposite(entry)}
          >
            <WandSparkles size={11} aria-hidden="true" />
            复合动作
          </button>
        )}

        {entry.speechAct && (
          <button
            type="button"
            className="lex-card__flag lex-card__flag--speech"
            title={`言语行为：${entry.speechAct}（点击修改）`}
            onClick={() => onQuick('speech', entry)}
          >
            <MessageSquare size={11} aria-hidden="true" />
            言语行为 · {entry.speechAct}
          </button>
        )}

        {hasUnsetFlags(entry) && (
          <button
            type="button"
            className="lex-card__flagadd"
            aria-label={`为「${entry.word}」添加标记`}
            title="添加标记：语境敏感 / 复合动作 / 言语行为"
            onClick={(event) => onAddFlag(event, entry)}
          >
            <Plus size={11} aria-hidden="true" />
            标记
          </button>
        )}
      </div>

      <div className="lex-card__meta">
        <span className="lex-card__pos">{entry.wordClass}</span>
        <span className="lex-card__sep" aria-hidden="true">
          ·
        </span>
        <span
          className="lex-card__cat"
          style={{ '--cat-color': meta.color, '--cat-soft': meta.soft } as CSSProperties}
        >
          {CATEGORY_BADGE[entry.category]}
        </span>
        {!entry.builtin && (
          <Badge tone="gold" size="sm" className="lex-card__custom">
            自拟
          </Badge>
        )}
      </div>

      {entry.contextSensitive && (
        <div className="lex-card__ctx">
          <p className="lex-card__ctxline">
            <span className="lex-card__ctxmark lex-card__ctxmark--pos">偏正</span>
            <span className="lex-card__ctxtext" title={entry.contextPositive ?? ''}>
              {entry.contextPositive}
            </span>
          </p>
          <p className="lex-card__ctxline">
            <span className="lex-card__ctxmark lex-card__ctxmark--neg">偏负</span>
            <span className="lex-card__ctxtext" title={entry.contextNegative ?? ''}>
              {entry.contextNegative}
            </span>
          </p>
        </div>
      )}

      {entry.note && !entry.builtin && (
        <p className="lex-card__note" title={entry.note}>
          {entry.note}
        </p>
      )}
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* Page                                                                */
/* ------------------------------------------------------------------ */

export default function Lexicon() {
  const { lexicon, facetCatalog, commitLexicon, resetLexicon, toast } = useApp();

  /* navigation & view */
  const [selection, setSelection] = useState<Selection>({ type: 'all' });
  const [query, setQuery] = useState('');
  const [polarityFilter, setPolarityFilter] = useState<PolarityFilter>('all');
  const [facetSelection, setFacetSelection] = useState<FacetFilterState>({});
  const [sort, setSort] = useState<SortKey>('default');
  const [groupBy, setGroupBy] = useState<GroupBy>('polarity');
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(() => new Set());
  const [isNarrow, setIsNarrow] = useState<boolean>(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia('(max-width: 1080px)').matches;
  });
  const [openSections, setOpenSections] = useState<Record<BranchKey, boolean>>(() => {
    if (typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(max-width: 1080px)').matches) {
      return sectionsWithOnly(null);
    }
    return allSectionsOpen();
  });
  const selectionRef = useRef(selection);
  selectionRef.current = selection;
  const searchInputRef = useRef<HTMLInputElement>(null);

  /* write queue: optimistic overlay + serialized commits */
  const [pendingLexicon, setPendingLexicon] = useState<LexiconEntry[] | null>(null);
  const [writing, setWriting] = useState(false);
  const viewLexicon = pendingLexicon ?? lexicon;
  const contextLexiconRef = useRef(lexicon);
  contextLexiconRef.current = lexicon;
  const desiredRef = useRef(lexicon);
  const pendingWritesRef = useRef(0);
  const queueTailRef = useRef<Promise<void>>(Promise.resolve());
  const failedRef = useRef(false);

  /* feedback */
  const [flashId, setFlashId] = useState<string | null>(null);
  const flashTimerRef = useRef<number | null>(null);
  const scrollTimerRef = useRef<number | null>(null);

  /* overlays */
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [formTarget, setFormTarget] = useState<FormTarget | null>(null);
  const [form, setForm] = useState<FormState>(() => makeAddForm({ type: 'all' }));
  const [formErrors, setFormErrors] = useState<FormErrors>({});
  const [formError, setFormError] = useState('');
  const [savingForm, setSavingForm] = useState(false);
  const [quick, setQuick] = useState<QuickState | null>(null);
  const [quickErrors, setQuickErrors] = useState<QuickErrors>({});
  const [quickError, setQuickError] = useState('');
  const [savingQuick, setSavingQuick] = useState(false);
  const [restoreOpen, setRestoreOpen] = useState(false);
  const [restoring, setRestoring] = useState(false);
  /* 删除确认：点击垃圾桶 / 右键删除只打开确认，确认后才真正写入 */
  const [deleteTarget, setDeleteTarget] = useState<LexiconEntry | null>(null);
  const [deleting, setDeleting] = useState(false);
  /* 分批渲染：分组键 -> 当前已展开到的条数；平铺模式单独记 */
  const [groupLimits, setGroupLimits] = useState<Record<string, number>>({});
  const [flatLimit, setFlatLimit] = useState(FLAT_INITIAL_LIMIT);

  useEffect(() => {
    if (pendingWritesRef.current === 0) desiredRef.current = lexicon;
  }, [lexicon]);

  useEffect(() => {
    const mql = window.matchMedia('(max-width: 1080px)');
    const apply = () => {
      const narrow = mql.matches;
      setIsNarrow(narrow);
      setOpenSections(narrow ? sectionsWithOnly(branchOf(selectionRef.current)) : allSectionsOpen());
    };
    apply();
    if (mql.addEventListener) mql.addEventListener('change', apply);
    else mql.addListener(apply);
    return () => {
      if (mql.removeEventListener) mql.removeEventListener('change', apply);
      else mql.removeListener(apply);
    };
  }, []);

  useEffect(
    () => () => {
      if (flashTimerRef.current) window.clearTimeout(flashTimerRef.current);
      if (scrollTimerRef.current) window.clearTimeout(scrollTimerRef.current);
    },
    [],
  );

  const flashCard = useCallback((id: string, scroll = false) => {
    setFlashId(id);
    if (flashTimerRef.current) window.clearTimeout(flashTimerRef.current);
    flashTimerRef.current = window.setTimeout(() => setFlashId(null), 2200);
    if (scroll) {
      if (scrollTimerRef.current) window.clearTimeout(scrollTimerRef.current);
      scrollTimerRef.current = window.setTimeout(() => {
        document.getElementById(`lex-card-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 160);
    }
  }, []);

  const writeLexicon = useCallback(
    (next: LexiconEntry[], successMessage?: string): Promise<boolean> => {
      desiredRef.current = next;
      pendingWritesRef.current += 1;
      setPendingLexicon(next);
      setWriting(true);
      const task = queueTailRef.current.then(async () => {
        if (failedRef.current) return false;
        try {
          const ok = await commitLexicon(next, successMessage);
          if (!ok) failedRef.current = true;
          return ok;
        } catch {
          failedRef.current = true;
          return false;
        }
      });
      const settled = task.then((ok) => {
        pendingWritesRef.current = Math.max(0, pendingWritesRef.current - 1);
        if (pendingWritesRef.current === 0) {
          setWriting(false);
          setPendingLexicon(null);
          if (failedRef.current) {
            desiredRef.current = contextLexiconRef.current;
            failedRef.current = false;
          }
        }
        return ok;
      });
      queueTailRef.current = settled.then(() => undefined);
      return settled;
    },
    [commitLexicon],
  );

  /* ---------------------------------------------------------------- */
  /* Derived view data                                                */
  /* ---------------------------------------------------------------- */

  const scoped = useMemo(() => viewLexicon.filter((entry) => matchesSelection(entry, selection)), [viewLexicon, selection]);
  const facetFilterSignature = facetSelectionKey(facetSelection);
  const hasFacetFilter = FACET_FILTER_KEYS.some((key) => (facetSelection[key]?.length ?? 0) > 0);
  const queryMatched = useMemo(
    () => scoped.filter((entry) => matchesFacets(entry, facetSelection, facetCatalog)).filter((entry) => matchesQuery(entry, query)),
    [scoped, facetSelection, facetCatalog, query],
  );
  const ordered = useMemo(
    () => sortEntries(queryMatched.filter((entry) => matchesPolarity(entry, polarityFilter)), sort),
    [queryMatched, polarityFilter, sort],
  );

  const polarityGroupingAvailable = useMemo(() => {
    if (selection.type === 'category' || selection.type === 'tag') {
      return CATEGORY_MAP[selection.category].polarityBearing;
    }
    return true;
  }, [selection]);
  const effectiveGroupBy: GroupBy = !polarityGroupingAvailable && groupBy === 'polarity' ? 'tag' : groupBy;

  const groups = useMemo(() => buildGroups(ordered, effectiveGroupBy), [ordered, effectiveGroupBy]);
  const info = useMemo(() => selectionInfo(selection), [selection]);

  /* 首屏实际渲染的卡片数（已折叠的分组不计），用于结果栏的「已显示 X / Y 条」 */
  const groupInitial = groupInitialLimit(groups?.length ?? 0);
  let visibleCount = 0;
  if (groups) {
    for (const group of groups) {
      if (collapsedGroups.has(group.key)) continue;
      visibleCount += Math.min(group.items.length, groupLimits[group.key] ?? groupInitial);
    }
  } else {
    visibleCount = Math.min(ordered.length, flatLimit);
  }

  const totalCount = viewLexicon.length;
  const customCount = useMemo(() => viewLexicon.filter((entry) => !entry.builtin).length, [viewLexicon]);
  const builtinCount = totalCount - customCount;

  const polarityCounts = useMemo(() => {
    const counts: Record<Polarity, number> = {
      strong_positive: 0,
      weak_positive: 0,
      neutral: 0,
      weak_negative: 0,
      strong_negative: 0,
    };
    for (const entry of viewLexicon) {
      if (entry.polarity && entry.polarity in counts) counts[entry.polarity] += 1;
    }
    return counts;
  }, [viewLexicon]);
  const bearingCount = POLARITIES.reduce((sum, item) => sum + polarityCounts[item.key], 0);
  const nonBearingCount = Math.max(0, totalCount - bearingCount);

  const categoryCounts = useMemo(() => {
    const counts = {} as Record<EntryCategory, number>;
    for (const meta of CATEGORIES) counts[meta.key] = 0;
    for (const entry of viewLexicon) counts[entry.category] = (counts[entry.category] ?? 0) + 1;
    return counts;
  }, [viewLexicon]);

  const tagCounts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const entry of viewLexicon) {
      const tag = entryTag(entry);
      if (!tag) continue;
      const key = `${entry.category}:${tag}`;
      map[key] = (map[key] ?? 0) + 1;
    }
    return map;
  }, [viewLexicon]);

  const posCounts = useMemo(() => {
    const counts = {} as Record<WordClass, number>;
    for (const wordClass of WORD_CLASSES) counts[wordClass] = 0;
    for (const entry of viewLexicon) counts[entry.wordClass] = (counts[entry.wordClass] ?? 0) + 1;
    return counts;
  }, [viewLexicon]);

  const compositeCount = useMemo(
    () => viewLexicon.filter((entry) => entry.category === 'action' && entry.compositeAction === true).length,
    [viewLexicon],
  );

  const filterCounts = useMemo(() => {
    const counts: Record<string, number> = { all: queryMatched.length, none: 0 };
    for (const item of POLARITIES) counts[item.key] = 0;
    for (const entry of queryMatched) {
      if (entry.polarity && entry.polarity in counts) counts[entry.polarity] += 1;
      else counts.none += 1;
    }
    return counts;
  }, [queryMatched]);

  const isFiltered = polarityFilter !== 'all' || query.trim() !== '' || hasFacetFilter;
  const canCollapseGroups = !!groups && groups.some((group) => !collapsedGroups.has(group.key));
  const canExpandGroups = !!groups && groups.some((group) => collapsedGroups.has(group.key));
  const selectionKey = selectionKeyOf(selection);

  const passesView = (entry: LexiconEntry): boolean =>
    matchesSelection(entry, selection) &&
    matchesQuery(entry, query) &&
    matchesPolarity(entry, polarityFilter) &&
    matchesFacets(entry, facetSelection, facetCatalog);

  const ensureGroupOpen = (entry: LexiconEntry) => {
    const key = groupKeyFor(entry, effectiveGroupBy);
    if (!key) return;
    setCollapsedGroups((prev) => {
      if (!prev.has(key)) return prev;
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
  };

  useEffect(() => {
    setCollapsedGroups(new Set());
  }, [selectionKey, effectiveGroupBy, query, polarityFilter, facetFilterSignature]);

  /* 视图、搜索、筛选、排序变化后，分批预算回到首屏值（与折叠状态一起「回顶」） */
  useEffect(() => {
    setGroupLimits({});
    setFlatLimit(FLAT_INITIAL_LIMIT);
  }, [selectionKey, effectiveGroupBy, query, polarityFilter, facetFilterSignature, sort]);

  /* 新增 / 编辑 / 撤销后 flash 的词条必须真的可见：若被截断在首批之外，把所在分组
     或平铺列表扩到能包容它。展开分组由各操作自己的 ensureGroupOpen 负责。 */
  useEffect(() => {
    if (!flashId) return;
    if (groups) {
      for (const group of groups) {
        const index = group.items.findIndex((item) => item.id === flashId);
        if (index === -1) continue;
        const currentLimit = groupLimits[group.key] ?? groupInitial;
        if (index >= currentLimit) {
          setGroupLimits((prev) => ({
            ...prev,
            [group.key]: Math.max(prev[group.key] ?? groupInitial, index + 1),
          }));
        }
        break;
      }
    } else {
      const index = ordered.findIndex((item) => item.id === flashId);
      if (index >= flatLimit) setFlatLimit(index + 1);
    }
  }, [flashId, groups, ordered, groupInitial, groupLimits, flatLimit]);

  useEffect(() => {
    if (!polarityGroupingAvailable && groupBy === 'polarity') setGroupBy('tag');
  }, [polarityGroupingAvailable, groupBy]);

  /* ---------------------------------------------------------------- */
  /* Navigation handlers                                              */
  /* ---------------------------------------------------------------- */

  const chooseSelection = useCallback((next: Selection) => {
    setSelection(next);
    const branch = branchOf(next);
    if (branch) {
      setOpenSections((prev) => (prev[branch] ? prev : { ...prev, [branch]: true }));
    }
  }, []);

  const toggleSection = useCallback((branch: BranchKey) => {
    setOpenSections((prev) => ({ ...prev, [branch]: !prev[branch] }));
  }, []);

  const toggleGroup = useCallback((key: string) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const collapseAllGroups = useCallback(() => {
    setCollapsedGroups(new Set((groups ?? []).map((group) => group.key)));
  }, [groups]);

  const expandAllGroups = useCallback(() => {
    setCollapsedGroups(new Set());
  }, []);

  /* 分批显示：显示更多时默认多给 8 条（标签视图首屏只有 2 条，8 条更接近一屏）；
     也可以一次把本组 / 平铺列表全部展开，供需要通读的用户使用。 */
  const revealGroupMore = (key: string, total: number) => {
    setGroupLimits((prev) => {
      const base = prev[key] ?? groupInitial;
      return { ...prev, [key]: Math.min(total, base + Math.max(groupInitial, GROUP_REVEAL_STEP)) };
    });
  };

  const revealGroupAll = (key: string, total: number) => {
    setGroupLimits((prev) => ({ ...prev, [key]: total }));
  };

  const revealFlatMore = () => {
    setFlatLimit((prev) => Math.min(ordered.length, prev + FLAT_REVEAL_STEP));
  };

  const revealFlatAll = () => {
    setFlatLimit(ordered.length);
  };

  const closeMenu = useCallback(() => setMenu(null), []);

  /* ---------------------------------------------------------------- */
  /* CRUD handlers                                                    */
  /* ---------------------------------------------------------------- */

  const undoDelete = (entry: LexiconEntry, index: number, prevId: string | null, nextId: string | null) => {
    const current = desiredRef.current;
    if (current.some((item) => item.id === entry.id)) {
      toast(`「${entry.word}」已在词库中。`);
      return;
    }
    const duplicate = current.find(
      (item) => item.category === entry.category && item.word.trim() === entry.word.trim(),
    );
    if (duplicate) {
      toast(`无法撤销：${CATEGORY_MAP[entry.category].label}中已存在「${entry.word}」。`, { tone: 'error' });
      return;
    }
    let insertAt: number | null = null;
    if (prevId) {
      const prevIndex = current.findIndex((item) => item.id === prevId);
      if (prevIndex !== -1) insertAt = prevIndex + 1;
    }
    if (insertAt === null && nextId) {
      const nextIndex = current.findIndex((item) => item.id === nextId);
      if (nextIndex !== -1) insertAt = nextIndex;
    }
    if (insertAt === null) insertAt = Math.min(Math.max(index, 0), current.length);
    const next = [...current.slice(0, insertAt), entry, ...current.slice(insertAt)];
    void writeLexicon(next, `已恢复「${entry.word}」。`).then((ok) => {
      if (ok) {
        ensureGroupOpen(entry);
        flashCard(entry.id, true);
      }
    });
  };

  /* 删除第一步：只记录目标并打开确认弹层；垃圾桶按钮、右键菜单走同一条路径。 */
  const requestDelete = (entry: LexiconEntry) => {
    if (deleting) return;
    setDeleteTarget(entry);
  };

  /* 删除第二步：用户在确认弹层点「确认删除」后才写入；提示条上的「撤销」保留 15 秒。 */
  const confirmDelete = async () => {
    const target = deleteTarget;
    if (!target || deleting) return;
    const current = desiredRef.current;
    const index = current.findIndex((item) => item.id === target.id);
    if (index === -1) {
      setDeleteTarget(null);
      toast('该词条已不在词库中。', { tone: 'error' });
      return;
    }
    const snapshot = current[index];
    const prevId = index > 0 ? current[index - 1].id : null;
    const nextId = index < current.length - 1 ? current[index + 1].id : null;
    const next = current.filter((item) => item.id !== target.id);
    setDeleting(true);
    const ok = await writeLexicon(next, '');
    setDeleting(false);
    if (!ok) return;
    setDeleteTarget(null);
    toast(`已删除「${snapshot.word}」。`, {
      tone: 'success',
      duration: UNDO_WINDOW_MS,
      action: { label: '撤销', onClick: () => undoDelete(snapshot, index, prevId, nextId) },
    });
  };

  /**
   * Save a full replacement for one entry and keep the view honest about it:
   * toast says when the entry left the current filter, and a still-visible
   * entry is expanded + flashed so the change can be spotted.
   */
  const commitEntryUpdate = async (saved: LexiconEntry, baseMessage: string): Promise<boolean> => {
    const current = desiredRef.current;
    if (!current.some((item) => item.id === saved.id)) {
      toast('该词条已不在词库中。', { tone: 'error' });
      return false;
    }
    const next = current.map((item) => (item.id === saved.id ? saved : item));
    const visible = passesView(saved);
    const ok = await writeLexicon(next, `${baseMessage}${visible ? '' : '该词已移出当前筛选。'}`);
    if (ok && visible) {
      ensureGroupOpen(saved);
      flashCard(saved.id, true);
    }
    return ok;
  };

  const handleToggleComposite = (entry: LexiconEntry) => {
    const target = desiredRef.current.find((item) => item.id === entry.id);
    if (!target || target.category !== 'action') return;
    const nextValue = target.compositeAction !== true;
    const saved: LexiconEntry = { ...target, compositeAction: nextValue };
    if (!nextValue) delete saved.compositeAction;
    void commitEntryUpdate(
      saved,
      nextValue ? `已将「${target.word}」设为复合动作。` : `已取消「${target.word}」的复合动作。`,
    );
  };

  const handleUnsetContext = (entry: LexiconEntry) => {
    const target = desiredRef.current.find((item) => item.id === entry.id);
    if (!target || !target.contextSensitive) return;
    const saved: LexiconEntry = { ...target, contextSensitive: false };
    delete saved.contextPositive;
    delete saved.contextNegative;
    void commitEntryUpdate(saved, `已取消「${target.word}」的语境敏感标记。`);
  };

  /* ---------------------------------------------------------------- */
  /* Add / edit modal                                                 */
  /* ---------------------------------------------------------------- */

  const openAdd = () => {
    setForm(makeAddForm(selection));
    setFormErrors({});
    setFormError('');
    setFormTarget({ mode: 'add' });
  };

  const openEdit = (entry: LexiconEntry) => {
    setForm(formFromEntry(entry));
    setFormErrors({});
    setFormError('');
    setFormTarget({ mode: 'edit', id: entry.id });
  };

  const closeForm = () => {
    if (savingForm) return;
    setFormTarget(null);
    setFormErrors({});
    setFormError('');
  };

  const updateForm = (patch: Partial<FormState>) => {
    setForm((prev) => ({ ...prev, ...patch }));
    setFormError('');
  };

  const changeFormCategory = (category: EntryCategory) => {
    setFormError('');
    setFormErrors((prev) => ({ ...prev, tag: undefined, polarity: undefined }));
    setForm((prev) => {
      const options = CATEGORY_TAG_OPTIONS[category];
      const keepTag = prev.category === category && options.includes(prev.tag);
      const bearing = CATEGORY_MAP[category].polarityBearing;
      return {
        ...prev,
        category,
        tag: keepTag ? prev.tag : options[0] ?? '',
        polarity: bearing ? prev.polarity || 'neutral' : '',
        wordClass:
          formTarget?.mode === 'add' && prev.category !== category ? DEFAULT_POS_BY_CATEGORY[category] : prev.wordClass,
        compositeAction: category === 'action' ? prev.compositeAction : false,
        speechAct: category === 'action' || category === 'expression' ? prev.speechAct : '',
      };
    });
  };

  const submitEntryForm = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (savingForm || !formTarget) return;
    const current = desiredRef.current;
    const word = form.word.trim();
    const note = form.note.trim();
    const meta = CATEGORY_MAP[form.category];
    const tagOptions = CATEGORY_TAG_OPTIONS[form.category];
    const errors: FormErrors = {};
    if (!word) errors.word = '请填写词语。';
    else if (charCount(word) > MAX_WORD) errors.word = `词语不能超过 ${MAX_WORD} 个字符。`;
    if (!tagOptions.includes(form.tag)) errors.tag = `请选择${meta.tagLabel}。`;
    if (meta.polarityBearing && !form.polarity) errors.polarity = '请选择极性。';
    if (form.contextSensitive) {
      if (!form.contextPositive.trim()) errors.contextPositive = '请填写偏正语境的例句。';
      else if (charCount(form.contextPositive.trim()) > MAX_EXAMPLE) errors.contextPositive = `偏正例句不能超过 ${MAX_EXAMPLE} 个字符。`;
      if (!form.contextNegative.trim()) errors.contextNegative = '请填写偏负语境的例句。';
      else if (charCount(form.contextNegative.trim()) > MAX_EXAMPLE) errors.contextNegative = `偏负例句不能超过 ${MAX_EXAMPLE} 个字符。`;
    }
    if (charCount(note) > MAX_NOTE) errors.note = `备注不能超过 ${MAX_NOTE} 个字符。`;
    if (word && charCount(word) <= MAX_WORD) {
      const duplicate = current.find(
        (item) =>
          item.category === form.category &&
          item.word.trim() === word &&
          (formTarget.mode !== 'edit' || item.id !== formTarget.id),
      );
      if (duplicate) errors.word = `「${word}」已存在于${meta.label}中。`;
    }
    setFormErrors(errors);
    setFormError('');
    if (Object.keys(errors).length > 0) {
      const order: Array<[keyof FormErrors, string]> = [
        ['word', 'lex-form-word'],
        ['polarity', 'lex-form-polarity-neutral'],
        ['tag', 'lex-form-tag'],
        ['contextPositive', 'lex-form-context-positive'],
        ['contextNegative', 'lex-form-context-negative'],
        ['note', 'lex-form-note'],
      ];
      const first = order.find(([key]) => errors[key]);
      if (first) requestAnimationFrame(() => document.getElementById(first[1])?.focus());
      return;
    }

    const bearing = meta.polarityBearing;
    const cleanPolarity: Polarity | null = bearing ? (form.polarity as Polarity) : null;
    const contextOn = form.contextSensitive;
    const contextPositive = form.contextPositive.trim();
    const contextNegative = form.contextNegative.trim();
    const compositeOn = form.category === 'action' && form.compositeAction;
    const speechOn: SpeechAct | '' =
      (form.category === 'action' || form.category === 'expression') && form.speechAct ? form.speechAct : '';

    const applyOptionalFields = (saved: LexiconEntry) => {
      if (contextOn) {
        saved.contextSensitive = true;
        saved.contextPositive = contextPositive;
        saved.contextNegative = contextNegative;
      } else {
        saved.contextSensitive = false;
        delete saved.contextPositive;
        delete saved.contextNegative;
      }
      if (compositeOn) saved.compositeAction = true;
      else delete saved.compositeAction;
      if (speechOn) saved.speechAct = speechOn;
      else delete saved.speechAct;
      if (note) saved.note = note;
      else delete saved.note;
    };

    if (formTarget.mode === 'edit') {
      const index = current.findIndex((item) => item.id === formTarget.id);
      if (index === -1) {
        setFormError('这个词条已不在词库中，可能刚被删除。');
        return;
      }
      const existing = current[index];
      const saved: LexiconEntry = withTag(
        {
          ...existing,
          word,
          category: form.category,
          wordClass: form.wordClass,
          polarity: cleanPolarity,
        },
        form.tag,
      );
      applyOptionalFields(saved);
      const visibleAfter = passesView(saved);
      const next = current.map((item) => (item.id === saved.id ? saved : item));
      const msg = visibleAfter
        ? `已保存「${word}」的修改。`
        : `已保存「${word}」的修改；该词已不在当前视图中。`;
      setSavingForm(true);
      const ok = await writeLexicon(next, msg);
      setSavingForm(false);
      if (!ok) {
        setFormError('保存失败，请检查连接后再试。');
        return;
      }
      setFormTarget(null);
      setFormErrors({});
      setFormError('');
      if (visibleAfter) {
        ensureGroupOpen(saved);
        flashCard(saved.id, true);
      }
      return;
    }

    if (current.length >= MAX_ENTRIES) {
      setFormError(`词库已达 ${MAX_ENTRIES} 条上限，请先删除一些词条。`);
      return;
    }
    const saved: LexiconEntry = withTag(
      {
        id: uid('custom'),
        word,
        category: form.category,
        wordClass: form.wordClass,
        polarity: cleanPolarity,
        builtin: false,
      },
      form.tag,
    );
    applyOptionalFields(saved);
    const next = [saved, ...current];
    const keepSelection = matchesSelection(saved, selection);
    const msg = `已添加「${word}」到${meta.label}。`;
    setSavingForm(true);
    const ok = await writeLexicon(next, msg);
    setSavingForm(false);
    if (!ok) {
      setFormError('保存失败，请检查连接后再试。');
      return;
    }
    setFormTarget(null);
    setFormErrors({});
    setFormError('');
    if (!keepSelection) {
      setSelection({ type: 'tag', category: saved.category, tag: form.tag });
      setPolarityFilter('all');
      setQuery('');
      setOpenSections((prev) => (prev[saved.category] ? prev : { ...prev, [saved.category]: true }));
    } else {
      if (polarityFilter !== 'all' && !matchesPolarity(saved, polarityFilter)) setPolarityFilter('all');
      if (query.trim() !== '' && !matchesQuery(saved, query)) setQuery('');
      ensureGroupOpen(saved);
    }
    // 新词的 facet 派生要等目录刷新后才确定；先清掉多维筛选，避免刚添加的词被旧目录挡住。
    setFacetSelection({});
    flashCard(saved.id, true);
  };

  /* ---------------------------------------------------------------- */
  /* Quick edits: tag / word class / polarity / speech / sentences    */
  /* ---------------------------------------------------------------- */

  const openQuick = (kind: QuickKind, entry: LexiconEntry) => {
    let value = '';
    if (kind === 'tag') value = entryTag(entry);
    else if (kind === 'pos') value = entry.wordClass;
    else if (kind === 'polarity') value = entry.polarity ?? '';
    else if (kind === 'speech') value = entry.speechAct ?? '';
    setQuick({
      kind,
      id: entry.id,
      value,
      positive: entry.contextPositive ?? '',
      negative: entry.contextNegative ?? '',
    });
    setQuickErrors({});
    setQuickError('');
  };

  const closeQuick = () => {
    if (savingQuick) return;
    setQuick(null);
    setQuickErrors({});
    setQuickError('');
  };

  const submitQuick = async () => {
    if (!quick || savingQuick) return;
    const current = desiredRef.current;
    const existing = current.find((item) => item.id === quick.id);
    if (!existing) {
      setQuick(null);
      toast('该词条已不在词库中。', { tone: 'error' });
      return;
    }

    const errors: QuickErrors = {};
    if (quick.kind === 'context') {
      const positive = quick.positive.trim();
      const negative = quick.negative.trim();
      if (!positive) errors.positive = '请填写偏正语境的例句。';
      else if (charCount(positive) > MAX_EXAMPLE) errors.positive = `偏正例句不能超过 ${MAX_EXAMPLE} 个字符。`;
      if (!negative) errors.negative = '请填写偏负语境的例句。';
      else if (charCount(negative) > MAX_EXAMPLE) errors.negative = `偏负例句不能超过 ${MAX_EXAMPLE} 个字符。`;
      if (Object.keys(errors).length > 0) {
        setQuickErrors(errors);
        requestAnimationFrame(() =>
          document.getElementById(errors.positive ? 'lex-quick-positive' : 'lex-quick-negative')?.focus(),
        );
        return;
      }
    }

    let saved: LexiconEntry | null = null;
    let baseMessage = '';

    if (quick.kind === 'context') {
      saved = {
        ...existing,
        contextSensitive: true,
        contextPositive: quick.positive.trim(),
        contextNegative: quick.negative.trim(),
      };
      baseMessage = `已保存「${existing.word}」的语境敏感例句。`;
    } else if (quick.kind === 'tag') {
      const options = CATEGORY_TAG_OPTIONS[existing.category];
      if (!options.includes(quick.value)) {
        setQuickErrors({ value: '请选择有效的标签。' });
        return;
      }
      if (entryTag(existing) === quick.value) {
        setQuick(null);
        return;
      }
      saved = withTag(existing, quick.value);
      baseMessage = `已将「${existing.word}」的标签改为「${quick.value}」。`;
    } else if (quick.kind === 'pos') {
      if (!WORD_CLASSES.includes(quick.value as WordClass)) {
        setQuickErrors({ value: '请选择有效的词性。' });
        return;
      }
      if (existing.wordClass === quick.value) {
        setQuick(null);
        return;
      }
      saved = { ...existing, wordClass: quick.value as WordClass };
      baseMessage = `已将「${existing.word}」的词性改为「${quick.value}」。`;
    } else if (quick.kind === 'polarity') {
      if (!CATEGORY_MAP[existing.category].polarityBearing) {
        setQuickErrors({ value: '本库不标极性，由类目定性。' });
        return;
      }
      if (!POLARITIES.some((item) => item.key === quick.value)) {
        setQuickErrors({ value: '请选择有效的极性。' });
        return;
      }
      if (existing.polarity === quick.value) {
        setQuick(null);
        return;
      }
      const nextPolarity = quick.value as Polarity;
      saved = { ...existing, polarity: nextPolarity };
      baseMessage = `已将「${existing.word}」的极性改为「${POLARITY_MAP[nextPolarity].label}」。`;
    } else {
      if (existing.category !== 'action' && existing.category !== 'expression') {
        setQuickErrors({ value: '只有动作与神态词库可以设置言语行为。' });
        return;
      }
      if (quick.value !== '' && !SPEECH_ACTS.includes(quick.value as SpeechAct)) {
        setQuickErrors({ value: '请选择有效的言语行为。' });
        return;
      }
      const nextSpeech = quick.value as SpeechAct | '';
      if ((existing.speechAct ?? '') === nextSpeech) {
        setQuick(null);
        return;
      }
      saved = { ...existing };
      if (nextSpeech) saved.speechAct = nextSpeech;
      else delete saved.speechAct;
      baseMessage = nextSpeech
        ? `已将「${existing.word}」的言语行为设为「${nextSpeech}」。`
        : `已取消「${existing.word}」的言语行为。`;
    }

    if (!saved) return;
    setQuickErrors({});
    setQuickError('');
    setSavingQuick(true);
    const ok = await commitEntryUpdate(saved, baseMessage);
    setSavingQuick(false);
    if (!ok) {
      setQuickError('保存失败，请检查连接后再试。');
      return;
    }
    setQuick(null);
    setQuickErrors({});
  };

  const quickUnsetContext = async () => {
    if (!quick || savingQuick) return;
    const existing = desiredRef.current.find((item) => item.id === quick.id);
    if (!existing) {
      setQuick(null);
      return;
    }
    const saved: LexiconEntry = { ...existing, contextSensitive: false };
    delete saved.contextPositive;
    delete saved.contextNegative;
    setQuickError('');
    setSavingQuick(true);
    const ok = await commitEntryUpdate(saved, `已取消「${existing.word}」的语境敏感标记。`);
    setSavingQuick(false);
    if (!ok) {
      setQuickError('保存失败，请检查连接后再试。');
      return;
    }
    setQuick(null);
    setQuickErrors({});
  };

  /* ---------------------------------------------------------------- */
  /* Restore built-in                                                 */
  /* ---------------------------------------------------------------- */

  const confirmRestore = async () => {
    if (restoring) return;
    setRestoring(true);
    await queueTailRef.current;
    const ok = await resetLexicon();
    setRestoring(false);
    if (!ok) return;
    setRestoreOpen(false);
    setFormTarget(null);
    setFormErrors({});
    setFormError('');
    setQuick(null);
    setQuickErrors({});
    setQuickError('');
    setMenu(null);
    setSelection({ type: 'all' });
    setQuery('');
    setPolarityFilter('all');
    setFacetSelection({});
    setSort('default');
    setGroupBy('polarity');
    setCollapsedGroups(new Set());
    setOpenSections(isNarrow ? sectionsWithOnly(null) : allSectionsOpen());
  };

  /* ---------------------------------------------------------------- */
  /* Context menus                                                    */
  /* ---------------------------------------------------------------- */

  const openCardMenu = (event: ReactMouseEvent<HTMLButtonElement>, entry: LexiconEntry) => {
    event.preventDefault();
    event.stopPropagation();
    const rect = event.currentTarget.getBoundingClientRect();
    setMenu({ kind: 'entry', entryId: entry.id, x: Math.max(8, rect.right - 224), y: rect.bottom + 6 });
  };

  const openFlagMenu = (event: ReactMouseEvent<HTMLButtonElement>, entry: LexiconEntry) => {
    event.preventDefault();
    event.stopPropagation();
    const rect = event.currentTarget.getBoundingClientRect();
    setMenu({ kind: 'entry', entryId: entry.id, x: Math.max(8, rect.left - 40), y: rect.bottom + 6 });
  };

  const handleCardContextMenu = (event: ReactMouseEvent<HTMLElement>, entry: LexiconEntry) => {
    event.preventDefault();
    event.stopPropagation();
    setMenu({ kind: 'entry', entryId: entry.id, x: event.clientX, y: event.clientY });
  };

  const handleBlankContextMenu = (event: ReactMouseEvent<HTMLElement>) => {
    const target = event.target as HTMLElement | null;
    if (target && typeof target.closest === 'function') {
      if (target.closest('.lex-card')) return;
      if (target.closest('input, textarea, select, [contenteditable="true"]')) return;
    }
    event.preventDefault();
    setMenu({ kind: 'blank', x: event.clientX, y: event.clientY });
  };

  const menuEntry = menu?.kind === 'entry' ? viewLexicon.find((entry) => entry.id === menu.entryId) : undefined;
  const availableGroupOptions = GROUP_OPTIONS.filter(
    (option) => option.key !== 'polarity' || polarityGroupingAvailable,
  );

  /* ---------------------------------------------------------------- */
  /* Quick-edit options, context-menu items                           */
  /* ---------------------------------------------------------------- */

  const updateQuick = (patch: Partial<Pick<QuickState, 'value' | 'positive' | 'negative'>>) => {
    setQuick((prev) => (prev ? { ...prev, ...patch } : prev));
    if ('value' in patch) setQuickErrors((prev) => ({ ...prev, value: undefined }));
    if ('positive' in patch) setQuickErrors((prev) => ({ ...prev, positive: undefined }));
    if ('negative' in patch) setQuickErrors((prev) => ({ ...prev, negative: undefined }));
    setQuickError('');
  };

  const quickEntry = quick ? viewLexicon.find((entry) => entry.id === quick.id) : undefined;
  let quickOptions: PickOption[] = [];
  if (quick && quickEntry) {
    if (quick.kind === 'tag') {
      quickOptions = CATEGORY_TAG_OPTIONS[quickEntry.category].map((tag) => ({
        value: tag,
        label: tag,
        hint: tagHint(quickEntry.category, tag),
      }));
    } else if (quick.kind === 'pos') {
      quickOptions = WORD_CLASSES.map((wordClass) => ({
        value: wordClass,
        label: wordClass,
        hint: POS_HINTS[wordClass],
      }));
    } else if (quick.kind === 'polarity') {
      quickOptions = POLARITY_OPTIONS;
    } else if (quick.kind === 'speech') {
      quickOptions = SPEECH_OPTIONS;
    }
  }

  const entryMenuItems: ContextMenuItem[] = [];
  if (menuEntry) {
    const currentTag = entryTag(menuEntry);
    const currentPol = menuEntry.polarity ? POLARITY_MAP[menuEntry.polarity] : null;
    const bearing = CATEGORY_MAP[menuEntry.category].polarityBearing;
    entryMenuItems.push(
      {
        key: 'edit',
        label: '编辑词条',
        icon: <Pencil size={15} aria-hidden="true" />,
        hint: menuEntry.word,
        onClick: () => openEdit(menuEntry),
      },
      {
        key: 'tag',
        label: '修改标签',
        icon: <Tags size={15} aria-hidden="true" />,
        hint: currentTag || '未标注',
        onClick: () => openQuick('tag', menuEntry),
      },
      {
        key: 'pos',
        label: '修改词性',
        icon: <Type size={15} aria-hidden="true" />,
        hint: menuEntry.wordClass,
        onClick: () => openQuick('pos', menuEntry),
      },
    );
    if (bearing) {
      entryMenuItems.push({
        key: 'polarity',
        label: '修改极性',
        icon: <SlidersHorizontal size={15} aria-hidden="true" />,
        hint: currentPol ? currentPol.shortLabel : '未标注',
        onClick: () => openQuick('polarity', menuEntry),
      });
    } else {
      entryMenuItems.push({
        key: 'polarity',
        label: '不标极性 · 类目定性',
        icon: <SlidersHorizontal size={15} aria-hidden="true" />,
        hint: '本库不标极性',
        disabled: true,
      });
    }
    entryMenuItems.push({ divider: true, key: 'div-1' });
    if (menuEntry.contextSensitive) {
      entryMenuItems.push(
        {
          key: 'ctx-edit',
          label: '编辑语境例句…',
          icon: <Quote size={15} aria-hidden="true" />,
          hint: '双例句',
          onClick: () => openQuick('context', menuEntry),
        },
        {
          key: 'ctx-off',
          label: '取消语境敏感',
          icon: <X size={15} aria-hidden="true" />,
          onClick: () => handleUnsetContext(menuEntry),
        },
      );
    } else {
      entryMenuItems.push({
        key: 'ctx-on',
        label: '设为语境敏感…',
        icon: <Quote size={15} aria-hidden="true" />,
        hint: '双例句',
        onClick: () => openQuick('context', menuEntry),
      });
    }
    if (menuEntry.category === 'action') {
      entryMenuItems.push({
        key: 'composite',
        label: menuEntry.compositeAction ? '取消复合动作' : '设为复合动作',
        icon: <WandSparkles size={15} aria-hidden="true" />,
        onClick: () => handleToggleComposite(menuEntry),
      });
    }
    if (menuEntry.category === 'action' || menuEntry.category === 'expression') {
      entryMenuItems.push({
        key: 'speech',
        label: '设置言语行为',
        icon: <MessageSquare size={15} aria-hidden="true" />,
        hint: menuEntry.speechAct ?? '无',
        onClick: () => openQuick('speech', menuEntry),
      });
    }
    entryMenuItems.push({ divider: true, key: 'div-2' });
    entryMenuItems.push({
      key: 'delete',
      label: '删除词条',
      icon: <Trash2 size={15} aria-hidden="true" />,
      hint: '需确认 · 可撤销',
      danger: true,
      onClick: () => requestDelete(menuEntry),
    });
  }

  const blankMenuItems: ContextMenuItem[] = [
    { key: 'add', label: '新增词条', icon: <Plus size={15} aria-hidden="true" />, onClick: openAdd },
    { key: 'div-1', divider: true },
    ...SORT_OPTIONS.map((option) => ({
      key: `sort-${option.key}`,
      label: option.label,
      icon: <ArrowUpDown size={15} aria-hidden="true" />,
      checked: sort === option.key,
      onClick: () => setSort(option.key),
    })),
    { key: 'div-2', divider: true },
    ...availableGroupOptions.map((option) => ({
      key: `group-${option.key}`,
      label: option.label,
      icon: <Layers size={15} aria-hidden="true" />,
      checked: effectiveGroupBy === option.key,
      onClick: () => setGroupBy(option.key),
    })),
    { key: 'div-3', divider: true },
    {
      key: 'collapse',
      label: '收起全部分组',
      icon: <ChevronsDown size={15} aria-hidden="true" />,
      disabled: !canCollapseGroups,
      onClick: collapseAllGroups,
    },
    {
      key: 'expand',
      label: '展开全部分组',
      icon: <ChevronsUp size={15} aria-hidden="true" />,
      disabled: !canExpandGroups,
      onClick: expandAllGroups,
    },
    { key: 'div-4', divider: true },
    {
      key: 'restore',
      label: '恢复内置词库…',
      icon: <RotateCcw size={15} aria-hidden="true" />,
      onClick: () => setRestoreOpen(true),
    },
  ];
  const menuItems = menu?.kind === 'entry' ? (menuEntry ? entryMenuItems : []) : blankMenuItems;

  /* ---------------------------------------------------------------- */
  /* Render helpers                                                   */
  /* ---------------------------------------------------------------- */

  const clearSearchAndFilters = () => {
    setQuery('');
    setPolarityFilter('all');
    setFacetSelection({});
  };

  const renderCard = (entry: LexiconEntry) => (
    <LexiconCard
      key={entry.id}
      entry={entry}
      flash={flashId === entry.id}
      onDelete={requestDelete}
      onMore={openCardMenu}
      onContextMenu={handleCardContextMenu}
      onQuick={openQuick}
      onToggleComposite={handleToggleComposite}
      onAddFlag={openFlagMenu}
    />
  );

  let content: ReactNode;
  if (totalCount === 0) {
    content = (
      <EmptyState
        icon={<LibraryBig size={26} aria-hidden="true" />}
        eyebrow="EMPTY SHELF"
        title="词库里还没有词条"
        description="内置词库似乎被清空了。可以先恢复内置词库，或手动添加第一条词条。"
        action={
          <div className="lex-empty-actions">
            <Button variant="primary" size="sm" icon={<Plus size={14} aria-hidden="true" />} onClick={openAdd}>
              添加第一条词条
            </Button>
            <Button
              variant="secondary"
              size="sm"
              icon={<RotateCcw size={14} aria-hidden="true" />}
              onClick={() => setRestoreOpen(true)}
            >
              载入内置词库
            </Button>
          </div>
        }
      />
    );
  } else if (scoped.length === 0) {
    content = (
      <EmptyState
        icon={<FolderOpen size={26} aria-hidden="true" />}
        eyebrow="EMPTY DRAWER"
        title={`「${info.title}」里还没有词条`}
        description="换个类目看看，或直接在这个分类下添加第一条词条。"
        action={
          <div className="lex-empty-actions">
            <Button variant="primary" size="sm" icon={<Plus size={14} aria-hidden="true" />} onClick={openAdd}>
              添加到此分类
            </Button>
            <Button variant="secondary" size="sm" onClick={() => chooseSelection({ type: 'all' })}>
              查看全部词条
            </Button>
            {isFiltered && (
              <Button variant="ghost" size="sm" icon={<X size={14} aria-hidden="true" />} onClick={clearSearchAndFilters}>
                清除搜索与筛选
              </Button>
            )}
          </div>
        }
      />
    );
  } else if (ordered.length === 0) {
    content = (
      <EmptyState
        icon={<Search size={26} aria-hidden="true" />}
        eyebrow="NO MATCHES"
        title="没有找到符合条件的词条"
        description={
          query.trim()
            ? `没有符合「${query.trim()}」${polarityFilter !== 'all' ? '与当前极性' : ''}${hasFacetFilter ? '与多维标签' : ''}的词条；换一个关键词，或清除搜索与筛选。`
            : hasFacetFilter && polarityFilter !== 'all'
              ? '当前极性与多维标签筛选下没有词条；清除筛选即可看到全部。'
              : hasFacetFilter
                ? '当前多维标签筛选下没有词条；换一组标签，或清除筛选。'
                : '当前极性筛选下没有词条；清除筛选即可看到全部。'
        }
        action={
          <div className="lex-empty-actions">
            <Button variant="primary" size="sm" icon={<X size={14} aria-hidden="true" />} onClick={clearSearchAndFilters}>
              清除搜索与筛选
            </Button>
            <Button variant="secondary" size="sm" onClick={() => chooseSelection({ type: 'all' })}>
              查看全部词条
            </Button>
          </div>
        }
      />
    );
  } else if (groups) {
    content = (
      <div className="lex-groups">
        {groups.map((group, index) => {
          const open = !collapsedGroups.has(group.key);
          const limit = groupLimits[group.key] ?? groupInitial;
          const shown = Math.min(group.items.length, limit);
          const remaining = group.items.length - shown;
          const step = Math.min(remaining, Math.max(groupInitial, GROUP_REVEAL_STEP));
          return (
            <section className="lex-group" key={group.key} data-group={group.key}>
              <h3 className="lex-group__heading">
                <button
                  type="button"
                  className="lex-group__toggle"
                  aria-expanded={open}
                  aria-controls={`lex-group-${index}`}
                  onClick={() => toggleGroup(group.key)}
                >
                  <ChevronRight size={15} className="lex-group__caret" aria-hidden="true" />
                  <span className="lex-group__dot" style={{ background: group.dot }} aria-hidden="true" />
                  <span className="lex-group__name">{group.label}</span>
                  <span className="lex-group__sub">{group.sub}</span>
                  <span className="lex-group__rule" aria-hidden="true" />
                  <span className="lex-group__count">
                    <b className="num">{group.items.length}</b> 条
                  </span>
                  <span className="lex-group__toggletext">{open ? '收起' : '展开'}</span>
                </button>
              </h3>
              {open && (
                <>
                  <div className="lex-grid" id={`lex-group-${index}`}>
                    {group.items.slice(0, shown).map(renderCard)}
                  </div>
                  {remaining > 0 && (
                    <div className="lex-group__foot" data-group-foot={group.key}>
                      <span className="lex-group__progress">
                        已显示 <b className="num">{shown}</b> / {group.items.length} 条
                      </span>
                      <div className="lex-group__actions">
                        <Button
                          variant="ghost"
                          size="sm"
                          className="lex-group__more"
                          onClick={() => revealGroupMore(group.key, group.items.length)}
                        >
                          显示更多（再 {step} 条）
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="lex-group__all"
                          onClick={() => revealGroupAll(group.key, group.items.length)}
                        >
                          显示本组全部
                        </Button>
                      </div>
                    </div>
                  )}
                </>
              )}
            </section>
          );
        })}
      </div>
    );
  } else {
    const flatShown = Math.min(ordered.length, flatLimit);
    const flatStep = Math.min(FLAT_REVEAL_STEP, ordered.length - flatShown);
    content = (
      <>
        <div className="lex-grid lex-grid--flat">{ordered.slice(0, flatShown).map(renderCard)}</div>
        {flatShown < ordered.length && (
          <div className="lex-group__foot lex-group__foot--flat">
            <span className="lex-group__progress">
              已显示 <b className="num">{flatShown}</b> / {ordered.length} 条
            </span>
            <div className="lex-group__actions">
              <Button variant="ghost" size="sm" className="lex-flat__more" onClick={revealFlatMore}>
                显示更多（再 {flatStep} 条）
              </Button>
              <Button variant="ghost" size="sm" className="lex-flat__all" onClick={revealFlatAll}>
                显示全部
              </Button>
            </div>
          </div>
        )}
      </>
    );
  }

  const isSpeechForm = form.category === 'action' || form.category === 'expression';
  const formMeta = CATEGORY_MAP[form.category];
  const formBearing = formMeta.polarityBearing;
  const formTagHint = tagHint(form.category, form.tag);

  const quickModalTitle = quick ? QUICK_TITLES[quick.kind] : '';
  const quickModalSubtitle = quickEntry
    ? `「${quickEntry.word}」 · ${CATEGORY_MAP[quickEntry.category].label}`
    : undefined;

  return (
    <div className="page-container lexicon-page">
      <header className="page-head lex-head">
        <div className="lex-head__intro">
          <div className="eyebrow lex-eyebrow">
            <Feather size={12} aria-hidden="true" />
            LEXICON · 藏书
          </div>
          <h1 className="page-head__title">词库</h1>
          <p className="page-head__sub lex-head__sub">
            维护你自己的叙事词库——情感、动作、神态、心理、外貌、场景与意象，七库分藏；五级极性只给动作、神态、外貌、场景四库，其余三库按类目定性。
          </p>
        </div>
        <div className="page-head__actions lex-head__actions">
          <Button variant="secondary" icon={<RotateCcw size={15} aria-hidden="true" />} onClick={() => setRestoreOpen(true)}>
            恢复内置词库
          </Button>
          <Button variant="primary" icon={<Plus size={16} aria-hidden="true" />} onClick={openAdd}>
            添加词条
          </Button>
        </div>
      </header>

      <section className="lex-overview card" aria-label="词库概览">
        <div className="lex-overview__lead">
          <div className="lex-kicker">
            <Feather size={13} aria-hidden="true" />
            馆藏概览
            <span className="lex-kicker__en">INVENTORY</span>
          </div>
          <div className="lex-overview__total">
            <strong className="num">{totalCount}</strong>
            <span className="lex-overview__totaltext">
              <span className="lex-overview__unit">条词条</span>
              <span className="lex-overview__breakdown">
                内置 <b className="num">{builtinCount}</b> · 自拟 <b className="num">{customCount}</b>
              </span>
            </span>
          </div>
        </div>

        <div className="lex-polar">
          <div className="lex-polar__head">
            <div className="lex-kicker">
              <SlidersHorizontal size={13} aria-hidden="true" />
              五级极性谱
              <span className="lex-kicker__en">POLARITY SPECTRUM</span>
            </div>
            <span className="lex-polar__scope">
              带极性 <b className="num">{bearingCount}</b> 条 · 不标极性 <b className="num">{nonBearingCount}</b> 条
            </span>
          </div>
          <div className="lex-spectrum" role="img" aria-label="五级极性占比条">
            {bearingCount === 0 ? (
              <span className="lex-spectrum__empty" />
            ) : (
              POLARITIES.map((item) => {
                const count = polarityCounts[item.key];
                if (count <= 0) return null;
                const share = Math.round((count / bearingCount) * 1000) / 10;
                return (
                  <span
                    key={item.key}
                    className="lex-spectrum__seg"
                    data-pol={item.key}
                    style={{ flexGrow: count, background: item.color }}
                    title={`${item.label} ${count} 条 · ${share}%`}
                  />
                );
              })
            )}
          </div>
          <div className="lex-meters">
            {POLARITIES.map((item) => {
              const count = polarityCounts[item.key];
              const share = bearingCount > 0 ? Math.round((count / bearingCount) * 1000) / 10 : null;
              return (
                <div className="lex-meter" key={item.key} data-pol={item.key} title={item.description}>
                  <div className="lex-meter__head">
                    <span className="lex-meter__name">
                      <span className="lex-meter__dot" style={{ background: item.color }} aria-hidden="true" />
                      {item.label}
                    </span>
                  </div>
                  <div className="lex-meter__nums">
                    <span className="lex-meter__value">
                      <b className="num">{count}</b> 条
                    </span>
                    <span className="lex-meter__pct">{share === null ? '—' : `${share}%`}</span>
                  </div>
                  <div className="lex-meter__track">
                    <span
                      className="lex-meter__fill"
                      style={{ width: `${share ?? 0}%`, background: item.color }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <p className="lex-overview__scope">
          口径说明：五级极性只统计带极性的 4 个词库（动作、神态表情、外貌、场景），共 {bearingCount} 条；情感、心理、意象 3 库按类目定性（不标极性），共 {nonBearingCount} 条，不混入上方的极性计数与占比。占比以带极性词条数为分母，四舍五入保留一位小数。
        </p>
        <span className="lex-overview__watermark" aria-hidden="true">
          藏
        </span>
      </section>

      <FacetFilterPanel
        catalog={facetCatalog}
        filters={facetSelection}
        ordered={ordered}
        resultCount={ordered.length}
        onChange={setFacetSelection}
      />

      <div className="lex-layout">
        <aside className="lex-tree card" aria-label="词库目录">
          <div className="lex-tree__head">
            <div className="lex-kicker">
              <Layers size={13} aria-hidden="true" />
              馆藏目录
              <span className="lex-kicker__en">COLLECTION</span>
            </div>
            <h2 className="lex-tree__title">按类翻阅</h2>
            <p className="lex-tree__meta">
              共 <span className="num">{totalCount}</span> 条 · 内置 <span className="num">{builtinCount}</span> · 自拟{' '}
              <span className="num">{customCount}</span>
            </p>
          </div>
          <nav className="lex-tree__nav" aria-label="词库分类导航">
            <button
              type="button"
              className={cn('lex-node', 'lex-node--all', selection.type === 'all' && 'is-active')}
              aria-current={selection.type === 'all' ? 'page' : undefined}
              onClick={() => chooseSelection({ type: 'all' })}
            >
              <span className="lex-node__icon" aria-hidden="true">
                <LibraryBig size={16} />
              </span>
              <span className="lex-node__label">全部词条</span>
              <span className="lex-node__count num">{totalCount}</span>
            </button>

            <div className="lex-tree__groups">
              {CATEGORIES.map((meta) => {
                const open = openSections[meta.key] === true;
                const branchActive = selection.type === 'category' && selection.category === meta.key;
                const options = CATEGORY_TAG_OPTIONS[meta.key];
                return (
                  <div className="lex-branch" key={meta.key} data-branch={meta.key}>
                    <div className="lex-branch__row">
                      <button
                        type="button"
                        className="lex-branch__caret"
                        aria-label={`${open ? '收起' : '展开'}${meta.label}`}
                        aria-expanded={open}
                        aria-controls={`lex-branch-${meta.key}`}
                        onClick={() => toggleSection(meta.key)}
                      >
                        <ChevronRight size={14} className={cn('lex-caret', open && 'is-open')} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        className={cn('lex-node', 'lex-node--branch', branchActive && 'is-active')}
                        data-cat={meta.key}
                        aria-current={branchActive ? 'page' : undefined}
                        title={meta.description}
                        onClick={() => chooseSelection({ type: 'category', category: meta.key })}
                      >
                        <span className="lex-node__icon" aria-hidden="true">
                          {CATEGORY_ICONS[meta.key]}
                        </span>
                        <span className="lex-node__label">{meta.label}</span>
                        <span className="lex-node__count num">{categoryCounts[meta.key]}</span>
                      </button>
                    </div>
                    {open && (
                      <ul className="lex-children" id={`lex-branch-${meta.key}`}>
                        {options.map((tag) => {
                          const active =
                            selection.type === 'tag' && selection.category === meta.key && selection.tag === tag;
                          const count = tagCounts[`${meta.key}:${tag}`] ?? 0;
                          const hint = tagHint(meta.key, tag);
                          return (
                            <li key={tag}>
                              <button
                                type="button"
                                className={cn('lex-child', active && 'is-active')}
                                data-cat={meta.key}
                                data-tag={tag}
                                aria-current={active ? 'page' : undefined}
                                title={hint ? `${tag} · ${hint}` : tag}
                                onClick={() => chooseSelection({ type: 'tag', category: meta.key, tag })}
                              >
                                <span
                                  className="lex-child__dot"
                                  style={{ background: meta.color }}
                                  aria-hidden="true"
                                />
                                <span className="lex-child__label">{tag}</span>
                                <span className="lex-child__count num">{count}</span>
                              </button>
                            </li>
                          );
                        })}
                        {meta.key === 'action' && (
                          <li>
                            <button
                              type="button"
                              className={cn('lex-child', 'lex-child--virtual', selection.type === 'composite' && 'is-active')}
                              data-cat="action"
                              data-virtual="composite"
                              aria-current={selection.type === 'composite' ? 'page' : undefined}
                              title="复合动作 · 由多个身体部位协同完成的连贯动作"
                              onClick={() => chooseSelection({ type: 'composite' })}
                            >
                              <WandSparkles size={11} className="lex-child__icon" aria-hidden="true" />
                              <span className="lex-child__label">复合动作</span>
                              <span className="lex-child__count num">{compositeCount}</span>
                            </button>
                          </li>
                        )}
                      </ul>
                    )}
                  </div>
                );
              })}

              <div className="lex-branch" data-branch="pos">
                <div className="lex-branch__row">
                  <button
                    type="button"
                    className="lex-branch__caret"
                    aria-label={`${openSections.pos ? '收起' : '展开'}词性分类`}
                    aria-expanded={openSections.pos === true}
                    aria-controls="lex-branch-pos"
                    onClick={() => toggleSection('pos')}
                  >
                    <ChevronRight
                      size={14}
                      className={cn('lex-caret', openSections.pos === true && 'is-open')}
                      aria-hidden="true"
                    />
                  </button>
                  <span className="lex-node lex-node--branch lex-node--static" data-cat="pos">
                    <span className="lex-node__icon lex-node__icon--gold" aria-hidden="true">
                      <Type size={16} />
                    </span>
                    <span className="lex-node__label">词性分类</span>
                    <span className="lex-node__count num">{WORD_CLASSES.length}</span>
                  </span>
                </div>
                {openSections.pos === true && (
                  <ul className="lex-children" id="lex-branch-pos">
                    {WORD_CLASSES.map((wordClass) => {
                      const active = selection.type === 'pos' && selection.wordClass === wordClass;
                      return (
                        <li key={wordClass}>
                          <button
                            type="button"
                            className={cn('lex-child', active && 'is-active')}
                            data-pos={wordClass}
                            aria-current={active ? 'page' : undefined}
                            title={POS_HINTS[wordClass]}
                            onClick={() => chooseSelection({ type: 'pos', wordClass })}
                          >
                            <span className="lex-child__dot lex-child__dot--gold" aria-hidden="true" />
                            <span className="lex-child__label">{wordClass}</span>
                            <span className="lex-child__count num">{posCounts[wordClass] ?? 0}</span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </div>
          </nav>
          <p className="lex-tree__foot">七库分藏 · 极性只给动作、神态、外貌、场景四库；情感、心理、意象按类目定性，不标极性。</p>
        </aside>

        <section className="lex-main" aria-label="词条列表" onContextMenu={handleBlankContextMenu}>
          <div
            className="lex-detail"
            style={{ '--seal-color': info.color, '--seal-soft': info.soft } as CSSProperties}
          >
            <nav className="lex-crumbs" aria-label="当前位置">
              <button type="button" className="lex-crumbs__link" onClick={() => chooseSelection({ type: 'all' })}>
                全部词条
              </button>
              {selection.type !== 'all' && (
                <>
                  <span className="lex-crumbs__sep" aria-hidden="true">
                    /
                  </span>
                  {selection.type === 'category' && (
                    <span className="lex-crumbs__current" aria-current="page">
                      {info.title}
                    </span>
                  )}
                  {selection.type === 'tag' && (
                    <>
                      <button
                        type="button"
                        className="lex-crumbs__link"
                        onClick={() => chooseSelection({ type: 'category', category: selection.category })}
                      >
                        {CATEGORY_MAP[selection.category].label}
                      </button>
                      <span className="lex-crumbs__sep" aria-hidden="true">
                        /
                      </span>
                      <span className="lex-crumbs__current" aria-current="page">
                        {selection.tag}
                      </span>
                    </>
                  )}
                  {selection.type === 'composite' && (
                    <>
                      <button
                        type="button"
                        className="lex-crumbs__link"
                        onClick={() => chooseSelection({ type: 'category', category: 'action' })}
                      >
                        {CATEGORY_MAP.action.label}
                      </button>
                      <span className="lex-crumbs__sep" aria-hidden="true">
                        /
                      </span>
                      <span className="lex-crumbs__current" aria-current="page">
                        复合动作
                      </span>
                    </>
                  )}
                  {selection.type === 'pos' && (
                    <>
                      <span className="lex-crumbs__muted">词性分类</span>
                      <span className="lex-crumbs__sep" aria-hidden="true">
                        /
                      </span>
                      <span className="lex-crumbs__current" aria-current="page">
                        {selection.wordClass}
                      </span>
                    </>
                  )}
                </>
              )}
            </nav>
            <div className="lex-detail__head">
              <div className="lex-detail__lead">
                <div className="lex-detail__eyebrow">{info.eyebrow}</div>
                <div className="lex-detail__titlerow">
                  <h2 className="lex-detail__title">{info.title}</h2>
                  <span className="lex-detail__count">
                    <b className="num">{ordered.length}</b> 条
                  </span>
                </div>
                <p className="lex-detail__desc">{info.description}</p>
              </div>
              <span className="lex-seal" aria-hidden="true">
                {info.seal}
              </span>
            </div>
          </div>

          <div className="lex-toolbar-wrap">
            <div className="lex-toolbar card" role="search" aria-label="搜索、筛选与排序">
              <div className="lex-toolbar__row">
                <label className="lex-search">
                  <Search size={15} className="lex-search__icon" aria-hidden="true" />
                  <input
                    id="lex-search"
                    ref={searchInputRef}
                    type="search"
                    className="lex-search__input"
                    placeholder="搜索词语、备注、标签或例句…"
                    aria-label="搜索词条"
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                  />
                  {query !== '' && (
                    <IconButton
                      label="清空搜索"
                      className="lex-search__clear"
                      onClick={() => {
                        setQuery('');
                        requestAnimationFrame(() => searchInputRef.current?.focus());
                      }}
                    >
                      <X size={14} aria-hidden="true" />
                    </IconButton>
                  )}
                </label>
                <label className="lex-selectfold" htmlFor="lex-sort">
                  <span className="lex-selectfold__label">
                    <ArrowUpDown size={12} aria-hidden="true" />
                    排序
                  </span>
                  <select
                    id="lex-sort"
                    className="select select--sm lex-selectfold__control"
                    aria-label="排序方式"
                    value={sort}
                    onChange={(event) => setSort(event.target.value as SortKey)}
                  >
                    {SORT_OPTIONS.map((option) => (
                      <option key={option.key} value={option.key}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="lex-selectfold" htmlFor="lex-group">
                  <span className="lex-selectfold__label">
                    <Layers size={12} aria-hidden="true" />
                    分组
                  </span>
                  <select
                    id="lex-group"
                    className="select select--sm lex-selectfold__control"
                    aria-label="分组方式"
                    value={effectiveGroupBy}
                    onChange={(event) => setGroupBy(event.target.value as GroupBy)}
                  >
                    {availableGroupOptions.map((option) => (
                      <option key={option.key} value={option.key}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="lex-toolbar__row lex-toolbar__row--split">
                <div className="lex-seg lex-seg--polarity" role="group" aria-label="按极性筛选">
                  <button
                    type="button"
                    className={cn('lex-seg__btn', polarityFilter === 'all' && 'is-active')}
                    data-pol="all"
                    aria-pressed={polarityFilter === 'all'}
                    onClick={() => setPolarityFilter('all')}
                  >
                    <span className="lex-seg__label">全部极性</span>
                    <span className="lex-seg__count num">{filterCounts.all}</span>
                  </button>
                  {POLARITIES.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={cn('lex-seg__btn', polarityFilter === item.key && 'is-active')}
                      data-pol={item.key}
                      aria-pressed={polarityFilter === item.key}
                      title={`${item.label} · ${item.description}`}
                      onClick={() => setPolarityFilter(item.key)}
                    >
                      <span className="lex-seg__dot" style={{ background: item.color }} aria-hidden="true" />
                      <span className="lex-seg__label">{item.shortLabel}</span>
                      <span className="lex-seg__count num">{filterCounts[item.key] ?? 0}</span>
                    </button>
                  ))}
                  <button
                    type="button"
                    className={cn('lex-seg__btn', polarityFilter === 'none' && 'is-active')}
                    data-pol="none"
                    aria-pressed={polarityFilter === 'none'}
                    title="不标极性 · 情感、心理、意象三库按类目定性"
                    onClick={() => setPolarityFilter('none')}
                  >
                    <span className="lex-seg__dot" style={{ background: 'var(--muted)' }} aria-hidden="true" />
                    <span className="lex-seg__label">不标极性</span>
                    <span className="lex-seg__count num">{filterCounts.none ?? 0}</span>
                  </button>
                </div>
                <div className="lex-toolbar__tools">
                  <Button
                    variant="ghost"
                    size="sm"
                    icon={<ChevronsDown size={14} aria-hidden="true" />}
                    disabled={!canCollapseGroups}
                    onClick={collapseAllGroups}
                  >
                    收起全部分组
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    icon={<ChevronsUp size={14} aria-hidden="true" />}
                    disabled={!canExpandGroups}
                    onClick={expandAllGroups}
                  >
                    展开全部分组
                  </Button>
                </div>
              </div>
            </div>
          </div>

          <div className="lex-resultbar">
            <div className="lex-resultbar__left" aria-live="polite">
              <span className="lex-resultbar__count">
                <b className="num">{ordered.length}</b> 条可阅
              </span>
              {visibleCount < ordered.length && (
                <span
                  className="lex-resultbar__shown"
                  title="为保持页面流畅，词条分批显示；可用分组、搜索、筛选或底部的「显示更多」查看其余词条。"
                >
                  已显示 <b className="num">{visibleCount}</b> / {ordered.length} 条
                </span>
              )}
              {isFiltered && scoped.length > 0 && (
                <span className="lex-resultbar__filtered">已筛选 · 本视图共 {scoped.length} 条</span>
              )}
              {writing && (
                <span className="lex-resultbar__saving">
                  <LoaderCircle size={12} className="spin" aria-hidden="true" />
                  保存中…
                </span>
              )}
            </div>
            <span className="lex-resultbar__hint">
              <MousePointerClick size={12} aria-hidden="true" />
              右键词条可改标签、极性与语境；右键空白处可排序与分组
            </span>
          </div>

          <div className="lex-content">{content}</div>
        </section>
      </div>

      <ContextMenu
        open={!!menu && menuItems.length > 0}
        x={menu?.x ?? 0}
        y={menu?.y ?? 0}
        items={menuItems}
        onClose={closeMenu}
        minWidth={228}
      />

      <Modal
        open={formTarget !== null}
        onClose={closeForm}
        size="md"
        className="lex-form-modal"
        title={formTarget?.mode === 'edit' ? '编辑词条' : '添加词条'}
        subtitle={
          formTarget?.mode === 'edit'
            ? '修改保存后立即生效，并写入本地词库。'
            : '新词条立即保存；若不在当前筛选内，会自动切到对应分类、清空搜索、极性与多维筛选。'
        }
        icon={formTarget?.mode === 'edit' ? <Pencil size={18} aria-hidden="true" /> : <Plus size={18} aria-hidden="true" />}
        footer={
          <>
            <Button variant="ghost" onClick={closeForm} disabled={savingForm}>
              取消
            </Button>
            <Button
              type="submit"
              form="lex-entry-form"
              variant="primary"
              loading={savingForm}
              icon={
                formTarget?.mode === 'edit' ? (
                  <Pencil size={15} aria-hidden="true" />
                ) : (
                  <Plus size={15} aria-hidden="true" />
                )
              }
            >
              {formTarget?.mode === 'edit' ? '保存修改' : '添加词条'}
            </Button>
          </>
        }
      >
        <form id="lex-entry-form" className="lex-form" noValidate onSubmit={submitEntryForm}>
          {formError && (
            <div className="lex-form__alert" role="alert">
              {formError}
            </div>
          )}

          <FormField
            label="词语"
            htmlFor="lex-form-word"
            required
            error={formErrors.word}
            hint={`最多 ${MAX_WORD} 个字符；同一词库下不可重名。`}
          >
            <input
              id="lex-form-word"
              className="input"
              type="text"
              autoComplete="off"
              placeholder="例如：惴惴不安"
              data-autofocus
              value={form.word}
              aria-invalid={formErrors.word ? true : undefined}
              onChange={(event) => updateForm({ word: event.target.value })}
            />
          </FormField>

          <fieldset className="lex-form__fieldset">
            <legend className="form-field__label lex-form__legend">
              所属词库
              <span className="form-field__required" aria-hidden="true">
                {' '}
                *
              </span>
            </legend>
            <div className="lex-form__cats">
              {CATEGORIES.map((meta) => {
                const active = form.category === meta.key;
                return (
                  <label
                    key={meta.key}
                    className={cn('lex-catpick', active && 'is-active')}
                    style={{ '--pick-accent': meta.color, '--pick-soft': meta.soft } as CSSProperties}
                    title={meta.description}
                  >
                    <input
                      type="radio"
                      name="lex-form-category"
                      className="lex-visually-hidden"
                      value={meta.key}
                      checked={active}
                      onChange={() => changeFormCategory(meta.key)}
                    />
                    <span className="lex-catpick__icon" aria-hidden="true">
                      {CATEGORY_ICONS[meta.key]}
                    </span>
                    <span className="lex-catpick__text">
                      <span className="lex-catpick__label">{meta.label}</span>
                      <span className="lex-catpick__english">{meta.english}</span>
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          <FormField
            label={formMeta.tagLabel}
            htmlFor="lex-form-tag"
            required
            error={formErrors.tag}
            hint={formTagHint || `请选择${formMeta.tagLabel}（${CATEGORY_TAG_OPTIONS[form.category].length} 个选项）。`}
          >
            <select
              id="lex-form-tag"
              className="select"
              value={form.tag}
              aria-invalid={formErrors.tag ? true : undefined}
              onChange={(event) => updateForm({ tag: event.target.value })}
            >
              {CATEGORY_TAG_OPTIONS[form.category].map((tag) => (
                <option key={tag} value={tag}>
                  {tag}
                </option>
              ))}
            </select>
          </FormField>

          <div className="lex-form__row">
            <fieldset className="lex-form__fieldset">
              <legend className="form-field__label lex-form__legend">
                极性
                {formBearing && (
                  <span className="form-field__required" aria-hidden="true">
                    {' '}
                    *
                  </span>
                )}
              </legend>
              {formBearing ? (
                <>
                  <div className="lex-form__chips" role="radiogroup" aria-label="极性">
                    {POLARITIES.map((item) => {
                      const active = form.polarity === item.key;
                      return (
                        <label
                          key={item.key}
                          className={cn('lex-radiochip', active && 'is-active')}
                          style={{ '--pick-accent': item.color, '--pick-soft': item.soft } as CSSProperties}
                          title={item.description}
                        >
                          <input
                            type="radio"
                            id={`lex-form-polarity-${item.key}`}
                            name="lex-form-polarity"
                            className="lex-visually-hidden"
                            value={item.key}
                            checked={active}
                            onChange={() => updateForm({ polarity: item.key })}
                          />
                          <span
                            className="lex-radiochip__dot"
                            style={{ background: item.color }}
                            aria-hidden="true"
                          />
                          {item.label}
                        </label>
                      );
                    })}
                  </div>
                  {formErrors.polarity && (
                    <div className="form-field__error" role="alert">
                      {formErrors.polarity}
                    </div>
                  )}
                </>
              ) : (
                <p className="lex-form__polarhint">
                  本库不标极性——{formMeta.label}由类目定性，不参与五级极性统计。
                </p>
              )}
            </fieldset>

            <fieldset className="lex-form__fieldset">
              <legend className="form-field__label lex-form__legend">
                词性
                <span className="form-field__required" aria-hidden="true">
                  {' '}
                  *
                </span>
              </legend>
              <div className="lex-form__chips" role="radiogroup" aria-label="词性">
                {WORD_CLASSES.map((wordClass) => {
                  const active = form.wordClass === wordClass;
                  return (
                    <label
                      key={wordClass}
                      className={cn('lex-radiochip', 'lex-radiochip--plain', active && 'is-active')}
                      title={POS_HINTS[wordClass]}
                    >
                      <input
                        type="radio"
                        name="lex-form-wordclass"
                        className="lex-visually-hidden"
                        value={wordClass}
                        checked={active}
                        onChange={() => updateForm({ wordClass })}
                      />
                      <span className="lex-radiochip__dot" style={{ background: 'var(--gold)' }} aria-hidden="true" />
                      {wordClass}
                    </label>
                  );
                })}
              </div>
            </fieldset>
          </div>

          {form.category === 'action' && (
            <label className={cn('lex-form__check', form.compositeAction && 'is-checked')}>
              <input
                id="lex-form-composite"
                type="checkbox"
                checked={form.compositeAction}
                onChange={(event) => updateForm({ compositeAction: event.target.checked })}
              />
              <span className="lex-form__checktext">
                <span className="lex-form__checktitle">复合动作</span>
                <span className="lex-form__checkhint">
                  由多个身体部位协同完成的连贯动作；勾选后会进入动作库的「复合动作」筛选，并在卡片上显示复合动作标记。
                </span>
              </span>
            </label>
          )}

          {isSpeechForm && (
            <FormField
              label="言语行为"
              htmlFor="lex-form-speech"
              hint="仅动作与神态表情两库可设：疑问 / 肯定 / 否定 / 感叹；不标记请保留「无」。"
            >
              <select
                id="lex-form-speech"
                className="select"
                value={form.speechAct}
                onChange={(event) => updateForm({ speechAct: event.target.value as SpeechAct | '' })}
              >
                <option value="">无</option>
                {SPEECH_ACTS.map((act) => (
                  <option key={act} value={act}>
                    {act}
                  </option>
                ))}
              </select>
            </FormField>
          )}

          <div className="lex-form__subcard">
            <label className={cn('lex-form__check', form.contextSensitive && 'is-checked')}>
              <input
                id="lex-form-context"
                type="checkbox"
                checked={form.contextSensitive}
                onChange={(event) => {
                  const checked = event.target.checked;
                  updateForm({ contextSensitive: checked });
                  if (!checked) setFormErrors((prev) => ({ ...prev, contextPositive: undefined, contextNegative: undefined }));
                }}
              />
              <span className="lex-form__checktext">
                <span className="lex-form__checktitle">语境敏感</span>
                <span className="lex-form__checkhint">
                  同一个词在不同语境中偏正 / 偏负时勾选，并各写一句例句（每句最多 {MAX_EXAMPLE} 个字符）；统计时仍按上面所选极性计入。
                </span>
              </span>
            </label>
            {form.contextSensitive && (
              <div className="lex-form__examples">
                <FormField
                  label={
                    <span className="lex-form__notelabel">
                      偏正例句
                      <span className="lex-form__counter num">
                        {charCount(form.contextPositive.trim())}/{MAX_EXAMPLE}
                      </span>
                    </span>
                  }
                  htmlFor="lex-form-context-positive"
                  error={formErrors.contextPositive}
                >
                  <textarea
                    id="lex-form-context-positive"
                    className="textarea lex-form__textarea lex-form__textarea--short"
                    rows={2}
                    placeholder="写一句该词作偏正用法时的例句…"
                    value={form.contextPositive}
                    aria-invalid={formErrors.contextPositive ? true : undefined}
                    onChange={(event) => updateForm({ contextPositive: event.target.value })}
                  />
                </FormField>
                <FormField
                  label={
                    <span className="lex-form__notelabel">
                      偏负例句
                      <span className="lex-form__counter num">
                        {charCount(form.contextNegative.trim())}/{MAX_EXAMPLE}
                      </span>
                    </span>
                  }
                  htmlFor="lex-form-context-negative"
                  error={formErrors.contextNegative}
                >
                  <textarea
                    id="lex-form-context-negative"
                    className="textarea lex-form__textarea lex-form__textarea--short"
                    rows={2}
                    placeholder="写一句该词作偏负用法时的例句…"
                    value={form.contextNegative}
                    aria-invalid={formErrors.contextNegative ? true : undefined}
                    onChange={(event) => updateForm({ contextNegative: event.target.value })}
                  />
                </FormField>
              </div>
            )}
          </div>

          <FormField
            label={
              <span className="lex-form__notelabel">
                备注
                <span className="lex-form__counter num">
                  {charCount(form.note.trim())}/{MAX_NOTE}
                </span>
              </span>
            }
            htmlFor="lex-form-note"
            error={formErrors.note}
            hint={`补充语义或用法，展示在自拟词条卡片底部；最多 ${MAX_NOTE} 个字符。`}
          >
            <textarea
              id="lex-form-note"
              className="textarea lex-form__textarea"
              rows={3}
              placeholder="可选：用法或语感…"
              value={form.note}
              aria-invalid={formErrors.note ? true : undefined}
              onChange={(event) => updateForm({ note: event.target.value })}
            />
          </FormField>
        </form>
      </Modal>

      <Modal
        open={quick !== null}
        onClose={closeQuick}
        size="md"
        className="lex-quick-modal"
        title={quickModalTitle}
        subtitle={quickModalSubtitle}
        icon={quick ? QUICK_ICONS[quick.kind] : undefined}
        footer={
          <>
            {quick?.kind === 'context' && quickEntry?.contextSensitive && (
              <Button
                variant="ghost"
                className="lex-quick__unset"
                onClick={quickUnsetContext}
                disabled={savingQuick}
                icon={<X size={14} aria-hidden="true" />}
              >
                取消语境敏感
              </Button>
            )}
            <Button variant="ghost" onClick={closeQuick} disabled={savingQuick}>
              取消
            </Button>
            <Button
              variant="primary"
              onClick={submitQuick}
              loading={savingQuick}
              icon={<Pencil size={14} aria-hidden="true" />}
            >
              保存修改
            </Button>
          </>
        }
      >
        {quick && quickEntry && (
          <div className="lex-quick">
            <div className="lex-quick__context">
              <span className="lex-quick__word">{quickEntry.word}</span>
              <span className="lex-quick__cat">{CATEGORY_MAP[quickEntry.category].label}</span>
              {quick.kind === 'tag' && (
                <span className="lex-quick__now">
                  当前标签：<b>{entryTag(quickEntry) || '未标注'}</b>
                </span>
              )}
              {quick.kind === 'pos' && (
                <span className="lex-quick__now">
                  当前词性：<b>{quickEntry.wordClass}</b>
                </span>
              )}
              {quick.kind === 'polarity' && (
                <span className="lex-quick__now">
                  当前极性：<b>{quickEntry.polarity ? POLARITY_MAP[quickEntry.polarity].label : '未标注'}</b>
                </span>
              )}
              {quick.kind === 'speech' && (
                <span className="lex-quick__now">
                  当前言语行为：<b>{quickEntry.speechAct ?? '无'}</b>
                </span>
              )}
              {quick.kind === 'context' && (
                <span className="lex-quick__now">
                  语境敏感 · 偏正 / 偏负双例句
                </span>
              )}
            </div>
            {quickError && (
              <div className="lex-quick__alert" role="alert">
                {quickError}
              </div>
            )}
            {quick.kind === 'context' ? (
              <div className="lex-quick__examples">
                <FormField
                  label={
                    <span className="lex-form__notelabel">
                      偏正例句
                      <span className="lex-form__counter num">
                        {charCount(quick.positive.trim())}/{MAX_EXAMPLE}
                      </span>
                    </span>
                  }
                  htmlFor="lex-quick-positive"
                  error={quickErrors.positive}
                  hint="一句能体现偏正面语境 / 用法的完整例句。"
                >
                  <textarea
                    id="lex-quick-positive"
                    className="textarea lex-form__textarea lex-form__textarea--short"
                    rows={2}
                    data-autofocus
                    placeholder="例如：他难得露出这样温和的神色。"
                    value={quick.positive}
                    aria-invalid={quickErrors.positive ? true : undefined}
                    onChange={(event) => updateQuick({ positive: event.target.value })}
                  />
                </FormField>
                <FormField
                  label={
                    <span className="lex-form__notelabel">
                      偏负例句
                      <span className="lex-form__counter num">
                        {charCount(quick.negative.trim())}/{MAX_EXAMPLE}
                      </span>
                    </span>
                  }
                  htmlFor="lex-quick-negative"
                  error={quickErrors.negative}
                  hint="一句能体现偏负面语境 / 用法的完整例句。"
                >
                  <textarea
                    id="lex-quick-negative"
                    className="textarea lex-form__textarea lex-form__textarea--short"
                    rows={2}
                    placeholder="例如：那道目光落下来，让人后背发凉。"
                    value={quick.negative}
                    aria-invalid={quickErrors.negative ? true : undefined}
                    onChange={(event) => updateQuick({ negative: event.target.value })}
                  />
                </FormField>
              </div>
            ) : (
              <>
                {quickErrors.value && (
                  <div className="form-field__error" role="alert">
                    {quickErrors.value}
                  </div>
                )}
                <div className="lex-picks" role="radiogroup" aria-label={QUICK_TITLES[quick.kind]}>
                  {quickOptions.map((option) => {
                    const checked = quick.value === option.value;
                    return (
                      <label
                        key={option.value || '__none__'}
                        className={cn('lex-pick', checked && 'is-active')}
                        style={option.color ? ({ '--pick-accent': option.color } as CSSProperties) : undefined}
                        title={option.hint}
                      >
                        <input
                          type="radio"
                          name={`lex-quick-${quick.kind}`}
                          className="lex-visually-hidden"
                          value={option.value}
                          checked={checked}
                          data-autofocus={checked ? '' : undefined}
                          onChange={() => updateQuick({ value: option.value })}
                        />
                        <span
                          className={cn('lex-pick__dot', !option.color && 'lex-pick__dot--gold')}
                          style={option.color ? { background: option.color } : undefined}
                          aria-hidden="true"
                        />
                        <span className="lex-pick__text">
                          <span className="lex-pick__label">{option.label}</span>
                          {option.hint && <span className="lex-pick__hint">{option.hint}</span>}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={restoreOpen}
        title="恢复内置词库？"
        tone="danger"
        confirmLabel="恢复内置"
        cancelLabel="先不恢复"
        loading={restoring}
        icon={<RotateCcw size={20} aria-hidden="true" />}
        onConfirm={confirmRestore}
        onCancel={() => {
          if (!restoring) setRestoreOpen(false);
        }}
        description={
          <div className="lex-restore">
            <p>
              恢复后，7 大词库的内置词条会全部回到初始版本（不少于 1600 条）；当前 {customCount} 条自拟词条，以及对内置词条所做的全部修改都会被清除。
            </p>
            <p>此操作不可撤销。若只是想撤回个别改动，请先取消；单个词条的删除可在提示条里点「撤销」找回。</p>
          </div>
        }
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        title="删除词条？"
        tone="danger"
        confirmLabel="确认删除"
        cancelLabel="取消"
        loading={deleting}
        icon={<Trash2 size={20} aria-hidden="true" />}
        onConfirm={() => {
          void confirmDelete();
        }}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null);
        }}
        description={
          deleteTarget ? (
            <div className="lex-delete-confirm">
              <p>
                确定要删除「<b>{deleteTarget.word}</b>」吗？删除后 15 秒内，可点提示条上的「撤销」恢复原位置。
              </p>
              <p>若只是标签或例句填错，请取消后从词条的「⋯」菜单选择编辑。</p>
            </div>
          ) : null
        }
      />
    </div>
  );
}
