import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import {
  Archive,
  ArrowUpRight,
  BookOpen,
  CalendarDays,
  Check,
  Clock,
  Download,
  FolderOpen,
  LoaderCircle,
  PenLine,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { useApp } from '../lib/app-context';
import type { DeleteReportsResult, ToastOptions } from '../lib/app-context';
import { api } from '../lib/api';
import { AUTHOR_VERDICTS, VERDICT_LABELS, VERDICT_TONE, isAuthorVerdict } from '../lib/constants';
import type { Report, ReportSummary } from '../lib/types';
import { Badge, Button, ConfirmDialog, EmptyState, IconButton } from '../components/ui';
import { cn, formatDateTime, formatRelativeTime } from '../lib/utils';

type Verdict = Report['verdict'];
type SortKey = 'newest' | 'oldest' | 'score-desc' | 'score-asc';

const LEGACY_VERDICTS: Verdict[] = ['excellent', 'good', 'needs_work', 'off_track'];
const VERDICT_ORDER: Verdict[] = [...AUTHOR_VERDICTS, ...LEGACY_VERDICTS];

/** 缺失/空分数不伪装成 0 分；旧报告仍是 0–100 的有限数。 */
function numericScore(score: number | null | undefined): number | null {
  return typeof score === 'number' && Number.isFinite(score) ? score : null;
}

const SORT_LABELS: Record<SortKey, string> = {
  newest: '最近审校优先',
  oldest: '最早审校优先',
  'score-desc': '得分从高到低',
  'score-asc': '得分从低到高',
};

/* ------------------------------------------------------------------ */
/* 可撤回的“临时清除”队列                                              */
/*                                                                     */
/* 确认删除后只把报告从列表里临时遮住，8 秒撤销窗口内绝不调用后端。     */
/* 到期 / 切换页面（卸载）/ 关闭页签时才真正提交；失败则释放遮挡，       */
/* 让原列表原样回来。队列放在模块级，所以同一会话里切走再切回也看得见。  */
/* ------------------------------------------------------------------ */

const UNDO_WINDOW_MS = 8000;
const UNDO_TOAST_MS = 9000;

interface DeletionRuntime {
  deleteReports: (ids: string[], options?: { keepalive?: boolean }) => Promise<DeleteReportsResult>;
  toast: (message: string, options?: ToastOptions) => number;
  dismissToast: (id: number) => void;
}

interface PendingDeletion {
  token: number;
  ids: string[];
  count: number;
  deadline: number;
  timer: number | null;
  toastId: number | null;
  status: 'pending' | 'committing';
  runtime: DeletionRuntime;
}

const deletionStore = {
  records: new Map<number, PendingDeletion>(),
  inFlight: new Map<number, Promise<void>>(),
  listeners: new Set<() => void>(),
  version: 0,
  seq: 0,
};

function notifyDeletionStore() {
  deletionStore.version += 1;
  deletionStore.listeners.forEach((listener) => listener());
}

function subscribeDeletionStore(listener: () => void): () => void {
  deletionStore.listeners.add(listener);
  return () => {
    deletionStore.listeners.delete(listener);
  };
}

function getDeletionVersion(): number {
  return deletionStore.version;
}

interface DeletionSnapshot {
  masked: Set<string>;
  pendingCount: number;
  committingCount: number;
  soonestDeadline: number;
}

function snapshotDeletionStore(): DeletionSnapshot {
  const masked = new Set<string>();
  let pendingCount = 0;
  let committingCount = 0;
  let soonestDeadline = Number.POSITIVE_INFINITY;
  deletionStore.records.forEach((record) => {
    record.ids.forEach((id) => masked.add(id));
    if (record.status === 'pending') {
      pendingCount += 1;
      soonestDeadline = Math.min(soonestDeadline, record.deadline);
    } else {
      committingCount += 1;
    }
  });
  return { masked, pendingCount, committingCount, soonestDeadline };
}

/** 撤销：只对仍在撤销窗口内（pending）的记录生效；重复点击/过期点击一律忽略。 */
function undoDeletion(token: number): void {
  const record = deletionStore.records.get(token);
  if (!record || record.status !== 'pending') return;
  if (record.timer !== null) {
    window.clearTimeout(record.timer);
    record.timer = null;
  }
  deletionStore.records.delete(token);
  notifyDeletionStore();
  if (record.toastId !== null) record.runtime.dismissToast(record.toastId);
  record.runtime.toast(`已恢复 ${record.count} 份报告，列表已还原。`, { tone: 'success' });
}

/** 立即提交一份或多份“待撤销”的删除；已经提交中的不会重复调用后端。 */
function commitDeletion(token: number, options?: { keepalive?: boolean }): Promise<void> {
  const existing = deletionStore.inFlight.get(token);
  if (existing) return existing;
  const record = deletionStore.records.get(token);
  if (!record) return Promise.resolve();
  // 撤销窗口内（pending）才真正开始提交；一旦开始提交，再点撤销也不会生效。
  if (record.status !== 'pending') return Promise.resolve();

  if (record.timer !== null) {
    window.clearTimeout(record.timer);
    record.timer = null;
  }
  record.status = 'committing';
  if (record.toastId !== null) {
    record.runtime.dismissToast(record.toastId);
    record.toastId = null;
  }
  notifyDeletionStore();

  const task = (async () => {
    try {
      const result = await record.runtime.deleteReports(record.ids, options);
      if (!result.ok) throw new Error(result.error || '删除请求未能完成');
      deletionStore.records.delete(token);
      notifyDeletionStore();
      record.runtime.toast(`已彻底删除 ${record.count} 份报告。`, { tone: 'success' });
    } catch (error) {
      // 失败：释放遮挡，让报告按原来的顺序回到列表里。
      deletionStore.records.delete(token);
      notifyDeletionStore();
      const raw = error instanceof Error && error.message ? error.message : '本地服务没有响应';
      // 底层错误文案本身可能已带句号（如网络错误），去掉尾部标点，避免「重试。。已恢复」。
      const message = raw.replace(/[。.!！?？\s]+$/u, '');
      record.runtime.toast(`删除失败：${message}。已恢复 ${record.count} 份报告。`, { tone: 'error' });
    }
  })();

  deletionStore.inFlight.set(token, task);
  void task.then(
    () => {
      if (deletionStore.inFlight.get(token) === task) deletionStore.inFlight.delete(token);
    },
    () => {
      if (deletionStore.inFlight.get(token) === task) deletionStore.inFlight.delete(token);
    },
  );
  return task;
}

/** 把当前所有仍在倒计时的删除立刻提交（切页 / 卸载 / 关闭页签时用）。 */
function flushPendingDeletions(options?: { keepalive?: boolean }): Promise<void> {
  const tasks: Promise<void>[] = [];
  deletionStore.records.forEach((record) => {
    if (record.status === 'pending') tasks.push(commitDeletion(record.token, options));
  });
  return Promise.all(tasks).then(() => undefined);
}

function waitForInFlightDeletions(): Promise<void> {
  if (deletionStore.inFlight.size === 0) return Promise.resolve();
  return Promise.allSettled(Array.from(deletionStore.inFlight.values())).then(() => undefined);
}

function startDeletion(rawIds: string[], runtime: DeletionRuntime): number | null {
  // 已经在临时清除或提交中的报告不会被重复移除/重复提交。
  const hidden = snapshotDeletionStore().masked;
  const ids = Array.from(new Set(rawIds)).filter((id) => !hidden.has(id));
  if (ids.length === 0) return null;

  const token = ++deletionStore.seq;
  const record: PendingDeletion = {
    token,
    ids,
    count: ids.length,
    deadline: Date.now() + UNDO_WINDOW_MS,
    timer: null,
    toastId: null,
    status: 'pending',
    runtime,
  };
  deletionStore.records.set(token, record);
  record.timer = window.setTimeout(() => {
    void commitDeletion(token);
  }, UNDO_WINDOW_MS);
  record.toastId = runtime.toast(`已临时清除 ${ids.length} 份报告，8 秒内可撤销`, {
    action: { label: '撤销', onClick: () => undoDeletion(token) },
    duration: UNDO_TOAST_MS,
  });
  notifyDeletionStore();
  return token;
}

function dateParts(iso: string): { day: string; ym: string; time: string } {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return { day: '—', ym: '—', time: '' };
  return {
    day: String(date.getDate()).padStart(2, '0'),
    ym: `${date.getFullYear()}.${String(date.getMonth() + 1).padStart(2, '0')}`,
    time: `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`,
  };
}

function ScoreRing({ score, verdict }: { score: number | null; verdict: Verdict }) {
  const safe = score === null ? null : Math.max(0, Math.min(100, Math.round(score)));
  const radius = 27;
  const circumference = 2 * Math.PI * radius;
  const dash = ((safe ?? 0) / 100) * circumference;
  return (
    <div
      className={cn('history-score', `history-score--${verdict}`, safe === null && 'history-score--unset')}
      role="img"
      aria-label={safe === null ? '尚未启用可计算目标，无达成度得分' : `作者目标达成度 ${safe} 分（满分 100 分）`}
    >
      <svg viewBox="0 0 68 68" aria-hidden="true">
        <circle className="history-score__track" cx="34" cy="34" r={radius} />
        <circle
          className="history-score__bar"
          cx="34"
          cy="34"
          r={radius}
          strokeDasharray={`${dash} ${circumference}`}
        />
      </svg>
      <span className="history-score__num">{safe === null ? '—' : safe}</span>
    </div>
  );
}

function HistoryCard({
  report,
  exporting,
  selected,
  onToggleSelect,
  onOpen,
  onExport,
  onDelete,
}: {
  report: ReportSummary;
  exporting: boolean;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  onOpen: (id: string) => void;
  onExport: (id: string) => void;
  onDelete: (report: ReportSummary) => void;
}) {
  const parts = dateParts(report.createdAt);
  const tone = VERDICT_TONE[report.verdict] ?? 'neutral';
  const verdictLabel = report.verdictLabel || VERDICT_LABELS[report.verdict] || '已审校';
  const authorScore = isAuthorVerdict(report.verdict);
  const score = numericScore(report.score);
  const title = report.title || '未命名审校';
  return (
    <article
      className={cn('history-card', `history-card--${report.verdict}`, selected && 'is-selected')}
      aria-labelledby={`history-title-${report.id}`}
      data-report-id={report.id}
      data-selected={selected ? 'true' : undefined}
    >
      <div className="history-card__date">
        <label
          className="history-check history-card__check"
          title="选择这份报告"
          onClick={(event) => event.stopPropagation()}
        >
          <input
            type="checkbox"
            checked={selected}
            onChange={() => onToggleSelect(report.id)}
            aria-label={`选择报告 ${title}`}
          />
          <span className="history-check__box" aria-hidden="true">
            <Check size={12} strokeWidth={3} />
          </span>
        </label>
        <div className="history-card__date-inner" aria-hidden="true">
          <span className="history-card__day">{parts.day}</span>
          <span className="history-card__ym">{parts.ym}</span>
          <span className="history-card__circle" />
          <span className="history-card__time">{parts.time}</span>
        </div>
      </div>

      <div className="history-card__main">
        <div className="history-card__meta">
          <span className="history-card__chapter">
            <BookOpen size={13} aria-hidden="true" />
            {report.chapterLabel || '未命名章节'}
          </span>
          <span className="history-card__meta-sep" aria-hidden="true" />
          <span className="history-card__meta-item">{report.wordCount.toLocaleString('zh-CN')} 字</span>
          <span className="history-card__meta-sep" aria-hidden="true" />
          <span className="history-card__meta-item">{formatRelativeTime(report.createdAt)}</span>
        </div>

        <h2 className="history-card__title" id={`history-title-${report.id}`}>
          <button type="button" className="history-card__title-btn" onClick={() => onOpen(report.id)}>
            {title}
          </button>
        </h2>

        <p className="history-card__excerpt">
          {report.excerpt ? `「${report.excerpt}」` : '这一份报告没有留下正文摘要。'}
        </p>

        <div className="history-card__foot">
          <div className="history-card__signals">
            <Badge tone={tone} dot>
              {verdictLabel}
            </Badge>
            {report.issueCount > 0 ? (
              <span className="history-card__issues">
                <span className="history-card__issue-dot" aria-hidden="true" />
                有 {report.issueCount} 项待改进
              </span>
            ) : (
              <span className="history-card__issues history-card__issues--clear">
                <span className="history-card__issue-dot" aria-hidden="true" />
                本次未发现明显问题
              </span>
            )}
            <span className="history-card__stamp" title={`审校时间：${formatDateTime(report.createdAt)}`}>
              <CalendarDays size={12} aria-hidden="true" />
              {formatDateTime(report.createdAt)}
            </span>
          </div>

          <div className="history-card__actions">
            <button
              type="button"
              className="btn btn--sm btn--ink history-card__open"
              onClick={() => onOpen(report.id)}
            >
              <BookOpen size={14} aria-hidden="true" />
              <span>查看报告</span>
              <ArrowUpRight size={13} aria-hidden="true" />
            </button>
            <button
              type="button"
              className="btn btn--sm btn--secondary history-card__action"
              onClick={() => onExport(report.id)}
              disabled={exporting}
              aria-label={`导出《${report.title}》的 Markdown 报告`}
            >
              <Download size={14} aria-hidden="true" />
              <span>{exporting ? '导出中…' : '导出'}</span>
            </button>
            <button
              type="button"
              className="btn btn--sm btn--ghost history-card__action history-card__delete"
              onClick={() => onDelete(report)}
              disabled={exporting}
              aria-label={`删除《${report.title}》的审校报告`}
            >
              <Trash2 size={14} aria-hidden="true" />
              <span>删除</span>
            </button>
          </div>
        </div>
      </div>

      <div className="history-card__score-wrap">
        <ScoreRing score={score} verdict={report.verdict} />
        <span className={cn('history-card__score-label', authorScore && 'history-card__score-label--author')}>
          {authorScore ? (score === null ? '尚未启用目标' : '作者目标达成度 / 100') : '旧版审校得分 / 100'}
        </span>
      </div>
    </article>
  );
}

interface PendingDeleteTarget {
  ids: string[];
  mode: 'single' | 'batch';
}

export default function HistoryPage() {
  const {
    reports,
    openReport,
    deleteReports,
    refreshReports,
    loadDemo,
    navigate,
    toast,
    dismissToast,
  } = useApp();

  const [query, setQuery] = useState('');
  const [verdict, setVerdict] = useState<'all' | Verdict>('all');
  const [sort, setSort] = useState<SortKey>('newest');
  const [pendingDelete, setPendingDelete] = useState<PendingDeleteTarget | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [selectMode, setSelectMode] = useState(false);
  const [exportingId, setExportingId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);
  const [openingFolder, setOpeningFolder] = useState(false);
  const [clock, setClock] = useState(() => Date.now());
  const selectAllRef = useRef<HTMLInputElement>(null);

  const deletionVersion = useSyncExternalStore(
    subscribeDeletionStore,
    getDeletionVersion,
    getDeletionVersion,
  );
  const deletionState = useMemo(() => snapshotDeletionStore(), [deletionVersion]);
  const maskedIds = deletionState.masked;
  const maskedCount = maskedIds.size;
  const pendingActive = deletionState.pendingCount > 0;
  const secondsLeft = pendingActive
    ? Math.min(8, Math.max(0, Math.ceil((deletionState.soonestDeadline - clock) / 1000)))
    : 0;

  const deletionRuntime = useMemo<DeletionRuntime>(
    () => ({ deleteReports, toast, dismissToast }),
    [deleteReports, toast, dismissToast],
  );

  // 重新进入 History 时先等在途提交落定，再以服务端为准刷新列表（避免旧列表盖掉刚提交的删除）。
  useEffect(() => {
    let alive = true;
    void (async () => {
      await waitForInFlightDeletions();
      if (!alive) return;
      await refreshReports();
      if (alive) setRefreshing(false);
    })();
    return () => {
      alive = false;
    };
  }, [refreshReports]);

  // 倒计时中切换页面 / 组件卸载：立即提交未到期的删除，不留“假删除”。
  useEffect(() => {
    return () => {
      void flushPendingDeletions();
    };
  }, []);

  // 关闭或刷新页签：用 keepalive 请求兜底。
  useEffect(() => {
    const handlePageHide = () => {
      void flushPendingDeletions({ keepalive: true });
    };
    window.addEventListener('pagehide', handlePageHide);
    return () => window.removeEventListener('pagehide', handlePageHide);
  }, []);

  // 只在有 pending 时走 250ms 的轻量计时，用来显示剩余秒数。
  useEffect(() => {
    if (!pendingActive) return;
    setClock(Date.now());
    const timer = window.setInterval(() => setClock(Date.now()), 250);
    return () => window.clearInterval(timer);
  }, [pendingActive]);

  const visibleReports = useMemo(
    () => reports.filter((item) => !maskedIds.has(item.id)),
    [reports, maskedIds],
  );

  const stats = useMemo(() => {
    const total = visibleReports.length;
    const scored = visibleReports.map((item) => numericScore(item.score)).filter((value): value is number => value !== null);
    const avg = scored.length
      ? Math.round(scored.reduce((sum, value) => sum + value, 0) / scored.length)
      : null;
    const counts: Record<Verdict, number> = {
      author_aligned: 0,
      author_close: 0,
      author_apart: 0,
      author_unset: 0,
      excellent: 0,
      good: 0,
      needs_work: 0,
      off_track: 0,
    };
    for (const item of visibleReports) {
      if (counts[item.verdict] !== undefined) counts[item.verdict] += 1;
    }
    const presentVerdicts = VERDICT_ORDER.filter((value) => counts[value] > 0);
    let latest: ReportSummary | null = null;
    for (const item of visibleReports) {
      if (!latest || new Date(item.createdAt).getTime() > new Date(latest.createdAt).getTime()) latest = item;
    }
    return { total, avg, counts, latest, presentVerdicts };
  }, [visibleReports]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    let list = [...visibleReports];
    if (q) {
      list = list.filter((item) =>
        [item.title, item.chapterLabel, item.excerpt, item.verdictLabel]
          .filter(Boolean)
          .some((value) => value.toLowerCase().includes(q)),
      );
    }
    if (verdict !== 'all') list = list.filter((item) => item.verdict === verdict);
    // 同一秒内存档的报告 createdAt 相同；用服务端返回顺序（最新在前）做稳定的次序兜底，
    // 让「最早审校优先」是「最近审校优先」的严格逆序，而不是依赖引擎排序稳定性。
    const baseOrder = new Map(reports.map((item, index) => [item.id, index]));
    const orderOf = (item: ReportSummary) => baseOrder.get(item.id) ?? 0;
    list.sort((a, b) => {
      const ta = new Date(a.createdAt).getTime();
      const tb = new Date(b.createdAt).getTime();
      switch (sort) {
        case 'oldest':
          return ta - tb || orderOf(b) - orderOf(a);
        case 'score-desc':
        case 'score-asc':
          {
            const sa = numericScore(a.score);
            const sb = numericScore(b.score);
            // 未设目标（null）没有可比较的分数，永远排在已设目标之后。
            const order = sa === null || sb === null ? (sa === sb ? 0 : sa === null ? 1 : -1) : sa - sb;
            return (sort === 'score-desc' ? -order : order) || tb - ta || orderOf(a) - orderOf(b);
          }
        case 'newest':
        default:
          return tb - ta || orderOf(a) - orderOf(b);
      }
    });
    return list;
  }, [visibleReports, reports, query, verdict, sort]);

  // 选择集只保留当前筛选结果里仍可见的选中项：筛选/搜索/排序/刷新后不会误删看不见的报告。
  const visibleSelectedIds = useMemo(
    () => filtered.filter((item) => selectedIds.has(item.id)).map((item) => item.id),
    [filtered, selectedIds],
  );
  const selectedCount = visibleSelectedIds.length;
  const allSelected = filtered.length > 0 && selectedCount === filtered.length;
  const someSelected = selectedCount > 0 && !allSelected;

  useEffect(() => {
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      const visible = new Set(filtered.map((item) => item.id));
      let changed = false;
      const next = new Set<string>();
      prev.forEach((id) => {
        if (visible.has(id)) next.add(id);
        else changed = true;
      });
      return changed ? next : prev;
    });
  }, [filtered]);

  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = someSelected;
  }, [someSelected, filtered.length, selectedCount, selectMode]);

  const hasFilters = query.trim() !== '' || verdict !== 'all';

  const clearFilters = () => {
    setQuery('');
    setVerdict('all');
  };

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await refreshReports();
      toast('已重新读取本地存档。', { tone: 'success' });
    } finally {
      setRefreshing(false);
    }
  };

  const handleOpenExportFolder = async () => {
    if (openingFolder) return;
    setOpeningFolder(true);
    try {
      await api.openFolder('exports');
      toast('已打开导出目录。', { tone: 'success' });
    } catch {
      toast('没能打开导出目录，请稍后再试。', { tone: 'error' });
    } finally {
      setOpeningFolder(false);
    }
  };

  const handleExport = async (id: string) => {
    if (exportingId || maskedIds.has(id)) return;
    setExportingId(id);
    try {
      const result = await api.exportReport(id, 'md');
      toast(`已导出「${result.filename}」到本地导出目录。`, {
        tone: 'success',
        action: {
          label: '打开文件夹',
          onClick: () => {
            void api.openFolder('exports').catch(() => {
              toast('没能打开导出目录，请稍后再试。', { tone: 'error' });
            });
          },
        },
      });
    } catch (error) {
      toast(error instanceof Error ? error.message : '导出失败，请稍后再试。', { tone: 'error' });
    } finally {
      setExportingId(null);
    }
  };

  /* ----------------------------- 选择 ----------------------------- */

  const handleToggleSelect = (id: string) => {
    setSelectMode(true);
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleToggleAll = () => {
    setSelectMode(true);
    if (allSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(filtered.map((item) => item.id)));
    }
  };

  const cancelSelection = () => {
    setSelectedIds(new Set());
  };

  const exitSelection = () => {
    setSelectedIds(new Set());
    setSelectMode(false);
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  };

  /* ----------------------------- 删除 ----------------------------- */

  const askDelete = (report: ReportSummary) => {
    setPendingDelete({ ids: [report.id], mode: 'single' });
  };

  const askBatchDelete = () => {
    if (selectedCount === 0) return;
    setPendingDelete({ ids: [...visibleSelectedIds], mode: 'batch' });
  };

  const handleConfirmDelete = () => {
    const target = pendingDelete;
    if (!target) return;
    setClock(Date.now());
    const started = startDeletion(target.ids, deletionRuntime);
    setPendingDelete(null);
    if (started === null) return;
    // 批量删除后清空选择；单删只移除这一份，其余选中项保留。
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      if (target.mode === 'batch') return new Set();
      const next = new Set(prev);
      target.ids.forEach((id) => next.delete(id));
      return next.size === prev.size ? prev : next;
    });
  };

  const handleLoadDemo = async () => {
    if (demoLoading) return;
    setDemoLoading(true);
    try {
      await loadDemo();
    } finally {
      setDemoLoading(false);
    }
  };

  const handleOpenReport = (id: string) => {
    if (maskedIds.has(id)) return;
    openReport(id);
    navigate('report');
  };

  const dialogReports = pendingDelete
    ? pendingDelete.ids
        .map((id) => reports.find((item) => item.id === id))
        .filter((item): item is ReportSummary => Boolean(item))
    : [];

  return (
    <div className="history-page">
      <header className="page-head history-head">
        <div className="page-head__main">
          <div className="eyebrow history-head__eyebrow">
            <Archive size={13} aria-hidden="true" />
            ARCHIVE · 存档
          </div>
          <h1 className="page-head__title">历史记录</h1>
          <p className="page-head__sub">
            每一次审校都留在这方桌面上。回看旧稿，才看得清笔力长在何处、又该往哪里去。
          </p>
        </div>
        <div className="page-head__actions">
          <button
            type="button"
            className="btn btn--secondary history-head__folder"
            onClick={() => void handleOpenExportFolder()}
            disabled={openingFolder}
            title="打开导出文件所在的本地文件夹"
          >
            <FolderOpen size={15} aria-hidden="true" />
            <span>{openingFolder ? '正在打开…' : '导出目录'}</span>
          </button>
          <button
            type="button"
            className="btn btn--ink"
            onClick={() => navigate('workbench')}
          >
            <PenLine size={15} aria-hidden="true" />
            <span>新建审校</span>
          </button>
        </div>
      </header>

      {visibleReports.length > 0 ? (
        <>
          <section className="history-ledger card" aria-label="审校档案总览">
            <div className="history-ledger__intro">
              <div className="history-ledger__kicker">
                <span className="history-ledger__dot" aria-hidden="true" />
                档案总览
                <span className="history-ledger__kicker-rule" aria-hidden="true" />
              </div>
              <div className="history-ledger__count-row">
                <span className="history-ledger__count">{String(stats.total).padStart(2, '0')}</span>
                <span className="history-ledger__count-unit">份审校已存档</span>
              </div>
              <p className="history-ledger__latest">
                {stats.latest ? (
                  <>
                    最近一次审校在 <strong>{formatDateTime(stats.latest.createdAt)}</strong>
                    ，《{stats.latest.title}》{numericScore(stats.latest.score) === null
                      ? '尚未启用可计算目标。'
                      : `${isAuthorVerdict(stats.latest.verdict) ? '作者目标达成度' : '旧版审校得分'} ${stats.latest.score} 分。`}
                  </>
                ) : (
                  '还没有审校记录。'
                )}
              </p>
            </div>

            <div className="history-ledger__metric">
              <div className="history-ledger__kicker">
                <span className="history-ledger__dot history-ledger__dot--gold" aria-hidden="true" />
                平均得分
              </div>
              <div className="history-ledger__avg">
                <span className="history-ledger__avg-num">{stats.avg === null ? '—' : stats.avg}</span>
                <span className="history-ledger__avg-unit">/ 100</span>
              </div>
              <div className="history-ledger__avg-bar" aria-hidden="true">
                <span style={{ width: `${stats.avg ?? 0}%` }} />
              </div>
              <p className="history-ledger__metric-note">
                {stats.avg === null
                  ? '这些档案尚未启用可计算目标，不产生达成度分数。'
                  : stats.avg >= 85
                    ? '最近几份稿子贴近各自约定，保持这份手感。'
                    : stats.avg >= 70
                      ? '有些约定已经对齐，有些还可以再校准。'
                      : '分数只量稿件与目标的距离，先挑一项来调整。'}
              </p>
            </div>

            <div className="history-ledger__dist">
              <div className="history-ledger__kicker">
                <span className="history-ledger__dot history-ledger__dot--sage" aria-hidden="true" />
                判定分布
              </div>
              <div
                className="history-ledger__bar"
                role="img"
                aria-label={VERDICT_ORDER.map((v) => `${VERDICT_LABELS[v]} ${stats.counts[v]} 份`).join('，')}
              >
                {VERDICT_ORDER.map((v) => {
                  const count = stats.counts[v];
                  if (!count) return null;
                  return (
                    <span
                      key={v}
                      className={`history-ledger__seg history-ledger__seg--${v}`}
                      style={{ flexGrow: count }}
                      title={`${VERDICT_LABELS[v]} · ${count} 份`}
                    />
                  );
                })}
              </div>
              <ul className="history-ledger__legend">
                {VERDICT_ORDER.map((v) => (
                  <li key={v} className={cn(stats.counts[v] === 0 && 'is-zero')}>
                    <span className={`history-ledger__legend-dot history-ledger__legend-dot--${v}`} aria-hidden="true" />
                    <span className="history-ledger__legend-label">{VERDICT_LABELS[v]}</span>
                    <span className="history-ledger__legend-count">{stats.counts[v]}</span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          <div className="history-toolbar" role="search">
            <label className="history-search">
              <Search size={16} aria-hidden="true" />
              <span className="sr-only">搜索审校报告</span>
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索标题、章节或正文摘要…"
                aria-label="搜索审校报告"
              />
              {query && (
                <button
                  type="button"
                  className="history-search__clear"
                  onClick={() => setQuery('')}
                  aria-label="清空搜索关键词"
                >
                  <X size={13} aria-hidden="true" />
                </button>
              )}
            </label>

            <div className="history-filters" role="group" aria-label="按判定筛选">
              <button
                type="button"
                className={cn('history-filter', verdict === 'all' && 'is-active')}
                aria-pressed={verdict === 'all'}
                onClick={() => setVerdict('all')}
              >
                全部
                <span className="history-filter__count">{visibleReports.length}</span>
              </button>
              {stats.presentVerdicts.map((v) => (
                <button
                  key={v}
                  type="button"
                  className={cn('history-filter', verdict === v && 'is-active')}
                  aria-pressed={verdict === v}
                  onClick={() => setVerdict(v)}
                >
                  {VERDICT_LABELS[v]}
                  <span className="history-filter__count">{stats.counts[v]}</span>
                </button>
              ))}
            </div>

            <div className="history-toolbar__right">
              <label className="history-sort">
                <span className="history-sort__label">排序</span>
                <select
                  className="select select--sm"
                  value={sort}
                  onChange={(event) => setSort(event.target.value as SortKey)}
                  aria-label="审校记录排序方式"
                >
                  {(Object.keys(SORT_LABELS) as SortKey[]).map((key) => (
                    <option key={key} value={key}>
                      {SORT_LABELS[key]}
                    </option>
                  ))}
                </select>
              </label>
              <IconButton
                label="重新读取本地存档"
                variant="outline"
                size="sm"
                onClick={() => void handleRefresh()}
                disabled={refreshing}
              >
                <RefreshCw size={15} className={refreshing ? 'spin' : undefined} aria-hidden="true" />
              </IconButton>
            </div>
          </div>

          <div className="history-result-bar">
            <span>
              {hasFilters ? (
                <>
                  筛选到 <strong>{filtered.length}</strong> 份记录
                  <span className="history-result-bar__total">（共 {visibleReports.length} 份）</span>
                </>
              ) : (
                <>
                  共 <strong>{visibleReports.length}</strong> 份审校报告
                </>
              )}
            </span>
            <span className="history-result-bar__sort">{SORT_LABELS[sort]}</span>
          </div>

          {maskedCount > 0 && (
            <div
              className={cn('history-pending', pendingActive ? 'is-pending' : 'is-committing')}
              role="status"
              aria-live="polite"
            >
              <span className="history-pending__icon" aria-hidden="true">
                {pendingActive ? (
                  <Clock size={15} />
                ) : (
                  <LoaderCircle size={15} className="spin" />
                )}
              </span>
              <span className="history-pending__text">
                {pendingActive ? (
                  <>
                    已临时清除 <strong>{maskedCount}</strong> 份报告，约 <strong>{secondsLeft}</strong> 秒后彻底删除
                  </>
                ) : (
                  <>
                    正在彻底删除 <strong>{maskedCount}</strong> 份报告…
                  </>
                )}
              </span>
              <span className="history-pending__hint">
                {pendingActive ? '可点击提示条里的「撤销」恢复；逾期将彻底删除' : '请稍候，正在与本地服务同步'}
              </span>
            </div>
          )}

          {filtered.length > 0 ? (
            <>
              <div className="history-selectbar" role="group" aria-label="批量选择报告">
                <label className="history-check history-selectbar__all">
                  <input
                    ref={selectAllRef}
                    type="checkbox"
                    checked={allSelected}
                    onChange={handleToggleAll}
                    aria-label="全选当前报告"
                  />
                  <span className="history-check__box" aria-hidden="true">
                    <Check size={12} strokeWidth={3} />
                  </span>
                  <span>全选当前报告</span>
                </label>
                <span className="history-selectbar__count" role="status" aria-live="polite">
                  已选 <strong>{selectedCount}</strong> 项
                </span>
                <span className="history-selectbar__hint">
                  {selectedCount > 0
                    ? `仅删除当前筛选结果中选中的 ${selectedCount} 份`
                    : '勾选报告后可批量删除；筛选变化时只保留当前可见项'}
                </span>
                <div className="history-selectbar__actions">
                  <button
                    type="button"
                    className="btn btn--sm btn--danger"
                    onClick={askBatchDelete}
                    disabled={selectedCount === 0}
                  >
                    <Trash2 size={14} aria-hidden="true" />
                    <span>批量删除已选报告</span>
                  </button>
                  {selectedCount > 0 && (
                    <button type="button" className="btn btn--sm btn--ghost" onClick={cancelSelection}>
                      <X size={14} aria-hidden="true" />
                      <span>取消选择</span>
                    </button>
                  )}
                  {selectMode && (
                    <button type="button" className="btn btn--sm btn--ghost" onClick={exitSelection}>
                      <X size={14} aria-hidden="true" />
                      <span>退出选择</span>
                    </button>
                  )}
                </div>
              </div>

              <div className="history-list">
                {filtered.map((report, index) => (
                  <div
                    key={report.id}
                    className="history-list__item"
                    style={{ animationDelay: `${Math.min(index, 8) * 45}ms` }}
                  >
                    <HistoryCard
                      report={report}
                      exporting={exportingId === report.id}
                      selected={selectedIds.has(report.id)}
                      onToggleSelect={handleToggleSelect}
                      onOpen={handleOpenReport}
                      onExport={(id) => void handleExport(id)}
                      onDelete={askDelete}
                    />
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div className="card history-empty history-empty--filter">
              <EmptyState
                icon={<Search size={26} />}
                eyebrow="NO MATCH · 无匹配"
                title="没有符合条件的审校记录"
                description={
                  <>
                    试试换一个关键词，或清除当前筛选。
                    {query.trim() && (
                      <>
                        {' '}
                        当前关键词：<strong>「{query.trim()}」</strong>
                      </>
                    )}
                  </>
                }
                action={
                  <Button variant="secondary" onClick={clearFilters}>
                    <X size={14} aria-hidden="true" />
                    清除筛选
                  </Button>
                }
              />
            </div>
          )}
        </>
      ) : maskedCount > 0 ? (
        <div className="card history-empty history-empty--pending" role="status" aria-live="polite">
          <EmptyState
            icon={pendingActive ? <Clock size={28} /> : <LoaderCircle size={28} className="spin" />}
            eyebrow={pendingActive ? 'PENDING · 临时清除中' : 'COMMITTING · 正在彻底删除'}
            title={
              pendingActive
                ? `已临时清除 ${maskedCount} 份报告`
                : `正在彻底删除 ${maskedCount} 份报告…`
            }
            description={
              pendingActive ? (
                <>
                  报告已从列表临时隐藏，约 <strong>{secondsLeft}</strong> 秒后彻底删除。
                  <br />
                  8 秒内可点击提示条里的「撤销」恢复，逾期将无法找回。
                </>
              ) : (
                '正在向本地服务提交删除请求；稍候会提示最终结果。'
              )
            }
          />
        </div>
      ) : (
        <div className="card history-empty history-empty--blank">
          <div className="history-empty__ornament" aria-hidden="true">
            <span>存</span>
          </div>
          <EmptyState
            icon={<Archive size={28} />}
            eyebrow="EMPTY ARCHIVE · 案头尚空"
            title="还没有一份审校存档"
            description={
              <>
                把一章稿子放进工作台，定好要素配比与用语规矩，按下「开始审校」。
                <br />
                报告生成后，会自动归档在这里，随时可以回看、导出或重新对照修改。
              </>
            }
            action={
              <div className="history-empty__actions">
                <Button variant="primary" onClick={() => navigate('workbench')}>
                  <PenLine size={15} aria-hidden="true" />
                  去工作台起笔
                </Button>
                <Button variant="secondary" onClick={() => void handleLoadDemo()} loading={demoLoading}>
                  <Sparkles size={15} aria-hidden="true" />
                  载入示例文章
                </Button>
              </div>
            }
          />
          <div className="history-empty__tips">
            <div className="history-empty__tip">
              <span className="history-empty__tip-no">壹</span>
              <div>
                <strong>定规矩</strong>
                <p>选择章节必备要素，拖动配比，写下角色与旁白规则。</p>
              </div>
            </div>
            <div className="history-empty__tip">
              <span className="history-empty__tip-no">贰</span>
              <div>
                <strong>交给章法</strong>
                <p>逐句拆解对话、动作、情态与场景，对照词库与标签逐项核验。</p>
              </div>
            </div>
            <div className="history-empty__tip">
              <span className="history-empty__tip-no">叁</span>
              <div>
                <strong>回看与打磨</strong>
                <p>报告自动归档于此，带着 AI 提示词回到稿纸，再改一轮。</p>
              </div>
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title={
          pendingDelete?.mode === 'batch'
            ? `删除选中的 ${pendingDelete.ids.length} 份审校记录？`
            : '删除这份审校记录？'
        }
        icon={<Trash2 size={19} aria-hidden="true" />}
        tone="danger"
        confirmLabel={
          pendingDelete?.mode === 'batch' ? `删除 ${pendingDelete.ids.length} 份记录` : '删除记录'
        }
        cancelLabel="留着"
        onCancel={() => setPendingDelete(null)}
        onConfirm={handleConfirmDelete}
        description={
          pendingDelete ? (
            <>
              {pendingDelete.mode === 'single' ? (
                <>
                  将先临时移除《
                  <strong className="history-confirm__name">{dialogReports[0]?.title || '未命名审校'}</strong>
                  》
                  {dialogReports[0]?.chapterLabel ? ` · ${dialogReports[0].chapterLabel}` : ''} 的审校报告（含正文快照、问题清单与 AI 提示词）。
                </>
              ) : (
                <>
                  将先临时移除选中的{' '}
                  <strong className="history-confirm__name">{pendingDelete.ids.length}</strong> 份审校报告：
                  <ul className="history-confirm__list">
                    {dialogReports.slice(0, 5).map((item) => (
                      <li key={item.id}>{item.title || '未命名审校'}</li>
                    ))}
                    {dialogReports.length > 5 && <li>…等共 {dialogReports.length} 份</li>}
                  </ul>
                </>
              )}
              <span className="history-confirm__note">
                <Clock size={15} aria-hidden="true" />
                <span>先临时移除，8 秒内可撤销；逾期将彻底删除。</span>
              </span>
              <span className="history-confirm__sub">已导出的 Markdown 文件不受影响。</span>
            </>
          ) : null
        }
      />
    </div>
  );
}
