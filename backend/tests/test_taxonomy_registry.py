"""受控词表文件化与运行时治理：新增标签只改数据，不改源码枚举。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import taxonomy, taxonomy_registry_admin as admin  # noqa: E402


class TaxonomyRegistryGovernanceTests(unittest.TestCase):
    def setUp(self):
        # 不用 mkdtemp/TemporaryDirectory（Windows 受限沙箱下其 0o700 ACL 会让子文件不可写）。
        self._tmp = Path(tempfile.gettempdir()) / f"zhangfa-taxonomy-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._tmp.mkdir(parents=True)
        self.path = self._tmp / "taxonomy_registry.json"
        shutil.copyfile(taxonomy.TAXONOMY_REGISTRY_PATH, self.path)

    def tearDown(self):
        shutil.rmtree(self._tmp)

    def _add(self, **overrides):
        params = dict(
            path=self.path, dimension="domainSubdomains", code="test_bazaar",
            label="测试市集", axis="subdivision", parent_id="society",
            definition="以固定摊位和人群交易为核心的公共空间。", includes="墟市、摊市",
            excludes="纯线上交易", actor="test-curator", reason="验证数据治理",
        )
        params.update(overrides)
        return admin.add_tag(**params)

    def test_add_tag_is_data_only_and_catalog_serves_it_after_restart(self):
        before = json.loads(self.path.read_text(encoding="utf-8"))
        after = self._add()
        self.assertEqual(after["version"], "2.0.1")
        self.assertEqual(len(after["history"]), len(before["history"]) + 1)
        self.assertEqual(after["history"][-1]["action"], "add-tag")
        dim = next(d for d in after["dimensions"] if d["key"] == "domainSubdomains")
        new = next(v for v in dim["values"] if v["code"] == "test_bazaar")
        self.assertTrue(new["active"])
        self.assertEqual(new["version"], "2.0.1")
        self.assertEqual(new["parentId"], "society")
        old = next(v for v in dim["values"] if v["code"] == "architecture")
        self.assertEqual(old["version"], "2.0.0")
        # 新进程只读数据文件即可构建公开目录，无需新增 Python 标签代码。
        env = dict(os.environ, ZHANGFA_TAXONOMY_REGISTRY=str(self.path), PYTHONPATH=str(ROOT))
        code = (
            "import json; from backend import taxonomy, taxonomy_facets; "
            "d=taxonomy.value_map('domainSubdomains')['test_bazaar']; "
            "print(json.dumps({'code': d['code'], 'parent': d['parentId'], 'active': d['active'], 'version': taxonomy.TAXONOMY_VERSION}, ensure_ascii=False))"
        )
        done = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout.strip())
        self.assertEqual(result, {"code": "test_bazaar", "parent": "society", "active": True, "version": "2.0.1"})

    def test_invalid_additions_are_rejected_without_writing(self):
        original = self.path.read_bytes()
        cases = [
            dict(parent_id="space_macro"),  # 二级细分不能挂在横向轴
            dict(parent_id="missing_parent"),
            dict(axis="not-an-axis"),
            dict(code="Bad Code"),
            dict(code="architecture"),  # 全局重复
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    self._add(**overrides)
                self.assertEqual(self.path.read_bytes(), original)

    def test_deactivate_and_reactivate_are_versioned_and_audited(self):
        added = self._add()
        new_code = "test_bazaar"
        off = admin.set_active(self.path, dimension="domainSubdomains", code=new_code, active=False, actor="test-curator", reason="用例停用")
        self.assertEqual(off["version"], "2.0.2")
        value = next(v for v in next(d for d in off["dimensions"] if d["key"] == "domainSubdomains")["values"] if v["code"] == new_code)
        self.assertFalse(value["active"])
        self.assertEqual(value["version"], "2.0.2")
        self.assertEqual(off["history"][-1]["action"], "deactivate-tag")
        on = admin.set_active(self.path, dimension="domainSubdomains", code=new_code, active=True, actor="test-curator", reason="用例恢复")
        self.assertEqual(on["version"], "2.0.3")
        self.assertEqual(on["history"][-1]["action"], "activate-tag")
        self.assertEqual(len(added["history"]) + 2, len(on["history"]))

    def test_registry_in_shipped_release_is_valid_json_data(self):
        doc = json.loads(taxonomy.TAXONOMY_REGISTRY_PATH.read_text(encoding="utf-8"))
        taxonomy.validate_registry_document(doc)
        self.assertEqual(doc["version"], taxonomy.TAXONOMY_VERSION)
        self.assertEqual(sum(len(d["values"]) for d in doc["dimensions"]), 175)
        self.assertTrue(doc["history"])


if __name__ == "__main__":
    unittest.main()
