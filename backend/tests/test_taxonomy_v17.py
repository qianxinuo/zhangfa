"""v1.7 作者工作台：在七维词库上重建的自设目标与达成度。"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import engine, lexicon_seed, samples, taxonomy_workbench  # noqa: E402


class TaxonomyWorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lexicon = lexicon_seed.build_lexicon()
        cls.base_project = samples.default_project()
        cls.report = engine.analyze(copy.deepcopy(cls.base_project), cls.lexicon)
        cls.workbench = cls.report["workbench"]

    def analyze(self, mutate=None, project=None):
        current = copy.deepcopy(project if project is not None else self.base_project)
        if mutate is not None:
            mutate(current)
        return engine.analyze(current, self.lexicon)

    def test_report_workbench_is_authored_target_score_not_old_quality_score(self):
        wb = self.workbench
        self.assertEqual(wb["schemaVersion"], "2.0")
        self.assertEqual(wb["kind"], "author-expectations")
        self.assertEqual([g["key"] for g in wb["groups"]], ["composition", "globalPolarity", "repetition", "sentenceDiversity"])
        self.assertIn("不是文学的优劣评分", wb["summary"])
        self.assertIn("等权", wb["methodNote"])
        self.assertEqual(wb["enabledRuleCount"], len(wb["contributions"]))
        self.assertEqual(wb["passCount"] + wb["warnCount"] + wb["failCount"], wb["enabledRuleCount"])
        self.assertEqual(wb["verdict"], "low" if wb["score"] < 70 else wb["verdict"])
        self.assertTrue(all(0 <= item["score"] <= 100 for item in wb["contributions"]))
        average = round(sum(item["score"] for item in wb["contributions"]) / len(wb["contributions"]))
        self.assertEqual(wb["score"], average)

    def test_new_numeric_polarity_replaces_old_five_level_buckets(self):
        summary = self.report["facets"]["summary"]["polarity"]
        distribution = summary["distribution"]
        expected = {
            "positive": sum(row["count"] for row in distribution if row["value"] > 0),
            "neutral": sum(row["count"] for row in distribution if row["value"] == 0),
            "negative": sum(row["count"] for row in distribution if row["value"] < 0),
        }
        gp = self.workbench["globalPolarity"]
        self.assertEqual({row["key"]: row["count"] for row in gp["rows"]}, expected)
        self.assertEqual(gp["rated"], summary["rated"])
        self.assertEqual(gp["unrated"], summary["unrated"])
        self.assertEqual(gp["average"], summary["average"])
        self.assertEqual(sum(row["actual"] for row in gp["rows"]), 100)
        self.assertNotIn("effective", gp)
        self.assertNotIn("fiveLevel", gp)

    def test_unrated_words_are_null_not_zero_and_do_not_enter_scoring(self):
        report = self.analyze(lambda project: project.update(title="未标注试验", article="他遇见恶鬼。"))
        wb = report["workbench"]
        gp = wb["globalPolarity"]
        self.assertEqual((gp["rated"], gp["unrated"], gp["totalHits"]), (0, 1, 1))
        self.assertIsNone(gp["average"])
        self.assertTrue(gp["empty"])
        self.assertTrue(all(row["count"] == 0 for row in gp["rows"]))
        self.assertNotIn("globalPolarity", {item["group"] for item in wb["contributions"]})
        md = "\n".join(taxonomy_workbench.markdown_lines(wb))
        prompt = "\n".join(taxonomy_workbench.prompt_lines(wb))
        self.assertIn("未标注 1 次", md)
        self.assertNotIn("None", md)
        self.assertNotIn("None 分", prompt)

    def test_author_target_changes_the_score(self):
        p = copy.deepcopy(self.base_project)
        baseline = self.workbench["composition"]["rows"]
        p["shares"] = {row["key"]: row["actual"] for row in baseline}
        report = self.analyze(project=p)
        composition = report["workbench"]["composition"]
        self.assertEqual(composition["score"], 100)
        self.assertEqual([row["diff"] for row in composition["rows"]], [0, 0, 0, 0, 0])
        self.assertTrue(all(row["status"] == "pass" for row in composition["rows"]))
        self.assertGreater(report["workbench"]["score"], self.workbench["score"])

    def test_closed_polarity_bucket_is_excluded_from_denominator(self):
        def mutate(project):
            project["sentimentRequirement"]["enabled"]["positive"] = False

        wb = self.analyze(mutate)["workbench"]
        positive = next(row for row in wb["globalPolarity"]["rows"] if row["key"] == "positive")
        self.assertEqual(positive["status"], "off")
        self.assertIsNone(positive["target"])
        self.assertIsNone(positive["actual"])
        self.assertIsNone(positive["score"])
        self.assertNotIn("globalPolarity:positive", {item["key"] for item in wb["contributions"]})
        active = [row for row in wb["globalPolarity"]["rows"] if row["status"] != "off"]
        self.assertEqual(sum(row["actual"] for row in active), 100)

    def test_disabled_character_and_scene_groups_do_not_score_or_fail(self):
        def mutate(project):
            project["polarityRequirement"]["character"]["enabled"] = False
            project["polarityRequirement"]["scene"]["enabled"] = False

        wb = self.analyze(mutate)["workbench"]
        self.assertTrue(wb["characters"] and wb["scenes"])
        for unit in wb["characters"] + wb["scenes"]:
            self.assertFalse(unit["enabled"])
            self.assertEqual(unit["status"], "off")
            self.assertIsNone(unit["score"])
            self.assertTrue(all(row["status"] == "off" and row["score"] is None for row in unit["rows"]))
        groups = {item["group"] for item in wb["contributions"]}
        self.assertFalse({"character", "scene"} & groups)

    def test_one_character_can_be_switched_off_independently(self):
        def mutate(project):
            project["characters"][0]["polarityEnabled"] = False

        wb = self.analyze(mutate)["workbench"]
        first, second = wb["characters"][:2]
        self.assertFalse(first["enabled"])
        self.assertEqual(first["status"], "off")
        self.assertIsNone(first["score"])
        self.assertTrue(second["enabled"])
        self.assertNotEqual(second["status"], "off")
        self.assertFalse(any(item["label"].startswith(first["title"] + " · ") for item in wb["contributions"]))
        self.assertTrue(any(item["label"].startswith(second["title"] + " · ") for item in wb["contributions"]))

    def test_disabled_sentence_and_repetition_rules_leave_the_average(self):
        def mutate(project):
            project["sentenceDiversity"]["enabled"] = False
            project["repetition"]["shareEnabled"] = False
            project["repetition"]["countEnabled"] = False

        wb = self.analyze(mutate)["workbench"]
        self.assertFalse(wb["sentenceDiversity"]["enabled"])
        self.assertEqual(wb["sentenceDiversity"]["status"], "off")
        self.assertIsNone(wb["sentenceDiversity"]["score"])
        self.assertFalse(wb["repetition"]["enabled"])
        self.assertEqual(wb["repetition"]["status"], "off")
        self.assertIsNone(wb["repetition"]["score"])
        groups = {item["group"] for item in wb["contributions"]}
        self.assertNotIn("sentenceDiversity", groups)
        self.assertNotIn("repetition", groups)

    def test_repetition_share_and_count_switches_are_independent(self):
        def mutate(project):
            project["repetition"]["shareEnabled"] = False
            project["repetition"]["countEnabled"] = True

        wb = self.analyze(mutate)["workbench"]
        rep = wb["repetition"]
        self.assertFalse(rep["share"]["enabled"])
        self.assertIsNone(rep["share"]["score"])
        self.assertEqual(rep["share"]["status"], "off")
        self.assertTrue(rep["count"]["enabled"])
        self.assertEqual(len([item for item in wb["contributions"] if item["group"] == "repetition"]), 1)

    def test_markdown_and_prompt_keep_the_author_workbench_and_handle_legacy_reports(self):
        wb = self.workbench
        md = engine.build_markdown(self.report)
        prompt = engine.build_ai_prompt(self.report)
        self.assertIn("## 作者工作台 · 与自己设定的目标对照", md)
        self.assertIn(f"综合达成度：**{wb['score']} 分**", md)
        self.assertIn("不是文学的优劣评分", md)
        self.assertIn("## 作者工作台：自设目标与达成度", prompt)
        self.assertIn(f"综合达成度 {wb['score']} 分", prompt)
        self.assertIn("绝对不是文学质量评价", prompt)
        legacy = copy.deepcopy(self.report)
        legacy.pop("workbench", None)
        self.assertNotIn("综合达成度", engine.build_markdown(legacy))
        self.assertNotIn("## 作者工作台：自设目标与达成度", engine.build_ai_prompt(legacy))

    def test_empty_and_missing_workbench_sections_are_safe(self):
        wb = taxonomy_workbench.build_workbench({}, {})
        self.assertEqual(wb["schemaVersion"], "2.0")
        self.assertIn("score", wb)
        self.assertIsInstance(wb["contributions"], list)
        self.assertEqual(wb["enabledRuleCount"], len(wb["contributions"]))
        self.assertEqual(taxonomy_workbench.markdown_lines(None), [])
        self.assertEqual(taxonomy_workbench.prompt_lines(None), [])


if __name__ == "__main__":
    unittest.main()
