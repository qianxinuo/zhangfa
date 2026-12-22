"""多维标签（Facets）分析层验收测试。

本层是旧七库分类之外的派生分析视角：
- 每个词可有词性、描写对象、客观领域、意象功能、美学基调、数值极性多个维度；
- 词性/领域等由旧词条字段与精选覆盖派生，不改冻结词库与旧七库分类；
- 数值极性把五级极性映射为 -2..+2；语境修正只作为候选，只进入 facets 的
  “语境后极性”统计，不写回旧五级极性、旧报告字段或评分；
- 短语结构是规则初筛候选，不是 HanLP 等句法分析器的结果。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import engine, facets, lexicon_seed, samples, storage  # noqa: E402


def _marks(report: dict) -> list[dict]:
    out: list[dict] = []
    for para in report.get("paragraphs") or []:
        for span in para.get("spans") or []:
            out.extend(span.get("marks") or [])
    return out


class FacetCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lexicon = lexicon_seed.build_lexicon()
        cls.catalog = facets.build_catalog(cls.lexicon)
        cls.by_word = {entry["word"]: entry for entry in cls.catalog["entries"].values()}

    def test_catalog_covers_all_lexicon_entries_without_changing_ids(self):
        self.assertEqual(self.catalog["schemaVersion"], facets.SCHEMA_VERSION)
        self.assertEqual(self.catalog["stats"]["entryCount"], 3003)
        self.assertEqual(len(self.catalog["entries"]), 3003)
        self.assertEqual(set(self.catalog["entries"]), {e["id"] for e in self.lexicon})
        for item in self.catalog["entries"].values():
            self.assertIn(item["word"], self.by_word)
            for key in (
                "pos", "descriptionObjects", "domains", "domainSubdomains",
                "imageryFunctions", "aestheticTones", "polarityValue", "polarityBasis",
            ):
                self.assertIn(key, item)
            self.assertIn(item["polarityValue"], (-2, -1, 0, 1, 2))

    def test_dimensions_offer_the_requested_multi_dimension_vocabulary(self):
        dims = {d["key"]: d for d in self.catalog["dimensions"]}
        self.assertEqual(
            list(dims),
            [
                "pos", "descriptionObjects", "domains", "domainSubdomains",
                "imageryFunctions", "aestheticTones", "polarityValue", "phraseStructures",
            ],
        )
        pos_labels = {v["label"] for v in dims["pos"]["values"]}
        self.assertTrue({"名词", "动词", "形容词", "副词", "代词", "数词", "量词", "介词（含方位词）", "连词", "助词", "语气词"} <= pos_labels)
        domain_labels = {v["label"] for v in dims["domains"]["values"]}
        self.assertTrue({"社会与政治", "宗教与神学", "医疗与生物", "工业与制造", "自然与地理", "人造与器物"} <= domain_labels)
        self.assertEqual(
            [v["label"] for v in dims["aestheticTones"]["values"]],
            ["暗黑", "哥特", "神圣", "崇高", "冷酷", "温情", "颓废"],
        )
        self.assertEqual([v["value"] for v in dims["polarityValue"]["values"]], [-2, -1, 0, 1, 2])
        self.assertEqual(
            [v["label"] for v in dims["phraseStructures"]["values"]],
            ["主谓短语", "动宾短语", "偏正短语", "中补短语", "联合短语"],
        )

    def test_curated_word_profiles_span_multiple_dimensions(self):
        sacrifice = self.by_word["献祭"]
        self.assertEqual(set(sacrifice["pos"]), {"noun", "verb"})
        self.assertEqual(sacrifice["descriptionObjects"], ["imagery"])
        self.assertEqual(sacrifice["domains"], ["religion"])
        self.assertIn("ritual", sacrifice["domainSubdomains"])
        self.assertIn("core", sacrifice["imageryFunctions"])
        self.assertTrue({"dark", "sacred"} <= set(sacrifice["aestheticTones"]))
        self.assertEqual(sacrifice["polarityValue"], -1)
        self.assertEqual(sacrifice["polarityBasis"], "curated")

        despair = self.by_word["绝望"]
        self.assertEqual(despair["polarityValue"], -2)
        self.assertIn("emotion", despair["descriptionObjects"])
        self.assertIn("dark", despair["aestheticTones"])

        smile = self.by_word["微笑"]
        self.assertEqual(smile["polarityValue"], 2)
        self.assertIn("warm", smile["aestheticTones"])

        moon = self.by_word["血月"]
        self.assertEqual(moon["domains"], ["nature"])
        self.assertIn("astronomy", moon["domainSubdomains"])
        self.assertTrue({"dark", "gothic"} <= set(moon["aestheticTones"]))

    def test_missing_cross_industry_words_are_not_silently_invented(self):
        # 当前冻结词库没有这些词；多维层只解释已有词条，不靠臆造补词。
        for word in ("电焊", "革命", "手术", "齿轮", "基因", "蒸汽机"):
            self.assertNotIn(word, self.by_word)

    def test_v43_words_also_carry_multi_dimension_profiles(self):
        # v4.3 新增词不另建一套标签体系：沿用同一套 facet 规则，自动落成多维画像。
        angry = self.by_word["暴跳如雷"]
        self.assertEqual(angry["descriptionObjects"], ["emotion"])
        self.assertEqual(angry["domains"], ["mind"])
        self.assertIn("emotion_state", angry["domainSubdomains"])
        self.assertEqual(angry["polarityValue"], -2)
        self.assertEqual(angry["polarityBasis"], "tag")
        self.assertIn("dark", angry["aestheticTones"])

        delighted = self.by_word["乐不可支"]
        self.assertEqual(delighted["polarityValue"], 2)
        self.assertIn("warm", delighted["aestheticTones"])

        ghost = self.by_word["恶鬼"]
        self.assertEqual(ghost["descriptionObjects"], ["imagery"])
        self.assertIn("religion", ghost["domains"])
        self.assertIn("atmosphere", ghost["imageryFunctions"])
        self.assertIn("dark", ghost["aestheticTones"])

        hair = self.by_word["长发"]
        self.assertEqual(hair["descriptionObjects"], ["appearance"])
        self.assertEqual(hair["polarityValue"], 0)
        self.assertEqual(hair["polarityBasis"], "lexicon")

    def test_no_source_metadata_or_note_is_added_to_catalog(self):
        serialized = repr(self.catalog)
        # 用转义写出扫描词，避免测试源码本身复述来源信息。
        for forbidden in (
            "\u6bdb\u9009",
            "\u6bdb\u6cfd\u4e1c",
            "\u8bed\u6599",
            "ji" "eba",
            "\u7d20\u6750\u6765\u6e90",
            "BH\u4e0eBB",
        ):
            self.assertNotIn(forbidden, serialized)


class FacetReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lexicon = lexicon_seed.build_lexicon()

    def _report(self, *, context: bool = False) -> dict:
        project = samples.default_project()
        if context:
            project["analysisOptions"] = {"contextAi": True}
        return engine.analyze(project, self.lexicon)

    def test_default_report_has_facets_and_context_off_by_default(self):
        project = samples.default_project()
        self.assertEqual(project["analysisOptions"], {"contextAi": False})
        report = self._report()
        data = report["facets"]
        self.assertEqual(data["schemaVersion"], facets.SCHEMA_VERSION)
        self.assertEqual(data["summary"]["markCount"], len(_marks(report)))
        self.assertEqual(data["summary"]["uniqueWords"], len(data["words"]))
        self.assertFalse(data["context"]["enabled"])
        self.assertEqual(data["context"]["candidateCount"], 0)
        self.assertEqual(data["summary"]["polarity"]["effective"]["adjusted"], 0)
        self.assertEqual(
            data["summary"]["polarity"]["effective"]["average"],
            data["summary"]["polarity"]["average"],
        )
        self.assertGreater(data["phrases"]["total"], 0)

    def test_context_switch_is_opt_in_and_candidates_are_conservative(self):
        off = self._report()
        on = self._report(context=True)
        ctx = on["facets"]["context"]
        self.assertTrue(ctx["enabled"])
        self.assertEqual(ctx["mode"], "local_rules")
        # 示例小说里只有「期待/害怕」「盼望/害怕」两组同一句的相反线索词被列为候选；
        # 比喻句「像怕惊动……」中的「怕」以及中性词不应被误改。
        self.assertEqual({item["word"] for item in ctx["items"]}, {"期待", "害怕", "盼望"})
        self.assertEqual(ctx["candidateCount"], 4)
        self.assertNotIn("释然", {item["word"] for item in ctx["items"]})
        for item in ctx["items"]:
            self.assertNotEqual(item["baseValue"], 0)
            self.assertEqual(abs(item["suggestedValue"] - item["baseValue"]), 1)
            self.assertTrue(item["reviewRequired"])
            self.assertGreaterEqual(item["confidence"], 0.0)
            self.assertLessEqual(item["confidence"], 1.0)
        self.assertEqual(on["facets"]["summary"]["polarity"]["effective"]["adjusted"], 4)
        # 旧五级极性 / 评分 / 问题数不能因 facets 开关而变化。
        for key in ("score", "verdict", "issues", "stats", "markCount", "summary"):
            if key in off:
                self.assertEqual(on.get(key), off.get(key), key)

    def test_context_corrects_despair_smile_example_only_in_facets(self):
        proj_off = samples.default_project()
        proj_off["article"] = "他绝望地笑了笑。"
        report_off = engine.analyze(proj_off, self.lexicon)
        proj_on = copy.deepcopy(proj_off)
        proj_on["analysisOptions"] = {"contextAi": True}
        report_on = engine.analyze(proj_on, self.lexicon)
        ctx = report_on["facets"]["context"]
        # 4.3.0 新增「笑了笑」后，同一句里两个带极性词各修正一步：
        # 绝望 −2→−1、笑了笑 +1→0；两者的平均仍为 −0.5。
        self.assertEqual(ctx["candidateCount"], 2)
        items = {(item["word"], item["baseValue"], item["suggestedValue"]): item
                 for item in ctx["items"]}
        self.assertEqual(set(items), {("绝望", -2, -1), ("笑了笑", 1, 0)})
        self.assertEqual(items[("绝望", -2, -1)]["positiveCues"], ["笑", "笑"])
        self.assertEqual(items[("笑了笑", 1, 0)]["negativeCues"], ["绝望"])
        pol = report_on["facets"]["summary"]["polarity"]
        self.assertEqual(pol["average"], -0.5)
        self.assertEqual(pol["effective"]["average"], -0.5)
        self.assertEqual(pol["effective"]["adjusted"], 2)
        # 旧字段与评分保持基础极性口径；关闭时没有候选。
        self.assertEqual(report_on["score"], report_off["score"])
        self.assertEqual(report_on["stats"], report_off["stats"])
        self.assertEqual(report_off["facets"]["context"]["candidateCount"], 0)
        self.assertEqual(report_off["facets"]["summary"]["polarity"]["effective"]["average"], -0.5)

    def test_context_ignores_negated_and_simile_cues(self):
        proj = samples.default_project()
        proj["article"] = "她并不害怕，也不冷了。他像怕惊动什么似的，满是释然。"
        proj["analysisOptions"] = {"contextAi": True}
        report = engine.analyze(proj, self.lexicon)
        ctx = report["facets"]["context"]
        # “并不害怕”被否定；“像怕……”是比喻；都不应产生候选。
        self.assertEqual(ctx["candidateCount"], 0, ctx.get("items"))

    def test_markdown_and_ai_prompt_carry_facets_and_respect_switch(self):
        off = self._report()
        on = self._report(context=True)
        off_md = engine.build_markdown(off)
        on_md = engine.build_markdown(on)
        off_prompt = engine.build_ai_prompt(off)
        on_prompt = engine.build_ai_prompt(on)
        self.assertIn("## 十七、多维标签与创作约束（Facets）", on_md)
        self.assertNotIn("语境后数值极性", off_md)
        self.assertIn("语境后数值极性", on_md)
        self.assertIn("AI 语境分析开关未开启", off_md)
        self.assertIn("AI 语境分析开关已开启", on_md)
        self.assertIn("多维标签与创作约束", on_prompt)
        self.assertIn("下划线/句法约束", on_prompt)
        self.assertIn("旧界面的「实线」表示正面极性", on_md)
        # 下划线不是语法“偏正”的误解必须在两处都写清。
        self.assertIn("实线", off_prompt)
        self.assertIn("偏正", on_prompt)

    def test_old_report_without_facets_still_exports(self):
        report = self._report()
        old = copy.deepcopy(report)
        old.pop("facets", None)
        md = engine.build_markdown(old)
        prompt = engine.build_ai_prompt(old)
        self.assertNotIn("## 十七、多维标签", md)
        self.assertNotIn("多维标签与创作约束", prompt)
        self.assertIn("## 十六、方法与口径", md)

    def test_phrase_candidates_are_heuristic_and_have_offsets(self):
        report = self._report()
        phrases = report["facets"]["phrases"]
        self.assertEqual(phrases["total"], len(phrases["items"]))
        paragraphs = report["paragraphs"]
        for item in phrases["items"]:
            para = paragraphs[item["paragraphIndex"]]
            self.assertEqual(para["text"][item["start"] : item["end"]], item["text"])
            self.assertTrue(item["needsReview"])
        allowed = {"subject_predicate", "verb_object", "modifier_head", "verb_complement", "coordinate"}
        self.assertTrue({item["kind"] for item in phrases["items"]} <= allowed)
        self.assertIn("启发式", phrases["note"])


class FacetStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = samples.default_project()

    def test_analysis_options_default_and_explicit_true(self):
        default = storage.validate_project(self.project)
        self.assertEqual(default["analysisOptions"], {"contextAi": False})
        enabled = copy.deepcopy(self.project)
        enabled["analysisOptions"] = {"contextAi": True}
        self.assertEqual(storage.validate_project(enabled)["analysisOptions"], {"contextAi": True})

    def test_analysis_options_reject_non_boolean_and_non_object(self):
        for bad in ({"contextAi": "yes"}, {"contextAi": 1}, {"other": True}, "on", []):
            payload = copy.deepcopy(self.project)
            payload["analysisOptions"] = bad
            with self.assertRaises(storage.ProjectFieldError):
                storage.validate_project(payload)


if __name__ == "__main__":
    unittest.main()
