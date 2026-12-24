"""章法 · 默认示例项目与示例词库。

《雾港来信》是一篇为「章法」量身写的小说章节：林夏守着雾港的灯塔等周予，
三年后周予带着一叠没有寄出的信和一张船票回来。全文约一千四百五十字、十九段，
以对白推进，五类笔墨与两位角色的正、中、负倾向全部启用。

示例里的配比与倾向是**作者为自己设下的写作目标**，不是软件规定的文学标准。
``SAMPLE_SHARES`` 等值依据重写稿的实测分布设定为整齐的百分比；默认载入并直接
审校时，作者工作台会把这些实测与目标逐项对照，综合达成度约为 97 分。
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
    "暮色压低了海面，雾气从潮湿的码头漫上来。灯塔的光落在石阶上，被来往的潮水揉成一片昏黄。林夏把那封没署名的信贴身收好，指尖冻得发僵，心口却像压着一块石头。",
    "冷风卷着潮气扑过来，灯塔的影子在浪里摇晃。三年前，周予就是从这里坐船北上的。他说挣够了钱就回来，可潮水涨了又落，信却先到了。信里只有一张旧船票和一行小字：明日午后，旧码头见。林夏捏着船票，心里既期盼又不安。",
    "身后响起脚步声。周予提着沾满水汽的旧箱子，站在离她三步远的地方。他瘦了，下巴冒出青黑的胡茬，唯独那双眼睛还和从前一样清亮。林夏怔在原地，鼻子一酸，慌乱地别过脸。",
    "“你回来了。我还以为，你再也不会回来了。三年了，周予，我每天都在码头等你，连梦里都是船靠岸的声音。”林夏攥着信封，声音发颤。",
    "这句话她说得很轻。周予问：“你等了我多久？一天，两天，还是整整三年？你瘦了，手也这样凉，让我怎么不心疼？”",
    "这一问，林夏的眼眶一热，别过脸去。林夏吸了口气，声音发冷：“三年，整整三年。周予，你知不知道我有多害怕？怕你死在海上，怕你忘了我，怕你回来的时候，我已经等不动了。”",
    "“我写了三百多封信，一封也没敢寄。我怕你等，更怕你失望。每次提笔，我心里都满是愧疚。”周予垂下眼睛。",
    "“船晚点了，雾一散，我就看见灯塔还亮着。我知道你还在等。那一刻我又高兴又害怕，高兴的是还能见到你，害怕的是你已经不肯原谅我。”周予放下旧木箱，眼眶泛红。",
    "千言万语堵在胸口，最后只化成一声哽咽。林夏问：“那你为什么不寄？你知不知道，这三年我每天也在思念你？我一边恨你，一边又忍不住担心你，连听见船笛都要跑到码头看。”",
    "旧木盒被轻轻打开。周予取出厚厚一叠信封，声音沙哑：“每一封我都写好了，却没敢寄。我总想着，等混出个样子再回来。可后来我才明白，我最怕的是失去你。林夏，我喜欢你，从来都只有你。”",
    "“那要是混不出样子呢？你就一辈子不回来了吗？你就不怕我等不下去，嫁给别人？周予，你凭什么觉得我会一直等你？”林夏回答。",
    "“我害怕。每一天都在害怕，可我更害怕你跟着我受苦。你受了这么多委屈，我也心疼。”周予攥紧双手，肩膀微微发抖。",
    "听完这些话，她的心软了一半，语气也不再那样生硬。林夏说：“你这次回来，是混出样子了，还是终于肯来看我了？我可告诉你，我不是还在生你的气，我只是还没想好要不要原谅你。”",
    "“没有。我很愧疚，身上什么都没有，不敢来见你。可我又实在太思念你了，哪怕被你骂一顿，我也想亲口告诉你，我有多想和你重新开始。”周予回答。",
    "短短几句话，听得她心里发酸，先前憋着的委屈全涌了上来。林夏背过身，肩膀微微颤抖：“你让我怎么信你？你让我以后怎么放心把自己交给你？你走了三年，我一个人受了多少委屈，你能明白吗？可是你回来了，我又忍不住高兴，忍不住心软。”",
    "“我知道你受了委屈。可是林夏，我从来没有一天不思念你。以后你说的话我都听，你让我往东，我绝不往西，只求你还能像从前一样喜欢我。”周予回答。",
    "“傻瓜。船票收好，明天我跟你一起走。往后你在哪里，哪里就是我的家。只要和你在一起，我就安心。”林夏破涕为笑，把船票塞回他手里。",
    "听到这句话，周予悬着的心终于落了地，眼中泛起笑意。周予说：“谢谢你，林夏。往后有你在，我就安心了。过去是我不好，让你一个人等了太久。以后换我守着你，每天都说喜欢你。”",
    "海风掠过灯塔，潮声一阵阵漫过石阶。雾气不知何时淡了，远处的水面浮起一线晨光，天边浮起淡淡的朝霞，海岸与码头都静了下来。晨风里还带着一丝寒意，她的手却被另一只手稳稳握着。林夏靠着周予的肩，把那叠信抱在怀里，心里终于一片安宁。",
]

SAMPLE_ARTICLE = "\n\n".join(SAMPLE_PARAGRAPHS) + "\n"

# 新角色的兜底目标（角色组目标）；示例中的林夏与周予各自另有独立的三桶目标。
SAMPLE_CHARACTER_POLARITY_TARGETS = {"positive": 35, "neutral": 20, "negative": 45}

SAMPLE_CHARACTERS = [
    {
        "id": "char_linxia",
        "name": "林夏",
        "polarityEnabled": True,
        "polarityTargets": {"positive": 20, "neutral": 40, "negative": 40},
    },
    {
        "id": "char_zhouyu",
        "name": "周予",
        "polarityEnabled": True,
        "polarityTargets": {"positive": 40, "neutral": 20, "negative": 40},
    },
]

# 示例作者设下的笔墨目标；与重写稿实测的偏差均不超过 5 个百分点。
SAMPLE_SHARES = {"dialogue": 55, "narration": 10, "action": 15, "modality": 10, "scene": 10}

SAMPLE_TOGGLES = {"narration": True, "action": True, "modality": True, "scene": True}

SAMPLE_RULES = {
    "pureDialogue": False,
    "nameTag": True,
    "namePosition": "before",
    "attachAction": True,
    "attachAdjective": True,
    "allowInformal": False,
}

# V2 默认：词性占比目标（正面 / 中性 / 负面 = 20 / 50 / 30）与用词复用上限。
SAMPLE_SENTIMENT_REQUIREMENT = {
    "enabled": {"positive": True, "neutral": True, "negative": True},
    "targets": {"positive": 20, "neutral": 50, "negative": 30},
}

# 作者自设的角色与场景倾向（七维数值极性归入正／中／负三桶，两组合计各 100%）。
SAMPLE_POLARITY_REQUIREMENT = {
    "character": {
        "enabled": True,
        "targets": dict(SAMPLE_CHARACTER_POLARITY_TARGETS),
    },
    "scene": {
        "enabled": True,
        "targets": {"positive": 10, "neutral": 80, "negative": 10},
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
