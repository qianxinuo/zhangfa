import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
  type MouseEvent,
} from 'react';
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Feather,
  Info,
  Lock,
  MessagesSquare,
  Plus,
  ScrollText,
  ShieldCheck,
  Type,
  Upload,
  UserRoundPlus,
  X,
} from 'lucide-react';
import {
  Button,
  Chip,
  ContextMenu,
  EmptyState,
  IconButton,
  Switch,
  type ContextMenuItem,
} from '../components/ui';
import { useApp } from '../lib/app-context';
import { ELEMENTS, SENTIMENT_MAP, TOGGLEABLE_ELEMENTS, VIEW_META } from '../lib/constants';
import type {
  Character,
  ElementKey,
  ElementShares,
  PolarityBucket,
  PolarityGroupRequirement,
  PolarityRequirement,
  PolarityTargets,
  Project,
  ProjectRules,
  RepetitionRequirement,
  SentenceDiversityRequirement,
  Sentiment,
  SentimentRequirement,
} from '../lib/types';
import { clamp, cn, countChineseChars, uid } from '../lib/utils';
import './workbench.css';

/* ------------------------------------------------------------------ */
/* Constants                                                           */
/* ------------------------------------------------------------------ */

const NAME_MAX = 12;
const TITLE_MAX = 60;
const CHAPTER_MAX = 40;
const IMPORT_MAX_BYTES = 2 * 1024 * 1024;
const ELEMENT_GRANT = 10;

type ToggleKey = Exclude<ElementKey, 'dialogue'>;
type NamePosition = ProjectRules['namePosition'];

const NAME_POSITIONS: { value: NamePosition; label: string }[] = [
  { value: 'before', label: '句前' },
  { value: 'after', label: '句后' },
];

const CHAPTER_HEADING_PATTERN =
  /^(?:第\s*[0-9０-９零〇一二三四五六七八九十百千两]+\s*[章节回卷部篇集幕]|序章|序幕|楔子|引子|终章|尾声|后记|番外)(?:[\s·•—–\-：:、，,.].*)?$/;

const TITLE_BLOCKING_PATTERN = /[。！？!?…；;，,、“”"'「」『』《》]/;

type SentimentKey = Sentiment;

/** Display order for the sentiment-mix rows: positive, neutral, negative. */
const SENTIMENT_ROWS: SentimentKey[] = ['positive', 'neutral', 'negative'];
const SENTIMENT_MIN_TARGET = 5;
const SENTIMENT_DEFAULT_TARGETS: Record<SentimentKey, number> = {
  positive: 25,
  neutral: 55,
  negative: 20,
};

const SHARE_LIMIT_MIN = 5;
const SHARE_LIMIT_MAX = 50;
const SHARE_LIMIT_DEFAULT = 25;
const COUNT_LIMIT_MIN = 5;
const COUNT_LIMIT_MAX = 100;
const COUNT_LIMIT_DEFAULT = 10;

/* ------------------------------------------------------------------ */
/* Share arithmetic — integer shares that always add up to 100         */
/* ------------------------------------------------------------------ */

function createZeroShares(): ElementShares {
  return { dialogue: 0, narration: 0, action: 0, modality: 0, scene: 0 };
}

function allTogglesOff(): Project['toggles'] {
  return { narration: false, action: false, modality: false, scene: false };
}

function isToggleEnabled(toggles: Project['toggles'], key: ElementKey): boolean {
  return key !== 'dialogue' && toggles[key];
}

function sharesAreEqual(a: ElementShares, b: ElementShares): boolean {
  return (
    a.dialogue === b.dialogue &&
    a.narration === b.narration &&
    a.action === b.action &&
    a.modality === b.modality &&
    a.scene === b.scene
  );
}

function togglesAreEqual(a: Project['toggles'], b: Project['toggles']): boolean {
  return (
    a.narration === b.narration &&
    a.action === b.action &&
    a.modality === b.modality &&
    a.scene === b.scene
  );
}

interface WeightedKey {
  key: ElementKey;
  weight: number;
}

/**
 * Split an integer total across keys by weight using the largest-remainder
 * method. Every returned share is an integer and their sum is exactly `total`.
 */
function distributeInteger(total: number, items: WeightedKey[]): ElementShares {
  const result = createZeroShares();
  if (items.length === 0) return result;

  const safeTotal = Math.max(0, Math.round(total));
  const weights = items.map((item) => Math.max(0, item.weight));
  const weightSum = weights.reduce((sum, weight) => sum + weight, 0);

  if (weightSum <= 0) {
    const base = Math.floor(safeTotal / items.length);
    const extra = safeTotal - base * items.length;
    items.forEach((item, index) => {
      result[item.key] = base + (index < extra ? 1 : 0);
    });
    return result;
  }

  const exact = weights.map((weight) => (safeTotal * weight) / weightSum);
  const values = exact.map((value) => Math.floor(value));
  const remaining = safeTotal - values.reduce((sum, value) => sum + value, 0);

  const order = items
    .map((_, index) => index)
    .sort((a, b) => {
      const fractionDiff = exact[b] - Math.floor(exact[b]) - (exact[a] - Math.floor(exact[a]));
      return fractionDiff !== 0 ? fractionDiff : a - b;
    });

  for (let i = 0; i < remaining; i += 1) {
    values[order[i % order.length]] += 1;
  }

  items.forEach((item, index) => {
    result[item.key] = values[index];
  });
  return result;
}

/** Project any share snapshot onto a valid 100-point plan for the given state. */
function normalizeShares(
  raw: ElementShares,
  toggles: Project['toggles'],
  pureDialogue: boolean,
): ElementShares {
  if (pureDialogue) {
    const onlyDialogue = createZeroShares();
    onlyDialogue.dialogue = 100;
    return onlyDialogue;
  }

  const active = TOGGLEABLE_ELEMENTS.filter((key) => key !== 'dialogue' && toggles[key]);
  if (active.length === 0) {
    const onlyDialogue = createZeroShares();
    onlyDialogue.dialogue = 100;
    return onlyDialogue;
  }

  return distributeInteger(100, [
    { key: 'dialogue', weight: Math.max(0, raw.dialogue) },
    ...active.map((key) => ({ key, weight: Math.max(0, raw[key]) })),
  ]);
}

/**
 * Turn an element on or off. Turning off hands its share to dialogue; turning
 * on takes up to 10 points from dialogue first, then the rest proportionally
 * from the other enabled elements.
 */
function transitionToggleElement(project: Project, key: ElementKey, enabled: boolean): Project {
  if (project.rules.pureDialogue || key === 'dialogue') return project;
  if (project.toggles[key] === enabled) return project;

  const current = normalizeShares(project.shares, project.toggles, false);
  const nextToggles: Project['toggles'] = { ...project.toggles };
  nextToggles[key] = enabled;
  const next: ElementShares = { ...current };

  if (!enabled) {
    next.dialogue = current.dialogue + current[key];
    next[key] = 0;
    return { ...project, toggles: nextToggles, shares: normalizeShares(next, nextToggles, false) };
  }

  const fromDialogue = Math.min(ELEMENT_GRANT, current.dialogue);
  next.dialogue = current.dialogue - fromDialogue;
  let need = ELEMENT_GRANT - fromDialogue;

  const donors = TOGGLEABLE_ELEMENTS.filter(
    (donor) => donor !== 'dialogue' && donor !== key && nextToggles[donor] && current[donor] > 0,
  );

  if (need > 0 && donors.length > 0) {
    const take = distributeInteger(
      need,
      donors.map((donor) => ({ key: donor, weight: current[donor] })),
    );
    let taken = 0;
    donors.forEach((donor) => {
      const amount = Math.min(current[donor], take[donor]);
      next[donor] = current[donor] - amount;
      taken += amount;
    });
    need -= taken;
  }

  next[key] = ELEMENT_GRANT - need;
  return { ...project, toggles: nextToggles, shares: normalizeShares(next, nextToggles, false) };
}

/**
 * Move one slider. Dialogue takes what is asked and splits the rest across the
 * other enabled elements; any other element may grow only up to the points not
 * already held by its enabled peers, with dialogue absorbing the remainder.
 */
function transitionShare(project: Project, key: ElementKey, value: number): Project {
  if (project.rules.pureDialogue) return project;

  const current = normalizeShares(project.shares, project.toggles, false);
  const target = clamp(Math.round(value), 0, 100);

  if (key === 'dialogue') {
    const active = TOGGLEABLE_ELEMENTS.filter((k) => k !== 'dialogue' && project.toggles[k]);
    if (active.length === 0) return project;

    const next = distributeInteger(
      100 - target,
      active.map((k) => ({ key: k, weight: Math.max(current[k], 1) })),
    );
    next.dialogue = target;
    return { ...project, shares: next };
  }

  if (!project.toggles[key]) return project;

  const otherActive = TOGGLEABLE_ELEMENTS.filter(
    (k) => k !== 'dialogue' && k !== key && project.toggles[k],
  );
  const othersSum = otherActive.reduce((sum, k) => sum + current[k], 0);
  const maxForKey = Math.max(0, 100 - othersSum);
  const nextTarget = clamp(target, 0, maxForKey);

  const next: ElementShares = { ...current };
  next[key] = nextTarget;
  next.dialogue = 100 - othersSum - nextTarget;
  return { ...project, shares: normalizeShares(next, project.toggles, false) };
}

/**
 * Pure dialogue keeps all non-dialogue elements off, in both directions.
 * It also rests the attachment rules: pure dialogue only allows names and
 * speech verbs in the attribution zone, so an action/adjective requirement
 * would be impossible to satisfy at the same time.
 */
function transitionPureDialogue(
  project: Project,
  enabled: boolean,
  restoreAttach: Pick<Project['rules'], 'attachAction' | 'attachAdjective'> | null = null,
): Project {
  if (project.rules.pureDialogue === enabled) return project;

  const onlyDialogue = createZeroShares();
  onlyDialogue.dialogue = 100;

  return {
    ...project,
    toggles: allTogglesOff(),
    shares: onlyDialogue,
    rules: {
      ...project.rules,
      pureDialogue: enabled,
      attachAction: enabled
        ? false
        : restoreAttach
          ? restoreAttach.attachAction
          : project.rules.attachAction,
      attachAdjective: enabled
        ? false
        : restoreAttach
          ? restoreAttach.attachAdjective
          : project.rules.attachAdjective,
    },
  };
}

/* ------------------------------------------------------------------ */
/* Sentiment mix — enabled targets are integers >= 5 and add up to 100 */
/* ------------------------------------------------------------------ */

function createDefaultSentimentRequirement(): SentimentRequirement {
  return {
    enabled: { positive: true, neutral: true, negative: true },
    targets: { ...SENTIMENT_DEFAULT_TARGETS },
  };
}

function sentimentRequirementsEqual(
  a: SentimentRequirement | undefined | null,
  b: SentimentRequirement | undefined | null,
): boolean {
  if (!a || !b) return a === b;
  return SENTIMENT_ROWS.every(
    (key) => a.enabled[key] === b.enabled[key] && a.targets[key] === b.targets[key],
  );
}

function isFiniteInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && Math.trunc(value) === value;
}

/**
 * Split `total` across `keys` proportionally to `weights`, as integers with a
 * floor of SENTIMENT_MIN_TARGET each. The floor is honoured first; any surplus
 * or shortfall is then settled so the result still sums to `total` exactly.
 */
function allocateSentimentTargets(
  total: number,
  keys: SentimentKey[],
  weights: Record<SentimentKey, number>,
): Record<SentimentKey, number> {
  const result: Record<SentimentKey, number> = { positive: 0, neutral: 0, negative: 0 };
  const count = keys.length;
  if (count === 0) return result;

  const safeTotal = Math.max(SENTIMENT_MIN_TARGET * count, Math.round(total));
  const weightSum = keys.reduce((sum, key) => sum + Math.max(0, weights[key] || 0), 0);
  const share = keys.map((key) =>
    weightSum > 0
      ? (safeTotal * Math.max(0, weights[key] || 0)) / weightSum
      : safeTotal / count,
  );
  const values = share.map((value) => Math.max(SENTIMENT_MIN_TARGET, Math.floor(value)));

  let sum = values.reduce((acc, value) => acc + value, 0);
  if (sum < safeTotal) {
    // Hand out the leftover points to the largest remainders first.
    const order = keys
      .map((_, index) => index)
      .sort((a, b) => {
        const diff = share[b] - Math.floor(share[b]) - (share[a] - Math.floor(share[a]));
        return diff !== 0 ? diff : a - b;
      });
    let cursor = 0;
    while (sum < safeTotal) {
      values[order[cursor % count]] += 1;
      cursor += 1;
      sum += 1;
    }
  } else if (sum > safeTotal) {
    // The floor pushed the total over: trim the largest shares, never below 5.
    let surplus = sum - safeTotal;
    while (surplus > 0) {
      let largest = -1;
      for (let index = 0; index < count; index += 1) {
        if (
          values[index] > SENTIMENT_MIN_TARGET &&
          (largest === -1 || values[index] > values[largest])
        ) {
          largest = index;
        }
      }
      if (largest === -1) break;
      values[largest] -= 1;
      surplus -= 1;
    }
  }

  keys.forEach((key, index) => {
    result[key] = values[index];
  });
  return result;
}

/**
 * Project any stored sentiment requirement onto the contract: neutral always
 * on, every enabled target an integer >= 5, disabled targets 0, summing to 100.
 * Returns the same reference when the snapshot is already valid.
 */
function normalizeSentimentRequirement(
  raw: SentimentRequirement | undefined | null,
): SentimentRequirement {
  if (!raw || typeof raw !== 'object' || !raw.enabled || !raw.targets) {
    return createDefaultSentimentRequirement();
  }

  const enabled: Record<SentimentKey, boolean> = {
    positive: raw.enabled.positive === true,
    neutral: true,
    negative: raw.enabled.negative === true,
  };
  const activeKeys = SENTIMENT_ROWS.filter((key) => enabled[key]);
  const rawTargets = raw.targets as Partial<Record<SentimentKey, number>>;
  const valid =
    raw.enabled.neutral === true &&
    SENTIMENT_ROWS.every((key) => {
      const value = rawTargets[key];
      if (!enabled[key]) return value === 0;
      return isFiniteInteger(value) && value >= SENTIMENT_MIN_TARGET;
    }) &&
    activeKeys.reduce((sum, key) => sum + (rawTargets[key] as number), 0) === 100;

  if (valid) return raw;

  const weights: Record<SentimentKey, number> = { positive: 0, neutral: 0, negative: 0 };
  activeKeys.forEach((key) => {
    const value = rawTargets[key];
    weights[key] = isFiniteInteger(value) && value > 0 ? value : SENTIMENT_DEFAULT_TARGETS[key];
  });
  return { enabled, targets: allocateSentimentTargets(100, activeKeys, weights) };
}

/**
 * Turn positive/negative on or off. The neutral slice is never removable.
 * Switching one on grants its default share and rescales the others; switching
 * one off redistributes its share across the remaining enabled rows.
 */
function transitionSentimentEnabled(
  project: Project,
  key: SentimentKey,
  enabled: boolean,
): Project {
  if (key === 'neutral') return project;
  const current = normalizeSentimentRequirement(project.sentimentRequirement);
  if (current.enabled[key] === enabled) return project;

  const nextEnabled = { ...current.enabled, [key]: enabled };
  const activeKeys = SENTIMENT_ROWS.filter((k) => nextEnabled[k]);
  let targets: Record<SentimentKey, number>;

  if (enabled) {
    const others = activeKeys.filter((k) => k !== key);
    const grant = Math.min(
      SENTIMENT_DEFAULT_TARGETS[key],
      100 - SENTIMENT_MIN_TARGET * others.length,
    );
    targets = { ...current.targets, ...allocateSentimentTargets(100 - grant, others, current.targets) };
    targets[key] = grant;
  } else {
    targets = { positive: 0, neutral: 0, negative: 0 };
    targets[key] = 0;
    Object.assign(targets, allocateSentimentTargets(100, activeKeys, current.targets));
  }

  return { ...project, sentimentRequirement: { enabled: nextEnabled, targets } };
}

/**
 * Move one target slider. Its value is clamped so every other enabled row can
 * keep at least 5 points; the peers absorb the rest in proportion.
 */
function transitionSentimentTarget(project: Project, key: SentimentKey, value: number): Project {
  const current = normalizeSentimentRequirement(project.sentimentRequirement);
  if (!current.enabled[key]) return project;

  const activeKeys = SENTIMENT_ROWS.filter((k) => current.enabled[k]);
  const others = activeKeys.filter((k) => k !== key);
  if (others.length === 0) return project;

  const maxForKey = 100 - SENTIMENT_MIN_TARGET * others.length;
  const requested = Number.isFinite(value) ? value : current.targets[key];
  const nextTarget = clamp(Math.round(requested), SENTIMENT_MIN_TARGET, maxForKey);
  if (nextTarget === current.targets[key]) return project;

  const weights: Record<SentimentKey, number> = { positive: 0, neutral: 0, negative: 0 };
  others.forEach((k) => {
    weights[k] = Math.max(current.targets[k], 1);
  });
  const targets = { ...current.targets, ...allocateSentimentTargets(100 - nextTarget, others, weights) };
  targets[key] = nextTarget;
  return { ...project, sentimentRequirement: { enabled: current.enabled, targets } };
}

/* ------------------------------------------------------------------ */
/* Polarity tendencies: characters & scenes                            */
/* ------------------------------------------------------------------ */

type PolarityGroupKey = keyof PolarityRequirement;

const POLARITY_BUCKETS: PolarityBucket[] = ['positive', 'neutral', 'negative'];

const POLARITY_GROUP_META: {
  key: PolarityGroupKey;
  title: string;
  ariaPrefix: string;
  desc: string;
}[] = [
  {
    key: 'character',
    title: '角色倾向',
    ariaPrefix: '角色',
    desc: '按每个角色分别汇总正、中、负三桶；关闭后不做达标判定，仍展示统计与倾向。',
  },
  {
    key: 'scene',
    title: '场景倾向',
    ariaPrefix: '场景',
    desc: '按每个场景片段分别汇总正、中、负三桶；关闭后不做达标判定，仍展示统计与倾向。',
  },
];

const POLARITY_DEFAULTS: PolarityRequirement = {
  character: { enabled: true, targets: { positive: 35, neutral: 20, negative: 45 } },
  scene: { enabled: true, targets: { positive: 20, neutral: 20, negative: 60 } },
};

/**
 * Split `total` across `buckets` in proportion to `weights`, rounding with the
 * largest-remainder method (ties favour the earlier bucket). When every weight
 * is zero the total is split evenly — e.g. 100 → 34 / 33 / 33.
 */
function allocatePolarityRemainder(
  total: number,
  buckets: PolarityBucket[],
  weights: PolarityTargets,
): PolarityTargets {
  const result: PolarityTargets = { positive: 0, neutral: 0, negative: 0 };
  const count = buckets.length;
  if (count === 0 || total <= 0) return result;

  const safeWeights = buckets.map((bucket) => {
    const weight = weights[bucket];
    return Number.isFinite(weight) ? Math.max(0, weight) : 0;
  });
  const weightSum = safeWeights.reduce((sum, weight) => sum + weight, 0);
  const exact = safeWeights.map((weight) =>
    weightSum > 0 ? (total * weight) / weightSum : total / count,
  );
  const values = exact.map((value) => Math.floor(value));
  let remainder = total - values.reduce((sum, value) => sum + value, 0);
  const order = buckets
    .map((_, index) => index)
    .sort((a, b) => {
      const diff = exact[b] - values[b] - (exact[a] - values[a]);
      return diff !== 0 ? diff : a - b;
    });
  let cursor = 0;
  while (remainder > 0) {
    values[order[cursor % count]] += 1;
    cursor += 1;
    remainder -= 1;
  }
  buckets.forEach((bucket, index) => {
    result[bucket] = values[index];
  });
  return result;
}

function polarityTargetsEqual(
  a: PolarityTargets | undefined | null,
  b: PolarityTargets | undefined | null,
): boolean {
  if (!a || !b) return a === b;
  return a.positive === b.positive && a.neutral === b.neutral && a.negative === b.negative;
}

function polarityGroupEqual(
  a: PolarityGroupRequirement | undefined | null,
  b: PolarityGroupRequirement | undefined | null,
): boolean {
  if (!a || !b) return a === b;
  return a.enabled === b.enabled && polarityTargetsEqual(a.targets, b.targets);
}

function polarityRequirementsEqual(
  a: PolarityRequirement | undefined | null,
  b: PolarityRequirement | undefined | null,
): boolean {
  if (!a || !b) return a === b;
  return polarityGroupEqual(a.character, b.character) && polarityGroupEqual(a.scene, b.scene);
}

/**
 * Project a stored polarity requirement onto the contract: both groups present,
 * every target an integer 0–100 summing to 100 (34 / 33 / 33 when all zero).
 * Missing pieces fall back to the documented defaults. Returns the same
 * reference when the snapshot is already valid.
 */
function normalizePolarityRequirement(
  raw: PolarityRequirement | undefined | null,
): PolarityRequirement {
  const build = (group: PolarityGroupKey): PolarityGroupRequirement => {
    const fallback = POLARITY_DEFAULTS[group];
    const source =
      raw && typeof raw === 'object' && raw[group] && typeof raw[group] === 'object'
        ? raw[group]
        : null;
    const enabled = source && typeof source.enabled === 'boolean' ? source.enabled : fallback.enabled;
    const rawTargets =
      source && source.targets && typeof source.targets === 'object'
        ? (source.targets as Partial<Record<PolarityBucket, unknown>>)
        : null;
    const weights: PolarityTargets = { ...fallback.targets };
    let valid = rawTargets !== null;
    POLARITY_BUCKETS.forEach((bucket) => {
      const value = rawTargets?.[bucket];
      if (isFiniteInteger(value) && value >= 0 && value <= 100) {
        weights[bucket] = value;
      } else {
        weights[bucket] = fallback.targets[bucket];
        valid = false;
      }
    });
    const sum = weights.positive + weights.neutral + weights.negative;
    const targets =
      valid && sum === 100
        ? weights
        : allocatePolarityRemainder(100, POLARITY_BUCKETS, weights);
    return { enabled, targets };
  };

  const built: PolarityRequirement = { character: build('character'), scene: build('scene') };
  return polarityRequirementsEqual(raw, built) ? (raw as PolarityRequirement) : built;
}

function transitionPolarityEnabled(
  project: Project,
  group: PolarityGroupKey,
  enabled: boolean,
): Project {
  const current = normalizePolarityRequirement(project.polarityRequirement);
  if (current[group].enabled === enabled) return project;
  return {
    ...project,
    polarityRequirement: { ...current, [group]: { ...current[group], enabled } },
  };
}

/**
 * Move one target slider to `value`. The other two buckets absorb the rest in
 * proportion to their current targets (evenly when both are zero), so the
 * three always total 100.
 */
function transitionPolarityTarget(
  project: Project,
  group: PolarityGroupKey,
  bucket: PolarityBucket,
  value: number,
): Project {
  const current = normalizePolarityRequirement(project.polarityRequirement);
  const requirement = current[group];
  if (!requirement.enabled) return project;

  const requested = Number.isFinite(value) ? value : requirement.targets[bucket];
  const nextValue = clamp(Math.round(requested), 0, 100);
  if (nextValue === requirement.targets[bucket]) return project;

  const others = POLARITY_BUCKETS.filter((key) => key !== bucket);
  const targets: PolarityTargets = {
    ...requirement.targets,
    ...allocatePolarityRemainder(100 - nextValue, others, requirement.targets),
    [bucket]: nextValue,
  };
  return {
    ...project,
    polarityRequirement: { ...current, [group]: { ...requirement, targets } },
  };
}

/**
 * Repair one character's own target set: three integers 0–100 summing to 100.
 * Missing or broken pieces inherit the group targets (the v3 default), and a
 * non-100 total is redistributed with the largest-remainder method.
 */
function normalizeCharacterTargets(
  raw: PolarityTargets | undefined | null,
  fallback: PolarityTargets,
): PolarityTargets {
  const source =
    raw && typeof raw === 'object'
      ? (raw as Partial<Record<PolarityBucket, unknown>>)
      : null;
  const weights: PolarityTargets = { ...fallback };
  let valid = source !== null;
  POLARITY_BUCKETS.forEach((bucket) => {
    const value = source?.[bucket];
    if (isFiniteInteger(value) && value >= 0 && value <= 100) {
      weights[bucket] = value;
    } else {
      weights[bucket] = fallback[bucket];
      valid = false;
    }
  });
  const sum = weights.positive + weights.neutral + weights.negative;
  return valid && sum === 100
    ? weights
    : allocatePolarityRemainder(100, POLARITY_BUCKETS, weights);
}

/**
 * Bring the stored cast onto the v4 contract: every character owns a
 * `polarityEnabled` flag (default on) and three targets summing to 100 (a new
 * character inherits the group targets). Returns the same reference when the
 * list is already valid, so mount-time normalisation can skip a write.
 */
function normalizeCharacters(
  characters: Character[],
  fallbackTargets: PolarityTargets,
): Character[] {
  let changed = false;
  const next = characters.map((character) => {
    const enabled =
      typeof character.polarityEnabled === 'boolean' ? character.polarityEnabled : true;
    const targets = normalizeCharacterTargets(character.polarityTargets, fallbackTargets);
    if (
      character.polarityEnabled === enabled &&
      polarityTargetsEqual(character.polarityTargets, targets)
    ) {
      return character;
    }
    changed = true;
    return { ...character, polarityEnabled: enabled, polarityTargets: targets };
  });
  return changed ? next : characters;
}

function transitionCharacterPolarityEnabled(
  project: Project,
  characterId: string,
  enabled: boolean,
): Project {
  const current = normalizePolarityRequirement(project.polarityRequirement);
  const characters = normalizeCharacters(project.characters, current.character.targets);
  let changed = false;
  const next = characters.map((character) => {
    if (character.id !== characterId || character.polarityEnabled === enabled) return character;
    changed = true;
    return { ...character, polarityEnabled: enabled };
  });
  if (!changed) return project;
  return {
    ...project,
    characters: next,
    // The v4 bench judges each character on its own switch; keep the legacy
    // group flag on for compatibility with v3 readers.
    polarityRequirement: {
      ...current,
      character: { ...current.character, enabled: true },
    },
  };
}

/**
 * Move one bucket of a single character's targets; the other two absorb the
 * rest in proportion, exactly like the scene sliders, so the total stays 100.
 */
function transitionCharacterPolarityTarget(
  project: Project,
  characterId: string,
  bucket: PolarityBucket,
  value: number,
): Project {
  const fallback = normalizePolarityRequirement(project.polarityRequirement).character.targets;
  const characters = normalizeCharacters(project.characters, fallback);
  const index = characters.findIndex((character) => character.id === characterId);
  if (index < 0) return project;
  const character = characters[index];
  if (character.polarityEnabled === false) return project;
  const targets = character.polarityTargets as PolarityTargets;
  const requested = Number.isFinite(value) ? value : targets[bucket];
  const nextValue = clamp(Math.round(requested), 0, 100);
  if (nextValue === targets[bucket]) return project;

  const others = POLARITY_BUCKETS.filter((key) => key !== bucket);
  const nextTargets: PolarityTargets = {
    ...targets,
    ...allocatePolarityRemainder(100 - nextValue, others, targets),
    [bucket]: nextValue,
  };
  const next = characters.slice();
  next[index] = { ...character, polarityTargets: nextTargets };
  return { ...project, characters: next };
}

/* ------------------------------------------------------------------ */
/* Sentence diversity                                                  */
/* ------------------------------------------------------------------ */

const DIVERSITY_WINDOW_MIN = 3;
const DIVERSITY_WINDOW_MAX = 20;
const DIVERSITY_REPEAT_MIN = 1;
const DIVERSITY_REPEAT_MAX = 10;
const SENTENCE_DIVERSITY_DEFAULT: SentenceDiversityRequirement = {
  enabled: true,
  windowSize: 5,
  maxRepeat: 2,
};

function sentenceDiversityEqual(
  a: SentenceDiversityRequirement | undefined | null,
  b: SentenceDiversityRequirement | undefined | null,
): boolean {
  if (!a || !b) return a === b;
  return a.enabled === b.enabled && a.windowSize === b.windowSize && a.maxRepeat === b.maxRepeat;
}

/**
 * Repair a stored sentence-diversity requirement: window 3–20, cap 1–10 and
 * never above the window. Missing pieces default to on / 5 / 2. Returns the
 * same reference when already valid.
 */
function normalizeSentenceDiversity(
  raw: SentenceDiversityRequirement | undefined | null,
): SentenceDiversityRequirement {
  if (!raw || typeof raw !== 'object') return { ...SENTENCE_DIVERSITY_DEFAULT };

  const enabled = typeof raw.enabled === 'boolean' ? raw.enabled : SENTENCE_DIVERSITY_DEFAULT.enabled;
  const windowSize = isFiniteInteger(raw.windowSize)
    ? clamp(raw.windowSize, DIVERSITY_WINDOW_MIN, DIVERSITY_WINDOW_MAX)
    : SENTENCE_DIVERSITY_DEFAULT.windowSize;
  // Keep one slot of the window free: a run that fills the whole window is
  // always a repeat, so the cap tops out at windowSize - 1.
  const repeatBound = Math.min(DIVERSITY_REPEAT_MAX, windowSize - 1);
  const maxRepeat = isFiniteInteger(raw.maxRepeat)
    ? clamp(raw.maxRepeat, DIVERSITY_REPEAT_MIN, repeatBound)
    : Math.min(SENTENCE_DIVERSITY_DEFAULT.maxRepeat, repeatBound);

  if (raw.enabled === enabled && raw.windowSize === windowSize && raw.maxRepeat === maxRepeat) {
    return raw;
  }
  return { enabled, windowSize, maxRepeat };
}

function transitionSentenceDiversityEnabled(project: Project, enabled: boolean): Project {
  const current = normalizeSentenceDiversity(project.sentenceDiversity);
  if (current.enabled === enabled) return project;
  return { ...project, sentenceDiversity: { ...current, enabled } };
}

/** Shrinking the window also pulls the repeat cap down to stay below it. */
function transitionSentenceDiversityWindow(project: Project, value: number): Project {
  if (!Number.isFinite(value)) return project;
  const current = normalizeSentenceDiversity(project.sentenceDiversity);
  const windowSize = clamp(Math.round(value), DIVERSITY_WINDOW_MIN, DIVERSITY_WINDOW_MAX);
  const maxRepeat = Math.min(current.maxRepeat, windowSize - 1);
  if (windowSize === current.windowSize && maxRepeat === current.maxRepeat) return project;
  return { ...project, sentenceDiversity: { ...current, windowSize, maxRepeat } };
}

function transitionSentenceDiversityMaxRepeat(project: Project, value: number): Project {
  if (!Number.isFinite(value)) return project;
  const current = normalizeSentenceDiversity(project.sentenceDiversity);
  const repeatBound = Math.min(DIVERSITY_REPEAT_MAX, current.windowSize - 1);
  const maxRepeat = clamp(Math.round(value), DIVERSITY_REPEAT_MIN, repeatBound);
  if (maxRepeat === current.maxRepeat) return project;
  return { ...project, sentenceDiversity: { ...current, maxRepeat } };
}

/* ------------------------------------------------------------------ */
/* Word repetition limits                                              */
/* ------------------------------------------------------------------ */

function sanitizeLimit(value: unknown, fallback: number, min: number, max: number): number {
  const num =
    typeof value === 'number'
      ? value
      : typeof value === 'string' && value.trim() !== ''
        ? Number(value)
        : NaN;
  if (!Number.isFinite(num)) return fallback;
  return clamp(Math.round(num), min, max);
}

function repetitionEqual(
  a: RepetitionRequirement | undefined | null,
  b: RepetitionRequirement | undefined | null,
): boolean {
  if (!a || !b) return a === b;
  return (
    a.shareEnabled === b.shareEnabled &&
    a.shareLimit === b.shareLimit &&
    a.countEnabled === b.countEnabled &&
    a.countLimit === b.countLimit
  );
}

/**
 * Repair a stored repetition requirement: missing flags default to on, limits
 * are integers in range. Returns the same reference when already valid.
 */
function normalizeRepetition(
  raw: RepetitionRequirement | undefined | null,
): RepetitionRequirement {
  if (!raw || typeof raw !== 'object') {
    return {
      shareEnabled: true,
      shareLimit: SHARE_LIMIT_DEFAULT,
      countEnabled: true,
      countLimit: COUNT_LIMIT_DEFAULT,
    };
  }

  const shareEnabled =
    typeof raw.shareEnabled === 'boolean' ? raw.shareEnabled : true;
  const countEnabled =
    typeof raw.countEnabled === 'boolean' ? raw.countEnabled : true;
  const shareLimit = sanitizeLimit(
    raw.shareLimit,
    SHARE_LIMIT_DEFAULT,
    SHARE_LIMIT_MIN,
    SHARE_LIMIT_MAX,
  );
  const countLimit = sanitizeLimit(
    raw.countLimit,
    COUNT_LIMIT_DEFAULT,
    COUNT_LIMIT_MIN,
    COUNT_LIMIT_MAX,
  );

  if (
    raw.shareEnabled === shareEnabled &&
    raw.countEnabled === countEnabled &&
    raw.shareLimit === shareLimit &&
    raw.countLimit === countLimit
  ) {
    return raw;
  }
  return { shareEnabled, shareLimit, countEnabled, countLimit };
}

/* ------------------------------------------------------------------ */
/* Local helpers — errors, names, .txt import                          */
/* ------------------------------------------------------------------ */

function describeError(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim()) return error.message.trim();
  if (typeof error === 'string' && error.trim()) return error.trim();
  return fallback;
}

function clipText(text: string, max: number): string {
  return Array.from(text).slice(0, max).join('');
}

function stripExtension(filename: string): string {
  return filename.replace(/\.[^.\\/]+$/, '').trim();
}

function isChapterHeading(line: string): boolean {
  if (!line || line.length > CHAPTER_MAX) return false;
  return CHAPTER_HEADING_PATTERN.test(line);
}

function looksLikeTitle(line: string): boolean {
  return line.length > 0 && line.length <= 30 && !TITLE_BLOCKING_PATTERN.test(line);
}

interface ImportedManuscript {
  title: string;
  chapterLabel: string;
  article: string;
  chapterDetected: boolean;
}

/**
 * Read a plain-text manuscript. The filename is the default title; when the
 * opening lines carry a chapter heading (optionally preceded by a short title
 * line) those lines are lifted into the title and chapter fields.
 */
function parseImportedManuscript(rawText: string, filename: string): ImportedManuscript {
  const normalized = rawText.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
  const lines = normalized.split('\n');

  let cursor = 0;
  while (cursor < lines.length && lines[cursor].trim() === '') cursor += 1;

  let chapterLabel = '';
  let headingTitle = '';
  let chapterDetected = false;

  const firstLine = cursor < lines.length ? lines[cursor].trim() : '';
  if (isChapterHeading(firstLine)) {
    chapterLabel = clipText(firstLine, CHAPTER_MAX);
    chapterDetected = true;
    cursor += 1;
  } else if (looksLikeTitle(firstLine)) {
    let next = cursor + 1;
    while (next < lines.length && lines[next].trim() === '') next += 1;
    const nextLine = next < lines.length ? lines[next].trim() : '';
    if (isChapterHeading(nextLine)) {
      headingTitle = clipText(firstLine, TITLE_MAX);
      chapterLabel = clipText(nextLine, CHAPTER_MAX);
      chapterDetected = true;
      cursor = next + 1;
    }
  }

  const fallbackTitle = stripExtension(filename);
  const title = clipText(headingTitle || fallbackTitle || '未命名文稿', TITLE_MAX);

  let article = lines.slice(cursor).join('\n').replace(/^\n+/, '').replace(/\n+$/, '');
  // A file that only carries a title/chapter line should not wipe the draft.
  if (!article.trim()) article = normalized.trim();

  return { title, chapterLabel, article, chapterDetected };
}

async function readManuscriptFile(file: File): Promise<string> {
  const buffer = await file.arrayBuffer();

  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(buffer);
  } catch {
    try {
      return new TextDecoder('gb18030').decode(buffer);
    } catch {
      return new TextDecoder('utf-8').decode(buffer);
    }
  }
}

/* ------------------------------------------------------------------ */
/* Page                                                                */
/* ------------------------------------------------------------------ */

export default function Workbench() {
  const { project, updateProject, runCheck, loadDemo, toast } = useApp();

  const [adding, setAdding] = useState(false);
  const [charDraft, setCharDraft] = useState('');
  const [charError, setCharError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);
  const [checking, setChecking] = useState(false);
  const [countDraft, setCountDraft] = useState(() =>
    String(normalizeRepetition(project.repetition).countLimit),
  );
  const [characterMenu, setCharacterMenu] = useState<{
    characterId: string;
    x: number;
    y: number;
  } | null>(null);

  const articleRef = useRef<HTMLTextAreaElement>(null);
  const addInputRef = useRef<HTMLInputElement>(null);
  const addToggleRef = useRef<HTMLButtonElement>(null);
  const checkButtonRef = useRef<HTMLButtonElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const checkingRef = useRef(false);
  const attachBeforePureRef = useRef<{
    attachAction: boolean;
    attachAdjective: boolean;
  } | null>(null);

  const pureDialogue = project.rules.pureDialogue;
  const nameTag = project.rules.nameTag;
  const namePosition = project.rules.namePosition;
  const attachAction = project.rules.attachAction;
  const attachAdjective = project.rules.attachAdjective;
  const allowInformal = project.rules.allowInformal === true;

  const formBusy = checking || demoLoading || importing;
  const effectiveToggles = pureDialogue ? allTogglesOff() : project.toggles;

  const shares = useMemo(
    () => normalizeShares(project.shares, project.toggles, pureDialogue),
    [project.shares, project.toggles, pureDialogue],
  );

  const sentimentRequirement = useMemo(
    () => normalizeSentimentRequirement(project.sentimentRequirement),
    [project.sentimentRequirement],
  );
  const repetition = useMemo(
    () => normalizeRepetition(project.repetition),
    [project.repetition],
  );
  const polarityRequirement = useMemo(
    () => normalizePolarityRequirement(project.polarityRequirement),
    [project.polarityRequirement],
  );
  const sentenceDiversity = useMemo(
    () => normalizeSentenceDiversity(project.sentenceDiversity),
    [project.sentenceDiversity],
  );
  const diversityRepeatBound = Math.min(DIVERSITY_REPEAT_MAX, sentenceDiversity.windowSize - 1);
  const contextAiEnabled = project.analysisOptions?.contextAi === true;

  const sentimentActiveKeys = SENTIMENT_ROWS.filter((key) => sentimentRequirement.enabled[key]);
  const sentimentActiveCount = sentimentActiveKeys.length;
  const sentimentMaxTarget =
    sentimentActiveCount <= 1 ? 100 : 100 - SENTIMENT_MIN_TARGET * (sentimentActiveCount - 1);
  const sentimentTotal = SENTIMENT_ROWS.reduce(
    (sum, key) => sum + (sentimentRequirement.enabled[key] ? sentimentRequirement.targets[key] : 0),
    0,
  );

  const activeOtherKeys = TOGGLEABLE_ELEMENTS.filter((key) => isToggleEnabled(effectiveToggles, key));
  const displayCharacters = useMemo(
    () => project.characters.filter((character) => character.name.trim().length > 0),
    [project.characters],
  );

  const hasArticle = project.article.trim().length > 0;
  const hasCharacter = displayCharacters.length > 0;
  const ready = hasArticle && hasCharacter;

  const wordCount = useMemo(() => countChineseChars(project.article), [project.article]);
  const paragraphCount = useMemo(
    () => project.article.split(/\r?\n/).filter((line) => line.trim().length > 0).length,
    [project.article],
  );

  const totalShare = ELEMENTS.reduce((sum, element) => sum + shares[element.key], 0);
  const sampleName = displayCharacters[0]?.name.trim() || '角色';
  const beforeSample = `${sampleName}说：“潮声近了。”`;
  const afterSample = `“潮声近了。”${sampleName}说。`;

  /**
   * Keep the persisted project consistent with what the bench shows: a 100
   * total, pure-dialogue consistency, and resting attachment rules while
   * pure dialogue is on. This also repairs older or hand-edited projects.
   */
  useEffect(() => {
    if (
      project.rules.pureDialogue &&
      (project.rules.attachAction || project.rules.attachAdjective) &&
      attachBeforePureRef.current === null
    ) {
      attachBeforePureRef.current = {
        attachAction: project.rules.attachAction,
        attachAdjective: project.rules.attachAdjective,
      };
    }
    updateProject((prev) => {
      const pure = prev.rules.pureDialogue;
      const toggles = pure ? allTogglesOff() : prev.toggles;
      const normalized = normalizeShares(prev.shares, toggles, pure);
      const rules =
        pure && (prev.rules.attachAction || prev.rules.attachAdjective)
          ? { ...prev.rules, attachAction: false, attachAdjective: false }
          : prev.rules;
      const sentiment = normalizeSentimentRequirement(prev.sentimentRequirement);
      const rep = normalizeRepetition(prev.repetition);
      const basePolarity = normalizePolarityRequirement(prev.polarityRequirement);
      const characters = normalizeCharacters(
        Array.isArray(prev.characters) ? prev.characters : [],
        basePolarity.character.targets,
      );
      // v4 judges each character on its own switch; the legacy group flag is
      // kept on whenever the cast is non-empty so v3-era readers stay happy.
      const polarity: PolarityRequirement =
        characters.length > 0 && !basePolarity.character.enabled
          ? { ...basePolarity, character: { ...basePolarity.character, enabled: true } }
          : basePolarity;
      const diversity = normalizeSentenceDiversity(prev.sentenceDiversity);
      if (
        rules === prev.rules &&
        togglesAreEqual(prev.toggles, toggles) &&
        sharesAreEqual(prev.shares, normalized) &&
        sentimentRequirementsEqual(prev.sentimentRequirement, sentiment) &&
        repetitionEqual(prev.repetition, rep) &&
        polarityRequirementsEqual(prev.polarityRequirement, polarity) &&
        characters === prev.characters &&
        sentenceDiversityEqual(prev.sentenceDiversity, diversity)
      ) {
        return prev;
      }
      return {
        ...prev,
        characters,
        toggles,
        shares: normalized,
        rules,
        sentimentRequirement: sentiment,
        repetition: rep,
        polarityRequirement: polarity,
        sentenceDiversity: diversity,
      };
    });
  }, [project, updateProject]);

  // A context menu pinned to a character should not drift away on scroll.
  useEffect(() => {
    if (!characterMenu) return undefined;
    const closeMenu = () => setCharacterMenu(null);
    window.addEventListener('scroll', closeMenu, true);
    return () => window.removeEventListener('scroll', closeMenu, true);
  }, [characterMenu]);

  // Keep the numeric draft in step with the stored limit (slider, reset, load…).
  useEffect(() => {
    setCountDraft(String(repetition.countLimit));
  }, [repetition.countLimit]);

  // Move focus into the inline character field whenever it opens.
  useEffect(() => {
    if (!adding) return undefined;
    const frame = window.requestAnimationFrame(() => addInputRef.current?.focus());
    return () => window.cancelAnimationFrame(frame);
  }, [adding]);

  /* ----------------------------- editors ---------------------------- */

  const handleTitleChange = (event: ChangeEvent<HTMLInputElement>) => {
    const { value } = event.target;
    updateProject((prev) => (prev.title === value ? prev : { ...prev, title: value }));
  };

  const handleChapterChange = (event: ChangeEvent<HTMLInputElement>) => {
    const { value } = event.target;
    updateProject((prev) => (prev.chapterLabel === value ? prev : { ...prev, chapterLabel: value }));
  };

  const handleArticleChange = (event: ChangeEvent<HTMLTextAreaElement>) => {
    const { value } = event.target;
    updateProject((prev) => (prev.article === value ? prev : { ...prev, article: value }));
  };

  /* --------------------------- characters --------------------------- */

  const openAddCharacter = () => {
    setAdding(true);
    setCharError(null);
  };

  const closeAddCharacter = () => {
    setAdding(false);
    setCharDraft('');
    setCharError(null);
    window.requestAnimationFrame(() => addToggleRef.current?.focus());
  };

  const handleToggleAddCharacter = () => {
    if (adding) {
      closeAddCharacter();
      return;
    }
    openAddCharacter();
  };

  const submitCharacter = () => {
    const name = charDraft.trim();

    if (!name) {
      setCharError('角色名不能为空。');
      addInputRef.current?.focus();
      return;
    }
    if (Array.from(name).length > NAME_MAX) {
      setCharError(`角色名最多 ${NAME_MAX} 个字。`);
      addInputRef.current?.focus();
      return;
    }

    const lowerName = name.toLocaleLowerCase();
    if (project.characters.some((character) => character.name.trim().toLocaleLowerCase() === lowerName)) {
      setCharError(`「${name}」已在名单里了。`);
      addInputRef.current?.focus();
      return;
    }

    updateProject((prev) => {
      if (
        prev.characters.some(
          (character) => character.name.trim().toLocaleLowerCase() === lowerName,
        )
      ) {
        return prev;
      }
      return {
        ...prev,
        characters: [
          ...prev.characters,
          {
            id: uid('char'),
            name,
            polarityEnabled: true,
            // A new character starts from the legacy group targets.
            polarityTargets: {
              ...normalizePolarityRequirement(prev.polarityRequirement).character.targets,
            },
          },
        ],
      };
    });

    setCharDraft('');
    setCharError(null);
    addInputRef.current?.focus();
  };

  const handleAddCharacterSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submitCharacter();
  };

  const handleRemoveCharacter = (id: string) => {
    updateProject((prev) => ({
      ...prev,
      characters: prev.characters.filter((character) => character.id !== id),
    }));
  };

  /* ------------------------- element shares ------------------------- */

  const handleToggleElement = (key: ElementKey, enabled: boolean) => {
    updateProject((prev) => transitionToggleElement(prev, key, enabled));
  };

  const handleShareInput = (key: ElementKey, value: number) => {
    updateProject((prev) => transitionShare(prev, key, value));
  };

  const handlePureDialogueChange = (enabled: boolean) => {
    if (enabled === pureDialogue) return;
    if (enabled) {
      // Remember attachment preferences so leaving pure dialogue is non-destructive.
      attachBeforePureRef.current = {
        attachAction: project.rules.attachAction,
        attachAdjective: project.rules.attachAdjective,
      };
      updateProject((prev) => transitionPureDialogue(prev, true));
      return;
    }
    const restoreAttach = attachBeforePureRef.current;
    attachBeforePureRef.current = null;
    updateProject((prev) => transitionPureDialogue(prev, false, restoreAttach));
  };

  /* ---------------------------- rules ------------------------------- */

  const handleNameTagChange = (enabled: boolean) => {
    updateProject((prev) => ({ ...prev, rules: { ...prev.rules, nameTag: enabled } }));
  };

  const handleNamePositionChange = (position: NamePosition) => {
    updateProject((prev) =>
      prev.rules.nameTag
        ? { ...prev, rules: { ...prev.rules, namePosition: position } }
        : prev,
    );
  };

  const handleAttachChange = (
    field: 'attachAction' | 'attachAdjective',
    enabled: boolean,
  ) => {
    updateProject((prev) => {
      if (!prev.rules.nameTag || prev.rules.pureDialogue) return prev;
      return field === 'attachAction'
        ? { ...prev, rules: { ...prev.rules, attachAction: enabled } }
        : { ...prev, rules: { ...prev.rules, attachAdjective: enabled } };
    });
  };

  const handleAllowInformalChange = (enabled: boolean) => {
    updateProject((prev) => ({ ...prev, rules: { ...prev.rules, allowInformal: enabled } }));
  };

  /* ------------------------ sentiment requirement ------------------- */

  const handleSentimentToggle = (key: SentimentKey, enabled: boolean) => {
    if (key === 'neutral') return;
    updateProject((prev) => transitionSentimentEnabled(prev, key, enabled));
  };

  const handleSentimentTarget = (key: SentimentKey, value: number) => {
    updateProject((prev) => transitionSentimentTarget(prev, key, value));
  };

  /* ------------------------ polarity / diversity -------------------- */

  const handlePolarityToggle = (group: PolarityGroupKey, enabled: boolean) => {
    updateProject((prev) => transitionPolarityEnabled(prev, group, enabled));
  };

  const handlePolarityTarget = (group: PolarityGroupKey, bucket: PolarityBucket, value: number) => {
    updateProject((prev) => transitionPolarityTarget(prev, group, bucket, value));
  };

  const handleCharacterPolarityToggle = (characterId: string, enabled: boolean) => {
    updateProject((prev) => transitionCharacterPolarityEnabled(prev, characterId, enabled));
  };

  const handleCharacterPolarityTarget = (
    characterId: string,
    bucket: PolarityBucket,
    value: number,
  ) => {
    updateProject((prev) => transitionCharacterPolarityTarget(prev, characterId, bucket, value));
  };

  const openCharacterMenu = (event: MouseEvent<HTMLLIElement>, character: Character) => {
    event.preventDefault();
    setCharacterMenu({ characterId: character.id, x: event.clientX, y: event.clientY });
  };

  const closeCharacterMenu = () => {
    setCharacterMenu(null);
  };

  const handleCharacterMenuToggle = (character: Character) => {
    const nextEnabled = character.polarityEnabled === false;
    updateProject((prev) => transitionCharacterPolarityEnabled(prev, character.id, nextEnabled));
    toast(
      nextEnabled
        ? `已开启「${character.name}」的倾向判定，03 角色与场景倾向已同步。`
        : `已关闭「${character.name}」的倾向判定：仍展示统计与倾向，不做达标判定。`,
    );
  };

  const handleDiversityToggle = (enabled: boolean) => {
    updateProject((prev) => transitionSentenceDiversityEnabled(prev, enabled));
  };

  const handleDiversityWindow = (value: number) => {
    updateProject((prev) => transitionSentenceDiversityWindow(prev, value));
  };

  const handleDiversityMaxRepeat = (value: number) => {
    updateProject((prev) => transitionSentenceDiversityMaxRepeat(prev, value));
  };

  const handleContextAiToggle = (enabled: boolean) => {
    updateProject((prev) => ({
      ...prev,
      analysisOptions: {
        ...(prev.analysisOptions ?? { contextAi: false }),
        contextAi: enabled,
      },
    }));
    toast(
      enabled
        ? '已开启「AI 语境分析」：审校时会给出本地规则候选，只作提示，不改工作台的基础数值极性。'
        : '已关闭「AI 语境分析」：审校只使用词库的基础极性。',
    );
  };

  const menuCharacter = characterMenu
    ? displayCharacters.find((character) => character.id === characterMenu.characterId)
    : undefined;
  const characterMenuItems: ContextMenuItem[] = menuCharacter
    ? [
        {
          key: 'polarity',
          label: `倾向判定：${menuCharacter.name}`,
          icon: <ShieldCheck size={15} />,
          hint: '开启/关闭此角色的倾向判定',
          checked: menuCharacter.polarityEnabled !== false,
          onClick: () => handleCharacterMenuToggle(menuCharacter),
        },
      ]
    : [];

  /* -------------------------- word repetition ----------------------- */

  const handleRepetitionToggle = (
    field: 'shareEnabled' | 'countEnabled',
    enabled: boolean,
  ) => {
    updateProject((prev) => {
      const current = normalizeRepetition(prev.repetition);
      if (current[field] === enabled) return prev;
      return {
        ...prev,
        repetition:
          field === 'shareEnabled'
            ? { ...current, shareEnabled: enabled }
            : { ...current, countEnabled: enabled },
      };
    });
  };

  const handleShareLimitChange = (value: number) => {
    const nextLimit = sanitizeLimit(value, SHARE_LIMIT_DEFAULT, SHARE_LIMIT_MIN, SHARE_LIMIT_MAX);
    updateProject((prev) => {
      const current = normalizeRepetition(prev.repetition);
      if (current.shareLimit === nextLimit) return prev;
      return { ...prev, repetition: { ...current, shareLimit: nextLimit } };
    });
  };

  const applyCountLimit = (value: number) => {
    const nextLimit = sanitizeLimit(value, COUNT_LIMIT_DEFAULT, COUNT_LIMIT_MIN, COUNT_LIMIT_MAX);
    updateProject((prev) => {
      const current = normalizeRepetition(prev.repetition);
      if (current.countLimit === nextLimit) return prev;
      return { ...prev, repetition: { ...current, countLimit: nextLimit } };
    });
  };

  const commitCountDraft = () => {
    const nextLimit = sanitizeLimit(
      countDraft,
      repetition.countLimit,
      COUNT_LIMIT_MIN,
      COUNT_LIMIT_MAX,
    );
    setCountDraft(String(nextLimit));
    applyCountLimit(nextLimit);
  };

  const handleCountDraftChange = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = event.target.value;
    setCountDraft(raw);
    if (!/^\d+$/.test(raw)) return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed) || parsed < COUNT_LIMIT_MIN || parsed > COUNT_LIMIT_MAX) return;
    // Only commit a canonical in-range value while typing; out-of-range or
    // empty drafts wait for blur / Enter, where they are clamped.
    if (String(parsed) !== raw) return;
    applyCountLimit(parsed);
  };

  const handleCountKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      commitCountDraft();
    } else if (event.key === 'Escape') {
      setCountDraft(String(repetition.countLimit));
      event.currentTarget.blur();
    }
  };

  /* ----------------------- import / demo / check -------------------- */

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.currentTarget;
    const file = input.files?.[0];
    input.value = '';

    if (!file || formBusy) return;

    if (!file.name.toLocaleLowerCase().endsWith('.txt')) {
      toast('只支持导入 .txt 文本文件。', { tone: 'error' });
      return;
    }
    if (file.size > IMPORT_MAX_BYTES) {
      toast('这个文件超过 2 MB，请拆分后再导入。', { tone: 'error' });
      return;
    }

    setImporting(true);
    try {
      const rawText = await readManuscriptFile(file);
      if (!rawText.trim()) {
        toast('文件里没有可导入的文字，请检查后再试。', { tone: 'error' });
        return;
      }

      const parsed = parseImportedManuscript(rawText, file.name);
      updateProject((prev) => ({
        ...prev,
        title: parsed.title,
        chapterLabel: parsed.chapterLabel,
        article: parsed.article,
      }));

      toast(
        `已导入《${parsed.title}》，共 ${countChineseChars(parsed.article)} 字${
          parsed.chapterDetected ? `；已识别章节「${parsed.chapterLabel}」` : ''
        }。`,
        { tone: 'success' },
      );
    } catch (error) {
      toast(describeError(error, '读取文件失败，请检查文件后重试。'), { tone: 'error' });
    } finally {
      setImporting(false);
    }
  };

  const handleLoadDemo = async () => {
    if (formBusy) return;
    setDemoLoading(true);
    try {
      const loaded = await loadDemo();
      if (loaded) {
        setAdding(false);
        setCharDraft('');
        setCharError(null);
      }
    } catch (error) {
      toast(describeError(error, '示例载入失败，请稍后再试。'), { tone: 'error' });
    } finally {
      setDemoLoading(false);
    }
  };

  const handleCheck = async () => {
    if (checkingRef.current || formBusy) return;

    if (!hasArticle) {
      toast('正文还是空的，先写下这一章，再请章法审校。', { tone: 'error' });
      articleRef.current?.focus();
      return;
    }

    if (!hasCharacter) {
      toast('还差主要对话人物，先添加至少一位角色，再开始审校。', { tone: 'error' });
      if (adding) {
        window.requestAnimationFrame(() => addInputRef.current?.focus());
      } else {
        openAddCharacter();
      }
      return;
    }

    checkingRef.current = true;
    setChecking(true);
    try {
      await runCheck();
    } catch (error) {
      toast(describeError(error, '审校没有完成，请稍后再试。'), { tone: 'error' });
      window.requestAnimationFrame(() => checkButtonRef.current?.focus());
    } finally {
      checkingRef.current = false;
      setChecking(false);
    }
  };

  /* ------------------------------ render ---------------------------- */

  return (
    <div className="wb-page">
      <header className="wb-hero">
        <div className="wb-hero__intro">
          <p className="eyebrow wb-hero__eyebrow">
            <Feather size={13} strokeWidth={2} aria-hidden="true" />
            {VIEW_META.workbench.eyebrow}
          </p>
          <h1 className="wb-hero__title">
            铺纸落笔，<em>先定章法</em>
          </h1>
          <p className="wb-hero__sub">{VIEW_META.workbench.subtitle}</p>
        </div>

        <ol className="wb-steps" aria-label="审校流程">
          <li className="wb-steps__item is-current" aria-current="step">
            <span className="wb-steps__num num" aria-hidden="true">
              01
            </span>
            <span className="wb-steps__label">稿纸与规矩</span>
          </li>
          <li className="wb-steps__item">
            <span className="wb-steps__num num" aria-hidden="true">
              02
            </span>
            <span className="wb-steps__label">章法审校</span>
          </li>
          <li className="wb-steps__item">
            <span className="wb-steps__num num" aria-hidden="true">
              03
            </span>
            <span className="wb-steps__label">校阅报告</span>
          </li>
        </ol>
      </header>

      <fieldset className="wb-desk" disabled={formBusy} aria-label="稿件与审校要求">
        {/* ---------------------------- 稿纸 ---------------------------- */}
        <div className="wb-paper">
          <section className="wb-sheet" aria-label="稿纸">
            <header className="wb-sheet__bar">
              <div className="wb-sheet__folio">
                <span className="wb-sheet__seal" aria-hidden="true">
                  稿
                </span>
                <div className="wb-sheet__folio-text">
                  <span className="wb-sheet__folio-title">稿纸</span>
                  <span className="wb-sheet__folio-en" aria-hidden="true">
                    MANUSCRIPT
                  </span>
                </div>
              </div>

              <div className="wb-sheet__tools">
                <input
                  ref={fileInputRef}
                  className="sr-only"
                  type="file"
                  accept=".txt,text/plain"
                  tabIndex={-1}
                  aria-hidden="true"
                  onChange={handleFileChange}
                />
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<Upload size={15} aria-hidden="true" />}
                  loading={importing}
                  onClick={() => fileInputRef.current?.click()}
                  title="导入 .txt：文件名作标题；首行若是章节名会自动识别"
                >
                  {importing ? '读取中…' : '导入 .txt'}
                </Button>
                <span className="wb-sheet__tool-divider" aria-hidden="true" />
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<BookOpen size={15} aria-hidden="true" />}
                  loading={demoLoading}
                  onClick={handleLoadDemo}
                  title="载入示例文章会替换当前草稿与审校要求"
                >
                  {demoLoading ? '载入中…' : '载入示例'}
                </Button>
              </div>
            </header>

            <div className="wb-sheet__doc">
              <label className="sr-only" htmlFor="wb-title">
                文章标题
              </label>
              <input
                id="wb-title"
                className="wb-title"
                value={project.title}
                onChange={handleTitleChange}
                placeholder="无题"
                maxLength={TITLE_MAX}
                autoComplete="off"
                spellCheck={false}
              />

              <div className="wb-chapter">
                <label className="sr-only" htmlFor="wb-chapter-label">
                  章节名
                </label>
                <input
                  id="wb-chapter-label"
                  className="wb-chapter__input"
                  value={project.chapterLabel}
                  onChange={handleChapterChange}
                  placeholder="章节名，如「第一章 · 潮声」"
                  maxLength={CHAPTER_MAX}
                  autoComplete="off"
                  spellCheck={false}
                />
              </div>

              <div className="wb-doc-rule" aria-hidden="true" />

              <div className="wb-sheet__body">
                <label className="sr-only" htmlFor="wb-article">
                  文章正文
                </label>
                <textarea
                  id="wb-article"
                  ref={articleRef}
                  className="wb-article"
                  value={project.article}
                  onChange={handleArticleChange}
                  placeholder={
                    '在这里写下这一章的开头……\n\n写完正文，到右侧定下人物、配比与行文规矩，再点「开始审校」。'
                  }
                  spellCheck={false}
                  aria-describedby="wb-editor-note"
                />
              </div>

              <p id="wb-editor-note" className="wb-editor-note">
                <Info size={13} aria-hidden="true" />
                <span>
                  草稿与要求自动保存在本机。导入 .txt 时，文件名作标题，首行若是章节名会自动识别并移入章节栏。
                </span>
              </p>
            </div>

            <footer className="wb-sheet__foot">
              <div className="wb-sheet__meta">
                <span className="wb-meta">
                  <strong className="num">{wordCount}</strong> 字
                </span>
                <span className="wb-meta__dot" aria-hidden="true" />
                <span className="wb-meta">
                  <strong className="num">{paragraphCount}</strong> 段
                </span>
              </div>

              <div className="wb-sheet__submit">
                <span className={cn('wb-ready', !ready && 'is-pending')} aria-live="polite">
                  {ready ? (
                    <CheckCircle2 size={14} aria-hidden="true" />
                  ) : (
                    <AlertCircle size={14} aria-hidden="true" />
                  )}
                  <span>
                    {ready
                      ? '正文与人物已备齐'
                      : !hasArticle && !hasCharacter
                        ? '还差正文与主要对话人物'
                        : !hasArticle
                          ? '还差正文'
                          : '还差主要对话人物'}
                  </span>
                </span>

                <Button
                  ref={checkButtonRef}
                  variant="primary"
                  size="lg"
                  icon={<ScrollText size={17} aria-hidden="true" />}
                  loading={checking}
                  onClick={handleCheck}
                >
                  {checking ? '正在审校…' : '开始审校'}
                </Button>
              </div>
            </footer>
          </section>
        </div>

        {/* -------------------------- 审校要求 -------------------------- */}
        <aside className="wb-rules" aria-labelledby="wb-rules-title">
          <header className="wb-rules__head">
            <div className="wb-rules__heading">
              <p className="wb-rules__kicker">REQUIREMENTS</p>
              <h2 id="wb-rules-title" className="wb-rules__title">
                审校要求
              </h2>
            </div>
            <span className="wb-rules__seal" aria-hidden="true">
              规
            </span>
          </header>

          <div className="wb-rules__body">
            {/* 01 主要对话人物 */}
            <section className="wb-block" aria-labelledby="wb-block-characters">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    01
                  </span>
                  <div>
                    <h3 id="wb-block-characters" className="wb-block__title">
                      主要对话人物
                    </h3>
                    <p className="wb-block__hint">
                      这一章里开口说话的人，审校时据此核对台词归属；右键角色可开关倾向判定。
                    </p>
                  </div>
                </div>
                <div className="wb-block__tools">
                  <span className="wb-count" aria-live="polite">
                    已选 <strong className="num">{displayCharacters.length}</strong> 位
                  </span>
                  <IconButton
                    ref={addToggleRef}
                    label={adding ? '收起添加角色的输入框' : '添加主要对话人物'}
                    variant="outline"
                    size="sm"
                    className={cn('wb-add-toggle', adding && 'is-open')}
                    aria-expanded={adding}
                    aria-controls={adding ? 'wb-char-add' : undefined}
                    onClick={handleToggleAddCharacter}
                  >
                    {adding ? (
                      <X size={15} aria-hidden="true" />
                    ) : (
                      <Plus size={16} aria-hidden="true" />
                    )}
                  </IconButton>
                </div>
              </header>

              {adding && (
                <form id="wb-char-add" className="wb-char-add" onSubmit={handleAddCharacterSubmit} noValidate>
                  <div className="wb-char-add__row">
                    <div className={cn('wb-char-add__field', charError && 'is-invalid')}>
                      <UserRoundPlus size={16} aria-hidden="true" />
                      <input
                        ref={addInputRef}
                        className="wb-char-add__input"
                        value={charDraft}
                        onChange={(event) => {
                          setCharDraft(event.target.value);
                          if (charError) setCharError(null);
                        }}
                        onKeyDown={(event) => {
                          if (event.nativeEvent.isComposing) return;
                          if (event.key === 'Enter') {
                            event.preventDefault();
                            submitCharacter();
                          } else if (event.key === 'Escape') {
                            event.preventDefault();
                            closeAddCharacter();
                          }
                        }}
                        placeholder="角色名，如「林夏」"
                        maxLength={NAME_MAX}
                        aria-label="主要对话角色姓名"
                        aria-invalid={charError ? true : undefined}
                        aria-describedby="wb-char-add-hint"
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <span className="wb-char-add__counter num" aria-hidden="true">
                        {Array.from(charDraft).length}/{NAME_MAX}
                      </span>
                    </div>
                    <Button
                      type="submit"
                      variant="ink"
                      size="sm"
                      icon={<Plus size={14} aria-hidden="true" />}
                    >
                      添加
                    </Button>
                  </div>
                  <p
                    id="wb-char-add-hint"
                    className={cn('wb-char-add__hint', charError && 'is-error')}
                    role={charError ? 'alert' : undefined}
                  >
                    {charError ? (
                      <>
                        <AlertCircle size={13} aria-hidden="true" />
                        <span>{charError}</span>
                      </>
                    ) : (
                      '回车确认，Esc 取消；同一角色只需添加一次。'
                    )}
                  </p>
                </form>
              )}

              {displayCharacters.length > 0 ? (
                <ul className="wb-char-list" aria-label="主要对话人物名单">
                  {displayCharacters.map((character) => (
                    <li
                      key={character.id}
                      onContextMenu={(event) => openCharacterMenu(event, character)}
                    >
                      <Chip
                        className={cn(
                          'wb-char-chip',
                          character.polarityEnabled === false && 'is-polarity-off',
                        )}
                        tone="neutral"
                        title={`右键「${character.name}」可开关倾向判定`}
                        onRemove={() => handleRemoveCharacter(character.id)}
                        removeLabel={`移除角色「${character.name}」`}
                      >
                        <span className="wb-char-chip__mark" aria-hidden="true" />
                        {character.name}
                      </Chip>
                    </li>
                  ))}
                </ul>
              ) : !adding ? (
                <EmptyState
                  className="wb-char-empty"
                  icon={<UserRoundPlus size={22} aria-hidden="true" />}
                  title="还没有人物登场"
                  description="点右上角的「＋」，添加这一章开口说话的角色。"
                />
              ) : null}
            </section>

            {/* 02 叙事要素配比 */}
            <section className="wb-block" aria-labelledby="wb-block-elements">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    02
                  </span>
                  <div>
                    <h3 id="wb-block-elements" className="wb-block__title">
                      叙事要素配比
                    </h3>
                    <p className="wb-block__hint">从七维标签重新投影的五类笔墨，合起来是一百份。拖动滑杆，定下各自的轻重。</p>
                  </div>
                </div>
                <div className="wb-total" role="group" aria-label="配比合计">
                  <span className="wb-total__label">合计</span>
                  <strong className="wb-total__num num">
                    {totalShare}
                    <small>%</small>
                  </strong>
                </div>
              </header>

              <div className="wb-sharebar" aria-hidden="true">
                {ELEMENTS.map((element) =>
                  shares[element.key] > 0 ? (
                    <span
                      key={element.key}
                      className="wb-sharebar__seg"
                      style={{ width: `${shares[element.key]}%`, backgroundColor: element.color }}
                    />
                  ) : null,
                )}
              </div>

              <div className="wb-elements">
                {ELEMENTS.map((element) => {
                  const isDialogue = element.key === 'dialogue';
                  const enabled = isDialogue || isToggleEnabled(effectiveToggles, element.key);
                  const share = shares[element.key];
                  const otherActiveSum = activeOtherKeys.reduce(
                    (sum, activeKey) => (activeKey === element.key ? sum : sum + shares[activeKey]),
                    0,
                  );
                  const sliderMax = isDialogue ? 100 : Math.max(0, 100 - otherActiveSum);
                  const sliderValue = Math.min(share, sliderMax);
                  const sliderDisabled = isDialogue
                    ? pureDialogue || activeOtherKeys.length === 0
                    : sliderMax === 0;
                  const fillPercent =
                    sliderMax > 0 ? Math.round((sliderValue / sliderMax) * 100) : 0;
                  const lockNote = sliderDisabled
                    ? isDialogue
                      ? pureDialogue
                        ? '纯对话模式中，人物对话固定为 100%，无需调节。'
                        : '其余四类要素均已关闭，人物对话固定为 100%；开启任一要素后即可调节。'
                      : '其他要素已占满 100%，先调低其他要素，才能为它留出份额。'
                    : null;

                  return (
                    <div
                      key={element.key}
                      className={cn('wb-el', isDialogue && 'wb-el--dialogue', !enabled && 'is-off')}
                      style={
                        { '--wb-el': element.color, '--wb-el-soft': element.soft } as CSSProperties
                      }
                    >
                      <div className="wb-el__row">
                        <div className="wb-el__id">
                          <span className="wb-el__swatch" aria-hidden="true" />
                          <div className="wb-el__text">
                            <span className="wb-el__name">{element.label}</span>
                            <span className="wb-el__hint">{element.hint}</span>
                          </div>
                        </div>

                        <div className="wb-el__ops">
                          <span className={cn('wb-el__share num', !enabled && 'is-zero')}>
                            {share}
                            <small>%</small>
                          </span>
                          {isDialogue ? (
                            <span className="wb-el__lock" title="人物对话始终开启，不可关闭">
                              <Lock size={11} aria-hidden="true" />
                              始终开启
                            </span>
                          ) : (
                            <Switch
                              checked={enabled}
                              disabled={pureDialogue}
                              onChange={(next) => handleToggleElement(element.key, next)}
                              label={`${element.label}开关`}
                              size="sm"
                            />
                          )}
                        </div>
                      </div>

                      {enabled && (
                        <div className="wb-el__slider-wrap">
                          <input
                            type="range"
                            className="wb-range"
                            min={0}
                            max={sliderMax}
                            step={1}
                            value={sliderValue}
                            disabled={sliderDisabled}
                            onChange={(event) => handleShareInput(element.key, Number(event.target.value))}
                            aria-label={`${element.label}占比`}
                            aria-valuetext={`${share}%`}
                            style={
                              {
                                '--wb-el': element.color,
                                '--wb-el-soft': element.soft,
                                '--wb-fill': `${fillPercent}%`,
                              } as CSSProperties
                            }
                          />
                        </div>
                      )}

                      {lockNote && <p className="wb-el__locknote">{lockNote}</p>}
                    </div>
                  );
                })}
              </div>
            </section>

            {/* 03 角色与场景倾向 */}
            <section className="wb-block wb-block--polarity" aria-labelledby="wb-block-polarity">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    03
                  </span>
                  <div>
                    <h3 id="wb-block-polarity" className="wb-block__title">
                      角色与场景倾向
                    </h3>
                    <p className="wb-block__hint">
                      给每个角色与场景各定一个正、中、负的落点。报告只用新数值极性（−3…+3）统计：正值为正面、零为中性、负值为负面；未标注不计入、也不按 0 计。也可在 01 右键人物切换某个角色的倾向判定。
                    </p>
                  </div>
                </div>
              </header>

              <div className="wb-pol-set">
                <div
                  className="wb-pol-group wb-pol-group--character"
                  data-polarity-group="character"
                  role="group"
                  aria-labelledby="wb-pol-group-character-title"
                >
                  <div className="wb-pol-group__head">
                    <span id="wb-pol-group-character-title" className="wb-pol-group__title">
                      角色倾向
                    </span>
                    <span className="wb-pol-group__count num">
                      逐角色 · {displayCharacters.length} 位
                    </span>
                  </div>
                  <p className="wb-pol-group__desc">
                    按每个角色分别汇总正、中、负三桶；每位角色各有一套目标，关闭后
                    不做达标判定，仍展示统计与倾向。右键 01 的人物也可切换。
                  </p>
                  {displayCharacters.length > 0 ? (
                    <div className="wb-pol-chars">
                      {displayCharacters.map((character) => {
                        const enabled = character.polarityEnabled !== false;
                        const targets = normalizeCharacterTargets(
                          character.polarityTargets,
                          polarityRequirement.character.targets,
                        );
                        const total = targets.positive + targets.neutral + targets.negative;
                        const titleId = `wb-pol-char-title-${character.id}`;
                        const barLabel = `${character.name}角色倾向目标分布：${POLARITY_BUCKETS.map(
                          (bucket) => `${SENTIMENT_MAP[bucket].label} ${targets[bucket]}%`,
                        ).join('，')}`;
                        return (
                          <div
                            key={character.id}
                            id={`wb-polarity-character-${character.id}`}
                            className={cn('wb-pol', 'wb-pol--character', !enabled && 'is-off')}
                            data-polarity-group="character"
                            data-character-id={character.id}
                            data-character-name={character.name}
                            data-enabled={enabled ? 'true' : 'false'}
                            role="group"
                            aria-labelledby={titleId}
                          >
                            <div className="wb-pol__head">
                              <div className="wb-pol__heading">
                                <div className="wb-pol__title-line">
                                  <span id={titleId} className="wb-pol__title">
                                    <span className="wb-pol__name">{character.name}</span>
                                    <span className="wb-pol__kind">角色倾向</span>
                                  </span>
                                  {!enabled && <span className="wb-pol__badge">未启用</span>}
                                </div>
                                <p className="wb-pol__desc">
                                  按「{character.name}」分别汇总正、中、负三桶；关闭后不做达标判定，仍展示统计与倾向。
                                </p>
                              </div>
                              <div className="wb-pol__ops">
                                <span
                                  className="wb-pol__total"
                                  role="group"
                                  aria-label={`${character.name}角色倾向合计`}
                                >
                                  <span className="wb-pol__total-label">合计</span>
                                  <strong className="wb-pol__total-num num">
                                    {total}
                                    <small>%</small>
                                  </strong>
                                </span>
                                <Switch
                                  checked={enabled}
                                  onChange={(next) =>
                                    handleCharacterPolarityToggle(character.id, next)
                                  }
                                  label={`角色倾向开关：${character.name}`}
                                  size="sm"
                                />
                              </div>
                            </div>

                            <div
                              className="wb-sharebar wb-sharebar--polarity"
                              role="img"
                              aria-label={barLabel}
                            >
                              {POLARITY_BUCKETS.map((bucket) => {
                                const value = targets[bucket];
                                return value > 0 ? (
                                  <span
                                    key={bucket}
                                    className="wb-sharebar__seg wb-pol__seg"
                                    style={{
                                      width: `${value}%`,
                                      backgroundColor: SENTIMENT_MAP[bucket].color,
                                    }}
                                  />
                                ) : null;
                              })}
                            </div>

                            {enabled ? (
                              <div
                                className="wb-pol__rows"
                                role="group"
                                aria-label={`${character.name}角色倾向当前目标`}
                              >
                                {POLARITY_BUCKETS.map((bucket) => {
                                  const meta = SENTIMENT_MAP[bucket];
                                  const value = targets[bucket];
                                  return (
                                    <div
                                      key={bucket}
                                      className="wb-pol__row"
                                      data-polarity-bucket={bucket}
                                      data-target={value}
                                    >
                                      <span
                                        className="wb-pol__swatch"
                                        style={
                                          {
                                            '--wb-el': meta.color,
                                            '--wb-el-soft': meta.soft,
                                          } as CSSProperties
                                        }
                                        aria-hidden="true"
                                      />
                                      <span className="wb-pol__bucket">{meta.label}</span>
                                      <input
                                        type="range"
                                        className="wb-range wb-pol__range"
                                        min={0}
                                        max={100}
                                        step={1}
                                        value={value}
                                        style={
                                          {
                                            '--wb-el': meta.color,
                                            '--wb-el-soft': meta.soft,
                                            '--wb-fill': `${value}%`,
                                          } as CSSProperties
                                        }
                                        onChange={(event) =>
                                          handleCharacterPolarityTarget(
                                            character.id,
                                            bucket,
                                            Number(event.target.value),
                                          )
                                        }
                                        aria-label={`角色${meta.label}目标：${character.name}`}
                                        aria-valuetext={`${value}%`}
                                      />
                                      <span className="wb-pol__value num">
                                        {value}
                                        <small>%</small>
                                      </span>
                                    </div>
                                  );
                                })}
                              </div>
                            ) : (
                              <p className="wb-pol__off">
                                <span className="wb-pol__off-tag">未启用（仅统计，不判定）</span>
                                已保留目标：正面 {targets.positive}% · 中性 {targets.neutral}% · 负面{' '}
                                {targets.negative}%。关闭期间报告不做达标判定，仍展示统计与倾向。
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="wb-pol-empty">
                      还没有可配置的角色。先在 01 主要对话人物里添加；新角色默认沿用组目标：正面{' '}
                      {polarityRequirement.character.targets.positive}% · 中性{' '}
                      {polarityRequirement.character.targets.neutral}% · 负面{' '}
                      {polarityRequirement.character.targets.negative}%。
                    </p>
                  )}
                </div>

                {POLARITY_GROUP_META.filter((group) => group.key === 'scene').map((group) => {
                  const requirement = polarityRequirement[group.key];
                  const { targets } = requirement;
                  const { enabled } = requirement;
                  const total = targets.positive + targets.neutral + targets.negative;
                  const barLabel = `${group.title}目标分布：${POLARITY_BUCKETS.map(
                    (bucket) => `${SENTIMENT_MAP[bucket].label} ${targets[bucket]}%`,
                  ).join('，')}`;
                  return (
                    <div
                      key={group.key}
                      id={`wb-polarity-${group.key}`}
                      className={cn('wb-pol', !enabled && 'is-off')}
                      data-polarity-group={group.key}
                      data-enabled={enabled ? 'true' : 'false'}
                      role="group"
                      aria-labelledby={`wb-pol-title-${group.key}`}
                    >
                      <div className="wb-pol__head">
                        <div className="wb-pol__heading">
                          <div className="wb-pol__title-line">
                            <span id={`wb-pol-title-${group.key}`} className="wb-pol__title">
                              {group.title}
                            </span>
                            {!enabled && <span className="wb-pol__badge">未启用</span>}
                          </div>
                          <p className="wb-pol__desc">{group.desc}</p>
                        </div>
                        <div className="wb-pol__ops">
                          <span
                            className="wb-pol__total"
                            role="group"
                            aria-label={`${group.title}合计`}
                          >
                            <span className="wb-pol__total-label">合计</span>
                            <strong className="wb-pol__total-num num">
                              {total}
                              <small>%</small>
                            </strong>
                          </span>
                          <Switch
                            checked={enabled}
                            onChange={(next) => handlePolarityToggle(group.key, next)}
                            label={`${group.ariaPrefix}倾向目标开关`}
                            size="sm"
                          />
                        </div>
                      </div>

                      <div
                        className="wb-sharebar wb-sharebar--polarity"
                        role="img"
                        aria-label={barLabel}
                      >
                        {POLARITY_BUCKETS.map((bucket) => {
                          const value = targets[bucket];
                          return value > 0 ? (
                            <span
                              key={bucket}
                              className="wb-sharebar__seg wb-pol__seg"
                              style={{
                                width: `${value}%`,
                                backgroundColor: SENTIMENT_MAP[bucket].color,
                              }}
                            />
                          ) : null;
                        })}
                      </div>

                      {enabled ? (
                        <div
                          className="wb-pol__rows"
                          role="group"
                          aria-label={`${group.title}当前目标`}
                        >
                          {POLARITY_BUCKETS.map((bucket) => {
                            const meta = SENTIMENT_MAP[bucket];
                            const value = targets[bucket];
                            return (
                              <div
                                key={bucket}
                                className="wb-pol__row"
                                data-polarity-bucket={bucket}
                                data-target={value}
                              >
                                <span
                                  className="wb-pol__swatch"
                                  style={
                                    {
                                      '--wb-el': meta.color,
                                      '--wb-el-soft': meta.soft,
                                    } as CSSProperties
                                  }
                                  aria-hidden="true"
                                />
                                <span className="wb-pol__bucket">{meta.label}</span>
                                <input
                                  type="range"
                                  className="wb-range wb-pol__range"
                                  min={0}
                                  max={100}
                                  step={1}
                                  value={value}
                                  style={
                                    {
                                      '--wb-el': meta.color,
                                      '--wb-el-soft': meta.soft,
                                      '--wb-fill': `${value}%`,
                                    } as CSSProperties
                                  }
                                  onChange={(event) =>
                                    handlePolarityTarget(
                                      group.key,
                                      bucket,
                                      Number(event.target.value),
                                    )
                                  }
                                  aria-label={`${group.ariaPrefix}${meta.label}目标`}
                                  aria-valuetext={`${value}%`}
                                />
                                <span className="wb-pol__value num">
                                  {value}
                                  <small>%</small>
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      ) : (
                        <p className="wb-pol__off">
                          <span className="wb-pol__off-tag">未启用</span>
                          已保留目标：正面 {targets.positive}% · 中性 {targets.neutral}% · 负面{' '}
                          {targets.negative}%。关闭期间报告不做达标判定，仍展示统计与倾向。
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>

            {/* 04 全篇极性目标 */}
            <section className="wb-block wb-block--sentiment" aria-labelledby="wb-block-sentiment">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    04
                  </span>
                  <div>
                    <h3 id="wb-block-sentiment" className="wb-block__title">
                      全篇极性目标
                    </h3>
                    <p className="wb-block__hint">
                      按新数值极性把已标定的命中词次归入正、中、负三桶，合计一百份；未标注不进入分母，中性始终计入，正面、负面可按需关闭。
                    </p>
                  </div>
                </div>
                <div className="wb-total" role="group" aria-label="全篇极性占比合计">
                  <span className="wb-total__label">合计</span>
                  <strong className="wb-total__num num">
                    {sentimentTotal}
                    <small>%</small>
                  </strong>
                </div>
              </header>

              <div className="wb-sharebar wb-sharebar--sentiment" aria-hidden="true">
                {SENTIMENT_ROWS.map((key) => {
                  const meta = SENTIMENT_MAP[key];
                  const target = sentimentRequirement.enabled[key]
                    ? sentimentRequirement.targets[key]
                    : 0;
                  return target > 0 ? (
                    <span
                      key={key}
                      className="wb-sharebar__seg"
                      style={{ width: `${target}%`, backgroundColor: meta.color }}
                    />
                  ) : null;
                })}
              </div>

              <div className="wb-sentiments">
                {SENTIMENT_ROWS.map((key) => {
                  const meta = SENTIMENT_MAP[key];
                  const isNeutral = key === 'neutral';
                  const enabled = sentimentRequirement.enabled[key];
                  const target = enabled ? sentimentRequirement.targets[key] : 0;
                  const sliderMax = sentimentMaxTarget;
                  const sliderDisabled = !enabled || sentimentActiveCount <= 1;
                  const sliderValue = clamp(target, SENTIMENT_MIN_TARGET, sliderMax);
                  const fillPercent = sliderDisabled
                    ? 100
                    : sliderMax > SENTIMENT_MIN_TARGET
                      ? Math.round(
                          ((sliderValue - SENTIMENT_MIN_TARGET) /
                            (sliderMax - SENTIMENT_MIN_TARGET)) *
                            100,
                        )
                      : 100;

                  return (
                    <div
                      key={key}
                      className={cn('wb-sent', !enabled && 'is-off')}
                      data-sentiment={key}
                      style={{ '--wb-el': meta.color, '--wb-el-soft': meta.soft } as CSSProperties}
                    >
                      <div className="wb-sent__row">
                        <div className="wb-sent__id">
                          <span className="wb-sent__swatch" aria-hidden="true" />
                          <div className="wb-sent__text">
                            <span className="wb-sent__name">{meta.label}</span>
                            {isNeutral ? (
                              <span className="wb-sent__lock" title="中性词始终计入，不可关闭">
                                <Lock size={10} aria-hidden="true" />
                                始终开启
                              </span>
                            ) : null}
                            <span className="wb-sent__hint">{meta.description}</span>
                          </div>
                        </div>

                        <div className="wb-sent__ops">
                          <span className={cn('wb-sent__target num', !enabled && 'is-zero')}>
                            {enabled ? (
                              <>
                                {target}
                                <small>%</small>
                              </>
                            ) : (
                              <span className="wb-sent__off-label">未启用</span>
                            )}
                          </span>
                          <Switch
                            checked={enabled}
                            disabled={isNeutral}
                            onChange={(next) => handleSentimentToggle(key, next)}
                            label={`${meta.label}占比开关`}
                            size="sm"
                          />
                        </div>
                      </div>

                      {enabled ? (
                        <div className="wb-sent__slider-wrap">
                          <input
                            type="range"
                            className="wb-range"
                            min={SENTIMENT_MIN_TARGET}
                            max={sliderMax}
                            step={1}
                            value={sliderValue}
                            disabled={sliderDisabled}
                            onChange={(event) =>
                              handleSentimentTarget(key, Number(event.target.value))
                            }
                            aria-label={`${meta.label}占比目标`}
                            aria-valuetext={`${target}%`}
                            style={
                              {
                                '--wb-el': meta.color,
                                '--wb-el-soft': meta.soft,
                                '--wb-fill': `${fillPercent}%`,
                              } as CSSProperties
                            }
                          />
                        </div>
                      ) : (
                        <p className="wb-sent__off">
                          已关闭，目标 0%；其余启用项自动配平为 100%。
                        </p>
                      )}

                      {enabled && sentimentActiveCount <= 1 ? (
                        <p className="wb-sent__locknote">
                          仅保留中性时占比固定为 100%；开启正面或负面后即可调节。
                        </p>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </section>

            {/* 05 行文规矩 */}
            <section className="wb-block" aria-labelledby="wb-block-rules">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    05
                  </span>
                  <div>
                    <h3 id="wb-block-rules" className="wb-block__title">
                      行文规矩
                    </h3>
                    <p className="wb-block__hint">这一章允许怎样落笔，逐条说清楚。</p>
                  </div>
                </div>
              </header>

              <div className="wb-rule-set">
                <div className={cn('wb-rule wb-rule--pure', pureDialogue && 'is-on')}>
                  <div className="wb-rule__row">
                    <span className="wb-rule__icon wb-rule__icon--pure" aria-hidden="true">
                      <MessagesSquare size={16} />
                    </span>
                    <div className="wb-rule__text">
                      <div className="wb-rule__title-line">
                        <span className="wb-rule__label">纯对话模式</span>
                        {pureDialogue && <span className="wb-rule__badge">已启用</span>}
                      </div>
                      <p className="wb-rule__desc">
                        只留角色说出口的话，其余四类要素一概不写。
                      </p>
                    </div>
                    <Switch checked={pureDialogue} onChange={handlePureDialogueChange} label="纯对话模式" />
                  </div>
                  {pureDialogue && (
                    <p className="wb-rule__callout">
                      <Info size={13} aria-hidden="true" />
                      <span>
                        其余四类要素已关闭，配比统一为「人物对话 100%」；附加动作/神态与形容词也一并关闭。关闭纯对话后会恢复这两项原先的设置，需要时可重新开启其他要素。
                      </span>
                    </p>
                  )}
                </div>

                <div className="wb-rule-group">
                  <div className="wb-rule">
                    <span className="wb-rule__icon" aria-hidden="true">
                      <Type size={16} />
                    </span>
                    <div className="wb-rule__text">
                      <span className="wb-rule__label">角色名标注</span>
                      <p className="wb-rule__desc">
                        台词旁标出说话人的名字，审校时核对每一句的归属。
                      </p>
                    </div>
                    <Switch checked={nameTag} onChange={handleNameTagChange} label="角色名标注" />
                  </div>

                  <div className={cn('wb-rule__detail', !nameTag && 'is-disabled')}>
                    <div className="wb-position">
                      <div className="wb-position__head">
                        <span className="wb-position__title" id="wb-position-title">
                          标注位置
                        </span>
                        <span className="wb-position__hint" id="wb-position-hint">
                          {nameTag ? '台词与名字的先后，以此为准' : '先开启「角色名标注」，再选择位置'}
                        </span>
                      </div>
                      <div
                        className="wb-position__options"
                        role="radiogroup"
                        aria-labelledby="wb-position-title"
                        aria-describedby="wb-position-hint"
                        aria-disabled={!nameTag}
                      >
                        {NAME_POSITIONS.map((option) => {
                          const active = namePosition === option.value;
                          const sample = option.value === 'before' ? beforeSample : afterSample;
                          return (
                            <label
                              key={option.value}
                              className={cn(
                                'wb-position__opt',
                                active && 'is-active',
                                !nameTag && 'is-disabled',
                              )}
                            >
                              <input
                                type="radio"
                                className="wb-position__radio"
                                name="wb-name-position"
                                value={option.value}
                                checked={active}
                                disabled={!nameTag}
                                onChange={() => handleNamePositionChange(option.value)}
                              />
                              <span className="wb-position__body">
                                <span className="wb-position__opt-label">{option.label}</span>
                                <span className="wb-position__sample">{sample}</span>
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    </div>

                    <div className="wb-subrule">
                      <div className="wb-subrule__text">
                        <span className="wb-subrule__label">附加动作/神态描写</span>
                        <p className="wb-subrule__desc">
                          名字旁须带动词或神态动作，如「{sampleName}皱眉说：……」。
                          {!nameTag && (
                            <span className="wb-rule__need">需先开启「角色名标注」。</span>
                          )}
                          {nameTag && pureDialogue && (
                            <span className="wb-rule__need">
                              纯对话模式只留「名字 + 说话动词」，不附加此类描写。
                            </span>
                          )}
                        </p>
                      </div>
                      <Switch
                        checked={attachAction}
                        disabled={!nameTag || pureDialogue}
                        onChange={(next) => handleAttachChange('attachAction', next)}
                        label="附加动作/神态描写"
                        size="sm"
                      />
                    </div>

                    <div className="wb-subrule">
                      <div className="wb-subrule__text">
                        <span className="wb-subrule__label">附加形容词</span>
                        <p className="wb-subrule__desc">
                          名字旁须带形容词，如「{sampleName}沙哑地说：……」。
                          {!nameTag && (
                            <span className="wb-rule__need">需先开启「角色名标注」。</span>
                          )}
                          {nameTag && pureDialogue && (
                            <span className="wb-rule__need">
                              纯对话模式只留「名字 + 说话动词」，不附加此类描写。
                            </span>
                          )}
                        </p>
                      </div>
                      <Switch
                        checked={attachAdjective}
                        disabled={!nameTag || pureDialogue}
                        onChange={(next) => handleAttachChange('attachAdjective', next)}
                        label="附加形容词"
                        size="sm"
                      />
                    </div>
                  </div>
                </div>

                <div className="wb-rule wb-rule--scene">
                  <span className="wb-rule__icon wb-rule__icon--scene" aria-hidden="true">
                    <span className="wb-env-swatch" />
                  </span>
                  <div className="wb-rule__text">
                    <div className="wb-rule__title-line">
                      <span className="wb-rule__label">环境描写</span>
                      <span className="wb-rule__link">与上方「场景描写」联动</span>
                    </div>
                    <p className="wb-rule__desc">
                      天气、光线、声响与氛围，同样算作这一章的笔墨。
                    </p>
                    {!pureDialogue && !isToggleEnabled(effectiveToggles, 'scene') && (
                      <p className="wb-rule__note">
                        开启后自动计入配比，份额从其他要素中调配。
                      </p>
                    )}
                    {pureDialogue && (
                      <p className="wb-rule__note">
                        纯对话模式下不启用环境描写，台词之外不写场景。
                      </p>
                    )}
                  </div>
                  <Switch
                    checked={isToggleEnabled(effectiveToggles, 'scene')}
                    disabled={pureDialogue}
                    onChange={(next) => handleToggleElement('scene', next)}
                    label="环境描写开关"
                  />
                </div>

                <div className={cn('wb-rule wb-rule--informal', allowInformal && 'is-on')}>
                  <span className="wb-rule__icon wb-rule__icon--informal" aria-hidden="true">
                    <Feather size={16} />
                  </span>
                  <div className="wb-rule__text">
                    <div className="wb-rule__title-line">
                      <span className="wb-rule__label">允许非正式表达</span>
                      {allowInformal && (
                        <span className="wb-rule__badge wb-rule__badge--gold">已允许</span>
                      )}
                    </div>
                    <p className="wb-rule__desc">
                      口语化、省略主语、语气词/口头禅与适度松散的结构，不视为失范；开启后报告中的欧化句式只作风格提示、不计分。
                    </p>
                    {pureDialogue && (
                      <p className="wb-rule__note">
                        纯对话模式下同样可用；关闭纯对话后，此项保持当前设置。
                      </p>
                    )}
                  </div>
                  <Switch
                    checked={allowInformal}
                    onChange={handleAllowInformalChange}
                    label="允许非正式表达"
                  />
                </div>
              </div>
            </section>

            {/* 06 用词复用 */}
            <section className="wb-block wb-block--repetition" aria-labelledby="wb-block-repetition">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    06
                  </span>
                  <div>
                    <h3 id="wb-block-repetition" className="wb-block__title">
                      用词复用
                    </h3>
                    <p className="wb-block__hint">
                      同一个词反复出现，容易让笔墨变薄。为单类占比与全文次数各设一道上限。
                    </p>
                  </div>
                </div>
              </header>

              <div className="wb-rep-set">
                <div
                  className={cn('wb-rep', !repetition.shareEnabled && 'is-off')}
                  role="group"
                  aria-labelledby="wb-rep-share-title"
                  aria-describedby="wb-rep-share-desc"
                >
                  <div className="wb-rep__row">
                    <div className="wb-rep__text">
                      <div className="wb-rep__title-line">
                        <span id="wb-rep-share-title" className="wb-rep__label">
                          单类词频占比上限
                        </span>
                        <span className="wb-rep__badge">占比</span>
                      </div>
                      <p id="wb-rep-share-desc" className="wb-rep__desc">
                        同一个两字及以上词，在全部七维命中词次中的占比上限；这是按新词库重算的占比，不再分旧词性类别。
                      </p>
                    </div>
                    <Switch
                      checked={repetition.shareEnabled}
                      onChange={(next) => handleRepetitionToggle('shareEnabled', next)}
                      label="单类词频占比上限开关"
                      size="sm"
                    />
                  </div>

                  {repetition.shareEnabled ? (
                    <div className="wb-rep__control">
                      <input
                        type="range"
                        className="wb-range"
                        min={SHARE_LIMIT_MIN}
                        max={SHARE_LIMIT_MAX}
                        step={1}
                        value={repetition.shareLimit}
                        onChange={(event) =>
                          handleShareLimitChange(Number(event.target.value))
                        }
                        aria-label="单类词频占比上限滑杆"
                        aria-valuetext={`${repetition.shareLimit}%`}
                        style={
                          {
                            '--wb-el': 'var(--sage)',
                            '--wb-el-soft': 'var(--sage-soft)',
                            '--wb-fill': `${Math.round(
                              ((repetition.shareLimit - SHARE_LIMIT_MIN) /
                                (SHARE_LIMIT_MAX - SHARE_LIMIT_MIN)) *
                                100,
                            )}%`,
                          } as CSSProperties
                        }
                      />
                      <span className="wb-rep__value num" aria-hidden="true">
                        {repetition.shareLimit}
                        <small>%</small>
                      </span>
                    </div>
                  ) : (
                    <p className="wb-rep__off">
                      未启用，关闭期间保留当前上限 {repetition.shareLimit}%。
                    </p>
                  )}
                </div>

                <div
                  className={cn('wb-rep', !repetition.countEnabled && 'is-off')}
                  role="group"
                  aria-labelledby="wb-rep-count-title"
                  aria-describedby="wb-rep-count-desc"
                >
                  <div className="wb-rep__row">
                    <div className="wb-rep__text">
                      <div className="wb-rep__title-line">
                        <span id="wb-rep-count-title" className="wb-rep__label">
                          单词重复次数上限
                        </span>
                        <span className="wb-rep__badge">次数</span>
                      </div>
                      <p id="wb-rep-count-desc" className="wb-rep__desc">
                        两字及以上的词全文出现次数上限；超限时报告给出相近词替换建议。
                      </p>
                    </div>
                    <Switch
                      checked={repetition.countEnabled}
                      onChange={(next) => handleRepetitionToggle('countEnabled', next)}
                      label="单词重复次数上限开关"
                      size="sm"
                    />
                  </div>

                  {repetition.countEnabled ? (
                    <>
                      <div className="wb-rep__control wb-rep__control--count">
                        <input
                          type="range"
                          className="wb-range"
                          min={COUNT_LIMIT_MIN}
                          max={COUNT_LIMIT_MAX}
                          step={1}
                          value={repetition.countLimit}
                          onChange={(event) =>
                            applyCountLimit(Number(event.target.value))
                          }
                          aria-label="单词重复次数上限滑杆"
                          aria-valuetext={`${repetition.countLimit} 次`}
                          style={
                            {
                              '--wb-el': 'var(--sage)',
                              '--wb-el-soft': 'var(--sage-soft)',
                              '--wb-fill': `${Math.round(
                                ((repetition.countLimit - COUNT_LIMIT_MIN) /
                                  (COUNT_LIMIT_MAX - COUNT_LIMIT_MIN)) *
                                  100,
                              )}%`,
                            } as CSSProperties
                          }
                        />
                        <span className="wb-rep__count">
                          <input
                            type="number"
                            className="wb-rep__input"
                            inputMode="numeric"
                            min={COUNT_LIMIT_MIN}
                            max={COUNT_LIMIT_MAX}
                            step={1}
                            value={countDraft}
                            onChange={handleCountDraftChange}
                            onBlur={commitCountDraft}
                            onKeyDown={handleCountKeyDown}
                            aria-label="单词重复次数上限数字输入"
                          />
                          <span className="wb-rep__unit" aria-hidden="true">
                            次
                          </span>
                        </span>
                      </div>
                      <p className="wb-rep__readout" aria-live="polite">
                        当前上限 <strong className="num">{repetition.countLimit}</strong> 次
                      </p>
                    </>
                  ) : (
                    <p className="wb-rep__off">
                      未启用，关闭期间保留当前上限 {repetition.countLimit} 次。
                    </p>
                  )}
                </div>
              </div>
            </section>

            {/* 07 句式多样性 */}
            <section className="wb-block wb-block--diversity" aria-labelledby="wb-block-diversity">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    07
                  </span>
                  <div>
                    <h3 id="wb-block-diversity" className="wb-block__title">
                      句式多样性
                    </h3>
                    <p className="wb-block__hint">
                      同一种句式在连续对话里反复出现，读起来会发木。设一个窗口与上限，越界时提醒。
                    </p>
                  </div>
                </div>
              </header>

              <div
                id="wb-sentence-diversity"
                className={cn('wb-div', !sentenceDiversity.enabled && 'is-off')}
                data-enabled={sentenceDiversity.enabled ? 'true' : 'false'}
                data-window={sentenceDiversity.windowSize}
                data-max-repeat={sentenceDiversity.maxRepeat}
              >
                <div className="wb-div__row">
                  <div className="wb-div__text">
                    <div className="wb-div__title-line">
                      <span className="wb-div__label">对话句式提示</span>
                      <span className="wb-div__badge">窗口检测</span>
                      {!sentenceDiversity.enabled && (
                        <span className="wb-div__badge wb-div__badge--off">未启用</span>
                      )}
                    </div>
                    <p className="wb-div__desc">
                      按「名前 / 话后 / 首尾 / 独白」与「动作神态 / 形容词 / 环境」区分句式；另检查每段句首：人物名/人称代词开头在同一窗口内超过上限也提示。关闭后保留当前窗口与上限。
                    </p>
                    <p className="wb-div__example">
                      例：「{sampleName}皱眉说：“你来了。”」是「名前 + 动作神态」句式，人物名开头也计入句首锚点；「她低声应了一句。」则以人称代词开头。
                    </p>
                  </div>
                  <Switch
                    checked={sentenceDiversity.enabled}
                    onChange={handleDiversityToggle}
                    label="句式多样性开关"
                    size="sm"
                  />
                </div>

                <div className="wb-div__fields">
                  <label className="wb-div__field" htmlFor="wb-div-window">
                    <span className="wb-div__field-head">
                      <span className="wb-div__field-label">连续对话窗口</span>
                      <span className="wb-div__field-value num">
                        {sentenceDiversity.windowSize}
                        <small>句</small>
                      </span>
                    </span>
                    <input
                      id="wb-div-window"
                      type="range"
                      className="wb-range wb-div__range"
                      min={DIVERSITY_WINDOW_MIN}
                      max={DIVERSITY_WINDOW_MAX}
                      step={1}
                      value={sentenceDiversity.windowSize}
                      disabled={!sentenceDiversity.enabled}
                      onChange={(event) => handleDiversityWindow(Number(event.target.value))}
                      aria-label="句式多样性窗口滑杆"
                      aria-valuetext={`连续 ${sentenceDiversity.windowSize} 句对话`}
                      style={
                        {
                          '--wb-el': 'var(--sage)',
                          '--wb-el-soft': 'var(--sage-soft)',
                          '--wb-fill': `${Math.round(
                            ((sentenceDiversity.windowSize - DIVERSITY_WINDOW_MIN) /
                              (DIVERSITY_WINDOW_MAX - DIVERSITY_WINDOW_MIN)) *
                              100,
                          )}%`,
                        } as CSSProperties
                      }
                    />
                  </label>

                  <label className="wb-div__field" htmlFor="wb-div-max-repeat">
                    <span className="wb-div__field-head">
                      <span className="wb-div__field-label">同一句式上限</span>
                      <span className="wb-div__field-value num">
                        {sentenceDiversity.maxRepeat}
                        <small>次</small>
                      </span>
                    </span>
                    <input
                      id="wb-div-max-repeat"
                      type="range"
                      className="wb-range wb-div__range"
                      min={DIVERSITY_REPEAT_MIN}
                      max={diversityRepeatBound}
                      step={1}
                      value={sentenceDiversity.maxRepeat}
                      disabled={!sentenceDiversity.enabled}
                      onChange={(event) => handleDiversityMaxRepeat(Number(event.target.value))}
                      aria-label="句式多样性上限滑杆"
                      aria-valuetext={`最多 ${sentenceDiversity.maxRepeat} 次`}
                      style={
                        {
                          '--wb-el': 'var(--sage)',
                          '--wb-el-soft': 'var(--sage-soft)',
                          '--wb-fill': `${
                            diversityRepeatBound > DIVERSITY_REPEAT_MIN
                              ? Math.round(
                                  ((sentenceDiversity.maxRepeat - DIVERSITY_REPEAT_MIN) /
                                    (diversityRepeatBound - DIVERSITY_REPEAT_MIN)) *
                                    100,
                                )
                              : 100
                          }%`,
                        } as CSSProperties
                      }
                    />
                  </label>
                </div>

                <p className="wb-div__summary" aria-live="polite">
                  {`连续 ${sentenceDiversity.windowSize} 句对话中，同一句式（名前/话后/首尾/独白 + 动作神态/形容词/环境）出现超过 ${sentenceDiversity.maxRepeat} 次即提示；另检查每段句首：人物名/人称代词开头在同一窗口内超过上限也提示。`}
                </p>

                {!sentenceDiversity.enabled && (
                  <p className="wb-div__off">
                    未启用，关闭期间保留当前窗口 {sentenceDiversity.windowSize} 句、上限{' '}
                    {sentenceDiversity.maxRepeat} 次，并禁用滑条；重新开启后按原值生效。
                  </p>
                )}
              </div>
            </section>

            {/* 08 多维标签与语境分析 */}
            <section className="wb-block wb-block--facets" aria-labelledby="wb-block-facets">
              <header className="wb-block__head">
                <div className="wb-block__title-wrap">
                  <span className="wb-block__no num" aria-hidden="true">
                    08
                  </span>
                  <div>
                    <h3 id="wb-block-facets" className="wb-block__title">
                      多维标签与语境分析
                    </h3>
                    <p className="wb-block__hint">
                      同一个词可以同时是“情感 / 悲伤”“宗教与神学”“暗黑”，不再被锁死在单一树状分类里。
                    </p>
                  </div>
                </div>
              </header>

              <div
                id="wb-analysis-options"
                className={cn('wb-div', !contextAiEnabled && 'is-off')}
                data-context-ai={contextAiEnabled ? 'true' : 'false'}
              >
                <div className="wb-div__row">
                  <div className="wb-div__text">
                    <div className="wb-div__title-line">
                      <span className="wb-div__label">AI 语境分析（本地候选）</span>
                      <span className="wb-div__badge">离线 · 不改评分</span>
                      {!contextAiEnabled && (
                        <span className="wb-div__badge wb-div__badge--off">未启用</span>
                      )}
                    </div>
                    <p className="wb-div__desc">
                      开启后，审校会按分句观察转折、自嘲和正负线索，为情绪词给出“基础极性 → 语境建议极性”，并单独标为候选，供人工复核。它不调用外部大模型，也不会改写词库的基础数值极性或工作台的目标达成度。
                    </p>
                    <p className="wb-div__example">
                      例：「他绝望地笑了笑。」中，绝望基础为 −2，转折线索可能把它修正为 −1；报告会写明是候选，而非既定结论。
                    </p>
                  </div>
                  <Switch
                    checked={contextAiEnabled}
                    onChange={handleContextAiToggle}
                    label="AI 语境分析开关"
                    size="sm"
                  />
                </div>

                <p className="wb-div__summary" aria-live="polite">
                  {contextAiEnabled
                    ? '已开启：仅影响七维标签报告的“语境候选”与数值极性参考；词库基础极性、工作台目标和得分口径保持不变。'
                    : '未启用：只呈现词库基础极性。开启后需重新审校才会生成语境候选。'}
                </p>
              </div>

              <div className="wb-div" style={{ marginTop: 10 }}>
                <div className="wb-div__row">
                  <div className="wb-div__text">
                    <div className="wb-div__title-line">
                      <span className="wb-div__label">多维标签（始终开启）</span>
                      <span className="wb-div__badge">面向展示</span>
                    </div>
                    <p className="wb-div__desc">
                      每个词同时带有词性与结构、描写对象、可确认的客观领域、领域细分、意象功能、美学基调和已标定数值极性（−3…+3）。这七个维度是工作台配比、倾向、重复和报告的共同尺子；未标注的极性为 null，不按 0 计入。
                    </p>
                    <p className="wb-div__example">
                      例：「兴高采烈」＝ 形容词 / 喜悦 / 心理与情绪 / 情感逻辑 / 象征符号 / 热烈奔放 / 强正 +2；「古堡」＝ 名词 / 客观环境 / 建筑 / 哥特暗黑 / 弱负 −1。
                    </p>
                  </div>
                </div>
              </div>
            </section>

            <footer className="wb-rules__foot">
              <ShieldCheck size={13} aria-hidden="true" />
              <span>以上要求随稿保存，审校时逐项核对。</span>
            </footer>
          </div>
        </aside>
      </fieldset>

      <ContextMenu
        open={characterMenu !== null}
        x={characterMenu?.x ?? 0}
        y={characterMenu?.y ?? 0}
        items={characterMenuItems}
        onClose={closeCharacterMenu}
        minWidth={224}
      />
    </div>
  );
}
