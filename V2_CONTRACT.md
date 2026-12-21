# 章法 v2 增强契约（2026-12-20 · 用户需求 m01939）

> 在 v1 全部功能之上新增：① 欧化汉语校验；② “词性占比要求”（正面/中性/负面三档、带开关的占比目标）；③ 大量扩充内置词库（双字词优先，其次单字/三字）；④ 用词复用检查（单类词频占比上限 + 两字及以上词全文次数上限 + 相近词替换建议）；⑤ “允许非正式表达”宽松口径开关与报告建议。所有新功能必须贯通：工作台配置 → 保存 → 引擎审校 → 报告展示/导出（Markdown、JSON、AI 提示词）→ 持久化 → 截图/README。
> 本文件为 v1 `CONTRACT.md` 的增补，冲突处以本文件为准；v1 的视觉/交互/质量要求继续有效。

## V2-A. 数据模型（以 lead 更新后的 `web/src/lib/types.ts` 为准）

```ts
export interface SentimentRequirement {
  enabled: { positive: boolean; neutral: boolean; negative: boolean }; // 保存/归一后 neutral 恒为 true
  targets: { positive: number; neutral: number; negative: number };    // 0–100 整数；启用项合计 100
}
export interface RepetitionRequirement {
  shareEnabled: boolean;
  shareLimit: number;    // 5–50（默认 25，单位 %）
  countEnabled: boolean;
  countLimit: number;    // 5–100（默认 10，单位 次）
}
export interface ProjectRules {
  pureDialogue: boolean; nameTag: boolean; namePosition: 'before' | 'after';
  attachAction: boolean; attachAdjective: boolean;
  allowInformal: boolean;  // 默认 false
}
export interface Project {
  /* v1 字段不变 */ sentimentRequirement: SentimentRequirement;
  repetition: RepetitionRequirement; rules: ProjectRules; updatedAt?: string;
}
```

**默认值**：`sentimentRequirement = { enabled:{positive:true,neutral:true,negative:true}, targets:{positive:25,neutral:55,negative:20} }`；`repetition = { shareEnabled:true, shareLimit:25, countEnabled:true, countLimit:10 }`；`rules.allowInformal=false`。默认值下示例文章《雾港来信》应保持 **score 82 / good**（新语言项均为 pass，故设权重 `SHARE .35 / CHARACTER .15 / RULE .40 / LANGUAGE .10`，原规则 3 个 warn 仍得 82）。

- 旧数据兼容：`normalize_project`、`validate_project`、`Report.normalizeReport` 对缺少新字段的旧项目/旧报告必须补默认值，不崩溃、不要求重置。
- `sentimentRequirement` 归一：`enabled.neutral=true`；启用项（至少中性）targets 用最大余数归一为 100 的整数；未启用项 target=0。目标值允许 0–100；前端滑块启用项最小 5；后端只要求整数 0–100 并归一。
- `repetition` 归一：shareLimit 夹到 5–50 整数，countLimit 夹到 5–100 整数（缺省 25/10）。
- 本轮文件 ownership 调整：`engine` = `backend/engine.py`、`backend/samples.py`、`backend/tests/test_engine.py`；`lexicon` = `backend/lexicon_seed.py`、新增 `backend/tests/test_lexicon_v2.py`；`backend` = `backend/storage.py`、`backend/server.py`、`backend/tests/test_server.py`；`workbench` = `web/src/pages/Workbench.tsx`、`workbench.css`；`report` = `web/src/pages/Report.tsx`、`report.css`；`lead` = 其余 web 公共文件、CONTRACT/V2_CONTRACT、README、app.py/build.ps1、打包与最终集成；`qa` = `_qa/v2_*` 脚本与截图。不得改他人文件；需要跨文件调整时消息 lead。

## V2-B. 报告新字段（types.ts + engine 输出；report 页按此渲染）

```ts
export interface SentimentShareRowResult {
  key: Sentiment; label: string; enabled: boolean;
  target: number; actual: number; diff: number; count: number; inside: boolean;
  status: CheckStatus; note: string;
}
export interface SentimentCheckResult {
  rows: SentimentShareRowResult[]; countedHits: number; totalHits: number;
  status: CheckStatus; detail: string;
}
export interface RepetitionShareScope { wordClass: WordClass; totalHits: number; evaluated: boolean; }
export interface RepetitionShareItem {
  word: string; category: EntryCategory; wordClass: WordClass;
  count: number; categoryHits: number; share: number; over: boolean; alternatives: string[];
}
export interface RepetitionShareResult {
  enabled: boolean; limit: number; status: CheckStatus;
  items: RepetitionShareItem[]; scopes: RepetitionShareScope[]; detail: string;
}
export interface RepetitionCountItem {
  word: string; category: EntryCategory; wordClass: WordClass;
  count: number; over: boolean; alternatives: string[];
}
export interface RepetitionCountResult {
  enabled: boolean; limit: number; minWordLength: number; status: CheckStatus;
  items: RepetitionCountItem[]; overCount: number; detail: string;
}
export interface RepetitionResult { share: RepetitionShareResult; count: RepetitionCountResult; }

export type EuropeanizedPatternKey = 'long_attributive' | 'de_chain' | 'dang_shi' | 'empty_verb' | 'zhi_yi';
export interface EuropeanizedOccurrence {
  paragraphIndex: number; start: number; end: number;  // 相对该段 text 的偏移，0 ≤ start < end ≤ len
  text: string; note: string;
}
export interface EuropeanizedPatternResult {
  key: EuropeanizedPatternKey; label: string; description: string;
  status: CheckStatus; count: number; occurrences: EuropeanizedOccurrence[]; suggestion: string;
}
export interface EuropeanizedResult {
  enabled: boolean; penalized: boolean; status: CheckStatus; total: number;
  patterns: EuropeanizedPatternResult[]; detail: string; methodNote: string;
}
export interface InformalFeature { key: string; label: string; count: number; examples: string[]; }
export interface InformalResult {
  enabled: boolean; status: 'allowed' | 'strict'; note: string;
  features: InformalFeature[]; suggestions: string[];
}
```

Report 增加：`languageChecks: RuleCheck[]`、`sentimentCheck: SentimentCheckResult`、`repetition: RepetitionResult`、`europeanized: EuropeanizedResult`、`informal: InformalResult`。`ruleChecks` 仍只放原 4 类行文规则；`languageChecks` 仅放本次启用/适用的检查项（`sentiment_share` 恒有；`word_repeat_share`/`word_repeat_count` 仅对应开关启用时；`europeanized` 恒有）。

**统计与评分**：`stats.pass/warn/fail` 计入 enabled shares + characters + ruleChecks + languageChecks。评分权重：`SHARE_WEIGHT=.35`、`CHARACTER_WEIGHT=.15`、`RULE_WEIGHT=.40`、`LANGUAGE_WEIGHT=.10`（按已有 components/weight_sum 方式归一；rule 组分只算 ruleChecks，language 组分算 languageChecks 的 pass100/warn55/fail0）。默认 demo：3 条原规则 warn、4 条语言项 pass（若 `allowInformal=false` 且 demo 无欧化命中）→ 82 分 / good；stats 由 7 pass 3 warn 变为 11 pass 3 warn。若调低某些阈值/开关，结果应合理变化。

## V2-C. 引擎语义（`backend/engine.py`）

### C1. 词性占比（sentimentCheck）
- 统计源：本次命中的全部词（与现 stats.sentiment 一致）。启用集合 = `{neutral} ∪ enabled(positive/negative)`。
- `count` = 该情感全部命中数；`countedHits` = 启用集合命中总数；`totalHits` = 全部命中数。
- 启用行：`actual` = 该情感命中数 / countedHits，最大余数取整使启用行合计 100（countedHits=0 时全 0）；`target` = 归一后的整数目标；`diff = actual - target`；`inside = |diff| ≤ 5`；`status`：|diff|≤5 pass、≤12 warn、否则 fail（target>0 且 actual==0 记 fail）。未启用行：enabled=false、target=0、actual=0、diff=0、count 仍给原始命中数、status 记 `pass`（不参与汇总/评分），note 说明未启用。
- `note`：如「命中 18 次 · 占已启用命中 23%」或「未启用 · 命中 18 次」；`detail` 用一句话列启用项 target/actual；`status` = 启用行最差（fail > warn > pass）。`languageChecks` 的 `sentiment_share` 项 label 用「词性占比」。
- 问题项：每个启用且非 pass 的行生成 1 条 issue，code=`sentiment_share`，标题如「词性占比偏离：中性词 58%（目标 55%）」，warning/error 对应 warn/fail，建议说明增减哪类词或调整目标。`allowInformal` 不影响此检查。

### C2. 用词复用（repetition）
- **统计口径**：只考虑词面长度 ≥2 的词（len 按 Python str len），按 `_Matcher` 非重叠命中计数；一篇文章同一词面跨类别出现时，按 `(word, category)` 分组，计数/占比引用保留各自类别与 wordClass，避免把同形词强行相加（次数项若同词跨类别，按 (word, category) 分别呈现）。
- **占比**（share）：对每个 wordClass 统计该类总命中 `categoryHits`（动词/形容词/副词/名词；demo 无副词命中）。仅当 `categoryHits ≥ 4` 时该类别参与（`evaluated`），不足 4 次不触发。对该类中每个 (word, category, wordClass) 的 `count/categoryHits*100` 用最大余数取整（使该类内各词 share 合计 100；类别内只有 1 个词则 100）。`share > shareLimit` 即 `over=true`（等于上限不算超）。`items`：所有 evaluated 类别中按 `over` 降序、`share` 降序、`count` 降序、原词序，取前 12；每条给 `alternatives`（仅 over 项需要，最多 5 个；非 over 可为空数组）。`scopes` 列出 4 个 wordClass 的 totalHits/evaluated（顺序：动词、形容词、副词、名词）。`status`: 未启用→pass（`enabled=false`）；启用且有 over→warn；否则 pass。`detail` 说明上限、最高占比词与是否超限（无命中/未触发时说明）。
- **次数**（count）：所有 len≥2 的 (word, category) 的 count；`count > countLimit` 即 `over=true`。`items` 按 over 降序、count 降序、词序取前 12；`alternatives` 仅 over 项给；`overCount` = 超过上限的不同词条数。`status`: 未启用→pass；有 over→warn；否则 pass。`detail` 给最高频词与上限；`minWordLength=2`。
- **相近词建议** `alternatives`：先取内置常用近义词组（引擎常量，如 害怕→恐惧/畏惧/胆怯/不安；委屈→心酸/难过/憋屈；觉得→认为/感到/以为；非常→十分/格外/尤其；突然→忽然/猛地；慢慢→缓缓/渐渐；但是→然而/不过/可是；例如→比如/譬如；灯塔→航标/灯标/塔灯；潮声→涛声/潮音/海浪声 等），再用词库中同类别 + 同 tag（emotionTag/bodyPart/modalityKind/sceneKind）+ 同情感（若 scene/action 等可放宽同 wordClass）的其它双字词补足，排除自身与重复，最多 5 个。确保 demo 若触发超限时建议合理通顺。
- 问题项：每个 over 的 share 词生成 1 条 issue，code=`word_repeat_share`，warning，标题含词与占比，detail 含该类别总命中与上限，建议列 1–3 个 alternatives（若无则建议换用近义词/调整句式）；每个 over 的 count 词生成 1 条 issue，code=`word_repeat_count`，warning。`allowInformal` 不改变这两项。
- `languageChecks`：启用时分别追加 `word_repeat_share`（label「单类词频占比」）、`word_repeat_count`（label「单词重复次数」），status/detail 与上对应；未启用不加入（结构化结果仍展示 enabled=false）。

### C3. 欧化句式校验（europeanized）
始终启用。五类固定 pattern（key/label）：`long_attributive`「长定语前置」、`de_chain`「的 / 得 / 地 连用」、`dang_shi`「当……时」、`empty_verb`「万能动词 + 抽象名词」、`zhi_yi`「……之一」。全部为**启发式提醒**，报告必须附 `methodNote` 说明“检测到的是可疑句式，需人工复核，不替代语法分析；段落/偏移可定位”。demo 默认不应产生误报（全 0）。实现建议（可优化但需覆盖测试）：
- **长定语前置**：分句边界为 `，。！？；：、\n` 等与引号；`的` 前定语长度 ≥14 个非空白字符（从最近的分句/句子边界算起）、`的` 后紧跟 1–6 个汉字作中心语（到下一标点前），且不是「目的/的确/的话/有的/似的」等固定用法；命中片段含「的+中心语」，`note` 说明「“的”前定语约 N 字，过长可拆成短句或改为主谓结构」。例：「那个站在码头尽头穿着灰色长衫手里攥着一封旧信却迟迟不肯离开的年轻人终于抬起了头。」应命中；普通「林夏站在灯塔下……」不命中。
- **的/得/地连用**：包括 (a) 相邻重复/混用：`的的/地地/得得/的得/得地/地的` 等；(b) 同句「的」≥4 次（句内可含逗号，按 `。！？!?…\n` 分句；occurrence 可用整句），note 说明「同句出现 N 个“的”，建议拆句/删减」；(c) 常见副词误用「的」：如 `慢慢/轻轻/悄悄/默默/静静/匆匆/缓缓/偷偷/狠狠/紧紧/牢牢/微微/淡淡/冷冷/细细/远远/渐渐/纷纷/连忙/赶紧/飞快/迅速/认真/仔细/小心翼翼` + 的 + 汉字 → 提示改「地」；(d) 情绪/状态词后误用「的」：如 `高兴/激动/兴奋/紧张/害怕/委屈/难过/开心/快乐/生气/愤怒/惊讶/慌张` + 的 + 动作动词（说/道/问/答/喊/叫/笑/哭/看/望/走/跑/跳/站/坐/点头/摇头/转身/抬头/低头）→ 提示改「地」；以及 `跑/走/跳/笑/哭/说/做/写/干/忙/累/急/气/疼/冷/热/红/亮/暗/高/快/慢/多/少/长/短/大/小/早/晚/好/坏/美/丑/重/轻/静/乱/高兴/激动/兴奋/紧张/害怕/委屈/难过/开心/快乐` + 的 + 程度补语（很/非常/不/要命/厉害/直/都/连/说不出/喘不过气/起来/下去/不得了/像/似/一样）→ 提示改「得」。每个 occurrence 的 note 指明具体改法。
- **当……时**：`当(?!初|然|时|天|年|晚|真|下|中|心|作|做|众|面|班|值|务|即|场|日|月|周|夜|成|选|上)[^。！？!?；;\n]{2,32}?(?:之)?时`，要求「当」与「时」之间至少 2 字；「每当…时」「正当…时」可检出但 note 标明可保留的自然用法；「当时」等固定词不检。occurrence 为整个「当…时」片段；建议删除“当”或改为“在……的时候/……时”。
- **万能动词 + 抽象名词**：`进行/作出/做出/给予/加以/予以/开展/实施 + (了|着|过)? + (一项|一个|一次|一场|一番|系列|某种|这种|那种)? + 0–4 汉字 + 抽象名词`。抽象名词至少覆盖：工作、活动、分析、检查、研究、评价、处理、调查、总结、安排、计划、决定、判断、回答、解释、说明、回应、贡献、努力、帮助、支持、照顾、打击、伤害、处罚、奖励、补偿、调整、改进、完善、加强、提高、保证、承诺、批评、表扬、指示、规定、要求、建议、结论、选择、反应、答复、回复、斗争、改革、建设、管理、监督、教育、训练、治疗、服务、考虑、讨论、了解、观察、比较、测试、改造、保护、预防、控制、影响、作用。建议直接换成实义动词（「进行分析」→「分析」、「作出决定」→「决定/定下」）。避免命中「进行曲」「行为」等。
- **……之一**：出现 `之一` 且其前 1–12 个汉字不全是数字/分数字样（排除三分之一、十分之一、百分之一等）即命中；occurrence 从 `之一` 前最多 12 字到 `之一` 末尾；建议改为「……中的一个」或调整语序（如「最……的」）。「其中之一」可命中。
- 每个 pattern：`status` = count==0 ? pass : warn；`count` = occurrences 数；`occurrences` 给全部（正常文章不会多到不可控），每条带 paragraphIndex/start/end/text/note，偏移相对段落文本。`suggestion` 给该类总体改写建议。
- `total` = 五类 count 之和。`enabled=true`；`penalized = !rules.allowInformal`。`status`：total==0 → pass；allowInformal 为 true → pass（仅提示不扣分）；否则 total≥5 → fail，1–4 → warn。`detail` 汇总（如「未检出五类欧化句式」或「检出 N 处：长定语前置 1、当……时 1」+（已允许非正式表达：仅提示不计分））。
- 问题项：每个 count>0 的 pattern 生成 1 条 issue，code=`europeanized_<key>`，severity = allowInformal ? info : warning；title 如「欧化句式：当……时（2 处）」；detail 汇总 N 处并附 1–2 个简短例句；suggestion 用 pattern.suggestion；首条 occurrence 给 excerpt/paragraphIndex/start/end。
- `languageChecks` 追加 `europeanized`（label「欧化句式校验」，status = 上述聚合 status，detail = 上述 detail）。
- **非正式表达**（`informal`，始终输出，不直接进 languageChecks/评分）：`enabled = rules.allowInformal`；`status = enabled ? 'allowed' : 'strict'`；`features` 启发式统计口语特征：语气词/句末助词（啊/呀/吧/呢/嘛/哦/啦/咯/呐/呗/哈/嗯/唉/咦/哼/嘿 等）、口头禅/填充语（然后/就是/那个/这个/其实/反正/怎么说呢/你懂吗/对吧/说实话 等）、省略号/破折号（……/——）；每项给 `{key,label,count,examples（至多 2 个短例）}`，可包含 0 计数项或只列命中的；`note`：allowed→说明已允许省略主语、语气词/口头禅、适度松散结构，欧化句式仅作风格提示不计分，但「对话要素/角色名/纯对话」等硬性设置仍照常检查；strict→说明当前按正式书面语口径，若写轻小说/网文口语可在工作台开启；`suggestions`：3–4 条具体建议（允许时：省略主语需保证上句主语可追溯、同一人物口头禅不要连续依赖、结构松散处用短段/断句给读者换气、关键信息先落地；未允许时：仍给出如果开启可获得的宽松口径与写作建议）。不得把非正式表达误判为错误/扣分。
- **AI Prompt** 与 **Markdown**：`build_ai_prompt` 增补新目标与数据：词性占比目标/实际（启用项）、复用上限开关/数值与超限词（含近义词建议）、欧化句式检出摘要+例子、允许非正式表达状态与建议、新问题（issues 已含）。`build_markdown` 新增「词性占比」「用词复用」「欧化句式」「非正式表达」段落（可放在原「要素配比」后或「规则检查」后），并更新「方法与口径」解释：词性占比按启用情感倾向归一、复用只统计 ≥2 字词、欧化为启发式提醒、允许非正式表达的计分影响。确保导出内容与报告页一致。
- 测试：`backend/tests/test_engine.py` 更新旧断言 + 新增覆盖：默认新字段/旧项目兼容；词性占比 3 种状态、关闭 positive、中性强制开启、全 0 命中容错；复用占比超限/等于/未启用/类别 <4 不触发、次数超限/边界 5 与 100/1 字词不计、近义词建议非空且不含自身；欧化 5 类各正例与普通文本反例（demo 0 误报）、allowInformal 降级为 info 且不扣分、occurrence 偏移对应段落；informal allowed/strict；Markdown 含新段；AI prompt 含新目标；评分与 stats；确定性/ID 稳定。

### C4. 词库扩充（`backend/lexicon_seed.py`，独立 agent）
- **目标总量约 920–1000 条**（原 393 全部保留且旧 ID 不变；新词追加在各列表末尾）。建议：emotion 150→约 360（13 个情感标签均 ≥26 条；**悲伤、愤怒各 ≥34 条**，重点补全双字情绪词）；action 116→约 260（6 个身体部位各 ≥40 条）；modality 58→约 130（神态/语气/心理分别 ≥42）；scene 69→约 140（天气/时间/空间/自然/氛围各 ≥26）；另加约 30–45 个三字词（ABB/AA 等，分布到合适类别）；**单字词加约 16–22 个**（仅安全的独立叹词/语气词/拟声词，如 嗯/啊/哦/唉/咦/哼/嘿/呵/哟/喂/嗨/嘘/哇/呜/呃/唔/噢/喔，及少量拟声 砰/咚/啪/哗/轰/嗖；入 modality·语气 或 scene·氛围，sentiment=neutral，wordClass 取合理值）。**双字词占新增条目 ≥80%**；四字词不新增或仅极少。不得加入单字常用动词/形容词/名词（笑/怕/看/走…）以免误报。
- 每个新条目必须：符合 `validate_lexicon` 约束；`word` 仅汉字（2–4 字，叹词/拟声可为 1 字）；同 (word, category) 不重复（与旧条目及新条目都不重复）；emotion 的 sentiment 与既有 13 标签倾向一致（喜悦/爱意/期待/平静=positive；愤怒/悲伤/恐惧/厌恶/愧疚/焦虑=negative；惊讶/怅然/复杂=neutral）；action 归 6 部位，词性以动词为主；modality 归 神态/语气/心理；scene 归天气/时间/空间/自然/氛围；语义准确、可用于小说审校、避免泛化功能词（的/了/是/有/在/和/就/不/也/都/很/我/你/他/她/它/这/那/个/们/着/过/吗/呢/吧/啊 等绝不入库；避免“看着/说着/想着”这类过泛搭配和会与常用词冲突的词面）。可复用现有条目风格与注释；把新增分节写清注释。
- 单字词匹配规则（同 engine agent 协作）：**`_Matcher` 对 len==1 的 entry 仅当相邻字符（若存在）不是汉字（或位于边界）时才算命中**，避免“笑”命中“笑话”；engine 负责实现并测试，lexicon 只需加入安全单字词。若最终 lexicon 含单字词而 engine 未实现该规则，lexicon agent 须立即消息 lead/engine。
- 交付：扩展后的 seed 文件 + 新 `backend/tests/test_lexicon_v2.py`（数量范围、旧 393 条仍在、min per tag、双字新增占比、无重复、枚举/字段合法、非汉字=0、新词条示例统计）。跑 `validate_lexicon` 与 `build_lexicon` 校验并附最终各类/标签/字数分布。

## V2-D. 存储/API（`backend/storage.py`, `server.py`, `tests/test_server.py`）
- `DEFAULT_*` 补 v2 默认；`validate_project`：旧 payload 缺新字段→补默认后合法；提供新字段时严格校验类型/范围（enabled/targets/repetition/rules.allowInformal；neutral 非 true 归一为 true；targets 整数 0–100；shareLimit 5–50 整数；countLimit 5–100 整数；allowInformal 必须 bool；错误给中文清晰的 422 消息）；`validate_lexicon` 维持/加强（新词库需通过 3000 上限与去重）。
- 保存/加载/重启持久化后新字段原样保留；`/api/check` 接收含新字段的 project（及旧字段兼容）；`/api/reports` 返回新报告字段（由引擎提供，无需额外序列化但需确认不丢）；`/api/export`、bootstrap、history 等回归。更新/新增 server tests：保存新字段往返、旧客户端/旧 state 兼容、非法新字段 422、check 得新字段、旧报告读取不崩。不要修改路由/端口/静态服务行为。

## V2-E. 工作台（`web/src/pages/Workbench.tsx` + `workbench.css`）
- 保留 v1 全部功能、视觉与自动保存；仅新增/调整如下：
  1. **03 词性占比要求**：插在「02 叙事要素配比」与「行文规矩」（编号顺延为 04）之间。三行：正面（positive，绿）、中性（neutral，金）、负面（negative，红），每行含名称、分值、`Switch`、`Range` 滑块；**中性 Switch 禁用且保持开启，带「始终开启」锁定标识**；正面/负面可关，关闭时该项滑块隐藏、显示「未启用」/目标归零，剩余启用项自动归一到 100（启用项各 ≥5、整数；仅中性启用时中性 100 且禁用滑块）；标题行显示「合计 100%」。默认 25/55/20。禁止出现总量 ≠100 或启用项为 0 的保存值。使用 `SENTIMENTS` 颜色/soft 变量与现有组件保持编辑感。
  2. **行文规矩**（原 03→04）末尾加「允许非正式表达」`Switch`（`rules.allowInformal`），说明文案：口语化、省略主语、语气词/口头禅与适度松散不视为失范；**开启后报告中的欧化句式只作风格提示、不计分**。仍在纯对话模式时可用。
  3. **05 用词复用**（放在行文规矩后）：两个子项各带 `Switch` + 滑条，启用时才显示滑条/输入：
     - 单类词频占比上限：switch=`repetition.shareEnabled`，`Range` 5–50（step1）+ 显示「{shareLimit}%」，默认 25；说明「同一个两字及以上词，在所属词性类别命中中的占比上限；类别命中不足 4 次不触发」。
     - 单词重复次数上限：switch=`repetition.countEnabled`，`Range` 5–100（step1）+ 数字 `input`（min5 max100，整数，失焦/回车归一夹紧）显示「{countLimit} 次」，默认 10；说明「两字及以上的词全文出现次数上限；超限时报告给出相近词替换建议」。滑条与数字同步。
  4. 编号/分区清晰，不要挤压原有内容；确保右侧面板滚动后所有开关、滑块可操作；键盘 focus-visible 保留。更新后的默认项目、切换、保存、刷新后状态保持；pureDialogue 暂存逻辑不得覆盖新字段。
- 完成后运行 `pnpm exec tsc -b`（或 lead 统一 build）确认无类型错误；消息 lead 交付摘要（新增区块、控件 aria/可见文本、截图或测试）。

## V2-F. 报告页（`web/src/pages/Report.tsx` + `report.css`）
- `SECTIONS` 插入 `report-language`（label「语言校验」，放在「配比对照」后、「角色与规则」前），并实现新组件（建议 `LanguageSection` + 子块）；编号顺延。总评、配比、角色、标签、正文、问题、AI 提示词原有功能全部保留，旧报告对象（缺新字段）必须经 `normalizeReport` 补安全默认、不崩溃。
- `report-language` 内容（可一个 section 内四个子块，带小标题/编号，风格与现有 SharesSection/ToneSection 一致）：
  1. **词性占比要求**：说明「按已启用情感倾向归一；中性始终计入」；三行 enabled 的 target vs actual、diff、count 与状态（通过/偏差/失衡色）；未启用行置灰标「未启用」，显示命中数；agg status + detail。数据 `report.sentimentCheck`。
  2. **用词复用**：两个面板——「单类词频占比（≤N%）」「单词重复次数（≤N 次）」；未启用显示「未启用」说明；启用显示 status/detail、scopes 概览（如 名词 21 次 · 动词 34 次 · 形容词 23 次 · 副词 0 次（不足 4 次不触发））；items 表格/卡片：词、词性/类别、次数、占比、是否超限、可替换词 chips；超限高亮；无超限时也展示 top 列表及「未超限」状态。`report.repetition.share/count`。
  3. **欧化句式校验**：五类 pattern 卡片/列表（长定语前置 / 的·得·地连用 / 当……时 / 万能动词+抽象名词 / ……之一）：名称、count、status、description、建议；有检出时列出 occurrences（段落号 + 引用高亮 + note，可折叠）；无检出显示绿色「未检出」；展示 `methodNote`（启发式、需人工复核）；`allowInformal` 开启时显示「已允许非正式表达 · 仅作提示，不计分」标识。数据 `report.europeanized`。
  4. **非正式表达**：allowed（已允许，宽容标识/文案）或 strict（未允许说明）；`note`、`features`（语气词/口头禅/省略号等计数+例子；为 0 可省略或显示「未检出明显口语特征」）、`suggestions` 列表。数据 `report.informal`。
  5. `languageChecks` 可做小汇总（或复用状态点）显示哪些语言项启用/通过/提醒，但不要与 `ruleChecks` 混在「角色与规则」里；原 RuleList/CastSection 保持原样。
- 总评/问题与建议/打印导出区域：新 issues（codes: sentiment_share / word_repeat_share / word_repeat_count / europeanized_*，severity error/warning/info）必须正常显示（若现有 IssuesSection 按 code 做 icon/分类，补 fallback）；打印模式/ReportDocument 包含新 section。确保 `normalizeReport` 对 `languageChecks/sentimentCheck/repetition/europeanized/informal` 缺失时补空/默认（旧报告能打开）；`score`、`stats` 显示新值；顶部 hero 摘要（如自动生成）不得假设旧字段存在。
- 验收：与真实 `/api/check` 返回联调，全页无 console error，无横向溢出（1440 与 1280；390 内部可滚但页面不溢出），所有新块可读、颜色符合设计令牌；与 lead QA 协作。

## V2-G. QA / 交付验收（lead + qa）
- 新 QA 脚本（`_qa/v2_*.mjs` 或 .py）使用隔离数据目录/端口；**不要动用户正在跑的实例或默认数据目录**（`%LOCALAPPDATA%\Zhangfa` 已有用户数据）。用 `--no-window --port 8796 --data-dir _qa\v2data` 启动内置/源码服务。
- 必须覆盖：工作台新控件交互（词性三开关/中性锁定/滑条合计 100；复用两个开关+滑条+次数数字；allowInformal）+ 刷新持久化；保存→审校→报告新 section 正确显示（默认 demo 无欧化、语言项 4 pass；改 allowInformal 后 report 中欧化提示为 info 且不扣分）；构造文本触发：正面/负面占比偏离、单类词频超限、次数超限、5 类欧化各命中；`allowInformal` on/off 对报告/评分/问题 severity 的影响；词库扩增后的搜索/分组/统计/增删改旧功能回归；历史、导出 Markdown/JSON、AI 提示词包含新内容；旧数据/旧报告兼容（可拷贝 v1 state 或构造缺字段）。
- 回归 v1 关键路径与无 console error；新截图（至少工作台全页、语言校验/词性占比、复用/欧化、词库统计更新、历史等）存 `_qa/shots/v2-*.png`；最终 build、打包、README 同步（功能、词库数量、测试数、截图、构建/版本说明）与最终 exe 验证由 lead 收口。
- Definition of Done：所有新功能可在 UI 配置并持久化；引擎/存储/前端测试通过；真实浏览器 QA 通过；新词库达标；README 更新；最终 `release\章法.exe` 能启动、能审校、报告/导出含新字段，旧数据可用；清理临时进程与数据但保留交付物与 QA 证据。
