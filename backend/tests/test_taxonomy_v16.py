"""v1.6 七维词库本体：目录、标注与报告的验收测试。"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import APP_VERSION, engine, lexicon_seed, samples, taxonomy, taxonomy_facets  # noqa: E402


class TaxonomyCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lexicon = lexicon_seed.build_lexicon()
        cls.catalog = taxonomy_facets.build_catalog(cls.lexicon)
        cls.by_word = {e["word"]: e for e in cls.catalog["entries"].values()}

    def test_seven_equal_dimensions_and_controlled_values(self):
        self.assertEqual(self.catalog["schemaVersion"], "2.0.0")
        self.assertEqual(self.catalog["taxonomyVersion"], "2.0.0")
        keys = [d["key"] for d in self.catalog["dimensions"]]
        self.assertEqual(keys, list(taxonomy.DIMENSION_KEYS))
        self.assertEqual(
            keys,
            ["pos", "descriptionObjects", "domains", "domainSubdomains",
             "imageryFunctions", "aestheticTones", "polarityValue"],
        )
        sizes = [len(d["values"]) for d in self.catalog["dimensions"]]
        self.assertEqual(sizes, [27, 8, 19, 40, 24, 41, 16])
        for d in self.catalog["dimensions"]:
            self.assertEqual(len({v["code"] for v in d["values"]}), len(d["values"]))
        values = {v["code"]: v for v in self.catalog["dimensions"][6]["values"]}
        self.assertEqual({taxonomy.POLARITY_CODE_VALUE[c] for c in ["n3", "n2", "n1", "p0", "p1", "p2", "p3"]}, set(range(-3, 4)))
        self.assertEqual({values[c]["axis"] for c in ["trait_mixed", "trait_context_reversal", "arousal_high"]}, {"composite", "arousal"})

    def test_release_versions(self):
        self.assertEqual(APP_VERSION, "1.7.0")
        self.assertEqual(engine.ENGINE_VERSION, "4.5.0")
        self.assertEqual(taxonomy.TAXONOMY_VERSION, "2.0.0")
        self.assertEqual(taxonomy_facets.SCHEMA_VERSION, "2.0.0")

    def test_covers_3105_builtin_plus_32_independent_new_words(self):
        self.assertEqual(self.catalog["stats"]["entryCount"], 3137)
        self.assertEqual(len(self.catalog["entries"]), 3137)
        self.assertEqual(self.catalog["stats"]["annotatedBuiltin"], 3105)
        self.assertEqual(self.catalog["stats"]["independentLexemes"], 32)
        self.assertEqual(self.catalog["stats"]["origin"], {"builtin-v16-annotated": 3105, "project-v16-editorial": 32})
        builtin_ids = {e["id"] for e in self.lexicon}
        self.assertTrue(builtin_ids <= set(self.catalog["entries"]))
        new_ids = sorted(k for k in self.catalog["entries"] if k.startswith("lex16_"))
        self.assertEqual(len(new_ids), 32)
        self.assertEqual(new_ids[0], "lex16_001")
        self.assertEqual(new_ids[-1], "lex16_032")
        for eid in new_ids:
            self.assertEqual(self.catalog["entries"][eid]["origin"], "project-v16-editorial")
        # 新增词不反向污染冻结的内置七库词条数。
        self.assertEqual(len(self.lexicon), 3105)

    def test_curated_cases_answer_the_old_misclassification(self):
        ancient = self.by_word["古堡"]
        self.assertEqual(ancient["descriptionObjects"], ["environment", "visual"])
        self.assertTrue({"architecture", "historic_landmark"} & set(ancient["domainSubdomains"]))
        self.assertIn("time_historic", ancient["domains"])
        self.assertTrue({"symbol", "atmosphere", "objective_correlative"} <= set(ancient["imageryFunctions"]))
        self.assertTrue({"gothic_dark", "gothic"} <= set(ancient["aestheticTones"]))
        self.assertEqual(ancient["polarityValue"], -1)

        ghost = self.by_word["幽灵"]
        self.assertIn("afterlife_spectral", ghost["domainSubdomains"])
        self.assertIn("supernatural", ghost["domains"])
        self.assertTrue({"symbol", "metaphor", "motif"} <= set(ghost["imageryFunctions"]))
        self.assertEqual(ghost["polarityValue"], -2)

        happy = self.by_word["兴高采烈"]
        self.assertIn("arousal_high", happy["polarityTags"])
        self.assertEqual(happy["polarityValue"], 2)
        irony = self.by_word["反语"]
        self.assertIn("trait_context_reversal", irony["polarityTags"])
        self.assertEqual(irony["polarityValue"], 0)
        self.assertEqual(self.by_word["残酷的美丽"]["polarityValue"], None)
        self.assertTrue({"trait_mixed", "trait_bittersweet"} <= set(self.by_word["残酷的美丽"]["polarityTags"]))

    def test_all_builtin_labels_are_valid_and_each_word_has_review_metadata(self):
        allowed = {d["key"]: {v["code"] for v in d["values"]} for d in self.catalog["dimensions"]}
        for eid, e in self.catalog["entries"].items():
            for key in taxonomy.DIMENSION_KEYS[:-1]:
                self.assertIsInstance(e[key], list, (eid, key))
                self.assertTrue(set(e[key]) <= allowed[key], (eid, key, set(e[key]) - allowed[key]))
            self.assertIn(e["annotationStatus"], taxonomy.ANNOTATION_STATUSES)
            self.assertIn(e["confidence"], {"high", "medium", "low"})
            self.assertIsInstance(e["polarityValue"], (int, type(None)))
            if e["polarityValue"] is not None:
                self.assertIn(e["polarityValue"], range(-3, 4))
                self.assertNotIsInstance(e["polarityValue"], bool)
                # 复核改动过的极性必须有复核依据，不能沿用“未标注”的旧依据。
                self.assertNotEqual(e["polarityBasis"], "unrated", eid)
            self.assertTrue(set(e["polarityTags"]) <= allowed["polarityValue"])
            for tag in e["polarityTags"]:
                self.assertNotEqual(tag, "unrated-value")

    def test_polarity_null_is_not_zero_and_counts_balance(self):
        stats = self.catalog["stats"]
        pol = stats["polarityValue"]
        self.assertEqual(pol["rated"], 2627)
        self.assertEqual(pol["unrated"], 510)
        self.assertEqual(pol["rated"] + pol["unrated"], 3137)
        self.assertEqual(sum(pol["counts"][k] for k in ("n3", "n2", "n1", "p0", "p1", "p2", "p3")), pol["rated"])
        self.assertEqual(pol["counts"]["unrated"], 510)
        self.assertEqual(pol["counts"]["n3"], 1)
        self.assertEqual(stats["valueCounts"]["pos"]["adverb"], 61)
        self.assertEqual(sum(stats["annotationStatus"].values()), 3137)
        self.assertEqual(stats["annotationStatus"], {
            "reviewed": 37, "provisional": 2549, "context_dependent": 48,
            "unrated": 476, "not_applicable": 27,
        })
        for key in taxonomy.DIMENSION_KEYS[:-1]:
            for code, count in stats["valueCounts"][key].items():
                self.assertIn(code, {v["code"] for v in next(d for d in self.catalog["dimensions"] if d["key"] == key)["values"]})
                self.assertGreater(count, 0)

    def test_unreviewed_machine_mapping_is_not_mislabeled_as_reviewed(self):
        for eid, e in self.catalog["entries"].items():
            if e["confidence"] == "medium":
                self.assertNotEqual(e["annotationStatus"], "reviewed", eid)
            if e["annotationStatus"] == "reviewed":
                self.assertEqual(e["confidence"], "high", eid)

    def test_reviewed_quantifiers_are_not_forced_into_semantic_dims(self):
        for word in ("一场", "一帘", "一滴", "一阵", "一丝", "一盏", "一声", "一条条"):
            e = self.by_word[word]
            self.assertEqual(e["annotationStatus"], "not_applicable", word)
            self.assertEqual(e["pos"], ["pos_modifier", "quantifier"], word)
            self.assertIsNone(e["polarityValue"], word)
            for key in ("domains", "domainSubdomains", "aestheticTones", "imageryFunctions"):
                self.assertEqual(e[key], [], (word, key))
            self.assertIn("reviewNote", e)
            self.assertNotIn("weather_climate", e["domainSubdomains"])

    def test_subdomain_parent_is_present_in_word_domains(self):
        parents = {v["code"]: v.get("parentId") for v in taxonomy.value_map("domainSubdomains").values()}
        for eid, e in self.catalog["entries"].items():
            for sub in e["domainSubdomains"]:
                self.assertIn(parents[sub], e["domains"], (eid, e["word"], sub))

    def test_custom_words_need_explicit_valid_taxonomy(self):
        good = {
            "id": "custom-v16-probe", "word": "测试新词", "builtin": False,
            "taxonomy": {
                "pos": ["noun"], "descriptionObjects": ["abstract"], "domains": ["mind"],
                "domainSubdomains": ["emotion_logic"], "imageryFunctions": ["symbol"],
                "aestheticTones": ["gentle_restrained"], "polarityValue": None,
                "polarityTags": ["trait_mixed"], "annotationStatus": "reviewed",
                "confidence": "medium", "gloss": "只用于测试的自建词。",
            },
        }
        catalogs = taxonomy_facets.build_catalog(self.lexicon + [good])
        self.assertEqual(catalogs["stats"]["entryCount"], 3138)
        hit = catalogs["entries"]["custom-v16-probe"]
        self.assertEqual(hit["origin"], "custom-v16")
        self.assertEqual(hit["polarityValue"], None)
        bad = copy.deepcopy(good)
        bad["id"] = "custom-v16-bad"
        bad["taxonomy"]["domains"] = ["invented-domain"]
        self.assertNotIn("custom-v16-bad", taxonomy_facets.build_catalog(self.lexicon + [good, bad])["entries"])
        legacy_custom = {"id": "custom-legacy", "word": "旧自建词", "builtin": False}
        self.assertNotIn("custom-legacy", taxonomy_facets.build_catalog(self.lexicon + [legacy_custom, good])["entries"])


class TaxonomyReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lexicon = lexicon_seed.build_lexicon()
        cls.report = engine.analyze(samples.default_project(), cls.lexicon)
        cls.facets = cls.report["facets"]

    def test_report_uses_taxonomy_v2_and_still_has_report_compatibility(self):
        data = self.facets
        self.assertEqual(data["schemaVersion"], "2.0.0")
        self.assertEqual(data["taxonomyVersion"], "2.0.0")
        self.assertEqual(len(data["dimensions"]), 7)
        self.assertNotIn("effective", data["summary"]["polarity"])
        pol = data["summary"]["polarity"]
        self.assertEqual(pol["rated"] + pol["unrated"], data["summary"]["markCount"])
        self.assertEqual(sum(row["count"] for row in pol["distribution"]), pol["rated"])
        self.assertEqual(len(pol["distribution"]), 7)
        self.assertIn("byDimension", data["summary"])
        for key in taxonomy.DIMENSION_KEYS[:-1]:
            self.assertEqual(len(data["summary"]["byDimension"][key]), len(data["summary"][key]))
            self.assertEqual(data["summary"]["byDimension"][key], data["summary"][key])
        self.assertGreater(data["phrases"]["total"], 0)
        self.assertFalse(data["context"]["enabled"])

    def test_word_facets_are_complete_and_unrated_has_null(self):
        for word, item in self.facets["words"].items():
            fs = item.get("facets")
            if not fs:
                continue
            for key in taxonomy.DIMENSION_KEYS[:-1]:
                self.assertIsInstance(fs[key], list, (word, key))
            self.assertIn("annotationStatus", fs)
            self.assertIn("polarityTags", fs)
            self.assertIn(item["count"], range(1, 100000))
        project = samples.default_project()
        project["article"] = "月色笼罩着古堡，风里仿佛传来幽灵的叹息。"
        report = engine.analyze(project, self.lexicon)
        self.assertIn("古堡", report["facets"]["words"])
        self.assertIn("幽灵", report["facets"]["words"])
        ancient = report["facets"]["words"]["古堡"]["facets"]
        self.assertIn("time_historic", ancient["domains"])
        self.assertIn("gothic_dark", ancient["aestheticTones"])
        self.assertIn("symbol", ancient["imageryFunctions"])

    def test_unrated_word_stays_null_and_excluded_from_average(self):
        project = samples.default_project()
        project["title"] = "未标注试验"
        project["article"] = "他遇见恶鬼。"
        report = engine.analyze(project, self.lexicon)
        pol = report["facets"]["summary"]["polarity"]
        self.assertEqual((pol["rated"], pol["unrated"], pol["total"]), (0, 1, 1))
        self.assertIsNone(pol["average"])
        word = report["facets"]["words"]["恶鬼"]["facets"]
        self.assertIsNone(word["polarityValue"])
        self.assertIn("gothic_dark", word["aestheticTones"])
        md = engine.build_markdown(report)
        self.assertIn("| 恶鬼 | 1 |", md)
        self.assertIn("未标注 1 处", md)
        self.assertIn("七维词库", md)
        self.assertNotIn("语境后数值极性", md)

    def test_markdown_and_prompt_speak_the_new_taxonomy(self):
        md = engine.build_markdown(self.report)
        prompt = engine.build_ai_prompt(self.report)
        self.assertIn("# 《雾港来信》七维词库审校报告", md)
        self.assertIn("## 三、词库画像与创作线索", md)
        self.assertIn("领域细分", md)
        self.assertIn("七维词库标签与创作约束（Taxonomy 2.0）", prompt)
        self.assertIn("美学基调", prompt)
        self.assertIn("−3", prompt)
        self.assertIn("空集", prompt)
        # v1.6 的报告、导出与 AI 提示词不再携带旧七库/五级极性体系。
        for legacy in ("五级", "旧七库", "七库", "神态表情", "词性占比", "旧版", "中性词", "正面词"):
            self.assertNotIn(legacy, md)
            self.assertNotIn(legacy, prompt)
        self.assertIn("作者工作台", md)
        self.assertIn("作者工作台", prompt)
        self.assertIn("综合达成度", md)
        self.assertNotIn("综合得分", md)
        self.assertNotIn("## 一、总评", md)
        self.assertNotIn("## 五、词性占比", md)
        self.assertNotIn("## 十二、词库标签与极性", md)
        self.assertNotIn("## 十一、待改进问题", prompt)
        # 新报告只保留与七维体系相容的独立问题。
        self.assertIn("## 四、待核对问题", prompt)
        self.assertIn("## 四、待核对问题", md)
        self.assertNotIn("词性占比偏离", prompt)
        self.assertNotIn("词性占比偏离", md)


if __name__ == "__main__":
    unittest.main()
