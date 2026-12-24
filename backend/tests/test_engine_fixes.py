# -*- coding: utf-8 -*-
"""G3 固定语料：ENG-01..ENG-08 修复回归（引擎 4.2.0 / 词库 v4.2.0）。

- ENG-01 说话人归属：审计 B-01 的 4 类错例 + 已命名正例；
- ENG-02/04 欧化：审计 11 条确定性误报清零、真欧化正例仍检出、
  「每当…时 / 正当…时」按自然用法处理；
- ENG-03 场景词库：清退 32 个代词与明显虚词，补入真实场景词，demo 场景命中归零；
- ENG-05 言语行为：7 条叙述误判不再成为对白，真对话指令 / 请求仍识别；
- ENG-06/07/08：summary / stats / issues 口径一致，strengths 由数据推导，
  prompt 携带报告元信息且与报告 / Markdown 同源。

测试对象是公开的 engine.analyze / samples.build_demo_project()；直接调用
engine._resolve_speech_act 的用例是言语行为推断的单元级正反例。
"""
from __future__ import annotations

import unittest
from collections import Counter

from backend import engine, lexicon_seed, samples
from backend.tests.test_engine import _expected_score, _expected_stats, _legacy_view

CREATED_AT = "2026-01-02T03:04:05"
REPORT_ID = "rep_g3_fixes"

_LEXICON = None
_DEMO = None

# B-01 的 4 类说话人错例（与审计报告逐句一致）
SAY_TO = "林夏对周予说：“你好。”"
SAY_LOOKING = "林夏看着周予说：“你好。”"
LOOK_THEN_SPEAK = "“你好。”她转头看向林夏。\n“嗯。”林夏应道。"
LOW_VOICE_THEN_ZHOU = "“你好。”她低声说，周予没有回头。"

# ENG-05：7 个曾被误判为对白 / 言语行为的自然叙述句
FALSE_SPEECH = [
    "我什么也没说。",
    "谁也不知道。",
    "他怎么也想不到。",
    "别人都走了。",
    "未来会好的。",
    "不错。",
    "无论怎样都行。",
]

# ENG-02：审计复跑的 11 条欧化确定性误报（修复前全部被计为欧化命中）
EURO_FALSE_POSITIVES = [
    "她淡淡的香水味飘了过来。",
    "他轻轻的脚步声越来越近。",
    "他微微的笑容让人安心。",
    "这的的确确是他的错。",
    "大的不一定是好的。",
    "他当兵的时候很瘦。",
    "他当老师的时候很严格。",
    "他当机立断时从不犹豫。",
    "这是三分之一的人。",
    "进行工作坊活动很有意义。",
    "他的目的很明确，我的目的也很明确。",
]

# ENG-04：5 个自然的「每当…时」句子（连文修复前 total=5、被判 fail）
MEIDANG = [
    "每当他醒来时，窗外的雨还在下。",
    "每当她说话时，他都会认真听。",
    "每当我回家时，母亲都会留灯。",
    "每当他加班时，她都会送饭。",
    "每当他出门时，她都会送到门口。",
]

# ENG-02 真欧化正例：高置信度 5 类，必须仍然命中并给出提醒
TRUE_HIGH_EURO = [
    ("long_attributive", "那个站在码头尽头一直望着远方的年轻人终于抬起了头。"),
    ("de_chain", "她开心的笑了起来。"),
    ("de_chain", "他跑的上气不接下气。"),
    ("de_chain", "他累的不得了。"),
    ("de_chain", "她高兴的很。"),
    ("empty_verb", "我们进行了分析。"),
    ("empty_verb", "对这个问题进行了深入的调查。"),
    ("empty_verb", "作出决定。"),
    ("zhi_yi", "这是最优秀的员工之一。"),
    ("zhi_yi", "他是这场风暴的幸存者之一。"),
]

DANG_SHI_LOW = "当他推开那扇沉重的木门时，屋里一片寂静。"

FIVE_HIGH = (
    "那个站在码头尽头一直望着远方的年轻人终于抬起了头。"
    "她开心的笑了起来。"
    "他跑的上气不接下气。"
    "我们进行了分析。"
    "这是最优秀的员工之一。"
)

FOUR_HIGH = (
    "她开心的笑了起来。"
    "他跑的上气不接下气。"
    "我们进行了分析。"
    "这是最优秀的员工之一。"
)


def _lexicon():
    global _LEXICON
    if _LEXICON is None:
        _LEXICON = samples.default_lexicon()
    return _LEXICON


def _project(article, *, allow_informal=False):
    return {
        "title": "探针",
        "chapterLabel": "第一章",
        "article": article,
        "characters": [{"id": "c1", "name": "林夏"}, {"id": "c2", "name": "周予"}],
        "rules": {"allowInformal": allow_informal},
        "sentenceDiversity": {"enabled": True, "windowSize": 5, "maxRepeat": 2},
    }


def _analyze(article, *, allow_informal=False):
    return engine.analyze(
        _project(article, allow_informal=allow_informal),
        _lexicon(),
        report_id=REPORT_ID,
        created_at=CREATED_AT,
    )


def _demo():
    global _DEMO
    if _DEMO is None:
        _DEMO = engine.analyze(
            samples.build_demo_project(),
            _lexicon(),
            report_id="rep_g3_demo",
            created_at=CREATED_AT,
        )
    return _DEMO


def _hits(report, name):
    """polarityCheck 中某角色的带极性词命中数。"""
    for item in report["polarityCheck"].get("characters", []):
        if item.get("name") == name:
            return item["totalHits"]
    raise AssertionError("未找到角色：%s" % name)


def _euro_hits(report):
    return {
        (p["key"], p["count"], p["confidence"], p["status"])
        for p in report["europeanized"]["patterns"]
        if p["count"]
    }


def _euro_issues(report):
    return [(i["severity"], i["code"]) for i in report["issues"] if i["code"].startswith("europeanized_")]


def _lc_status(report, key):
    return next(c["status"] for c in report["languageChecks"] if c["key"] == key)


class StatsConsistencyMixin:
    def assertStatsConsistent(self, report, label=""):
        stats = report["stats"]
        self.assertEqual(
            {k: stats[k] for k in ("pass", "warn", "fail")},
            _expected_stats(report),
            "stats 与各检查列表不一致：%s" % label,
        )
        self.assertEqual(report["score"], _expected_score(report), "得分与评分口径不一致：%s" % label)


class VersionAndSceneLexiconTests(StatsConsistencyMixin, unittest.TestCase):
    """ENG-03 + 版本：引擎 4.3.0 / 词库不低于 4.3.0、场景库清退、demo 场景误报消失。"""

    def test_engine_and_lexicon_versions_bumped(self):
        self.assertEqual(engine.ENGINE_VERSION, "4.5.0")
        self.assertGreaterEqual(
            tuple(int(part) for part in lexicon_seed.DEFAULT_LEXICON_VERSION.split(".")), (4, 3)
        )
        demo = _demo()
        self.assertEqual(demo["engineVersion"], "4.5.0")
        self.assertEqual(demo["meta"]["version"], "4.5.0")

    def test_scene_library_is_cleaned_of_pronouns_and_function_words(self):
        retired = set(lexicon_seed.RETIRED_SCENE_WORDS)
        # 62 = 旧 36 条原地替换（32 代词中的 20 个 + 16 个虚词/方位词）+ v4 新增段删除 26 条（12 代词 + 14 方位词）
        self.assertEqual(len(retired), 62)
        self.assertTrue({"这么", "怎么", "这样", "什么", "我们"} <= retired)
        entries = _lexicon()
        self.assertEqual(len(entries), 3105)
        self.assertEqual(
            Counter(e["wordClass"] for e in entries),
            {"动词": 1209, "形容词": 921, "名词": 833, "副词": 51, "拟声词": 44, "量词": 27, "介词/方位词": 20},
        )
        # 被清退的场景词不再出现；全库不再有「代词」词性（32 个代词全部清退）
        self.assertEqual({e["word"] for e in entries} & retired, set())
        self.assertNotIn("代词", {e["wordClass"] for e in entries})
        scene = [e for e in entries if e["category"] == "scene"]
        self.assertEqual(len(scene), 544)
        self.assertEqual(
            Counter(e["wordClass"] for e in scene),
            {"名词": 329, "形容词": 110, "拟声词": 44, "量词": 27, "介词/方位词": 20, "副词": 10, "动词": 4},
        )
        # 只清退「明显虚词/介词」：仍保留 20 个有场景描写功能的方位词
        scene_words = {e["word"] for e in scene}
        self.assertTrue({"身后", "窗外", "远处", "近处"} <= scene_words)
        self.assertFalse({"之前", "之后", "之外", "之间", "朝着", "沿着", "透过", "隔着"} & scene_words)

    def test_real_scene_words_added_as_candidates(self):
        by_word = {e["word"]: e for e in _lexicon()}
        geo = ("田埂", "山路", "城门", "城墙", "天井", "弄堂", "山坳", "河堤", "井台", "晒场", "后院", "台阶", "过道", "营帐", "船舱", "山腰")
        for word in geo:
            entry = by_word.get(word)
            self.assertIsNotNone(entry, word)
            self.assertEqual((entry["category"], entry["sceneKind"], entry["wordClass"]), ("scene", "地理空间", "名词"), word)
        smell = ("清香", "幽香", "花香", "硝烟", "烟尘", "尘土", "潮气", "寒气", "凉意", "恶臭")
        for word in smell:
            entry = by_word.get(word)
            self.assertIsNotNone(entry, word)
            self.assertEqual((entry["category"], entry["sceneKind"], entry["wordClass"]), ("scene", "氛围基调", "名词"), word)
        for word in ("清冷", "清幽", "清静", "祥和", "肃静", "沉闷", "嘈杂", "安谧", "沉寂"):
            entry = by_word.get(word)
            self.assertIsNotNone(entry, word)
            self.assertEqual((entry["category"], entry["sceneKind"], entry["wordClass"]), ("scene", "氛围基调", "形容词"), word)
        entry = by_word.get("喧哗")
        self.assertIsNotNone(entry)
        self.assertEqual((entry["category"], entry["sceneKind"], entry["wordClass"]), ("scene", "氛围基调", "动词"))

    def test_demo_scene_pronoun_hits_and_repeat_issue_are_gone(self):
        demo = _demo()
        self.assertStatsConsistent(demo, "demo")
        scene_tag = next(t for t in demo["tags"] if t["category"] == "scene")
        self.assertEqual(scene_tag["hits"], 38)
        hit_words = {w["word"] for w in scene_tag["words"]}
        self.assertTrue({"灯塔", "潮声", "码头"} <= hit_words)
        self.assertEqual(hit_words & {"这么", "怎么", "这样", "什么", "我们"}, set())

        rep = demo["repetition"]
        self.assertEqual(rep["share"]["status"], "warn")
        self.assertEqual(rep["count"]["status"], "pass")
        # 新稿只保留一条「场景·一片」33% 的单类词频占比提醒，不再有误报代词或场景词重复。
        repeat_issues = [i for i in demo["issues"] if i["code"].startswith("word_repeat")]
        self.assertEqual([i["code"] for i in repeat_issues], ["word_repeat_share"])
        self.assertIn("「一片」33%", repeat_issues[0]["title"])
        self.assertFalse([i for i in demo["issues"] if "场景词重复" in i["title"]])
        self.assertNotIn("这么", rep["share"]["detail"])
        self.assertEqual({it["word"] for it in rep["share"]["items"]} & {"这么", "怎么", "这样", "什么", "我们"}, set())
        self.assertEqual({it["word"] for it in rep["count"]["items"]} & {"这么", "怎么", "这样", "什么", "我们"}, set())


class SpeakerAttributionTests(StatsConsistencyMixin, unittest.TestCase):
    """ENG-01：对白归句法主语；代词不强行消解；动作归各自小句主语。"""

    def test_say_to_object_attributes_the_subject_not_the_object(self):
        for article, region in (
            (SAY_TO, "林夏对周予说："),
            (SAY_LOOKING, "林夏看着周予说："),
        ):
            r = _analyze(article)
            self.assertStatsConsistent(r, article)
            line = r["dialogueLines"][0]
            self.assertEqual(line["speaker"], "林夏", article)
            self.assertEqual(line["attribution"], region, article)
            self.assertEqual({c["name"]: c["dialogueCount"] for c in r["characters"]}, {"林夏": 1, "周予": 0}, article)
            self.assertEqual(r["polarityCheck"]["unattributed"], 0, article)

    def test_action_after_quote_is_not_given_to_the_name_it_looks_at(self):
        r = _analyze(LOOK_THEN_SPEAK)
        self.assertStatsConsistent(r, "look")
        lines = r["dialogueLines"]
        self.assertEqual([l["speaker"] for l in lines], [None, "林夏"])
        self.assertTrue(lines[0]["attributionAction"])
        self.assertEqual({c["name"]: c["dialogueCount"] for c in r["characters"]}, {"林夏": 1, "周予": 0})
        # “转头 / 看向”不归林夏，也不再算给任何具名角色
        self.assertEqual(_hits(r, "林夏"), 0)
        self.assertEqual(r["polarityCheck"]["unattributed"], 1)

    def test_pronoun_clause_does_not_give_the_following_clause_name_the_speech(self):
        r = _analyze(LOW_VOICE_THEN_ZHOU)
        self.assertStatsConsistent(r, "low voice")
        line = r["dialogueLines"][0]
        self.assertIsNone(line["speaker"])
        self.assertEqual({c["name"]: c["dialogueCount"] for c in r["characters"]}, {"林夏": 0, "周予": 0})
        # 小句主语归属：低声→“她”（未归属），回头→周予；周予不是说话人
        self.assertEqual(_hits(r, "周予"), 1)
        self.assertEqual(_hits(r, "林夏"), 0)
        self.assertEqual(r["polarityCheck"]["unattributed"], 1)

    def test_named_controls_still_resolve(self):
        cases = [
            ("林夏看着周予，周予说：“你好。”", ["周予"]),
            ("周予推门进来，看见林夏说：“你好。”", ["林夏"]),
            ("林夏说：“你好。”周予说：“再见。”", ["林夏", "周予"]),
            ("“你好。”林夏说，“我一直在等你。”", ["林夏", "林夏"]),
        ]
        for article, expected in cases:
            r = _analyze(article)
            self.assertEqual([l["speaker"] for l in r["dialogueLines"]], expected, article)

    def test_named_attribution_owns_its_own_clause_only(self):
        r = _analyze("“你好。”林夏低声说，周予没有回头。")
        self.assertEqual(r["dialogueLines"][0]["speaker"], "林夏")
        self.assertEqual(_hits(r, "林夏"), 1)
        self.assertEqual(_hits(r, "周予"), 1)
        self.assertEqual(r["polarityCheck"]["unattributed"], 0)

        r2 = _analyze("林夏对周予说：“你好。”周予没有回头。")
        self.assertEqual(r2["dialogueLines"][0]["speaker"], "林夏")
        self.assertEqual(_hits(r2, "周予"), 1)
        self.assertEqual(_hits(r2, "林夏"), 0)
        self.assertEqual(r2["polarityCheck"]["unattributed"], 0)

    def test_demo_speakers_and_polarity_stay_consistent(self):
        demo = _demo()
        speakers = [l["speaker"] for l in demo["dialogueLines"]]
        self.assertEqual(speakers.count("林夏"), 7)
        self.assertEqual(speakers.count("周予"), 8)
        self.assertEqual(speakers.count(None), 0)
        self.assertEqual({c["name"]: c["dialogueCount"] for c in demo["characters"]}, {"林夏": 7, "周予": 8})
        self.assertEqual(_hits(demo, "林夏"), 18)
        self.assertEqual(_hits(demo, "周予"), 10)
        self.assertEqual(demo["polarityCheck"]["unattributed"], 0)


class SpeechActTests(StatsConsistencyMixin, unittest.TestCase):
    """ENG-05：先判是否对白；7 条误判清零，真对话指令 / 请求仍识别。"""

    TRUE_DIRECT = [
        ("你走吗！", "疑问"),
        ("我没回去！", "感叹"),
        ("别走。", "否定"),
        ("我回去了。", "肯定"),
        ("真的吗？", "疑问"),
        ("真的！", "感叹"),
        ("我……不知道。", "否定"),
        ("什么都不知道。", "否定"),
        ("谁都不理他。", "否定"),
        ("怎么都不肯。", "否定"),
        ("无论如何都要去。", "肯定"),
        ("不管怎样，我都不去。", "否定"),
        ("他什么也没说，转身走了。", "否定"),
        ("没错。", "肯定"),
        ("没关系。", "否定"),
        ("把门关上！", "感叹"),
        ("请帮我倒杯水。", "肯定"),
        ("你去哪儿？", "疑问"),
        ("别动。", "否定"),
    ]

    def test_direct_resolution_fixes_seven_false_judgments(self):
        expected = {
            "我什么也没说。": ("否定", "punctuation"),
            "谁也不知道。": ("否定", "punctuation"),
            "他怎么也想不到。": ("否定", "punctuation"),
            "别人都走了。": ("肯定", "default"),
            "未来会好的。": ("肯定", "default"),
            "不错。": ("肯定", "default"),
            "无论怎样都行。": ("肯定", "default"),
        }
        for text in FALSE_SPEECH:
            self.assertEqual(engine._resolve_speech_act([], text), expected[text], text)

    def test_true_direct_instructions_and_questions_still_resolve(self):
        for text, expected in self.TRUE_DIRECT:
            act, _source = engine._resolve_speech_act([], text)
            self.assertEqual(act, expected, text)

    def test_unquoted_narration_is_not_turned_into_dialogue(self):
        for text in FALSE_SPEECH:
            r = _analyze(text)
            self.assertEqual(r["dialogueLines"], [], text)
            self.assertEqual(r["stats"]["dialogueCount"], 0, text)
            self.assertEqual(r["stats"]["dialogueChars"], 0, text)

    def test_quoted_seven_and_true_dialogue_keep_correct_acts(self):
        true4 = ["把门关上！", "请帮我倒杯水。", "你去哪儿？", "别动。"]
        article = "\n\n".join("林夏说：“%s”" % t for t in FALSE_SPEECH + true4)
        r = _analyze(article)
        self.assertStatsConsistent(r, "speech quoted")
        lines = r["dialogueLines"]
        self.assertEqual(len(lines), 11)
        self.assertEqual([l["speaker"] for l in lines], ["林夏"] * 11)
        self.assertEqual(
            [l["speechAct"] for l in lines],
            ["否定", "否定", "否定", "肯定", "肯定", "肯定", "肯定", "感叹", "肯定", "疑问", "否定"],
        )
        self.assertEqual(
            [l["speechActSource"] for l in lines],
            ["punctuation", "punctuation", "punctuation", "default", "default", "default", "default", "punctuation", "default", "punctuation", "punctuation"],
        )


class EuropeanizedFixTests(StatsConsistencyMixin, unittest.TestCase):
    """ENG-02/04：11 条误报清零，真欧化仍检出，每当 / 正当…时按自然用法处理。"""

    def test_eleven_audit_false_positives_are_clean(self):
        for article in EURO_FALSE_POSITIVES:
            r = _analyze(article)
            e = r["europeanized"]
            self.assertEqual((e["total"], e["highTotal"], e["lowTotal"]), (0, 0, 0), article)
            self.assertEqual(e["status"], "pass", article)
            self.assertFalse(e["penalized"], article)
            self.assertEqual(_euro_issues(r), [], article)
            self.assertEqual(_lc_status(r, "europeanized"), "pass", article)
            self.assertStatsConsistent(r, article)

    def test_true_europeanized_high_confidence_patterns_still_fire(self):
        for key, article in TRUE_HIGH_EURO:
            r = _analyze(article)
            e = r["europeanized"]
            self.assertEqual((e["total"], e["highTotal"], e["lowTotal"]), (1, 1, 0), article)
            self.assertEqual(e["status"], "warn", article)
            self.assertTrue(e["penalized"], article)
            self.assertEqual(_euro_hits(r), {(key, 1, "high", "warn")}, article)
            self.assertEqual(_euro_issues(r), [("warning", "europeanized_" + key)], article)
            self.assertEqual(_lc_status(r, "europeanized"), "warn", article)
            self.assertStatsConsistent(r, article)

    def test_dang_shi_is_low_confidence_hint_only(self):
        r = _analyze(DANG_SHI_LOW)
        e = r["europeanized"]
        self.assertEqual((e["total"], e["highTotal"], e["lowTotal"]), (1, 0, 1))
        self.assertEqual(e["status"], "pass")
        self.assertFalse(e["penalized"])
        self.assertEqual(_euro_hits(r), {("dang_shi", 1, "low", "pass")})
        self.assertEqual(_lc_status(r, "europeanized"), "pass")
        issues = [i for i in r["issues"] if i["code"] == "europeanized_dang_shi"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "info")
        self.assertIn("低置信度", issues[0]["title"])
        self.assertIn("仅提示、不计分", issues[0]["detail"])
        self.assertStatsConsistent(r, "dang_shi low")

        # 低置信度再多也不判 fail：5 处「当……时」→ total 5、highTotal 0，语言校验仍 pass。
        five_low = _analyze(DANG_SHI_LOW * 5)
        e5 = five_low["europeanized"]
        self.assertEqual((e5["total"], e5["highTotal"], e5["lowTotal"]), (5, 0, 5))
        self.assertEqual(e5["status"], "pass")
        self.assertFalse(e5["penalized"])
        self.assertEqual(_lc_status(five_low, "europeanized"), "pass")
        self.assertEqual([i["severity"] for i in five_low["issues"] if i["code"] == "europeanized_dang_shi"], ["info"])
        self.assertStatsConsistent(five_low, "five low")

    def test_meidang_and_zhengdang_are_natural_usage(self):
        for sentence in MEIDANG + ["每当夜深人静时，他都会想起她。", "正当她准备离开时，电话响了。"]:
            r = _analyze(sentence)
            e = r["europeanized"]
            self.assertEqual((e["total"], e["highTotal"], e["lowTotal"]), (0, 0, 0), sentence)
            self.assertEqual(e["status"], "pass", sentence)
            self.assertFalse(e["penalized"], sentence)
            self.assertEqual(_euro_issues(r), [], sentence)
            self.assertEqual(_lc_status(r, "europeanized"), "pass", sentence)
        joined = _analyze("".join(MEIDANG))
        self.assertEqual(joined["europeanized"]["total"], 0)
        self.assertEqual(joined["europeanized"]["status"], "pass")
        self.assertFalse(joined["europeanized"]["penalized"])
        self.assertEqual(_euro_issues(joined), [])

    def test_high_confidence_one_to_four_warn_five_or_more_fail(self):
        # 4.1.0 最终口径：原判定线保持——高置信度合计 1–4 处 → warn（提醒），≥5 处 → fail（未通过）；
        # 低置信度「当……时」只提示、永不计 fail（见 test_dang_shi_is_low_confidence_hint_only 的 5 处用例）。
        four = _analyze(FOUR_HIGH)
        e4 = four["europeanized"]
        self.assertEqual((e4["total"], e4["highTotal"], e4["lowTotal"]), (4, 4, 0))
        self.assertEqual(e4["status"], "warn")
        self.assertTrue(e4["penalized"])
        self.assertEqual(_lc_status(four, "europeanized"), "warn")
        self.assertNotIn("高置信度命中 5 处及以上", e4["detail"])
        self.assertStatsConsistent(four, "four high")

        r = _analyze(FIVE_HIGH)
        e = r["europeanized"]
        self.assertEqual((e["total"], e["highTotal"], e["lowTotal"]), (5, 5, 0))
        self.assertEqual(e["status"], "fail")
        self.assertTrue(e["penalized"])
        self.assertEqual(_lc_status(r, "europeanized"), "fail")
        self.assertIn("高置信度命中 5 处及以上，本次校验记未通过", e["detail"])
        issues = [i for i in r["issues"] if i["code"].startswith("europeanized_")]
        self.assertEqual(len(issues), 4)
        self.assertEqual({i["severity"] for i in issues}, {"warning"})
        self.assertNotIn("error", {i["severity"] for i in r["issues"] if i["code"].startswith("europeanized_")})
        for issue in issues:
            self.assertIn("高置信度命中合计 1–4 处计提醒（warn）、≥5 处判未通过（fail）", issue["detail"])
        self.assertStatsConsistent(r, "five high")

    def test_allow_informal_does_not_flip_status_or_score(self):
        strict = _analyze(FIVE_HIGH)
        allowed = _analyze(FIVE_HIGH, allow_informal=True)
        es, ea = strict["europeanized"], allowed["europeanized"]
        self.assertEqual((es["total"], es["highTotal"], es["lowTotal"]), (ea["total"], ea["highTotal"], ea["lowTotal"]))
        self.assertEqual(es["status"], "fail")
        self.assertEqual(ea["status"], "fail")
        self.assertTrue(es["penalized"])
        self.assertTrue(ea["penalized"])
        self.assertEqual(strict["score"], allowed["score"])
        self.assertEqual(_lc_status(strict, "europeanized"), "fail")
        self.assertEqual(_lc_status(allowed, "europeanized"), "fail")
        self.assertEqual({i["severity"] for i in strict["issues"] if i["code"].startswith("europeanized_")}, {"warning"})
        self.assertEqual({i["severity"] for i in allowed["issues"] if i["code"].startswith("europeanized_")}, {"info"})
        self.assertTrue(any("不改变校验结论" in i["detail"] for i in allowed["issues"] if i["code"].startswith("europeanized_")))
        self.assertFalse(any("不改变校验结论" in i["detail"] for i in strict["issues"] if i["code"].startswith("europeanized_")))
        self.assertIn("已允许非正式表达", ea["detail"])
        self.assertIn("不改变校验结论", ea["detail"])
        self.assertNotIn("已允许非正式表达", es["detail"])

        low_strict = _analyze(DANG_SHI_LOW)
        low_allowed = _analyze(DANG_SHI_LOW, allow_informal=True)
        self.assertEqual(low_strict["europeanized"]["status"], "pass")
        self.assertEqual(low_allowed["europeanized"]["status"], "pass")
        self.assertEqual(low_strict["score"], low_allowed["score"])
        self.assertFalse(low_strict["europeanized"]["penalized"])
        self.assertFalse(low_allowed["europeanized"]["penalized"])
        strict_info = [i for i in low_strict["issues"] if i["code"] == "europeanized_dang_shi"]
        allowed_info = [i for i in low_allowed["issues"] if i["code"] == "europeanized_dang_shi"]
        self.assertEqual([i["severity"] for i in strict_info], ["info"])
        self.assertEqual([i["severity"] for i in allowed_info], ["info"])


class SummaryStrengthsPromptTests(StatsConsistencyMixin, unittest.TestCase):
    """ENG-06/07/08：口径自洽、strengths 有据可依、prompt 报告元信息。"""

    def _counts(self, report):
        issues = report["issues"]
        return Counter(i["severity"] for i in issues)

    def test_demo_issue_severity_counts_and_language_checks_are_consistent(self):
        demo = _demo()
        counts = self._counts(demo)
        # 新示例在工作台默认目标下的快照：12 错误、4 提醒；语言校验 6 项中 2/2/2。
        self.assertEqual((counts.get("error", 0), counts.get("warning", 0), counts.get("info", 0)), (12, 4, 0))
        self.assertEqual(len(demo["issues"]), 16)
        lc = demo["languageChecks"]
        self.assertEqual(len(lc), 6)
        self.assertEqual(Counter(c["status"] for c in lc), {"pass": 2, "warn": 2, "fail": 2})
        self.assertEqual(sum(1 for c in lc if c["status"] == "fail"), 2)
        # stats 的 pass/warn/fail 与各列表同源（6 pass / 4 warn / 6 fail）。
        self.assertEqual((demo["stats"]["pass"], demo["stats"]["warn"], demo["stats"]["fail"]), (6, 4, 6))
        self.assertStatsConsistent(demo, "demo")

    def test_demo_summary_uses_explicit_definitions(self):
        demo = _demo()
        summary = demo["summary"]
        self.assertIn("《雾港来信》审校得分 52 分，评定为「未达标」。", summary)
        # “12 项错误、4 项提醒”= issues 按严重级计数；“2 项未通过”= languageChecks 的 fail 数。
        self.assertIn("共发现 12 项错误、4 项提醒（共 16 项问题）", summary)
        self.assertIn("语言校验 6 项中 2 项通过、2 项提醒、2 项未通过", summary)
        self.assertNotIn("6 项未通过", summary)
        self.assertNotIn("共发现 6 项未通过", summary)
        self.assertEqual(demo["score"], 52)
        self.assertEqual(demo["verdict"], "off_track")
        self.assertEqual(demo["verdictLabel"], "未达标")
        # 建议与问题数据一致：优先处理偏差最大的旁白配比。
        self.assertIn("请优先处理「「旁白」占比高于目标（23% / 目标 10%）」", summary)
        self.assertTrue(demo["suggestions"][0].startswith("旁白偏多"))
        self.assertEqual(len(demo["suggestions"]), 5)

    def test_demo_strengths_do_not_claim_clarity_with_unattributed_speaker(self):
        demo = _demo()
        unknown = [l for l in demo["dialogueLines"] if l["speaker"] is None]
        warn_rules = [c for c in demo["ruleChecks"] if c["status"] != "pass"]
        self.assertEqual(len(unknown), 0)
        self.assertEqual(len(warn_rules), 3)
        self.assertEqual({c["status"] for c in warn_rules}, {"fail"})
        text = "\n".join(demo["strengths"])
        self.assertEqual(len(demo["strengths"]), 4)
        # 旧的无条件断言不得再出现
        self.assertNotIn("说话人清晰", text)
        self.assertNotIn("人物在场感强", text)
        self.assertNotIn("全部完成", text)
        # 有证据的正向陈述：六维共命中 98 处，15 句对白全部归属。
        self.assertIn("共 98 处", text)
        self.assertIn("林夏 7 句、周予 8 句", text)
        self.assertIn("15 句对白中 15 句说话人已归属", text)
        self.assertNotIn("待补齐", text)
        self.assertEqual(demo["polarityCheck"]["unattributed"], 0)

    def test_clean_dialogue_earns_speaker_clarity_strength(self):
        r = _analyze("林夏声音干涩地说：“你回来了。”\n\n周予嗓音沙哑地说：“我回来了。”")
        self.assertEqual([c["status"] for c in r["ruleChecks"]], ["pass", "pass", "pass"])
        self.assertEqual([l["speaker"] for l in r["dialogueLines"]], ["林夏", "周予"])
        text = "\n".join(r["strengths"])
        self.assertIn("说话人清晰", text)
        self.assertIn("全部完成", text)
        self.assertIn("人物在场感强", text)
        self.assertNotIn("待补齐", text)
        self.assertStatsConsistent(r, "clean dialogue")

    def test_prompt_has_report_metadata_section(self):
        demo = _demo()
        # 元信息兼容格式属于旧报告；新报告改为七维快照元信息（见 test_taxonomy_v16）。
        prompt = _legacy_view(demo)["aiPrompt"]
        for needle in (
            "## 报告元信息",
            "- 得分（score）：52 / 100",
            "- 判定（verdict）：未达标（verdict: off_track）",
            "- 总评（summary）：" + demo["summary"],
            "- 引擎版本（engineVersion）：4.5.0",
            "- 生成时间（generatedAt）：" + CREATED_AT,
        ):
            self.assertIn(needle, prompt)
        self.assertLess(prompt.index("## 报告元信息"), prompt.index("## 一、作品信息"))
        self.assertLess(prompt.index("## 报告元信息"), prompt.index("## 四、待改进问题"))
        self.assertEqual(demo["engineVersion"], demo["meta"]["version"])
        self.assertEqual(demo["generatedAt"], CREATED_AT)
        self.assertEqual(demo["createdAt"], CREATED_AT)

    def test_prompt_keeps_every_issue_and_old_false_claims_are_gone(self):
        demo = _demo()
        legacy = _legacy_view(demo)
        prompt = legacy["aiPrompt"]
        md = legacy["markdown"]
        self.assertIn("## 四、待改进问题", prompt)
        for issue in demo["issues"]:
            for field in ("title", "detail", "suggestion", "excerpt"):
                value = issue.get(field)
                if value:
                    self.assertIn(value, prompt, "%s.%s 未进入 prompt" % (issue["id"], field))
        # 与报告 / Markdown 同源
        self.assertIn(demo["summary"], md)
        self.assertIn("52 分 · 未达标", md)
        self.assertIn("引擎 zhangfa-engine v4.5.0", md)
        self.assertIn("审校时间 " + CREATED_AT, md)
        self.assertIn(demo["summary"], prompt)
        self.assertNotIn("说话人清晰", prompt)
        self.assertNotIn("说话人清晰", md)
        self.assertNotIn("is_008", prompt)
        self.assertNotIn("is_008", md)
        self.assertNotIn("6 项未通过", prompt)
        self.assertNotIn("6 项未通过", md)
        self.assertNotIn("场景词重复", prompt)
        self.assertEqual(prompt.count("## 报告元信息"), 1)

    def test_custom_timestamp_flows_into_report_prompt_and_markdown(self):
        when = "2031-07-08T09:10:11"
        r = engine.analyze(samples.build_demo_project(), _lexicon(), report_id="rep_g3_custom", created_at=when)
        self.assertEqual(r["id"], "rep_g3_custom")
        self.assertEqual(r["createdAt"], when)
        self.assertEqual(r["generatedAt"], when)
        self.assertIn("- 生成时间（generatedAt）：" + when, r["aiPrompt"])
        self.assertIn("审校时间 " + when, r["markdown"])


if __name__ == "__main__":
    unittest.main()
