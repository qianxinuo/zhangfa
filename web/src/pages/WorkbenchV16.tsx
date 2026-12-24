import { useRef, useState, type ChangeEvent } from 'react';
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Feather,
  Info,
  ScrollText,
  Upload,
} from 'lucide-react';
import { Button } from '../components/ui';
import { useApp } from '../lib/app-context';
import { cn, countChineseChars } from '../lib/utils';
import './workbench.css';
import '../styles/workbench-v16.css';

const TITLE_MAX = 60;
const CHAPTER_MAX = 40;
const IMPORT_MAX_BYTES = 2 * 1024 * 1024;

const CHAPTER_HEADING_PATTERN =
  /^(?:第\s*[0-9０-９零〇一二三四五六七八九十百千两]+\s*[章节回卷部篇集幕]|序章|序幕|楔子|引子|终章|尾声|后记|番外)(?:[\s·•—–\-：:、，,.].*)?$/;
const TITLE_BLOCKING_PATTERN = /[。！？!?…；;，,、“”"'「」『』《》]/;

type AnyObj = Record<string, any>;

const DIMENSIONS: { key: string; fallback: string; note: string }[] = [
  { key: 'pos', fallback: '词性', note: '它是什么词，怎样参与句子。' },
  { key: 'descriptionObjects', fallback: '描写对象', note: '落在人、物、环境，还是感官意象。' },
  { key: 'domains', fallback: '客观领域', note: '它属于哪一个知识世界。' },
  { key: 'domainSubdomains', fallback: '领域细分', note: '在大领域之下，具体从哪一处落笔。' },
  { key: 'imageryFunctions', fallback: '意象功能', note: '在语境里承担哪一种修辞作用。' },
  { key: 'aestheticTones', fallback: '美学基调', note: '带来怎样的审美温度与质地。' },
  { key: 'polarityValue', fallback: '数值极性', note: '−3 至 +3；未标注留空，不按 0 计。' },
];

interface ImportedManuscript {
  title: string;
  chapterLabel: string;
  article: string;
  chapterDetected: boolean;
}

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

/** Keep the v1.5 .txt behaviour: filename → title, optional leading title / chapter lifted out. */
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

export default function WorkbenchV16() {
  const { project, updateProject, runCheck, loadDemo, toast, facetCatalog, navigate } = useApp();
  const [importing, setImporting] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);
  const [checking, setChecking] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const articleRef = useRef<HTMLTextAreaElement>(null);
  const checkButtonRef = useRef<HTMLButtonElement>(null);
  const busyRef = useRef(false);

  const formBusy = checking || demoLoading || importing;
  const article = project.article;
  const hasArticle = article.trim().length > 0;
  const wordCount = countChineseChars(article);
  const paragraphCount = article.split(/\r?\n/).filter((line) => line.trim().length > 0).length;

  const catalog = facetCatalog as AnyObj | null;
  const rawDimensions = Array.isArray(catalog?.dimensions) ? (catalog!.dimensions as AnyObj[]) : [];
  const totalWords = Array.isArray(catalog?.entries) ? catalog!.entries.length : null;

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
      await loadDemo();
    } catch (error) {
      toast(describeError(error, '示例载入失败，请稍后再试。'), { tone: 'error' });
    } finally {
      setDemoLoading(false);
    }
  };

  const handleCheck = async () => {
    if (busyRef.current || formBusy) return;
    if (!hasArticle) {
      toast('正文还是空的，先写下这一章，再交给七维词库来读。', { tone: 'error' });
      articleRef.current?.focus();
      return;
    }

    busyRef.current = true;
    setChecking(true);
    try {
      await runCheck();
    } catch (error) {
      toast(describeError(error, '审校没有完成，请稍后再试。'), { tone: 'error' });
      window.requestAnimationFrame(() => checkButtonRef.current?.focus());
    } finally {
      busyRef.current = false;
      setChecking(false);
    }
  };

  return (
    <div className="wb-page wb16-page">
      <header className="wb-hero">
        <div className="wb-hero__intro">
          <p className="eyebrow wb-hero__eyebrow">
            <Feather size={13} strokeWidth={2} aria-hidden="true" />
            WORKBENCH · 起笔
          </p>
          <h1 className="wb-hero__title">
            铺纸落笔，<em>照见七维</em>
          </h1>
          <p className="wb-hero__sub">
            把这一章交给七维词库，看它实际用了哪些词、写了什么、落在哪一重基调里。只读文章，不先规定文章该怎么写。
          </p>
        </div>

        <ol className="wb-steps" aria-label="审校流程">
          <li className="wb-steps__item is-current" aria-current="step">
            <span className="wb-steps__num num" aria-hidden="true">01</span>
            <span className="wb-steps__label">稿纸与口径</span>
          </li>
          <li className="wb-steps__item">
            <span className="wb-steps__num num" aria-hidden="true">02</span>
            <span className="wb-steps__label">七维映射</span>
          </li>
          <li className="wb-steps__item">
            <span className="wb-steps__num num" aria-hidden="true">03</span>
            <span className="wb-steps__label">审校报告</span>
          </li>
        </ol>
      </header>

      <fieldset className="wb-desk" disabled={formBusy} aria-label="稿件与七维口径">
        <div className="wb-paper">
          <section className="wb-sheet" aria-label="稿纸">
            <header className="wb-sheet__bar">
              <div className="wb-sheet__folio">
                <span className="wb-sheet__seal" aria-hidden="true">稿</span>
                <div className="wb-sheet__folio-text">
                  <span className="wb-sheet__folio-title">稿纸</span>
                  <span className="wb-sheet__folio-en" aria-hidden="true">MANUSCRIPT</span>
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
                  title="载入示例文章会替换当前草稿"
                >
                  {demoLoading ? '载入中…' : '载入示例'}
                </Button>
              </div>
            </header>

            <div className="wb-sheet__doc">
              <label className="sr-only" htmlFor="wb-title">文章标题</label>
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
                <label className="sr-only" htmlFor="wb-chapter-label">章节名</label>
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
                <label className="sr-only" htmlFor="wb-article">文章正文</label>
                <textarea
                  id="wb-article"
                  ref={articleRef}
                  className="wb-article"
                  value={article}
                  onChange={handleArticleChange}
                  placeholder={'在这里写下这一章的开头……\n\n写完正文，点「开始审校」。七维词库会逐词给出标签与依据。'}
                  spellCheck={false}
                  aria-describedby="wb-editor-note"
                />
              </div>

              <p id="wb-editor-note" className="wb-editor-note">
                <Info size={13} aria-hidden="true" />
                <span>草稿自动保存在本机。导入 .txt 时，文件名作标题，首行若是章节名会自动识别并移入章节栏。</span>
              </p>
            </div>

            <footer className="wb-sheet__foot">
              <div className="wb-sheet__meta">
                <span className="wb-meta"><strong className="num">{wordCount}</strong> 字</span>
                <span className="wb-meta__dot" aria-hidden="true" />
                <span className="wb-meta"><strong className="num">{paragraphCount}</strong> 段</span>
              </div>

              <div className="wb-sheet__submit">
                <span className={cn('wb-ready', !hasArticle && 'is-pending')} aria-live="polite">
                  {hasArticle ? <CheckCircle2 size={14} aria-hidden="true" /> : <AlertCircle size={14} aria-hidden="true" />}
                  <span>{hasArticle ? '正文已备齐 · 可以审校' : '还差正文'}</span>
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

        <aside className="wb-rules wb16-panel" aria-labelledby="wb16-rules-title">
          <header className="wb-rules__head">
            <div className="wb-rules__heading">
              <p className="wb-rules__kicker">TAXONOMY 2.0 · 本版口径</p>
              <h2 id="wb16-rules-title" className="wb-rules__title">七维词库</h2>
            </div>
            <span className="wb-rules__seal" aria-hidden="true">七</span>
          </header>

          <div className="wb16-panel__body">
            <p className="wb16-lead">
              这一版不预设人物、笔墨比例或极性目标。每个词平等地看七面，多标签并列，由报告逐条给出文本依据。
            </p>

            <ol className="wb16-dims" aria-label="七维词库维度">
              {DIMENSIONS.map((item, index) => {
                const meta = rawDimensions.find((dim) => dim.key === item.key);
                const values = Array.isArray(meta?.values) ? (meta!.values as AnyObj[]) : [];
                const activeValues = values.filter((value) => value.active !== false).length;
                return (
                  <li className="wb16-dim" key={item.key}>
                    <span className="wb16-dim__no num" aria-hidden="true">{String(index + 1).padStart(2, '0')}</span>
                    <div className="wb16-dim__text">
                      <div className="wb16-dim__title">
                        <h3>{String(meta?.label ?? item.fallback)}</h3>
                        {activeValues > 0 && <span>{item.key === 'polarityValue' ? `${activeValues} 种取值` : `${activeValues} 个标签`}</span>}
                      </div>
                      <p>{item.note}</p>
                    </div>
                  </li>
                );
              })}
            </ol>

            <div className="wb16-rule-strip" aria-label="判读原则">
              <span>同维多选</span>
              <i aria-hidden="true" />
              <span>跨维并记</span>
              <i aria-hidden="true" />
              <span>未标注 ≠ 0</span>
            </div>

            <button type="button" className="wb16-link" onClick={() => navigate('lexicon')}>
              <span>
                看完整词库与逐词依据
                {totalWords !== null && <small>{totalWords.toLocaleString('zh-CN')} 条词</small>}
              </span>
              <ArrowRight size={15} aria-hidden="true" />
            </button>
          </div>

          <footer className="wb-rules__foot wb16-panel__foot">
            <CheckCircle2 size={13} aria-hidden="true" />
            <span>此版只做词库映射与文本校验，不再给作品打综合分。</span>
          </footer>
        </aside>
      </fieldset>
    </div>
  );
}
