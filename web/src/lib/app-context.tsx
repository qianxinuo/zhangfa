import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';
import { api, ApiError } from './api';
import type {
  BootstrapData,
  LexiconEntry,
  Project,
  Report,
  ReportSummary,
} from './types';

export type AppView = 'workbench' | 'report' | 'lexicon' | 'history';
export type ToastTone = 'default' | 'success' | 'error';
export type SaveState = 'idle' | 'saving' | 'saved' | 'error';

export interface ToastOptions {
  tone?: ToastTone;
  action?: { label: string; onClick: () => void };
  duration?: number;
}

export interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
  action?: { label: string; onClick: () => void };
}

/** `deleteReports` 的结果：失败时不自行弹错，由调用方决定如何恢复并提示。 */
export interface DeleteReportsResult {
  ok: boolean;
  deleted: number;
  reports?: ReportSummary[];
  error?: string;
}

interface AppContextValue {
  view: AppView;
  navigate: (view: AppView) => void;
  project: Project;
  updateProject: (updater: Project | ((prev: Project) => Project)) => void;
  lexicon: LexiconEntry[];
  commitLexicon: (entries: LexiconEntry[], successMessage?: string) => Promise<boolean>;
  resetLexicon: () => Promise<boolean>;
  reports: ReportSummary[];
  activeReport: Report | null;
  openReport: (id: string) => Promise<void>;
  runCheck: (override?: Project) => Promise<Report>;
  refreshReports: () => Promise<void>;
  deleteReport: (id: string) => Promise<boolean>;
  deleteReports: (ids: string[], options?: { keepalive?: boolean }) => Promise<DeleteReportsResult>;
  loadDemo: () => Promise<Project | null>;
  toast: (message: string, options?: ToastOptions) => number;
  dismissToast: (id: number) => void;
  saveState: SaveState;
  loading: boolean;
  loadError: string | null;
  reload: () => Promise<void>;
  meta: BootstrapData['meta'] | null;
}

const EMPTY_PROJECT: Project = {
  title: '',
  chapterLabel: '',
  article: '',
  characters: [],
  toggles: { narration: true, action: true, modality: true, scene: true },
  shares: { dialogue: 55, narration: 10, action: 15, modality: 10, scene: 10 },
  rules: {
    pureDialogue: false,
    nameTag: true,
    namePosition: 'before',
    attachAction: false,
    attachAdjective: false,
    allowInformal: false,
  },
  sentimentRequirement: {
    enabled: { positive: true, neutral: true, negative: true },
    targets: { positive: 25, neutral: 55, negative: 20 },
  },
  repetition: {
    shareEnabled: true,
    shareLimit: 25,
    countEnabled: true,
    countLimit: 10,
  },
  polarityRequirement: {
    character: { enabled: true, targets: { positive: 35, neutral: 20, negative: 45 } },
    scene: { enabled: true, targets: { positive: 20, neutral: 20, negative: 60 } },
  },
  sentenceDiversity: {
    enabled: true,
    windowSize: 5,
    maxRepeat: 2,
  },
};

const VIEW_KEY = 'zhangfa:lastView';
const REPORT_KEY = 'zhangfa:lastReportId';

const AppContext = createContext<AppContextValue | null>(null);

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return '出了点意外，请稍后再试。';
}

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* storage may be unavailable; the app still works in memory */
  }
}

function isView(value: string | null): value is AppView {
  return value === 'workbench' || value === 'report' || value === 'lexicon' || value === 'history';
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [view, setView] = useState<AppView>('workbench');
  const [project, setProject] = useState<Project>(EMPTY_PROJECT);
  const [lexicon, setLexicon] = useState<LexiconEntry[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [activeReport, setActiveReport] = useState<Report | null>(null);
  const [meta, setMeta] = useState<BootstrapData['meta'] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [saveState, setSaveState] = useState<SaveState>('idle');
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const projectRef = useRef(project);
  const lexiconRef = useRef(lexicon);
  const reportsRef = useRef(reports);
  const activeReportRef = useRef(activeReport);
  const viewRef = useRef(view);
  const readyRef = useRef(ready);
  const toastSeq = useRef(0);
  const timers = useRef<number[]>([]);

  projectRef.current = project;
  lexiconRef.current = lexicon;
  reportsRef.current = reports;
  activeReportRef.current = activeReport;
  viewRef.current = view;
  readyRef.current = ready;

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const toast = useCallback((message: string, options: ToastOptions = {}): number => {
    const id = ++toastSeq.current;
    const item: ToastItem = {
      id,
      message,
      tone: options.tone ?? 'default',
      action: options.action,
    };
    setToasts((prev) => [...prev.slice(-2), item]);
    const timer = window.setTimeout(
      () => dismissToast(id),
      options.duration ?? (options.action ? 6500 : 3600),
    );
    timers.current.push(timer);
    return id;
  }, [dismissToast]);

  useEffect(() => {
    return () => {
      timers.current.forEach((timer) => window.clearTimeout(timer));
    };
  }, []);

  const openReport = useCallback(async (id: string): Promise<void> => {
    try {
      const report = await api.getReport(id);
      setActiveReport(report);
      setView('report');
    } catch (error) {
      toast(errorMessage(error), { tone: 'error' });
      try {
        const next = await api.getReports();
        setReports(next);
      } catch {
        /* keep current list */
      }
      if (viewRef.current === 'report') {
        setActiveReport(null);
      }
    }
  }, [toast]);

  const navigate = useCallback((next: AppView) => {
    setView(next);
    if (next === 'report' && !activeReportRef.current) {
      const first = reportsRef.current[0];
      if (first) {
        void openReport(first.id);
      }
    }
  }, [openReport]);

  const reload = useCallback(async (): Promise<void> => {
    setLoading(true);
    setLoadError(null);
    setReady(false);
    try {
      const data = await api.bootstrap();
      projectRef.current = data.project;
      lexiconRef.current = data.lexicon;
      reportsRef.current = data.reports;
      setProject(data.project);
      setLexicon(data.lexicon);
      setReports(data.reports);
      setMeta(data.meta);

      const storedView = readStorage(VIEW_KEY);
      const storedReportId = readStorage(REPORT_KEY);
      let targetView: AppView = isView(storedView) ? storedView : 'workbench';
      let report: Report | null = null;

      if (targetView === 'report') {
        const candidateId = storedReportId ?? data.reports[0]?.id;
        if (candidateId) {
          try {
            report = await api.getReport(candidateId);
          } catch {
            report = null;
          }
        }
        if (!report) targetView = 'workbench';
      }
      activeReportRef.current = report;
      setActiveReport(report);
      viewRef.current = targetView;
      setView(targetView);
      setReady(true);
    } catch (error) {
      setLoadError(errorMessage(error));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    writeStorage(VIEW_KEY, view);
  }, [view]);

  useEffect(() => {
    if (activeReport) writeStorage(REPORT_KEY, activeReport.id);
  }, [activeReport]);

  const updateProject = useCallback((updater: Project | ((prev: Project) => Project)) => {
    setProject((prev) => {
      const next = typeof updater === 'function' ? updater(prev) : updater;
      projectRef.current = next;
      return next;
    });
  }, []);

  // Debounced autosave. `ready` guards the bootstrap pass; every subsequent edit is saved.
  useEffect(() => {
    if (!ready) return;
    setSaveState('saving');
    const snapshot = project;
    const timer = window.setTimeout(async () => {
      try {
        await api.saveProject(snapshot);
        if (projectRef.current === snapshot) {
          setSaveState('saved');
        }
      } catch {
        setSaveState('error');
      }
    }, 650);
    return () => window.clearTimeout(timer);
  }, [project, ready]);

  // Best-effort flush when the window closes before the debounce has fired.
  useEffect(() => {
    const flush = () => {
      if (!readyRef.current) return;
      try {
        void fetch('/api/project', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(projectRef.current),
          keepalive: true,
        });
      } catch {
        /* ignore */
      }
    };
    window.addEventListener('pagehide', flush);
    return () => window.removeEventListener('pagehide', flush);
  }, []);

  const commitLexicon = useCallback(async (
    entries: LexiconEntry[],
    successMessage?: string,
  ): Promise<boolean> => {
    const previous = lexiconRef.current;
    setLexicon(entries);
    try {
      const saved = await api.saveLexicon(entries);
      lexiconRef.current = saved;
      setLexicon(saved);
      if (successMessage) toast(successMessage, { tone: 'success' });
      return true;
    } catch (error) {
      setLexicon(previous);
      toast(errorMessage(error), { tone: 'error' });
      return false;
    }
  }, [toast]);

  const resetLexicon = useCallback(async (): Promise<boolean> => {
    try {
      const next = await api.resetLexicon();
      setLexicon(next);
      toast('已恢复内置词库，自定义改动已清除。', { tone: 'success' });
      return true;
    } catch (error) {
      toast(errorMessage(error), { tone: 'error' });
      return false;
    }
  }, [toast]);

  const refreshReports = useCallback(async (): Promise<void> => {
    try {
      const next = await api.getReports();
      setReports(next);
    } catch (error) {
      toast(errorMessage(error), { tone: 'error' });
    }
  }, [toast]);

  /**
   * 真正提交删除（History 的 8 秒撤销窗口到期/卸载时才会调用）。
   * 成功：用后端返回的 reports 同步列表与 activeReport；失败：不弹错，交给调用方恢复并提示。
   * 网络层失败但后端其实已删成功时，用一次 getReports 对账，避免“已删却恢复”的假象。
   */
  const deleteReports = useCallback(
    async (ids: string[], options?: { keepalive?: boolean }): Promise<DeleteReportsResult> => {
      const unique = Array.from(new Set(ids));
      if (unique.length === 0) return { ok: true, deleted: 0 };
      const syncReports = (next: ReportSummary[]) => {
        reportsRef.current = next;
        setReports(next);
        if (activeReportRef.current && !next.some((item) => item.id === activeReportRef.current!.id)) {
          activeReportRef.current = null;
          setActiveReport(null);
          try {
            window.localStorage.removeItem(REPORT_KEY);
          } catch {
            /* ignore */
          }
        }
      };
      try {
        const result = await api.deleteReports(unique, options);
        const next = result.reports;
        syncReports(next);
        return { ok: true, deleted: result.deleted, reports: next };
      } catch (error) {
        // 请求可能已在服务端生效但响应丢失：重新拉列表对账，只有确认已消失才当成功。
        try {
          const next = await api.getReports();
          const gone = unique.filter((id) => !next.some((item) => item.id === id));
          if (gone.length > 0) {
            syncReports(next);
            return { ok: true, deleted: gone.length, reports: next };
          }
        } catch {
          /* 服务不可用：保持原列表，由调用方恢复并报错 */
        }
        return { ok: false, deleted: 0, error: errorMessage(error) };
      }
    },
    [],
  );

  /** 旧接口保留：内部走批量接口，返回 true/false 并自行 toast 错误。 */
  const deleteReport = useCallback(async (id: string): Promise<boolean> => {
    try {
      const result = await deleteReports([id]);
      if (!result.ok) {
        toast(result.error ?? '删除失败，请稍后再试。', { tone: 'error' });
        return false;
      }
      return true;
    } catch (error) {
      toast(errorMessage(error), { tone: 'error' });
      return false;
    }
  }, [deleteReports, toast]);

  const loadDemo = useCallback(async (): Promise<Project | null> => {
    try {
      const demo = await api.loadDemo();
      projectRef.current = demo;
      setProject(demo);
      setView('workbench');
      toast('已载入示例文章《雾港来信》，可以直接开始审校。', { tone: 'success' });
      return demo;
    } catch (error) {
      toast(errorMessage(error), { tone: 'error' });
      return null;
    }
  }, [toast]);

  const runCheck = useCallback(async (override?: Project): Promise<Report> => {
    const target = override ?? projectRef.current;
    try {
      const result = await api.check(target);
      projectRef.current = result.project;
      setProject(result.project);
      reportsRef.current = result.reports;
      setReports(result.reports);
      activeReportRef.current = result.report;
      setActiveReport(result.report);
      setSaveState('saved');
      viewRef.current = 'report';
      setView('report');
      toast('审校完成，报告已生成。', { tone: 'success' });
      return result.report;
    } catch (error) {
      throw new Error(errorMessage(error));
    }
  }, [toast]);

  const value = useMemo<AppContextValue>(() => ({
    view,
    navigate,
    project,
    updateProject,
    lexicon,
    commitLexicon,
    resetLexicon,
    reports,
    activeReport,
    openReport,
    runCheck,
    refreshReports,
    deleteReport,
    deleteReports,
    loadDemo,
    toast,
    dismissToast,
    saveState,
    loading,
    loadError,
    reload,
    meta,
  }), [
    view, navigate, project, updateProject, lexicon, commitLexicon, resetLexicon,
    reports, activeReport, openReport, runCheck, refreshReports, deleteReport,
    deleteReports, loadDemo, toast, dismissToast, saveState, loading, loadError, reload, meta,
  ]);

  return (
    <AppContext.Provider value={value}>
      {children}
      <div className="toast-viewport" aria-live="polite" aria-atomic="false">
        {toasts.map((item) => (
          <div
            key={item.id}
            className={`toast toast--${item.tone}`}
            role={item.tone === 'error' ? 'alert' : 'status'}
          >
            <span className="toast__icon" aria-hidden="true">
              {item.tone === 'success' ? (
                <CheckCircle2 size={17} />
              ) : item.tone === 'error' ? (
                <AlertCircle size={17} />
              ) : (
                <Info size={17} />
              )}
            </span>
            <span className="toast__message">{item.message}</span>
            {item.action && (
              <button
                type="button"
                className="toast__action"
                onClick={() => {
                  item.action?.onClick();
                  dismissToast(item.id);
                }}
              >
                {item.action.label}
              </button>
            )}
            <button
              type="button"
              className="toast__close"
              aria-label="关闭提示"
              onClick={() => dismissToast(item.id)}
            >
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </AppContext.Provider>
  );
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp 必须在 AppProvider 内使用');
  return ctx;
}
