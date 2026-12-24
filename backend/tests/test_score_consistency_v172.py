"""v1.7.2 回归：同一份作者工作台报告只能有一个公开分数。

引擎为兼容旧协议仍会先计算旧质量分；跨过存储边界后，历史摘要、报告选择器、
报告详情、导出和 Markdown 都必须读工作台给出的同一组 score/verdict/summary。
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import storage, taxonomy_workbench  # noqa: E402


class PublicScoringTests(unittest.TestCase):
    def test_internal_workbench_verdicts_project_to_distinct_public_verdicts(self):
        expected = {
            97: ("author_aligned", "贴近预期", "success"),
            85: ("author_aligned", "贴近预期", "success"),
            84: ("author_close", "尚有偏差", "warning"),
            70: ("author_close", "尚有偏差", "warning"),
            69: ("author_apart", "偏离预期", "danger"),
            0: ("author_apart", "偏离预期", "danger"),
        }
        for score, (verdict, label, tone) in expected.items():
            with self.subTest(score=score):
                public = taxonomy_workbench.public_scoring(
                    {"kind": "author-expectations", "score": score, "summary": "测试摘要"}
                )
                self.assertEqual(
                    (public["score"], public["verdict"], public["verdictLabel"], public["verdictTone"]),
                    (score, verdict, label, tone),
                )

    def test_no_enabled_computable_target_is_unset_not_zero(self):
        public = taxonomy_workbench.public_scoring(
            {"kind": "author-expectations", "score": None, "passCount": 0, "warnCount": 0, "failCount": 0}
        )
        self.assertEqual((public["score"], public["verdict"], public["verdictLabel"]), (None, "author_unset", "未设目标"))
        report = {
            "score": 99,
            "verdict": "excellent",
            "verdictLabel": "文采斐然",
            "summary": "旧质量分",
            "issues": [],
            "workbench": {
                "kind": "author-expectations",
                "score": None,
                "summary": "所有目标都已关闭，不计算综合达成度。",
                "passCount": 0,
                "warnCount": 0,
                "failCount": 0,
            },
        }
        self.assertTrue(storage._canonicalize_author_report(report))
        self.assertIsNone(report["score"])
        self.assertEqual((report["verdict"], report["verdictLabel"]), ("author_unset", "未设目标"))
        self.assertEqual(report["legacyAudit"]["score"], 99)
        summary = storage.summarize_report(report)
        self.assertEqual((summary["score"], summary["verdict"], summary["verdictLabel"]), (None, "author_unset", "未设目标"))

    def test_legacy_report_without_workbench_keeps_its_own_score(self):
        old = {
            "id": "rep_old",
            "projectTitle": "旧报告",
            "score": 52,
            "verdict": "off_track",
            "verdictLabel": "未达标",
            "issues": [{"code": "sentiment_share"}, {"code": "name_tag"}, {"code": "other"}],
        }
        before = copy.deepcopy(old)
        self.assertFalse(storage._canonicalize_author_report(old))
        self.assertEqual(old, before)
        self.assertEqual(
            (storage.summarize_report(old)["score"], storage.summarize_report(old)["issueCount"]), (52, 3)
        )


class PersistedScoreConsistencyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="zhangfa-score-consistency-")
        self.data_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _create_author_report(self):
        store = storage.Storage(self.data_dir)
        project = store.get_project()
        report, _saved_project, summaries, _revision = store.check(project, expected_revision=0)
        return store, report, summaries

    def test_new_author_report_has_one_public_story_across_all_views_and_disk(self):
        store, report, summaries = self._create_author_report()
        expected = (97, "author_aligned", "贴近预期")
        self.assertEqual((report["score"], report["verdict"], report["verdictLabel"]), expected)
        self.assertEqual(len(report["issues"]), 4)
        self.assertEqual(
            (report["legacyAudit"]["score"], report["legacyAudit"]["verdict"], len(report["legacyAudit"]["issues"])),
            (52, "off_track", 16),
        )
        summary = summaries[0]
        self.assertEqual((summary["score"], summary["verdict"], summary["verdictLabel"], summary["issueCount"]), (*expected, 4))
        self.assertEqual(store.list_reports(), summaries)
        detail = store.get_report(report["id"])
        self.assertEqual((detail["score"], detail["verdict"], detail["verdictLabel"], len(detail["issues"])), (*expected, 4))

        boot = store.bootstrap()
        self.assertEqual(
            (boot["reports"][0]["score"], boot["reports"][0]["verdict"], boot["reports"][0]["verdictLabel"], boot["reports"][0]["issueCount"]),
            (*expected, 4),
        )
        on_disk = json.loads((self.data_dir / "state.json").read_text(encoding="utf-8"))["reports"][0]
        self.assertEqual((on_disk["score"], on_disk["verdict"], on_disk["verdictLabel"], len(on_disk["issues"])), (*expected, 4))

    def test_pre_fix_persisted_inconsistent_report_is_healed_on_reload(self):
        store, report, _summaries = self._create_author_report()
        state_path = self.data_dir / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        old = state["reports"][0]
        # 模拟 v1.7.1 已经落盘的文件：顶层还是旧质量分，new workbench 是 97。
        old.update(
            {
                "score": 52,
                "verdict": "off_track",
                "verdictLabel": "未达标",
                "summary": "旧质量分摘要",
                "issues": report["legacyAudit"]["issues"],
            }
        )
        old.pop("legacyAudit", None)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

        healed = storage.Storage(self.data_dir)
        boot = healed.bootstrap()
        self.assertEqual(boot["revision"], state["revision"], "修复报告字段不得重置 revision")
        listed = boot["reports"][0]
        self.assertEqual((listed["score"], listed["verdict"], listed["verdictLabel"], listed["issueCount"]), (97, "author_aligned", "贴近预期", 4))
        detail = healed.get_report(report["id"])
        self.assertEqual((detail["score"], detail["verdict"], detail["verdictLabel"], len(detail["issues"])), (97, "author_aligned", "贴近预期", 4))
        self.assertEqual((detail["legacyAudit"]["score"], len(detail["legacyAudit"]["issues"])), (52, 16))
        persisted = json.loads(state_path.read_text(encoding="utf-8"))["reports"][0]
        self.assertEqual((persisted["score"], persisted["verdict"], len(persisted["issues"])), (97, "author_aligned", 4))

    def test_reopening_a_canonical_report_is_idempotent(self):
        store, report, summaries = self._create_author_report()
        legacy = copy.deepcopy(report["legacyAudit"])
        reopened = storage.Storage(self.data_dir)
        self.assertEqual(reopened.bootstrap()["reports"], summaries)
        again = reopened.get_report(report["id"])
        self.assertEqual(again["legacyAudit"], legacy)
        self.assertEqual((again["score"], again["verdict"]), (97, "author_aligned"))


if __name__ == "__main__":
    unittest.main()
