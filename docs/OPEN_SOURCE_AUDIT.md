# 开源前检查报告

- **项目**：章法 · 叙事要素审校台（Zhangfa）
- **检查日期**：2026-12-21
- **检查范围**：仓库 `zhangfa/` 内的自有源码、脚本、配置与文档（项目尚未初始化为 Git 仓库，因此没有可检查的 Git 历史）
- **处理选项**：方案 2 —— **隐藏作者语料与本地路径，公开代码**（已实施）
- **总体结论**：**未发现硬编码的 API Key、Token、密码、私钥、Cookie 或其他凭据。** 作者小说语料、章节名、角色名、个人绝对路径已从源码、测试、文档、发布说明与重建后的发布包中移除或匿名化；可用于全新 Git 仓库推送。

---

## 1. 结论摘要

| 检查项 | 脱敏前 | 脱敏后 |
| --- | --- | --- |
| 硬编码 API Key / Token / 密码 / 私钥 / Bearer 凭据 | 0 | **0** |
| URL 内嵌账号密码 | 0 | **0** |
| `key = "value"` / JSON 密钥字段候选 | 0 | **0** |
| `.env`、`.pem`、`.key`、`.p12` 等敏感文件 | 0 | **0** |
| 邮箱地址（排除 example / noreply） | 0 | **0** |
| 本机绝对路径（盘符路径） | 有（开发说明/契约/测试） | **0**（自动扫描） |
| 作者语料篇名 / 角色名 / 采词报告 | 有（文档、契约、词库 note、测试） | **已移除或匿名化**（见 §3） |
| 外部 AI / 云服务调用 | 无 | **无**（完全离线，无外部 API Key 配置项） |
| 名称关键词命中（`token` / `secret` / `password` 等） | 全部良性 | **全部良性**（见 §2.3） |

> 一句话：**没有需要轮换的密钥；作者的 28 篇语料、篇名与本地路径已按方案 2 脱敏，代码与功能保持不变。**

## 2. 密钥与凭据扫描

### 2.1 覆盖范围

扫描器 `scripts/secret_scan.py` 扫描仓库自有文本文件：`app.py`、`build.ps1`、`backend/**`、`web/src/**`、`packaging/**`、`docs/**`、`scripts/**`、lockfile 与根目录文档，共 **52 个文件（约 2.45 MB）**。脱敏后复扫结果见 `_qa/post_sanitize_scan.log`。

**未纳入自动扫描**（非自有代码或生成物、二进制）：`vendor/`（第三方 PyInstaller 离线依赖）、`web/node_modules/`、`build/`、`web/dist/`、`release/`、`章法-*/`（解压态发布目录）、`docs/screenshots/`（二进制截图）与 `.tmp_*`；`.exe/.zip` 等二进制也不做字符串提取。发布用 exe 已从脱敏后的源码重新构建（见 §4、§5），旧构建与旧 zip 已被新产物替换。

### 2.2 扫描规则

`scripts/secret_scan.py` 只读检查：

- 常见供应商 Key 形态：`sk-…`、`sk-ant-…`、`ghp_/gho_/ghu_/ghs_/ghr_…`、`github_pat_…`、`AKIA…`、`AIza…`、`xox…`；
- 私钥块（PEM `PRIVATE KEY` 声明）、`Bearer` 凭据、带用户名与密码的 URL；
- `api_key/token/secret/password/credential/...` 后跟引号值的 `=` / `:` 赋值，或 JSON 字段；
- 敏感文件名（`.env*`、`*.key`、`*.pem`、`*.p12`、`*.pfx` 等）、名称关键词命中、盘符绝对路径、邮箱地址。

### 2.3 高置信度命中：0

脱敏后复扫：`count: 0`、URL 内嵌凭据 `0`、赋值候选 `0`、敏感文件 `0`、邮箱 `0`、盘符绝对路径 `0`。

### 2.4 关键词命中复核（全部良性）

| 文件 | 命中内容 | 判断 |
| --- | --- | --- |
| `web/src/pages/History.tsx` | 撤销队列 ID `token: number` / `undoDeletion(token)` | 前端本地撤销票据，不是认证令牌 |
| `backend/tests/test_server.py` | 路径穿越测试夹具 `secret.txt` / `TOP-SECRET-DO-NOT-LEAK` | 合成测试数据，用于断言不会泄露文件内容 |
| `backend/engine.py` | 分词循环变量 `tokens` / `token` | 文本切分，不是鉴权 token |
| `web/pnpm-lock.yaml` | `js-tokens@4.0.0` | 第三方 package 名称 |
| `web/src/pages/Lexicon.tsx` | 搜索分词 `tokens` | 本地搜索词数组 |
| `web/src/styles/global.css`、`CONTRACT.md` | Design tokens / UI tokens | 样式变量命名 |
| `.gitignore`、`README.md`、`LICENSE`、`docs/OPEN_SOURCE_AUDIT.md`、`scripts/secret_scan.py` | 规则说明与清单中的 `token` / `secret` 字样 | 文档 / 规则文本或扫描脚本自身 |

> 复跑详细命中：`python -X utf8 scripts/secret_scan.py --verbose`。脚本本身会打印仓库根路径（运行时信息），不会写入文件。

## 3. 方案 2 脱敏清单（已实施）

脱敏前扫描确认：作者语料篇名、角色名、本地盘符路径集中在词库 note、语料采词报告、开发契约、测试夹具与使用手册中；**未发现任何密钥**。随后执行：

| 位置 | 脱敏前 | 脱敏后 |
| --- | --- | --- |
| `docs/corpus_v4_mining_report.md` | 含 28 篇语料的分篇字数、章节标题、原文摘句与采词溯源表 | **已移出仓库**（仅保留在仓库外的本地备份 `_qa/private/`，不进 Git）；README / 手册 / 源码树中的链接均已移除 |
| `backend/lexicon_seed.py` | 432 条新词 note 为「语料 NNN《篇名》等 N 篇」；注释与例句含作者角色名 | note 全部改为匿名篇号 **`语料篇 NNN` / `语料篇 NNN 等 N 篇`**（432 条）；注释改为「匿名篇号」说明；两句语境敏感例句改为通用示例「林夏 / 周予」 |
| `backend/tests/test_lexicon_v4.py` | 硬编码本地语料目录、旧篇名断言、旧哈希常量 | 改为读取 `ZHANGFA_CORPUS_DIR`；匿名 note 正则；删除篇名断言；更新脱敏后全量哈希 `b1a2c2…`；语料副本缺失或口径已变时 3 项出处复核自动 skip |
| `backend/tests/test_engine.py` | v4 句首锚点测试用作者角色名与对应角色 ID | 改为通用示例角色「阿岚 / 阿禾」与 `char_alan` / `char_ahe` |
| `backend/tests/test_server.py` | 迁移夹具含作者作品名与 4 位角色名 | 改为「示例稿」与通用角色「阿岚 / 阿禾 / 小满 / 阿青」 |
| `README.md`、`docs/USER_GUIDE.md` | 语料报告链接、作者语料路径、角色示例、盘符示例路径 | 链接与路径删除；示例改通用角色；数据目录示例改相对路径 `.\ZhangfaData`；新增 `ZHANGFA_CORPUS_DIR` 可选复核说明 |
| `V4_CONTRACT.md`、`V3_CONTRACT.md`、`V2_CONTRACT.md`、`CONTRACT.md` | 本机盘符路径、作者语料目录与角色名 / 作品名 | 改为 `ZHANGFA_CORPUS_DIR`、`_qa` 相对路径、`%LOCALAPPDATA%\Zhangfa` 等通用描述；采词明细改为「留在仓库外」 |
| `build.ps1` | 硬编码的 DSH 运行时目录与系统 `csc.exe` 的完整盘符路径 | 删除本机专用 fallback；保留 `ZHANGFA_*`、`DSH_*`、`WINDIR` 环境变量推导，构建时不再需要作者机器路径 |
| `app.py`、`backend/server.py`、`backend/tests/test_lexicon_v3.py` | 用法注释中的本机示例目录 | 改为相对示例路径 `.\zhangfa-data` / `.\data\zhangfa` / `zhangfa` |
| `release/` 两个 exe、`章法-v1.0.0-win64.zip`、发布目录 | 内嵌旧版词库 note、旧 README（含路径）与语料采词报告 | **从脱敏后源码重新构建**，发布包含新 README、手册与许可证，不再含采词语料报告；新哈希见根目录 `SHA256SUMS.txt` |

补充说明：

- 28 篇语料原文、篇名与采词报告**没有**进入 Git 仓库或发布 zip；`_qa/private/pre_anonymize/` 中的脱敏前备份仅在本机、已被 `.gitignore` 的 `_qa` 语义排除（`_qa` 位于仓库根目录之外）。
- 词库的 2,404 条、54 个 tag、五级极性、432 条新增词及其全部判定逻辑不变；仅 note 的出处由「篇名」改为「匿名篇号」。
- 匿名篇号仍可支持「按篇复核」：设置 `ZHANGFA_CORPUS_DIR` 指向与采词时一致的 28 篇副本时，相关测试会校验 note 的篇号与出现次数。

### 3.1 `.gitignore` 实测

在临时 Git 仓库中验证现有 `.gitignore`：

- **被忽略**：`.env`、`.env.local`、`.env.production`、`secrets.json`、`server.key`、`web/pnpm-install.log`、`release/章法.exe`、`build/x.bin`、`__pycache__/a.pyc`、`backend/__pycache__/x.pyc`、`.venv/`、`venv/`、`env/`、`web/node_modules/`、`web/dist/`、`章法-v1.0.0-win64/`、`章法-v1.0.0-win64.zip`、`.tmp_*`、`state.json`、`ZhangfaData/`、`exports/`、`web/*.tsbuildinfo`。
- **保留跟踪**：`README.md`、`LICENSE`、`.gitignore`、`backend/engine.py`、`docs/screenshots/*.png`、`docs/OPEN_SOURCE_AUDIT.md`、`scripts/secret_scan.py`、`vendor/pyinstaller/…`、`web/package.json`、`web/pnpm-lock.yaml`。

## 4. 重建与验证

脱敏只改了词库 note、测试夹具、文档与构建脚本路径；引擎判定与前端代码未改。为避免旧二进制 / 旧发布包保留作者语料，已从脱敏后源码重建并复验：

| 项目 | 结果 |
| --- | --- |
| 全量单测（`test_engine` + `test_server` + `test_lexicon_v3` + `test_lexicon_v4`） | `Ran 214 tests ... OK (skipped=3)`（约 21.5s）；未设置 `ZHANGFA_CORPUS_DIR` 时 3 项可选语料复核 skip；当前本地语料已被编辑、口径不一致，带 env 运行同样 skip 3 项 |
| 构建（`build.ps1 -SkipFrontend -SkipInstall -SmokeTest`） | exit 0；新 exe 独立启动后的功能复验：**整包 E2E 93/93**、**旧数据迁移 UI 21/21**、工作台 / 报告 / 词库 / 历史回归均通过，全程 0 console / page error |
| 冒烟（真实 `release\章法.exe --no-window`） | health / bootstrap（2,404 词）/ 静态首页 / 真实引擎审校（14 题：6 必须处理 + 8 建议打磨）/ 导出 / 端口释放全部通过；报告 `rep_20261221_185320_79ddeb` |
| 新 `release\章法.exe` | 9,815,552 字节；SHA-256 `02054002E3154F5489675E2CF79476AE3219041C72D0BD1602C74FCF8D26FE65`；payload `1.0.0-860e2a69` |
| 新 `release\章法-pyinstaller.exe` | 9,902,801 字节；SHA-256 `E43FE49CF0CC7CD9AA386A13CF5A292E3AE63D5D8FED2CEECF1756AEE5036059` |
| 发布包 | 由脱敏后的 README、手册、截图、许可证与上述 exe 重新打包；SHA 见根目录 `SHA256SUMS.txt`；旧含采词报告的 zip 已被替换 |

> 脱敏前的同一功能版已通过：214 项单测、整包 E2E 93/93、旧数据迁移 UI 21/21、工作台 76/76、报告 248/248、历史 177/177 等。脱敏后重新构建的新 exe 又完整复跑了整包 E2E 93/93 与迁移 UI 21/21，并通过 214 项单测（3 项可选语料复核 skip）与构建冒烟；详见 `docs/USER_GUIDE.md` §9–§10 与 `_qa/*_after_sanitize.out`。

## 5. 文档与仓库整理

| 文件 | 内容 |
| --- | --- |
| `.gitignore` | Python 虚拟环境 / 缓存、`.env` 与私钥、Node 前端、PyInstaller / 构建 / 发布产物、运行时数据与日志、IDE / OS 文件 |
| `LICENSE` | MIT License（`Copyright (c) 2026 Zhangfa Contributors`；可在推送前替换为你的署名） |
| `README.md` | GitHub 项目入口：项目简介、功能亮点、截图、技术栈、安装方式、API 配置说明、使用流程、项目结构、隐私、文档、贡献、License |
| `docs/USER_GUIDE.md` | 原完整使用手册（原 README）移至 docs/，图片 / 相对链接与自引用已修正，并同步脱敏说明与重建记录 |
| `docs/OPEN_SOURCE_AUDIT.md` | 本报告 |
| `scripts/secret_scan.py` | 可重复运行的只读扫描脚本（在仓库根目录运行） |
| `SHA256SUMS.txt` | 已按脱敏后产物重算并刷新 |

## 6. 推送前清单

- [ ] 用 `git init` 初始化仓库，`git add -A` 后检查 `git status --short`：确认没有 `state.json`、`exports/`、`.env`、`release/`、`build/`、`web/dist/`、`.tmp_*`、`_qa/`、旧 zip 等。
- [ ] 运行 `python -X utf8 scripts/secret_scan.py --verbose`，确认高置信度命中为 0、盘符绝对路径为 0。
- [ ] 把 `LICENSE` 的版权署名改成你希望公开的名字（目前为 `Zhangfa Contributors`），并确认第三方依赖许可（尤其 `vendor/pyinstaller` 再分发条款）。
- [ ] 将**重建后的** `章法-v1.0.0-win64.zip` 上传到 GitHub Releases；不要再使用脱敏前生成的旧包；Git 仓库本身不提交 exe / zip（`.gitignore` 已排除）。
- [ ] 不要把本地语料目录、`_qa/private/` 或其中的采词报告加入仓库；需要复核语料时在本机设置 `ZHANGFA_CORPUS_DIR` 即可。
- [ ] 推送后运行一次 GitHub Secret Scanning / `gitleaks detect`（若可用）；全新仓库没有历史提交，若从旧仓库迁移则旧历史必须另行清理。
- [ ] 如创建了 `.env` 用于本地扩展开发，请确认它没有出现在 `git ls-files`。

## 7. 如何复跑扫描

在仓库根目录：

```powershell
python -X utf8 scripts/secret_scan.py
python -X utf8 scripts/secret_scan.py --verbose   # 查看逐条关键词命中
```

脚本只读取文件并打印结果，不联网、不修改文件、无第三方依赖。

## 8. 边界声明

- 自动扫描仅覆盖常见密钥形态与自有文本文件；**不保证**发现所有可能的敏感信息（例如自定义秘密格式、二进制内嵌字符串、URL query 中的特殊 token）。
- 扫描时仓库不是 Git 仓库，未检查历史提交；若使用全新仓库，历史泄露风险为零；若沿用旧历史，请另行运行 `gitleaks` / `trufflehog`。
- 第三方目录（`vendor/`、`node_modules/`）与二进制构建产物未做深度字符串扫描；新版 exe 由脱敏后的源码在本地重新构建。
- 本报告不是法律意见；作者语料的版权与隐私由作者自行最终确认。
