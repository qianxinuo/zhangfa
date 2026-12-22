"""章法 · 多维标签（Facets）层。

在既有「七库 × 标签 × 五级极性」的创作视角之上，为每条词条派生出可并存、
互不冲突的多维标签：

* 词性 / 结构（基础语法维度）
* 描写对象（沿用既有七库，作为创作视角）
* 客观领域 + 领域细分（世界观与专有名词维度）
* 意象功能（客观陈述 / 隐喻象征 / 氛围渲染 / 核心意象）
* 美学基调（暗黑 / 哥特 / 神圣 / 崇高 / 冷酷 / 温情 / 颓废）
* 极性数值（-2…+2，旧五级极性的数值化；情感 / 心理 / 意象由标签与精选词表补齐基值）

同时提供句级「短语结构」的保守规则检测、可选的「语境修正」本地候选规则，以及
面向报告 / Prompt 的聚合计算。本模块纯标准库、纯函数，不读写文件，不发网络请求，
不调用任何外部模型。注意：这里派生的一切都不改变旧 `build_lexicon()` 的哈希与旧
`polarityCheck` / 评分口径，仅作为额外的分析层。
"""

from __future__ import annotations

import copy
import re
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 维度元数据
# ---------------------------------------------------------------------------

POS_VALUES: tuple[dict[str, str], ...] = (
    {"code": "noun", "label": "名词", "group": "实词"},
    {"code": "verb", "label": "动词", "group": "实词"},
    {"code": "adjective", "label": "形容词", "group": "实词"},
    {"code": "adverb", "label": "副词", "group": "实词"},
    {"code": "pronoun", "label": "代词", "group": "实词"},
    {"code": "numeral", "label": "数词", "group": "实词"},
    {"code": "quantifier", "label": "量词", "group": "实词"},
    {"code": "preposition", "label": "介词（含方位词）", "group": "虚词"},
    {"code": "conjunction", "label": "连词", "group": "虚词"},
    {"code": "auxiliary", "label": "助词", "group": "虚词"},
    {"code": "particle", "label": "语气词", "group": "虚词"},
    {"code": "onomatopoeia", "label": "拟声词", "group": "其他"},
    {"code": "interjection", "label": "叹词", "group": "其他"},
)

DESCRIPTION_VALUES: tuple[dict[str, str], ...] = (
    {"code": "emotion", "label": "情感"},
    {"code": "action", "label": "动作"},
    {"code": "expression", "label": "神态"},
    {"code": "psyche", "label": "心理"},
    {"code": "appearance", "label": "外貌"},
    {"code": "scene", "label": "场景"},
    {"code": "imagery", "label": "意象"},
)

DOMAIN_VALUES: tuple[dict[str, Any], ...] = (
    {
        "code": "society",
        "label": "社会与政治",
        "subdomains": (
            {"code": "politics", "label": "政治"},
            {"code": "military", "label": "军事"},
            {"code": "law", "label": "法律"},
            {"code": "economy", "label": "经济"},
            {"code": "history", "label": "历史事件"},
        ),
    },
    {
        "code": "religion",
        "label": "宗教与神学",
        "subdomains": (
            {"code": "christian", "label": "基督教原型"},
            {"code": "myth", "label": "神话传说"},
            {"code": "occult", "label": "神秘学"},
            {"code": "ritual", "label": "仪式"},
        ),
    },
    {
        "code": "medical",
        "label": "医疗与生物",
        "subdomains": (
            {"code": "medicine", "label": "医学"},
            {"code": "anatomy", "label": "解剖"},
            {"code": "pathology", "label": "病理"},
            {"code": "genetics", "label": "基因"},
            {"code": "physiology", "label": "生理"},
        ),
    },
    {
        "code": "industry",
        "label": "工业与制造",
        "subdomains": (
            {"code": "machinery", "label": "机械"},
            {"code": "heavy", "label": "重工业"},
            {"code": "steampunk", "label": "蒸汽朋克"},
            {"code": "cyber", "label": "赛博"},
        ),
    },
    {
        "code": "nature",
        "label": "自然与地理",
        "subdomains": (
            {"code": "astronomy", "label": "天文气象"},
            {"code": "geography", "label": "地理地貌"},
            {"code": "biology", "label": "动植物"},
        ),
    },
    {
        "code": "artifact",
        "label": "人造与器物",
        "subdomains": (
            {"code": "architecture", "label": "建筑"},
            {"code": "weapon", "label": "武器"},
            {"code": "symbol", "label": "符号"},
            {"code": "daily", "label": "日常用品"},
        ),
    },
    {
        "code": "mind",
        "label": "心理与情绪（扩展）",
        "subdomains": (
            {"code": "emotion_state", "label": "情绪"},
            {"code": "psyche_state", "label": "心理状态"},
            {"code": "cognition", "label": "认知"},
        ),
    },
    {"code": "general", "label": "日常与通用（兜底）", "subdomains": ()},
)

IMAGERY_FUNCTION_VALUES: tuple[dict[str, str], ...] = (
    {"code": "objective", "label": "客观陈述"},
    {"code": "metaphor", "label": "隐喻/象征"},
    {"code": "atmosphere", "label": "氛围渲染"},
    {"code": "core", "label": "核心意象"},
)

TONE_VALUES: tuple[dict[str, str], ...] = (
    {"code": "dark", "label": "暗黑"},
    {"code": "gothic", "label": "哥特"},
    {"code": "sacred", "label": "神圣"},
    {"code": "sublime", "label": "崇高"},
    {"code": "cold", "label": "冷酷"},
    {"code": "warm", "label": "温情"},
    {"code": "decadent", "label": "颓废"},
)

POLARITY_VALUE_VALUES: tuple[dict[str, Any], ...] = (
    {"code": "strong_negative", "label": "强负面", "value": -2},
    {"code": "weak_negative", "label": "弱负面", "value": -1},
    {"code": "neutral", "label": "中性", "value": 0},
    {"code": "weak_positive", "label": "弱正面", "value": 1},
    {"code": "strong_positive", "label": "强正面", "value": 2},
)

PHRASE_VALUES: tuple[dict[str, str], ...] = (
    {"code": "subject_predicate", "label": "主谓短语"},
    {"code": "verb_object", "label": "动宾短语"},
    {"code": "modifier_head", "label": "偏正短语"},
    {"code": "verb_complement", "label": "中补短语"},
    {"code": "coordinate", "label": "联合短语"},
)

_DIMENSION_DEFS: tuple[dict[str, Any], ...] = (
    {
        "key": "pos",
        "label": "词性",
        "kind": "multi",
        "scope": "word",
        "description": "基础语法维度；由词条的 wordClass 派生并支持多词性精选（如「献祭」动词/名词）。",
        "values": POS_VALUES,
    },
    {
        "key": "descriptionObjects",
        "label": "描写对象",
        "kind": "multi",
        "scope": "word",
        "description": "沿用既有七库的创作视角；与其它维度并存，不再相互排斥。",
        "values": DESCRIPTION_VALUES,
    },
    {
        "key": "domains",
        "label": "客观领域",
        "kind": "multi",
        "scope": "word",
        "description": "世界观与专有名词维度；一个词可同时属于多个领域（如「审判」宗教/社会）。",
        "values": tuple({"code": d["code"], "label": d["label"]} for d in DOMAIN_VALUES),
    },
    {
        "key": "domainSubdomains",
        "label": "领域细分",
        "kind": "multi",
        "scope": "word",
        "description": "客观领域下的细分标签；每个值归属于一个父领域。",
        "values": tuple(
            {"code": s["code"], "label": s["label"], "domain": d["code"]}
            for d in DOMAIN_VALUES
            for s in d["subdomains"]
        ),
    },
    {
        "key": "imageryFunctions",
        "label": "意象功能",
        "kind": "multi",
        "scope": "word",
        "description": "仅比喻意象库使用：客观陈述 / 隐喻象征 / 氛围渲染 / 核心意象。",
        "values": IMAGERY_FUNCTION_VALUES,
    },
    {
        "key": "aestheticTones",
        "label": "美学基调",
        "kind": "multi",
        "scope": "word",
        "description": "题材与文风维度；可叠加（如「献祭」哥特 + 神圣）。",
        "values": TONE_VALUES,
    },
    {
        "key": "polarityValue",
        "label": "极性数值",
        "kind": "number",
        "scope": "word",
        "min": -2,
        "max": 2,
        "description": "五级极性的数值化（-2…+2）；emotion/psyche/imagery 的基值由标签与精选词表补齐，不改旧 polarityCheck 与评分。",
        "values": POLARITY_VALUE_VALUES,
    },
    {
        "key": "phraseStructures",
        "label": "短语结构",
        "kind": "multi",
        "scope": "context",
        "description": "句级浅层结构（保守规则，需人工复核）；不写入词条，只出现在报告 facets.phrases。",
        "values": PHRASE_VALUES,
    },
)

FACET_DIMENSIONS: tuple[dict[str, Any], ...] = _DIMENSION_DEFS

_DIMENSION_ORDER: dict[str, list[str]] = {
    "pos": [v["code"] for v in POS_VALUES],
    "descriptionObjects": [v["code"] for v in DESCRIPTION_VALUES],
    "domains": [d["code"] for d in DOMAIN_VALUES],
    "domainSubdomains": [s["code"] for d in DOMAIN_VALUES for s in d["subdomains"]],
    "imageryFunctions": [v["code"] for v in IMAGERY_FUNCTION_VALUES],
    "aestheticTones": [v["code"] for v in TONE_VALUES],
}


def dimensions() -> list[dict[str, Any]]:
    """返回可直接序列给前端的维度元数据副本（含 code / label / 描述）。"""
    return copy.deepcopy(list(FACET_DIMENSIONS))


# ---------------------------------------------------------------------------
# 词表：领域 / 细分 / 基调 / 意象功能 / 多词性与语境极性
# ---------------------------------------------------------------------------


def _w(text: str) -> set[str]:
    return set(text.split())


# 既有三个意象库的完整词表（与 lexicon_seed 的 imagery 条目一致）。
GOTHIC_WORDS = _w(
    """
    丧服 假面 八音盒 华尔兹 古堡 回廊 地窖 墓园 夜莺 密道 尖塔 尘埃 彩绘玻璃 拱门
    提灯 暗门 枯枝 残烛 滴水兽 烛台 煤油灯 猫头鹰 玫瑰窗 石碑 红玫瑰 舞会 荆棘 藤蔓
    血月 钟楼 铁栅 雕像 霉味 风铃 鸦群 黑猫 黑纱 城堡 塔楼 徽记 堕落 魔鬼 鬼魂 画像
    王座 魔杖 法袍
    """
)
RELIGION_WORDS = _w(
    """
    业障 佛像 修道院 光环 十字架 原罪 古刹 因果 圣像 圣光 圣杯 圣歌 圣母 壁画 天使
    天堂 奈何桥 孟婆汤 寺庙 弥撒 忏悔 念珠 恶魔 撒旦 救赎 教堂 朝圣 木鱼 梵音 洗礼
    献祭 祈祷 神像 神迹 祭坛 祷告 禅院 穹顶 符咒 经卷 羽翼 菩萨 轮回 香炉 信徒 诅咒
    祝福 审判 使徒 教士 主教 异教徒 法杖 邪神 契约 结界 符文 法阵 咒语 祭品
    """
)
DARK_WORDS = _w(
    """
    乌鸦 亡魂 匕首 厉鬼 噩梦 坟墓 墓碑 幽灵 废墟 断头台 暗影 梦魇 棺木 残垣 残骸
    毒蛇 沼泽 泥沼 深渊 灰烬 焦土 牢笼 瓦砾 白骨 绞索 腐肉 蛛网 蜘蛛 蝙蝠 血泊 锁链
    镣铐 骸骨 鬼火 鲜血 黑洞 骷髅 铁链 阴影 蛰针 蛛丝 死亡 黑暗 丧尸 魔物 亡灵 怨灵
    骨龙
    """
)

GOTHIC_NATURE = _w("夜莺 枯枝 猫头鹰 红玫瑰 荆棘 藤蔓 血月 鸦群 黑猫")
GOTHIC_RELIGION = _w("墓园 魔鬼 鬼魂 堕落")
GOTHIC_SOCIETY = _w("华尔兹 舞会 王座")
GOTHIC_INDUSTRY = _w("八音盒 钟楼")
GOTHIC_GENERAL = _w("尘埃 霉味")
GOTHIC_ARTIFACT = GOTHIC_WORDS - (
    GOTHIC_NATURE | GOTHIC_RELIGION | GOTHIC_SOCIETY | GOTHIC_INDUSTRY | GOTHIC_GENERAL
)

RELIGION_ARTIFACT = _w(
    """
    修道院 古刹 十字架 圣像 圣杯 圣母 壁画 寺庙 念珠 教堂 木鱼 香炉 神像 祭坛 禅院
    穹顶 经卷 法杖 法阵 符文 祭品 佛像 符咒 结界
    """
)
DARK_ARTIFACT = _w("匕首 墓碑 断头台 棺木 牢笼 绞索 锁链 镣铐 铁链 坟墓")
DARK_MEDICAL = _w("残骸 白骨 腐肉 血泊 骸骨 鲜血 骷髅 丧尸")
DARK_RELIGION = _w("亡魂 厉鬼 幽灵 鬼火 魔物 亡灵 怨灵 骨龙")
DARK_MIND = _w("噩梦 梦魇 暗影 阴影 死亡 黑暗")
DARK_SOCIETY = _w("断头台 牢笼 绞索 锁链 镣铐 铁链")
DARK_NATURE = DARK_WORDS - (
    DARK_ARTIFACT | DARK_MEDICAL | DARK_RELIGION | DARK_MIND | DARK_SOCIETY
)

APPEARANCE_INJURY = _w(
    """
    伤疤 刀疤 失明 拐杖 残废 残疾 毁容 淤青 独眼 畸形 疤痕 病容 病态 瘸腿 白发 纱布
    纹身 绷带 美人痣 老茧 胎记 血肉模糊 血迹 跛脚 轮椅 银发 伤口 纹路 图腾 痕迹 苍白
    鳞片 獠牙 尖耳
    """
)

ANATOMY_WORDS = _w(
    """
    五官 眉眼 鼻尖 下巴 额头 额角 侧脸 发梢 手指 掌心 锁骨 朱唇 皓齿 明眸 眉清目秀
    眉眼如画 明眸皓齿 唇红齿白
    """
)

TECH_WORDS = _w(
    """
    机械 八音盒 钟楼 铁栅 锁链 镣铐 铁链 牢笼 断头台 绞索 提灯 煤油灯 风铃 烛台
    匕首 盔甲
    """
)
SOCIETY_WORDS = _w(
    """
    审判 契约 王座 王冠 华尔兹 舞会 断头台 牢笼 锁链 镣铐 铁链 绞索 盔甲 硝烟
    剑拔弩张 杀气腾腾 危机四伏 徽记 古堡 城堡 革命 起义 帝国 政变 议会 王权 战争
    军队 军令 法庭 律法 刑罚 金币 银两 赋税 税收
    """
)
NATURE_EXTRA = _w(
    """
    花香 清香 幽香 潮气 寒气 凉意 烟尘 尘土 落叶 荷塘 树林 森林 竹林 草原 血迹? 风?
    """
)

DOMAIN_WORDS: dict[str, set[str]] = {
    "religion": RELIGION_WORDS | GOTHIC_RELIGION | DARK_RELIGION | _w("忏悔 虔诚 信仰"),
    "society": SOCIETY_WORDS,
    "medical": DARK_MEDICAL | APPEARANCE_INJURY | ANATOMY_WORDS,
    "industry": TECH_WORDS,
    "nature": GOTHIC_NATURE | DARK_NATURE | NATURE_EXTRA,
    "artifact": GOTHIC_ARTIFACT | RELIGION_ARTIFACT | DARK_ARTIFACT,
}

_TAG_FIELDS: dict[str, str] = {
    "emotion": "emotionTag",
    "action": "bodyPart",
    "expression": "expressionRegion",
    "psyche": "psycheDimension",
    "appearance": "appearanceKind",
    "scene": "sceneKind",
    "imagery": "imageryKind",
}

_POS_OVERRIDES: dict[str, tuple[str, ...]] = {
    "献祭": ("verb", "noun"),
    "洗礼": ("noun", "verb"),
    "诅咒": ("verb", "noun"),
    "审判": ("verb", "noun"),
    "救赎": ("verb", "noun"),
    "忏悔": ("verb", "noun"),
    "祈祷": ("verb", "noun"),
    "祷告": ("verb", "noun"),
    "祝福": ("verb", "noun"),
    "机械": ("adjective", "noun"),
    "绝望": ("adjective", "verb"),
    "微笑": ("verb", "noun"),
    "苦笑": ("verb", "noun"),
    "轻笑": ("verb", "noun"),
    "冷笑": ("verb", "noun"),
    # 以下为常见自拟/领域词预留；不在内置库时不会影响任何统计。
    "电焊": ("verb", "noun"),
    "手术": ("noun", "verb"),
    "革命": ("noun", "verb"),
    "石桌": ("noun",),
    "齿轮": ("noun",),
    "炼狱": ("noun",),
    "义体": ("noun", "adjective"),
    "蒸汽机": ("noun",),
    "起义": ("verb", "noun"),
    "帝国": ("noun",),
    "冥河": ("noun",),
    "三叉戟": ("noun",),
    "五角星": ("noun",),
    "病变": ("noun", "verb"),
    "解剖": ("verb", "noun"),
    "血液": ("noun",),
}

_WORD_CLASS_TO_POS: dict[str, str] = {
    "名词": "noun",
    "动词": "verb",
    "形容词": "adjective",
    "副词": "adverb",
    "代词": "pronoun",
    "数词": "numeral",
    "量词": "quantifier",
    "介词/方位词": "preposition",
    "拟声词": "onomatopoeia",
    "连词": "conjunction",
    "助词": "auxiliary",
    "语气词": "particle",
    "叹词": "interjection",
}

# 领域细分。值为「父领域 -> 词集」；derive 时会把父领域自动补入 domains。
_SUBDOMAIN_PARENT: dict[str, str] = {
    s["code"]: d["code"] for d in DOMAIN_VALUES for s in d["subdomains"]
}
_SUBDOMAIN_WORDS: dict[str, set[str]] = {
    "politics": _w("王座 王冠 审判 契约 徽记 古堡 城堡 革命 起义 帝国 政变 议会 王权"),
    "law": _w("审判 契约 断头台 牢笼 锁链 镣铐 铁链 绞索 原罪 法庭 律法 刑罚"),
    "military": _w("盔甲 匕首 硝烟 剑拔弩张 杀气腾腾 危机四伏 战争 军队 军令 炮火"),
    "economy": _w("契约 交易 银两 金币 税收 赋税 生意 买卖"),
    "history": _w("古堡 城堡 王座 王冠 徽记 舞会 华尔兹 帝国 王朝 传说"),
    "christian": _w(
        "十字架 教堂 修道院 圣母 圣歌 弥撒 主教 教士 使徒 异教徒 原罪 救赎 洗礼 "
        "朝圣 祈祷 忏悔 祷告 祝福 天使 天堂 圣杯 圣像 圣光 神迹 光环"
    ),
    "myth": _w(
        "业障 佛像 古刹 因果 奈何桥 孟婆汤 寺庙 木鱼 梵音 禅院 菩萨 轮回 香炉 "
        "神像 羽翼 光环 神迹 天堂 天使 鬼魂 亡灵 幽灵 亡魂 坟墓 墓碑 墓园 魔物 骨龙"
    ),
    "occult": _w(
        "符咒 法阵 法杖 邪神 结界 符文 咒语 恶魔 撒旦 魔鬼 鬼魂 亡灵 怨灵 厉鬼 幽灵 "
        "亡魂 鬼火 骨龙 魔物 丧尸 堕落"
    ),
    "ritual": _w(
        "献祭 洗礼 朝圣 弥撒 祈祷 忏悔 祷告 祝福 念珠 祭坛 祭品 香炉 法阵 符咒 咒语 "
        "法杖 魔杖 圣歌 圣杯 圣像 神像 佛像 木鱼 梵音 轮回"
    ),
    "medicine": _w("纱布 绷带 拐杖 轮椅 手术 解剖 病变 血液"),
    "anatomy": ANATOMY_WORDS | _w("骸骨 骷髅 白骨 残骸 鲜血 血泊 腐肉 伤口 伤疤 疤痕"),
    "pathology": APPEARANCE_INJURY | DARK_MEDICAL,
    "genetics": _w("畸形 鳞片 獠牙 尖耳 胎记 美人痣"),
    "physiology": _w("苍白 病容 病态 冷汗 虚弱"),
    "machinery": _w("机械 八音盒 钟楼 铁栅 风铃 义体 齿轮 流水线 蒸汽机 电焊"),
    "heavy": _w("锁链 镣铐 铁链 牢笼 断头台 绞索 匕首 盔甲 铁栅 铁轨 锅炉 工厂"),
    "steampunk": _w("钟楼 煤油灯 提灯 八音盒 蒸汽机 齿轮 铁轨"),
    "cyber": _w("机械 义体 芯片 电路 机械臂 流水线 终端 霓虹"),
    "astronomy": _w(
        "血月 黑洞 星空 繁星 夜空 月亮 月华 月色 月光 星光 晚霞 夕晖 余晖 晨曦 晨辉 曙光"
    ),
    "geography": _w(
        "废墟 残垣 焦土 灰烬 瓦砾 沼泽 泥沼 山峦 山谷 山顶 山脚 山坳 山坡 悬崖 峭壁 "
        "田野 草原 森林 树林 竹林 河岸 河流 溪流 海面 沙滩 潮水 码头 林间"
    ),
    "biology": _w(
        "夜莺 枯枝 猫头鹰 红玫瑰 荆棘 藤蔓 鸦群 黑猫 毒蛇 蜘蛛 蝙蝠 蛰针 蛛网 蛛丝 "
        "乌鸦 树林 森林 竹林 荷塘 落叶 草原"
    ),
    "architecture": _w(
        "古堡 回廊 地窖 密道 尖塔 彩绘玻璃 拱门 暗门 滴水兽 玫瑰窗 石碑 钟楼 铁栅 "
        "城堡 塔楼 雕像 墓园 寺庙 古刹 教堂 修道院 禅院 穹顶 祭坛 王座 画像 墓碑 坟墓 棺木"
    ),
    "weapon": _w("匕首 法杖 魔杖 断头台 绞索 锁链 镣铐 铁链 盔甲"),
    "symbol": _w("十字架 圣杯 圣像 王冠 徽记 王座 法袍 黑纱 丧服 假面 画像 符文 符咒"),
    "daily": _w(
        "假面 提灯 烛台 煤油灯 风铃 八音盒 香炉 念珠 木鱼 经卷 祭品 纱布 绷带 拐杖 "
        "轮椅 丧服 黑纱 法袍 王冠 盔甲 玉佩 香囊 戒指 眼镜 项链 面纱"
    ),
    # 以下三个由 category/tag 自动补，不在此列词表。
    "emotion_state": set(),
    "psyche_state": set(),
    "cognition": set(),
}

_CORE_WORDS = _w(
    "深渊 血月 圣光 救赎 献祭 诅咒 王座 骸骨 骷髅 白骨 恶魔 撒旦 十字架 魔鬼 邪神 "
    "原罪 审判 契约 梦魇 红玫瑰 黑猫 乌鸦 骨龙 鬼火 黑洞 死亡 黑暗 牢笼 骸骨"
)
_METAPHOR_WORDS = _w(
    "荆棘 牢笼 锁链 镣铐 铁链 断头台 绞索 毒蛇 沼泽 泥沼 噩梦 坟墓 墓碑 棺木 废墟 "
    "残垣 焦土 灰烬 瓦砾 阴影 暗影 蛛网 蛛丝 蛰针 假面 丧服 黑纱 残烛 枯枝 藤蔓 血泊 "
    "鲜血 腐肉 丧尸 幽灵 亡魂 魔鬼 撒旦 邪神 诅咒 献祭 原罪 业障 瘴气"
)
_OBJECTIVE_WORDS = (
    RELIGION_ARTIFACT
    | GOTHIC_ARTIFACT
    | DARK_ARTIFACT
    | GOTHIC_NATURE
    | DARK_NATURE
    | _w("教堂 修道院 古刹 寺庙 禅院 祭坛 城堡 古堡 钟楼 墓园 坟墓 墓碑 棺木")
)

_TONE_WORDS: dict[str, set[str]] = {
    "dark": DARK_WORDS
    | _w(
        "绝望 恐惧 愤怒 悲伤 痛苦 厌恶 愧疚 焦虑 阴森 阴冷 死寂 死气沉沉 压抑 凄凉 "
        "凄惨 苍凉 荒凉 萧瑟 萧索 破败 狼藉不堪 满目疮痍 骇人 惊悚 窒息 人间地狱 "
        "危机四伏 杀气腾腾 风声鹤唳 暗流涌动 硝烟 诡异 诡秘 冷清 清冷 残破 苍白 颓废 "
        "堕落 畸形 残废 残疾 伤疤 刀疤 血迹 荒无人烟 幽暗 昏暗 惨白 阴森恐怖 残酷 残忍"
    ),
    "gothic": GOTHIC_WORDS,
    "sacred": _w(
        "圣光 圣歌 圣杯 圣像 圣母 神迹 天使 天堂 救赎 祝福 祈祷 祷告 弥撒 洗礼 献祭 "
        "祭坛 朝圣 光环 羽翼 十字架 教堂 修道院 神圣 圣洁 庄严 肃穆 虔诚 救赎 阿门 圣经"
    ),
    "sublime": _w(
        "苍穹 浩瀚 巍峨 壮丽 宏伟 肃穆 庄严 崇高 神圣 永恒 天地 星空 云海 群山 山峦 "
        "磅礴 惊心动魄 震撼 敬畏 叹为观止 史诗 命运 黎明 曙光 破晓 涅槃 升华 圣光 舍生取义"
    ),
    "cold": _w(
        "机械 冰冷 阴冷 清冷 冷清 冷光 寒光 铁栅 锁链 镣铐 铁链 牢笼 断头台 绞索 "
        "盔甲 匕首 苍白 冷硬 冷漠 冷酷 冷淡 漠然 阴森 幽暗 铁石心肠 面无表情 齿轮 蒸汽"
    ),
    "warm": _w(
        "温暖 温柔 暖意 暖融融 暖光 炉火 烛光 灯火 炊烟 团圆 温馨 祥和 其乐融融 "
        "喜气洋洋 欢声笑语 花香 清香 香甜 明媚 明亮 慈祥 慈爱 亲切 幸福 喜悦 爱意 "
        "甜蜜 依恋 眷恋 思念 安宁 安心 释然 希望 憧憬 感动 感激 感恩 亲昵 贴心 疼爱 宠爱 关怀"
    ),
    "decadent": _w(
        "颓废 颓唐 萎靡 萎靡不振 颓丧 堕落 奢靡 奢华 破败 腐朽 糜烂 病态 病容 苍白 "
        "倦怠 慵懒 无精打采 麻木 空洞 荒凉 残破 萧瑟 纸醉金迷 醉生梦死 沉沦 放纵 迷离 迷惘"
    ),
}

_EMOTION_TONES: dict[str, tuple[str, ...]] = {
    "喜悦": ("warm",),
    "爱意": ("warm",),
    "期待": ("warm",),
    "平静": ("warm",),
    "愤怒": ("dark",),
    "悲伤": ("dark",),
    "恐惧": ("dark",),
    "厌恶": ("dark",),
    "愧疚": ("dark",),
    "焦虑": ("dark",),
    "惊讶": (),
    "怅然": ("dark",),
    "羞耻/尴尬": ("dark",),
    "轻蔑/鄙视": ("dark",),
    "感动/感激": ("warm",),
    "孤独/疏离": ("dark",),
    "希望/憧憬": ("warm",),
    "自豪/骄傲": ("warm",),
    "嫉妒/羡慕": ("dark",),
    "同情/怜悯": ("dark",),
    "敬畏/震撼": ("sublime",),
    "好奇/兴趣": ("warm",),
    "委屈": ("dark",),
    "矛盾/纠结": ("dark",),
    "麻木/空洞": ("dark", "decadent"),
}

_EMOTION_POLARITY: dict[str, int] = {
    "喜悦": 2,
    "爱意": 2,
    "期待": 1,
    "平静": 1,
    "愤怒": -2,
    "悲伤": -2,
    "恐惧": -2,
    "厌恶": -2,
    "愧疚": -2,
    "焦虑": -2,
    "惊讶": 0,
    "怅然": -1,
    "羞耻/尴尬": -1,
    "轻蔑/鄙视": -2,
    "感动/感激": 2,
    "孤独/疏离": -1,
    "希望/憧憬": 2,
    "自豪/骄傲": 2,
    "嫉妒/羡慕": -1,
    "同情/怜悯": -1,
    "敬畏/震撼": 1,
    "好奇/兴趣": 1,
    "委屈": -1,
    "矛盾/纠结": -1,
    "麻木/空洞": -1,
}

_POLARITY_VALUE: dict[str, int] = {
    "strong_positive": 2,
    "weak_positive": 1,
    "neutral": 0,
    "weak_negative": -1,
    "strong_negative": -2,
}

_IMAGERY_POLARITY_OVERRIDES: dict[str, int] = {
    # 宗教意象：默认 0；正向词/负向词/中性器物精选。
    "圣光": 2,
    "圣歌": 1,
    "圣杯": 1,
    "圣像": 1,
    "圣母": 1,
    "救赎": 2,
    "祝福": 2,
    "神迹": 2,
    "天使": 2,
    "天堂": 2,
    "羽翼": 1,
    "光环": 1,
    "朝圣": 1,
    "祈祷": 1,
    "祷告": 1,
    "洗礼": 1,
    "弥撒": 1,
    "救赎": 2,
    "诅咒": -2,
    "恶魔": -2,
    "撒旦": -2,
    "邪神": -2,
    "原罪": -1,
    "业障": -1,
    "献祭": -1,
    "审判": -1,
    "魔鬼": -2,
    "堕落": -2,
    "亡灵": -1,
    "怨灵": -2,
    "厉鬼": -2,
    "幽灵": -1,
    "亡魂": -1,
    "鬼魂": -1,
    "丧尸": -2,
    "魔物": -1,
    "骨龙": -1,
    "血月": -2,
    "丧服": -1,
    "假面": -1,
    "地窖": -1,
    "墓园": -1,
    "霉味": -1,
    "鸦群": -1,
    "残烛": -1,
    "铁栅": -1,
    "黑纱": -1,
    "古堡": 0,
    "王座": 0,
    "钟楼": 0,
    "红玫瑰": 1,
    "华尔兹": 1,
    "舞会": 1,
    "十字架": 0,
    "教堂": 0,
    "修道院": 0,
    "寺庙": 0,
}

_PSYCHE_POLARITY_OVERRIDES: dict[str, int] = {
    "坚决": 2,
    "坚定": 2,
    "坚毅": 2,
    "果断": 2,
    "振作": 2,
    "释怀": 2,
    "顿悟": 2,
    "恍然大悟": 2,
    "茅塞顿开": 2,
    "百折不挠": 2,
    "矢志不渝": 2,
    "持之以恒": 2,
    "顽强": 2,
    "决心": 2,
    "决意": 2,
    "下定决心": 2,
    "相信": 1,
    "信任": 1,
    "领悟": 1,
    "洞察": 1,
    "洞悉": 1,
    "看穿": 1,
    "识破": 1,
    "克制": 1,
    "定力": 1,
    "忍耐": 1,
    "耐心": 1,
    "专心": 1,
    "隐忍": 1,
    "坚持": 1,
    "放弃": -2,
    "屈服": -2,
    "妥协": -2,
    "退缩": -2,
    "半途而废": -2,
    "犹豫不决": -2,
    "动摇": -1,
    "犹豫": -1,
    "迟疑": -1,
    "踌躇": -1,
    "怀疑": -1,
    "疑虑": -1,
    "猜疑": -1,
    "狐疑": -1,
    "走神": -1,
    "心不在焉": -1,
    "胡思乱想": -1,
    "犯糊涂": -1,
}

_TONE_FOR_NON_EMOTION = {"dark": "dark", "warm": "warm"}


# 用于自拟词的领域关键词推导（保守：只做正向识别，不覆盖已有精选映射）。
_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "industry": ("焊", "齿轮", "蒸汽", "流水线", "义体", "机械", "工厂", "引擎", "锅炉", "铁轨", "电路", "芯片"),
    "medical": ("手术", "解剖", "病变", "血液", "基因", "细胞", "病房", "绷带", "伤口", "器官", "脉搏", "残肢"),
    "society": ("革命", "起义", "帝国", "审判", "契约", "政治", "战争", "军团", "法庭", "律法", "税收", "议会", "王权"),
    "religion": ("献祭", "洗礼", "圣", "神", "佛", "教", "祈祷", "诅咒", "祭", "魂", "灵", "鬼", "魔", "教堂", "修道院"),
    "nature": ("月", "星", "雨", "雪", "风", "雾", "山", "河", "海", "树", "花", "草", "鸟", "鸦", "兽", "洞", "渊", "谷"),
    "artifact": ("桌", "椅", "门", "窗", "船", "灯", "剑", "刀", "枪", "甲", "冠", "塔", "城", "墙", "桥", "杯", "镜", "面具", "法杖"),
}

_NEGATION_CHARS = "不没未别无莫"
_SMILE_RE = re.compile(r"^地?(?:[，,、\s]*)(?:苦|轻|冷|微|淡|浅)?笑")

# 句子 / 分句边界：短语检测不跨句，不跨引号外的大标点。
_CLAUSE_STOP = set("。！？!?；;，,、\n\r“”\"「」『』‘’：:")


def _ordered(key: str, values: Iterable[str]) -> list[str]:
    order = {code: i for i, code in enumerate(_DIMENSION_ORDER.get(key, []))}
    return sorted(set(values), key=lambda c: (order.get(c, 999), c))


def _tag_of(entry: Mapping[str, Any]) -> str:
    category = entry.get("category")
    tag = entry.get("label")
    if not isinstance(tag, str) or not tag:
        field = _TAG_FIELDS.get(str(category))
        if field:
            tag = entry.get(field)
    return tag.strip() if isinstance(tag, str) else ""


def _subdomains_for(word: str, category: str, tag: str) -> set[str]:
    subs: set[str] = set()
    for code, words in _SUBDOMAIN_WORDS.items():
        if word in words:
            subs.add(code)
    if category == "emotion":
        subs.add("emotion_state")
    elif category == "psyche":
        if tag in ("意志", "动机"):
            subs.add("psyche_state")
        elif tag in ("认知", "感知"):
            subs.add("cognition")
    elif category == "scene":
        if tag == "氛围基调":
            subs.add("emotion_state")
        elif tag == "天象气候":
            subs.add("astronomy")
        elif tag == "地理空间":
            subs.add("geography")
        elif tag == "光线色彩" and word in _SUBDOMAIN_WORDS["astronomy"]:
            subs.add("astronomy")
    elif category == "appearance":
        if tag == "服饰":
            subs.add("daily")
        elif tag == "伤残/特征":
            subs.add("pathology")
    # 既有人造物 / 服饰：补 artifact 父领域由调用方根据子领域完成。
    if category == "imagery" and not subs:
        if tag == "宗教意象":
            subs.add("ritual")
        elif tag == "暗黑意象":
            subs.add("emotion_state")
        else:
            subs.add("daily")
    return subs


def _polarity_for(entry: Mapping[str, Any], category: str, tag: str, word: str) -> tuple[int, str]:
    """返回 (polarityValue, basis)。basis ∈ lexicon / tag / curated / default。"""
    if category in ("action", "expression", "appearance", "scene"):
        raw = entry.get("polarity")
        if raw in _POLARITY_VALUE:
            return _POLARITY_VALUE[raw], "lexicon"
        return 0, "default"
    if category == "emotion":
        if tag in _EMOTION_POLARITY:
            return _EMOTION_POLARITY[tag], "tag"
        return 0, "default"
    if category == "imagery":
        if word in _IMAGERY_POLARITY_OVERRIDES:
            return _IMAGERY_POLARITY_OVERRIDES[word], "curated"
        if tag == "宗教意象":
            return 0, "default"
        if tag == "哥特意象":
            return -1, "default"
        if tag == "暗黑意象":
            return -2, "default"
        return 0, "default"
    if category == "psyche":
        if word in _PSYCHE_POLARITY_OVERRIDES:
            return _PSYCHE_POLARITY_OVERRIDES[word], "curated"
        return 0, "default"
    return 0, "default"


def derive_entry_facets(entry: Mapping[str, Any]) -> dict[str, Any]:
    """为单条词库词条派生多维多标签；纯函数，不修改入参。"""
    word = entry.get("word")
    word = word.strip() if isinstance(word, str) else ""
    category = entry.get("category")
    category = category if isinstance(category, str) else ""
    tag = _tag_of(entry)
    word_class = entry.get("wordClass")
    word_class = word_class if isinstance(word_class, str) else ""

    # --- 词性：多词性精选 > wordClass 派生；自拟新词按领域关键词补充 ---
    pos = list(_POS_OVERRIDES.get(word, ()))
    if not pos:
        mapped = _WORD_CLASS_TO_POS.get(word_class)
        if mapped:
            pos.append(mapped)
    if not pos:
        pos.append("noun")

    description = [category] if category in {v["code"] for v in DESCRIPTION_VALUES} else []

    # --- 领域：精选词表 + 类别缺省 + 子领域反推父领域 ---
    domains: set[str] = set()
    for code, words in DOMAIN_WORDS.items():
        if word in words:
            domains.add(code)
    if category in ("emotion", "psyche", "expression"):
        domains.add("mind")
    if category == "scene":
        if tag in ("天象气候", "地理空间", "光线色彩", "声响环境"):
            domains.add("nature")
        elif tag == "时间节律":
            domains.add("general")
    elif category == "appearance":
        if tag == "服饰":
            domains.add("artifact")
        elif tag == "伤残/特征":
            domains.add("medical")
    elif category == "action":
        domains.add("general")
    elif category == "imagery" and not domains:
        domains.add({"宗教意象": "religion", "哥特意象": "artifact", "暗黑意象": "general"}.get(tag, "general"))

    # 自拟词没有内置词表时，用关键词保守推导（只扩不缩）。
    if not domains or domains == {"general"}:
        for code, keywords in _DOMAIN_KEYWORDS.items():
            if any(k in word for k in keywords):
                domains.add(code)

    subs = _subdomains_for(word, category, tag)
    for code in subs:
        parent = _SUBDOMAIN_PARENT.get(code)
        if parent:
            domains.add(parent)
    if not domains:
        domains.add("general")
    # 只保留合法领域。
    domains &= set(_DIMENSION_ORDER["domains"])

    # --- 意象功能（仅 imagery） ---
    if category == "imagery":
        if word in _CORE_WORDS:
            functions = ["core"]
        elif word in _METAPHOR_WORDS:
            functions = ["metaphor"]
        elif word in _OBJECTIVE_WORDS:
            functions = ["objective"]
        else:
            functions = ["atmosphere"]
    else:
        functions = []

    # --- 数值极性与基调 ---
    polarity_value, basis = _polarity_for(entry, category, tag, word)
    tones: set[str] = set()
    for code, words in _TONE_WORDS.items():
        if word in words:
            tones.add(code)
    if category == "emotion":
        tones.update(_EMOTION_TONES.get(tag, ()))
    else:
        if polarity_value <= -1:
            tones.add("dark")
        elif polarity_value >= 1:
            tones.add("warm")

    return {
        "pos": _ordered("pos", pos),
        "descriptionObjects": _ordered("descriptionObjects", description),
        "domains": _ordered("domains", domains),
        "domainSubdomains": _ordered("domainSubdomains", subs),
        "imageryFunctions": _ordered("imageryFunctions", functions),
        "aestheticTones": _ordered("aestheticTones", tones),
        "polarityValue": int(polarity_value),
        "polarityBasis": basis,
    }


# ---------------------------------------------------------------------------
# 词库级 Facet 目录（供 bootstrap 与前端「多维标签」视图）
# ---------------------------------------------------------------------------


def _count_values(entries: Mapping[str, Mapping[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for facet in entries.values():
        raw = facet.get(key)
        if isinstance(raw, list):
            for code in raw:
                counts[str(code)] = counts.get(str(code), 0) + 1
        elif isinstance(raw, int) and not isinstance(raw, bool):
            code = str(raw)
            counts[code] = counts.get(code, 0) + 1
    return counts


def build_catalog(lexicon: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """构造全量多维度目录：{id: {word, ...facets}} + 维度元数据 + 统计。

    词库为不可信输入边界：仅接受带 id / word / category 的对象，其余忽略；不修改原对象。
    """
    entries: dict[str, dict[str, Any]] = {}
    for entry in lexicon or ():
        if not isinstance(entry, Mapping):
            continue
        entry_id = entry.get("id")
        word = entry.get("word")
        if not isinstance(entry_id, str) or not entry_id or not isinstance(word, str):
            continue
        derived = derive_entry_facets(entry)
        derived["word"] = word
        derived["category"] = str(entry.get("category") or "")
        entries[entry_id] = derived

    stats_values: dict[str, dict[str, int]] = {}
    for dim in _DIMENSION_DEFS:
        key = dim["key"]
        if key == "phraseStructures":
            continue
        stats_values[key] = _count_values(entries, key)
    polarity_counts = stats_values.pop("polarityValue", {})
    polarity_total = sum(polarity_counts.values())
    polarity_sum = sum(int(k) * v for k, v in polarity_counts.items() if k.lstrip("-").isdigit())
    stats: dict[str, Any] = {
        "entryCount": len(entries),
        "values": stats_values,
        "polarity": {
            "distribution": {
                code: int(polarity_counts.get(str(value), 0))
                for value, code in ((-2, "strong_negative"), (-1, "weak_negative"), (0, "neutral"), (1, "weak_positive"), (2, "strong_positive"))
            },
            "average": round(polarity_sum / polarity_total, 3) if polarity_total else 0.0,
            "rated": polarity_total,
        },
    }
    return {
        "schemaVersion": SCHEMA_VERSION,
        "dimensions": dimensions(),
        "entries": entries,
        "stats": stats,
    }


def _value_label(dimension: str, code: str) -> str:
    for dim in _DIMENSION_DEFS:
        if dim["key"] == dimension:
            for value in dim.get("values", ()):
                if value.get("code") == code:
                    return str(value.get("label", code))
            break
    return code


# ---------------------------------------------------------------------------
# 句级短语结构（保守规则，明确标注需人工复核）
# ---------------------------------------------------------------------------

_SP_PRONOUN = r"(?:我们|你们|他们|她们|它们|咱们|我|你|您|他|她|它)"
_SP_VERB = (
    r"(?:说|问|道|笑|哭|叹|看|望|盯|走|跑|站|坐|握|按|抬|转|点|摇|皱|低|沉|起|来|去|"
    r"抱|推|拉|接|放|捏|攥|抿|凑|退|靠|停|听|想|觉|感|知|等|找|追|躲|藏|醒|睡|笑|喊|叫|答|回)"
)
_SP_RE = re.compile(
    _SP_PRONOUN + r"[^，,。！？!?；;：:\n“”\"「」『』]{0,7}?" + _SP_VERB
)
_CLAUSE_CHARS = r"[^，,。！？!?；;：:\n“”\"「」『』]"
_MOD_STOP_CHARS = "了着过又也还都很更最不没在把被就才只先已正将要去来说道问看望走站坐笑哭叹盯握按抬转点摇皱低沉起"
_MOD_LEFT_BAD = set("把被让给对向从在是了着过很更最不要会能想说看听走站坐笑哭握牵惊按抬转点摇皱低沉默盯望回来去出进上下放辞等住起真")
_MOD_ALLOW_NO = ("没有署名",)
_MOD_RE = re.compile(
    r"[\u4e00-\u9fff]{1,4}(?:的|地)"
    r"[\u4e00-\u9fff]{1,2}"
    r"(?=$|[，,。！？!?；;：:\n“”\"「」『』]|[" + _MOD_STOP_CHARS + r"])"
)
_VO_RE = re.compile(
    r"(?:看见|看到|听见|听到|按住|握紧|握住|攥紧|攥着|捏紧|接过|递出|放下|抬起|抬眼|回头|低头|"
    r"摇头|点头|皱眉|抿嘴|开口|盯着|望着|看着|望向|走向|走进|走出|冲出|推开|拉开|抱起|拥抱|亲吻|"
    r"抚摸|按住|按在|拉住|贴近|靠近|退后|凑近|凑到|想起|觉得|感到|发现|以为|知道|明白|决定|打算|"
    r"试图|准备|开始|继续|停下)"
)
_VC_RE = re.compile(
    r"(?:跑|走|听|看|说|做|站|坐|握|抓|推|拉|笑|哭|打|写|读|想|湿|亮|暗|红|冷|热|"
    r"干净|清楚|明白|起来|下去|完|好|住|掉|见|到|成|透|尽|遍|惯|不了)得[\u4e00-\u9fff]{1,3}"
)
_COORD_RE = re.compile(
    r"又[^，,。！？!?；;：:\n“”\"「」『』]{1,4}又|一边[^，,。！？!?；;：:\n“”\"「」『』]{1,6}一边|"
    r"既[^，,。！？!?；;：:\n“”\"「」『』]{1,6}又|[\u4e00-\u9fff]{2,3}(?:、[\u4e00-\u9fff]{2,3})+"
)
_PHRASE_PATTERNS: tuple[tuple[str, re.Pattern[str], float, str], ...] = (
    ("subject_predicate", _SP_RE, 0.64, "代词/人物 + 谓语（规则初筛）"),
    ("verb_object", _VO_RE, 0.68, "常见动词 + 后续宾语（规则初筛）"),
    ("modifier_head", _MOD_RE, 0.58, "「的 / 地」修饰结构（规则初筛）"),
    ("verb_complement", _VC_RE, 0.66, "「得」补语结构（规则初筛）"),
    ("coordinate", _COORD_RE, 0.62, "并列关联/顿号并列（规则初筛）"),
)
_PHRASE_LABEL = {item["code"]: item["label"] for item in PHRASE_VALUES}
_PHRASE_NOTE = "启发式初筛，非句法分析器结果；边界与结构均需人工复核，不参与评分。"


def _locate_offsets(text: str, paragraphs: Sequence[Mapping[str, Any]] | None = None) -> list[tuple[int, int, int, int]]:
    """返回 [(sentenceStart, paragraphIndex, sentenceIndex, paragraphStart)]，把全文偏移映射回段落/句。"""
    out: list[tuple[int, int, int, int]] = []
    if paragraphs:
        cursor = 0
        sent_cursor = 0
        for p_index, para in enumerate(paragraphs):
            p_text = str((para or {}).get("text") or "")
            if not p_text:
                continue
            start = text.find(p_text, cursor)
            if start < 0:
                start = cursor
            pos = start
            for match in re.finditer(r"[^。！？!?…\n]+", p_text):
                out.append((start + match.start(), p_index, sent_cursor + 1, start))
                sent_cursor += 1
            cursor = start + len(p_text)
        if out:
            return out
    sent_cursor = 0
    for match in re.finditer(r"[^。！？!?…\n]+", text):
        out.append((match.start(), 0, sent_cursor + 1, 0))
        sent_cursor += 1
    return out


def _sentence_at(markers: Sequence[tuple[int, int, int, int]], offset: int) -> tuple[int, int, int]:
    """返回 (paragraphIndex, sentenceIndex, paragraphStart)；找不到时 (0, 1, 0)。"""
    for start, p_index, s_index, p_start in reversed(markers):
        if start <= offset:
            return p_index, s_index, p_start
    return (0, 1, 0)


def phrase_structures(
    article: str,
    paragraphs: Sequence[Mapping[str, Any]] | None = None,
    *,
    character_names: Sequence[str] = (),
    max_items: int = 240,
) -> dict[str, Any]:
    """对原文做保守的短语结构初筛，返回带位置和置信度的候选列表。

    只用启发式：代词 / 已配置人物名 + 常见谓语的「主谓」；常见动词 + 后续成分的
    「动宾」；「的 / 地」修饰的「偏正」；「得」补语；顿号 / 又…又… 等「联合」。
    这不是分词或句法分析器，所有结果都带 needsReview=True，不进入评分。
    """
    text = article if isinstance(article, str) else ""
    markers = _locate_offsets(text, paragraphs)
    names = sorted({str(name).strip() for name in character_names if isinstance(name, str) and str(name).strip()}, key=len, reverse=True)
    name_re = re.compile(
        "(?:" + "|".join(re.escape(name) for name in names) + ")" + _CLAUSE_CHARS + r"{0,8}?" + _SP_VERB
    ) if names else None
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {item["code"]: 0 for item in PHRASE_VALUES}
    seen: set[tuple[int, int, str]] = set()
    for kind, pattern, confidence, rule in _PHRASE_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0).strip()
            if len(value) < 2:
                continue
            if kind == "coordinate" and not any(ch in value for ch in "又、边既"):
                continue
            if kind == "modifier_head" and value.endswith(("的时候", "的地方", "的样子", "似的")):
                continue
            if kind == "subject_predicate":
                # 主语谓语的边界延伸到同一小句末尾，避免只留下「林夏站」这样的残片。
                end_pos = match.end()
                stop = re.search(r"[，,。！？!?；;：:\n“”\"「」『』]", text[end_pos:])
                if stop is not None:
                    end_pos = end_pos + stop.start()
                else:
                    end_pos = min(len(text), end_pos + 16)
                if end_pos - match.start() > 24:
                    end_pos = match.start() + 24
                value = text[match.start():end_pos].strip()
                match_end = end_pos
            else:
                match_end = match.end()
            if kind == "modifier_head":
                left, _, right = re.split(r"([的地])", value, maxsplit=1)
                if left.startswith("没有") and not left.startswith(_MOD_ALLOW_NO):
                    continue
                if any(ch in _MOD_LEFT_BAD for ch in left) and not left.startswith(_MOD_ALLOW_NO):
                    continue
                if right in ("东西", "时候", "地方", "样子"):
                    continue
            key = (match.start(), match_end, kind)
            if key in seen:
                continue
            seen.add(key)
            counts[kind] += 1
            if len(items) >= max_items:
                continue
            p_index, s_index, p_start = _sentence_at(markers, match.start())
            items.append(
                {
                    # 偏移相对所在段落 text，与 spans.marks 的定位口径一致，便于前端直接高亮。
                    "start": match.start() - p_start,
                    "end": match_end - p_start,
                    "text": value,
                    "kind": kind,
                    "label": _PHRASE_LABEL.get(kind, kind),
                    "paragraphIndex": p_index,
                    "sentenceIndex": s_index,
                    "confidence": confidence,
                    "rule": rule,
                    "needsReview": True,
                }
            )
    if name_re is not None:
        for match in name_re.finditer(text):
            end_pos = match.end()
            stop = re.search(r"[，,。！？!?；;：:\n“”\"「」『』]", text[end_pos:])
            if stop is not None:
                end_pos = end_pos + stop.start()
            else:
                end_pos = min(len(text), end_pos + 16)
            value = text[match.start():end_pos].strip()
            if len(value) < 3 or len(value) > 24:
                continue
            key = (match.start(), end_pos, "subject_predicate")
            if key in seen:
                continue
            seen.add(key)
            counts["subject_predicate"] += 1
            if len(items) >= max_items:
                continue
            p_index, s_index, p_start = _sentence_at(markers, match.start())
            items.append(
                {
                    "start": match.start() - p_start,
                    "end": end_pos - p_start,
                    "text": value,
                    "kind": "subject_predicate",
                    "label": _PHRASE_LABEL["subject_predicate"],
                    "paragraphIndex": p_index,
                    "sentenceIndex": s_index,
                    "confidence": 0.62,
                    "rule": "已配置人物名 + 谓语（规则初筛）",
                    "needsReview": True,
                }
            )
    items.sort(key=lambda item: (item["start"], item["end"], item["kind"]))
    total = sum(counts.values())
    return {
        "note": _PHRASE_NOTE,
        "total": total,
        "counts": [
            {
                "code": item["code"],
                "label": item["label"],
                "count": counts.get(item["code"], 0),
            }
            for item in PHRASE_VALUES
        ],
        "items": items,
        "truncated": total > len(items),
    }


# ---------------------------------------------------------------------------
# 语境修正（本地规则版）与多维汇总
# ---------------------------------------------------------------------------

_POSITIVE_CUES = (
    "微笑", "笑意", "笑容", "笑", "温暖", "温柔", "轻声", "柔声", "安心", "幸福", "快乐",
    "高兴", "欢喜", "欣喜", "喜悦", "希望", "阳光", "明亮", "亲切", "柔和", "深情", "甜蜜",
    "欣慰", "释然", "轻松", "宁静", "安宁", "平安", "团聚", "拥抱", "相拥", "安慰", "呵护",
    "陪伴", "回家", "欢迎", "救赎", "圣光", "神圣", "奇迹", "狂喜", "爱意", "怜爱", "疼爱",
    "喜欢", "热爱", "感动", "暖心", "温存", "恬静", "惬意", "可爱", "美好", "善良", "善意",
    "谢意", "感激", "感恩", "祝福", "光明", "期待", "盼望", "憧憬", "向往", "期望", "救", "爱",
)
_NEGATIVE_CUES = (
    "害怕", "恐惧", "绝望", "悲伤", "悲痛", "痛苦", "痛哭", "哭泣", "哭", "泪", "血", "杀",
    "死亡", "死", "恨", "憎恨", "怨", "怒", "愤怒", "怒吼", "厉声", "恶", "狠", "黑暗",
    "阴沉", "冰冷", "寒冷", "冷硬", "冷漠", "冷笑", "颤抖", "怕", "恐", "尸", "病", "伤",
    "伤口", "亡", "惨", "残", "苦", "凄", "荒", "破", "朽", "毒", "鬼", "魔", "咒", "罪",
    "葬", "墓", "窒息", "厌恶", "恨意", "失望", "威胁", "掐", "摁", "砸", "颤",
)
_CONTEXT_NEGATORS = ("不再", "并不", "毫不", "绝不", "不太", "不算", "不会", "不能", "不要", "没有", "没再", "不", "没", "未", "别", "无", "非", "莫", "勿")
_SIMILE_MARKERS = ("好像", "仿佛", "似乎", "如同", "宛如", "犹如", "恰似", "像")
_CONTRAST_MARKERS = ("却", "但", "可是", "然而", "不过", "只是", "偏偏", "反而")
_CONTEXT_METHOD_NOTE = (
    "本地规则版语境分析：仅当开关开启时运行；对基础极性非中性的命中词，只有当同一句出现与基础极性相反、"
    "且未被否定/比喻/正反问句覆盖的明确线索词，或与语境敏感词库例句有足够字符二元组重合时，才给出至多一步（±1）的候选修正；"
    "候选计入 facets 的语境后极性统计，不写回旧五级极性、旧报告字段或评分。不调用任何外部大模型、不联网；"
    "结果仅供复核，反讽、否定、假设、转述等复杂语境仍可能误判。"
)


def _polarity_number_from_label(label: Any) -> int | None:
    if isinstance(label, str) and label in _POLARITY_VALUE:
        return _POLARITY_VALUE[label]
    return None


def _bigrams(text: str, exclude: str = "") -> set[str]:
    raw = text.replace(exclude, "") if exclude else text
    chars = re.findall(r"[\u4e00-\u9fff]", raw)
    return {"".join(chars[i : i + 2]) for i in range(max(0, len(chars) - 1))}


def _text_similarity(a: str, b: str, exclude: str) -> float:
    ga, gb = _bigrams(a, exclude), _bigrams(b, exclude)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def _mark_context_clause(paragraph_text: str, start: int, end: int) -> tuple[int, int]:
    """返回该命中所在句（以句末标点/换行分隔）在段落内的起止偏移。"""
    left = 0
    for match in re.finditer(r"[。！？!?…\n]", paragraph_text[: max(0, start)]):
        left = match.end()
    right_match = re.search(r"[。！？!?…\n]", paragraph_text[max(end, 0) :])
    right = (max(end, 0) + right_match.start() + 1) if right_match else len(paragraph_text)
    return left, right


def _cue_is_negated(text: str, pos: int, cue: str) -> bool:
    """跳过被否定、正反问（A 不 A）或比喻标记覆盖的线索词。"""
    prefix = text[max(0, pos - 4) : pos]
    if any(prefix.endswith(neg) for neg in _CONTEXT_NEGATORS):
        return True
    after = pos + len(cue)
    # 「冷不冷」「怕不怕」：线索词后紧跟「不 + 同词」时是问句，不作极性证据。
    if text.startswith(cue + "不" + cue, pos) or text.startswith(cue + "不", pos) and text.startswith(cue, after + 1):
        return True
    # 线索词前出现「像/仿佛/…」且中间没有句末标点时，把它视作比喻/假设，不据此改判。
    last_marker_pos = -1
    last_marker = ""
    for marker in _SIMILE_MARKERS:
        marker_pos = text.rfind(marker, 0, pos)
        if marker_pos > last_marker_pos:
            last_marker_pos = marker_pos
            last_marker = marker
    if last_marker_pos >= 0:
        between = text[last_marker_pos + len(last_marker) : pos]
        if not re.search(r"[。；！？!?；;\n]", between):
            return True
    # 含「笑」的固定负面说法（冷笑、苦笑、嘲笑等）不是正面线索。
    if cue == "笑" and pos > 0 and text[pos - 1] in "冷苦嘲讥狞惨奸假强赔干傻淫":
        return True
    return False


def _collect_cue_hits(text: str, cues: Sequence[str]) -> list[str]:
    """收集未被否定/比喻覆盖的线索词；重叠时优先较长词（如「害怕」优先于「怕」）。"""
    found: list[tuple[int, int, str]] = []
    for cue in cues:
        start = 0
        while True:
            pos = text.find(cue, start)
            if pos < 0:
                break
            start = pos + 1
            if cue == "笑" and pos > 0 and text[pos - 1] == "微":
                # 「微笑」已由更长的正面线索覆盖，避免重复计数。
                continue
            if not _cue_is_negated(text, pos, cue):
                found.append((pos, pos + len(cue), cue))
    found.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    picked: list[tuple[int, int, str]] = []
    used_until = -1
    for item in found:
        if item[0] < used_until:
            continue
        picked.append(item)
        used_until = item[1]
    return [item[2] for item in picked]


def _context_candidate(
    paragraph_text: str,
    paragraph_index: int,
    mark: Mapping[str, Any],
    base_value: int,
) -> dict[str, Any] | None:
    word = str(mark.get("word") or "")
    try:
        start, end = int(mark.get("start", 0)), int(mark.get("end", 0))
    except (TypeError, ValueError):
        return None
    if start < 0 or end <= start or end > len(paragraph_text):
        return None
    left, right = _mark_context_clause(paragraph_text, start, end)
    clause = paragraph_text[left:right].strip()
    # 用等长占位保留偏移，避免把「笑」之类的线索误算进被修正词本身。
    ctx = clause.replace(word, "□" * len(word))
    pos_cues = _collect_cue_hits(ctx, _POSITIVE_CUES)
    neg_cues = _collect_cue_hits(ctx, _NEGATIVE_CUES)
    pos_example = str(mark.get("contextPositive") or "")
    neg_example = str(mark.get("contextNegative") or "")
    sim_p = _text_similarity(clause, pos_example, word) if pos_example else 0.0
    sim_n = _text_similarity(clause, neg_example, word) if neg_example else 0.0
    # 只修正已经带极性的词：中性词从语境「无中生有」的误报率太高，不自动给候选。
    if base_value == 0:
        return None
    if base_value > 0:
        opposite_cues, same_cues = neg_cues, pos_cues
        sim_opposite, sim_same = sim_n, sim_p
        opposite_label = "negative"
    else:
        opposite_cues, same_cues = pos_cues, neg_cues
        sim_opposite, sim_same = sim_p, sim_n
        opposite_label = "positive"
    opposite_score = len(opposite_cues) + (2.5 * sim_opposite if sim_opposite >= 0.12 else 0.0)
    same_score = len(same_cues) + (2.5 * sim_same if sim_same >= 0.12 else 0.0)
    if opposite_score <= 0.0 or opposite_score <= same_score:
        return None
    # 只向中性方向修正一步（不翻面、不放大）：强正→弱正/中性，强负→弱负/中性。
    sign = 1 if base_value < 0 else -1
    suggested = max(-2, min(2, base_value + sign))
    if suggested == base_value:
        return None
    has_cue = bool(opposite_cues)
    has_example = sim_opposite >= 0.12
    basis = "cue" if has_cue and not has_example else "example" if has_example and not has_cue else "cue+example"
    contrast = any(marker in clause for marker in _CONTRAST_MARKERS)
    confidence = 0.45 + 0.12 * min(3, len(opposite_cues)) + 0.3 * min(1.0, sim_opposite / 0.3)
    if contrast:
        confidence += 0.05
    confidence = round(min(0.95, confidence), 2)
    return {
        "word": word,
        "category": str(mark.get("category") or ""),
        "label": str(mark.get("label") or ""),
        "paragraphIndex": paragraph_index,
        "start": start,
        "end": end,
        "clause": clause,
        "baseValue": base_value,
        "suggestedValue": suggested,
        "suggestedLabel": _value_label("polarityValue", "strong_positive" if suggested == 2 else "weak_positive" if suggested == 1 else "neutral" if suggested == 0 else "weak_negative" if suggested == -1 else "strong_negative"),
        "delta": suggested - base_value,
        "direction": opposite_label,
        "basis": basis,
        "positiveCues": pos_cues,
        "negativeCues": neg_cues,
        "exampleSimilarity": {"positive": round(sim_p, 3), "negative": round(sim_n, 3)},
        "contrast": contrast,
        "confidence": confidence,
        "reviewRequired": True,
    }


def context_analysis(
    paragraphs: Sequence[Mapping[str, Any]],
    entries_by_word: Mapping[str, Mapping[str, Any]],
    *,
    enabled: bool,
) -> dict[str, Any]:
    """返回语境修正结果；关闭时不做扫描（纯函数）。"""
    if not enabled:
        return {
            "enabled": False,
            "mode": "off",
            "methodNote": _CONTEXT_METHOD_NOTE,
            "candidateCount": 0,
            "appliedCount": 0,
            "items": [],
        }
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[int, int, int, str]] = set()
    for p_index, para in enumerate(paragraphs):
        text = str((para or {}).get("text") or "")
        for span in (para or {}).get("spans") or ():
            if not isinstance(span, Mapping):
                continue
            for mark in span.get("marks") or ():
                if not isinstance(mark, Mapping):
                    continue
                word = str(mark.get("word") or "")
                entry = entries_by_word.get(word)
                if not entry:
                    continue
                facet = entry["facets"]
                base_value = int(facet.get("polarityValue", 0))
                key = (p_index, int(mark.get("start", 0)), int(mark.get("end", 0)), word)
                if key in seen:
                    continue
                seen.add(key)
                item = _context_candidate(text, p_index, mark, base_value)
                if item is not None:
                    candidates.append(item)
    candidates.sort(key=lambda item: (item["paragraphIndex"], item["start"], item["word"]))
    return {
        "enabled": True,
        "mode": "local_rules",
        "methodNote": _CONTEXT_METHOD_NOTE,
        "candidateCount": len(candidates),
        "appliedCount": len(candidates),
        "items": candidates[:240],
        "truncated": len(candidates) > 240,
    }


def _contribution_rows(
    marks: Sequence[Mapping[str, Any]],
    entries_by_word: Mapping[str, Mapping[str, Any]],
    key: str,
    *,
    expand_list: bool = True,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """按命中次数为各维度取值计数（出现次数口径，不是去重字数）。"""
    labels: dict[str, str] = {}
    counts: dict[str, int] = {}
    total = 0
    for mark in marks:
        word = str(mark.get("word") or "")
        entry = entries_by_word.get(word)
        if not entry:
            continue
        facet = entry["facets"]
        raw = facet.get(key)
        values = raw if isinstance(raw, list) else [raw] if raw is not None else []
        for code in values:
            text = str(code)
            counts[text] = counts.get(text, 0) + 1
            total += 1
            if text not in labels:
                labels[text] = _value_label(key, text) if key != "polarityValue" else text
    rows = [
        {
            "code": code,
            "label": labels.get(code, code),
            "count": count,
            "share": round(count * 100.0 / total, 1) if total else 0.0,
        }
        for code, count in counts.items()
    ]
    rows.sort(key=lambda row: (-row["count"], row["code"]))
    return rows[:limit] if limit else rows


def build_report_facets(
    report: Mapping[str, Any],
    lexicon: Sequence[Mapping[str, Any]],
    *,
    context_enabled: bool | None = None,
) -> dict[str, Any]:
    """为报告构造 facets（声明式、可序列化）；不修改 report 或其 marks。"""
    paragraphs = report.get("paragraphs") if isinstance(report.get("paragraphs"), list) else []
    all_marks: list[Mapping[str, Any]] = []
    indexed_marks: list[tuple[int, Mapping[str, Any]]] = []
    for p_index, para in enumerate(paragraphs):
        if not isinstance(para, Mapping):
            continue
        for span in para.get("spans") or ():
            if not isinstance(span, Mapping):
                continue
            for mark in span.get("marks") or ():
                if isinstance(mark, Mapping):
                    all_marks.append(mark)
                    indexed_marks.append((p_index, mark))
    entries_by_word: dict[str, dict[str, Any]] = {}
    for entry in lexicon or ():
        if not isinstance(entry, Mapping) or not isinstance(entry.get("word"), str):
            continue
        word = entry["word"].strip()
        if not word or word in entries_by_word:
            continue
        entries_by_word[word] = {"entry": entry, "facets": derive_entry_facets(entry)}
    # 报告里的命中可能来自用户自拟词（若词库已删除则无 facet）；只保留能映射的词。
    words: dict[str, dict[str, Any]] = {}
    for mark in all_marks:
        word = str(mark.get("word") or "")
        if not word:
            continue
        item = words.setdefault(word, {"count": 0, "category": str(mark.get("category") or "")})
        item["count"] += 1
    for word, item in words.items():
        entry = entries_by_word.get(word)
        item["facets"] = entry["facets"] if entry else None

    if context_enabled is None:
        raw_context = report.get("facets") if isinstance(report.get("facets"), Mapping) else None
        context_enabled = bool(raw_context.get("context", {}).get("enabled")) if raw_context else False
    context = context_analysis(paragraphs, entries_by_word, enabled=bool(context_enabled))
    context_by_key: dict[tuple[int, int, int, str], Mapping[str, Any]] = {}
    for item in context.get("items") or ():
        if not isinstance(item, Mapping):
            continue
        try:
            key = (
                int(item.get("paragraphIndex", 0)),
                int(item.get("start", 0)),
                int(item.get("end", 0)),
                str(item.get("word") or ""),
            )
        except (TypeError, ValueError):
            continue
        context_by_key.setdefault(key, item)

    polarity_dist = {"strong_negative": 0, "weak_negative": 0, "neutral": 0, "weak_positive": 0, "strong_positive": 0}
    effective_dist = dict(polarity_dist)
    polarity_sum = 0
    polarity_rated = 0
    effective_sum = 0
    adjusted = 0
    for p_index, mark in indexed_marks:
        word = str(mark.get("word") or "")
        entry = entries_by_word.get(word)
        if not entry:
            continue
        value = int(entry["facets"].get("polarityValue", 0))
        polarity_sum += value
        polarity_rated += 1
        key = "strong_positive" if value == 2 else "weak_positive" if value == 1 else "neutral" if value == 0 else "weak_negative" if value == -1 else "strong_negative"
        polarity_dist[key] += 1
        effective_value = value
        try:
            mark_key = (p_index, int(mark.get("start", 0)), int(mark.get("end", 0)), word)
        except (TypeError, ValueError):
            mark_key = None
        context_item = context_by_key.get(mark_key) if mark_key is not None else None
        if context_item is not None:
            try:
                candidate_value = int(context_item.get("suggestedValue", value))
            except (TypeError, ValueError):
                candidate_value = value
            if -2 <= candidate_value <= 2 and candidate_value != value:
                effective_value = candidate_value
                adjusted += 1
        effective_sum += effective_value
        ekey = "strong_positive" if effective_value == 2 else "weak_positive" if effective_value == 1 else "neutral" if effective_value == 0 else "weak_negative" if effective_value == -1 else "strong_negative"
        effective_dist[ekey] += 1
    summary: dict[str, Any] = {
        "markCount": len(all_marks),
        "uniqueWords": len(words),
        "pos": _contribution_rows(all_marks, entries_by_word, "pos"),
        "descriptionObjects": _contribution_rows(all_marks, entries_by_word, "descriptionObjects"),
        "domains": _contribution_rows(all_marks, entries_by_word, "domains"),
        "domainSubdomains": _contribution_rows(all_marks, entries_by_word, "domainSubdomains"),
        "imageryFunctions": _contribution_rows(all_marks, entries_by_word, "imageryFunctions"),
        "aestheticTones": _contribution_rows(all_marks, entries_by_word, "aestheticTones"),
        "polarity": {
            "distribution": [
                {
                    "code": code,
                    "label": _value_label("polarityValue", code),
                    "value": _POLARITY_VALUE[code],
                    "count": polarity_dist[code],
                }
                for code in ("strong_negative", "weak_negative", "neutral", "weak_positive", "strong_positive")
            ],
            "average": round(polarity_sum / polarity_rated, 2) if polarity_rated else 0.0,
            "rated": polarity_rated,
            "effective": {
                "distribution": [
                    {
                        "code": code,
                        "label": _value_label("polarityValue", code),
                        "value": _POLARITY_VALUE[code],
                        "count": effective_dist[code],
                    }
                    for code in ("strong_negative", "weak_negative", "neutral", "weak_positive", "strong_positive")
                ],
                "average": round(effective_sum / polarity_rated, 2) if polarity_rated else 0.0,
                "adjusted": adjusted,
                "contextEnabled": bool(context.get("enabled")),
            },
        },
    }
    names = tuple(
        str(item.get("name") or "").strip()
        for item in (report.get("characters") or [])
        if isinstance(item, Mapping) and str(item.get("name") or "").strip()
    )
    phrases = phrase_structures(str(report.get("articleSnapshot") or ""), paragraphs, character_names=names)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "dimensions": dimensions(),
        "words": words,
        "summary": summary,
        "phrases": phrases,
        "context": context,
        "note": (
            "多维标签为分析层派生结果：同一词可同时具备词性、描写对象、客观领域、意象功能、美学基调与数值极性；"
            "与旧七库 / 五级极性 / 评分并行，不改变旧报告口径。语境修正与短语结构均需人工复核。"
        ),
    }
