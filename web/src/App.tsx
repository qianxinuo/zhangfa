import { useEffect, useRef } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Clock3,
  FolderOpen,
  History as HistoryIcon,
  LibraryBig,
  LoaderCircle,
  PenLine,
  RefreshCw,
  ScrollText,
} from 'lucide-react';
import { ToastViewport, useApp, type AppView } from './lib/app-context';
import { VIEW_META } from './lib/constants';
import { api } from './lib/api';
import { todayLabel } from './lib/utils';
import Workbench from './pages/WorkbenchV16';
import Report from './pages/Report';
import Lexicon from './pages/LexiconV16';
import History from './pages/History';
import './pages/history.css';

interface NavEntry {
  view: AppView;
  label: string;
  hint: string;
  icon: typeof PenLine;
  group: '创作' | '资料';
}

const NAV_ENTRIES: NavEntry[] = [
  { view: 'workbench', label: '审校工作台', hint: '起笔 · 照七维', icon: PenLine, group: '创作' },
  { view: 'report', label: '审校报告', hint: '校阅 · 看结果', icon: ScrollText, group: '创作' },
  { view: 'lexicon', label: '词库与标签', hint: '藏书 · 养词库', icon: LibraryBig, group: '资料' },
  { view: 'history', label: '历史记录', hint: '存档 · 可回看', icon: HistoryIcon, group: '资料' },
];

function SaveIndicator() {
  const { saveState, reload } = useApp();
  if (saveState === 'saving') {
    return (
      <span className="topbar__save" aria-live="polite">
        <LoaderCircle size={13} className="spin" aria-hidden="true" />
        <span className="topbar__save-label">正在保存…</span>
      </span>
    );
  }
  if (saveState === 'error') {
    return (
      <span
        className="topbar__save is-error"
        role="alert"
        title="保存失败，请检查本地服务是否仍在运行"
      >
        <AlertTriangle size={13} aria-hidden="true" />
        <span className="topbar__save-label">保存失败，请检查服务</span>
      </span>
    );
  }
  if (saveState === 'conflict') {
    return (
      <button
        type="button"
        className="topbar__save is-error topbar__save--action"
        onClick={() => { void reload(); }}
        title="另一个窗口或标签页已修改数据，点击重新载入最新版本"
      >
        <AlertTriangle size={13} aria-hidden="true" />
        <span className="topbar__save-label">保存冲突 · 重新载入</span>
      </button>
    );
  }
  return (
    <span className="topbar__save is-saved" aria-live="polite">
      <CheckCircle2 size={13} aria-hidden="true" />
      <span className="topbar__save-label">已自动保存到本地</span>
    </span>
  );
}

export default function App() {
  const {
    view,
    navigate,
    reports,
    loading,
    loadError,
    reload,
    meta,
    toast,
  } = useApp();
  const scrollRef = useRef<HTMLDivElement>(null);
  const activeNav = NAV_ENTRIES.find((item) => item.view === view) ?? NAV_ENTRIES[0];
  const viewMeta = VIEW_META[view];

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: 0, behavior: 'auto' });
  }, [view]);

  const handleOpenDataFolder = async () => {
    try {
      await api.openFolder('data');
      toast('已打开本地数据目录。', { tone: 'success' });
    } catch {
      toast('没能打开数据目录，请稍后再试。', { tone: 'error' });
    }
  };

  if (loading) {
    return (
      <div className="boot-screen">
        <div className="boot-card" role="status" aria-live="polite">
          <div className="brand-seal" aria-hidden="true">
            <span>章</span>
          </div>
          <div className="boot-card__eyebrow eyebrow">ZHANGFA · 七维词库审校台</div>
          <h1 className="boot-card__title">正在铺开稿纸</h1>
          <p className="boot-card__text">正在唤醒本地词库与你的上一份草稿，请稍候片刻。</p>
          <div className="boot-card__bar" aria-hidden="true" />
        </div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="boot-screen">
        <div className="boot-card" role="alert">
          <div className="boot-card__error-icon" aria-hidden="true">
            <AlertTriangle size={24} />
          </div>
          <div className="boot-card__eyebrow eyebrow">ZHANGFA · 连接未果</div>
          <h1 className="boot-card__title">没能打开工作台</h1>
          <p className="boot-card__text">
            {loadError}
            <br />
            请确认「章法」本地服务仍在运行，然后重新尝试。
          </p>
          <div className="boot-card__actions">
            <button type="button" className="btn btn--primary" onClick={() => void reload()}>
              <RefreshCw size={15} aria-hidden="true" />
              重新尝试
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <div className="app-main">
        <header className="topbar">
          <div className="topbar__left">
            <div className="topbar__path">
              <span>章法</span>
              <ChevronRight size={12} aria-hidden="true" />
              <strong>{viewMeta.label}</strong>
              <span className="topbar__dot" aria-hidden="true" />
              <span className="topbar__eyebrow">{viewMeta.eyebrow}</span>
            </div>
          </div>
          <div className="topbar__right">
            <SaveIndicator />
            <span className="topbar__dot" aria-hidden="true" />
            <span className="topbar__date">
              <Clock3 size={12} style={{ display: 'inline', verticalAlign: '-2px', marginRight: 5 }} aria-hidden="true" />
              {todayLabel()}
            </span>
          </div>
        </header>

        <ToastViewport />

        <main ref={scrollRef} className="page-scroll" id="main-content">
          <div className="page-container">
            {view === 'workbench' && <Workbench />}
            {view === 'report' && <Report />}
            {view === 'lexicon' && <Lexicon />}
            {view === 'history' && <History />}
          </div>
        </main>
      </div>

      <aside className="sidebar" aria-label="章法导航">
        <div className="sidebar__brand">
          <div className="brand-seal" aria-hidden="true">
            <span>章</span>
          </div>
          <div className="brand-words">
            <div className="brand-name">章法</div>
            <div className="brand-sub">七维词库审校台</div>
          </div>
        </div>

        <div className="sidebar__rule">
          <span>以法度 · 量文章</span>
        </div>

        <nav className="sidebar__nav" aria-label="主导航">
          {(['创作', '资料'] as const).map((group) => (
            <div key={group} className="sidebar__nav-group">
              <div className="sidebar__section-label">{group === '创作' ? '创作台' : '资料库'}</div>
              {NAV_ENTRIES.filter((entry) => entry.group === group).map((entry) => {
                const Icon = entry.icon;
                const active = view === entry.view;
                return (
                  <button
                    key={entry.view}
                    type="button"
                    className={`nav-item${active ? ' is-active' : ''}`}
                    aria-current={active ? 'page' : undefined}
                    aria-label={entry.label}
                    title={entry.label}
                    onClick={() => navigate(entry.view)}
                  >
                    <span className="nav-item__icon" aria-hidden="true">
                      <Icon size={18} strokeWidth={active ? 2.1 : 1.8} />
                    </span>
                    <span className="nav-item__text">
                      <span className="nav-item__label">{entry.label}</span>
                      <span className="nav-item__hint">{entry.hint}</span>
                    </span>
                    {entry.view === 'report' && reports.length > 0 && (
                      <span className="nav-item__badge" title={`${reports.length} 份报告`}>
                        {reports.length}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="sidebar__spacer" />

        <div className="sidebar__quote">
          <p>文章千古事，<br />得失寸心知。</p>
          <span>杜甫 · 偶题</span>
        </div>

        <div className="sidebar__foot">
          <div className="sidebar-local" title="所有数据仅保存在本机，不会上传云端">
            <span className="pulse-dot" aria-hidden="true" />
            <span>本地运行 · 数据仅存此机</span>
          </div>
          <button
            type="button"
            className="sidebar-data"
            onClick={() => void handleOpenDataFolder()}
            title={meta?.dataDir ? `打开数据目录：${meta.dataDir}` : '打开数据目录'}
            aria-label="打开本地数据目录"
          >
            <FolderOpen size={15} aria-hidden="true" />
            <span className="sidebar-data__label">打开数据目录</span>
            <ChevronRight size={13} aria-hidden="true" />
          </button>
        </div>
      </aside>
    </div>
  );
}
