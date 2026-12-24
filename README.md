# 章法 · 七维词库审校台

**把一章小说交给它，拿回一份能照着改的校阅报告。**

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](#技术栈)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=06181C)](#技术栈)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Local-first](https://img.shields.io/badge/local--first-offline-2F6B55)](#隐私与数据)

章法（Zhangfa）是一个**本地优先的中文小说章节审校工作台**。它不替你写，也不调用云端大模型——词库是作者手里的七维尺子，工作台让作者自己设定配比、角色与场景倾向、句式与重复限制、极性目标以及各项开关。你交来一章草稿，它按**你设定的目标**与七维词库（Taxonomy 2.0）逐词、逐句核对，给出七区块的审校报告：总览、工作台对照、语言校验、七维词库快照、逐词标注、待核对问题，以及一段可直接复制给外部 AI 的改写提示词。综合分是**稿件与作者预期的达成度**，不是文学质量裁判。

> 文章千古事，得失寸心知。 —— 杜甫《偶题》

**当前版本**：应用 `1.7.2` · 引擎 `4.5.0` · 分类学 `2.0.0` · facets schema `2.0.0` · 内置词库 `4.4.0`（3,105 条 + 32 条本项目编辑词，不改词库）· 数据格式 `v1`。v1.7.2 修复“同一份报告、历史卡 52 / 报告页 97”的公开分数口径错位：历史摘要、历史卡、档案总览、报告页与导出只读**作者目标达成度**，顶层 `score / verdict / verdictLabel / issues` 与 `report.workbench` 同源；旧质量分只退到 `legacyAudit`，引擎 `4.5.0`、词库 `4.4.0` 与工作台公式未改。v1.7.1 重写内置示例《雾港来信》并校准示例的作者自设目标：默认审校 **97 / 100「贴近预期」**，22 个启用子规则中 21 达标、1 偏差提醒、0 未达标。v1.7.0 在 [Taxonomy 2.0 七维本体](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md) 上恢复作者工作台：配比、角色与场景倾向、句式与重复约束、自由开关与百分比改为从七维标签投影、由作者自己定目标；报告与 AI 提示词同步恢复对应约束。工作台口径见 [v1.7.0 报告](docs/V1.7.0_WORKBENCH_REPORT.md)，示例重写见 [v1.7.1 报告](docs/V1.7.1_SAMPLE_REWRITE_REPORT.md)，本轮修复见 [v1.7.2 分数口径一致性报告](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md)。v1.6.0 的七维重建仍是**本体迁移初标**的可运行基线，不宣称已满足重建需求书全部逐词语义验收，详见 [v1.6.0 报告](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md)；工作台入口不再采用 v1.6.0 的“只读稿纸”方向。历史：v1.5.0 的 102 条词库补位见 [v1.5.0 报告](docs/V1.5.0_LEXICON_REPORT.md)，v1.4.0 的 450 条增补见 [v1.4.0 报告](docs/V1.4.0_LEXICON_REPORT.md)，其余见 [文档与约定](#文档与约定)。

![章法七维作者工作台](docs/screenshots/v1.7.2-workbench-1480.png)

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

- **作者工作台（v1.7.0 恢复，改接七维）**：稿纸、导入、示例与自动保存仍在；右侧恢复主要对话人物、横竖配比滑杆与开关、角色／场景倾向、词性与词语重复边界、句式限制。区别是：五要素、角色场景三倾向、词性占比和极性都不再吃旧七库，而由七维标签（`descriptionObjects`、词性、数值极性等）投影；目标由作者自己调，关掉的规则既不算分也不算违规。自由的配比百分比、自由开关与自定目标回到产品中心。
- **七区块的七维审校报告**：总览、工作台对照、语言校验、七维词库快照、标注正文、待核对问题、AI 提示词。总览环形读数是**作者目标综合达成度**（全部启用且可计算子规则等权）；工作台对照列出每项目标、实测、偏差和判定。它衡量“稿件离你的预期多远”，不是文学优劣分。
- **规则恢复但不走老路**：对话由引号内文字识别；非引号句用七维投影到旁白、动作、情态、场景，逐词给可核对依据；角色与场景三倾向只统计已标注的 `-3…+3` 数值极性（正值正面、0 中性、负值负面，`null` 不参与、不按 0）。欧化句式、口语痕迹、句式多样性仍保留；词性占比、重复与句式约束重新参与工作台对照。
- **词库与七维本体（v1.6.0 Taxonomy 2.0）**：保留 **3,105 条**旧内置词作为检索底表（4.4.0），另编入 32 条本项目编辑词。旧七库只作历史兼容，不再主导词库页或标注；受控词表唯一数据源为 `backend/taxonomy_registry.json`，`backend/taxonomy.py` 只加载、校验和查询词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性七个维度的 175 个值。新增/停用标签走带版本与审计历史的治理 API／CLI，无需改源码枚举；当前是文件治理，不是在线编辑后台。词条以多值受控代码保存于 `backend/taxonomy_annotations.json`，同级 OR、跨维 AND，客观领域→细分按父级级联；数值极性 −3…+3 与未标注默认均不选中，`null` 不按 0 计。**本版仍是本体迁移基线：3,137 条中 2,549 条为 `provisional` 机器初标、476 条极性未标、48 条语境依赖；已逐词复核 37 条，另 27 个量词性短语经复核标为不适用（不再强填语义维），仍有 3,066 条为 `medium` 置信，`mind` 等新桶也仍过大；详见 [v1.6.0 报告 §3、§6](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md#3-全量重标的实际做法与前后对照)。** 旧 v1.3.0 八维 Facets 口径已被取代。

它离线运行在 `127.0.0.1`，不登录、不联网、不上传稿件；数据只写在本机数据目录。**AI 只是可选的最后一步**：报告里会生成一段包含规则、命中与问题位置的提示词，由你主动复制给任意外部 AI。

详细规则、默认值、算法口径与迁移说明见完整手册：[docs/USER_GUIDE.md](docs/USER_GUIDE.md)。v1.0.0 基线契约见 [V4_CONTRACT.md](V4_CONTRACT.md)；**现行** [v1.7.2 分数口径一致性修复报告](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md)，上一版 [v1.7.1 示例重写报告](docs/V1.7.1_SAMPLE_REWRITE_REPORT.md)，工作台口径、证据与边界见 [v1.7.0 作者工作台报告](docs/V1.7.0_WORKBENCH_REPORT.md)；[v1.6.0 七维重建报告](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md) 与 [重建需求书](docs/LEXICON_TAXONOMY_REBUILD_REQUIREMENTS.md) 仍是七维分类学与数据方面的依据，其中“移除工作台”的入口决定已由 v1.7.0 取代。v1.5.0 的 102 条词库补位（3,105 条 / 4.4.0）见 [docs/V1.5.0_LEXICON_REPORT.md](docs/V1.5.0_LEXICON_REPORT.md)，v1.4.0 的 450 条增补见 [docs/V1.4.0_LEXICON_REPORT.md](docs/V1.4.0_LEXICON_REPORT.md)；v1.3.0 的旧多维标签口径仅作历史留档。安全 / 数据 / 报告核心契约沿用 [docs/V1.1.0_CONTRACT_DELTA.md](docs/V1.1.0_CONTRACT_DELTA.md)；v1.0.1 的历史增量见 [docs/V1.0.1_CONTRACT_DELTA.md](docs/V1.0.1_CONTRACT_DELTA.md)。

## 功能亮点

- **本地优先、开箱即用**：Windows 发布包是单文件自解压程序，双击启动本地服务并用 Edge 应用窗口打开；不会向任何服务器发请求，不需要账号或 API Key。
- **作者的尺子，不是软件的戒律**：默认配比仍是可一键改动的起点（对话 55% / 旁白 10% / 动作 15% / 情态 10% / 场景 10%），滑杆始终合计 100%，也可关掉任一项；主要对话人物、逐角色与逐场景的正面／中性／负面目标、词性占比、重复上限与句式窗口都可调整或整体关闭。没有填写人物也可以审校；软件不会用自己的权重替你决定作品该怎么写。
- **防止模板化对白**：对白句式模板 + **句首锚点**（人物名 / 人称代词 / 引号 / 其他）双检查；连续窗口内重复超限、或角色名反复出现在段首会提示。窗口 3 / 上限 3 这类会空转的设置会自动夹紧为 3 / 2。
- **句面语言校验**：欧化句式（长定语、的/地/得连用、万能动词 + 抽象名词、……之一为高置信度；高置信度命中 1–4 处记 `warn`、≥5 处判 `fail`；`当……时` 仅低置信度提示、不计分；`每当……时` / `正当……时` 为自然句式，不计）、口语痕迹与句式多样性（含句首锚点）。「允许非正式表达」只改变高置信度问题的提示级别（warning / info）与说明，不改变命中数、校验结果或得分。v1.7.0 还把作者设定的词性占比、用词重复、句式多样性与句首锚点边界纳入「工作台对照」，按同一条新尺子判是否达到自设目标。
- **3,105 条词底表（4.4.0）+ 32 条项目编辑词**：旧七库、五级极性、语境敏感词与 15 个言语行为仅作历史字段和旧报告兼容，不再是词库页、七维标注或新报告的主口径。现行数据存于 `backend/taxonomy_annotations.json`，受控词表存于 `backend/taxonomy_registry.json`。v1.5.0 的历史增补 102 条（情感 67、动作 5、神态 9、心理 9、外貌 12）见 [v1.5.0 报告 §2](docs/V1.5.0_LEXICON_REPORT.md#2-更新说明)；v1.4.0 新增 450 条的记录见 [v1.4.0 报告 §2](docs/V1.4.0_LEXICON_REPORT.md#2-更新说明)；v1.2.0 新增 175 条见 [v1.2.0 报告 §3](docs/V1.2.0_LEXICON_REPORT.md#3-增量构成)。
- **同一个词，七张面孔（v1.6.0 七维标签页）**：词库页由 `LexiconV16.tsx` 接管，旧「题材快捷」和旧七库主导导航退出当前界面。七维各有完整筛选与画像；同维多选 OR、跨维 AND，一级领域只显示所属细分并随结果收敛；数值极性支持 −3…+3 与未标注，复合极性／语境反转／唤醒度是独立标签；词画像同时展示同维多值。报告的总览、七维聚合（`TaxonomyReportSection.tsx`）、标注正文与 AI 提示词都使用这套七维口径，不再用旧标签渲染或统计。旧报告的旧字段原样保留不回溯；v1.3.0 的八维旧口径仅作历史资料。
- **报告可追溯**：每条纳入的待核对问题附原文摘句、段落定位与依据；逐词可在「标注正文」悬停查看七维标签、数值极性（−3…+3，未标注为 `null`）与复核状态；可从问题跳回正文。新增的「工作台对照」逐项同时展示作者目标和当前实测、偏差、判定与得分，并可从占比行定位命中词；角色／场景倾向与用词指纹也用七维数值极性重新聚合，不再展示旧五级标签。
- **历史与撤回**：最多保留 30 份报告；历史卡、筛选、档案总览与报告页读同一份公开分数。带作者工作台的报告公开为作者目标达成度；更早的 v1.7.0 / v1.7.1 报告在首次载入时把旧质量分留档 `legacyAudit` 并统一公开投影（不重算规则），没有 `workbench` 的 v1.3–v1.6 旧报告仍保留自己的历史分数与原提示；支持多选批量删除与 8 秒内撤销，过期或离页后彻底删除；词库删除有二次确认，确认后 15 秒内可撤销。
- **带走结果**：导出 Markdown / JSON、打印，或复制 AI 提示词再接给外部工具。v1.7.0 的 Markdown 与提示词会写入作者自设的工作台目标与实测偏差，并继续走七维词库证据链；旧报告仍可打开但不自动重算，旧字段只作历史兼容。
- **完整验证与边界**：v1.7.2 最终全量 **371** 项单测（十四套件，3 项可选语料复核默认 skip，`OK`），含 `test_score_consistency_v172` 6 项（公开分数同源、空目标不按 0、旧报告不回溯、已落盘旧报告自愈、幂等）及 `test_taxonomy_v17` 11 项。前端 TypeScript/Vite 构建通过；构建脚本与 SFX 真实 HTTP 冒烟、两 EXE `--version`、1480 / 820 / 390 宽无头实拍与无横向溢出检查见 [v1.7.2 报告](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md)、[v1.7.1 报告](docs/V1.7.1_SAMPLE_REWRITE_REPORT.md) 与 [v1.7.0 报告](docs/V1.7.0_WORKBENCH_REPORT.md)。**无头冒烟和截图不是完整 Playwright 交互验收；也没有全量逐词人工复核。** 词库数据质量边界仍见 [v1.6.0 报告 §6](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md#6-明确未完成项需后续批次)。

## 界面预览

| 审校工作台 · 七区规矩 | 词性占比 · 角色与场景倾向 |
| --- | --- |
| ![工作台](docs/screenshots/v4-workbench-default.png) | ![逐角色倾向](docs/screenshots/v4-workbench-tendency.png) |
| **语言校验总览** | **逐角色倾向报告** |
| ![语言校验](docs/screenshots/v4-report-language.png) | ![逐角色倾向报告](docs/screenshots/v4-report-polarity.png) |
| **词库与标签（v4.0.0 历史截图，现 3,105 条）** | **句式多样性与句首锚点** |
| ![词库](docs/screenshots/v4-lexicon-2404.png) | ![句式多样性](docs/screenshots/v4-report-diversity.png) |

更多截图见 [docs/USER_GUIDE.md §12.4](docs/USER_GUIDE.md#124-截图索引) 与 [docs/screenshots](docs/screenshots)。

> 本节的 `v4-*.png` 是 v4.0.0 / v1.0.0 时期的历史截图（词库仍显示 2,404 条）；v4.1.0 清退 62 个场景库词条后为 2,378 条；v4.2.0 增补 175 条后为 2,553 条；v4.3.0 再增 450 条后为 3,003 条；v4.4.0 补位 102 条后为 3,105 条。v1.0.1 的 UI 修复截图与验证见 [docs/V1.0.1_IMPLEMENTATION_REPORT.md](docs/V1.0.1_IMPLEMENTATION_REPORT.md)。

**v1.1.0 界面实拍**（W3/W4 修复后；完整尺寸见 [docs/screenshots](docs/screenshots)）：

| 工作台 · 1024（hero 不再被盖住） | 工作台 · 390（底部导航，顶栏不再重叠） | 历史 · 390（筛选条可见） |
| --- | --- | --- |
| ![工作台 1024](docs/screenshots/v1.1.0-workbench-1024.png) | ![工作台 390](docs/screenshots/v1.1.0-workbench-390.png) | ![历史 390](docs/screenshots/v1.1.0-history-390.png) |
| **报告 · 1440（九区导航单行）** | **报告 · 390（箭头导航）** | **旧规则报告提示** |
| ![报告 1440](docs/screenshots/v1.1.0-report-1440.png) | ![报告 390](docs/screenshots/v1.1.0-report-390.png) | ![旧规则提示](docs/screenshots/v1.1.0-report-old-notice.png) |
| **词库 · 1440（窗口化渲染）** | | |
| ![词库 1440](docs/screenshots/v1.1.0-lexicon-1440.png) | | |

**v1.3.0 界面实拍（已过时）**（旧多维标签 / 语境分析 / 短语结构；采集于 v1.3.0、当时词库 2,553 条。v1.4.0 / v1.5.0 界面未变，**v1.6.0 已改为七维标签页，本节截图不再是现行 UI**；完整尺寸见 [docs/screenshots](docs/screenshots)）：

| 词库 · 1440（多维索引：题材快捷、六个词级维度、词画像） | 词库 · 390（窄屏同功能） |
| --- | --- |
| ![词库多维索引 1440](docs/screenshots/v1.3.0-lexicon-facets-1440.png) | ![词库多维索引 390](docs/screenshots/v1.3.0-lexicon-facets-390.png) |

**v1.7.2 界面实拍（现行；重写后的《雾港来信》默认达成度 97，历史卡与报告页同源）**（1480×940；窄屏另见 390 实拍与 [v1.7.2 报告](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md)；上一版 820 宽记录见 [v1.7.1 报告](docs/V1.7.1_SAMPLE_REWRITE_REPORT.md)）：

| 作者工作台 · 七维口径与配比 | 审校报告 · 综合达成度 97 | 历史记录 · 同一份报告 97 / 4 项待核对 |
| --- | --- | --- |
| ![v1.7.2 作者工作台](docs/screenshots/v1.7.2-workbench-1480.png) | ![v1.7.2 报告总览](docs/screenshots/v1.7.2-report-top-1480.png) | ![v1.7.2 历史卡同源](docs/screenshots/v1.7.2-history-score-1480.png) |
| **工作台对照 · 目标／实测／偏差** | **逐角色与场景倾向** | **窄屏工作台对照 · 390** |
| ![v1.7.2 工作台对照](docs/screenshots/v1.7.2-report-workbench-1480.png) | ![v1.7.2 逐角色倾向](docs/screenshots/v1.7.2-report-workbench-tendency-1480.png) | ![v1.7.2 窄屏](docs/screenshots/v1.7.2-report-workbench-390.png) |

**v1.6.0 界面实拍（上一版；只读工作台入口已被 v1.7.0 撤销，其余七维界面继续沿用）**（工作台 1480×940 / 390×900，其余 1480×940；完整尺寸见 [docs/screenshots](docs/screenshots)）：

| 七维词库 · 词条与画像 | 七维词库 · 词画像特写 | 审校报告 · 七维词库画像 |
| --- | --- | --- |
| ![七维词库](docs/screenshots/v1.6.0-lexicon-taxonomy-1480.png) | ![七维词画像](docs/screenshots/v1.6.0-lexicon-profile-1480.png) | ![报告七维词库画像](docs/screenshots/v1.6.0-report-facets-1480.png) |
| **七维工作台 · 1480（只读稿件，无旧配比滑杆）** | **七维工作台 · 390（窄屏无横向溢出）** | **开始审校后进入七维报告** |
| ![七维工作台 1480](docs/screenshots/v1.6.0-workbench-1480.png) | ![七维工作台 390](docs/screenshots/v1.6.0-workbench-390.png) | ![审校冒烟](docs/screenshots/v1.6.0-workbench-report-smoke-1480.png) |

## 技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | Python 3.12，**仅标准库**（无第三方运行时依赖）；`http.server` 本地服务、JSON 原子持久化 |
| 前端 | React 18 + TypeScript 5.7 + Vite 6 + lucide-react（构建产物 `web/dist/` 由构建生成，不入库） |
| 桌面壳 | PyInstaller onefile / onedir + C# 自解压启动器（.NET Framework `csc.exe`）；Edge `--app` 应用窗口 |
| 存储 | `<数据目录>/state.json`（原子写）+ `exports/`；无数据库、无账号、无遥测 |
| 测试 | Python `unittest`（371 项，十四套件，3 项可选语料复核默认 skip）；v1.7.2 使用无头 Chrome 走工作台→报告→历史→重新打开并做视口实拍与溢出检查；旧版 Playwright 验收脚本未随仓库分发、未整套重跑 |
| 发布 | Windows 10/11 x64；`build.ps1` 一键完成前端 → PyInstaller → SFX → 冒烟 |

## 安装方式

### 方式一：Windows 发布包（推荐）

> **v1.7.2 说明**：本版修复报告公开分数口径错位，**不改变作者工作台算法、评分引擎与词库数据**（引擎仍 4.5.0、内置词底表仍 4.4.0）。重新打包 `release\章法.exe`（SFX，10,040,320 字节，SHA-256 `26D9EC05A60E06725A34B67672A76B6499ABEDDB4D141ECE108EA83C8CD53002`）与 `release\章法-pyinstaller.exe`（10,127,280 字节，SHA-256 `2FB99FFC6A84594D2DE6EB74C6C9970756F1DA929AEB00FE2306EED36AED5569`），并生成 `章法-v1.7.2-win64.zip`（GitHub Release 资产名 `zhangfa-v1.7.2-win64.zip`）；两件均通过 `--version`（`章法 1.7.2`），SFX 通过健康检查与审校冒烟，完整哈希见根 `SHA256SUMS.txt` 与 [v1.7.2 报告](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md)。本次打包包含公开分数统一投影、既有报告读数自愈、历史卡与报告页一致展示及全部上一版内容；旧 v1.7.1、v1.7.0、v1.6.0 与更早发布 zip 保留为历史副本。

**要求**：Windows 10/11 x64；建议安装 Microsoft Edge（找不到时会回退到系统默认浏览器）。

1. 在本仓库的 **Releases** 页（或仓库根目录）获取 `zhangfa-v1.7.2-win64.zip`（本地产物为 `章法-v1.7.2-win64.zip`；Git 仓库不提交发布包，见 `.gitignore`），解压到普通本地目录（例如桌面或用户目录下的普通文件夹；**不要**在低完整性 / 沙箱目录里直接运行，详见 [故障排查](docs/USER_GUIDE.md#112-故障排查)）。若仍看到 `v1.7.1` 或更早的包，其历史卡可能仍显示 52 分 / 16 项旧读数，且更早的 v1.7.0 示例仍是 1,077 字 / 43 分旧稿；那些旧包不含本版的分数口径修复。
2. 双击 `release\章法.exe`。
   - 首次运行会解出自带运行时到 `%TEMP%\ZhangfaRuntime\v<版本>`，随后启动本地服务并打开 Edge 应用窗口。
   - 若 Windows SmartScreen 提示「Windows 已保护你的电脑」，选择「更多信息 → 仍要运行」。
   - `release\章法-pyinstaller.exe` 是不经过 SFX 的单文件版本，用于排障或 SFX 被拦截时的替代。
3. 首次打开会载入示例稿《雾港来信》（1,450 字 / 19 段），可直接点「开始审校」体验完整流程（默认七维工作台综合达成度 97 分，21 达标 / 1 提醒 / 0 未达标）。关闭应用窗口即退出；`--no-window` 模式用 `Ctrl+C` 停止。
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
python -X utf8 -m unittest backend.tests.test_engine backend.tests.test_engine_fixes backend.tests.test_engine_w3w4 backend.tests.test_server backend.tests.test_backend_fixes backend.tests.test_lexicon_v3 backend.tests.test_lexicon_v4 backend.tests.test_lexicon_v42 backend.tests.test_lexicon_v43 backend.tests.test_lexicon_v44 backend.tests.test_taxonomy_v16 backend.tests.test_taxonomy_v17 backend.tests.test_taxonomy_registry backend.tests.test_score_consistency_v172 -v
```

当前十四个套件共 **371** 项（v1.7.2 新增 `test_score_consistency_v172` 6 项；v1.7.0 新增 `test_taxonomy_v17` 11 项；v1.6.0 用 `test_taxonomy_v16` 14 项替代原 `test_facets` 20 项，并增加 `test_taxonomy_registry` 4 项；其余套件沿用）。其中 3 项是可选的语料出处复核：把环境变量 `ZHANGFA_CORPUS_DIR` 指向与 v4 采词时一致的 28 篇本地语料副本才启用；未设置或本地语料副本已被编辑（篇数 / 字数口径变化）时自动 skip，其余测试可在任意克隆中直接运行。

## API 配置说明

### 需要配置 API Key 吗？

**不需要，也没有任何云端 API Key、Token 或密码。** 章法不调用 OpenAI、Anthropic 等任何外部模型或云服务，也不发送遥测。它提供的是一个仅供本机使用的 HTTP API：

- 只绑定 `127.0.0.1`，没有账号与鉴权——**不要反向代理到公网或暴露到局域网**。v1.0.1 起服务只接受回环 Host（`127.0.0.1` / `localhost` / `[::1]`），CORS 默认同源、对其他源返回 `403` 且不带放行头；确需可信跨源工具时用 `ZHANGFA_ALLOWED_ORIGINS` 显式列出 origin。
- 默认端口自动分配；实际端口、地址、数据目录写在 `<数据目录>/runtime.json`，也可通过 `--port` 固定。
- 同一个数据目录有跨进程独占锁：第二个实例会在启动时被拒绝，不再出现两个进程交替写同一份 state；同一端口也不会被两个实例静默共用。
- 若未来扩展外部模型接入，请把密钥放进 `.env` / `.env.local`（它们已被 [.gitignore](.gitignore) 排除，绝不要提交到 Git）。

### 本地 HTTP API

所有请求 / 响应为 UTF-8 JSON。v1.0.0 的错误体为 `{"error": "..."}`；v1.0.1 起并发与请求校验错误另带 `code` 与 `revision`（如 `{"error":"…","code":"revision_conflict","revision":12}`）。v1.1.0 新增：重复词条 id 返回 `422 duplicate_lexicon_id`；数值越界返回 400/422 且不落盘；未预期的服务端失败统一为 `500 {"error":"服务器内部错误，请稍后重试或查看日志","code":"internal_error"}`（不回显内部异常）；`bootstrap.meta` 增加 `engineVersion`。v1.2.0 不改 API 结构，`bootstrap` 的 `lexicon` 默认 2,553 条（4.2.0）。v1.3.0 新增 `bootstrap.facets`、`report.facets` 与可选的 `project.analysisOptions.contextAi`；其余旧字段不变。v1.4.0 不改 API 结构，`bootstrap` 的 `lexicon` 默认 3,003 条（4.3.0），`facets` 自动覆盖 3,003 条。v1.5.0 同样不改 API 结构，`bootstrap` 的 `lexicon` 默认 3,105 条（4.4.0），`facets` 自动覆盖 3,105 条。v1.6.0 端点不变，`bootstrap.facets` 升为 **schema 2.0.0 的七维目录与标注**（`taxonomyVersion`、`dimensions`、`entries`、`stats`、`method`、`batch`）；`/api/check` 的报告 `facets` 同步使用七维新口径；旧报告字段仍可读但不重算。v1.7.0 另在 `/api/check` 报告新增 `report.workbench`（作者目标的七维实测与综合达成度），`bootstrap.meta.engineVersion` 升为 `4.5.0`；旧报告无该字段或为 `null`。**v1.7.2 起带 `workbench` 的报告顶层 `score / verdict / verdictLabel / summary / issues` 与 `report.workbench` 同源投影（`issues` 只保留 canonical 列表），旧质量分退至 `legacyAudit`；公开作者判定为 `author_aligned / author_close / author_apart / author_unset`，无启用目标时 `score = null`。**完整字段见 [docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md) 与 [docs/V1.7.0_WORKBENCH_REPORT.md](docs/V1.7.0_WORKBENCH_REPORT.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 存活检查：`{ok, name, version}` |
| `GET` | `/api/bootstrap` | 首屏全量状态：`{project, lexicon, reports, meta, revision}`；响应头 `ETag: "<revision>"`；`meta.engineVersion` 为引擎版本 |
| `PUT` | `/api/project` | 保存整个项目（校验 + 归一 + `updatedAt`）；需 `If-Match`；字段错误 422 |
| `POST` | `/api/demo` | 恢复示例稿《雾港来信》并保存；需 `If-Match` |
| `POST` | `/api/check` | 保存项目 → 运行引擎 → 报告入历史；需 `If-Match`；返回 `{report, project, reports, revision}` |
| `GET` | `/api/reports` / `GET /api/reports/<id>` | 历史摘要列表 / 单份完整报告 |
| `DELETE` | `/api/reports/<id>` / `POST /api/reports/bulk-delete` | 单条删除 / 批量删除（`{ids:[...]}`）；需 `If-Match`；成功返回 `revision` 与剩余摘要 |
| `PUT` | `/api/lexicon` / `POST /api/lexicon/reset` | 整库替换（≤ 5,000 条；重复 id 422）/ 恢复内置 3,105 条；需 `If-Match` |
| `POST` | `/api/export` | `{reportId, format:"md"\|"json"}` → 写入 `<数据目录>/exports/` |
| `POST` | `/api/open-folder` | 打开 `exports` 或 `data` 目录 |

**v1.0.1 起的变更请求规则**：7 个变更端点（`PUT /api/project`、`PUT /api/lexicon`、`POST /api/lexicon/reset`、`POST /api/demo`、`POST /api/check`、`DELETE /api/reports/<id>`、`POST /api/reports/bulk-delete`）必须带 `If-Match`，值取自最近一次 bootstrap / 变更响应的 `revision`；`If-Match: 3`、`If-Match: "3"`、`If-Match: W/"3"` 均可。缺失返回 `428 revision_required`，格式错误返回 `400 revision_invalid`，基于旧 revision 返回 `409 revision_conflict` 并附当前最新 `revision`（重新读取或合并后重试）。成功响应顶层带新 `revision` 和 `ETag`。所有 `GET`、`OPTIONS`、`/api/export`、`/api/open-folder` 不需要 `If-Match`。CORS 细节、Host 校验、单实例与数据校验见 [docs/V1.0.1_CONTRACT_DELTA.md](docs/V1.0.1_CONTRACT_DELTA.md)，v1.1.0 的补充见 [docs/V1.1.0_CONTRACT_DELTA.md](docs/V1.1.0_CONTRACT_DELTA.md)；v1.0.0 完整错误码见 [docs/USER_GUIDE.md §12.2](docs/USER_GUIDE.md#122-http-api)。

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
| `ZHANGFA_ALLOWED_ORIGINS` | 空（只允许同源） | 逗号分隔的精确 `http(s)` origin 白名单；`*`、`file://`、带路径项会被忽略 |

未显式指定数据目录时，依次尝试：`%LOCALAPPDATA%\Zhangfa` → exe 同级 `ZhangfaData\` → `%USERPROFILE%\Documents\Zhangfa` → `%USERPROFILE%\.zhangfa` → `%TEMP%\ZhangfaData`。构建期变量（`ZHANGFA_NODE`、`ZHANGFA_PNPM_CJS`、`ZHANGFA_PYTHON`、`ZHANGFA_RUNTIME_DEPS`）见完整手册 §2.5 / §10.2。

### 调用示例

```powershell
# 终端 A：只起服务（自动端口写入 <数据目录>\runtime.json）
.\release\章法.exe --no-window --port 8765 --data-dir .\ZhangfaData

# 终端 B：健康检查与运行审校（v1.0.1 起：变更请求带 If-Match）
$base = 'http://127.0.0.1:8765'
Invoke-RestMethod "$base/api/health"
$state   = Invoke-RestMethod "$base/api/bootstrap"
$project = $state.project
$result  = Invoke-RestMethod -Method Post -Uri "$base/api/check" `
  -Headers @{ 'If-Match' = '"' + $state.revision + '"' } `
  -ContentType 'application/json; charset=utf-8' `
  -Body (@{ project = $project } | ConvertTo-Json -Depth 20)
$result.report.workbench.score        # 作者目标达成度 0–100 或 null（示例默认 97）
$result.report.workbench.verdict      # good=贴近预期 / ok=尚有偏差 / low=偏离预期
$result.revision              # 本次提交后的最新 revision
```

> 提示：`/api/check` 接收完整 Project 对象；最方便的做法是从 `/api/bootstrap` 取当前项目、在程序里修改字段后整体 PUT 或提交，避免漏字段。v1.0.0 发布包不接受上述 `If-Match`（它尚不支持 revision），此示例对应 v1.0.1 及之后的源码 / 发布包；若收到 `409`，用响应中的 `revision` 重新读取后再提交。

## 使用流程

1. **给稿**：在「审校工作台」粘贴或导入 `.txt`（≤ 2 MB，UTF-8），或点「载入示例」。稿纸的标题／章节名、自动保存和正文校验照旧；主要对话人物只是可增删的规则变量，不填也能审校。
2. **先定你自己的尺子（也可全用默认）**：右栏编辑主要对话人物、五要素配比（各项可开关，合计 100%）、角色／场景正负中倾向、词性占比要求、用词重复与句式边界。新工作台的五要素与倾向不再读旧七库字段；每组都实时说明依据的是哪一维七维标签。改完滑杆或开关会随项目自动保存。
3. **开始审校**：点击「开始审校」；v1.7.0 报告呈现七个内容区块——总览、工作台对照、语言校验、七维词库快照、标注正文、待核对问题、AI 提示词，可从问题跳回正文。无主要人物或全部规则关闭也能生成报告；没有启用规则时不虚构综合分。
4. **读报告与改稿**：总览环形读数是“稿件相对你刚才设定目标的综合达成度”；「工作台对照」逐项展示目标、实测、偏差、判定和子规则得分，并列出角色／场景与用词实例。再看语言校验、七维快照与待核对问题；最后复制「AI 提示词」时，它会把作者目标与偏差一并交给外部 AI。
5. **导出 / 回看**：导出 Markdown / JSON 或打印；在「历史记录」按标题、章节、摘要、判定筛选，支持多选批量删除与 8 秒内撤销。旧报告仍可打开，旧规则生成的字段不会作为 v1.7 报告的自动重算依据；v1.6 的只读入口已撤销，当前入口是 `Workbench.tsx`（引擎已新接七维）。
6. **词库与标签**：现行页面用七维筛选、搜索与词条画像；同维多选 OR、跨维 AND，可按维展开／折叠或清除，并查看数值极性 −3…+3 与未标注（`null` 不计入均值）。旧右键编辑界面不再主导当前路由，历史自定义词条和旧报告字段仍兼容保留。

## 项目结构

```text
zhangfa/
├─ app.py                     启动器：CLI / 数据目录 / 本地服务 / Edge 应用窗口
├─ build.ps1                  一键构建：前端 → PyInstaller → SFX → 完整性标签 → 冒烟
├─ backend/                   纯标准库 Python 后端
│  ├─ engine.py               审校引擎：切分、七维词库命中、工作台/语言校验、报告、提示词
│  ├─ taxonomy_workbench.py   v1.7 作者工作台：目标归一、七维配比投影、角色场景极性聚合、作者目标达成度
│  ├─ taxonomy.py              Taxonomy 2.0 本体加载、校验与查询（不再保存标签枚举）
│  ├─ taxonomy_registry.json   受控词表唯一数据源：7 维 175 值、层级、稳定代码与启停（随 EXE 打包）
│  ├─ taxonomy_registry_admin.py 标签数据治理：新增/停用、版本 bump、审计 history、原子写入
│  ├─ taxonomy_facets.py       新本体的目录、多对多 entries、聚合统计、报告 facets
│  ├─ taxonomy_annotations.json 七维迁移初标快照（3,105 内置 + 32 编辑词；随 EXE 打包）
│  ├─ facets.py               兼容门面：旧名称委托给 taxonomy_facets，保留旧报告读取
│  ├─ lexicon_seed.py         3,105 条内置词底表（v4.4.0；本版不改，旧七库字段仅作历史兼容）
│  ├─ samples.py              示例稿《雾港来信》与默认项目
│  ├─ storage.py              state.json 读写 / 校验 / 迁移 / 历史 / 词库
│  ├─ server.py               本地 HTTP API 与静态资源托管
│  └─ tests/                  unittest 套件（沿用各版本回归套件；v1.6.0 以 test_taxonomy_v16 取代 test_facets）
├─ web/                       React + TypeScript + Vite 前端
│  ├─ src/pages/              Workbench（v1.7 现行入口，已接七维）/ LexiconV16 / Report / WorkbenchReportSection / TaxonomyReportSection / History
│  ├─ src/lib/                类型、常量、全局状态与 API 客户端
│  └─ dist/                   构建产物（.gitignore 已忽略）
├─ packaging/sfx/Program.cs   C# 自解压启动器
├─ docs/
│  ├─ USER_GUIDE.md           完整使用手册（原 README；规则 / 数据 / 构建 / API 全解）
│  ├─ OPEN_SOURCE_AUDIT.md    开源前敏感信息与隐私检查报告
│  ├─ LEXICON_TAXONOMY_REBUILD_REQUIREMENTS.md  v1.6.0 七维重建需求书（原始输入；数据边界仍现行）
│  ├─ V1.7.2_SCORE_CONSISTENCY_REPORT.md **现行** v1.7.2 分数口径一致性：单源投影、旧报告自愈、回归与验证
│  ├─ V1.7.1_SAMPLE_REWRITE_REPORT.md v1.7.1 示例《雾港来信》重写、默认目标校准、实测与验证（历史快照）
│  ├─ V1.7.0_WORKBENCH_REPORT.md v1.7.0 作者工作台恢复：口径、实测、验证与边界（工作台机制仍现行，示例数字为历史快照）
│  ├─ V1.6.0_TAXONOMY_REBUILD_REPORT.md 上一版 v1.6.0 实现、实测、未完成项（工作台入口决定已被 v1.7 纠正）
│  ├─ V1.5.0_LEXICON_REPORT.md       v1.5.0 词库 4.4.0 缺口补位、验证与边界（历史）
│  ├─ V1.4.0_LEXICON_REPORT.md       v1.4.0 词库 4.3.0 增补、验证与边界
│  ├─ V1.3.0_FACETS_REPORT.md        v1.3.0 旧八维标签：已被 v1.6.0 Taxonomy 2.0 取代（历史留档）
│  ├─ V1.2.0_LEXICON_REPORT.md       v1.2.0 词库 4.2.0 增补、验证与发布记录
│  ├─ V1.1.0_CONTRACT_DELTA.md       v1.1.0 现行行为增量契约（数据校验 / 引擎 4.2.0 / W3-W4 报告与 UI）
│  ├─ V1.1.0_IMPLEMENTATION_REPORT.md v1.1.0 实施、验证与发布记录
│  ├─ V1.0.1_CONTRACT_DELTA.md       v1.0.1 历史增量契约（CORS / 单实例 / revision / 引擎 4.1.0）
│  ├─ V1.0.1_IMPLEMENTATION_REPORT.md v1.0.1 实施、验证与未完成项
│  ├─ scripts/taxonomy_registry_admin.py（位于仓库 scripts/） validate / add-tag / set-active 命令行
│  ├─ scripts/build_taxonomy_annotations.py（位于仓库 scripts/）生成七维标注快照与覆写
│  └─ screenshots/            界面截图（v1.7.2 现行实拍 + v1.7.1 / v1.7.0 / v1.6.0 及更早历史）
├─ vendor/pyinstaller/        离线 PyInstaller 依赖（构建打包用）
├─ V4_CONTRACT.md             v4 数据模型与评审口径基线契约；V2 / V3 为历史留档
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
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | 历史完整手册：七区旧规则、算法、词库、迁移、测试、构建、故障排查、HTTP API；现行入口与算法口径以 v1.7.2 / v1.7.1 / v1.7.0 报告和顶部版本说明为准 |
| [docs/LEXICON_TAXONOMY_REBUILD_REQUIREMENTS.md](docs/LEXICON_TAXONOMY_REBUILD_REQUIREMENTS.md) | v1.6.0 的七维本体、关系、交互与验收需求书（原始输入） |
| [docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md](docs/V1.7.2_SCORE_CONSISTENCY_REPORT.md) | **现行** v1.7.2：同一份报告历史卡 52 / 报告页 97 的根因、单一公开分数源、旧报告自愈、根因回归、构建与真实浏览器验证 |
| [docs/V1.7.1_SAMPLE_REWRITE_REPORT.md](docs/V1.7.1_SAMPLE_REWRITE_REPORT.md) | v1.7.1 示例《雾港来信》重写与默认目标校准、43→97 的逐项实测、测试构建与边界（示例与目标仍现行，报告分数口径以 v1.7.2 为准） |
| [docs/V1.7.0_WORKBENCH_REPORT.md](docs/V1.7.0_WORKBENCH_REPORT.md) | v1.7.0 作者工作台：为什么恢复、七维投影口径、公式、前后对比、实测验证与边界；机制仍现行，示例 43 分为当时历史快照 |
| [docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md) | v1.6.0 Taxonomy 2.0：本体、重标前后统计、回归样例、构建与测试证据、**未达到的 DoD 与后续治理项**；工作台入口决定已被 v1.7.0 取代 |
| [docs/V1.5.0_LEXICON_REPORT.md](docs/V1.5.0_LEXICON_REPORT.md) | v1.5.0 词库 4.4.0 补位：缺口筛查、候选复审、102 条分类、验证、构建与边界 |
| [docs/V1.4.0_LEXICON_REPORT.md](docs/V1.4.0_LEXICON_REPORT.md) | v1.4.0 词库 4.3.0 增补：450 条分类、未改项、十套件验证、构建与边界 |
| [docs/V1.3.0_FACETS_REPORT.md](docs/V1.3.0_FACETS_REPORT.md) | v1.3.0 旧八维标签：−2…+2 极性、语境候选、短语初筛、词库多维索引、十区报告；**已被 v1.6.0 取代，历史留档** |
| [docs/V1.2.0_LEXICON_REPORT.md](docs/V1.2.0_LEXICON_REPORT.md) | v1.2.0 词库 4.2.0 增补：筛选口径、175 条清单、迁移 / 验证 / 发布记录 |
| [docs/V1.1.0_CONTRACT_DELTA.md](docs/V1.1.0_CONTRACT_DELTA.md) | v1.1.0 增量契约：数据校验 / 自动修复、引擎 4.2.0、W3/W4 报告与 UI、旧报告提示 |
| [docs/V1.1.0_IMPLEMENTATION_REPORT.md](docs/V1.1.0_IMPLEMENTATION_REPORT.md) | v1.1.0 实施 / 验证 / 发布记录：逐项改动、实测数字、边界与残余风险 |
| [docs/V1.0.1_CONTRACT_DELTA.md](docs/V1.0.1_CONTRACT_DELTA.md) | v1.0.1 历史增量契约：Host/CORS、单实例与 revision、数据校验、引擎 4.1.0、UI-01/02 |
| [docs/V1.0.1_IMPLEMENTATION_REPORT.md](docs/V1.0.1_IMPLEMENTATION_REPORT.md) | v1.0.1 实施 / 验证报告：W1/W2 改动、实测数字与历史待办 |
| [V4_CONTRACT.md](V4_CONTRACT.md) | v4 数据模型、校验规则、报告结构、词库不变量与验收口径 |
| [V3_CONTRACT.md](V3_CONTRACT.md) / [V2_CONTRACT.md](V2_CONTRACT.md) | 历史版本契约（只读留档） |
| [docs/OPEN_SOURCE_AUDIT.md](docs/OPEN_SOURCE_AUDIT.md) | 推送 GitHub 前的密钥扫描、隐私与可移植性检查 |
| [SHA256SUMS.txt](SHA256SUMS.txt) | 发布件与随附文档的 SHA-256 清单 |

版本号含义：应用 `1.7.2`（`backend/__init__.py`、`/api/health`、`/api/bootstrap` 的 `meta.version`）；引擎 `4.5.0`（报告 `engineVersion`、`/api/bootstrap` 的 `meta.engineVersion`，v1.7.1 / v1.7.2 未改）；内置词库种子仍为 `4.4.0`（3,105 条，state 的 `lexiconSeedVersion`）；分类学本体 `2.0.0`；`facets` 层自身 schema 为 `2.0.0`；`state.json` 的 `version` 仍为 `1`。版本历史：`1.7.0` 在七维词库上恢复作者工作台；`1.7.1` 仅重写内置示例并校准示例的默认作者目标；`1.7.2` 仅修复公开分数投影与历史展示口径，不重算、不改引擎 `4.5.0` 与词库数据 `4.4.0`。v1.0.0 / v1.0.1 / v1.1.0 / v1.2.0 / v1.3.0 / v1.4.0 / v1.5.0 / v1.6.0 的历史报告与旧 `USER_GUIDE` 数字不回溯改写。

## 已知限制

- **Windows 优先**：发布包与构建脚本面向 Windows 10/11 x64；其他平台可用源码起本地服务并在浏览器使用（Edge 应用窗口在非 Windows 环境不可用）。
- **单机单用户与并发**：v1.0.1 起同一数据目录有跨进程独占锁、同一端口不可双绑；仍不支持多人协作编辑。revision 冲突时界面提示「保存冲突 · 重新载入」，不会自动合并两份稿；以服务端已确认版本为准。`v1.0.0` 旧包不具备这些保护。
- **启发式而非完整语法分析**：词库匹配、欧化 5 类、角色 / 场景归属、句式模板、句首锚点、语气推断均为规则推断，可能漏报或误报；欧化高置信度命中 1–4 处只提醒、≥5 处判未通过，`当……时` 等低置信度提示只是提示；`地地道道`、`慢慢的` 等残余误报仍存在，详见实施报告的残余风险；语境敏感词请按双例句人工复核。
- **内置词性为 7 类**：v4.1.0 清退全部场景代词后，内置库有形容词 / 动词 / 名词 / 副词 / 量词 / 介词·方位词 / 拟声词；8 类 `wordClass` 枚举仍保留给自定义词条与旧数据校验，但不再声称“内置 8 词性”。
- **七维标签是规则迁移初标，不是全量语义终审**：v1.6.0 用旧分类、`wordClass` 与显式词表把 3,137 条词迁入 175 个受控值；显式覆写 44 个旧词（其中 27 个量词性短语逐词复核为 `not_applicable`，空集不再被强填）。`annotationStatus` 现区分 `reviewed` 37、`provisional`（机器初标待审）2,549、`context_dependent` 48、`unrated` 476、`not_applicable` 27；`confidence=medium` 仍有 3,066 条，只表示可用的迁移基线，不能当作已人工复核。`mind`（2,590 条）、`emotion_logic`（1,776 条）、`body_medicine`（1,101 条）仍过大；若干受控值暂无实例（客观领域 10/19 被用、领域细分 22/40、意象功能 16/24、美学基调 26/41）；除量词复核外，生成器仍按旧分类填充部分维度，空值不能一律解释为“不适用”。这些是公开未完成项，详见 [v1.6.0 报告 §3、§6](docs/V1.6.0_TAXONOMY_REBUILD_REPORT.md#6-明确未完成项需后续批次)。受控词表已迁至 `taxonomy_registry.json`，可用治理 API／CLI 新增、停用并留审计历史，无需改源码枚举；但仍不是数据库或在线编辑后台，打包版修改后需重建。
- **AI 语境分析是本地规则候选，不是大模型**：默认关闭；仅对基础极性非中性的命中给出最多 ±1 的复核候选（反义线索词或语境例句相似度，排除否定 / 反问 / 比喻覆盖）；不调用任何外部模型、不联网，不写回旧五级极性、问题或评分。反讽、转述、假设与长距离语境仍可能误判。
- **短语结构是句级规则初筛**：主谓 / 动宾 / 偏正 / 中补 / 联合五类来自保守正则，不是 HanLP 或完整句法分析器，只出现在 `report.facets.phrases` 与报告 07 区，不参与评分、不写入词条。
- **`maxRepeat` 上限为窗口 − 1**：窗口 5 时默认上限 2；这是 v4 为避免「3 / 3 永不违规」而做的修正。
- **旧报告不回溯补数据**：v1 / v2 / v3 旧报告仍可打开，但缺少的新区块显示旧版空态；v4.0.0 / v4.1.0 旧报告保留原结果与 `engineVersion`，并显示「旧规则生成 · 评分仅供参考 · 建议重新审校」提示，不自动重算；v1.3.0 之前没有 `facets` 的旧报告，07 区只显示旧态说明，不自动补算或改分；v1.4.0 / v1.5.0 只扩词库、不改引擎，旧报告原样保留。**v1.6.0 起新报告由引擎 4.4.0 生成并写入 Taxonomy 2.0 七维 `facets`；旧报告里已保存的旧八维 `facets` 仍只读保留，不迁移、不重算。**重新审校才会按当前七维口径生成新结果。
- **性能边界**：50 万字长文可完成审校（v1.1.0 实测约 20 秒，期间界面显示「正在审校…」；检查期间并发 `/api/bootstrap`、`/api/reports` 实测最大 0.25s / 0.33s，完整大报告详情约 54.6 MB、约 1.38s；`POST /api/export` 仍持全局锁，Markdown 约 1 秒、JSON 约 3.3 秒，期间并发读会等待）；v1.3.0 新增 facet 派生、语境与短语扫描，未在大稿上重跑这套浏览器性能基准；词库页默认按组窗口化，仅当用户显式点「显示全部」时回到全量渲染，属于已知的显式慢路径。打印已减少分页与样式体积，但全部词条展开打印仍较慢。
- **v1.7.2 发布包、旧副本与分数口径**：`章法-v1.7.2-win64.zip`（GitHub Release 资产名 `zhangfa-v1.7.2-win64.zip`）与根 `SHA256SUMS.txt` 按最终交付文件重算；ZIP 只收录发布 EXE、说明文档、截图与内层校验单，不替代源码仓库。v1.7.1、v1.7.0、v1.6.0 及更早的发布 zip 保留为历史副本；v1.7.0 / v1.7.1 的历史卡可能仍显示旧顶层 52 分 / 16 项旧读数，v1.7.2 载入既有报告时只把公开字段统一投影到 `workbench`（97 / 4）并将原值留档 `legacyAudit`，不重算规则，也不把旧质量分的 52 和作者达成度的 97 混在同一个列表。若解压后仍见 1,077 字 / 43 分示例，那是旧 v1.7.0 或更早的包。v1.7.1 起默认示例含 1 条欧化句式提醒（“的”字连用，启发性规则），工作台综合达成度仍为 97；它不等于全文毫无可打磨之处。
- **数据规模**：最多 30 份历史报告；词库上限 5,000 条；导入 `.txt` ≤ 2 MB；JSON 请求体 ≤ 8 MB。
- **不替代作者**：工作台是作者自定目标、七维词库是尺子；报告衡量预期达成度，不是文学裁判，也不替作者预设作品应写成什么样；工具不会自动改正文。比例投影仍是规则推断（例如引号外句若同时命中七维动作与情态，情态优先、动作次之、其他归旁白），会显示每类命中的词与证据，可关闭规则或调整目标。

完整限制与排障表见 [docs/USER_GUIDE.md §11](docs/USER_GUIDE.md#11-已知限制与故障排查)。

## 贡献

欢迎提交 Issue、改进规则 / 词库或补充测试。开始之前：

1. 阅读 [V4_CONTRACT.md](V4_CONTRACT.md) 与 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)，保持报告字段、评分与默认值向后兼容。
2. 修改后至少运行：
   ```powershell
    python -X utf8 -m unittest backend.tests.test_engine backend.tests.test_engine_fixes backend.tests.test_engine_w3w4 backend.tests.test_server backend.tests.test_backend_fixes backend.tests.test_lexicon_v3 backend.tests.test_lexicon_v4 backend.tests.test_lexicon_v42 backend.tests.test_lexicon_v43 backend.tests.test_lexicon_v44 backend.tests.test_taxonomy_v16 backend.tests.test_taxonomy_v17 backend.tests.test_taxonomy_registry backend.tests.test_score_consistency_v172 -v
   ```
   若改动前端，请运行 `cd web; pnpm build` 确认 TypeScript 与构建通过。
3. 不要提交 `state.json`、`.env`、`exports/` 或 `release/` 等生成物；新词库 / 判定规则变更请同步更新契约与文档。
4. 提交前确认 `git status` 中没有个人路径、密钥或私人稿件。

## 开源前检查

本次公开前审计见 [docs/OPEN_SOURCE_AUDIT.md](docs/OPEN_SOURCE_AUDIT.md)：扫描仓库文本文件，**未发现硬编码 API Key、Token、密码、私钥或凭据**；对关键词命中逐条复核为良性（撤销票据、分词 token、测试夹具、design tokens 等）。作者语料与本地绝对路径已按「仅公开代码」方案处理：语料采词报告已移出仓库，词库 note 改为匿名篇号，示例、测试夹具与文档中的路径 / 角色名已替换为通用示例，详见审计报告。

## License

本项目以 [MIT License](LICENSE) 开源，版权归 qianxinuo 所有（`Copyright (c) 2026 qianxinuo`）。你可以自由使用、修改、再分发与商用；请保留版权与许可声明。第三方依赖（React、Vite、lucide-react、PyInstaller 等）遵循各自许可证。
