"""章法 · 叙事要素审校引擎（纯标准库，无第三方依赖）。

对外接口（见 CONTRACT.md / V2_CONTRACT.md / V3_CONTRACT.md）：
    analyze(project, lexicon) -> Report dict（含 markdown 与 aiPrompt）
    build_ai_prompt(report, project) -> str
    build_markdown(report) -> str
    normalize_project(project) -> dict

分析口径摘要
------------
* 段落：按换行切分并去掉空行与首尾空白；段落偏移均相对各自段落文本。
* 对白：成对的 “…” / 「…」 / "…"（同段可多组，取最外层）；以及段首的
  「角色名：内容」冒号对白。
* 归属区：同一句中、紧邻引号之前的文字（prefix）与紧邻引号之后的文字
  （suffix；若同句还有下一组引号，则止于下一组引号前）。说话人取归属区中
  出现的配置角色名；优选紧跟在「名字 + 说话动词」结构里的名字，其次取
  prefix 中最先出现的名字，最后退到 suffix。
* 词库（v4.1）：7 类（情感 / 动作 / 神态表情 / 心理状态 / 外貌描写 / 场景 /
  比喻意象）× 7 词性（形容词 / 动词 / 名词 / 副词 / 量词 / 介词·方位词 / 拟声词）
  × 5 级极性；情感、心理、比喻意象不标极性。v4.1 清退全部场景代词后，内置
  词库「代词」0 条；「代词」仍保留在 8 类词性枚举中供自定义词条使用。
* 占比：段落被不重叠的 span 完整铺满。引号对白（含引号）是 dialogue；
  其余按 。！？!?；;，,、：: 切小句，按动作 / 神态或心理 / 场景词命中数最多者
  归类（并列按 动作 > 情态 > 场景；情感、外貌、意象落旁白），无命中归 narration。
  只统计已启用要素，按最大余数法取整，使已启用要素 actual 合计 100。
* 词性占比（v3）：只统计带极性的 4 类（动作 / 神态表情 / 外貌描写 / 场景）
  的三桶聚合（正面 / 中性 / 负面），按启用的桶归一，与 stats.sentiment 同源；
  ±5pp 内 pass、±12pp 内 warn、否则 fail。
* 角色与场景倾向（v3）：对上述 4 类带极性命中按「引号内 → 说话人；归属区 →
  说话人；旁白 scene → 连续段落场景片段；其余旁白 → 段落内最近角色名；无角色名
  → unattributed」归属；5 级计数汇总为三桶 actual 与目标比较，并给出主极性、
  倾向、来源、逐词上下文与语境敏感人工复核提示。
* 句式多样性（v3）：按说话人位置 + 归属区命中属性把每句对白归为句式 pattern，
  在 windowSize 滑窗内同一 pattern 超过 maxRepeat 即记违规（短文本按实际句数
  为窗口，<2 句不违规）；违规以 warning 级 sentence_diversity issue 提示。
* 言语行为（v3）：优先取归属区带 speechAct 的词条，其次按引号内标点 / 疑问词 /
  否定词推断，来源记 verb / punctuation / default。
* 用词复用（v2）：只统计长度 ≥2 的词条命中，按 (词, 类别) 分组；单类词频占比
  在词性类别命中 ≥4 次时才评估，share/count 严格大于上限才算超限。
* 欧化句式（v2 / v4.1）：五类启发式提醒，需人工复核、不替代语法分析；高置信度
  命中 1–4 处记 warn（提醒）、≥5 处记 fail，低置信度（当……时）仅 info、不计 fail；
  allowInformal 只把高置信度提示降为 info，不改变校验结论与得分。
* 加权评分：要素配比 35% + 角色检查 15% + 规则检查 40% + 语言校验 10%
  （缺项时按权重重新归一）：pass=100、warn=55（角色 warn 为 50）、fail=0；
  配比按偏差在 pass 区给满分，warn 区 100→55 线性衰减，fail 区继续衰减到 0。
"""

from __future__ import annotations

import math
import re
import uuid
from collections import Counter
from datetime import datetime
from typing import Any, Iterable, Sequence

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

ENGINE_NAME = "zhangfa-engine"
ENGINE_VERSION = "4.5.0"

ELEMENT_KEYS: tuple[str, ...] = ("dialogue", "narration", "action", "modality", "scene")
TOGGLE_KEYS: tuple[str, ...] = ("narration", "action", "modality", "scene")
CATEGORY_KEYS: tuple[str, ...] = (
    "emotion",
    "action",
    "expression",
    "psyche",
    "appearance",
    "scene",
    "imagery",
)

ELEMENT_LABELS: dict[str, str] = {
    "dialogue": "对话",
    "narration": "旁白",
    "action": "动作描写",
    "modality": "情态描写",
    "scene": "场景描写",
}
CATEGORY_LABELS: dict[str, str] = {
    "emotion": "情感",
    "action": "动作",
    "expression": "神态表情",
    "psyche": "心理状态",
    "appearance": "外貌描写",
    "scene": "场景",
    "imagery": "比喻/意象",
}
CATEGORY_FIELD: dict[str, str] = {
    "emotion": "emotionTag",
    "action": "bodyPart",
    "expression": "expressionRegion",
    "psyche": "psycheDimension",
    "appearance": "appearanceKind",
    "scene": "sceneKind",
    "imagery": "imageryKind",
}
POLARITY_KEYS: tuple[str, ...] = (
    "strong_positive",
    "weak_positive",
    "neutral",
    "weak_negative",
    "strong_negative",
)
POLARITY_LABELS: dict[str, str] = {
    "strong_positive": "强正面",
    "weak_positive": "弱正面",
    "neutral": "中性",
    "weak_negative": "弱负面",
    "strong_negative": "强负面",
}
NO_POLARITY_LABEL = "不标极性"
POLARITY_BUCKETS: dict[str, str] = {
    "strong_positive": "positive",
    "weak_positive": "positive",
    "neutral": "neutral",
    "weak_negative": "negative",
    "strong_negative": "negative",
}
BUCKET_KEYS: tuple[str, ...] = ("positive", "neutral", "negative")
BUCKET_LABELS: dict[str, str] = {"positive": "正面", "neutral": "中性", "negative": "负面"}
# 只有这 4 个类目带极性（参与词性占比、角色/场景倾向）；其余 3 类“类目定性”。
POLARITY_CATEGORIES: tuple[str, ...] = ("action", "expression", "appearance", "scene")
NON_POLARITY_CATEGORIES: tuple[str, ...] = ("emotion", "psyche", "imagery")
VALID_SPEECH_ACTS: tuple[str, ...] = ("疑问", "肯定", "否定", "感叹")
SPEECH_ACT_LABELS: dict[str, str] = {
    "疑问": "疑问",
    "肯定": "肯定",
    "否定": "否定",
    "感叹": "感叹",
}
SENTIMENT_LABELS: dict[str, str] = {"positive": "正面", "negative": "负面", "neutral": "中性"}
STATUS_LABELS: dict[str, str] = {"pass": "通过", "warn": "提醒", "fail": "未通过"}
SEVERITY_LABELS: dict[str, str] = {"error": "错误", "warning": "提醒", "info": "提示"}
SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}
RULE_LABELS: dict[str, str] = {
    "pure_dialogue": "纯对话模式",
    "name_tag": "角色名标注",
    "attach_action": "对白归属 · 动作",
    "attach_adjective": "对白归属 · 形容词",
}
VERDICT_LABELS: dict[str, str] = {
    "excellent": "优秀",
    "good": "良好",
    "needs_work": "待打磨",
    "off_track": "未达标",
}
VALID_SENTIMENTS = ("positive", "negative", "neutral")
VALID_WORD_CLASSES = ("动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词")
# v4.1（ENG-03）：内置词库清退全部场景代词后，在库词性为 7 类；「代词」仍在
# VALID_WORD_CLASSES 枚举内，供自定义词条校验与 UI 添加使用，但不计入内置口径。
BUILTIN_WORD_CLASSES = ("形容词", "动词", "名词", "副词", "量词", "介词/方位词", "拟声词")
BUILTIN_WORD_CLASS_LABELS = tuple(
    "介词·方位词" if word_class == "介词/方位词" else word_class for word_class in BUILTIN_WORD_CLASSES
)
DEFAULT_TITLE = "未命名"

DEFAULT_SHARES: dict[str, float] = {
    "dialogue": 55,
    "narration": 15,
    "action": 12,
    "modality": 8,
    "scene": 10,
}
DEFAULT_TOGGLES: dict[str, bool] = {"narration": True, "action": True, "modality": True, "scene": True}
DEFAULT_RULES: dict[str, Any] = {
    "pureDialogue": False,
    "nameTag": True,
    "namePosition": "before",
    "attachAction": True,
    "attachAdjective": True,
    "allowInformal": False,
}

SHARE_WEIGHT = 0.35
CHARACTER_WEIGHT = 0.15
RULE_WEIGHT = 0.40
LANGUAGE_WEIGHT = 0.10

# ---- v2 词性占比 / 用词复用 默认值 ------------------------------------------

SENTIMENT_ORDER: tuple[str, ...] = ("positive", "neutral", "negative")
SENTIMENT_TARGET_DEFAULTS: dict[str, int] = {"positive": 25, "neutral": 55, "negative": 20}
DEFAULT_SENTIMENT_REQUIREMENT: dict[str, Any] = {
    "enabled": {"positive": True, "neutral": True, "negative": True},
    "targets": {"positive": 25, "neutral": 55, "negative": 20},
}
DEFAULT_REPETITION: dict[str, Any] = {
    "shareEnabled": True,
    "shareLimit": 25,
    "countEnabled": True,
    "countLimit": 10,
}
REPETITION_SHARE_MIN, REPETITION_SHARE_MAX = 5, 50
REPETITION_COUNT_MIN, REPETITION_COUNT_MAX = 5, 100

# ---- v3 角色/场景倾向 + 句式多样性 默认值 -----------------------------------

DEFAULT_POLARITY_REQUIREMENT: dict[str, Any] = {
    "character": {
        "enabled": True,
        "targets": {"positive": 35, "neutral": 20, "negative": 45},
    },
    "scene": {
        "enabled": True,
        "targets": {"positive": 20, "neutral": 20, "negative": 60},
    },
}
DEFAULT_SENTENCE_DIVERSITY: dict[str, Any] = {
    "enabled": True,
    "windowSize": 5,
    "maxRepeat": 2,
}
DIVERSITY_WINDOW_MIN, DIVERSITY_WINDOW_MAX = 3, 20
DIVERSITY_REPEAT_MIN, DIVERSITY_REPEAT_MAX = 1, 10
DIVERSITY_ISSUE_LIMIT = 3
OPENING_ANCHOR_ORDER: tuple[str, ...] = ("character", "pronoun", "quoted", "other")
OPENING_ANCHOR_LABELS: dict[str, str] = {
    "character": "人物名开头",
    "pronoun": "人称代词开头",
    "quoted": "引号开头",
    "other": "其他开头",
}
OPENING_PERSON_PATTERN_KEY = "opening|person"
OPENING_PERSON_PATTERN_LABEL = "人物/代词开头式"
OPENING_QUOTE_CHARS = "“”\"「」『』‘’"
# 句首人称代词（含复数与「自己」「这/那」），按长度降序匹配，保证「我们」优先于「我」。
OPENING_PRONOUNS: tuple[str, ...] = tuple(
    sorted(
        ("我们", "你们", "他们", "她们", "它们", "咱们", "自己", "我", "你", "您", "他", "她", "它", "咱", "这", "那"),
        key=len,
        reverse=True,
    )
)
POLARITY_TOLERANCE_PASS = 5
POLARITY_TOLERANCE_WARN = 12
POLARITY_TOP_WORDS = 10

_POLARITY_POSITION_LABELS: dict[str, str] = {
    "before": "名前",
    "after": "话后",
    "both": "首尾夹注",
    "none": "独白",
}
_POLARITY_TENDENCY_LABELS: dict[str, dict[str, str]] = {
    "character": {
        "positive": "偏正面角色",
        "negative": "偏负面角色",
        "neutral": "中性角色",
        "none": "暂无倾向",
    },
    "scene": {
        "positive": "明亮场景",
        "negative": "压抑场景",
        "neutral": "中性场景",
        "none": "未着色场景",
    },
}
POLARITY_METHOD_NOTE = (
    "逐词 5 级极性（强正面 / 弱正面 / 中性 / 弱负面 / 强负面）先按三桶（正面 / 中性 / 负面）"
    "做最大余数法归一；角色与场景倾向基于带极性的 4 类词（动作 / 神态表情 / 外貌描写 / 场景），"
    "情感 / 心理状态 / 比喻意象不标极性、不参与。归属口径：① 引号内命中 → 说话人（无法确定"
    "说话人且句内无角色名 → unattributed）；② 对白归属区（该行 prefix + attr_suffix，与现有"
    " attribution 相同）的带极性命中 → 说话人，source=attribution；③ 其余旁白带极性命中："
    "scene 类不计角色，进入场景桶；非 scene 类若所在段落出现角色名 → 归给离命中位置最近的"
    "角色名（等距取前一个，source=narration），段落无任何角色名 → unattributed，不计入任何"
    "角色；④ 场景片段：把连续含 scene 类带极性命中的非引号段落合并为一个场景（中间夹着无"
    "场景命中段则断开），按出现顺序命名 场景 1..n，excerpt 取首段前约 40 字；引号内 scene "
    "命中按①归说话人（说话人存在时）不进场景，无说话人时进场景并记 dialogue；⑤ appearance "
    "按角色规则归属，不归场景；⑥ 目标为正/中/负三桶百分比，按角色逐项设定"
    "（character.polarityTargets，缺省沿用角色组目标），场景按场景组设定；"
    "角色有效启用 = 角色组总闸 && 角色 polarityEnabled，场景有效启用 = 场景组 enabled；"
    "未启用的角色 / 场景仍输出统计与倾向，但不判 fail/warn、不产生 issue、不计入整体判定；"
    "±5pp 内 pass、±12pp 内 warn、更远 fail；target>0 而 actual=0 的行 fail；totalHits=0 时"
    "整组按 pass 并在 detail 说明，不逐桶判 fail；组 / 角色 disabled 时不判 fail（仍输出统计）。"
    "语境敏感词仅按默认倾向自动统计，请人工复核；强/弱极性词在具体语境中可能反讽或活用。"
)
SENTENCE_DIVERSITY_METHOD_NOTE = (
    "句式分类只用现有对白字段、不依赖语义猜测：patternKey = namePosition + '|' + "
    "(attributionAction?'A':'') + (attributionAdjective?'J':'') + '|' + (hasSceneAttr?'S':'')，"
    "其中 attributionAction 表示归属区出现动作/神态命中，attributionAdjective 表示归属区出现"
    "形容词命中，hasSceneAttr 表示归属区含场景词命中。滑窗从第 0 句起每次后移 1 句："
    "窗口内同一 pattern 的对白数 > maxRepeat 记一条违规（同一窗口同一 pattern 仅一条）；"
    "windowSize 大于总句数时以实际总句数为唯一窗口（总句数 ≥2 且某 pattern 超过 maxRepeat "
    "仍违规），总句数 <2 不违规。句首锚点按每个非空段落的开头判定（人物名 > 人称代词 > 引号 > 其他），"
    "人物名或人称代词开头（character + pronoun）同属「人物/代词开头」，按段落顺序以同一 windowSize "
    "滑窗，窗口内人物/代词开头段数 > maxRepeat 记一条 opening 违规；quoted / other 不计入；"
    "非空段落数 <2 不违规。maxRepeat 归一为 min(maxRepeat, windowSize - 1)（windowSize 3–20，"
    "maxRepeat 至少 1），旧配置 3/3 会归一为 3/2。violations 先列全部 pattern 违规、再列全部 opening "
    "违规。句式与开头重复是节奏 / 写法单一的风格提醒，不是语法错误：status=fail 但 issue 级别为 "
    "warning，最多列 3 条；两类同时存在时至少各覆盖一条。统计为启发式，需结合场景与人物语气人工判断。"
)

_SENTIMENT_HINTS: dict[str, str] = {
    "positive": "若正面情绪偏少，可补写喜悦、期待、爱意、平静类词（如「笑意」「盼着」「暖意」），或把中性叙述改为带情绪的动作与神态；若偏多，可删减直白的情绪词，让场景与动作承担情绪。也可在工作台调整「词性占比要求」的目标。",
    "neutral": "若中性词偏少，可补足客观的动作、场景与语气描写；若偏多，可把部分中性叙述换成带情绪或判断的表述，让叙述更有温度。也可在工作台调整「词性占比要求」的目标。",
    "negative": "若负面情绪偏少，可在冲突处补写愤怒、悲伤、恐惧、焦虑类词；若偏多，可删减重复的负面情绪直陈，把留白交给动作与场景。也可在工作台调整「词性占比要求」的目标。",
}

# 内置常用近义词组（用于「用词复用」超限时的替换建议；只作为候选，不要求都在词库中）。
_SYNONYM_GROUPS: dict[str, tuple[str, ...]] = {
    "害怕": ("恐惧", "畏惧", "胆怯", "不安", "惶恐"),
    "委屈": ("心酸", "难过", "憋屈", "酸楚"),
    "觉得": ("认为", "感到", "以为", "觉着"),
    "非常": ("十分", "格外", "尤其", "特别"),
    "突然": ("忽然", "猛地", "骤然"),
    "慢慢": ("缓缓", "渐渐", "徐徐"),
    "但是": ("然而", "不过", "可是"),
    "例如": ("比如", "譬如", "诸如"),
    "灯塔": ("航标", "灯标", "塔灯"),
    "潮声": ("涛声", "潮音", "海浪声"),
    "看着": ("望着", "盯着", "注视"),
    "望着": ("看着", "盯着", "凝视"),
    "笑着": ("含笑", "抿嘴笑", "微笑道"),
    "说道": ("开口", "回应", "低声说"),
    "低语": ("呢喃", "耳语", "轻声说"),
    "沉默": ("无言", "默然", "不语"),
    "紧张": ("不安", "忐忑", "局促"),
    "开心": ("高兴", "愉快", "欢喜"),
    "难过": ("伤心", "难受", "失落"),
    "生气": ("恼火", "愤怒", "气恼"),
    "喜欢": ("喜爱", "中意", "偏爱"),
    "希望": ("盼望", "期盼", "指望"),
    "担心": ("忧虑", "挂念", "放心不下"),
    "声音": ("嗓音", "声响", "响动"),
    "目光": ("视线", "眼神", "眼光"),
    "缓缓": ("慢慢", "徐徐", "渐渐"),
    "轻轻": ("悄悄", "微微", "小心翼翼"),
    "心里": ("心中", "心底", "心间"),
    "终于": ("总算", "终究", "到底"),
}

METHOD_NOTE = (
    "占比按已启用要素的归属区覆盖字数归一化：引号（含引号）内的对白整段计为「对话」，其余文字按"
    "。！？!?；;，,、：: 切成小句，依动作 / 神态表情或心理状态 / 场景词命中数最多者归类"
    "（并列按动作→情态→场景；情感、外貌描写、比喻意象不单独归要素，落「旁白」），无命中归"
    "「旁白」；百分比用最大余数法取整，使已启用要素实测合计 100%。注意归属区覆盖字数（shares[].matchedChars）"
    "不等于词库命中字数：报告另列 hitWordChars 为 spans.marks 按字符去重后的真实命中字数（仅统计词库命中，"
    "同一字符只计一次，不含归属区里未命中的字）。"
    "词库采用 7 类（情感 / 动作 / 神态表情 / 心理状态 / 外貌描写 / 场景 / 比喻意象）、7 词性"
    "（形容词 / 动词 / 名词 / 副词 / 量词 / 介词·方位词 / 拟声词）与 5 级极性（强正面 / "
    "弱正面 / 中性 / 弱负面 / 强负面，区别于旧 3 级情感倾向）。词性占比只统计带极性的 4 类"
    "（动作 / 神态表情 / 外貌描写 / 场景），按已启用三桶（正面 / 中性 / 负面，中性始终计入）"
    "归一，与 stats.sentiment 同源；用词复用只统计长度 ≥2 的词条命中，按（词，类别）分组，"
    "单类词频占比仅在词性类别命中 ≥4 次时评估，占比与次数严格超过上限才算超限；欧化句式校验"
    "为启发式规则提醒，需人工复核，不替代语法分析：高置信度命中 1–4 处记提醒（warn）、"
    "≥5 处记未通过（fail），「当……时」只作低置信度提示（info）、不计入 fail 判定；开启"
    "「允许非正式表达」只把高置信度提示降为 info，不改变语言校验结论与得分。角色与场景倾向（5 级逐词 → 三桶 actual 与"
    "目标比较；目标按角色逐项设定、缺省沿用角色组目标，角色有效启用 = 角色组总闸 && 角色"
    " polarityEnabled；语境敏感词仅按默认倾向自动统计，请人工复核）、句式多样性（按说话人位置与"
    "归属区属性归类的 pattern 滑窗重复检测，并对非空段落句首按人物名 > 人称代词 > 引号 > 其他"
    " 判定锚点，人物名/代词开头按同一窗口单独检查；短文本按实际句数/段数为窗口；maxRepeat 归一"
    "为 min(maxRepeat, windowSize - 1)）与言语行为（归属区动词优先，其次按标点/疑问词/否定词"
    "推断）的口径详见对应 methodNote；句式多样性同一句式（或同一句首锚点）的多个违规窗口合并为一条"
    " issue，title/detail 注明窗口数、涉及句数/段数与单窗峰值，逐窗明细保留在 sentenceDiversity 的"
    " patternViolations / openingViolations；fail 以 warning 级 issue 提示，不视为硬伤；"
    "逐角色 / 场景目标、未启用组与句首锚点均保留了仅统计不判定的兼容路径。"
)

# ---- v2 欧化句式 / 非正式表达 -----------------------------------------------

EUROPEANIZED_PATTERN_KEYS: tuple[str, ...] = (
    "long_attributive",
    "de_chain",
    "dang_shi",
    "empty_verb",
    "zhi_yi",
)
EUROPEANIZED_PATTERNS: tuple[dict[str, str], ...] = (
    {
        "key": "long_attributive",
        "label": "长定语前置",
        "description": "“的”前定语超过约 14 个非空白字符、中心语又紧跟其后：修饰一层叠一层，读者要读到最后才知道说的是谁，是典型的欧化长句。",
        "suggestion": "把长定语拆成两三个短句，或改为主谓结构：先交代人物/事物，再补描写。如「那个站在码头尽头……的年轻人终于抬起了头」→「那个年轻人终于抬起了头。他站在码头尽头……」。",
    },
    {
        "key": "de_chain",
        "label": "的 / 得 / 地 连用",
        "description": "同一句里“的”出现 4 次及以上，或“的 / 地 / 得”相邻重复、混用；常见误用是状语后写“的”（应为“地”）、程度补语前写“的”（应为“得”）。",
        "suggestion": "按语法功能分清“的（定语）/ 地（状语）/ 得（补语）”；同句“的”过多时拆句，或删去可以省掉的修饰。",
    },
    {
        "key": "dang_shi",
        "label": "当……时",
        "description": "“当……时”的介词框架偏书面、欧化；中文里常可省略“当”，直接用“……时 / 在……的时候”。",
        "suggestion": "删去“当”，或改为“在……的时候 / ……时”；时间状语较长时放到句首，另起短句。",
    },
    {
        "key": "empty_verb",
        "label": "万能动词 + 抽象名词",
        "description": "“进行 / 作出 / 做出 / 给予 / 加以 / 予以 / 开展 / 实施 + 抽象名词”把动作名词化，读来空泛、拖沓。",
        "suggestion": "直接使用实义动词：如“进行分析”→“分析”、“作出决定”→“决定 / 定下”、“给予帮助”→“帮助”。",
    },
    {
        "key": "zhi_yi",
        "label": "……之一",
        "description": "“……之一”是英语 “one of the ...” 的直译腔；中文更常说“……中的一个”或“最……的……”。",
        "suggestion": "改为“……中的一个”，或调整语序为“最……的……之一 / ……中最……的”；「其中之一」可写作「其中有一个」。",
    },
)
EUROPEANIZED_METHOD_NOTE = (
    "欧化句式校验为启发式规则提醒：检测到的是可疑句式，需人工复核，不替代语法分析；"
    "段落/偏移可定位到原句（偏移相对该段 text），请结合语境决定是否改写。"
)
# 4.1.0（ENG-02/04）：五类启发式分两档置信度——
#   high：长定语前置 / 的·地·得 连用 / 万能动词 / ……之一 → 命中 1–4 处记 warn、≥5 处记 fail；
#   low ：当……时 → 只作低置信度风格提示，不计入 fail 判定、不计分。
# allowInformal 只影响提示的展示方式，不改变状态、判定线与得分。
EUROPEANIZED_LOW_CONFIDENCE_KEYS: tuple[str, ...] = ("dang_shi",)
EUROPEANIZED_LOW_CONFIDENCE_SUGGESTION = (
    "先人工复核：若语境确实偏书面，可删去“当”，或改为“在……的时候 / ……时”；自然的时间表达可保留。"
)

_EURO_BOUNDARY = set("，。！？；：、\n,.!?;:…—") | set("“”「」『』\"'（）()《》〈〉【】[]")

# 长定语：的 前定语长度 ≥14 个非空白字符；“的”后 1–6 个汉字作中心语。
_LONG_ATTR_CENTER_RE = re.compile("[\u4e00-\u9fff]{1,6}")
_LONG_ATTR_SKIP_PREV = ("目", "有", "似", "打")
_LONG_ATTR_SKIP_NEXT = ("的确", "的话", "的士")

# 的/地/得 连用
_DE_ADJACENT_RE = re.compile("(?:的的|的得|的地|得得|得的|得地|地地|地的|地得)")
_DE_SENTENCE_SPLIT_RE = re.compile("[。！？!?…\n]")
_DE_SENTENCE_RE = re.compile("[^。！？!?…\n]+[。！？!?…]?")
_DE_ADVERBS: tuple[str, ...] = (
    "小心翼翼", "慢慢", "轻轻", "悄悄", "默默", "静静", "匆匆", "缓缓", "偷偷", "狠狠",
    "紧紧", "牢牢", "微微", "淡淡", "冷冷", "细细", "远远", "渐渐", "纷纷", "连忙",
    "赶紧", "飞快", "迅速", "认真", "仔细",
)
_DE_EMOTIONS: tuple[str, ...] = (
    "高兴", "激动", "兴奋", "紧张", "害怕", "委屈", "难过", "开心", "快乐", "生气",
    "愤怒", "惊讶", "慌张",
)
_DE_ACTION_VERBS: tuple[str, ...] = (
    "点头", "摇头", "转身", "抬头", "低头", "说", "道", "问", "答", "喊", "叫", "笑", "哭",
    "看", "望", "走", "跑", "跳", "站", "坐",
)
_DE_COMPLEMENTS: tuple[str, ...] = (
    "喘不过气", "上气不接下气", "说不出", "不得了", "起来", "下去", "一样", "非常", "要命", "厉害",
    "很", "不行", "不成", "不住", "要死", "够呛", "过分", "离谱",
)
_DE_STATE_WORDS: tuple[str, ...] = (
    "高兴", "激动", "兴奋", "紧张", "害怕", "委屈", "难过", "开心", "快乐",
    "跑", "走", "跳", "笑", "哭", "说", "做", "写", "干", "忙", "累", "急", "气", "疼",
    "冷", "热", "红", "亮", "暗", "高", "快", "慢", "多", "少", "长", "短", "大", "小",
    "早", "晚", "好", "坏", "美", "丑", "重", "轻", "静", "乱",
)


def _alt_re(words: Sequence[str]) -> str:
    return "|".join(re.escape(word) for word in sorted(words, key=lambda w: (-len(w), words.index(w))))


# 4.1.0（ENG-02）：“的→地/得”只在后面确实接动作/状态谓词时才成立。
# “淡淡的香水味”“轻轻的脚步声”“微微的笑容”里的“的”是正常定语，不能误报。
# 单字“笑/哭”后接“容/声/意/脸…”时是名词（笑容、哭声），同样不算动作。
_DE_VERB_NEXT = (
    r"(?:笑(?!容|声|意|脸|颜|话|眯|窝|纹)|哭(?!声|腔|脸|泣)|"
    r"[看望盯瞥瞪瞟扫说问答喊叫走跑跳站坐躺蹲跪冲飞扑握抓拍推拉扯扔放拿提举伸缩退靠停想摸碰戳踢咬咽喘颤抖垂晃撇抿咧哼嗤叹皱转回抬低摇点关开按敲撕拆洗擦抹搂牵挽扶托捧端捏揉搓捂掩堵挡躲闪挪爬滚翻跃踏踩])"
)
_DE_ACTION_RE = re.compile(
    f"(?:{_alt_re([v for v in _DE_ACTION_VERBS if v not in ('笑', '哭')])}|笑(?!容|声|意|脸|颜|话|眯|窝|纹)|哭(?!声|腔|脸|泣))"
)

_DE_ADV_RE = re.compile(f"(?:{_alt_re(_DE_ADVERBS)})的(?={_DE_VERB_NEXT})")
_DE_EMOTION_ACTION_RE = re.compile(f"(?:{_alt_re(_DE_EMOTIONS)})的(?:{_DE_ACTION_RE.pattern})")
_DE_STATE_COMPLEMENT_RE = re.compile(f"(?:{_alt_re(_DE_STATE_WORDS)})的(?:{_alt_re(_DE_COMPLEMENTS)})")
# 4.1.0（ENG-02）：这些固定词里的“的”不算“的”字堆叠（“他的目的很明确”等）。
_DE_FIXED_WORDS: tuple[str, ...] = (
    "的的确确", "有的放矢", "无的放矢", "众矢之的", "一语中的",
    "有的人", "有的", "目的", "的确", "的士", "标的", "的哥", "打的",
)
_DE_FIXED_DE_RE = re.compile(_alt_re(_DE_FIXED_WORDS))

# 当……时（排除 当初/当时/当然 等固定词与 相当/应当 等误匹配）
_DANG_SHI_RE = re.compile(
    r"(?<![相适应当恰充担上妥稳理必敢勾])(?:每|正)?当"
    r"(?!初|然|时|天(?!气)|年|晚|真|下|中|心|作|做|众|面|班|值|务|即|场|日|月|周|夜|成|选|上|铺|其)"
    r"[^。！？!?；;\n]{2,32}?(?:之)?时(?!候)"
)

# 万能动词 + 抽象名词
_EMPTY_VERBS: tuple[str, ...] = ("进行", "作出", "做出", "给予", "加以", "予以", "开展", "实施")
_EMPTY_MEASURES: tuple[str, ...] = ("一项", "一个", "一次", "一场", "一番", "系列", "某种", "这种", "那种")
_EMPTY_NOUNS: tuple[str, ...] = (
    "工作", "活动", "分析", "检查", "研究", "评价", "处理", "调查", "总结", "安排", "计划",
    "决定", "判断", "回答", "解释", "说明", "回应", "贡献", "努力", "帮助", "支持", "照顾",
    "打击", "伤害", "处罚", "奖励", "补偿", "调整", "改进", "完善", "加强", "提高", "保证",
    "承诺", "批评", "表扬", "指示", "规定", "要求", "建议", "结论", "选择", "反应", "答复",
    "回复", "斗争", "改革", "建设", "管理", "监督", "教育", "训练", "治疗", "服务", "考虑",
    "讨论", "了解", "观察", "比较", "测试", "改造", "保护", "预防", "控制", "影响", "作用",
)
_EMPTY_VERB_RE = re.compile(
    f"(?:进行(?!曲)|{_alt_re([v for v in _EMPTY_VERBS if v != '进行'])})"
    f"(?:了|着|过)?(?:{_alt_re(_EMPTY_MEASURES)})?[\u4e00-\u9fff]{{0,4}}?(?:{_alt_re(_EMPTY_NOUNS)})"
)

# ……之一（排除 三分之一/十分之一/百分之一 等分数）
_ZHI_YI_FRACTION_RE = re.compile(r"^[零〇一二三四五六七八九十百千万亿两0-9]+分?$")
_ZHI_YI_FRACTION_TAIL_RE = re.compile(r"[零〇一二三四五六七八九十百千万亿两0-9]+分$")

# 非正式表达启发式
_INFORMAL_PARTICLES: tuple[str, ...] = tuple("啊呀吧呢嘛哦啦咯呐呗哈嗯唉咦哼嘿呵哟喂嗨嘘哇呜呃唔噢喔")
_INFORMAL_FILLERS: tuple[str, ...] = (
    "怎么说呢", "你懂吗", "说实话", "对吧", "然后", "就是", "那个", "这个", "其实", "反正",
)
_INFORMAL_FILLER_RE = re.compile(_alt_re(_INFORMAL_FILLERS))
_INFORMAL_PUNCT_RE = re.compile(r"…+|—+|\.{3,}")

# ---- 引号 / 标点 -----------------------------------------------------------

_QUOTE_OPEN = {"“": "”", "「": "」", "『": "』", "‘": "’"}
_QUOTE_CLOSE = {"”": "“", "」": "「", "』": "『", "’": "‘"}
_SENTENCE_ENDS = set("。！？!?…")
_CLAUSE_DELIMS = set("。！？!?；;，,、：:")
_TRAILING_CLOSERS = "”」』’\""

# ---- 说话动词 ---------------------------------------------------------------
# 用于判断「名字 + 说话动词」的归属线索（较宽）；纯对话模式允许的提示语只认
# 名字、基础说话动词与标点（较严，见 _PURE_SPEECH_VERBS）。

_SPEECH_VERBS: tuple[str, ...] = (
    "轻声说", "低声说", "冷冷地说", "淡淡道", "笑着说", "低声问道",
    "说道", "问道", "答道", "笑道", "喊道", "叫道", "回道", "应道", "叹道",
    "补充道", "解释道", "开口道", "低语道", "追问", "反问", "抢白",
    "开口", "回答", "回应", "低语", "补充", "解释", "嘀咕", "嘟囔", "呢喃",
    "感叹", "出声", "插嘴",
    "说", "道", "问", "答", "喊", "叫", "嚷", "吼", "念", "应",
)
_PURE_SPEECH_VERBS: tuple[str, ...] = (
    "说道", "问道", "答道", "笑道", "喊道", "叫道", "回道", "应道", "叹道",
    "补充道", "解释道", "开口道", "低语道", "追问", "反问",
    "开口", "回答", "回应", "低语", "补充", "解释", "嘀咕", "嘟囔", "呢喃",
    "感叹", "出声",
    "说", "道", "问", "答", "喊", "叫", "嚷", "吼", "念", "应",
)
_PURE_PUNCT = set("，。！？、；：,.!?;:…—–-·「」『』“”‘’\"'（）()《》〈〉【】[]/\\~～")

# ---- 提示语 / 建议文案 ------------------------------------------------------

_SHARE_LOW_HINT = {
    "dialogue": "对白偏少：可让人物围绕冲突直接开口，增加引号对白与一来一回的应答。",
    "narration": "旁白偏少：可适当补写交代时间、因果的叙述句，让事件脉络更清楚。",
    "action": "动作描写不足：可在说话人名字旁补具体动作（如攥紧、转身、低头），让动作落在身体上。",
    "modality": "情态描写不足：可在对白归属中加入神态、语气或心理词（如「嗓音沙哑」「迟疑」）。",
    "scene": "场景描写不足：可补写天气、光线、声音与地点细节（如雾气、潮声、石阶），让场景托住人物。",
}
_SHARE_HIGH_HINT = {
    "dialogue": "对白偏多：可把部分直白台词转为动作或叙述，压缩对白字数并补足其他要素。",
    "narration": "旁白偏多：可把交代性叙述融进对白或场景，让现场感更强。",
    "action": "动作描写偏多：可适当删减重复的肢体动作，把笔墨让给情态与场景。",
    "modality": "情态描写偏多：可删去部分重复的神态、语气修饰，让对白更利落。",
    "scene": "场景描写偏多：可压缩环境铺陈，把篇幅还给对白与人物动作。",
}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off", ""):
            return False
    return default


def _as_percent(value: Any, default: float) -> float:
    if _is_number(value):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return float(default)
        if math.isfinite(number):
            return round(max(0.0, min(100.0, number)), 2)
    return float(default)


def _as_clamped_int(value: Any, default: int, low: int, high: int) -> int:
    """宽松整数归一：数字/数字字符串 → 四舍五入后夹到 [low, high]；其余用默认值。"""
    if isinstance(value, bool) or value is None:
        return int(default)
    number: float | None = None
    if _is_number(value):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            number = None
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except (TypeError, ValueError, OverflowError):
            number = None
    if number is None or not math.isfinite(number):
        return int(default)
    return int(max(low, min(high, _round_half_up(number))))


def _is_han(ch: str) -> bool:
    """是否为汉字（含扩展 A / 兼容 / 扩展 B 基本区）。"""
    if not ch:
        return False
    code = ord(ch)
    return (
        0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
        or 0x20000 <= code <= 0x2EBEF
    )


def _round_half_up(value: float) -> int:
    return int(math.floor(float(value) + 0.5))


def _non_ws_len(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _clip(text: str, limit: int = 88) -> str:
    compact = " ".join(str(text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Project / Lexicon 规范化
# ---------------------------------------------------------------------------


def _normalize_sentiment_requirement(raw: Any) -> dict:
    """词性占比要求归一：中性恒开；启用项目标最大余数归一 100，未启用项归 0。"""
    data = raw if isinstance(raw, dict) else {}
    raw_enabled = data.get("enabled") if isinstance(data.get("enabled"), dict) else {}
    enabled = {
        "positive": _as_bool(raw_enabled.get("positive"), True),
        "neutral": True,
        "negative": _as_bool(raw_enabled.get("negative"), True),
    }
    raw_targets = data.get("targets") if isinstance(data.get("targets"), dict) else {}
    targets: dict[str, int] = {}
    for key in SENTIMENT_ORDER:
        default = SENTIMENT_TARGET_DEFAULTS[key]
        value = raw_targets.get(key, default)
        if isinstance(value, bool) or value is None:
            targets[key] = default
            continue
        targets[key] = _as_clamped_int(value, default, 0, 100)
    active = {key: targets[key] for key in SENTIMENT_ORDER if enabled[key]}
    if sum(active.values()) <= 0:
        # 启用项目标全为 0 时均分 100（与 storage.validate_project 归一一致：
        # 三项 34/33/33、两项 50/50、仅中性 100）。
        active = {key: 1 for key in SENTIMENT_ORDER if enabled[key]}
    normalised = _largest_remainder({key: float(value) for key, value in active.items()}, 100)
    final_targets = {
        key: (int(normalised.get(key, 0)) if enabled[key] else 0) for key in SENTIMENT_ORDER
    }
    return {"enabled": enabled, "targets": final_targets}


def _normalize_repetition(raw: Any) -> dict:
    """用词复用要求归一：shareLimit 夹 5–50、countLimit 夹 5–100；缺省 25 / 10。"""
    data = raw if isinstance(raw, dict) else {}
    return {
        "shareEnabled": _as_bool(data.get("shareEnabled"), True),
        "shareLimit": _as_clamped_int(
            data.get("shareLimit"), 25, REPETITION_SHARE_MIN, REPETITION_SHARE_MAX
        ),
        "countEnabled": _as_bool(data.get("countEnabled"), True),
        "countLimit": _as_clamped_int(
            data.get("countLimit"), 10, REPETITION_COUNT_MIN, REPETITION_COUNT_MAX
        ),
    }


def _normalize_polarity_group(raw: Any, defaults: dict[str, int]) -> dict:
    """一组倾向目标归一：三桶 0–100，合计恒为 100（全 0 时按 1:1:1 均分）。"""
    data = raw if isinstance(raw, dict) else {}
    enabled = _as_bool(data.get("enabled"), True)
    raw_targets = data.get("targets") if isinstance(data.get("targets"), dict) else {}
    targets: dict[str, int] = {}
    for key in BUCKET_KEYS:
        default = defaults[key]
        value = raw_targets.get(key, default)
        if isinstance(value, bool) or value is None:
            targets[key] = default
            continue
        targets[key] = _as_clamped_int(value, default, 0, 100)
    active = {key: targets[key] for key in BUCKET_KEYS}
    if sum(active.values()) <= 0:
        active = {key: 1 for key in BUCKET_KEYS}
    normalised = _largest_remainder({key: float(value) for key, value in active.items()}, 100)
    return {
        "enabled": enabled,
        "targets": {key: int(normalised.get(key, 0)) for key in BUCKET_KEYS},
    }


def _normalize_polarity_requirement(raw: Any) -> dict:
    """角色 / 场景倾向要求归一；缺省 35/20/45（角色）、20/20/60（场景）。"""
    data = raw if isinstance(raw, dict) else {}
    return {
        "character": _normalize_polarity_group(
            data.get("character"), DEFAULT_POLARITY_REQUIREMENT["character"]["targets"]
        ),
        "scene": _normalize_polarity_group(
            data.get("scene"), DEFAULT_POLARITY_REQUIREMENT["scene"]["targets"]
        ),
    }


def _normalize_polarity_targets(raw: Any, defaults: dict[str, int]) -> dict[str, int]:
    """单个角色的三桶目标归一；缺省 / 非法值沿用角色组目标（合计恒为 100）。"""
    raw_targets = raw if isinstance(raw, dict) else {}
    return _normalize_polarity_group({"targets": raw_targets}, defaults)["targets"]


def _normalize_sentence_diversity(raw: Any) -> dict:
    """句式多样性要求归一：windowSize 3–20（默认 5）、maxRepeat 1–10（默认 2，且 ≤ 窗口）。"""
    data = raw if isinstance(raw, dict) else {}
    window = _as_clamped_int(
        data.get("windowSize"), 5, DIVERSITY_WINDOW_MIN, DIVERSITY_WINDOW_MAX
    )
    repeat = _as_clamped_int(
        data.get("maxRepeat"), 2, DIVERSITY_REPEAT_MIN, DIVERSITY_REPEAT_MAX
    )
    repeat = min(repeat, max(1, window - 1))
    return {
        "enabled": _as_bool(data.get("enabled"), True),
        "windowSize": window,
        "maxRepeat": repeat,
    }


def normalize_project(project: Any) -> dict:
    """把任意输入宽松地规范为 Project 结构；永不因脏数据抛异常。"""
    data = project if isinstance(project, dict) else {}

    def _text(key: str, limit: int) -> str:
        value = data.get(key)
        if isinstance(value, str):
            return value.strip()[:limit]
        if value is None:
            return ""
        return str(value).strip()[:limit]

    title = _text("title", 200)
    chapter = _text("chapterLabel", 200)

    raw_article = data.get("article")
    if isinstance(raw_article, str):
        article = raw_article
    elif raw_article is None:
        article = ""
    else:
        article = str(raw_article)

    polarity_requirement = _normalize_polarity_requirement(data.get("polarityRequirement"))
    default_character_targets = polarity_requirement["character"]["targets"]

    # characters
    raw_chars = data.get("characters")
    if not isinstance(raw_chars, (list, tuple)):
        raw_chars = []
    characters: list[dict] = []
    used_ids: set[str] = set()
    seen_names: set[str] = set()
    for item in list(raw_chars)[:50]:
        if isinstance(item, str):
            name = item.strip()
            raw_id = None
        elif isinstance(item, dict):
            raw_name = item.get("name")
            name = raw_name.strip() if isinstance(raw_name, str) else ""
            raw_id = item.get("id") if isinstance(item.get("id"), str) else None
        else:
            continue
        name = name[:40]
        if not name or name in seen_names:
            continue
        seen_names.add(name)
        if raw_id and raw_id.strip() and raw_id.strip() not in used_ids:
            char_id = raw_id.strip()
        else:
            index = len(characters) + 1
            char_id = f"char_{index}"
            while char_id in used_ids:
                index += 1
                char_id = f"char_{index}"
        used_ids.add(char_id)
        raw_polarity_enabled = item.get("polarityEnabled") if isinstance(item, dict) else None
        raw_polarity_targets = item.get("polarityTargets") if isinstance(item, dict) else None
        characters.append(
            {
                "id": char_id,
                "name": name,
                "polarityEnabled": _as_bool(raw_polarity_enabled, True),
                "polarityTargets": _normalize_polarity_targets(
                    raw_polarity_targets, default_character_targets
                ),
            }
        )

    # toggles
    raw_toggles = data.get("toggles")
    if not isinstance(raw_toggles, dict):
        raw_toggles = {}
    toggles = {key: _as_bool(raw_toggles.get(key), DEFAULT_TOGGLES[key]) for key in TOGGLE_KEYS}

    # shares
    raw_shares = data.get("shares")
    if not isinstance(raw_shares, dict):
        raw_shares = {}
    shares = {key: _as_percent(raw_shares.get(key), DEFAULT_SHARES[key]) for key in ELEMENT_KEYS}
    if sum(float(shares[key]) for key in ELEMENT_KEYS) <= 0:
        shares = {key: float(DEFAULT_SHARES[key]) for key in ELEMENT_KEYS}

    # rules
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, dict):
        raw_rules = {}
    position = raw_rules.get("namePosition", DEFAULT_RULES["namePosition"])
    if position not in ("before", "after"):
        position = DEFAULT_RULES["namePosition"]
    rules = {
        "pureDialogue": _as_bool(raw_rules.get("pureDialogue"), bool(DEFAULT_RULES["pureDialogue"])),
        "nameTag": _as_bool(raw_rules.get("nameTag"), bool(DEFAULT_RULES["nameTag"])),
        "namePosition": position,
        "attachAction": _as_bool(raw_rules.get("attachAction"), bool(DEFAULT_RULES["attachAction"])),
        "attachAdjective": _as_bool(raw_rules.get("attachAdjective"), bool(DEFAULT_RULES["attachAdjective"])),
        "allowInformal": _as_bool(raw_rules.get("allowInformal"), bool(DEFAULT_RULES["allowInformal"])),
    }
    raw_analysis = data.get("analysisOptions")
    if not isinstance(raw_analysis, dict):
        raw_analysis = {}
    analysis_options = {"contextAi": _as_bool(raw_analysis.get("contextAi"), False)}

    return {
        "title": title,
        "chapterLabel": chapter,
        "article": article,
        "characters": characters,
        "toggles": toggles,
        "shares": shares,
        "rules": rules,
        "sentimentRequirement": _normalize_sentiment_requirement(data.get("sentimentRequirement")),
        "repetition": _normalize_repetition(data.get("repetition")),
        "polarityRequirement": polarity_requirement,
        "sentenceDiversity": _normalize_sentence_diversity(data.get("sentenceDiversity")),
        "analysisOptions": analysis_options,
    }


_BODY_PART_MAP: dict[str, str] = {
    "手部": "手臂手部",
    "全身": "躯干",
    "发声": "头部",
}
_EXPRESSION_REGION_MAP: dict[str, str] = {"神态": "面部整体", "语气": "口唇"}
_SCENE_KIND_MAP: dict[str, str] = {
    "天气": "天象气候",
    "时间": "时间节律",
    "空间": "地理空间",
    "自然": "天象气候",
    "氛围": "氛围基调",
}
_WORD_CLASS_FALLBACK: dict[str, str] = {
    "emotion": "形容词",
    "action": "动词",
    "expression": "形容词",
    "psyche": "形容词",
    "appearance": "名词",
    "scene": "名词",
    "imagery": "名词",
}


def _sanitize_lexicon(lexicon: Any) -> list[dict]:
    """宽进严出：跳过非法词条，返回引擎内部使用的精简词表。

    同时接受 v3 词条与旧 v2 词条（modality / sentiment / 旧 tag 枚举自动迁移）；
    非极性类目（emotion / psyche / imagery）的 polarity 恒为 None。
    """
    if not isinstance(lexicon, (list, tuple)):
        return []
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for raw in lexicon:
        if not isinstance(raw, dict):
            continue
        word = raw.get("word")
        if not isinstance(word, str):
            continue
        word = word.strip()
        if not word:
            continue
        raw_category = raw.get("category")
        old_modality_kind = raw.get("modalityKind")
        if raw_category == "modality":
            # v2 → v3：心理类归 psyche，其余（神态 / 语气）归 expression。
            category = "psyche" if old_modality_kind == "心理" else "expression"
        else:
            category = raw_category
        if category not in CATEGORY_KEYS:
            continue
        key = (word, category)
        if key in seen:
            continue
        seen.add(key)
        word_class = raw.get("wordClass")
        if word_class not in VALID_WORD_CLASSES:
            word_class = _WORD_CLASS_FALLBACK[category]
        tag = raw.get(CATEGORY_FIELD[category])
        if not isinstance(tag, str) and raw_category == "modality":
            tag = old_modality_kind
        label = tag.strip() if isinstance(tag, str) else ""
        if not label:
            fallback = raw.get("label")
            label = fallback.strip() if isinstance(fallback, str) else ""
        # 旧 tag 枚举 → v3 枚举
        if raw_category == "modality" and label in ("神态", "语气", "心理"):
            label = "认知" if label == "心理" else _EXPRESSION_REGION_MAP.get(label, label)
        elif category == "action":
            label = _BODY_PART_MAP.get(label, label)
        elif category == "scene":
            label = _SCENE_KIND_MAP.get(label, label)

        raw_polarity = raw.get("polarity")
        if category in POLARITY_CATEGORIES:
            if raw_polarity in POLARITY_KEYS:
                polarity: str | None = raw_polarity
            else:
                # v2 sentiment 迁移：positive → 弱正面、negative → 弱负面、neutral → 中性。
                legacy = raw.get("sentiment")
                if legacy == "positive":
                    polarity = "weak_positive"
                elif legacy == "negative":
                    polarity = "weak_negative"
                else:
                    polarity = "neutral"
        else:
            polarity = None
        context_sensitive = bool(raw.get("contextSensitive")) and category in POLARITY_CATEGORIES
        context_positive = raw.get("contextPositive")
        context_negative = raw.get("contextNegative")
        context_positive = context_positive.strip()[:160] if isinstance(context_positive, str) else ""
        context_negative = context_negative.strip()[:160] if isinstance(context_negative, str) else ""
        speech_act = raw.get("speechAct")
        if speech_act not in VALID_SPEECH_ACTS:
            speech_act = None
        out.append(
            {
                "word": word,
                "category": category,
                "polarity": polarity,
                "polarityLabel": POLARITY_LABELS.get(polarity, NO_POLARITY_LABEL) if polarity else NO_POLARITY_LABEL,
                "wordClass": word_class,
                "label": label,
                "contextSensitive": context_sensitive,
                "contextPositive": context_positive,
                "contextNegative": context_negative,
                "speechAct": speech_act,
                "compositeAction": bool(raw.get("compositeAction")) and category == "action",
            }
        )
    # 长词优先；同长时按类别固定顺序、再按词面，保证结果确定。
    out.sort(key=lambda e: (-len(e["word"]), CATEGORY_KEYS.index(e["category"]), e["word"]))
    return out


class _Matcher:
    """基于首字分桶的贪心最长匹配（不依赖正则；对任意词面安全）。

    v2：``len(word) == 1`` 的单字词条只有在其相邻字符（若存在）都不是汉字时
    才命中（即位于文本/标点/空白边界），避免“笑”命中“笑话”。entry 已按词长
    降序排列，长词优先，不会被单字词截断。
    """

    def __init__(self, entries: Sequence[dict]) -> None:
        self._bucket: dict[str, list[dict]] = {}
        for entry in entries:
            self._bucket.setdefault(entry["word"][0], []).append(entry)

    def find(self, text: str) -> list[dict]:
        hits: list[dict] = []
        if not text:
            return hits
        i = 0
        n = len(text)
        bucket = self._bucket
        while i < n:
            candidates = bucket.get(text[i])
            if candidates:
                best: str | None = None
                for entry in candidates:
                    word = entry["word"]
                    if best is not None and len(word) < len(best):
                        break
                    if not text.startswith(word, i):
                        continue
                    if len(word) == 1:
                        if i > 0 and _is_han(text[i - 1]):
                            continue
                        if i + 1 < n and _is_han(text[i + 1]):
                            continue
                    if best is None:
                        best = word
                    if word != best:
                        continue
                    # 同一词面若同时登记在多个类别下，各 (word, category) 分别
                    # 记一次命中（C2：按 (word, category) 分组，不跨类别合并）。
                    hits.append(
                        {
                            "start": i,
                            "end": i + len(word),
                            "word": word,
                            "category": entry["category"],
                            "polarity": entry["polarity"],
                            "polarityLabel": entry["polarityLabel"],
                            "wordClass": entry["wordClass"],
                            "label": entry["label"],
                            "contextSensitive": entry["contextSensitive"],
                            "contextPositive": entry["contextPositive"],
                            "contextNegative": entry["contextNegative"],
                            "speechAct": entry["speechAct"],
                            "compositeAction": entry["compositeAction"],
                        }
                    )
                if best is not None:
                    i += len(best)
                    continue
            i += 1
        return hits


# ---------------------------------------------------------------------------
# 文本切分
# ---------------------------------------------------------------------------


def _split_paragraphs(article: str) -> list[str]:
    normalized = article.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs: list[str] = []
    for line in normalized.split("\n"):
        stripped = line.strip()
        if stripped:
            paragraphs.append(stripped)
    return paragraphs


def _is_apostrophe(text: str, index: int) -> bool:
    """‘’ 位于英文词内或词尾所有格（it’s、don’t、林夏’s）时视为撇号，不当作中文单引号。

    只有「后面紧跟 ASCII 字母/数字」且前面是字母的弯引号才按撇号跳过：
    - 右单引号 ’ 前面可以是英文或汉字（it’s、林夏’s）；
    - 左单引号 ‘ 只在前一个字符也是 ASCII 字母时才算词内撇号（don‘t），
      像「他说‘OK’」这种 ‘ 后接英文单词的开引号仍正常参与配对。
    """
    if text[index] not in "‘’":
        return False
    prev = text[index - 1] if index > 0 else ""
    nxt = text[index + 1] if index + 1 < len(text) else ""
    if not (nxt.isascii() and nxt.isalnum()):
        return False
    if text[index] == "’":
        return bool(prev) and prev.isalnum()
    return bool(prev) and prev.isascii() and prev.isalnum()


def _find_quote_pairs(text: str) -> list[tuple[int, int]]:
    """返回最外层成对引号 (open_index, close_index)，按出现顺序排列。"""
    pairs: list[tuple[int, int]] = []
    stack: list[tuple[str, int]] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch == '"':
            if stack and stack[-1][0] == '"':
                _, start = stack.pop()
                if not stack:
                    pairs.append((start, i))
            else:
                prev = text[i - 1] if i > 0 else ""
                nxt = text[i + 1] if i + 1 < n else ""
                # 避免把英文撇号 / 词内直引号当作对白起点
                if not (prev.isascii() and prev.isalnum()) and nxt != "" and not nxt.isspace():
                    stack.append(('"', i))
            i += 1
            continue
        if ch in _QUOTE_OPEN:
            if ch in "‘’" and _is_apostrophe(text, i):
                i += 1
                continue
            stack.append((ch, i))
            i += 1
            continue
        if ch in _QUOTE_CLOSE:
            if ch in "‘’" and _is_apostrophe(text, i):
                i += 1
                continue
            want = _QUOTE_CLOSE[ch]
            if stack and stack[-1][0] == want:
                _, start = stack.pop()
                if not stack:
                    pairs.append((start, i))
            i += 1
            continue
        i += 1
    return pairs


def _split_sentences(text: str, pairs: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """按引号外的句末标点切句；引号内的句号不单独切句（便于引号后归属）。"""
    spans: list[tuple[int, int]] = []
    if not text:
        return spans
    qstart = {start: end for start, end in pairs}
    n = len(text)
    start = 0
    i = 0
    while i < n:
        if i in qstart:
            i = qstart[i] + 1
            continue
        ch = text[i]
        if ch in _SENTENCE_ENDS:
            j = i + 1
            while j < n and (text[j] in _SENTENCE_ENDS or text[j] in _TRAILING_CLOSERS):
                j += 1
            if text[start:j].strip():
                spans.append((start, j))
            start = j
            i = j
            continue
        i += 1
    if start < n and text[start:].strip():
        spans.append((start, n))
    return spans


def _split_clauses(text: str) -> list[tuple[int, int]]:
    """把一段引号外文字切成小句；标点跟在前一小句尾部。"""
    out: list[tuple[int, int]] = []
    start = 0
    for i, ch in enumerate(text):
        if ch in _CLAUSE_DELIMS:
            out.append((start, i + 1))
            start = i + 1
    if start < len(text):
        out.append((start, len(text)))
    return out


def _classify_clause(hits: Sequence[dict]) -> str:
    counts = {"action": 0, "modality": 0, "scene": 0}
    for hit in hits:
        category = hit.get("category")
        if category == "action":
            counts["action"] += 1
        elif category in ("expression", "psyche"):
            counts["modality"] += 1
        elif category == "scene":
            counts["scene"] += 1
        # emotion / appearance / imagery 不单独归要素（落 narration 计数）。
    best = ""
    best_count = 0
    for category in ("action", "modality", "scene"):  # 并列优先：动作 > 情态 > 场景
        if counts[category] > best_count:
            best = category
            best_count = counts[category]
    return best or "narration"


def _find_occurrences(text: str, names: Sequence[str]) -> list[tuple[int, str]]:
    """在 text 中查找配置角色名（长名优先、不重叠）。"""
    ordered = sorted({n for n in names if n}, key=len, reverse=True)
    out: list[tuple[int, str]] = []
    if not ordered:
        return out
    i = 0
    n = len(text)
    while i < n:
        for name in ordered:
            if text.startswith(name, i):
                out.append((i, name))
                i += len(name)
                break
        else:
            i += 1
    return out


# ---- 说话人归属：对象位 / 小句主语 -------------------------------------------
# 名字前若出现这些“指向对象”的标记（且中间不跨标点），该名字是动作或言语的
# 对象（如「林夏对周予说」「林夏看着周予说」），不能当作说话人。单字
# 「看/望/盯」不在此列，避免把「看见林夏说」里作主语的林夏误判成对象。
_OBJECT_BEFORE_RE = re.compile(
    r"(?:"
    r"走到|走近|走向|来到|凑近|靠近|面向|对着|冲着|朝着|向着|"
    r"看向|望向|转向|瞥向|瞪向|扫向|指向|"
    r"看着|望着|盯着|瞪着|瞟着|瞥着|打量着|端详着|凝视着|注视着|"
    r"看了看|望了望|打量|端详|凝视|注视|"
    r"瞥了|瞪了|扫了|瞟了|看了|望了|盯了|"
    r"拉住|握住|扶住|抱住|搂住|挽着|牵着|拉着|握着|扶着|抱着|"
    r"拍了拍|推了推|碰了碰|戳了戳|拉了拉|扯了扯|"
    r"拍了|推了|碰了|戳了|拉了|扯了|拽了|"
    r"叫住|喊住|拦住|拦下|拽住|扯住|"
    r"告诉|嘱咐|叮嘱|吩咐|"
    r"对|向|朝|冲|跟|给|问|喊|叫"
    r")"
    r"[^，。！？；：、,.!?;:\s“”「」『』\"']{0,8}$"
)

# 小句没有出现人名时，若以这些代词/指代开头，说明主语是“她/他/大家…”这类
# 无法消解到具体角色的成分：宁可标记未归属，也不强行归给最近的人名。
_SUBJECT_PRONOUN_STARTS: tuple[str, ...] = (
    "她", "他", "它", "我", "你", "您", "咱",
    "这", "那", "大家", "自己", "别人", "别的", "别处", "彼此", "对方",
    "谁", "什么", "怎么", "怎样", "如何", "有人", "无人", "各自", "一切",
    "众人", "双方", "其中", "其他", "其余",
)

# 小句里是否出现“说话”动作。裸「道」不计（「知道/难道」会误命中），其余
# 说话动词要求后面是标点/空白/常见助词，避免「说明」「问路」之类误判。
_CLAUSE_SPEECH_RE = re.compile(
    r"(?:"
    + "|".join(
        sorted((re.escape(v) for v in _SPEECH_VERBS if v != "道"), key=len, reverse=True)
    )
    + r")(?=$|[，。！？；：、,.!?;:\s”」』着了])"
)


def _is_object_position(seq: str, pos: int) -> bool:
    """seq[pos:] 处的名字是否处在“对/看着/走向…”引导的对象位置。"""
    window = seq[max(0, pos - 16) : pos]
    cut = 0
    for i, ch in enumerate(window):
        if ch in _CLAUSE_DELIMS:
            cut = i + 1
    return bool(_OBJECT_BEFORE_RE.search(window[cut:]))


def _owned_speech(seq: str, pos: int, name: str, names: Sequence[str]) -> bool:
    """判断 seq[pos:] 处的名字是否在 16 字内接一个属于自己的说话动词。

    「林夏看着周予说」「林夏对周予说」里，周予处在对象位，可以跳过继续
    找说话动词；若中间出现的是另一个作主语的人名，则不归当前名字。
    """
    j = pos + len(name)
    limit = min(len(seq), j + 16)
    others = [n for n in names if n and n != name]
    while j < limit:
        skipped = False
        for other in others:
            if seq.startswith(other, j):
                if _is_object_position(seq, j):
                    j += len(other)
                    skipped = True
                    break
                return False
        if skipped:
            continue
        for verb in _SPEECH_VERBS:
            if seq.startswith(verb, j):
                return True
        if seq[j] in "，、：: \t\u3000":
            j += 1
            continue
        j += 1
    return False


def _clause_owner(
    clause: str, names: Sequence[str], default: str | None
) -> tuple[str | None, bool]:
    """判断小句主语：返回 (归属角色或 None, 是否出现显式主语)。

    - 小句里有作主语的人名 → 该角色；
    - 只有代词/指代开头 → 显式主语但无法消解（None）；
    - 没有主语 → 继承上一小句的 owner（default）。
    """
    for pos, name in _find_occurrences(clause, names):
        if not _is_object_position(clause, pos):
            return name, True
    head = clause.lstrip(" \t\u3000，、；：:。！？!?")
    if head and head.startswith(_SUBJECT_PRONOUN_STARTS):
        return None, True
    return default, False


def _suffix_clause_owners(
    suffix: str, names: Sequence[str]
) -> list[tuple[int, int, str | None, bool]]:
    """按小句主语切分引号后的归属文字：返回 (a, b, owner, explicit)。"""
    out: list[tuple[int, int, str | None, bool]] = []
    prev: str | None = None
    for a, b in _split_clauses(suffix):
        owner, explicit = _clause_owner(suffix[a:b], names, prev)
        out.append((a, b, owner, explicit))
        if explicit or owner is not None:
            prev = owner
    return out


def _speaker_from_suffix(suffix: str, names: Sequence[str]) -> str | None:
    """从引号后的归属描写推说话人：先看含说话动词的小句主语，再看显式人名。

    「“你好。”她低声说，周予没有回头。」里含说话动词的小句主语是“她”，
    无法消解 → 返回 None，而不是把后文出现的人名周予当说话人。
    """
    clauses = _suffix_clause_owners(suffix, names)
    for a, b, owner, _explicit in clauses:
        probe = suffix[a:b].replace("知道", "").replace("难道", "")
        if _CLAUSE_SPEECH_RE.search(probe):
            return owner
    for _a, _b, owner, explicit in clauses:
        if explicit and owner is not None:
            return owner
    return None


def _pick_speaker(prefix: str, suffix: str, names: Sequence[str]) -> str | None:
    """推断一句对白的说话人：引号前的名字优先，其次才看引号后的归属。

    同段连续多句对白（如 ``林夏说：“A。”周予说：“B。”``）里，两句之间的
    「周予说：」既在上一句的 suffix、又是下一句的 prefix。此时必须让 prefix
    优先，否则上一句会被下一句的说话人抢走。

    判断名字是否在说话时，先剔除「对/看着/走向…」引导的对象位：“林夏对
    周予说”“林夏看着周予说”里的周予是听者，说话人是林夏。
    """
    if not names:
        return None
    pre = [
        (pos, name)
        for pos, name in _find_occurrences(prefix, names)
        if not _is_object_position(prefix, pos)
    ]
    pre_owners = [
        (len(prefix) - (pos + len(name)), pos, name)
        for pos, name in pre
        if _owned_speech(prefix, pos, name, names)
    ]
    if pre_owners:
        pre_owners.sort(key=lambda item: (item[0], item[1]))
        return pre_owners[0][2]
    if pre:
        return pre[0][1]
    return _speaker_from_suffix(suffix, names)


def _detect_colon_dialogue(text: str, names: Sequence[str]) -> dict | None:
    """段首「角色名：内容」冒号对白（只在整段没有引号对白时启用）。"""
    if not names:
        return None
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        if not text.startswith(name):
            continue
        j = len(name)
        while j < len(text) and text[j] in " \t\u3000":
            j += 1
        if j < len(text) and text[j] in "：:":
            k = j + 1
            while k < len(text) and text[k] in " \t\u3000":
                k += 1
            content = text[k:].strip()
            if content:
                return {"name": name, "content_start": k, "content": content}
    return None


# ---------------------------------------------------------------------------
# 纯对话模式文案检查
# ---------------------------------------------------------------------------


def _pure_violations(chunk: str, names: Sequence[str], verbs: Sequence[str]) -> list[tuple[int, int]]:
    """返回 chunk 中不属于「角色名 / 说话动词 / 标点 / 空白」的连续文字片段。"""
    tokens = sorted({t for t in list(names) + list(verbs) if t}, key=len, reverse=True)
    violations: list[tuple[int, int]] = []
    n = len(chunk)
    i = 0
    while i < n:
        ch = chunk[i]
        if ch.isspace() or ch in _PURE_PUNCT:
            i += 1
            continue
        matched = False
        for token in tokens:
            if chunk.startswith(token, i):
                i += len(token)
                matched = True
                break
        if matched:
            continue
        j = i + 1
        while j < n:
            c = chunk[j]
            if c.isspace() or c in _PURE_PUNCT:
                break
            if any(chunk.startswith(token, j) for token in tokens):
                break
            j += 1
        violations.append((i, j))
        i = j
    return violations


# ---------------------------------------------------------------------------
# 配比 / 取整
# ---------------------------------------------------------------------------


def _largest_remainder(weights: dict[str, float], total: int = 100) -> dict[str, int]:
    """按最大余数法把 total 个百分点分给 weights 中的键，结果合计恰为 total。"""
    result = {key: 0 for key in weights}
    keys = [key for key, value in weights.items() if _is_number(value) and float(value) > 0]
    if not keys:
        return result
    weight_sum = sum(float(weights[key]) for key in keys)
    if weight_sum <= 0:
        return result
    raw = {key: float(weights[key]) / weight_sum * total for key in keys}
    for key in keys:
        result[key] = int(math.floor(raw[key] + 1e-9))
    remainder = total - sum(result[key] for key in keys)
    if remainder > 0:
        order = sorted(keys, key=lambda k: (-(raw[k] - math.floor(raw[k] + 1e-9)), list(weights).index(k)))
        for key in order[:remainder]:
            result[key] += 1
    return result


def _compute_targets(norm: dict, enabled: dict[str, bool]) -> dict[str, int]:
    """已启用要素的目标占比：非对话要素按配置归一，对话取余数。"""
    if not any(enabled[k] for k in TOGGLE_KEYS):
        return {"dialogue": 100, "narration": 0, "action": 0, "modality": 0, "scene": 0}
    shares = norm.get("shares", {})
    active_others = {
        key: max(0.0, min(100.0, float(shares.get(key, 0) or 0)))
        for key in TOGGLE_KEYS
        if enabled.get(key)
    }
    total_others = sum(active_others.values())
    weights: dict[str, float] = {}
    if total_others > 100.0:
        # 非对白目标超出 100：按比例压缩到 100，对话让出余数（0）。
        for key in ELEMENT_KEYS:
            if not enabled.get(key):
                continue
            weights[key] = 0.0 if key == "dialogue" else active_others[key] / total_others * 100.0
    else:
        for key in ELEMENT_KEYS:
            if not enabled.get(key):
                continue
            weights[key] = (100.0 - total_others) if key == "dialogue" else active_others[key]
    if sum(weights.values()) <= 0:
        weights = {key: (100.0 if key == "dialogue" else 0.0) for key in ELEMENT_KEYS if enabled.get(key)}
    targets = _largest_remainder(weights, 100)
    return {key: (int(targets.get(key, 0)) if enabled.get(key) else 0) for key in ELEMENT_KEYS}


def _element_score(actual: int, target: int, status: str) -> float:
    if status == "pass":
        return 100.0
    if target > 0 and actual == 0:
        return 0.0
    distance = abs(actual - target)
    if distance <= 5:
        return 100.0
    if distance <= 12:
        return 100.0 - (distance - 5) * 45.0 / 7.0
    return max(0.0, 55.0 - (distance - 12) * 2.5)


# ---------------------------------------------------------------------------
# V2：词性占比 / 用词复用 / 欧化句式 / 非正式表达
# ---------------------------------------------------------------------------


def _build_sentiment_check(sentiment_counts: dict[str, int], requirement: dict) -> dict:
    """C1 词性占比：按启用情感倾向归一（中性始终计入）。"""
    enabled = requirement.get("enabled") if isinstance(requirement.get("enabled"), dict) else {}
    targets = requirement.get("targets") if isinstance(requirement.get("targets"), dict) else {}
    counts = {key: int(sentiment_counts.get(key, 0) or 0) for key in SENTIMENT_ORDER}
    total_hits = sum(counts.values())
    active_keys = [key for key in SENTIMENT_ORDER if enabled.get(key)]
    counted_hits = sum(counts[key] for key in active_keys)
    if counted_hits > 0:
        actuals = _largest_remainder({key: float(counts[key]) for key in active_keys}, 100)
    else:
        actuals = {key: 0 for key in active_keys}

    rows: list[dict] = []
    worst = "pass"
    for key in SENTIMENT_ORDER:
        label = SENTIMENT_LABELS[key]
        count = counts[key]
        if not enabled.get(key):
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "enabled": False,
                    "target": 0,
                    "actual": 0,
                    "diff": 0,
                    "count": count,
                    "inside": True,
                    "status": "pass",
                    "note": f"未启用 · 命中 {count} 次",
                }
            )
            continue
        target = int(targets.get(key, 0) or 0)
        actual = int(actuals.get(key, 0))
        diff = actual - target
        inside = abs(diff) <= 5
        if target > 0 and actual == 0:
            status = "fail"
        elif abs(diff) <= 5:
            status = "pass"
        elif abs(diff) <= 12:
            status = "warn"
        else:
            status = "fail"
        if status == "fail":
            worst = "fail"
        elif status == "warn" and worst != "fail":
            worst = "warn"
        if counted_hits == 0:
            note = f"命中 0 次 · 暂无已启用命中（目标 {target}%）"
        else:
            note = f"命中 {count} 次 · 占已启用命中 {actual}%"
        rows.append(
            {
                "key": key,
                "label": label,
                "enabled": True,
                "target": target,
                "actual": actual,
                "diff": diff,
                "count": count,
                "inside": inside,
                "status": status,
                "note": note,
            }
        )

    parts = [
        f"{row['label']}词 目标 {row['target']}% / 实测 {row['actual']}%"
        for row in rows
        if row["enabled"]
    ]
    detail = "按已启用情感倾向归一（中性始终计入）：" + "、".join(parts) + "。"
    if counted_hits == 0:
        detail += "全文暂无词库命中，占比按 0 计。"
    return {
        "rows": rows,
        "countedHits": counted_hits,
        "totalHits": total_hits,
        "status": worst,
        "detail": detail,
    }


def _alternatives_for(
    word: str,
    category: str,
    word_class: str,
    polarity: str | None,
    label: str,
    entries: Sequence[dict],
    counts: dict[tuple[str, str], int],
) -> list[str]:
    """用词复用超限时的近义替换建议（内置词组优先，再用词库同 tag / 同词性补足）。"""
    out: list[str] = []
    used: set[str] = {word}

    def add(candidate: Any) -> None:
        text = str(candidate or "").strip()
        if len(text) < 2 or text in used or len(out) >= 5:
            return
        used.add(text)
        out.append(text)

    for candidate in _SYNONYM_GROUPS.get(word, ()):  # 内置常用近义词组
        add(candidate)
        if len(out) >= 5:
            break

    def scan(predicate) -> None:
        if len(out) >= 5:
            return
        candidates = [
            entry
            for entry in entries
            if len(entry["word"]) == 2 and entry["word"] != word and predicate(entry)
        ]
        candidates.sort(
            key=lambda entry: (
                -int(counts.get((entry["category"], entry["word"]), 0)),
                entry["word"],
            )
        )
        for entry in candidates:
            add(entry["word"])
            if len(out) >= 5:
                break

    # 同类别 + 同 tag + 同极性（5 级；非极性类目为 None）+ 同词性
    scan(
        lambda entry: entry["category"] == category
        and entry["label"] == label
        and entry["polarity"] == polarity
        and entry["wordClass"] == word_class
    )
    # 同类别 + 同词性（scene / action 等可放宽极性）
    scan(lambda entry: entry["category"] == category and entry["wordClass"] == word_class)
    # 同词性 + 同极性（跨类别兜底）
    scan(lambda entry: entry["wordClass"] == word_class and entry["polarity"] == polarity)
    # 同词性兜底
    scan(lambda entry: entry["wordClass"] == word_class)
    return out[:5]


def _build_repetition(
    tag_accum: dict[str, dict[str, dict]],
    tag_order: dict[tuple[str, str], int],
    requirement: dict,
    entries: Sequence[dict],
) -> tuple[dict, list[dict], list[dict]]:
    """C2 用词复用：只统计 len>=2 的词；返回 (repetition, 全部超限 share 项, 全部超限 count 项)。"""
    share_enabled = bool(requirement.get("shareEnabled"))
    share_limit = int(requirement.get("shareLimit", 25))
    count_enabled = bool(requirement.get("countEnabled"))
    count_limit = int(requirement.get("countLimit", 10))

    records: list[dict] = []
    for category in CATEGORY_KEYS:
        for word, item in tag_accum[category].items():
            records.append(
                {
                    "word": word,
                    "category": category,
                    "wordClass": item["wordClass"],
                    "polarity": item["polarity"],
                    "label": item["label"],
                    "count": int(item["count"]),
                    "order": int(tag_order.get((category, word), 0)),
                }
            )
    records.sort(key=lambda record: record["order"])
    counts = {(record["category"], record["word"]): record["count"] for record in records}
    long_records = [record for record in records if len(record["word"]) >= 2]

    def public_item(record: dict, **extra: Any) -> dict:
        item = {
            "word": record["word"],
            "category": record["category"],
            "wordClass": record["wordClass"],
            "count": record["count"],
        }
        item.update(extra)
        return item

    # ---- 单类词频占比 ------------------------------------------------------
    class_totals: dict[str, int] = {word_class: 0 for word_class in VALID_WORD_CLASSES}
    for record in long_records:
        class_totals[record["wordClass"]] += record["count"]
    scopes = [
        {
            "wordClass": word_class,
            "totalHits": int(class_totals[word_class]),
            "evaluated": class_totals[word_class] >= 4,
        }
        for word_class in VALID_WORD_CLASSES
    ]
    share_items: list[dict] = []
    for word_class in VALID_WORD_CLASSES:
        total = class_totals[word_class]
        if total < 4:
            continue
        group = [record for record in long_records if record["wordClass"] == word_class]
        shares = _largest_remainder(
            {str(index): float(record["count"]) for index, record in enumerate(group)}, 100
        )
        for index, record in enumerate(group):
            share = int(shares.get(str(index), 0))
            over = share > share_limit
            item = public_item(
                record,
                categoryHits=int(total),
                share=share,
                over=over,
                alternatives=(
                    _alternatives_for(
                        record["word"],
                        record["category"],
                        record["wordClass"],
                        record["polarity"],
                        record["label"],
                        entries,
                        counts,
                    )
                    if over
                    else []
                ),
            )
            item["_order"] = record["order"]
            share_items.append(item)
    share_items.sort(
        key=lambda item: (
            0 if item["over"] else 1,
            -item["share"],
            -item["count"],
            item["_order"],
        )
    )
    over_share_all = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in share_items
        if item["over"]
    ]
    share_public = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in share_items[:12]
    ]
    share_over_count = len(over_share_all)
    if not share_enabled:
        share_status = "pass"
        share_detail = f"单类词频占比上限 {share_limit}%：未启用。"
    elif not any(scope["evaluated"] for scope in scopes):
        share_status = "pass"
        class_brief = "、".join(
            f"{word_class} {class_totals[word_class]} 次" for word_class in BUILTIN_WORD_CLASSES
        )
        share_detail = (
            f"单类词频占比上限 {share_limit}%：各类命中均不足 4 次，未触发"
            f"（{class_brief}）。"
        )
    else:
        top = share_items[0]
        share_status = "warn" if share_over_count else "pass"
        share_detail = (
            f"单类词频占比上限 {share_limit}%：最高为「{CATEGORY_LABELS[top['category']]}·{top['word']}」"
            f"{top['share']}%（{top['count']}/{top['categoryHits']}，{top['wordClass']}）"
            + (f"，共 {share_over_count} 项超限。" if share_over_count else "，未超限。")
        )
    share_result = {
        "enabled": share_enabled,
        "limit": share_limit,
        "status": share_status,
        "items": share_public,
        "scopes": scopes,
        "detail": share_detail,
    }

    # ---- 单词重复次数 ------------------------------------------------------
    count_items: list[dict] = []
    for record in long_records:
        over = record["count"] > count_limit
        item = public_item(
            record,
            over=over,
            alternatives=(
                _alternatives_for(
                    record["word"],
                    record["category"],
                    record["wordClass"],
                    record["polarity"],
                    record["label"],
                    entries,
                    counts,
                )
                if over
                else []
            ),
        )
        item["_order"] = record["order"]
        count_items.append(item)
    count_items.sort(key=lambda item: (0 if item["over"] else 1, -item["count"], item["_order"]))
    over_count_all = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in count_items
        if item["over"]
    ]
    count_public = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in count_items[:12]
    ]
    over_count = len(over_count_all)
    if not count_enabled:
        count_status = "pass"
        count_detail = f"单词重复次数上限 {count_limit} 次：未启用。"
    elif not count_items:
        count_status = "pass"
        count_detail = f"单词重复次数上限 {count_limit} 次：未检出长度 ≥2 的词库命中。"
    else:
        top = count_items[0]
        count_status = "warn" if over_count else "pass"
        count_detail = (
            f"单词重复次数上限 {count_limit} 次：最高为「{CATEGORY_LABELS[top['category']]}·{top['word']}」"
            f"{top['count']} 次"
            + (f"，共 {over_count} 个词条超限。" if over_count else "，未超限。")
        )
    count_result = {
        "enabled": count_enabled,
        "limit": count_limit,
        "minWordLength": 2,
        "status": count_status,
        "items": count_public,
        "overCount": over_count,
        "detail": count_detail,
    }
    return {"share": share_result, "count": count_result}, over_share_all, over_count_all


def _scan_long_attributive(text: str) -> list[dict]:
    out: list[dict] = []
    for match in re.finditer("的", text):
        index = match.start()
        prev = text[index - 1] if index > 0 else ""
        following = text[index : index + 2]
        if prev in _LONG_ATTR_SKIP_PREV or following in _LONG_ATTR_SKIP_NEXT:
            continue
        center = _LONG_ATTR_CENTER_RE.match(text, index + 1)
        if not center:
            continue
        cursor = index - 1
        while cursor >= 0 and text[cursor] not in _EURO_BOUNDARY:
            cursor -= 1
        attr_len = _non_ws_len(text[cursor + 1 : index])
        if attr_len < 14:
            continue
        end = center.end()
        out.append(
            {
                "start": index,
                "end": end,
                "text": text[index:end],
                "note": f"“的”前定语约 {attr_len} 字，过长可拆成短句或改为主谓结构。",
            }
        )
    return out


def _scan_de_chain(text: str) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple[int, int]] = set()

    def add(start: int, end: int, note: str) -> None:
        if end <= start or (start, end) in seen:
            return
        seen.add((start, end))
        out.append({"start": start, "end": end, "text": text[start:end], "note": note})

    for match in _DE_ADJACENT_RE.finditer(text):
        pair = match.group(0)
        # 4.1.0（ENG-02）：“的的确确 / 目的的确”里的“的的”属固定搭配，不是重复。
        if pair == "的的" and text[match.start() : match.start() + 3] == "的的确":
            continue
        add(
            match.start(),
            match.end(),
            f"“{pair}”相邻，疑似“的 / 地 / 得”重复或混用：保留一个，并按其语法作用改为“的 / 地 / 得”。",
        )
    for sentence in _DE_SENTENCE_RE.finditer(text):
        value = sentence.group(0)
        # 4.1.0（ENG-02）：统计前先扣除固定词里的“的”（目的 / 有的 / 的确 / 的士 …），
        # 避免“他的目的……，他的目的……”这类正常句子被整句判成“的”字堆叠。
        fixed = sum(match.group(0).count("的") for match in _DE_FIXED_DE_RE.finditer(value))
        count = value.count("的") - fixed
        if count >= 4:
            add(
                sentence.start(),
                sentence.end(),
                f"同句出现 {count} 个“的”，建议拆句或删减修饰。",
            )
    for match in _DE_ADV_RE.finditer(text):
        fragment = match.group(0)
        add(match.start(), match.end(), f"“{fragment}”是状语修饰，后面的“的”应改为“地”。")
    for match in _DE_EMOTION_ACTION_RE.finditer(text):
        fragment = match.group(0)
        add(
            match.start(),
            match.end(),
            f"“{fragment}”中情绪/状态词修饰动作，后面的“的”应改为“地”。",
        )
    for match in _DE_STATE_COMPLEMENT_RE.finditer(text):
        fragment = match.group(0)
        add(
            match.start(),
            match.end(),
            f"“{fragment}”后接程度补语，前面的“的”应改为“得”。",
        )
    out.sort(key=lambda item: (item["start"], item["end"]))
    return out


def _scan_dang_shi(text: str) -> list[dict]:
    out: list[dict] = []
    for match in _DANG_SHI_RE.finditer(text):
        fragment = match.group(0)
        # 4.1.0（ENG-02/04）：以下都是自然中文，直接排除，不再算作欧化命中：
        #   “每当……时 / 正当……时”是自然的时间连接；“当……的时候”是口语常用框架；
        #   “当机立断”是成语。
        if fragment.startswith("每当") or fragment.startswith("正当"):
            continue
        if fragment.startswith("当机立断") or fragment.endswith("的时候") or "的时候" in fragment:
            continue
        note = "低置信度提示：“当……时”偏书面；若语境确实书面化，可删去“当”或改为“在……的时候 / ……时”。自然的时间表达可保留。"
        out.append(
            {"start": match.start(), "end": match.end(), "text": fragment, "note": note}
        )
    return out


def _scan_empty_verb(text: str) -> list[dict]:
    out: list[dict] = []
    nouns_by_len = sorted(_EMPTY_NOUNS, key=lambda word: (-len(word), _EMPTY_NOUNS.index(word)))
    for match in _EMPTY_VERB_RE.finditer(text):
        fragment = match.group(0)
        # 4.1.0（ENG-02）：“工作坊 / 工作室 / 工作台…”是场所名词，不是“进行 + 工作”。
        if (
            fragment.endswith("工作")
            and match.end() < len(text)
            and text[match.end()] in "坊室台面间站证餐服量组队"
        ):
            continue
        verb = next((v for v in _EMPTY_VERBS if fragment.startswith(v)), _EMPTY_VERBS[0])
        noun = next((n for n in nouns_by_len if fragment.endswith(n)), "")
        out.append(
            {
                "start": match.start(),
                "end": match.end(),
                "text": fragment,
                "note": f"“{fragment}”把动作名词化，建议直接换成实义动词（如“{verb}{noun}”→“{noun}”）。",
            }
        )
    return out


def _scan_zhi_yi(text: str) -> list[dict]:
    out: list[dict] = []
    cursor = 0
    while True:
        index = text.find("之一", cursor)
        if index < 0:
            break
        cursor = index + 2
        start = index
        count = 0
        while start > 0 and count < 12 and _is_han(text[start - 1]):
            start -= 1
            count += 1
        if count == 0:
            continue
        # 4.1.0（ENG-02）：三分之一 / 十分之一 / 百分之一 等分数不是“……之一”句式。
        if _ZHI_YI_FRACTION_RE.match(text[start:index]) or _ZHI_YI_FRACTION_TAIL_RE.search(text[start:index]):
            continue
        fragment = text[start : index + 2]
        out.append(
            {
                "start": start,
                "end": index + 2,
                "text": fragment,
                "note": "“……之一”偏欧化，可改为“……中的一个”，或调整语序（如“最……的”）。",
            }
        )
    return out


_EUROPEANIZED_SCANNERS = {
    "long_attributive": _scan_long_attributive,
    "de_chain": _scan_de_chain,
    "dang_shi": _scan_dang_shi,
    "empty_verb": _scan_empty_verb,
    "zhi_yi": _scan_zhi_yi,
}


def _build_europeanized(paragraphs: Sequence[str], allow_informal: bool) -> dict:
    """C3 欧化句式（4.1.0）：启发式风格校验，按高置信度命中数判定。

    - 高置信度（长定语 / 的·地·得 / 万能动词 / ……之一）命中 1–4 处 → 检查记为 warn（提醒）；
      命中 ≥5 处 → fail（未通过，保持原判定线）。
    - 低置信度（当……时）只作提示，永不计 fail。
    - allowInformal 只改变提示的展示方式（高置信度 issue 的 warning / info 与说明文字），
      不改变命中数、检查状态与得分。
    """
    patterns: list[dict] = []
    total = 0
    high_total = 0
    low_total = 0
    for spec in EUROPEANIZED_PATTERNS:
        key = spec["key"]
        scanner = _EUROPEANIZED_SCANNERS[key]
        low_confidence = key in EUROPEANIZED_LOW_CONFIDENCE_KEYS
        occurrences: list[dict] = []
        for p_idx, text in enumerate(paragraphs):
            for item in scanner(text):
                start = max(0, min(len(text), int(item["start"])))
                end = max(start, min(len(text), int(item["end"])))
                if end <= start:
                    continue
                occurrences.append(
                    {
                        "paragraphIndex": p_idx,
                        "start": start,
                        "end": end,
                        "text": text[start:end],
                        "note": item["note"],
                        "confidence": "low" if low_confidence else "high",
                    }
                )
        occurrences.sort(key=lambda item: (item["paragraphIndex"], item["start"], item["end"]))
        count = len(occurrences)
        high_count = 0 if low_confidence else count
        low_count = count if low_confidence else 0
        total += count
        high_total += high_count
        low_total += low_count
        patterns.append(
            {
                "key": key,
                "label": spec["label"],
                "description": spec["description"],
                "confidence": "low" if low_confidence else "high",
                "status": "warn" if high_count else "pass",
                "count": count,
                "highCount": high_count,
                "lowCount": low_count,
                "occurrences": occurrences,
                "suggestion": (
                    EUROPEANIZED_LOW_CONFIDENCE_SUGGESTION if low_confidence else spec["suggestion"]
                ),
            }
        )
    if total == 0:
        detail = "未检出五类欧化句式（启发式规则，仍需人工复核）。"
    else:
        parts = [f"{pattern['label']} {pattern['count']}" for pattern in patterns if pattern["count"] > 0]
        detail = f"检出 {total} 处：{'、'.join(parts)}"
        if low_total:
            detail += f"；其中低置信度提示 {low_total} 处，仅提示、不计分"
            if high_total == 0:
                detail += "，本次校验按通过处理"
        detail += "。"
        if high_total >= 5:
            detail += "高置信度命中 5 处及以上，本次校验记未通过。"
        if allow_informal:
            if high_total:
                detail += "当前已允许非正式表达：高置信度问题降为提示展示，不改变校验结论与得分。"
            else:
                detail += "当前已允许非正式表达：风格提示仅作展示，不改变校验结论。"
    status = "fail" if high_total >= 5 else ("warn" if high_total > 0 else "pass")
    return {
        "enabled": True,
        "penalized": high_total > 0,
        "allowInformal": allow_informal,
        "status": status,
        "total": total,
        "highTotal": high_total,
        "lowTotal": low_total,
        "patterns": patterns,
        "detail": detail,
        "methodNote": EUROPEANIZED_METHOD_NOTE,
    }


_INFORMAL_ALLOWED_NOTE = (
    "已允许非正式表达：口语化、省略主语、语气词 / 口头禅与适度松散的结构不视为失范；"
    "欧化句式仍按启发式规则提示（高置信度命中 1–4 处计提醒、≥5 处判未通过，低置信度仅提示）。"
    "对话要素、角色名标注、纯对话等硬性设置仍照常检查。"
)
_INFORMAL_STRICT_NOTE = (
    "当前按正式书面语口径检查：口语化、省略主语、语气词 / 口头禅与松散结构会被纳入风格提醒；"
    "若写轻小说 / 网文口语，可在工作台开启「允许非正式表达」，口语风格将只作提示、不计失范。"
)
_INFORMAL_SUGGESTIONS_ALLOWED: tuple[str, ...] = (
    "省略主语时，确保上句的主语可以明确追溯；场景或人物切换后第一次出现要写出名字。",
    "同一人物的口头禅不要连续依赖，连续对白中最多保留一两处，避免人物腔调单一。",
    "结构松散处用短段、断句或标点给读者换气；关键信息（谁、在哪、要做什么）先落地。",
    "语气词、省略号点到为止：一段内反复出现会削弱节奏，可在定稿时删去一半。",
)
_INFORMAL_SUGGESTIONS_STRICT: tuple[str, ...] = (
    "当前按正式书面语口径：若这是轻小说 / 网文口语，可在工作台开启「允许非正式表达」，口语风格将只作提示、不计失范。",
    "不开宽松口径时，尽量少用语气词、口头禅与省略号，把情绪落到动作、神态与具体台词上。",
    "长定语和“当……时”等书面套式可拆成短句；口语化内容改写后，仍要保证对话要素、角色名与纯对话设置通过。",
    "无论是否允许非正式表达，对话要素配比、角色名标注与纯对话等硬性设置都照常检查。",
)


def _quotes_balanced(fragment: str) -> bool:
    """粗检引号是否配平（小句级示例截取时避免半截引号）。"""
    if fragment.count('"') % 2:
        return False
    for opener, closer in _QUOTE_OPEN.items():
        if fragment.count(opener) != fragment.count(closer):
            return False
    return True


def _sentence_excerpt(text: str, position: int, limit: int = 26) -> str:
    """按句子 / 引号边界取包含 position 的示例（DOC-02：不截半句、不截断引号）。"""
    pairs = _find_quote_pairs(text)
    spans = _split_sentences(text, pairs)
    s, e = 0, len(text)
    for sp_s, sp_e in spans:
        if sp_s <= position < sp_e:
            s, e = sp_s, sp_e
            break
    sentence = text[s:e].strip()
    if not sentence:
        return ""
    if len(sentence) <= limit:
        return sentence
    # 命中落在引号内：优先保留整段引号（引号必闭合）；引号本身过长时在引号内截断并补闭合引号
    for q0, q1 in pairs:
        if s <= q0 <= position <= q1 < e:
            quoted = text[q0 : q1 + 1]
            if len(quoted) <= limit:
                return quoted
            inner = quoted[1:-1].strip()
            room = max(1, limit - 2)
            if len(inner) <= room:
                return quoted
            return quoted[0] + inner[: room - 1].rstrip() + "…" + quoted[-1]
    # 命中不在引号内：取包含命中的小句（保留句读）；小句引号不配平时退回整句截断
    rel = position - s
    for c_start, c_end in _split_clauses(sentence):
        if c_start <= rel < c_end:
            clause = sentence[c_start:c_end].strip()
            if clause and _quotes_balanced(clause):
                if len(clause) <= limit:
                    return clause
                return _clip(clause, limit)
            break
    return _clip(sentence, limit)


def _examples_from_positions(
    paragraphs: Sequence[str], positions: Sequence[tuple[int, int, int]], limit: int = 26
) -> list[str]:
    examples: list[str] = []
    for p_idx, start, end in positions:
        text = paragraphs[p_idx]
        snippet = _sentence_excerpt(text, start, limit)
        if snippet and snippet not in examples:
            examples.append(snippet)
        if len(examples) >= 2:
            break
    return examples


def _build_informal(paragraphs: Sequence[str], allow_informal: bool) -> dict:
    """非正式表达启发式统计：只作风格提示，不直接计入 languageChecks / 评分。"""
    particle_positions: list[tuple[int, int, int]] = []
    filler_positions: list[tuple[int, int, int]] = []
    punct_positions: list[tuple[int, int, int]] = []
    particles = set(_INFORMAL_PARTICLES)
    for p_idx, text in enumerate(paragraphs):
        for index, char in enumerate(text):
            if char in particles:
                particle_positions.append((p_idx, index, index + 1))
        for match in _INFORMAL_FILLER_RE.finditer(text):
            filler_positions.append((p_idx, match.start(), match.end()))
        for match in _INFORMAL_PUNCT_RE.finditer(text):
            punct_positions.append((p_idx, match.start(), match.end()))
    features = [
        {
            "key": "modal_particles",
            "label": "语气词 / 句末助词",
            "count": len(particle_positions),
            "examples": _examples_from_positions(paragraphs, particle_positions),
        },
        {
            "key": "filler_words",
            "label": "口头禅 / 填充语",
            "count": len(filler_positions),
            "examples": _examples_from_positions(paragraphs, filler_positions),
        },
        {
            "key": "ellipsis_dash",
            "label": "省略号 / 破折号",
            "count": len(punct_positions),
            "examples": _examples_from_positions(paragraphs, punct_positions),
        },
    ]
    if allow_informal:
        status = "allowed"
        note = _INFORMAL_ALLOWED_NOTE
        suggestions = list(_INFORMAL_SUGGESTIONS_ALLOWED)
    else:
        status = "strict"
        note = _INFORMAL_STRICT_NOTE
        suggestions = list(_INFORMAL_SUGGESTIONS_STRICT)
    return {
        "enabled": allow_informal,
        "status": status,
        "note": note,
        "features": features,
        "suggestions": suggestions,
    }


# ---------------------------------------------------------------------------
# v3：言语行为 / 句式多样性 / 角色与场景倾向
# ---------------------------------------------------------------------------

# 疑问：问号或疑问词；否定：常见否定字（启发式，仅对白口语语感分类，需人工复核）。
# 4.1.0（ENG-05）：先看标点（?？/!！）与句末语气词，再做疑问词/否定词面判断，并先剔除
# “什么也/谁也/怎么也/无论怎样/不错/别人/未来”等固定搭配，避免陈述句被误判。
_QUESTION_RE = re.compile(
    r"[?？]|是否|为何|怎么|难道|谁|哪里|哪儿|哪个|哪些|哪样|什么|多少|怎样|如何|"
    r"(?:吗|呢|么)(?![\u4e00-\u9fff])"
)
_CONCESSIVE_CLAUSE_RE = re.compile(r"(?:无论|不论|不管|任凭)[^，。！？；,.!?;…]*")
_FALSE_QUESTION_RE = re.compile(
    r"什么[也都]|谁[也都]|哪[里儿]?[也都]|怎么[也都]|怎样[也都]|如何[也都]|多少[也都]"
)
_NEGATION_RE = re.compile(r"[不没别未莫勿无]")
_FALSE_NEGATION_RE = re.compile(
    r"不错|别人|别的|别处|别样|别致|别具|特别|分别|告别|类别|差别|个别|性别|级别|识别|区别|辨别|"
    r"别离|别墅|别名|别称|别院|别馆|未来|未然|未央|未几|未卜|"
    r"无论|不论|不管|无比|无数|无疑|无奈|无辜|无愧|无穷|无尽|无双|无际|无垠|无形|无声|无聊|无知|"
    r"无能|无常|无赖|无妨|无关|无所谓|无意识|无忧无虑|无精打采|无动于衷|无可奈何|无所事事|"
    r"无边|无时无刻|无独有偶|无微不至|无影无踪|无缘无故|无拘无束|无穷无尽|无休无止|无依无靠|"
    r"无亲无故|无牵无挂|无缘|无影无形|无从|无需|无须|"
    r"莫名|莫大|莫非|莫过于|没准|没错|没奈何"
)


def _is_question_speech(text: str) -> bool:
    """疑问判断：先剔除让步/周遍性固定搭配，再看问号与疑问词。"""
    cleaned = _CONCESSIVE_CLAUSE_RE.sub("", text)
    cleaned = _FALSE_QUESTION_RE.sub("", cleaned)
    return bool(_QUESTION_RE.search(cleaned))


def _is_negation_speech(text: str) -> bool:
    """否定判断：先剔除“不错/别人/未来/无论”等含否定字的固定词。"""
    return bool(_NEGATION_RE.search(_FALSE_NEGATION_RE.sub("", text)))


def _resolve_speech_act(attr_hits: Sequence[dict], content: str) -> tuple[str, str]:
    """言语行为：归属区言语动词 → 标点/句末语气词 → 疑问词 → 感叹 → 否定 → 默认肯定。"""
    for hit in sorted(attr_hits, key=lambda item: (item["start"], item["end"])):
        act = hit.get("speechAct")
        if act in VALID_SPEECH_ACTS:
            return act, "verb"
    text = content or ""
    if _is_question_speech(text):
        return "疑问", "punctuation"
    if "!" in text or "！" in text:
        return "感叹", "punctuation"
    if _is_negation_speech(text):
        return "否定", "punctuation"
    return "肯定", "default"


def _pattern_key_and_label(
    name_position: str, attribution_action: bool, attribution_adjective: bool, has_scene_attr: bool
) -> tuple[str, str]:
    """句式 pattern：位置 + 归属区 A/J/S 标志；key 固定公式，label 供展示。"""
    pos = name_position if name_position in ("before", "after", "both", "none") else "none"
    key = (
        f"{pos}|{'A' if attribution_action else ''}{'J' if attribution_adjective else ''}"
        f"|{'S' if has_scene_attr else ''}"
    )
    base = _POLARITY_POSITION_LABELS[pos]
    attrs: list[str] = []
    if attribution_action:
        attrs.append("动作/神态")
    if attribution_adjective:
        attrs.append("形容词")
    if has_scene_attr:
        attrs.append("环境")
    if pos == "none" and not attrs:
        return key, "独白式"
    if attrs:
        return key, f"{base} · {'+'.join(attrs)}式"
    return key, f"{base} · 仅标名式"


def _polarity_buckets(counts: dict[str, int]) -> dict[str, int]:
    return {
        "positive": counts["strong_positive"] + counts["weak_positive"],
        "neutral": counts["neutral"],
        "negative": counts["weak_negative"] + counts["strong_negative"],
    }


def _polarity_tendency(buckets: dict[str, int]) -> str:
    """三桶计数最多者；并列按 正面 > 中性 > 负面；无命中为 none。"""
    if sum(buckets.values()) <= 0:
        return "none"
    best_key = BUCKET_KEYS[0]
    best_val = buckets[best_key]
    for key in BUCKET_KEYS[1:]:
        if buckets[key] > best_val:
            best_key = key
            best_val = buckets[key]
    return best_key


def _polarity_top_words(hit_list: Sequence[dict], limit: int = POLARITY_TOP_WORDS) -> list[dict]:
    """按 (word, category, polarity) 聚合，次数降序、同次按首次出现。"""
    agg: dict[tuple, dict] = {}
    for hit in hit_list:
        ident = (hit["word"], hit["category"], hit.get("polarity"))
        item = agg.get(ident)
        if item is None:
            category = hit["category"]
            item = {
                "word": hit["word"],
                "count": 0,
                "polarity": hit.get("polarity"),
                "polarityLabel": hit.get("polarityLabel") or NO_POLARITY_LABEL,
                "category": category,
                "categoryLabel": CATEGORY_LABELS.get(category, category),
                "wordClass": hit.get("wordClass", ""),
                "contextSensitive": False,
            }
            agg[ident] = item
        item["count"] += 1
        if hit.get("contextSensitive"):
            item["contextSensitive"] = True
            if hit.get("contextPositive") and "contextPositive" not in item:
                item["contextPositive"] = hit["contextPositive"]
            if hit.get("contextNegative") and "contextNegative" not in item:
                item["contextNegative"] = hit["contextNegative"]
    ranked = sorted(agg.values(), key=lambda entry: -entry["count"])
    return ranked[:limit]


def _nearest_name_in_span(
    text: str,
    span_start: int,
    span_end: int,
    hit_start: int,
    hit_end: int,
    names: Sequence[str],
) -> str | None:
    """在 [span_start, span_end) 内找离命中最近的角色名；等距取靠前的一个。"""
    best: str | None = None
    best_dist: int | None = None
    for offset, name in _find_occurrences(text[span_start:span_end], names):
        ns = span_start + offset
        ne = ns + len(name)
        if ne <= hit_start:
            dist = hit_start - ne
        elif ns >= hit_end:
            dist = ns - hit_end
        else:
            dist = 0
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best = name
    return best


def _build_polarity_profile(
    kind: str,
    key: str,
    name: str,
    enabled: bool,
    hit_list: Sequence[dict],
    target_raw: dict,
    paragraphs: Sequence[str],
    *,
    paragraph_indexes: Sequence[int] | None = None,
) -> dict:
    counts: dict[str, int] = {p: 0 for p in POLARITY_KEYS}
    for hit in hit_list:
        polarity = hit.get("polarity")
        if polarity in counts:
            counts[polarity] += 1
    total = sum(counts.values())
    buckets = _polarity_buckets(counts)
    target = {b: int(target_raw.get(b, 0) or 0) for b in BUCKET_KEYS}
    if total > 0:
        raw_actual = _largest_remainder({b: float(buckets[b]) for b in BUCKET_KEYS}, 100)
    else:
        raw_actual = {b: 0 for b in BUCKET_KEYS}
    actual = {b: int(raw_actual.get(b, 0)) for b in BUCKET_KEYS}
    diff = {b: actual[b] - target[b] for b in BUCKET_KEYS}

    rows: list[dict] = []
    for bucket in BUCKET_KEYS:
        if not enabled or total == 0:
            row_status = "pass"
        elif target[bucket] > 0 and actual[bucket] == 0:
            row_status = "fail"
        elif abs(diff[bucket]) <= POLARITY_TOLERANCE_PASS:
            row_status = "pass"
        elif abs(diff[bucket]) <= POLARITY_TOLERANCE_WARN:
            row_status = "warn"
        else:
            row_status = "fail"
        rows.append(
            {
                "key": bucket,
                "label": BUCKET_LABELS[bucket],
                "target": target[bucket],
                "actual": actual[bucket],
                "diff": diff[bucket],
                "count": buckets[bucket],
                "status": row_status,
            }
        )
    if not enabled or total == 0:
        status = "pass"
    elif any(row["status"] == "fail" for row in rows):
        status = "fail"
    elif any(row["status"] == "warn" for row in rows):
        status = "warn"
    else:
        status = "pass"

    dominant: str | None = None
    dominant_count = 0
    for polarity in POLARITY_KEYS:
        if counts[polarity] > dominant_count:
            dominant = polarity
            dominant_count = counts[polarity]
    tendency = _polarity_tendency(buckets) if total > 0 else "none"
    tendency_label = _POLARITY_TENDENCY_LABELS[kind][tendency]

    if paragraph_indexes is None:
        seen: list[int] = []
        for hit in hit_list:
            p_idx = int(hit.get("paragraphIndex", 0))
            if p_idx not in seen:
                seen.append(p_idx)
        paragraph_indexes = sorted(seen)
    idx_list = [int(i) for i in paragraph_indexes]
    excerpt = ""
    if idx_list and 0 <= idx_list[0] < len(paragraphs):
        excerpt = _clip(paragraphs[idx_list[0]], 40 if kind == "scene" else 88)

    source = {"dialogue": 0, "attribution": 0, "narration": 0}
    for hit in hit_list:
        src = hit.get("source")
        if src in source:
            source[src] += 1

    counts_text = " / ".join(f"{POLARITY_LABELS[p]} {counts[p]}" for p in POLARITY_KEYS)
    bucket_text = (
        f"正面 {actual['positive']}%（目标 {target['positive']}%）· "
        f"中性 {actual['neutral']}%（目标 {target['neutral']}%）· "
        f"负面 {actual['negative']}%（目标 {target['negative']}%）"
    )
    if kind == "character":
        if not enabled:
            detail = (
                f"该角色倾向判定未启用（仅保留统计，不计分）：共命中 {total} 处（{counts_text}）；"
                f"三桶实测 {bucket_text}；主极性「{POLARITY_LABELS[dominant] if dominant else '无'}」，"
                f"整体倾向：{tendency_label}。"
            )
        elif total == 0:
            detail = f"未检出归属于「{name}」的带极性词（动作 / 神态表情 / 外貌 / 场景），不参与三桶判定，按通过处理。"
        else:
            detail = (
                f"共命中 {total} 处（{counts_text}；来源：对白 {source['dialogue']} / 归属 {source['attribution']} / "
                f"旁白 {source['narration']}）；三桶归一：{bucket_text}；主极性「{POLARITY_LABELS[dominant] if dominant else '无'}」，"
                f"整体倾向：{tendency_label}。"
            )
    else:
        if not enabled:
            detail = (
                f"场景倾向检查未启用（仅保留统计，不计分）：本片段共命中 {total} 处（{counts_text}）；"
                f"三桶实测 {bucket_text}；主极性「{POLARITY_LABELS[dominant] if dominant else '无'}」，"
                f"整体倾向：{tendency_label}。"
            )
        elif total == 0:
            detail = "本场景片段未检出带极性的场景类词，按通过处理。"
        else:
            detail = (
                f"本场景片段（第 {'、'.join(str(i + 1) for i in idx_list)} 段）共 {total} 处场景类带极性词"
                f"（{counts_text}）；三桶归一：{bucket_text}；主极性「{POLARITY_LABELS[dominant] if dominant else '无'}」，"
                f"整体倾向：{tendency_label}。"
            )

    profile: dict[str, Any] = {
        "key": key,
        "kind": kind,
        "name": name,
        "enabled": bool(enabled),
        "totalHits": total,
        "counts": counts,
        "buckets": buckets,
        "actual": actual,
        "target": target,
        "diff": diff,
        "rows": rows,
        "dominant": dominant,
        "tendency": tendency,
        "tendencyLabel": tendency_label,
        "status": status,
        "topWords": _polarity_top_words(hit_list),
        "source": source,
        "paragraphIndexes": idx_list,
        "detail": detail,
    }
    if excerpt:
        profile["excerpt"] = excerpt
    return profile


def _build_polarity_check(
    paragraphs: Sequence[str],
    para_info: Sequence[dict],
    dialogue_lines: Sequence[dict],
    characters: Sequence[dict],
    requirement: dict,
) -> dict:
    """按契约归属算法把带极性命中归给角色 / 场景片段。"""
    char_req = requirement.get("character") or {}
    scene_req = requirement.get("scene") or {}
    char_enabled = bool(char_req.get("enabled", True))
    scene_enabled = bool(scene_req.get("enabled", True))
    char_targets = char_req.get("targets") or {}
    scene_targets = scene_req.get("targets") or {}
    names_tuple = tuple(c["name"] for c in characters)
    per_char: dict[str, list[dict]] = {name: [] for name in names_tuple}
    scene_para_hits: dict[int, list[dict]] = {}
    unattributed = 0

    lines_by_para: dict[int, list[dict]] = {}
    for line in dialogue_lines:
        lines_by_para.setdefault(int(line["paragraphIndex"]), []).append(line)

    for p_idx, info in enumerate(para_info):
        text = info["text"]
        lines = lines_by_para.get(p_idx, [])
        marks: list[dict] = []
        for span in info["spans"]:
            for mark in span["marks"]:
                if mark.get("polarity") in POLARITY_KEYS and mark.get("category") in POLARITY_CATEGORIES:
                    marks.append(mark)
        marks.sort(key=lambda m: (int(m["start"]), int(m["end"])))
        sentences: list[tuple[int, int]] | None = None

        for mark in marks:
            hs, he = int(mark["start"]), int(mark["end"])
            base_hit = {
                "word": mark["word"],
                "category": mark["category"],
                "polarity": mark["polarity"],
                "polarityLabel": mark.get("polarityLabel") or NO_POLARITY_LABEL,
                "wordClass": mark.get("wordClass", ""),
                "label": mark.get("label", ""),
                "contextSensitive": bool(mark.get("contextSensitive")),
                "contextPositive": mark.get("contextPositive", ""),
                "contextNegative": mark.get("contextNegative", ""),
                "paragraphIndex": p_idx,
            }

            # ① 引号 / 冒号对白内容 → 说话人；说话人未知且句内无角色名 → unattributed。
            in_content = None
            for line in lines:
                cs, ce = line.get("_contentSpan", (-1, -1))
                if cs <= hs and he <= ce:
                    in_content = line
                    break
            if in_content is not None:
                speaker = in_content.get("speaker")
                if speaker is None:
                    if sentences is None:
                        sentences = _split_sentences(text, info["pairs"])
                    s0, s1 = 0, len(text)
                    for a, b in sentences:
                        if a <= hs < b or (hs == a and he <= b):
                            s0, s1 = a, b
                            break
                    speaker = _nearest_name_in_span(text, s0, s1, hs, he, names_tuple)
                if speaker in per_char:
                    hit = dict(base_hit)
                    hit["source"] = "dialogue"
                    per_char[speaker].append(hit)
                elif mark["category"] == "scene":
                    hit = dict(base_hit)
                    hit["source"] = "dialogue"
                    scene_para_hits.setdefault(p_idx, []).append(hit)
                else:
                    unattributed += 1
                continue

            # ② 归属区（prefix + 引号后归属小句）→ 按小句主语归属，
            # source=attribution。主语是代词/未消解时（owner=None）不强行
            # 归给最近的人名：非场景词记未归属，场景词进场景桶。
            owner: str | None = None
            owner_zone = False
            for line in lines:
                for a, b, cowner in line.get("_clauseOwners", ()):
                    if hs < b and he > a:
                        owner = cowner
                        owner_zone = True
                        break
                if owner_zone:
                    break
            if not owner_zone:
                # 兼容无 _clauseOwners 的旧数据结构：整段归属区归说话人。
                for line in lines:
                    speaker = line.get("speaker")
                    if speaker not in per_char:
                        continue
                    for a, b in line.get("_attributionSpans", ()):
                        if hs < b and he > a:
                            owner = speaker
                            owner_zone = True
                            break
                    if owner_zone:
                        break
            if owner_zone:
                if owner in per_char:
                    hit = dict(base_hit)
                    hit["source"] = "attribution"
                    per_char[owner].append(hit)
                elif mark["category"] == "scene":
                    hit = dict(base_hit)
                    hit["source"] = "attribution"
                    scene_para_hits.setdefault(p_idx, []).append(hit)
                else:
                    unattributed += 1
                continue

            # ③ 旁白：scene 类不分给角色，进入场景桶；其余归段落内最近角色名。
            if mark["category"] == "scene":
                hit = dict(base_hit)
                hit["source"] = "narration"
                scene_para_hits.setdefault(p_idx, []).append(hit)
                continue
            nearest = _nearest_name_in_span(text, 0, len(text), hs, he, names_tuple)
            if nearest is not None:
                hit = dict(base_hit)
                hit["source"] = "narration"
                per_char[nearest].append(hit)
            else:
                unattributed += 1

    # 场景片段：连续含 scene 带极性命中的段落合并；无命中段落断开。
    scene_entries: list[tuple[list[int], list[dict]]] = []
    cur_idx: list[int] = []
    cur_hits: list[dict] = []
    for p_idx in sorted(scene_para_hits):
        if cur_idx and p_idx != cur_idx[-1] + 1:
            scene_entries.append((cur_idx, cur_hits))
            cur_idx, cur_hits = [], []
        cur_idx.append(p_idx)
        cur_hits.extend(scene_para_hits[p_idx])
    if cur_idx:
        scene_entries.append((cur_idx, cur_hits))

    character_profiles = []
    for c in characters:
        char_effective_enabled = bool(char_enabled and c.get("polarityEnabled", True))
        raw_char_targets = c.get("polarityTargets")
        if isinstance(raw_char_targets, dict):
            char_target = _normalize_polarity_targets(raw_char_targets, char_targets)
        else:
            char_target = char_targets
        character_profiles.append(
            _build_polarity_profile(
                "character",
                c["id"],
                c["name"],
                char_effective_enabled,
                per_char.get(c["name"], []),
                char_target,
                paragraphs,
            )
        )
    scene_profiles = [
        _build_polarity_profile(
            "scene",
            f"scene_{i}",
            f"场景 {i}",
            scene_enabled,
            hits,
            scene_targets,
            paragraphs,
            paragraph_indexes=idxs,
        )
        for i, (idxs, hits) in enumerate(scene_entries, 1)
    ]

    active_character_profiles = [p for p in character_profiles if p["enabled"]]
    character_enabled = bool(active_character_profiles)
    overall_enabled = bool(character_enabled or scene_enabled)

    if not overall_enabled:
        overall = "pass"
    else:
        statuses: list[str] = [p["status"] for p in active_character_profiles]
        if scene_enabled:
            statuses += [p["status"] for p in scene_profiles]
        if any(s == "fail" for s in statuses):
            overall = "fail"
        elif any(s == "warn" for s in statuses):
            overall = "warn"
        else:
            overall = "pass"

    def _character_text() -> str:
        total_chars = len(character_profiles)
        if not char_enabled:
            if not total_chars:
                return "角色：未配置角色（角色组未启用）"
            return f"角色 {total_chars} 位（组级开关关闭，全部未启用；仍保留统计）"
        if not total_chars:
            return "角色：未配置角色"
        if not active_character_profiles:
            return f"角色 {total_chars} 位（全部未启用；仅保留统计，不计分）"
        stat = {
            s: sum(1 for p in active_character_profiles if p["status"] == s)
            for s in ("pass", "warn", "fail")
        }
        disabled = total_chars - len(active_character_profiles)
        return (
            f"角色 {total_chars} 位（启用 {len(active_character_profiles)}：通过 {stat['pass']} / "
            f"提醒 {stat['warn']} / 未通过 {stat['fail']}；未启用 {disabled}）"
        )

    def _scene_text() -> str:
        if not scene_enabled:
            return "场景倾向未启用（仍保留统计）"
        if not scene_profiles:
            return "场景片段：未检出可分析的场景片段"
        stat = {s: sum(1 for p in scene_profiles if p["status"] == s) for s in ("pass", "warn", "fail")}
        return (
            f"场景片段 {len(scene_profiles)} 个：通过 {stat['pass']} / 提醒 {stat['warn']} / 未通过 {stat['fail']}"
        )

    detail = "；".join(
        [
            _character_text(),
            _scene_text(),
            f"未归属带极性词 {unattributed} 处（不计入任何角色）",
        ]
    )
    if overall_enabled:
        detail += f"。整体判定：{STATUS_LABELS[overall]}。"
    else:
        detail += "。角色与场景倾向均未启用，仅保留统计，不计分。"

    return {
        "enabled": overall_enabled,
        "status": overall,
        "characterEnabled": character_enabled,
        "sceneEnabled": scene_enabled,
        "characters": character_profiles,
        "scenes": scene_profiles,
        "unattributed": unattributed,
        "detail": detail,
        "methodNote": POLARITY_METHOD_NOTE,
    }


def _detect_opening_anchor(text: str, names: Sequence[str]) -> dict:
    """判定段落句首锚点：人物名 > 人称代词 > 引号 > 其他（取最长匹配）。"""
    stripped = text.strip()
    for name in sorted((n for n in names if n), key=len, reverse=True):
        if stripped.startswith(name):
            return {
                "openingAnchor": "character",
                "openingLabel": OPENING_ANCHOR_LABELS["character"],
                "openingWord": name,
            }
    for pronoun in OPENING_PRONOUNS:
        if stripped.startswith(pronoun):
            return {
                "openingAnchor": "pronoun",
                "openingLabel": OPENING_ANCHOR_LABELS["pronoun"],
                "openingWord": pronoun,
            }
    if stripped and stripped[0] in OPENING_QUOTE_CHARS:
        return {
            "openingAnchor": "quoted",
            "openingLabel": OPENING_ANCHOR_LABELS["quoted"],
            "openingWord": stripped[0],
        }
    return {
        "openingAnchor": "other",
        "openingLabel": OPENING_ANCHOR_LABELS["other"],
        "openingWord": stripped[:1],
    }


def _compute_opening_anchors(paragraphs: Sequence[str], names: Sequence[str] = ()) -> list[dict]:
    return [_detect_opening_anchor(text, names) for text in paragraphs]


def _index_ranges(indexes: Sequence[int]) -> str:
    """把 0-based 索引集合写成 1-based 区间文本，如「1–12」「2、4–6」。"""
    ordered = sorted({int(i) for i in indexes})
    if not ordered:
        return ""
    parts: list[str] = []
    start = prev = ordered[0]
    for value in ordered[1:]:
        if value == prev + 1:
            prev = value
            continue
        parts.append(str(start + 1) if start == prev else f"{start + 1}–{prev + 1}")
        start = prev = value
    parts.append(str(start + 1) if start == prev else f"{start + 1}–{prev + 1}")
    return "、".join(parts)


def _group_diversity_violations(violations: Sequence[dict]) -> list[dict]:
    """ENG-10：同一句式（或同一句首锚点）的多个滑窗违规合并为一组，对应一条 issue。"""
    groups: dict[tuple[str, str], dict] = {}
    for violation in violations:
        if not isinstance(violation, dict):
            continue
        is_opening = violation.get("kind") == "opening"
        key = ("opening", str(violation.get("anchor", "person"))) if is_opening else (
            "pattern",
            str(violation.get("patternKey", "")),
        )
        group = groups.get(key)
        if group is None:
            group = {
                "kind": "opening" if is_opening else "pattern",
                "patternKey": violation.get("patternKey", ""),
                "patternLabel": violation.get("patternLabel", ""),
                "anchor": violation.get("anchor"),
                "anchorLabel": violation.get("anchorLabel"),
                "windowSize": int(violation.get("windowSize", 0)),
                "limit": int(violation.get("limit", 0)),
                "windows": [],
                "windowCount": 0,
                "lineIndexes": [],
                "lineCount": 0,
                "maxCount": 0,
                "firstIndex": int(violation.get("startIndex", 0)),
                "lastIndex": int(violation.get("endIndex", 0)),
                "detail": "",
            }
            groups[key] = group
        group["windows"].append(violation)
        group["windowCount"] += 1
        group["maxCount"] = max(group["maxCount"], int(violation.get("count", 0)))
        group["firstIndex"] = min(group["firstIndex"], int(violation.get("startIndex", 0)))
        group["lastIndex"] = max(group["lastIndex"], int(violation.get("endIndex", 0)))
        group["lineIndexes"] = sorted(
            set(group["lineIndexes"]) | {int(i) for i in (violation.get("lineIndexes") or [])}
        )
    for group in groups.values():
        group["lineCount"] = len(group["lineIndexes"])
    return list(groups.values())


def _diversity_group_detail(group: dict) -> str:
    """合并组的 issue detail：保留首窗描述，补总窗口数 / 涉及句数 / 单窗峰值与逐窗摘要。"""
    first = group["windows"][0]
    kind = group["kind"]
    unit = "段" if kind == "opening" else "句"
    if kind == "opening":
        summary = (
            f"{group['windowSize']} 段滑窗内人物名/人称代词开头超过上限 {group['limit']} 次："
            f"共命中 {group['windowCount']} 个违规窗口，涉及第 {_index_ranges(group['lineIndexes'])} 段，"
            f"单窗最多出现 {group['maxCount']} 次。"
        )
        ref = "sentenceDiversity.openingViolations"
    else:
        summary = (
            f"{group['windowSize']} 句滑窗内同一句式超过上限 {group['limit']} 次："
            f"共命中 {group['windowCount']} 个违规窗口，涉及第 {_index_ranges(group['lineIndexes'])} 句对白，"
            f"单窗最多重复 {group['maxCount']} 次。"
        )
        ref = "sentenceDiversity.patternViolations"
    windows = [
        f"第 {int(w.get('startIndex', 0)) + 1}–{int(w.get('endIndex', 0)) + 1} {unit}（{int(w.get('count', 0))} 次）"
        for w in group["windows"]
    ]
    shown = "、".join(windows[:6])
    if len(windows) > 6:
        shown += f" 等 {len(windows)} 个窗口（完整明细见 {ref}）"
    return f"{first.get('detail', '')}{summary}逐窗：{shown}。"


def _build_sentence_diversity(
    dialogue_lines: Sequence[dict],
    requirement: dict,
    paragraphs: Sequence[str] = (),
    openings: Sequence[dict] | None = None,
    names: Sequence[str] = (),
) -> dict:
    """句式滑窗 + 句首锚点滑窗：各自逐窗口计数，超过 maxRepeat 记一条违规。"""
    enabled = bool(requirement.get("enabled", True))
    window = max(1, int(requirement.get("windowSize", 5)))
    limit = max(1, min(int(requirement.get("maxRepeat", 2)), max(1, window - 1)))
    total = len(dialogue_lines)
    paragraph_texts = [str(p) for p in paragraphs]
    if openings is None:
        opening_list = _compute_opening_anchors(paragraph_texts, names)
    else:
        opening_list = [dict(op) for op in openings]
        while len(opening_list) < len(paragraph_texts):
            opening_list.append(
                _detect_opening_anchor(paragraph_texts[len(opening_list)], names)
            )
    total_paragraphs = len(paragraph_texts)

    order: list[str] = []
    labels: dict[str, str] = {}
    counts: dict[str, int] = {}
    lines_by_pattern: dict[str, list[int]] = {}
    keys: list[str] = []
    lines_info: list[dict] = []
    for pos, line in enumerate(dialogue_lines):
        key = line.get("patternKey") or "none||"
        label = line.get("patternLabel") or key
        keys.append(key)
        if key not in counts:
            order.append(key)
            labels[key] = label
            counts[key] = 0
            lines_by_pattern[key] = []
        counts[key] += 1
        lines_by_pattern[key].append(pos)
        p_idx = int(line.get("paragraphIndex", 0))
        line_opening = (
            opening_list[p_idx]
            if 0 <= p_idx < len(opening_list)
            else {
                "openingAnchor": "other",
                "openingLabel": OPENING_ANCHOR_LABELS["other"],
                "openingWord": "",
            }
        )
        lines_info.append(
            {
                "index": pos,
                "lineNumber": pos + 1,
                "speaker": line.get("speaker"),
                "patternKey": key,
                "patternLabel": label,
                "openingAnchor": line_opening["openingAnchor"],
                "openingLabel": line_opening["openingLabel"],
                "openingWord": line_opening.get("openingWord", ""),
                "text": line.get("text", ""),
            }
        )
    patterns = [
        {"key": key, "label": labels[key], "count": counts[key], "lines": lines_by_pattern[key]} for key in order
    ]

    pattern_violations: list[dict] = []
    if enabled and total >= 2 and window >= 1:
        if total < window:
            spans = [(0, total - 1)]
        else:
            spans = [(start, start + window - 1) for start in range(0, total - window + 1)]
        for start, end in spans:
            seg_counts: dict[str, int] = {}
            for key in keys[start : end + 1]:
                seg_counts[key] = seg_counts.get(key, 0) + 1
            for key in order:
                count = seg_counts.get(key, 0)
                if count > limit:
                    line_indexes = [i for i in range(start, end + 1) if keys[i] == key]
                    actual_window = end - start + 1
                    pattern_violations.append(
                        {
                            "kind": "pattern",
                            "startIndex": start,
                            "endIndex": end,
                            "windowSize": actual_window,
                            "patternKey": key,
                            "patternLabel": labels[key],
                            "count": count,
                            "limit": limit,
                            "lineIndexes": line_indexes,
                            "detail": (
                                f"第 {start + 1}–{end + 1} 句（{actual_window} 句窗口）中"
                                f"「{labels[key]}」出现 {count} 次，超过上限 {limit} 次。"
                            ),
                        }
                    )

    # 句首锚点：统计始终保留；仅在启用且非空段落 ≥2 时按同一窗口规则判定。
    opening_stats: list[dict] = []
    for anchor_key in OPENING_ANCHOR_ORDER:
        anchor_indexes = [
            i for i, op in enumerate(opening_list) if op.get("openingAnchor") == anchor_key
        ]
        opening_stats.append(
            {
                "key": anchor_key,
                "label": OPENING_ANCHOR_LABELS[anchor_key],
                "count": len(anchor_indexes),
                "paragraphIndexes": anchor_indexes,
            }
        )
    opening_counts = {entry["key"]: entry["count"] for entry in opening_stats}
    person_opening_count = opening_counts.get("character", 0) + opening_counts.get("pronoun", 0)
    opening_violations: list[dict] = []
    if enabled and total_paragraphs >= 2:
        if total_paragraphs < window:
            opening_spans = [(0, total_paragraphs - 1)]
        else:
            opening_spans = [
                (start, start + window - 1) for start in range(0, total_paragraphs - window + 1)
            ]
        for start, end in opening_spans:
            person_indexes = [
                i
                for i in range(start, end + 1)
                if opening_list[i].get("openingAnchor") in ("character", "pronoun")
            ]
            count = len(person_indexes)
            if count > limit:
                actual_window = end - start + 1
                window_indexes = list(range(start, end + 1))
                opening_violations.append(
                    {
                        "kind": "opening",
                        "startIndex": start,
                        "endIndex": end,
                        "windowSize": actual_window,
                        "patternKey": OPENING_PERSON_PATTERN_KEY,
                        "patternLabel": OPENING_PERSON_PATTERN_LABEL,
                        "anchor": "person",
                        "anchorLabel": "人物/代词开头",
                        "count": count,
                        "limit": limit,
                        "lineIndexes": window_indexes,
                        "paragraphIndexes": window_indexes,
                        "detail": (
                            f"第 {start + 1}–{end + 1} 段（{actual_window} 段窗口）中"
                            f"人物名/人称代词开头出现 {count} 次，超过上限 {limit} 次。"
                        ),
                    }
                )

    violations = pattern_violations + opening_violations
    pattern_groups = _group_diversity_violations(pattern_violations)
    opening_groups = _group_diversity_violations(opening_violations)
    for group in pattern_groups + opening_groups:
        group["detail"] = _diversity_group_detail(group)

    if not enabled:
        status = "pass"
        detail = "句式多样性检查未启用（仍保留句式与句首锚点统计，不计分）。"
    else:
        status = "fail" if violations else "pass"
        if total == 0:
            pattern_text = "未检测到对白，无句式可分析"
        elif total < 2:
            pattern_text = "对白不足 2 句，不判定句式多样性"
        elif pattern_violations:
            prefix = (
                f"共 {total} 句对白、{len(patterns)} 种句式；对白不足 {window} 句，按实际 {total} 句为一个窗口检查，"
                if total < window
                else f"共 {total} 句对白、{len(patterns)} 种句式；{window} 句滑窗内同一句式超过 {limit} 次，"
            )
            pattern_text = (
                prefix
                + f"命中 {len(pattern_violations)} 个违规窗口，合并为 {len(pattern_groups)} 条问题"
                + f"（详见 issues，最多列 {DIVERSITY_ISSUE_LIMIT} 条）"
            )
        elif total < window:
            pattern_text = (
                f"共 {total} 句对白、{len(patterns)} 种句式；对白不足 {window} 句，按实际 {total} 句为一个窗口检查，"
                f"未发现同一句式超过 {limit} 次"
            )
        else:
            pattern_text = (
                f"共 {total} 句对白、{len(patterns)} 种句式；{window} 句窗口内同一句式均不超过 {limit} 次"
            )

        if total_paragraphs < 2:
            opening_text = (
                f"句首锚点：非空段落不足 2 段（共 {total_paragraphs} 段），不判定句首锚点重复"
            )
        else:
            if total_paragraphs < window:
                opening_prefix = (
                    f"句首锚点：{person_opening_count}/{total_paragraphs} 段以人物名或人称代词开头；"
                    f"段落不足 {window} 段，按实际 {total_paragraphs} 段为一个窗口检查，"
                )
            else:
                opening_prefix = (
                    f"句首锚点：{person_opening_count}/{total_paragraphs} 段以人物名或人称代词开头；"
                    f"{window} 段窗口内"
                )
            if opening_violations:
                opening_text = (
                    opening_prefix
                    + f"人物/代词开头超过 {limit} 次，命中 {len(opening_violations)} 个违规窗口，"
                    + f"合并为 {len(opening_groups)} 条问题"
                )
            else:
                opening_text = opening_prefix + f"人物/代词开头均不超过 {limit} 次"

        detail = f"{pattern_text}；{opening_text}。"

    return {
        "enabled": enabled,
        "windowSize": window,
        "maxRepeat": limit,
        "status": status,
        "totalLines": total,
        "totalParagraphs": total_paragraphs,
        "patternCount": len(patterns),
        "patterns": patterns,
        "lines": lines_info,
        "openingStats": opening_stats,
        "personOpeningCount": person_opening_count,
        "violations": violations,
        "patternViolations": pattern_violations,
        "openingViolations": opening_violations,
        "patternGroups": pattern_groups,
        "openingGroups": opening_groups,
        "detail": detail,
        "methodNote": SENTENCE_DIVERSITY_METHOD_NOTE,
    }


# ---------------------------------------------------------------------------
# 主分析
# ---------------------------------------------------------------------------


def analyze(project: Any, lexicon: Any, *, report_id: str | None = None, created_at: str | None = None) -> dict:
    """审校入口：分析项目与词库，返回完整 Report（dict）。"""
    from backend import facets as facets_module  # noqa: PLC0415 - 延迟导入，避免旧单文件运行方式下的循环依赖

    norm = normalize_project(project)
    article = norm["article"]
    if not article or not article.strip():
        raise ValueError("文章内容为空")

    entries = _sanitize_lexicon(lexicon)
    matcher = _Matcher(entries)
    names = [c["name"] for c in norm["characters"]]
    names_tuple = tuple(names)
    rules = norm["rules"]

    paragraphs = _split_paragraphs(article)
    openings = _compute_opening_anchors(paragraphs, names)
    total_chars = sum(_non_ws_len(p) for p in paragraphs)

    pure_mode = bool(rules["pureDialogue"])
    toggles = {key: (False if pure_mode else bool(norm["toggles"].get(key, True))) for key in TOGGLE_KEYS}
    enabled = {"dialogue": True, **toggles}

    # ---- 逐段分析：引号、句子、命中、span、对白 ---------------------------
    para_info: list[dict] = []
    dialogue_lines: list[dict] = []
    matched = {key: 0 for key in ELEMENT_KEYS}
    # ENG-09：词库真实命中字数（spans.marks 覆盖的字符，按要素去重，不含归属区里未命中的字）
    hit_positions: dict[str, set[tuple[int, int]]] = {key: set() for key in ELEMENT_KEYS}
    tag_accum: dict[str, dict[str, dict]] = {cat: {} for cat in CATEGORY_KEYS}
    tag_order: dict[tuple[str, str], int] = {}
    order_counter = 0

    for p_idx, text in enumerate(paragraphs):
        pairs = _find_quote_pairs(text)
        sentences = _split_sentences(text, pairs)
        hits = matcher.find(text)
        colon = _detect_colon_dialogue(text, names) if not pairs else None
        raw_spans: list[dict] = []  # {"start","end","kind"}
        para_dialogue: list[dict] = []
        p_marks: list[dict] = []

        for hit in hits:
            key = (hit["category"], hit["word"])
            if key not in tag_order:
                tag_order[key] = order_counter
                order_counter += 1
            bucket = tag_accum[hit["category"]]
            item = bucket.get(hit["word"])
            if item is None:
                item = {
                    "word": hit["word"],
                    "count": 0,
                    "polarity": hit["polarity"],
                    "polarityLabel": hit["polarityLabel"],
                    "contextSensitive": hit["contextSensitive"],
                    "contextPositive": hit["contextPositive"],
                    "contextNegative": hit["contextNegative"],
                    "speechAct": hit["speechAct"],
                    "wordClass": hit["wordClass"],
                    "category": hit["category"],
                    "label": hit["label"],
                }
                bucket[hit["word"]] = item
            item["count"] += 1

        if colon is not None:
            content_start = colon["content_start"]
            if content_start > 0:
                prefix_hits = matcher.find(text[:content_start])
                raw_spans.append({"start": 0, "end": content_start, "kind": _classify_clause(prefix_hits)})
            raw_spans.append({"start": content_start, "end": len(text), "kind": "dialogue"})
            prefix = text[:content_start]
            prefix_hits = matcher.find(prefix)
            speech_act, speech_source = _resolve_speech_act(prefix_hits, colon["content"])
            has_scene_attr = any(h["category"] == "scene" for h in prefix_hits)
            attr_action = any(h["category"] in ("action", "expression") for h in prefix_hits)
            attr_adjective = any(h["wordClass"] == "形容词" for h in prefix_hits)
            pattern_key, pattern_label = _pattern_key_and_label(
                "before", attr_action, attr_adjective, has_scene_attr
            )
            para_dialogue.append(
                {
                    "index": len(dialogue_lines) + len(para_dialogue),
                    "speaker": colon["name"],
                    "text": colon["content"],
                    "raw": text,
                    "paragraphIndex": p_idx,
                    "start": 0,
                    "end": len(text),
                    "namePosition": "before",
                    "attribution": prefix.strip(),
                    "attributionAction": attr_action,
                    "attributionAdjective": attr_adjective,
                    "speechAct": speech_act,
                    "speechActSource": speech_source,
                    "patternKey": pattern_key,
                    "patternLabel": pattern_label,
                    "_attributionSpans": [(0, content_start)] if content_start > 0 else [],
                    "_clauseOwners": [(0, content_start, colon["name"])] if content_start > 0 else [],
                    "_contentSpan": (content_start, len(text)),
                    "_hasSceneAttr": has_scene_attr,
                    "_excerpt": text,
                    "_issueStart": 0,
                    "_issueEnd": len(text),
                }
            )
        else:
            cursor = 0
            for q0, q1 in pairs:
                gap = text[cursor:q0]
                for a, b in _split_clauses(gap):
                    if b > a:
                        gh = matcher.find(gap[a:b])
                        raw_spans.append({"start": cursor + a, "end": cursor + b, "kind": _classify_clause(gh)})
                raw_spans.append({"start": q0, "end": q1 + 1, "kind": "dialogue"})
                cursor = q1 + 1
            gap = text[cursor:]
            for a, b in _split_clauses(gap):
                if b > a:
                    gh = matcher.find(gap[a:b])
                    raw_spans.append({"start": cursor + a, "end": cursor + b, "kind": _classify_clause(gh)})

            # 对白行与归属
            for qi, (q0, q1) in enumerate(pairs):
                inner = text[q0 + 1 : q1]
                if not inner.strip():
                    continue
                s0, s1 = 0, len(text)
                for a, b in sentences:
                    if a <= q0 and q1 < b:
                        s0, s1 = a, b
                        break
                prev_end = None
                if qi > 0 and pairs[qi - 1][0] >= s0 and pairs[qi - 1][1] < s1:
                    prev_end = pairs[qi - 1][1]
                next_start = None
                if qi + 1 < len(pairs) and pairs[qi + 1][0] >= s0 and pairs[qi + 1][1] < s1:
                    next_start = pairs[qi + 1][0]
                z0 = max(s0, (prev_end + 1) if prev_end is not None else s0)
                z1 = min(s1, next_start if next_start is not None else s1)
                prefix = text[z0:q0]
                suffix = text[q1 + 1 : z1]
                speaker = _pick_speaker(prefix, suffix, names_tuple)
                # 引号后文字按小句主语拆分归属：只有主语确为说话人本人的前导
                # 小句才算“他的”归属描写；别的角色小句（如“周予没有回头”）
                # 不能算到当前说话人头上，改由 _clauseOwners 交给对应角色。
                suf_clauses = _suffix_clause_owners(suffix, names_tuple)
                if speaker is None:
                    # 说话人未消解：保留归属文本供展示，但不当作任何角色的归属。
                    attr_suffix = suffix
                else:
                    owned_end = 0
                    for a, b, cowner, _cexplicit in suf_clauses:
                        if cowner != speaker:
                            break
                        owned_end = b
                    attr_suffix = suffix[:owned_end]
                if speaker is None:
                    position = "none"
                else:
                    in_pre = bool(_find_occurrences(prefix, [speaker]))
                    in_suf = bool(_find_occurrences(attr_suffix, [speaker]))
                    position = "both" if (in_pre and in_suf) else ("before" if in_pre else ("after" if in_suf else "none"))
                pre_hits = matcher.find(prefix)
                suf_hits = matcher.find(attr_suffix)
                attribution = " ".join(part.strip() for part in (prefix, attr_suffix) if part.strip())
                attr_hits = list(pre_hits) + list(suf_hits)
                attr_action = any(h["category"] in ("action", "expression") for h in attr_hits)
                attr_adjective = any(h["wordClass"] == "形容词" for h in attr_hits)
                has_scene_attr = any(h["category"] == "scene" for h in attr_hits)
                speech_act, speech_source = _resolve_speech_act(attr_hits, inner)
                pattern_key, pattern_label = _pattern_key_and_label(
                    position, attr_action, attr_adjective, has_scene_attr
                )
                attribution_spans: list[tuple[int, int]] = []
                if z0 < q0:
                    attribution_spans.append((z0, q0))
                if attr_suffix:
                    attribution_spans.append((q1 + 1, q1 + 1 + len(attr_suffix)))
                # 小句级归属：prefix 整段归说话人；引号后的每个小句按各自主语
                # 归属（代词/无法消解的主语记 None），供极性词归属与规则判断。
                clause_owners: list[tuple[int, int, str | None]] = []
                if z0 < q0:
                    clause_owners.append((z0, q0, speaker))
                for a, b, cowner, _cexplicit in suf_clauses:
                    if b > a:
                        clause_owners.append((q1 + 1 + a, q1 + 1 + b, cowner))
                para_dialogue.append(
                    {
                        "index": len(dialogue_lines) + len(para_dialogue),
                        "speaker": speaker,
                        "text": inner.strip(),
                        "raw": text[q0 : q1 + 1],
                        "paragraphIndex": p_idx,
                        "start": q0,
                        "end": q1 + 1,
                        "namePosition": position,
                        "attribution": attribution,
                        "attributionAction": attr_action,
                        "attributionAdjective": attr_adjective,
                        "speechAct": speech_act,
                        "speechActSource": speech_source,
                        "patternKey": pattern_key,
                        "patternLabel": pattern_label,
                        "_attributionSpans": attribution_spans,
                        "_clauseOwners": clause_owners,
                        "_contentSpan": (q0, q1 + 1),
                        "_hasSceneAttr": has_scene_attr,
                        "_excerpt": text[s0:s1].strip() or text,
                        "_issueStart": q0,
                        "_issueEnd": q1 + 1,
                    }
                )

        # 覆盖性兜底：极少数异常标点组合下若仍有缝隙，归给相邻 span 或补 narration。
        if not raw_spans:
            raw_spans = [{"start": 0, "end": len(text), "kind": "narration"}]
        else:
            raw_spans.sort(key=lambda item: (item["start"], item["end"]))
            fixed: list[dict] = []
            cursor = 0
            for span in raw_spans:
                if span["start"] > cursor:
                    fixed.append({"start": cursor, "end": span["start"], "kind": "narration"})
                start = max(span["start"], cursor)
                end = max(span["end"], start)
                if end > start:
                    fixed.append({"start": start, "end": end, "kind": span["kind"]})
                cursor = max(cursor, end)
            if cursor < len(text):
                fixed.append({"start": cursor, "end": len(text), "kind": "narration"})
            raw_spans = fixed

        # 命中标记分配给 span（偏移相对段落；越界裁剪防御）
        spans_out: list[dict] = []
        lo = 0
        for span in raw_spans:
            while lo < len(hits) and hits[lo]["end"] <= span["start"]:
                lo += 1
            k = lo
            marks: list[dict] = []
            while k < len(hits) and hits[k]["start"] < span["end"]:
                hit = hits[k]
                ms = max(hit["start"], span["start"])
                me = min(hit["end"], span["end"])
                if ms < me:
                    marks.append(
                        {
                            "start": ms,
                            "end": me,
                            "word": hit["word"],
                            "category": hit["category"],
                            "polarity": hit["polarity"],
                            "polarityLabel": hit["polarityLabel"],
                            "contextSensitive": hit["contextSensitive"],
                            "contextPositive": hit["contextPositive"],
                            "contextNegative": hit["contextNegative"],
                            "speechAct": hit["speechAct"],
                            "label": hit["label"],
                            "wordClass": hit["wordClass"],
                        }
                    )
                k += 1
            spans_out.append({"start": span["start"], "end": span["end"], "kind": span["kind"], "marks": marks})
            if span["kind"] in matched:
                matched[span["kind"]] += _non_ws_len(text[span["start"] : span["end"]])
            if span["kind"] in hit_positions:
                bucket = hit_positions[span["kind"]]
                for mark in marks:
                    for pos in range(max(0, int(mark["start"])), min(len(text), int(mark["end"]))):
                        if not text[pos].isspace():
                            bucket.add((p_idx, pos))

        para_info.append(
            {"text": text, "spans": spans_out, "pairs": pairs, "colon": colon, "opening": openings[p_idx]}
        )
        dialogue_lines.extend(para_dialogue)

    for line in dialogue_lines:
        if line["index"] >= len(dialogue_lines):  # 理论上不会发生
            line["index"] = dialogue_lines.index(line)
        line_p_idx = int(line.get("paragraphIndex", 0))
        line_opening = (
            openings[line_p_idx]
            if 0 <= line_p_idx < len(openings)
            else {
                "openingAnchor": "other",
                "openingLabel": OPENING_ANCHOR_LABELS["other"],
                "openingWord": "",
            }
        )
        line["openingAnchor"] = line_opening["openingAnchor"]
        line["openingLabel"] = line_opening["openingLabel"]
        line["openingWord"] = line_opening.get("openingWord", "")

    # ---- 标签统计 ------------------------------------------------------------
    tags_out: list[dict] = []
    total_hits = 0
    category_hits: dict[str, int] = {cat: 0 for cat in CATEGORY_KEYS}
    sentiment_counts: dict[str, int] = {"positive": 0, "negative": 0, "neutral": 0}
    polarity_counts: dict[str, int] = {p: 0 for p in POLARITY_KEYS}
    for category in CATEGORY_KEYS:
        words = list(tag_accum[category].values())
        words.sort(key=lambda w: (-w["count"], tag_order[(category, w["word"])]))
        hits_count = sum(w["count"] for w in words)
        for w in words:
            polarity = w["polarity"]
            if polarity in polarity_counts:
                polarity_counts[polarity] += w["count"]
                sentiment_counts[POLARITY_BUCKETS[polarity]] += w["count"]
        category_hits[category] = hits_count
        total_hits += hits_count
        tags_out.append(
            {
                "category": category,
                "label": CATEGORY_LABELS[category],
                "hits": hits_count,
                "words": [
                    {
                        "word": w["word"],
                        "count": w["count"],
                        "sentiment": POLARITY_BUCKETS.get(w["polarity"], "neutral"),
                        "polarity": w["polarity"],
                        "polarityLabel": w["polarityLabel"],
                        "contextSensitive": bool(w["contextSensitive"]),
                        "wordClass": w["wordClass"],
                        "category": category,
                        "label": w["label"],
                    }
                    for w in words
                ],
            }
        )

    hit_word_chars: dict[str, int] = {key: len(hit_positions[key]) for key in ELEMENT_KEYS}
    hit_word_chars["total"] = sum(hit_word_chars[key] for key in ELEMENT_KEYS)

    # ---- 配比 ----------------------------------------------------------------
    targets = _compute_targets(norm, enabled)
    actuals = _largest_remainder({key: float(matched[key]) for key in ELEMENT_KEYS if enabled[key]}, 100)
    shares_out: list[dict] = []
    for key in ELEMENT_KEYS:
        label = ELEMENT_LABELS[key]
        if not enabled[key]:
            shares_out.append(
                {
                    "key": key,
                    "label": label,
                    "enabled": False,
                    "target": 0,
                    "actual": 0,
                    "diff": 0,
                        "status": "pass",
                        "matchedChars": int(matched[key]),
                        "hitWordChars": int(len(hit_positions[key])),
                        "note": "未启用",
                }
            )
            continue
        target = int(targets.get(key, 0))
        actual = int(actuals.get(key, 0))
        diff = actual - target
        if target > 0 and actual == 0:
            status = "fail"
        elif abs(diff) <= 5:
            status = "pass"
        elif abs(diff) <= 12:
            status = "warn"
        else:
            status = "fail"
        note = f"目标 {target}% · 实测 {actual}%"
        if status != "pass":
            note += f" · 偏差 {diff:+d}pp"
        shares_out.append(
            {
                "key": key,
                "label": label,
                "enabled": True,
                "target": target,
                "actual": actual,
                "diff": diff,
                "status": status,
                "matchedChars": int(matched[key]),
                "hitWordChars": int(len(hit_positions[key])),
                "note": note,
            }
        )
    share_map = {s["key"]: s for s in shares_out}

    # ---- V2：词性占比 / 用词复用 / 欧化句式 / 非正式表达 ---------------------
    allow_informal = bool(rules.get("allowInformal", False))
    sentiment_check = _build_sentiment_check(sentiment_counts, norm["sentimentRequirement"])
    repetition, over_share_items, over_count_items = _build_repetition(
        tag_accum, tag_order, norm["repetition"], entries
    )
    europeanized = _build_europeanized(paragraphs, allow_informal)
    informal = _build_informal(paragraphs, allow_informal)
    polarity_check = _build_polarity_check(
        paragraphs, para_info, dialogue_lines, norm["characters"], norm["polarityRequirement"]
    )
    sentence_diversity = _build_sentence_diversity(
        dialogue_lines, norm["sentenceDiversity"], paragraphs, openings
    )

    dialogue_chars = int(matched["dialogue"])
    stats = {
        "pass": 0,
        "warn": 0,
        "fail": 0,
        "sentiment": sentiment_counts,
        "polarity": polarity_counts,
        "polarityHits": sum(polarity_counts.values()),
        "totalHits": total_hits,
        "categoryHits": category_hits,
        "dialogueCount": len(dialogue_lines),
        "dialogueChars": dialogue_chars,
        "nonDialogueChars": max(0, total_chars - dialogue_chars),
    }

    # ---- 规则检查 ------------------------------------------------------------
    issues: list[dict] = []

    def add_issue(
        severity: str,
        code: str,
        title: str,
        detail: str,
        suggestion: str,
        excerpt: str | None = None,
        paragraph_index: int | None = None,
        start: int | None = None,
        end: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        issue: dict[str, Any] = {
            "id": "",
            "severity": severity,
            "code": code,
            "title": title,
            "detail": detail,
            "suggestion": suggestion,
        }
        if excerpt:
            issue["excerpt"] = _clip(excerpt, 96)
        if paragraph_index is not None:
            issue["paragraphIndex"] = int(paragraph_index)
        if start is not None:
            issue["start"] = int(start)
        if end is not None:
            issue["end"] = int(end)
        if extra:
            for key, value in extra.items():
                issue.setdefault(key, value)
        issues.append(issue)

    # -- 配比问题（先于规则；排序时再按严重程度稳定重排） --------------------
    for share in shares_out:
        if not share["enabled"] or share["status"] == "pass":
            continue
        key = share["key"]
        label = share["label"]
        target = share["target"]
        actual = share["actual"]
        diff = share["diff"]
        severity = "error" if share["status"] == "fail" else "warning"
        if target > 0 and actual == 0:
            add_issue(
                severity,
                f"share_{key}_missing",
                f"「{label}」要素未检出",
                f"目标占比 {target}%，全文未识别到{label}相关词句（实测 0%）。",
                _SHARE_LOW_HINT[key],
            )
        elif diff > 0:
            add_issue(
                severity,
                f"share_{key}_high",
                f"「{label}」占比高于目标（{actual}% / 目标 {target}%）",
                f"目标 {target}%，实测 {actual}%，高出 {diff} 个百分点。",
                _SHARE_HIGH_HINT[key],
            )
        else:
            add_issue(
                severity,
                f"share_{key}_low",
                f"「{label}」占比低于目标（{actual}% / 目标 {target}%）",
                f"目标 {target}%，实测 {actual}%，低 {abs(diff)} 个百分点。",
                _SHARE_LOW_HINT[key],
            )

    # -- 语言校验：词性占比 / 用词复用 / 欧化句式 ------------------------------
    language_checks: list[dict] = [
        {
            "key": "sentiment_share",
            "label": "词性占比",
            "enabled": True,
            "status": sentiment_check["status"],
            "detail": sentiment_check["detail"],
            "rows": sentiment_check["rows"],
        }
    ]

    # C1：词性占比偏离（仅启用的情感倾向）
    for row in sentiment_check["rows"]:
        if not row["enabled"] or row["status"] == "pass":
            continue
        severity = "error" if row["status"] == "fail" else "warning"
        if row["target"] > 0 and row["actual"] == 0:
            detail = (
                f"目标 {row['target']}%，全文已启用情感倾向的命中中未检出{row['label']}词"
                f"（命中 {row['count']} 次，实测 0%）。"
            )
        else:
            detail = (
                f"目标 {row['target']}%，实测 {row['actual']}%（命中 {row['count']} 次），"
                f"偏差 {row['diff']:+d} 个百分点（允差 ±5pp）。"
            )
        add_issue(
            severity,
            "sentiment_share",
            f"词性占比偏离：{row['label']}词 {row['actual']}%（目标 {row['target']}%）",
            detail,
            _SENTIMENT_HINTS[row["key"]],
        )

    # C2：用词复用（占比超限 / 单词次数超限）
    share_limit = int(repetition["share"]["limit"])
    # 关闭的复用检查只保留结构化结果（enabled=false），不生成问题。
    for item in (over_share_items if repetition["share"]["enabled"] else []):
        label = CATEGORY_LABELS[item["category"]]
        alternatives = "、".join(item["alternatives"]) if item["alternatives"] else "同词性近义词"
        add_issue(
            "warning",
            "word_repeat_share",
            f"用词复用：单类词频占比超限「{item['word']}」{item['share']}%（上限 {share_limit}%）",
            f"「{label}·{item['word']}」（{item['wordClass']}）在本类 {item['categoryHits']} 次命中中占 "
            f"{item['share']}%（{item['count']} 次），超过单类词频占比上限 {share_limit}%。"
            f"建议替换：{alternatives}。",
            f"将部分「{item['word']}」替换为近义表达（如 {alternatives}），或改用动作、神态等别类叙事词，"
            "降低单类词频占比。",
        )
    count_limit = int(repetition["count"]["limit"])
    for item in (over_count_items if repetition["count"]["enabled"] else []):
        label = CATEGORY_LABELS[item["category"]]
        alternatives = "、".join(item["alternatives"]) if item["alternatives"] else "同义或近义表达"
        add_issue(
            "warning",
            "word_repeat_count",
            f"用词复用：单词重复次数超限「{item['word']}」{item['count']} 次（上限 {count_limit} 次）",
            f"「{label}·{item['word']}」（{item['wordClass']}）全文命中 {item['count']} 次，"
            f"超过单词重复次数上限 {count_limit} 次。建议替换：{alternatives}。",
            f"将部分「{item['word']}」替换为近义表达（如 {alternatives}），避免同一叙事词反复出现。",
        )

    # C3：欧化句式（4.1.0：高置信度 1–4 处 warn、≥5 处 fail；低置信度仅 info，不计 fail、不计分）
    for pattern in europeanized["patterns"]:
        if pattern["count"] <= 0:
            continue
        first = pattern["occurrences"][0]
        low_count = int(pattern.get("lowCount", 0))
        high_count = int(pattern.get("highCount", pattern["count"]))
        examples = "；".join(f"「{occ['text']}」" for occ in pattern["occurrences"][:2])
        detail = f"{pattern['description']} 共检出 {pattern['count']} 处，例句：{examples}。"
        if high_count <= 0:
            detail += f"低置信度提示（{low_count} 处）：仅提示、不计分，请人工复核；自然的时间表达可保留。"
            if allow_informal:
                detail += "当前已允许非正式表达：风格提示仅作展示，不改变校验结论。"
            severity = "info"
            title = f"欧化风格提示（低置信度）：{pattern['label']}（{pattern['count']} 处）"
        else:
            detail += (
                "当前已允许非正式表达：高置信度问题降为提示展示，不改变校验结论与得分。"
                if allow_informal
                else "启发式提醒：需结合语境人工复核；高置信度命中合计 1–4 处计提醒（warn）、≥5 处判未通过（fail）。"
            )
            severity = "info" if allow_informal else "warning"
            title = f"欧化句式：{pattern['label']}（{pattern['count']} 处）"
        add_issue(
            severity,
            f"europeanized_{pattern['key']}",
            title,
            detail,
            pattern["suggestion"],
            excerpt=first["text"],
            paragraph_index=first["paragraphIndex"],
            start=first["start"],
            end=first["end"],
        )

    # C5：角色与场景倾向（按 status 决定 issue 级别；disabled 不生成问题）
    for profile in [*polarity_check["characters"], *polarity_check["scenes"]]:
        if not profile["enabled"] or profile["status"] == "pass":
            continue
        severity = "error" if profile["status"] == "fail" else "warning"
        is_character = profile["kind"] == "character"
        bucket_text = "，".join(
            f"{row['label']} {row['actual']}%（目标 {row['target']}%，偏差 {row['diff']:+d}pp）"
            for row in profile["rows"]
        )
        max_row = max(profile["rows"], key=lambda r: abs(r["diff"]))
        if is_character:
            title = f"角色「{profile['name']}」的倾向偏离目标（{profile['tendencyLabel']}）"
            suggestion = (
                f"调整「{profile['name']}」的对白、归属描写与旁白叙述中的带极性用词，让三桶占比贴近目标；"
                f"优先处理偏差最大的「{max_row['label']}」（{max_row['diff']:+d}pp）。"
            )
        else:
            title = f"{profile['name']} 的倾向偏离目标（{profile['tendencyLabel']}）"
            suggestion = (
                f"调整第 {'、'.join(str(i + 1) for i in profile['paragraphIndexes'])} 段场景描写中的带极性用词，"
                f"让场景色调贴近目标；优先处理偏差最大的「{max_row['label']}」（{max_row['diff']:+d}pp）。"
            )
        add_issue(
            severity,
            "polarity_character" if is_character else "polarity_scene",
            title,
            f"带极性命中 {profile['totalHits']} 处；三桶实测：{bucket_text}。"
            f"容差：±5pp 通过、±12pp 提醒、更远未通过；整体倾向：{profile['tendencyLabel']}。",
            suggestion,
            excerpt=profile.get("excerpt"),
            paragraph_index=profile["paragraphIndexes"][0] if profile["paragraphIndexes"] else None,
        )

    # C6：句式多样性 + 句首锚点（按句式 / 锚点合并滑窗窗口，风格提醒一律 warning，最多 3 条）
    pattern_groups = list(sentence_diversity.get("patternGroups", []))
    opening_groups = list(sentence_diversity.get("openingGroups", []))
    selected_groups: list[dict] = []
    if pattern_groups and opening_groups:
        pattern_slots = min(len(pattern_groups), DIVERSITY_ISSUE_LIMIT - 1)
        opening_slots = min(len(opening_groups), DIVERSITY_ISSUE_LIMIT - pattern_slots)
        selected_groups = pattern_groups[:pattern_slots] + opening_groups[:opening_slots]
    elif pattern_groups:
        selected_groups = pattern_groups[:DIVERSITY_ISSUE_LIMIT]
    else:
        selected_groups = opening_groups[:DIVERSITY_ISSUE_LIMIT]
    for group in selected_groups:
        window_count = int(group.get("windowCount", 0) or 0)
        line_count = int(group.get("lineCount", 0) or 0)
        max_count = int(group.get("maxCount", 0) or 0)
        line_indexes = [int(i) for i in group.get("lineIndexes", [])]
        if group.get("kind") == "opening":
            first_index = line_indexes[0] if line_indexes else 0
            excerpt = paragraphs[first_index] if 0 <= first_index < len(paragraphs) else ""
            add_issue(
                "warning",
                "sentence_diversity",
                f"句式多样性不足：「{group['patternLabel']}」在 {group['windowSize']} 段内出现 {max_count} 次"
                f"（命中 {window_count} 个窗口 / 涉及 {line_count} 段）",
                group["detail"],
                "打破人物/代词开头：可改用环境、动作、声音或引语起句，把人物名或代词后移；"
                "在同一窗口内交替使用场景先行、动作句、引语开头等不同起句方式，避免连续以「人物名 + 动作 + 对白」的模板段落开场。",
                excerpt=excerpt,
                paragraph_index=first_index,
                extra={"windowCount": window_count, "lineCount": line_count},
            )
        else:
            first_index = line_indexes[0] if line_indexes else 0
            line = dialogue_lines[first_index]
            add_issue(
                "warning",
                "sentence_diversity",
                f"句式多样性不足：「{group['patternLabel']}」在 {group['windowSize']} 句内重复 {max_count} 次"
                f"（命中 {window_count} 个窗口 / 涉及 {line_count} 句）",
                group["detail"],
                "在同一窗口内交替使用不同句式：可改写为独白式、话后归属式，或在归属区补充动作、神态、形容词与环境描写，避免连续同构。",
                excerpt=line["_excerpt"],
                paragraph_index=line["paragraphIndex"],
                start=line["_issueStart"],
                end=line["_issueEnd"],
                extra={"windowCount": window_count, "lineCount": line_count},
            )

    language_checks.append(
        {
            "key": "word_repeat_share",
            "label": "单类词频占比",
            "enabled": bool(repetition["share"]["enabled"]),
            "status": repetition["share"]["status"],
            "detail": repetition["share"]["detail"],
        }
    )
    language_checks.append(
        {
            "key": "word_repeat_count",
            "label": "单词重复次数",
            "enabled": bool(repetition["count"]["enabled"]),
            "status": repetition["count"]["status"],
            "detail": repetition["count"]["detail"],
        }
    )
    language_checks.append(
        {
            "key": "europeanized",
            "label": "欧化句式校验",
            "enabled": True,
            "status": europeanized["status"],
            "detail": europeanized["detail"],
        }
    )
    language_checks.append(
        {
            "key": "polarity",
            "label": "角色与场景倾向",
            "enabled": bool(polarity_check["enabled"]),
            "status": polarity_check["status"],
            "detail": polarity_check["detail"],
        }
    )
    language_checks.append(
        {
            "key": "sentence_diversity",
            "label": "句式多样性",
            "enabled": bool(sentence_diversity["enabled"]),
            "status": sentence_diversity["status"],
            "detail": sentence_diversity["detail"],
        }
    )

    # -- 规则：纯对话模式 ------------------------------------------------------
    rule_checks: list[dict] = []
    if pure_mode:
        violations: list[dict] = []
        non_dialogue_total = 0
        for p_idx, info in enumerate(para_info):
            text = info["text"]
            chunks: list[tuple[int, str]] = []
            if info["colon"] is not None:
                cstart = info["colon"]["content_start"]
                if cstart > 0:
                    chunks.append((0, text[:cstart]))
            else:
                cursor = 0
                for q0, q1 in info["pairs"]:
                    if q0 > cursor:
                        chunks.append((cursor, text[cursor:q0]))
                    cursor = q1 + 1
                if cursor < len(text):
                    chunks.append((cursor, text[cursor:]))
            for base, chunk in chunks:
                for a, b in _pure_violations(chunk, names_tuple, _PURE_SPEECH_VERBS):
                    violations.append({"paragraphIndex": p_idx, "start": base + a, "end": base + b})
                    non_dialogue_total += b - a
        if violations:
            status = "fail"
            detail = (
                f"检测到 {len(violations)} 处旁白残留（约 {non_dialogue_total} 字）。纯对话模式只允许对白与"
                "「角色名 + 说话动词 + 标点」的归属提示。"
            )
        elif not dialogue_lines:
            status = "fail"
            detail = "全文没有可识别的对白，不符合纯对话模式。"
        else:
            status = "pass"
            detail = "全文仅由对白与「角色名 + 说话动词 + 标点」的归属提示构成，符合纯对话模式。"
        rule_checks.append(
            {
                "key": "pure_dialogue",
                "label": RULE_LABELS["pure_dialogue"],
                "enabled": True,
                "status": status,
                "detail": detail,
            }
        )
        if status != "pass":
            first = violations[0] if violations else {"paragraphIndex": 0, "start": 0, "end": min(12, len(paragraphs[0]))}
            p_idx = first["paragraphIndex"]
            text = paragraphs[p_idx]
            ex_start = max(0, first["start"] - 8)
            ex_end = min(len(text), first["end"] + 14)
            add_issue(
                "error",
                "pure_dialogue_prose",
                "纯对话模式仍有旁白残留",
                detail,
                "删去旁白，或把必要信息改写进对白与「角色名 + 说/道」的提示语中；如「林夏说：“……”」。",
                excerpt=text[ex_start:ex_end],
                paragraph_index=p_idx,
                start=max(0, first["start"]),
                end=max(first["start"] + 1, min(len(text), first["end"])),
            )

    # -- 规则：角色名标注 / 动作归属 / 形容词归属 ------------------------------
    requested_position = rules["namePosition"]
    pos_word = "引号前" if requested_position == "before" else "引号后"

    def name_ok(line: dict) -> bool:
        if line.get("speaker") is None:
            return False
        np = line.get("namePosition")
        if requested_position == "before":
            return np in ("before", "both")
        return np in ("after", "both")

    def rate_status(passed: int, total: int) -> str:
        if total <= 0:
            return "fail"
        if passed >= total:
            return "pass"
        return "warn" if passed / total >= 0.8 else "fail"

    def first_offending(lines: list[dict]) -> dict | None:
        return lines[0] if lines else None

    if rules["nameTag"]:
        total = len(dialogue_lines)
        offending = [line for line in dialogue_lines if not name_ok(line)]
        passed = total - len(offending)
        status = rate_status(passed, total)
        rate = (passed / total) if total else 0.0
        if total == 0:
            detail = "未检测到对白，无法检查角色名标注。"
        elif status == "pass":
            detail = f"全部 {total} 句对白均在{pos_word}标出说话人角色名。"
        elif status == "warn":
            detail = f"{total} 句对白中 {passed} 句在{pos_word}标出角色名（通过率 {rate:.0%}），{len(offending)} 句缺失或位置不符。"
        else:
            detail = f"{total} 句对白中仅 {passed} 句在{pos_word}标出角色名（通过率 {rate:.0%}，低于 80%）。"
        rule_checks.append(
            {
                "key": "name_tag",
                "label": RULE_LABELS["name_tag"],
                "enabled": True,
                "status": status,
                "detail": detail,
                "passedCount": passed,
                "totalCount": total,
            }
        )
        if status != "pass":
            if total == 0:
                add_issue(
                    "error",
                    "name_tag_no_dialogue",
                    "没有对白，角色名标注无从检查",
                    detail,
                    "让人物开口说话（使用引号对白，并在引号前写明「角色名 + 说/道」），再使用角色名标注检查。",
                )
            else:
                bad = first_offending(offending)
                add_issue(
                    "warning" if status == "warn" else "error",
                    "name_tag",
                    f"部分对白缺少角色名标注（{passed}/{total}）" if status == "warn" else f"角色名标注不足（{passed}/{total}）",
                    detail,
                    f"为缺少说话人的对白补上「角色名 + 说/道」的提示语（{pos_word}），如「林夏轻声说：“……”」；"
                    "同一段有多句对白时，确保每句都能在归属区找到说话人。",
                    excerpt=bad["_excerpt"] if bad else None,
                    paragraph_index=bad["paragraphIndex"] if bad else None,
                    start=bad["_issueStart"] if bad else None,
                    end=bad["_issueEnd"] if bad else None,
                )

    if rules["nameTag"] and rules["attachAction"]:
        total = len(dialogue_lines)
        offending = [line for line in dialogue_lines if not (name_ok(line) and line.get("attributionAction"))]
        passed = total - len(offending)
        status = rate_status(passed, total)
        rate = (passed / total) if total else 0.0
        if total == 0:
            detail = "未检测到对白，无法检查动作归属。"
        elif status == "pass":
            detail = f"全部 {total} 句对白在规范标名的同时带有动作归属。"
        elif status == "warn":
            detail = f"{total} 句对白中 {passed} 句在规范标名的同时带有动作归属（通过率 {rate:.0%}），{len(offending)} 句缺少。"
        else:
            detail = f"{total} 句对白中仅 {passed} 句在规范标名的同时带有动作归属（通过率 {rate:.0%}，低于 80%）。"
        rule_checks.append(
            {
                "key": "attach_action",
                "label": RULE_LABELS["attach_action"],
                "enabled": True,
                "status": status,
                "detail": detail,
                "passedCount": passed,
                "totalCount": total,
            }
        )
        if status != "pass":
            bad = first_offending(offending)
            if total == 0:
                add_issue(
                    "error",
                    "attach_action_no_dialogue",
                    "没有对白，动作归属无从检查",
                    detail,
                    "补写带引号的对白，并在说话人名字旁安排一个具体动作（如「攥紧信纸」「放下行李」）。",
                )
            else:
                add_issue(
                    "warning" if status == "warn" else "error",
                    "attach_action",
                    f"部分对白缺少动作归属（{passed}/{total}）" if status == "warn" else f"对白动作归属不足（{passed}/{total}）",
                    detail,
                    "在说话人名字旁补一个可见的动作（如「攥紧信纸」「放下行李」「抬手按住眼角」），让动作与台词同时到场。",
                    excerpt=bad["_excerpt"] if bad else None,
                    paragraph_index=bad["paragraphIndex"] if bad else None,
                    start=bad["_issueStart"] if bad else None,
                    end=bad["_issueEnd"] if bad else None,
                )

    if rules["nameTag"] and rules["attachAdjective"]:
        total = len(dialogue_lines)
        offending = [line for line in dialogue_lines if not (name_ok(line) and line.get("attributionAdjective"))]
        passed = total - len(offending)
        status = rate_status(passed, total)
        rate = (passed / total) if total else 0.0
        if total == 0:
            detail = "未检测到对白，无法检查形容词归属。"
        elif status == "pass":
            detail = f"全部 {total} 句对白在规范标名的同时带有形容词归属。"
        elif status == "warn":
            detail = f"{total} 句对白中 {passed} 句在规范标名的同时带有形容词归属（通过率 {rate:.0%}），{len(offending)} 句缺少。"
        else:
            detail = f"{total} 句对白中仅 {passed} 句在规范标名的同时带有形容词归属（通过率 {rate:.0%}，低于 80%）。"
        rule_checks.append(
            {
                "key": "attach_adjective",
                "label": RULE_LABELS["attach_adjective"],
                "enabled": True,
                "status": status,
                "detail": detail,
                "passedCount": passed,
                "totalCount": total,
            }
        )
        if status != "pass":
            bad = first_offending(offending)
            if total == 0:
                add_issue(
                    "error",
                    "attach_adjective_no_dialogue",
                    "没有对白，形容词归属无从检查",
                    detail,
                    "补写带引号的对白，并在归属描写里加一个神态或语气形容词（如「嗓音沙哑」「声音干涩」）。",
                )
            else:
                add_issue(
                    "warning" if status == "warn" else "error",
                    "attach_adjective",
                    f"部分对白缺少形容词归属（{passed}/{total}）" if status == "warn" else f"对白形容词归属不足（{passed}/{total}）",
                    detail,
                    "在归属描写里加一个神态或语气形容词（如「嗓音沙哑」「声音干涩」「神色淡然」），标出说话时的情态。",
                    excerpt=bad["_excerpt"] if bad else None,
                    paragraph_index=bad["paragraphIndex"] if bad else None,
                    start=bad["_issueStart"] if bad else None,
                    end=bad["_issueEnd"] if bad else None,
                )

    # ---- 角色检查 ------------------------------------------------------------
    characters_out: list[dict] = []
    for character in norm["characters"]:
        name = character["name"]
        appearance = sum(text.count(name) for text in paragraphs)
        dialogue_count = sum(1 for line in dialogue_lines if line.get("speaker") == name)
        found = appearance > 0
        if not found:
            status = "fail"
            note = "全文未出现该角色"
        elif dialogue_count == 0:
            status = "warn"
            note = f"出场 {appearance} 次，但没有对白"
        else:
            status = "pass"
            note = f"出场 {appearance} 次，承担 {dialogue_count} 句对白"
        characters_out.append(
            {
                "name": name,
                "appearance": int(appearance),
                "dialogueCount": int(dialogue_count),
                "found": found,
                "status": status,
                "note": note,
            }
        )
        if status == "fail":
            add_issue(
                "error",
                "character_missing",
                f"角色「{name}」未出场",
                f"全文未检出角色名「{name}」，未满足其作为配置角色的出场要求。",
                f"在文中安排「{name}」出场并参与对白，或从角色列表中移除「{name}」。",
            )
        elif status == "warn":
            add_issue(
                "warning",
                "character_no_dialogue",
                f"角色「{name}」没有对白",
                f"「{name}」在全文出现 {appearance} 次，但尚未承担任何一句对白。",
                f"让「{name}」开口说话（引号对白，并在引号前标名），或确认其是否仍为主要角色。",
            )

    # ---- 汇总检查结果统计 -----------------------------------------------------
    check_statuses = [s["status"] for s in shares_out if s["enabled"]]
    check_statuses += [c["status"] for c in characters_out]
    check_statuses += [r["status"] for r in rule_checks]
    check_statuses += [c["status"] for c in language_checks if c["enabled"]]
    stats["pass"] = sum(1 for s in check_statuses if s == "pass")
    stats["warn"] = sum(1 for s in check_statuses if s == "warn")
    stats["fail"] = sum(1 for s in check_statuses if s == "fail")

    # ---- 评分 ----------------------------------------------------------------
    enabled_shares = [s for s in shares_out if s["enabled"]]
    share_weights = {s["key"]: float(s["target"]) for s in enabled_shares}
    if sum(share_weights.values()) <= 0:
        share_weights = {s["key"]: 1.0 for s in enabled_shares}
    share_denom = sum(share_weights.values())
    share_component = sum(
        _element_score(s["actual"], s["target"], s["status"]) * share_weights[s["key"]] for s in enabled_shares
    ) / share_denom

    char_component: float | None = None
    if characters_out:
        char_values = {"pass": 100.0, "warn": 50.0, "fail": 0.0}
        char_component = sum(char_values[c["status"]] for c in characters_out) / len(characters_out)

    rule_component: float | None = None
    if rule_checks:
        rule_values = {"pass": 100.0, "warn": 55.0, "fail": 0.0}
        rule_component = sum(rule_values[r["status"]] for r in rule_checks) / len(rule_checks)

    language_values = {"pass": 100.0, "warn": 55.0, "fail": 0.0}
    enabled_language_checks = [c for c in language_checks if c["enabled"]]
    if enabled_language_checks:
        language_component = sum(language_values.get(c["status"], 100.0) for c in enabled_language_checks) / len(
            enabled_language_checks
        )
    else:
        language_component = 100.0

    components: list[tuple[float, float]] = [
        (SHARE_WEIGHT, share_component),
        (LANGUAGE_WEIGHT, language_component),
    ]
    if char_component is not None:
        components.append((CHARACTER_WEIGHT, char_component))
    if rule_component is not None:
        components.append((RULE_WEIGHT, rule_component))
    weight_sum = sum(weight for weight, _ in components)
    raw_score = sum(weight * value for weight, value in components) / weight_sum if weight_sum > 0 else 0.0
    score = max(0, min(100, _round_half_up(raw_score)))

    if score >= 88:
        verdict = "excellent"
    elif score >= 75:
        verdict = "good"
    elif score >= 60:
        verdict = "needs_work"
    else:
        verdict = "off_track"
    verdict_label = VERDICT_LABELS[verdict]

    # ---- 问题排序与编号 -------------------------------------------------------
    issues.sort(key=lambda item: SEVERITY_ORDER.get(item["severity"], 9))
    for index, issue in enumerate(issues, 1):
        issue["id"] = f"is_{index:03d}"
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]

    # ---- 对白行 / 段落输出（去掉内部字段） -----------------------------------
    dialogue_out: list[dict] = []
    for line in dialogue_lines:
        dialogue_out.append(
            {
                "index": line["index"],
                "speaker": line["speaker"],
                "text": line["text"],
                "raw": line["raw"],
                "paragraphIndex": line["paragraphIndex"],
                "start": line["start"],
                "end": line["end"],
                "namePosition": line["namePosition"],
                "attribution": line["attribution"],
                "attributionAction": bool(line["attributionAction"]),
                "attributionAdjective": bool(line["attributionAdjective"]),
                "speechAct": line.get("speechAct", "肯定"),
                "speechActSource": line.get("speechActSource", "default"),
                "patternKey": line.get("patternKey", ""),
                "patternLabel": line.get("patternLabel", ""),
                "openingAnchor": line.get("openingAnchor", "other"),
                "openingLabel": line.get("openingLabel", OPENING_ANCHOR_LABELS["other"]),
                "openingWord": line.get("openingWord", ""),
            }
        )
    paragraphs_out = [
        {
            "index": p_idx,
            "text": info["text"],
            "spans": info["spans"],
            "openingAnchor": info.get("opening", {}).get("openingAnchor", openings[p_idx]["openingAnchor"]),
            "openingLabel": info.get("opening", {}).get("openingLabel", openings[p_idx]["openingLabel"]),
            "openingWord": info.get("opening", {}).get("openingWord", openings[p_idx]["openingWord"]),
        }
        for p_idx, info in enumerate(para_info)
    ]

    # ---- 摘要 / 亮点 / 建议 ---------------------------------------------------
    title_for_report = norm["title"] or DEFAULT_TITLE
    dialogue_share = share_map["dialogue"]
    language_pass = sum(1 for check in enabled_language_checks if check["status"] == "pass")
    language_warn = sum(1 for check in enabled_language_checks if check["status"] == "warn")
    language_fail = sum(1 for check in enabled_language_checks if check["status"] == "fail")
    language_total = len(enabled_language_checks)
    if language_total:
        language_parts = [f"{language_pass} 项通过"]
        if language_warn:
            language_parts.append(f"{language_warn} 项提醒")
        if language_fail:
            language_parts.append(f"{language_fail} 项未通过")
        language_text = f"语言校验 {language_total} 项中 " + "、".join(language_parts)
    else:
        language_text = "语言校验未启用"
    # 口径统一（ENG-06）：“问题”指 issues（按严重级分错误/提醒/提示），“检查项”指
    # shares / characters / ruleChecks / languageChecks 的 pass / warn / fail，“语言校验”是其中一类。
    issue_error_count = len(errors)
    issue_warning_count = len(warnings)
    issue_info_count = sum(1 for item in issues if item.get("severity") == "info")
    problem_parts: list[str] = []
    if issue_error_count:
        problem_parts.append(f"{issue_error_count} 项错误")
    if issue_warning_count:
        problem_parts.append(f"{issue_warning_count} 项提醒")
    if issue_info_count:
        problem_parts.append(f"{issue_info_count} 项提示")
    problem_text = "、".join(problem_parts)
    if issues:
        priority_title = (errors or warnings or issues)[0]["title"]
        tail = (
            f"共发现 {problem_text}（共 {len(issues)} 项问题）；{language_text}。"
            f"请优先处理「{priority_title}」。"
        )
    else:
        tail = (
            f"对白占比 {dialogue_share['actual']}%（目标 {dialogue_share['target']}%），"
            f"各项占比、角色与对白规则均已通过；{language_text}。可直接进入精修。"
        )
    summary = f"《{title_for_report}》审校得分 {score} 分，评定为「{verdict_label}」。" + tail

    strengths: list[str] = []
    hit_cats = [c for c in CATEGORY_KEYS if category_hits[c] > 0]
    if len(hit_cats) == len(CATEGORY_KEYS):
        breakdown = "、".join(f"{CATEGORY_LABELS[c]} {category_hits[c]}" for c in CATEGORY_KEYS)
        strengths.append(
            f"七类叙事词均有命中（共 {total_hits} 处：{breakdown}），叙事肌理细腻。"
        )
    elif hit_cats:
        cat_text = "、".join(CATEGORY_LABELS[c] for c in hit_cats)
        strengths.append(f"{cat_text}词均有命中（共 {total_hits} 处），叙事要素已有落点。")
    if dialogue_share["enabled"] and dialogue_share["status"] == "pass":
        match_word = "完全吻合" if dialogue_share["diff"] == 0 else "基本吻合"
        strengths.append(
            f"对白占比 {dialogue_share['actual']}%，与目标 {dialogue_share['target']}% {match_word}；"
            f"全文 {len(dialogue_lines)} 句对白，以对话推进情节，节奏明快。"
        )
    # strengths 只陈述有数据支持的正向结论（ENG-07）：
    # - “说话人清晰”仅在 0 句未归属且 name_tag / attach_action / attach_adjective 全部 pass 时出现；
    # - 有未归属或有规则提醒时，只给“多数已归属”的量化表述；
    # - “规范归属 / 人物在场感强”同样只在全部对白达标时出现。
    attribution_checks = [
        check
        for check in rule_checks
        if isinstance(check, dict)
        and check.get("key") in ("name_tag", "attach_action", "attach_adjective")
    ]
    attribution_all_pass = bool(attribution_checks) and all(
        check.get("status") == "pass" for check in attribution_checks
    )
    speaker_unknown = sum(
        1 for line in dialogue_lines if not str(line.get("speaker") or "").strip()
    )
    characters_all_pass = bool(characters_out) and all(
        c["status"] == "pass" for c in characters_out
    )
    if characters_all_pass:
        detail = "、".join(f"{c['name']} {c['dialogueCount']} 句" for c in characters_out)
        names_text = "、".join(c["name"] for c in characters_out)
        if dialogue_lines and speaker_unknown == 0 and attribution_all_pass:
            strengths.append(
                f"角色 {names_text} 均出场并承担对白（{detail}），{len(dialogue_lines)} 句对白说话人清晰。"
            )
        elif dialogue_lines:
            known = len(dialogue_lines) - speaker_unknown
            strengths.append(
                f"角色 {names_text} 均出场并承担对白（{detail}）；"
                f"{len(dialogue_lines)} 句对白中 {known} 句说话人已归属"
                + (f"，{speaker_unknown} 句待补齐。" if speaker_unknown else "。")
            )
    attach_all = 0
    if dialogue_lines:
        attach_all = sum(
            1
            for line in dialogue_lines
            if name_ok(line) and line.get("attributionAction") and line.get("attributionAdjective")
        )
        if attach_all == len(dialogue_lines) and attribution_all_pass:
            strengths.append(
                f"{len(dialogue_lines)} 句对白全部完成「角色名 + 动作 + 形容词」的规范归属，人物在场感强。"
            )
        elif attach_all > 0 and attach_all >= 0.6 * len(dialogue_lines):
            attach_ratio = round(attach_all * 100 / len(dialogue_lines))
            strengths.append(
                f"{len(dialogue_lines)} 句对白中 {attach_all} 句（{attach_ratio}%）同时具备「角色名 + 动作 + 形容词」归属，"
                f"多数对白已具名。"
            )
    top_words: list[str] = []
    for category in CATEGORY_KEYS:
        for w in tags_out[CATEGORY_KEYS.index(category)]["words"][:1]:
            top_words.append(f"{w['word']}（{w['count']}）")
    if polarity_check["enabled"] and polarity_check["status"] == "pass":
        strengths.append("角色与场景倾向三桶占比均在目标 ±5 个百分点内，人物声线与场景色调稳定。")
    if (
        sentence_diversity["enabled"]
        and sentence_diversity["status"] == "pass"
        and (sentence_diversity["totalLines"] >= 2 or sentence_diversity.get("totalParagraphs", 0) >= 2)
    ):
        strengths.append(
            f"句式与句首锚点多样性良好：{sentence_diversity['totalLines']} 句对白使用 {sentence_diversity['patternCount']} 种句式，"
            f"{sentence_diversity.get('totalParagraphs', 0)} 段中人物/代词开头 {sentence_diversity.get('personOpeningCount', 0)} 段，"
            f"窗口内无过度重复或集中。"
        )
    if language_total > 0 and language_pass == language_total:
        strengths.append(
            f"语言面貌稳定：7 库词频分布、用词复用、欧化句式、角色与场景倾向、句式多样性共 {language_total} 项校验全部通过。"
        )
    if len(strengths) < 4 and top_words:
        strengths.append(f"高频叙事词：{'、'.join(top_words[:4])}（各库命中次数最高）。")
    if len(strengths) < 2:
        strengths.append(f"全文 {total_chars} 字、{len(paragraphs)} 段，结构完整，具备可审校的叙事体量。")
    if len(strengths) < 2:
        strengths.append(f"词库共命中 {total_hits} 处叙事词，文本具备可标注的叙事密度。")
    strengths = strengths[:4]

    suggestions: list[str] = []
    for issue in issues:
        suggestion = str(issue.get("suggestion") or "").strip()
        if suggestion and suggestion not in suggestions:
            suggestions.append(suggestion)
    if issues:
        recheck = "修改后重新审校，确认要素配比落到目标 ±5 个百分点内、规则通过率回到 100%。"
        if recheck not in suggestions and len(suggestions) < 5:
            suggestions.append(recheck)
    else:
        for generic in (
            "定稿前通读全部对白，逐句核对「谁在说、说话时的动作与神态」，让每句台词都有清楚归属。",
            "适当替换重复的高频词，让动作与神态的用词更有变化。",
            "可朗读一遍对白，检查语气是否符合人物身份与当下情境。",
        ):
            if generic not in suggestions:
                suggestions.append(generic)
    suggestions = suggestions[:5]

    # ---- 报告主体 -------------------------------------------------------------
    created = created_at or _now_iso()
    report: dict[str, Any] = {
        "id": report_id or f"rep_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}",
        "createdAt": created,
        "engineVersion": ENGINE_VERSION,
        "generatedAt": created,
        "projectTitle": title_for_report,
        "chapterLabel": norm["chapterLabel"],
        "articleSnapshot": article,
        "score": int(score),
        "verdict": verdict,
        "verdictLabel": verdict_label,
        "summary": summary,
        "wordCount": int(total_chars),
        "paragraphCount": len(paragraphs),
        "stats": stats,
        "shares": shares_out,
        "hitWordChars": hit_word_chars,
        "characters": characters_out,
        "ruleChecks": rule_checks,
        "languageChecks": language_checks,
        "sentimentCheck": sentiment_check,
        "polarityCheck": polarity_check,
        "sentenceDiversity": sentence_diversity,
        "repetition": repetition,
        "europeanized": europeanized,
        "informal": informal,
        "issues": issues,
        "tags": tags_out,
        "dialogueLines": dialogue_out,
        "paragraphs": paragraphs_out,
        "strengths": strengths,
        "suggestions": suggestions,
        "aiPrompt": "",
        "markdown": "",
        "meta": {"engine": ENGINE_NAME, "version": ENGINE_VERSION, "methodNote": METHOD_NOTE},
    }
    # 多维标签是分析层派生结果，与旧七库 / 五级极性 / 评分并行；不修改 marks 或旧口径。
    report["facets"] = facets_module.build_report_facets(
        report,
        lexicon,
        context_enabled=bool(norm["analysisOptions"].get("contextAi")),
    )
    # v1.7 作者工作台：在新七维词库 / 数值极性上重算自设目标达成度，
    # 不沿用上面的旧七库 shares / 五级 polarityCheck / 开发者权重总分。
    from backend.taxonomy_workbench import build_workbench  # noqa: PLC0415
    report["workbench"] = build_workbench(report, norm)
    report["aiPrompt"] = build_ai_prompt(report, norm)
    report["markdown"] = build_markdown(report)
    return report


# ---------------------------------------------------------------------------
# AI 复审 Prompt
# ---------------------------------------------------------------------------


def _share_percent_text(key: str, value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0%"
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number))}%"
    return f"{number:g}%"


def _report_hit_word_chars(report: Any) -> dict[str, int] | None:
    """ENG-09：读取 / 重算词库真实命中字数（spans.marks 按字符去重，区别于归属区覆盖字数）。

    优先级：顶层 hitWordChars → 由 paragraphs[*].spans[*].marks 重算（兼容旧报告）→
    shares[*].hitWordChars → None（无法得知时由调用方明确标注，不再拿归属区覆盖字数冒充）。
    """
    r = report if isinstance(report, dict) else {}
    raw = r.get("hitWordChars")
    if isinstance(raw, dict):
        out = {key: int(raw.get(key, 0) or 0) for key in ELEMENT_KEYS}
        out["total"] = int(raw.get("total", sum(out.values())) or 0)
        return out
    paragraphs = r.get("paragraphs")
    if isinstance(paragraphs, list):
        computed: dict[str, set[int]] = {key: set() for key in ELEMENT_KEYS}
        found = False
        for p_index, para in enumerate(paragraphs):
            if not isinstance(para, dict):
                continue
            text = str(para.get("text") or "")
            spans = para.get("spans")
            if not isinstance(spans, list):
                continue
            for span in spans:
                if not isinstance(span, dict) or span.get("kind") not in computed:
                    continue
                marks = span.get("marks")
                if not isinstance(marks, list):
                    continue
                bucket = computed[span["kind"]]
                for mark in marks:
                    if not isinstance(mark, dict):
                        continue
                    try:
                        ms, me = int(mark.get("start", 0)), int(mark.get("end", 0))
                    except (TypeError, ValueError):
                        continue
                    found = True
                    for pos in range(max(0, ms), min(len(text), me)):
                        if not text[pos].isspace():
                            bucket.add((p_index, pos))
        if found:
            out = {key: len(computed[key]) for key in ELEMENT_KEYS}
            out["total"] = sum(out.values())
            return out
    shares = r.get("shares")
    if isinstance(shares, list) and any(isinstance(s, dict) and "hitWordChars" in s for s in shares):
        out = {key: 0 for key in ELEMENT_KEYS}
        for share in shares:
            if isinstance(share, dict) and share.get("key") in out:
                out[share["key"]] = int(share.get("hitWordChars", 0) or 0)
        out["total"] = sum(out.values())
        return out
    return None


def _prompt_facets_lines(
    report: dict, heading: str = "## 五、七维词库标签与创作约束（Taxonomy 2.0）"
) -> list[str]:
    """把 facets 多维标签转成可交给大模型的创作约束（旧报告无 facets 时返回空）。"""
    data = report.get("facets")
    if not isinstance(data, dict):
        return []
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    dimensions = data.get("dimensions") if isinstance(data.get("dimensions"), list) else []
    labels: dict[str, dict[str, str]] = {}
    for dim in dimensions:
        if not isinstance(dim, dict) or not isinstance(dim.get("key"), str):
            continue
        values = dim.get("values") if isinstance(dim.get("values"), (list, tuple)) else []
        labels[dim["key"]] = {
            str(v.get("code")): str(v.get("label", v.get("code")))
            for v in values
            if isinstance(v, dict) and v.get("code") is not None
        }

    def _named(key: str, codes: Any) -> str:
        if not isinstance(codes, list) or not codes:
            return "—"
        lookup = labels.get(key, {})
        return "、".join(lookup.get(str(code), str(code)) for code in codes)

    out: list[str] = ["", heading]
    out.append(
        "- 说明：词库采用七维平等标注：词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性（−3 极度负面 … 0 中性 … +3 极度正面）；"
        "未标注的极性为 null，不是 0，不参与均值；复合极性由 polarityTags 单独表示，不改写数值。"
        "意象功能是逐词审定的修辞/意象机制标签，空集表示尚未找到合适标签，不是没有意象。"
        "语境候选与短语结构仅是启发式参考，需人工复核。"
    )
    words = data.get("words") if isinstance(data.get("words"), dict) else {}
    ranked = sorted(
        ((str(word), item) for word, item in words.items() if isinstance(item, dict)),
        key=lambda pair: (-int(pair[1].get("count", 0) or 0), pair[0]),
    )
    if ranked:
        out.append("- 本次命中词的维度画像（按出现次数，最多列 24 个词）：")
        for word, item in ranked[:24]:
            facets_for_word = item.get("facets") if isinstance(item.get("facets"), dict) else None
            if not facets_for_word:
                out.append(f"  - 「{word}」×{item.get('count', 0)}：词库中无对应词条，未映射多维标签。")
                continue
            raw_polarity = facets_for_word.get("polarityValue")
            if isinstance(raw_polarity, bool) or not isinstance(raw_polarity, (int, float)):
                polarity_text = "未标注（null，不计入均值）"
            else:
                polarity_value = int(raw_polarity)
                polarity_text = f"{polarity_value:+d}（{_named('polarityValue', [str(polarity_value)])}）"
            out.append(
                f"  - 「{word}」×{item.get('count', 0)}：词性[{_named('pos', facets_for_word.get('pos'))}]；"
                f"描写对象[{_named('descriptionObjects', facets_for_word.get('descriptionObjects'))}]；"
                f"客观领域[{_named('domains', facets_for_word.get('domains'))}]；"
                f"领域细分[{_named('domainSubdomains', facets_for_word.get('domainSubdomains'))}]；"
                f"意象功能[{_named('imageryFunctions', facets_for_word.get('imageryFunctions'))}]；"
                f"美学基调[{_named('aestheticTones', facets_for_word.get('aestheticTones'))}]；"
                f"极性数值 {polarity_text}。"
            )
    for key, title in (
        ("pos", "词性分布"),
        ("descriptionObjects", "描写对象"),
        ("domains", "客观领域"),
        ("domainSubdomains", "领域细分"),
        ("imageryFunctions", "意象功能"),
        ("aestheticTones", "美学基调"),
    ):
        rows = summary.get(key) if isinstance(summary.get(key), list) else []
        rows = [row for row in rows if isinstance(row, dict)]
        if rows:
            out.append(
                f"- {title}："
                + "、".join(
                    f"{row.get('label', row.get('code'))} {row.get('count', 0)} 处（{row.get('share', 0)}%）"
                    for row in rows
                )
                + "。"
            )
    polarity = summary.get("polarity") if isinstance(summary.get("polarity"), dict) else {}
    distribution = polarity.get("distribution") if isinstance(polarity.get("distribution"), list) else []
    if distribution:
        average = polarity.get("average")
        out.append(
            "- 数值极性分布："
            + "、".join(
                f"{row.get('label', row.get('code'))}({int(row.get('value', 0)):+d}) {row.get('count', 0)} 处"
                for row in distribution
                if isinstance(row, dict)
            )
            + f"；平均极性 {average if isinstance(average, (int, float)) and not isinstance(average, bool) else '—'}"
            + f"（仅标定 {polarity.get('rated', 0)} 处；未标注 {polarity.get('unrated', 0)} 处不按 0 计入）。"
        )
    effective = polarity.get("effective") if isinstance(polarity.get("effective"), dict) else {}
    if effective and effective.get("contextEnabled"):
        effective_average = effective.get("average")
        out.append(
            f"- 语境后数值极性：平均 "
            f"{effective_average if isinstance(effective_average, (int, float)) and not isinstance(effective_average, bool) else '—'}，"
            f"候选修正计入 {effective.get('adjusted', 0)} 处；仍只按已标定词次计算。"
        )
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    if context.get("enabled"):
        items = [item for item in (context.get("items") or []) if isinstance(item, dict)]
        out.append(
            f"- 语境修正（AI 语境分析开关=开启；本地规则候选 {context.get('candidateCount', len(items))} 条，"
            f"计入语境后极性 {effective.get('adjusted', 0)} 处；未调用外部模型）："
            "以下仅为基础极性的候选修正，必须结合上下文复核。"
        )
        for item in items[:12]:
            try:
                base = int(item.get("baseValue", 0))
                suggested = int(item.get("suggestedValue", 0))
            except (TypeError, ValueError):
                base, suggested = 0, 0
            out.append(
                f"  - 第 {int(item.get('paragraphIndex', 0)) + 1} 段「{item.get('word', '')}」：基础 {base:+d} → 候选 {suggested:+d}"
                f"（{item.get('direction', '')}；依据：{item.get('basis', '')}；置信度 {item.get('confidence', 0)}）；语境：「{item.get('clause', '')}」。"
            )
        if len(items) > 12:
            out.append(f"  - 另有 {len(items) - 12} 条语境候选，见报告 facets.context。")
    else:
        out.append("- 语境修正（AI 语境分析开关=关闭）：仅使用词库基础极性，不要自行假定语境改判。")
    phrases = data.get("phrases") if isinstance(data.get("phrases"), dict) else {}
    counts = [row for row in (phrases.get("counts") or []) if isinstance(row, dict)] if isinstance(phrases.get("counts"), list) else []
    phrase_items = [item for item in (phrases.get("items") or []) if isinstance(item, dict)]
    if phrase_items:
        out.append(
            f"- 短语结构候选（启发式，共 {phrases.get('total', len(phrase_items))} 处，需人工复核，不参与评分）："
            + "、".join(f"{row.get('label', row.get('code'))} {row.get('count', 0)} 处" for row in counts)
            + "。示例："
            + "；".join(
                f"第 {int(item.get('paragraphIndex', 0)) + 1} 段「{item.get('text', '')}」({item.get('label', '')})"
                for item in phrase_items[:8]
            )
            + "。"
        )
        modifier_count = sum(int(row.get("count", 0) or 0) for row in counts if row.get("code") == "modifier_head")
        if modifier_count:
            out.append(
                f"- 下划线/句法约束：若本轮改写明确要求偏正结构，可参考以上 {modifier_count} 处偏正短语候选，"
                "但不要把普通名词强行改成偏正短语，也不要新增原文没有的信息。"
            )
    speech_counts: dict[str, int] = {}
    for line in report.get("dialogueLines") or []:
        if isinstance(line, dict):
            act = str(line.get("speechAct", "肯定"))
            speech_counts[act] = speech_counts.get(act, 0) + 1
    if speech_counts:
        out.append(
            "- 对话语气约束（由逐句言语行为统计而来，仅作改写参考，不得擅自改变情节/人物立场）："
            + "、".join(f"{act} {count} 句" for act, count in speech_counts.items())
            + "。若作者明确要求某类语气句数量，应以此计数为基线保留或调整，不得把陈述句一律改成感叹句。"
        )
    out.append(
        "- 七维标签用途：归纳题材领域与美学基调、核对已标定数值极性是否服务于章节氛围；意象功能是逐词审定的修辞机制，空集只表示未找到合适标签，不代表文本没有意象，不得把标签当作新增情节、设定或人物关系的依据。"
    )
    return out


_V16_LEGACY_ISSUE_RE = re.compile(
    r"^(?:share_[a-z_]+|sentiment_share|word_repeat_(?:share|count)|polarity_character|polarity_scene)$"
)


def _is_v16_report(report: dict) -> bool:
    facets = report.get("facets")
    return isinstance(facets, dict) and str(facets.get("schemaVersion") or "").startswith("2.0")


def _v16_issues(report: dict) -> list[dict]:
    """只保留不依赖已退役七库分类和五级极性的写作问题。"""
    rows = report.get("issues") if isinstance(report.get("issues"), list) else []
    return [
        issue
        for issue in rows
        if isinstance(issue, dict)
        and not _V16_LEGACY_ISSUE_RE.match(str(issue.get("code") or ""))
    ]


def _v16_prompt(report: dict, project: Any = None) -> str:
    """v1.6 的 AI Prompt：主口径只有七维词库，不附带已退役体系。"""
    r = report
    facets = r.get("facets") if isinstance(r.get("facets"), dict) else {}
    summary = facets.get("summary") if isinstance(facets.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    polarity = summary.get("polarity") if isinstance(summary.get("polarity"), dict) else {}
    meta = r.get("meta") if isinstance(r.get("meta"), dict) else {}
    title = str(r.get("projectTitle") or r.get("title") or DEFAULT_TITLE)
    chapter = str(r.get("chapterLabel") or "")
    article = str(r.get("articleSnapshot") or "")
    characters = r.get("characters") if isinstance(r.get("characters"), list) else []
    stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
    facets_version = str(facets.get("taxonomyVersion") or "2.0")
    prompt_version = str(r.get("engineVersion") or meta.get("version") or ENGINE_VERSION)
    generated_at = str(r.get("generatedAt") or r.get("createdAt") or "未知")
    hit_count = int(coverage.get("markCount", summary.get("markCount", 0)) or 0)
    mapped = int(coverage.get("mappedHits", 0) or 0)
    unmapped = int(coverage.get("unmappedHits", 0) or 0)

    out: list[str] = [
        "你是一位严谨的中文小说编辑与词库审校专家。下面是一份由「章法」生成的七维词库审校快照。",
        "请按词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性七个维度核对文本，并给出克制、可执行的改写建议。",
        "硬性要求：不得编造原文没有的人物、情节、设定与时间线；不得改变叙述人称；不要用标签反推原文未写出的设定；只针对确有依据的表达动笔。",
        "",
        "## 报告元信息",
        f"- 引擎版本（engineVersion）：{prompt_version}",
        f"- 生成时间（generatedAt）：{generated_at}",
        f"- 词库版本（taxonomyVersion）：{facets_version}",
        f"- 报告格式：七维词库快照（schema {facets.get('schemaVersion', '2.0')}）",
        "",
        "## 一、作品信息",
        f"- 标题：《{title}》",
    ]
    if chapter:
        out.append(f"- 章节：{chapter}")
    out.append(f"- 字数：{r.get('wordCount', 0)} 字；段落：{r.get('paragraphCount', 0)} 段")
    out.append(f"- 配置角色：{'、'.join(str(c.get('name', '')) for c in characters if isinstance(c, dict)) or '（未配置）'}")
    out.extend(
        [
            "",
            "## 二、审校目标与口径",
            "- 七维词库不是打分表，也不是硬性配额：每个维度用于核对表达方向、描写支撑与意象修辞是否合意。",
            "- 每维允许多标签；中性数值极性是“已标定为 0”，未标注是 null。null 不按 0 计、不参与均值，也不要替它补标签。",
            "- 发现词库缺口时，只提出候选词和待复核建议，不要把自动映射或启发式候选当作定论。",
            "",
            "## 三、实测数据",
            f"- 文本：正文 {r.get('wordCount', 0)} 字、{r.get('paragraphCount', 0)} 段；对白 {stats.get('dialogueCount', 0)} 句 / {stats.get('dialogueChars', 0)} 字，非对白 {stats.get('nonDialogueChars', 0)} 字。",
            f"- 七维词库命中 {hit_count} 次，涉及 {summary.get('uniqueWords', 0)} 个不同词；已映射 {mapped} 处，未映射 {unmapped} 处，映射覆盖率 {coverage.get('taggedRate', 0)}%。",
        ]
    )
    for key, label in (
        ("pos", "词性"),
        ("descriptionObjects", "描写对象"),
        ("domains", "客观领域"),
        ("domainSubdomains", "领域细分"),
        ("imageryFunctions", "意象功能"),
        ("aestheticTones", "美学基调"),
    ):
        rows = summary.get(key) if isinstance(summary.get(key), list) else []
        rows = [row for row in rows if isinstance(row, dict)]
        if rows:
            out.append(
                f"- {label}分布（多标签，可重叠）："
                + "、".join(
                    f"{row.get('label', row.get('code'))} {row.get('count', 0)} 处（{row.get('share', 0)}%）"
                    for row in rows
                )
            )
    distribution = polarity.get("distribution") if isinstance(polarity.get("distribution"), list) else []
    average = polarity.get("average")
    if distribution:
        out.append(
            "- 数值极性分布："
            + "、".join(
                f"{row.get('label', row.get('code'))}({int(row.get('value', 0)):+d}) {row.get('count', 0)} 处"
                for row in distribution
                if isinstance(row, dict)
            )
            + f"；已标定 {polarity.get('rated', 0)} 处，未标注 {polarity.get('unrated', 0)} 处不参与均值；"
            + f"均值 {average if isinstance(average, (int, float)) and not isinstance(average, bool) else '—'}。"
        )
    else:
        out.append("- 数值极性：本报告没有可列出的数值极性分布。")
    out.append(
        f"- 标签覆盖：已映射 {mapped} / {hit_count} 处，未命中 {unmapped} 处。未命中词不得猜测标签，可在建议中作为“词库待补词”单列。"
    )

    out.extend(["", "## 四、待核对问题"])
    v16_issues = _v16_issues(r)
    if v16_issues:
        for index, issue in enumerate(v16_issues, 1):
            out.append(f"{index}. [{SEVERITY_LABELS.get(issue.get('severity'), issue.get('severity'))}] {issue.get('title', '')}")
            out.append(f"   - 详情：{issue.get('detail', '')}")
            if issue.get("excerpt"):
                out.append(f"   - 原文片段：「{issue.get('excerpt', '')}」")
            if issue.get("paragraphIndex") is not None:
                out.append(f"   - 位置：第 {int(issue.get('paragraphIndex', 0)) + 1} 段")
            out.append(f"   - 建议：{issue.get('suggestion', '')}")
    else:
        out.append("本次没有独立写作检查项待核对。请围绕七维词库命中与词库缺口做复核，不要凭空制造问题。")

    out.extend(_prompt_facets_lines(r))
    from backend.taxonomy_workbench import prompt_lines as _workbench_prompt_lines  # noqa: PLC0415
    out.extend(_workbench_prompt_lines(r.get("workbench")))
    out.extend(["", "## 六、原文", article if article else "（空）", ""])
    out.extend(
        [
            "## 七、请完成",
            "1. 逐条复核「四、待核对问题」是否成立；若认为误报，说明依据，不要硬改。",
            "2. 按七维标签核对最有代表性的命中词：它在本句承担何种修辞、领域或氛围作用；标注与语境不符时说明理由。",
            "3. 对已开启的语境修正候选逐条复核，区分本地规则候选与人工判断；不要擅自为未标注项补极性。",
            "4. 列出可能仍影响理解或风格的未命中词，作为词库待补候选并说明建议标签及文本依据；不要为了覆盖率把词强塞进某类。",
            "5. 如需改写，给出「原文 → 改写」对照，只改必要字句，保留人物、情节、时间线与叙述人称。",
            "6. 用 Markdown 返回：① 问题复核表；② 有文本依据的七维观察；③ 可选的修改对照；④ 词库缺口候选（仅建议）；⑤ 仍需作者确认的事项。",
            "7. 不要重写全文，不要另造文学质量分或用数量配额给作品下结论；作者工作台的达成度只表示与作者自设目标的距离，按它逐项分析即可。",
        ]
    )
    return "\n".join(out)


def build_ai_prompt(report: Any, project: Any = None) -> str:
    """构造可直接交给另一模型的复审 Prompt。"""
    r = report if isinstance(report, dict) else {}
    if _is_v16_report(r):
        return _v16_prompt(r, project)
    title = str(r.get("projectTitle") or r.get("title") or DEFAULT_TITLE)
    chapter = str(r.get("chapterLabel") or "")
    article = str(r.get("articleSnapshot") or "")
    shares = r.get("shares") if isinstance(r.get("shares"), list) else []
    rule_checks = r.get("ruleChecks") if isinstance(r.get("ruleChecks"), list) else []
    characters = r.get("characters") if isinstance(r.get("characters"), list) else []
    tags = r.get("tags") if isinstance(r.get("tags"), list) else []
    issues = r.get("issues") if isinstance(r.get("issues"), list) else []
    stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
    sentiment_check = r.get("sentimentCheck") if isinstance(r.get("sentimentCheck"), dict) else {}
    repetition = r.get("repetition") if isinstance(r.get("repetition"), dict) else {}
    europeanized = r.get("europeanized") if isinstance(r.get("europeanized"), dict) else {}
    informal = r.get("informal") if isinstance(r.get("informal"), dict) else {}
    polarity_check = r.get("polarityCheck") if isinstance(r.get("polarityCheck"), dict) else {}
    sentence_diversity = r.get("sentenceDiversity") if isinstance(r.get("sentenceDiversity"), dict) else {}
    dialogue_lines = r.get("dialogueLines") if isinstance(r.get("dialogueLines"), list) else []

    out: list[str] = []
    out.append("你是一位严谨的中文小说编辑与叙事要素审校专家。下面是一份由「章法」叙事要素审校台生成的审校报告。")
    out.append("请以复审编辑的身份逐条核对报告中的问题，并给出克制、可执行的修改建议或改写稿。")
    out.append("硬性要求：不得编造原文没有的人物、情节、设定与时间线；不得改变叙述人称；只针对确有依据的问题动笔。")
    out.append("")
    out.append("## 报告元信息")
    meta_block = r.get("meta") if isinstance(r.get("meta"), dict) else {}
    prompt_engine_version = str(
        r.get("engineVersion") or meta_block.get("version") or ENGINE_VERSION
    )
    prompt_generated_at = str(r.get("generatedAt") or r.get("createdAt") or "未知")
    out.append(f"- 得分（score）：{r.get('score', 0)} / 100")
    out.append(f"- 判定（verdict）：{r.get('verdictLabel', '')}（verdict: {r.get('verdict', '')}）")
    out.append(f"- 总评（summary）：{r.get('summary', '')}")
    out.append(f"- 引擎版本（engineVersion）：{prompt_engine_version}")
    out.append(f"- 生成时间（generatedAt）：{prompt_generated_at}")
    out.append("")
    out.append("## 一、作品信息")
    out.append(f"- 标题：《{title}》")
    if chapter:
        out.append(f"- 章节：{chapter}")
    out.append(f"- 字数：{r.get('wordCount', 0)} 字；段落：{r.get('paragraphCount', 0)} 段")
    out.append(f"- 配置角色：{'、'.join(str(c.get('name', '')) for c in characters) or '（未配置）'}")
    out.append("")
    out.append("## 二、审校目标")
    out.append("- 要素配比（目标 → 实测，仅列已启用要素）：")
    for share in shares:
        if not isinstance(share, dict):
            continue
        if not share.get("enabled"):
            out.append(f"  - {share.get('label', share.get('key'))}：未启用")
            continue
        out.append(
            f"  - {share.get('label', share.get('key'))}：目标 {_share_percent_text('', share.get('target', 0))}，"
            f"实测 {_share_percent_text('', share.get('actual', 0))}（{share.get('status', '')}）"
        )
    out.append(
        "  - 口径：实测占比按「归属区覆盖字数」归一（引号内对白整段、其余按小句归属），覆盖字数不等于词库命中字数；"
        "词库真实命中字数见「三、实测数据」。"
    )
    out.append("- 规则检查：")
    if rule_checks:
        for check in rule_checks:
            out.append(f"  - {check.get('label', check.get('key'))}：{STATUS_LABELS.get(check.get('status'), check.get('status'))}——{check.get('detail', '')}")
    else:
        out.append("  - 未启用写作规则检查")
    out.append("- 语言校验目标：")
    sent_rows = sentiment_check.get("rows") if isinstance(sentiment_check.get("rows"), list) else []
    target_parts = [
        f"{row.get('label', row.get('key'))}词 {row.get('target', 0)}%"
        for row in sent_rows
        if isinstance(row, dict) and row.get("enabled")
    ]
    out.append(
        f"  - 词性占比：{'、'.join(target_parts) if target_parts else '未提供'}（按已启用情感倾向归一，中性始终计入；偏差 ≤5pp 通过、6–12pp 提醒、>12pp 未通过）"
    )
    rep_share = repetition.get("share") if isinstance(repetition.get("share"), dict) else {}
    rep_count = repetition.get("count") if isinstance(repetition.get("count"), dict) else {}
    out.append(
        f"  - 用词复用：单类词频占比 ≤{rep_share.get('limit', 25)}%"
        f"（{'已启用' if rep_share.get('enabled', True) else '未启用'}；只统计长度 ≥2 的词，单类命中 ≥4 次才评估）；"
        f"单词重复次数 ≤{rep_count.get('limit', 10)} 次"
        f"（{'已启用' if rep_count.get('enabled', True) else '未启用'}；只统计长度 ≥2 的词）"
    )
    out.append(
        "  - 欧化句式：五类启发式提醒（长定语 / “的”字链 / “当……时” / 空壳动词 / “……之一”）；"
        "高置信度命中 1–4 处记提醒（warn）、≥5 处记未通过（fail），低置信度（“当……时”）仅 info、不计分；"
        + (
            "已允许非正式表达：高置信度问题降为 info 提示，不改变语言校验结论与得分"
            if informal.get("enabled")
            else "未允许非正式表达：高置信度命中 1–4 处计 warning 提醒、≥5 处判 fail（未通过）"
        )
    )
    out.append(
        "  - 非正式表达："
        + (
            "已允许（口语化、省略主语、语气词 / 口头禅与松散结构仅作提示）"
            if informal.get("enabled")
            else "未允许（按正式书面语口径检查；如为轻小说 / 网文口语可在工作台开启「允许非正式表达」）"
        )
    )
    out.append(
        "  - 逐词极性（5 级）：强正面 / 弱正面 / 中性 / 弱负面 / 强负面——与旧版 3 级（正面 / 负面 / 中性）不同；"
        "角色与场景倾向按三桶归一（正向 = 强正面 + 弱正面；负向 = 强负面 + 弱负面；中性 = 中性），"
        "只统计动作 / 神态表情 / 外貌描写 / 场景 4 个带极性库；情感 / 心理状态 / 比喻意象 3 库不标极性（null），不进三桶、不进词性占比。"
        "默认目标：角色 35/20/45、场景 20/20/60（正/中/负，可按项目覆盖）。"
    )
    if polarity_check:
        char_profiles = [p for p in (polarity_check.get("characters") or []) if isinstance(p, dict)]
        scene_profiles = [p for p in (polarity_check.get("scenes") or []) if isinstance(p, dict)]
        out.append(
            "  - 角色与场景倾向容差：±5pp 通过、6–12pp 提醒、>12pp 未通过；target>0 而 actual=0 的行未通过；"
            "totalHits=0 整组按通过且不逐桶判失败。每个角色可用 polarityEnabled 单独关闭、用 polarityTargets 覆盖自身目标（缺省沿用角色组目标），"
            "角色有效启用 = 角色组总闸 && 角色 polarityEnabled；未启用角色 / 场景仍统计但不判失败；场景仍按场景组总闸启用。"
        )
        if char_profiles:
            for profile in char_profiles:
                rows = [row for row in (profile.get("rows") or []) if isinstance(row, dict)]
                targets = "/".join(str(row.get("target", 0)) for row in rows[:3])
                out.append(
                    f"    - 角色「{profile.get('name', '')}」倾向目标（正/中/负）= {targets}%"
                    + ("" if profile.get("enabled", True) else "（该角色未启用，仅统计，不判失败）")
                )
        else:
            out.append("    - 角色倾向：未配置角色或无数据。")
        if scene_profiles:
            for profile in scene_profiles:
                rows = [row for row in (profile.get("rows") or []) if isinstance(row, dict)]
                targets = "/".join(str(row.get("target", 0)) for row in rows[:3])
                idx_text = "、".join(str(int(i) + 1) for i in (profile.get("paragraphIndexes") or []))
                out.append(
                    f"    - {profile.get('name', '')}（第 {idx_text} 段）倾向目标（正/中/负）= {targets}%"
                    + ("" if profile.get("enabled", True) else "（场景倾向未启用，仅统计，不判失败）")
                )
        else:
            out.append("    - 场景倾向：未检出连续场景片段。")
    out.append(
        "  - 句式多样性：同一滑窗（默认 5 句；对白不足 5 句时以全部对白为唯一窗口）内同一句式出现超过 2 次记违规，"
        "对白少于 2 句不判违规；上限先按 maxRepeat = min(maxRepeat, windowSize - 1) 归一（如 window 3 / maxRepeat 3 → 3 / 2）。"
        "句首锚点：对每个非空段落取第一个非空白字符，按「人物名开头（完整人名，最长优先）→ 人称代词开头（我/你/您/他/她/它/咱/这/那及复数）→ 引号开头 → 其他开头」归类；"
        "连续 w 段窗口（默认 5 段，非空段落不足 5 段且 ≥2 段时以全部段落为唯一窗口）内人物名 / 人称代词开头合计超过上限即记 opening 违规；"
        "同一句式（pattern）或同一锚点（opening）的多个滑窗违规合并为一条 issue（窗口数、涉及句数/段数与单窗峰值写入 title 与 detail，逐窗明细保留在 sentenceDiversity.patternViolations / openingViolations）；"
        "两类问题同时存在时各保留至少一条（各按上限截取、总计最多 3 条）；组关闭或段落不足 2 段时仍统计但不判失败；违规 issue 固定为 warning。"
    )
    out.append(
        "  - 言语行为：优先取该句归属区中带 speechAct 的词（source=verb），否则按引号内标点/疑问词 → 感叹 → 否定 → 默认肯定"
        "（source=punctuation 或 default）。"
    )
    out.append("- 评分权重：要素配比 35% / 角色 15% / 规则 40% / 语言校验 10%（按可用维度归一并归一化）")
    out.append("")
    out.append("## 三、实测数据")
    out.append(
        f"- 对白 {stats.get('dialogueCount', 0)} 句 / {stats.get('dialogueChars', 0)} 字；"
        f"非对白 {stats.get('nonDialogueChars', 0)} 字；词库命中 {stats.get('totalHits', 0)} 处（按词条出现次数计，非字数）"
    )
    cover_parts = [
        f"{share.get('label', share.get('key'))} {int(share.get('matchedChars', 0) or 0)}"
        for share in shares
        if isinstance(share, dict) and share.get("enabled")
    ]
    cover_total = sum(
        int(share.get("matchedChars", 0) or 0) for share in shares if isinstance(share, dict) and share.get("enabled")
    )
    out.append(f"- 要素归属区覆盖字数（配比归一用）：{'、'.join(cover_parts) or '无'}（合计 {cover_total}）")
    hit_word_chars = _report_hit_word_chars(r)
    if hit_word_chars:
        out.append(
            "- 词库真实命中字数（spans.marks 按字符去重）："
            + "、".join(f"{ELEMENT_LABELS[key]} {hit_word_chars.get(key, 0)}" for key in ELEMENT_KEYS)
            + f"（合计 {hit_word_chars.get('total', 0)}）"
        )
    else:
        out.append("- 词库真实命中字数：旧报告未提供 spans.marks，无法重算（上列覆盖字数仅用于配比归一，不等于命中字数）")
    cat_hits = stats.get("categoryHits") if isinstance(stats.get("categoryHits"), dict) else {}
    out.append(
        f"- 词库命中（7 库 / 7 词性：{'、'.join(BUILTIN_WORD_CLASS_LABELS)}）："
        + "、".join(f"{CATEGORY_LABELS[c]} {cat_hits.get(c, 0)}" for c in CATEGORY_KEYS)
    )
    sentiment = stats.get("sentiment") if isinstance(stats.get("sentiment"), dict) else {}
    polarity_dist = stats.get("polarity") if isinstance(stats.get("polarity"), dict) else {}
    out.append(
        f"- 极性分布（5 级，仅带极性 4 库，共 {stats.get('polarityHits', 0)} 处）："
        + "、".join(f"{POLARITY_LABELS[p]} {polarity_dist.get(p, 0)}" for p in POLARITY_KEYS)
    )
    out.append(
        f"- 三桶分布：正向 {sentiment.get('positive', 0)}、中性 {sentiment.get('neutral', 0)}、负向 {sentiment.get('negative', 0)}"
    )
    if sent_rows:
        actual_parts = []
        for row in sent_rows:
            if not isinstance(row, dict):
                continue
            if row.get("enabled"):
                actual_parts.append(
                    f"{row.get('label', row.get('key'))} {row.get('actual', 0)}%（目标 {row.get('target', 0)}%，命中 {row.get('count', 0)} 次，{STATUS_LABELS.get(row.get('status'), row.get('status'))}）"
                )
            else:
                actual_parts.append(f"{row.get('label', row.get('key'))} 未启用")
        out.append(f"- 词性占比实际：{'、'.join(actual_parts)}")
    out.append(f"- 单类词频占比：{rep_share.get('detail', '—')}")
    out.append(f"- 单词重复次数：{rep_count.get('detail', '—')}")
    share_over = [
        item for item in (rep_share.get("items") or []) if isinstance(item, dict) and item.get("over")
    ] if isinstance(rep_share.get("items"), list) else []
    count_over = [
        item for item in (rep_count.get("items") or []) if isinstance(item, dict) and item.get("over")
    ] if isinstance(rep_count.get("items"), list) else []
    if share_over or count_over:
        out.append("  - 复用超限词及近义建议：")
        for item in share_over:
            alts = "、".join(item.get("alternatives") or []) or "（暂无）"
            out.append(
                f"    - 单类词频占比：「{CATEGORY_LABELS.get(item.get('category'), item.get('category'))}·{item.get('word')}」"
                f"{item.get('share', 0)}%（{item.get('count', 0)}/{item.get('categoryHits', 0)}，上限 {rep_share.get('limit', 25)}%）→ 近义建议：{alts}"
            )
        for item in count_over:
            alts = "、".join(item.get("alternatives") or []) or "（暂无）"
            out.append(
                f"    - 单词重复次数：「{CATEGORY_LABELS.get(item.get('category'), item.get('category'))}·{item.get('word')}」"
                f"{item.get('count', 0)} 次（上限 {rep_count.get('limit', 10)} 次）→ 近义建议：{alts}"
            )
    else:
        out.append("  - 复用超限词：无。")
    out.append(f"- 欧化检出摘要：{europeanized.get('detail', '—')}")
    for pattern in europeanized.get("patterns") or []:
        if not isinstance(pattern, dict) or int(pattern.get("count", 0) or 0) <= 0:
            continue
        out.append(
            f"  - {pattern.get('label', pattern.get('key'))}（{pattern.get('count', 0)} 处）：{pattern.get('description', '')}"
        )
        for occ in (pattern.get("occurrences") or [])[:3]:
            if not isinstance(occ, dict):
                continue
            out.append(
                f"    - 第 {int(occ.get('paragraphIndex', 0)) + 1} 段第 {int(occ.get('start', 0)) + 1}–{int(occ.get('end', 0))} 字："
                f"「{occ.get('text', '')}」——{occ.get('note', '')}"
            )
    if europeanized.get("methodNote"):
        out.append(f"  - 口径：{europeanized.get('methodNote')}")
    out.append(
        f"- 非正式表达状态：{'已允许（allowed）' if informal.get('enabled') else '未允许（strict）'}。{informal.get('note', '')}"
    )
    for feature in informal.get("features") or []:
        if not isinstance(feature, dict):
            continue
        examples = "；".join(f"「{example}」" for example in (feature.get("examples") or [])[:2])
        out.append(
            f"  - {feature.get('label', feature.get('key'))}：{feature.get('count', 0)} 处"
            + (f"，例：{examples}" if examples else "")
        )
    for suggestion in (informal.get("suggestions") or [])[:2]:
        out.append(f"  - 非正式表达建议：{suggestion}")
    out.append("- 角色检查：")
    for character in characters:
        out.append(
            f"  - {character.get('name', '')}：出场 {character.get('appearance', 0)} 次，对白 {character.get('dialogueCount', 0)} 句，"
            f"{STATUS_LABELS.get(character.get('status'), character.get('status'))}（{character.get('note', '')}）"
        )
    out.append("- 角色与场景倾向（5 级极性 → 三桶；仅 4 个带极性库；请逐角色 / 逐场景核对并给出调整建议）：")
    profile_groups = [
        ("角色", [p for p in (polarity_check.get("characters") or []) if isinstance(p, dict)], "character"),
        ("场景", [p for p in (polarity_check.get("scenes") or []) if isinstance(p, dict)], "scene"),
    ]
    char_profile_list = profile_groups[0][1]
    out.append(
        f"  - 启用概览：角色倾向启用 {sum(1 for p in char_profile_list if p.get('enabled', True))} / {len(char_profile_list)} 位；"
        f"场景倾向{'启用' if polarity_check.get('sceneEnabled', True) else '未启用'}"
        f"（角色组总闸{'开' if polarity_check.get('characterEnabled', True) else '关'}，"
        f"逐角色 polarityEnabled 与 character.polarityTargets 生效）。"
    )
    any_profile = False
    for group_label, profiles, kind in profile_groups:
        if not profiles:
            out.append(f"  - {group_label}：无数据。")
            continue
        for profile in profiles:
            any_profile = True
            rows = [row for row in (profile.get("rows") or []) if isinstance(row, dict)]
            row_text = "、".join(
                f"{row.get('label', '')} {row.get('actual', 0)}%（目标 {row.get('target', 0)}%，偏差 {int(row.get('diff', 0)):+d}pp，"
                f"{STATUS_LABELS.get(row.get('status'), row.get('status'))}，命中 {row.get('count', 0)}）"
                for row in rows
            )
            idx_text = "、".join(str(int(i) + 1) for i in (profile.get("paragraphIndexes") or []))
            who = f"角色「{profile.get('name', '')}」" if kind == "character" else f"{profile.get('name', '')}（第 {idx_text} 段）"
            out.append(
                f"  - {who}：带极性命中 {profile.get('totalHits', 0)} 处；{row_text}；"
                f"主极性「{POLARITY_LABELS.get(profile.get('dominant') or '', '无')}」；整体倾向：{profile.get('tendencyLabel', '')}；"
                f"判定 {STATUS_LABELS.get(profile.get('status'), profile.get('status'))}"
                + (
                    ""
                    if profile.get("enabled", True)
                    else ("（该角色未启用，仅统计）" if kind == "character" else "（场景倾向未启用，仅统计）")
                )
            )
            top = [w for w in (profile.get("topWords") or []) if isinstance(w, dict)]
            if top:
                out.append(
                    "    - 高频带极性词："
                    + "、".join(
                        f"「{w.get('word', '')}」×{w.get('count', 0)}（{w.get('polarityLabel', '')}·{w.get('categoryLabel', '')}·{w.get('wordClass', '')}）"
                        for w in top[:8]
                    )
                )
            sensitive = [w for w in top if w.get("contextSensitive")]
            if sensitive:
                out.append("    - 语境敏感词（请结合语境复核实际正负）：")
                for w in sensitive[:5]:
                    examples = "；".join(
                        part for part in (w.get("contextPositive"), w.get("contextNegative")) if part
                    )
                    out.append(
                        f"      - 「{w.get('word', '')}」（{w.get('polarityLabel', '')}）：{examples or '（未提供例句）'}"
                    )
    if not any_profile:
        out.append("  - 未检出可归属的带极性词（totalHits=0 的组按通过处理，不逐桶判失败）。")
    out.append(
        f"- 未归属带极性词：{polarity_check.get('unattributed', 0)} 处（不计入任何角色 / 场景）。"
    )
    out.append(f"- 角色与场景倾向口径：{polarity_check.get('methodNote') or POLARITY_METHOD_NOTE}")
    out.append("- 句式多样性：")
    out.append(
        f"  - 状态：{'已启用' if sentence_diversity.get('enabled', True) else '未启用（仅统计，不判失败）'}；"
        f"判定 {STATUS_LABELS.get(sentence_diversity.get('status'), sentence_diversity.get('status'))}；"
        f"{sentence_diversity.get('detail', '')}"
    )
    diversity_patterns = [p for p in (sentence_diversity.get("patterns") or []) if isinstance(p, dict)]
    if diversity_patterns:
        out.append(
            "  - 句式分布："
            + "、".join(
                f"{p.get('label', '')} {p.get('count', 0)} 次（第 {'、'.join(str(int(i) + 1) for i in (p.get('lines') or []))} 句）"
                for p in diversity_patterns
            )
        )
    opening_stats = [s for s in (sentence_diversity.get("openingStats") or []) if isinstance(s, dict)]
    if opening_stats:
        out.append(
            f"  - 句首锚点（共 {sentence_diversity.get('totalParagraphs', 0)} 段，人物/代词开头 "
            f"{sentence_diversity.get('personOpeningCount', 0)} 段）："
            + "、".join(
                f"{s.get('label', '')} {s.get('count', 0)} 段"
                + (
                    f"（第 {'、'.join(str(int(i) + 1) for i in (s.get('paragraphIndexes') or []))} 段）"
                    if s.get("paragraphIndexes")
                    else ""
                )
                for s in opening_stats
            )
        )
    else:
        out.append("  - 句首锚点：旧报告未提供该统计。")
    diversity_violations = [v for v in (sentence_diversity.get("violations") or []) if isinstance(v, dict)]
    pattern_violations = sentence_diversity.get("patternViolations")
    if not isinstance(pattern_violations, list):
        pattern_violations = [v for v in diversity_violations if isinstance(v, dict) and v.get("kind", "pattern") != "opening"]
    opening_violations = sentence_diversity.get("openingViolations")
    if not isinstance(opening_violations, list):
        opening_violations = [v for v in diversity_violations if isinstance(v, dict) and v.get("kind") == "opening"]
    if pattern_violations or opening_violations:
        out.append("  - 违规窗口：")
        for violation in pattern_violations:
            out.append(
                f"    - [句式] {violation.get('detail', '')}（窗口 {violation.get('windowSize', 0)} 句，"
                f"句式「{violation.get('patternLabel', '')}」重复 {violation.get('count', 0)} 次 > 上限 {violation.get('limit', 0)}；"
                f"涉及第 {'、'.join(str(int(i) + 1) for i in (violation.get('lineIndexes') or []))} 句）"
            )
        for violation in opening_violations:
            out.append(
                f"    - [句首锚点] {violation.get('detail', '')}（窗口 {violation.get('windowSize', 0)} 段，"
                f"「{violation.get('patternLabel', OPENING_PERSON_PATTERN_LABEL)}」{violation.get('count', 0)} 次 > 上限 {violation.get('limit', 0)}；"
                f"涉及第 {'、'.join(str(int(i) + 1) for i in (violation.get('paragraphIndexes') or []))} 段）"
            )
    elif sentence_diversity.get("enabled", True):
        out.append("  - 未发现窗口内同句式过度重复或人物/代词开头过度集中。")
    else:
        out.append("  - 检查未启用，未生成违规（仍输出句式与句首锚点统计）。")
    out.append("- 言语行为与句式（逐句）：")
    speech_counts: dict[str, int] = {act: 0 for act in VALID_SPEECH_ACTS}
    speech_source_counts: dict[str, int] = {"verb": 0, "punctuation": 0, "default": 0}
    for line in dialogue_lines:
        if not isinstance(line, dict):
            continue
        act = str(line.get("speechAct", "肯定"))
        speech_counts[act] = speech_counts.get(act, 0) + 1
        source = str(line.get("speechActSource", "default"))
        speech_source_counts[source] = speech_source_counts.get(source, 0) + 1
    out.append(
        "  - 分布："
        + "、".join(f"{act} {speech_counts.get(act, 0)} 句" for act in VALID_SPEECH_ACTS)
        + f"；来源：归属动词 {speech_source_counts.get('verb', 0)}、标点/疑问词 {speech_source_counts.get('punctuation', 0)}、"
        f"默认 {speech_source_counts.get('default', 0)}"
    )
    for line in dialogue_lines:
        if not isinstance(line, dict):
            continue
        opening_label = line.get("openingLabel") or ""
        opening_word = line.get("openingWord") or ""
        opening_part = f"句首「{opening_label}（{opening_word}）」" if opening_label else "句首锚点未提供"
        out.append(
            f"  - 第 {int(line.get('index', 0)) + 1} 句（{line.get('speaker') or '未知说话人'}）："
            f"言语行为 {line.get('speechAct', '肯定')}（{line.get('speechActSource', 'default')}），"
            f"句式「{line.get('patternLabel', '')}」，{opening_part}——「{line.get('text', '')}」"
        )
    out.append("")
    out.append("## 四、待改进问题")
    if issues:
        for index, issue in enumerate(issues, 1):
            out.append(
                f"{index}. [{SEVERITY_LABELS.get(issue.get('severity'), issue.get('severity'))}] {issue.get('title', '')}"
            )
            out.append(f"   - 详情：{issue.get('detail', '')}")
            if issue.get("excerpt"):
                out.append(f"   - 原文片段：「{issue.get('excerpt', '')}」")
            if issue.get("paragraphIndex") is not None:
                out.append(f"   - 位置：第 {int(issue.get('paragraphIndex', 0)) + 1} 段")
            out.append(f"   - 建议：{issue.get('suggestion', '')}")
    else:
        out.append("无。各项检查均已通过，请重点复核是否仍有可润色的表达。")
    out.append("")
    out.append("## 五、词库命中参考（7 库 / 7 词性；词 × 次数）")
    for tag in tags:
        if not isinstance(tag, dict):
            continue
        words = tag.get("words") if isinstance(tag.get("words"), list) else []
        if not words:
            out.append(f"- {tag.get('label', tag.get('category'))}（{tag.get('hits', 0)} 处）：无")
            continue
        listing = "、".join(
            f"{w.get('word', '')}×{w.get('count', 0)}（{w.get('polarityLabel') or NO_POLARITY_LABEL}·{w.get('wordClass', '')}·{w.get('label', '')}"
            + ("·语境敏感" if w.get("contextSensitive") else "")
            + "）"
            for w in words[:20]
            if isinstance(w, dict)
        )
        more = f"…等 {len(words)} 个词" if len(words) > 20 else ""
        out.append(f"- {tag.get('label', tag.get('category'))}（{tag.get('hits', 0)} 处）：{listing}{more}")
    out.extend(_prompt_facets_lines(r))
    out.append("")
    out.append("## 六、原文")
    out.append(article if article else "（空）")
    out.append("")
    out.append("## 七、请完成")
    out.append("1. 逐条复核「四、待改进问题」是否成立；如认为某条是误报，请说明理由。")
    out.append("2. 对每个成立的问题给出「原文 → 改写」对照，改写须保持人物、情节、时间线不变，不新增设定；只改必要的句子。")
    out.append("3. 对照「二、审校目标」自检：角色名位置、说话人旁的动作/形容词归属、要素配比、词性占比、用词复用与欧化句式是否更接近目标。")
    out.append("4. 逐个角色 / 逐个场景核对「角色与场景倾向」的三桶实测与目标：说明是哪些带极性词拉高或拉低了倾向，并给出具体增删改写建议；若某组未启用，只说明现状、不要求改写。")
    out.append("5. 结合语境逐个复核「语境敏感」词：反讽、否定、假设、转述等语境下自动极性可能失准，请说明应否改判并给出依据；同时核对每句的言语行为与句式判定是否合理。")
    out.append("6. 对照「句式多样性」违规窗口，指出重复的句式结构，并给出保持情节不变、交替句式的改写建议。")
    out.append("7. 用 Markdown 返回：① 逐条复核结论；② 修改对照表；③ 修改后的对白归属自检；④ 角色 / 场景倾向与句式多样性核对表；⑤ 仍需作者确认的事项。")
    out.append("8. 不要重写全文；不要虚构原文未提供的信息。")
    if isinstance(r.get("facets"), dict):
        out.append("9. 若问题涉及氛围、题材或意象，结合「五之二、多维标签与创作约束」说明相关词的领域、意象功能、美学基调与数值极性如何影响判断；不要改变旧七库类别或旧评分。")
        out.append("10. 若「AI 语境分析」开启，逐条复核语境修正候选的改判依据（只是本地规则候选）；若关闭，只按词库基础极性判断，不得臆测未给出的语境。")
        out.append("11. 「短语结构」是启发式候选、需人工复核；「实线」旧义表示正面极性而非偏正短语；对话语气计数只作约束参考，不得为凑数量牺牲原意。")
    return "\n".join(out)


def _markdown_facets_lines(
    report: dict, heading: str = "## 十七、七维词库标签与创作约束（Taxonomy 2.0）"
) -> list[str]:
    """把 facets 写成 Markdown 章节；旧报告没有 facets 时返回空。"""
    data = report.get("facets")
    if not isinstance(data, dict):
        return []
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    dimensions = data.get("dimensions") if isinstance(data.get("dimensions"), list) else []
    labels: dict[str, dict[str, str]] = {}
    dim_rows: list[tuple[str, str]] = []
    for dim in dimensions:
        if not isinstance(dim, dict) or not isinstance(dim.get("key"), str):
            continue
        values = dim.get("values") if isinstance(dim.get("values"), (list, tuple)) else ()
        labels[dim["key"]] = {
            str(v.get("code")): str(v.get("label", v.get("code")))
            for v in values
            if isinstance(v, dict) and v.get("code") is not None
        }
        dim_rows.append(
            (
                str(dim.get("label", dim["key"])),
                "、".join(str(v.get("label", v.get("code"))) for v in values if isinstance(v, dict)),
            )
        )

    def _named(key: str, codes: Any) -> str:
        if not isinstance(codes, list) or not codes:
            return "—"
        lookup = labels.get(key, {})
        return "、".join(lookup.get(str(code), str(code)) for code in codes)

    lines: list[str] = [heading, ""]
    note = data.get("note")
    lines.append(
        "> 七维词库画像：词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性七维平权，"
        "每个词可同时命中多个标签。意象功能是逐词审定的修辞机制；未标注的数值极性为 null，不按 0 计入均值，"
        "复合极性标签单独展示。语境修正与短语结构均为启发式候选，需人工复核。"
    )
    lines.append("")
    if dim_rows:
        lines.append("### 维度定义")
        lines.append("")
        lines.append("| 维度 | 取值 |")
        lines.append("| --- | --- |")
        for label, values in dim_rows:
            lines.append(f"| {_md_cell(label)} | {_md_cell(values)} |")
        lines.append("")

    words = data.get("words") if isinstance(data.get("words"), dict) else {}
    ranked = sorted(
        ((str(word), item) for word, item in words.items() if isinstance(item, dict)),
        key=lambda pair: (-int(pair[1].get("count", 0) or 0), pair[0]),
    )
    lines.append("### 本次命中词的多维画像（按出现次数前 20）")
    lines.append("")
    if ranked:
        lines.append("| 词 | 次数 | 词性 | 描写对象 | 客观领域 | 领域细分 | 意象功能 | 美学基调 | 数值极性 |")
        lines.append("| --- | ---: | --- | --- | --- | --- | --- | --- | --- |")
        for word, item in ranked[:20]:
            fs = item.get("facets") if isinstance(item.get("facets"), dict) else None
            if not fs:
                lines.append(f"| {_md_cell(word)} | {item.get('count', 0)} | — | — | — | — | — | — | 未映射 |")
                continue
            raw_value = fs.get("polarityValue")
            if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
                value_cell = "未标注"
            else:
                value = int(raw_value)
                value_cell = f"{value:+d}（{_md_cell(_named('polarityValue', [str(value)]))}）"
            lines.append(
                f"| {_md_cell(word)} | {item.get('count', 0)} | {_md_cell(_named('pos', fs.get('pos')))} | "
                f"{_md_cell(_named('descriptionObjects', fs.get('descriptionObjects')))} | "
                f"{_md_cell(_named('domains', fs.get('domains')))} | {_md_cell(_named('domainSubdomains', fs.get('domainSubdomains')))} | {_md_cell(_named('imageryFunctions', fs.get('imageryFunctions')))} | "
                f"{_md_cell(_named('aestheticTones', fs.get('aestheticTones')))} | {value_cell} |"
            )
        lines.append("")
        if len(ranked) > 20:
            lines.append(f"（另有 {len(ranked) - 20} 个命中词未列出，完整画像见 JSON 报告 `facets.words`。）")
            lines.append("")
    else:
        lines.append("（无命中词）")
        lines.append("")

    lines.append("### 维度聚合")
    lines.append("")
    for key, title in (
        ("pos", "词性分布"),
        ("descriptionObjects", "描写对象"),
        ("domains", "客观领域"),
        ("domainSubdomains", "领域细分"),
        ("imageryFunctions", "意象功能"),
        ("aestheticTones", "美学基调"),
    ):
        rows = [row for row in (summary.get(key) or []) if isinstance(row, dict)] if isinstance(summary.get(key), list) else []
        if rows:
            lines.append(
                f"- {title}："
                + "、".join(
                    f"{row.get('label', row.get('code'))} {row.get('count', 0)} 处（{row.get('share', 0)}%）" for row in rows
                )
            )
    polarity = summary.get("polarity") if isinstance(summary.get("polarity"), dict) else {}
    pol_rows = [row for row in (polarity.get("distribution") or []) if isinstance(row, dict)]
    if pol_rows:
        average = polarity.get("average")
        lines.append(
            "- 数值极性："
            + "、".join(
                f"{row.get('label', row.get('code'))}({int(row.get('value', 0)):+d}) {row.get('count', 0)} 处" for row in pol_rows
            )
            + f"；平均极性 {average if isinstance(average, (int, float)) and not isinstance(average, bool) else '—'}"
            + f"（仅标定 {polarity.get('rated', 0)} 处；未标注 {polarity.get('unrated', 0)} 处不按 0 计入）"
        )
    effective = polarity.get("effective") if isinstance(polarity.get("effective"), dict) else {}
    if effective and effective.get("contextEnabled"):
        effective_average = effective.get("average")
        lines.append(
            f"- 语境后数值极性：平均 "
            f"{effective_average if isinstance(effective_average, (int, float)) and not isinstance(effective_average, bool) else '—'}，"
            f"候选修正计入 {effective.get('adjusted', 0)} 处。"
        )
    lines.append("")

    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    lines.append("### 语境修正候选")
    lines.append("")
    if context.get("enabled"):
        lines.append(
            f"AI 语境分析开关已开启：本地规则候选 {context.get('candidateCount', 0)} 条，"
            f"计入语境后极性 {effective.get('adjusted', 0)} 处。"
            "未调用外部大模型、未联网；以下仅为基础极性的候选修正，必须人工复核。"
        )
        lines.append("")
        items = [item for item in (context.get("items") or []) if isinstance(item, dict)]
        if items:
            lines.append("| 位置 | 词 | 基础 → 候选 | 依据 | 语境 |")
            lines.append("| --- | --- | --- | --- | --- |")
            for item in items[:20]:
                try:
                    base = int(item.get("baseValue", 0))
                    suggested = int(item.get("suggestedValue", 0))
                except (TypeError, ValueError):
                    base, suggested = 0, 0
                lines.append(
                    f"| 第 {int(item.get('paragraphIndex', 0)) + 1} 段 | {_md_cell(item.get('word', ''))} | "
                    f"{base:+d} → {suggested:+d}（{_md_cell(item.get('suggestedLabel', ''))}） | {_md_cell(item.get('basis', ''))} | "
                    f"{_md_cell(item.get('clause', ''))} |"
                )
            lines.append("")
    else:
        lines.append("AI 语境分析开关未开启：仅使用词库基础极性，不生成语境改判候选。")
        lines.append("")

    phrases = data.get("phrases") if isinstance(data.get("phrases"), dict) else {}
    phrase_items = [item for item in (phrases.get("items") or []) if isinstance(item, dict)]
    lines.append("### 短语结构候选（启发式）")
    lines.append("")
    if phrase_items:
        counts = [row for row in (phrases.get("counts") or []) if isinstance(row, dict)]
        lines.append(
            f"共 {phrases.get('total', len(phrase_items))} 处（"
            + "、".join(f"{row.get('label', row.get('code'))} {row.get('count', 0)} 处" for row in counts)
            + "）。这是启发式初筛，不是句法分析器结果；边界与切分需人工复核，不参与评分。"
        )
        lines.append("")
        lines.append("| 段 | 短语 | 类型 | 置信度 | 规则 |")
        lines.append("| ---: | --- | --- | ---: | --- |")
        for item in phrase_items[:20]:
            lines.append(
                f"| {int(item.get('paragraphIndex', 0)) + 1} | {_md_cell(item.get('text', ''))} | {_md_cell(item.get('label', ''))} | "
                f"{item.get('confidence', 0)} | {_md_cell(item.get('rule', ''))} |"
            )
        lines.append("")
        if len(phrase_items) > 20:
            lines.append(f"（另有 {len(phrase_items) - 20} 处未列出，完整列表见 JSON 报告 `facets.phrases`。）")
            lines.append("")
    else:
        lines.append("未检出可初筛的短语结构。")
        lines.append("")

    lines.append("### 创作约束提示")
    lines.append("")
    lines.append("- 偏正短语候选只作句法参考，不替代人工判断。")
    speech_counts: dict[str, int] = {}
    for line in report.get("dialogueLines") or []:
        if isinstance(line, dict):
            act = str(line.get("speechAct", "肯定"))
            speech_counts[act] = speech_counts.get(act, 0) + 1
    if speech_counts:
        lines.append(
            "- 逐句对话语气（言语行为）计数："
            + "、".join(f"{act} {count} 句" for act, count in speech_counts.items())
            + "；可作改写时的约束参考，不得为凑数量改变立场或情节。"
        )
    lines.append("- 七维标签仅用于辅助判断题材领域、美学基调与氛围；意象功能是逐词审定的修辞机制标签，空集不代表文本没有意象；不得据此虚构原文没有的情节、设定或人物关系。")
    if isinstance(note, str) and note:
        lines.append("")
        lines.append(f"> {note}")
    lines.append("")
    return lines


# ---------------------------------------------------------------------------
# Markdown 报告
# ---------------------------------------------------------------------------


def _md_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    text = text.replace("\\", "\\\\").replace("|", "\\|")
    return " ".join(text.split())


def _md_escape(value: Any) -> str:
    return str(value if value is not None else "")


def _md_polarity_cells(rows: Any) -> dict[str, str]:
    """把 profile.rows 转成 {bucket: '实测 / 目标 / 偏差（判定）'}。"""
    mapping: dict[str, str] = {}
    if not isinstance(rows, list):
        return mapping
    for row in rows:
        if not isinstance(row, dict):
            continue
        diff = int(row.get("diff", 0) or 0)
        mapping[str(row.get("key", ""))] = (
            f"{row.get('actual', 0)}% / {row.get('target', 0)}% / {diff:+d}pp"
            f"（{STATUS_LABELS.get(row.get('status'), row.get('status'))}）"
        )
    return mapping


def _md_polarity_notes(profiles: Any) -> list[str]:
    """逐角色 / 场景的高频带极性词与语境敏感例句。"""
    out: list[str] = []
    if not isinstance(profiles, list):
        return out
    for profile in profiles:
        if not isinstance(profile, dict):
            continue
        top = [w for w in (profile.get("topWords") or []) if isinstance(w, dict)]
        if not top:
            continue
        out.append(
            f"- **{profile.get('name', '')}** 高频带极性词："
            + "、".join(
                f"「{w.get('word', '')}」×{w.get('count', 0)}（{w.get('polarityLabel', '')}·"
                f"{CATEGORY_LABELS.get(w.get('category'), w.get('category'))}·{w.get('wordClass', '')}"
                + ("·语境敏感" if w.get("contextSensitive") else "")
                + "）"
                for w in top
            )
        )
        for w in top:
            if not w.get("contextSensitive"):
                continue
            examples = "；".join(part for part in (w.get("contextPositive"), w.get("contextNegative")) if part)
            out.append(
                f"  - 语境敏感「{w.get('word', '')}」（{w.get('polarityLabel', '')}）："
                f"{examples or '（未提供例句）'}——请结合语境复核实际正负。"
            )
    return out


def _v16_markdown(report: dict) -> str:
    """v1.6 的 Markdown 导出：以七维词库快照为唯一主报告。"""
    r = report
    facets = r.get("facets") if isinstance(r.get("facets"), dict) else {}
    summary = facets.get("summary") if isinstance(facets.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    polarity = summary.get("polarity") if isinstance(summary.get("polarity"), dict) else {}
    meta = r.get("meta") if isinstance(r.get("meta"), dict) else {}
    stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
    title = str(r.get("projectTitle") or r.get("title") or DEFAULT_TITLE)
    chapter = str(r.get("chapterLabel") or "")
    article = str(r.get("articleSnapshot") or "")
    engine = meta.get("engine") or ENGINE_NAME
    version = meta.get("version") or r.get("engineVersion") or ENGINE_VERSION
    subtitle_parts: list[str] = []
    if chapter:
        subtitle_parts.append(chapter)
    if r.get("createdAt"):
        subtitle_parts.append(f"审校时间 {r.get('createdAt')}")
    subtitle_parts.append(f"引擎 {engine} v{version}")
    subtitle_parts.append(f"词库 Taxonomy {facets.get('taxonomyVersion', '2.0')}")
    hit_count = int(coverage.get("markCount", summary.get("markCount", 0)) or 0)
    mapped = int(coverage.get("mappedHits", 0) or 0)
    unmapped = int(coverage.get("unmappedHits", 0) or 0)
    average = polarity.get("average")
    average_text = str(average) if isinstance(average, (int, float)) and not isinstance(average, bool) else "—"

    lines: list[str] = [
        f"# 《{title}》七维词库审校报告",
        "",
        "> " + " · ".join(subtitle_parts),
        "",
        "## 一、阅读口径",
        "",
        "本报告以七维词库快照为主口径：词性、描写对象、客观领域、领域细分、意象功能、美学基调、数值极性。",
        "每个词可以同时命中多个标签；标签用于辅助阅读、改写和提出词库缺口。词库里没有针对作品的硬性配额；工作台只按作者自己设定的目标衡量达成度，那不是文学质量评分。",
        "数值极性范围为 −3…+3；未标注是 null，不按 0 计、不参与均值；复合极性另见 polarityTags。",
        "语境修正与短语结构是本地启发式候选，必须结合原文人工复核。",
        "",
        "## 二、文本概览",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 字数 | {r.get('wordCount', 0)} 字 |",
        f"| 段落 | {r.get('paragraphCount', 0)} 段 |",
        f"| 对白 | {stats.get('dialogueCount', 0)} 句 / {stats.get('dialogueChars', 0)} 字 |",
        f"| 非对白 | {stats.get('nonDialogueChars', 0)} 字 |",
        f"| 七维词库命中 | {hit_count} 次 / {summary.get('uniqueWords', 0)} 个不同词 |",
        f"| 已映射 / 未映射 | {mapped} / {unmapped} 处 |",
        f"| 映射覆盖率 | {coverage.get('taggedRate', 0)}% |",
        f"| 已标定 / 未标注极性 | {polarity.get('rated', 0)} / {polarity.get('unrated', 0)} 处 |",
        f"| 数值极性均值（仅已标定） | {average_text} |",
        "",
    ]
    lines.extend(_markdown_facets_lines(r, heading="## 三、词库画像与创作线索"))

    lines.extend(["## 四、待核对问题", ""])
    issues = _v16_issues(r)
    if issues:
        for index, issue in enumerate(issues, 1):
            severity = SEVERITY_LABELS.get(issue.get("severity"), issue.get("severity"))
            lines.append(f"### {index}. [{severity}] {issue.get('title', '')}")
            lines.append("")
            lines.append(f"- 详情：{issue.get('detail', '')}")
            if issue.get("excerpt"):
                lines.append(f"- 原文片段：「{issue.get('excerpt', '')}」")
            if issue.get("paragraphIndex") is not None:
                lines.append(f"- 位置：第 {int(issue.get('paragraphIndex', 0)) + 1} 段")
            lines.append(f"- 建议：{issue.get('suggestion', '')}")
            lines.append("")
    else:
        lines.extend(["本次没有独立写作检查项待核对。", ""])

    from backend.taxonomy_workbench import markdown_lines as _workbench_markdown_lines  # noqa: PLC0415
    lines.extend(_workbench_markdown_lines(r.get("workbench")))
    lines.extend(["## 五、原文照录", "", article if article else "（空）", ""])
    lines.extend(
        [
            "## 六、方法与边界",
            "",
            "- 命中次数按词条出现次数计，不是字数；同一词可能命中多个维度，维度占比不互斥。",
            "- 已映射只表示词条在词库中存在；未映射词应作为待补候选，不应强行归入现有类别。",
            "- 分类与极性来自受控词表与逐词标注，仍可能有时代、体裁或语境误差；请以原文证据为准。",
            "- 语境修正候选与短语结构仅作初筛，不是外部模型判断；作者应逐条确认后再采用。",
            "",
        ]
    )
    return "\n".join(lines)


def build_markdown(report: Any) -> str:
    """把 Report 渲染为可导出的 Markdown 审校报告。"""
    r = report if isinstance(report, dict) else {}
    if _is_v16_report(r):
        return _v16_markdown(r)
    title = str(r.get("projectTitle") or r.get("title") or DEFAULT_TITLE)
    chapter = str(r.get("chapterLabel") or "")
    meta = r.get("meta") if isinstance(r.get("meta"), dict) else {}
    stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
    shares = r.get("shares") if isinstance(r.get("shares"), list) else []
    characters = r.get("characters") if isinstance(r.get("characters"), list) else []
    rule_checks = r.get("ruleChecks") if isinstance(r.get("ruleChecks"), list) else []
    language_checks = r.get("languageChecks") if isinstance(r.get("languageChecks"), list) else []
    sentiment_check = r.get("sentimentCheck") if isinstance(r.get("sentimentCheck"), dict) else {}
    repetition = r.get("repetition") if isinstance(r.get("repetition"), dict) else {}
    europeanized = r.get("europeanized") if isinstance(r.get("europeanized"), dict) else {}
    informal = r.get("informal") if isinstance(r.get("informal"), dict) else {}
    polarity_check = r.get("polarityCheck") if isinstance(r.get("polarityCheck"), dict) else {}
    sentence_diversity = r.get("sentenceDiversity") if isinstance(r.get("sentenceDiversity"), dict) else {}
    issues = r.get("issues") if isinstance(r.get("issues"), list) else []
    tags = r.get("tags") if isinstance(r.get("tags"), list) else []
    dialogue_lines = r.get("dialogueLines") if isinstance(r.get("dialogueLines"), list) else []
    strengths = r.get("strengths") if isinstance(r.get("strengths"), list) else []
    suggestions = r.get("suggestions") if isinstance(r.get("suggestions"), list) else []
    article = str(r.get("articleSnapshot") or "")

    lines: list[str] = []
    lines.append(f"# 《{title}》叙事要素审校报告")
    lines.append("")
    subtitle_parts = []
    if chapter:
        subtitle_parts.append(chapter)
    if r.get("createdAt"):
        subtitle_parts.append(f"审校时间 {r.get('createdAt')}")
    engine = meta.get("engine") or ENGINE_NAME
    version = meta.get("version") or ENGINE_VERSION
    subtitle_parts.append(f"引擎 {engine} v{version}")
    lines.append("> " + " · ".join(subtitle_parts))
    lines.append("")
    lines.append("## 一、总评")
    lines.append("")
    lines.append(f"**{r.get('score', 0)} 分 · {r.get('verdictLabel', '')}**（verdict: `{r.get('verdict', '')}`）")
    lines.append("")
    if r.get("summary"):
        lines.append(str(r.get("summary")))
        lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 字数 | {r.get('wordCount', 0)} 字 |")
    lines.append(f"| 段落 | {r.get('paragraphCount', 0)} 段 |")
    lines.append(f"| 对白 | {stats.get('dialogueCount', 0)} 句 / {stats.get('dialogueChars', 0)} 字 |")
    lines.append(f"| 非对白 | {stats.get('nonDialogueChars', 0)} 字 |")
    lines.append(
        f"| 检查项（通过 / 提醒 / 未通过） | {stats.get('pass', 0)} / {stats.get('warn', 0)} / {stats.get('fail', 0)} |"
    )
    issue_errors = [i for i in issues if isinstance(i, dict) and i.get("severity") == "error"]
    issue_warnings = [i for i in issues if isinstance(i, dict) and i.get("severity") == "warning"]
    issue_infos = [i for i in issues if isinstance(i, dict) and i.get("severity") == "info"]
    issue_cell = f"{len(issue_errors)} 项错误 / {len(issue_warnings)} 项提醒"
    if issue_infos:
        issue_cell += f" / {len(issue_infos)} 项提示"
    lines.append(f"| 问题清单（共 {len(issues)} 项） | {issue_cell} |")
    enabled_lang = [c for c in language_checks if isinstance(c, dict) and c.get("enabled", True)]
    lang_pass = sum(1 for c in enabled_lang if c.get("status") == "pass")
    lang_warn = sum(1 for c in enabled_lang if c.get("status") == "warn")
    lang_fail = sum(1 for c in enabled_lang if c.get("status") == "fail")
    if enabled_lang:
        lang_cell = f"{lang_pass}/{len(enabled_lang)} 项通过"
        if lang_warn:
            lang_cell += f"、{lang_warn} 项提醒"
        if lang_fail:
            lang_cell += f"、{lang_fail} 项未通过"
        lines.append(f"| 语言校验 | {lang_cell} |")
    sentiment = stats.get("sentiment") if isinstance(stats.get("sentiment"), dict) else {}
    lines.append(
        f"| 词库命中 | {stats.get('totalHits', 0)} 处（7 库；带极性 {stats.get('polarityHits', 0)} 处） |"
    )
    lines.append(
        f"| 三桶分布 | 正向 {sentiment.get('positive', 0)} · 中性 {sentiment.get('neutral', 0)} · 负向 {sentiment.get('negative', 0)} |"
    )
    lines.append("")

    lines.append("## 二、要素配比")
    lines.append("")
    md_hit = _report_hit_word_chars(report)

    def _md_hit_cell(key: str) -> str:
        return str(md_hit.get(key, 0)) if md_hit else "—"

    lines.append("| 要素 | 目标 | 实测 | 偏差 | 归属区覆盖字数 | 词库命中字数 | 判定 | 说明 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |")
    for share in shares:
        if not isinstance(share, dict):
            continue
        if not share.get("enabled"):
            lines.append(
                f"| {_md_cell(share.get('label', share.get('key')))} | — | — | — | {share.get('matchedChars', 0)} | "
                f"{_md_hit_cell(share.get('key', ''))} | 未启用 | 未启用 |"
            )
            continue
        diff = int(share.get("diff", 0) or 0)
        diff_text = f"{diff:+d}pp" if diff else "0"
        lines.append(
            f"| {_md_cell(share.get('label', share.get('key')))} | {share.get('target', 0)}% | {share.get('actual', 0)}% | {diff_text} | "
            f"{share.get('matchedChars', 0)} | {_md_hit_cell(share.get('key', ''))} | "
            f"{STATUS_LABELS.get(share.get('status'), share.get('status'))} | {_md_cell(share.get('note', ''))} |"
        )
    lines.append("")
    lines.append(
        "> 口径：实测占比按「归属区覆盖字数」归一（引号内对白整段、其余按小句归属），覆盖字数不等于词库命中字数；"
        "「词库命中字数」为 spans.marks 按字符去重的真实命中字数"
        + ("；本报告未提供命中明细，无法重算。" if not md_hit else "。")
    )
    lines.append("")

    lines.append("## 三、角色与对白")
    lines.append("")
    if characters:
        lines.append("| 角色 | 出场次数 | 对白句数 | 判定 | 说明 |")
        lines.append("| --- | ---: | ---: | --- | --- |")
        for character in characters:
            if not isinstance(character, dict):
                continue
            lines.append(
                f"| {_md_cell(character.get('name', ''))} | {character.get('appearance', 0)} | {character.get('dialogueCount', 0)} | "
                f"{STATUS_LABELS.get(character.get('status'), character.get('status'))} | {_md_cell(character.get('note', ''))} |"
            )
    else:
        lines.append("（未配置角色）")
    lines.append("")
    if dialogue_lines:
        shown = dialogue_lines[:30]
        lines.append(f"### 对白归属明细（共 {len(dialogue_lines)} 句，展示前 {len(shown)} 句）")
        lines.append("")
        lines.append("| # | 说话人 | 标名位置 | 动作 | 形容词 | 言语行为 | 句式 | 对白 |")
        lines.append("| ---: | --- | --- | :---: | :---: | --- | --- | --- |")
        pos_label = {"before": "引号前", "after": "引号后", "both": "前后均有", "none": "未标名"}
        for line in shown:
            if not isinstance(line, dict):
                continue
            lines.append(
                f"| {int(line.get('index', 0)) + 1} | {_md_cell(line.get('speaker') or '—')} | "
                f"{pos_label.get(line.get('namePosition'), line.get('namePosition', ''))} | "
                f"{'✓' if line.get('attributionAction') else '—'} | {'✓' if line.get('attributionAdjective') else '—'} | "
                f"{_md_cell(line.get('speechAct', '肯定'))}（{_md_cell(line.get('speechActSource', 'default'))}） | "
                f"{_md_cell(line.get('patternLabel', ''))} | "
                f"{_md_cell(line.get('text', ''))} |"
            )
        if len(dialogue_lines) > len(shown):
            lines.append("")
            lines.append(f"（其余 {len(dialogue_lines) - len(shown)} 句从略，完整数据见 JSON 报告。）")
        lines.append("")

    lines.append("## 四、规则检查")
    lines.append("")
    if rule_checks:
        lines.append("| 规则 | 结果 | 详情 |")
        lines.append("| --- | --- | --- |")
        for check in rule_checks:
            if not isinstance(check, dict):
                continue
            lines.append(
                f"| {_md_cell(check.get('label', check.get('key')))} | {STATUS_LABELS.get(check.get('status'), check.get('status'))} | {_md_cell(check.get('detail', ''))} |"
            )
    else:
        lines.append("（未启用规则检查）")
    lines.append("")

    # ---- V2 语言校验：词性占比 / 用词复用 / 欧化句式 / 非正式表达 -----------
    lines.append("## 五、词性占比")
    lines.append("")
    sent_rows = sentiment_check.get("rows") if isinstance(sentiment_check.get("rows"), list) else []
    if sent_rows:
        lines.append("| 情感倾向 | 启用 | 目标 | 实测 | 偏差 | 命中次数 | 判定 | 说明 |")
        lines.append("| --- | :---: | ---: | ---: | ---: | ---: | --- | --- |")
        for row in sent_rows:
            if not isinstance(row, dict):
                continue
            if not row.get("enabled"):
                lines.append(
                    f"| {_md_cell(row.get('label', row.get('key')))} | 否 | — | — | — | {row.get('count', 0)} | 未启用 | "
                    f"{_md_cell(row.get('note', ''))} |"
                )
                continue
            diff = int(row.get("diff", 0) or 0)
            diff_text = f"{diff:+d}pp" if diff else "0"
            lines.append(
                f"| {_md_cell(row.get('label', row.get('key')))} | 是 | {row.get('target', 0)}% | {row.get('actual', 0)}% | "
                f"{diff_text} | {row.get('count', 0)} | {STATUS_LABELS.get(row.get('status'), row.get('status'))} | "
                f"{_md_cell(row.get('note', ''))} |"
            )
        lines.append("")
        if sentiment_check.get("detail"):
            lines.append(str(sentiment_check.get("detail")))
            lines.append("")
    else:
        lines.append("（无词性占比数据）")
        lines.append("")

    lines.append("## 六、用词复用")
    lines.append("")
    rep_share = repetition.get("share") if isinstance(repetition.get("share"), dict) else {}
    rep_count = repetition.get("count") if isinstance(repetition.get("count"), dict) else {}
    lines.append("### 单类词频占比")
    lines.append("")
    lines.append(str(rep_share.get("detail", "—")))
    lines.append("")
    share_items = rep_share.get("items") if isinstance(rep_share.get("items"), list) else []
    if share_items:
        lines.append("| 类别 | 词 | 词性 | 次数 | 本类总命中 | 占比 | 上限 | 判定 | 近义替换建议 |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- |")
        for item in share_items:
            if not isinstance(item, dict):
                continue
            alternatives = "、".join(item.get("alternatives") or []) or "—"
            lines.append(
                f"| {_md_cell(CATEGORY_LABELS.get(item.get('category'), item.get('category')))} | {_md_cell(item.get('word', ''))} | "
                f"{_md_cell(item.get('wordClass', ''))} | {item.get('count', 0)} | {item.get('categoryHits', 0)} | "
                f"{item.get('share', 0)}% | {rep_share.get('limit', 25)}% | {'超限' if item.get('over') else '正常'} | "
                f"{_md_cell(alternatives)} |"
            )
    else:
        lines.append("（暂无可统计的长度 ≥2 的词频数据。）")
    lines.append("")
    lines.append("### 单词重复次数")
    lines.append("")
    lines.append(str(rep_count.get("detail", "—")))
    lines.append("")
    count_items = rep_count.get("items") if isinstance(rep_count.get("items"), list) else []
    if count_items:
        lines.append("| 类别 | 词 | 词性 | 次数 | 上限 | 判定 | 近义替换建议 |")
        lines.append("| --- | --- | --- | ---: | ---: | --- | --- |")
        for item in count_items:
            if not isinstance(item, dict):
                continue
            alternatives = "、".join(item.get("alternatives") or []) or "—"
            lines.append(
                f"| {_md_cell(CATEGORY_LABELS.get(item.get('category'), item.get('category')))} | {_md_cell(item.get('word', ''))} | "
                f"{_md_cell(item.get('wordClass', ''))} | {item.get('count', 0)} | {rep_count.get('limit', 10)} 次 | "
                f"{'超限' if item.get('over') else '正常'} | {_md_cell(alternatives)} |"
            )
    else:
        lines.append("（暂无可统计的长度 ≥2 的词频数据。）")
    lines.append("")

    lines.append("## 七、欧化句式")
    lines.append("")
    lines.append(str(europeanized.get("detail", "—")))
    lines.append("")
    patterns = europeanized.get("patterns") if isinstance(europeanized.get("patterns"), list) else []
    if patterns:
        lines.append("| 类型 | 判定 | 次数 | 说明 | 修改建议 |")
        lines.append("| --- | --- | ---: | --- | --- |")
        for pattern in patterns:
            if not isinstance(pattern, dict):
                continue
            lines.append(
                f"| {_md_cell(pattern.get('label', pattern.get('key')))} | "
                f"{STATUS_LABELS.get(pattern.get('status'), pattern.get('status'))} | {pattern.get('count', 0)} | "
                f"{_md_cell(pattern.get('description', ''))} | {_md_cell(pattern.get('suggestion', ''))} |"
            )
        lines.append("")
    if europeanized.get("methodNote"):
        lines.append(f"> 口径：{europeanized.get('methodNote')}")
        lines.append("")
    for pattern in patterns:
        if not isinstance(pattern, dict):
            continue
        occurrences = pattern.get("occurrences") if isinstance(pattern.get("occurrences"), list) else []
        if not occurrences:
            continue
        lines.append(f"### {pattern.get('label', pattern.get('key'))}（{pattern.get('count', 0)} 处）")
        lines.append("")
        for occ in occurrences:
            if not isinstance(occ, dict):
                continue
            lines.append(
                f"- 第 {int(occ.get('paragraphIndex', 0)) + 1} 段，第 {int(occ.get('start', 0)) + 1}–{int(occ.get('end', 0))} 字："
                f"「{occ.get('text', '')}」"
            )
            if occ.get("note"):
                lines.append(f"  - {occ.get('note', '')}")
        lines.append("")

    lines.append("## 八、非正式表达")
    lines.append("")
    lines.append(f"- 状态：{'已允许（allowed）' if informal.get('enabled') else '未允许（strict）'}")
    if informal.get("note"):
        lines.append(f"- 口径：{informal.get('note', '')}")
    lines.append("")
    features = informal.get("features") if isinstance(informal.get("features"), list) else []
    if features:
        lines.append("| 特征 | 次数 | 示例 |")
        lines.append("| --- | ---: | --- |")
        for feature in features:
            if not isinstance(feature, dict):
                continue
            examples = "；".join(f"「{example}」" for example in (feature.get("examples") or []))
            lines.append(
                f"| {_md_cell(feature.get('label', feature.get('key')))} | {feature.get('count', 0)} | "
                f"{_md_cell(examples) or '—'} |"
            )
        lines.append("")
    informal_suggestions = informal.get("suggestions") if isinstance(informal.get("suggestions"), list) else []
    if informal_suggestions:
        lines.append("### 建议")
        lines.append("")
        for index, item in enumerate(informal_suggestions, 1):
            lines.append(f"{index}. {item}")
        lines.append("")

    lines.append("## 九、角色与场景倾向")
    lines.append("")
    lines.append(
        "> 极性口径：逐词 5 级极性（强正面 / 弱正面 / 中性 / 弱负面 / 强负面），与旧版 3 级（正面 / 负面 / 中性）不同；"
        "三桶归一为正向（强正面 + 弱正面）/ 中性 / 负向（强负面 + 弱负面）。只统计动作、神态表情、外貌描写、场景 4 个带极性库；"
        "情感、心理状态、比喻意象 3 库不标极性（null），不参与三桶与词性占比。容差 ±5pp 通过、6–12pp 提醒、>12pp 未通过；"
        "target>0 而 actual=0 的行未通过，totalHits=0 按通过。目标按角色逐项设定（缺省沿用角色组目标）；"
        "角色有效启用 = 角色组总闸 && 角色 polarityEnabled，场景有效启用 = 场景组 enabled；"
        "未启用的角色 / 场景仍统计并显示倾向，但不判失败、不生成问题；组关闭时同样仍统计但不判失败。请结合语境复核语境敏感词。"
    )
    lines.append("")
    if polarity_check.get("detail"):
        lines.append(str(polarity_check.get("detail")))
        lines.append("")
    char_profiles = [p for p in (polarity_check.get("characters") or []) if isinstance(p, dict)]
    scene_profiles = [p for p in (polarity_check.get("scenes") or []) if isinstance(p, dict)]
    lines.append("### 角色倾向")
    lines.append("")
    if char_profiles:
        char_active = [p for p in char_profiles if p.get("enabled", True)]
        lines.append(
            f"- 启用概览：角色倾向启用 {len(char_active)} / {len(char_profiles)} 位"
            f"（未启用 {len(char_profiles) - len(char_active)} 位，仅统计不判定）；"
            f"场景倾向{'启用' if polarity_check.get('sceneEnabled', True) else '未启用'}。"
        )
        lines.append("")
        lines.append("| 角色 | 启用 | 带极性命中 | 正向（实测/目标/偏差） | 中性（实测/目标/偏差） | 负向（实测/目标/偏差） | 主倾向 | 整体倾向 | 判定 |")
        lines.append("| --- | :---: | ---: | ---: | ---: | ---: | --- | --- | --- |")
        for profile in char_profiles:
            cells = _md_polarity_cells(profile.get("rows"))
            dominant = profile.get("dominant")
            lines.append(
                f"| {_md_cell(profile.get('name', ''))} | {'是' if profile.get('enabled', True) else '否'} | "
                f"{profile.get('totalHits', 0)} | {cells.get('positive', '—')} | {cells.get('neutral', '—')} | {cells.get('negative', '—')} | "
                f"{_md_cell(POLARITY_LABELS.get(dominant, '无') if dominant else '无')} | {_md_cell(profile.get('tendencyLabel', ''))} | "
                f"{STATUS_LABELS.get(profile.get('status'), profile.get('status')) if profile.get('enabled', True) else '未启用 · 仅统计'} |"
            )
        lines.append("")
        for profile in char_profiles:
            if profile.get("detail"):
                lines.append(f"- **{_md_cell(profile.get('name', ''))}**：{profile.get('detail')}")
        lines.extend(_md_polarity_notes(char_profiles))
        lines.append("")
    else:
        lines.append("（未配置角色或无角色倾向数据）")
        lines.append("")

    lines.append("### 场景倾向")
    lines.append("")
    if scene_profiles:
        lines.append("| 场景 | 段落 | 启用 | 带极性命中 | 正向（实测/目标/偏差） | 中性（实测/目标/偏差） | 负向（实测/目标/偏差） | 主倾向 | 整体倾向 | 判定 |")
        lines.append("| --- | --- | :---: | ---: | ---: | ---: | ---: | --- | --- | --- |")
        for profile in scene_profiles:
            cells = _md_polarity_cells(profile.get("rows"))
            dominant = profile.get("dominant")
            idx_text = "、".join(str(int(i) + 1) for i in (profile.get("paragraphIndexes") or []))
            lines.append(
                f"| {_md_cell(profile.get('name', ''))} | 第 {idx_text} 段 | {'是' if profile.get('enabled', True) else '否'} | "
                f"{profile.get('totalHits', 0)} | {cells.get('positive', '—')} | {cells.get('neutral', '—')} | {cells.get('negative', '—')} | "
                f"{_md_cell(POLARITY_LABELS.get(dominant, '无') if dominant else '无')} | {_md_cell(profile.get('tendencyLabel', ''))} | "
                f"{STATUS_LABELS.get(profile.get('status'), profile.get('status')) if profile.get('enabled', True) else '未启用 · 仅统计'} |"
            )
        lines.append("")
        for profile in scene_profiles:
            if profile.get("detail"):
                lines.append(f"- **{_md_cell(profile.get('name', ''))}**：{profile.get('detail')}")
        lines.extend(_md_polarity_notes(scene_profiles))
        lines.append("")
    else:
        lines.append("（未检出场景片段）")
        lines.append("")
    lines.append(
        f"- 未归属带极性词：{polarity_check.get('unattributed', 0)} 处（不计入任何角色 / 场景）"
    )
    lines.append(
        f"- 口径：{polarity_check.get('methodNote') or POLARITY_METHOD_NOTE}"
    )
    lines.append("")

    lines.append("## 十、句式多样性")
    lines.append("")
    lines.append(str(sentence_diversity.get("detail", "—")))
    lines.append("")
    if sentence_diversity.get("methodNote"):
        lines.append(f"> 口径：{sentence_diversity.get('methodNote')}")
        lines.append("")
    diversity_patterns = [p for p in (sentence_diversity.get("patterns") or []) if isinstance(p, dict)]
    if diversity_patterns:
        lines.append("### 句式分布")
        lines.append("")
        lines.append("| 句式 | 次数 | 涉及对白（1-based 句序号） |")
        lines.append("| --- | ---: | --- |")
        for pattern in diversity_patterns:
            idx_text = "、".join(str(int(i) + 1) for i in (pattern.get("lines") or []))
            lines.append(
                f"| {_md_cell(pattern.get('label', ''))} | {pattern.get('count', 0)} | {idx_text or '—'} |"
            )
        lines.append("")
    opening_stats = [s for s in (sentence_diversity.get("openingStats") or []) if isinstance(s, dict)]
    lines.append("### 句首锚点")
    lines.append("")
    if opening_stats:
        lines.append(
            f"非空段落 {sentence_diversity.get('totalParagraphs', 0)} 段，其中人物名或人称代词开头 "
            f"**{sentence_diversity.get('personOpeningCount', 0)} 段**（character + pronoun 合计，按同一窗口规则检查）。"
        )
        lines.append("")
        lines.append("| 锚点 | 段数 | 涉及段落（1-based 段序号） |")
        lines.append("| --- | ---: | --- |")
        for stat in opening_stats:
            idx_text = "、".join(str(int(i) + 1) for i in (stat.get("paragraphIndexes") or []))
            lines.append(
                f"| {_md_cell(stat.get('label', ''))} | {stat.get('count', 0)} | {idx_text or '—'} |"
            )
        lines.append("")
    else:
        lines.append("（旧报告未提供句首锚点统计）")
        lines.append("")

    all_violations = [v for v in (sentence_diversity.get("violations") or []) if isinstance(v, dict)]
    pattern_violations = sentence_diversity.get("patternViolations")
    if not isinstance(pattern_violations, list):
        pattern_violations = [v for v in all_violations if v.get("kind", "pattern") != "opening"]
    opening_violations = sentence_diversity.get("openingViolations")
    if not isinstance(opening_violations, list):
        opening_violations = [v for v in all_violations if v.get("kind") == "opening"]

    lines.append("### 句式违规窗口（pattern）")
    lines.append("")
    if pattern_violations:
        lines.append("| 窗口（1-based 句序号） | 句式 | 重复次数 | 上限 | 说明 |")
        lines.append("| --- | --- | ---: | ---: | --- |")
        for violation in pattern_violations:
            idx_text = "、".join(str(int(i) + 1) for i in (violation.get("lineIndexes") or []))
            lines.append(
                f"| 第 {int(violation.get('startIndex', 0)) + 1}–{int(violation.get('endIndex', 0)) + 1} 句（{idx_text}） | "
                f"{_md_cell(violation.get('patternLabel', ''))} | {violation.get('count', 0)} | {violation.get('limit', 0)} | "
                f"{_md_cell(violation.get('detail', ''))} |"
            )
        lines.append("")
    elif sentence_diversity.get("enabled", True):
        lines.append("未发现窗口内同一句式过度重复。")
        lines.append("")
    else:
        lines.append("句式多样性检查未启用（仍输出句式统计，不生成违规）。")
        lines.append("")

    lines.append("### 句首锚点违规窗口（opening）")
    lines.append("")
    if opening_violations:
        lines.append("| 窗口（1-based 段序号） | 锚点 | 出现次数 | 上限 | 说明 |")
        lines.append("| --- | --- | ---: | ---: | --- |")
        for violation in opening_violations:
            idx_text = "、".join(str(int(i) + 1) for i in (violation.get("paragraphIndexes") or []))
            lines.append(
                f"| 第 {int(violation.get('startIndex', 0)) + 1}–{int(violation.get('endIndex', 0)) + 1} 段（{idx_text}） | "
                f"{_md_cell(violation.get('anchorLabel') or violation.get('patternLabel', OPENING_PERSON_PATTERN_LABEL))} | "
                f"{violation.get('count', 0)} | {violation.get('limit', 0)} | {_md_cell(violation.get('detail', ''))} |"
            )
        lines.append("")
    elif sentence_diversity.get("enabled", True):
        lines.append("未发现人物名/人称代词开头过度集中（quoted 与 other 开头不计入）。")
        lines.append("")
    else:
        lines.append("句式多样性检查未启用（仍输出句首锚点统计，不生成违规）。")
        lines.append("")

    lines.append("### 言语行为与句式（逐句）")
    lines.append("")
    if dialogue_lines:
        speech_counts: dict[str, int] = {act: 0 for act in VALID_SPEECH_ACTS}
        speech_source_counts: dict[str, int] = {"verb": 0, "punctuation": 0, "default": 0}
        for line in dialogue_lines:
            if not isinstance(line, dict):
                continue
            act = str(line.get("speechAct", "肯定"))
            speech_counts[act] = speech_counts.get(act, 0) + 1
            source = str(line.get("speechActSource", "default"))
            speech_source_counts[source] = speech_source_counts.get(source, 0) + 1
        lines.append(
            "- 言语行为分布："
            + "、".join(f"{act} {speech_counts.get(act, 0)} 句" for act in VALID_SPEECH_ACTS)
            + f"（推断来源：归属动词 {speech_source_counts.get('verb', 0)}、标点/疑问词 {speech_source_counts.get('punctuation', 0)}、"
            f"默认 {speech_source_counts.get('default', 0)}）"
        )
        lines.append("")
        lines.append("| # | 说话人 | 言语行为 | 推断来源 | 句式 | 句首锚点 | 对白 |")
        lines.append("| ---: | --- | --- | --- | --- | --- | --- |")
        for line in dialogue_lines:
            if not isinstance(line, dict):
                continue
            opening_label = line.get("openingLabel") or ""
            opening_word = line.get("openingWord") or ""
            lines.append(
                f"| {int(line.get('index', 0)) + 1} | {_md_cell(line.get('speaker') or '—')} | "
                f"{_md_cell(line.get('speechAct', '肯定'))} | {_md_cell(line.get('speechActSource', 'default'))} | "
                f"{_md_cell(line.get('patternLabel', ''))} | "
                f"{_md_cell(f'{opening_label}（{opening_word}）' if opening_label else '—')} | {_md_cell(line.get('text', ''))} |"
            )
        lines.append("")
    else:
        lines.append("（无对白）")
        lines.append("")

    lines.append("## 十一、待改进问题")
    lines.append("")
    if issues:
        for index, issue in enumerate(issues, 1):
            if not isinstance(issue, dict):
                continue
            lines.append(f"### {index}. {issue.get('title', '')}")
            lines.append("")
            lines.append(f"- 级别：{SEVERITY_LABELS.get(issue.get('severity'), issue.get('severity'))}（`{issue.get('code', '')}`）")
            if issue.get("paragraphIndex") is not None:
                pos = f"第 {int(issue.get('paragraphIndex', 0)) + 1} 段"
                if issue.get("start") is not None and issue.get("end") is not None:
                    pos += f"，第 {int(issue.get('start', 0)) + 1}–{int(issue.get('end', 0))} 字"
                lines.append(f"- 位置：{pos}")
            lines.append(f"- 详情：{issue.get('detail', '')}")
            if issue.get("excerpt"):
                lines.append(f"- 原文片段：")
                lines.append("")
                lines.append(f"  > {issue.get('excerpt', '')}")
                lines.append("")
            lines.append(f"- 修改建议：{issue.get('suggestion', '')}")
            lines.append("")
    else:
        lines.append("无待改进问题，各项检查全部通过。")
        lines.append("")

    lines.append("## 十二、词库标签与极性")
    lines.append("")
    lines.append(
        "> 词库按 7 类组织（情感、动作、神态表情、心理状态、外貌描写、场景、比喻意象），词性覆盖 7 类"
        "（形容词、动词、名词、副词、量词、介词·方位词、拟声词；v4.1 清退场景代词后「代词」0 条）。带极性 4 库（动作 / 神态表情 / 外貌描写 / 场景）"
        "标 5 级极性；情感 / 心理状态 / 比喻意象为类目定性，不标极性（null）。"
    )
    lines.append("")
    polarity_dist = stats.get("polarity") if isinstance(stats.get("polarity"), dict) else {}
    lines.append("### 极性分布（5 级，仅带极性 4 库）")
    lines.append("")
    lines.append("| 极性（5 级） | 命中次数 |")
    lines.append("| --- | ---: |")
    for polarity in POLARITY_KEYS:
        lines.append(f"| {POLARITY_LABELS[polarity]} | {polarity_dist.get(polarity, 0)} |")
    lines.append(f"| **合计** | **{stats.get('polarityHits', 0)}** |")
    lines.append("")
    lines.append("### 三桶分布（词性占比口径）")
    lines.append("")
    lines.append("| 三桶 | 命中次数 |")
    lines.append("| --- | ---: |")
    lines.append(f"| 正向（强正面 + 弱正面） | {sentiment.get('positive', 0)} |")
    lines.append(f"| 中性 | {sentiment.get('neutral', 0)} |")
    lines.append(f"| 负向（强负面 + 弱负面） | {sentiment.get('negative', 0)} |")
    lines.append("")
    for tag in tags:
        if not isinstance(tag, dict):
            continue
        words = tag.get("words") if isinstance(tag.get("words"), list) else []
        lines.append(f"### {tag.get('label', tag.get('category'))}（{tag.get('hits', 0)} 处）")
        lines.append("")
        if not words:
            lines.append("（无命中）")
            lines.append("")
            continue
        top = words[:14]
        lines.append("| 词 | 次数 | 极性（5 级） | 语境敏感 | 词性 | 标签 |")
        lines.append("| --- | ---: | --- | :---: | --- | --- |")
        for w in top:
            if not isinstance(w, dict):
                continue
            polarity_label = w.get("polarityLabel") or NO_POLARITY_LABEL
            lines.append(
                f"| {_md_cell(w.get('word', ''))} | {w.get('count', 0)} | {_md_cell(polarity_label)} | "
                f"{'语境敏感' if w.get('contextSensitive') else '—'} | "
                f"{_md_cell(w.get('wordClass', ''))} | {_md_cell(w.get('label', ''))} |"
            )
        lines.append("")
        if len(words) > len(top):
            lines.append(f"（另有 {len(words) - len(top)} 个词未列出，完整词表见 JSON 报告。）")
            lines.append("")

    lines.append("## 十三、亮点")
    lines.append("")
    for item in strengths or ["—"]:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## 十四、修改建议")
    lines.append("")
    for index, item in enumerate(suggestions or ["—"], 1):
        lines.append(f"{index}. {item}")
    lines.append("")

    lines.append("## 十五、原文照录")
    lines.append("")
    if article:
        for paragraph in _split_paragraphs(article):
            lines.append(paragraph)
            lines.append("")
    else:
        lines.append("（空）")
        lines.append("")

    lines.append("## 十六、方法与口径")
    lines.append("")
    lines.append(str(meta.get("methodNote") or METHOD_NOTE))
    lines.append("")
    lines.extend(_markdown_facets_lines(report))
    lines.append("---")
    lines.append("")
    lines.append("*本报告由「章法 · 叙事要素审校台」自动生成，评分为写作辅助参考，最终判断以作者与编辑的审读为准。*")
    lines.append("")
    return "\n".join(lines)


__all__ = ["analyze", "build_ai_prompt", "build_markdown", "normalize_project"]
