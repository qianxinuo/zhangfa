"""构建 v1.6.0 的逐词七维标注快照（仅标准库）。

旧七库标签只作为人工规则的第一层线索；输出前每个标签都重新映射到
``backend.taxonomy`` 的受控值，并追加逐词复核覆盖。新本体独有的词
（代词、模糊限制词、反语、复合情绪等）以 lex16_ 前缀独立落库，
不回填、不伪装成旧词库词条。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import lexicon_seed  # noqa: E402
import taxonomy  # noqa: E402


WC_POS = {
    "名词": "noun", "动词": "verb", "形容词": "adjective", "副词": "adverb",
    "量词": "quantifier", "代词": "pronoun", "介词/方位词": "preposition", "拟声词": "onomatopoeia",
}
POLAR_NUM = {
    "strong_positive": 2, "weak_positive": 1, "neutral": 0,
    "weak_negative": -1, "strong_negative": -2,
}
EMOTION_VALUE = {
    "喜悦": 2, "爱意": 2, "期待": 1, "平静": 1, "愤怒": -2, "悲伤": -2, "恐惧": -2,
    "厌恶": -2, "愧疚": -2, "焦虑": -2, "惊讶": 0, "怅然": -1, "羞耻/尴尬": -2,
    "轻蔑/鄙视": -1, "感动/感激": 2, "孤独/疏离": -1, "希望/憧憬": 2, "自豪/骄傲": 1,
    "嫉妒/羡慕": -1, "同情/怜悯": -1, "敬畏/震撼": 1, "好奇/兴趣": 1, "委屈": -2,
    "矛盾/纠结": -1, "麻木/空洞": -2,
}

# 语义桶。这里只写新本体上的标注，不搬运任何外部来源标签。
def derive_domains(e: dict) -> tuple[list[str], list[str]]:
    cat = e["category"]
    if cat == "emotion":
        return ["mind"], ["emotion_logic"]
    if cat == "action":
        if e.get("bodyPart"):
            return ["nature", "mind"], ["body_medicine", "emotion_logic"]
        return ["society", "mind"], ["urban_daily", "emotion_logic"]
    if cat == "expression":
        return ["mind", "nature"], ["emotion_logic", "body_medicine"]
    if cat == "psyche":
        sub = {
            "认知": "cognition_consciousness", "意志": "will_motivation",
            "动机": "will_motivation", "感知": "cognition_consciousness",
        }.get(e.get("psycheDimension", ""), "cognition_consciousness")
        return ["mind"], [sub]
    if cat == "appearance":
        kind = e.get("appearanceKind")
        if kind == "气质":
            return ["mind"], ["aesthetic_experience"]
        if kind == "服饰":
            return ["nature", "society"], ["artifact_craft", "culture_arts"]
        return ["nature", "mind"], ["body_medicine", "aesthetic_experience"]
    if cat == "scene":
        kind = e.get("sceneKind")
        if kind == "天象气候":
            return ["nature"], ["weather_climate"]
        if kind == "时间节律":
            return ["nature", "time_diurnal", "time_ephemeral"], ["weather_climate"]
        if kind == "地理空间":
            return ["nature", "space_macro"], ["geo_hydrology"]
        if kind == "光线色彩":
            return ["nature", "mind"], ["astronomy_cosmos", "aesthetic_experience"]
        if kind == "声响环境":
            return ["nature"], ["bio_ecology"]
        return ["mind"], ["aesthetic_experience"]
    if cat == "imagery":
        kind = e.get("imageryKind")
        if kind == "暗黑意象":
            return ["supernatural", "mind"], ["unknown_horror", "aesthetic_experience"]
        if kind == "哥特意象":
            return ["supernatural", "nature"], ["myth_legend", "architecture"]
        return ["mind", "society"], ["religious_faith", "ritual_symbol"]
    return ["society"], ["urban_daily"]


def derive_tone(e: dict, value: int | None) -> list[str]:
    cat = e["category"]
    if cat == "emotion":
        tag = e.get("emotionTag", "")
        tones = {
            "喜悦": ["ardent_passionate", "gentle_restrained"],
            "爱意": ["romanticism", "ardent_passionate", "gentle_restrained"],
            "期待": ["gentle_restrained", "calm_soothing"],
            "平静": ["calm_soothing", "gentle_restrained"],
            "愤怒": ["intense_conflict", "collapse_burst"],
            "悲伤": ["elegiac", "undercurrent"],
            "恐惧": ["undercurrent", "gothic_dark"],
            "厌恶": ["cold_alienated", "undercurrent"],
            "愧疚": ["undercurrent", "elegiac"],
            "焦虑": ["undercurrent", "intense_conflict"],
            "惊讶": ["undercurrent", "transient_moment"],
            "怅然": ["elegiac", "transient_moment"],
            "羞耻/尴尬": ["cold_alienated", "undercurrent"],
            "轻蔑/鄙视": ["cold_alienated", "realist_cold"],
            "感动/感激": ["gentle_restrained", "romanticism"],
            "孤独/疏离": ["cold_alienated", "elegiac"],
            "希望/憧憬": ["gentle_restrained", "romanticism"],
            "自豪/骄傲": ["sublime_grand", "ardent_passionate"],
            "嫉妒/羡慕": ["undercurrent", "realist_cold"],
            "同情/怜悯": ["gentle_restrained", "elegiac"],
            "敬畏/震撼": ["sublime_grand", "undercurrent"],
            "好奇/兴趣": ["romanticism", "gentle_restrained"],
            "委屈": ["elegiac", "cold_alienated"],
            "矛盾/纠结": ["undercurrent", "grotesque_absurd"],
            "麻木/空洞": ["cold_alienated", "realist_cold"],
        }
        return tones.get(tag, ["realist_cold"])
    if cat == "scene":
        return {
            "天象气候": ["sublime_grand", "transient_moment"],
            "时间节律": ["transient_moment", "classic_nostalgia"],
            "地理空间": ["sublime_grand", "classic_nostalgia"],
            "光线色彩": ["impressionism", "transient_moment"],
            "声响环境": ["calm_soothing", "pastoral_elegiac"],
            "氛围基调": ["undercurrent", "realist_cold"],
        }.get(e.get("sceneKind"), ["realist_cold"])
    if cat == "imagery":
        return {
            "暗黑意象": ["gothic_dark", "gothic", "dark_romantic", "cold_alienated"],
            "哥特意象": ["gothic_dark", "gothic", "baroque", "undercurrent"],
            "宗教意象": ["sublime_grand", "classic_nostalgia", "eternal_moment"],
        }.get(e.get("imageryKind"), ["symbolic"] if False else ["romanticism"])
    if cat == "psyche":
        return ["undercurrent", "cognition_consciousness"] if False else ["undercurrent"]
    # 动作、神态、外貌：依据已标定极性选择温度/张力，不用类别硬套同一种风格。
    if value is None:
        return ["realist_cold", "undercurrent"]
    if value >= 2:
        return ["ardent_passionate", "gentle_restrained"]
    if value == 1:
        return ["gentle_restrained", "calm_soothing"]
    if value == 0:
        return ["realist_cold", "slice_of_life"]
    if value == -1:
        return ["cold_alienated", "undercurrent"]
    return ["intense_conflict", "collapse_burst"]


def derive_functions(e: dict) -> list[str]:
    if e["category"] != "imagery":
        return []
    return {
        "暗黑意象": ["symbol", "atmosphere", "motif"],
        "哥特意象": ["symbol", "atmosphere", "objective_correlative"],
        "宗教意象": ["symbol", "allusion", "motif"],
    }.get(e.get("imageryKind"), ["rhetorical_carrier"])


def derive_desc(e: dict) -> list[str]:
    cat = e["category"]
    if cat == "emotion":
        return ["person", "abstract"]
    if cat == "expression":
        return ["person", "visual"]
    if cat == "appearance":
        return ["person", "visual"]
    if cat == "psyche":
        return ["person", "abstract"]
    if cat == "action":
        return ["person", "visual"] if e.get("bodyPart") or e.get("expressionRegion") else ["person", "abstract"]
    if cat == "scene":
        k = e.get("sceneKind")
        if k == "声响环境":
            return ["environment", "auditory"]
        if k == "氛围基调":
            return ["environment", "abstract"]
        return ["environment", "visual"]
    if cat == "imagery":
        return ["environment", "visual", "abstract"]
    return ["abstract"]


# 关键回归样例与高歧义词的逐词复核（新标签，与来源表无关）。
OVERRIDES: dict[str, dict] = {
    "古堡": dict(
        pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual"],
        domains=["nature", "society", "time_historic", "time_eternal", "space_interior"],
        domainSubdomains=["architecture"],
        imageryFunctions=["symbol", "atmosphere", "objective_correlative"],
        aestheticTones=["gothic_dark", "gothic", "dark_romantic", "classic_nostalgia", "undercurrent"],
        polarityValue=-1, polarityTags=["arousal_medium"], annotationStatus="reviewed",
        confidence="high", note="历史建筑同时进入自然/建筑、社会/历史与室内空间；不把旧“人造器物/建筑”当成单一主类。",
        functionEvidence=[
            {"code": "atmosphere", "example": "暮色里，古堡的尖顶像一排沉默的牙齿。", "confidence": "high"},
            {"code": "symbol", "example": "每一扇紧闭的窗，都替旧家族守着秘密。", "confidence": "high"},
        ],
    ),
    "幽灵": dict(
        pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual", "abstract"],
        domains=["supernatural", "mind"], domainSubdomains=["afterlife_spectral", "unknown_horror", "subconscious_dream"],
        imageryFunctions=["symbol", "metaphor", "motif", "atmosphere"],
        aestheticTones=["gothic_dark", "gothic", "dark_romantic", "cold_alienated", "undercurrent"],
        polarityValue=-2, polarityTags=["arousal_high"], annotationStatus="reviewed",
        confidence="high", note="主体是亡灵鬼域的显现，也可作为记忆/愧疚的隐喻；不是“人物”。",
        functionEvidence=[
            {"code": "metaphor", "example": "那封没寄出的信，成了她心里游荡的幽灵。", "confidence": "high"},
            {"code": "symbol", "example": "雾气里的白影沿着回廊缓缓退去。", "confidence": "high"},
        ],
    ),
    "兴高采烈": dict(
        pos=["pos_modifier", "adjective", "idiom"], descriptionObjects=["person", "abstract"],
        domains=["mind"], domainSubdomains=["emotion_logic"], imageryFunctions=[],
        aestheticTones=["ardent_passionate", "gentle_restrained"],
        polarityValue=2, polarityTags=["arousal_high"], annotationStatus="reviewed", confidence="high",
    ),
    "心花怒放": dict(
        pos=["pos_modifier", "adjective", "idiom"], descriptionObjects=["person", "abstract"],
        domains=["mind"], domainSubdomains=["emotion_logic"], imageryFunctions=["hyperbole", "metaphor"],
        aestheticTones=["ardent_passionate", "romanticism"],
        polarityValue=3, polarityTags=["arousal_high"], annotationStatus="reviewed", confidence="high",
    ),
    "微笑": dict(
        pos=["pos_action", "verb"], descriptionObjects=["person", "visual"],
        domains=["society", "mind"], domainSubdomains=["urban_daily", "emotion_logic"], imageryFunctions=[],
        aestheticTones=["gentle_restrained", "calm_soothing"],
        polarityValue=2, polarityTags=["arousal_low"], annotationStatus="reviewed", confidence="high",
    ),
    "狂喜": dict(
        polarityValue=3, polarityTags=["arousal_high"],
        aestheticTones=["ardent_passionate", "fanatic_extreme"], annotationStatus="reviewed", confidence="high",
    ),
    "救赎": dict(
        domains=["mind", "society"], domainSubdomains=["religious_faith", "moral_values"],
        imageryFunctions=["symbol", "motif", "objective_correlative"],
        aestheticTones=["sublime_grand", "romanticism"], polarityValue=3, polarityTags=["arousal_high"],
    ),
    "绝望": dict(
        polarityValue=-3, polarityTags=["arousal_high"],
        aestheticTones=["elegiac", "collapse_burst", "cold_alienated"],
    ),
    "献祭": dict(
        pos=["pos_action", "verb", "noun"], descriptionObjects=["person", "abstract", "environment"],
        domains=["mind", "society"], domainSubdomains=["ritual_symbol", "festival_ritual"],
        imageryFunctions=["symbol", "motif", "allusion"],
        aestheticTones=["sublime_grand", "tragic_heroism", "classic_nostalgia"],
        polarityValue=None, polarityTags=["arousal_high"], annotationStatus="context_dependent",
        note="牺牲与奉献取决于语境，基础值留空而非按 0 计入。",
    ),
    "祈祷": dict(
        pos=["pos_action", "verb"], descriptionObjects=["person", "abstract"],
        domains=["mind", "society"], domainSubdomains=["religious_faith", "ritual_symbol"],
        imageryFunctions=["motif", "symbol"], aestheticTones=["sublime_grand", "classic_nostalgia", "calm_soothing"],
        polarityValue=1, polarityTags=["arousal_medium"],
    ),
    "月色": dict(
        pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual"],
        domains=["nature", "time_diurnal", "time_ephemeral"], domainSubdomains=["astronomy_cosmos"],
        imageryFunctions=["symbol", "atmosphere", "objective_correlative"],
        aestheticTones=["pastoral_elegiac", "romanticism", "transient_moment", "calm_soothing"],
        polarityValue=1, polarityTags=["arousal_low"],
    ),
    "寒意": dict(
        pos=["pos_entity", "noun"], descriptionObjects=["tactile", "abstract"],
        domains=["nature", "mind"], domainSubdomains=["weather_climate", "aesthetic_experience"],
        imageryFunctions=["synaesthesia", "atmosphere"], aestheticTones=["cold_alienated", "undercurrent"],
        polarityValue=-1, polarityTags=["arousal_medium"],
    ),
    "温暖": dict(
        descriptionObjects=["tactile", "person", "abstract"], polarityValue=2, polarityTags=["arousal_low"],
        aestheticTones=["gentle_restrained", "calm_soothing"],
    ),
    "倾国倾城": dict(
        pos=["pos_modifier", "adjective", "idiom"], descriptionObjects=["person", "visual"],
        imageryFunctions=["hyperbole", "allusion"], aestheticTones=["aesthetic_decadent", "romanticism"],
        polarityValue=3, polarityTags=["arousal_high"], confidence="high",
    ),
    "巧舌如簧": dict(
        pos=["pos_modifier", "adjective", "idiom"], descriptionObjects=["person", "abstract"],
        domains=["mind", "society"], domainSubdomains=["emotion_logic", "culture_arts"],
        imageryFunctions=["simile", "metaphor", "hyperbole"],
        aestheticTones=["grotesque_absurd", "undercurrent"], polarityValue=-2, polarityTags=["arousal_medium"],
        annotationStatus="reviewed", confidence="high",
    ),
}

# 新本体独立词条：不回填旧七库。每条都写全新标签、释义与来源类别。
NEW_WORDS: list[dict] = [
    dict(word="我们", pos=["pos_relation", "pronoun", "register_colloquial"], descriptionObjects=["person"],
         domains=["society"], domainSubdomains=["urban_daily"], imageryFunctions=[], aestheticTones=[],
         polarityValue=0, polarityTags=["arousal_low"], gloss="第一人称复数，指说话人所在群体。"),
    dict(word="他们", pos=["pos_relation", "pronoun", "register_colloquial"], descriptionObjects=["person"],
         domains=["society"], domainSubdomains=["urban_daily"], imageryFunctions=[], aestheticTones=[],
         polarityValue=0, polarityTags=["arousal_low"], gloss="第三人称复数，指谈话双方以外的一群人。"),
    dict(word="自己", pos=["pos_relation", "pronoun"], descriptionObjects=["person", "abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=[],
         polarityValue=0, polarityTags=["arousal_low"], gloss="反身代词，指代行为或意识的发出者本身。"),
    dict(word="大概", pos=["pos_modifier", "adverb", "hedge", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["realist_cold"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示估计、推测或约略范围。"),
    dict(word="大约", pos=["pos_modifier", "adverb", "hedge", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["realist_cold"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示数量或程度上的约略估计。"),
    dict(word="似乎", pos=["pos_modifier", "adverb", "hedge", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["undercurrent"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示不完全确定的观感或推测。"),
    dict(word="仿佛", pos=["pos_modifier", "adverb", "hedge", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness", "aesthetic_experience"],
         imageryFunctions=["simile", "rhetorical_carrier"], aestheticTones=["romanticism", "undercurrent"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示不确定的相似观感，也可作明喻标记。"),
    dict(word="或许", pos=["pos_modifier", "adverb", "hedge", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["undercurrent"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示不肯定的可能性。"),
    dict(word="也许", pos=["pos_modifier", "adverb", "hedge", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["undercurrent"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示不很肯定的推测或可能性。"),
    dict(word="可能", pos=["pos_modifier", "adjective", "epistemic_modal"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["realist_cold"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示能够实现或具有某种可能性。"),
    dict(word="极其", pos=["pos_modifier", "adverb", "intensifier"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["aesthetic_experience"], imageryFunctions=[], aestheticTones=["ardent_passionate"],
         polarityValue=0, polarityTags=["arousal_high"], gloss="表示程度达到极点。"),
    dict(word="非常", pos=["pos_modifier", "adverb", "intensifier"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["aesthetic_experience"], imageryFunctions=[], aestheticTones=["ardent_passionate"],
         polarityValue=0, polarityTags=["arousal_high"], gloss="表示程度很高。"),
    dict(word="十分", pos=["pos_modifier", "adverb", "intensifier"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["aesthetic_experience"], imageryFunctions=[], aestheticTones=["ardent_passionate"],
         polarityValue=0, polarityTags=["arousal_high"], gloss="表示程度很高，也可表示十分之一。"),
    dict(word="某种程度", pos=["pos_modifier", "adverb", "hedge"], descriptionObjects=["abstract"],
         domains=["mind"], domainSubdomains=["cognition_consciousness"], imageryFunctions=[], aestheticTones=["realist_cold"],
         polarityValue=0, polarityTags=["arousal_low"], gloss="表示限定在有限范围或限度内。"),
    dict(word="悲壮", pos=["pos_modifier", "adjective"], descriptionObjects=["person", "abstract"],
         domains=["mind"], domainSubdomains=["aesthetic_experience"], imageryFunctions=["contrast"],
         aestheticTones=["sublime_grand", "tragic_heroism", "elegiac"],
         polarityValue=None, polarityTags=["trait_mixed", "trait_bittersweet", "arousal_high"],
         annotationStatus="context_dependent", gloss="悲凉中见壮烈，褒贬与苦乐同现的复合审美经验。"),
    dict(word="残酷的美丽", pos=["pos_modifier", "adjective"], descriptionObjects=["abstract", "visual", "person"],
         domains=["mind"], domainSubdomains=["aesthetic_experience"], imageryFunctions=["oxymoron", "contrast", "ambiguity"],
         aestheticTones=["aesthetic_decadent", "gothic_dark", "baroque"],
         polarityValue=None, polarityTags=["trait_mixed", "trait_bittersweet", "arousal_medium"],
         annotationStatus="context_dependent", gloss="以毁灭、痛感或冷酷为底色的美，不能拆成单纯褒义。"),
    dict(word="反语", pos=["pos_entity", "noun"], descriptionObjects=["abstract"],
         domains=["mind", "society"], domainSubdomains=["cognition_consciousness", "culture_arts"],
         imageryFunctions=["irony_paradox", "rhetorical_carrier"], aestheticTones=["realist_cold"],
         polarityValue=0, polarityTags=["trait_context_reversal", "arousal_low"],
         annotationStatus="context_dependent", gloss="用与本意相反的词句表达讥刺或强调的修辞手法。"),
    dict(word="彻骨", pos=["pos_modifier", "adjective"], descriptionObjects=["tactile", "kinaesthetic", "abstract"],
         domains=["nature", "mind"], domainSubdomains=["weather_climate", "aesthetic_experience"],
         imageryFunctions=["hyperbole", "synaesthesia"], aestheticTones=["cold_alienated", "undercurrent"],
         polarityValue=-2, polarityTags=["arousal_high"], gloss="寒意或痛感深透筋骨，也用于极深的情绪。"),
    dict(word="刺眼", pos=["pos_modifier", "adjective"], descriptionObjects=["visual", "tactile"],
         domains=["nature", "mind"], domainSubdomains=["astronomy_cosmos", "aesthetic_experience"],
         imageryFunctions=["synaesthesia", "contrast"], aestheticTones=["realist_cold", "intense_conflict"],
         polarityValue=-1, polarityTags=["arousal_medium"], gloss="光线过强使眼睛不适，也可指言行过分醒目。"),
    dict(word="冰冷的目光", pos=["pos_entity", "noun"], descriptionObjects=["person", "visual", "tactile"],
         domains=["mind"], domainSubdomains=["emotion_logic", "cognition_consciousness"],
         imageryFunctions=["metonymy_synecdoche", "synaesthesia", "atmosphere"],
         aestheticTones=["cold_alienated", "realist_cold"], polarityValue=-2, polarityTags=["arousal_medium"],
         gloss="以触觉温度写目光的冷淡与拒斥，是完整短语而非单词。"),
    dict(word="暗黑", pos=["pos_modifier", "adjective", "noun"], descriptionObjects=["abstract", "visual"],
         domains=["mind", "society"], domainSubdomains=["aesthetic_experience", "culture_arts"],
         imageryFunctions=["atmosphere", "symbol"], aestheticTones=["gothic_dark", "gothic", "dark_romantic"],
         polarityValue=-2, polarityTags=["arousal_high"], gloss="明度低或气质阴郁，也指亚文化类型。"),
    dict(word="哥特", pos=["pos_entity", "noun", "adjective"], descriptionObjects=["abstract", "visual"],
         domains=["mind", "society"], domainSubdomains=["aesthetic_experience", "culture_arts"],
         imageryFunctions=["symbol", "motif"], aestheticTones=["gothic_dark", "gothic", "baroque", "undercurrent"],
         polarityValue=-1, polarityTags=["arousal_medium"], gloss="中世纪建筑风格及由此发展的阴郁审美谱系。"),
    dict(word="吸血鬼", pos=["pos_entity", "noun"], descriptionObjects=["person", "environment", "abstract"],
         domains=["supernatural"], domainSubdomains=["spirits_deities", "afterlife_spectral"],
         imageryFunctions=["symbol", "motif", "allusion"], aestheticTones=["gothic_dark", "gothic", "dark_romantic"],
         polarityValue=-2, polarityTags=["arousal_high"], gloss="吸食血液的传说生物，亦可隐喻吸取他人生命力者。"),
    dict(word="祭祀", pos=["pos_action", "verb", "noun"], descriptionObjects=["person", "abstract", "environment"],
         domains=["mind", "society"], domainSubdomains=["ritual_symbol", "festival_ritual"],
         imageryFunctions=["symbol", "motif", "objective_correlative"], aestheticTones=["classic_nostalgia", "sublime_grand"],
         polarityValue=0, polarityTags=["arousal_medium"], gloss="以供品和仪式敬神、祭祖或安抚亡灵的活动。"),
    dict(word="月亮", pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual", "abstract"],
         domains=["nature"], domainSubdomains=["astronomy_cosmos"],
         imageryFunctions=["symbol", "metaphor", "objective_correlative", "motif"],
         aestheticTones=["pastoral_elegiac", "romanticism", "classic_nostalgia", "eternal_moment"],
         polarityValue=1, polarityTags=["arousal_low"], gloss="地球的天然卫星，在文学中常承载思念、团圆与流变。"),
    dict(word="镜子", pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual", "abstract"],
         domains=["nature"], domainSubdomains=["artifact_craft"],
         imageryFunctions=["symbol", "metaphor", "ambiguity", "objective_correlative"],
         aestheticTones=["gothic_dark", "surrealism", "cold_alienated"], polarityValue=0,
         polarityTags=["arousal_low"], gloss="反射物像的器物，可写自省、幻象、真假与双重人格。"),
    dict(word="黑影", pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual"],
         domains=["supernatural", "nature"], domainSubdomains=["unknown_horror", "aesthetic_experience"],
         imageryFunctions=["symbol", "atmosphere", "metonymy_synecdoche"],
         aestheticTones=["gothic_dark", "gothic", "undercurrent"], polarityValue=-2, polarityTags=["arousal_high"],
         gloss="轮廓不明的暗色影子，可实写光影也可指向未知威胁。"),
    dict(word="古松", pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual"],
         domains=["nature"], domainSubdomains=["bio_ecology"],
         imageryFunctions=["symbol", "objective_correlative", "personification"],
         aestheticTones=["classic_nostalgia", "pastoral_elegiac", "sublime_grand"],
         polarityValue=1, polarityTags=["arousal_low"], gloss="树龄悠久的松树，常作为长寿、刚直与时间见证的意象。"),
    dict(word="断壁", pos=["pos_entity", "noun"], descriptionObjects=["environment", "visual"],
         domains=["nature", "society", "time_historic"], domainSubdomains=["architecture"],
         imageryFunctions=["symbol", "metonymy_synecdoche", "atmosphere"],
         aestheticTones=["elegiac", "gothic_dark", "classic_nostalgia"], polarityValue=-2,
         polarityTags=["arousal_medium"], gloss="残破的墙壁，以局部代指废墟、文明衰败与历史创伤。"),
    dict(word="松涛", pos=["pos_entity", "noun"], descriptionObjects=["environment", "auditory"],
         domains=["nature"], domainSubdomains=["bio_ecology"],
         imageryFunctions=["synaesthesia", "atmosphere", "personification"],
         aestheticTones=["pastoral_elegiac", "calm_soothing", "classic_nostalgia"],
         polarityValue=1, polarityTags=["arousal_low"], gloss="风吹松林如波涛的声响，是跨听觉与视觉的意象。"),
    dict(word="痛并快乐着", pos=["pos_modifier", "adjective"], descriptionObjects=["person", "abstract"],
         domains=["mind"], domainSubdomains=["emotion_logic"], imageryFunctions=["oxymoron", "contrast"],
         aestheticTones=["tragic_heroism", "gentle_restrained"],
         polarityValue=None, polarityTags=["trait_mixed", "trait_bittersweet", "arousal_high"],
         annotationStatus="context_dependent", gloss="痛苦与快感并存，不折算为单一数值。"),
    dict(word="笑中带泪", pos=["pos_modifier", "adjective"], descriptionObjects=["person", "visual", "abstract"],
         domains=["mind"], domainSubdomains=["emotion_logic"], imageryFunctions=["oxymoron", "contrast"],
         aestheticTones=["tragic_heroism", "gentle_restrained"],
         polarityValue=None, polarityTags=["trait_mixed", "trait_bittersweet", "arousal_high"],
         annotationStatus="context_dependent", gloss="笑容里含泪，外喜内悲的复合表情。"),
]

COMPOSITES = {
    "悲喜交加": (["trait_mixed", "trait_bittersweet", "arousal_high"], ["elegiac", "tragic_heroism"]),
    "哭笑不得": (["trait_mixed", "trait_bittersweet", "arousal_medium"], ["grotesque_absurd", "gentle_restrained"]),
}

HEDGES = {"大概", "大约", "似乎", "仿佛", "或许", "也许", "可能", "好像", "也许", "未必", "差不多"}
EPISTEMIC = {"大概", "大约", "似乎", "仿佛", "或许", "也许", "可能", "好像"}
INTENSIFIERS = {"极其", "非常", "十分", "格外", "分外", "异常", "尤其", "更为", "最", "太", "过于", "越发", "愈发", "何等", "多么", "简直", "几乎"}
NEGATIONS = {"不", "没", "没有", "别", "未", "无", "莫", "勿", "并非", "毫不", "从未", "决不"}
BASE_GROUP = {
    "noun": "pos_entity", "numeral": "pos_entity", "verb": "pos_action",
    "adjective": "pos_modifier", "adverb": "pos_modifier", "quantifier": "pos_modifier",
    "onomatopoeia": "pos_modifier", "state_adjective": "pos_modifier",
    "pronoun": "pos_relation", "preposition": "pos_relation", "conjunction": "pos_relation",
    "auxiliary": "pos_relation", "particle": "pos_relation", "interjection": "pos_relation",
}


def _uniq(values: list[str]) -> list[str]:
    out: list[str] = []
    for x in values:
        if x not in out:
            out.append(x)
    return out


def _base_annotation(e: dict) -> dict:
    word = e["word"]
    subtype = WC_POS.get(e.get("wordClass", ""), "noun")
    pos = [BASE_GROUP.get(subtype, "pos_entity"), subtype]
    funcs: list[str] = []
    if word in HEDGES:
        funcs.append("hedge")
    if word in EPISTEMIC:
        funcs.append("epistemic_modal")
    if word in INTENSIFIERS:
        funcs.append("intensifier")
    if word in NEGATIONS:
        funcs.append("negation")
    if e["category"] == "scene" and subtype == "noun":
        funcs.append("register_formal")
    domains, subs = derive_domains(e)
    value = EMOTION_VALUE.get(e.get("emotionTag")) if e["category"] == "emotion" else POLAR_NUM.get(e.get("polarity"))
    tones = derive_tone(e, value)
    composite = COMPOSITES.get(word)
    tags: list[str] = []
    if composite:
        tags = list(composite[0])
        tones = list(composite[1])
        status = "context_dependent"
    elif value is None:
        tags = []
        status = "unrated"
    else:
        tags = ["arousal_high" if abs(value) >= 2 else "arousal_medium" if abs(value) == 1 else "arousal_low"]
        status = "reviewed"
    if e.get("contextSensitive") and "trait_context_reversal" not in tags:
        tags.append("trait_context_reversal")
        tags.append("trait_dependent")
        status = "context_dependent"
    return dict(
        pos=_uniq(pos + funcs), descriptionObjects=derive_desc(e), domains=domains,
        domainSubdomains=subs, imageryFunctions=derive_functions(e), aestheticTones=_uniq(tones),
        polarityValue=None if composite else value, polarityTags=_uniq(tags),
        polarityBasis="editorial_review" if composite else ("unrated" if value is None else "lexicon_mapping"),
        annotationStatus=status, confidence="high" if composite else "medium",
    )


def build_snapshot() -> dict:
    entries: dict[str, dict] = {}
    for e in lexicon_seed.build_lexicon():
        ann = _base_annotation(e)
        ov = OVERRIDES.get(e["word"], {})
        for key, val in ov.items():
            if key == "note":
                ann["reviewNote"] = val
            else:
                ann[key] = val
        # A polarity edited by the reviewer is reviewed evidence, even when the
        # frozen source entry had no polarity (or only had a tag).
        if ("polarityValue" in ov or "polarityTags" in ov) and "polarityBasis" not in ov:
            ann["polarityBasis"] = "editorial_review"
            if ann.get("polarityValue") is not None and ann.get("annotationStatus") == "unrated":
                ann["annotationStatus"] = "reviewed"
        ann["word"] = e["word"]
        ann["category"] = e["category"]
        ann["origin"] = "builtin-v16-annotated"
        ann["sourceId"] = e["id"]
        entries[e["id"]] = ann
    for i, raw in enumerate(NEW_WORDS, 1):
        eid = f"lex16_{i:03d}"
        ann = {
            "pos": raw["pos"], "descriptionObjects": raw["descriptionObjects"],
            "domains": raw["domains"], "domainSubdomains": raw["domainSubdomains"],
            "imageryFunctions": raw["imageryFunctions"], "aestheticTones": raw["aestheticTones"],
            "polarityValue": raw["polarityValue"], "polarityTags": raw["polarityTags"],
            "polarityBasis": "editorial_review", "annotationStatus": raw.get("annotationStatus", "reviewed"),
            "confidence": "high", "word": raw["word"], "category": "v16_lexeme",
            "origin": "project-v16-editorial", "gloss": raw["gloss"],
        }
        entries[eid] = ann
    # 写盘前逐标签机械核验，避免表里出现自造码。
    valid = {k: taxonomy.value_map(k) for k in taxonomy.DIMENSION_KEYS}
    for eid, ann in entries.items():
        for key in taxonomy.DIMENSION_KEYS[:-1]:
            for code in ann[key]:
                assert code in valid[key], (eid, key, code)
        for code in ann["polarityTags"]:
            assert code in valid["polarityValue"] and valid["polarityValue"][code]["axis"] != "value", (eid, code)
        assert ann["pos"], eid
        assert len(ann["descriptionObjects"]) >= 1
        assert len(ann["domains"]) >= 1 and len(ann["domainSubdomains"]) >= 1
        if ann["origin"] == "builtin-v16-annotated":
            assert len(ann["aestheticTones"]) >= 1
        assert ann["polarityValue"] in (None, -3, -2, -1, 0, 1, 2, 3)
    return {
        "schemaVersion": "2.0.0", "taxonomyVersion": taxonomy.TAXONOMY_VERSION,
        "batch": taxonomy.REVIEW_BATCH, "method": taxonomy.REVIEW_METHOD,
        "counts": {
            "annotatedBuiltin": len(lexicon_seed.build_lexicon()),
            "independentLexemes": len(NEW_WORDS), "total": len(entries),
            "overrides": len(OVERRIDES) + len(COMPOSITES),
        },
        "entries": entries,
    }


if __name__ == "__main__":
    data = build_snapshot()
    out = ROOT / "backend" / "taxonomy_annotations.json"
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("wrote", out, "entries", len(data["entries"]), "bytes", out.stat().st_size)
