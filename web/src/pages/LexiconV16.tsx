import { useMemo, useState } from 'react';
import { RotateCcw, Search, X } from 'lucide-react';
import { useApp } from '../lib/app-context';
import '../styles/taxonomy-v16.css';

type AnyObj = Record<string, any>;
type Dim = {
  key: string; label: string; description?: string; allowsNull?: boolean;
  values: AnyObj[];
};

const DIM_ORDER = ['pos', 'descriptionObjects', 'domains', 'domainSubdomains', 'imageryFunctions', 'aestheticTones', 'polarityValue'];
const isPolar = (key: string) => key === 'polarityValue';
const POLAR_VALUES: Record<string, number> = { n3: -3, n2: -2, n1: -1, p0: 0, p1: 1, p2: 2, p3: 3 };
const STATUS_LABEL: Record<string, string> = {
  reviewed: '已逐词复核', provisional: '初标待审', context_dependent: '语境依赖',
  not_applicable: '语义维不适用', unrated: '极性未标注',
};

function valueLabel(dim: Dim | undefined, code: string) {
  if (!dim) return code;
  const hit = dim.values.find((v) => v.code === code);
  return hit?.label ?? code;
}

function fmtValue(v: number | null | undefined) {
  if (v === null || v === undefined) return '未标注';
  if (v > 0) return `+${v}`;
  return String(v);
}

function optionHit(e: AnyObj, dimKey: string, code: string) {
  if (dimKey === 'polarityValue') {
    if (code === 'v:null') return e.polarityValue === null || e.polarityValue === undefined;
    if (code.startsWith('v:')) return e.polarityValue === Number(code.slice(2));
    return (e.polarityTags ?? []).includes(code);
  }
  return (e[dimKey] ?? []).includes(code);
}

function axisOf(dim: Dim | undefined, code: string) {
  const axis = dim?.values?.find((v) => v.code === code)?.axis;
  return axis && !['base', 'top'].includes(axis) ? axis : null;
}

export default function LexiconV16() {
  const { facetCatalog } = useApp();
  const catalog = facetCatalog as unknown as AnyObj | null;
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<Record<string, string[]>>({});
  const [activeId, setActiveId] = useState<string | null>(null);
  const [limit, setLimit] = useState(48);
  const [openDims, setOpenDims] = useState<Record<string, boolean>>({ pos: true });

  const dimensions = useMemo<Dim[]>(() => {
    const raw = (catalog?.dimensions ?? []) as Dim[];
    return [...raw].sort((a, b) => DIM_ORDER.indexOf(a.key) - DIM_ORDER.indexOf(b.key));
  }, [catalog]);
  const dimByKey = useMemo(() => Object.fromEntries(dimensions.map((d) => [d.key, d])), [dimensions]);
  const entries = useMemo<AnyObj[]>(() => {
    const raw = (catalog?.entries ?? {}) as Record<string, AnyObj>;
    return Object.entries(raw).map(([id, e]) => ({ ...e, id })) as AnyObj[];
  }, [catalog]);

  const activeFilterCount = Object.values(selected).reduce((n, v) => n + v.length, 0);
  const queryMatched = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter((e) => {
      const tags = dimensions.flatMap((dim) => {
        if (isPolar(dim.key)) {
          return [
            ...(e.polarityTags ?? []).map((code: string) => valueLabel(dim, code)),
            fmtValue(e.polarityValue),
          ];
        }
        return (e[dim.key] ?? []).map((code: string) => valueLabel(dim, code));
      });
      return [e.word, e.gloss, e.reviewNote, e.category, ...(e.pos ?? []), ...tags]
        .filter(Boolean).join(' ').toLowerCase().includes(q);
    });
  }, [entries, query, dimensions]);
  const filtered = useMemo(() => queryMatched.filter((e) => dimensions.every((dim) => {
    const picks = selected[dim.key] ?? [];
    return !picks.length || picks.some((code) => optionHit(e, dim.key, code));
  })), [queryMatched, selected, dimensions]);
  // 每个维度只按“其他维度 + 搜索”的当前条件计数；同维多选仍是 OR。
  // 计数为 0 的未选项隐藏；已选项即使被其他条件收窄到 0 也保留，方便撤销。
  const dynamicCounts = useMemo(() => {
    const out: Record<string, Record<string, number>> = {};
    for (const dim of dimensions) {
      const pool = queryMatched.filter((e) => dimensions.every((other) => {
        if (other.key === dim.key) return true;
        const picks = selected[other.key] ?? [];
        return !picks.length || picks.some((code) => optionHit(e, other.key, code));
      }));
      const counts: Record<string, number> = {};
      if (dim.key === 'polarityValue') {
        counts['v:null'] = pool.filter((e) => optionHit(e, dim.key, 'v:null')).length;
      }
      const seen = new Set<string>();
      for (const e of pool) {
        for (const dimValue of dim.values) {
          const code = dim.key === 'polarityValue' && dimValue.axis === 'value'
            ? `v:${POLAR_VALUES[dimValue.code] ?? dimValue.value}` : dimValue.code;
          if (!seen.has(code) && optionHit(e, dim.key, code)) {
            counts[code] = pool.filter((item) => optionHit(item, dim.key, code)).length;
            seen.add(code);
          }
        }
      }
      out[dim.key] = counts;
    }
    return out;
  }, [queryMatched, selected, dimensions]);

  const activeEntry = useMemo(
    () => entries.find((e) => e.id === activeId) ?? null,
    [entries, activeId],
  );
  const visible = filtered.slice(0, limit);
  const stats = catalog?.stats ?? {};

  function toggle(dim: string, code: string) {
    setLimit(48);
      setSelected((prev) => {
      const now = prev[dim] ?? [];
      return { ...prev, [dim]: now.includes(code) ? now.filter((x) => x !== code) : [...now, code] };
    });
  }
  function clearDim(dim: string) {
    setSelected((prev) => ({ ...prev, [dim]: [] }));
    setLimit(48);
  }
  function clearAll() {
    setSelected({});
    setQuery('');
    setLimit(48);
  }
  function toggleDim(key: string) {
    setOpenDims((previous) => ({ ...previous, [key]: !previous[key] }));
  }

  if (!catalog) {
    return <div className="t16-page"><div className="t16-empty">正在加载七维词库目录…</div></div>;
  }

  const profileDims = activeEntry ? [
    { key: 'pos', label: '词性与语法功能', icon: 'Aa' },
    { key: 'descriptionObjects', label: '描写对象', icon: '描' },
    { key: 'domains', label: '客观领域 · 主领域与横向轴', icon: '域' },
    { key: 'domainSubdomains', label: '领域细分 · 二级归类', icon: '细' },
    { key: 'imageryFunctions', label: '意象功能 · 修辞机制', icon: '象' },
    { key: 'aestheticTones', label: '美学基调', icon: '美' },
  ] : [];

  return (
    <div className="t16-page">
      <header className="t16-hero">
        <div>
          <div className="t16-eyebrow">LEXICON · TAXONOMY 2.0 · BATCH {catalog.batch ?? 'v16'}</div>
          <h1>七维词库 <span>不是七个格子，而是七个互相照亮的切面</span></h1>
          <p>每条词条都能同时回答：它是谁（描写对象）、属于什么领域、怎么被修辞、落在哪种美学与什么极性。所有维度平权并列，不再由旧七库充当主分类。</p>
        </div>
        <div className="t16-hero-stats">
          <div><b>{Number(stats.entryCount ?? entries.length).toLocaleString()}</b><span>词条总数</span></div>
          <div><b>{Object.keys(stats.origin ?? {}).includes('project-v16-editorial') ? (stats.origin?.['project-v16-editorial'] ?? stats.independentLexemes ?? 0) : (stats.independentLexemes ?? 0)}</b><span>独立新词条</span></div>
          <div><b>{stats.polarityValue?.rated ?? 0}</b><span>已标定极性</span></div>
          <div><b>{stats.polarityValue?.unrated ?? 0}</b><span>未标注 · 不计均值</span></div>
        </div>
      </header>

      <section className="t16-filter-board" aria-label="七维筛选：同维多选取并集，跨维取交集">
        <div className="t16-board-head">
          <div>
            <h2>七维交叉筛选</h2>
            <span>同维多选 = 任一命中（OR）</span><i>×</i><span>跨维 = 同时满足（AND）</span>
            <em>未标定极性 ≠ 0：可单选「未标注」；均值分母只含已标定词</em>
          </div>
          {(activeFilterCount > 0 || query) && (
            <button className="t16-reset" onClick={clearAll}><RotateCcw size={14}/> 清空全部（{activeFilterCount + (query ? 1 : 0)}）</button>
          )}
        </div>
        <div className="t16-search-row">
          <Search size={17}/>
          <input value={query} onChange={(e) => { setQuery(e.target.value); setLimit(48); }} placeholder="搜索词形、标签、复核说明…"/>
          {query && <button onClick={() => setQuery('')} aria-label="清空搜索"><X size={15}/></button>}
        </div>
        <div className="t16-dims">
          {dimensions.map((dim, idx) => {
            const picks = selected[dim.key] ?? [];
            const counts = dynamicCounts[dim.key] ?? {};
            const top = dim.values.filter((v) => v.active !== false);
            const values: AnyObj[] = (dim.key === 'polarityValue'
              ? [
                  ...['p3','p2','p1','p0','n1','n2','n3'].map((code) => top.find((v) => v.code === code)).filter(Boolean),
                  ...top.filter((v) => v.axis === 'composite'),
                  ...top.filter((v) => v.axis === 'arousal'),
                ]
              : top).filter(Boolean) as AnyObj[];
            return (
              <div className="t16-dim" key={dim.key}>
                <div className="t16-dim-head">
                  <b><span className="t16-num">{String(idx + 1).padStart(2, '0')}</span>{dim.label}</b>
                  {dim.description && <small>{dim.description}</small>}
                  <button type="button" className="t16-toggle" onClick={() => toggleDim(dim.key)} aria-expanded={!!openDims[dim.key]}>
                    {openDims[dim.key] ? '收起' : '展开'}筛选{picks.length ? ` · 已选 ${picks.length}` : ''}
                  </button>
                  {picks.length > 0 && (
                    <button type="button" className="t16-clear" onClick={() => clearDim(dim.key)}>清除本维</button>
                  )}
                </div>
                {openDims[dim.key] && (() => {
                  const options = values
                    .map((v: AnyObj) => ({
                      v,
                      code: dim.key === 'polarityValue' && v.axis === 'value'
                        ? `v:${POLAR_VALUES[v.code] ?? v.value}` : v.code,
                      n: counts[dim.key === 'polarityValue' && v.axis === 'value'
                        ? `v:${POLAR_VALUES[v.code] ?? v.value}` : v.code] ?? 0,
                    }))
                    .filter(({ code, n }) => n > 0 || picks.includes(code));
                  const showNull = dim.key === 'polarityValue'
                    && ((counts['v:null'] ?? 0) > 0 || picks.includes('v:null'));
                  return (
                    <div className="t16-values">
                      {dim.key === 'polarityValue' && showNull && (
                        <button
                          className={picks.includes('v:null') ? 'on' : ''}
                          title="未标注不等于 0，不进入极性均值。"
                          onClick={() => toggle(dim.key, 'v:null')}
                        >
                          未标注 <i>{counts['v:null'] ?? 0}</i>
                        </button>
                      )}
                      {options.map(({ v, code, n }) => {
                        const showLabel = dim.key === 'polarityValue' && v.axis === 'value'
                          ? `${v.code === 'p0' ? '0' : (v.code[0] === 'p' ? '+' : '−') + v.code[1]} ${v.label}`
                          : v.label;
                        return (
                          <button
                            key={v.code}
                            className={`${picks.includes(code) ? 'on' : ''} ${v.axis && v.axis !== 'base' && v.axis !== 'top' ? 'axis-tag' : ''}`}
                            title={v.definition ?? ''}
                            onClick={() => toggle(dim.key, code)}
                          >
                            {showLabel} <i>{n}</i>
                          </button>
                        );
                      })}
                      {!showNull && !options.length && <span className="t16-no-value">当前条件下无可用标签</span>}
                    </div>
                  );
                })()}
              </div>
            );
          })}
        </div>
      </section>

      <div className="t16-main">
        <section className="t16-results">
          <div className="t16-result-head">
            <div>
              <h2>当前结果 <b>{filtered.length.toLocaleString()}</b> / {entries.length.toLocaleString()} 条</h2>
              <p>每个词条同时携带七维；点开右侧画像查看全部标签、定义与复核证据。</p>
            </div>
            <span>
              标注覆盖：已逐词复核 {stats.annotationStatus?.reviewed ?? 0}
              {' · '}初标待审 {stats.annotationStatus?.provisional ?? 0}
              {' · '}语境依赖 {stats.annotationStatus?.context_dependent ?? 0}
              {' · '}不适用 {stats.annotationStatus?.not_applicable ?? 0}
              {' · '}未标注 {stats.annotationStatus?.unrated ?? 0}
            </span>
          </div>
          <div className="t16-wordgrid">
            {visible.map((e) => (
              <button key={e.id} className={`t16-word ${activeId === e.id ? 'on' : ''}`} onClick={() => setActiveId(e.id)}>
                <b>{e.word}</b>
                <span>{e.origin === 'project-v16-editorial' ? '独立新词' : (STATUS_LABEL[e.annotationStatus] ?? '未标注')}</span>
                <i className={`tone-${(e.polarityValue ?? 'n') > 0 ? 'p' : (e.polarityValue ?? 0) < 0 ? 'n' : e.polarityValue === 0 ? 'z' : 'u'}`}>
                  <span title={e.polarityValue === null ? '未标注不等于 0，不计入极性均值' : '数值极性'}>
                    {fmtValue(e.polarityValue)}
                  </span>
                </i>
              </button>
            ))}
          </div>
          {!visible.length && <div className="t16-empty">当前筛选组合没有词条。放宽一个维度试试，或清空全部条件。</div>}
          {filtered.length > limit && (
            <button className="t16-more" onClick={() => setLimit((n) => n + 60)}>再显示 {Math.min(60, filtered.length - limit)} 条</button>
          )}
        </section>

        <aside className="t16-profile" aria-live="polite">
          {!activeEntry ? (
            <div className="t16-profile-placeholder">
              <div className="t16-glyph">七</div>
              <h3>七维词画像</h3>
              <p>从左侧任选一个词条。画像将同时展开词性、描写对象、客观领域、领域细分、意象功能、美学基调与数值极性；复合极性会保留褒贬同现、语境反转、苦乐交织等标记。</p>
            </div>
          ) : (
            <>
              <div className="t16-profile-top">
                <div>
                  <small>WORD PROFILE · 七维词画像</small>
                  <h2>{activeEntry.word}</h2>
                  <p>{activeEntry.gloss ?? activeEntry.reviewNote ?? '词条同时归入下列维度，各标签均可多选；不带语义方向的标签留空即透明。'}</p>
                </div>
                <button onClick={() => setActiveId(null)} aria-label="关闭词画像"><X size={17}/></button>
              </div>
              <div className="t16-profile-meta">
                <span>复核状态 <b>{STATUS_LABEL[activeEntry.annotationStatus] ?? activeEntry.annotationStatus ?? '—'}</b></span>
                <span>置信度 <b>{activeEntry.confidence ?? '—'}</b></span>
                <span>来源 <b>{activeEntry.origin === 'project-v16-editorial' ? '项目独立词条' : '内置词二次标注'}</b></span>
                <span>ID <b>{activeEntry.id}</b></span>
              </div>
              <div className="t16-profile-grid">
                {profileDims.map((d) => {
                  const dim = dimByKey[d.key];
                  const vals: string[] = activeEntry[d.key] ?? [];
                  return (
                    <div className="t16-profile-dim" key={d.key}>
                      <div className="t16-pdi"><span>{d.icon}</span><b>{d.label}</b><small>{vals.length} 个标签</small></div>
                      <div className="t16-pvalues">
                        {vals.length ? vals.map((code) => (
                          <span className="t16-pvalue" key={code} title={dim?.values?.find((v: AnyObj) => v.code === code)?.definition ?? ''}>
                            {valueLabel(dim, code)}
                            {axisOf(dim, code) && <em>{axisOf(dim, code)}</em>}
                          </span>
                        )) : <span className="t16-none">空集：这个词没有该维度的合适标签（≠ 其他词没有）</span>}
                      </div>
                    </div>
                  );
                })}
                <div className="t16-profile-dim t16-polar-dim">
                  <div className="t16-pdi"><span>±</span><b>数值极性（−3 … +3）</b><small>未标注不是 0</small></div>
                  <div className="t16-polar-line">
                    <strong className={`pv-${(activeEntry.polarityValue ?? 99) >= 0 ? 'p' : 'n'}`}>{fmtValue(activeEntry.polarityValue)}</strong>
                    <div>
                      <span>{(activeEntry.polarityTags ?? []).length ? activeEntry.polarityTags.map((t: string) => valueLabel(dimByKey.polarityValue, t)).join(' · ') : '无复合或唤醒标记'}</span>
                      <small>依据：{activeEntry.polarityBasis ?? 'unrated'} · 只有已标定值参与均值，未标注保留为空。</small>
                    </div>
                  </div>
                </div>
              </div>
              {(activeEntry.functionEvidence ?? []).length > 0 && (
                <div className="t16-evidence">
                  <h4>意象功能的语境证据</h4>
                  {(activeEntry.functionEvidence as AnyObj[]).map((ev, i) => (
                    <div key={i}><b>{valueLabel(dimByKey.imageryFunctions, ev.code)}</b><small>置信度 {ev.confidence}</small><p>「{ev.example}」</p></div>
                  ))}
                </div>
              )}
              {activeEntry.note && <div className="t16-review-note"><b>复核备注</b><p>{activeEntry.note}</p></div>}
            </>
          )}
        </aside>
      </div>

      <footer className="t16-foot">
        <b>本体版本 {catalog.taxonomyVersion ?? '2.0.0'} · Schema {catalog.schemaVersion}</b>
              <span>{catalog.method ?? 'v1.6 本体迁移初标'}</span>
        <span>七维分别为：词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性。旧七库字段仅作迁移兼容，不再主导本页。</span>
      </footer>
    </div>
  );
}
