"""章法 v4.2 常用叙事词增补段验收测试（历史冻结段）。

v4.2 只做“追加”：在 v4.1 冻结的 2,378 条之后按 CATEGORY_ORDER 追加 175 条新词，
不改任何旧词的 ID / 顺序 / 字段。v4.3 起词库继续追加；本文件只截取
``build_lexicon()[:V42_TOTAL]`` 验收冻结的 v4.2 前缀，后续段由各自测试验收。
本文件独立写死 v4.2 的期望值，不从 seed 反推；
v4.1 旧段哈希与冻结口径继续由 ``test_lexicon_v4.py`` 验收。

新词经人工筛选与逐条标注，覆盖情绪、肢体动作、面部神态、心理活动、外貌服饰、
现代场景与意象词汇；本段不保留来源备注。
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import lexicon_seed as seed  # noqa: E402
from backend import storage  # noqa: E402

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
ID_PREFIXES = {
    "emotion": "lem", "action": "lact", "expression": "lexp", "psyche": "lpsy",
    "appearance": "lapp", "scene": "lscn", "imagery": "limg",
}
V41_TOTAL = 2378
V42_NEW_TOTAL = 175
V42_TOTAL = V41_TOTAL + V42_NEW_TOTAL
V41_FULL_SHA256 = "25c4dd08dd1ee4823b52ce79639a30b3601dda2d4379c2bbfb4b49c378be505a"
V42_FULL_SHA256 = "d528547af3b0362414c76b4770f5292636304dd4c1bd2ad5788afe7b1b52ccc8"
V42_COUNTS = {
    "emotion": 688, "action": 563, "expression": 276, "psyche": 201,
    "appearance": 210, "scene": 460, "imagery": 155,
}
V42_NEW_COUNTS = {
    "emotion": 24, "action": 46, "expression": 30, "psyche": 8,
    "appearance": 22, "scene": 29, "imagery": 16,
}
V42_NEW_WORD_CLASSES = {"形容词": 24, "动词": 90, "名词": 55, "拟声词": 6}
V42_NEW_LENGTHS = {2: 92, 3: 13, 4: 57, 5: 11, 6: 2}
V42_NEW_POLARITIES = {None: 48, "neutral": 81, "weak_positive": 26, "weak_negative": 20}
V42_NEW_TAG_COUNTS = {
    "emotion": {"喜悦": 4, "爱意": 4, "怅然": 2, "愧疚": 1, "悲伤": 3,
                "羞耻/尴尬": 2, "愤怒": 4, "嫉妒/羡慕": 1, "焦虑": 1,
                "麻木/空洞": 1, "恐惧": 1},
    "action": {"头部": 9, "面部": 2, "眼神": 6, "颈肩": 1, "手臂手部": 14,
               "躯干": 7, "下肢": 7},
    "expression": {"眼部": 8, "口唇": 9, "面部整体": 13},
    "psyche": {"认知": 3, "意志": 2, "动机": 3},
    "appearance": {"容貌": 3, "体型": 2, "服饰": 12, "气质": 2, "伤残/特征": 3},
    "scene": {"时间节律": 5, "地理空间": 18, "声响环境": 6},
    "imagery": {"暗黑意象": 5, "哥特意象": 3, "宗教意象": 8},
}
# 各类新增段的起止 ID（验证连续编号、不与旧段撞号）。
V42_FIRST_ID = {"emotion": "lem_665", "action": "lact_518", "expression": "lexp_247",
                "psyche": "lpsy_194", "appearance": "lapp_189", "scene": "lscn_432",
                "imagery": "limg_140"}
V42_LAST_ID = {"emotion": "lem_688", "action": "lact_563", "expression": "lexp_276",
               "psyche": "lpsy_201", "appearance": "lapp_210", "scene": "lscn_460",
               "imagery": "limg_155"}
V42_COMPOSITE_WORDS = frozenset({
    "双手抱胸", "双手叉腰", "双手合十", "翘着二郎腿", "一瘸一拐",
    "转身离开", "转身离去", "俯下身",
})
# 抽查跨类词与新词锚点。
V42_TAG_ANCHORS = {
    "幸福": ("emotion", "喜悦"),
    "扶额": ("action", "头部"),
    "莞尔一笑": ("expression", "面部整体"),
    "犹豫不决": ("psyche", "意志"),
    "高挑": ("appearance", "体型"),
    "咖啡厅": ("scene", "地理空间"),
    "法杖": ("imagery", "宗教意象"),
}


def _canonical_sha256(entries: list[dict]) -> str:
    raw = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class LexiconV42Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.all_entries = seed.build_lexicon()
        cls.v42 = cls.all_entries[:V42_TOTAL]
        cls.frozen = cls.v42[:V41_TOTAL]
        cls.new = cls.v42[V41_TOTAL:]

    def test_version_and_total(self) -> None:
        self.assertEqual(seed.DEFAULT_LEXICON_VERSION,
                         getattr(storage, "DEFAULT_LEXICON_VERSION", None))
        self.assertGreaterEqual(tuple(int(part) for part in seed.DEFAULT_LEXICON_VERSION.split(".")),
                                (4, 2), "词库版本不能低于本测试验收的 4.2.0")
        self.assertGreaterEqual(len(self.all_entries), V42_TOTAL)
        self.assertEqual(self.v42, self.all_entries[:V42_TOTAL])
        self.assertEqual(len(self.new), V42_NEW_TOTAL)
        self.assertEqual(dict(Counter(e["category"] for e in self.v42)), V42_COUNTS)
        self.assertTrue(all(seed.lexicon_counts()[category] >= count
                            for category, count in V42_COUNTS.items()))

    def test_frozen_v41_segment_unchanged(self) -> None:
        self.assertEqual(_canonical_sha256(self.frozen), V41_FULL_SHA256,
                         "v4.2 只能追加，不得改动 v4.1 冻结段")
        self.assertEqual(self.all_entries[:V41_TOTAL], self.frozen)

    def test_full_hash(self) -> None:
        self.assertEqual(_canonical_sha256(self.v42), V42_FULL_SHA256,
                         "v4.2 冻结前缀哈希不符（旧词被改动？）")
        self.assertEqual(seed.build_lexicon(), self.all_entries, "构建必须确定")

    def test_new_counts_and_classes(self) -> None:
        self.assertEqual(dict(Counter(e["category"] for e in self.new)), V42_NEW_COUNTS)
        self.assertEqual(dict(Counter(e["wordClass"] for e in self.new)), V42_NEW_WORD_CLASSES)
        self.assertEqual(dict(Counter(len(e["word"]) for e in self.new)), V42_NEW_LENGTHS)
        self.assertEqual(dict(Counter(e["polarity"] for e in self.new)), V42_NEW_POLARITIES)
        self.assertTrue(all(2 <= len(e["word"]) <= 6 for e in self.new))

    def test_new_tag_distribution(self) -> None:
        for category in CATEGORY_ORDER:
            field = TAG_FIELD[category]
            got = Counter(e[field] for e in self.new if e["category"] == category)
            self.assertEqual(dict(got), V42_NEW_TAG_COUNTS[category], f"{category} 新词 tag 分布不符")
        anchors = {e["word"]: (e["category"], e[TAG_FIELD[e["category"]]]) for e in self.new}
        for word, expected in V42_TAG_ANCHORS.items():
            self.assertEqual(anchors.get(word), expected, f"新词锚点不符：{word}")

    def test_ids_continue_per_category_and_are_unique(self) -> None:
        for category in CATEGORY_ORDER:
            bucket = [e for e in self.new if e["category"] == category]
            self.assertEqual(bucket[0]["id"], V42_FIRST_ID[category])
            self.assertEqual(bucket[-1]["id"], V42_LAST_ID[category])
            prefix = ID_PREFIXES[category] + "_"
            self.assertTrue(all(e["id"].startswith(prefix) for e in bucket))
            nums = [int(e["id"].split("_")[-1]) for e in bucket]
            self.assertEqual(nums, list(range(nums[0], nums[0] + len(bucket))))
        all_ids = [e["id"] for e in self.all_entries]
        self.assertEqual(len(all_ids), len(set(all_ids)), "全量 ID 必须唯一")
        pairs = [(e["category"], e["word"]) for e in self.all_entries]
        self.assertEqual(len(pairs), len(set(pairs)), "(category, word) 必须唯一")

    def test_new_words_have_no_note_and_builtin_flag(self) -> None:
        self.assertEqual(len(self.new), V42_NEW_TOTAL)
        self.assertTrue(all("note" not in e for e in self.new), "新词不带来源备注")
        self.assertTrue(all(e.get("builtin") is True for e in self.new))
        notes = [e.get("note") for e in self.all_entries if e.get("note")]
        self.assertEqual(len(notes), 406, "只保留既有 v4 段的 406 条匿名 note")

    def test_speech_acts_and_composite_actions(self) -> None:
        # speechAct 契约是 2 字动词/形容词；v4.2 只新增复合动作标记，不扩写 speechAct。
        self.assertFalse(any(e.get("speechAct") for e in self.new))
        composite = {e["word"] for e in self.new if e.get("compositeAction")}
        self.assertEqual(composite, set(V42_COMPOSITE_WORDS))
        self.assertTrue(all(e["category"] == "action" for e in self.new if e.get("compositeAction")))

    def test_new_entries_use_valid_enums_and_polarity(self) -> None:
        for e in self.new:
            self.assertIn(e["wordClass"], ("动词", "形容词", "副词", "名词", "量词", "拟声词"))
            self.assertIn(e["polarity"], (None, "strong_positive", "weak_positive", "neutral",
                                         "weak_negative", "strong_negative"))
            if e["category"] in ("emotion", "psyche", "imagery"):
                self.assertIsNone(e["polarity"], f"非极性类目不应有极性：{e['word']}")
            if e["category"] == "scene" and e["wordClass"] == "拟声词":
                self.assertEqual(e["sceneKind"], "声响环境")
            self.assertEqual(e.get("builtin"), True)
            self.assertEqual(set(e.keys()) - {"builtin", "category", "id", "polarity", "word", "wordClass"},
                             {TAG_FIELD[e["category"]]}
                             | ({"compositeAction"} if e.get("compositeAction") else set()))

    def test_storage_validate_accepts_v42(self) -> None:
        snapshot = copy.deepcopy(self.v42)
        normalized = storage.validate_lexicon(self.v42)
        self.assertEqual(self.v42, snapshot, "validate_lexicon 不应修改入参")
        self.assertEqual(len(normalized), V42_TOTAL, "validate_lexicon 不应丢弃新增词条")
        for raw, norm in zip(self.v42, normalized):
            for key, value in raw.items():
                self.assertEqual(norm.get(key), value, f"validate_lexicon 改了 {raw['id']} 的 {key}")
        self.assertEqual(dict(Counter(e["category"] for e in normalized)), V42_COUNTS)

    def test_v41_state_merge_appends_v42_and_keeps_custom_entries(self) -> None:
        """v4.1 旧库 + 用户自拟词 → 迁移只追加 v4.2，不丢用户词。"""
        old = copy.deepcopy(self.frozen)
        custom = copy.deepcopy(old[0])
        custom.update({"id": "lem_user01", "word": "测试自拟词", "builtin": False})
        old.append(custom)
        self.assertEqual(len(old), V41_TOTAL + 1)
        merged = storage._migrate_lexicon_to_v3(old, self.v42)
        self.assertEqual(len(merged), V42_TOTAL + 1)
        self.assertIn(("emotion", "测试自拟词"), {(e["category"], e["word"]) for e in merged})
        self.assertEqual([e["id"] for e in merged[:V41_TOTAL]], [e["id"] for e in self.frozen],
                         "旧词 ID 与顺序必须保持")
        self.assertEqual([e["word"] for e in merged[:V41_TOTAL]], [e["word"] for e in self.frozen],
                         "旧词顺序必须保持")
        self.assertEqual((merged[V41_TOTAL]["id"], merged[V41_TOTAL]["word"], merged[V41_TOTAL]["builtin"]),
                         ("lem_user01", "测试自拟词", False), "用户自拟词保留在旧库之后、seed 新词之前")
        self.assertEqual([e["id"] for e in merged[V41_TOTAL + 1:]], [e["id"] for e in self.new])


if __name__ == "__main__":
    unittest.main(verbosity=2)
