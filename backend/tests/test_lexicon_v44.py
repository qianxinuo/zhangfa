"""章法 v4.4 公开来源启发、人工二次审校的缺词补位段验收测试。

v4.4 在 v4.3 冻结的 3,003 条之后按 CATEGORY_ORDER 追加 102 条；
旧 ID、顺序、字段不变。来源词表只用于发现候选，不把来源类别、强度或极性写入词库。
本文件独立写死 v4.4 的期望值，不从 seed 反推。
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
V43_TOTAL = 3003
V44_NEW_TOTAL = 102
V44_TOTAL = V43_TOTAL + V44_NEW_TOTAL
V43_FULL_SHA256 = "3af25f9bfa01ac9bafb4366ed3477804273553a34fdcbc70602b34b97d017d3b"
V44_FULL_SHA256 = "78407f61b793c1ed25be70fc55a98a296829a1a96bbd0b449452832475b023c8"
V43_COUNTS = {
    "emotion": 762, "action": 642, "expression": 288, "psyche": 263,
    "appearance": 294, "scene": 544, "imagery": 210,
}
V44_COUNTS = {
    "emotion": 829, "action": 647, "expression": 297, "psyche": 272,
    "appearance": 306, "scene": 544, "imagery": 210,
}
V44_NEW_COUNTS = {
    "emotion": 67, "action": 5, "expression": 9, "psyche": 9,
    "appearance": 12,
}
V44_NEW_WORD_CLASSES = {"形容词": 68, "动词": 34}
V44_NEW_LENGTHS = {2: 21, 3: 1, 4: 80}
V44_NEW_POLARITIES = {
    None: 76, "neutral": 3, "weak_positive": 13, "weak_negative": 10,
}
V44_NEW_TAG_COUNTS = {
    "emotion": {
        "喜悦": 5, "平静": 6, "愤怒": 3, "悲伤": 6, "怅然": 3, "恐惧": 3,
        "焦虑": 5, "愧疚": 3, "厌恶": 1, "羞耻/尴尬": 1, "轻蔑/鄙视": 6,
        "感动/感激": 1, "孤独/疏离": 2, "希望/憧憬": 1, "自豪/骄傲": 2,
        "嫉妒/羡慕": 3, "同情/怜悯": 2, "敬畏/震撼": 4, "期待": 2,
        "委屈": 4, "麻木/空洞": 3, "矛盾/纠结": 1,
    },
    "action": {"手臂手部": 2, "头部": 2, "下肢": 1},
    "expression": {"面部整体": 6, "口唇": 3},
    "psyche": {"认知": 8, "意志": 1},
    "appearance": {"气质": 11, "容貌": 1},
    "scene": {},
    "imagery": {},
}
V44_FIRST_LAST = {
    "emotion": ("lem_763", "lem_829", "大喜过望", "举棋不定"),
    "action": ("lact_643", "lact_647", "拂袖而去", "徘徊"),
    "expression": ("lexp_289", "lexp_297", "怒形于色", "津津乐道"),
    "psyche": ("lpsy_264", "lpsy_272", "全神贯注", "情不自禁"),
    "appearance": ("lapp_295", "lapp_306", "娴静", "仪表堂堂"),
}
V44_COMPOSITE_WORDS = frozenset({"拂袖而去", "拍案叫绝", "抱头鼠窜", "点头哈腰"})
V44_TAG_ANCHORS = {
    "乐陶陶": ("emotion", "喜悦"),
    "怫然": ("emotion", "愤怒"),
    "愧怍": ("emotion", "愧疚"),
    "睥睨": ("emotion", "轻蔑/鄙视"),
    "举棋不定": ("emotion", "矛盾/纠结"),
    "拂袖而去": ("action", "手臂手部"),
    "抱头鼠窜": ("action", "头部"),
    "徘徊": ("action", "下肢"),
    "怒形于色": ("expression", "面部整体"),
    "饮泣吞声": ("expression", "口唇"),
    "脱口而出": ("expression", "口唇"),
    "心猿意马": ("psyche", "认知"),
    "情不自禁": ("psyche", "意志"),
    "意气风发": ("appearance", "气质"),
    "仪表堂堂": ("appearance", "容貌"),
}
V44_REASSIGNED = {
    # 来源给的是其他情感/评价标记，本项目按实际描写用途改挂。
    "饮泣吞声": ("expression", "口唇"),
    "脱口而出": ("expression", "口唇"),
    "津津乐道": ("expression", "口唇"),
    "全神贯注": ("psyche", "认知"),
    "娴静": ("appearance", "气质"),
    "意气风发": ("appearance", "气质"),
    "拍案叫绝": ("action", "手臂手部"),
}


def _canonical_sha256(entries: list[dict]) -> str:
    raw = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class LexiconV44Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.all_entries = seed.build_lexicon()
        cls.v44 = cls.all_entries[:V44_TOTAL]
        cls.frozen = cls.v44[:V43_TOTAL]
        cls.new = cls.v44[V43_TOTAL:]

    def test_version_and_total(self) -> None:
        self.assertEqual(seed.DEFAULT_LEXICON_VERSION, "4.4.0")
        self.assertEqual(seed.DEFAULT_LEXICON_VERSION,
                         getattr(storage, "DEFAULT_LEXICON_VERSION", None))
        self.assertEqual(len(self.all_entries), V44_TOTAL)
        self.assertEqual(self.v44, self.all_entries)
        self.assertEqual(len(self.new), V44_NEW_TOTAL)
        self.assertEqual(dict(Counter(e["category"] for e in self.v44)), V44_COUNTS)
        self.assertEqual(seed.lexicon_counts(),
                         {category: V44_COUNTS[category] for category in CATEGORY_ORDER})

    def test_frozen_v43_segment_unchanged(self) -> None:
        self.assertEqual(_canonical_sha256(self.frozen), V43_FULL_SHA256,
                         "v4.4 只能追加，不得改动 v4.3 冻结段")
        self.assertEqual(self.all_entries[:V43_TOTAL], self.frozen)

    def test_full_hash(self) -> None:
        self.assertEqual(_canonical_sha256(self.v44), V44_FULL_SHA256,
                         "v4.4 全量哈希不符（旧词被改动或新词顺序变化？）")
        self.assertEqual(seed.build_lexicon(), self.all_entries, "构建必须确定")

    def test_new_counts_and_classes(self) -> None:
        self.assertEqual(dict(Counter(e["category"] for e in self.new)), V44_NEW_COUNTS)
        self.assertEqual(dict(Counter(e["wordClass"] for e in self.new)), V44_NEW_WORD_CLASSES)
        self.assertEqual(dict(Counter(len(e["word"]) for e in self.new)), V44_NEW_LENGTHS)
        self.assertEqual(dict(Counter(e["polarity"] for e in self.new)), V44_NEW_POLARITIES)
        self.assertTrue(all(2 <= len(e["word"]) <= 4 for e in self.new))
        self.assertTrue(all(e["wordClass"] in ("动词", "形容词") for e in self.new))

    def test_new_tag_distribution_and_anchors(self) -> None:
        for category in CATEGORY_ORDER:
            field = TAG_FIELD[category]
            got = Counter(e[field] for e in self.new if e["category"] == category)
            self.assertEqual(dict(got), V44_NEW_TAG_COUNTS[category],
                             f"{category} 新词 tag 分布不符")
        anchors = {e["word"]: (e["category"], e[TAG_FIELD[e["category"]]]) for e in self.new}
        for word, expected in V44_TAG_ANCHORS.items():
            self.assertEqual(anchors.get(word), expected, f"新词锚点不符：{word}")
        for word, expected in V44_REASSIGNED.items():
            self.assertEqual(anchors.get(word), expected, f"二次分类锚点不符：{word}")

    def test_ids_continue_uncontested_categories_stay_put(self) -> None:
        for category, (first, last, first_word, last_word) in V44_FIRST_LAST.items():
            bucket = [e for e in self.new if e["category"] == category]
            self.assertEqual(bucket[0]["id"], first)
            self.assertEqual(bucket[-1]["id"], last)
            self.assertEqual(bucket[0]["word"], first_word)
            self.assertEqual(bucket[-1]["word"], last_word)
            prefix = ID_PREFIXES[category] + "_"
            self.assertTrue(all(e["id"].startswith(prefix) for e in bucket))
            nums = [int(e["id"].split("_")[-1]) for e in bucket]
            self.assertEqual(nums, list(range(nums[0], nums[0] + len(bucket))))
        for category in ("scene", "imagery"):
            self.assertFalse([e for e in self.new if e["category"] == category])
        all_ids = [e["id"] for e in self.v44]
        self.assertEqual(len(all_ids), len(set(all_ids)), "全量 ID 必须唯一")
        pairs = [(e["category"], e["word"]) for e in self.v44]
        self.assertEqual(len(pairs), len(set(pairs)), "(category, word) 必须唯一")
        new_words = {e["word"] for e in self.new}
        old_words = {e["word"] for e in self.frozen}
        self.assertEqual(len(new_words), V44_NEW_TOTAL)
        self.assertFalse(new_words & old_words, "新词必须是现有七库真正缺失的词")

    def test_new_words_are_clean_second_pass_entries(self) -> None:
        self.assertTrue(all("note" not in e for e in self.new), "新词不带来源备注")
        self.assertTrue(all(e.get("builtin") is True for e in self.new))
        self.assertFalse(any(e.get("speechAct") for e in self.new), "不继承旧言语行为映射")
        self.assertFalse(any(e.get("contextSensitive") for e in self.new), "不继承旧语境映射")
        notes = [e.get("note") for e in self.v44 if e.get("note")]
        self.assertEqual(len(notes), 406, "只保留既有 v4 段的 406 条匿名 note")

    def test_composite_actions(self) -> None:
        composite = {e["word"] for e in self.new if e.get("compositeAction")}
        self.assertEqual(composite, set(V44_COMPOSITE_WORDS))
        self.assertTrue(all(e["category"] == "action" for e in self.new
                            if e.get("compositeAction")))

    def test_new_entries_use_valid_enums_and_polarity(self) -> None:
        for e in self.new:
            self.assertIn(e["wordClass"], seed.WORD_CLASSES)
            self.assertIn(e["polarity"], (None, "strong_positive", "weak_positive",
                                          "neutral", "weak_negative", "strong_negative"))
            if e["category"] in ("emotion", "psyche"):
                self.assertIsNone(e["polarity"], f"非极性类目不直接赋五级极性：{e['word']}")
            else:
                self.assertIsNotNone(e["polarity"], f"极性类目须有第二遍明确极性：{e['word']}")
            self.assertIn(e[TAG_FIELD[e["category"]]], seed.TAG_ENUMS[e["category"]])
            self.assertEqual(e.get("builtin"), True)
            self.assertEqual(
                set(e.keys()) - {"builtin", "category", "id", "polarity", "word", "wordClass"},
                {TAG_FIELD[e["category"]]}
                | ({"compositeAction"} if e.get("compositeAction") else set()),
            )

    def test_storage_validate_accepts_v44(self) -> None:
        snapshot = copy.deepcopy(self.all_entries)
        normalized = storage.validate_lexicon(self.all_entries)
        self.assertEqual(self.all_entries, snapshot, "validate_lexicon 不应修改入参")
        self.assertEqual(len(normalized), V44_TOTAL, "validate_lexicon 不应丢弃新增词条")
        for raw, norm in zip(self.all_entries, normalized):
            for key, value in raw.items():
                self.assertEqual(norm.get(key), value,
                                 f"validate_lexicon 改了 {raw['id']} 的 {key}")
        self.assertEqual(dict(Counter(e["category"] for e in normalized)), V44_COUNTS)

    def test_v43_state_merge_appends_v44_and_keeps_custom_entries(self) -> None:
        """v4.3 旧库 + 用户自拟词 → 迁移只追加 v4.4，不丢用户词。"""
        old = copy.deepcopy(self.frozen)
        custom = copy.deepcopy(old[0])
        custom.update({"id": "lem_user01", "word": "测试自拟词", "builtin": False})
        old.append(custom)
        self.assertEqual(len(old), V43_TOTAL + 1)
        merged = storage._migrate_lexicon_to_v3(old, self.all_entries)
        self.assertEqual(len(merged), V44_TOTAL + 1)
        self.assertIn(("emotion", "测试自拟词"),
                      {(e["category"], e["word"]) for e in merged})
        self.assertEqual([e["id"] for e in merged[:V43_TOTAL]],
                         [e["id"] for e in self.frozen], "旧词 ID 与顺序必须保持")
        self.assertEqual([e["word"] for e in merged[:V43_TOTAL]],
                         [e["word"] for e in self.frozen], "旧词顺序必须保持")
        self.assertEqual(
            (merged[V43_TOTAL]["id"], merged[V43_TOTAL]["word"],
             merged[V43_TOTAL]["builtin"]),
            ("lem_user01", "测试自拟词", False),
            "用户自拟词保留在旧库之后、seed 新词之前",
        )
        self.assertEqual([e["id"] for e in merged[V43_TOTAL + 1:]],
                         [e["id"] for e in self.new])


if __name__ == "__main__":
    unittest.main(verbosity=2)
