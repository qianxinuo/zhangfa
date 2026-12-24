"""「章法 · 叙事要素审校台」审校引擎单元测试。

运行方式（在项目根目录 zhangfa 下）：
    python -m unittest backend.tests.test_engine -v
    python backend/tests/test_engine.py
    python -m unittest discover -s backend/tests -v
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

from backend import engine, samples  # noqa: E402

DEFAULT_SHARES = {"dialogue": 55, "narration": 15, "action": 15, "modality": 6, "scene": 9}
DEFAULT_TOGGLES = {"narration": True, "action": True, "modality": True, "scene": True}
DEFAULT_RULES = {
    "pureDialogue": False,
    "nameTag": True,
    "namePosition": "before",
    "attachAction": True,
    "attachAdjective": True,
    "allowInformal": False,
}
DEFAULT_CHARACTERS = [{"id": "char_linxia", "name": "林夏"}, {"id": "char_zhouyu", "name": "周予"}]
CATEGORIES = ("emotion", "action", "expression", "psyche", "appearance", "scene", "imagery")
SENTIMENTS = {"positive", "negative", "neutral"}
POLARITIES = ("strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative")
POLARITY_LABELS = {
    "strong_positive": "强正面",
    "weak_positive": "弱正面",
    "neutral": "中性",
    "weak_negative": "弱负面",
    "strong_negative": "强负面",
}

def _legacy_view(report):
    """v1.6 起新报告不再展示旧五级/七库口径；旧报告兼容路径用无 facets 的视图验证。"""
    view = copy.deepcopy(report)
    view["facets"] = None
    view["aiPrompt"] = engine.build_ai_prompt(view)
    view["markdown"] = engine.build_markdown(view)
    return view


WORD_CLASSES = {"动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词"}
SPAN_KINDS = {"dialogue", "narration", "action", "modality", "scene"}
REPORT_KEYS = {
    "id",
    "createdAt",
    "projectTitle",
    "chapterLabel",
    "articleSnapshot",
    "score",
    "verdict",
    "verdictLabel",
    "summary",
    "wordCount",
    "paragraphCount",
    "stats",
    "shares",
    # 4.2.0（ENG-09）：词库真实命中字数（与 shares[].matchedChars 归属区覆盖字数区分）。
    "hitWordChars",
    "characters",
    "ruleChecks",
    "languageChecks",
    "sentimentCheck",
    "polarityCheck",
    "sentenceDiversity",
    "repetition",
    "europeanized",
    "informal",
    "issues",
    "tags",
    "dialogueLines",
    "paragraphs",
    "strengths",
    "suggestions",
    "aiPrompt",
    "markdown",
    "meta",
    # 多维标签分析层（v1.3）：与旧七库/五级极性/评分并行，不改变旧字段与评分。
    "facets",
    # v1.7 作者工作台（Taxonomy 2.0 / 数值极性）。
    "workbench",
    # 4.1.0（ENG-08）：报告元信息顶层镜像（旧报告可缺省，读取方应回退 meta.version / createdAt）。
    "engineVersion",
    "generatedAt",
}

# v2 新增 issue code（旧测试只关心 v1 规则问题时可用它过滤）。
V2_ISSUE_CODES = {"sentiment_share", "word_repeat_share", "word_repeat_count"}
# v3 新增 issue code。
V3_ISSUE_CODES = {"polarity_character", "polarity_scene", "sentence_diversity"}

DEFAULT_POLARITY_REQUIREMENT = {
    "character": {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
    "scene": {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
}
DISABLED_POLARITY_REQUIREMENT = {
    "character": {"enabled": False, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
    "scene": {"enabled": False, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
}
DEFAULT_SENTENCE_DIVERSITY = {"enabled": True, "windowSize": 5, "maxRepeat": 2}


def legacy_issues(report: dict) -> list[dict]:
    """只保留 v1 规则类 issue，供旧断言继续验证“无旧规则问题”。"""
    return [
        issue
        for issue in report["issues"]
        if issue["code"] not in V2_ISSUE_CODES
        and issue["code"] not in V3_ISSUE_CODES
        and not issue["code"].startswith("europeanized_")
    ]


# 40 个非空白字符：两句“引号在中间、动作/形容词归属齐全”的对白（前置标名）。
ADJACENT_BEFORE = "林夏攥紧信纸，声音干涩：“你回来了。”周予放下行李，嗓音沙哑：“嗯，我回来了。”"
# 同样两句对白，但姓名与归属放在引号之后。
ADJACENT_AFTER = "“你回来了。”林夏攥紧信纸，声音干涩。“嗯，我回来了。”周予放下行李，嗓音沙哑。"
# 只有“说”，没有动作与形容词（应触发 attach_action / attach_adjective 失败）。
PLAIN_BEFORE = "林夏说：“你回来了。”周予说：“嗯，我回来了。”"


def _non_ws(text: str) -> int:
    return len(re.sub(r"\s", "", text))


class EngineTestCase(unittest.TestCase):
    """公共夹具：构造项目、调用引擎、取出检查结果。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.lexicon = samples.default_lexicon()

    # -- helpers -----------------------------------------------------------
    def make_project(self, article, **overrides) -> dict:
        project = {
            "title": "测试章节",
            "chapterLabel": "第一章",
            "article": article,
            "characters": copy.deepcopy(DEFAULT_CHARACTERS),
            "toggles": dict(DEFAULT_TOGGLES),
            "shares": dict(DEFAULT_SHARES),
            "rules": dict(DEFAULT_RULES),
            # 旧 v2 用例默认关闭 v3 新增检查，专注验证既有行为；v3 用例显式开启。
            "polarityRequirement": copy.deepcopy(DISABLED_POLARITY_REQUIREMENT),
            "sentenceDiversity": {"enabled": False, "windowSize": 5, "maxRepeat": 2},
        }
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(project.get(key), dict):
                project[key] = {**project[key], **value}
            else:
                project[key] = value
        return project

    def analyze(self, article, **overrides) -> dict:
        # `_lexicon` 仅用于测试：替换默认词库（不进入 project）。
        lexicon = overrides.pop("_lexicon", self.lexicon)
        return engine.analyze(self.make_project(article, **overrides), lexicon)

    def rules(self, report) -> dict:
        return {check["key"]: check for check in report["ruleChecks"]}

    def shares(self, report) -> dict:
        return {share["key"]: share for share in report["shares"]}

    def issues(self, report, code=None) -> list:
        if code is None:
            return report["issues"]
        return [issue for issue in report["issues"] if issue["code"] == code]

    # -- 词库 ---------------------------------------------------------------
    def test_01_lexicon_quality_quotas_stable_ids(self):
        lex = self.lexicon
        self.assertGreaterEqual(len(lex), 1600)
        counts = Counter(entry["category"] for entry in lex)
        self.assertEqual(set(counts), set(CATEGORIES))
        for category in CATEGORIES:
            self.assertGreaterEqual(counts[category], 20, category)

        # 去重：ID 唯一、(word, category) 唯一（同词可跨库）。
        self.assertEqual(len({entry["id"] for entry in lex}), len(lex))
        self.assertEqual(len({(entry["word"], entry["category"]) for entry in lex}), len(lex))

        field_for = {
            "emotion": "emotionTag",
            "action": "bodyPart",
            "expression": "expressionRegion",
            "psyche": "psycheDimension",
            "appearance": "appearanceKind",
            "scene": "sceneKind",
            "imagery": "imageryKind",
        }
        prefixes = {
            "emotion": "lem_",
            "action": "lact_",
            "expression": "lexp_",
            "psyche": "lpsy_",
            "appearance": "lapp_",
            "scene": "lscn_",
            "imagery": "limg_",
        }
        allowed_tags = {
            "emotion": {
                "喜悦", "爱意", "期待", "平静", "愤怒", "悲伤", "恐惧", "厌恶", "愧疚", "焦虑",
                "惊讶", "怅然", "羞耻/尴尬", "轻蔑/鄙视", "感动/感激", "孤独/疏离", "希望/憧憬",
                "自豪/骄傲", "嫉妒/羡慕", "同情/怜悯", "敬畏/震撼", "好奇/兴趣", "委屈",
                "矛盾/纠结", "麻木/空洞",
            },
            "action": {"头部", "面部", "眼神", "颈肩", "手臂手部", "躯干", "下肢"},
            "expression": {"眉部", "眼部", "口唇", "面部整体"},
            "psyche": {"认知", "意志", "动机", "感知"},
            "appearance": {"容貌", "体型", "服饰", "气质", "伤残/特征"},
            "scene": {"天象气候", "时间节律", "地理空间", "光线色彩", "声响环境", "氛围基调"},
            "imagery": {"暗黑意象", "哥特意象", "宗教意象"},
        }
        polar_categories = {"action", "expression", "appearance", "scene"}
        non_polar_categories = {"emotion", "psyche", "imagery"}
        valid_speech_acts = {"疑问", "肯定", "否定", "感叹"}
        for entry in lex:
            with self.subTest(word=entry["word"], category=entry["category"]):
                self.assertIsInstance(entry["word"], str)
                self.assertGreaterEqual(len(entry["word"]), 1, "内置词库允许单字词（受边界规则约束）")
                self.assertEqual(entry["word"], entry["word"].strip())
                self.assertIn(entry["wordClass"], WORD_CLASSES)
                self.assertIs(entry["builtin"], True)
                self.assertTrue(entry["id"].startswith(prefixes[entry["category"]]))
                self.assertIn(entry[field_for[entry["category"]]], allowed_tags[entry["category"]])
                self.assertNotIn("sentiment", entry, "v3 新 schema 不再保留 sentiment 字段")
                if entry["category"] in polar_categories:
                    self.assertIn(entry["polarity"], POLARITIES)
                else:
                    self.assertIsNone(entry["polarity"], "非极性类目 polarity 必须为 null")
                    self.assertFalse(entry.get("contextSensitive", False), "非极性类目不得标语境敏感")
                if entry.get("contextSensitive"):
                    self.assertIn(entry["category"], polar_categories)
                    self.assertTrue(entry.get("contextPositive"), "语境敏感词须提供语境正面例句")
                    self.assertTrue(entry.get("contextNegative"), "语境敏感词须提供语境负面例句")
                if entry.get("speechAct") is not None:
                    self.assertIn(entry["speechAct"], valid_speech_acts)
        # 5 级极性都要有词条覆盖；新机制满足最低覆盖要求；
        # v4.1（ENG-03）起内置词库覆盖 7 类词性，代词已随场景库清退（8 类枚举仍保留供自定义词条）。
        self.assertEqual({e["polarity"] for e in lex if e["category"] in polar_categories}, set(POLARITIES))
        self.assertEqual({e["wordClass"] for e in lex}, WORD_CLASSES - {"代词"})
        self.assertNotIn("代词", {e["wordClass"] for e in lex})
        self.assertGreaterEqual(sum(1 for e in lex if e.get("contextSensitive")), 15)
        self.assertGreaterEqual(sum(1 for e in lex if e.get("speechAct")), 12)
        self.assertGreaterEqual(sum(1 for e in lex if e.get("compositeAction")), 15)
        words = {e["word"] for e in lex}
        for word in ("欣喜", "忐忑不安", "微笑", "海面"):
            self.assertIn(word, words, "v2 旧词应保留")

    # -- 输入规范化 ---------------------------------------------------------
    def test_02_normalize_project_defaults_and_dirty_input(self):
        norm = engine.normalize_project(None)
        self.assertEqual(
            set(norm),
            {
                "title",
                "chapterLabel",
                "article",
                "characters",
                "toggles",
                "shares",
                "rules",
                "sentimentRequirement",
                "repetition",
                "polarityRequirement",
                "sentenceDiversity",
                "analysisOptions",
            },
        )
        self.assertEqual(norm["article"], "")
        self.assertEqual(norm["characters"], [])
        self.assertEqual(norm["toggles"], DEFAULT_TOGGLES)
        self.assertEqual(norm["rules"], DEFAULT_RULES)
        self.assertEqual(
            norm["shares"],
            {"dialogue": 55.0, "narration": 15.0, "action": 12.0, "modality": 8.0, "scene": 10.0},
        )
        self.assertEqual(
            norm["sentimentRequirement"],
            {
                "enabled": {"positive": True, "neutral": True, "negative": True},
                "targets": {"positive": 25, "neutral": 55, "negative": 20},
            },
        )
        self.assertEqual(
            norm["repetition"],
            {"shareEnabled": True, "shareLimit": 25, "countEnabled": True, "countLimit": 10},
        )
        self.assertEqual(norm["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(norm["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertIs(norm["rules"]["allowInformal"], False)

        norm = engine.normalize_project(
            {
                "title": "  标题  " * 80,
                "article": 123,
                "characters": [
                    " 林夏 ",
                    {"name": " 林夏 "},  # 重名去重
                    {"id": "x", "name": "周予"},
                    {"id": "x", "name": "阿青"},  # ID 冲突 -> 重新分配
                    None,
                    "   ",
                    42,
                ],
                "shares": {"dialogue": 30, "narration": 20},
                "rules": {"namePosition": "middle", "pureDialogue": 1, "nameTag": 0},
                "toggles": {"scene": False, "bogus": True},
            }
        )
        self.assertEqual(len(norm["title"]), 200)
        self.assertEqual(norm["article"], "123")
        self.assertEqual(
            [(c["id"], c["name"]) for c in norm["characters"]],
            [("char_1", "林夏"), ("x", "周予"), ("char_3", "阿青")],
        )
        self.assertEqual(norm["rules"]["namePosition"], "before")  # 非法位置回退
        self.assertTrue(norm["rules"]["pureDialogue"])
        self.assertFalse(norm["rules"]["nameTag"])
        self.assertFalse(norm["toggles"]["scene"])
        self.assertTrue(norm["toggles"]["action"])
        self.assertEqual(norm["shares"]["dialogue"], 30.0)
        self.assertEqual(norm["shares"]["narration"], 20.0)
        self.assertEqual(norm["shares"]["action"], 12.0)  # 缺省补默认
        self.assertEqual(norm["shares"]["modality"], 8.0)
        self.assertEqual(norm["shares"]["scene"], 10.0)

        # 角色数上限 50；全零配比回退默认值；非 dict 入参不崩。
        many = engine.normalize_project({"characters": [f"角色{i}" for i in range(60)]})
        self.assertEqual(len(many["characters"]), 50)
        zero = engine.normalize_project({"shares": {key: 0 for key in DEFAULT_SHARES}})
        self.assertEqual(
            zero["shares"],
            {"dialogue": 55.0, "narration": 15.0, "action": 12.0, "modality": 8.0, "scene": 10.0},
        )
        self.assertEqual(engine.normalize_project("not a dict")["article"], "")

    # -- 对白提取与归属 -----------------------------------------------------
    def test_03_two_quotes_in_one_paragraph_with_action_and_adjective(self):
        # 配比与实测一致，避免配比类 issue 干扰“归属正确时无问题”的断言。
        report = self.analyze(
            ADJACENT_BEFORE,
            shares={"dialogue": 40, "narration": 0, "action": 35, "modality": 25, "scene": 0},
        )
        lines = report["dialogueLines"]
        self.assertEqual(len(lines), 2)
        self.assertEqual([line["index"] for line in lines], [0, 1])
        self.assertEqual([line["speaker"] for line in lines], ["林夏", "周予"])
        self.assertEqual([line["text"] for line in lines], ["你回来了。", "嗯，我回来了。"])
        self.assertEqual([line["raw"] for line in lines], ["“你回来了。”", "“嗯，我回来了。”"])
        self.assertEqual([line["namePosition"] for line in lines], ["before", "before"])
        self.assertEqual([line["paragraphIndex"] for line in lines], [0, 0])
        # 每句各自归属：动作、形容词都落在本句的提示语里，不串到下一句。
        self.assertIn("林夏攥紧信纸", lines[0]["attribution"])
        self.assertIn("声音干涩", lines[0]["attribution"])
        self.assertNotIn("周予", lines[0]["attribution"])
        self.assertIn("周予放下行李", lines[1]["attribution"])
        self.assertIn("嗓音沙哑", lines[1]["attribution"])
        self.assertTrue(all(line["attributionAction"] for line in lines))
        self.assertTrue(all(line["attributionAdjective"] for line in lines))
        for line in lines:
            self.assertEqual(ADJACENT_BEFORE[line["start"] : line["end"]], line["raw"])

        checks = self.rules(report)
        for key in ("name_tag", "attach_action", "attach_adjective"):
            self.assertEqual(checks[key]["status"], "pass", key)
            self.assertEqual(checks[key]["passedCount"], 2, key)
            self.assertEqual(checks[key]["totalCount"], 2, key)
        # 字数按非空白字符（含标点、引号）统计：12+7+12+9 = 40。
        self.assertEqual(report["wordCount"], 40)
        self.assertEqual(report["stats"]["dialogueCount"], 2)
        self.assertEqual(report["stats"]["dialogueChars"], 16)
        self.assertEqual(report["stats"]["nonDialogueChars"], 24)
        # v2 默认开启词性占比：该文本会触发 sentiment_share，旧断言只校验 v1 规则问题为空。
        self.assertEqual([], legacy_issues(report))

    def test_04_after_position_and_mixed_quote_attribution(self):
        # 名字在引号后：namePosition=after 时三条规则全过。
        report = self.analyze(ADJACENT_AFTER, rules={"namePosition": "after"})
        lines = report["dialogueLines"]
        self.assertEqual([line["speaker"] for line in lines], ["林夏", "周予"])
        self.assertEqual([line["namePosition"] for line in lines], ["after", "after"])
        self.assertTrue(all(line["attributionAction"] for line in lines))
        self.assertTrue(all(line["attributionAdjective"] for line in lines))
        checks = self.rules(report)
        for key in ("name_tag", "attach_action", "attach_adjective"):
            self.assertEqual(checks[key]["status"], "pass", key)
            self.assertEqual(checks[key]["passedCount"], 2, key)

        # 默认 before 规则面对后置标名应全部失败（而不是误判通过）。
        before_report = self.analyze(ADJACENT_AFTER)
        self.assertEqual([line["namePosition"] for line in before_report["dialogueLines"]], ["after", "after"])
        failed = self.rules(before_report)
        for key in ("name_tag", "attach_action", "attach_adjective"):
            self.assertEqual(failed[key]["status"], "fail", key)
            self.assertEqual(failed[key]["passedCount"], 0, key)
        self.assertTrue(self.issues(before_report, "name_tag"))

        # 同一段内“引号—说话人—引号”：第一句后置、第二句前置；after 规则只过 1/2。
        mixed = self.analyze("“你回来了。”林夏说，“我一直在等你。”", rules={"namePosition": "after"})
        mixed_lines = mixed["dialogueLines"]
        self.assertEqual([line["speaker"] for line in mixed_lines], ["林夏", "林夏"])
        self.assertEqual([line["text"] for line in mixed_lines], ["你回来了。", "我一直在等你。"])
        self.assertEqual([line["namePosition"] for line in mixed_lines], ["after", "before"])
        name_check = self.rules(mixed)["name_tag"]
        self.assertEqual(name_check["status"], "fail")
        self.assertEqual(name_check["passedCount"], 1)
        self.assertEqual(name_check["totalCount"], 2)

    def test_05_missing_speaker_is_reported_with_location(self):
        article = "林夏攥紧信纸，声音干涩：“你回来了。”\n\n“嗯，我回来了。”"
        report = self.analyze(
            article, characters=[{"id": "c1", "name": "林夏"}, {"id": "c2", "name": "周予"}]
        )
        lines = report["dialogueLines"]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["speaker"], "林夏")
        self.assertIsNone(lines[1]["speaker"])
        self.assertEqual(lines[1]["namePosition"], "none")
        self.assertEqual(lines[1]["attribution"], "")
        self.assertFalse(lines[1]["attributionAction"])
        self.assertFalse(lines[1]["attributionAdjective"])
        self.assertEqual(lines[1]["paragraphIndex"], 1)
        self.assertEqual((lines[1]["start"], lines[1]["end"]), (0, 9))
        self.assertEqual(lines[1]["raw"], "“嗯，我回来了。”")
        self.assertEqual(article.split("\n\n")[1][lines[1]["start"] : lines[1]["end"]], lines[1]["raw"])

        checks = self.rules(report)
        for key in ("name_tag", "attach_action", "attach_adjective"):
            self.assertEqual(checks[key]["status"], "fail", key)
            self.assertEqual(checks[key]["passedCount"], 1, key)
            self.assertEqual(checks[key]["totalCount"], 2, key)
            issue = self.issues(report, key)
            self.assertEqual(len(issue), 1, key)
            issue = issue[0]
            self.assertEqual(issue["severity"], "error")
            self.assertEqual(issue["paragraphIndex"], 1)
            self.assertEqual((issue["start"], issue["end"]), (0, 9))
            self.assertEqual(issue["excerpt"], "“嗯，我回来了。”")
            self.assertTrue(issue["title"] and issue["detail"] and issue["suggestion"])
        # 一句话都没说的配置角色仍应被记为缺少对白。
        self.assertTrue(self.issues(report, "character_missing"))

    def test_06_speech_verb_only_is_not_action_or_adjective_attachment(self):
        report = self.analyze(PLAIN_BEFORE)
        lines = report["dialogueLines"]
        self.assertEqual([line["speaker"] for line in lines], ["林夏", "周予"])
        self.assertTrue(all(line["namePosition"] == "before" for line in lines))
        self.assertFalse(any(line["attributionAction"] for line in lines))
        self.assertFalse(any(line["attributionAdjective"] for line in lines))
        checks = self.rules(report)
        self.assertEqual(checks["name_tag"]["status"], "pass")
        self.assertEqual(checks["name_tag"]["passedCount"], 2)
        for key, word in (("attach_action", "动作"), ("attach_adjective", "形容词")):
            self.assertEqual(checks[key]["status"], "fail", key)
            self.assertEqual(checks[key]["passedCount"], 0, key)
            issue = self.issues(report, key)
            self.assertEqual(len(issue), 1, key)
            self.assertEqual(issue[0]["severity"], "error")
            self.assertIn(word, issue[0]["title"])
            self.assertTrue(issue[0]["suggestion"])

    def test_07_colon_dialogue_lines_are_supported(self):
        article = "林夏：你回来了。\n\n周予：嗯，我回来了。"
        report = self.analyze(article)
        lines = report["dialogueLines"]
        self.assertEqual(len(lines), 2)
        self.assertEqual([line["speaker"] for line in lines], ["林夏", "周予"])
        self.assertEqual([line["text"] for line in lines], ["你回来了。", "嗯，我回来了。"])
        self.assertEqual([line["namePosition"] for line in lines], ["before", "before"])
        self.assertEqual([line["paragraphIndex"] for line in lines], [0, 1])
        for line in lines:
            paragraph = article.split("\n\n")[line["paragraphIndex"]]
            self.assertEqual(paragraph[line["start"] : line["end"]], line["raw"])
        self.assertEqual(self.rules(report)["name_tag"]["status"], "pass")
        self.assertEqual(self.rules(report)["name_tag"]["passedCount"], 2)
        self.assertEqual(report["stats"]["dialogueCount"], 2)

    # -- 纯对话模式 ---------------------------------------------------------
    def test_08_pure_dialogue_mode_pass(self):
        rules = {"pureDialogue": True, "attachAction": False, "attachAdjective": False}
        report = self.analyze(PLAIN_BEFORE, rules=rules)
        checks = report["ruleChecks"]
        self.assertEqual([check["key"] for check in checks], ["pure_dialogue", "name_tag"])
        self.assertTrue(all(check["status"] == "pass" for check in checks))
        self.assertEqual(checks[1]["passedCount"], 2)
        self.assertEqual(checks[1]["totalCount"], 2)
        self.assertEqual([], legacy_issues(report))

        shares = self.shares(report)
        self.assertTrue(shares["dialogue"]["enabled"])
        self.assertEqual(shares["dialogue"]["target"], 100)
        self.assertEqual(shares["dialogue"]["actual"], 100)
        self.assertEqual(shares["dialogue"]["status"], "pass")
        for key in ("narration", "action", "modality", "scene"):
            self.assertFalse(shares[key]["enabled"], key)
            self.assertEqual((shares[key]["target"], shares[key]["actual"]), (0, 0), key)
        self.assertEqual(report["stats"]["dialogueChars"], 16)
        self.assertEqual(report["stats"]["nonDialogueChars"], 8)
        self.assertGreaterEqual(report["score"], 88)
        self.assertEqual(report["verdict"], "excellent")

    def test_09_pure_dialogue_mode_rejects_leftover_prose(self):
        rules = {"pureDialogue": True, "attachAction": False, "attachAdjective": False}
        # 纯对话模式下 toggles 即使全开也被忽略，只测 dialogue=100。
        report = self.analyze("雾从海面漫上来。" + PLAIN_BEFORE, rules=rules)
        pure = self.rules(report)["pure_dialogue"]
        self.assertEqual(pure["status"], "fail")
        self.assertNotIn("passedCount", pure)
        issue = self.issues(report, "pure_dialogue_prose")
        self.assertEqual(len(issue), 1)
        self.assertEqual(issue[0]["severity"], "error")
        self.assertEqual(issue[0]["paragraphIndex"], 0)
        self.assertEqual((issue[0]["start"], issue[0]["end"]), (0, 7))
        self.assertTrue(issue[0]["excerpt"].startswith("雾从海面漫上来。"))
        # 旁白残留仍计入非对白字数，但配比只启用 dialogue。
        self.assertTrue(all(not s["enabled"] for s in report["shares"] if s["key"] != "dialogue"))
        self.assertEqual(self.shares(report)["dialogue"]["target"], 100)
        self.assertEqual(self.shares(report)["dialogue"]["actual"], 100)
        self.assertLess(report["score"], 100)

    # -- 配比 ---------------------------------------------------------------
    def test_10_share_actuals_and_status_thresholds(self):
        # 40 字文章切出：对白 16 字（40%）、动作 14 字（35%）、情态 10 字（25%）。
        equal = {"dialogue": 20, "narration": 20, "action": 20, "modality": 20, "scene": 20}
        report = self.analyze(ADJACENT_AFTER, shares=equal)
        shares = self.shares(report)
        self.assertEqual([shares[k]["target"] for k in ("dialogue", "narration", "action", "modality", "scene")], [20, 20, 20, 20, 20])
        self.assertEqual([shares[k]["actual"] for k in ("dialogue", "narration", "action", "modality", "scene")], [40, 0, 35, 25, 0])
        self.assertEqual([shares[k]["diff"] for k in ("dialogue", "narration", "action", "modality", "scene")], [20, -20, 15, 5, -20])
        self.assertEqual([shares[k]["status"] for k in ("dialogue", "narration", "action", "modality", "scene")], ["fail", "fail", "fail", "pass", "fail"])
        self.assertEqual(len(report["shares"]), 5)
        self.assertEqual(sum(s["target"] for s in report["shares"]), 100)
        self.assertEqual(sum(s["actual"] for s in report["shares"]), 100)
        self.assertEqual(report["wordCount"], 40)
        self.assertEqual(shares["dialogue"]["matchedChars"], 16)
        self.assertEqual(shares["action"]["matchedChars"], 14)
        self.assertEqual(shares["modality"]["matchedChars"], 10)
        self.assertEqual(shares["narration"]["matchedChars"], 0)
        self.assertIn("目标 20%", shares["dialogue"]["note"])
        self.assertIn("实测 40%", shares["dialogue"]["note"])
        for key in ("dialogue", "narration", "action", "modality", "scene"):
            code = f"share_{key}_{'missing' if shares[key]['actual'] == 0 else ('high' if shares[key]['actual'] > shares[key]['target'] else 'low')}"
            if shares[key]["status"] == "pass":
                self.assertEqual(self.issues(report, code), [], f"{key} 通过时不应报配比问题")
            else:
                self.assertEqual(len(self.issues(report, code)), 1, key)
                self.assertEqual(self.issues(report, code)[0]["severity"], "error", key)
        self.assertFalse(any(i["code"].startswith("share_modality") for i in report["issues"]))

    def test_11_share_targets_normalized_and_largest_remainder(self):
        # 非对话目标之和 > 100：按比例压缩到 100，对白让出余数 0（25/25/25/25 为整数）。
        shares = self.shares(self.analyze(ADJACENT_AFTER, shares={"dialogue": 100, "narration": 100, "action": 100, "modality": 100, "scene": 100}))
        self.assertEqual([shares[k]["target"] for k in ("dialogue", "narration", "action", "modality", "scene")], [0, 25, 25, 25, 25])
        self.assertEqual(sum(s["target"] for s in shares.values()), 100)
        # 非对话 80 > dialogue 输入 20：对白仍由余数得到 20（20/40/20/10/10）。
        shares = self.shares(self.analyze(ADJACENT_AFTER, shares={"dialogue": 80, "narration": 40, "action": 20, "modality": 10, "scene": 10}))
        self.assertEqual([shares[k]["target"] for k in ("dialogue", "narration", "action", "modality", "scene")], [20, 40, 20, 10, 10])
        self.assertEqual(sum(s["target"] for s in shares.values()), 100)

        # 关闭 modality 与 scene 后：目标仅在启用项间分配（70/15/15），实测在启用项内归一并合计 100。
        report = self.analyze(ADJACENT_AFTER, toggles={"narration": True, "action": True, "modality": False, "scene": False})
        shares = self.shares(report)
        self.assertEqual([shares[k]["target"] for k in ("dialogue", "narration", "action", "modality", "scene")], [70, 15, 15, 0, 0])
        self.assertEqual([shares[k]["enabled"] for k in ("dialogue", "narration", "action", "modality", "scene")], [True, True, True, False, False])
        self.assertEqual([shares[k]["actual"] for k in ("dialogue", "narration", "action", "modality", "scene")], [53, 0, 47, 0, 0])
        self.assertEqual([shares[k]["status"] for k in ("dialogue", "narration", "action", "modality", "scene")], ["fail", "fail", "fail", "pass", "pass"])
        self.assertEqual(sum(s["actual"] for s in report["shares"] if s["enabled"]), 100)
        self.assertEqual(sum(s["target"] for s in report["shares"] if s["enabled"]), 100)
        self.assertEqual(shares["modality"]["matchedChars"], 10)  # 实测字数仍在，只是不参与百分比
        for key in ("modality", "scene"):
            self.assertFalse(shares[key]["enabled"])
            self.assertEqual(shares[key]["actual"], 0)

        # 全 0 配置回退默认（55/15/12/8/10），最大余数法保证合计 100。
        zero = self.analyze(ADJACENT_AFTER, shares={key: 0 for key in DEFAULT_SHARES})
        self.assertEqual([s["target"] for s in zero["shares"]], [55, 15, 12, 8, 10])
        self.assertEqual(sum(s["target"] for s in zero["shares"]), 100)
        self.assertEqual(sum(s["actual"] for s in zero["shares"]), 100)

    # -- 开关 / 纯对话 / 角色 -------------------------------------------------
    def test_12_all_non_dialogue_toggles_off(self):
        # 中性词始终计入词性占比：用自定义中性词库让“词性占比”通过，
        # 才能继续验证“其余检查全部通过时 score=100 / issues=[]”。
        neutral_lex = [
            {"word": "回来", "category": "action", "sentiment": "neutral", "wordClass": "动词", "bodyPart": "全身"},
        ]
        report = self.analyze(
            "林夏说：“你回来了。”",
            characters=[{"id": "c1", "name": "林夏"}],
            toggles={"narration": False, "action": False, "modality": False, "scene": False},
            rules={"attachAction": False, "attachAdjective": False},
            sentimentRequirement={"enabled": {"positive": False, "neutral": False, "negative": False}},
            repetition={"shareEnabled": False, "countEnabled": False},
            _lexicon=neutral_lex,
        )
        shares = self.shares(report)
        self.assertTrue(shares["dialogue"]["enabled"])
        self.assertEqual((shares["dialogue"]["target"], shares["dialogue"]["actual"]), (100, 100))
        self.assertEqual(shares["dialogue"]["status"], "pass")
        for key in ("narration", "action", "modality", "scene"):
            self.assertFalse(shares[key]["enabled"], key)
            self.assertEqual((shares[key]["target"], shares[key]["actual"]), (0, 0), key)
        statuses = [s["status"] for s in report["shares"] if s["enabled"]]
        self.assertEqual(statuses, ["pass"])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["score"], 100)
        self.assertEqual(report["verdict"], "excellent")

    def test_13_characters_missing_and_without_dialogue(self):
        article = "林夏站在灯塔下，雾从海面漫上来。"
        report = self.analyze(
            article,
            characters=[{"id": "c1", "name": "林夏"}, {"id": "c2", "name": "周予"}, {"id": "c3", "name": "阿青"}],
        )
        chars = {c["name"]: c for c in report["characters"]}
        self.assertEqual(list(chars), ["林夏", "周予", "阿青"])
        self.assertEqual(chars["林夏"]["appearance"], 1)
        self.assertEqual(chars["林夏"]["dialogueCount"], 0)
        self.assertTrue(chars["林夏"]["found"])
        self.assertEqual(chars["林夏"]["status"], "warn")
        self.assertIn("没有对白", chars["林夏"]["note"])
        self.assertFalse(chars["周予"]["found"])
        self.assertEqual(chars["周予"]["status"], "fail")
        self.assertEqual(chars["周予"]["appearance"], 0)
        self.assertEqual(chars["阿青"]["status"], "fail")
        self.assertEqual(len(self.issues(report, "character_no_dialogue")), 1)
        self.assertEqual(len(self.issues(report, "character_missing")), 2)
        self.assertTrue(all(i["severity"] == "error" for i in self.issues(report, "character_missing")))
        self.assertEqual(self.issues(report, "character_no_dialogue")[0]["severity"], "warning")

    def test_14_no_dialogue_article_degrades_gracefully(self):
        article = "雾从海面漫上来，码头的石阶先湿了。林夏站在灯塔下。"
        report = self.analyze(article)
        self.assertEqual(report["dialogueLines"], [])
        self.assertEqual(report["stats"]["dialogueCount"], 0)
        self.assertEqual(report["stats"]["dialogueChars"], 0)
        self.assertEqual(report["stats"]["nonDialogueChars"], report["wordCount"])
        self.assertEqual(report["wordCount"], 25)
        for key in ("name_tag", "attach_action", "attach_adjective"):
            check = self.rules(report)[key]
            self.assertEqual(check["status"], "fail", key)
            self.assertEqual((check["passedCount"], check["totalCount"]), (0, 0), key)
        codes = {issue["code"] for issue in report["issues"]}
        self.assertTrue(
            {"name_tag_no_dialogue", "attach_action_no_dialogue", "attach_adjective_no_dialogue", "share_dialogue_missing"} <= codes
        )
        self.assertIn("character_no_dialogue", codes)  # 林夏出现但没说话
        self.assertIn("character_missing", codes)  # 周予未出场
        self.assertGreaterEqual(report["score"], 0)
        self.assertLess(report["score"], 60)
        self.assertEqual(report["verdict"], "off_track")

    # -- 标签与情感 ---------------------------------------------------------
    def test_15_tags_sentiment_counts_and_longest_match(self):
        article = "她心里五味杂陈，忐忑不安地攥紧信纸，欣喜地微笑，却满是委屈。"
        report = self.analyze(article)
        self.assertEqual([tag["category"] for tag in report["tags"]], list(CATEGORIES))
        tags = {tag["category"]: tag for tag in report["tags"]}
        self.assertEqual(
            [tag["label"] for tag in report["tags"]],
            ["情感", "动作", "神态表情", "心理状态", "外貌描写", "场景", "比喻/意象"],
        )
        self.assertEqual(
            [(w["word"], w["count"], w["polarity"], w["polarityLabel"]) for w in tags["emotion"]["words"]],
            [
                ("五味杂陈", 1, None, "不标极性"),
                ("忐忑不安", 1, None, "不标极性"),
                ("欣喜", 1, None, "不标极性"),
                ("委屈", 1, None, "不标极性"),
            ],
        )
        self.assertEqual(
            [(w["word"], w["count"], w["polarity"], w["polarityLabel"]) for w in tags["action"]["words"]],
            [("攥紧", 1, "weak_negative", "弱负面"), ("微笑", 1, "strong_positive", "强正面")],
        )
        for category in ("expression", "psyche", "appearance", "scene", "imagery"):
            self.assertEqual(tags[category]["hits"], 0, category)
            self.assertEqual(tags[category]["words"], [], category)
        self.assertEqual([tags[c]["hits"] for c in CATEGORIES], [4, 2, 0, 0, 0, 0, 0])

        stats = report["stats"]
        self.assertEqual(stats["totalHits"], 6)
        self.assertEqual(
            stats["categoryHits"],
            {"emotion": 4, "action": 2, "expression": 0, "psyche": 0, "appearance": 0, "scene": 0, "imagery": 0},
        )
        # 情感 / 心理 / 意象不标极性、不进三桶；三桶只统计带极性的 4 个类目。
        self.assertEqual(stats["sentiment"], {"positive": 1, "negative": 1, "neutral": 0})
        self.assertEqual(
            stats["polarity"],
            {"strong_positive": 1, "weak_positive": 0, "neutral": 0, "weak_negative": 1, "strong_negative": 0},
        )
        self.assertEqual(stats["polarityHits"], 2)
        self.assertEqual(sum(stats["sentiment"].values()), stats["polarityHits"])
        # 分项统计须自洽：词次数 = 标签命中 = 统计总数 = 标注 marks 总数。
        for category in CATEGORIES:
            self.assertEqual(sum(w["count"] for w in tags[category]["words"]), tags[category]["hits"], category)
        self.assertEqual(sum(tag["hits"] for tag in report["tags"]), stats["totalHits"])
        self.assertEqual(sum(len(span["marks"]) for p in report["paragraphs"] for span in p["spans"]), stats["totalHits"])
        polar_categories = {"action", "expression", "appearance", "scene"}
        for category in CATEGORIES:
            for word in tags[category]["words"]:
                self.assertEqual(word["category"], category)
                if category in polar_categories:
                    self.assertIn(word["polarity"], POLARITIES)
                    self.assertEqual(word["polarityLabel"], POLARITY_LABELS[word["polarity"]])
                    self.assertIn(word["sentiment"], SENTIMENTS)
                else:
                    self.assertIsNone(word["polarity"])
                    self.assertEqual(word["polarityLabel"], "不标极性")
                self.assertIsInstance(word["contextSensitive"], bool)
                self.assertIn(word["wordClass"], WORD_CLASSES)
                self.assertTrue(word["label"])

        # 重叠时长词优先：“忐忑不安”命中时不再重复计“不安”。
        overlap = self.analyze("林夏忐忑不安地攥紧信纸。")
        otags = {tag["category"]: tag for tag in overlap["tags"]}
        self.assertEqual([(w["word"], w["count"]) for w in otags["emotion"]["words"]], [("忐忑不安", 1)])
        self.assertEqual([(w["word"], w["count"]) for w in otags["action"]["words"]], [("攥紧", 1)])
        self.assertEqual(overlap["stats"]["totalHits"], 2)
        marks = [
            (mark["word"], mark["start"], mark["end"])
            for p in overlap["paragraphs"]
            for span in p["spans"]
            for mark in span["marks"]
        ]
        self.assertEqual(marks, [("忐忑不安", 2, 6), ("攥紧", 7, 9)])
        self.assertEqual(overlap["paragraphs"][0]["text"][2:6], "忐忑不安")

    # -- 标注 ---------------------------------------------------------------
    def test_16_annotations_cover_text_and_marks_stay_in_bounds(self):
        report = engine.analyze(samples.default_project(), self.lexicon)
        total_marks = 0
        for index, paragraph in enumerate(report["paragraphs"]):
            text = paragraph["text"]
            self.assertEqual(paragraph["index"], index)
            spans = paragraph["spans"]
            self.assertTrue(spans, f"paragraph {index} has no spans")
            expected_start = 0
            for span in spans:
                self.assertIn(span["kind"], SPAN_KINDS)
                self.assertGreaterEqual(span["start"], expected_start)
                self.assertGreater(span["end"], span["start"])
                self.assertLessEqual(span["end"], len(text))
                self.assertEqual(span["start"], expected_start, "span 之前出现空洞/重叠")
                expected_start = span["end"]
                self.assertIsInstance(span["marks"], list)
                prev_end = span["start"]
                for mark in span["marks"]:
                    self.assertGreaterEqual(mark["start"], span["start"])
                    self.assertLessEqual(mark["end"], span["end"])
                    self.assertGreater(mark["end"], mark["start"])
                    self.assertGreaterEqual(mark["start"], prev_end, "marks 重叠或未排序")
                    prev_end = mark["end"]
                    self.assertEqual(text[mark["start"] : mark["end"]], mark["word"])
                    self.assertIn(mark["category"], CATEGORIES)
                    if mark["category"] in ("action", "expression", "appearance", "scene"):
                        self.assertIn(mark["polarity"], POLARITIES)
                        self.assertEqual(mark["polarityLabel"], POLARITY_LABELS[mark["polarity"]])
                    else:
                        self.assertIsNone(mark["polarity"])
                        self.assertEqual(mark["polarityLabel"], "不标极性")
                    self.assertIsInstance(mark["contextSensitive"], bool)
                    self.assertIn(mark.get("speechAct"), (None, "疑问", "肯定", "否定", "感叹"))
                    self.assertIn(mark["wordClass"], WORD_CLASSES)
                    self.assertTrue(mark["label"])
                total_marks += len(span["marks"])
            self.assertEqual(expected_start, len(text), "spans 未覆盖段落全文")
            self.assertEqual("".join(text[s["start"] : s["end"]] for s in spans), text)
        self.assertEqual(total_marks, report["stats"]["totalHits"])
        self.assertGreater(total_marks, 50)
        span_kinds = Counter(span["kind"] for p in report["paragraphs"] for span in p["spans"])
        self.assertEqual(span_kinds["dialogue"], report["stats"]["dialogueCount"])
        self.assertTrue(all(span_kinds[k] > 0 for k in SPAN_KINDS))

        # 对白 offset 必须能在所属段落中精确切出 raw。
        for line in report["dialogueLines"]:
            text = report["paragraphs"][line["paragraphIndex"]]["text"]
            self.assertEqual(text[line["start"] : line["end"]], line["raw"])
            self.assertIn(line["text"], line["raw"])

        # 极短/无标点文本也不产生越界 span。
        tiny = self.analyze("林夏")
        self.assertEqual(tiny["wordCount"], 2)
        self.assertEqual(len(tiny["paragraphs"]), 1)
        self.assertEqual("".join(tiny["paragraphs"][0]["text"][s["start"] : s["end"]] for s in tiny["paragraphs"][0]["spans"]), "林夏")

    def test_17_word_count_paragraph_count_and_non_whitespace_rule(self):
        article = "你好，世界！\n\n第二段：雾起。"
        report = self.analyze(article)
        self.assertEqual(report["wordCount"], 13)
        self.assertEqual(report["wordCount"], _non_ws(article))
        self.assertEqual(report["paragraphCount"], 2)
        self.assertEqual([p["text"] for p in report["paragraphs"]], ["你好，世界！", "第二段：雾起。"])
        self.assertEqual(report["articleSnapshot"], article)
        spaced = self.analyze(" 你好 世界 \n")
        self.assertEqual(spaced["wordCount"], 4)
        self.assertEqual(spaced["paragraphCount"], 1)

    # -- 空文章 / 鲁棒性 / 确定性 -------------------------------------------
    def test_18_empty_article_raises_value_error(self):
        for bad in ("", "   \n\t  ", None):
            with self.subTest(article=bad):
                with self.assertRaises(ValueError) as ctx:
                    engine.analyze(self.make_project(bad), self.lexicon)
                self.assertEqual(str(ctx.exception), "文章内容为空")
        for bad_project in ({}, None, {"title": "空"}, {"article": ""}):
            with self.subTest(project=bad_project):
                with self.assertRaises(ValueError):
                    engine.analyze(bad_project, self.lexicon)

        for weird in (123, ["x"], 42, "abc"):
            with self.subTest(project=weird):
                # 非 dict 项目视为空项目 -> ValueError；dict 的脏 article 会被 str() 兜底。
                if isinstance(weird, dict):
                    continue
                with self.assertRaises(ValueError):
                    engine.analyze(weird, self.lexicon)
        for weird in ({"article": 123}, {"article": ["x"]}):
            report = engine.analyze(weird, self.lexicon)
            self.assertIsInstance(report, dict)
            self.assertGreater(report["wordCount"], 0)

    def test_19_custom_and_broken_lexicon(self):
        custom = [
            {"word": "微笑", "category": "action", "sentiment": "positive", "wordClass": "动词", "bodyPart": "面部"},
            {"word": "笑", "category": "action", "sentiment": "positive"},
            {"word": "忐忑不安", "category": "emotion", "sentiment": "negative", "emotionTag": "焦虑"},
            {"word": "不安", "category": "emotion", "sentiment": "negative", "emotionTag": "焦虑"},
            {"word": "微笑", "category": "action", "sentiment": "negative"},  # 重复词条：保留首次
            None,
            {},
            {"word": "", "category": "scene"},
            {"word": 123, "category": "scene"},
            {"word": "雾", "category": "unknown"},  # 非法类别 -> 跳过
            {"word": "雾", "category": "scene", "sentiment": "whatever"},  # 非法情感 -> neutral
        ]
        # v2 单字边界规则：「雾」左右都是汉字时不命中，改到标点边界旁。
        article = "她微笑，忐忑不安。雾，起了。"
        report = engine.analyze(self.make_project(article), custom)
        tags = {tag["category"]: tag for tag in report["tags"]}
        # v2 旧词条的 sentiment 在 v3 归一为 5 级极性：positive→weak_positive、negative→weak_negative、neutral→neutral；
        # emotion 类目不标极性（旧 sentiment 不再用于报告）。
        self.assertEqual(
            [(w["word"], w["count"], w["polarity"], w["polarityLabel"], w["wordClass"]) for w in tags["action"]["words"]],
            [("微笑", 1, "weak_positive", "弱正面", "动词")],
        )
        self.assertEqual(
            [(w["word"], w["count"], w["polarity"], w["polarityLabel"], w["wordClass"]) for w in tags["emotion"]["words"]],
            [("忐忑不安", 1, None, "不标极性", "形容词")],
        )
        self.assertEqual(
            [(w["word"], w["count"], w["polarity"], w["polarityLabel"], w["wordClass"]) for w in tags["scene"]["words"]],
            [("雾", 1, "neutral", "中性", "名词")],
        )
        self.assertEqual(tags["expression"]["words"], [])

        # None / 非法类型词库：不崩，标签命中为 0，报告仍完整。
        baseline = self.analyze("林夏说：“你回来了。”", characters=[{"id": "c1", "name": "林夏"}])
        for lex in (None, [], {"words": []}, "bad", [None, 3, "x"]):
            with self.subTest(lexicon=type(lex).__name__):
                broken = engine.analyze(
                    self.make_project("林夏说：“你回来了。”", characters=[{"id": "c1", "name": "林夏"}]),
                    lex,
                )
                self.assertEqual(len(broken["tags"]), 7)
                self.assertEqual(broken["stats"]["totalHits"], 0)
                self.assertEqual(broken["stats"]["dialogueCount"], baseline["stats"]["dialogueCount"])
                self.assertEqual(broken["stats"]["dialogueChars"], baseline["stats"]["dialogueChars"])
                self.assertTrue(broken["aiPrompt"] and broken["markdown"])

    def test_20_deterministic_and_does_not_mutate_inputs(self):
        project = samples.default_project()
        lexicon = copy.deepcopy(self.lexicon)
        project_before = copy.deepcopy(project)
        lexicon_before = copy.deepcopy(lexicon)
        first = engine.analyze(project, lexicon, report_id="rep_fixed", created_at="2026-01-02T03:04:05")
        second = engine.analyze(project, lexicon, report_id="rep_fixed", created_at="2026-01-02T03:04:05")
        self.assertEqual(first, second)
        self.assertEqual(first["id"], "rep_fixed")
        self.assertEqual(first["createdAt"], "2026-01-02T03:04:05")
        self.assertEqual(project, project_before)
        self.assertEqual(lexicon, lexicon_before)

        # 固定生成时间，避免跨秒/跨日执行时把时间戳差异误判为审校结果不确定。
        third = engine.analyze(samples.default_project(), self.lexicon, created_at="2026-01-02T03:04:05")
        fourth = engine.analyze(samples.default_project(), self.lexicon, created_at="2026-01-02T03:04:05")
        diff = [key for key in third if third[key] != fourth[key]]
        self.assertEqual(diff, ["id"], "除自动生成的报告 ID 外，两次审校结果须完全一致")
        self.assertNotEqual(third["id"], fourth["id"])

        # 调换词库顺序不应改变词频统计结果（最长匹配 + 计数与顺序无关）。
        shuffled = list(reversed(copy.deepcopy(self.lexicon)))
        normal_report = self.analyze(ADJACENT_BEFORE)
        shuffled_report = engine.analyze(self.make_project(ADJACENT_BEFORE), shuffled)
        for key in ("score", "stats", "shares", "tags", "paragraphs", "dialogueLines", "issues", "ruleChecks"):
            self.assertEqual(normal_report[key], shuffled_report[key], key)

    # -- 报告结构 / 提示词 / Markdown ----------------------------------------
    def test_21_report_shape_and_prompt_markdown(self):
        project = samples.default_project()
        report = engine.analyze(project, self.lexicon, report_id="rep_shape", created_at="2026-01-02T03:04:05")
        self.assertEqual(set(report), REPORT_KEYS)
        self.assertEqual(report["projectTitle"], "雾港来信")
        self.assertEqual(report["chapterLabel"], "第一章 · 潮声")
        self.assertEqual(report["articleSnapshot"], sample_article())
        self.assertEqual(report["meta"]["engine"], "zhangfa-engine")
        self.assertEqual(report["meta"]["version"], "4.5.0")
        self.assertEqual(report["engineVersion"], "4.5.0")
        self.assertEqual(report["generatedAt"], "2026-01-02T03:04:05")
        self.assertTrue(report["meta"]["methodNote"])
        self.assertIsInstance(report["score"], int)
        self.assertTrue(0 <= report["score"] <= 100)
        self.assertIn(report["verdict"], {"excellent", "good", "needs_work", "off_track"})
        self.status_label_pairs = {
            "excellent": "优秀",
            "good": "良好",
            "needs_work": "待打磨",
            "off_track": "未达标",
        }
        self.assertEqual(report["verdictLabel"], self.status_label_pairs[report["verdict"]])
        self.assertIsInstance(report["summary"], str)
        self.assertGreater(len(report["summary"]), 10)
        self.assertEqual(
            set(report["stats"]),
            {
                "pass", "warn", "fail", "sentiment", "polarity", "polarityHits", "totalHits",
                "categoryHits", "dialogueCount", "dialogueChars", "nonDialogueChars",
            },
        )
        self.assertEqual(
            set(report["stats"]["categoryHits"]), set(CATEGORIES)
        )
        self.assertEqual(set(report["stats"]["sentiment"]), SENTIMENTS)
        self.assertEqual(set(report["stats"]["polarity"]), set(POLARITIES))
        self.assertEqual(set(report["meta"]), {"engine", "version", "methodNote"})
        # v3 新字段结构。
        self.assertTrue({"enabled", "status", "detail", "methodNote", "characters", "scenes", "unattributed"} <= set(report["polarityCheck"]))
        self.assertTrue({"enabled", "windowSize", "maxRepeat", "status", "totalLines", "patternCount", "patterns", "lines", "violations", "detail", "methodNote"} <= set(report["sentenceDiversity"]))
        for share in report["shares"]:
            self.assertTrue({"key", "label", "enabled", "target", "actual", "diff", "status", "matchedChars"} <= set(share))
        for character in report["characters"]:
            self.assertTrue({"name", "appearance", "dialogueCount", "found", "status", "note"} <= set(character))
        for check in report["ruleChecks"]:
            self.assertTrue({"key", "label", "enabled", "status", "detail"} <= set(check))
        for issue in report["issues"]:
            self.assertTrue({"id", "severity", "code", "title", "detail", "suggestion"} <= set(issue))
            self.assertIn(issue["severity"], {"error", "warning", "info"})
            self.assertTrue(issue["title"] and issue["detail"] and issue["suggestion"])

        prompt = report["aiPrompt"]
        markdown = report["markdown"]
        self.assertEqual(prompt, engine.build_ai_prompt(report))
        self.assertEqual(prompt, engine.build_ai_prompt(report, project))
        self.assertEqual(markdown, engine.build_markdown(report))
        # 旧报告（无 facets）的兼容导出仍走旧格式；新报告见 v16 报告契约测试。
        legacy = _legacy_view(report)
        prompt = legacy["aiPrompt"]
        markdown = legacy["markdown"]
        for needle in (
            "雾港来信",
            "第一章 · 潮声",
            "林夏",
            "周予",
            "55%",
            "54%",
            "12/13",
            "部分对白缺少角色名标注",
            "害怕",
            "情感",
            "规则检查",
            "5 级",
            "强正面",
            "弱负面",
            "角色与场景倾向",
            "句式多样性",
            "言语行为",
            "语境敏感",
            "7 库 / 7 词性",
            "## 报告元信息",
            "引擎版本（engineVersion）：4.5.0",
            "生成时间（generatedAt）：2026-01-02T03:04:05",
            "## 一、作品信息",
            "## 四、待改进问题",
            "## 六、原文",
            "## 七、请完成",
            "不得编造",
            "心里一片安宁。",  # 完整原文应进入提示词
        ):
            self.assertIn(needle, prompt, f"aiPrompt 缺少：{needle}")
        for needle in (
            "# 《雾港来信》叙事要素审校报告",
            "## 一、总评",
            "## 二、要素配比",
            "## 三、角色与对白",
            "## 四、规则检查",
            "## 五、词性占比",
            "## 六、用词复用",
            "## 七、欧化句式",
            "## 八、非正式表达",
            "## 九、角色与场景倾向",
            "## 十、句式多样性",
            "## 十一、待改进问题",
            "## 十二、词库标签与极性",
            "## 十三、亮点",
            "## 十四、修改建议",
            "## 十五、原文照录",
            "## 十六、方法与口径",
            "| 字数 | 1077 字 |",
            f"{report['score']} 分 · {report['verdictLabel']}",
        ):
            self.assertIn(needle, markdown, f"markdown 缺少：{needle}")
        self.assertGreater(len(prompt), 1500)
        self.assertGreater(len(markdown), 2000)

    # -- 示例报告 -----------------------------------------------------------
    def test_22_demo_report_sanity(self):
        project = samples.default_project()
        report = engine.analyze(project, self.lexicon)
        self.assertEqual(report["projectTitle"], "雾港来信")
        self.assertEqual(report["chapterLabel"], "第一章 · 潮声")
        self.assertEqual(project["article"], samples.SAMPLE_ARTICLE)
        # 文章体量 800–1300 字，段落 16。
        self.assertGreaterEqual(report["wordCount"], 800)
        self.assertLessEqual(report["wordCount"], 1300)
        self.assertEqual(report["wordCount"], 1077)
        self.assertEqual(report["paragraphCount"], 16)
        self.assertEqual(len(report["paragraphs"]), 16)
        self.assertEqual(report["articleSnapshot"], project["article"])

        # v3 默认配置下分数落在合理区间（良好档）：中性词偏高 + 两角色/两场景的 5 级倾向
        # 按 35/20/45 与 20/20/60 的严格目标判定，故为 error 与 warning 并存。
        self.assertEqual(report["score"], 77)
        self.assertGreaterEqual(report["score"], 70)
        self.assertLessEqual(report["score"], 85)
        self.assertEqual(report["verdict"], "good")
        self.assertEqual(report["verdictLabel"], "良好")
        # 4.2.0（ENG-10）：同一 pattern 的 9 个滑窗违规合并为 1 条 issue，句式多样性 issue 3 → 2 条，总 issue 13 → 12。
        self.assertEqual(len(report["issues"]), 12)
        self.assertEqual(sum(1 for i in report["issues"] if i["severity"] == "error"), 6)
        self.assertEqual(sum(1 for i in report["issues"] if i["severity"] == "warning"), 6)
        self.assertEqual(
            [(i["code"], i["severity"]) for i in report["issues"]],
            [
                ("sentiment_share", "error"),
                ("sentiment_share", "error"),
                ("polarity_character", "error"),
                ("polarity_character", "error"),
                ("polarity_scene", "error"),
                ("polarity_scene", "error"),
                ("sentiment_share", "warning"),
                ("sentence_diversity", "warning"),
                ("sentence_diversity", "warning"),
                ("name_tag", "warning"),
                ("attach_action", "warning"),
                ("attach_adjective", "warning"),
            ],
        )
        rule_issues = [i for i in report["issues"] if i["code"] in ("name_tag", "attach_action", "attach_adjective")]
        for issue in rule_issues:
            self.assertEqual(issue["paragraphIndex"], 14)
            self.assertEqual((issue["start"], issue["end"]), (0, 10))
            self.assertIn("“阿予，欢迎回家。”", issue["excerpt"])
            self.assertTrue(issue["title"] and issue["detail"] and issue["suggestion"])
        for issue in report["issues"]:
            self.assertTrue(issue["id"] and issue["title"] and issue["detail"] and issue["suggestion"])
            self.assertIn(issue["severity"], ("error", "warning", "info"))
        # 句式多样性 issue 固定 warning：pattern 的 9 个窗口合并为 1 条，opening 的 11 个窗口合并为 1 条。
        diversity_issues = [i for i in report["issues"] if i["code"] == "sentence_diversity"]
        self.assertEqual(len(diversity_issues), 2)
        self.assertTrue(all(i["severity"] == "warning" for i in diversity_issues))
        self.assertEqual([i["paragraphIndex"] for i in diversity_issues], [2, 1])
        self.assertEqual(
            [i["title"] for i in diversity_issues],
            [
                "句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次（命中 9 个窗口 / 涉及 12 句）",
                "句式多样性不足：「人物/代词开头式」在 5 段内出现 5 次（命中 11 个窗口 / 涉及 15 段）",
            ],
        )
        self.assertEqual([(i["windowCount"], i["lineCount"]) for i in diversity_issues], [(9, 12), (11, 15)])
        # 合并保留原始逐窗明细，且 detail/title 给出汇总口径。
        self.assertEqual(len(report["sentenceDiversity"]["patternViolations"]), 9)
        self.assertEqual(len(report["sentenceDiversity"]["openingViolations"]), 11)
        self.assertIn("共命中 9 个违规窗口，涉及第 1–12 句对白，单窗最多重复 5 次", diversity_issues[0]["detail"])
        self.assertIn("共命中 11 个违规窗口，涉及第 2–16 段，单窗最多出现 5 次", diversity_issues[1]["detail"])
        self.assertIn("逐窗：第 1–5 句（5 次）", diversity_issues[0]["detail"])
        # 句首锚点 issue 来自段落窗口，无对白 start/end。
        self.assertEqual([(i.get("start"), i.get("end")) for i in diversity_issues], [(27, 75), (None, None)])

        # 配比：目标贴近实测（±5pp），合计 100，全部 pass。
        target = {"dialogue": 55, "narration": 15, "action": 15, "modality": 6, "scene": 9}
        actual = {"dialogue": 54, "narration": 13, "action": 16, "modality": 7, "scene": 10}
        shares = self.shares(report)
        for key in ("dialogue", "narration", "action", "modality", "scene"):
            self.assertEqual(shares[key]["target"], target[key], key)
            self.assertEqual(shares[key]["actual"], actual[key], key)
            self.assertEqual(shares[key]["status"], "pass", key)
            self.assertEqual(shares[key]["diff"], actual[key] - target[key], key)
            self.assertLessEqual(abs(shares[key]["diff"]), 5, key)
            self.assertTrue(shares[key]["enabled"], key)
        self.assertEqual(sum(target.values()), 100)
        self.assertEqual(sum(actual.values()), 100)
        self.assertEqual(sum(s["actual"] for s in report["shares"]), 100)
        self.assertEqual(shares["dialogue"]["matchedChars"], 582)
        self.assertEqual(report["stats"]["dialogueChars"], 582)
        self.assertEqual(report["stats"]["nonDialogueChars"], 495)

        # 角色：两位主角均出场并说话。
        self.assertEqual([c["name"] for c in report["characters"]], ["林夏", "周予"])
        for character, appearance, count in ((report["characters"][0], 8, 6), (report["characters"][1], 10, 6)):
            self.assertTrue(character["found"])
            self.assertEqual(character["status"], "pass")
            self.assertEqual(character["appearance"], appearance)
            self.assertEqual(character["dialogueCount"], count)

        # 规则：三条均 warn，12/13（恰好留 1 句未标名）。
        checks = self.rules(report)
        self.assertEqual([c["key"] for c in report["ruleChecks"]], ["name_tag", "attach_action", "attach_adjective"])
        for check in report["ruleChecks"]:
            self.assertEqual(check["status"], "warn", check["key"])
            self.assertEqual((check["passedCount"], check["totalCount"]), (12, 13), check["key"])
            self.assertTrue(check["enabled"])
            self.assertTrue(check["detail"])

        # 对白：13 句，前 12 句规范前置归属，最后一句刻意未标名（动作/形容词归属仍命中）。
        lines = report["dialogueLines"]
        self.assertEqual(len(lines), 13)
        self.assertEqual(report["stats"]["dialogueCount"], 13)
        self.assertEqual([line["index"] for line in lines], list(range(13)))
        for line in lines[:12]:
            self.assertIn(line["speaker"], ("林夏", "周予"))
            self.assertEqual(line["namePosition"], "before")
            self.assertTrue(line["attributionAction"], line["index"])
            self.assertTrue(line["attributionAdjective"], line["index"])
        speaker_counts = Counter(line["speaker"] for line in lines)
        self.assertEqual(speaker_counts, Counter({"林夏": 6, "周予": 6, None: 1}))
        last = lines[-1]
        self.assertIsNone(last["speaker"])
        self.assertEqual(last["namePosition"], "none")
        self.assertTrue(last["attributionAction"])
        self.assertTrue(last["attributionAdjective"])
        self.assertEqual(last["paragraphIndex"], 14)
        self.assertEqual(last["text"], "阿予，欢迎回家。")
        self.assertIn("“阿予，欢迎回家。”", last["raw"])
        # v3 言语行为与句式：逐句字段齐全；最后一句默认肯定、独白式。
        self.assertEqual(
            (last["speechAct"], last["speechActSource"], last["patternKey"], last["patternLabel"]),
            ("肯定", "default", "none|AJ|", "独白 · 动作/神态+形容词式"),
        )
        for line in lines:
            self.assertIn(line["speechAct"], ("疑问", "肯定", "否定", "感叹"))
            self.assertIn(line["speechActSource"], ("verb", "punctuation", "default"))
            self.assertTrue(line["patternKey"] and line["patternLabel"])
        self.assertEqual(Counter(line["speechAct"] for line in lines), Counter({"否定": 6, "疑问": 4, "肯定": 3}))
        self.assertEqual(
            Counter(line["speechActSource"] for line in lines),
            Counter({"punctuation": 9, "default": 3, "verb": 1}),
        )
        self.assertEqual(Counter(line["patternKey"] for line in lines)["before|AJ|"], 12)

        # 标签与极性：7 库均有稳定命中；只有带极性 4 库进入情绪三桶。
        tags = {tag["category"]: tag for tag in report["tags"]}
        self.assertEqual([tags[c]["hits"] for c in CATEGORIES], [19, 28, 28, 1, 2, 28, 0])
        self.assertEqual(
            report["stats"]["categoryHits"],
            {"emotion": 19, "action": 28, "expression": 28, "psyche": 1, "appearance": 2, "scene": 28, "imagery": 0},
        )
        self.assertEqual(report["stats"]["totalHits"], 106)
        self.assertEqual(report["stats"]["sentiment"], {"positive": 10, "negative": 8, "neutral": 68})
        self.assertEqual(report["stats"]["polarityHits"], 86)
        self.assertEqual(sum(report["stats"]["sentiment"].values()), 86)
        self.assertEqual(
            report["stats"]["polarity"],
            {"strong_positive": 1, "weak_positive": 9, "neutral": 68, "weak_negative": 8, "strong_negative": 0},
        )
        for category in CATEGORIES:
            self.assertEqual(sum(w["count"] for w in tags[category]["words"]), tags[category]["hits"])
            if tags[category]["hits"] == 0:
                self.assertEqual(tags[category]["words"], [], category)
                continue
            self.assertTrue(tags[category]["words"], category)
            self.assertEqual(sum(w["count"] for w in tags[category]["words"]), tags[category]["hits"])
            counts = [w["count"] for w in tags[category]["words"]]
            self.assertEqual(counts, sorted(counts, reverse=True), f"{category} 词条应按次数降序")
            # 极性字段：4 个带极性库有 5 级值；emotion/psyche/imagery 为 null。
            for word in tags[category]["words"]:
                if category in ("action", "expression", "appearance", "scene"):
                    self.assertIn(
                        word["polarity"],
                        ("strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative"),
                    )
                else:
                    self.assertIsNone(word["polarity"])
                    self.assertEqual(word["polarityLabel"], "不标极性")

        # v3 角色与场景倾向：两角色、两场景片段，逐组带完整归属/桶/目标/判定字段。
        polarity = report["polarityCheck"]
        self.assertEqual((polarity["enabled"], polarity["status"]), (True, "fail"))
        self.assertEqual((polarity["characterEnabled"], polarity["sceneEnabled"]), (True, True))
        self.assertEqual((len(polarity["characters"]), len(polarity["scenes"])), (2, 2))
        self.assertEqual([g["name"] for g in polarity["characters"]], ["林夏", "周予"])
        for group in polarity["characters"] + polarity["scenes"]:
            self.assertEqual(group["status"], "fail")
            self.assertEqual(group["dominant"], "neutral")
            self.assertEqual(group["tendency"], "neutral")
            self.assertIn("中性", group["tendencyLabel"])
            self.assertEqual(sum(group["counts"].values()), group["totalHits"])
            self.assertEqual(sum(group["actual"].values()), 100)
            self.assertEqual(sum(group["target"].values()), 100)
            self.assertEqual(
                [r["key"] for r in group["rows"]],
                ["positive", "neutral", "negative"],
            )
            self.assertTrue(group["source"] and group["paragraphIndexes"])
            self.assertTrue(group["topWords"])
            self.assertTrue(group["excerpt"])
            self.assertTrue(group["detail"])
        self.assertEqual(
            (polarity["characters"][0]["totalHits"], polarity["characters"][1]["totalHits"]),
            (34, 30),
        )
        self.assertEqual([s["totalHits"] for s in polarity["scenes"]], [13, 8])
        self.assertEqual([s["paragraphIndexes"] for s in polarity["scenes"]], [[0, 1, 2], [15]])
        self.assertEqual(polarity["unattributed"], 1)
        self.assertIn("未通过", polarity["detail"])
        self.assertEqual(
            [g["target"] for g in polarity["characters"]],
            [
                {"positive": 35, "neutral": 20, "negative": 45},
                {"positive": 35, "neutral": 20, "negative": 45},
            ],
        )
        self.assertEqual([g["enabled"] for g in polarity["characters"] + polarity["scenes"]], [True, True, True, True])

        # v4 句式多样性：13 句对白分 2 种句式 → 9 个 pattern 违规；16 段里 12 段人物/代词起句 → 11 个 opening 违规。
        diversity = report["sentenceDiversity"]
        self.assertEqual(
            (diversity["enabled"], diversity["windowSize"], diversity["maxRepeat"], diversity["status"]),
            (True, 5, 2, "fail"),
        )
        self.assertEqual((diversity["totalLines"], diversity["patternCount"]), (13, 2))
        self.assertEqual((diversity["totalParagraphs"], diversity["personOpeningCount"]), (16, 12))
        self.assertEqual(len(diversity["patternViolations"]), 9)
        self.assertEqual(len(diversity["openingViolations"]), 11)
        self.assertEqual(len(diversity["violations"]), 20)
        self.assertEqual([v["kind"] for v in diversity["violations"][:9]], ["pattern"] * 9)
        self.assertEqual([v["kind"] for v in diversity["violations"][9:]], ["opening"] * 11)
        self.assertEqual(len(diversity["lines"]), 13)
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["lineIndexes"]) for v in diversity["violations"][:2]],
            [(0, 4, 5, [0, 1, 2, 3, 4]), (1, 5, 5, [1, 2, 3, 4, 5])],
        )
        self.assertEqual(diversity["violations"][-1]["count"], 4)
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"]) for v in diversity["violations"][9:12]],
            [(1, 5, 3), (2, 6, 4), (3, 7, 5)],
        )
        self.assertEqual(
            [s["paragraphIndexes"] for s in diversity["openingStats"]],
            [[3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15], [], [14], [0, 1, 2]],
        )
        self.assertEqual(
            (lines[0]["openingAnchor"], lines[0]["openingLabel"], lines[0]["openingWord"]),
            ("other", "其他开头", "身"),
        )
        self.assertEqual(
            (lines[1]["openingAnchor"], lines[1]["openingLabel"], lines[1]["openingWord"]),
            ("character", "人物名开头", "周予"),
        )
        self.assertEqual(
            (lines[-1]["openingAnchor"], lines[-1]["openingLabel"], lines[-1]["openingWord"]),
            ("quoted", "引号开头", "“"),
        )

        # 统计与汇总：5 配比 + 2 角色 + 3 规则 + 6 语言项 + 极性组/多样性等 enabled 项。
        # v4.1（ENG-03 清理后）：word_repeat_share 由 warn 转 pass → 10 pass / 3 warn / 3 fail。
        self.assertEqual((report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]), (10, 3, 3))
        self.assertEqual(len(report["strengths"]), 4)
        self.assertTrue(2 <= len(report["strengths"]) <= 4)
        self.assertEqual(len(report["suggestions"]), 5)
        self.assertTrue(all(isinstance(s, str) and s for s in report["strengths"] + report["suggestions"]))
        # 建议文案不应出现“引号引号前”这类拼接瑕疵。
        self.assertTrue(all("引号引号" not in s for s in report["suggestions"]))
        self.assertTrue(report["summary"])
        self.assertIn("77", report["summary"])
        # v4.1（ENG-06）：summary 区分「错误/提醒」与「语言校验未通过」两个口径。
        # 4.2.0（ENG-10）：句式多样性 issues 3 → 2，提醒数 7 → 6。
        self.assertIn("6 项错误、6 项提醒（共 12 项问题）", report["summary"])
        self.assertIn("语言校验 6 项中 3 项通过、3 项未通过", report["summary"])


def sample_article() -> str:
    """示例正文（从 samples 取，避免测试里手抄 1000+ 字）。"""
    return samples.SAMPLE_ARTICLE


# ---------------------------------------------------------------------------
# 章法 v2：C1 词性占比 / C2 用词复用 / C3 欧化句式 / 非正式表达
# ---------------------------------------------------------------------------

V2_TAG_FIELD = {"emotion": "emotionTag", "action": "bodyPart", "modality": "modalityKind", "scene": "sceneKind"}


def v2_entry(word, category="emotion", sentiment="neutral", word_class="形容词", tag="喜悦"):
    """构造一条 v2 词库条目（字段与 lexicon_seed 的条目形状一致）。"""
    item = {"word": word, "category": category, "sentiment": sentiment, "wordClass": word_class}
    item[V2_TAG_FIELD[category]] = tag
    return item


V2_SENTIMENT_LEXICON = [
    # v3 起情感倾向只统计带极性的 4 类（动作/神态表情/外貌描写/场景）；
    # 这些测试词条因此放在 scene 库，并继续用旧 sentiment 字段验证兼容映射。
    v2_entry("欢喜", "scene", "positive", "形容词", "氛围基调"),
    v2_entry("悲伤", "scene", "negative", "形容词", "氛围基调"),
    v2_entry("微风", "scene", "neutral", "名词", "空间"),
]
V2_ADV_LEXICON = [
    v2_entry("飞快", "action", "neutral", "副词", "全身"),
    v2_entry("迅速", "action", "neutral", "副词", "全身"),
    v2_entry("缓缓", "action", "neutral", "副词", "全身"),
    v2_entry("轻轻", "action", "neutral", "副词", "全身"),
    v2_entry("渐渐", "modality", "neutral", "副词", "语气"),
]
V2_NEUTRAL_ROOM_LEXICON = [v2_entry("房间", "scene", "neutral", "名词", "空间")]
V2_SINGLE_LEXICON = [
    v2_entry("笑", "action", "neutral", "动词", "面部"),
    v2_entry("大笑", "action", "neutral", "动词", "面部"),
    v2_entry("微笑", "action", "neutral", "动词", "面部"),
]
V2_CROSS_LEXICON = [
    v2_entry("沉默", "action", "neutral", "动词", "面部"),
    v2_entry("沉默", "modality", "neutral", "形容词", "神态"),
]

# (pattern key, 正文, [(start, end, text), ...]) —— 偏移相对段落 text，全部在第 1 段。
V2_EURO_EACH_PATTERN = [
    (
        "long_attributive",
        "那个站在码头尽头穿着灰色长衫手里攥着一封旧信却迟迟不肯离开的年轻人终于抬起了头。",
        [(29, 36, "的年轻人终于抬")],
    ),
    ("de_chain", "她慢慢的说：“走吧。”", [(1, 4, "慢慢的")]),
    ("de_chain", "她高兴的跳了起来。", [(1, 5, "高兴的跳")]),
    ("de_chain", "她高兴的很。", [(1, 5, "高兴的很")]),
    ("de_chain", "她的书桌上的花瓶里的花是红色的。", [(0, 16, "她的书桌上的花瓶里的花是红色的。")]),
    ("de_chain", "她的的帽子。", [(1, 3, "的的")]),
    ("dang_shi", "当他推开那扇沉重的木门时，屋里一片寂静。", [(0, 12, "当他推开那扇沉重的木门时")]),
    ("dang_shi", "当他走进房间时，所有人都站了起来。", [(0, 7, "当他走进房间时")]),
    ("empty_verb", "委员会对这件事进行了调查。", [(7, 12, "进行了调查")]),
    ("zhi_yi", "他是这场风暴的幸存者之一。", [(0, 12, "他是这场风暴的幸存者之一")]),
]
V2_EURO_NEGATIVE_TEXTS = [
    "林夏站在灯塔下，雾从海面漫上来。",
    "当时他正在看书。",
    "进行曲响了起来。",
    "他的目的很明确。",
]


class EngineV2TestCase(unittest.TestCase):
    """章法 v2 报告字段：C1/C2/C3、非正式表达、prompt/markdown、旧项目兼容与确定性。"""

    def setUp(self):
        self.lexicon = samples.default_lexicon()

    # -- 测试工程构造 ---------------------------------------------------------
    def v2_base(self, article, **overrides):
        """最小工程：要素开关与规则全关、情感只启用中性、复用全关；按需浅合并覆盖。"""
        project = {
            "title": "章法 v2 测试",
            "chapterLabel": "第一章",
            "article": article,
            "characters": [],
            "toggles": {"narration": False, "action": False, "modality": False, "scene": False},
            "rules": {
                "pureDialogue": False,
                "nameTag": False,
                "attachAction": False,
                "attachAdjective": False,
                "allowInformal": False,
            },
            "sentimentRequirement": {
                "enabled": {"positive": False, "neutral": True, "negative": False},
            },
            "repetition": {"shareEnabled": False, "countEnabled": False},
            "polarityRequirement": DISABLED_POLARITY_REQUIREMENT,
            "sentenceDiversity": {"enabled": False, "windowSize": 5, "maxRepeat": 2},
        }
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(project.get(key), dict):
                project[key] = {**project[key], **value}
            else:
                project[key] = value
        return project

    def v2_report(self, article, lexicon, **overrides):
        project = self.v2_base(article, **overrides)
        return engine.analyze(project, list(lexicon), report_id="rep_v2_case", created_at="2026-01-02T03:04:05")

    def v2_euro_issues(self, report):
        return [issue for issue in report["issues"] if issue["code"].startswith("europeanized_")]

    # -- V2-A：归一化与默认值 --------------------------------------------------
    def test_v2_01_normalize_defaults_locks_and_clamps(self):
        demo = samples.build_demo_project()
        self.assertEqual(
            demo["sentimentRequirement"],
            {
                "enabled": {"positive": True, "neutral": True, "negative": True},
                "targets": {"positive": 25, "neutral": 55, "negative": 20},
            },
        )
        self.assertEqual(
            demo["repetition"],
            {"shareEnabled": True, "shareLimit": 25, "countEnabled": True, "countLimit": 10},
        )
        self.assertIs(demo["rules"]["allowInformal"], False)
        self.assertEqual(demo["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(demo["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        # normalize 幂等：再次归一不改变默认 demo。
        again = engine.normalize_project(demo)
        self.assertEqual(again["sentimentRequirement"], demo["sentimentRequirement"])
        self.assertEqual(again["repetition"], demo["repetition"])
        self.assertEqual(again["polarityRequirement"], demo["polarityRequirement"])
        self.assertEqual(again["sentenceDiversity"], demo["sentenceDiversity"])
        self.assertIs(again["rules"]["allowInformal"], False)

        legacy = {"title": "旧项目", "article": "林夏站在灯塔下。", "rules": {"pureDialogue": False}}
        normalized = engine.normalize_project(legacy)
        self.assertEqual(
            normalized["sentimentRequirement"],
            {
                "enabled": {"positive": True, "neutral": True, "negative": True},
                "targets": {"positive": 25, "neutral": 55, "negative": 20},
            },
        )
        self.assertEqual(
            normalized["repetition"],
            {"shareEnabled": True, "shareLimit": 25, "countEnabled": True, "countLimit": 10},
        )
        self.assertIs(normalized["rules"]["allowInformal"], False)
        self.assertEqual(normalized["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(normalized["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)

        def targets(enabled, target_values):
            project = {**legacy, "sentimentRequirement": {"enabled": enabled, "targets": target_values}}
            return engine.normalize_project(project)["sentimentRequirement"]

        # 中性锁定：显式关掉也强制开启；关闭的倾向 target 归 0；启用项最大余数归一 100。
        locked = targets(
            {"positive": False, "neutral": False, "negative": True},
            {"positive": 30, "neutral": 50, "negative": 20},
        )
        self.assertEqual(locked["enabled"], {"positive": False, "neutral": True, "negative": True})
        self.assertEqual(locked["targets"], {"positive": 0, "neutral": 71, "negative": 29})
        self.assertEqual(sum(locked["targets"].values()), 100)

        all_on = {"positive": True, "neutral": True, "negative": True}
        # 已是 100 的原样保留；全 0 时启用项均分 100（34/33/33、50/50、100）。
        self.assertEqual(
            targets(all_on, {"positive": 30, "neutral": 50, "negative": 20})["targets"],
            {"positive": 30, "neutral": 50, "negative": 20},
        )
        self.assertEqual(
            targets(all_on, {"positive": 0, "neutral": 0, "negative": 0})["targets"],
            {"positive": 34, "neutral": 33, "negative": 33},
        )
        self.assertEqual(
            targets(
                {"positive": True, "neutral": True, "negative": False},
                {"positive": 0, "neutral": 0, "negative": 20},
            )["targets"],
            {"positive": 50, "neutral": 50, "negative": 0},
        )
        self.assertEqual(
            targets(
                {"positive": False, "neutral": True, "negative": False},
                {"positive": 30, "neutral": 0, "negative": 20},
            )["targets"],
            {"positive": 0, "neutral": 100, "negative": 0},
        )
        # 启用但 target=0 的项保留 0 权重（不回退默认 25）。
        self.assertEqual(
            targets(all_on, {"positive": 0, "neutral": 55, "negative": 20})["targets"],
            {"positive": 0, "neutral": 73, "negative": 27},
        )
        # 余数相同按 positive→neutral→negative：1/1/1 的残差给 positive。
        self.assertEqual(
            targets(all_on, {"positive": 1, "neutral": 1, "negative": 1})["targets"],
            {"positive": 34, "neutral": 33, "negative": 33},
        )

        def repetition(value):
            return engine.normalize_project({**legacy, "repetition": value})["repetition"]

        # 上限夹取：shareLimit 5–50，countLimit 5–100。
        self.assertEqual(
            repetition({"shareEnabled": True, "shareLimit": 1, "countEnabled": True, "countLimit": 999}),
            {"shareEnabled": True, "shareLimit": 5, "countEnabled": True, "countLimit": 100},
        )
        self.assertEqual(
            repetition({"shareEnabled": True, "shareLimit": 999, "countEnabled": True, "countLimit": 1}),
            {"shareEnabled": True, "shareLimit": 50, "countEnabled": True, "countLimit": 5},
        )
        self.assertEqual(
            repetition({"shareEnabled": True, "shareLimit": 25, "countEnabled": True, "countLimit": 10}),
            {"shareEnabled": True, "shareLimit": 25, "countEnabled": True, "countLimit": 10},
        )

    # -- 默认 demo 快照（v4.1：77 / good / 10 pass 3 warn 3 fail）---------------
    def test_v2_02_default_demo_snapshot(self):
        report = engine.analyze(
            samples.build_demo_project(),
            self.lexicon,
            report_id="rep_v2_demo",
            created_at="2026-01-02T03:04:05",
        )
        self.assertEqual((report["score"], report["verdict"]), (77, "good"))
        self.assertEqual(report["verdictLabel"], "良好")
        stats = report["stats"]
        self.assertEqual((stats["pass"], stats["warn"], stats["fail"]), (10, 3, 3))
        self.assertEqual(stats["totalHits"], 106)
        self.assertEqual((stats["dialogueCount"], stats["dialogueChars"], stats["nonDialogueChars"]), (13, 582, 495))
        self.assertEqual(stats["sentiment"], {"positive": 10, "negative": 8, "neutral": 68})
        self.assertEqual(
            stats["polarity"],
            {"strong_positive": 1, "weak_positive": 9, "neutral": 68, "weak_negative": 8, "strong_negative": 0},
        )
        self.assertEqual(stats["polarityHits"], 86)
        self.assertEqual(
            stats["categoryHits"],
            {"emotion": 19, "action": 28, "expression": 28, "psyche": 1, "appearance": 2, "scene": 28, "imagery": 0},
        )

        checks = report["languageChecks"]
        self.assertEqual(
            [c["key"] for c in checks],
            [
                "sentiment_share",
                "word_repeat_share",
                "word_repeat_count",
                "europeanized",
                "polarity",
                "sentence_diversity",
            ],
        )
        self.assertEqual(
            [c["label"] for c in checks],
            ["词性占比", "单类词频占比", "单词重复次数", "欧化句式校验", "角色与场景倾向", "句式多样性"],
        )
        self.assertTrue(all(c["enabled"] for c in checks))
        self.assertEqual(
            [c["status"] for c in checks],
            ["fail", "pass", "pass", "pass", "fail", "fail"],
        )
        self.assertNotIn("informal", [c["key"] for c in checks])

        sent = report["sentimentCheck"]
        self.assertEqual((sent["status"], sent["countedHits"], sent["totalHits"]), ("fail", 86, 86))
        self.assertEqual(
            [(r["key"], r["target"], r["actual"], r["diff"], r["count"], r["status"]) for r in sent["rows"]],
            [
                ("positive", 25, 12, -13, 10, "fail"),
                ("neutral", 55, 79, 24, 68, "fail"),
                ("negative", 20, 9, -11, 8, "warn"),
            ],
        )
        # 旧三桶情感只统计带极性的 4 库（动作/神态表情/外貌描写/场景），
        # 与 stats.sentiment、stats.polarityHits 同源；与 stats.totalHits（全 7 库）不同。
        self.assertEqual(sum(stats["sentiment"].values()), stats["polarityHits"])
        self.assertEqual(stats["polarityHits"], sent["countedHits"])

        rep = report["repetition"]
        # v4.1（ENG-03）：场景库清退代词/介词后，最高单类词频占比降到 18%（声音 7/39），不再超限。
        self.assertEqual((rep["share"]["enabled"], rep["share"]["limit"], rep["share"]["status"]), (True, 25, "pass"))
        self.assertIn("未超限", rep["share"]["detail"])
        self.assertIn("最高为「神态表情·声音」18%（7/39，名词）", rep["share"]["detail"])
        self.assertNotIn("word_repeat_share", [i["code"] for i in report["issues"]])
        self.assertEqual([i for i in rep["share"]["items"] if i["over"]], [])
        self.assertEqual((rep["count"]["enabled"], rep["count"]["limit"], rep["count"]["status"]), (True, 10, "pass"))
        self.assertIn("最高为「神态表情·声音」7 次", rep["count"]["detail"])
        self.assertEqual((rep["count"]["minWordLength"], rep["count"]["overCount"]), (2, 0))

        euro = report["europeanized"]
        self.assertEqual(
            (euro["enabled"], euro["total"], euro["status"], euro["penalized"]),
            (True, 0, "pass", False),
        )
        self.assertEqual(
            [p["key"] for p in euro["patterns"]],
            ["long_attributive", "de_chain", "dang_shi", "empty_verb", "zhi_yi"],
        )
        self.assertTrue(
            all(p["count"] == 0 and p["occurrences"] == [] and p["status"] == "pass" for p in euro["patterns"])
        )
        self.assertIn("启发式", euro["methodNote"])
        self.assertIn("人工复核", euro["methodNote"])
        self.assertIn("偏移相对该段 text", euro["methodNote"])

        informal = report["informal"]
        self.assertEqual((informal["enabled"], informal["status"]), (False, "strict"))
        self.assertEqual([f["key"] for f in informal["features"]], ["modal_particles", "filler_words", "ellipsis_dash"])
        self.assertEqual([f["count"] for f in informal["features"]], [1, 1, 0])
        self.assertTrue(all(len(f["examples"]) <= 2 for f in informal["features"]))
        self.assertEqual(len(informal["suggestions"]), 4)
        self.assertIn("正式书面语", informal["note"])

        self.assertEqual(
            [(i["code"], i["severity"]) for i in report["issues"]],
            [
                ("sentiment_share", "error"),
                ("sentiment_share", "error"),
                ("polarity_character", "error"),
                ("polarity_character", "error"),
                ("polarity_scene", "error"),
                ("polarity_scene", "error"),
                ("sentiment_share", "warning"),
                ("sentence_diversity", "warning"),
                ("sentence_diversity", "warning"),
                ("name_tag", "warning"),
                ("attach_action", "warning"),
                ("attach_adjective", "warning"),
            ],
        )
        # 4.2.0（ENG-10）：9 个 pattern 窗口合并为 1 条、11 个 opening 窗口合并为 1 条；逐窗违规仍保留 20 条。
        diversity = report["sentenceDiversity"]
        self.assertEqual(
            (diversity["enabled"], diversity["status"], diversity["totalLines"], diversity["maxRepeat"]),
            (True, "fail", 13, 2),
        )
        self.assertEqual((diversity["patternCount"], len(diversity["patternViolations"]), len(diversity["openingViolations"])), (2, 9, 11))
        self.assertEqual((diversity["totalParagraphs"], diversity["personOpeningCount"], len(diversity["violations"])), (16, 12, 20))
        polarity = report["polarityCheck"]
        self.assertEqual((polarity["enabled"], polarity["status"], polarity["unattributed"]), (True, "fail", 1))
        self.assertEqual((len(polarity["characters"]), len(polarity["scenes"])), (2, 2))
        self.assertTrue(all(g["status"] == "fail" for g in polarity["characters"] + polarity["scenes"]))
        self.assertFalse(self.v2_euro_issues(report))
        self.assertEqual(report["meta"]["version"], "4.5.0")

    # -- C1 词性占比 ------------------------------------------------------------
    def test_v2_03_sentiment_three_states(self):
        lexicon = V2_SENTIMENT_LEXICON
        all_on = {"enabled": {"positive": True, "neutral": True, "negative": True}}

        def article(p, n, g):
            return "，".join(["欢喜"] * p + ["微风"] * n + ["悲伤"] * g) + "。"

        # 通过：3/6/2 = 11 次，实测 27/55/18，偏差 +2/0/-2。
        report = self.v2_report(article(3, 6, 2), lexicon, sentimentRequirement=all_on)
        sent = report["sentimentCheck"]
        self.assertEqual(sent["status"], "pass")
        self.assertEqual((sent["countedHits"], sent["totalHits"]), (11, 11))
        self.assertEqual(
            [(r["key"], r["target"], r["actual"], r["diff"], r["count"], r["status"], r["inside"]) for r in sent["rows"]],
            [
                ("positive", 25, 27, 2, 3, "pass", True),
                ("neutral", 55, 55, 0, 6, "pass", True),
                ("negative", 20, 18, -2, 2, "pass", True),
            ],
        )
        self.assertIn("正面词 目标 25% / 实测 27%", sent["detail"])
        self.assertFalse([i for i in report["issues"] if i["code"] == "sentiment_share"])
        self.assertEqual((report["languageChecks"][0]["key"], report["languageChecks"][0]["status"]), ("sentiment_share", "pass"))

        # 提醒：3/5/1 = 9 次 -> 33/56/11；正面 +8pp 提醒、中性 +1pp 通过、负面 -9pp 提醒。
        report = self.v2_report(article(3, 5, 1), lexicon, sentimentRequirement=all_on)
        sent = report["sentimentCheck"]
        self.assertEqual(sent["status"], "warn")
        self.assertEqual(
            [(r["target"], r["actual"], r["diff"], r["count"], r["status"], r["inside"]) for r in sent["rows"]],
            [
                (25, 33, 8, 3, "warn", False),
                (55, 56, 1, 5, "pass", True),
                (20, 11, -9, 1, "warn", False),
            ],
        )
        issues = [i for i in report["issues"] if i["code"] == "sentiment_share"]
        self.assertEqual([i["severity"] for i in issues], ["warning", "warning"])
        self.assertEqual(
            [i["title"] for i in issues],
            ["词性占比偏离：正面词 33%（目标 25%）", "词性占比偏离：负面词 11%（目标 20%）"],
        )
        self.assertIn("允差 ±5pp", issues[0]["detail"])
        self.assertEqual(report["languageChecks"][0]["status"], "warn")

        # 未通过：5/1/0 = 6 次 -> 83/17/0；三项偏差 58/-38/-20 均 >12pp。
        report = self.v2_report(article(5, 1, 0), lexicon, sentimentRequirement=all_on)
        sent = report["sentimentCheck"]
        self.assertEqual(sent["status"], "fail")
        self.assertEqual(
            [(r["target"], r["actual"], r["diff"], r["count"], r["status"]) for r in sent["rows"]],
            [
                (25, 83, 58, 5, "fail"),
                (55, 17, -38, 1, "fail"),
                (20, 0, -20, 0, "fail"),
            ],
        )
        issues = [i for i in report["issues"] if i["code"] == "sentiment_share"]
        self.assertEqual([i["severity"] for i in issues], ["error", "error", "error"])
        self.assertEqual(report["languageChecks"][0]["status"], "fail")
        self.assertIn("未检出负面词", issues[2]["detail"])

    def test_v2_04_sentiment_disabled_neutral_lock_and_zero_hits(self):
        lexicon = V2_SENTIMENT_LEXICON
        # 只启用中性：正/负命中不计入占比，但保留 count 与原命中统计。
        report = self.v2_report(
            "欢喜，欢喜，微风，悲伤。",
            lexicon,
            sentimentRequirement={"enabled": {"positive": False, "neutral": True, "negative": False}},
        )
        sent = report["sentimentCheck"]
        self.assertEqual((sent["countedHits"], sent["totalHits"]), (1, 4))
        self.assertEqual(sent["status"], "pass")
        self.assertEqual(
            [
                (r["key"], r["enabled"], r["target"], r["actual"], r["diff"], r["count"], r["status"], r["note"])
                for r in sent["rows"]
            ],
            [
                ("positive", False, 0, 0, 0, 2, "pass", "未启用 · 命中 2 次"),
                ("neutral", True, 100, 100, 0, 1, "pass", "命中 1 次 · 占已启用命中 100%"),
                ("negative", False, 0, 0, 0, 1, "pass", "未启用 · 命中 1 次"),
            ],
        )
        self.assertIn("中性词 目标 100% / 实测 100%", sent["detail"])
        self.assertNotIn("正面词", sent["detail"])
        self.assertFalse([i for i in report["issues"] if i["code"] == "sentiment_share"])

        # 关闭正负后即使它们 0 命中也不生成问题；中性锁定由 normalize 保证。
        report = self.v2_report(
            "微风，微风。",
            lexicon,
            sentimentRequirement={
                "enabled": {"positive": False, "neutral": False, "negative": False},
                "targets": {"positive": 30, "neutral": 30, "negative": 40},
            },
        )
        sent = report["sentimentCheck"]
        self.assertEqual([r["enabled"] for r in sent["rows"]], [False, True, False])
        self.assertEqual([r["target"] for r in sent["rows"]], [0, 100, 0])
        self.assertEqual(sent["status"], "pass")
        self.assertFalse([i for i in report["issues"] if i["code"] == "sentiment_share"])

        # 0 命中容错：占比按 0 计，目标 >0 的启用倾向判未通过；不抛异常。
        report = self.v2_report("林夏站在灯塔下，雾从海面漫上来。", [])
        sent = report["sentimentCheck"]
        self.assertEqual((sent["countedHits"], sent["totalHits"]), (0, 0))
        self.assertEqual(sent["status"], "fail")
        row = sent["rows"][1]
        self.assertEqual(
            (row["key"], row["target"], row["actual"], row["diff"], row["count"], row["status"]),
            ("neutral", 100, 0, -100, 0, "fail"),
        )
        self.assertEqual(row["note"], "命中 0 次 · 暂无已启用命中（目标 100%）")
        self.assertIn("全文暂无词库命中，占比按 0 计。", sent["detail"])
        issues = [i for i in report["issues"] if i["code"] == "sentiment_share"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "error")
        self.assertEqual(report["languageChecks"][0]["status"], "fail")

    # -- C2 用词复用：单类词频占比 ---------------------------------------------
    def test_v2_05_repetition_share(self):
        lexicon = V2_ADV_LEXICON
        article = "飞快，飞快，飞快，飞快，飞快，飞快，飞快，迅速，渐渐，缓缓，轻轻。"
        report = self.v2_report(article, lexicon, repetition={"shareEnabled": True, "shareLimit": 25})
        rep = report["repetition"]
        share = rep["share"]
        self.assertEqual((share["enabled"], share["limit"], share["status"]), (True, 25, "warn"))
        self.assertEqual(
            [
                (i["word"], i["category"], i["wordClass"], i["count"], i["categoryHits"], i["share"], i["over"])
                for i in share["items"]
            ],
            [
                ("飞快", "action", "副词", 7, 11, 64, True),
                ("迅速", "action", "副词", 1, 11, 9, False),
                ("渐渐", "expression", "副词", 1, 11, 9, False),
                ("缓缓", "action", "副词", 1, 11, 9, False),
                ("轻轻", "action", "副词", 1, 11, 9, False),
            ],
        )
        self.assertEqual(
            [(s["wordClass"], s["totalHits"], s["evaluated"]) for s in share["scopes"]],
            [
                ("动词", 0, False),
                ("形容词", 0, False),
                ("副词", 11, True),
                ("名词", 0, False),
                ("量词", 0, False),
                ("代词", 0, False),
                ("介词/方位词", 0, False),
                ("拟声词", 0, False),
            ],
        )
        self.assertEqual(share["detail"], "单类词频占比上限 25%：最高为「动作·飞快」64%（7/11，副词），共 1 项超限。")
        over_item = share["items"][0]
        self.assertEqual(over_item["alternatives"], ["缓缓", "轻轻", "迅速", "渐渐"])
        self.assertNotIn("飞快", over_item["alternatives"])
        self.assertTrue(all(i["alternatives"] == [] for i in share["items"][1:] if not i["over"]))
        # 占比按词性归类归一：副词 11 次命中，7+1+1+1+1=11，百分比合计 100。
        self.assertEqual(sum(i["share"] for i in share["items"]), 100)
        self.assertEqual(sum(i["count"] for i in share["items"]), 11)

        issues = [i for i in report["issues"] if i["code"] == "word_repeat_share"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "warning")
        self.assertEqual(issues[0]["title"], "用词复用：单类词频占比超限「飞快」64%（上限 25%）")
        self.assertIn("本类 11 次命中中占 64%（7 次）", issues[0]["detail"])
        self.assertIn("25%", issues[0]["detail"])
        self.assertEqual(
            [(c["key"], c["status"]) for c in report["languageChecks"]],
            [
                ("sentiment_share", "pass"),
                ("word_repeat_share", "warn"),
                ("word_repeat_count", "pass"),
                ("europeanized", "pass"),
                ("polarity", "pass"),
                ("sentence_diversity", "pass"),
            ],
        )

        # 占比恰等于上限（50 == 50）不算超限；无问题、通过。
        report = self.v2_report(
            "飞快，飞快，飞快，飞快，飞快，迅速，迅速，迅速，迅速，迅速。",
            lexicon,
            repetition={"shareEnabled": True, "shareLimit": 50},
        )
        share = report["repetition"]["share"]
        self.assertEqual([(i["word"], i["share"], i["over"]) for i in share["items"]], [("飞快", 50, False), ("迅速", 50, False)])
        self.assertEqual((share["status"], share["limit"]), ("pass", 50))
        self.assertIn("未超限", share["detail"])
        self.assertFalse([i for i in report["issues"] if i["code"] == "word_repeat_share"])
        self.assertEqual(report["languageChecks"][1]["status"], "pass")

        # 词性类别命中 <4 次不触发评估：3 次副词命中 -> items 为空、通过。
        report = self.v2_report(
            "飞快，飞快，迅速。",
            lexicon,
            repetition={"shareEnabled": True, "shareLimit": 25},
        )
        share = report["repetition"]["share"]
        self.assertEqual((share["status"], share["items"]), ("pass", []))
        self.assertEqual({s["wordClass"]: (s["totalHits"], s["evaluated"]) for s in share["scopes"]}["副词"], (3, False))
        self.assertIn("各类命中均不足 4 次，未触发", share["detail"])
        self.assertIn("副词 3 次", share["detail"])
        self.assertFalse([i for i in report["issues"] if i["code"] == "word_repeat_share"])
        self.assertEqual(report["languageChecks"][1]["status"], "pass")

        # 排序（超限优先 → 占比降序 → 次数降序 → 首次出现序）与最大余数取整（33/27/20/13/7）。
        report = self.v2_report(
            "飞快，飞快，飞快，飞快，飞快，迅速，迅速，迅速，迅速，渐渐，渐渐，渐渐，缓缓，缓缓，轻轻。",
            lexicon,
            repetition={"shareEnabled": True, "shareLimit": 20},
        )
        share = report["repetition"]["share"]
        self.assertEqual(
            [(i["word"], i["share"], i["over"]) for i in share["items"]],
            [("飞快", 33, True), ("迅速", 27, True), ("渐渐", 20, False), ("缓缓", 13, False), ("轻轻", 7, False)],
        )
        self.assertEqual(sum(i["share"] for i in share["items"]), 100)
        self.assertEqual([i["over"] for i in share["items"]], [True, True, False, False, False])
        self.assertEqual(len([i for i in report["issues"] if i["code"] == "word_repeat_share"]), 2)

        # 关闭占比检查：即使原会超限也不生成问题；languageChecks 仍保留该项但 enabled=false。
        report = self.v2_report(article, lexicon, repetition={"shareEnabled": False, "shareLimit": 25})
        share = report["repetition"]["share"]
        self.assertEqual((share["enabled"], share["status"]), (False, "pass"))
        self.assertIn("未启用", share["detail"])
        self.assertFalse([i for i in report["issues"] if i["code"] == "word_repeat_share"])
        self.assertFalse([i for i in report["issues"] if i["code"] == "word_repeat_count"])
        checks = {c["key"]: c for c in report["languageChecks"]}
        self.assertEqual((checks["word_repeat_share"]["enabled"], checks["word_repeat_share"]["status"]), (False, "pass"))
        self.assertEqual((checks["word_repeat_count"]["enabled"], checks["word_repeat_count"]["status"]), (False, "pass"))

    # -- C2 用词复用：单词重复次数 ---------------------------------------------
    def test_v2_06_repetition_count(self):
        lexicon = V2_ADV_LEXICON
        text5 = "，".join(["飞快"] * 5) + "。"
        # 恰等于上限（5 == 5）不算超限。
        report = self.v2_report(text5, lexicon, repetition={"countEnabled": True, "countLimit": 5})
        count = report["repetition"]["count"]
        self.assertEqual((count["enabled"], count["limit"], count["status"], count["overCount"]), (True, 5, "pass", 0))
        self.assertEqual([(i["word"], i["category"], i["wordClass"], i["count"], i["over"]) for i in count["items"]], [("飞快", "action", "副词", 5, False)])
        self.assertEqual(count["items"][0]["alternatives"], [])
        self.assertEqual(count["detail"], "单词重复次数上限 5 次：最高为「动作·飞快」5 次，未超限。")
        self.assertFalse([i for i in report["issues"] if i["code"].startswith("word_repeat_")])
        self.assertEqual(report["languageChecks"][2]["key"], "word_repeat_count")
        self.assertEqual(report["languageChecks"][2]["status"], "pass")

        # 6 > 5：超限、warning、alternatives 非空且不含自身。
        report = self.v2_report("，".join(["飞快"] * 6) + "。", lexicon, repetition={"countEnabled": True, "countLimit": 5})
        count = report["repetition"]["count"]
        self.assertEqual((count["status"], count["overCount"]), ("warn", 1))
        item = count["items"][0]
        self.assertEqual((item["word"], item["count"], item["over"]), ("飞快", 6, True))
        self.assertTrue(item["alternatives"])
        self.assertNotIn("飞快", item["alternatives"])
        self.assertEqual(len(item["alternatives"]), len(set(item["alternatives"])))
        self.assertIn("共 1 个词条超限", count["detail"])
        issues = [i for i in report["issues"] if i["code"] == "word_repeat_count"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "warning")
        self.assertEqual(issues[0]["title"], "用词复用：单词重复次数超限「飞快」6 次（上限 5 次）")
        self.assertEqual(
            [(c["key"], c["status"]) for c in report["languageChecks"]],
            [
                ("sentiment_share", "pass"),
                ("word_repeat_share", "pass"),
                ("word_repeat_count", "warn"),
                ("europeanized", "pass"),
                ("polarity", "pass"),
                ("sentence_diversity", "pass"),
            ],
        )
        self.assertEqual(report["repetition"]["share"]["status"], "pass")
        self.assertEqual(report["repetition"]["count"]["minWordLength"], 2)

        # 上限边界 100：100 次通过、101 次超限（同时验证上限 5–100 不因夹取而误伤 100）。
        report = self.v2_report("，".join(["飞快"] * 100) + "。", lexicon, repetition={"countEnabled": True, "countLimit": 100})
        count = report["repetition"]["count"]
        self.assertEqual((count["status"], count["overCount"], count["items"][0]["over"]), ("pass", 0, False))
        self.assertFalse([i for i in report["issues"] if i["code"] == "word_repeat_count"])
        report = self.v2_report("，".join(["飞快"] * 101) + "。", lexicon, repetition={"countEnabled": True, "countLimit": 100})
        count = report["repetition"]["count"]
        self.assertEqual((count["status"], count["overCount"], count["items"][0]["count"], count["items"][0]["over"]), ("warn", 1, 101, True))
        self.assertEqual(len([i for i in report["issues"] if i["code"] == "word_repeat_count"]), 1)

        # 关闭次数检查：不生成问题；languageChecks 保留该项但 enabled=false。
        report = self.v2_report("，".join(["飞快"] * 6) + "。", lexicon, repetition={"countEnabled": False, "countLimit": 5})
        count = report["repetition"]["count"]
        self.assertEqual((count["enabled"], count["status"]), (False, "pass"))
        self.assertIn("未启用", count["detail"])
        self.assertFalse([i for i in report["issues"] if i["code"].startswith("word_repeat_")])
        checks = {c["key"]: c for c in report["languageChecks"]}
        self.assertEqual((checks["word_repeat_count"]["enabled"], checks["word_repeat_count"]["status"]), (False, "pass"))
        self.assertEqual(len(report["languageChecks"]), 6)

    def test_v2_07_single_char_boundary_and_count_order(self):
        # 单字只在两侧（若存在）均为非汉字/边界时命中；len==1 不进入复用统计。
        report = self.v2_report(
            "笑，笑，笑，笑，笑，大笑。",
            V2_SINGLE_LEXICON,
            repetition={"countEnabled": True, "countLimit": 1},
        )
        count = report["repetition"]["count"]
        self.assertEqual(report["stats"]["totalHits"], 6)
        self.assertEqual([(i["word"], i["count"], i["over"]) for i in count["items"]], [("大笑", 1, False)])
        self.assertEqual(count["overCount"], 0)
        self.assertIn("最高为「动作·大笑」1 次", count["detail"])
        for text, expected in (("他笑话别人。", 0), ("他笑了。", 0), ("笑，他笑了。", 1)):
            with self.subTest(text=text):
                report = self.v2_report(text, V2_SINGLE_LEXICON, repetition={"countEnabled": True})
                self.assertEqual(report["stats"]["totalHits"], expected)
                if expected == 0:
                    self.assertEqual(report["repetition"]["count"]["items"], [])
                else:
                    self.assertEqual([i["word"] for i in report["repetition"]["count"]["items"]], [])

        # 次数项排序：超限优先 → 次数降序 → 首次出现序；同词跨类别分别呈现（不合并）。
        report = self.v2_report(
            "迅速，迅速，迅速，迅速，迅速，迅速，飞快，飞快，飞快，飞快，飞快，飞快，缓缓，缓缓，轻轻，渐渐。",
            V2_ADV_LEXICON,
            repetition={"countEnabled": True, "countLimit": 5},
        )
        count = report["repetition"]["count"]
        self.assertEqual(
            [(i["word"], i["category"], i["count"], i["over"]) for i in count["items"]],
            [
                ("迅速", "action", 6, True),
                ("飞快", "action", 6, True),
                ("缓缓", "action", 2, False),
                ("轻轻", "action", 1, False),
                ("渐渐", "expression", 1, False),
            ],
        )
        self.assertEqual(count["overCount"], 2)

        report = self.v2_report(
            "，".join(["沉默"] * 6) + "。",
            V2_CROSS_LEXICON,
            repetition={"shareEnabled": True, "shareLimit": 25, "countEnabled": True, "countLimit": 5},
        )
        rep = report["repetition"]
        self.assertEqual(report["stats"]["totalHits"], 12)
        self.assertEqual(
            [(i["word"], i["category"], i["wordClass"], i["count"], i["categoryHits"], i["share"], i["over"]) for i in rep["share"]["items"]],
            [
                ("沉默", "action", "动词", 6, 6, 100, True),
                ("沉默", "expression", "形容词", 6, 6, 100, True),
            ],
        )
        self.assertEqual(
            [(i["word"], i["category"], i["wordClass"], i["count"], i["over"]) for i in rep["count"]["items"]],
            [
                ("沉默", "action", "动词", 6, True),
                ("沉默", "expression", "形容词", 6, True),
            ],
        )
        self.assertEqual(rep["count"]["overCount"], 2)
        issues = [i for i in report["issues"] if i["code"].startswith("word_repeat_")]
        self.assertEqual(
            [(i["code"], i["severity"]) for i in issues],
            [
                ("word_repeat_share", "warning"),
                ("word_repeat_share", "warning"),
                ("word_repeat_count", "warning"),
                ("word_repeat_count", "warning"),
            ],
        )
        # 同词跨类别的 issue id 必须唯一；alternatives 不含自身。
        self.assertEqual(len({i["id"] for i in issues}), 4)
        for item in rep["share"]["items"] + rep["count"]["items"]:
            self.assertNotIn("沉默", item["alternatives"])

    # -- C3 欧化句式 ------------------------------------------------------------
    def test_v2_08_europeanized_patterns_positive_and_negative(self):
        # 4.1.0（ENG-02/04）：高置信度四类（长定语 / 的·地·得 / 万能动词 / ……之一）命中 1–4 处仍是提醒（warn）；
        # 「当……时」降为低置信度提示（info）：只提示、不计分、不判 fail，语言校验记 pass。
        for key, article, expected in V2_EURO_EACH_PATTERN:
            low = key == "dang_shi"
            with self.subTest(pattern=key, article=article):
                report = self.v2_report(article, [])
                euro = report["europeanized"]
                self.assertEqual(
                    (euro["enabled"], euro["total"], euro["highTotal"], euro["lowTotal"], euro["status"], euro["penalized"]),
                    (True, 1, 0 if low else 1, 1 if low else 0, "pass" if low else "warn", not low),
                )
                pattern = next(p for p in euro["patterns"] if p["key"] == key)
                self.assertEqual(pattern["confidence"], "low" if low else "high")
                self.assertEqual((pattern["status"], pattern["highCount"], pattern["lowCount"]), ("pass" if low else "warn", 0 if low else 1, 1 if low else 0))
                self.assertEqual(pattern["count"], 1)
                self.assertEqual(
                    [(o["start"], o["end"], o["text"]) for o in pattern["occurrences"]],
                    expected,
                )
                for occ in pattern["occurrences"]:
                    self.assertEqual(article[occ["start"]:occ["end"]], occ["text"])
                    self.assertEqual(occ["paragraphIndex"], 0)
                    self.assertEqual(occ["confidence"], "low" if low else "high")
                self.assertTrue(pattern["note"] if "note" in pattern else True)
                self.assertIn("启发式", euro["methodNote"])
                self.assertIn("人工复核", euro["methodNote"])
                self.assertIn("偏移相对该段 text", euro["methodNote"])

                issues = self.v2_euro_issues(report)
                self.assertEqual([i["code"] for i in issues], [f"europeanized_{key}"])
                issue = issues[0]
                if low:
                    self.assertEqual(issue["severity"], "info")
                    self.assertEqual(issue["title"], f"欧化风格提示（低置信度）：{pattern['label']}（1 处）")
                    self.assertIn("低置信度提示（1 处）：仅提示、不计分", issue["detail"])
                else:
                    self.assertEqual(issue["severity"], "warning")
                    self.assertEqual(issue["title"], f"欧化句式：{pattern['label']}（1 处）")
                    self.assertIn("≥5 处判未通过（fail）", issue["detail"])
                self.assertEqual(issue["excerpt"], expected[0][2])
                self.assertEqual((issue["paragraphIndex"], issue["start"], issue["end"]), (0, expected[0][0], expected[0][1]))
                self.assertEqual(issue["suggestion"], pattern["suggestion"])
                self.assertIn("共检出 1 处", issue["detail"])
                self.assertIn(f"「{expected[0][2]}」", issue["detail"])
                lc = next(c for c in report["languageChecks"] if c["key"] == "europeanized")
                self.assertEqual(lc["status"], "pass" if low else "warn")

        # 普通文本：五类均 0 命中，无欧化问题。
        for text in V2_EURO_NEGATIVE_TEXTS:
            with self.subTest(negative=text):
                report = self.v2_report(text, [])
                euro = report["europeanized"]
                self.assertEqual((euro["total"], euro["highTotal"], euro["lowTotal"], euro["status"], euro["penalized"]), (0, 0, 0, "pass", False))
                self.assertTrue(all(p["count"] == 0 and p["occurrences"] == [] and p["status"] == "pass" for p in euro["patterns"]))
                self.assertIn("未检出五类欧化句式", euro["detail"])
                self.assertFalse(self.v2_euro_issues(report))

        # 同段多处：count 累计、occurrences 全部列出、issue 取首条坐标、excerpt 为首句。
        # 4.1.0 起两处「当……时」都只是低置信度提示：total 2、highTotal 0、校验 pass、不计分。
        article = "当他推开那扇沉重的木门时，屋里一片寂静。当他走进房间时，所有人都站了起来。"
        report = self.v2_report(article, [])
        euro = report["europeanized"]
        self.assertEqual((euro["total"], euro["highTotal"], euro["lowTotal"]), (2, 0, 2))
        self.assertEqual((euro["status"], euro["penalized"]), ("pass", False))
        pattern = next(p for p in euro["patterns"] if p["key"] == "dang_shi")
        self.assertEqual((pattern["status"], pattern["confidence"]), ("pass", "low"))
        self.assertEqual([o["text"] for o in pattern["occurrences"]], ["当他推开那扇沉重的木门时", "当他走进房间时"])
        second_start = article.index("当他走进房间时")
        self.assertEqual([(o["start"], o["end"]) for o in pattern["occurrences"]], [(0, 12), (second_start, second_start + 7)])
        for occ in pattern["occurrences"]:
            self.assertEqual(article[occ["start"]:occ["end"]], occ["text"])
        issue = self.v2_euro_issues(report)[0]
        self.assertEqual(issue["severity"], "info")
        self.assertEqual(issue["title"], "欧化风格提示（低置信度）：当……时（2 处）")
        self.assertIn("共检出 2 处", issue["detail"])
        self.assertEqual((issue["excerpt"], issue["paragraphIndex"], issue["start"], issue["end"]), ("当他推开那扇沉重的木门时", 0, 0, 12))

        # 段落偏移：occurrence / issue 用段内偏移和段落序号。
        report = self.v2_report("林夏站在灯塔下。\n\n当他走进房间时，所有人都站了起来。", [])
        pattern = next(p for p in report["europeanized"]["patterns"] if p["key"] == "dang_shi")
        occ = pattern["occurrences"][0]
        self.assertEqual((occ["paragraphIndex"], occ["start"], occ["end"], occ["text"]), (1, 0, 7, "当他走进房间时"))
        issue = self.v2_euro_issues(report)[0]
        self.assertEqual(issue["severity"], "info")
        self.assertEqual((issue["paragraphIndex"], issue["start"], issue["end"], issue["excerpt"]), (1, 0, 7, "当他走进房间时"))

    def test_v2_09_europeanized_informal_downgrade_and_scoring(self):
        lexicon = V2_NEUTRAL_ROOM_LEXICON
        one = "林夏说：“当他走进房间时，房间里一片寂静。”"
        five = (
            "林夏说：“当他走进房间时，他坐下了。当他离开房间时，他停住了。当房间的灯亮起时，他笑了。"
            "当房间安静下来时，灯灭了。当房间的门被推开时，他走了。”"
        )
        high = "林夏说：“当他走进房间时，她慢慢的说，走吧。”"  # 1 处高置信度（de_chain）+ 1 处低置信度（dang_shi）
        # 4.1.0（ENG-02/04）：低置信度「当……时」无论 1 处还是 5 处，都只作 info 提示、不判 fail、不计分；
        # 高置信度保留原判定线：1–4 处 warn、≥5 处 fail；allowInformal 只改变提示的展示方式
        # （issue 的 warning → info 与文案），不改变 status、score、penalized，不再让规则在 fail/pass 间翻转。
        # v3 起 polarity / sentence_diversity 在 v2_base 中禁用，只保留 4 项启用的语言校验。
        base_checks = [("sentiment_share", "pass"), ("word_repeat_share", "pass"), ("word_repeat_count", "pass")]
        for article, expected_total in ((one, 1), (five, 5)):
            for allow in (False, True):
                with self.subTest(article=article[:8], allow=allow):
                    report = self.v2_report(article, lexicon, rules={"allowInformal": allow})
                    euro = report["europeanized"]
                    self.assertEqual((euro["total"], euro["highTotal"], euro["lowTotal"]), (expected_total, 0, expected_total))
                    self.assertEqual((euro["status"], euro["penalized"]), ("pass", False))
                    self.assertEqual(report["score"], 100)
                    self.assertEqual(report["verdict"], "excellent")
                    stats = report["stats"]
                    self.assertEqual((stats["pass"], stats["warn"], stats["fail"]), (3, 0, 0))
                    checks = report["languageChecks"]
                    self.assertEqual(
                        [(c["key"], c["status"]) for c in checks],
                        base_checks + [("europeanized", "pass"), ("polarity", "pass"), ("sentence_diversity", "pass")],
                    )
                    self.assertEqual([c["enabled"] for c in checks], [True, False, False, True, False, False])
                    issues = report["issues"]
                    self.assertEqual([(i["code"], i["severity"]) for i in issues], [("europeanized_dang_shi", "info")])
                    self.assertIn("低置信度", issues[0]["title"])
                    self.assertIn(f"（{expected_total} 处）", issues[0]["title"])
                    self.assertIn(f"共检出 {expected_total} 处", issues[0]["detail"])
                    self.assertIn("仅提示、不计分", issues[0]["detail"])
                    self.assertEqual(issues[0]["excerpt"], "当他走进房间时")
                    self.assertEqual((issues[0]["paragraphIndex"], issues[0]["start"], issues[0]["end"]), (0, 5, 12))
                    self.assertEqual(len(next(p for p in euro["patterns"] if p["key"] == "dang_shi")["occurrences"]), expected_total)
                    if allow:
                        self.assertIn("已允许非正式表达", euro["detail"])
                        self.assertIn("不改变校验结论", issues[0]["detail"])
                    else:
                        self.assertNotIn("已允许非正式表达", euro["detail"])

        # 高置信度命中 1 处记 warn（提醒）；allowInformal 只把 issue 的 warning 降为 info，
        # 语言校验状态与得分不随之改变（strict 与 allowed 同分）。
        strict = self.v2_report(high, lexicon, rules={"allowInformal": False})
        allowed = self.v2_report(high, lexicon, rules={"allowInformal": True})
        for report, allow in ((strict, False), (allowed, True)):
            with self.subTest(high=True, allow=allow):
                euro = report["europeanized"]
                self.assertEqual((euro["total"], euro["highTotal"], euro["lowTotal"]), (2, 1, 1))
                self.assertEqual((euro["status"], euro["penalized"]), ("warn", True))
                self.assertEqual(report["score"], 95)
                self.assertEqual((report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]), (2, 1, 0))
                checks = report["languageChecks"]
                self.assertEqual(
                    [(c["key"], c["status"]) for c in checks],
                    base_checks + [("europeanized", "warn"), ("polarity", "pass"), ("sentence_diversity", "pass")],
                )
                issues = report["issues"]
                self.assertEqual(
                    [(i["code"], i["severity"]) for i in issues],
                    [("europeanized_de_chain", "info" if allow else "warning"), ("europeanized_dang_shi", "info")],
                )
                if allow:
                    self.assertIn("已允许非正式表达", issues[0]["detail"])
                    self.assertIn("已允许非正式表达", euro["detail"])
                    self.assertIn("不改变校验结论", issues[0]["detail"])
                else:
                    self.assertIn("≥5 处判未通过（fail）", issues[0]["detail"])
        self.assertEqual(strict["score"], allowed["score"])
        self.assertEqual(strict["europeanized"]["status"], allowed["europeanized"]["status"])

        # 4.1.0 保持原判定线：高置信度合计 1–4 处 → warn；≥5 处 → fail（未通过、语言维度 0 分）。
        # 低置信度「当……时」不参与 fail 判定：上方的 five（5 处低置信度）仍 pass / 100 分。
        five_high = (
            "林夏说：“她开心的笑了起来。他跑的上气不接下气。我们进行了分析。这是最优秀的员工之一。"
            "那个站在码头尽头一直望着远方的年轻人终于抬起了头。”"
        )
        for allow in (False, True):
            with self.subTest(highTotal=5, allow=allow):
                report = self.v2_report(five_high, lexicon, rules={"allowInformal": allow})
                euro = report["europeanized"]
                self.assertEqual((euro["total"], euro["highTotal"], euro["lowTotal"]), (5, 5, 0))
                self.assertEqual((euro["status"], euro["penalized"]), ("fail", True))
                self.assertEqual(report["score"], 78)
                self.assertEqual(
                    (report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]), (1, 0, 2)
                )
                checks = report["languageChecks"]
                self.assertEqual(
                    [(c["key"], c["status"]) for c in checks],
                    [
                        ("sentiment_share", "fail"),
                        ("word_repeat_share", "pass"),
                        ("word_repeat_count", "pass"),
                        ("europeanized", "fail"),
                        ("polarity", "pass"),
                        ("sentence_diversity", "pass"),
                    ],
                )
                self.assertIn("高置信度命中 5 处及以上，本次校验记未通过", euro["detail"])
                issues = report["issues"]
                self.assertEqual(
                    [(i["code"], i["severity"]) for i in issues],
                    [
                        ("sentiment_share", "error"),
                        ("europeanized_long_attributive", "info" if allow else "warning"),
                        ("europeanized_de_chain", "info" if allow else "warning"),
                        ("europeanized_empty_verb", "info" if allow else "warning"),
                        ("europeanized_zhi_yi", "info" if allow else "warning"),
                    ],
                )
                for issue in issues[1:]:
                    if allow:
                        self.assertIn("高置信度问题降为提示展示", issue["detail"])
                        self.assertIn("不改变校验结论", issue["detail"])
                    else:
                        self.assertIn("高置信度命中合计 1–4 处计提醒（warn）、≥5 处判未通过（fail）", issue["detail"])
                if allow:
                    self.assertIn("已允许非正式表达", euro["detail"])
                    self.assertIn("不改变校验结论", euro["detail"])

        # 高置信度 5 处 + 低置信度 1 处：total 6、highTotal 5、lowTotal 1 → 仍判 fail；
        # 低置信度只作提示、不参与 fail 判定，也不把 fail 冲掉。
        mixed = high + "她开心的笑了起来。他跑的上气不接下气。我们进行了分析。这是最优秀的员工之一。"
        report = self.v2_report(mixed, lexicon)
        euro = report["europeanized"]
        self.assertEqual((euro["total"], euro["highTotal"], euro["lowTotal"]), (6, 5, 1))
        self.assertEqual((euro["status"], euro["penalized"]), ("fail", True))
        self.assertEqual(next(c for c in report["languageChecks"] if c["key"] == "europeanized")["status"], "fail")
        self.assertIn("高置信度命中 5 处及以上，本次校验记未通过", euro["detail"])
        self.assertIn("其中低置信度提示 1 处，仅提示、不计分", euro["detail"])

    # -- 非正式表达 ------------------------------------------------------------
    def test_v2_10_informal_and_rules_allow_informal(self):
        lexicon = V2_NEUTRAL_ROOM_LEXICON
        # 默认 strict：不启用、仅风格提示；features 始终有 3 项。
        report = self.v2_report("嗯，回来了。", lexicon)
        informal = report["informal"]
        self.assertEqual((informal["enabled"], informal["status"]), (False, "strict"))
        self.assertIn("正式书面语", informal["note"])
        self.assertEqual(
            [(f["key"], f["label"], f["count"]) for f in informal["features"]],
            [("modal_particles", "语气词 / 句末助词", 1), ("filler_words", "口头禅 / 填充语", 0), ("ellipsis_dash", "省略号 / 破折号", 0)],
        )
        self.assertEqual(informal["features"][0]["examples"], ["嗯，回来了。"])
        self.assertEqual(informal["features"][1]["examples"], [])
        self.assertEqual(len(informal["suggestions"]), 4)
        self.assertTrue(all(isinstance(s, str) and s for s in informal["suggestions"]))
        self.assertNotIn("informal", [c["key"] for c in report["languageChecks"]])
        self.assertFalse([i for i in report["issues"] if "informal" in i["code"]])

        # 允许非正式表达：enabled=true / allowed，说明切换口径，仍列出建议。
        report_allowed = self.v2_report("嗯，回来了。", lexicon, rules={"allowInformal": True})
        info_allowed = report_allowed["informal"]
        self.assertEqual((info_allowed["enabled"], info_allowed["status"]), (True, "allowed"))
        self.assertIn("已允许非正式表达", info_allowed["note"])
        self.assertIn("硬性设置仍照常检查", info_allowed["note"])
        self.assertEqual(len(info_allowed["suggestions"]), 4)
        self.assertEqual([f["count"] for f in info_allowed["features"]], [1, 0, 0])
        self.assertNotIn("informal", [c["key"] for c in report_allowed["languageChecks"]])
        # 非正式表达本身不直接计分：同一文本开/关 allowInformal 分数与 issues 相同（无欧化命中时）。
        self.assertEqual(report["score"], report_allowed["score"])
        self.assertEqual([i["code"] for i in report["issues"]], [i["code"] for i in report_allowed["issues"]])

        # 普通正式文本：三类计数均为 0、示例为空。
        report = self.v2_report("这是正式文本，没有任何口语。", lexicon)
        self.assertEqual([f["count"] for f in report["informal"]["features"]], [0, 0, 0])
        self.assertTrue(all(f["examples"] == [] for f in report["informal"]["features"]))

        # 语气词 / 口头禅 / 省略号与破折号：计数与示例（每类 ≤2 条）非空。
        text = "然后，其实那个……就这样吧——对吧？"
        report = self.v2_report(text, lexicon)
        features = {f["key"]: f for f in report["informal"]["features"]}
        self.assertEqual(features["modal_particles"]["count"], 2)
        self.assertEqual(features["filler_words"]["count"], 4)
        self.assertEqual(features["ellipsis_dash"]["count"], 2)
        for feature in features.values():
            self.assertTrue(feature["examples"])
            self.assertLessEqual(len(feature["examples"]), 2)
            for example in feature["examples"]:
                self.assertIn(example, text)

        # 开启 allowInformal：硬性规则照常检查（这里动作 / 形容词归属应照常触发）。
        report = self.v2_report(
            "林夏攥紧信纸，声音干涩：“你回来了。”周予放下行李，嗓音沙哑：“嗯，我回来了。”",
            lexicon,
            rules={"allowInformal": True, "nameTag": True, "attachAction": True, "attachAdjective": True},
            toggles={"narration": True, "action": True, "modality": True, "scene": True},
            characters=[{"id": "char_linxia", "name": "林夏"}, {"id": "char_zhouyu", "name": "周予"}],
        )
        self.assertEqual(report["informal"]["status"], "allowed")
        codes = [i["code"] for i in report["issues"]]
        self.assertIn("attach_action", codes)
        self.assertIn("attach_adjective", codes)
        self.assertTrue(any(c["key"] == "attach_action" for c in report["ruleChecks"]))

    # -- prompt / markdown ------------------------------------------------------
    def test_v2_11_prompt_and_markdown_include_v2_sections(self):
        # 默认 demo
        report = engine.analyze(
            samples.build_demo_project(),
            self.lexicon,
            report_id="rep_v2_prompt",
            created_at="2026-01-02T03:04:05",
        )
        prompt = _legacy_view(report)["aiPrompt"]
        self.assertIn("- 词性占比：正面词 25%、中性词 55%、负面词 20%", prompt)
        self.assertIn(
            "用词复用：单类词频占比 ≤25%（已启用；只统计长度 ≥2 的词，单类命中 ≥4 次才评估）；"
            "单词重复次数 ≤10 次（已启用；只统计长度 ≥2 的词）",
            prompt,
        )
        self.assertIn("- 评分权重：要素配比 35% / 角色 15% / 规则 40% / 语言校验 10%", prompt)
        self.assertIn(
            "- 词性占比实际：正面 12%（目标 25%，命中 10 次，未通过）、中性 79%（目标 55%，命中 68 次，未通过）、"
            "负面 9%（目标 20%，命中 8 次，提醒）",
            prompt,
        )
        # 4.1.0（ENG-03）清退场景库代词后，demo 的「这么 / 怎么 / 这样 / 什么 / 我们」命中归零：
        # 单类词频占比与单词重复次数均未超限，prompt 如实写「复用超限词：无」。
        self.assertIn("  - 复用超限词：无。", prompt)
        self.assertNotIn("场景·这么", prompt)
        self.assertIn("- 欧化检出摘要：未检出五类欧化句式（启发式规则，仍需人工复核）。", prompt)
        self.assertIn("- 非正式表达状态：未允许（strict）。", prompt)
        self.assertIn("- 非正式表达建议：", prompt)
        # v3 新增：5 级极性、逐角色/场景倾向、句式多样性、言语行为、7 库 7 词性口径、语境敏感复核。
        for needle in (
            "逐词极性（5 级）：强正面 / 弱正面 / 中性 / 弱负面 / 强负面",
            "只统计动作 / 神态表情 / 外貌描写 / 场景 4 个带极性库",
            "角色与场景倾向（5 级极性 → 三桶",
            "语境敏感词（请结合语境复核实际正负）",
            "句式多样性：",
            "言语行为与句式（逐句）：",
            "言语行为 肯定（default）",
            "词库命中（7 库 / 7 词性：形容词、动词、名词、副词、量词、介词·方位词、拟声词）",
            "情感 19、动作 28、神态表情 28、心理状态 1、外貌描写 2、场景 28、比喻/意象 0",
            "极性分布（5 级，仅带极性 4 库，共 86 处）：强正面 1、弱正面 9、中性 68、弱负面 8、强负面 0",
        ):
            self.assertIn(needle, prompt)
        # 旧的语言校验 3 权重已不再作为「语言校验 25%」出现。
        self.assertNotIn("语言校验 25%", prompt)

        markdown = _legacy_view(report)["markdown"]
        self.assertIn("## 五、词性占比", markdown)
        self.assertIn("| 情感倾向 | 启用 | 目标 | 实测 | 偏差 | 命中次数 | 判定 | 说明 |", markdown)
        self.assertIn("| 正面 | 是 | 25% | 12% | -13pp | 10 | 未通过 | 命中 10 次 · 占已启用命中 12% |", markdown)
        self.assertIn("| 中性 | 是 | 55% | 79% | +24pp | 68 | 未通过 | 命中 68 次 · 占已启用命中 79% |", markdown)
        self.assertIn("| 负面 | 是 | 20% | 9% | -11pp | 8 | 提醒 | 命中 8 次 · 占已启用命中 9% |", markdown)
        self.assertIn("单类词频占比上限 25%：最高为「神态表情·声音」18%（7/39，名词），未超限。", markdown)
        self.assertIn("单词重复次数上限 10 次：最高为「神态表情·声音」7 次，未超限。", markdown)
        self.assertIn("## 六、用词复用", markdown)
        self.assertIn("### 单类词频占比", markdown)
        self.assertIn("### 单词重复次数", markdown)
        self.assertIn("## 七、欧化句式", markdown)
        self.assertIn("未检出五类欧化句式（启发式规则，仍需人工复核）。", markdown)
        self.assertIn("## 八、非正式表达", markdown)
        self.assertIn("- 状态：未允许（strict）", markdown)
        self.assertIn("| 语气词 / 句末助词 | 1 |", markdown)
        self.assertIn("## 九、角色与场景倾向", markdown)
        self.assertIn("## 十、句式多样性", markdown)
        self.assertIn("## 十一、待改进问题", markdown)
        self.assertIn("## 十二、词库标签与极性", markdown)
        self.assertIn("## 十六、方法与口径", markdown)
        self.assertIn("词性占比只统计带极性的 4 类", markdown)
        self.assertIn("用词复用只统计长度 ≥2 的词条命中", markdown)
        self.assertIn("欧化句式校验为启发式规则提醒，需人工复核", markdown)
        self.assertIn("高置信度命中 1–4 处记提醒（warn）、≥5 处记未通过（fail）", markdown)
        self.assertIn("「当……时」只作低置信度提示（info）、不计入 fail 判定", markdown)
        self.assertIn("开启「允许非正式表达」只把高置信度提示降为 info，不改变语言校验结论与得分", markdown)
        # 导出口径与报告页字段一致：每一行语言校验都能在 markdown 的表里找到对应用词。
        self.assertEqual(len(report["languageChecks"]), 6)
        headings = [line for line in markdown.splitlines() if line.startswith("## ")]
        # 旧报告兼容视图没有 facets 数据，因此不再伪造第 17 章；七维报告走独立的六章格式。
        self.assertEqual(len(headings), 16)

        # 欧化低置信度命中的 prompt / markdown（含例句与定位）：4.1.0 起「当……时」只作提示、不计分；
        # 开启 allowInformal 时展示宽松口径说明，但校验结论与得分不变。
        one = "林夏说：“当他走进房间时，房间里一片寂静。”"
        strict = self.v2_report(one, V2_NEUTRAL_ROOM_LEXICON)
        allowed = self.v2_report(one, V2_NEUTRAL_ROOM_LEXICON, rules={"allowInformal": True})
        strict = _legacy_view(strict)
        allowed = _legacy_view(allowed)
        self.assertIn(
            "- 欧化检出摘要：检出 1 处：当……时 1；其中低置信度提示 1 处，仅提示、不计分，本次校验按通过处理。",
            strict["aiPrompt"],
        )
        self.assertIn("第 1 段第 6–12 字：「当他走进房间时」", strict["aiPrompt"])
        self.assertIn("### 当……时（1 处）", strict["markdown"])
        self.assertIn("- 第 1 段，第 6–12 字：「当他走进房间时」", strict["markdown"])
        self.assertIn("低置信度提示", strict["markdown"])
        self.assertIn("- 状态：未允许（strict）", strict["markdown"])
        self.assertIn(
            "欧化检出摘要：检出 1 处：当……时 1；其中低置信度提示 1 处，仅提示、不计分，本次校验按通过处理。"
            "当前已允许非正式表达：风格提示仅作展示，不改变校验结论。",
            allowed["aiPrompt"],
        )
        self.assertIn("已允许（allowed）", allowed["aiPrompt"])
        self.assertIn("- 状态：已允许（allowed）", allowed["markdown"])
        self.assertIn("当前已允许非正式表达：风格提示仅作展示，不改变校验结论。", allowed["markdown"])
        self.assertIn("### 当……时（1 处）", allowed["markdown"])

        # 复用超限：prompt 列出超限词及近义建议；markdown 表格与 issue 一致。
        over_project = samples.build_demo_project()
        over_project["article"] = "林夏说：“飞快，飞快，飞快，飞快，飞快，飞快，飞快，迅速，渐渐，缓缓，轻轻。”"
        over_project["characters"] = []
        over_project["repetition"] = {**over_project["repetition"], "shareLimit": 20, "countLimit": 5}
        over = engine.analyze(over_project, V2_ADV_LEXICON, report_id="rep_v2_over", created_at="2026-01-02T03:04:05")
        over = _legacy_view(over)
        over_prompt = over["aiPrompt"]
        self.assertIn("复用超限词及近义建议：", over_prompt)
        self.assertIn("- 单类词频占比：「动作·飞快」64%（7/11，上限 20%）→ 近义建议：缓缓、轻轻、迅速、渐渐", over_prompt)
        self.assertIn("- 单词重复次数：「动作·飞快」7 次（上限 5 次）→ 近义建议：缓缓、轻轻、迅速、渐渐", over_prompt)
        self.assertIn("用词复用：单类词频占比 ≤20%", over_prompt)
        self.assertIn("单词重复次数 ≤5 次", over_prompt)
        over_md = over["markdown"]
        self.assertIn("| 动作 | 飞快 | 副词 | 7 | 11 | 64% | 20% | 超限 | 缓缓、轻轻、迅速、渐渐 |", over_md)
        self.assertIn("| 动作 | 飞快 | 副词 | 7 | 5 次 | 超限 | 缓缓、轻轻、迅速、渐渐 |", over_md)
        self.assertIn("### 单类词频占比\n\n单类词频占比上限 20%：最高为「动作·飞快」64%（7/11，副词），共 1 项超限。", over_md)
        # 报告页 issue 与导出同源：同一超限在 issues 与 markdown 中都出现。
        over_issue_codes = [i["code"] for i in over["issues"]]
        self.assertIn("word_repeat_share", over_issue_codes)
        self.assertIn("word_repeat_count", over_issue_codes)
        self.assertIn("### 单类词频占比", over_md)

    # -- 旧项目兼容 / 确定性 ------------------------------------------------------
    def test_v2_12_legacy_project_compat_and_determinism(self):
        # 旧项目（缺 v2/v3 字段）走默认：情感全开 25/55/20、复用全开 25/10、欧化启用、allowInformal=false；
        # v3 默认极性 角色 35/20/45、场景 20/20/60 与句式多样性 5/2/on。
        legacy = samples.build_demo_project()
        for key in ("sentimentRequirement", "repetition", "polarityRequirement", "sentenceDiversity"):
            legacy.pop(key, None)
        legacy["rules"].pop("allowInformal", None)
        report = engine.analyze(legacy, self.lexicon, report_id="rep_v2_legacy", created_at="2026-01-02T03:04:05")
        self.assertEqual((report["score"], report["verdict"]), (77, "good"))
        stats = report["stats"]
        self.assertEqual((stats["pass"], stats["warn"], stats["fail"]), (10, 3, 3))
        self.assertEqual(stats["totalHits"], 106)
        self.assertEqual(stats["polarityHits"], 86)
        sent = report["sentimentCheck"]
        self.assertEqual([(r["target"], r["actual"]) for r in sent["rows"]], [(25, 12), (55, 79), (20, 9)])
        rep = report["repetition"]
        self.assertEqual((rep["share"]["enabled"], rep["share"]["limit"], rep["count"]["enabled"], rep["count"]["limit"]), (True, 25, True, 10))
        self.assertEqual((report["europeanized"]["total"], report["europeanized"]["status"]), (0, "pass"))
        self.assertEqual((report["informal"]["enabled"], report["informal"]["status"]), (False, "strict"))
        self.assertEqual(len(report["languageChecks"]), 6)
        self.assertEqual(
            [i["code"] for i in report["issues"]],
            [
                "sentiment_share",
                "sentiment_share",
                "polarity_character",
                "polarity_character",
                "polarity_scene",
                "polarity_scene",
                "sentiment_share",
                "sentence_diversity",
                "sentence_diversity",
                "name_tag",
                "attach_action",
                "attach_adjective",
            ],
        )
        self.assertEqual(report["meta"]["version"], "4.5.0")
        self.assertEqual(
            (report["polarityCheck"]["enabled"], report["polarityCheck"]["status"]),
            (True, "fail"),
        )
        self.assertEqual(
            (report["sentenceDiversity"]["enabled"], report["sentenceDiversity"]["status"]),
            (True, "fail"),
        )

        # 与补齐 v2 字段的 demo 报告（同 report_id/created_at）完全一致。
        full = engine.analyze(samples.build_demo_project(), self.lexicon, report_id="rep_v2_legacy", created_at="2026-01-02T03:04:05")
        for key in (
            "score",
            "verdict",
            "stats",
            "languageChecks",
            "sentimentCheck",
            "repetition",
            "europeanized",
            "informal",
            "issues",
            "aiPrompt",
            "markdown",
            "meta",
            "polarityCheck",
            "sentenceDiversity",
            "dialogueLines",
            "tags",
        ):
            self.assertEqual(report[key], full[key], key)

        # 确定性：同输入两次 analyze 完全相等；词库顺序打乱不改变统计/报告新字段。
        fixture = {
            "article": "飞快，飞快，飞快，飞快，飞快，飞快，飞快，迅速，渐渐，缓缓，轻轻。林夏说：“当他走进房间时，房间里一片寂静。”",
            "lexicon": V2_ADV_LEXICON + V2_NEUTRAL_ROOM_LEXICON,
        }
        first = engine.analyze(
            self.v2_base(fixture["article"], repetition={"shareEnabled": True, "shareLimit": 20, "countEnabled": True, "countLimit": 5}, rules={"allowInformal": False}),
            fixture["lexicon"],
            report_id="rep_v2_det",
            created_at="2026-01-02T03:04:05",
        )
        second = engine.analyze(
            self.v2_base(fixture["article"], repetition={"shareEnabled": True, "shareLimit": 20, "countEnabled": True, "countLimit": 5}, rules={"allowInformal": False}),
            list(reversed(fixture["lexicon"])),
            report_id="rep_v2_det",
            created_at="2026-01-02T03:04:05",
        )
        for key in (
            "score",
            "verdict",
            "stats",
            "languageChecks",
            "sentimentCheck",
            "repetition",
            "europeanized",
            "informal",
            "issues",
            "aiPrompt",
            "markdown",
            "polarityCheck",
            "sentenceDiversity",
        ):
            self.assertEqual(first[key], second[key], key)
        # 重复运行仍相等（无共享可变状态泄漏）。
        third = engine.analyze(
            self.v2_base(fixture["article"], repetition={"shareEnabled": True, "shareLimit": 20, "countEnabled": True, "countLimit": 5}, rules={"allowInformal": False}),
            fixture["lexicon"],
            report_id="rep_v2_det",
            created_at="2026-01-02T03:04:05",
        )
        self.assertEqual(first["repetition"], third["repetition"])
        self.assertEqual(first["europeanized"], third["europeanized"])
        self.assertEqual(first["sentimentCheck"], third["sentimentCheck"])


# ===========================================================================
# V3：7 库 / 5 级极性 / 逐角色与场景倾向 / 句式多样性 / 言语行为
# ===========================================================================

V3_ANNOTATION_ARTICLE = (
    "林夏攥紧信纸，神情憔悴，却露出微笑。\n"
    "她满心喜悦，有些犹豫，如雾一般，眉目舒展。"
)
V3_ATTRIBUTION_ARTICLE = "\n".join(
    [
        "林夏说：“眉头终于舒展。”",
        "林夏攥紧信纸，神色憔悴：“你回来了。”",
        "林夏望着窗边的周予，神色憔悴。",
        "码头夜色阴森，海风温暖。",
        "远处灯火温暖。",
        "她沉默不语，只是望着远处。",
        "巷口依旧阴森。",
        "有人神色憔悴。",
        "“眉头终于舒展。”",
    ]
)
V3_SPEECH_ARTICLE = "\n".join(
    [
        "林夏低吼：“别走。”",
        "林夏低吼：“你走吗？”",
        "林夏说：“你回来了？”",
        "林夏说：“太好了！”",
        "林夏说：“我没回去。”",
        "林夏说：“我回去了。”",
        "林夏冷笑低吼：“你走吗？”",
        "“你是谁？”",
    ]
)
V3_WARN_ARTICLE = (
    "林夏说：“舒心，舒心，舒心，攥紧，憔悴，憔悴，憔悴。”\n"
    "码头灯火温暖，夜色阴森，四周阴森。"
)
V3_SINGLE_LINXIA = [{"id": "char_linxia", "name": "林夏"}]
# 每个词条都故意带上一点“旧字段/脏字段”，验证 sanitize 对新旧词条的兼容：
# - 喜悦/犹豫/如雾 属于非极性 3 库，即使旧数据给了极性/语境，也必须清成 null/False；
# - 舒展 带 compositeAction/speechAct/context 脏值，只有语境敏感应被保留，compositeAction 对非 action 必须清掉；
# - 攥紧 带 compositeAction 与超长语境，保留 compositeAction 且语境应截断到 160 字。
V3_LEXICON = [
    {
        "word": "攥紧",
        "category": "action",
        "polarity": "neutral",
        "wordClass": "动词",
        "label": "手部",
        "compositeAction": True,
    },
    {"word": "憔悴", "category": "appearance", "polarity": "weak_negative", "wordClass": "形容词"},
    {"word": "微笑", "category": "expression", "polarity": "weak_positive", "wordClass": "动词"},
    {"word": "喜悦", "category": "emotion", "polarity": "strong_positive", "wordClass": "名词"},
    {"word": "犹豫", "category": "psyche", "polarity": "weak_negative", "wordClass": "名词"},
    {"word": "如雾", "category": "imagery", "polarity": None, "wordClass": "名词"},
    {
        "word": "舒展",
        "category": "expression",
        "polarity": "strong_positive",
        "wordClass": "形容词",
        "contextSensitive": True,
        "contextPositive": "放松是正",
        "contextNegative": "讽刺可能是负",
        "speechAct": "乱写",
        "compositeAction": True,
    },
    {"word": "温暖", "category": "scene", "polarity": "weak_positive", "wordClass": "形容词"},
    {"word": "阴森", "category": "scene", "polarity": "strong_negative", "wordClass": "形容词"},
    {
        "word": "低吼",
        "category": "action",
        "polarity": "weak_negative",
        "wordClass": "动词",
        "label": "口部",
        "speechAct": "否定",
    },
    {
        "word": "冷笑",
        "category": "expression",
        "polarity": "weak_negative",
        "wordClass": "动词",
        "speechAct": "疑问",
    },
    {"word": "说", "category": "action", "polarity": "neutral", "wordClass": "动词", "label": "口部"},
    {"word": "舒心", "category": "expression", "polarity": "weak_positive", "wordClass": "形容词"},
    {"word": "灯火", "category": "scene", "polarity": "neutral", "wordClass": "名词"},
]
V3_SPEECH_LEXICON = [
    {
        "word": "低吼",
        "category": "action",
        "polarity": "weak_negative",
        "wordClass": "动词",
        "label": "口部",
        "speechAct": "否定",
    },
    {
        "word": "冷笑",
        "category": "expression",
        "polarity": "weak_negative",
        "wordClass": "动词",
        "speechAct": "疑问",
    },
    {"word": "说", "category": "action", "polarity": "neutral", "wordClass": "动词", "label": "口部"},
]
V3_DIVERSITY_LEXICON = [
    {"word": "攥紧", "category": "action", "polarity": "neutral", "wordClass": "动词", "label": "手部"},
    {"word": "说", "category": "action", "polarity": "neutral", "wordClass": "动词", "label": "口部"},
]
V3_WARN_LEXICON = [
    {"word": "舒心", "category": "expression", "polarity": "weak_positive", "wordClass": "形容词"},
    {"word": "攥紧", "category": "action", "polarity": "neutral", "wordClass": "动词", "label": "手部"},
    {"word": "憔悴", "category": "appearance", "polarity": "weak_negative", "wordClass": "形容词"},
    {"word": "灯火", "category": "scene", "polarity": "neutral", "wordClass": "名词"},
    {"word": "温暖", "category": "scene", "polarity": "weak_positive", "wordClass": "形容词"},
    {"word": "阴森", "category": "scene", "polarity": "strong_negative", "wordClass": "形容词"},
    {"word": "说", "category": "action", "polarity": "neutral", "wordClass": "动词", "label": "口部"},
]


def _v3_project(article, *, characters=None, polarity=None, diversity=None, **overrides):
    """最小 v3 工程：要素/规则/复用全关、v3 两组默认开启；按需浅合并覆盖。"""
    project = {
        "title": "章法 v3 测试",
        "chapterLabel": "第一章",
        "article": article,
        "characters": copy.deepcopy(DEFAULT_CHARACTERS if characters is None else characters),
        "toggles": {"narration": False, "action": False, "modality": False, "scene": False},
        "rules": {
            "pureDialogue": False,
            "nameTag": False,
            "attachAction": False,
            "attachAdjective": False,
            "allowInformal": False,
        },
        "sentimentRequirement": {"enabled": {"positive": False, "neutral": False, "negative": False}},
        "repetition": {"shareEnabled": False, "countEnabled": False},
        "polarityRequirement": copy.deepcopy(DEFAULT_POLARITY_REQUIREMENT if polarity is None else polarity),
        "sentenceDiversity": copy.deepcopy(DEFAULT_SENTENCE_DIVERSITY if diversity is None else diversity),
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(project.get(key), dict):
            project[key] = {**project[key], **value}
        else:
            project[key] = value
    return project


def _v3_report(article, lexicon, *, characters=None, polarity=None, diversity=None, **overrides):
    project = _v3_project(article, characters=characters, polarity=polarity, diversity=diversity, **overrides)
    return engine.analyze(
        project,
        [copy.deepcopy(entry) for entry in lexicon],
        report_id="rep_v3_case",
        created_at="2026-01-02T03:04:05",
    )


def _v3_mark_entries(report):
    """按段落顺序返回 (段落序号, span kind, mark) 三元组。"""
    rows = []
    for paragraph_index, paragraph in enumerate(report["paragraphs"]):
        for span in paragraph["spans"]:
            for mark in span["marks"]:
                rows.append((paragraph_index, span["kind"], mark))
    return rows


def _v3_mark_map(report):
    marks = {}
    for _, kind, mark in _v3_mark_entries(report):
        marks.setdefault(mark["word"], []).append((kind, mark))
    return marks


def _v3_profile(report, name):
    for profile in report["polarityCheck"]["characters"] + report["polarityCheck"]["scenes"]:
        if profile["name"] == name:
            return profile
    raise AssertionError(f"未找到倾向档案：{name}")


def _v3_language(report, key):
    for check in report["languageChecks"]:
        if check["key"] == key:
            return check
    raise AssertionError(f"未找到语言校验：{key}")


def _v3_issue_rows(report, code):
    return [issue for issue in report["issues"] if issue["code"] == code]


def _expected_stats(report):
    """按引擎口径从各检查列表复算 stats 的 pass/warn/fail（只计 enabled 的配比与语言校验）。"""
    statuses = [share["status"] for share in report["shares"] if share["enabled"]]
    statuses += [character["status"] for character in report["characters"]]
    statuses += [rule["status"] for rule in report["ruleChecks"]]
    statuses += [check["status"] for check in report["languageChecks"] if check["enabled"]]
    return {key: statuses.count(key) for key in ("pass", "warn", "fail")}


def _expected_score(report):
    """按 35/15/40/10 + 可用维度归一复算总分。"""
    enabled_shares = [share for share in report["shares"] if share["enabled"]]
    weights = {share["key"]: float(share["target"]) for share in enabled_shares}
    if sum(weights.values()) <= 0:
        weights = {share["key"]: 1.0 for share in enabled_shares}
    share_denom = sum(weights.values())
    if enabled_shares and share_denom > 0:
        share_component = (
            sum(
                engine._element_score(share["actual"], share["target"], share["status"]) * weights[share["key"]]
                for share in enabled_shares
            )
            / share_denom
        )
    else:
        share_component = 100.0
    components = [(engine.SHARE_WEIGHT, share_component)]
    if report["characters"]:
        char_values = {"pass": 100.0, "warn": 50.0, "fail": 0.0}
        components.append(
            (
                engine.CHARACTER_WEIGHT,
                sum(char_values[item["status"]] for item in report["characters"]) / len(report["characters"]),
            )
        )
    if report["ruleChecks"]:
        rule_values = {"pass": 100.0, "warn": 55.0, "fail": 0.0}
        components.append(
            (
                engine.RULE_WEIGHT,
                sum(rule_values[item["status"]] for item in report["ruleChecks"]) / len(report["ruleChecks"]),
            )
        )
    enabled_language = [check for check in report["languageChecks"] if check["enabled"]]
    if enabled_language:
        language_values = {"pass": 100.0, "warn": 55.0, "fail": 0.0}
        components.append(
            (
                engine.LANGUAGE_WEIGHT,
                sum(language_values.get(check["status"], 100.0) for check in enabled_language)
                / len(enabled_language),
            )
        )
    else:
        components.append((engine.LANGUAGE_WEIGHT, 100.0))
    weight_sum = sum(weight for weight, _ in components)
    raw_score = sum(weight * value for weight, value in components) / weight_sum
    return max(0, min(100, engine._round_half_up(raw_score)))


def _verdict_for(score):
    if score >= 88:
        return "excellent"
    if score >= 75:
        return "good"
    if score >= 60:
        return "needs_work"
    return "off_track"


def _diversity_article(line_count, first_line="她攥紧信纸。"):
    """第一段放一个中性命中（保证 sentiment 校验通过且不归属任何角色），随后 N 句同构对白。

    对白均以「忽然」起句（other 锚点），专测 pattern 滑窗；句首人物/代词锚点另见 V4 用例。
    """
    return first_line + "\n" + "\n".join(["忽然林夏说：“好。”"] * line_count)


class EngineV3TestCase(unittest.TestCase):
    """V3 契约：7 库 / 5 级极性 / 逐角色与场景倾向 / 句式多样性 / 言语行为。"""

    # -- V3-01：常量、极性标注与 null 语义 ------------------------------------
    def test_v3_01_constants_annotation_polarity_nulls_and_clause_kinds(self):
        self.assertEqual(engine.CATEGORY_KEYS, CATEGORIES)
        self.assertEqual(
            engine.CATEGORY_LABELS,
            {
                "emotion": "情感",
                "action": "动作",
                "expression": "神态表情",
                "psyche": "心理状态",
                "appearance": "外貌描写",
                "scene": "场景",
                "imagery": "比喻/意象",
            },
        )
        self.assertEqual(engine.POLARITY_KEYS, POLARITIES)
        self.assertEqual(engine.POLARITY_LABELS, POLARITY_LABELS)
        self.assertEqual(engine.NO_POLARITY_LABEL, "不标极性")
        self.assertEqual(engine.POLARITY_CATEGORIES, ("action", "expression", "appearance", "scene"))
        self.assertEqual(engine.NON_POLARITY_CATEGORIES, ("emotion", "psyche", "imagery"))
        self.assertEqual(engine.BUCKET_KEYS, ("positive", "neutral", "negative"))
        self.assertEqual(engine.BUCKET_LABELS, {"positive": "正面", "neutral": "中性", "negative": "负面"})
        self.assertEqual(engine.VALID_SPEECH_ACTS, ("疑问", "肯定", "否定", "感叹"))

        report = _v3_report(V3_ANNOTATION_ARTICLE, V3_LEXICON)
        marks = _v3_mark_map(report)
        self.assertEqual(set(marks), {"攥紧", "憔悴", "微笑", "喜悦", "犹豫", "如雾", "舒展"})
        self.assertEqual(sum(len(entries) for entries in marks.values()), 7)

        # word: (category, polarity, polarityLabel, wordClass, contextSensitive)
        expected = {
            "攥紧": ("action", "neutral", "中性", "动词", False),
            "憔悴": ("appearance", "weak_negative", "弱负面", "形容词", False),
            "微笑": ("expression", "weak_positive", "弱正面", "动词", False),
            "喜悦": ("emotion", None, "不标极性", "名词", False),
            "犹豫": ("psyche", None, "不标极性", "名词", False),
            "如雾": ("imagery", None, "不标极性", "名词", False),
            "舒展": ("expression", "strong_positive", "强正面", "形容词", True),
        }
        expected_kinds = {
            "攥紧": "action",
            "憔悴": "narration",
            "微笑": "modality",
            "喜悦": "narration",
            "犹豫": "modality",
            "如雾": "narration",
            "舒展": "modality",
        }
        for word, (category, polarity, label, word_class, sensitive) in expected.items():
            entries = marks[word]
            self.assertEqual(len(entries), 1, word)
            kind, mark = entries[0]
            self.assertEqual(kind, expected_kinds[word], word)
            self.assertEqual(mark["category"], category, word)
            self.assertEqual(mark["wordClass"], word_class, word)
            self.assertEqual(mark["polarityLabel"], label, word)
            self.assertIs(mark["contextSensitive"], sensitive, word)
            self.assertIsNone(mark.get("speechAct"), word)
            self.assertTrue({"word", "start", "end", "category", "label", "wordClass"} <= set(mark), word)
            if polarity is None:
                # 非极性 3 库：polarity 必须是 null，且不携带语境敏感内容。
                self.assertIsNone(mark["polarity"], word)
                self.assertFalse(mark.get("contextPositive"), word)
                self.assertFalse(mark.get("contextNegative"), word)
            else:
                self.assertEqual(mark["polarity"], polarity, word)
        # 语义词命中「舒展」保留语境示例；普通词不带语境。
        self.assertEqual(marks["舒展"][0][1].get("contextPositive"), "放松是正")
        self.assertEqual(marks["舒展"][0][1].get("contextNegative"), "讽刺可能是负")
        self.assertFalse(marks["攥紧"][0][1].get("contextPositive"))

        stats = report["stats"]
        self.assertEqual(
            stats["categoryHits"],
            {"emotion": 1, "action": 1, "expression": 2, "psyche": 1, "appearance": 1, "scene": 0, "imagery": 1},
        )
        self.assertEqual(stats["totalHits"], 7)
        # 只有 4 个带极性库进入三桶：action/expression/appearance/scene；emotion/psyche/imagery 不进。
        self.assertEqual(stats["polarityHits"], 4)
        self.assertEqual(stats["sentiment"], {"positive": 2, "neutral": 1, "negative": 1})
        self.assertEqual(
            stats["polarity"],
            {"strong_positive": 1, "weak_positive": 1, "neutral": 1, "weak_negative": 1, "strong_negative": 0},
        )

    def test_v3_02_sanitize_lexicon_v2_v3_and_normalize_v3_defaults(self):
        raw = [
            {
                "word": "攥紧",
                "category": "action",
                "polarity": "neutral",
                "wordClass": "动词",
                "label": "手部",
                "compositeAction": True,
                "speechAct": "否定",
                "contextSensitive": True,
                "contextPositive": "x" * 200,
            },
            {
                "word": "舒展",
                "category": "expression",
                "polarity": "strong_positive",
                "wordClass": "形容词",
                "contextSensitive": True,
                "contextPositive": "放松是正",
                "contextNegative": "讽刺可能是负",
                "compositeAction": True,
                "speechAct": "乱写",
            },
            {
                "word": "喜悦",
                "category": "emotion",
                "polarity": "strong_positive",
                "wordClass": "名词",
                "contextSensitive": True,
                "speechAct": "感叹",
            },
            {"word": "旧动作", "category": "action", "sentiment": "positive", "wordClass": "动词"},
            {
                "word": "旧神态",
                "category": "modality",
                "modalityKind": "神态",
                "sentiment": "negative",
                "wordClass": "形容词",
            },
            {
                "word": "旧心理",
                "category": "modality",
                "modalityKind": "心理",
                "sentiment": "positive",
                "wordClass": "名词",
            },
            {"word": "喜", "category": "emotion", "wordClass": "名词"},
            {"word": "喜悦", "category": "emotion", "wordClass": "名词", "label": "情感"},
            {"word": "无效类目", "category": "unknown", "wordClass": "名词"},
        ]
        lex = engine._sanitize_lexicon(raw)
        by_word = {entry["word"]: entry for entry in lex}
        self.assertEqual(len(lex), 7)
        self.assertEqual(
            set(by_word), {"攥紧", "舒展", "喜悦", "旧动作", "旧神态", "旧心理", "喜"}
        )
        for entry in lex:
            self.assertIn(entry["polarityLabel"], list(POLARITY_LABELS.values()) + ["不标极性"])

        clenched = by_word["攥紧"]
        self.assertEqual((clenched["category"], clenched["polarity"]), ("action", "neutral"))
        self.assertEqual(clenched["polarityLabel"], "中性")
        self.assertIs(clenched["contextSensitive"], True)
        self.assertEqual(len(clenched["contextPositive"]), 160)
        self.assertTrue(clenched["contextPositive"].startswith("xxx"))
        self.assertIs(clenched["compositeAction"], True)
        self.assertEqual(clenched["speechAct"], "否定")

        relaxed = by_word["舒展"]
        self.assertEqual(relaxed["polarity"], "strong_positive")
        self.assertEqual(relaxed["contextPositive"], "放松是正")
        self.assertEqual(relaxed["contextNegative"], "讽刺可能是负")
        self.assertIs(relaxed["contextSensitive"], True)
        # compositeAction 只对 action 生效；非法 speechAct 被丢弃。
        self.assertIs(relaxed["compositeAction"], False)
        self.assertIsNone(relaxed["speechAct"])

        joy = by_word["喜悦"]
        self.assertIsNone(joy["polarity"])
        self.assertEqual(joy["polarityLabel"], "不标极性")
        self.assertIs(joy["contextSensitive"], False)
        self.assertEqual(joy["speechAct"], "感叹")
        self.assertEqual(sum(1 for entry in lex if entry["word"] == "喜悦"), 1)

        self.assertEqual(by_word["旧动作"]["polarity"], "weak_positive")
        self.assertEqual(by_word["旧动作"]["polarityLabel"], "弱正面")
        self.assertEqual(by_word["旧神态"]["category"], "expression")
        self.assertEqual(by_word["旧神态"]["polarity"], "weak_negative")
        self.assertEqual(by_word["旧心理"]["category"], "psyche")
        self.assertIsNone(by_word["旧心理"]["polarity"])
        self.assertEqual(by_word["旧心理"]["polarityLabel"], "不标极性")
        for word in ("旧动作", "旧神态", "旧心理", "喜"):
            self.assertIs(by_word[word]["contextSensitive"], False)
            self.assertIs(by_word[word]["compositeAction"], False)

        # v2 旧词条：sentiment（positive/negative/neutral）映射到 5 级；无 sentiment 的带极性类按中性。
        legacy = engine._sanitize_lexicon(
            [
                {"word": "老词", "category": "action", "sentiment": "positive", "wordClass": "动词"},
                {"word": "老词二", "category": "scene", "sentiment": "negative", "wordClass": "名词"},
                {"word": "老词三", "category": "expression", "sentiment": "neutral", "wordClass": "形容词"},
            ]
        )
        self.assertEqual(
            {entry["word"]: entry["polarity"] for entry in legacy},
            {"老词": "weak_positive", "老词二": "weak_negative", "老词三": "neutral"},
        )

        # normalize_project：v3 新字段缺省补默认；窗口/重复次数夹到合法区间；三桶目标归一为 100。
        normalized = engine.normalize_project(
            {
                "title": "旧项目",
                "article": "林夏站在灯塔下。",
                "sentenceDiversity": {"enabled": True, "windowSize": 99, "maxRepeat": 0},
                "polarityRequirement": {
                    "character": {
                        "enabled": True,
                        "targets": {"positive": 10, "neutral": 10, "negative": 10},
                    }
                },
            }
        )
        self.assertEqual(
            normalized["sentenceDiversity"], {"enabled": True, "windowSize": 20, "maxRepeat": 1}
        )
        self.assertEqual(
            normalized["polarityRequirement"]["character"],
            {"enabled": True, "targets": {"positive": 34, "neutral": 33, "negative": 33}},
        )
        self.assertEqual(
            normalized["polarityRequirement"]["scene"],
            {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
        )
        defaulted = engine.normalize_project({"title": "空", "article": "文"})
        self.assertEqual(defaulted["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(defaulted["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)

    # -- V3-02：言语行为推断（verb / punctuation / default）与 dialogueLines 新字段 ----
    def test_v3_03_speech_act_inference_and_dialogue_fields(self):
        report = _v3_report(
            V3_SPEECH_ARTICLE,
            V3_SPEECH_LEXICON,
            characters=V3_SINGLE_LINXIA,
            diversity={"enabled": False, "windowSize": 5, "maxRepeat": 2},
        )
        expected = [
            ("林夏", "否定", "verb", "before|A|", "名前 · 动作/神态式", "别走。"),
            ("林夏", "否定", "verb", "before|A|", "名前 · 动作/神态式", "你走吗？"),
            ("林夏", "疑问", "punctuation", "before||", "名前 · 仅标名式", "你回来了？"),
            ("林夏", "感叹", "punctuation", "before||", "名前 · 仅标名式", "太好了！"),
            ("林夏", "否定", "punctuation", "before||", "名前 · 仅标名式", "我没回去。"),
            ("林夏", "肯定", "default", "before||", "名前 · 仅标名式", "我回去了。"),
            ("林夏", "疑问", "verb", "before|A|", "名前 · 动作/神态式", "你走吗？"),
            (None, "疑问", "punctuation", "none||", "独白式", "你是谁？"),
        ]
        lines = report["dialogueLines"]
        self.assertEqual(len(lines), len(expected))
        for line, (speaker, act, source, pattern_key, pattern_label, text) in zip(lines, expected):
            self.assertEqual(line["speaker"], speaker)
            self.assertEqual(line["speechAct"], act)
            self.assertEqual(line["speechActSource"], source)
            self.assertEqual(line["patternKey"], pattern_key)
            self.assertEqual(line["patternLabel"], pattern_label)
            self.assertEqual(line["text"], text)
            self.assertTrue(
                {
                    "speechAct",
                    "speechActSource",
                    "patternKey",
                    "patternLabel",
                }
                <= set(line)
            )
        self.assertTrue(all(line["speechAct"] in ("疑问", "肯定", "否定", "感叹") for line in lines))

        # 带 speechAct 的归属动词词条：命中标记保留其言语行为；其余标记为 null / 缺省。
        mark_acts = [(mark["word"], mark.get("speechAct")) for _, _, mark in _v3_mark_entries(report)]
        self.assertEqual(
            mark_acts, [("低吼", "否定"), ("低吼", "否定"), ("冷笑", "疑问"), ("低吼", "否定")]
        )
        self.assertEqual(
            {
                "speechActSource": Counter(line["speechActSource"] for line in lines),
            }["speechActSource"],
            {"verb": 3, "punctuation": 4, "default": 1},
        )

        # 直接验证优先级：先归属性动词（按起点最早者）→ 标点/疑问词 → 感叹 → 否定 → 默认肯定。
        self.assertEqual(
            engine._resolve_speech_act(
                [
                    {"start": 5, "end": 6, "speechAct": "感叹"},
                    {"start": 2, "end": 3, "speechAct": "否定"},
                ],
                "你回来了？",
            ),
            ("否定", "verb"),
        )
        self.assertEqual(
            engine._resolve_speech_act([{"start": 0, "end": 2, "speechAct": "乱写"}], "太好了！"),
            ("感叹", "punctuation"),
        )
        self.assertEqual(engine._resolve_speech_act([], "你走吗！"), ("疑问", "punctuation"))
        self.assertEqual(engine._resolve_speech_act([], "我没回去！"), ("感叹", "punctuation"))
        self.assertEqual(engine._resolve_speech_act([], "别走。"), ("否定", "punctuation"))
        self.assertEqual(engine._resolve_speech_act([], "我回去了。"), ("肯定", "default"))

        # 句式字典与聚合：before|A| 3 句（0/1/6）、before|| 4 句（2/3/4/5）、none|| 1 句（7）。
        diversity = report["sentenceDiversity"]
        self.assertEqual(diversity["totalLines"], 8)
        self.assertEqual(diversity["patternCount"], 3)
        by_key = {item["key"]: item for item in diversity["patterns"]}
        self.assertEqual(
            {key: (item["count"], item["lines"], item["label"]) for key, item in by_key.items()},
            {
                "before|A|": (3, [0, 1, 6], "名前 · 动作/神态式"),
                "before||": (4, [2, 3, 4, 5], "名前 · 仅标名式"),
                "none||": (1, [7], "独白式"),
            },
        )

    # -- V3-03：句式 pattern 字典（9 种标签全覆盖） ------------------------------
    def test_v3_04_pattern_dictionary_and_labels(self):
        cases = [
            ("before", True, True, False, "before|AJ|", "名前 · 动作/神态+形容词式"),
            ("after", True, False, False, "after|A|", "话后 · 动作/神态式"),
            ("both", False, False, True, "both||S", "首尾夹注 · 环境式"),
            ("none", False, False, False, "none||", "独白式"),
            ("none", True, False, False, "none|A|", "独白 · 动作/神态式"),
            ("before", False, False, False, "before||", "名前 · 仅标名式"),
            ("both", True, True, True, "both|AJ|S", "首尾夹注 · 动作/神态+形容词+环境式"),
            ("before", False, False, True, "before||S", "名前 · 环境式"),
            ("after", False, True, True, "after|J|S", "话后 · 形容词+环境式"),
        ]
        for name_position, attr_action, attr_adjective, has_scene_attr, key, label in cases:
            with self.subTest(name_position=name_position, attr_action=attr_action, attr_adjective=attr_adjective, has_scene_attr=has_scene_attr):
                self.assertEqual(
                    engine._pattern_key_and_label(name_position, attr_action, attr_adjective, has_scene_attr),
                    (key, label),
                )
        self.assertEqual(len({case[4] for case in cases}), 9)
        self.assertEqual(len({case[5] for case in cases}), 9)
        # 未知 namePosition 回退 none；无归属时保持 none|| / 独白式。
        self.assertEqual(engine._pattern_key_and_label("weird", False, False, False), ("none||", "独白式"))

    # -- V3-04：句式多样性滑窗（短文本边界 / 关开关 / 违规上限） -----------------
    def test_v3_05_sentence_diversity_sliding_window_and_limits(self):
        # 空列表直接调用：totalLines=0 不抛错，按通过处理。
        empty = engine._build_sentence_diversity([], {"enabled": True, "windowSize": 5, "maxRepeat": 2})
        self.assertEqual((empty["status"], empty["totalLines"], empty["patternCount"]), ("pass", 0, 0))
        self.assertEqual(empty["violations"], [])
        self.assertEqual(
            empty["detail"],
            "未检测到对白，无句式可分析；句首锚点：非空段落不足 2 段（共 0 段），不判定句首锚点重复。",
        )
        self.assertEqual((empty["totalParagraphs"], empty["personOpeningCount"]), (0, 0))
        self.assertEqual(empty["patternViolations"], [])
        self.assertEqual(empty["openingViolations"], [])
        self.assertEqual([item["key"] for item in empty["openingStats"]], ["character", "pronoun", "quoted", "other"])

        def run(count, diversity=None):
            return _v3_report(
                _diversity_article(count),
                V3_DIVERSITY_LEXICON,
                characters=V3_SINGLE_LINXIA,
                diversity=diversity or dict(DEFAULT_SENTENCE_DIVERSITY),
            )

        one = run(1)
        self.assertEqual((one["sentenceDiversity"]["status"], one["sentenceDiversity"]["totalLines"]), ("pass", 1))
        self.assertEqual(one["sentenceDiversity"]["violations"], [])
        self.assertEqual(
            one["sentenceDiversity"]["detail"],
            "对白不足 2 句，不判定句式多样性；句首锚点：1/2 段以人物名或人称代词开头；"
            "段落不足 5 段，按实际 2 段为一个窗口检查，人物/代词开头均不超过 2 次。",
        )
        self.assertEqual([issue["code"] for issue in one["issues"]], [])
        first_line = one["sentenceDiversity"]["lines"][0]
        self.assertEqual(
            {
                "index": first_line["index"],
                "lineNumber": first_line["lineNumber"],
                "speaker": first_line["speaker"],
                "patternKey": first_line["patternKey"],
                "patternLabel": first_line["patternLabel"],
                "text": first_line["text"],
            },
            {
                "index": 0,
                "lineNumber": 1,
                "speaker": "林夏",
                "patternKey": "before||",
                "patternLabel": "名前 · 仅标名式",
                "text": "好。",
            },
        )

        two = run(2)
        self.assertEqual(two["sentenceDiversity"]["status"], "pass")
        self.assertEqual(two["sentenceDiversity"]["violations"], [])
        # 2 句 ≥ 2 句，不触发“不足 2 句”的早退；按实际 2 句为唯一窗口检查，但 2 ≤ 上限 2 仍不违规。
        self.assertIn("对白不足 5 句，按实际 2 句为一个窗口检查", two["sentenceDiversity"]["detail"])
        self.assertIn("未发现同一句式超过 2 次", two["sentenceDiversity"]["detail"])
        self.assertEqual(two["sentenceDiversity"]["totalParagraphs"], 3)
        self.assertEqual(two["sentenceDiversity"]["personOpeningCount"], 1)
        self.assertEqual(two["sentenceDiversity"]["openingStats"][0]["count"], 0)
        self.assertEqual(two["sentenceDiversity"]["openingStats"][1]["count"], 1)
        self.assertEqual(two["sentenceDiversity"]["openingStats"][1]["paragraphIndexes"], [0])
        self.assertEqual(two["sentenceDiversity"]["openingStats"][3]["count"], 2)

        # 4 句 < 默认窗口 5：按实际 4 句为唯一窗口；4 > 2 违规。
        four = run(4)
        div4 = four["sentenceDiversity"]
        self.assertEqual(div4["status"], "fail")
        self.assertEqual(div4["totalLines"], 4)
        self.assertEqual(len(div4["violations"]), 1)
        violation = div4["violations"][0]
        self.assertEqual(
            (
                violation["startIndex"],
                violation["endIndex"],
                violation["windowSize"],
                violation["patternKey"],
                violation["patternLabel"],
                violation["count"],
                violation["limit"],
                violation["lineIndexes"],
            ),
            (0, 3, 4, "before||", "名前 · 仅标名式", 4, 2, [0, 1, 2, 3]),
        )
        self.assertIn("对白不足 5 句，按实际 4 句为一个窗口检查", div4["detail"])
        self.assertEqual(len(div4["patternViolations"]), 1)
        self.assertEqual(div4["openingViolations"], [])
        self.assertEqual(div4["violations"][0]["kind"], "pattern")
        self.assertEqual(len(_v3_issue_rows(four, "sentence_diversity")), 1)

        # 5 句 = 默认窗口：唯一窗口 (0,4)，5 > 2 记 1 条违规。
        five = run(5)
        div5 = five["sentenceDiversity"]
        self.assertEqual(div5["status"], "fail")
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"]) for v in div5["violations"]],
            [(0, 4, 5, 2)],
        )
        self.assertEqual(div5["violations"][0]["lineIndexes"], [0, 1, 2, 3, 4])
        self.assertEqual(div5["violations"][0]["windowSize"], 5)
        self.assertEqual(
            div5["detail"],
            "共 5 句对白、1 种句式；5 句滑窗内同一句式超过 2 次，命中 1 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：1/6 段以人物名或人称代词开头；5 段窗口内人物/代词开头均不超过 2 次。",
        )
        self.assertEqual([check["key"] for check in five["languageChecks"] if check["enabled"]], ["sentiment_share", "europeanized", "polarity", "sentence_diversity"])
        self.assertEqual(_v3_language(five, "sentence_diversity")["status"], "fail")

        # 8 句：4 个滑动窗口（起点 0..3）全部违规；issues 只列前 3 条（上限 3），且均为 warning。
        eight = run(8)
        div8 = eight["sentenceDiversity"]
        self.assertEqual(div8["status"], "fail")
        self.assertEqual(len(div8["violations"]), 4)
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["lineIndexes"][0], v["lineIndexes"][-1]) for v in div8["violations"]],
            [(0, 4, 0, 4), (1, 5, 1, 5), (2, 6, 2, 6), (3, 7, 3, 7)],
        )
        self.assertEqual(
            div8["detail"],
            "共 8 句对白、1 种句式；5 句滑窗内同一句式超过 2 次，命中 4 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：1/9 段以人物名或人称代词开头；5 段窗口内人物/代词开头均不超过 2 次。",
        )
        self.assertEqual((div8["totalParagraphs"], div8["personOpeningCount"]), (9, 1))
        self.assertEqual(len(div8["patternViolations"]), 4)
        self.assertEqual(div8["openingViolations"], [])
        sentence_issues = _v3_issue_rows(eight, "sentence_diversity")
        # 4.2.0（ENG-10）：4 个滑窗违规合并为 1 条 issue（不再按窗口逐条出 3 条）。
        self.assertEqual(len(sentence_issues), 1)
        self.assertTrue(all(issue["severity"] == "warning" for issue in sentence_issues))
        self.assertEqual([issue["paragraphIndex"] for issue in sentence_issues], [1])
        self.assertEqual(_v3_language(eight, "sentence_diversity")["status"], "fail")
        self.assertEqual(_v3_language(eight, "sentence_diversity")["enabled"], True)
        self.assertTrue(sentence_issues[0]["title"].startswith("句式多样性不足：「名前 · 仅标名式」在 5 句内重复 5 次"))
        self.assertEqual((sentence_issues[0]["windowCount"], sentence_issues[0]["lineCount"]), (4, 8))
        self.assertIn("（命中 4 个窗口 / 涉及 8 句）", sentence_issues[0]["title"])
        self.assertIn("共命中 4 个违规窗口，涉及第 1–8 句对白，单窗最多重复 5 次", sentence_issues[0]["detail"])
        self.assertEqual(len(div8["patternGroups"]), 1)

        # 短文本 + 自定义窗口：2 句 < 窗口 3，按实际 2 句为唯一窗口，上限 1 → 1 条违规。
        short = run(2, {"enabled": True, "windowSize": 3, "maxRepeat": 1})
        div_short = short["sentenceDiversity"]
        self.assertEqual(div_short["status"], "fail")
        self.assertEqual(len(div_short["violations"]), 1)
        self.assertEqual(
            (
                div_short["violations"][0]["startIndex"],
                div_short["violations"][0]["endIndex"],
                div_short["violations"][0]["windowSize"],
                div_short["violations"][0]["count"],
                div_short["violations"][0]["limit"],
                div_short["violations"][0]["lineIndexes"],
            ),
            (0, 1, 2, 2, 1, [0, 1]),
        )
        self.assertIn("对白不足 3 句，按实际 2 句为一个窗口检查", div_short["detail"])

        # 关闭开关：仍统计 patterns / lines / totalLines，但不判违规、不发 issue。
        disabled = run(8, {"enabled": False, "windowSize": 5, "maxRepeat": 2})
        div_off = disabled["sentenceDiversity"]
        self.assertIs(div_off["enabled"], False)
        self.assertEqual(div_off["status"], "pass")
        self.assertEqual(div_off["totalLines"], 8)
        self.assertEqual(div_off["violations"], [])
        self.assertEqual(div_off["patterns"][0]["count"], 8)
        self.assertEqual(div_off["patterns"][0]["lines"], list(range(8)))
        self.assertEqual(div_off["detail"], "句式多样性检查未启用（仍保留句式与句首锚点统计，不计分）。")
        self.assertEqual(div_off["violations"], [])
        self.assertEqual(div_off["patternViolations"], [])
        self.assertEqual(div_off["openingViolations"], [])
        self.assertEqual((div_off["totalParagraphs"], div_off["personOpeningCount"]), (9, 1))
        self.assertEqual(_v3_issue_rows(disabled, "sentence_diversity"), [])
        check = _v3_language(disabled, "sentence_diversity")
        self.assertEqual((check["enabled"], check["status"]), (False, "pass"))

    # -- V3-05：逐角色归属：引号内 / 归属区 / 旁白最近角色 / appearance ------------
    def test_v3_06_character_attribution_quotes_attribution_and_nearest_name(self):
        report = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON)
        self.assertEqual(len(report["dialogueLines"]), 3)
        self.assertEqual([line["speaker"] for line in report["dialogueLines"]], ["林夏", "林夏", None])
        self.assertEqual(
            [line["patternKey"] for line in report["dialogueLines"]], ["before||", "before|AJ|", "none||"]
        )

        pc = report["polarityCheck"]
        self.assertIs(pc["enabled"], True)
        self.assertIs(pc["characterEnabled"], True)
        self.assertIs(pc["sceneEnabled"], True)
        self.assertEqual(pc["status"], "fail")
        self.assertEqual([item["name"] for item in pc["characters"]], ["林夏", "周予"])
        self.assertEqual([item["name"] for item in pc["scenes"]], ["场景 1", "场景 2"])
        self.assertEqual(pc["unattributed"], 2)
        self.assertIn("未归属带极性词 2 处", pc["detail"])

        linxia = _v3_profile(report, "林夏")
        self.assertEqual(linxia["kind"], "character")
        self.assertEqual(linxia["key"], "char_linxia")
        self.assertIs(linxia["enabled"], True)
        self.assertEqual(linxia["totalHits"], 3)
        # 舒展（引号内→说话人，强正面）+ 攥紧（归属区→说话人，中性）+ 憔悴（归属区→说话人，弱负面）。
        self.assertEqual(
            linxia["counts"],
            {"strong_positive": 1, "weak_positive": 0, "neutral": 1, "weak_negative": 1, "strong_negative": 0},
        )
        self.assertEqual(linxia["buckets"], {"positive": 1, "neutral": 1, "negative": 1})
        self.assertEqual(linxia["actual"], {"positive": 34, "neutral": 33, "negative": 33})
        self.assertEqual(linxia["target"], {"positive": 35, "neutral": 20, "negative": 45})
        self.assertEqual(linxia["diff"], {"positive": -1, "neutral": 13, "negative": -12})
        self.assertEqual([row["key"] for row in linxia["rows"]], ["positive", "neutral", "negative"])
        self.assertEqual([row["status"] for row in linxia["rows"]], ["pass", "fail", "warn"])
        self.assertEqual(linxia["dominant"], "strong_positive")
        self.assertEqual(linxia["tendency"], "positive")
        self.assertEqual(linxia["tendencyLabel"], "偏正面角色")
        self.assertEqual(linxia["source"], {"dialogue": 1, "attribution": 2, "narration": 0})
        self.assertEqual(linxia["paragraphIndexes"], [0, 1])
        self.assertEqual(linxia["status"], "fail")
        self.assertEqual(linxia["excerpt"], "林夏说：“眉头终于舒展。”")
        self.assertIn("共命中 3 处（强正面 1 / 弱正面 0 / 中性 1 / 弱负面 1 / 强负面 0；来源：对白 1 / 归属 2 / 旁白 0）", linxia["detail"])
        self.assertIn("整体倾向：偏正面角色", linxia["detail"])
        self.assertEqual(
            [(word["word"], word["count"], word["contextSensitive"]) for word in linxia["topWords"]],
            [("舒展", 1, True), ("攥紧", 1, False), ("憔悴", 1, False)],
        )
        top = linxia["topWords"][0]
        self.assertEqual(
            (top["polarity"], top["polarityLabel"], top["category"], top["categoryLabel"], top["wordClass"]),
            ("strong_positive", "强正面", "expression", "神态表情", "形容词"),
        )
        self.assertEqual(top["contextPositive"], "放松是正")
        self.assertEqual(top["contextNegative"], "讽刺可能是负")
        self.assertEqual(len(linxia["topWords"]), 3)

        zhouyu = _v3_profile(report, "周予")
        self.assertEqual(zhouyu["key"], "char_zhouyu")
        self.assertEqual(zhouyu["totalHits"], 1)
        self.assertEqual(
            zhouyu["counts"],
            {"strong_positive": 0, "weak_positive": 0, "neutral": 0, "weak_negative": 1, "strong_negative": 0},
        )
        self.assertEqual(zhouyu["buckets"], {"positive": 0, "neutral": 0, "negative": 1})
        self.assertEqual(zhouyu["actual"], {"positive": 0, "neutral": 0, "negative": 100})
        self.assertEqual(zhouyu["diff"], {"positive": -35, "neutral": -20, "negative": 55})
        self.assertEqual([row["status"] for row in zhouyu["rows"]], ["fail", "fail", "fail"])
        self.assertEqual(zhouyu["dominant"], "weak_negative")
        self.assertEqual(zhouyu["tendency"], "negative")
        self.assertEqual(zhouyu["tendencyLabel"], "偏负面角色")
        self.assertEqual(zhouyu["source"], {"dialogue": 0, "attribution": 0, "narration": 1})
        self.assertEqual(zhouyu["paragraphIndexes"], [2])
        self.assertEqual(zhouyu["status"], "fail")
        self.assertEqual(zhouyu["excerpt"], "林夏望着窗边的周予，神色憔悴。")
        self.assertEqual([word["word"] for word in zhouyu["topWords"]], ["憔悴"])
        # appearance 归角色（不是场景）。
        self.assertEqual(zhouyu["topWords"][0]["category"], "appearance")
        self.assertIn("旁白 1", zhouyu["detail"])
        self.assertIn("偏负面角色", zhouyu["detail"])

        # 4 个档案都未达三桶目标 → 4 条 error 级 polarity issue。
        polarity_issues = [issue for issue in report["issues"] if issue["code"].startswith("polarity_")]
        self.assertEqual(len(polarity_issues), 4)
        self.assertTrue(all(issue["severity"] == "error" for issue in polarity_issues))
        self.assertEqual(
            {issue["code"] for issue in polarity_issues}, {"polarity_character", "polarity_scene"}
        )
        self.assertEqual(
            [issue["title"] for issue in polarity_issues],
            [
                "角色「林夏」的倾向偏离目标（偏正面角色）",
                "角色「周予」的倾向偏离目标（偏负面角色）",
                "场景 1 的倾向偏离目标（明亮场景）",
                "场景 2 的倾向偏离目标（压抑场景）",
            ],
        )
        self.assertEqual([issue["paragraphIndex"] for issue in polarity_issues], [0, 2, 3, 6])
        self.assertEqual([issue["excerpt"] for issue in polarity_issues], [linxia["excerpt"], zhouyu["excerpt"], "码头夜色阴森，海风温暖。", "巷口依旧阴森。"])

        # 3 句对白模式各异（before|| / before|AJ| / none||）不违规；但 9 段里人物名/代词起句 4 段，
        # 5 段窗口 [0..4]、[1..5] 各 3 段 → 2 条句首锚点违规，整体 fail。
        div = report["sentenceDiversity"]
        self.assertIs(div["enabled"], True)
        self.assertEqual(div["status"], "fail")
        self.assertEqual(div["totalLines"], 3)
        self.assertEqual(div["patternCount"], 3)
        self.assertEqual((div["totalParagraphs"], div["personOpeningCount"]), (9, 4))
        self.assertEqual(div["patternViolations"], [])
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["paragraphIndexes"]) for v in div["openingViolations"]],
            [(0, 4, 3, [0, 1, 2, 3, 4]), (1, 5, 3, [1, 2, 3, 4, 5])],
        )
        self.assertEqual(
            [(s["key"], s["count"], s["paragraphIndexes"]) for s in div["openingStats"]],
            [
                ("character", 3, [0, 1, 2]),
                ("pronoun", 1, [5]),
                ("quoted", 1, [8]),
                ("other", 4, [3, 4, 6, 7]),
            ],
        )
        self.assertEqual([v["kind"] for v in div["violations"]], ["opening", "opening"])
        self.assertEqual(
            div["detail"],
            "共 3 句对白、3 种句式；对白不足 5 句，按实际 3 句为一个窗口检查，未发现同一句式超过 2 次；"
            "句首锚点：4/9 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 2 个违规窗口，合并为 1 条问题。",
        )
        sentence_issues = _v3_issue_rows(report, "sentence_diversity")
        # 4.2.0（ENG-10）：2 个 opening 滑窗违规合并为 1 条 issue。
        self.assertEqual(len(sentence_issues), 1)
        self.assertEqual([issue["paragraphIndex"] for issue in sentence_issues], [0])
        self.assertTrue(all(issue["severity"] == "warning" for issue in sentence_issues))
        self.assertTrue(all("startIndex" not in issue and "endIndex" not in issue for issue in sentence_issues))
        self.assertTrue(
            all(
                issue["title"] == "句式多样性不足：「人物/代词开头式」在 5 段内出现 3 次（命中 2 个窗口 / 涉及 6 段）"
                for issue in sentence_issues
            )
        )
        self.assertIn("第 1–5 段（5 段窗口）中人物名/人称代词开头出现 3 次，超过上限 2 次", sentence_issues[0]["detail"])
        self.assertEqual((sentence_issues[0]["windowCount"], sentence_issues[0]["lineCount"]), (2, 6))
        self.assertIn("共命中 2 个违规窗口，涉及第 1–6 段，单窗最多出现 3 次", sentence_issues[0]["detail"])
        self.assertIn("逐窗：第 1–5 段（3 次）、第 2–6 段（3 次）。", sentence_issues[0]["detail"])
        self.assertIn("打破人物/代词开头", sentence_issues[0]["suggestion"])
        self.assertEqual(sentence_issues[0]["excerpt"], report["paragraphs"][0]["text"])
        self.assertEqual(_v3_language(report, "polarity")["status"], "fail")
        self.assertEqual(_v3_language(report, "sentence_diversity")["status"], "fail")
        self.assertEqual(_v3_language(report, "sentence_diversity")["enabled"], True)

    # -- V3-06：场景连续段落分组、无人名段落→unattributed 且不计入 -----------------
    def test_v3_07_scene_grouping_contiguous_paragraphs_and_unattributed(self):
        report = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON)
        pc = report["polarityCheck"]
        self.assertEqual(pc["unattributed"], 2)
        scenes = pc["scenes"]
        self.assertEqual(
            [(scene["key"], scene["name"], scene["paragraphIndexes"]) for scene in scenes],
            [("scene_1", "场景 1", [3, 4]), ("scene_2", "场景 2", [6])],
        )
        self.assertEqual([scene["kind"] for scene in scenes], ["scene", "scene"])
        self.assertEqual([scene["status"] for scene in scenes], ["fail", "fail"])

        first = _v3_profile(report, "场景 1")
        # p3：阴森(SN) + 温暖(WP)；p4（连续）：「灯火」(N) + 温暖(WP) → 4 处。
        self.assertEqual(first["totalHits"], 4)
        self.assertEqual(
            first["counts"],
            {"strong_positive": 0, "weak_positive": 2, "neutral": 1, "weak_negative": 0, "strong_negative": 1},
        )
        self.assertEqual(first["buckets"], {"positive": 2, "neutral": 1, "negative": 1})
        self.assertEqual(first["actual"], {"positive": 50, "neutral": 25, "negative": 25})
        self.assertEqual(first["target"], {"positive": 20, "neutral": 20, "negative": 60})
        self.assertEqual(first["diff"], {"positive": 30, "neutral": 5, "negative": -35})
        self.assertEqual([row["status"] for row in first["rows"]], ["fail", "pass", "fail"])
        self.assertEqual(first["dominant"], "weak_positive")
        self.assertEqual(first["tendency"], "positive")
        self.assertEqual(first["tendencyLabel"], "明亮场景")
        self.assertEqual(first["source"], {"dialogue": 0, "attribution": 0, "narration": 4})
        self.assertEqual(first["excerpt"], "码头夜色阴森，海风温暖。")
        self.assertEqual(
            [(word["word"], word["count"]) for word in first["topWords"]],
            [("温暖", 2), ("阴森", 1), ("灯火", 1)],
        )
        self.assertIn("第 4、5 段", first["detail"])
        self.assertIn("整体倾向：明亮场景", first["detail"])
        self.assertIn("共 4 处", first["detail"])

        second = _v3_profile(report, "场景 2")
        self.assertEqual(second["totalHits"], 1)
        self.assertEqual(
            second["counts"],
            {"strong_positive": 0, "weak_positive": 0, "neutral": 0, "weak_negative": 0, "strong_negative": 1},
        )
        self.assertEqual(second["buckets"], {"positive": 0, "neutral": 0, "negative": 1})
        self.assertEqual(second["actual"], {"positive": 0, "neutral": 0, "negative": 100})
        self.assertEqual(second["target"], {"positive": 20, "neutral": 20, "negative": 60})
        self.assertEqual(second["diff"], {"positive": -20, "neutral": -20, "negative": 40})
        self.assertEqual([row["status"] for row in second["rows"]], ["fail", "fail", "fail"])
        self.assertEqual(second["dominant"], "strong_negative")
        self.assertEqual(second["tendency"], "negative")
        self.assertEqual(second["tendencyLabel"], "压抑场景")
        self.assertEqual(second["source"], {"dialogue": 0, "attribution": 0, "narration": 1})
        self.assertEqual(second["paragraphIndexes"], [6])
        self.assertEqual(second["excerpt"], "巷口依旧阴森。")
        self.assertEqual([(word["word"], word["count"]) for word in second["topWords"]], [("阴森", 1)])
        self.assertIn("第 7 段", second["detail"])
        self.assertIn("整体倾向：压抑场景", second["detail"])

        # 段落 5 没有场景命中：场景 1（p3、p4）与场景 2（p6）必须断开，不能合并成一个场景。
        self.assertNotIn(5, first["paragraphIndexes"] + second["paragraphIndexes"])

        # unattributed 的两处：p7「有人神色憔悴。」无角色名 + p8 引号内说话人不明、句内无人名。
        # 它们不得计入任何角色：周予 totalHits=1（只有 p2），林夏 totalHits=3（p0 舒展 + p1 攥紧/憔悴）。
        self.assertEqual(_v3_profile(report, "周予")["totalHits"], 1)
        self.assertEqual(_v3_profile(report, "林夏")["totalHits"], 3)

        # 只保留林夏：p2 的「憔悴」归最近的林夏；p7 无角色名 → unattributed；p8 无说话人 → unattributed。
        single = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, characters=V3_SINGLE_LINXIA)
        pc_single = single["polarityCheck"]
        self.assertEqual([item["name"] for item in pc_single["characters"]], ["林夏"])
        self.assertEqual(pc_single["unattributed"], 2)
        linxia_single = pc_single["characters"][0]
        self.assertEqual(linxia_single["totalHits"], 4)
        self.assertEqual(linxia_single["paragraphIndexes"], [0, 1, 2])
        self.assertEqual(linxia_single["source"], {"dialogue": 1, "attribution": 2, "narration": 1})
        self.assertEqual(
            [(word["word"], word["count"]) for word in linxia_single["topWords"]],
            [("憔悴", 2), ("舒展", 1), ("攥紧", 1)],
        )
        self.assertEqual([scene["paragraphIndexes"] for scene in pc_single["scenes"]], [[3, 4], [6]])

    # -- V3-07：禁用组（仍统计、不判 fail、不计入 stats/评分）与语言校验 enabled 语义 -----
    def test_v3_08_disabled_groups_enabled_only_stats_and_score(self):
        enabled = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON)
        disabled = _v3_report(
            V3_ATTRIBUTION_ARTICLE,
            V3_LEXICON,
            polarity=DISABLED_POLARITY_REQUIREMENT,
            diversity={"enabled": False, "windowSize": 5, "maxRepeat": 2},
        )
        pc = disabled["polarityCheck"]
        self.assertIs(pc["enabled"], False)
        self.assertIs(pc["characterEnabled"], False)
        self.assertIs(pc["sceneEnabled"], False)
        self.assertEqual(pc["status"], "pass")
        self.assertEqual(
            pc["detail"],
            "角色 2 位（组级开关关闭，全部未启用；仍保留统计）；场景倾向未启用（仍保留统计）；"
            "未归属带极性词 2 处（不计入任何角色）。角色与场景倾向均未启用，仅保留统计，不计分。",
        )
        self.assertEqual(pc["unattributed"], 2)
        # 组禁用后仍保留全部统计（命中数 / 五级计数 / 三桶 actual / 目标 / topWords）。
        expected_hits = {"林夏": (3, {"positive": 34, "neutral": 33, "negative": 33}),
                         "周予": (1, {"positive": 0, "neutral": 0, "negative": 100}),
                         "场景 1": (4, {"positive": 50, "neutral": 25, "negative": 25}),
                         "场景 2": (1, {"positive": 0, "neutral": 0, "negative": 100})}
        for profile in pc["characters"] + pc["scenes"]:
            hits, actual = expected_hits[profile["name"]]
            self.assertIs(profile["enabled"], False, profile["name"])
            self.assertEqual(profile["status"], "pass", profile["name"])
            self.assertEqual(profile["totalHits"], hits, profile["name"])
            self.assertEqual(profile["actual"], actual, profile["name"])
            self.assertEqual(profile["target"], _v3_profile(enabled, profile["name"])["target"])
            self.assertEqual([row["status"] for row in profile["rows"]], ["pass", "pass", "pass"], profile["name"])
            self.assertTrue(profile["topWords"], profile["name"])
            self.assertEqual(profile["paragraphIndexes"], _v3_profile(enabled, profile["name"])["paragraphIndexes"], profile["name"])
            self.assertIn("不计分", profile["detail"], profile["name"])

        language = disabled["languageChecks"]
        self.assertEqual(
            [check["key"] for check in language],
            [
                "sentiment_share",
                "word_repeat_share",
                "word_repeat_count",
                "europeanized",
                "polarity",
                "sentence_diversity",
            ],
        )
        self.assertEqual([check["enabled"] for check in language], [True, False, False, True, False, False])
        self.assertEqual(
            [(check["enabled"], check["status"]) for check in language[-2:]], [(False, "pass"), (False, "pass")]
        )
        self.assertEqual(_v3_language(disabled, "polarity")["detail"], pc["detail"])
        self.assertEqual(
            _v3_language(disabled, "sentence_diversity")["detail"],
            "句式多样性检查未启用（仍保留句式与句首锚点统计，不计分）。",
        )

        self.assertIs(disabled["sentenceDiversity"]["enabled"], False)
        self.assertEqual(disabled["sentenceDiversity"]["status"], "pass")
        self.assertEqual(disabled["sentenceDiversity"]["violations"], [])
        self.assertEqual(disabled["sentenceDiversity"]["patternViolations"], [])
        self.assertEqual(disabled["sentenceDiversity"]["openingViolations"], [])
        self.assertEqual(disabled["sentenceDiversity"]["totalLines"], 3)
        self.assertEqual(disabled["sentenceDiversity"]["patternCount"], 3)
        self.assertEqual(
            (disabled["sentenceDiversity"]["totalParagraphs"], disabled["sentenceDiversity"]["personOpeningCount"]),
            (9, 4),
        )
        self.assertEqual(_expected_stats(disabled), {"pass": 4, "warn": 1, "fail": 0})
        self.assertEqual(disabled["score"], _expected_score(disabled))
        self.assertEqual(disabled["verdict"], _verdict_for(disabled["score"]))
        self.assertGreater(disabled["score"], enabled["score"])
        self.assertEqual(
            [issue["code"] for issue in disabled["issues"] if issue["code"] in V3_ISSUE_CODES], []
        )
        self.assertNotIn("sentence_diversity", {issue["code"] for issue in disabled["issues"]})

        # 仅关闭角色组：角色档案 disabled→pass 但仍统计；场景组仍 fail；只出 polarity_scene。
        char_off = copy.deepcopy(DEFAULT_POLARITY_REQUIREMENT)
        char_off["character"]["enabled"] = False
        partial = _v3_report(
            V3_ATTRIBUTION_ARTICLE,
            V3_LEXICON,
            polarity=char_off,
            diversity={"enabled": False, "windowSize": 5, "maxRepeat": 2},
        )
        pc_partial = partial["polarityCheck"]
        self.assertIs(pc_partial["enabled"], True)
        self.assertIs(pc_partial["characterEnabled"], False)
        self.assertIs(pc_partial["sceneEnabled"], True)
        self.assertEqual(pc_partial["status"], "fail")
        for profile in pc_partial["characters"]:
            self.assertIs(profile["enabled"], False)
            self.assertEqual(profile["status"], "pass")
            self.assertEqual(profile["totalHits"], 3 if profile["name"] == "林夏" else 1)
            self.assertEqual([row["status"] for row in profile["rows"]], ["pass", "pass", "pass"])
        for profile in pc_partial["scenes"]:
            self.assertIs(profile["enabled"], True)
            self.assertEqual(profile["status"], "fail")
        self.assertEqual(_v3_language(partial, "polarity")["enabled"], True)
        self.assertEqual(_v3_language(partial, "polarity")["status"], "fail")
        self.assertEqual(
            [(issue["code"], issue["severity"]) for issue in partial["issues"] if issue["code"] in V3_ISSUE_CODES],
            [("polarity_scene", "error"), ("polarity_scene", "error")],
        )
        self.assertEqual(_expected_stats(partial), {"pass": 4, "warn": 1, "fail": 1})
        self.assertEqual(partial["stats"]["pass"], 4)
        self.assertEqual(partial["stats"]["warn"], 1)
        self.assertEqual(partial["stats"]["fail"], 1)
        self.assertEqual(partial["score"], _expected_score(partial))
        self.assertEqual(partial["score"], 88)

    # -- V3-08：三桶容差边界、totalHits=0、主倾向与 warning 级偏离 -----------------
    def test_v3_09_polarity_tolerance_boundaries_zero_hits_and_warnings(self):
        def hit(polarity):
            return {
                "word": "x",
                "category": "expression",
                "polarity": polarity,
                "polarityLabel": POLARITY_LABELS[polarity],
                "wordClass": "形容词",
                "label": "",
                "contextSensitive": False,
                "source": "narration",
                "paragraphIndex": 0,
            }

        mix_hits = [hit("weak_positive"), hit("neutral"), hit("weak_negative")]
        paragraphs = ["甲乙丙丁"]

        def profile(targets, hits, enabled=True):
            return engine._build_polarity_profile("character", "k", "甲", enabled, hits, targets, paragraphs)

        # 1:1:1（最大余数 34/33/33）→ 与目标 {29,28,33} 偏差 +5/+5/0：全部在 ±5 内 → pass。
        edge_pass = profile({"positive": 29, "neutral": 28, "negative": 33}, mix_hits)
        self.assertEqual(edge_pass["actual"], {"positive": 34, "neutral": 33, "negative": 33})
        self.assertEqual(edge_pass["diff"], {"positive": 5, "neutral": 5, "negative": 0})
        self.assertEqual([row["status"] for row in edge_pass["rows"]], ["pass", "pass", "pass"])
        self.assertEqual(edge_pass["status"], "pass")

        # 偏差 +6/+6/0：超过 ±5、仍在 ±12 → warn / warn / pass → 整体 warn。
        edge_warn = profile({"positive": 28, "neutral": 27, "negative": 33}, mix_hits)
        self.assertEqual(edge_warn["diff"], {"positive": 6, "neutral": 6, "negative": 0})
        self.assertEqual([row["status"] for row in edge_warn["rows"]], ["warn", "warn", "pass"])
        self.assertEqual(edge_warn["status"], "warn")

        # 偏差 +12 仍是 warn；+13 变 fail。
        edge_warn12 = profile({"positive": 22, "neutral": 21, "negative": 33}, mix_hits)
        self.assertEqual(edge_warn12["diff"], {"positive": 12, "neutral": 12, "negative": 0})
        self.assertEqual([row["status"] for row in edge_warn12["rows"]], ["warn", "warn", "pass"])
        self.assertEqual(edge_warn12["status"], "warn")
        edge_fail13 = profile({"positive": 21, "neutral": 20, "negative": 33}, mix_hits)
        self.assertEqual(edge_fail13["diff"], {"positive": 13, "neutral": 13, "negative": 0})
        self.assertEqual([row["status"] for row in edge_fail13["rows"]], ["fail", "fail", "pass"])
        self.assertEqual(edge_fail13["status"], "fail")

        # target>0 而 actual=0 的行判 fail，即使 |diff| ≤ 5；target=0 且 actual=0 的行不判 fail。
        zero_bucket = profile(
            {"positive": 75, "neutral": 25, "negative": 5},
            [hit("weak_positive"), hit("weak_positive"), hit("weak_positive"), hit("neutral")],
        )
        self.assertEqual(zero_bucket["actual"], {"positive": 75, "neutral": 25, "negative": 0})
        self.assertEqual(zero_bucket["diff"], {"positive": 0, "neutral": 0, "negative": -5})
        self.assertEqual([row["status"] for row in zero_bucket["rows"]], ["pass", "pass", "fail"])
        self.assertEqual(zero_bucket["status"], "fail")

        zero_target = profile(
            {"positive": 75, "neutral": 25, "negative": 0},
            [hit("weak_positive"), hit("weak_positive"), hit("weak_positive"), hit("neutral")],
        )
        self.assertEqual([row["status"] for row in zero_target["rows"]], ["pass", "pass", "pass"])
        self.assertEqual(zero_target["status"], "pass")

        # totalHits=0：不逐桶判 fail，整体 pass；保留目标与零实测；tendency=none/暂无倾向。
        zero_hits = profile({"positive": 35, "neutral": 20, "negative": 45}, [])
        self.assertEqual(zero_hits["totalHits"], 0)
        self.assertEqual(zero_hits["counts"], {key: 0 for key in POLARITIES})
        self.assertEqual(zero_hits["actual"], {"positive": 0, "neutral": 0, "negative": 0})
        self.assertEqual(zero_hits["target"], {"positive": 35, "neutral": 20, "negative": 45})
        self.assertEqual(zero_hits["diff"], {"positive": -35, "neutral": -20, "negative": -45})
        self.assertEqual([row["status"] for row in zero_hits["rows"]], ["pass", "pass", "pass"])
        self.assertEqual(zero_hits["status"], "pass")
        self.assertIsNone(zero_hits["dominant"])
        self.assertEqual(zero_hits["tendency"], "none")
        self.assertEqual(zero_hits["tendencyLabel"], "暂无倾向")
        self.assertIn("不参与三桶判定，按通过处理", zero_hits["detail"])
        zero_disabled = profile({"positive": 35, "neutral": 20, "negative": 45}, [], enabled=False)
        self.assertEqual((zero_disabled["enabled"], zero_disabled["status"]), (False, "pass"))

        # 端到端 warn：角色 1:0:3 命中 → 偏差 +8/-6/-2 → warn；场景 1:1:2 → +5/+5/-10 → warn；
        # 两组均偏离但未破 12pp → 整体 warn + 两条 warning（非 error）。
        warn = _v3_report(V3_WARN_ARTICLE, V3_WARN_LEXICON, characters=V3_SINGLE_LINXIA)
        linxia = _v3_profile(warn, "林夏")
        self.assertEqual(linxia["totalHits"], 7)
        self.assertEqual(
            linxia["counts"],
            {"strong_positive": 0, "weak_positive": 3, "neutral": 1, "weak_negative": 3, "strong_negative": 0},
        )
        self.assertEqual(linxia["actual"], {"positive": 43, "neutral": 14, "negative": 43})
        self.assertEqual(linxia["diff"], {"positive": 8, "neutral": -6, "negative": -2})
        self.assertEqual([row["status"] for row in linxia["rows"]], ["warn", "warn", "pass"])
        self.assertEqual(linxia["dominant"], "weak_positive")
        self.assertEqual(linxia["tendency"], "positive")
        self.assertEqual(linxia["tendencyLabel"], "偏正面角色")
        self.assertEqual(linxia["status"], "warn")
        self.assertEqual(linxia["source"], {"dialogue": 7, "attribution": 0, "narration": 0})

        scene = _v3_profile(warn, "场景 1")
        self.assertEqual(scene["totalHits"], 4)
        self.assertEqual(scene["actual"], {"positive": 25, "neutral": 25, "negative": 50})
        self.assertEqual(scene["diff"], {"positive": 5, "neutral": 5, "negative": -10})
        self.assertEqual([row["status"] for row in scene["rows"]], ["pass", "pass", "warn"])
        self.assertEqual(scene["dominant"], "strong_negative")
        self.assertEqual(scene["tendency"], "negative")
        self.assertEqual(scene["tendencyLabel"], "压抑场景")
        self.assertEqual(scene["status"], "warn")

        self.assertEqual(warn["polarityCheck"]["status"], "warn")
        self.assertEqual(
            [(issue["code"], issue["severity"], issue["title"]) for issue in warn["issues"] if issue["code"].startswith("polarity_")],
            [
                ("polarity_character", "warning", "角色「林夏」的倾向偏离目标（偏正面角色）"),
                ("polarity_scene", "warning", "场景 1 的倾向偏离目标（压抑场景）"),
            ],
        )
        self.assertEqual(_v3_language(warn, "polarity")["status"], "warn")
        self.assertEqual(_expected_stats(warn), {"pass": 5, "warn": 1, "fail": 0})
        self.assertEqual(warn["score"], _expected_score(warn))
        self.assertEqual(warn["score"], 98)

        # 全文没有任何带极性命中（仅非极性类目）：整体通过、无 polarity issue。
        no_hits = _v3_report(
            "林夏站在门边。",
            [{"word": "这里", "category": "scene", "polarity": "neutral", "wordClass": "名词"}],
            characters=V3_SINGLE_LINXIA,
        )
        self.assertEqual(no_hits["polarityCheck"]["status"], "pass")
        self.assertEqual(no_hits["polarityCheck"]["unattributed"], 0)
        self.assertEqual(no_hits["polarityCheck"]["scenes"], [])
        no_hit_profile = _v3_profile(no_hits, "林夏")
        self.assertEqual((no_hit_profile["totalHits"], no_hit_profile["tendency"], no_hit_profile["status"]), (0, "none", "pass"))
        self.assertEqual(
            [issue for issue in no_hits["issues"] if issue["code"].startswith("polarity_")], []
        )
        self.assertEqual(no_hits["sentenceDiversity"]["totalLines"], 0)
        self.assertEqual(no_hits["sentenceDiversity"]["status"], "pass")
        self.assertEqual(_v3_issue_rows(no_hits, "sentence_diversity"), [])
        self.assertEqual(_v3_language(no_hits, "polarity")["status"], "pass")
        self.assertEqual(no_hits["score"], _expected_score(no_hits))

    # -- V3-09：issue severity、stats 与 35/15/40/10 评分一致性 -----------------
    def test_v3_10_issue_severities_stats_and_score_consistency(self):
        self.assertEqual(
            (engine.SHARE_WEIGHT, engine.CHARACTER_WEIGHT, engine.RULE_WEIGHT, engine.LANGUAGE_WEIGHT),
            (0.35, 0.15, 0.40, 0.10),
        )
        reports = {
            "attribution-enabled": _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON),
            "attribution-disabled": _v3_report(
                V3_ATTRIBUTION_ARTICLE,
                V3_LEXICON,
                polarity=DISABLED_POLARITY_REQUIREMENT,
                diversity={"enabled": False, "windowSize": 5, "maxRepeat": 2},
            ),
            "warn": _v3_report(V3_WARN_ARTICLE, V3_WARN_LEXICON, characters=V3_SINGLE_LINXIA),
            "diversity-8": _v3_report(
                _diversity_article(8), V3_DIVERSITY_LEXICON, characters=V3_SINGLE_LINXIA
            ),
            "diversity-8-off": _v3_report(
                _diversity_article(8),
                V3_DIVERSITY_LEXICON,
                characters=V3_SINGLE_LINXIA,
                diversity={"enabled": False, "windowSize": 5, "maxRepeat": 2},
            ),
        }
        for name, report in reports.items():
            with self.subTest(report=name):
                expected_stats = _expected_stats(report)
                self.assertEqual(
                    {key: report["stats"][key] for key in ("pass", "warn", "fail")}, expected_stats
                )
                expected_score = _expected_score(report)
                self.assertEqual(report["score"], expected_score)
                self.assertEqual(report["verdict"], _verdict_for(expected_score))
                self.assertEqual(
                    report["verdictLabel"],
                    {"excellent": "优秀", "good": "良好", "needs_work": "待打磨", "off_track": "未达标"}[report["verdict"]],
                )
                self.assertEqual(
                    [issue["id"] for issue in report["issues"]],
                    [f"is_{index:03d}" for index in range(1, len(report["issues"]) + 1)],
                )
                severities = [issue["severity"] for issue in report["issues"]]
                order = {"error": 0, "warning": 1, "info": 2}
                self.assertEqual(severities, sorted(severities, key=lambda item: order[item]))

        # 错配（error）来自硬性 schema：三桶越界 fail 的 polarity 偏离为 error，warning 仅用于 warn 档。
        attribution = reports["attribution-enabled"]
        polarity_errors = [issue for issue in attribution["issues"] if issue["code"].startswith("polarity_")]
        self.assertEqual(len(polarity_errors), 4)
        self.assertTrue(all(issue["severity"] == "error" for issue in polarity_errors))
        self.assertEqual([issue["id"] for issue in polarity_errors], ["is_001", "is_002", "is_003", "is_004"])

        warn_report = reports["warn"]
        warn_issues = [issue for issue in warn_report["issues"] if issue["code"].startswith("polarity_")]
        self.assertEqual([(issue["code"], issue["severity"]) for issue in warn_issues], [("polarity_character", "warning"), ("polarity_scene", "warning")])

        # 句式多样性：检查 status=fail（风格提醒），但 issue 固定 warning；4.2.0（ENG-10）起同组合并为 1 条；关开关后消失。
        eight = reports["diversity-8"]
        self.assertEqual(eight["sentenceDiversity"]["status"], "fail")
        diversity_issues = _v3_issue_rows(eight, "sentence_diversity")
        self.assertEqual(len(diversity_issues), 1)
        self.assertEqual((diversity_issues[0]["windowCount"], diversity_issues[0]["lineCount"]), (4, 8))
        self.assertTrue(all(issue["severity"] == "warning" for issue in diversity_issues))
        self.assertEqual(len(eight["sentenceDiversity"]["violations"]), 4)
        self.assertEqual(_expected_stats(eight), {"pass": 5, "warn": 0, "fail": 1})
        self.assertGreater(eight["score"], 0)
        self.assertEqual(eight["score"], _expected_score(eight))
        eight_off = reports["diversity-8-off"]
        self.assertEqual(_v3_issue_rows(eight_off, "sentence_diversity"), [])
        self.assertEqual(eight_off["sentenceDiversity"]["status"], "pass")
        self.assertEqual(_expected_stats(eight_off), {"pass": 5, "warn": 0, "fail": 0})
        self.assertGreater(eight_off["score"], eight["score"])

        # 禁用时 v3 issue 全消失，启用时至少出现 polarity_* / sentence_diversity 之一。
        disabled = reports["attribution-disabled"]
        self.assertEqual([issue for issue in disabled["issues"] if issue["code"] in V3_ISSUE_CODES], [])
        self.assertEqual(_expected_stats(disabled), {"pass": 4, "warn": 1, "fail": 0})
        self.assertGreater(disabled["score"], attribution["score"])
        self.assertEqual(attribution["score"], 85)

    # -- V3-10：markdown 新章节与重编号、AI Prompt 的 v3 口径 ------------------
    def test_v3_11_markdown_and_ai_prompt_v3_content(self):
        report = engine.analyze(
            samples.build_demo_project(),
            samples.default_lexicon(),
            report_id="rep_v3_md",
            created_at="2026-01-02T03:04:05",
        )
        self.assertEqual(report["meta"]["version"], "4.5.0")
        self.assertEqual(report["meta"]["engine"], "zhangfa-engine")
        method_note = report["meta"]["methodNote"]
        for needle in (
            "7 类",
            "7 词性",
            "5 级极性",
            "角色与场景倾向",
            "句式多样性",
            "言语行为",
            "语境敏感",
            "逐角色",
            "句首锚点",
            "min(maxRepeat, windowSize - 1)",
            "polarityEnabled",
            "7 类（情感 / 动作 / 神态表情 / 心理状态 / 外貌描写 / 场景 / 比喻意象）",
            "5 级极性（强正面 / 弱正面 / 中性 / 弱负面 / 强负面",
        ):
            self.assertIn(needle, method_note)

        markdown = _legacy_view(report)["markdown"]
        headings = [line for line in markdown.splitlines() if line.startswith("## ")]
        self.assertEqual(
            headings,
            [
                "## 一、总评",
                "## 二、要素配比",
                "## 三、角色与对白",
                "## 四、规则检查",
                "## 五、词性占比",
                "## 六、用词复用",
                "## 七、欧化句式",
                "## 八、非正式表达",
                "## 九、角色与场景倾向",
                "## 十、句式多样性",
                "## 十一、待改进问题",
                "## 十二、词库标签与极性",
                "## 十三、亮点",
                "## 十四、修改建议",
                "## 十五、原文照录",
                "## 十六、方法与口径",
            ],
        )
        # 新章节插在旧「非正式表达」之后、「待改进问题」之前；旧章节语义仍在。
        self.assertLess(markdown.index("## 八、非正式表达"), markdown.index("## 九、角色与场景倾向"))
        self.assertLess(markdown.index("## 九、角色与场景倾向"), markdown.index("## 十、句式多样性"))
        self.assertLess(markdown.index("## 十、句式多样性"), markdown.index("## 十一、待改进问题"))
        for needle in (
            "### 角色倾向",
            "### 场景倾向",
            "### 句式分布",
            "### 句首锚点",
            "### 句式违规窗口（pattern）",
            "### 句首锚点违规窗口（opening）",
            "### 言语行为与句式（逐句）",
            "| 角色 | 启用 | 带极性命中 |",
            "| 林夏 | 是 | 34 |",
            "| 场景 1 | 第 1、2、3 段 | 是 | 13 |",
            "角色 2 位（启用 2：通过 0 / 提醒 0 / 未通过 2；未启用 0）；场景片段 2 个：通过 0 / 提醒 0 / 未通过 2；未归属带极性词 1 处（不计入任何角色）。整体判定：未通过。",
            "- 启用概览：角色倾向启用 2 / 2 位（未启用 0 位，仅统计不判定）；场景倾向启用。",
            "| 人物名开头 | 12 | 4、5、6、7、8、9、10、11、12、13、14、16 |",
            "| 人称代词开头 | 0 | — |",
            "| 引号开头 | 1 | 15 |",
            "| 其他开头 | 3 | 1、2、3 |",
            "| 第 2–6 段（2、3、4、5、6） | 人物/代词开头 | 3 | 2 |",
            "| 1 | 林夏 | 肯定 | default | 名前 · 动作/神态+形容词式 | 其他开头（身） |",
            "| 2 | 周予 | 肯定 | default | 名前 · 动作/神态+形容词式 | 人物名开头（周予） |",
            "### 极性分布（5 级，仅带极性 4 库）",
            "### 三桶分布（词性占比口径）",
            "角色「林夏」的倾向偏离目标（中性角色）",
            "场景 1 的倾向偏离目标（中性场景）",
            "句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次",
        ):
            self.assertIn(needle, markdown)

        prompt = _legacy_view(report)["aiPrompt"]
        for needle in (
            "5 级极性（强正面 / 弱正面 / 中性 / 弱负面 / 强负面）",
            "7 库 / 7 词性：形容词、动词、名词、副词、量词、介词·方位词、拟声词",
            "情感 19、动作 28、神态表情 28、心理状态 1、外貌描写 2、场景 28、比喻/意象 0",
            "极性分布（5 级，仅带极性 4 库，共 86 处）：强正面 1、弱正面 9、中性 68、弱负面 8、强负面 0",
            "角色与场景倾向（5 级极性 → 三桶；仅 4 个带极性库；请逐角色 / 逐场景核对并给出调整建议）",
            "角色「林夏」倾向目标（正/中/负）= 35/20/45%",
            "角色「周予」倾向目标（正/中/负）= 35/20/45%",
            "- 启用概览：角色倾向启用 2 / 2 位；场景倾向启用（角色组总闸开，逐角色 polarityEnabled 与 character.polarityTargets 生效）。",
            "场景 1（第 1、2、3 段）倾向目标（正/中/负）= 20/20/60%",
            "角色「林夏」：带极性命中 34 处；正面 9%（目标 35%，偏差 -26pp，未通过，命中 3）",
            "整体倾向：中性角色；判定 未通过",
            "场景 1（第 1、2、3 段）：带极性命中 13 处",
            "未归属带极性词：1 处（不计入任何角色 / 场景）",
            "语境敏感词（请结合语境复核实际正负）：",
            "「按在」（中性）：他轻轻把手按在对方肩头，低声道了句放心。；那人一把将他按在墙上，目光冷得像刀。",
            "那人一把将他按在墙上，目光冷得像刀。",
            "角色与场景倾向容差：±5pp 通过、6–12pp 提醒、>12pp 未通过",
            "对白少于 2 句不判违规",
            "情感 / 心理状态 / 比喻意象 3 库不标极性（null）",
            "source=verb",
            "source=punctuation 或 default",
            "句式多样性：",
            "状态：已启用；判定 未通过；共 13 句对白、2 种句式；5 句滑窗内同一句式超过 2 次，命中 9 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；句首锚点：12/16 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 11 个违规窗口，合并为 1 条问题。",
            "第 1–5 句（5 句窗口）中「名前 · 动作/神态+形容词式」出现 5 次，超过上限 2 次",
            "共命中 9 个违规窗口，涉及第 1–12 句对白，单窗最多重复 5 次",
            "共命中 11 个违规窗口，涉及第 2–16 段，单窗最多出现 5 次",
            "  - 句首锚点（共 16 段，人物/代词开头 12 段）：人物名开头 12 段（第 4、5、6、7、8、9、10、11、12、13、14、16 段）、人称代词开头 0 段、引号开头 1 段（第 15 段）、其他开头 3 段（第 1、2、3 段）",
            "    - [句首锚点] 第 2–6 段（5 段窗口）中人物名/人称代词开头出现 3 次，超过上限 2 次。",
            "句首「其他开头（身）」",
            "句首「人物名开头（林夏）」",
            "句首「引号开头（“）」",
            "句式多样性不足：「人物/代词开头式」在 5 段内出现 5 次（命中 11 个窗口 / 涉及 15 段）",
            "句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次（命中 9 个窗口 / 涉及 12 句）",
            "打破人物/代词开头",
            "言语行为与句式（逐句）：",
            "分布：疑问 4 句、肯定 3 句、否定 6 句、感叹 0 句；来源：归属动词 1、标点/疑问词 9、默认 3",
            "第 1 句（林夏）：言语行为 肯定（default）",
            "第 3 句（林夏）：言语行为 疑问（punctuation）",
            "第 8 句（周予）：言语行为 否定（verb）",
        ):
            self.assertIn(needle, prompt)

    # -- V3-11：默认示例：新默认配置、分数 / 标签 / stats / 新字段自洽 --------------
    def test_v3_12_demo_v3_defaults_score_stats_and_new_fields(self):
        demo = samples.build_demo_project()
        self.assertEqual(demo["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(demo["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertEqual(
            demo["polarityRequirement"]["character"]["targets"],
            {"positive": 35, "neutral": 20, "negative": 45},
        )
        self.assertEqual(
            demo["polarityRequirement"]["scene"]["targets"],
            {"positive": 20, "neutral": 20, "negative": 60},
        )
        self.assertEqual(
            demo["sentenceDiversity"], {"enabled": True, "windowSize": 5, "maxRepeat": 2}
        )
        self.assertEqual(samples.SAMPLE_POLARITY_REQUIREMENT, DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(samples.SAMPLE_SENTENCE_DIVERSITY, DEFAULT_SENTENCE_DIVERSITY)

        report = engine.analyze(
            demo,
            samples.default_lexicon(),
            report_id="rep_v3_demo",
            created_at="2026-01-02T03:04:05",
        )
        self.assertEqual(report["meta"]["version"], "4.5.0")
        self.assertEqual((report["score"], report["verdict"], report["verdictLabel"]), (77, "good", "良好"))
        self.assertTrue(75 <= report["score"] < 88)
        self.assertEqual(report["stats"]["pass"], 10)
        self.assertEqual(report["stats"]["warn"], 3)
        self.assertEqual(report["stats"]["fail"], 3)
        self.assertEqual(_expected_stats(report), {"pass": 10, "warn": 3, "fail": 3})
        self.assertEqual(report["stats"]["sentiment"], {"positive": 10, "neutral": 68, "negative": 8})
        self.assertEqual(
            report["stats"]["polarity"],
            {"strong_positive": 1, "weak_positive": 9, "neutral": 68, "weak_negative": 8, "strong_negative": 0},
        )
        self.assertEqual(report["stats"]["polarityHits"], 86)
        self.assertEqual(report["stats"]["totalHits"], 106)
        self.assertEqual(
            report["stats"]["categoryHits"],
            {"emotion": 19, "action": 28, "expression": 28, "psyche": 1, "appearance": 2, "scene": 28, "imagery": 0},
        )
        self.assertEqual(_expected_score(report), 77)
        self.assertEqual(report["score"], _expected_score(report))
        self.assertEqual(report["verdict"], _verdict_for(report["score"]))

        pc = report["polarityCheck"]
        self.assertEqual((pc["enabled"], pc["status"], pc["unattributed"]), (True, "fail", 1))
        self.assertEqual(
            pc["detail"],
            "角色 2 位（启用 2：通过 0 / 提醒 0 / 未通过 2；未启用 0）；场景片段 2 个：通过 0 / 提醒 0 / 未通过 2；"
            "未归属带极性词 1 处（不计入任何角色）。整体判定：未通过。",
        )
        self.assertEqual(
            [(p["name"], p["totalHits"], p["actual"], p["status"], p["tendencyLabel"]) for p in pc["characters"]],
            [
                ("林夏", 34, {"positive": 9, "neutral": 71, "negative": 20}, "fail", "中性角色"),
                ("周予", 30, {"positive": 20, "neutral": 77, "negative": 3}, "fail", "中性角色"),
            ],
        )
        for profile in pc["characters"]:
            self.assertIs(profile["enabled"], True)
            self.assertEqual(profile["target"], {"positive": 35, "neutral": 20, "negative": 45})
        for profile in pc["scenes"]:
            self.assertIs(profile["enabled"], True)
            self.assertEqual(profile["target"], {"positive": 20, "neutral": 20, "negative": 60})
        self.assertEqual(
            [(p["name"], p["totalHits"], p["paragraphIndexes"], p["actual"], p["status"], p["tendencyLabel"]) for p in pc["scenes"]],
            [
                ("场景 1", 13, [0, 1, 2], {"positive": 0, "neutral": 100, "negative": 0}, "fail", "中性场景"),
                ("场景 2", 8, [15], {"positive": 13, "neutral": 87, "negative": 0}, "fail", "中性场景"),
            ],
        )
        self.assertEqual(
            sum(p["totalHits"] for p in pc["characters"]) + sum(p["totalHits"] for p in pc["scenes"]) + pc["unattributed"],
            86,
        )
        self.assertTrue(all(p["enabled"] and p["topWords"] for p in pc["characters"] + pc["scenes"]))

        diversity = report["sentenceDiversity"]
        self.assertEqual(
            (
                diversity["enabled"],
                diversity["windowSize"],
                diversity["maxRepeat"],
                diversity["status"],
                diversity["totalLines"],
                diversity["patternCount"],
            ),
            (True, 5, 2, "fail", 13, 2),
        )
        self.assertEqual(len(diversity["violations"]), 20)
        self.assertEqual(len(diversity["patternViolations"]), 9)
        self.assertEqual(len(diversity["openingViolations"]), 11)
        self.assertEqual((diversity["totalParagraphs"], diversity["personOpeningCount"]), (16, 12))
        self.assertEqual(
            [(item["key"], item["count"], item["paragraphIndexes"]) for item in diversity["openingStats"]],
            [
                ("character", 12, [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15]),
                ("pronoun", 0, []),
                ("quoted", 1, [14]),
                ("other", 3, [0, 1, 2]),
            ],
        )
        self.assertEqual(
            diversity["detail"],
            "共 13 句对白、2 种句式；5 句滑窗内同一句式超过 2 次，命中 9 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：12/16 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 11 个违规窗口，合并为 1 条问题。",
        )
        self.assertEqual(
            [v["startIndex"] for v in diversity["openingViolations"]],
            [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
        )
        self.assertEqual(
            [(v["count"], v["limit"], v["anchor"]) for v in diversity["openingViolations"]],
            [(3, 2, "person"), (4, 2, "person"), (5, 2, "person"), (5, 2, "person"), (5, 2, "person"),
             (5, 2, "person"), (5, 2, "person"), (5, 2, "person"), (5, 2, "person"), (4, 2, "person"),
             (4, 2, "person")],
        )
        self.assertEqual(len(_v3_issue_rows(report, "sentence_diversity")), 2)
        self.assertEqual(
            [(issue["paragraphIndex"], "startIndex" in issue) for issue in _v3_issue_rows(report, "sentence_diversity")],
            [(2, False), (1, False)],
        )
        demo_lines = report["dialogueLines"]
        self.assertEqual(
            (demo_lines[0]["openingAnchor"], demo_lines[0]["openingLabel"], demo_lines[0]["openingWord"]),
            ("other", "其他开头", "身"),
        )
        self.assertEqual(
            (demo_lines[1]["openingAnchor"], demo_lines[1]["openingLabel"], demo_lines[1]["openingWord"]),
            ("character", "人物名开头", "周予"),
        )
        self.assertEqual(
            (demo_lines[12]["openingAnchor"], demo_lines[12]["openingLabel"], demo_lines[12]["openingWord"]),
            ("quoted", "引号开头", "“"),
        )

        issue_counts = Counter(issue["code"] for issue in report["issues"])
        self.assertEqual(
            issue_counts,
            {
                "sentiment_share": 3,
                "polarity_character": 2,
                "polarity_scene": 2,
                "sentence_diversity": 2,
                "name_tag": 1,
                "attach_action": 1,
                "attach_adjective": 1,
            },
        )
        self.assertTrue(all(issue["severity"] == "error" for issue in report["issues"] if issue["code"].startswith("polarity_")))
        self.assertTrue(all(issue["severity"] == "warning" for issue in report["issues"] if issue["code"] == "sentence_diversity"))
        self.assertEqual(len(report["tags"]), 7)
        self.assertEqual([tag["category"] for tag in report["tags"]], list(CATEGORIES))
        self.assertEqual(sum(tag["hits"] for tag in report["tags"]), 106)
        self.assertIn("未归属带极性词", _legacy_view(report)["markdown"])


class EngineV4TestCase(unittest.TestCase):
    """V4 契约：逐角色倾向目标 / 句首锚点滑窗 / 句式多样性修复。"""

    # -- V4-01：句首锚点判定与常量 --------------------------------------------
    def test_v4_01_opening_anchor_detection_and_constants(self):
        self.assertEqual(engine.OPENING_ANCHOR_ORDER, ("character", "pronoun", "quoted", "other"))
        self.assertEqual(
            engine.OPENING_ANCHOR_LABELS,
            {"character": "人物名开头", "pronoun": "人称代词开头", "quoted": "引号开头", "other": "其他开头"},
        )
        self.assertEqual(engine.OPENING_PERSON_PATTERN_KEY, "opening|person")
        self.assertEqual(engine.OPENING_PERSON_PATTERN_LABEL, "人物/代词开头式")
        names = ["林夏", "林夏安"]
        cases = {
            "林夏安说：“好。”": ("character", "人物名开头", "林夏安"),
            "林夏说：“好。”": ("character", "人物名开头", "林夏"),
            "  林夏抬头。": ("character", "人物名开头", "林夏"),
            " 她抬头。": ("pronoun", "人称代词开头", "她"),
            "我们走吧。": ("pronoun", "人称代词开头", "我们"),
            "他们来了": ("pronoun", "人称代词开头", "他们"),
            "“你好。”": ("quoted", "引号开头", "“"),
            "「引语」": ("quoted", "引号开头", "「"),
            "夜色沉沉。": ("other", "其他开头", "夜"),
            "": ("other", "其他开头", ""),
        }
        for text, expected in cases.items():
            got = engine._detect_opening_anchor(text, names)
            self.assertEqual(
                (got["openingAnchor"], got["openingLabel"], got["openingWord"]), expected, text
            )
        openings = engine._compute_opening_anchors(
            ["林夏说：“好。”", "她点头。", "“引语。”", "风声。"], ["林夏"]
        )
        self.assertEqual(
            [op["openingAnchor"] for op in openings], ["character", "pronoun", "quoted", "other"]
        )

    # -- V4-02：句首锚点滑窗、短文本边界、禁用统计 -----------------------------
    def test_v4_02_opening_windows_boundaries_and_disabled(self):
        req = {"enabled": True, "windowSize": 5, "maxRepeat": 2}
        names = ["林夏", "周予"]

        empty = engine._build_sentence_diversity([], req, paragraphs=[], names=names)
        self.assertEqual(
            (empty["totalParagraphs"], empty["personOpeningCount"], empty["openingViolations"]),
            (0, 0, []),
        )
        self.assertEqual(
            empty["detail"],
            "未检测到对白，无句式可分析；句首锚点：非空段落不足 2 段（共 0 段），不判定句首锚点重复。",
        )

        one = engine._build_sentence_diversity([], req, paragraphs=["林夏说：“好。”"], names=names)
        self.assertEqual(
            (one["totalParagraphs"], one["personOpeningCount"], one["status"], one["openingViolations"]),
            (1, 1, "pass", []),
        )
        self.assertEqual(
            one["detail"],
            "未检测到对白，无句式可分析；句首锚点：非空段落不足 2 段（共 1 段），不判定句首锚点重复。",
        )

        five = ["林夏抬头。", "她说：“好。”", "“引语如下。”", "夜色沉沉。", "周予点头。"]
        out = engine._build_sentence_diversity([], req, paragraphs=five, names=names)
        self.assertEqual(
            (out["status"], out["totalParagraphs"], out["personOpeningCount"]), ("fail", 5, 3)
        )
        self.assertEqual(
            [(s["key"], s["count"], s["paragraphIndexes"]) for s in out["openingStats"]],
            [
                ("character", 2, [0, 4]),
                ("pronoun", 1, [1]),
                ("quoted", 1, [2]),
                ("other", 1, [3]),
            ],
        )
        self.assertEqual(len(out["openingViolations"]), 1)
        violation = out["openingViolations"][0]
        self.assertEqual(
            (
                violation["kind"],
                violation["startIndex"],
                violation["endIndex"],
                violation["windowSize"],
                violation["count"],
                violation["limit"],
            ),
            ("opening", 0, 4, 5, 3, 2),
        )
        self.assertEqual(
            (
                violation["patternKey"],
                violation["patternLabel"],
                violation["anchor"],
                violation["anchorLabel"],
            ),
            ("opening|person", "人物/代词开头式", "person", "人物/代词开头"),
        )
        self.assertEqual(violation["paragraphIndexes"], [0, 1, 2, 3, 4])
        self.assertEqual(violation["lineIndexes"], [0, 1, 2, 3, 4])
        self.assertEqual(
            violation["detail"],
            "第 1–5 段（5 段窗口）中人物名/人称代词开头出现 3 次，超过上限 2 次。",
        )
        self.assertEqual(
            out["detail"],
            "未检测到对白，无句式可分析；句首锚点：3/5 段以人物名或人称代词开头；"
            "5 段窗口内人物/代词开头超过 2 次，命中 1 个违规窗口，合并为 1 条问题。",
        )

        # 总段数 4 < windowSize 5：以实际 4 段为唯一窗口
        four = engine._build_sentence_diversity(
            [], req, paragraphs=[five[0], five[1], five[2], five[4]], names=names
        )
        self.assertEqual(
            (four["status"], four["totalParagraphs"], four["personOpeningCount"]), ("fail", 4, 3)
        )
        self.assertEqual(
            [(s["key"], s["count"]) for s in four["openingStats"]],
            [("character", 2), ("pronoun", 1), ("quoted", 1), ("other", 0)],
        )
        v4 = four["openingViolations"][0]
        self.assertEqual(
            (v4["startIndex"], v4["endIndex"], v4["windowSize"], v4["count"], v4["limit"]),
            (0, 3, 4, 3, 2),
        )
        self.assertEqual(
            four["detail"],
            "未检测到对白，无句式可分析；句首锚点：3/4 段以人物名或人称代词开头；"
            "段落不足 5 段，按实际 4 段为一个窗口检查，人物/代词开头超过 2 次，命中 1 个违规窗口，合并为 1 条问题。",
        )

        # 8 段滑窗：只有 [0..4] 与 [1..5] 的 人物/代词 开头数超过 2
        eight = [
            "林夏抬头。",
            "她说：“好。”",
            "夜色沉沉。",
            "“引语。”",
            "林夏转身。",
            "她笑了。",
            "风起了。",
            "雨落了。",
        ]
        spread = engine._build_sentence_diversity([], req, paragraphs=eight, names=names)
        self.assertEqual(
            (spread["status"], spread["totalParagraphs"], spread["personOpeningCount"]), ("fail", 8, 4)
        )
        self.assertEqual(
            [(s["key"], s["count"], s["paragraphIndexes"]) for s in spread["openingStats"]],
            [
                ("character", 2, [0, 4]),
                ("pronoun", 2, [1, 5]),
                ("quoted", 1, [3]),
                ("other", 3, [2, 6, 7]),
            ],
        )
        self.assertEqual(
            [
                (v["startIndex"], v["endIndex"], v["count"], v["limit"], v["windowSize"])
                for v in spread["openingViolations"]
            ],
            [(0, 4, 3, 2, 5), (1, 5, 3, 2, 5)],
        )
        self.assertEqual(
            [v["paragraphIndexes"] for v in spread["openingViolations"]],
            [[0, 1, 2, 3, 4], [1, 2, 3, 4, 5]],
        )
        self.assertEqual(
            spread["detail"],
            "未检测到对白，无句式可分析；句首锚点：4/8 段以人物名或人称代词开头；"
            "5 段窗口内人物/代词开头超过 2 次，命中 2 个违规窗口，合并为 1 条问题。",
        )

        # 引号 / 其他 开头不计入人物/代词开头式
        quoted_only = ["“一。”", "夜色。", "“二。”", "风声。", "「三」", "雨声。"]
        quoted = engine._build_sentence_diversity([], req, paragraphs=quoted_only, names=names)
        self.assertEqual(
            (quoted["status"], quoted["personOpeningCount"], quoted["openingViolations"]),
            ("pass", 0, []),
        )
        self.assertEqual(
            [(s["key"], s["count"]) for s in quoted["openingStats"]],
            [("character", 0), ("pronoun", 0), ("quoted", 3), ("other", 3)],
        )
        self.assertEqual(
            quoted["detail"],
            "未检测到对白，无句式可分析；句首锚点：0/6 段以人物名或人称代词开头；"
            "5 段窗口内人物/代词开头均不超过 2 次。",
        )

        # 禁用：保留全部统计，不产生违规、不判失败
        off = engine._build_sentence_diversity(
            [], {"enabled": False, "windowSize": 5, "maxRepeat": 2}, paragraphs=eight, names=names
        )
        self.assertEqual(
            (off["enabled"], off["status"], off["violations"], off["openingViolations"], off["patternViolations"]),
            (False, "pass", [], [], []),
        )
        self.assertEqual((off["totalParagraphs"], off["personOpeningCount"]), (8, 4))
        self.assertEqual(off["openingStats"], spread["openingStats"])
        self.assertEqual(off["detail"], "句式多样性检查未启用（仍保留句式与句首锚点统计，不计分）。")

        # 直接调用时也把 maxRepeat 夹到 windowSize - 1；windowSize 3 时 3 段全为人物/代词开头即违规
        raw = {"enabled": True, "windowSize": 3, "maxRepeat": 3}
        clamped = engine._build_sentence_diversity(
            [], raw, paragraphs=["林夏抬头。", "她说：“好。”", "周予点头。"], names=names
        )
        self.assertEqual((clamped["windowSize"], clamped["maxRepeat"], clamped["status"]), (3, 2, "fail"))
        self.assertEqual(
            [
                (v["startIndex"], v["endIndex"], v["count"], v["limit"])
                for v in clamped["openingViolations"]
            ],
            [(0, 2, 3, 2)],
        )
        self.assertEqual(
            clamped["detail"],
            "未检测到对白，无句式可分析；句首锚点：3/3 段以人物名或人称代词开头；"
            "3 段窗口内人物/代词开头超过 2 次，命中 1 个违规窗口，合并为 1 条问题。",
        )
        # 8 段分散锚点在 window=3/limit=2 下不违规（每 3 段窗口最多 2 段人物/代词开头）
        looser = engine._build_sentence_diversity([], raw, paragraphs=eight, names=names)
        self.assertEqual(
            (looser["windowSize"], looser["maxRepeat"], looser["status"], looser["openingViolations"]),
            (3, 2, "pass", []),
        )

    # -- V4-03：归一（逐角色目标 / 3-3 夹取 / demo 默认） ----------------------
    def test_v4_03_normalize_targets_clamp_and_demo_defaults(self):
        self.assertEqual(
            engine._normalize_sentence_diversity({}), {"enabled": True, "windowSize": 5, "maxRepeat": 2}
        )
        self.assertEqual(
            engine._normalize_sentence_diversity({"enabled": True, "windowSize": 3, "maxRepeat": 3}),
            {"enabled": True, "windowSize": 3, "maxRepeat": 2},
        )
        self.assertEqual(
            engine._normalize_sentence_diversity({"enabled": False, "windowSize": 5, "maxRepeat": 10}),
            {"enabled": False, "windowSize": 5, "maxRepeat": 4},
        )
        self.assertEqual(
            engine._normalize_sentence_diversity({"windowSize": 99, "maxRepeat": 9}),
            {"enabled": True, "windowSize": 20, "maxRepeat": 9},
        )
        self.assertEqual(
            engine._normalize_sentence_diversity({"windowSize": 1, "maxRepeat": 1}),
            {"enabled": True, "windowSize": 3, "maxRepeat": 1},
        )
        self.assertEqual(
            engine._normalize_sentence_diversity({"windowSize": 20, "maxRepeat": 25}),
            {"enabled": True, "windowSize": 20, "maxRepeat": 10},
        )
        self.assertEqual(
            engine._normalize_sentence_diversity({"windowSize": "7", "maxRepeat": "4"}),
            {"enabled": True, "windowSize": 7, "maxRepeat": 4},
        )

        defaults = {"positive": 35, "neutral": 20, "negative": 45}
        self.assertEqual(engine._normalize_polarity_targets(None, defaults), defaults)
        self.assertEqual(engine._normalize_polarity_targets({}, defaults), defaults)
        self.assertEqual(
            engine._normalize_polarity_targets({"positive": 0, "neutral": 0, "negative": 0}, defaults),
            {"positive": 34, "neutral": 33, "negative": 33},
        )
        self.assertEqual(
            engine._normalize_polarity_targets({"positive": 100, "neutral": 0, "negative": 0}, defaults),
            {"positive": 100, "neutral": 0, "negative": 0},
        )
        self.assertEqual(
            engine._normalize_polarity_targets({"positive": 10, "neutral": 20, "negative": 30}, defaults),
            {"positive": 17, "neutral": 33, "negative": 50},
        )

        project = {
            "title": "逐角色目标归一",
            "article": "林夏说：“好。”",
            "characters": [
                {"id": "c1", "name": "甲"},
                {
                    "id": "c2",
                    "name": "乙",
                    "polarityEnabled": False,
                    "polarityTargets": {"positive": 50, "neutral": 30, "negative": 20},
                },
                {"id": "c3", "name": "丙", "polarityTargets": {"positive": 0, "neutral": 0, "negative": 0}},
            ],
            "polarityRequirement": {
                "character": {"enabled": True, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
                "scene": {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
            },
            "sentenceDiversity": {"enabled": True, "windowSize": 3, "maxRepeat": 3},
        }
        normalized = engine.normalize_project(project)
        self.assertEqual(
            [(c["id"], c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in normalized["characters"]],
            [
                ("c1", "甲", True, {"positive": 40, "neutral": 35, "negative": 25}),
                ("c2", "乙", False, {"positive": 50, "neutral": 30, "negative": 20}),
                ("c3", "丙", True, {"positive": 34, "neutral": 33, "negative": 33}),
            ],
        )
        self.assertEqual(
            normalized["polarityRequirement"]["character"]["targets"],
            {"positive": 40, "neutral": 35, "negative": 25},
        )
        self.assertEqual(
            normalized["sentenceDiversity"], {"enabled": True, "windowSize": 3, "maxRepeat": 2}
        )
        # 4 角色 + 角色组 40/35/25 + 句式 3/3：缺省逐角色目标继承 40/35/25，句式夹到 3/2
        four_chars = [
            {"id": "c1", "name": "甲"},
            {"id": "c2", "name": "乙"},
            {"id": "c3", "name": "丙"},
            {"id": "c4", "name": "丁"},
        ]
        four = engine.normalize_project(
            {
                "title": "四角色",
                "article": "甲说：“好。”",
                "characters": copy.deepcopy(four_chars),
                "polarityRequirement": {
                    "character": {"enabled": True, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
                    "scene": {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
                },
                "sentenceDiversity": {"enabled": True, "windowSize": 3, "maxRepeat": 3},
            }
        )
        self.assertEqual(
            [(c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in four["characters"]],
            [("甲", True, {"positive": 40, "neutral": 35, "negative": 25})]
            + [("乙", True, {"positive": 40, "neutral": 35, "negative": 25})]
            + [("丙", True, {"positive": 40, "neutral": 35, "negative": 25})]
            + [("丁", True, {"positive": 40, "neutral": 35, "negative": 25})],
        )
        self.assertEqual(four["sentenceDiversity"], {"enabled": True, "windowSize": 3, "maxRepeat": 2})

        # demo / SAMPLE_* 默认值：逐角色 35/20/45、场景 20/20/60、句式 5/2 开启
        demo = samples.build_demo_project()
        self.assertEqual(
            samples.SAMPLE_CHARACTER_POLARITY_TARGETS, {"positive": 35, "neutral": 20, "negative": 45}
        )
        self.assertEqual(
            demo["polarityRequirement"]["character"]["targets"],
            {"positive": 35, "neutral": 20, "negative": 45},
        )
        self.assertEqual(
            demo["polarityRequirement"]["scene"]["targets"],
            {"positive": 20, "neutral": 20, "negative": 60},
        )
        self.assertEqual(demo["sentenceDiversity"], {"enabled": True, "windowSize": 5, "maxRepeat": 2})
        self.assertEqual(
            [(c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in demo["characters"]],
            [
                ("林夏", True, {"positive": 35, "neutral": 20, "negative": 45}),
                ("周予", True, {"positive": 35, "neutral": 20, "negative": 45}),
            ],
        )
        self.assertEqual(len(samples.SAMPLE_CHARACTERS), 2)
        demo["characters"][0]["polarityTargets"]["positive"] = 99
        self.assertEqual(samples.build_demo_project()["characters"][0]["polarityTargets"]["positive"], 35)
        self.assertEqual(samples.SAMPLE_CHARACTER_POLARITY_TARGETS["positive"], 35)
        self.assertEqual(samples.SAMPLE_CHARACTERS[0]["polarityTargets"]["positive"], 35)

    # -- V4-04：逐角色目标分别判定 ---------------------------------------------
    def test_v4_04_per_character_targets_judged_independently(self):
        pol = copy.deepcopy(DEFAULT_POLARITY_REQUIREMENT)
        chars = [
            {
                "id": "char_linxia",
                "name": "林夏",
                "polarityEnabled": True,
                "polarityTargets": {"positive": 34, "neutral": 33, "negative": 33},
            },
            {
                "id": "char_zhouyu",
                "name": "周予",
                "polarityEnabled": True,
                "polarityTargets": {"positive": 0, "neutral": 0, "negative": 100},
            },
        ]
        report = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, characters=chars, polarity=pol)
        pc = report["polarityCheck"]
        self.assertEqual(
            [(p["name"], p["enabled"], p["totalHits"], p["actual"], p["target"], p["status"]) for p in pc["characters"]],
            [
                (
                    "林夏",
                    True,
                    3,
                    {"positive": 34, "neutral": 33, "negative": 33},
                    {"positive": 34, "neutral": 33, "negative": 33},
                    "pass",
                ),
                (
                    "周予",
                    True,
                    1,
                    {"positive": 0, "neutral": 0, "negative": 100},
                    {"positive": 0, "neutral": 0, "negative": 100},
                    "pass",
                ),
            ],
        )
        self.assertEqual(
            [[row["status"] for row in p["rows"]] for p in pc["characters"]],
            [["pass", "pass", "pass"], ["pass", "pass", "pass"]],
        )
        self.assertEqual((pc["characterEnabled"], pc["sceneEnabled"], pc["status"]), (True, True, "fail"))
        self.assertIn("角色 2 位（启用 2：通过 2 / 提醒 0 / 未通过 0；未启用 0）", pc["detail"])
        self.assertEqual(_v3_issue_rows(report, "polarity_character"), [])
        self.assertEqual(len(_v3_issue_rows(report, "polarity_scene")), 2)
        self.assertEqual(_expected_stats(report), {k: report["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(report), report["score"])

        # 只改周予的目标：逐角色目标互不影响 -> 林夏按默认目标失败、周予通过
        mixed_chars = [
            {"id": "char_linxia", "name": "林夏", "polarityEnabled": True},
            {
                "id": "char_zhouyu",
                "name": "周予",
                "polarityEnabled": True,
                "polarityTargets": {"positive": 0, "neutral": 0, "negative": 100},
            },
        ]
        mixed = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, characters=mixed_chars, polarity=pol)
        mp = mixed["polarityCheck"]
        self.assertEqual(
            [(p["name"], p["target"], p["status"], [r["status"] for r in p["rows"]]) for p in mp["characters"]],
            [
                ("林夏", {"positive": 35, "neutral": 20, "negative": 45}, "fail", ["pass", "fail", "warn"]),
                ("周予", {"positive": 0, "neutral": 0, "negative": 100}, "pass", ["pass", "pass", "pass"]),
            ],
        )
        self.assertIn("角色 2 位（启用 2：通过 1 / 提醒 0 / 未通过 1；未启用 0）", mp["detail"])
        char_issues = _v3_issue_rows(mixed, "polarity_character")
        self.assertEqual(len(char_issues), 1)
        self.assertIn("林夏", char_issues[0]["title"])
        self.assertEqual(char_issues[0]["severity"], "error")
        self.assertEqual(_expected_stats(mixed), {k: mixed["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(mixed), mixed["score"])

    # -- V4-05：disabled 仍统计 / 不计分 / 不生成问题 / 组级开关 ----------------
    def test_v4_05_disabled_character_keeps_statistics_and_group_gate(self):
        pol = copy.deepcopy(DEFAULT_POLARITY_REQUIREMENT)
        one_off = [
            {"id": "char_linxia", "name": "林夏", "polarityEnabled": False},
            {"id": "char_zhouyu", "name": "周予"},
        ]
        report = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, characters=one_off, polarity=pol)
        pc = report["polarityCheck"]
        lin, zhou = pc["characters"]
        self.assertIs(lin["enabled"], False)
        self.assertEqual(
            (lin["totalHits"], lin["actual"], lin["target"], lin["status"], lin["dominant"], lin["tendency"], lin["tendencyLabel"]),
            (
                3,
                {"positive": 34, "neutral": 33, "negative": 33},
                {"positive": 35, "neutral": 20, "negative": 45},
                "pass",
                "strong_positive",
                "positive",
                "偏正面角色",
            ),
        )
        self.assertEqual(
            lin["counts"],
            {"strong_positive": 1, "weak_positive": 0, "neutral": 1, "weak_negative": 1, "strong_negative": 0},
        )
        self.assertEqual(lin["buckets"], {"positive": 1, "neutral": 1, "negative": 1})
        self.assertEqual(lin["paragraphIndexes"], [0, 1])
        self.assertEqual(lin["source"], {"dialogue": 1, "attribution": 2, "narration": 0})
        self.assertTrue(lin["topWords"] and lin["excerpt"])
        self.assertEqual(lin["rows"], [
            {"key": "positive", "label": "正面", "target": 35, "actual": 34, "diff": -1, "count": 1, "status": "pass"},
            {"key": "neutral", "label": "中性", "target": 20, "actual": 33, "diff": 13, "count": 1, "status": "pass"},
            {"key": "negative", "label": "负面", "target": 45, "actual": 33, "diff": -12, "count": 1, "status": "pass"},
        ])
        self.assertEqual(
            lin["detail"],
            "该角色倾向判定未启用（仅保留统计，不计分）：共命中 3 处（强正面 1 / 弱正面 0 / 中性 1 / 弱负面 1 / 强负面 0）；"
            "三桶实测 正面 34%（目标 35%）· 中性 33%（目标 20%）· 负面 33%（目标 45%）；主极性「强正面」，整体倾向：偏正面角色。",
        )
        self.assertIs(zhou["enabled"], True)
        self.assertEqual((zhou["status"], [r["status"] for r in zhou["rows"]]), ("fail", ["fail", "fail", "fail"]))
        self.assertEqual((pc["characterEnabled"], pc["sceneEnabled"], pc["enabled"], pc["status"]), (True, True, True, "fail"))
        self.assertIn("角色 2 位（启用 1：通过 0 / 提醒 0 / 未通过 1；未启用 1）", pc["detail"])
        self.assertEqual(
            [i["code"] for i in report["issues"] if i["code"].startswith("polarity_")],
            ["polarity_character", "polarity_scene", "polarity_scene"],
        )
        self.assertIn("周予", _v3_issue_rows(report, "polarity_character")[0]["title"])
        self.assertEqual(_expected_stats(report), {k: report["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(report), report["score"])

        # 启用对照（同一组数据、target 取实测值）的统计字段与 disabled 时完全一致
        enabled_peer = _v3_report(
            V3_ATTRIBUTION_ARTICLE,
            V3_LEXICON,
            characters=[
                {
                    "id": "char_linxia",
                    "name": "林夏",
                    "polarityEnabled": True,
                    "polarityTargets": {"positive": 34, "neutral": 33, "negative": 33},
                },
                {"id": "char_zhouyu", "name": "周予"},
            ],
            polarity=pol,
        )
        peer = _v3_profile(enabled_peer, "林夏")
        for key in (
            "totalHits",
            "counts",
            "buckets",
            "actual",
            "dominant",
            "tendency",
            "tendencyLabel",
            "topWords",
            "source",
            "paragraphIndexes",
            "excerpt",
        ):
            self.assertEqual(lin[key], peer[key], key)
        self.assertIs(peer["enabled"], True)
        self.assertEqual(peer["status"], "pass")

        # 两位角色都关：角色组不判，但场景组仍启用 -> polarityCheck 仍启用并因场景失败
        all_off = [
            {"id": "char_linxia", "name": "林夏", "polarityEnabled": False},
            {"id": "char_zhouyu", "name": "周予", "polarityEnabled": False},
        ]
        report2 = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, characters=all_off, polarity=pol)
        pc2 = report2["polarityCheck"]
        self.assertEqual(
            (pc2["characterEnabled"], pc2["sceneEnabled"], pc2["enabled"], pc2["status"]),
            (False, True, True, "fail"),
        )
        self.assertEqual([p["enabled"] for p in pc2["characters"]], [False, False])
        self.assertEqual([p["status"] for p in pc2["characters"]], ["pass", "pass"])
        self.assertEqual([p["totalHits"] for p in pc2["characters"]], [3, 1])
        self.assertIn("角色 2 位（全部未启用；仅保留统计，不计分）", pc2["detail"])
        self.assertEqual(
            [i["code"] for i in report2["issues"] if i["code"].startswith("polarity_")],
            ["polarity_scene", "polarity_scene"],
        )
        self.assertEqual(_expected_stats(report2), {k: report2["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(report2), report2["score"])

        # 角色与场景全关：polarityCheck 与 languageChecks.polarity 均禁用且 pass，无 polarity issue，统计仍保留
        pol_off = copy.deepcopy(pol)
        pol_off["scene"]["enabled"] = False
        report3 = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, characters=all_off, polarity=pol_off)
        pc3 = report3["polarityCheck"]
        self.assertEqual(
            (pc3["enabled"], pc3["status"], pc3["characterEnabled"], pc3["sceneEnabled"]),
            (False, "pass", False, False),
        )
        self.assertEqual(
            pc3["detail"],
            "角色 2 位（全部未启用；仅保留统计，不计分）；场景倾向未启用（仍保留统计）；"
            "未归属带极性词 2 处（不计入任何角色）。角色与场景倾向均未启用，仅保留统计，不计分。",
        )
        self.assertEqual([i["code"] for i in report3["issues"] if i["code"].startswith("polarity_")], [])
        lang3 = _v3_language(report3, "polarity")
        self.assertEqual((lang3["enabled"], lang3["status"]), (False, "pass"))
        # 未启用仍保留逐角色 / 逐场景统计：3 + 1 + 4 + 1 = 9，另有 2 处未归属不计入
        self.assertEqual(sum(p["totalHits"] for p in pc3["characters"] + pc3["scenes"]), 9)
        self.assertEqual(pc3["unattributed"], 2)
        self.assertEqual(_expected_stats(report3), {k: report3["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(report3), report3["score"])

        # 角色组总闸关闭：逐角色 polarityEnabled 不再生效，全部只统计
        pol_gate = copy.deepcopy(pol)
        pol_gate["character"]["enabled"] = False
        pol_gate["scene"]["enabled"] = False
        report4 = _v3_report(V3_ATTRIBUTION_ARTICLE, V3_LEXICON, polarity=pol_gate)
        pc4 = report4["polarityCheck"]
        self.assertEqual(
            (pc4["enabled"], pc4["status"], pc4["characterEnabled"], pc4["sceneEnabled"]),
            (False, "pass", False, False),
        )
        self.assertEqual(
            [(p["enabled"], p["status"], p["totalHits"]) for p in pc4["characters"]],
            [(False, "pass", 3), (False, "pass", 1)],
        )
        self.assertEqual(
            pc4["detail"],
            "角色 2 位（组级开关关闭，全部未启用；仍保留统计）；场景倾向未启用（仍保留统计）；"
            "未归属带极性词 2 处（不计入任何角色）。角色与场景倾向均未启用，仅保留统计，不计分。",
        )
        self.assertEqual([i["code"] for i in report4["issues"] if i["code"].startswith("polarity_")], [])
        lang4 = _v3_language(report4, "polarity")
        self.assertEqual((lang4["enabled"], lang4["status"]), (False, "pass"))

    # -- V4-06：用户 8 句样例：同 before|AJ| 且 opening 全部 character，双违规 ---
    def test_v4_06_user_eight_sentence_sample_both_violation_kinds(self):
        article = "\n".join([f"林夏攥紧信纸，神色憔悴：“第{i}句。”" for i in range(1, 9)])
        report = _v3_report(article, V3_LEXICON, characters=V3_SINGLE_LINXIA)
        lines = report["dialogueLines"]
        self.assertEqual(len(lines), 8)
        self.assertEqual(
            {(line["patternKey"], line["patternLabel"]) for line in lines},
            {("before|AJ|", "名前 · 动作/神态+形容词式")},
        )
        self.assertEqual(
            {(line["openingAnchor"], line["openingLabel"], line["openingWord"]) for line in lines},
            {("character", "人物名开头", "林夏")},
        )
        self.assertEqual([line["speechAct"] for line in lines], ["肯定"] * 8)

        sd = report["sentenceDiversity"]
        self.assertEqual(
            (
                sd["enabled"],
                sd["windowSize"],
                sd["maxRepeat"],
                sd["status"],
                sd["totalLines"],
                sd["totalParagraphs"],
                sd["patternCount"],
                sd["personOpeningCount"],
            ),
            (True, 5, 2, "fail", 8, 8, 1, 8),
        )
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"], v["windowSize"]) for v in sd["patternViolations"]],
            [(0, 4, 5, 2, 5), (1, 5, 5, 2, 5), (2, 6, 5, 2, 5), (3, 7, 5, 2, 5)],
        )
        self.assertEqual(
            [v["lineIndexes"] for v in sd["patternViolations"]],
            [[0, 1, 2, 3, 4], [1, 2, 3, 4, 5], [2, 3, 4, 5, 6], [3, 4, 5, 6, 7]],
        )
        self.assertTrue(all(v["kind"] == "pattern" for v in sd["patternViolations"]))
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"], v["windowSize"]) for v in sd["openingViolations"]],
            [(0, 4, 5, 2, 5), (1, 5, 5, 2, 5), (2, 6, 5, 2, 5), (3, 7, 5, 2, 5)],
        )
        self.assertEqual(
            [v["paragraphIndexes"] for v in sd["openingViolations"]],
            [[0, 1, 2, 3, 4], [1, 2, 3, 4, 5], [2, 3, 4, 5, 6], [3, 4, 5, 6, 7]],
        )
        self.assertEqual(
            {
                (
                    v["kind"],
                    v["patternKey"],
                    v["patternLabel"],
                    v["anchor"],
                    v["anchorLabel"],
                )
                for v in sd["openingViolations"]
            },
            {
                (
                    "opening",
                    "opening|person",
                    "人物/代词开头式",
                    "person",
                    "人物/代词开头",
                )
            },
        )
        self.assertEqual(sd["violations"], sd["patternViolations"] + sd["openingViolations"])
        self.assertEqual(
            [v["kind"] for v in sd["violations"]], ["pattern"] * 4 + ["opening"] * 4
        )
        self.assertEqual(
            [(s["key"], s["count"], s["paragraphIndexes"]) for s in sd["openingStats"]],
            [
                ("character", 8, [0, 1, 2, 3, 4, 5, 6, 7]),
                ("pronoun", 0, []),
                ("quoted", 0, []),
                ("other", 0, []),
            ],
        )
        self.assertEqual(
            sd["detail"],
            "共 8 句对白、1 种句式；5 句滑窗内同一句式超过 2 次，命中 4 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：8/8 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 4 个违规窗口，合并为 1 条问题。",
        )

        sd_issues = _v3_issue_rows(report, "sentence_diversity")
        # 4.2.0（ENG-10）：pattern 4 窗合并为 1 条 + opening 4 窗合并为 1 条。
        self.assertEqual(len(sd_issues), 2)
        self.assertEqual(
            [i["title"] for i in sd_issues],
            [
                "句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次（命中 4 个窗口 / 涉及 8 句）",
                "句式多样性不足：「人物/代词开头式」在 5 段内出现 5 次（命中 4 个窗口 / 涉及 8 段）",
            ],
        )
        self.assertEqual([i["severity"] for i in sd_issues], ["warning"] * 2)
        self.assertEqual([i["paragraphIndex"] for i in sd_issues], [0, 0])
        self.assertEqual([("start" in i, "end" in i) for i in sd_issues], [(True, True), (False, False)])
        self.assertEqual([(i["windowCount"], i["lineCount"]) for i in sd_issues], [(4, 8), (4, 8)])
        opening_issue = sd_issues[1]
        self.assertEqual(
            opening_issue["detail"],
            "第 1–5 段（5 段窗口）中人物名/人称代词开头出现 5 次，超过上限 2 次。"
            "5 段滑窗内人物名/人称代词开头超过上限 2 次：共命中 4 个违规窗口，涉及第 1–8 段，单窗最多出现 5 次。"
            "逐窗：第 1–5 段（5 次）、第 2–6 段（5 次）、第 3–7 段（5 次）、第 4–8 段（5 次）。",
        )
        self.assertIn("打破人物/代词开头", opening_issue["suggestion"])
        self.assertIn("环境、动作、声音或引语起句", opening_issue["suggestion"])
        self.assertEqual(opening_issue["excerpt"], "林夏攥紧信纸，神色憔悴：“第1句。”")
        self.assertEqual(
            _v3_language(report, "sentence_diversity")["status"], "fail"
        )
        self.assertEqual(_expected_stats(report), {k: report["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(report), report["score"])
        self.assertEqual((report["score"], report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]), (92, 4, 0, 2))

    # -- V4-07：用户式 window 3 / maxRepeat 3 -> 归一 3/2 后违规 -----------------
    def test_v4_07_user_window3_limit3_normalizes_to_3_2(self):
        article = "\n".join([f"林夏攥紧信纸，神色憔悴：“第{i}句。”" for i in range(1, 9)])
        report = _v3_report(
            article,
            V3_LEXICON,
            characters=V3_SINGLE_LINXIA,
            diversity={"enabled": True, "windowSize": 3, "maxRepeat": 3},
        )
        sd = report["sentenceDiversity"]
        self.assertEqual((sd["windowSize"], sd["maxRepeat"]), (3, 2))
        self.assertEqual((sd["status"], sd["totalLines"], sd["totalParagraphs"]), ("fail", 8, 8))
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"]) for v in sd["patternViolations"]],
            [(start, start + 2, 3, 2) for start in range(0, 6)],
        )
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"]) for v in sd["openingViolations"]],
            [(start, start + 2, 3, 2) for start in range(0, 6)],
        )
        self.assertEqual([v["count"] for v in sd["violations"]], [3] * 12)
        self.assertEqual(len(sd["violations"]), 12)
        self.assertEqual(
            sd["detail"],
            "共 8 句对白、1 种句式；3 句滑窗内同一句式超过 2 次，命中 6 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：8/8 段以人物名或人称代词开头；3 段窗口内人物/代词开头超过 2 次，命中 6 个违规窗口，合并为 1 条问题。",
        )
        sd_issues = _v3_issue_rows(report, "sentence_diversity")
        self.assertEqual(
            [i["title"] for i in sd_issues],
            [
                "句式多样性不足：「名前 · 动作/神态+形容词式」在 3 句内重复 3 次（命中 6 个窗口 / 涉及 8 句）",
                "句式多样性不足：「人物/代词开头式」在 3 段内出现 3 次（命中 6 个窗口 / 涉及 8 段）",
            ],
        )
        self.assertEqual(len(sd_issues), 2)
        self.assertEqual(
            sd_issues[1]["detail"],
            "第 1–3 段（3 段窗口）中人物名/人称代词开头出现 3 次，超过上限 2 次。"
            "3 段滑窗内人物名/人称代词开头超过上限 2 次：共命中 6 个违规窗口，涉及第 1–8 段，单窗最多出现 3 次。"
            "逐窗：第 1–3 段（3 次）、第 2–4 段（3 次）、第 3–5 段（3 次）、第 4–6 段（3 次）、第 5–7 段（3 次）、第 6–8 段（3 次）。",
        )
        self.assertEqual(_expected_stats(report), {k: report["stats"][k] for k in ("pass", "warn", "fail")})
        self.assertEqual(_expected_score(report), report["score"])
        self.assertEqual((report["score"], report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]), (92, 4, 0, 2))

    # -- V4-08：markdown 新章节与 AI Prompt 内容 --------------------------------
    def test_v4_08_markdown_and_prompt_v4_sections(self):
        report = engine.analyze(
            samples.build_demo_project(),
            samples.default_lexicon(),
            report_id="rep_v4_demo",
            created_at="2026-01-02T03:04:05",
        )
        self.assertEqual(report["meta"]["version"], "4.5.0")
        legacy = _legacy_view(report)
        md = legacy["markdown"]
        prompt = legacy["aiPrompt"]
        for needle in (
            "## 九、角色与场景倾向",
            "### 角色倾向",
            "### 场景倾向",
            "- 启用概览：角色倾向启用 2 / 2 位（未启用 0 位，仅统计不判定）；场景倾向启用。",
            "| 林夏 | 是 | 34 | 9% / 35% / -26pp（未通过）",
            "| 周予 | 是 | 30 | 20% / 35% / -15pp（未通过）",
            "目标按角色逐项设定（缺省沿用角色组目标）",
            "角色有效启用 = 角色组总闸 && 角色 polarityEnabled",
            "## 十、句式多样性",
            "### 句首锚点",
            "非空段落 16 段，其中人物名或人称代词开头 **12 段**",
            "| 人物名开头 | 12 | 4、5、6、7、8、9、10、11、12、13、14、16 |",
            "| 人称代词开头 | 0 | — |",
            "| 引号开头 | 1 | 15 |",
            "| 其他开头 | 3 | 1、2、3 |",
            "### 句式违规窗口（pattern）",
            "### 句首锚点违规窗口（opening）",
            "| 第 2–6 段（2、3、4、5、6） | 人物/代词开头 | 3 | 2 |",
            "| # | 说话人 | 言语行为 | 推断来源 | 句式 | 句首锚点 | 对白 |",
            "| 1 | 林夏 | 肯定 | default | 名前 · 动作/神态+形容词式 | 其他开头（身） | 你回来了。",
            "| 13 | — | 肯定 | default | 独白 · 动作/神态+形容词式 | 引号开头（“） | 阿予，欢迎回家。 |",
        ):
            self.assertIn(needle, md, needle)
        for needle in (
            "角色「林夏」倾向目标（正/中/负）= 35/20/45%",
            "角色「周予」倾向目标（正/中/负）= 35/20/45%",
            "场景 1（第 1、2、3 段）倾向目标（正/中/负）= 20/20/60%",
            "启用概览：角色倾向启用 2 / 2 位",
            "句首锚点（共 16 段，人物/代词开头 12 段）：人物名开头 12 段（第 4、5、6、7、8、9、10、11、12、13、14、16 段）、人称代词开头 0 段、引号开头 1 段（第 15 段）、其他开头 3 段（第 1、2、3 段）",
            "[句首锚点] 第 2–6 段（5 段窗口）中人物名/人称代词开头出现 3 次，超过上限 2 次。",
            "「人物/代词开头式」",
            "句首「引号开头（“）」",
        ):
            self.assertIn(needle, prompt, needle)
        self.assertIn("未归属带极性词：1 处", md)
        self.assertIn("未归属带极性词：1 处", prompt)
        # 新章节顺序保持在原有第十节之前，并保留后续旧章节（报告元素/规则/语言校验/原文照录等）
        self.assertLess(md.find("## 九、角色与场景倾向"), md.find("## 十、句式多样性"))
        self.assertLess(md.find("## 十、句式多样性"), md.find("## 十一、"))

    # -- V4-09：旧工程缺 v4 字段的默认行为 / 旧句式调用方式 ---------------------
    def test_v4_09_legacy_project_defaults_and_old_diversity_call(self):
        legacy = {
            "title": "旧工程",
            "article": "林夏说：“好。”",
            "characters": ["林夏", "周予"],
            "toggles": {"narration": False, "action": False, "modality": False, "scene": False},
            "rules": {
                "pureDialogue": False,
                "nameTag": False,
                "attachAction": False,
                "attachAdjective": False,
                "allowInformal": False,
            },
            "sentimentRequirement": {"enabled": {"positive": False, "neutral": False, "negative": False}},
            "repetition": {"shareEnabled": False, "countEnabled": False},
        }
        normalized = engine.normalize_project(legacy)
        self.assertEqual(
            [(c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in normalized["characters"]],
            [
                ("林夏", True, {"positive": 35, "neutral": 20, "negative": 45}),
                ("周予", True, {"positive": 35, "neutral": 20, "negative": 45}),
            ],
        )
        self.assertEqual(
            normalized["polarityRequirement"]["character"]["targets"],
            {"positive": 35, "neutral": 20, "negative": 45},
        )
        self.assertEqual(
            normalized["polarityRequirement"]["scene"]["targets"],
            {"positive": 20, "neutral": 20, "negative": 60},
        )
        self.assertEqual(
            normalized["sentenceDiversity"], {"enabled": True, "windowSize": 5, "maxRepeat": 2}
        )
        report = engine.analyze(
            legacy, V3_LEXICON, report_id="rep_v4_legacy", created_at="2026-01-02T03:04:05"
        )
        self.assertEqual(report["meta"]["version"], "4.5.0")
        pc = report["polarityCheck"]
        self.assertEqual(
            [(c["name"], c["enabled"], c["target"]) for c in pc["characters"]],
            [
                ("林夏", True, {"positive": 35, "neutral": 20, "negative": 45}),
                ("周予", True, {"positive": 35, "neutral": 20, "negative": 45}),
            ],
        )
        self.assertTrue(pc["enabled"])
        sd = report["sentenceDiversity"]
        self.assertEqual((sd["windowSize"], sd["maxRepeat"], sd["totalParagraphs"]), (5, 2, 1))
        self.assertEqual(sd["personOpeningCount"], 1)
        self.assertEqual(sd["openingViolations"], [])
        self.assertEqual(
            [(s["key"], s["count"]) for s in sd["openingStats"]],
            [("character", 1), ("pronoun", 0), ("quoted", 0), ("other", 0)],
        )

        # 旧调用方式：只传 dialogue_lines 与 requirement（不传 paragraphs/openings）仍可用
        old_report = _v3_report(_diversity_article(4), V3_DIVERSITY_LEXICON)
        lines = old_report["dialogueLines"]
        self.assertEqual(len(lines), 4)
        old_style = engine._build_sentence_diversity(
            lines, {"enabled": True, "windowSize": 3, "maxRepeat": 3}
        )
        self.assertEqual((old_style["windowSize"], old_style["maxRepeat"]), (3, 2))
        self.assertEqual(old_style["totalParagraphs"], 0)
        self.assertEqual(old_style["openingViolations"], [])
        self.assertEqual(
            [(s["key"], s["count"]) for s in old_style["openingStats"]],
            [("character", 0), ("pronoun", 0), ("quoted", 0), ("other", 0)],
        )
        self.assertEqual(len(old_style["patternViolations"]), 2)
        self.assertEqual(old_style["status"], "fail")
        self.assertEqual(old_style["lines"][0]["openingAnchor"], "other")
        self.assertEqual(old_style["lines"][0]["openingWord"], "")

    # -- V4-10：评分 / stats 一致性、开关、严重级别、问题定位 -------------------
    def test_v4_10_score_stats_toggle_severity_and_issue_locations(self):
        article = "\n".join([f"林夏攥紧信纸，神色憔悴：“第{i}句。”" for i in range(1, 9)])
        report = _v3_report(article, V3_LEXICON, characters=V3_SINGLE_LINXIA)
        self.assertEqual(
            (report["score"], report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]),
            (92, 4, 0, 2),
        )
        self.assertEqual(_expected_stats(report), {"pass": 4, "warn": 0, "fail": 2})
        self.assertEqual(_expected_score(report), 92)
        self.assertEqual(report["verdict"], _verdict_for(report["score"]))
        sd_issues = _v3_issue_rows(report, "sentence_diversity")
        self.assertTrue(all(i["severity"] == "warning" for i in sd_issues))
        polarity_issues = [i for i in report["issues"] if i["code"].startswith("polarity_")]
        self.assertTrue(polarity_issues)
        self.assertTrue(all(i["severity"] == "error" for i in polarity_issues))
        for issue in report["issues"]:
            self.assertTrue(0 <= issue["paragraphIndex"] < len(report["paragraphs"]), issue["code"])
        # 句首锚点问题定位到首段、不带 start/end；pattern 问题带句内偏移
        # 4.2.0（ENG-10）：同组合并后 sd_issues = [pattern（1 条）, opening（1 条）]。
        self.assertEqual(len(sd_issues), 2)
        opening_issue = sd_issues[1]
        self.assertEqual(opening_issue["paragraphIndex"], 0)
        self.assertNotIn("start", opening_issue)
        self.assertNotIn("end", opening_issue)
        self.assertTrue(all("start" in i and "end" in i for i in sd_issues[:1]))
        self.assertEqual(
            [report["paragraphs"][i["paragraphIndex"]]["text"].startswith("林夏攥紧信纸") for i in sd_issues],
            [True, True],
        )

        # 关闭句式多样性：violations 清空、status pass、issue 消失、语言校验不计分；统计保留
        off = _v3_report(
            article,
            V3_LEXICON,
            characters=V3_SINGLE_LINXIA,
            diversity={"enabled": False, "windowSize": 5, "maxRepeat": 2},
        )
        off_sd = off["sentenceDiversity"]
        self.assertEqual(
            (off_sd["enabled"], off_sd["status"], off_sd["violations"], off_sd["patternViolations"], off_sd["openingViolations"]),
            (False, "pass", [], [], []),
        )
        self.assertEqual(
            (off_sd["totalLines"], off_sd["totalParagraphs"], off_sd["patternCount"], off_sd["personOpeningCount"]),
            (8, 8, 1, 8),
        )
        self.assertEqual(_v3_issue_rows(off, "sentence_diversity"), [])
        off_lang = _v3_language(off, "sentence_diversity")
        self.assertEqual((off_lang["enabled"], off_lang["status"]), (False, "pass"))
        self.assertEqual(_expected_stats(off), {"pass": 4, "warn": 0, "fail": 1})
        self.assertEqual(_expected_score(off), off["score"])
        self.assertEqual((off["score"], off["stats"]["pass"], off["stats"]["warn"], off["stats"]["fail"]), (94, 4, 0, 1))
        self.assertEqual(off["verdict"], _verdict_for(off["score"]))

    # -- V4-11：用户原始 8 句（真实 seed）：同 before|AJ|、opening 全 character、双违规 ---
    def test_v4_11_user_original_eight_sentences_real_lexicon(self):
        article = "\n".join(
            [
                "阿岚凝望那团背影，声音沙哑：“我在。”",
                "阿禾抬头，声音悲伤：“我现在……是不是很没用？”",
                "阿岚俯身，语气亲昵：“我可没这么说。”",
                "阿禾低头，声音委屈：“我讨厌自己现在的样子。连抱你一下，都做不到。”",
                "阿岚搂住它，声音温柔：“你才不一样。”",
                "阿禾抬眼，神情严肃：“你答应我的事，一定要算数。”",
                "阿岚点头，语气笃定：“我不会辜负你。我说的每句话，都算数。”",
                "阿禾脸红，声音羞涩：“等我能抱住你、亲你的时候……你要……一辈子。”",
            ]
        )
        characters = [{"id": "char_alan", "name": "阿岚"}, {"id": "char_ahe", "name": "阿禾"}]
        report = _v3_report(article, samples.default_lexicon(), characters=characters)

        lines = report["dialogueLines"]
        self.assertEqual(len(lines), 8)
        self.assertEqual([line["speaker"] for line in lines], ["阿岚", "阿禾"] * 4)
        self.assertEqual(
            {(line["patternKey"], line["patternLabel"]) for line in lines},
            {("before|AJ|", "名前 · 动作/神态+形容词式")},
        )
        self.assertEqual(
            [(line["openingAnchor"], line["openingLabel"], line["openingWord"]) for line in lines],
            [("character", "人物名开头", "阿岚"), ("character", "人物名开头", "阿禾")] * 4,
        )
        self.assertEqual(report["paragraphs"][0]["openingAnchor"], "character")
        self.assertEqual(report["paragraphs"][0]["openingWord"], "阿岚")

        sd = report["sentenceDiversity"]
        self.assertEqual(
            (
                sd["enabled"],
                sd["windowSize"],
                sd["maxRepeat"],
                sd["status"],
                sd["totalLines"],
                sd["totalParagraphs"],
                sd["patternCount"],
                sd["personOpeningCount"],
            ),
            (True, 5, 2, "fail", 8, 8, 1, 8),
        )
        expected_spans = [(i, i + 4, 5, 2, 5) for i in range(4)]
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"], v["windowSize"]) for v in sd["patternViolations"]],
            expected_spans,
        )
        self.assertEqual([v["patternKey"] for v in sd["patternViolations"]], ["before|AJ|"] * 4)
        self.assertEqual([v["patternLabel"] for v in sd["patternViolations"]], ["名前 · 动作/神态+形容词式"] * 4)
        self.assertEqual(
            [(v["startIndex"], v["endIndex"], v["count"], v["limit"], v["anchor"], v["anchorLabel"]) for v in sd["openingViolations"]],
            [(i, i + 4, 5, 2, "person", "人物/代词开头") for i in range(4)],
        )
        self.assertEqual(
            [v["paragraphIndexes"] for v in sd["openingViolations"]],
            [[0, 1, 2, 3, 4], [1, 2, 3, 4, 5], [2, 3, 4, 5, 6], [3, 4, 5, 6, 7]],
        )
        self.assertEqual([v["kind"] for v in sd["violations"]], ["pattern"] * 4 + ["opening"] * 4)
        self.assertEqual(
            [(s["key"], s["count"], s["paragraphIndexes"]) for s in sd["openingStats"]],
            [
                ("character", 8, [0, 1, 2, 3, 4, 5, 6, 7]),
                ("pronoun", 0, []),
                ("quoted", 0, []),
                ("other", 0, []),
            ],
        )
        self.assertEqual(
            sd["detail"],
            "共 8 句对白、1 种句式；5 句滑窗内同一句式超过 2 次，命中 4 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：8/8 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 4 个违规窗口，合并为 1 条问题。",
        )
        self.assertEqual(_v3_language(report, "sentence_diversity")["status"], "fail")

        sd_issues = _v3_issue_rows(report, "sentence_diversity")
        # 4.2.0（ENG-10）：pattern 4 窗合并为 1 条 + opening 4 窗合并为 1 条。
        self.assertEqual(len(sd_issues), 2)
        self.assertEqual(
            [i["title"] for i in sd_issues],
            [
                "句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次（命中 4 个窗口 / 涉及 8 句）",
                "句式多样性不足：「人物/代词开头式」在 5 段内出现 5 次（命中 4 个窗口 / 涉及 8 段）",
            ],
        )
        self.assertEqual([i["severity"] for i in sd_issues], ["warning"] * 2)
        self.assertEqual([i["paragraphIndex"] for i in sd_issues], [0, 0])
        self.assertEqual([("start" in i, "end" in i) for i in sd_issues], [(True, True), (False, False)])
        self.assertEqual([(i["windowCount"], i["lineCount"]) for i in sd_issues], [(4, 8), (4, 8)])
        self.assertEqual(sd_issues[1]["excerpt"], "阿岚凝望那团背影，声音沙哑：“我在。”")
        self.assertTrue(sd_issues[1]["detail"].startswith("第 1–5 段（5 段窗口）中人物名/人称代词开头出现 5 次，超过上限 2 次。"))

        # 逐角色极性：引号内外的带极性词归到说话人，无未归属。
        polarity = report["polarityCheck"]
        self.assertEqual(polarity["unattributed"], 0)
        self.assertEqual([p["name"] for p in polarity["characters"]], ["阿岚", "阿禾"])
        weilin, huli = polarity["characters"]
        # 4.3.0 新增「抱住」后，阿禾的这句对白多命中 1 个带极性动词。
        self.assertEqual([weilin["totalHits"], huli["totalHits"]], [9, 12])
        self.assertEqual(weilin["actual"], {"positive": 11, "neutral": 89, "negative": 0})
        self.assertEqual(weilin["target"], {"positive": 35, "neutral": 20, "negative": 45})
        self.assertEqual(weilin["diff"], {"positive": -24, "neutral": 69, "negative": -45})
        self.assertEqual(huli["actual"], {"positive": 8, "neutral": 84, "negative": 8})
        self.assertEqual(huli["diff"], {"positive": -27, "neutral": 64, "negative": -37})
        self.assertEqual([weilin["status"], huli["status"]], ["fail", "fail"])
        self.assertEqual(
            [(i["code"], i["severity"], i["title"]) for i in report["issues"] if i["code"].startswith("polarity_")],
            [
                ("polarity_character", "error", "角色「阿岚」的倾向偏离目标（中性角色）"),
                ("polarity_character", "error", "角色「阿禾」的倾向偏离目标（中性角色）"),
            ],
        )

        self.assertEqual(
            (report["score"], report["stats"]["pass"], report["stats"]["warn"], report["stats"]["fail"]),
            (92, 5, 0, 2),
        )
        self.assertEqual(_expected_stats(report), {"pass": 5, "warn": 0, "fail": 2})
        self.assertEqual(_expected_score(report), 92)
        self.assertEqual(report["verdict"], _verdict_for(report["score"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
