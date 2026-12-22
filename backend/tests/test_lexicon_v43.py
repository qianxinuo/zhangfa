"""章法 v4.3 常用叙事词增补段验收测试（冻结前缀）。

v4.3 继续做“追加”：在 v4.2 冻结的 2,553 条之后按 CATEGORY_ORDER 追加 450 条新词，
不改任何旧词的 ID / 顺序 / 字段。v4.2 旧段由 ``test_lexicon_v42.py`` 验收；
本文件独立写死 v4.3 的期望值，不从 seed 反推；只验收 3,003 条冻结前缀，
后续 v4.4 及更高版本由各自测试验收。
新词覆盖情绪、肢体动作、面部神态、心理活动、外貌服饰、现代场景与意象词汇。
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
V42_TOTAL = 2553
V43_NEW_TOTAL = 450
V43_TOTAL = V42_TOTAL + V43_NEW_TOTAL
V42_FULL_SHA256 = "d528547af3b0362414c76b4770f5292636304dd4c1bd2ad5788afe7b1b52ccc8"
V43_FULL_SHA256 = "3af25f9bfa01ac9bafb4366ed3477804273553a34fdcbc70602b34b97d017d3b"
V43_COUNTS = {
    "emotion": 762, "action": 642, "expression": 288, "psyche": 263,
    "appearance": 294, "scene": 544, "imagery": 210,
}
V43_NEW_COUNTS = {
    "emotion": 74, "action": 79, "expression": 12, "psyche": 62,
    "appearance": 84, "scene": 84, "imagery": 55,
}
V43_NEW_WORD_CLASSES = {"形容词": 110, "动词": 134, "名词": 206}
V43_NEW_LENGTHS = {2: 283, 3: 56, 4: 111}
V43_NEW_POLARITIES = {
    None: 191, "neutral": 210, "weak_negative": 30,
    "weak_positive": 17, "strong_positive": 2,
}
V43_NEW_TAG_COUNTS = {
    "emotion": {
        "喜悦": 8, "爱意": 7, "期待": 2, "平静": 7, "愤怒": 5, "悲伤": 6,
        "恐惧": 8, "愧疚": 2, "焦虑": 6, "怅然": 3, "孤独/疏离": 2,
        "矛盾/纠结": 7, "麻木/空洞": 2, "自豪/骄傲": 2, "敬畏/震撼": 3,
        "感动/感激": 2, "惊讶": 2,
    },
    "action": {"头部": 12, "面部": 15, "眼神": 7, "颈肩": 1,
               "手臂手部": 32, "躯干": 4, "下肢": 8},
    "expression": {"面部整体": 4, "眼部": 5, "口唇": 3},
    "psyche": {"认知": 13, "意志": 15, "动机": 11, "感知": 23},
    "appearance": {"容貌": 22, "体型": 12, "服饰": 18, "气质": 17, "伤残/特征": 15},
    "scene": {"天象气候": 18, "时间节律": 7, "地理空间": 34,
              "光线色彩": 6, "声响环境": 14, "氛围基调": 5},
    "imagery": {"暗黑意象": 18, "哥特意象": 14, "宗教意象": 23},
}
V43_FIRST_ID = {
    "emotion": "lem_689", "action": "lact_564", "expression": "lexp_277",
    "psyche": "lpsy_202", "appearance": "lapp_211", "scene": "lscn_461",
    "imagery": "limg_156",
}
V43_LAST_ID = {
    "emotion": "lem_762", "action": "lact_642", "expression": "lexp_288",
    "psyche": "lpsy_263", "appearance": "lapp_294", "scene": "lscn_544",
    "imagery": "limg_210",
}
V43_COMPOSITE_WORDS = frozenset({
    "冲进", "抱住", "抱紧", "捂着脸", "揽住", "摸头", "摸摸头", "牵手",
    "背着手", "跑过来", "跨进", "跪下", "踏进", "躺下来", "追上去", "追过去",
})
V43_TAG_ANCHORS = {
    "乐不可支": ("emotion", "喜悦"),
    "低着头": ("action", "头部"),
    "潸然泪下": ("expression", "眼部"),
    "冥思苦想": ("psyche", "认知"),
    "雀斑": ("appearance", "容貌"),
    "雷鸣": ("scene", "天象气候"),
    "冥河": ("imagery", "暗黑意象"),
}


def _canonical_sha256(entries: list[dict]) -> str:
    raw = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class LexiconV43Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.all_entries = seed.build_lexicon()
        cls.v43 = cls.all_entries[:V43_TOTAL]
        cls.frozen = cls.v43[:V42_TOTAL]
        cls.new = cls.v43[V42_TOTAL:]

    def test_version_and_total(self) -> None:
        self.assertEqual(seed.DEFAULT_LEXICON_VERSION,
                         getattr(storage, "DEFAULT_LEXICON_VERSION", None))
        self.assertGreaterEqual(tuple(int(part) for part in seed.DEFAULT_LEXICON_VERSION.split(".")),
                                (4, 3), "词库版本不能低于本测试验收的 4.3.0")
        self.assertGreaterEqual(len(self.all_entries), V43_TOTAL)
        self.assertEqual(self.v43, self.all_entries[:V43_TOTAL])
        self.assertEqual(len(self.new), V43_NEW_TOTAL)
        self.assertEqual(dict(Counter(e["category"] for e in self.v43)), V43_COUNTS)
        self.assertTrue(all(seed.lexicon_counts()[category] >= count
                            for category, count in V43_COUNTS.items()))

    def test_frozen_v42_segment_unchanged(self) -> None:
        self.assertEqual(_canonical_sha256(self.frozen), V42_FULL_SHA256,
                         "v4.3 只能追加，不得改动 v4.2 冻结段")
        self.assertEqual(self.all_entries[:V42_TOTAL], self.frozen)

    def test_full_hash(self) -> None:
        self.assertEqual(_canonical_sha256(self.v43), V43_FULL_SHA256,
                         "v4.3 全量哈希不符（旧词被改动或新词顺序变化？）")
        self.assertEqual(seed.build_lexicon(), self.all_entries, "构建必须确定")

    def test_new_counts_and_classes(self) -> None:
        self.assertEqual(dict(Counter(e["category"] for e in self.new)), V43_NEW_COUNTS)
        self.assertEqual(dict(Counter(e["wordClass"] for e in self.new)), V43_NEW_WORD_CLASSES)
        self.assertEqual(dict(Counter(len(e["word"]) for e in self.new)), V43_NEW_LENGTHS)
        self.assertEqual(dict(Counter(e["polarity"] for e in self.new)), V43_NEW_POLARITIES)
        self.assertTrue(all(2 <= len(e["word"]) <= 4 for e in self.new))
        self.assertTrue(all(e["wordClass"] in ("动词", "形容词", "名词") for e in self.new))

    def test_new_tag_distribution(self) -> None:
        for category in CATEGORY_ORDER:
            field = TAG_FIELD[category]
            got = Counter(e[field] for e in self.new if e["category"] == category)
            self.assertEqual(dict(got), V43_NEW_TAG_COUNTS[category],
                             f"{category} 新词 tag 分布不符")
        anchors = {e["word"]: (e["category"], e[TAG_FIELD[e["category"]]]) for e in self.new}
        for word, expected in V43_TAG_ANCHORS.items():
            self.assertEqual(anchors.get(word), expected, f"新词锚点不符：{word}")

    def test_ids_continue_per_category_and_are_unique(self) -> None:
        for category in CATEGORY_ORDER:
            bucket = [e for e in self.new if e["category"] == category]
            self.assertEqual(bucket[0]["id"], V43_FIRST_ID[category])
            self.assertEqual(bucket[-1]["id"], V43_LAST_ID[category])
            prefix = ID_PREFIXES[category] + "_"
            self.assertTrue(all(e["id"].startswith(prefix) for e in bucket))
            nums = [int(e["id"].split("_")[-1]) for e in bucket]
            self.assertEqual(nums, list(range(nums[0], nums[0] + len(bucket))))
        all_ids = [e["id"] for e in self.v43]
        self.assertEqual(len(all_ids), len(set(all_ids)), "全量 ID 必须唯一")
        pairs = [(e["category"], e["word"]) for e in self.v43]
        self.assertEqual(len(pairs), len(set(pairs)), "(category, word) 必须唯一")

    def test_new_words_have_no_note_and_builtin_flag(self) -> None:
        self.assertEqual(len(self.new), V43_NEW_TOTAL)
        self.assertTrue(all("note" not in e for e in self.new), "新词不带来源备注")
        self.assertTrue(all(e.get("builtin") is True for e in self.new))
        notes = [e.get("note") for e in self.v43 if e.get("note")]
        self.assertEqual(len(notes), 406, "只保留既有 v4 段的 406 条匿名 note")

    def test_speech_acts_and_composite_actions(self) -> None:
        self.assertFalse(any(e.get("speechAct") for e in self.new))
        composite = {e["word"] for e in self.new if e.get("compositeAction")}
        self.assertEqual(composite, set(V43_COMPOSITE_WORDS))
        self.assertTrue(all(e["category"] == "action" for e in self.new
                            if e.get("compositeAction")))

    def test_new_entries_use_valid_enums_and_polarity(self) -> None:
        for e in self.new:
            self.assertIn(e["wordClass"], seed.WORD_CLASSES)
            self.assertIn(e["polarity"], (None, "strong_positive", "weak_positive",
                                          "neutral", "weak_negative", "strong_negative"))
            if e["category"] in ("emotion", "psyche", "imagery"):
                self.assertIsNone(e["polarity"], f"非极性类目不应有极性：{e['word']}")
            self.assertIn(e[TAG_FIELD[e["category"]]], seed.TAG_ENUMS[e["category"]])
            self.assertEqual(e.get("builtin"), True)
            self.assertEqual(
                set(e.keys()) - {"builtin", "category", "id", "polarity", "word", "wordClass"},
                {TAG_FIELD[e["category"]]}
                | ({"compositeAction"} if e.get("compositeAction") else set()),
            )

    def test_storage_validate_accepts_v43(self) -> None:
        snapshot = copy.deepcopy(self.v43)
        normalized = storage.validate_lexicon(self.v43)
        self.assertEqual(self.v43, snapshot, "validate_lexicon 不应修改入参")
        self.assertEqual(len(normalized), V43_TOTAL, "validate_lexicon 不应丢弃新增词条")
        for raw, norm in zip(self.v43, normalized):
            for key, value in raw.items():
                self.assertEqual(norm.get(key), value,
                                 f"validate_lexicon 改了 {raw['id']} 的 {key}")
        self.assertEqual(dict(Counter(e["category"] for e in normalized)), V43_COUNTS)

    def test_v42_state_merge_appends_v43_and_keeps_custom_entries(self) -> None:
        """v4.2 旧库 + 用户自拟词 → 迁移只追加 v4.3，不丢用户词。"""
        old = copy.deepcopy(self.frozen)
        custom = copy.deepcopy(old[0])
        custom.update({"id": "lem_user01", "word": "测试自拟词", "builtin": False})
        old.append(custom)
        self.assertEqual(len(old), V42_TOTAL + 1)
        merged = storage._migrate_lexicon_to_v3(old, self.v43)
        self.assertEqual(len(merged), V43_TOTAL + 1)
        self.assertIn(("emotion", "测试自拟词"),
                      {(e["category"], e["word"]) for e in merged})
        self.assertEqual([e["id"] for e in merged[:V42_TOTAL]],
                         [e["id"] for e in self.frozen], "旧词 ID 与顺序必须保持")
        self.assertEqual([e["word"] for e in merged[:V42_TOTAL]],
                         [e["word"] for e in self.frozen], "旧词顺序必须保持")
        self.assertEqual(
            (merged[V42_TOTAL]["id"], merged[V42_TOTAL]["word"],
             merged[V42_TOTAL]["builtin"]),
            ("lem_user01", "测试自拟词", False),
            "用户自拟词保留在旧库之后、seed 新词之前",
        )
        self.assertEqual([e["id"] for e in merged[V42_TOTAL + 1:]],
                         [e["id"] for e in self.new])


if __name__ == "__main__":
    unittest.main(verbosity=2)
