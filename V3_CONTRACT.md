# 章法 v3 契约（本轮唯一权威规格）

> 基线：v2 已交付（82 tests、105 UI 断言、词库 969、旧 v2 数据迁移）。本轮在不破坏 v2 功能的前提下完成下面的 v3 需求。
> 任何与旧文档/旧代码冲突处，以本文件 + `web/src/lib/types.ts` 为准。**先读本文件再改代码。**

## 1. 用户本轮需求（m02835 + m02921）

1. **逐词极性 5 级**：`强正 / 弱正 / 中性 / 弱负 / 强负`。极性只在需要的词库使用：
   - 带极性：动作 `action`、神态表情 `expression`、外貌 `appearance`、场景 `scene`
   - **不标极性**（极性为 `null`，靠类目区分）：情感 `emotion`、心理状态 `psyche`、比喻/意象 `imagery`
   - 语境敏感词加 `contextSensitive=true`，并填 `contextPositive`（偏正例句）与 `contextNegative`（偏负例句）。
   - 对话/动词可带言语行为 `speechAct: 疑问|肯定|否定|感叹`（不是独立词库，不设“语气”类目）。
2. **7 大词库重组**（替换旧 `modality`）：
   - `emotion` 情感（25 类）：喜悦、爱意、期待、平静、愤怒、悲伤、恐惧、厌恶、愧疚、焦虑、惊讶、怅然、羞耻/尴尬、轻蔑/鄙视、感动/感激、孤独/疏离、希望/憧憬、自豪/骄傲、嫉妒/羡慕、同情/怜悯、敬畏/震撼、好奇/兴趣、委屈、矛盾/纠结、麻木/空洞（旧“复杂”拆为最后两类）
   - `action` 动作（7 部位）：头部、面部、眼神、颈肩、手臂手部、躯干、下肢；`compositeAction=true` 的条目打“复合动作”标签（不设“全身”类目）
   - `expression` 神态表情（4 区域）：眉部、眼部、口唇、面部整体
   - `psyche` 心理状态（4 维度）：认知、意志、动机、感知
   - `appearance` 外貌描写（5 类）：容貌、体型、服饰、气质、伤残/特征
   - `scene` 场景（6 类）：天象气候、时间节律、地理空间、光线色彩、声响环境、氛围基调
   - `imagery` 比喻/意象（3 类）：暗黑意象、哥特意象、宗教意象
3. **词性 8 类**：动词、形容词、副词、名词、量词、代词、介词/方位词、拟声词。
4. **大幅扩充词库**：新增词优先 2 字，其次 1 字、3 字、4 字；旧 969 条一个不丢；新词条必须带完整新字段；新词性要真实覆盖（量词、拟声词、方位/介词、代词）；至少 15 条 `contextSensitive`、至少 12 条 `speechAct`；至少 15 条 `compositeAction`。目标总量 **≥1600**（旧 969 + 新 ≥630；多多益善，保证质量）。每个新类目/部位/区域/维度/词性都有足够词条。
5. **角色与场景倾向（逐词 → 自动汇总 → 百分比设置）**：
   - 报告对**每个角色**、**每个场景片段**分别统计 5 级极性计数和正/中/负三桶占比（正=强正+弱正，负=弱负+强负），并自动判定：角色 `偏正面角色 / 偏负面角色 / 中性角色 / 暂无倾向`；场景 `明亮场景 / 压抑场景 / 中性场景 / 未着色场景`。逐词标注是核心，整体占比是辅助。
   - Workbench 新增“角色与场景倾向”设置：`character` 与 `scene` 两组，各自开关；每组 3 个滑条（正面/中性/负面），合计 100%，可自动配平。默认：角色 `正35/中20/负45`，场景 `正20/中20/负60`。角色组默认开、场景组默认开。判定阈值：`正-负 ≥ +10` → 偏正/明亮；`≤ -10` → 偏负/压抑；其余 → 中性；无命中 → 暂无倾向/未着色。每桶与目标的容差：目标>0 且实际=0 → fail；|差|≤5 pass；≤12 warn；>12 fail。组关闭时不做达标判定，但仍展示统计与倾向。
   - 报告新增独立分区“角色与场景倾向”。
6. **句式多样性**：连续对话中同一种句式结构不得超过设定次数。Workbench 新增“句式多样性”设置：开关、窗口大小（连续对话句数，3–20，默认 5）、同句式上限（1–10，默认 2，且 ≤ 窗口）。默认开启。报告新增分区（或并入语言校验）展示每句 pattern、违规窗口、建议。
7. **历史记录批量删除 + 可撤回**：列表卡片可选（复选框/全选）；支持批量删除；单个删除与批量删除都必须**先临时清除（UI 立即消失），8 秒内可点“撤销”恢复；8 秒后才真正提交后端彻底删除**；若期间提交失败必须恢复并报错。切换页面/卸载时未到期的临时删除应立即提交（不留假删除）。
8. **词库与标签页面**全面适配 7 库、5 级极性、新词性、新类目、语境敏感例句、复合动作、言语行为；可增删改查、分组、排序、搜索、恢复内置词库；旧 v2 状态加载自动迁移。

## 2. 数据模型（`web/src/lib/types.ts` 为准）

### 2.1 Lexicon

```ts
type EntryCategory = 'emotion'|'action'|'expression'|'psyche'|'appearance'|'scene'|'imagery';
type WordClass = '动词'|'形容词'|'副词'|'名词'|'量词'|'代词'|'介词/方位词'|'拟声词';
type Polarity = 'strong_positive'|'weak_positive'|'neutral'|'weak_negative'|'strong_negative';
type SpeechAct = '疑问'|'肯定'|'否定'|'感叹';
type BodyPart = '头部'|'面部'|'眼神'|'颈肩'|'手臂手部'|'躯干'|'下肢';
type ExpressionRegion = '眉部'|'眼部'|'口唇'|'面部整体';
type PsycheDimension = '认知'|'意志'|'动机'|'感知';
type AppearanceKind = '容貌'|'体型'|'服饰'|'气质'|'伤残/特征';
type SceneKind = '天象气候'|'时间节律'|'地理空间'|'光线色彩'|'声响环境'|'氛围基调';
type ImageryKind = '暗黑意象'|'哥特意象'|'宗教意象';
```

`LexiconEntry`：`id, word, category, wordClass, polarity: Polarity|null, emotionTag?, bodyPart?, compositeAction?, expressionRegion?, psycheDimension?, appearanceKind?, sceneKind?, imageryKind?, contextSensitive?, contextPositive?, contextNegative?, speechAct?, builtin, note?`。
- 每个 category 必须有且只有对应的 tag 字段：emotion→emotionTag；action→bodyPart（复合动作另可有 `compositeAction:true`）；expression→expressionRegion；psyche→psycheDimension；appearance→appearanceKind；scene→sceneKind；imagery→imageryKind。
- 新 schema 中 `sentiment` 不再存在。带极性类目必须有 5 级 `polarity`；不标极性类目必须 `polarity:null`（且 `contextSensitive` 不得为 true）。
- `speechAct` 仅允许出现在 `action` / `expression`（也可出现在其他？——统一允许出现在任意 entry 但 UI 只在 action/expression 展示；校验只查枚举）。
- `contextSensitive=true` 时 `contextPositive`、`contextNegative` 必填非空（≤160 字）；不敏感时可省略或不填。
- `compositeAction` 仅 action 有意义；其他类目可省略。

### 2.2 Project 新字段与默认值

```ts
interface PolarityTargets { positive: number; neutral: number; negative: number; }
interface PolarityGroupRequirement { enabled: boolean; targets: PolarityTargets; }
interface PolarityRequirement { character: PolarityGroupRequirement; scene: PolarityGroupRequirement; }
interface SentenceDiversityRequirement { enabled: boolean; windowSize: number; maxRepeat: number; }
```

默认（`EMPTY_PROJECT` / `DEFAULT_*` / `normalize_project` / `validate_project` / `build_demo_project` 全部一致，除示例可自定但建议一致）：
- `polarityRequirement.character = { enabled:true, targets:{positive:35, neutral:20, negative:45} }`
- `polarityRequirement.scene = { enabled:true, targets:{positive:20, neutral:20, negative:60} }`
- `sentenceDiversity = { enabled:true, windowSize:5, maxRepeat:2 }`

校验/归一：
- targets 每项整数 0–100；合计>0 时按最大余数法归一为 100（合计=0 时平均 34/33/33）；非法类型/范围 PUT 返回 422，不静默夹紧。
- `sentenceDiversity`: enabled bool；windowSize 整数 3–20；maxRepeat 整数 1–10 且 ≤ windowSize；缺失整段补默认；越界/类型错 422。
- 旧 v2 项目缺这两个字段时自动补默认；其余 v2 字段保留。

### 2.3 Report 新建（engine 产出，Report.tsx 消费）

在保留 v2 全部字段的前提下，替换/新增：

- `CATEGORY_KEYS = ('emotion','action','expression','psyche','appearance','scene','imagery')`；`CATEGORY_LABELS = {'emotion':'情感','action':'动作','expression':'神态表情','psyche':'心理状态','appearance':'外貌描写','scene':'场景','imagery':'比喻/意象'}`；`CATEGORY_FIELD` 映射 tag 字段。
- `POLARITY_LABELS`: strong_positive 强正面 / weak_positive 弱正面 / neutral 中性 / weak_negative 弱负面 / strong_negative 强负面。
- `AnnotationMark`: `polarity: Polarity|null`、`polarityLabel: string`（非极性类目用 “不标极性” 或空字符串）、`contextSensitive?: boolean`、`speechAct?: SpeechAct`；旧 `sentiment` 不再用于新报告，可留可选 `sentiment?` 仅兼容旧报告 normalizer。
- `DialogueLine` 增 `speechAct: SpeechAct`、`speechActSource: 'verb'|'punctuation'|'default'`、`patternKey: string`、`patternLabel: string`。旧报告字段可缺，Report 页需容错。
- `TagWordStat` 增 `polarity: Polarity|null`、`polarityLabel: string`、`contextSensitive: boolean`；`TagCategoryStat` 仍按 7 类各一项。
- `ReportStats`：保留 `sentiment:{positive,neutral,negative}`（= 三桶聚合计数，兼容旧 UI），新增 `polarity: Record<Polarity, number>`；`categoryHits` 覆盖 7 类；新增 `polarityHits`（带极性类目命中数）。（若实现方便可再加 `dialogues` 等，但类型以 types.ts 为准。）
- `dialogueLines`: 保持原 index/speaker/text/raw/paragraphIndex/start/end/namePosition/attribution/attributionAction/attributionAdjective；新增上述字段。`attributionAction` = 归属区出现 `action` 或 `expression`（“动作/神态”）命中。
- `_classify_clause`：`action→action`；`expression` 或 `psyche→modality`；`scene→scene`；`emotion/appearance/imagery` 不单独归要素（落 narration 计数）。
- `languageChecks`：v2 4 项（词性占比、单类词频占比、单词重复次数、欧化句式）＋新 2 项：`polarity`（label “角色与场景倾向”）与 `sentenceDiversity`（label “句式多样性”）。disabled 的检查 `enabled:false`，计分/统计只算 enabled。`stats.pass/warn/fail` 统计包含新检查。评分权重保持 `.35/.15/.40/.10`（要素/角色/规则/语言），语言分按 enabled languageChecks 的通过情况算，具体可沿用 v2 逻辑；示例分数会因新检查变化，测试更新即可。
- `sentimentCheck` 仍保留（词性占比三桶），其 `rows` 的 `key` 仍为 `Sentiment`；新报告所有带极性类目命中（action/expression/appearance/scene）计“词性占比”？**用户明确：情感/心理取消极性，不应进正/中/负词性占比**。因此 `sentimentCheck` 只统计 4 个带极性类目；`stats.sentiment` 同步。`Tags` 分区仍展示所有 7 类命中（非极性类目不显示极性徽章）。
- 新增 `polarityCheck: PolarityCheckResult`：
  - `enabled:boolean`（任一组启用）、`status:CheckStatus`（启用组内最差；都关则 pass）、`characterEnabled`, `sceneEnabled`, `characters: PolarityProfile[]`, `scenes: PolarityProfile[]`, `unattributed: number`（未归属角色的带极性非场景命中数）, `detail`, `methodNote`.
  - `PolarityProfile`：`key`（char id 或 `scene_1`）、`kind: 'character'|'scene'`、`name`（角色名/“场景 1”）、`enabled`、`totalHits`、`counts: Record<Polarity, number>`、`buckets: {positive:number; neutral:number; negative:number}`（计数）、`actual`/`target`/`diff: {positive,neutral,negative}`（百分比，actual 用最大余数法合计 100；totalHits=0 时全 0 且 target 保留）、`rows: PolarityShareRow[]`（key/label/target/actual/diff/count/status）、`dominant: Polarity|null`（仅按 5 级计数最多者，用于展示主极性）、`tendency: 'positive'|'negative'|'neutral'|'none'`、`tendencyLabel`、`status: CheckStatus`（group disabled 时 pass）、`topWords: PolarityWordStat[]`（按 count 降序，最多 8–10 个，含 word/count/polarity/polarityLabel/category/categoryLabel/wordClass/contextSensitive/examples）、`source: {dialogue:number; attribution:number; narration:number}`（命中来源计数，和=totalHits；scene 只需 narration+dialogue? 见口径）、`paragraphIndexes:number[]`、`excerpt?:string`、`detail:string`.
  - **归属口径（必须写进 methodNote）**：
    1. 引号内命中 → 说话人（无法确定说话人且句内无角色名 → unattributed）。
    2. 对白归属区（该对白行 prefix + attr_suffix，与现有 attribution 相同）的带极性命中 → 说话人，source=attribution。
    3. 其余旁白带极性命中：`scene` 类不计角色 → 进入场景桶（按段落分组，见下）；非 scene 类命中若所在段落出现角色名 → 归给**离命中位置最近的角色名**（等距取前一个；不在引号内/归属区时 source=narration）；段落没有任何角色名 → unattributed **不计入**任何角色。
    4. 情景分组：只取“非引号内”的 `scene` 类带极性命中；把**连续含场景命中的段落**合并为一个场景（中间夹着无场景命中段则断开）；按出现顺序 `场景 1..n`，`paragraphIndexes` 记录；excerpt 取首段前 ~40 字。scene 的 source 计数：`narration` + 引号内落入？引号内 scene 命中按第1条归说话人（若说话人存在），不进场景；scene profile 非引号命中均 narration。无引号内 scene 进场景。
    5. `emotion/psyche/imagery` 无极性不参与；`appearance` 归角色（同规则），不归场景。
    6. 场内有多个角色只按命中规则归；场景是段落片段，不包含人物。
    7. 逐词上下文：`topWords` 中 contextSensitive 条目保留两个例句；`methodNote` 提示“语境敏感词仅按默认倾向自动统计，请人工复核”。
  - 判定与 issue：仅当组 `enabled=true` 时计算 profile.status；任一行 fail → profile fail，否则任一行 warn → warn；add_issue：fail→severity `error`，warn→`warning`，code `polarity_character` / `polarity_scene`，标题如 `角色「林夏」的倾向偏离目标` / `场景 1 的倾向偏离目标`，detail 列“正面 35% / 目标 35%；负面 45% / 目标 45%”并给建议；excerpt 用角色/场景片段。无命中 profile status pass（除非 enabled 且 target>0 & 0 actual 的行会被判定 fail；注意 totalHits=0 时不要逐桶判 fail——整组“未命中可判定词”按 pass 并在 detail 说明，避免新角色空档案被罚）。
- 新增 `sentenceDiversity: SentenceDiversityResult`：
  - `enabled, windowSize, maxRepeat, status, totalLines, patternCount, patterns: DiversityPatternStat[]`（key,label,count,lines:number[]）, `lines: DiversityLineInfo[]`（index, speaker, patternKey, patternLabel, text?, startLine? 行号 1-based）, `violations: DiversityViolation[]`（startIndex,endIndex,windowSize,patternKey,patternLabel,count,limit,lineIndexes:number[], detail）, `detail`, `methodNote`.
  - 句式分类（只用现有 dialogueLines 字段，不依赖语义猜测）：`patternKey = namePosition + '|' + (attributionAction?'A':'') + (attributionAdjective?'J':'') + '|' + (hasSceneAttr?'S':'')`；hasSceneAttr = 归属区含 scene 类命中（若分析时便于计算）。例如 `before|AJ|`。中文 label：`before`→“名前”、`after`→“话后”、`both`→“首尾夹注”、`none`→“独白”；属性拼接：“动作/神态”“形容词”“环境”；如 `before|AJ|` → “名前 · 动作/神态+形容词式”；无属性 → “名前 · 仅标名式”；`none` → “独白式”。（同一 key 的 label 由统一字典生成；Report 页按 label 展示即可。）
  - 滑动窗口：`for (start=0; start+windowSize<=totalLines; start++)`；统计 window 内各 patternKey 次数，若 > maxRepeat 记一条 violation（同一窗口同一 pattern 只记一条）；`lineIndexes` 取该窗口内匹配行 index（0-based），`startIndex/endIndex` 用 0-based 对话框索引（Report 展示 +1）。若 `totalLines < windowSize`：取全部对话作为唯一窗口（若 totalLines >=2 且存在 >maxRepeat 的 pattern），或直接不检——**约定：windowSize 大于总句数时，以实际总句数为窗口（只要 >=2 且某 pattern 次数 > maxRepeat 仍违规）**；totalLines<2 不违规。 
  - enabled=false → status pass，仍返回 patterns/lines（展示统计），violations=[]；enabled=true 且 violations>0 → fail（add_issue severity `error`? 用 `warning` 更合适？约定：**severity='warning'**, code `sentence_diversity`, label “句式多样性不足”，status=fail 但 issue 级别 warning；这样不会像硬伤但也算未通过。等等：stats.fail 计入 fail；issue 严重级别展示为“建议打磨”。统一按此）。若无违规 → pass。add_issue 每个违规窗口一条（最多 3 条，避免刷屏）。
  - 对话 speechAct：优先取该行归属区命中的带有 `speechAct` 的 entry（多命中取最后出现/最长？规定取最先出现）；否则按引号内文本标点/词推断：以 `?/？` 或疑问词（吗|呢|么|是否|为何|怎么|难道|谁|哪里|什么|多少）→ 疑问；以 `!/！` → 感叹；含否定词（不|没|别|未|莫|勿|无）且无问号 → 否定；否则 肯定。`speechActSource` 对应 'verb'|'punctuation'|'default'。
- `build_ai_prompt` 与 `build_markdown` 必须包含 v3 新内容：逐词极性 5 级、角色/场景倾向逐人统计与目标、句式多样性违规、言语行为、7 库与 8 词性口径；Markdown 章节重编号，新增“角色与场景倾向”“句式多样性”；标题及提示明确 5 级极性与旧 3 级的区别，附“请结合语境复核语境敏感词”。AI prompt 必须要求 AI 在审稿时逐个角色/场景核对这些统计并给修改建议。
- `analyze` 的 `meta.version = "3.0.0"`，`methodNote` 更新。

### 2.4 旧状态 / 旧报告的兼容

- 旧 v1（393 词，sentiment 3 级）与 v2（969 词，4 库 3 级）state 必须能自动迁移到 v3（`lexiconSeedVersion` 写 `"3.0.0"`）：
  - 保留所有用户自定义条目（`builtin=false`），按映射改成 v3：
    - `modality`+modalityKind 神态/语气 → `expression`（神态→expressionRegion 面部整体；语气→口唇）；`modality`+心理 → `psyche`（psycheDimension 认知）
    - `sentiment`: positive→weak_positive, negative→weak_negative, neutral→neutral；emotion/psyche/imagery → polarity null
    - action bodyPart 映射：手部→手臂手部；全身→躯干 + compositeAction=true；发声→头部；其余同名
    - scene kind 映射：天气→天象气候；时间→时间节律；空间→地理空间；自然→天象气候；氛围→氛围基调
    - 旧 emotionTag “复杂”→ “矛盾/纠结”（用户自定义）；其余同名
  - `builtin=true` 旧词条：尽量用新 seed 中对应（同 category+word，映射后的 category）条目替换（获得完整新 tag/极性）；匹配不到则保留转换后的条目（不丢词）；再追加所有尚未存在的 seed 条目；按 (category, word) 去重；旧 id 不与新 seed id 冲突（新 seed 使用 `lem_/lact_/lexp_/lpsy_/lapp_/lscn_/limg_` 前缀）。
  - 迁移只做一次并原子写回；重复加载幂等；`reset` 重建为 v3 内置词库；`builtin=false` 的自定义条目不丢。
  - 旧报告（v2/v1 生成的 `Report`）保留可读：Report 页 `normalizeReport` 必须把旧报告补成可渲染（旧 `sentiment`→展示用极性：positive→weak_positive、negative→weak_negative、neutral→neutral；旧 modality 类目/标签可原样显示；缺失 `polarityCheck`/`sentenceDiversity`/`speechAct` 时显示优雅降级/“旧版报告未包含此项”，不能崩溃）。旧 `markdown`/`aiPrompt` 保持原文不改写。History 卡片/导出/打开均可用。旧报告不强制回填新字段（可由 Report normalizer 生成占位）。
  - **注意**：`_merge_seed_lexicon` v2 的 marker 逻辑需升级到 3.0.0；测试需含 v1(393)、v2(969)、带自定义条目的迁移、幂等、reset。

## 3. 后端校验与 API（storage/server）

- `CATEGORIES` 7 类、`POLARITIES` 5 级、`WORD_CLASSES` 8 类、新 tag 枚举/映射；`validate_project` 加新两段（见 §2.2）；`validate_lexicon` 按 §2.1 严格校验；`MAX_LEXICON_ENTRIES` 提到 5000；`MAX_REPORTS` 保持 30（批量删除沿用 30 上限语义）。`APP_VERSION` 可保持 `1.0.0`；`DEFAULT_LEXICON_VERSION="3.0.0"`；meta/health 可按现有结构回 `version`（可保持 1.0.0 不动，以免改前端 meta 类型）。
- 新 API：`POST /api/reports/bulk-delete`，body `{"ids":["rep_..."]}`（1–100 个，非空字符串数组）；原子删除存在的报告；返回与单删类似：`{"deleted": <int>, "deletedIds": [...], "reports": [ReportSummary...]}`（与现有 DELETE 返回结构对齐；server 现有 DELETE `/api/reports/<id>` 保留）。未知 id 忽略并在 deletedIds 只列实际删掉的；ids 为空/类型错 → 422。
- CORS/静态/路径安全等 v2 行为不变。`server.py` 可只加新路由；`storage` 加 `delete_reports(ids)`。
- 单测新增：新 schema validate、极性配置校验、批量删除、v2/v1 迁移、reset、旧报告不破坏 list/export。总数应 ≥ 90。

## 4. 前端

### 4.1 共享（lead 负责，先落地）

- `types.ts` 全量更新（上述）。
- `constants.ts`：`CATEGORIES` 7 项带 color/soft（CSS 变量新增 `--cat-expression/psyche/appearance/imagery` 及 soft）、`ELEMENT` 的 modality hint 改为“神态表情与心理活动，人物的情态底色”、`POLARITIES` 5 项元数据（label/shortLabel/description/color/soft/bucket: 'positive'|'neutral'|'negative'；CSS 变量 `--pol-strong-positive` 等 5 个 + soft）、`POLARITY_MAP`、`BUCKET_META`（正/中/负三桶颜色/标签）、`WORD_CLASSES` 8、`BODY_PARTS` 7、`EXPRESSION_REGIONS` 4、`PSYCHE_DIMENSIONS` 4、`APPEARANCE_KINDS` 5、`SCENE_KINDS` 6、`IMAGERY_KINDS` 3、`EMOTION_TAGS` 25（tag+hint，无 sentiment）、`EMOTION_TAG_NAMES`、`COMPOSITE_ACTION_LABEL='复合动作'`、`SPEECH_ACTS` 4、`CATEGORY_TAG_OPTIONS` / `CATEGORY_TAG_FIELD` 辅助（各页可用）。保留 `ELEMENTS/TOGGLEABLE_ELEMENTS`（`modality` key 名称不变，避免 shares/toggles 断裂）、`VERDICT_*`、`SEVERITY_META`、`VIEW_META` 等。
- `app-context.tsx`：`EMPTY_PROJECT` 加默认两段；保存逻辑透传；`api.ts` 可增 `deleteReports(ids)` 供 History 使用（history agent 可改 app-context/api 的删除部分，但不得改字段默认值语义）。
- CSS 颜色变量追加到 `web/src/styles/*` 或各页局部。各页面 CSS 自管，避免跨文件吞并别人工作。

### 4.2 Workbench（`Workbench.tsx` + `workbench.css`）

- 在“02 叙事要素配比”后插入 **03 角色与场景倾向**：两卡（角色倾向 / 场景倾向），各带开关（默认开）；开启时三条滑条（正面/中性/负面，5–90 maybe 0–100？统一 0–100 但自动配平，推荐最小 0? v2 词性滑条 5–100 限制；这里可 0–100，自动配平时保持总和 100。**约定：滑条 0–100 step1；当前项变化时按“其余两项等比缩放并保持总和 100”的算法**；若其余两项和为 0 则平均分配）。显示三桶颜色条、合计 100%、当前目标百分比。关闭时该卡显示“未启用”并隐藏/禁用滑条；关闭不清零已保存 target。提示“报告会按角色/场景自动汇总正/中/负占比，并判定偏正/偏负/中性”。`aria-label`：开关 `角色倾向目标开关`、`场景倾向目标开关`；滑条 `角色正面目标`、`角色中性目标`、`角色负面目标`、`场景正面目标`、`场景中性目标`、`场景负面目标`。`data-testid` 可选。
- 原 03 词性占比 → 04；原 04 行文规矩 → 05（把“附加动作描写”文案更新为“附加动作/神态描写”，说明“名字旁须带动词/神态动作，如「林夏皱眉说：……」；“附加形容词”保持）；在页面上某处注明新增 7 库/5 级极性？非必需；`纯对话` 不变。
- 原 05 用词复用 → 06。
- 新增 **07 句式多样性**：Switch aria-label `句式多样性开关`；滑条 `句式多样性窗口滑杆`（3–20）与 `句式多样性上限滑杆`（1–10 且 ≤窗口；调小窗口时上限自动夹到 ≤窗口）；数字 readout；说明“连续 N 句对话中，同一句式（名前/话后/首尾/独白 + 动作神态/形容词/环境）出现超过 M 次即提示”；关闭保留值、禁用控件。默认 5/2/on。
- 自动保存：每次改动经现有 `updateProject` 持久化；服务端已校验新字段；刷新后保留。旧 v2 项目缺字段时挂载归一补齐。既有功能（角色增删、要素滑条归一、纯对话锁定、导入 txt、示例、开始审校、非法输入、自动保存）不回归。
- 布局：滚动容器是 `#main-content.page-scroll`；页面变长，保证 1440×1000 视口下可顺滑滚动到 07、无横溢、390 宽不破版；`wb-rules` 自然增高不裁切。

### 4.3 Report（`Report.tsx` + `report.css`）

- SECTIONS 变 9 项：`overview` 总评、`balance` 配比对照、`language` 语言校验、`polarity` 角色与场景倾向、`rules` 角色与规则、`tags` 标签与极性、`annotations` 标注正文、`issues` 问题与建议、`prompt` AI 提示词。编号 01–09，分区锚点 id 与 nav 对应（如 `#report-polarity`）。
- 语言校验分区：新增/展示 6 项语言检查（延续现有语言总览结构），sentenceDiversity 的统计可在“角色与场景倾向”或单独小卡片中展示；**按约定**：新增独立“角色与场景倾向”分区包含 (a) 总览条（已启用几组，(b) 每个角色卡：主倾向大字标签 + 5 级分布条/图例 + 三桶实际 vs 目标对照（行内 progress 或表格，显示 status）+ topWords（带极性徽章、语境敏感可展开两句例句）+ source 计数 + 段落定位；禁用的组显示“未启用”仍展示统计与倾向；(c) 每个场景卡同上（source 仅说明）；(d) 未归属命中数提示 + 方法说明 + 语境敏感提示；(e) 句式多样性卡：总览、句式分布与每句列表（可折叠）、违规窗口（句号/序号、pattern、次数>上限、相关行）；严格/允许非正式同理沿用 v2。整体风格沿用 report.css 的 `rp-*`/`lang-*` 体系，注意 1440 与 1280 宽不横溢、390 单列可读。
- `tags` 分区：7 类（新类目顺序 emotion, action, expression, psyche, appearance, scene, imagery）；每类 tabs/分组显示命中；词条展示 5 级极性徽章（仅带极性类目；无极性类目显示“类目定性”/“不标极性”）；语境敏感标记；`stats` 总览中的旧 3 级配色/文案更新为 5 级或三桶辅助；原 `sentiment` 字段读取改为 `stats.sentiment` 三桶 + `stats.polarity` 5 级（旧报告兼容）。
- `annotations`：marks 按类别 7 种颜色/图例；带极性词加 5 级极性徽章或 `data-polarity` 属性；对话行加 `speechAct` 徽章（如 “疑问”）；旧报告无 polarity 时按 normalizer 映射。`issues`：新 issue code 的标签/图标/建议展示正常，继续支持筛选/定位/复制/打印。
- Overview：保留总分/结论/摘要/亮点/指标，更新“命中词条”等口径；`languageChecks` 6 项现在进入 `stats`，总览保持正常。
- 兼容旧报告：`normalizeReport(raw)` 在加载/打开时补齐 v3 字段占位（无 polarityCheck → 用 `sentimentCheck`/`tags` 降级或占位，不崩）；旧 `sentiment` 字段映射到新字段（compat），旧 `modality` 类目不强行换；`tags` 缺失新类别时按现有显示。`markdown`/`aiPrompt` 原样显示。
- 导出 Markdown/JSON 已有按钮：JSON 用报告对象；Markdown 用 `report.markdown`。确保新的 Markdown 章节正常。

### 4.4 Lexicon 页面（`Lexicon.tsx` + `lexicon.css`）

- 7 大词库侧栏（顺序 emotion, action, expression, psyche, appearance, scene, imagery；每类计数；动作库下展示 7 部位 + “复合动作”虚拟筛选项（`compositeAction=true`）；场景 6、情感 25、神态 4、心理 4、外貌 5、意象 3 等标签筛选项，均来自 constants）。
- 顶部概览：总词条数、内置/自拟、5 级极性计数（强正/弱正/中性/弱负/强负）与占比条；不再显示旧 3 级 sentiment。
- 控件：搜索（词/备注/标签/例句?）、词性筛选（8 类）、极性筛选（全部/强正/弱正/中性/弱负/强负/不标极性）、排序（默认/字母/词长等现有选项，保证可用）、分组（按 5 级极性；非极性库按类目/标签分组——可选“按极性 / 按标签 / 不分组”）；全部分组收起/展开保留；卡片显示词、词性、类别徽章、5 级极性徽章（无极性显示“不标极性”并说明“类目定性”）、语境敏感 badge、复合动作 badge、speechAct badge；`×` 删除+撤销沿用 v2（注意可撤销 toast 已有？保留）。
- 右键词条菜单：编辑词条 / 修改标签（打开相应类目 tag 选择）/ 修改词性（8 类）/ 设置极性（5 级，仅带极性类别） / 设为语境敏感（切换，填写两句例句）/ 设为复合动作（action）/ 设置言语行为（4 种，action/expression）/ 删除。可保留 v2 菜单结构并扩展。**右键空白处**菜单：新增词条、按词排序（如按词面/词长）、按极性排序、按标签排序、展开/收起可选。
- 添加/编辑弹窗：词语、所属词库 7 选、词性 8 选、按类别的标签选择（25 情感受体、7 部位+复合、4 神态、4 心理、5 外貌、6 场景、3 意象）、带极性库的极性 5 选（默认弱正面/中性 appropriate）、语境敏感 checkbox + 两句例句输入、言语行为（action/expression 可选“无/疑问/肯定/否定/感叹”）、复合动作 checkbox（action）、备注；校验：同库同词不重复、必填标签/极性、例句必填、长度限制；错误中文提示；提交 `commitLexicon` 或等价方式；保存后刷新/重开不丢。
- 恢复内置词库：确认弹窗 + `resetLexicon`，重置后 7 库全量、自定义丢失，确认文案如实。搜索/筛选状态、空态、删除最后一条、多选标签等细节合理。
- 保持 1440/1280 不横溢，390 单列；新色变量不破坏现有设计。

### 4.5 History（`History.tsx` + `history.css`；可协同改 `app-context.tsx` 删除部分、`api.ts`）

- 卡片复选框（仅卡片内，不触发打开报告）；选择态工具条：已选 N 项、全选/取消全选（受当前筛选结果约束，合理即可）、批量删除、退出选择。键盘可操作，aria-label：`选择报告 <标题>`、`全选当前报告`、`批量删除已选报告`。
- 删除流程（单个与批量都必须）：确认弹窗（文案说明“先临时移除，8 秒内可撤销；逾期将彻底删除”等）→ 确认后**立即从列表隐藏（临时清除）** → Toast 显示“已临时清除 N 份报告，8 秒内可撤销”+ `撤销` 按钮 → 8 秒内点击撤销：恢复显示，不调用后端，Toast 显示已恢复；8 秒到期：调用后端批量/单删接口彻底删除，成功后 toast 最终删除；若失败：恢复项目并报错。若在倒计时中切换页面/组件卸载：立即提交未到期删除（避免假删除）；重新进入 History 后列表以服务端为准。批量删除后清空选择；若当前 all-filter 空态正常。单删保留原按钮，但同样走可撤回流程；批量确认弹窗需列出/计数。
- 顶部概览/搜索/筛选/排序/导出目录/查看报告/新建审校保持；筛选结果变化时选择集与“全选”一致；不误删未选中。`GET /api/bootstrap` reports 与本地 state 同步：撤销恢复顺序尽量按原 createdAt 排序或原位置。
- 新 API `api.deleteReports(ids)`；`app-context` 可暴露/刷新 reports；`deleteReport` 旧方法保留兼容（若改用批量方法，内部可复用之）。
- 视觉沿用现有 `hist-*` 风格；1440/1280/390 不破版。

## 5. 词库种子（`lexicon_seed.py`）

- 重写为 7 库 + 5 级极性 + 8 词性；保留旧 969 词（允许个别旧词迁移到新类目，但新 seed 必须尽量包含旧词表；可让脚本读取旧版校验或手动确保；旧 969 全部可在新库找到对应词）。
- ID 前缀：`lem_` `lact_` `lexp_` `lpsy_` `lapp_` `lscn_` `limg_`；按类别顺序编号；条目含完整新字段。`DEFAULT_LEXICON_VERSION="3.0.0"`；`build_lexicon()` 返回确定性顺序（类别顺序→标签→词?），`CATEGORY_LABELS`、`lexicon_counts()` 同步 7 库。
- `SAMPLE_*`（samples.py，engine agent 负责）：默认 `SAMPLE_POLARITY_REQUIREMENT`、`SAMPLE_SENTENCE_DIVERSITY` 与默认一致；示例文章不改也可以（句式多样性默认开启会报示例旧句式，可作为演示；分数/测试按实际更新）。`SAMPLE` 文本约 1077 字保持。
- 种子质量要求：每个类目/标签/部位/区域/维度/词性都有词；每个带极性类目包含 5 级极性（每级 ≥3 条）；contextSensitive ≥15（分布 4 库），speechAct ≥12（2 字动词/神态词优先），compositeAction ≥15。新词 2 字优先；不要与同库已有词重复；不要明显错别字/低质凑数。目标总量 ≥1600；旧 969 保留率 100%（可按映射后类别对应）。
- 测试 `backend/tests/test_lexicon_v3.py`：导入 seed 校验：无重复(category,word)；category 合法；tag 字段齐全且合法；极性规则（带极性库非 null、非极性库 null）；语境敏感必带双例句；词性覆盖 8 类且每类≥最低；字数分布 2 字优先且 ≥ 目标比例；7 类计数下限；每个 25 情感/7 部位/6 场景/... 都非空；旧词覆盖（若可读旧数据/旧 393 常量，可内嵌旧词集合到测试）；`build_lexicon()` 幂等/确定性；至少 1600 条。

## 6. 分工与草稿（并行、避免写冲突）

| 任务 | 负责人建议 | 可写文件 |
|---|---|---|
| 设计/类型/契约/集成/QA/README/构建 | lead | V3_CONTRACT.md, types.ts, constants.ts, app-context.tsx（基础部分）, QA/, README, build/zip |
| 词库种子 | lexicon-v3 | backend/lexicon_seed.py, backend/tests/test_lexicon_v3.py |
| 引擎 v3 | engine-v3 | backend/engine.py, backend/samples.py, backend/tests/test_engine.py |
| 存储/服务 v3 | storage-v3 | backend/storage.py, backend/server.py, backend/tests/test_server.py |
| 工作台 v3 | workbench-v3 | web/src/pages/Workbench.tsx, workbench.css |
| 报告 v3 | report-v3 | web/src/pages/Report.tsx, report.css |
| 词库页 v3 | lexicon-page-v3 | web/src/pages/Lexicon.tsx, lexicon.css（可加局部变量） |
| 历史批量删除+撤回 | history-v3 | web/src/pages/History.tsx, history.css, api.ts, app-context.tsx 的删除/刷新相关（先告知 lead，不碰其他字段） |

- types.ts/constants.ts 由 lead 先改好再分派；各 agent 先读 `V3_CONTRACT.md` + `types.ts` + `constants.ts`，再读自己的现有文件。后端三个 agent 各自只写自己的文件，互不覆盖；测试文件各自维护自己的。修改前读原文件；不要回滚别人改动；遇到别人的错误（类型/字段）先按契约实现，最后 lead 统一集成。
- **权限**：后台子代理只能写 Medium 文件；刚改过的文件可能变 Low。若 `write/edit` 报 Access denied，先告知 lead 用 `icacls <文件> /setintegritylevel M` 修复，不要绕过安全策略。不要用 shell 批量改代码。
- 每个 agent 完成后必须：跑自己的测试/类型检查，报告改了哪些文件、测试数字、未决事项；不要自行改 V3_CONTRACT/types（如必须，先消息 lead）。
- 前端 agent：可用 `npx tsc`；最终 lead 统一 `tsc -b --force` + vite build；不要同时跑 `pnpm build`（避免 dist 争用）。可用现有 `_qa`（本地临时校验目录）的隔离服务器/脚本做自测；不要使用正在运行的 8788/8796 以外未知端口；建议临时端口 8801+，用完停掉。QA 节点用 bundled node：bundled node 可执行文件（路径可由 `ZHANGFA_RUNTIME_DEPS` 推导）（需把其目录加入 PATH）。

## 7. 验收（lead 最终必须拿到证据）

1. `backend.tests` 全部通过（预计 ≥90 tests：engine 34+、lexicon_v3 ≥8、server ≥40）。
2. Lexicon seed：≥1600 条；7 库、8 词性、5 级极性、新标签/部位/区域/维度全部覆盖；旧 969 全保留；重复检测 0。
3. 新项目保存/读取两段新配置；旧 v2 state 与旧 v1 393 词 state 均迁移为 v3（自定义保留、词数上升、幂等、重新启动仍 3.0.0）；旧报告打开/导出不崩。
4. 浏览器 E2E：Workbench 新两段（开关、滑条配平、保存/刷新、纯对话/其他旧功能不回归）；报告新分区（逐角色/场景 5 级、三桶 vs 目标、倾向标签、未归属、语境例句、句式多样性违规、speechAct、7 类 tags、旧报告降级）；词库页 7 库 CRUD/筛选/语境/复合动作/言语行为；History 单删+批删+撤销+超时真删+失败恢复。
5. 真实 exe：重建（`build.ps1 -SkipInstall -SmokeTest` 用 danger-full-access/pwsh；先给新文件设 M 标签并处理 Low 令牌），验证 `release\章法.exe` 无参真实窗口渲染（截图/标题/渲染进程）、旧数据（真实 `%LOCALAPPDATA%\Zhangfa` 的 v2 state）自动迁移到 v3 且报告仍可打开、健康/check/export/批量删除 API。
6. README 同步 v3（功能/词库 7 库/新配置/报告/批量删除撤销/测试数字/最终哈希），zip 重新生成，清理临时 QA 数据/进程；`present` 最终交付，更新 goal 完成。
