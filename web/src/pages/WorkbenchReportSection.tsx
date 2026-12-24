import './workbench-report.css';

type WBStatus = 'pass' | 'warn' | 'fail' | 'off';

interface WbRow {
  key: string;
  label: string;
  target: number | null;
  actual: number | null;
  diff: number | null;
  count: number;
  status: WBStatus;
  score?: number | null;
}

interface WbUnit {
  key?: string;
  label?: string;
  title?: string;
  enabled?: boolean;
  status?: WBStatus;
  score?: number | null;
  rows?: WbRow[];
  empty?: boolean;
  totalRated?: number;
  totalHits?: number;
  topWords?: Array<{ word: string; count: number }>;
}

interface WbContribution {
  group: string;
  key: string;
  label: string;
  score: number;
  status: WBStatus;
  target?: number | null;
  actual?: number | null;
}

export interface WbWorkbench {
  schemaVersion?: string;
  score: number | null;
  verdict?: string;
  verdictLabel?: string;
  summary?: string;
  passCount?: number;
  warnCount?: number;
  failCount?: number;
  enabledRuleCount?: number;
  methodNote?: string;
  composition?: WbUnit;
  globalPolarity?: WbUnit & { average?: number | null; unrated?: number; totalHits?: number; totalRated?: number };
  characters?: WbUnit[];
  scenes?: WbUnit[];
  repetition?: any;
  sentenceDiversity?: any;
  contributions?: WbContribution[];
  tendencyMeta?: { characterEnabled?: boolean; sceneEnabled?: boolean; unattributedCount?: number; unattributedTopWords?: any[] };
}

const STATUS_LABEL: Record<WBStatus, string> = {
  pass: '达标',
  warn: '有偏差',
  fail: '未达标',
  off: '未启用',
};

function statusLabel(status?: WBStatus) {
  return STATUS_LABEL[status ?? 'off'] ?? '未启用';
}

function pct(value: number | null | undefined) {
  return value === null || value === undefined ? '—' : `${value}%`;
}

function signed(value: number | null | undefined) {
  if (value === null || value === undefined) return '—';
  return value > 0 ? `+${value}` : String(value);
}

function UnitRows({ rows, empty, hint }: { rows: WbRow[]; empty?: boolean; hint?: string }) {
  const active = rows.filter((row) => row.status !== 'off');
  const max = Math.max(1, ...active.flatMap((row) => [row.target ?? 0, row.actual ?? 0]));
  if (empty) {
    return <p className="wb17-emptyline">本组没有已标定的数值极性命中，不作达成度判定，也不拉低总分。</p>;
  }
  return (
    <>
      <div className="wb17-rows">
        {rows.map((row) => {
          const target = row.target ?? 0;
          const actual = row.actual ?? 0;
          return (
            <div className={`wb17-row is-${row.status}`} key={row.key}>
              <div className="wb17-row__top">
                <b>{row.label}</b>
                <span className={`wb17-badge is-${row.status}`}>{statusLabel(row.status)}</span>
              </div>
              {row.status !== 'off' ? (
                <>
                  <div className="wb17-bars" aria-label={`${row.label}：目标 ${pct(row.target)}，实际 ${pct(row.actual)}`}>
                    <div className="wb17-bar wb17-bar--target" title={`目标 ${pct(row.target)}`}>
                      <i style={{ width: `${Math.min(100, (target / max) * 100)}%` }} />
                    </div>
                    <div className="wb17-bar wb17-bar--actual" title={`实际 ${pct(row.actual)}`}>
                      <i style={{ width: `${Math.min(100, (actual / max) * 100)}%` }} />
                    </div>
                  </div>
                  <div className="wb17-row__nums">
                    <span>目标 <b>{pct(row.target)}</b></span>
                    <span>实测 <b>{pct(row.actual)}</b></span>
                    <span>偏差 <b>{signed(row.diff)}</b> 个点</span>
                    <span className="wb17-row__count">命中 {row.count ?? 0} 次</span>
                  </div>
                </>
              ) : (
                <p className="wb17-row__off">此桶已关闭，目标与实际占比都不参与分母。</p>
              )}
            </div>
          );
        })}
      </div>
      {hint && <p className="wb17-hint">{hint}</p>}
    </>
  );
}

function UnitCard({ title, kicker, unit, variant = 'three' }: {
  title: string;
  kicker?: string;
  unit?: WbUnit | null;
  variant?: 'three' | 'composition';
}) {
  if (!unit) return null;
  const rows = unit.rows ?? [];
  const score = unit.score;
  const isEmpty = Boolean(unit.empty);
  const topWords = unit.topWords ?? [];
  return (
    <article className={`wb17-card wb17-card--${variant} is-${isEmpty ? 'off' : unit.status ?? 'off'}`}>
      <header className="wb17-card__head">
        <div>
          {kicker && <small>{kicker}</small>}
          <h3>{title}</h3>
        </div>
        <div className="wb17-card__mark">
          <span className={`wb17-badge is-${isEmpty ? 'off' : unit.status ?? 'off'}`}>{isEmpty ? '无样本' : statusLabel(unit.status)}</span>
          <strong>{isEmpty || score === null || score === undefined ? '—' : score}<small>分</small></strong>
        </div>
      </header>
      <UnitRows
        rows={rows}
        empty={unit.empty}
        hint={variant === 'composition' ? '配比按七维标签投影：引号内是对白，引号外按分句命中的标签归类。' : undefined}
      />
      {topWords.length > 0 && (
        <div className="wb17-wordlist">
          <span>高频词</span>
          {topWords.slice(0, 6).map((item) => <i key={item.word}>{item.word} ×{item.count}</i>)}
        </div>
      )}
    </article>
  );
}

export default function WorkbenchReportSection({ data }: { data: { workbench?: WbWorkbench | null } }) {
  const wb = data.workbench;
  if (!wb || wb.schemaVersion === undefined) {
    return (
      <section id="report-workbench" className="report-section wb17-report">
        <div className="wb17-missing">
          这份报告生成于「作者工作台」重建之前，尚无自设目标达成度。返回工作台重新审校后，此处会按七维词库重新计算配比、倾向、句式与重复。
        </div>
      </section>
    );
  }
  const hasScore = wb.score !== null && wb.score !== undefined;
  const sentence = wb.sentenceDiversity ?? {};
  const repetition = wb.repetition ?? {};
  const chars = wb.characters ?? [];
  const scenes = wb.scenes ?? [];
  const meta = wb.tendencyMeta ?? {};
  const contributions = wb.contributions ?? [];
  return (
    <section id="report-workbench" className="report-section wb17-report">
      <div className="wb17-head">
        <div>
          <small>AUTHOR WORKBENCH · 作者工作台</small>
          <h2>这把尺子量什么，由你定</h2>
          <p>配比、角色与场景倾向、句式和重复限制都已经回到工作台；下面的实测、差值、判定和分数只对照你亲手设定的目标。词库给出可复核的标签证据，软件不替作者规定文学标准。</p>
        </div>
        <div className="wb17-scorebox">
          <span>综合达成度</span>
          <div className="wb17-scorebox__line">
            <strong>{hasScore ? wb.score : '—'}</strong>
            <small>/ 100</small>
          </div>
          <em className={`is-${hasScore ? (wb.verdict === 'good' ? 'pass' : wb.verdict === 'ok' ? 'warn' : 'fail') : 'off'}`}>{wb.verdictLabel || (hasScore ? '' : '未启用目标')}</em>
        </div>
      </div>

      <div className="wb17-note">
        {wb.summary} 分数 = 所有已启用且可计算的子规则得分等权平均；未启用或没有已标定命中的项，不参与平均。
        <span>启用 {wb.enabledRuleCount ?? contributions.length} 项 · 达标 {wb.passCount ?? 0} · 有偏差 {wb.warnCount ?? 0} · 未达标 {wb.failCount ?? 0}</span>
      </div>

      <UnitCard title="叙事要素配比" kicker="COMPOSITION · 从七维标签投影" unit={wb.composition} variant="composition" />

      <div className="wb17-grid">
        <UnitCard title="全篇极性分布" kicker="WHOLE TEXT · 新数值极性 −3…+3" unit={wb.globalPolarity} />
        <article className={`wb17-card wb17-card--plain is-${sentence.status ?? 'off'}`}>
          <header className="wb17-card__head">
            <div><small>SENTENCE RHYTHM · 作者设的窗口与上限</small><h3>句式多样性</h3></div>
            <div className="wb17-card__mark"><span className={`wb17-badge is-${sentence.status ?? 'off'}`}>{statusLabel(sentence.status)}</span><strong>{sentence.score ?? '—'}<small>分</small></strong></div>
          </header>
          <p className="wb17-copy">
            连续 {sentence.windowSize ?? '—'} 句对白内，同一句式上限 {sentence.maxRepeat ?? '—'} 次。
            共识别 {sentence.totalLines ?? '—'} 句对白、{sentence.patternCount ?? '—'} 种句式；违规窗口 {Array.isArray(sentence.violations) ? sentence.violations.length : 0} 个。
          </p>
          <p className="wb17-hint">{sentence.detail || sentence.summary}</p>
        </article>
      </div>

      <div className="wb17-grid">
        <article className={`wb17-card wb17-card--plain is-${repetition.status ?? 'off'}`}>
          <header className="wb17-card__head">
            <div><small>REPETITION · 按七维命中词次重算</small><h3>用词重复限制</h3></div>
            <div className="wb17-card__mark"><span className={`wb17-badge is-${repetition.status ?? 'off'}`}>{statusLabel(repetition.status)}</span><strong>{repetition.score ?? '—'}<small>分</small></strong></div>
          </header>
          <div className="wb17-minirows">
            {[
              ['占比上限', repetition.share],
              ['次数上限', repetition.count],
            ].map(([label, raw]) => {
              const unit = raw || {};
              return (
                <div key={label as string} className="wb17-minirow">
                  <span>{label}</span>
                  <b>{unit.enabled ? `${unit.limit ?? '—'}${label === '占比上限' ? '%' : ' 次'}` : '未启用'}</b>
                  <em className={`wb17-badge is-${unit.status ?? 'off'}`}>{statusLabel(unit.status)}</em>
                </div>
              );
            })}
          </div>
          <div className="wb17-wordlist">
            {(repetition.topWords ?? []).slice(0, 8).map((item: any) => (
              <i key={item.word} className={item.overShare || item.overCount ? 'is-over' : ''}>{item.word} ×{item.count} · {item.share}%</i>
            ))}
          </div>
          <p className="wb17-hint">占比 = 该词命中次数 ÷ 全部七维命中次数 ×100%；各标签共用同一分母，不分别归一。</p>
        </article>

        <article className="wb17-card wb17-card--plain">
          <header className="wb17-card__head">
            <div><small>SCORING · 只是与自己的约定对照</small><h3>综合分怎么来</h3></div>
          </header>
          <p className="wb17-copy">每个子项先看与目标相差几个百分点：相差 0–2 点得 100 分，之后每多 1 点扣 5 分，封底 0 分。差距 ≤5 点达标、≤12 点提醒、再大就是未达标。综合分是所有启用项的等权平均。</p>
          <p className="wb17-hint">它衡量「这篇稿子离你的预期有多远」，不是文学质量分。改目标、关掉某项或调整滑杆，分数就会随之改变；作者也可以完全关掉某项。</p>
        </article>
      </div>

      <div className="wb17-tendency-head">
        <div>
          <small>CHARACTERS &amp; SCENES · 只数已标定的新数值极性</small>
          <h3>角色与场景倾向</h3>
          <p>正值 → 正面，0 → 中性，负值 → 负面；null 未标注不参与，也不按 0 计。关闭整组或某个角色后，不做达标判定，也不计入综合分。</p>
        </div>
        {meta.unattributedCount ? (
          <div className="wb17-unattr">
            未归属到角色的已标定词次 <b>{meta.unattributedCount}</b> 个，不参与角色判定。
          </div>
        ) : null}
      </div>

      {meta.characterEnabled === false ? (
        <p className="wb17-emptyline">角色倾向组已关闭；打开后可按每个角色分别设定三桶目标。</p>
      ) : chars.length > 0 ? (
        <div className="wb17-tendency-grid">
          {chars.map((unit) => <UnitCard key={unit.key ?? unit.title} title={unit.title ?? unit.label ?? '角色'} kicker="CHARACTER · 角色倾向" unit={unit} />)}
        </div>
      ) : (
        <p className="wb17-emptyline">还没为这一章添加主要对话人物，因而没有角色倾向可计算。</p>
      )}

      {meta.sceneEnabled === false ? (
        <p className="wb17-emptyline">场景倾向组已关闭；打开后可分别设定每个场景的三桶目标。</p>
      ) : scenes.length > 0 ? (
        <div className="wb17-tendency-grid">
          {scenes.map((unit) => <UnitCard key={unit.key ?? unit.title} title={unit.title ?? '场景'} kicker="SCENE · 场景倾向" unit={unit} />)}
        </div>
      ) : (
        <p className="wb17-emptyline">尚未识别出独立场景；报告只把引号外、描写对象带环境或感官维度的词所在段落作为场景锚点。</p>
      )}

      <details className="wb17-breakdown">
        <summary>展开 {contributions.length} 项计分明细</summary>
        <div className="wb17-breakdown__grid">
          {contributions.map((item) => (
            <div key={`${item.group}-${item.key}`}>
              <span>{item.label}</span>
              <b>{item.score} 分</b>
              <em className={`wb17-badge is-${item.status}`}>{statusLabel(item.status)}</em>
            </div>
          ))}
        </div>
      </details>

      <p className="wb17-method"><b>口径</b>{wb.methodNote}</p>
    </section>
  );
}
