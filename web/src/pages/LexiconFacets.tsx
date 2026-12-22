import { useMemo, useState } from 'react';
import { Layers, Sparkles, Tags, X } from 'lucide-react';
import { CATEGORY_MAP } from '../lib/constants';
import type { FacetCatalog, FacetEntry, LexiconEntry } from '../lib/types';
import { cn } from '../lib/utils';

/* ------------------------------------------------------------------ */
/* 多维标签（Facets）——词库页的题材 / 领域 / 意象切面                   */
/* ------------------------------------------------------------------ */

export type FacetFilterKey =
  | 'domains'
  | 'domainSubdomains'
  | 'aestheticTones'
  | 'imageryFunctions'
  | 'descriptionObjects'
  | 'pos';

export type FacetFilterState = Partial<Record<FacetFilterKey, string[]>>;

export const FACET_FILTER_KEYS: FacetFilterKey[] = [
  'domains',
  'domainSubdomains',
  'aestheticTones',
  'imageryFunctions',
  'descriptionObjects',
  'pos',
];

const FACET_FILTER_LABELS: Record<FacetFilterKey, string> = {
  domains: '客观领域',
  domainSubdomains: '领域细分',
  aestheticTones: '美学基调',
  imageryFunctions: '意象功能',
  descriptionObjects: '描写对象',
  pos: '词性',
};

const FACET_FILTER_HINTS: Record<FacetFilterKey, string> = {
  domains: '社会、宗教、医疗、工业、自然、器物与心理',
  domainSubdomains: '政治、神话、机械、解剖、天文……更细一层',
  aestheticTones: '暗黑、哥特、神圣、崇高、冷酷、温情、颓废',
  imageryFunctions: '客观陈述 / 隐喻象征 / 氛围渲染 / 核心意象',
  descriptionObjects: '情感、动作、神态、心理、外貌、场景、意象',
  pos: '名词、动词、形容词、副词等基础语法标签',
};

interface QuickTheme {
  key: string;
  label: string;
  note: string;
  selection: FacetFilterState;
}

/** 用户最常用的题材入口：一键把对应的多维标签填入筛选。 */
const QUICK_THEMES: QuickTheme[] = [
  { key: 'religion', label: '宗教与神学', note: '献祭、洗礼、炼狱', selection: { domains: ['religion'] } },
  { key: 'dark-gothic', label: '暗黑 / 哥特', note: '深渊、荆棘、骸骨', selection: { aestheticTones: ['dark', 'gothic'] } },
  { key: 'industry', label: '工业 / 机械', note: '电焊、齿轮、流水线', selection: { domains: ['industry'] } },
  { key: 'medical', label: '医疗 / 身体', note: '手术、解剖、病变', selection: { domains: ['medical'] } },
  { key: 'society', label: '社会与政治', note: '革命、审判、契约', selection: { domains: ['society'] } },
  { key: 'nature', label: '自然与地理', note: '血月、冥河、枯树', selection: { domains: ['nature'] } },
  { key: 'artifact', label: '人造与器物', note: '尖塔、三叉戟、石桌', selection: { domains: ['artifact'] } },
];

const FACET_POLARITY_OPTIONS: { value: number; label: string; code: string }[] = [
  { value: -2, label: '强负面', code: 'strong_negative' },
  { value: -1, label: '弱负面', code: 'weak_negative' },
  { value: 0, label: '中性', code: 'neutral' },
  { value: 1, label: '弱正面', code: 'weak_positive' },
  { value: 2, label: '强正面', code: 'strong_positive' },
];

function cloneFacetFilter(filters: FacetFilterState): FacetFilterState {
  const next: FacetFilterState = {};
  for (const key of FACET_FILTER_KEYS) {
    const values = filters[key];
    if (values && values.length > 0) next[key] = [...values];
  }
  return next;
}

export function facetSelectionKey(filters: FacetFilterState): string {
  return FACET_FILTER_KEYS.map((key) => `${key}:${[...(filters[key] ?? [])].sort().join(',')}`).join('|');
}

function facetSelectionEquals(a: FacetFilterState, b: FacetFilterState): boolean {
  return facetSelectionKey(a) === facetSelectionKey(b);
}

function catalogEntryMatches(facet: FacetEntry, filters: FacetFilterState): boolean {
  for (const key of FACET_FILTER_KEYS) {
    const wanted = filters[key];
    if (!wanted || wanted.length === 0) continue;
    const actual = facet[key];
    if (!wanted.some((code) => actual.includes(code))) return false;
  }
  return true;
}

/** 同一维度内多选是“或”，跨维度是“且”；没有目录或词条缺失时降级为不匹配。 */
export function matchesFacets(entry: LexiconEntry, filters: FacetFilterState, catalog: FacetCatalog | null): boolean {
  let hasActive = false;
  for (const key of FACET_FILTER_KEYS) {
    if ((filters[key]?.length ?? 0) > 0) {
      hasActive = true;
      break;
    }
  }
  if (!hasActive) return true;
  const facet = catalog?.entries[entry.id];
  if (!facet) return false;
  return catalogEntryMatches(facet, filters);
}

function facetValueLabel(catalog: FacetCatalog, key: FacetFilterKey, code: string): string {
  const dimension = catalog.dimensions.find((item) => item.key === key);
  return dimension?.values.find((item) => item.code === code)?.label ?? code;
}

function toggleFacetValue(filters: FacetFilterState, key: FacetFilterKey, code: string): FacetFilterState {
  const current = filters[key] ?? [];
  const nextValues = current.includes(code) ? current.filter((item) => item !== code) : [...current, code];
  const next: FacetFilterState = { ...filters, [key]: nextValues };
  if (nextValues.length === 0) delete next[key];
  return next;
}

interface FacetFilterPanelProps {
  catalog: FacetCatalog | null;
  filters: FacetFilterState;
  ordered: LexiconEntry[];
  resultCount: number;
  onChange: (next: FacetFilterState) => void;
}

export function FacetFilterPanel({ catalog, filters, ordered, resultCount, onChange }: FacetFilterPanelProps) {
  const [activeTab, setActiveTab] = useState<FacetFilterKey>('domains');
  const [selectedId, setSelectedId] = useState('');

  const activeChips = useMemo(() => {
    if (!catalog) return [] as { key: FacetFilterKey; code: string; label: string; value: string }[];
    return FACET_FILTER_KEYS.flatMap((key) =>
      (filters[key] ?? []).map((code) => ({
        key,
        code,
        label: FACET_FILTER_LABELS[key],
        value: facetValueLabel(catalog, key, code),
      })),
    );
  }, [catalog, filters]);

  const themeCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    if (!catalog) return counts;
    for (const theme of QUICK_THEMES) counts[theme.key] = 0;
    for (const entry of Object.values(catalog.entries)) {
      for (const theme of QUICK_THEMES) {
        if (catalogEntryMatches(entry, theme.selection)) counts[theme.key] += 1;
      }
    }
    return counts;
  }, [catalog]);

  const matchedEntries = useMemo(
    () => (catalog ? ordered.filter((entry) => !!catalog.entries[entry.id]) : []),
    [catalog, ordered],
  );
  const wordExamples = matchedEntries.slice(0, 24);
  const focusedEntry = wordExamples.find((entry) => entry.id === selectedId) ?? wordExamples[0] ?? null;
  const focusedFacets = focusedEntry && catalog ? catalog.entries[focusedEntry.id] : null;

  if (!catalog) return null;

  const dimension = catalog.dimensions.find((item) => item.key === activeTab);
  const values = dimension?.values ?? [];
  const valueCounts = catalog.stats?.values?.[activeTab] ?? {};

  const handleTheme = (theme: QuickTheme) => {
    if (facetSelectionEquals(filters, theme.selection)) {
      onChange({});
      return;
    }
    onChange(cloneFacetFilter(theme.selection));
    const firstKey = FACET_FILTER_KEYS.find((key) => (theme.selection[key]?.length ?? 0) > 0);
    if (firstKey) setActiveTab(firstKey);
  };

  const renderProfileCodes = (key: FacetFilterKey) => {
    const codes = focusedFacets ? focusedFacets[key] : [];
    if (!codes || codes.length === 0) return <span className="lex-facets__unset">未标注</span>;
    return (
      <span className="lex-facets__pills">
        {codes.map((code) => (
          <span className="lex-facets__pill" key={code}>
            {facetValueLabel(catalog, key, code)}
          </span>
        ))}
      </span>
    );
  };

  const focusedPolarity = focusedFacets
    ? FACET_POLARITY_OPTIONS.find((item) => item.value === focusedFacets.polarityValue)
    : undefined;

  return (
    <section className="lex-facets card" aria-labelledby="lex-facets-title">
      <div className="lex-facets__head">
        <div className="lex-facets__lead">
          <div className="lex-facets__eyebrow">
            <Sparkles size={12} aria-hidden="true" />
            MULTI-FACET INDEX · 多维标签
          </div>
          <h2 className="lex-facets__title" id="lex-facets-title">
            同一个词库，换几面来看
          </h2>
          <p className="lex-facets__desc">
            左侧七库仍是创作视角；这里按题材、客观领域、意象功能、美学基调与词性重新切面。同一个词可同时落在多个维度，各维度互不排斥；选择题材后，下方词表与词条列表会同步收窄。
          </p>
        </div>
        <div className="lex-facets__result" aria-live="polite">
          <span className="lex-facets__result-label">当前筛出</span>
          <strong className="num">{resultCount}</strong>
          <span className="lex-facets__result-unit">条</span>
          {activeChips.length > 0 && (
            <button type="button" className="lex-facets__clear" onClick={() => onChange({})}>
              <X size={11} aria-hidden="true" />
              清除多维筛选
            </button>
          )}
        </div>
      </div>

      <div className="lex-facets__themes" role="group" aria-label="题材快捷筛选">
        <span className="lex-facets__themes-label">
          <Tags size={12} aria-hidden="true" />
          题材快捷
        </span>
        {QUICK_THEMES.map((theme) => {
          const active = facetSelectionEquals(filters, theme.selection);
          return (
            <button
              key={theme.key}
              type="button"
              className={cn('lex-facets-theme', active && 'is-active')}
              aria-pressed={active}
              title={`${theme.note} · 点击只保留这一组多维标签`}
              onClick={() => handleTheme(theme)}
            >
              <span className="lex-facets-theme__label">{theme.label}</span>
              <span className="lex-facets-theme__count num">{themeCounts[theme.key] ?? 0}</span>
            </button>
          );
        })}
      </div>

      <div className="lex-facets__grid">
        <div className="lex-facets__browse">
          <div className="lex-facets__tabs" role="tablist" aria-label="多维标签维度">
            {FACET_FILTER_KEYS.map((key) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={activeTab === key}
                className={cn('lex-facets-tab', activeTab === key && 'is-active')}
                onClick={() => setActiveTab(key)}
              >
                {FACET_FILTER_LABELS[key]}
                {(filters[key]?.length ?? 0) > 0 && (
                  <span className="lex-facets-tab__count num">{filters[key]!.length}</span>
                )}
              </button>
            ))}
          </div>
          <p className="lex-facets__hint">{FACET_FILTER_HINTS[activeTab]}</p>

          {activeChips.length > 0 && (
            <div className="lex-facets__active" aria-label="已选多维标签">
              <span className="lex-facets__active-label">
                <Layers size={11} aria-hidden="true" />
                已选
              </span>
              {activeChips.map((chip) => (
                <button
                  key={`${chip.key}:${chip.code}`}
                  type="button"
                  className="lex-facets__active-chip"
                  aria-label={`移除标签 ${chip.label}：${chip.value}`}
                  onClick={() => onChange(toggleFacetValue(filters, chip.key, chip.code))}
                >
                  <span className="lex-facets__active-dim">{chip.label}</span>
                  {chip.value}
                  <X size={11} aria-hidden="true" />
                </button>
              ))}
            </div>
          )}

          <div className="lex-facets__chips" role="group" aria-label={`${FACET_FILTER_LABELS[activeTab]}标签`}>
            {values.map((item) => {
              const active = (filters[activeTab] ?? []).includes(item.code);
              return (
                <button
                  key={item.code}
                  type="button"
                  className={cn('lex-facets-chip', active && 'is-active')}
                  aria-pressed={active}
                  title={`${item.label} · ${valueCounts[item.code] ?? 0} 条词条`}
                  onClick={() => onChange(toggleFacetValue(filters, activeTab, item.code))}
                >
                  <span>{item.label}</span>
                  <span className="lex-facets-chip__count num">{valueCounts[item.code] ?? 0}</span>
                </button>
              );
            })}
          </div>

          <div className="lex-facets__words">
            <div className="lex-facets__words-head">
              <span>
                词例 · 点选查看多维身份
                {matchedEntries.length > wordExamples.length && (
                  <span className="lex-facets__words-more">
                    （按当前排序前 {wordExamples.length} 个，共 {matchedEntries.length} 个）
                  </span>
                )}
              </span>
              <span className="lex-facets__words-hint">筛选条件的并 / 交规则：同维可多选，跨维需同时满足</span>
            </div>
            {wordExamples.length > 0 ? (
              <div className="lex-facets__wordlist">
                {wordExamples.map((entry) => (
                  <button
                    key={entry.id}
                    type="button"
                    className={cn('lex-facets__word', focusedEntry?.id === entry.id && 'is-active')}
                    aria-pressed={focusedEntry?.id === entry.id}
                    onClick={() => setSelectedId(entry.id)}
                  >
                    {entry.word}
                  </button>
                ))}
              </div>
            ) : (
              <p className="lex-facets__no-words">当前筛选下没有词例；可调整标签或清除筛选。</p>
            )}
          </div>
        </div>

        <aside className="lex-facets__profile" aria-label="词的多维身份">
          {focusedEntry && focusedFacets ? (
            <>
              <div className="lex-facets__profile-top">
                <div>
                  <div className="lex-facets__profile-eyebrow">WORD PROFILE · 词画像</div>
                  <div className="lex-facets__profile-word">{focusedEntry.word}</div>
                </div>
                <span className="lex-facets__profile-cat">{CATEGORY_MAP[focusedEntry.category]?.label ?? focusedEntry.category}</span>
              </div>
              <dl className="lex-facets__profile-list">
                <div>
                  <dt>词性</dt>
                  <dd>{renderProfileCodes('pos')}</dd>
                </div>
                <div>
                  <dt>描写对象</dt>
                  <dd>{renderProfileCodes('descriptionObjects')}</dd>
                </div>
                <div>
                  <dt>客观领域</dt>
                  <dd>{renderProfileCodes('domains')}</dd>
                </div>
                <div>
                  <dt>领域细分</dt>
                  <dd>{renderProfileCodes('domainSubdomains')}</dd>
                </div>
                <div>
                  <dt>意象功能</dt>
                  <dd>{renderProfileCodes('imageryFunctions')}</dd>
                </div>
                <div>
                  <dt>美学基调</dt>
                  <dd>{renderProfileCodes('aestheticTones')}</dd>
                </div>
                <div>
                  <dt>数值极性</dt>
                  <dd>
                    <span className="lex-facets__pol" aria-label={`数值极性 ${focusedFacets.polarityValue}`}>
                      {FACET_POLARITY_OPTIONS.map((item) => (
                        <span
                          key={item.code}
                          className={cn('lex-facets__pol-dot', item.value === focusedFacets.polarityValue && 'is-active')}
                          data-value={item.value}
                          title={`${item.value} · ${item.label}`}
                        >
                          {item.value > 0 ? `+${item.value}` : item.value}
                        </span>
                      ))}
                      <b>{focusedPolarity?.label ?? focusedFacets.polarityValue}</b>
                    </span>
                  </dd>
                </div>
              </dl>
              <p className="lex-facets__profile-note">
                词性为启发式初标；领域、意象功能与美学基调是创作向多标签，不改变七库与旧五级极性的统计口径。数值极性优先沿用原五级极性，情感按情绪标签、意象与心理按词义精选值补齐，其余未标注按 0 计入。
              </p>
            </>
          ) : (
            <p className="lex-facets__no-words">没有可查看的词画像。</p>
          )}
        </aside>
      </div>
    </section>
  );
}
