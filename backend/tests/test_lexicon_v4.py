"""章法 v4 / v4.1 内置词库种子冻结验收测试（V4_CONTRACT.md §2.3；v4.1 = ENG-03 场景库清理）。

本文件只验收 v4.1 冻结段（前 2378 条）；v4.2 常用叙事词增补段及其哈希由
``test_lexicon_v42.py`` 验收，确保本次新增不改动任何旧词/旧 ID/旧排序。

v4 在 v3（1972 条）基础上，从 28 篇原创语料人工筛选并逐条标注 432 条新词。
**v4.1（ENG-03）清退场景库 62 个代词/介词类虚词**：旧 1972 段原位替换 36 条场景词
（20 代词 + 16 介词 → 真实场景词，条数/ID 位次不变），v4 段删除 26 条（12 代词 +
14 泛方位）；总量 2378（v4 段 406 条）。因此 v4.1 的「旧 1972 段」哈希与 v4 不同。
- 旧 1972 段：仅 36 条场景词原位替换，其余 1936 条顺序、ID 不变（规范化 JSON 哈希锁定）；
  新词追加在末尾；
- v4 段新词 406 条 ∈ [320, 450]，全部在语料中真实出现（attested），每条带匿名篇号 `note` 出处；
- 7 库 / 54 个标签全覆盖新增；v4 新词词性 6 类（代词、介词/方位词已清退）；2 字词 ≥70%；1 字只收中性拟声词；
- action/expression/appearance/scene 五级极性齐全；emotion/psyche/imagery 极性为 None；
- 新增 12 条 contextSensitive（双例句）、15 条 speechAct、17 条 compositeAction；
- build_lexicon 确定性/幂等；与 storage.validate_lexicon 兼容。

运行方式（在项目根目录 zhangfa 下）：
    python -m unittest backend.tests.test_lexicon_v4 -v
"""
from __future__ import annotations

import copy
import glob
import hashlib
import json
import os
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

# ---- 独立写死的 v4 期望值（不从 seed 反推，避免同时写错却“自洽”） ----------------
CATEGORY_ORDER = ("emotion", "action", "expression", "psyche", "appearance", "scene", "imagery")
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
POLARITIES = ("strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative")
POLARITY_CATEGORIES = ("action", "expression", "appearance", "scene")
NON_POLARITY_CATEGORIES = ("emotion", "psyche", "imagery")
WORD_CLASSES = ("动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词")
SPEECH_ACT_ENUM = ("疑问", "肯定", "否定", "感叹")
ID_PREFIXES = {
    "emotion": "lem", "action": "lact", "expression": "lexp", "psyche": "lpsy",
    "appearance": "lapp", "scene": "lscn", "imagery": "limg",
}

V3_BASELINE_TOTAL = 1972
V4_TOTAL = 2378
V4_NEW_TOTAL = 406
V4_NEW_MIN = 320
V4_NEW_MAX = 450
# v4.1 基线（ENG-03 清理后重算）：旧 1972 段哈希 + 全量哈希。
V3_BASELINE_SHA256 = "af25fd6e3d932d4dc685c0e99e755ce36a5f01f4e5614cdcec875fed8617b320"
V4_FULL_SHA256 = "25c4dd08dd1ee4823b52ce79639a30b3601dda2d4379c2bbfb4b49c378be505a"

V3_OLD_COUNTS = {
    "emotion": 571, "action": 424, "expression": 194, "psyche": 153,
    "appearance": 140, "scene": 373, "imagery": 117,
}
V4_COUNTS = {
    "emotion": 664, "action": 517, "expression": 246, "psyche": 193,
    "appearance": 188, "scene": 431, "imagery": 139,
}
V4_NEW_COUNTS = {
    "emotion": 93, "action": 93, "expression": 52, "psyche": 40,
    "appearance": 48, "scene": 58, "imagery": 22,
}
V4_NEW_WORD_CLASSES = {
    "形容词": 101, "副词": 12, "名词": 127, "动词": 154,
    "量词": 4, "拟声词": 8,
}
V4_NEW_LENGTHS = {1: 3, 2: 330, 3: 40, 4: 33}
V4_NEW_POLARITIES = {
    None: 155, "neutral": 189, "weak_negative": 22,
    "weak_positive": 26, "strong_positive": 4, "strong_negative": 10,
}
V4_NEW_POLARITY_BY_CATEGORY = {
    "action": {"neutral": 81, "weak_negative": 3, "weak_positive": 6,
               "strong_positive": 1, "strong_negative": 2},
    "expression": {"neutral": 34, "weak_negative": 10, "strong_negative": 3,
                   "weak_positive": 4, "strong_positive": 1},
    "appearance": {"neutral": 27, "strong_positive": 1, "weak_positive": 11,
                   "weak_negative": 7, "strong_negative": 2},
    "scene": {"neutral": 47, "weak_negative": 2, "weak_positive": 5,
              "strong_negative": 3, "strong_positive": 1},
}
V4_NEW_TAG_COUNTS = {
    "emotion": {
        "喜悦": 7, "爱意": 4, "期待": 2, "平静": 6, "愤怒": 5, "悲伤": 4, "恐惧": 6,
        "厌恶": 1, "愧疚": 1, "焦虑": 4, "惊讶": 7, "怅然": 4, "羞耻/尴尬": 4,
        "轻蔑/鄙视": 3, "感动/感激": 4, "孤独/疏离": 3, "希望/憧憬": 3, "自豪/骄傲": 2,
        "嫉妒/羡慕": 1, "同情/怜悯": 3, "敬畏/震撼": 2, "好奇/兴趣": 4, "委屈": 2,
        "矛盾/纠结": 5, "麻木/空洞": 6,
    },
    "action": {"头部": 13, "面部": 8, "眼神": 12, "颈肩": 4, "手臂手部": 27,
               "躯干": 13, "下肢": 16},
    "expression": {"眉部": 2, "眼部": 4, "口唇": 27, "面部整体": 19},
    "psyche": {"认知": 13, "意志": 10, "动机": 9, "感知": 8},
    "appearance": {"容貌": 10, "体型": 3, "服饰": 13, "气质": 17, "伤残/特征": 5},
    "scene": {"天象气候": 6, "时间节律": 10, "地理空间": 12, "光线色彩": 8,
              "声响环境": 11, "氛围基调": 11},
    "imagery": {"暗黑意象": 7, "哥特意象": 7, "宗教意象": 8},
}

# v4 新增的语境敏感词（12 条，四个极性库各 2–4 条）。
V4_CONTEXT_WORDS = {
    "action": frozenset({"抱起", "拍了拍", "按在", "贴近"}),
    "expression": frozenset({"嗓音", "语气", "笑意", "笑容"}),
    "appearance": frozenset({"结实", "华丽"}),
    "scene": frozenset({"暖风", "烛光"}),
}
V4_CONTEXT_MIN = 8
V4_CONTEXT_MAX = 15

# v4 新增言语行为（15 条）。
V4_SPEECH_ACTS = {
    "轻哼": "否定", "试探": "疑问", "打听": "疑问", "解释": "肯定", "说明": "肯定",
    "补充": "肯定", "嘱咐": "肯定", "保证": "肯定", "警告": "否定", "抱怨": "否定",
    "打断": "否定", "辩解": "否定", "插嘴": "否定", "轻叹": "感叹", "打趣": "感叹",
}
# v4 新增复合动作（17 条）。
V4_COMPOSITE_WORDS = frozenset({
    "一把抱住", "坐回", "回身", "侧过身", "回过身", "站起身", "站起来", "蹲下来",
    "翻身", "直起身", "扑倒", "跳下", "跳上", "跨过", "踩下", "爬上", "钻出",
})
# 不得作为新词收录的角色名/专名（以公开示例里的角色/地名做护栏）。
V4_BANNED_NEW_WORDS = frozenset({"林夏", "周予", "雾港"})

CORPUS_DIR = Path(os.environ.get("ZHANGFA_CORPUS_DIR", ""))
CORPUS_FILE_COUNT = 28
CORPUS_CHARS = 92279
CORPUS_HAN = 71303

_HAN_RE = re.compile(r"^[\u4e00-\u9fff]+$")
_NOTE_RE = re.compile(r"^语料篇 (\d{3})(?: 等 (\d+) 篇)?$")
_BASE_FIELDS = {"id", "word", "category", "wordClass", "polarity", "builtin"}
_OPTIONAL_FIELDS = {
    "compositeAction", "contextSensitive", "contextPositive", "contextNegative",
    "speechAct", "note",
}


def _canonical_sha256(entries: list[dict]) -> str:
    raw = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_corpus():
    """读取本地语料副本并核对冻结口径；未设置或版本不一致时返回 None（对应测试 skip）。

    作者原文与篇名不随仓库公开；把 `ZHANGFA_CORPUS_DIR` 指向与 v4 采词时一致的
    28 篇副本即可现场复核。若本地副本后来被编辑（篇数 / 字数 / 汉字数变化），
    出处断言不再适用，跳过而不是制造假失败。
    """
    if not CORPUS_DIR.is_dir():
        return None
    files = []
    for path in sorted(glob.glob(os.path.join(str(CORPUS_DIR), "*.md"))):
        name = os.path.basename(path)
        m = re.match(r"(\d+)\s+(.+)\.md$", name)
        if not m:
            continue
        text = open(path, encoding="utf-8-sig").read()
        files.append({"num": int(m.group(1)), "title": m.group(2), "text": text})
    if not files:
        return None
    text = "".join(f["text"] for f in files)
    if len(files) != CORPUS_FILE_COUNT:
        return None
    if len(text) != CORPUS_CHARS:
        return None
    if sum(1 for c in text if "\u4e00" <= c <= "\u9fff") != CORPUS_HAN:
        return None
    return files


class _V4SeedCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.all_entries = seed.build_lexicon()
        # 冻结范围：v4.1 基线 2378 条；v4.2 追加段不参与本文件的 v4 精确口径。
        cls.entries = cls.all_entries[:V4_TOTAL]
        cls.v3_entries = cls.entries[:V3_BASELINE_TOTAL]
        cls.new_entries = cls.entries[V3_BASELINE_TOTAL:]
        cls.by_cat_new = {
            cat: [e for e in cls.new_entries if e["category"] == cat] for cat in CATEGORY_ORDER
        }
        cls.old_pairs = {(e["category"], e["word"]) for e in cls.v3_entries}
        cls.new_pairs = {(e["category"], e["word"]) for e in cls.new_entries}
        cls.corpus = _load_corpus()


class TestV4Metadata(_V4SeedCase):
    def test_version_total_and_new_volume(self) -> None:
        self.assertEqual(seed.DEFAULT_LEXICON_VERSION,
                         getattr(storage, "DEFAULT_LEXICON_VERSION", None))
        self.assertGreaterEqual(tuple(int(part) for part in seed.DEFAULT_LEXICON_VERSION.split(".")),
                                (4, 2), "词库版本不能低于本文件验收的 4.2.0")
        self.assertEqual(len(self.entries), V4_TOTAL)
        self.assertEqual(len(self.v3_entries), V3_BASELINE_TOTAL)
        self.assertEqual(len(self.new_entries), V4_NEW_TOTAL)
        self.assertGreaterEqual(len(self.new_entries), V4_NEW_MIN, "v4 新增不足 320 条")
        self.assertLessEqual(len(self.new_entries), V4_NEW_MAX, "v4 新增超过 450 条")
        self.assertEqual(
            len(self.entries), V3_BASELINE_TOTAL + len(self.new_entries),
            "构建结果必须恰好是旧 1972 条 + v4 追加词",
        )

    def test_lexicon_counts_sync(self) -> None:
        counts = seed.lexicon_counts()
        self.assertEqual(tuple(counts.keys()), CATEGORY_ORDER)
        self.assertEqual(dict(Counter(e["category"] for e in self.entries)), V4_COUNTS)
        self.assertEqual(dict(counts), dict(Counter(e["category"] for e in seed.build_lexicon())),
                         "lexicon_counts() 必须与当前 seed 全量同步")
        frozen_counts = dict(Counter(e["category"] for e in self.entries))
        for cat in CATEGORY_ORDER:
            self.assertEqual(len(self.by_cat_new[cat]), V4_NEW_COUNTS[cat], f"{cat} 新增数不符")
            self.assertEqual(frozen_counts[cat] - V3_OLD_COUNTS[cat], V4_NEW_COUNTS[cat])

    def test_scene_cleanup_baseline_is_locked(self) -> None:
        """v4.1（ENG-03）：旧 1972 段仅 36 条场景词原位替换；哈希锁定 v4.1 基线。

        20 个场景代词与 16 个纯介词替换为真实场景词，条数 1972 与 ID 位次不变；
        被清退的 62 个词（含 v4 段的 12 代词 + 14 泛方位）在全库不得再出现。
        """
        self.assertEqual(_canonical_sha256(self.v3_entries), V3_BASELINE_SHA256,
                         "v4.1 旧 1972 段基线被改动（内容/字段/顺序/ID）")
        self.assertEqual(_canonical_sha256(self.entries[:V3_BASELINE_TOTAL]), V3_BASELINE_SHA256)
        self.assertEqual(len(seed.RETIRED_SCENE_WORDS), 62, "v4.1 应清退 62 个场景虚词")
        builtin_words = {e["word"] for e in self.entries if e["category"] == "scene"}
        self.assertEqual(builtin_words & set(seed.RETIRED_SCENE_WORDS), set(),
                         "被清退的场景代词/介词仍在场景库中")

    def test_new_entries_appended_grouped_by_category(self) -> None:
        cats = [e["category"] for e in self.new_entries]
        expected = [cat for cat in CATEGORY_ORDER for _ in range(V4_NEW_COUNTS[cat])]
        self.assertEqual(cats, expected, "v4 新词应按 CATEGORY_ORDER 分组追加在旧词之后")
        self.assertTrue(self.new_pairs.isdisjoint(self.old_pairs), "新词与旧词 (category, word) 冲突")
        self.assertEqual(len(self.new_pairs), V4_NEW_TOTAL)
        for cat in CATEGORY_ORDER:
            field = TAG_FIELD[cat]
            tags = [e[field] for e in self.by_cat_new[cat]]
            first_seen: list[str] = []
            for tag in tags:
                if tag not in first_seen:
                    first_seen.append(tag)
            # 人工编排名单按标签枚举顺序落笔；scene 末尾的虚词补收段复用既有标签，
            # 故只校验“各标签首次出现顺序与枚举一致”，不要求严格的单块连续。
            self.assertEqual(
                first_seen, [t for t in TAG_ENUMS[cat] if t in set(first_seen)],
                f"{cat} 新增词的标签首次出现顺序应与枚举一致",
            )
            self.assertEqual(set(tags), set(TAG_ENUMS[cat]), f"{cat} 新增词未覆盖全部标签")
        # 首个 / 最后一个新词锚点
        self.assertEqual(self.new_entries[0]["id"], "lem_572")
        self.assertEqual(self.new_entries[-1]["id"], "limg_139")


class TestV4SchemaAndIds(_V4SeedCase):
    def test_new_entries_schema_and_note(self) -> None:
        allowed = _BASE_FIELDS | set(TAG_FIELD.values()) | _OPTIONAL_FIELDS
        for e in self.new_entries:
            where = f'{e.get("category")}:{e.get("word")}'
            self.assertTrue(_BASE_FIELDS <= set(e), f"{where} 缺少必填字段")
            self.assertLessEqual(set(e), allowed, f"{where} 出现未知字段")
            self.assertIs(e["builtin"], True, f"{where} builtin 必须为 True")
            cat = e["category"]
            own = TAG_FIELD[cat]
            self.assertIn(own, e, f"{where} 缺少标签字段 {own}")
            self.assertIn(e[own], TAG_ENUMS[cat], f"{where} 标签非法：{e[own]!r}")
            for other_cat, other_field in TAG_FIELD.items():
                if other_cat != cat:
                    self.assertNotIn(other_field, e, f"{where} 不应带 {other_field}")
            self.assertIn("note", e, f"{where} 缺 note 出处")
            note = e["note"]
            self.assertIsInstance(note, str)
            self.assertTrue(note.strip())
            self.assertLessEqual(len(note), 300, f"{where} note 过长")
            self.assertRegex(note, _NOTE_RE, f"{where} note 格式不符：{note!r}")
            for legacy in ("sentiment", "modalityKind", "modality", "modalityTag"):
                self.assertNotIn(legacy, e, f"{where} 残留旧字段 {legacy}")
        # 每个新词都必须有出处（406/406）
        self.assertEqual(sum(1 for e in self.new_entries if e.get("note")), V4_NEW_TOTAL)

    def test_new_ids_continue_per_category(self) -> None:
        old_by_cat = Counter(e["category"] for e in self.v3_entries)
        all_ids: list[str] = []
        for cat in CATEGORY_ORDER:
            prefix = ID_PREFIXES[cat]
            rows = self.by_cat_new[cat]
            start = old_by_cat[cat] + 1
            expected = [f"{prefix}_{i:03d}" for i in range(start, start + len(rows))]
            self.assertEqual([e["id"] for e in rows], expected, f"{cat} 新词 ID 未续编或不连续")
            all_ids.extend(expected)
        self.assertEqual(len(all_ids), len(set(all_ids)), "新词 ID 必须唯一")
        self.assertTrue(set(all_ids).isdisjoint({e["id"] for e in self.v3_entries}),
                        "新词 ID 不得与旧词 ID 冲突")
        self.assertEqual(len({e["id"] for e in self.entries}), V4_TOTAL, "全库 ID 必须唯一")

    def test_unique_pairs_han_words_and_lengths(self) -> None:
        pairs = [(e["category"], e["word"]) for e in self.entries]
        self.assertEqual(len(pairs), len(set(pairs)), "存在重复 (category, word)")
        self.assertEqual(len(pairs), V4_TOTAL)
        for e in self.new_entries:
            word = e["word"]
            self.assertIsInstance(word, str)
            self.assertEqual(word, word.strip())
            self.assertRegex(word, _HAN_RE, f"非纯汉字新词：{word!r}")
            self.assertGreaterEqual(len(word), 1)
            self.assertLessEqual(len(word), 6, f"新词过长：{word!r}")

    def test_no_role_or_proper_names(self) -> None:
        banned = sorted({e["word"] for e in self.new_entries if e["word"] in V4_BANNED_NEW_WORDS})
        self.assertEqual(banned, [], f"v4 新词不应收角色名/专名：{banned}")

    def test_notes_match_corpus_first_occurrence(self) -> None:
        if not self.corpus:
            self.skipTest("未设置 ZHANGFA_CORPUS_DIR，或本地语料副本与 v4 冻结口径（28 篇 / 92,279 字 / 71,303 汉字）不一致，跳过 note 出处核验")
        by_num = {f["num"]: f for f in self.corpus}
        self.assertEqual(sorted(by_num), list(range(1, CORPUS_FILE_COUNT + 1)))
        for e in self.new_entries:
            where = f'{e["category"]}:{e["word"]}'
            m = _NOTE_RE.match(e["note"])
            self.assertIsNotNone(m, f"{where} note 无法解析")
            num = int(m.group(1))
            count = int(m.group(2)) if m.group(2) else 1
            self.assertIn(num, by_num, f"{where} note 篇号不存在：{num}")
            hits = [f["num"] for f in self.corpus if e["word"] in f["text"]]
            self.assertTrue(hits, f"{where} 新词未在任一语料篇目出现")
            self.assertEqual(num, hits[0], f"{where} note 应取首次出现的篇目 {hits[0]}")
            self.assertEqual(count, len(hits), f"{where} note 的“等 N 篇”与出现篇数不符")


class TestV4CorpusAttestation(_V4SeedCase):
    def test_corpus_baseline(self) -> None:
        if not self.corpus:
            self.skipTest("未设置 ZHANGFA_CORPUS_DIR，或本地语料副本与 v4 冻结口径不一致")
        text = "".join(f["text"] for f in self.corpus)
        self.assertEqual(len(self.corpus), CORPUS_FILE_COUNT)
        self.assertEqual(len(text), CORPUS_CHARS)
        self.assertEqual(sum(1 for c in text if "\u4e00" <= c <= "\u9fff"), CORPUS_HAN)

    def test_all_new_words_attested_in_corpus(self) -> None:
        if not self.corpus:
            self.skipTest("未设置 ZHANGFA_CORPUS_DIR，或本地语料副本与 v4 冻结口径不一致，跳过 attested 现场核验")
        blob = "\n".join(f["text"] for f in self.corpus)
        missing = sorted({e["word"] for e in self.new_entries if e["word"] not in blob})
        self.assertEqual(missing, [], f"v4 新词未在语料出现（{len(missing)} 个）：{missing[:20]}")

    def test_no_new_word_is_pure_function_char(self) -> None:
        """所有 432 个新词都能独立成词；单字新词只允许中性拟声词。"""
        singles = [e for e in self.new_entries if len(e["word"]) == 1]
        self.assertEqual(len(singles), V4_NEW_LENGTHS[1])
        for e in singles:
            self.assertEqual(e["wordClass"], "拟声词", f"1 字新词只收拟声词：{e['word']}")
            self.assertEqual(e["polarity"], "neutral", f"1 字新词应为中性：{e['word']}")
        self.assertEqual({e["word"] for e in singles}, {"哐", "咻", "汪"})


class TestV4Coverage(_V4SeedCase):
    def test_every_tag_gains_new_words(self) -> None:
        for cat in CATEGORY_ORDER:
            field = TAG_FIELD[cat]
            dist = Counter(e[field] for e in self.by_cat_new[cat])
            self.assertEqual(dict(dist), V4_NEW_TAG_COUNTS[cat], f"{cat} 新增词标签分布不符")
            self.assertEqual(set(dist), set(TAG_ENUMS[cat]), f"{cat} 有标签没有新增词")
            for tag in TAG_ENUMS[cat]:
                self.assertGreaterEqual(dist[tag], 1, f"{cat}/{tag} 没有新增词")
        self.assertEqual(sum(len(v) for v in V4_NEW_TAG_COUNTS.values()), 54)

    def test_new_word_class_coverage(self) -> None:
        dist = Counter(e["wordClass"] for e in self.new_entries)
        self.assertEqual(dict(dist), V4_NEW_WORD_CLASSES)
        expected_classes = set(WORD_CLASSES) - {"代词", "介词/方位词"}
        self.assertEqual(set(dist), expected_classes,
                         "v4.1 新词词性覆盖 6 类：代词、介词/方位词已随场景清理清退")
        for wc in expected_classes:
            self.assertGreaterEqual(dist[wc], 1, f"新增词中缺少词性 {wc}")
        # 功能词类（量词 / 拟声词）必须有真实覆盖而非 1–2 个
        for wc in ("量词", "拟声词"):
            self.assertGreaterEqual(dist[wc], 4, f"新增词性 {wc} 覆盖不足")
        self.assertNotIn("代词", dist, "v4.1 内置新词不应再收代词")

    def test_length_distribution_two_char_priority(self) -> None:
        lens = Counter(len(e["word"]) for e in self.new_entries)
        self.assertEqual(dict(lens), V4_NEW_LENGTHS)
        self.assertGreaterEqual(lens[2] / V4_NEW_TOTAL, 0.70, "v4 新词 2 字占比须 ≥70%")
        self.assertEqual(lens[2], 330)
        self.assertLessEqual(lens.get(4, 0) / V4_NEW_TOTAL, 0.15, "4 字成语不应成为扩容主力")
        self.assertEqual(lens.get(5, 0) + lens.get(6, 0), 0)
        self.assertGreater(lens[2], sum(v for k, v in lens.items() if k != 2))

    def test_polarity_rules_and_five_levels(self) -> None:
        for e in self.new_entries:
            cat = e["category"]
            if cat in POLARITY_CATEGORIES:
                self.assertIn(e["polarity"], POLARITIES, f'{cat}:{e["word"]} 极性非法')
            else:
                self.assertIsNone(e["polarity"], f'{cat}:{e["word"]} 必须不标极性')
        dist = Counter(e["polarity"] for e in self.new_entries)
        self.assertEqual(dict(dist), V4_NEW_POLARITIES)
        for cat in POLARITY_CATEGORIES:
            cat_dist = dict(Counter(e["polarity"] for e in self.by_cat_new[cat]))
            self.assertEqual(cat_dist, V4_NEW_POLARITY_BY_CATEGORY[cat], f"{cat} 极性分布不符")
            self.assertEqual(set(cat_dist), set(POLARITIES), f"{cat} 新增词五级极性不全")

    def test_context_sensitive_entries(self) -> None:
        ctx = [e for e in self.new_entries if e.get("contextSensitive")]
        self.assertGreaterEqual(len(ctx), V4_CONTEXT_MIN, "v4 新增 contextSensitive 至少 8 条")
        self.assertLessEqual(len(ctx), V4_CONTEXT_MAX, "v4 新增 contextSensitive 最多 15 条")
        self.assertEqual(len(ctx), 12)
        by_cat = Counter(e["category"] for e in ctx)
        for cat, words in V4_CONTEXT_WORDS.items():
            self.assertEqual(by_cat.get(cat, 0), len(words), f"{cat} contextSensitive 数量不符")
            self.assertEqual({e["word"] for e in ctx if e["category"] == cat}, set(words))
        for e in ctx:
            where = f'{e["category"]}:{e["word"]}'
            self.assertIs(e["contextSensitive"], True, where)
            pos = e.get("contextPositive")
            neg = e.get("contextNegative")
            self.assertIsInstance(pos, str, f"{where} 缺 contextPositive")
            self.assertIsInstance(neg, str, f"{where} 缺 contextNegative")
            self.assertTrue(pos.strip(), f"{where} contextPositive 为空")
            self.assertTrue(neg.strip(), f"{where} contextNegative 为空")
            self.assertGreaterEqual(len(pos.strip()), 6, f"{where} 正例句过短")
            self.assertGreaterEqual(len(neg.strip()), 6, f"{where} 负例句过短")
            self.assertLessEqual(len(pos), 160, f"{where} contextPositive 超过 160 字")
            self.assertLessEqual(len(neg), 160, f"{where} contextNegative 超过 160 字")
            self.assertNotEqual(pos.strip(), neg.strip(), f"{where} 正负例句不能相同")
            self.assertIn(e["word"], pos, f"{where} 正例句未使用该词")
            self.assertIn(e["word"], neg, f"{where} 负例句未使用该词")
        ctx_pairs = {(e["category"], e["word"]) for e in ctx}
        for e in self.new_entries:
            if (e["category"], e["word"]) not in ctx_pairs:
                self.assertFalse(e.get("contextSensitive", False))
                self.assertIsNone(e.get("contextPositive"))
                self.assertIsNone(e.get("contextNegative"))

    def test_speech_act_entries(self) -> None:
        with_act = [e for e in self.new_entries if e.get("speechAct")]
        self.assertEqual(len(with_act), len(V4_SPEECH_ACTS), "v4 新增 speechAct 数量不符")
        self.assertEqual({e["word"]: e["speechAct"] for e in with_act}, V4_SPEECH_ACTS)
        self.assertEqual({e["speechAct"] for e in with_act}, set(SPEECH_ACT_ENUM),
                         "v4 新增 speechAct 应覆盖四类言语行为")
        for e in with_act:
            where = f'{e["category"]}:{e["word"]}'
            self.assertIn(e["category"], ("action", "expression"), where)
            self.assertEqual(len(e["word"]), 2, f"{where} speechAct 词应为 2 字")
            self.assertEqual(e["wordClass"], "动词", f"{where} speechAct 词应为动词")
        self.assertGreaterEqual(len(with_act), 8, "v4 新增 speechAct 至少 8 条")

    def test_composite_action_entries(self) -> None:
        composite = [e for e in self.new_entries if e.get("compositeAction") is True]
        self.assertEqual({e["word"] for e in composite}, set(V4_COMPOSITE_WORDS))
        self.assertEqual(len(composite), len(V4_COMPOSITE_WORDS), "v4 新增 compositeAction 数量不符")
        self.assertGreaterEqual(len(composite), 15, "v4 新增 compositeAction 至少 15 条")
        for e in composite:
            self.assertEqual(e["category"], "action", f'{e["word"]} 非 action 却标 compositeAction')
        for e in self.new_entries:
            if e["category"] != "action":
                self.assertFalse(e.get("compositeAction", False))
        # v3 原有的 32 个复合动作必须仍在（v3 测试另有逐词校验）
        old_composite = [e for e in self.v3_entries if e.get("compositeAction") is True]
        self.assertGreaterEqual(len(old_composite), 32)


class TestV4DeterminismAndStorage(_V4SeedCase):
    def test_build_deterministic_and_full_hash(self) -> None:
        first = seed.build_lexicon()
        second = seed.build_lexicon()
        self.assertEqual(first, second, "两次 build_lexicon 结果必须一致")
        self.assertEqual(first[:V4_TOTAL], self.entries)
        self.assertEqual(_canonical_sha256(first[:V4_TOTAL]), V4_FULL_SHA256,
                         "v4.1 冻结段规范化哈希不符（seed 旧段被改动？）")
        self.assertIsNot(first[0], second[0], "每次应返回新的 dict 对象")
        baseline = copy.deepcopy(first)
        second[0]["word"] = "被篡改"
        second[-1]["polarity"] = "strong_positive"
        second.pop()
        second.append({"word": "额外"})
        self.assertEqual(seed.build_lexicon(), baseline, "修改返回值不得污染下一次构建")
        self.assertEqual(seed.build_lexicon()[:V3_BASELINE_TOTAL], self.v3_entries)

    def test_storage_validate_lexicon_accepts_v4_seed(self) -> None:
        snapshot = copy.deepcopy(self.entries)
        normalized = storage.validate_lexicon(self.entries)
        self.assertEqual(self.entries, snapshot, "validate_lexicon 不应修改入参")
        self.assertEqual(len(normalized), V4_TOTAL, "validate_lexicon 不应丢弃内置词条")
        for raw, norm in zip(self.entries, normalized):
            for key, value in raw.items():
                self.assertEqual(
                    norm.get(key), value,
                    f'validate_lexicon 改了 {raw["category"]}:{raw["word"]} 的 {key}',
                )
        notes = [e.get("note") for e in normalized if e.get("note")]
        self.assertEqual(len(notes), V4_NEW_TOTAL, "validate_lexicon 应保留 v4 note 字段")
        self.assertEqual(dict(Counter(e["category"] for e in normalized)), V4_COUNTS)
        self.assertEqual(storage.DEFAULT_LEXICON_VERSION, seed.DEFAULT_LEXICON_VERSION)


if __name__ == "__main__":
    unittest.main(verbosity=2)
