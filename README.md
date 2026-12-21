# 章法 · 叙事要素审校台

**把一章小说交给它，拿回一份能照着改的校阅报告。**

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](#技术栈)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=06181C)](#技术栈)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Local-first](https://img.shields.io/badge/local--first-offline-2F6B55)](#隐私与数据)

章法（Zhangfa）是一个**本地优先的中文小说章节审校工作台**。它不替你写，也不调用云端大模型——你把一章草稿和「这一章想怎么写」的规矩交给它，它按七类词库与一组可调规则逐词、逐句、逐项核对，给出 0–100 分的九区报告：配比偏在哪、哪些词反复出现、哪位角色的话偏暖或偏负、对白句式是否落入同一个模子、欧化句式与口语痕迹在哪里，最后附一段可直接复制给外部 AI 的改写提示词。

> 文章千古事，得失寸心知。 —— 杜甫《偶题》

**当前版本**：应用 `1.0.0` · 引擎 `4.0.0` · 词库 `4.0.0`（7 库 / 2,404 条）· 数据格式 `v1`

![章法工作台](docs/screenshots/v4-workbench-default.png)

---

## 目录

- [项目简介](#项目简介)
- [功能亮点](#功能亮点)
- [界面预览](#界面预览)
- [技术栈](#技术栈)
- [安装方式](#安装方式)
  - [方式一：Windows 发布包（推荐）](#方式一windows-发布包推荐)
  - [方式二：从源码运行](#方式二从源码运行)
  - [方式三：从源码构建 Windows 发布包](#方式三从源码构建-windows-发布包)
  - [运行测试](#运行测试)
- [API 配置说明](#api-配置说明)
  - [需要配置 API Key 吗？](#需要配置-api-key-吗)
  - [本地 HTTP API](#本地-http-api)
  - [命令行与环境变量](#命令行与环境变量)
  - [调用示例](#调用示例)
- [使用流程](#使用流程)
- [项目结构](#项目结构)
- [隐私与数据](#隐私与数据)
- [文档与约定](#文档与约定)
- [已知限制](#已知限制)
- [贡献](#贡献)
- [开源前检查](#开源前检查)
- [License](#license)

---

## 项目简介

中文小说写作里，很多「读起来不对」是很难直接说清的：对话太多、旁白太满、同一种句式连用五遍、某个词高频出现、角色一开口总是「名字 + 动作 + 形容词」。章法把这些直觉翻译成**可配置的规矩**与**可复核的条目**：

- **七区工作台**：主要对话人物、叙事要素配比、角色与场景倾向、词性占比、行文规矩、用词复用、句式多样性。
- **九区报告**：总评、配比对照、语言校验、角色与场景倾向、角色与规则、标签与极性、标注正文、问题与建议、AI 提示词。
- **六项语言校验**：词性占比、单类词频占比、单词重复次数、欧化句式、角色与场景倾向、句式多样性（含句首锚点）。
- **七库词库**：情感、动作、神态表情、心理状态、外貌描写、场景、比喻 / 意象，共 2,404 条；支持五级极性、语境敏感、复合动作、言语行为与自拟词条。

它离线运行在 `127.0.0.1`，不登录、不联网、不上传稿件；数据只写在本机数据目录。**AI 只是可选的最后一步**：报告里会生成一段包含规则、命中与问题位置的提示词，由你主动复制给任意外部 AI。

详细规则、默认值、算法口径与迁移说明见完整手册：[docs/USER_GUIDE.md](docs/USER_GUIDE.md)。当前版本契约见 [V4_CONTRACT.md](V4_CONTRACT.md)。

## 功能亮点

- **本地优先、开箱即用**：Windows 发布包是单文件自解压程序，双击启动本地服务并用 Edge 应用窗口打开；不会向任何服务器发请求，不需要账号或 API Key。
- **规矩先于打分**：七区全部可视化可调。例：对话 55% / 旁白 15% / 动作 12% / 情态 8% / 场景 10%；角色与场景各有独立的「正 / 中 / 负」目标；词性占比 25/55/20，中性始终计入；复用与句式各自有开关和上下限。
- **逐角色独立倾向**：每位角色都有独立开关与三桶目标（默认 35/20/45），场景使用独立目标（默认 20/20/60）；报告逐角色给出五级极性分布、三桶达成情况与偏差。可在 01 区右键角色快速切换是否判定。
- **防止模板化对白**：对白句式模板 + **句首锚点**（人物名 / 人称代词 / 引号 / 其他）双检查；连续窗口内重复超限、或角色名反复出现在段首会提示。窗口 3 / 上限 3 这类会空转的设置会自动夹紧为 3 / 2。
- **六项语言校验 + 欧化句式**：词性占比、单类词频占比（默认上限 25%）、单词重复次数（默认上限 10 次）、欧化句式（长定语、的/地/得连用、当……时、万能动词 + 抽象名词、……之一）、角色与场景倾向、句式多样性；「允许非正式表达」开关可放宽书面语约束。
- **2,404 条七库词库**：五级极性（强正 / 弱正 / 中性 / 弱负 / 强负）、语境敏感词双例句、复合动作标签与 15 个言语行为；支持搜索、筛选、分组、排序、右键改标签 / 极性 / 语境，以及新增与撤销删除。
- **报告可追溯**：每条问题附原文摘句、段落定位与依据；逐词五级极性可在「标注正文」中查看；可从问题跳回正文。
- **历史与撤回**：最多保留 30 份报告；支持多选批量删除与 8 秒内撤销，过期或离页后彻底删除。
- **带走结果**：导出 Markdown / JSON、打印，或复制 9 区中的 AI 提示词再接给外部工具；迁移只增不覆盖，旧报告仍可打开（缺的新区块显示空态）。
- **完整验证**：214 项后端单测；并用 Playwright 在真实浏览器完成工作台、报告、词库、历史与整包 E2E 验收（详见完整手册 §9）。

## 界面预览

| 审校工作台 · 七区规矩 | 词性占比 · 角色与场景倾向 |
| --- | --- |
| ![工作台](docs/screenshots/v4-workbench-default.png) | ![逐角色倾向](docs/screenshots/v4-workbench-tendency.png) |
| **语言校验总览** | **逐角色倾向报告** |
| ![语言校验](docs/screenshots/v4-report-language.png) | ![逐角色倾向报告](docs/screenshots/v4-report-polarity.png) |
| **词库与标签 · 2,404 条** | **句式多样性与句首锚点** |
| ![词库](docs/screenshots/v4-lexicon-2404.png) | ![句式多样性](docs/screenshots/v4-report-diversity.png) |

更多截图见 [docs/USER_GUIDE.md §12.4](docs/USER_GUIDE.md#124-截图索引) 与 [docs/screenshots](docs/screenshots)。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | Python 3.12，**仅标准库**（无第三方运行时依赖）；`http.server` 本地服务、JSON 原子持久化 |
| 前端 | React 18 + TypeScript 5.7 + Vite 6 + lucide-react（构建产物 `web/dist/` 由构建生成，不入库） |
| 桌面壳 | PyInstaller onefile / onedir + C# 自解压启动器（.NET Framework `csc.exe`）；Edge `--app` 应用窗口 |
| 存储 | `<数据目录>/state.json`（原子写）+ `exports/`；无数据库、无账号、无遥测 |
| 测试 | Python `unittest`（214 项）；交付阶段另有 Playwright E2E 验收（不随仓库分发） |
| 发布 | Windows 10/11 x64；`build.ps1` 一键完成前端 → PyInstaller → SFX → 冒烟 |

## 安装方式

### 方式一：Windows 发布包（推荐）

**要求**：Windows 10/11 x64；建议安装 Microsoft Edge（找不到时会回退到系统默认浏览器）。

1. 在本仓库的 **Releases** 页下载 `章法-v1.0.0-win64.zip`（本地已有该交付包时也可直接使用；Git 仓库不提交发布包，见 `.gitignore`），解压到普通本地目录（例如桌面或用户目录下的普通文件夹；**不要**在低完整性 / 沙箱目录里直接运行，详见 [故障排查](docs/USER_GUIDE.md#112-故障排查)）。
2. 双击 `release\章法.exe`。
   - 首次运行会解出自带运行时到 `%TEMP%\ZhangfaRuntime\v<版本>`，随后启动本地服务并打开 Edge 应用窗口。
   - 若 Windows SmartScreen 提示「Windows 已保护你的电脑」，选择「更多信息 → 仍要运行」。
   - `release\章法-pyinstaller.exe` 是不经过 SFX 的单文件版本，用于排障或 SFX 被拦截时的替代。
3. 首次打开会载入示例稿《雾港来信》，可直接点「开始审校」体验完整流程。关闭应用窗口即退出；`--no-window` 模式用 `Ctrl+C` 停止。
4. 数据默认保存在 `%LOCALAPPDATA%\Zhangfa`；想固定位置可传 `--data-dir`（见 [命令行与环境变量](#命令行与环境变量)）。

发布包的 SHA-256 见仓库根目录 [SHA256SUMS.txt](SHA256SUMS.txt)。发布说明与完整排障见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)。

### 方式二：从源码运行

**要求**：Python 3.12（后端只用标准库）；Node.js 22+ 与 pnpm（构建前端）。

```powershell
# 1) 构建前端（首次或修改 web/src 后）
cd web
pnpm install
pnpm build
cd ..

# 2) 启动（Windows 上默认拉起 Edge 应用窗口；无 Edge 时回退默认浏览器）
python -X utf8 app.py

# 只起本地服务、不开窗口（适合截图 / 自动化 / 服务器环境）
python -X utf8 app.py --no-window --port 8765 --data-dir .\ZhangfaData
```

启动后打开终端提示的地址，或访问 `http://127.0.0.1:8765/`。后端无需 `pip install`；如果你只运行后端测试，可跳过第 1 步。

### 方式三：从源码构建 Windows 发布包

**要求**：Windows 10/11 x64；Python 3.12 + PyInstaller（仓库 `vendor/pyinstaller` 已带离线依赖）；Node 22+ 与 pnpm；可选 .NET Framework `csc.exe`（生成 SFX，缺失时退化为 onefile 副本）。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

常用参数：`-SkipInstall`、`-SkipFrontend`、`-SkipExe`、`-SmokeTest`、`-Python <路径>`。完整步骤与常见问题见 [docs/USER_GUIDE.md §10](docs/USER_GUIDE.md#10-构建与发布)。

### 运行测试

```powershell
python -X utf8 -m unittest backend.tests.test_engine backend.tests.test_server backend.tests.test_lexicon_v3 backend.tests.test_lexicon_v4 -v
```

当前四个套件共 **214** 项（引擎 57 / 服务 113 / 词库 44）。其中 3 项是可选的语料出处复核：把环境变量 `ZHANGFA_CORPUS_DIR` 指向与 v4 采词时一致的 28 篇本地语料副本才启用；未设置或本地语料副本已被编辑（篇数 / 字数口径变化）时自动 skip，其余测试可在任意克隆中直接运行。

## API 配置说明

### 需要配置 API Key 吗？

**不需要，也没有任何云端 API Key、Token 或密码。** 章法不调用 OpenAI、Anthropic 等任何外部模型或云服务，也不发送遥测。它提供的是一个仅供本机使用的 HTTP API：

- 只绑定 `127.0.0.1`，没有账号与鉴权——**不要反向代理到公网或暴露到局域网**。
- 默认端口自动分配；实际端口、地址、数据目录写在 `<数据目录>/runtime.json`，也可通过 `--port` 固定。
- 若未来扩展外部模型接入，请把密钥放进 `.env` / `.env.local`（它们已被 [.gitignore](.gitignore) 排除，绝不要提交到 Git）。

### 本地 HTTP API

所有请求 / 响应为 UTF-8 JSON；错误格式统一为 `{"error": "..."}`。常用接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 存活检查：`{ok, name, version}` |
| `GET` | `/api/bootstrap` | 首屏全量状态：`{project, lexicon, reports, meta}`（含数据目录、词库数、报告数、引擎版本） |
| `PUT` | `/api/project` | 保存整个项目（校验 + 归一 + `updatedAt`）；字段错误返回 422 |
| `POST` | `/api/demo` | 恢复示例稿《雾港来信》并保存 |
| `POST` | `/api/check` | 保存项目 → 运行引擎 → 报告入历史；返回 `{report, project, reports}` |
| `GET` | `/api/reports` / `GET /api/reports/<id>` | 历史摘要列表 / 单份完整报告 |
| `DELETE` | `/api/reports/<id>` / `POST /api/reports/bulk-delete` | 单条删除 / 批量删除（`{ids:[...]}`） |
| `PUT` | `/api/lexicon` / `POST /api/lexicon/reset` | 整库替换（≤ 5,000 条）/ 恢复内置 2,404 条 |
| `POST` | `/api/export` | `{reportId, format:"md"\|"json"}` → 写入 `<数据目录>/exports/` |
| `POST` | `/api/open-folder` | 打开 `exports` 或 `data` 目录 |

完整参数、错误码与语义见 [docs/USER_GUIDE.md §12.2](docs/USER_GUIDE.md#122-http-api)。

### 命令行与环境变量

| 参数 / 变量 | 默认 | 作用 |
| --- | --- | --- |
| `--port <1–65535>` | `0` | 监听端口；`0` = 自动选空闲端口（只绑 `127.0.0.1`） |
| `--data-dir <目录>` | 自动选择 | 数据目录；显式指定后只使用该目录，不可写则报错、不静默改道 |
| `--no-window` | 关 | 只起本地服务，不自动开浏览器窗口 |
| `--version` | — | 打印版本后退出 |
| `ZHANGFA_DATA_DIR` | — | 等价于 `--data-dir`（未显式传参时生效） |
| `ZHANGFA_EDGE` | 自动发现 | 指定 `msedge.exe` 路径（找不到 Edge 时手动指路） |
| `ZHANGFA_EDGE_PROFILE` | `<数据目录>\edge-profile` | 指定 Edge 专用配置目录，不碰日常 Edge 配置 |

未显式指定数据目录时，依次尝试：`%LOCALAPPDATA%\Zhangfa` → exe 同级 `ZhangfaData\` → `%USERPROFILE%\Documents\Zhangfa` → `%USERPROFILE%\.zhangfa` → `%TEMP%\ZhangfaData`。构建期变量（`ZHANGFA_NODE`、`ZHANGFA_PNPM_CJS`、`ZHANGFA_PYTHON`、`ZHANGFA_RUNTIME_DEPS`）见完整手册 §2.5 / §10.2。

### 调用示例

```powershell
# 终端 A：只起服务（自动端口写入 <数据目录>\runtime.json）
.\release\章法.exe --no-window --port 8765 --data-dir .\ZhangfaData

# 终端 B：健康检查与运行审校
Invoke-RestMethod http://127.0.0.1:8765/api/health
$project = (Invoke-RestMethod http://127.0.0.1:8765/api/bootstrap).project
$result  = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/check `
  -ContentType 'application/json; charset=utf-8' `
  -Body (@{ project = $project } | ConvertTo-Json -Depth 20)
$result.report.score          # 0–100
$result.report.verdict        # 示例稿：good
```

> 提示：`/api/check` 接收完整 Project 对象；最方便的做法是从 `/api/bootstrap` 取当前项目、在程序里修改字段后整体 PUT 或提交，避免漏字段。

## 使用流程

1. **给稿**：在「审校工作台」粘贴或导入 `.txt`（≤ 2 MB，UTF-8），或点「载入示例」。输入「标题 / 章节名」并添加至少一位主要对话人物。
2. **定规矩**：按 01–07 区调好配比、逐角色 / 场景倾向目标、词性占比、行文规矩、用词复用与句式多样性；右侧实时显示合计 100% 与联动关系。设置会自动保存在本机。
3. **开始审校**：点击「开始审校」；报告分九区，可从「问题与建议」跳回「标注正文」。
4. **读报告与改稿**：先处理「必须处理」，再看「建议打磨」；逐角色卡、句式违规窗口与句首锚点都会给出原文与改法。需要外部 AI 协助时复制「AI 提示词」。
5. **导出 / 回看**：导出 Markdown / JSON 或打印；在「历史记录」按标题、章节、摘要、判定筛选，支持多选批量删除与 8 秒内撤销。
6. **维护词库**：在「词库与标签」搜索 / 筛选 / 排序，右键改标签与极性，添加自拟词条，或恢复内置词库（会先确认）。

## 项目结构

```text
zhangfa/
├─ app.py                     启动器：CLI / 数据目录 / 本地服务 / Edge 应用窗口
├─ build.ps1                  一键构建：前端 → PyInstaller → SFX → 完整性标签 → 冒烟
├─ backend/                   纯标准库 Python 后端
│  ├─ engine.py               审校引擎：切分、词库命中、六项校验、评分、报告、提示词
│  ├─ lexicon_seed.py         七库 2,404 条词库种子（v4.0.0）
│  ├─ samples.py              示例稿《雾港来信》与默认项目
│  ├─ storage.py              state.json 读写 / 校验 / 迁移 / 历史 / 词库
│  ├─ server.py               本地 HTTP API 与静态资源托管
│  └─ tests/                  4 个 unittest 套件（214 项）
├─ web/                       React + TypeScript + Vite 前端
│  ├─ src/pages/              Workbench / Report / Lexicon / History
│  ├─ src/lib/                类型、常量、全局状态与 API 客户端
│  └─ dist/                   构建产物（.gitignore 已忽略）
├─ packaging/sfx/Program.cs   C# 自解压启动器
├─ docs/
│  ├─ USER_GUIDE.md           完整使用手册（原 README；规则 / 数据 / 构建 / API 全解）
│  ├─ OPEN_SOURCE_AUDIT.md    开源前敏感信息与隐私检查报告
│  └─ screenshots/            界面截图（v4 与历史版本）
├─ vendor/pyinstaller/        离线 PyInstaller 依赖（构建打包用）
├─ V4_CONTRACT.md             当前版本契约；V2 / V3 为历史留档
├─ LICENSE                    MIT
├─ .gitignore
└─ README.md
```

> `release/`、`build/`、`web/dist/` 等发布与构建产物已被 `.gitignore` 排除，克隆后需按「安装方式」构建或从 Releases 获取；`vendor/pyinstaller` 随仓库保留以支持离线构建。

## 隐私与数据

- **完全本地**：服务只监听 `127.0.0.1`；无账号、无遥测、无云同步。应用不收集任何稿件内容或使用数据。
- **数据在哪**：全部状态保存在一个 `state.json` 与 `exports/`、`app.log`、`runtime.json` 等文件中（数据目录选择规则见上）。备份只需复制整个数据目录；恢复前请先退出应用。
- **可删除**：单条 / 批量删除报告后服务端持久删除；批量删除可在 8 秒内撤回，离页 / 刷新会立即提交。
- **不接外部 AI**：没有内置大模型，也不会把稿件发给任何服务；报告中的 AI 提示词只是文本，复制与使用由你决定。
- **公开仓库注意**：请勿提交 `state.json`、`exports/`、`.env` 或任何个人目录；详见 [docs/OPEN_SOURCE_AUDIT.md](docs/OPEN_SOURCE_AUDIT.md)。

## 文档与约定

| 文档 | 内容 |
| --- | --- |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | 完整使用手册：七区 / 九区、六项算法、词库、迁移、测试、构建、故障排查、HTTP API |
| [V4_CONTRACT.md](V4_CONTRACT.md) | v4 数据模型、校验规则、报告结构、词库不变量与验收口径 |
| [V3_CONTRACT.md](V3_CONTRACT.md) / [V2_CONTRACT.md](V2_CONTRACT.md) | 历史版本契约（只读留档） |
| [docs/OPEN_SOURCE_AUDIT.md](docs/OPEN_SOURCE_AUDIT.md) | 推送 GitHub 前的密钥扫描、隐私与可移植性检查 |
| [SHA256SUMS.txt](SHA256SUMS.txt) | 发布件与随附文档的 SHA-256 清单 |

版本号含义：应用 `1.0.0`（`backend/__init__.py`、`/api/health`）；引擎 `4.0.0`（报告 `meta.version`）；词库 `4.0.0`（state 的 `lexiconSeedVersion`）；`state.json` 的 `version` 仍为 `1`。

## 已知限制

- **Windows 优先**：发布包与构建脚本面向 Windows 10/11 x64；其他平台可用源码起本地服务并在浏览器使用（Edge 应用窗口在非 Windows 环境不可用）。
- **单机单用户**：同一数据目录不要同时开多个实例；没有跨进程文件锁。
- **启发式而非完整语法分析**：词库匹配、欧化 5 类、角色 / 场景归属、句式模板、句首锚点、语气推断均为规则推断，可能漏报或误报；语境敏感词请按双例句人工复核。
- **`maxRepeat` 上限为窗口 − 1**：窗口 5 时默认上限 2；这是 v4 为避免「3 / 3 永不违规」而做的修正。
- **旧报告不回溯补数据**：v1 / v2 / v3 旧报告仍可打开，但缺少的新区块显示旧版空态；需重新审校才能得到 v4 结果。
- **数据规模**：最多 30 份历史报告；词库上限 5,000 条；导入 `.txt` ≤ 2 MB；JSON 请求体 ≤ 8 MB。
- **不替代作者**：报告是对照你设定规矩的体检单，不是文学裁判；工具不会自动改正文。

完整限制与排障表见 [docs/USER_GUIDE.md §11](docs/USER_GUIDE.md#11-已知限制与故障排查)。

## 贡献

欢迎提交 Issue、改进规则 / 词库或补充测试。开始之前：

1. 阅读 [V4_CONTRACT.md](V4_CONTRACT.md) 与 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)，保持报告字段、评分与默认值向后兼容。
2. 修改后至少运行：
   ```powershell
   python -X utf8 -m unittest backend.tests.test_engine backend.tests.test_server backend.tests.test_lexicon_v3 backend.tests.test_lexicon_v4 -v
   ```
   若改动前端，请运行 `cd web; pnpm build` 确认 TypeScript 与构建通过。
3. 不要提交 `state.json`、`.env`、`exports/` 或 `release/` 等生成物；新词库 / 判定规则变更请同步更新契约与文档。
4. 提交前确认 `git status` 中没有个人路径、密钥或私人稿件。

## 开源前检查

本次公开前审计见 [docs/OPEN_SOURCE_AUDIT.md](docs/OPEN_SOURCE_AUDIT.md)：扫描仓库文本文件，**未发现硬编码 API Key、Token、密码、私钥或凭据**；对关键词命中逐条复核为良性（撤销票据、分词 token、测试夹具、design tokens 等）。作者语料与本地绝对路径已按「仅公开代码」方案处理：语料采词报告已移出仓库，词库 note 改为匿名篇号，示例、测试夹具与文档中的路径 / 角色名已替换为通用示例，详见审计报告。

## License

本项目以 [MIT License](LICENSE) 开源，版权归 Zhangfa Contributors 所有（`Copyright (c) 2026 Zhangfa Contributors`）。你可以自由使用、修改、再分发与商用；请保留版权与许可声明。第三方依赖（React、Vite、lucide-react、PyInstaller 等）遵循各自许可证。
