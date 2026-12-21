# 章法 v4 合同 —— 逐角色倾向 / 开头锚定句式多样性 / 语料扩词

本文件是 v4 的唯一新增合同，和 `V3_CONTRACT.md` 中未被本文修改的部分共同生效；冲突时以本文为准。
基础版本：v3（1972 词、7 库、5 级极性、角色/场景倾向、句式多样性、历史批量删除）已验证并已打包，勿破坏旧功能。
**v3 打包产物不是本次交付，v4 必须重新构建、重测、重新打包、更新 README。**

## 0. 本轮必须解决的三个用户问题

1. **角色倾向逐角色判定**：现在 `polarityRequirement.character.targets` 是组级、所有角色共用同一目标；用户要求“主要对话人物有几个，就有几个角色倾向判定”。每个角色要有自己的启用开关与正/中/负三桶目标，分别判达标；关闭的角色只展示统计与倾向、不判定、不拖累整体。
2. **句式多样性误报/漏报**：
   - 用户实际配置 `windowSize=3, maxRepeat=3`，旧规则允许 `maxRepeat == windowSize` → 任何窗口都不可能超限，永远 pass。必须令 `maxRepeat ≤ windowSize - 1`（旧值自动夹紧，UI 同步）。
   - 用户 8 句样例全是 `[角色名]+[动作/神态]+[，声音/语气/神情+形容词]+[：“对白”]`，旧引擎只按 `before|AJ|` 分组，用户希望这类“固定模板”必须被识别为重复；同时 **“每行/每段都以人物名或人称代词开头”** 也要被作为重复锚点检出。新增 **句首锚点** 检查，并在原文标注/4.2 中展示。
3. **用语料扩充词库并逐条标注**：从环境变量 `ZHANGFA_CORPUS_DIR` 指向的 28 篇 `.md` 原创语料（约 84,106 个汉字）中采收词语，追加进内置词库（7 库、8 词性、5 级极性、语境敏感、复合动作、言语行为要标全），不得改动旧 1972 条。

## 1. 数据模型（lead 已改 `web/src/lib/types.ts`、`constants.ts`，其他 agent 只读）

### 1.1 角色逐项倾向
```ts
interface Character {
  id: string; name: string;
  polarityEnabled?: boolean;          // v4；缺省/旧项目按 true 处理
  polarityTargets?: PolarityTargets;  // v4；缺省沿用 polarityRequirement.character.targets
}
```
- `polarityRequirement.character.targets` 仍保留，作为“新角色默认目标”（默认 35/20/45）。
- `polarityRequirement.character.enabled` 仍保留为组级总闸（兼容），但 UI 不再显示组级开关。
  **角色有效启用 = `polarityRequirement.character.enabled && (character.polarityEnabled ?? true)`**。
  工作台每次修改逐角色开关/目标时，若存在任一启用角色则把组级 `character.enabled` 保持/置为 `true`。
- 每个角色分别用 `character.polarityTargets` 判三桶；`PolarityProfile.target/rows/status` 用各自目标，`profile.key` 可用 `character:<id>` 或现有键（保持与旧报告兼容即可）。
- `characters` 列表始终返回全部角色（含关闭者）；关闭者 `enabled:false`，**仍要计算 counts/buckets/actual/tendency/topWords/detail 统计与倾向**，只是不参与达标（不产生 fail/warn）。
- `PolarityCheckResult.characterEnabled = 至少一个角色有效启用`；`sceneEnabled` 同旧。
- 整体 `status` 只看：所有启用角色 profile + 启用时的场景 profiles（旧逻辑）；全关时 pass。
- `detail` 要体现逐角色结果，如：`角色 4 位（启用 3：通过 1 / 提醒 1 / 未通过 1；未启用 1）；场景片段 N 个：…`。
- 场景仍用组级 `scene.enabled/targets`（本轮不做逐场景目标）。

### 1.2 句首锚点 / 句式多样性
`OpeningAnchor = 'character' | 'pronoun' | 'quoted' | 'other'`；`constants.ts` 已加 `OPENING_ANCHORS` / `OPENING_ANCHOR_MAP`。

**判定（引擎，后端 stdlib）**：
- 对所有**非空段落**（`report.paragraphs`，去掉首尾空白后）取句首锚点：
  1. 以任一 `project.characters[].name`（trim 后，最长名优先）开头 → `character`，`openingWord`=该名；
  2. 否则以人称代词开头（`我/你/您/他/她/它/咱/这/那/自己` 及复数 `我们/你们/他们/她们/它们/咱们`，正则最长优先）→ `pronoun`；
  3. 否则以引号 `“”"「」『』‘’` 开头 → `quoted`；
  4. 否则 `other`，`openingWord`=首字（1 个汉字或首字符）。
- 每个 `dialogueLines[i]`、`DiversityLineInfo` 也带 `openingAnchor/openingLabel/openingWord`（取所属段落开头）；每个 `AnnotatedParagraph` 也加这 3 个可选字段。
- 标签固定：`character=人物名开头`、`pronoun=人称代词开头`、`quoted=引号开头`、`other=其他开头`。
- **opening 违规**：把非空段落按原文顺序滑动窗口（windowSize）。窗口内 `character + pronoun` 合计视为 `person`（“人物/代词开头”），若数量 `> maxRepeat` → 生成 `kind:'opening'` 的 violation；`quoted/other` 不触发 opening 违规。
   - 窗口规则与 pattern 相同：`N < window` 时按 `[0, N-1]` 一个窗口（仅当 N≥2）；每窗口一条（按 person 汇总，不按单个名字拆开）；窗口内所有非空段参与。
   - violation 字段：`kind:'opening'`, `anchor:'person'`, `anchorLabel:'人物/代词开头'`, `patternKey:'opening|person'`, `patternLabel:'人物/代词开头式'`, `startIndex/endIndex`=opening 序列里的窗口起止（0-based），`windowSize`, `count`, `limit`, `lineIndexes`=该窗口内所有段落的 `report.paragraphs` 索引，`paragraphIndexes`=同 `lineIndexes`，`detail` 如“第 a–b 段（w 段窗口）中人物名/人称代词开头出现 c 次，超过上限 L 次。”。
- **pattern 违规**：保持旧 `before|AJ|` 逻辑与生成格式，但必须 `kind:'pattern'`；且 `maxRepeat` 被 `windowSize-1` 限制后重新计算。用户 8 句例子在 window=5, limit=2 下必须同 pattern 并产生违规；其开头锚点均为 `character`，opening 也违规。
- 滑窗前的归一：`maxRepeat = min(maxRepeat, windowSize - 1)`（两端至少 1；windowSize 3–20）。`_normalize_sentence_diversity` 与 storage 都执行。
- `sentenceDiversity` 新结果字段（类型见 types.ts）：
  - `violations` = 先所有 pattern 违规，再所有 opening 违规；
  - `patternViolations`（pattern 子集）、`openingViolations`（opening 子集）；
  - `openingStats`: 四个锚点计数（固定顺序 character/pronoun/quoted/other），每项 `{key,label,count,paragraphIndexes}`；
  - `totalParagraphs`、`personOpeningCount`；
  - `detail` 要同时说明 pattern 与 opening 的违规数量（无对白/未启用等分支保持合理）；`methodNote` 写清“同段落开头人物名或代词同属人物锚点；窗口/上限；旧值夹紧”；
  - `status`: 启用且 pattern 或 opening 违规 → `fail`；否则 pass；未启用 → pass。`enabled:false` 仍可给统计数据。
- `languageChecks` 的 `sentenceDiversity` 仍 1 项；detail/status 与上面的合并判定一致。issues 中的 `sentence_diversity` 问题至少覆盖 pattern 与 opening 两类（可一条 issue 合述，也可多条；若多条控制 `DIVERSITY_ISSUE_LIMIT`，报告至少有 opening 的说明/建议）；opening 问题要给出“打破人物/代词开头、以环境/动作/引语起句”等可执行建议。
- `build_markdown`、`build_ai_prompt`、`stats` 同步（stats 无需加新桶，但句子统计变化自然反映）。

## 2. 后端分工与验收

### 2.1 engine-v4（仅 `backend/engine.py`, `backend/samples.py`, `backend/tests/test_engine.py`）
- 实现 §1.1 逐角色倾向（`_normalize_project` 补 `characters[].polarityEnabled/polarityTargets`；有效启用；各自目标；disabled 仍统计；聚合/ detail；兼容旧报告数据；`build_demo_project` 给 SAMPLE_CHARACTERS 加 v4 字段：两人默认启用、目标 35/20/45）。
- 实现 §1.2 锚点 + 多样性 + issue/markdown/aiPrompt。注意 `_build_sentence_diversity` 现在需要 paragraph 文本与角色名（可改签名，仅内部调用）。
- `normalize_project` 对 `sentenceDiversity` 做 `maxRepeat = min(maxRepeat, windowSize-1)`；对角色目标归一（同组目标算法）。
- 更新/新增测试：用户 8 句样例（window5/2 必 fail 且同 pattern；~5/2 opening 也违规）、人物/代词开头窗口、quoted/other 不触发 opening、window3/max3 归一为 3/2 后旧用户稿必 fail、逐角色不同目标各自判、关闭角色仍统计但不拖累、全关 pass、旧报告/旧项目缺 v4 字段兼容、Markdown/AI prompt 含开头锚点与逐角色目标。测试数 ≥55（原 46 项基线）。
- 注意：lexicon-v4 并行扩充 seed（1972→更多，可能影响样例的命中/词性/分数）。实现时不要改 `lexicon_seed.py`；最终以新 seed 跑通测试；demo 分数/命中数可能变化，测试勿把旧分数写死（或最后按新值更新）。完成后立即汇报：测试数、用户 8 句样例结果、demo 关键统计、问题/待协调。

### 2.2 storage-v4（仅 `backend/storage.py`, `backend/server.py` 如必要, `backend/tests/test_server.py`）
- `DEFAULT_LEXICON_VERSION` 升 `"4.0.0"`（与 lexicon seed 一致；可 import 尽量单一来源）。
- v3→v4 状态迁移（读旧 state 时）：
  - **项目**：若 `characters` 中任一角色缺 `polarityEnabled` 或 `polarityTargets` → 视为 v3 及更早项目：为每个角色写入 `polarityEnabled=true`、`polarityTargets=旧 polarityRequirement.character.targets`（规范化 100），并把组级 `polarityRequirement.character.enabled=true`（旧组总闸是弃用语义；这样用户已有项目升级后每个角色立即参与判定）。`sentenceDiversity` 若 `maxRepeat>=windowSize` → 夹为 `windowSize-1`。迁移后落盘/幂等（下次加载不再重复）。旧报告纪录**不修改**。
  - **词库**：沿用现有 `lexiconSeedVersion` 机制，3.0.0→4.0.0 时合并新 seed（保留自拟词/自定义修改/所有旧词，补齐新词）。
- `normalize_project` / validate：
  - `characters[]`：`polarityEnabled` 必须 bool（旧 payload 缺省补 true）；`polarityTargets` 缺省用组 targets；给定则整数 0–100、三项，全部 0 → 平均 34/33/33，否则最大余数归一到 100；非法 422。
  - `sentenceDiversity`：windowSize 3–20 整数、maxRepeat 1–10 整数；`maxRepeat = min(maxRepeat, windowSize-1)`（接受并归一，不因相等报 422）；其余非法 422。
  - 旧 v3 payload 缺新字段必须 200 并读回补默认；旧报告 list/export 不破坏；`/api/check` 返回新字段。
- 测试：v3 用户式 project（4 chars、group 40/35/25、group.enabled=false、diversity 3/3）→ 加载后 chars 全启用且 targets=40/35/25、group.enabled=true、diversity 3/2；逐角色 targets 归一/非法 422；旧 payload 缺省；lexicon 3.0→4.0 合并保留自拟/幂等/reset；批量删除与既有测试继续过。总数 ≥110（原 93）。
- `lexicon_seed.py`/`engine.py`/前端全部由别人并行改：不要改，也不要被暂时失败卡住。

### 2.3 lexicon-v4（仅 `backend/lexicon_seed.py`, `backend/tests/test_lexicon_v3.py`, 新建 `backend/tests/test_lexicon_v4.py`；采词脚本与统计留在仓库外，不随仓库公开）
- 语料目录由环境变量 `ZHANGFA_CORPUS_DIR` 指定（28 个 .md 原创语料；该目录不随仓库公开；文本含角色名与专名，采集时不得把专名当词条）。
- 目标：**新增 320–450 条**高质量、可复用词条（目标 ≥350），**全部新词必须至少在语料中出现过**；**≥70% 为两个字**，另收 3 字/4 字少量（1 字非必要，若收只限语气/拟声且中性）；**7 个库**都要新增（emotion/action/expression/psyche/appearance/scene/imagery），8 个词性都要有新增；原有 25 情感标签/各部位/各区域/各维度/各外貌类/场景 6 类/意象 3 类都要有补充（尤其 悲伤/愤怒/委屈 等情感、动作部位、神态表情、心理、外貌、场景、意象）。
- 标注完整：`id` 前缀按现有规则（新 ID 唯一、顺序确定）；`word/category/wordClass/polarity`（只有 action/expression/appearance/scene 可非 null，其余 null）；对应 tag 字段（emotionTag/bodyPart/compositeAction/expressionRegion/psycheDimension/appearanceKind/sceneKind/imageryKind）；`speechAct` 至少新增多枚；`contextSensitive`（带 `contextPositive/contextNegative` 双例句，至少新增 8–15 条，例句尽量化用语料语境）；`compositeAction` 动作新增覆盖；`note` 写简短释义或出处（如“语料篇 028”）；**不要收录角色名/专名/功能词/成语堆砌/无法泛用的同人专名**（角色名 / 专名 / 功能词 / 无法泛用的同人专名不要当词条；通用意象可用）。
- 现有 1972 条**一条不改、顺序不变**，新词只追加；`DEFAULT_LEXICON_VERSION="4.0.0"`；`build_lexicon()`、`CATEGORY_LABELS` 兼容。检查 5000 上限。保持确定性、无重复 `(category, word)`。
- 修改 `test_lexicon_v3.py` 使其适配 v4 总数（或改为基线断言）；新建 `test_lexicon_v4.py`：版本/旧词保留/总数/新增词全部在语料中/7 库/8 词性/标签覆盖/2 字比例≥70%/极性规则/语境敏感双例句/新增 speechAct、composite/无重复/顺序确定性；并在仓库外生成采词统计（新词数、各库/长度分布、语料覆盖率、代表性新词 30 个、旧 1972 覆盖）。
- 并行：engine-v4/storage-v4 在读 seed；早提交可跑的 seed 版本（先保证 1972 旧词完整与结构合法），最后一次性回报最终数、SHA/大小、测试数、语料覆盖率、报告路径。

### 2.4 workbench-v4（仅 `web/src/pages/Workbench.tsx`, `workbench.css`）
- **03 角色与场景倾向**：
  - 移除组级“角色倾向目标开关”单卡，改为逐角色配置列表（每个 `project.characters` 一项）：显示角色名、独立 Switch（`aria-label` 精确为 `角色倾向开关：<name>`）、三条 Range（`aria-label` 精确为 `角色正面目标：<name>` / `角色中性目标：<name>` / `角色负面目标：<name>`；0–100 step1）、该角色三色条与“合计 100%”。改一项其他两项按现有 v3 页面逻辑配平（比例保持、余项和 0 时平均、整数）；关闭=卡片显示“未启用（仅统计，不判定）”、隐藏/禁用该角色滑条并保留值；开启恢复并归一。
  - 新角色（在 01 添加）自动获得 `polarityEnabled:true`、`polarityTargets:{...project.polarityRequirement.character.targets}`；移除角色即移除其配置；纯对话等既有交互不丢新字段。
  - 页面只显示逐角色开关（无组总开关）；切换任一角色开启时确保 `polarityRequirement.character.enabled=true`（若全部关闭可设 false 或保持 true；引擎按逐角色有效开关，不影响）。保留场景倾向组卡（原组级开关/滑条/文案）。
  - **01 主要对话人物 chip 右键菜单**：阻止默认菜单，弹出 ContextMenu，含可切换项 `倾向判定：<name>`（checked=已启用，hint 可写“开启/关闭此角色的倾向判定”），点击即切换该角色 `polarityEnabled` 并与 03 卡片同步；建议在人物标题/提示处写“右键角色可开关倾向判定”。角色仍保留 × 删除与点击其它功能；不破坏添加输入。
  - 如果 03 角色列表很长，保持右栏可滚动/紧凑卡片；1440 与 1280 无横溢，390 单列。
- **07 句式多样性**：
  - 窗口滑杆 3–20、上限滑杆 `maxRepeat` 1–**min(10, windowSize−1)**；默认 5/2；调小窗口时上限自动夹到 window−1（例如窗口 10→3 时上限 2→2；窗口 10 上限 5 → 窗口 4 时夹到 3）；旧状态若 3/3 挂载归一为 3/2。
  - aria 保持 `句式多样性开关`、`句式多样性窗口滑杆`、`句式多样性上限滑杆`；说明文案写明“另检查每段句首：人物名/人称代词开头在同一窗口内超过上限也提示”，并保留 nameTag 示例。
  - E2E/自测：逐角色开关/配平/相加100/关闭保留/刷新持久化、添加新角色默认目标、右键切换与03一致、旧 v3 project(3/3)挂载夹2、窗口缩小时夹上限、既有纯对话/角色/载入示例/提交审校回归；tsc 只盯自己文件。真实后端可用隔离端口 8805+（storage-v4 完成前若 422 先自测 mock，稍后重跑）。回报测试数字/截图/未决。

### 2.5 report-v4（仅 `web/src/pages/Report.tsx`, `report.css`）
- **04 角色与场景倾向**：
  - 用每个 `PolarityProfile.target/rows/status/enabled` 展示各自目标；角色卡显示“目标 正/中/负 = a/b/c”“判定：通过/提醒/未通过”，**disabled 角色显示“未启用 · 仅统计”**（不用 pass 绿色），仍展示 counts/actual/tendency/topWords/excerpt/detail。
  - 总览 metrics 要反映逐角色：例如“角色：启用 x / y 位；场景：…；已启用总项”；`已启用` 计数/状态只用启用项；全关时显示“未启用，仍保留统计”。不得再用单一 character 组目标概括所有角色。
  - 顶部语言校验 `languageChecks` 的 polarity 条与 `PolarityCheck.status` 同步；旧报告（只有组级 target、profile 无新字段）必须正常显示（旧 characterEnabled=false 等行为按旧报告 stored target；不崩）。
- **句式多样性 4.2**：
  - 适配新结果：保留现有统计/句式分布/逐句列表/违规窗口（pattern）；新增 **句首锚点** 区：四个锚点计数（人物名/代词/引号/其他）与人物+代词合计；opening 违规窗口列表（`kind:'opening'`）显示“第 a–b 段”、命中段落摘录（按 report.paragraphs 索引）、count>limit；pattern 违规继续按对话行显示；`violations` 合并时按 kind 分流，不要拿 opening 的 lineIndexes 去索引 dialogueLines（用 paragraphIndexes 取段落）。
  - 逐对白行显示 opening 锚点 badge（`人物名开头/人称代词开头/引号开头/其他开头`）；`opening` not duplicated。
  - **标注正文**：若 `report.paragraphs[i].openingAnchor/openingLabel/openingWord` 存在，在段落起始显示小 badge（如“人物名开头：林夏”/“代词开头”），旧报告缺字段不显示、不报错。避免遮挡文字或破坏 spans 高亮。
  - 旧 v3 报告缺 `openingStats/openingViolations/...`、violation 缺 `kind`：normalizeReport 补默认；旧报告仍按旧 violations 当 pattern 展示；不伪造锚点。`normalizeReport` 也兼容 v3 逐角色缺失（用已有 profile.target）。新报告复制 AI 提示词/Markdown/打印正常。
  - 1440/1280/390 无横溢；自测可用 engine-v4 产出的新报告、用户式 3/2 报告（带 opening）、旧 v3 报告；tsc 只盯自己文件。

## 3. 边界与协作
- 只改自己列出的文件；`types.ts`/`constants.ts`/`app-context.tsx`/`V4_CONTRACT.md` 由 lead 管，需新增共享字段先消息 lead，不要自己改。
- 不要动已有用户数据 `%LOCALAPPDATA%\Zhangfa`。测试用 `_qa\v4_*` 隔离数据目录、端口 8805+；不占 8788/8790-8792 等。
- `build.ps1`、`app.py`、历史页、词库页本轮不动（除非缺陷）；构建/README/打包/最终 QA 由 lead 负责。
- 完成后标对应 task completed，汇报：改动文件、测试命令与数字、关键样例（用户 8 句）、未决/风险。
- 行文用中文；不要回滚别人改动；报错先读最新文件再改。
