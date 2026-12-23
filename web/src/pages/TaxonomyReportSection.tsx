import { useMemo, useState } from 'react';
import '../styles/taxonomy-v16.css';

type Row = { code?: string; label?: string; count?: number; share?: number; value?: number; tone?: string; examples?: string[] };
type Hit = { count: number; occurrences?: { paragraphIndex: number }[]; facets?: Record<string, any> | null };

const ORDER = ['pos', 'descriptionObjects', 'domains', 'domainSubdomains', 'imageryFunctions', 'aestheticTones'];

function labelOf(dim: any, code: string) {
  return dim?.values?.find((v: any) => v.code === code)?.label ?? code;
}
function polarText(v: any) {
  if (v === null || v === undefined) return '未标注';
  return v > 0 ? `+${v}` : String(v);
}

export default function TaxonomyReportSection({ data, onLocate }: {
  data: { facets: any | null };
  onLocate: (position: number) => void;
}) {
  const facets = data.facets;
  const [selected, setSelected] = useState<{ dim: string; code: string } | null>(null);
  const [activeWord, setActiveWord] = useState<string | null>(null);
  const words = useMemo(
    () => Object.entries((facets?.words ?? {}) as Record<string, Hit>)
      .sort((a, b) => b[1].count - a[1].count || a[0].localeCompare(b[0], 'zh-Hans-CN')),
    [facets],
  );

  if (!facets) {
    return (
      <section id="report-facets" className="report-section tr16-report">
        <div className="t16-empty">这份报告尚无七维标签快照；重新审校后即可查看词画像、覆盖情况与极性分布。</div>
      </section>
    );
  }
  const dims: any[] = facets.dimensions ?? [];
  const dimByKey = Object.fromEntries(dims.map((d) => [d.key, d]));
  const summary = facets.summary ?? {};
  const polar = summary.polarity ?? {};
  const coverage = summary.coverage ?? {};
  const hits = words.filter(([, item]) => {
    if (!selected) return true;
    const fs = item.facets;
    if (!fs) return false;
    if (selected.dim === 'polarityValue') return `v:${fs.polarityValue}` === selected.code || (fs.polarityTags ?? []).includes(selected.code);
    return (fs[selected.dim] ?? []).includes(selected.code);
  });
  const currentName = activeWord && hits.some(([w]) => w === activeWord) ? activeWord : hits[0]?.[0] ?? null;
  const current = currentName ? words.find(([w]) => w === currentName)?.[1] ?? null : null;
  const emptyFacet = { pos: [], descriptionObjects: [], domains: [], domainSubdomains: [], imageryFunctions: [], aestheticTones: [], polarityValue: null, polarityTags: [], annotationStatus: '未映射' };
  const fs: Record<string, any> = current?.facets ?? emptyFacet;
  const dimRows: Record<string, Row[]> = Object.fromEntries(ORDER.map((key) => [key, summary[key] ?? summary.byDimension?.[key] ?? []]));

  function pick(dim: string, code: string) {
    setSelected((old) => old?.dim === dim && old.code === code ? null : { dim, code });
  }

  return (
    <section id="report-facets" className="report-section tr16-report">
      <div className="tr16-head">
        <div>
          <small>TAXONOMY 2.0 · 七维词库画像</small>
          <h2>七维平权，每个命中词都有完整画像</h2>
          <p>词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性同时成立。点击任一分布条或词条即可在本次报告中定位；空集只表示未找到合适标签，不当作“没有意象”。</p>
        </div>
        <div className="tr16-kpis">
          <div><b>{summary.markCount ?? 0}</b><span>命中词次</span></div>
          <div><b>{summary.uniqueWords ?? words.length}</b><span>不同词</span></div>
          <div><b>{polar.rated ?? 0}</b><span>已标定极性</span></div>
          <div><b>{polar.unrated ?? 0}</b><span>未标注 · 不计均值</span></div>
          <div><b>{polar.average ?? '—'}</b><span>平均极性（仅已标定）</span></div>
        </div>
      </div>
      <div className="tr16-note">
        标签覆盖率 {coverage.taggedRate ?? 0}% · 已映射 {coverage.mappedHits ?? 0} / {coverage.markCount ?? 0} 处
        · 未映射 {coverage.unmappedHits ?? 0} 处 · 标注状态：{Object.entries(summary.annotationStatus ?? summary.valueCounts?.annotationStatus ?? {}).map(([k, v]) => `${k} ${v}`).join(' / ') || '—'}
        · 每个标签只给语义依据，不能自动当成情节事实。
      </div>
      <div className="tr16-dimgrid">
        {ORDER.map((key) => {
          const dim = dimByKey[key];
          const rows = [...(dimRows[key] ?? [])].sort((a, b) => (b.count ?? 0) - (a.count ?? 0));
          const max = Math.max(1, ...rows.map((r) => r.count ?? 0));
          return (
            <article className="tr16-dimcard" key={key}>
              <h3>{dim?.label ?? key} <small>{rows.length} 种命中</small></h3>
              {rows.slice(0, 7).map((row) => {
                const code = String(row.code ?? '');
                return (
                  <button key={code} title={`${row.label ?? code}：${row.share ?? 0}%`}
                    className={selected?.dim === key && selected.code === code ? 'on' : ''}
                    onClick={() => pick(key, code)}>
                    <span>{row.label ?? code}</span><i><em style={{ width: `${((row.count ?? 0) / max) * 100}%` }} /></i><b>{row.count ?? 0}</b>
                  </button>
                );
              })}
              {!rows.length && <small>本次未命中此维标签</small>}
            </article>
          );
        })}
        <article className="tr16-dimcard tr16-polarcard">
          <h3>数值极性 <small>−3 … +3 / null</small></h3>
          {(polar.distribution ?? []).map((row: Row) => {
            const code = `v:${row.value}`;
            return (
              <button key={row.code ?? code} title={`${row.label}：${row.share ?? 0}%`}
                className={selected?.dim === 'polarityValue' && selected.code === code ? 'on' : ''}
                onClick={() => pick('polarityValue', code)}>
                <span>{polarText(row.value)} {row.label}</span><i><em style={{ width: `${Math.min(100, row.share ?? 0)}%` }} /></i><b>{row.count ?? 0}</b>
              </button>
            );
          })}
          <small>{polar.note ?? '未标注不是 0，不参与平均极性。'}</small>
        </article>
      </div>

      <div className="tr16-workspace">
        <div className="tr16-hits">
          <div className="tr16-subhead">
            <h3>本次命中词 <b>{hits.length}</b>{selected ? ` · 已筛「${labelOf(dimByKey[selected.dim], selected.code.replace(/^v:/, ''))}」` : ''}</h3>
            {selected && <button onClick={() => setSelected(null)}>清除筛选</button>}
          </div>
          <div className="tr16-hitgrid">
            {hits.map(([word, item]) => (
              <button key={word} className={currentName === word ? 'on' : ''} onClick={() => setActiveWord(word)}>
                <b>{word}</b><span>×{item.count}</span>
                <i className={(item.facets?.polarityValue ?? 0) > 0 ? 'p' : (item.facets?.polarityValue ?? 0) < 0 ? 'n' : 'u'}>{item.facets ? polarText(item.facets.polarityValue) : '未映射'}</i>
              </button>
            ))}
          </div>
          {!hits.length && <div className="t16-empty">该标签在本次报告中暂无可展示的命中词。</div>}
        </div>
        <aside className="tr16-profile">
          {current && (
            <>
              <div className="tr16-profilehead">
                <div><small>WORD PROFILE · 本次报告词画像</small><h3>{currentName} <span>×{current.count}</span></h3></div>
                {current.occurrences?.[0] && <button onClick={() => onLocate(current.occurrences![0].paragraphIndex)}>在原文定位 →</button>}
              </div>
              <div className="tr16-profilerows">
                {ORDER.map((key) => (
                  <div key={key}>
                    <b>{dimByKey[key]?.label ?? key}</b>
                    <span>{(fs[key] ?? []).length ? fs[key].map((c: string) => labelOf(dimByKey[key], c)).join(' · ') : '空集'}</span>
                  </div>
                ))}
                <div className="tr16-profilepolar">
                  <b>数值极性</b>
                  <span><strong>{polarText(fs.polarityValue)}</strong> {(fs.polarityTags ?? []).map((c: string) => labelOf(dimByKey.polarityValue, c)).join(' · ') || '无复合/唤醒标记'}
                    <small>依据：{fs.polarityBasis ?? '—'} · 标注状态：{fs.annotationStatus ?? '—'}</small></span>
                </div>
              </div>
              {(fs.functionEvidence ?? []).length > 0 && (
                <div className="tr16-evidence">
                  {fs.functionEvidence.map((ev: any, i: number) => (
                    <p key={i}><b>{labelOf(dimByKey.imageryFunctions, ev.code)}</b>「{ev.example}」<small>置信度 {ev.confidence}</small></p>
                  ))}
                </div>
              )}
              {fs.note && <p className="tr16-review">复核备注：{fs.note}</p>}
            </>
          )}
        </aside>
      </div>
    </section>
  );
}
