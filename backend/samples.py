"""章法 · 默认示例项目与示例词库。

《雾港来信》是一篇为「章法」量身写的小说章节：林夏守着雾港的灯塔等周予，
三年后周予带着一张船票回来。全文约一千字，以对白推进，四种叙事要素齐全，
几乎每句对白都在引号前写明说话人、并带上动作与形容词归属；只在结尾留有
一句未标说话人的独白（“阿予，欢迎回家。”她的声音很轻……），让审校报告
出现一处真实、可操作的小提醒。

默认 ``shares`` 取自本稿的实测占比（见 ``SAMPLE_SHARES``），误差控制在
±1 个百分点内。
"""

from __future__ import annotations

import copy

from .lexicon_seed import build_lexicon

# ---------------------------------------------------------------------------
# 示例正文（段落之间空一行）
# ---------------------------------------------------------------------------

SAMPLE_TITLE = "雾港来信"
SAMPLE_CHAPTER = "第一章 · 潮声"

SAMPLE_PARAGRAPHS: list[str] = [
    "雾从海面漫上来，码头的石阶先湿了。林夏站在灯塔下，把那封没有署名的信又读了一遍。潮声一阵紧过一阵，她把信纸按在胸口，指尖微微发抖。她心里五味杂陈。",
    "三年前，周予就是从这里坐船走的。他说去北边找活计，等潮水退了就回来。如今潮水退了又涨，信先到了。信封里只有一张船票，一行小字：明日午后，旧码头见。她攥着信，既期待又害怕。",
    "身后传来脚步声。林夏没有回头，手指攥紧信纸，声音干涩：“你回来了。我以为，这封信又要像前几封一样，石沉大海。这三年，我每天都在盼望，又每天都在害怕。”",
    "周予放下行李，嗓音沙哑：“嗯，回来了。船晚点了，让你等了这么久。码头的雾还是这么重，我在船上远远看见灯塔，就知道你还在。一路回来，心里满是愧疚。”",
    "林夏盯着他看了很久，才抬手按住眼角，声音干涩：“三年，一封信都没有。周予，你倒是真沉得住气。我差点以为，你已经把我忘了。你知道我有多委屈吗？”",
    "周予低头，把船票捏紧，语气低沉：“写了，一封也没敢寄。怕你等，更怕你不等。那些信，我都收在箱子里，一封不少。每一次提笔，我都满心自责。”",
    "林夏接过船票，指尖在上面轻轻抚摸，神色淡然：“北边冷不冷？你的手怎么这么凉。怎么不多穿一件？你走后，我常常挂念。”",
    "周予凑近一步，嘴角上扬，语气轻快：“冷。可一看见灯塔的光，就不冷了。北边的雪再大，也没有这里的雾暖。看见你，我便安心了。”",
    "林夏抿嘴，把船票翻开又合上，声音轻柔：“这票是明早的。你还要走吗？我真的害怕。”",
    "周予摇头，把船票重新递出，语气急切：“不走了。我把北边的活计辞了，这次回来，就不走了。你若不赶我，我便赖在这儿。能再见到你，我心里说不出的欢喜。”",
    "林夏后退半步，皱眉盯着他，声音冷硬：“你总是这样。三年前说走就走，如今说回来就回来，连一封信都舍不得写。周予，你凭什么觉得我还会等？你可知我这些年有多委屈、多难过？”",
    "周予上前，握住她的手腕，语气温和：“凭你把这封信留到了今天。对不起，往后潮来潮往，我都陪你一起看，信也天天写。从前是我不好，让你受委屈了。”",
    "林夏低头，声音轻柔得几乎听不见：“阿予，别再让我一个人听潮声了。你不在的日子，我每一天都在思念你。”",
    "周予拥抱她，把下巴抵在她发顶，声音沙哑：“不走了。以后每一封信，我都亲手交给你。潮声、雾气、灯塔，我们都一起看。往后的日子，我只想守着你，心里才安宁。”",
    "“阿予，欢迎回家。”她的声音很轻，像怕惊动雾里的灯，心里却满是释然。",
    "周予牵起她的手，两人并肩走上石阶。海风穿过灯塔，潮声渐渐远了，雾气在晨光里薄了下去。林夏把信纸折好，放进口袋，指尖还在微微颤抖。她没有再说话，只把他的手握得更紧，心里一片安宁。",
]

SAMPLE_ARTICLE = "\n\n".join(SAMPLE_PARAGRAPHS) + "\n"

# V4 默认：逐角色倾向开关与独立三桶目标（与 SAMPLE_POLARITY_REQUIREMENT.character.targets 一致）。
SAMPLE_CHARACTER_POLARITY_TARGETS = {"positive": 35, "neutral": 20, "negative": 45}

SAMPLE_CHARACTERS = [
    {
        "id": "char_linxia",
        "name": "林夏",
        "polarityEnabled": True,
        "polarityTargets": dict(SAMPLE_CHARACTER_POLARITY_TARGETS),
    },
    {
        "id": "char_zhouyu",
        "name": "周予",
        "polarityEnabled": True,
        "polarityTargets": dict(SAMPLE_CHARACTER_POLARITY_TARGETS),
    },
]

# 与实测占比对齐（实测见引擎报告；误差 ≤1pp）。
SAMPLE_SHARES = {"dialogue": 55, "narration": 15, "action": 15, "modality": 6, "scene": 9}

SAMPLE_TOGGLES = {"narration": True, "action": True, "modality": True, "scene": True}

SAMPLE_RULES = {
    "pureDialogue": False,
    "nameTag": True,
    "namePosition": "before",
    "attachAction": True,
    "attachAdjective": True,
    "allowInformal": False,
}

# V2 默认：词性占比目标（正面 / 中性 / 负面 = 25 / 55 / 20）与用词复用上限。
SAMPLE_SENTIMENT_REQUIREMENT = {
    "enabled": {"positive": True, "neutral": True, "negative": True},
    "targets": {"positive": 25, "neutral": 55, "negative": 20},
}

# V3 默认：角色与场景倾向（5 级极性的三桶目标，两组合计各 100%）。
SAMPLE_POLARITY_REQUIREMENT = {
    "character": {
        "enabled": True,
        "targets": dict(SAMPLE_CHARACTER_POLARITY_TARGETS),
    },
    "scene": {
        "enabled": True,
        "targets": {"positive": 20, "neutral": 20, "negative": 60},
    },
}

# V3 默认：句式多样性（任意连续 windowSize 句内同一句式出现次数不超过 maxRepeat）。
SAMPLE_SENTENCE_DIVERSITY = {
    "enabled": True,
    "windowSize": 5,
    "maxRepeat": 2,
}

SAMPLE_REPETITION = {
    "shareEnabled": True,
    "shareLimit": 25,
    "countEnabled": True,
    "countLimit": 10,
}


def build_demo_project() -> dict:
    """返回一份全新的默认示例项目（可安全修改）。"""
    return {
        "title": SAMPLE_TITLE,
        "chapterLabel": SAMPLE_CHAPTER,
        "article": SAMPLE_ARTICLE,
        "characters": copy.deepcopy(SAMPLE_CHARACTERS),
        "toggles": copy.deepcopy(SAMPLE_TOGGLES),
        "shares": copy.deepcopy(SAMPLE_SHARES),
        "rules": copy.deepcopy(SAMPLE_RULES),
        "sentimentRequirement": copy.deepcopy(SAMPLE_SENTIMENT_REQUIREMENT),
        "polarityRequirement": copy.deepcopy(SAMPLE_POLARITY_REQUIREMENT),
        "repetition": copy.deepcopy(SAMPLE_REPETITION),
        "sentenceDiversity": copy.deepcopy(SAMPLE_SENTENCE_DIVERSITY),
        "analysisOptions": {"contextAi": False},
    }


def default_project() -> dict:
    """``build_demo_project`` 的别名（seed / 重置示例时使用）。"""
    return build_demo_project()


def default_lexicon() -> list[dict]:
    """返回内置词库的全新副本（seed / 重置词库时使用）。"""
    return copy.deepcopy(build_lexicon())


__all__ = [
    "SAMPLE_TITLE",
    "SAMPLE_CHAPTER",
    "SAMPLE_ARTICLE",
    "SAMPLE_SHARES",
    "SAMPLE_RULES",
    "SAMPLE_SENTIMENT_REQUIREMENT",
    "SAMPLE_POLARITY_REQUIREMENT",
    "SAMPLE_CHARACTERS",
    "SAMPLE_CHARACTER_POLARITY_TARGETS",
    "SAMPLE_REPETITION",
    "SAMPLE_SENTENCE_DIVERSITY",
    "build_demo_project",
    "default_project",
    "default_lexicon",
]
