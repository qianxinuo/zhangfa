"""章法 v3 内置词库种子验收测试（v4 起兼作“旧 1972 条基线回归”，v4.1 起为 ENG-03 清理后基线）。

覆盖 V3_CONTRACT.md §2.1 / §5 的词库种子要求：
- 7 大词库 / 25 情感 / 7 部位 / 4 神态区域 / 4 心理维度 / 5 外貌类 / 6 场景类 / 3 意象类；
- 8 类词性枚举（v4.1 起内置在库 7 类：代词 0 条）；5 级极性（仅 action/expression/appearance/scene，其余为 null）；
- contextSensitive 双例句、speechAct 言语行为、compositeAction 复合动作；
- 无重复 (category, word)、ID 前缀与连续编号、字段齐全且无旧字段；
- 旧 v2 969 词 100% 保留并映射到新类目；新词 2 字优先；总量与各库下限；
- build_lexicon() 确定性与幂等；与 storage.validate_lexicon 兼容。

v4（V4_CONTRACT.md §2.3）在 v3 之上只追加：总量 2404；**v4.1（ENG-03）** 清退场景库 62 个
代词/介词类虚词——旧 1972 段原位替换 36 条场景词（20 代词 + 16 介词），v4 段删除 26 条
（12 代词 + 14 泛方位），总量 2378（旧 1972 段 + v4/v4.1 段 406 条）。**v4.2** 再追加 175 条
常用叙事词与短语，总量 2553；v4.1 段按原 2378 条冻结，新增段由
``test_lexicon_v42.py`` 单独验收。本文件冻结 v4.2 前缀（2553 条）验收；当前
DEFAULT_LEXICON_VERSION 由更新的词库测试钉住。本文件继续守住旧 969 词、
旧 1972 条排序与全部 v3 下限，
v4 新词专属断言（语料出处 / note / 新 tag / 新 polysemy 标记等）见 test_lexicon_v4.py。
确定性排序只对旧 1972 条成立（v4.1 的 36 条原位替换除外，见 SCENE_CLEANUP_REPLACEMENTS），
v4 新词按“类目 → 标签 → 编排名单”追加。

运行方式（在项目根目录 zhangfa 下）：
    python -m unittest backend.tests.test_lexicon_v3 -v
"""
from __future__ import annotations

import copy
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import lexicon_seed as seed  # noqa: E402
from backend import storage  # noqa: E402

# 契约里的枚举独立写死一份：避免 seed 与测试同时写错却互相“对得上”。
CATEGORY_ORDER = (
    "emotion", "action", "expression", "psyche", "appearance", "scene", "imagery",
)
CATEGORY_LABELS = {
    "emotion": "情感",
    "action": "动作",
    "expression": "神态表情",
    "psyche": "心理状态",
    "appearance": "外貌描写",
    "scene": "场景",
    "imagery": "比喻/意象",
}
TAG_FIELD = {
    "emotion": "emotionTag",
    "action": "bodyPart",
    "expression": "expressionRegion",
    "psyche": "psycheDimension",
    "appearance": "appearanceKind",
    "scene": "sceneKind",
    "imagery": "imageryKind",
}
TAG_ENUMS = {
    "emotion": (
        "喜悦", "爱意", "期待", "平静", "愤怒", "悲伤", "恐惧", "厌恶", "愧疚",
        "焦虑", "惊讶", "怅然", "羞耻/尴尬", "轻蔑/鄙视", "感动/感激", "孤独/疏离",
        "希望/憧憬", "自豪/骄傲", "嫉妒/羡慕", "同情/怜悯", "敬畏/震撼", "好奇/兴趣",
        "委屈", "矛盾/纠结", "麻木/空洞",
    ),
    "action": ("头部", "面部", "眼神", "颈肩", "手臂手部", "躯干", "下肢"),
    "expression": ("眉部", "眼部", "口唇", "面部整体"),
    "psyche": ("认知", "意志", "动机", "感知"),
    "appearance": ("容貌", "体型", "服饰", "气质", "伤残/特征"),
    "scene": ("天象气候", "时间节律", "地理空间", "光线色彩", "声响环境", "氛围基调"),
    "imagery": ("暗黑意象", "哥特意象", "宗教意象"),
}
POLARITIES = (
    "strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative",
)
POLARITY_CATEGORIES = ("action", "expression", "appearance", "scene")
NON_POLARITY_CATEGORIES = ("emotion", "psyche", "imagery")
WORD_CLASSES = (
    "动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词",
)
SPEECH_ACT_ENUM = ("疑问", "肯定", "否定", "感叹")
ID_PREFIXES = {
    "emotion": "lem", "action": "lact", "expression": "lexp", "psyche": "lpsy",
    "appearance": "lapp", "scene": "lscn", "imagery": "limg",
}

# 各库 / 各标签的“合理下限”：既守住契约的“每个标签都有足够词条”，
# 也防止以后扩词时某类被冷落（当前实际值都高于这些下限）。
CATEGORY_MINIMUMS = {
    "emotion": 550,
    "action": 400,
    "expression": 180,
    "psyche": 140,
    "appearance": 130,
    "scene": 350,
    "imagery": 110,
}
TAG_MINIMUMS = {
    "emotion": 15,
    "action": 30,
    "expression": 20,
    "psyche": 25,
    "appearance": 20,
    "scene": 35,
    "imagery": 25,
}
OLD_CATEGORY_COUNTS = {
    "emotion": 398, "action": 273, "expression": 92,
    "psyche": 45, "appearance": 0, "scene": 161, "imagery": 0,
}

# ---- v4 基线（V4_CONTRACT.md §2.3） ----
# v3 定稿 1972 条 = 旧 v2 969 + v3 新 1003；v4 追加 432 条。
# v4.1（ENG-03）：旧 1972 段原位替换 36 条场景词（条数/ID 位次不变），v4 段删 26 条 → 406。
V3_BASELINE_TOTAL = 1972
V4_TOTAL = 2378
V4_NEW_TOTAL = 406
V4_NEW_MIN, V4_NEW_MAX = 320, 450
V42_NEW_TOTAL = 175
ALL_TOTAL = V4_TOTAL + V42_NEW_TOTAL
# v4.1 旧 1972 条（规范化 JSON：sort_keys、ensure_ascii=False、紧凑分隔符）的 SHA-256。
V3_BASELINE_SHA256 = "af25fd6e3d932d4dc685c0e99e755ce36a5f01f4e5614cdcec875fed8617b320"
# ENG-03 场景清理：旧 1972 段内原位替换的 36 个真实场景词（20 代词 + 16 介词 → 场景名词/形容词/动词）。
# 它们插在各自标签块内，故排序校验时排除；其余 1936 条仍严格按 v3 规则有序。
SCENE_CLEANUP_REPLACEMENTS = frozenset({
    # 地理空间（原：之前 之后 之外 之间 向前 向后 向着 四处 朝着 沿着 这边 这里 透过 那边 那里 隔着）
    "田埂", "山路", "城门", "城墙", "天井", "弄堂", "山坳", "河堤", "井台", "晒场",
    "后院", "台阶", "过道", "营帐", "船舱", "山腰",
    # 氛围基调（原：一切 他人 众人 其他 双方 各自 大家 如何 如此 对方 彼此 怎样 所有 旁人 无人 有人 自己 这么 这般 那么）
    "清香", "幽香", "花香", "硝烟", "烟尘", "尘土", "潮气", "寒气", "凉意", "恶臭",
    "清冷", "清幽", "清静", "祥和", "肃静", "沉闷", "嘈杂", "喧哗", "安谧", "沉寂",
})

# 旧 v2 动作库中 composite=True 的 32 个词；新 seed 必须继续带“复合动作”标记。
OLD_COMPOSITE_WORDS = (
    "倒地", "僵住", "僵立", "冲出", "冲向", "冲过去", "发抖", "呆立", "哆嗦", "愣住",
    "扑向", "挣扎", "摔倒", "攀爬", "溜走", "滑倒", "爬起", "纵身", "绊倒", "翻越",
    "蜷缩", "趴下", "跃起", "跌倒", "跪倒", "跳起", "踉跄", "蹲下", "躲避", "闪开",
    "闯进", "颤抖",
)

# 旧 v2 词库 969 词（按迁移后的新 category 分组；词间以空白分隔）。
# 来源：v2 lexicon_seed 969 条按契约 §2.4 映射（modality 神态/语气→expression、
# 心理→psyche；旧 action 部位按契约归并；emotionTag 同名；sceneKind 同名映射）。
_OLD_WORDS_RAW = {
    'emotion': """
        一怔 一愣 不安 不寒而栗 不屑 不满 不齿 为难 义愤填膺 乡愁 乱糟糟 亏心
        亏欠 五味杂陈 交织 亲昵 仇视 从容 企盼 伤心 低落 作呕 依依不舍 依恋
        倒胃口 傻眼 兴高采烈 内疚 冒火 冷静 凄凉 凄楚 凄然 凌乱 别扭 动容
        动怒 厌倦 厌弃 厌恨 厌恶 厌烦 厌腻 反感 反胃 发怒 发怵 发愁
        发愣 发慌 发憷 发懵 发毛 发火 可怕 可恨 吃惊 向往 含情脉脉 呆愣
        哀伤 哀怨 哀愁 哀痛 唏嘘 唾弃 喜出望外 喜悦 喜洋洋 喜滋滋 嗔怒 困惑
        坐立不安 坦然 复杂 失意 失望 失落 委屈 嫉恨 嫌弃 嫌恶 孤独 宁静
        安宁 安心 安详 宠爱 害怕 宽慰 寂寞 寂寥 寄望 寥落 尴尬 展望
        巴望 希冀 平和 平静 开心 开怀 彷徨 心乱如麻 心切 心动 心安 心寒
        心急如焚 心惊胆战 心慌 心烦 心焦 心疼 心碎 心绪 心花怒放 心虚 心酸 忏悔
        忐忑 忐忑不安 忧伤 忧心忡忡 忧愁 忧虑 忧郁 快乐 快意 快慰 快活 怀念
        怀旧 怅惘 怅然 怆然 怒不可遏 怒容 怒气 怒火 怜惜 怜爱 思念 思绪
        急巴巴 怨恨 怯生生 恍惚 恐怖 恐惧 恐慌 恨意 恬淡 恬适 恬静 恶心
        恶感 恼怒 恼火 悔恨 悔悟 悔过 悠然 悠闲 悲伤 悲凉 悲恸 悲愤
        悲戚 悲痛 悸动 情意 惆怅 惊叹 惊呆 惊喜 惊奇 惊异 惊恐 惊惧
        惊惶 惊愕 惊慌 惊疑 惊讶 惊诧 惊骇 惋惜 惘然 惦念 惧怕 惬意
        惭愧 惴惴不安 惶恐 惶然 愁闷 愉快 愉悦 意外 愕然 感伤 感叹 感慨
        愠怒 愣怔 愤怒 愤恨 愤慨 愤懑 愤然 愧疚 慌乱 慌张 慨叹 憋屈
        憎厌 憎恨 憎恶 憧憬 懊丧 懊恼 懊悔 战栗 抱歉 担忧 挂念 振奋
        排斥 提心吊胆 揪心 操心 敌视 暗喜 暴怒 望眼欲穿 期冀 期待 期盼 期许
        松弛 柔情 欢喜 欢悦 欢愉 欢欣 欢畅 欢腾 欣喜 欣慰 歉意 歉然
        歉疚 殷切 毛骨悚然 气冲冲 气恼 气愤 气鼓鼓 汗颜 沮丧 泪汪汪 流连 消沉
        淡定 深恶痛绝 深情 温柔 渴念 渴望 渴求 渴盼 激愤 火冒三丈 炽热 烦乱
        烦心 烦躁 热切 热望 焦心 焦急 焦灼 焦虑 焦躁 爱怜 爱恋 爱意
        爱慕 牵绊 犯愁 狂喜 珍爱 珍视 甜丝丝 甜蜜 生厌 生气 畅快 畏怯
        畏惧 畏缩 留恋 疑惑 疼惜 疼爱 痛心 痛快 痛恨 痴情 百感交集 目瞪口呆
        盼头 盼望 眷念 眷恋 眼巴巴 着急 瞠目结舌 矛盾 祈盼 神往 离愁 稀奇
        空落落 空虚 窃喜 笃定 索然 紧张 纠结 纠缠 纠葛 纳罕 纳闷 纷乱
        绝望 缅怀 美滋滋 羞惭 羞愧 羞赧 翘首 翻涌 肝肠寸断 胆寒 胆怯 腻烦
        自咎 自在 自责 舒坦 舒心 舒畅 若有所失 苦涩 茫然 落寞 触动 讨厌
        讶异 诧异 豁达 负疚 负罪 贴心 赧然 起伏 跃跃欲试 踏实 轻蔑 迫不及待
        迷惘 迷茫 追忆 追悔 郁闷 鄙夷 鄙弃 鄙薄 鄙视 酸楚 释然 钟情
        钟爱 错愕 镇定 闲适 难为情 难舍 难过 雀跃 震惊 震撼 颓丧 骇然
        高兴 黯然
    """,
    'action': """
        一骨碌 上前 仰头 仰望 伫立 伸懒腰 低吼 低头 低语 侧身 俯视 俯身
        倒地 倚靠 停下 偷看 偷瞄 偷笑 傻笑 僵住 僵立 冲出 冲刺 冲向
        冲过去 冷哼 冷笑 凑近 凝望 凝视 切齿 前倾 努嘴 发抖 叫嚷 叹息
        叹气 合上 后退 含笑 吼叫 呆坐 呆立 呐喊 呜咽 呢喃 呵斥 呻吟
        呼喊 咂嘴 咆哮 咧嘴 咬唇 咬牙 咬紧牙关 咳嗽 哀嚎 哆嗦 哭丧 哭泣
        哼唱 哽咽 唠叨 啜泣 喊叫 喘息 喘气 嗤笑 嘀咕 嘟哝 嘟嘴 嘟囔
        嘲笑 嘴角上扬 嘶吼 嘶喊 回眸 坏笑 坐下 垂眸 奔跑 审视 对望 对视
        尖叫 屏息 干笑 弓背 张望 弯下腰 弯腰 微笑 念叨 怒吼 怒视 怒骂
        惊叫 惊呼 惨叫 愣住 憨笑 扑向 打量 托起 扫视 扬眉 扭头 扯住
        扶住 抚摸 抬头 抬手 抬眼 抱胸 抹去 抽噎 抽泣 抿唇 抿嘴 拉住
        拍打 拍肩 招手 拥抱 拭泪 拽住 指向 指着 按住 挑眉 挣扎 挥手
        挥拳 挺直 挺胸 挽住 捂住 捂脸 捏紧 捧着 捧起 捶打 掏出 探身
        接过 推开 推搡 掩面 揉搓 握住 握拳 握紧 搀扶 搂住 搓手 搭肩
        摆手 摇头 摔倒 摩挲 撅嘴 撇嘴 擦干 攀爬 攥住 攥拳 攥紧 收起
        放下 斜睨 昂首 松开 板脸 欠身 比划 沉脸 泛红 注视 浅笑 涨红
        深吸一口气 溜走 滑倒 点头 爬起 牵起 狞笑 环视 环顾 痛哭 瘫坐 皱眉
        目不转睛 目光 盯着 直勾勾 直起腰 相视 眨眼 眯眼 眺望 眼神 瞟见 瞥一眼
        瞥见 瞥视 瞪眼 瞪视 私语 窃笑 窥视 站定 站起 端坐 端详 端起
        絮叨 纵身 绊倒 缩脖子 翻开 翻白眼 翻越 耳语 耸肩 背对 背过身 脸红
        舔唇 苦笑 莞尔 蜷缩 视线 讥笑 讪笑 训斥 赔笑 起身 趴下 跃起
        跌倒 跪倒 跳起 踉跄 踱步 蹙眉 蹲下 躬身 躲避 躲闪 转头 转身
        转过身 轻拍 轻笑 迈步 追赶 追逐 退后 逃走 逃跑 递出 逼视 铁青
        闪开 闪身 闯进 靠近 鞠躬 颔首 颤抖 飞奔 龇牙
    """,
    'expression': """
        不动声色 不紧不慢 严厉 严肃 低声 低沉 俏皮 傲慢 冷冷 冷峻 冷淡 冷漠
        冷硬 凝重 凶巴巴 厉声 吞吞吐吐 呃 呆呆 呆滞 呵 咦 哟 哦
        哼 唉 啊 喂 喃喃 嗨 嘘 嘿 垂头丧气 委婉 害羞 尖声
        局促不安 干涩 幽幽 庄重 得意 忸怩 怔怔 急促 急切 恳切 愁眉苦脸 慢吞吞
        慢条斯理 拘谨 支支吾吾 斩钉截铁 无奈 木然 柔声 沉声 沉郁 沉默 沙哑 泰然自若
        淡淡 淡然 温和 漠然 生硬 眉飞色舞 短促 神情恍惚 神色自若 神采奕奕 窘迫 端庄
        笑呵呵 笑意盈盈 笑盈盈 笑眯眯 羞怯 羞涩 肃穆 腼腆 若无其事 若有所思 轻声 轻快
        轻柔 阴郁 面不改色 面红耳赤 颤声 高傲 高声 默然
    """,
    'psyche': """
        七上八下 冥想 凝神 出神 回忆 回想 寻思 心不在焉 思忖 思索 思考 思虑
        思量 掂量 推敲 推测 揣度 揣摩 揣测 料想 斟酌 暗忖 暗想 暗自
        权衡 沉思 犯糊涂 犹豫 狐疑 猜度 猜想 猜测 猜疑 琢磨 生疑 疑心
        疑虑 盘算 胡思乱想 走神 起疑 踌躇 迟疑 遐想 默默
    """,
    'appearance': """
    """,
    'scene': """
        乌云 书房 仲夏 余晖 傍晚 入夜 冷清 冷风 凌晨 初冬 初春 初秋
        午后 午夜 半夜 压抑 咚 哗 啪 喧闹 嗖 夕阳 夜幕 夜空
        夜色 大雪 天际 子夜 孤寂 客厅 寂静 寒冷 寒风 小巷 小径 尽头
        屋檐 山坡 山峦 山风 巷口 巷子口 幽暗 幽静 广场 庭院 彩虹 微风
        惊雷 拂晓 拐角 早春 昏暗 星光 星空 晌午 晚秋 晚霞 晨曦 晨雾
        晴朗 暮色 暴雨 月光 月色 朦胧 树影 树林 树梢 森林 楼梯 死寂
        沉重 沙滩 河岸 河流 波涛 浓雾 浪涛 浪花 海浪 海雾 海面 海风
        涛声 深夜 深秋 清晨 渡口 温馨 港口 溪流 潮声 潮水 潮汐 潮湿
        灯塔 灰蒙蒙 烈日 热浪 热闹 狂风 甲板 盛夏 石阶 码头 砰 破晓
        礁石 积雪 空荡 窗台 站台 繁星 细雨 绿油油 群山 苍凉 苍茫 草原
        荒凉 萧瑟 萧索 落叶 薄雾 街角 诡异 诡秘 走廊 路口 车厢 车站
        转眼间 轰 迷离 长街 门口 闪电 闷热 阁楼 阴冷 阴森 阴沉 阵雨
        院落 雨丝 雨幕 雨点 雨蒙蒙 雷声 雷雨 雾气 雾蒙蒙 雾霭 静悄悄 静谧
        风浪 黄昏 黎明 黑洞洞 黑漆漆
    """,
    'imagery': """
    """,
}
OLD_WORDS = {cat: tuple(text.split()) for cat, text in _OLD_WORDS_RAW.items()}
OLD_PAIRS = {(cat, word) for cat, words in OLD_WORDS.items() for word in words}

_HAN_RE = re.compile(r"^[\u4e00-\u9fff]+$")
_BASE_FIELDS = {"id", "word", "category", "wordClass", "polarity", "builtin"}
_OPTIONAL_FIELDS = {
    "compositeAction", "contextSensitive", "contextPositive", "contextNegative",
    "speechAct", "note",
}


class _SeedCase(unittest.TestCase):
    """公共夹具：一次性构建词库并按类目分组。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.all_entries = seed.build_lexicon()
        cls.entries = cls.all_entries[:ALL_TOTAL]
        cls.by_cat = {
            cat: [e for e in cls.entries if e["category"] == cat] for cat in CATEGORY_ORDER
        }
        # v4：前 1972 条是 v3 定稿原样，之后 432 条是 v4 追加。
        cls.v3_base = cls.entries[:V3_BASELINE_TOTAL]
        # v4.1 冻结段；v4.2 追加段（最后 175 条）不在本文件旧口径内。
        cls.v4_new = cls.entries[V3_BASELINE_TOTAL:V4_TOTAL]
        cls.by_cat_v3 = {
            cat: [e for e in cls.v3_base if e["category"] == cat] for cat in CATEGORY_ORDER
        }
        cls.new_entries = [
            e for e in cls.entries if (e["category"], e["word"]) not in OLD_PAIRS
        ]


class TestV3Metadata(_SeedCase):
    def test_version_and_public_constants(self) -> None:
        self.assertEqual(seed.DEFAULT_LEXICON_VERSION,
                         getattr(storage, "DEFAULT_LEXICON_VERSION", None))
        self.assertGreaterEqual(tuple(int(part) for part in seed.DEFAULT_LEXICON_VERSION.split(".")),
                                (4, 2), "词库版本不能低于本文件验收的 4.2.0")
        self.assertEqual(tuple(seed.CATEGORY_ORDER), CATEGORY_ORDER)
        self.assertEqual(seed.CATEGORY_LABELS, CATEGORY_LABELS)
        self.assertEqual(tuple(seed.POLARITIES), POLARITIES)
        self.assertEqual(tuple(seed.POLARITY_CATEGORIES), POLARITY_CATEGORIES)
        self.assertEqual(tuple(seed.NON_POLARITY_CATEGORIES), NON_POLARITY_CATEGORIES)
        self.assertEqual(tuple(seed.WORD_CLASSES), WORD_CLASSES)
        self.assertEqual(tuple(seed.SPEECH_ACTS), SPEECH_ACT_ENUM)
        self.assertEqual(seed.TAG_FIELDS, TAG_FIELD)
        self.assertEqual(seed.ID_PREFIXES, ID_PREFIXES)
        self.assertEqual(seed.CONTEXT_MAX_CHARS, 160)
        self.assertEqual(set(seed.TAG_ENUMS), set(CATEGORY_ORDER))
        for cat in CATEGORY_ORDER:
            self.assertEqual(tuple(seed.TAG_ENUMS[cat]), TAG_ENUMS[cat])

    def test_lexicon_counts_sync(self) -> None:
        counts = seed.lexicon_counts()
        self.assertEqual(tuple(counts.keys()), CATEGORY_ORDER)
        self.assertEqual(set(counts), set(CATEGORY_LABELS))
        self.assertEqual(dict(Counter(e["category"] for e in self.all_entries)), counts)
        for cat in CATEGORY_ORDER:
            self.assertGreaterEqual(counts[cat], len(self.by_cat[cat]))
            self.assertGreaterEqual(
                counts[cat], CATEGORY_MINIMUMS[cat], f"{cat} 词条数低于下限"
            )

    def test_total_size_and_new_word_volume(self) -> None:
        total = len(self.entries)
        self.assertEqual(total, ALL_TOTAL, "v4.2 词库总量应为 2553（v4.1 的 2378 + v4.2 新 175）")
        self.assertEqual(len(self.v3_base), V3_BASELINE_TOTAL, "v3 基线 1972 条必须原样在前")
        self.assertEqual(len(self.v4_new), V4_NEW_TOTAL, "v4/v4.1 新增段应为 406 条")
        self.assertGreaterEqual(len(self.v4_new), V4_NEW_MIN, "v4 新增不得少于 320 条")
        self.assertLessEqual(len(self.v4_new), V4_NEW_MAX, "v4 新增不得多于 450 条")
        self.assertEqual(len(self.new_entries), total - 969)
        self.assertGreaterEqual(len(self.new_entries), 630, "旧 969 之外至少新增 630 词")


class TestV3Schema(_SeedCase):
    def test_required_fields_and_exact_tag_field(self) -> None:
        allowed = _BASE_FIELDS | set(TAG_FIELD.values()) | _OPTIONAL_FIELDS
        for e in self.entries:
            where = f'{e.get("category")}:{e.get("word")}'
            self.assertTrue(_BASE_FIELDS <= set(e), f"{where} 缺少必填字段")
            self.assertLessEqual(set(e), allowed, f"{where} 出现未知字段")
            self.assertIs(e["builtin"], True, f"{where} 内置词条 builtin 必须为 True")
            cat = e["category"]
            own = TAG_FIELD[cat]
            self.assertIn(own, e, f"{where} 缺少标签字段 {own}")
            self.assertIn(e[own], TAG_ENUMS[cat], f"{where} 标签非法：{e[own]!r}")
            for other_cat, other_field in TAG_FIELD.items():
                if other_cat != cat:
                    self.assertNotIn(other_field, e, f"{where} 不应带 {other_field}")
            for legacy in ("sentiment", "modalityKind", "modality", "modalityTag"):
                self.assertNotIn(legacy, e, f"{where} 残留旧字段 {legacy}")

    def test_id_prefix_and_contiguous_sequence(self) -> None:
        all_ids: list[str] = []
        for cat in CATEGORY_ORDER:
            prefix = ID_PREFIXES[cat]
            rows = self.by_cat[cat]
            expected = [f"{prefix}_{i:03d}" for i in range(1, len(rows) + 1)]
            self.assertEqual([e["id"] for e in rows], expected, f"{cat} ID 不连续或前缀错误")
            all_ids.extend(expected)
        self.assertEqual(len(all_ids), len(set(all_ids)), "ID 必须全库唯一")

    def test_no_duplicate_category_word_pairs(self) -> None:
        pairs = [(e["category"], e["word"]) for e in self.entries]
        self.assertEqual(len(pairs), len(set(pairs)), "存在重复 (category, word)")
        dup = [pair for pair, n in Counter(pairs).items() if n > 1]
        self.assertEqual(dup, [])

    def test_words_are_pure_han_and_reasonable_length(self) -> None:
        for e in self.entries:
            word = e["word"]
            self.assertIsInstance(word, str)
            self.assertEqual(word, word.strip())
            self.assertRegex(word, _HAN_RE, f"非纯汉字词条：{word!r}")
            self.assertGreaterEqual(len(word), 1)
            self.assertLessEqual(len(word), 6, f"词条过长：{word!r}")

    def test_deterministic_ordering(self) -> None:
        # 旧 1972 条（v3 定稿）仍按 v3 规则整段有序：类目 → 标签枚举 → 标签内 Unicode；
        # v4.1 的 36 条场景原位替换词（SCENE_CLEANUP_REPLACEMENTS）不参与标签内排序断言。
        cats = [e["category"] for e in self.v3_base]
        self.assertEqual(cats, sorted(cats, key=CATEGORY_ORDER.index), "类目未按契约顺序排列")
        for cat in CATEGORY_ORDER:
            rows = self.by_cat_v3[cat]
            field = TAG_FIELD[cat]
            tags = [e[field] for e in rows]
            self.assertEqual(
                tags, sorted(tags, key=TAG_ENUMS[cat].index), f"{cat} 的标签未按枚举顺序排列"
            )
            for tag in TAG_ENUMS[cat]:
                words = [
                    e["word"] for e in rows
                    if e[field] == tag and e["word"] not in SCENE_CLEANUP_REPLACEMENTS
                ]
                self.assertEqual(words, sorted(words), f"{cat}/{tag} 内词序未按 Unicode 排序")
        # v4.1 场景清理只动 scene 库：36 条替换词都在旧 1972 段的 地理空间/氛围基调 两块内。
        base_replacements = [e for e in self.v3_base if e["word"] in SCENE_CLEANUP_REPLACEMENTS]
        self.assertEqual(len(base_replacements), 36, "旧 1972 段应有 36 条场景原位替换词")
        self.assertEqual({e["category"] for e in base_replacements}, {"scene"})
        self.assertEqual({e[TAG_FIELD["scene"]] for e in base_replacements}, {"地理空间", "氛围基调"})
        self.assertEqual(
            sum(1 for e in self.v4_new if e["word"] in SCENE_CLEANUP_REPLACEMENTS), 0,
            "替换词只落在旧 1972 段，不应混入 v4 新词段",
        )
        # v4 新词追加在末尾：类目顺序 → 标签分块（首次出现顺序同标签枚举）→ 人工编排名单。
        cats_new = [e["category"] for e in self.v4_new]
        self.assertEqual(cats_new, sorted(cats_new, key=CATEGORY_ORDER.index), "v4 新词类目未按契约顺序追加")
        for cat in CATEGORY_ORDER:
            rows = [e for e in self.v4_new if e["category"] == cat]
            field = TAG_FIELD[cat]
            tags = [e[field] for e in rows]
            first_seen: list[str] = []
            for tag in tags:
                if tag not in first_seen:
                    first_seen.append(tag)
            # 人工编排名单按标签枚举顺序落笔；function-word 收尾段可复用既有标签（scene），
            # 故只校验“各标签首次出现顺序与枚举一致”，不要求严格的单块连续。
            self.assertEqual(
                first_seen, [t for t in TAG_ENUMS[cat] if t in set(first_seen)],
                f"{cat} 的 v4 新词标签首次出现顺序应与枚举一致",
            )


class TestV3PolarityAndMarkers(_SeedCase):
    def test_polarity_rule_by_category(self) -> None:
        for e in self.entries:
            cat = e["category"]
            if cat in POLARITY_CATEGORIES:
                self.assertIn(e["polarity"], POLARITIES, f'{cat}:{e["word"]} 极性非法')
            else:
                self.assertIsNone(e["polarity"], f'{cat}:{e["word"]} 必须不标极性')

    def test_five_polarity_levels_each_at_least_three(self) -> None:
        for cat in POLARITY_CATEGORIES:
            dist = Counter(e["polarity"] for e in self.by_cat[cat])
            for pol in POLARITIES:
                self.assertGreaterEqual(
                    dist.get(pol, 0), 3,
                    f"{cat} 的极性 {pol} 少于 3 条（实际 {dist.get(pol, 0)}）",
                )

    def test_context_sensitive_entries_have_dual_examples(self) -> None:
        ctx_entries = [e for e in self.entries if e.get("contextSensitive")]
        self.assertGreaterEqual(len(ctx_entries), 15, "contextSensitive 至少 15 条")
        by_cat = Counter(e["category"] for e in ctx_entries)
        for cat in POLARITY_CATEGORIES:
            self.assertGreaterEqual(
                by_cat.get(cat, 0), 5, f"contextSensitive 应覆盖 {cat} 且不少于 5 条"
            )
        for e in ctx_entries:
            where = f'{e["category"]}:{e["word"]}'
            self.assertIs(e["contextSensitive"], True, where)
            pos = e.get("contextPositive")
            neg = e.get("contextNegative")
            self.assertIsInstance(pos, str, f"{where} 缺 contextPositive")
            self.assertIsInstance(neg, str, f"{where} 缺 contextNegative")
            self.assertTrue(pos.strip(), f"{where} contextPositive 为空")
            self.assertTrue(neg.strip(), f"{where} contextNegative 为空")
            self.assertLessEqual(len(pos), 160, f"{where} contextPositive 超过 160 字")
            self.assertLessEqual(len(neg), 160, f"{where} contextNegative 超过 160 字")
            self.assertNotEqual(pos.strip(), neg.strip(), f"{where} 正负例句不能相同")
            self.assertGreaterEqual(len(pos.strip()), 6, f"{where} 正例句过短")
            self.assertGreaterEqual(len(neg.strip()), 6, f"{where} 负例句过短")
        for e in self.entries:
            if not e.get("contextSensitive"):
                self.assertFalse(e.get("contextSensitive", False))
                self.assertIsNone(e.get("contextPositive"))
                self.assertIsNone(e.get("contextNegative"))

    def test_speech_act_coverage(self) -> None:
        with_act = [e for e in self.entries if e.get("speechAct")]
        self.assertGreaterEqual(len(with_act), 30, "speechAct 至少 30 条（契约底线 12）")
        combo = Counter((e["category"], e["speechAct"]) for e in with_act)
        for e in with_act:
            where = f'{e["category"]}:{e["word"]}'
            self.assertIn(e["speechAct"], SPEECH_ACT_ENUM, where)
            self.assertIn(e["category"], ("action", "expression"), where)
        for cat in ("action", "expression"):
            self.assertGreaterEqual(
                sum(1 for e in with_act if e["category"] == cat), 15,
                f"{cat} 的 speechAct 词条不少于 15",
            )
            for act in SPEECH_ACT_ENUM:
                self.assertGreaterEqual(
                    combo.get((cat, act), 0), 1, f"{cat} 缺少言语行为 {act}"
                )
        self.assertTrue(all(len(e["word"]) == 2 for e in with_act), "speechAct 词应为 2 字动词")
        self.assertTrue(
            all(e["wordClass"] in ("动词", "形容词") for e in with_act),
            "speechAct 词应为动词或神态形容词",
        )
        self.assertTrue(all(e["category"] in POLARITY_CATEGORIES for e in with_act))

    def test_composite_action(self) -> None:
        composite = [e for e in self.entries if e.get("compositeAction") is True]
        self.assertGreaterEqual(len(composite), 15, "compositeAction 至少 15 条")
        self.assertEqual(len(OLD_COMPOSITE_WORDS), 32)
        for e in composite:
            self.assertEqual(e["category"], "action", f'{e["word"]} 非 action 却标 compositeAction')
        for e in self.entries:
            if e["category"] != "action":
                self.assertFalse(e.get("compositeAction", False))
            else:
                self.assertIsInstance(e.get("compositeAction", False), bool)
        action_by_word = {e["word"]: e for e in self.by_cat["action"]}
        for word in OLD_COMPOSITE_WORDS:
            self.assertIn(word, action_by_word, f"旧复合动作 {word} 丢失")
            self.assertTrue(
                action_by_word[word].get("compositeAction"), f"旧复合动作 {word} 未保留标记"
            )
        new_composite = [
            e for e in composite if (e["category"], e["word"]) not in OLD_PAIRS
        ]
        self.assertGreaterEqual(len(new_composite), 15, "应至少新增 15 条复合动作")


class TestV3TagCoverage(_SeedCase):
    def test_every_tag_populated(self) -> None:
        for cat in CATEGORY_ORDER:
            field = TAG_FIELD[cat]
            dist = Counter(e[field] for e in self.by_cat[cat])
            self.assertEqual(
                set(dist), set(TAG_ENUMS[cat]), f"{cat} 的标签集合与契约不一致"
            )
            for tag in TAG_ENUMS[cat]:
                self.assertGreaterEqual(
                    dist[tag], TAG_MINIMUMS[cat],
                    f"{cat}/{tag} 仅 {dist[tag]} 条，低于下限 {TAG_MINIMUMS[cat]}",
                )

    def test_emotion_has_25_tags(self) -> None:
        self.assertEqual(len(TAG_ENUMS["emotion"]), 25)
        self.assertEqual(len(set(TAG_ENUMS["emotion"])), 25)
        dist = Counter(e["emotionTag"] for e in self.by_cat["emotion"])
        self.assertEqual(len(dist), 25)
        self.assertEqual(set(dist), set(TAG_ENUMS["emotion"]))

    def test_new_words_expand_every_category(self) -> None:
        by_cat = Counter(e["category"] for e in self.new_entries)
        for cat in CATEGORY_ORDER:
            self.assertGreaterEqual(
                by_cat.get(cat, 0), 100, f"{cat} 新增词不足 100 条（实际 {by_cat.get(cat, 0)}）"
            )


class TestV3WordClassAndLength(_SeedCase):
    def test_eight_word_classes_covered(self) -> None:
        """v4.1（ENG-03）：内置词库覆盖 7 类词性；8 类枚举保留，代词在内置库中为 0 条。"""
        dist = Counter(e["wordClass"] for e in self.entries)
        builtin_classes = set(WORD_CLASSES) - {"代词"}
        self.assertEqual(set(dist), builtin_classes, "v4.1 内置词库应恰好覆盖 7 类词性")
        self.assertEqual(dist.get("代词", 0), 0, "v4.1 清退场景代词后内置词库不应再有代词")
        for wc in builtin_classes:
            self.assertGreaterEqual(dist[wc], 5, f"词性 {wc} 少于 5 条")
        for wc in ("量词", "介词/方位词", "拟声词"):
            self.assertGreaterEqual(dist[wc], 15, f"新词性 {wc} 真实覆盖不足（<15）")
        new_dist = Counter(e["wordClass"] for e in self.new_entries)
        self.assertEqual(new_dist.get("代词", 0), 0, "旧 969 之外的新增词不应再收代词")
        self.assertGreaterEqual(new_dist.get("介词/方位词", 0), 10, "新增词中 介词/方位词 少于 10 条")
        for wc in builtin_classes - {"介词/方位词"}:
            self.assertGreaterEqual(new_dist.get(wc, 0), 10, f"新增词中 {wc} 少于 10 条")

    def test_two_char_priority(self) -> None:
        lens_all = Counter(len(e["word"]) for e in self.entries)
        lens_new = Counter(len(e["word"]) for e in self.new_entries)
        self.assertEqual(lens_all.most_common(1)[0][0], 2, "全库应按 2 字词为主")
        self.assertGreaterEqual(lens_all[2] / len(self.entries), 0.70, "全库 2 字占比 ≥70%")
        self.assertGreaterEqual(lens_new[2] / len(self.new_entries), 0.60, "新词 2 字占比 ≥60%")
        self.assertGreater(
            lens_new[2], sum(v for k, v in lens_new.items() if k != 2),
            "新词 2 字数量应多于其他字数之和",
        )
        self.assertLessEqual(
            lens_new.get(4, 0) / len(self.new_entries), 0.40, "4 字成语不应成为扩充主力"
        )
        self.assertGreaterEqual(lens_all.get(1, 0), 10, "应保留一定数量 1 字词")
        self.assertGreater(lens_all.get(3, 0), 0, "应有 3 字词")
        self.assertGreater(lens_all.get(4, 0), 0, "应有 4 字词")


class TestV3OldLibraryCoverage(_SeedCase):
    def test_embedded_old_969_integrity(self) -> None:
        self.assertEqual(len(OLD_PAIRS), 969, "内嵌旧词集合应为 969 个唯一词")
        self.assertEqual(
            {cat: len(words) for cat, words in OLD_WORDS.items()},
            OLD_CATEGORY_COUNTS,
            "内嵌旧词分类计数与契约映射不一致",
        )
        for cat, words in OLD_WORDS.items():
            self.assertEqual(len(words), len(set(words)), f"{cat} 旧词列表有重复")

    def test_old_969_all_preserved_in_mapped_category(self) -> None:
        present = {(e["category"], e["word"]) for e in self.entries}
        missing = sorted(pair for pair in OLD_PAIRS if pair not in present)
        self.assertEqual(missing, [], f"旧 969 词丢失 {len(missing)} 条：{missing[:10]}")
        self.assertEqual(len(OLD_PAIRS & present), 969, "旧 969 词保留率必须为 100%")

    def test_old_emotion_words_stay_emotion(self) -> None:
        for word in OLD_WORDS["emotion"]:
            self.assertIn(word, {e["word"] for e in self.by_cat["emotion"]})
        for word in OLD_WORDS["emotion"]:
            self.assertNotIn(word, {e["word"] for e in self.by_cat["action"] + self.by_cat["expression"]})


class TestV3BuildDeterminismAndStorage(_SeedCase):
    def test_build_is_deterministic_and_idempotent(self) -> None:
        first = seed.build_lexicon()
        second = seed.build_lexicon()
        self.assertEqual(first, second, "两次 build_lexicon 结果必须一致")
        self.assertEqual(first, self.all_entries)
        baseline = copy.deepcopy(self.all_entries)
        second[0]["word"] = "被篡改"
        second[-1]["polarity"] = "strong_positive"
        second.pop()
        second.append({"word": "额外"})
        self.assertEqual(seed.build_lexicon(), baseline, "修改返回值不得污染下一次构建")
        self.assertEqual(
            seed.lexicon_counts(),
            dict(Counter(e["category"] for e in self.all_entries)),
        )
        self.assertIsNot(first[0], seed.build_lexicon()[0], "每次应返回新的 dict 对象")

    def test_storage_validate_lexicon_accepts_seed(self) -> None:
        snapshot = copy.deepcopy(self.all_entries)
        normalized = storage.validate_lexicon(self.all_entries)
        self.assertEqual(self.all_entries, snapshot, "validate_lexicon 不应修改入参")
        self.assertEqual(len(normalized), len(self.all_entries), "validate_lexicon 不应丢弃内置词条")
        for raw, norm in zip(self.all_entries, normalized):
            for key, value in raw.items():
                self.assertEqual(
                    norm.get(key), value,
                    f'validate_lexicon 改了 {raw["category"]}:{raw["word"]} 的 {key}',
                )
            self.assertEqual(norm["category"], raw["category"])
            self.assertEqual(norm["word"], raw["word"])
        self.assertEqual(dict(Counter(e["category"] for e in normalized)), dict(seed.lexicon_counts()))
        self.assertEqual(storage.DEFAULT_LEXICON_VERSION, seed.DEFAULT_LEXICON_VERSION)


if __name__ == "__main__":
    unittest.main(verbosity=2)
