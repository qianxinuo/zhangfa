"""backend/tests/test_server.py — 真实 HTTP 集成测试（只用标准库 unittest）。

覆盖：健康检查 / CORS / 启动 seed / 项目保存 / 真实 engine 审校 / 词库替换与重置 /
演示数据 / 历史（含 30 条上限、单删与批量删除）/ 导出 Markdown、JSON / 静态资源与 SPA 回退 /
路径穿越 / 非法输入 / 404、405 / 持久化重启 / 原子写 / 损坏 state 备份重建 / 并发写 /
v2（词性占比 / 用词复用 / 允许非正式表达）：默认值补齐、归一、422 严格校验、旧报告兼容 /
v3（7 库 5 级极性 8 类词性（内置 7 类）词库严格校验、角色与场景倾向要求、句式多样性、v1 393 / v2 969
旧词库迁移、旧报告兼容、POST /api/reports/bulk-delete）/ v4（逐角色倾向开关与目标、v3→v4 项目/词库迁移、3/3 夹紧、旧 payload 缺省补齐、/api/check 贯通）。

运行（在项目根目录）::

    python -m unittest discover -s backend/tests -v
    python -m unittest backend.tests.test_server -v
    python backend/tests/test_server.py
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import APP_NAME, APP_VERSION  # noqa: E402
from backend import samples  # noqa: E402
from backend import storage as storage_module  # noqa: E402
from backend.engine import ENGINE_VERSION  # noqa: E402
from backend.server import create_server  # noqa: E402
from backend.storage import (  # noqa: E402
    CATEGORIES,
    DEFAULT_LEXICON_VERSION,
    DEFAULT_POLARITY_REQUIREMENT,
    DEFAULT_REPETITION,
    DEFAULT_RULES,
    DEFAULT_SENTIMENT_ENABLED,
    DEFAULT_SENTIMENT_TARGETS,
    DEFAULT_SENTENCE_DIVERSITY,
    DEFAULT_SHARES,
    MAX_BULK_DELETE,
    MAX_CONTEXT_CHARS,
    MAX_LEXICON_ENTRIES,
    MAX_REPORTS,
    NON_POLARITY_CATEGORIES,
    POLARITIES,
    POLARITY_CATEGORIES,
    ProjectFieldError,
    SPEECH_ACTS,
    Storage,
    TAG_ENUMS,
    TAG_FIELDS,
    ValidationError,
    WORD_CLASSES,
    default_data_dir,
    validate_lexicon,
    validate_project,
)

# v2 旧词库快照（969 条，旧 schema）：zlib 压缩 + base64，仅用于 v1/v2 → v3 迁移测试。
# 解码后为旧 build_lexicon() 的输出（emotion 398 / action 273 / modality 137 / scene 161）。
LEGACY_LEXICON_V2_ZLIB_B64 = (
    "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"
)

INDEX_HTML = (
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
    "<title>章法</title></head><body><div id=\"root\"></div>"
    '<script type="module" src="/assets/app.js"></script></body></html>'
)
APP_JS = 'console.log("zhangfa-test-asset");\n'
FAVICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"></svg>\n'

# 默认规则下：名字在引号前、带动作/形容词归属，可用真实 engine 跑出完整报告。
SAMPLE_ARTICLE = (
    "雨下了一整夜，巷口的灯在风里轻轻摇晃。\n\n"
    "林晚站在门槛边，手指紧紧攥着伞柄，听见脚步声越来越近。\n\n"
    "林晚低声说：“你终于来了。”\n\n"
    "陈默笑了笑，把伞收起来：“路上堵车，让你久等了。”\n\n"
    "林晚轻轻叹了口气，转身推开门：“进来吧，茶还热着。”\n"
)

REPORT_REQUIRED_KEYS = {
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
    "characters",
    "ruleChecks",
    "issues",
    "tags",
    "dialogueLines",
    "paragraphs",
    "strengths",
    "suggestions",
    "aiPrompt",
    "markdown",
    "meta",
    "languageChecks",
    "sentimentCheck",
    "polarityCheck",
    "sentenceDiversity",
    "repetition",
    "europeanized",
    "informal",
}
SUMMARY_KEYS = {
    "id",
    "title",
    "chapterLabel",
    "createdAt",
    "score",
    "verdict",
    "verdictLabel",
    "wordCount",
    "issueCount",
    "excerpt",
}


def has_cjk(text: str) -> bool:
    return isinstance(text, str) and re.search(r"[\u4e00-\u9fff]", text) is not None


V3_CATEGORY_DEFAULTS = {
    "emotion": {"wordClass": "形容词", "polarity": None, "emotionTag": "喜悦"},
    "action": {"wordClass": "动词", "polarity": "weak_positive", "bodyPart": "头部"},
    "expression": {"wordClass": "动词", "polarity": "weak_positive", "expressionRegion": "眼部"},
    "psyche": {"wordClass": "形容词", "polarity": None, "psycheDimension": "认知"},
    "appearance": {"wordClass": "名词", "polarity": "neutral", "appearanceKind": "容貌"},
    "scene": {"wordClass": "名词", "polarity": "weak_negative", "sceneKind": "天象气候"},
    "imagery": {"wordClass": "名词", "polarity": None, "imageryKind": "暗黑意象"},
}


def make_lex_entry(word="测试词", category="action", **overrides) -> dict:
    """构造一条合法的 v3 词条（按分类补齐默认词性 / 极性 / 标签字段）。"""
    entry = {"id": f"test_{category}_{word}", "word": word, "category": category}
    entry.update(V3_CATEGORY_DEFAULTS[category])
    entry.update(overrides)
    return entry


def load_legacy_v2_lexicon() -> list[dict]:
    """还原 v2 旧词库快照（969 条，zlib+base64 内嵌；旧 schema：sentiment/modality 等）。"""
    raw = zlib.decompress(base64.b64decode(LEGACY_LEXICON_V2_ZLIB_B64))
    return json.loads(raw.decode("utf-8"))


def legacy_v1_lexicon(old_v2_lexicon: list[dict]) -> list[dict]:
    """从 v2 快照里按旧 id 阈值切出 v1 的 393 条（em_001–150 / act_001–116 / mod_001–058 / scn_001–069）。"""
    limits = {"em": 150, "act": 116, "mod": 58, "scn": 69}
    out = []
    for entry in old_v2_lexicon:
        prefix, _sep, number = entry["id"].rpartition("_")
        if prefix in limits and int(number) <= limits[prefix]:
            out.append(entry)
    return out


def make_project(**overrides) -> dict:
    """构造一个合法的审校项目（默认使用 SAMPLE_ARTICLE / 默认规则）。"""
    project = {
        "title": "雨夜来客",
        "chapterLabel": "第一章 · 夜雨",
        "article": SAMPLE_ARTICLE,
        "characters": [{"name": "林晚"}, {"name": "陈默"}],
        "toggles": {"narration": True, "action": True, "modality": True, "scene": True},
        "shares": dict(DEFAULT_SHARES),
        "rules": dict(DEFAULT_RULES),
    }
    project.update(overrides)
    return project


class ServerTestCase(unittest.TestCase):
    maxDiff = None

    # -- 生命周期 -----------------------------------------------------------

    def setUp(self) -> None:
        # 注意：不用 tempfile.TemporaryDirectory —— 在受限令牌（如 DSH 沙箱）下，
        # mkdtemp 在 Windows 上设置的 0o700 ACL 会让随后创建的子目录不可写。
        # 这里用普通 mkdir 建唯一目录，并在 tearDown 里自行清理。
        self.tmp = (
            Path(tempfile.gettempdir())
            / f"zhangfa-server-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        )
        self.tmp.mkdir(parents=True)
        self.data_dir = self.tmp / "data"
        self.web_dir = self.tmp / "web"
        (self.web_dir / "assets").mkdir(parents=True)
        (self.web_dir / "index.html").write_text(INDEX_HTML, encoding="utf-8")
        (self.web_dir / "assets" / "app.js").write_text(APP_JS, encoding="utf-8")
        (self.web_dir / "favicon.svg").write_text(FAVICON_SVG, encoding="utf-8")
        (self.tmp / "secret.txt").write_text("TOP-SECRET-DO-NOT-LEAK", encoding="utf-8")
        self._servers: list[tuple[object, threading.Thread]] = []
        # DATA-02：If-Match / revision 自动跟踪。旧测试发送写请求时由 helper 自动带上当前
        # revision，并在并发 409 时用响应里的当前 revision 有限次重试（保持旧测试“并发写都成功”
        # 的意图）；需要显式测试 If-Match 语义的用例传 headers={"If-Match": ...} 或 auto_revision=False。
        self._rev: int | None = None
        self._auto_revision = True
        self.start_server()

    def tearDown(self) -> None:
        for server, thread in reversed(self._servers):
            try:
                server.shutdown()
            except Exception:  # noqa: BLE001
                pass
            try:
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
            thread.join(timeout=5)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start_server(self, *, web_dir=None, data_dir=None):
        server, port = create_server(
            port=0,
            data_dir=data_dir if data_dir is not None else self.data_dir,
            web_dir=web_dir if web_dir is not None else self.web_dir,
        )
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        self._servers.append((server, thread))
        self.server = server
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self._rev = None  # 新服务器可能指向另一数据目录；首次写请求时从 bootstrap 惰性同步
        return server, port

    # -- HTTP 辅助 ----------------------------------------------------------

    def _sync_revision(self, port=None) -> int:
        """从 bootstrap 读取当前 revision（自动补齐 If-Match 前的惰性同步）。"""
        conn = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=60)
        try:
            conn.request("GET", "/api/bootstrap")
            resp = conn.getresponse()
            payload = resp.read()
            data = json.loads(payload.decode("utf-8"))
        finally:
            conn.close()
        rev = data.get("revision")
        if not isinstance(rev, int) or isinstance(rev, bool):
            raise AssertionError(f"/api/bootstrap 未返回整数 revision：{data.get('revision')!r}")
        self._rev = rev
        return rev

    def http(self, method, path, body=None, *, raw=None, headers=None, port=None, auto_revision=None):
        """发原始 HTTP 请求。

        auto_revision（默认 self._auto_revision）为 True 时：对 /api/* 的写方法自动补
        ``If-Match: <当前 revision>``（若调用方未显式提供），并在 409 revision_conflict 时
        用响应里的当前 revision 重试（最多 6 次）。显式 If-Match 或 auto_revision=False 时
        完全按调用方给的头发送、不做重试。
        """
        auto = self._auto_revision if auto_revision is None else auto_revision
        attempts = 20 if auto else 1
        target_port = port or self.port
        result = None
        next_rev: int | None = None
        for attempt in range(attempts):
            hdrs = dict(headers or {})
            data = raw
            if body is not None:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
            auto_added = False
            if (
                auto
                and method.upper() in ("POST", "PUT", "DELETE", "PATCH")
                and path.startswith("/api/")
                and not any(k.lower() == "if-match" for k in hdrs)
            ):
                if next_rev is None:
                    if self._rev is None:
                        self._sync_revision(target_port)
                    next_rev = self._rev
                hdrs["If-Match"] = str(next_rev)
                auto_added = True
            conn = http.client.HTTPConnection("127.0.0.1", target_port, timeout=60)
            try:
                conn.request(method, path, body=data, headers=hdrs)
                resp = conn.getresponse()
                payload = resp.read()
                result = (resp.status, {k.lower(): v for k, v in resp.getheaders()}, payload)
            finally:
                conn.close()
            decoded = None
            if result[2].strip():
                try:
                    decoded = json.loads(result[2].decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    decoded = None
            if isinstance(decoded, dict):
                rev = decoded.get("revision")
                if isinstance(rev, int) and not isinstance(rev, bool):
                    self._rev = rev
                    if auto_added:
                        next_rev = rev
                if (
                    auto_added
                    and result[0] == 409
                    and attempt + 1 < attempts
                    and decoded.get("code") == "revision_conflict"
                ):
                    time.sleep(0.003 + 0.002 * attempt)
                    continue
            return result
        assert result is not None
        return result

    def call(self, method, path, body=None, *, raw=None, headers=None, expect=200, port=None, auto_revision=None):
        """发请求并断言状态码；返回 (解析后的 JSON, 小写响应头)。"""
        status, hdrs, payload = self.http(
            method, path, body=body, raw=raw, headers=headers, port=port, auto_revision=auto_revision
        )
        if expect is not None:
            self.assertEqual(
                status,
                expect,
                f"{method} {path} 期望 {expect}，实际 {status}：{payload[:400]!r}",
            )
        data = None
        if payload.strip():
            try:
                data = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                data = None
        return data, hdrs

    def expect_error(
        self, method, path, body=None, *, expect=400, raw=None, contains=None, headers=None, auto_revision=None
    ):
        data, _hdrs = self.call(
            method, path, body, raw=raw, expect=expect, headers=headers, auto_revision=auto_revision
        )
        self.assertIsInstance(data, dict, f"{method} {path} 的错误响应应为 JSON 对象")
        message = data.get("error")
        self.assertIsInstance(message, str, "错误响应必须带 error 字符串")
        self.assertTrue(message.strip(), "error 不能为空")
        self.assertTrue(has_cjk(message), f"错误提示应为中文：{message!r}")
        if contains:
            self.assertIn(contains, message)
        return message

    def read_state(self) -> dict:
        return json.loads((self.data_dir / "state.json").read_text(encoding="utf-8"))

    def create_report(self, project=None, *, title=None, article=None):
        payload = dict(project) if project is not None else make_project()
        if title is not None:
            payload["title"] = title
        if article is not None:
            payload["article"] = article
        data, _ = self.call("POST", "/api/check", {"project": payload})
        return data

    # ======================================================================
    # 1. 健康检查 / 绑定 / CORS
    # ======================================================================

    def test_health_binding_and_headers(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1", "只能监听 127.0.0.1")
        self.assertNotEqual(self.port, 0, "port=0 应回传系统分配的真实端口")
        data, hdrs = self.call("GET", "/api/health")
        self.assertEqual(data["ok"], True)
        self.assertEqual(data["name"], APP_NAME)
        self.assertEqual(data["version"], APP_VERSION)
        self.assertEqual(hdrs.get("content-type"), "application/json; charset=utf-8")
        # SEC-01：默认拒绝跨源，无 Origin 的非浏览器调用不再返回通配 CORS 头。
        self.assertNotIn("access-control-allow-origin", hdrs)
        self.assertNotIn("access-control-allow-methods", hdrs)
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
        # 同源 Origin（与 Host 一致）→ 回显确切 Origin，并带 Vary: Origin
        same_origin = f"http://127.0.0.1:{self.port}"
        _data, cors_hdrs = self.call("GET", "/api/health", headers={"Origin": same_origin})
        self.assertEqual(cors_hdrs.get("access-control-allow-origin"), same_origin)
        self.assertEqual(cors_hdrs.get("vary"), "Origin")
        self.assertIn("If-Match", cors_hdrs.get("access-control-allow-headers", ""))
        # 结尾斜杠归一化
        data2, _ = self.call("GET", "/api/health/")
        self.assertEqual(data2["ok"], True)

    def test_cors_preflight(self):
        # 同源预检（Origin == http://<Host>）→ 204，回显确切 Origin（不再是 *）
        same_origin = f"http://127.0.0.1:{self.port}"
        status, hdrs, payload = self.http(
            "OPTIONS",
            "/api/check",
            headers={
                "Origin": same_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        self.assertEqual(status, 204)
        self.assertEqual(payload, b"")
        self.assertEqual(hdrs.get("access-control-allow-origin"), same_origin)
        self.assertEqual(hdrs.get("vary"), "Origin")
        methods = hdrs.get("access-control-allow-methods", "")
        for method in ("GET", "POST", "PUT", "DELETE", "OPTIONS"):
            self.assertIn(method, methods)
        allow_headers = hdrs.get("access-control-allow-headers", "")
        self.assertIn("Content-Type", allow_headers)
        self.assertIn("If-Match", allow_headers, "预检必须允许 DATA-02 的 If-Match 头")
        # 无 Origin 的非浏览器 OPTIONS：204 但不带 CORS 允许头；未知路径同样处理
        status2, _, _ = self.http("OPTIONS", "/api/whatever")
        self.assertEqual(status2, 204)
        status2b, hdrs2b, _ = self.http("OPTIONS", "/api/check")
        self.assertEqual(status2b, 204)
        self.assertNotIn("access-control-allow-origin", hdrs2b)
        # SEC-01 默认拒绝跨源：其他来源的预检 → 403 中文 JSON，且不返回任何 CORS 允许头
        status3, hdrs3, payload3 = self.http(
            "OPTIONS",
            "/api/check",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(status3, 403)
        self.assertNotIn("access-control-allow-origin", hdrs3)
        self.assertNotIn("access-control-allow-methods", hdrs3)
        err = json.loads(payload3.decode("utf-8"))
        self.assertEqual(err.get("code"), "cross_origin_forbidden")
        self.assertTrue(has_cjk(err["error"]))

    # ======================================================================
    # 2. 首次 seed / bootstrap
    # ======================================================================

    def test_bootstrap_seeded_from_samples(self):
        data, hdrs = self.call("GET", "/api/bootstrap")
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(set(data.keys()), {"project", "lexicon", "reports", "meta", "revision", "facets"})
        self.assertEqual(data["revision"], 0, "全新数据的 revision 从 0 开始")
        self.assertEqual(hdrs.get("etag"), '"0"', "bootstrap 同时给 ETag: \"<revision>\"")
        project = data["project"]
        lexicon = data["lexicon"]
        self.assertEqual(data["reports"], [])
        self.assertEqual(data["meta"]["dataDir"], str(self.data_dir.resolve()))
        self.assertEqual(data["meta"]["version"], APP_VERSION)
        self.assertEqual(
            data["meta"]["engineVersion"], ENGINE_VERSION, "bootstrap meta.engineVersion 必须为评分引擎版本"
        )
        self.assertEqual(
            set(data["meta"].keys()),
            {"dataDir", "lexiconCount", "reportCount", "version", "engineVersion"},
            "meta 新增 engineVersion；其余键保持不变",
        )
        self.assertEqual(data["meta"]["reportCount"], 0)
        self.assertEqual(data["meta"]["lexiconCount"], len(lexicon))
        # 默认项目来自 samples；v3 的极性要求与句式多样性缺省自动补齐
        default_project = samples.default_project()
        self.assertEqual(project["title"], default_project["title"])
        self.assertEqual(project["article"], default_project["article"])
        self.assertIn("雾港来信", project["title"])
        self.assertIn("潮声", project["chapterLabel"])
        self.assertGreaterEqual(len(project["article"]), 800)
        names = {c["name"] for c in project["characters"]}
        self.assertTrue({"林夏", "周予"} <= names)
        self.assertRegex(project["updatedAt"], r"[+-]\d{2}:\d{2}$")
        self.assertEqual(project["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(project["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertEqual(
            project["polarityRequirement"]["character"],
            {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
        )
        self.assertEqual(
            project["polarityRequirement"]["scene"],
            {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
        )
        self.assertEqual(
            project["sentenceDiversity"], {"enabled": True, "windowSize": 5, "maxRepeat": 2}
        )
        # v3 内置词库：7 库、5 级极性、>= 1600 条，已去重、全部 builtin 且通过严格校验
        self.assertGreaterEqual(
            tuple(int(part) for part in DEFAULT_LEXICON_VERSION.split(".")), (4, 3)
        )
        self.assertEqual(MAX_LEXICON_ENTRIES, 5000)
        self.assertGreaterEqual(len(lexicon), 1600)
        self.assertEqual(len(lexicon), len(samples.default_lexicon()))
        normalized = validate_lexicon(lexicon)
        self.assertEqual(len(normalized), len(lexicon))
        self.assertEqual(validate_lexicon(normalized), normalized, "seed 词条必须通过严格校验且幂等")
        self.assertTrue(all(e.get("builtin") is True for e in lexicon))
        pairs = [(e["word"], e["category"]) for e in lexicon]
        self.assertEqual(len(pairs), len(set(pairs)), "内置词库按 (word, category) 去重后不应有重复")
        self.assertEqual(len({e["id"] for e in lexicon}), len(lexicon), "内置词条 id 应唯一")
        self.assertEqual({e["category"] for e in lexicon}, set(CATEGORIES))
        self.assertEqual(len(CATEGORIES), 7)
        for category in CATEGORIES:
            subset = [e for e in lexicon if e["category"] == category]
            self.assertTrue(subset, f"{category} 库不应为空")
            if category in POLARITY_CATEGORIES:
                self.assertTrue(all(e["polarity"] in POLARITIES for e in subset))
            else:
                self.assertTrue(all(e["polarity"] is None for e in subset))
        self.assertEqual(
            set(POLARITIES),
            {"strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative"},
        )
        # 落盘文件
        state = self.read_state()
        self.assertEqual(state["version"], 1)
        self.assertEqual(state["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(state["project"]["title"], default_project["title"])
        self.assertEqual(state["project"]["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(state["project"]["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertEqual(len(state["lexicon"]), len(lexicon))
        self.assertEqual(state["reports"], [])
        self.assertTrue((self.data_dir / "exports").is_dir())

    def test_legacy_lexicon_seed_is_merged_once(self):
        """v2 旧 state（marker 2.0.0 / 旧 969 条 + 自拟词）启动迁移到 v3：旧词与自拟全保留、一次性、幂等。"""
        old_lex = load_legacy_v2_lexicon()
        self.assertEqual(len(old_lex), 969, "内嵌快照应还原 v2 的 969 条旧词库")
        self.assertEqual({e["category"] for e in old_lex}, {"emotion", "action", "modality", "scene"})

        self.call("PUT", "/api/project", make_project(title="旧版标题"))
        state = self.read_state()
        customs = [
            {
                "word": "潮生测试",
                "category": "emotion",
                "sentiment": "negative",
                "wordClass": "形容词",
                "emotionTag": "愤怒",
                "note": "旧版自拟",
            },
            {"word": "攥拳自拟", "category": "action", "sentiment": "positive", "wordClass": "动词", "bodyPart": "手部"},
            {"word": "周身一震自拟", "category": "action", "sentiment": "neutral", "wordClass": "动词", "bodyPart": "全身"},
            {
                "word": "旧自拟心理",
                "category": "modality",
                "modalityKind": "心理",
                "sentiment": "neutral",
                "wordClass": "形容词",
                "psycheDimension": "意志",
            },
            {
                "word": "旧自拟低语",
                "category": "modality",
                "modalityKind": "语气",
                "sentiment": "positive",
                "wordClass": "动词",
            },
            {"word": "旧自拟天象", "category": "scene", "sentiment": "negative", "wordClass": "名词", "sceneKind": "天气"},
            {"word": "旧自拟纠结", "category": "emotion", "sentiment": "neutral", "wordClass": "形容词", "emotionTag": "复杂"},
        ]
        for entry in customs:
            entry["builtin"] = False
        state["lexicon"] = old_lex + customs
        state["lexiconSeedVersion"] = "2.0.0"
        (self.data_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        _server2, port2 = self.start_server(data_dir=self.data_dir)
        boot2, _ = self.call("GET", "/api/bootstrap", port=port2)
        merged = boot2["lexicon"]
        new_seed = samples.default_lexicon()
        self.assertGreaterEqual(len(merged), 1600)
        self.assertGreaterEqual(len(merged), len(new_seed))
        pairs = {(e["category"], e["word"]) for e in merged}
        # 旧 969 词全部保留：builtin 旧词与新 seed 同 (映射分类, 词) 的用新词条替换，其余经映射保留
        for entry in old_lex:
            category = entry["category"]
            if category == "modality":
                category = "psyche" if entry.get("modalityKind") == "心理" else "expression"
            self.assertIn((category, entry["word"]), pairs, f"旧词丢失：{entry['word']}")
        # 新 seed 全部追加
        for entry in new_seed:
            self.assertIn((entry["category"], entry["word"]), pairs)
        # 迁移后全部为合法 v3 词条、无旧字段、id 唯一
        normalized = validate_lexicon(merged)
        self.assertEqual(len(normalized), len(merged))
        self.assertTrue(all("sentiment" not in e and "modalityKind" not in e for e in merged))
        self.assertNotIn("modality", {e["category"] for e in merged})
        self.assertEqual(len({e["id"] for e in merged}), len(merged))
        # 自拟词条：旧 schema / 标签按映射转成 v3，builtin=false，备注保留
        by_word = {e["word"]: e for e in merged}
        c0 = by_word["潮生测试"]
        self.assertEqual(c0["category"], "emotion")
        self.assertIsNone(c0["polarity"])
        self.assertEqual(c0["emotionTag"], "愤怒")
        self.assertIs(c0["builtin"], False)
        self.assertEqual(c0["note"], "旧版自拟")
        c1 = by_word["攥拳自拟"]
        self.assertEqual(c1["category"], "action")
        self.assertEqual(c1["polarity"], "weak_positive")
        self.assertEqual(c1["bodyPart"], "手臂手部")
        self.assertIs(c1["builtin"], False)
        c2 = by_word["周身一震自拟"]
        self.assertEqual(c2["bodyPart"], "躯干")
        self.assertIs(c2["compositeAction"], True)
        self.assertEqual(c2["polarity"], "neutral")
        c3 = by_word["旧自拟心理"]
        self.assertEqual(c3["category"], "psyche")
        self.assertEqual(c3["psycheDimension"], "意志")
        self.assertIsNone(c3["polarity"])
        self.assertIs(c3["builtin"], False)
        c4 = by_word["旧自拟低语"]
        self.assertEqual(c4["category"], "expression")
        self.assertEqual(c4["expressionRegion"], "口唇")
        self.assertEqual(c4["polarity"], "weak_positive")
        self.assertIs(c4["builtin"], False)
        c5 = by_word["旧自拟天象"]
        self.assertEqual(c5["category"], "scene")
        self.assertEqual(c5["sceneKind"], "天象气候")
        self.assertEqual(c5["polarity"], "weak_negative")
        self.assertIs(c5["builtin"], False)
        c6 = by_word["旧自拟纠结"]
        self.assertEqual(c6["emotionTag"], "矛盾/纠结")
        self.assertIsNone(c6["polarity"])
        self.assertIs(c6["builtin"], False)

        self.assertEqual(boot2["project"]["title"], "旧版标题", "项目数据不受迁移影响")
        state2 = self.read_state()
        self.assertEqual(state2["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(state2["lexicon"], merged)
        self.assertEqual(state2["project"]["title"], "旧版标题")

        # 幂等：再次重启（marker 已是 3.0.0）→ 词库与 state 完全不变、不重复追加
        _server3, port3 = self.start_server(data_dir=self.data_dir)
        boot3, _ = self.call("GET", "/api/bootstrap", port=port3)
        self.assertEqual(boot3["lexicon"], merged)
        self.assertEqual(self.read_state(), state2)

        # 一次性：迁移标记写入后，用户删掉的内置词条不会在下次启动被补回
        state3 = self.read_state()
        removed = state3["lexicon"].pop(0)
        (self.data_dir / "state.json").write_text(json.dumps(state3, ensure_ascii=False), encoding="utf-8")
        _server4, port4 = self.start_server(data_dir=self.data_dir)
        boot4, _ = self.call("GET", "/api/bootstrap", port=port4)
        self.assertEqual(len(boot4["lexicon"]), len(merged) - 1)
        self.assertNotIn(removed["id"], {e["id"] for e in boot4["lexicon"]})

    # ======================================================================
    # 3. 项目保存与校验
    # ======================================================================

    def test_project_save_and_persistence(self):
        project = make_project(title="  雨夜来客  ", chapterLabel=" 第一章 · 夜雨 ")
        data, _ = self.call("PUT", "/api/project", project)
        saved = data["project"]
        self.assertEqual(saved["title"], "雨夜来客")
        self.assertEqual(saved["chapterLabel"], "第一章 · 夜雨")
        self.assertEqual(saved["article"], SAMPLE_ARTICLE)
        self.assertEqual([c["name"] for c in saved["characters"]], ["林晚", "陈默"])
        self.assertRegex(saved["updatedAt"], r"[+-]\d{2}:\d{2}$")
        self.assertEqual(saved["shares"], dict(DEFAULT_SHARES))
        # 缺省字段会补默认值，不产生未知字段
        minimal, _ = self.call("PUT", "/api/project", {"article": "只有正文。"})
        self.assertEqual(minimal["project"]["title"], "")
        self.assertEqual(minimal["project"]["shares"], dict(DEFAULT_SHARES))
        self.assertEqual(minimal["project"]["rules"], dict(DEFAULT_RULES))
        self.assertEqual(len(minimal["project"]["characters"]), 0)
        # 落盘 + 重新读取
        state = self.read_state()
        self.assertEqual(state["project"]["article"], "只有正文。")
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"]["article"], "只有正文。")
        self.assertEqual(boot["reports"], [])
        store = Storage(self.data_dir)
        self.assertEqual(store.get_project()["article"], "只有正文。")
        self.assertRegex(store.get_project()["updatedAt"], r"[+-]\d{2}:\d{2}$")

    def test_project_validation_errors_are_chinese_json(self):
        before, _ = self.call("GET", "/api/bootstrap")
        cases = [
            ({"article": 123}, 400, "文章内容"),
            ({"title": "长" * 201}, 400, "项目标题过长"),
            ({"chapterLabel": "章" * 201}, 400, "章节名过长"),
            ({"shares": {"dialogue": "abc"}}, 400, "要素占比"),
            ({"shares": {"dialogue": -1}}, 400, "0–100"),
            ({"shares": {"dialogue": 101}}, 400, "0–100"),
            ({"shares": {"dialogue": 0, "narration": 0, "action": 0, "modality": 0, "scene": 0}}, 400, "合计"),
            ({"toggles": {"action": "yes"}}, 400, "布尔"),
            ({"toggles": "all"}, 400, "对象"),
            ({"rules": {"namePosition": "middle"}}, 400, "before"),
            ({"rules": {"pureDialogue": 1}}, 400, "布尔"),
            ({"characters": [{"name": ""}]}, 400, "缺少名称"),
            ({"characters": "林晚"}, 400, "数组"),
            ({"characters": [{"name": "甲"}, {"name": "甲"}]}, None, None),
        ]
        for payload, expect, contains in cases:
            with self.subTest(payload=payload):
                if expect is None:
                    # 同名角色去重而不是报错
                    data, _ = self.call("PUT", "/api/project", payload)
                    self.assertEqual([c["name"] for c in data["project"]["characters"]], ["甲"])
                    continue
                self.expect_error("PUT", "/api/project", payload, expect=expect, contains=contains)
        # 失败的请求不能污染状态（同名去重那次成功写入"甲"，这里再核对重放之前先重置状态）
        minimal, _ = self.call("PUT", "/api/project", {"article": "仍可正常保存。"})
        self.assertEqual(minimal["project"]["article"], "仍可正常保存。")
        # 请求体不是对象
        self.expect_error("PUT", "/api/project", [1, 2, 3], expect=400, contains="JSON 对象")
        self.expect_error("PUT", "/api/project", raw=b"{not json", expect=400, contains="JSON")
        self.expect_error("PUT", "/api/project", raw=b"", expect=400, contains="不能为空")
        del before

    def test_project_accepts_empty_article_but_check_rejects_it(self):
        data, _ = self.call("PUT", "/api/project", make_project(title="空文章草稿", article=""))
        self.assertEqual(data["project"]["article"], "")
        self.assertEqual(data["project"]["title"], "空文章草稿")
        before, _ = self.call("GET", "/api/bootstrap")
        msg = self.expect_error(
            "POST",
            "/api/check",
            {"project": make_project(title="空文章", article="   \n\t  ")},
            expect=400,
        )
        self.assertIn("文章内容为空", msg)
        after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after["project"], before["project"], "空文章 check 不应保存项目")
        self.assertEqual(after["reports"], [], "空文章 check 不应产生报告")

    # ======================================================================
    # 4. 真实 engine 审校 / 历史
    # ======================================================================

    def test_check_creates_full_report_and_history(self):
        project = make_project()
        data, hdrs = self.call("POST", "/api/check", {"project": project})
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        report = data["report"]
        saved = data["project"]
        reports = data["reports"]

        missing = REPORT_REQUIRED_KEYS - set(report.keys())
        self.assertFalse(missing, f"Report 缺少字段：{sorted(missing)}")
        self.assertIsInstance(report["id"], str)
        self.assertTrue(report["id"].startswith("rep_"), report["id"])
        self.assertRegex(report["createdAt"], r"[+-]\d{2}:\d{2}$")
        self.assertEqual(report["projectTitle"], "雨夜来客")
        self.assertEqual(report["chapterLabel"], "第一章 · 夜雨")
        self.assertEqual(report["articleSnapshot"], SAMPLE_ARTICLE)
        self.assertIsInstance(report["score"], int)
        self.assertTrue(0 <= report["score"] <= 100)
        self.assertIn(report["verdict"], {"excellent", "good", "needs_work", "off_track"})
        self.assertTrue(has_cjk(report["verdictLabel"]))
        self.assertTrue(has_cjk(report["summary"]))
        self.assertGreater(report["wordCount"], 0)
        self.assertGreater(report["paragraphCount"], 0)
        self.assertIn("pass", report["stats"])
        self.assertIn("warn", report["stats"])
        self.assertIn("fail", report["stats"])
        for key in ("sentiment", "totalHits", "categoryHits", "dialogueCount", "dialogueChars", "nonDialogueChars"):
            self.assertIn(key, report["stats"])
        self.assertEqual(len(report["characters"]), 2)
        self.assertEqual({c.get("name") for c in report["characters"]}, {"林晚", "陈默"})
        self.assertIsInstance(report["ruleChecks"], list)
        self.assertIsInstance(report["issues"], list)
        self.assertIsInstance(report["tags"], list)
        self.assertIsInstance(report["dialogueLines"], list)
        self.assertIsInstance(report["paragraphs"], list)
        self.assertIsInstance(report["shares"], list)
        self.assertTrue(report["strengths"] and all(isinstance(x, str) for x in report["strengths"]))
        self.assertTrue(report["suggestions"] and all(isinstance(x, str) for x in report["suggestions"]))
        self.assertIsInstance(report["aiPrompt"], str)
        self.assertGreater(len(report["aiPrompt"]), 300)
        self.assertIn("雨下了一整夜", report["aiPrompt"], "aiPrompt 应包含全文/主体内容")
        self.assertIn("林晚", report["aiPrompt"])
        self.assertIsInstance(report["markdown"], str)
        self.assertGreater(len(report["markdown"]), 300)
        self.assertIn("雨夜来客", report["markdown"])
        self.assertIn("林晚", report["markdown"])
        self.assertIsInstance(report["meta"], dict)
        for key in ("engine", "version", "methodNote"):
            self.assertIn(key, report["meta"])

        # check 同时保存项目
        self.assertEqual(saved["article"], SAMPLE_ARTICLE)
        self.assertEqual(saved["title"], "雨夜来客")
        self.assertRegex(saved["updatedAt"], r"[+-]\d{2}:\d{2}$")
        self.assertEqual(report["articleSnapshot"], saved["article"])

        # 历史摘要
        self.assertEqual(len(reports), 1)
        summary = reports[0]
        self.assertEqual(set(summary.keys()), SUMMARY_KEYS)
        self.assertEqual(summary["id"], report["id"])
        self.assertEqual(summary["title"], "雨夜来客")
        self.assertEqual(summary["score"], report["score"])
        self.assertEqual(summary["verdict"], report["verdict"])
        self.assertEqual(summary["issueCount"], len(report["issues"]))
        self.assertEqual(summary["wordCount"], report["wordCount"])
        self.assertTrue(summary["excerpt"])
        self.assertNotIn("markdown", summary)

        # 列表 / 详情 / 落盘
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual(listed["reports"], reports)
        detail, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(detail["report"], report)
        state = self.read_state()
        self.assertEqual(len(state["reports"]), 1)
        self.assertEqual(state["reports"][0]["id"], report["id"])
        self.assertEqual(state["reports"][0]["markdown"], report["markdown"])
        self.assertEqual(state["project"]["article"], SAMPLE_ARTICLE)
        self.assertEqual(state["project"]["title"], "雨夜来客")

    def test_check_validation_errors(self):
        self.expect_error("POST", "/api/check", {}, expect=400, contains="缺少 project 字段")
        self.expect_error("POST", "/api/check", {"project": "abc"}, expect=400, contains="项目数据格式")
        self.expect_error("POST", "/api/check", {"project": {"article": 123}}, expect=400, contains="文章内容")
        self.expect_error("POST", "/api/check", raw=b"{bad json", expect=400, contains="JSON")
        self.expect_error("POST", "/api/check", raw=b"[1,2]", expect=400, contains="JSON 对象")
        self.expect_error("POST", "/api/check", raw=b"", expect=400, contains="不能为空")
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["reports"], [])
        # 服务仍健康
        health, _ = self.call("GET", "/api/health")
        self.assertTrue(health["ok"])

    def test_history_newest_first_get_delete_and_404(self):
        first = self.create_report(title="第一次审校")
        second = self.create_report(title="第二次审校")
        first_id = first["report"]["id"]
        second_id = second["report"]["id"]
        self.assertNotEqual(first_id, second_id)

        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in listed["reports"]], [second_id, first_id])
        self.assertEqual([r["title"] for r in listed["reports"]], ["第二次审校", "第一次审校"])
        self.assertEqual([r["id"] for r in second["reports"]], [second_id, first_id])

        # 删除最新一条
        deleted, deleted_hdrs = self.call("DELETE", f"/api/reports/{second_id}")
        self.assertEqual(
            deleted,
            {
                "ok": True,
                "reports": [r for r in listed["reports"] if r["id"] == first_id],
                "revision": 3,
            },
        )
        self.assertEqual(deleted_hdrs.get("etag"), '"3"')
        self.expect_error("GET", f"/api/reports/{second_id}", expect=404, contains="未找到")
        self.expect_error("DELETE", f"/api/reports/{second_id}", expect=404, contains="未找到")
        self.expect_error("GET", "/api/reports/rep_does_not_exist", expect=404)
        self.expect_error("DELETE", "/api/reports/rep_does_not_exist", expect=404)
        self.expect_error("GET", "/api/reports/..%2F..%2Fstate.json", expect=404)
        self.expect_error("GET", "/api/reports/a/b", expect=404)

        # 删除后的列表 / 落盘 / 已删报告不能导出
        listed2, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in listed2["reports"]], [first_id])
        state = self.read_state()
        self.assertEqual([r["id"] for r in state["reports"]], [first_id])
        self.expect_error("POST", "/api/export", {"reportId": second_id}, expect=404)
        # 旧报告仍可访问
        detail, _ = self.call("GET", f"/api/reports/{first_id}")
        self.assertEqual(detail["report"]["id"], first_id)
        # 删除最后一条 → 空历史
        deleted_all, _ = self.call("DELETE", f"/api/reports/{first_id}")
        self.assertEqual(deleted_all["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])

    def test_history_capped_at_30(self):
        tiny = "林晚说：“好。”"
        tiny_project = make_project(title="短篇", article=tiny, characters=[{"name": "林晚"}])
        created: list[str] = []
        total = MAX_REPORTS + 1
        for i in range(total):
            payload = dict(tiny_project)
            payload["title"] = f"短篇 {i:02d}"
            data, _ = self.call("POST", "/api/check", {"project": payload})
            created.append(data["report"]["id"])
        self.assertEqual(len(set(created)), total, "每条报告 id 必须唯一")
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual(len(listed["reports"]), MAX_REPORTS, "历史最多保留 30 条")
        self.assertEqual([r["id"] for r in listed["reports"]], list(reversed(created))[:MAX_REPORTS])
        self.assertNotIn(created[0], [r["id"] for r in listed["reports"]], "最旧的一条应被裁掉")
        self.assertIn(created[-1], [r["id"] for r in listed["reports"]], "最新一条应保留")
        state = self.read_state()
        self.assertEqual([r["id"] for r in state["reports"]], list(reversed(created))[:MAX_REPORTS])
        self.assertEqual(len(state["reports"]), MAX_REPORTS)
        # 被裁掉的旧报告不能再取到
        self.expect_error("GET", f"/api/reports/{created[0]}", expect=404)

    # ======================================================================
    # 5. 词库替换 / 重置
    # ======================================================================

    def test_lexicon_replace_and_reset(self):
        boot, _ = self.call("GET", "/api/bootstrap")
        default_lex = boot["lexicon"]
        default_ids = [e["id"] for e in default_lex]
        default_pairs = [(e["word"], e["category"]) for e in default_lex]

        # v3：7 库 / 5 级极性 / 8 类词性（内置 7 类）/ 新标签字段全覆盖
        custom = [
            make_lex_entry("攥紧", "action", polarity="neutral", bodyPart="手臂手部"),
            make_lex_entry("暴雨", "scene", polarity="weak_negative", sceneKind="天象气候", note="  测试备注  "),
            make_lex_entry("忐忑", "emotion", emotionTag="焦虑"),
            make_lex_entry("低语", "expression", polarity="weak_positive", expressionRegion="口唇", speechAct="肯定"),
            make_lex_entry("思忖", "psyche", psycheDimension="认知"),
            make_lex_entry("眉目如画", "appearance", polarity="strong_positive", appearanceKind="容貌"),
            make_lex_entry("黄泉", "imagery", imageryKind="宗教意象"),
        ]
        custom[0]["compositeAction"] = True
        custom[3]["contextSensitive"] = True
        custom[3]["contextPositive"] = "她俯身低语，语气温柔而笃定。"
        custom[3]["contextNegative"] = "他压低声音低语，像在威胁什么。"

        data, _ = self.call("PUT", "/api/lexicon", {"entries": custom})
        lexicon = data["lexicon"]
        self.assertEqual([e["word"] for e in lexicon], ["攥紧", "暴雨", "忐忑", "低语", "思忖", "眉目如画", "黄泉"])
        self.assertEqual(
            [e["category"] for e in lexicon],
            ["action", "scene", "emotion", "expression", "psyche", "appearance", "imagery"],
        )
        self.assertTrue(all(e["builtin"] is False for e in lexicon))
        self.assertTrue(all(isinstance(e["id"], str) and e["id"] for e in lexicon))
        self.assertEqual(len({e["id"] for e in lexicon}), 7)
        self.assertEqual(lexicon[0]["bodyPart"], "手臂手部")
        self.assertIs(lexicon[0]["compositeAction"], True)
        self.assertEqual(lexicon[0]["polarity"], "neutral")
        self.assertEqual(lexicon[1]["sceneKind"], "天象气候")
        self.assertEqual(lexicon[1]["note"], "测试备注")
        self.assertEqual(lexicon[2]["emotionTag"], "焦虑")
        self.assertIsNone(lexicon[2]["polarity"])
        self.assertIs(lexicon[2]["contextSensitive"], False)
        self.assertIsNone(lexicon[2]["contextPositive"])
        self.assertEqual(lexicon[3]["expressionRegion"], "口唇")
        self.assertEqual(lexicon[3]["speechAct"], "肯定")
        self.assertIs(lexicon[3]["contextSensitive"], True)
        self.assertEqual(lexicon[3]["contextPositive"], "她俯身低语，语气温柔而笃定。")
        self.assertEqual(lexicon[3]["contextNegative"], "他压低声音低语，像在威胁什么。")
        self.assertEqual(lexicon[4]["psycheDimension"], "认知")
        self.assertEqual(lexicon[5]["appearanceKind"], "容貌")
        self.assertEqual(lexicon[6]["imageryKind"], "宗教意象")
        self.assertIsNone(lexicon[6]["polarity"])

        # 已落盘 + bootstrap 同步
        state = self.read_state()
        self.assertEqual(state["lexicon"], lexicon)
        after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after["lexicon"], lexicon)
        self.assertEqual(after["meta"]["lexiconCount"], 7)
        self.assertEqual(after["project"]["title"], boot["project"]["title"], "改词库不应动项目")
        self.assertEqual(after["reports"], [], "改词库不应动历史")

        # 用自定义 v3 词库跑一次审校（engine 应接受这份合法词库）
        checked = self.create_report(make_project(title="自定义词库审校"))
        self.assertTrue(checked["report"]["id"].startswith("rep_"))
        self.assertEqual(self.read_state()["lexicon"], lexicon)

        # reset：带 JSON 空对象也可、不带 body 也可 → 恢复当前 seed（v3）
        reset, _ = self.call("POST", "/api/lexicon/reset")
        self.assertEqual([e["id"] for e in reset["lexicon"]], default_ids)
        self.assertEqual([(e["word"], e["category"]) for e in reset["lexicon"]], default_pairs)
        state = self.read_state()
        self.assertEqual(state["lexicon"], reset["lexicon"])
        self.assertEqual(state["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(len(state["reports"]), 1, "reset 不应动历史")
        # 再改再 reset（带 body {}）
        self.call("PUT", "/api/lexicon", {"entries": [custom[0]]})
        reset2, _ = self.call("POST", "/api/lexicon/reset", {})
        self.assertEqual(len(reset2["lexicon"]), len(default_lex))
        self.assertEqual(self.read_state()["lexicon"], reset2["lexicon"])
        # 空词库允许保存
        empty, _ = self.call("PUT", "/api/lexicon", {"entries": []})
        self.assertEqual(empty["lexicon"], [])
        self.assertEqual(self.read_state()["lexicon"], [])

    def test_lexicon_normalization_and_validation(self):
        boot, _ = self.call("GET", "/api/bootstrap")
        baseline = boot["lexicon"]

        # --- 结构 / 必填 ---
        self.expect_error("PUT", "/api/lexicon", {}, expect=400, contains="缺少 entries 字段")
        self.expect_error("PUT", "/api/lexicon", {"entries": "not-a-list"}, expect=400, contains="词库")
        self.expect_error("PUT", "/api/lexicon", {"entries": [123]}, expect=400, contains="必须为对象")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("   ", "action")]}, expect=400, contains="word")
        no_id = make_lex_entry("看", "action")
        no_id.pop("id")
        self.expect_error("PUT", "/api/lexicon", {"entries": [no_id]}, expect=400, contains="id")
        long_id = make_lex_entry("看", "action", id="x" * 121)
        self.expect_error("PUT", "/api/lexicon", {"entries": [long_id]}, expect=400, contains="120")

        # --- 旧 v2 词库字段/旧类目/旧 sentiment 一律拒绝 (strict) ---
        legacy_entries = [
            {"id": "old1", "word": "看", "category": "action", "sentiment": "neutral", "wordClass": "动词", "bodyPart": "手部"},
            {"id": "old2", "word": "想", "category": "modality", "modalityKind": "心理", "sentiment": "neutral", "wordClass": "形容词"},
            {"id": "old3", "word": "笑", "category": "expression", "sentiment": "positive", "wordClass": "动词", "expressionRegion": "口唇"},
            make_lex_entry("忐忑", "emotion", emotionTag="焦虑", sentiment="negative"),
            make_lex_entry("想", "psyche", psycheDimension="认知", modalityKind="心理"),
        ]
        for entry in legacy_entries:
            self.expect_error("PUT", "/api/lexicon", {"entries": [entry]}, expect=400, contains="旧版词库")

        # --- 分类 / 词性 ---
        bad = make_lex_entry("看", "action")
        bad["category"] = "verb"
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="分类")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", wordClass="动词x")]}, expect=400, contains="词性")
        bad = make_lex_entry("看", "action")
        bad.pop("wordClass")
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="词性")

        # --- 极性：带极性 4 库必须是 5 级之一；非极性 3 库必须 null/缺省 ---
        bad = make_lex_entry("看", "action")
        bad["polarity"] = "positive"
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="极性")
        bad = make_lex_entry("看", "action")
        bad.pop("polarity")
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="极性")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("忐忑", "emotion", polarity="neutral")]}, expect=400, contains="不使用极性")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("思忖", "psyche", polarity="weak_positive")]}, expect=400, contains="不使用极性")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("黄泉", "imagery", polarity="neutral")]}, expect=400, contains="不使用极性")

        # --- 标签字段：错配 / 缺配 / 非法值 ---
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", emotionTag="喜悦")]}, expect=400, contains="不应带标签字段")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("忐忑", "emotion", bodyPart="头部")]}, expect=400, contains="不应带标签字段")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", bodyPart="尾巴")]}, expect=400, contains="bodyPart")
        bad = make_lex_entry("看", "action")
        bad.pop("bodyPart")
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="bodyPart")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("忐忑", "emotion", emotionTag="开心")]}, expect=400, contains="emotionTag")
        bad = make_lex_entry("忐忑", "emotion")
        bad.pop("emotionTag")
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="emotionTag")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("思忖", "psyche", psycheDimension="五感")]}, expect=400, contains="psycheDimension")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("低语", "expression", speechAct="祈使")]}, expect=400, contains="speechAct")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", speechAct="命令")]}, expect=400, contains="speechAct")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("眉眼", "appearance", appearanceKind="身高")]}, expect=400, contains="appearanceKind")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("黄泉", "imagery", imageryKind="颜色")]}, expect=400, contains="imageryKind")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("雨", "scene", sceneKind="季节")]}, expect=400, contains="sceneKind")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("笑", "expression", expressionRegion="尾巴")]}, expect=400, contains="expressionRegion")

        # --- compositeAction：仅 action 可为 true；非布尔拒绝 ---
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("忐忑", "emotion", compositeAction=True)]}, expect=400, contains="compositeAction")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", compositeAction="yes")]}, expect=400, contains="compositeAction")

        # --- contextSensitive：双例句非空且 ≤160；非极性库不可开启；必须布尔 ---
        bad = make_lex_entry("看", "action", contextSensitive=True)
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="contextPositive")
        bad["contextPositive"] = "他看了一眼。"
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="contextNegative")
        bad["contextNegative"] = "   "
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="contextNegative")
        bad["contextNegative"] = "她看了一眼，心里一沉。"
        bad["contextPositive"] = "x" * 161
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="160")
        bad["contextPositive"] = "  他看了一眼。 "
        bad["contextNegative"] = "x" * 161
        self.expect_error("PUT", "/api/lexicon", {"entries": [bad]}, expect=400, contains="160")
        self.expect_error(
            "PUT",
            "/api/lexicon",
            {"entries": [make_lex_entry("忐忑", "emotion", contextSensitive=True, contextPositive="好", contextNegative="坏")]},
            expect=400,
            contains="不使用极性",
        )
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", contextSensitive="yes")]}, expect=400, contains="contextSensitive")

        # --- builtin / note ---
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", builtin="yes")]}, expect=400, contains="builtin")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", note=123)]}, expect=400, contains="note")
        self.expect_error("PUT", "/api/lexicon", {"entries": [make_lex_entry("看", "action", note="x" * 301)]}, expect=400, contains="300")

        # --- 同库同词不重复（去空白后比较）；跨库同词允许 ---
        dup = [make_lex_entry("看", "action"), make_lex_entry("  看 ", "action", id="second_id")]
        self.expect_error("PUT", "/api/lexicon", {"entries": dup}, expect=400, contains="重复词条")

        # 以上全部失败 → 词库原样，未落盘
        after_errors, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after_errors["lexicon"], baseline)
        self.assertEqual(self.read_state()["lexicon"], baseline)

        # --- 归一化：去空白、跨库同词、缺省字段补齐、空 note 丢弃 ---
        entries = [
            {"id": " custom-1 ", "word": " 笑 ", "category": "action", "wordClass": "动词", "polarity": "weak_positive", "bodyPart": "面部", "speechAct": "感叹", "note": "   "},
            {"id": "custom-2", "word": "笑", "category": "emotion", "wordClass": "动词", "emotionTag": "喜悦"},
            {"id": "c3", "word": " 笑 ", "category": "expression", "wordClass": "动词", "polarity": "weak_positive", "expressionRegion": "口唇", "contextSensitive": True, "contextPositive": "  她笑了。 ", "contextNegative": " 他冷笑。 ", "compositeAction": False, "builtin": True, "note": "  备注  "},
        ]
        data, _ = self.call("PUT", "/api/lexicon", {"entries": entries})
        lexicon = data["lexicon"]
        self.assertEqual([(e["word"], e["category"]) for e in lexicon], [("笑", "action"), ("笑", "emotion"), ("笑", "expression")])
        self.assertEqual(lexicon[0]["id"], "custom-1")
        self.assertEqual(lexicon[0]["bodyPart"], "面部")
        self.assertEqual(lexicon[0]["polarity"], "weak_positive")
        self.assertEqual(lexicon[0]["speechAct"], "感叹")
        self.assertIs(lexicon[0]["contextSensitive"], False)
        self.assertIsNone(lexicon[0]["contextPositive"])
        self.assertIsNone(lexicon[0]["contextNegative"])
        self.assertNotIn("compositeAction", lexicon[0], "compositeAction=false 不应输出该键")
        self.assertNotIn("note", lexicon[0], "空白 note 不应保留")
        self.assertEqual(lexicon[1]["id"], "custom-2")
        self.assertIsNone(lexicon[1]["polarity"])
        self.assertEqual(lexicon[1]["emotionTag"], "喜悦")
        self.assertIs(lexicon[1]["contextSensitive"], False)
        self.assertIsNone(lexicon[1]["contextPositive"])
        self.assertEqual(lexicon[1]["wordClass"], "动词")
        self.assertEqual(lexicon[2]["contextPositive"], "她笑了。")
        self.assertEqual(lexicon[2]["contextNegative"], "他冷笑。")
        self.assertIsNone(lexicon[2]["speechAct"])
        self.assertIs(lexicon[2]["builtin"], True)
        self.assertEqual(lexicon[2]["note"], "备注")
        self.assertNotIn("compositeAction", lexicon[2])
        ids = [e["id"] for e in lexicon]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(self.read_state()["lexicon"], lexicon)

    # ======================================================================
    # 6. 演示数据
    # ======================================================================

    def test_demo_resets_project_not_lexicon(self):
        demo = samples.default_project()
        self.call("PUT", "/api/project", make_project(title="我的项目", article="自定义正文。"))
        self.call("PUT", "/api/lexicon", {"entries": [make_lex_entry("攥紧", "action", polarity="neutral", bodyPart="手臂手部")]})
        report = self.create_report(title="留一条历史")

        data, _ = self.call("POST", "/api/demo")
        project = data["project"]
        self.assertEqual(project["title"], demo["title"])
        self.assertEqual(project["article"], demo["article"])
        self.assertEqual(project["chapterLabel"], demo["chapterLabel"])
        self.assertEqual([c["name"] for c in project["characters"]], [c["name"] for c in demo["characters"]])
        self.assertRegex(project["updatedAt"], r"[+-]\d{2}:\d{2}$")
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"], project)
        self.assertEqual(len(boot["lexicon"]), 1, "demo 不应覆盖词库")
        self.assertEqual(boot["lexicon"][0]["word"], "攥紧")
        self.assertEqual([r["id"] for r in boot["reports"]], [report["report"]["id"]], "demo 不应清空历史")
        # 也接受带 JSON 空对象的调用
        self.call("PUT", "/api/project", make_project(title="再次自定义"))
        data2, _ = self.call("POST", "/api/demo", {})
        self.assertEqual(data2["project"]["title"], demo["title"])

    # ======================================================================
    # 7. 导出
    # ======================================================================

    def test_export_markdown_json_and_filename(self):
        # 标题里带 Windows 非法文件名字符，导出文件名必须被净化
        report = self.create_report(title="雨夜/来客: 第一章? *")["report"]
        rid = report["id"]
        exports = (self.data_dir.resolve() / "exports")
        self.assertTrue(exports.is_dir())

        md, _ = self.call("POST", "/api/export", {"reportId": rid, "format": "md"})
        self.assertEqual(set(md.keys()), {"path", "filename"})
        md_path = Path(md["path"])
        self.assertTrue(md_path.is_file())
        self.assertEqual(md_path.parent.resolve(), exports)
        self.assertEqual(md["filename"], md_path.name)
        self.assertTrue(md["filename"].startswith("章法审校报告_"), md["filename"])
        self.assertTrue(md["filename"].endswith(".md"), md["filename"])
        for bad in '<>:"/\\|?*':
            self.assertNotIn(bad, md["filename"], f"导出文件名不应包含非法字符 {bad!r}")
        expected_md = report["markdown"]
        if not expected_md.endswith("\n"):
            expected_md += "\n"
        content = md_path.read_text(encoding="utf-8")
        self.assertEqual(content, expected_md)
        self.assertIn("雨夜/来客: 第一章? *", content)
        self.assertIn("你终于来了", content)

        # JSON 导出内容等于完整 report
        js, _ = self.call("POST", "/api/export", {"reportId": rid, "format": "json"})
        js_path = Path(js["path"])
        self.assertTrue(js_path.is_file())
        self.assertTrue(js["filename"].endswith(".json"))
        self.assertEqual(js_path.parent.resolve(), exports)
        self.assertEqual(json.loads(js_path.read_text(encoding="utf-8")), report)

        # 默认格式 = md；重复导出不覆盖旧文件（同名时追加序号）
        default_md, _ = self.call("POST", "/api/export", {"reportId": rid})
        self.assertTrue(default_md["filename"].endswith(".md"))
        self.assertNotEqual(default_md["path"], md["path"])
        self.assertEqual(Path(default_md["path"]).read_text(encoding="utf-8"), content)
        self.assertTrue(Path(default_md["path"]).is_file())
        again, _ = self.call("POST", "/api/export", {"reportId": rid})
        self.assertNotEqual(again["path"], default_md["path"])
        self.assertNotEqual(again["path"], md["path"])
        self.assertEqual(len(list(exports.glob("*.md"))), 3)
        self.assertEqual(len(list(exports.glob("*.json"))), 1)
        # 历史里不应新增导出条目
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual(len(listed["reports"]), 1)

    def test_export_errors(self):
        report = self.create_report(title="导出校验")["report"]
        rid = report["id"]
        self.expect_error("POST", "/api/export", {}, expect=400, contains="报告")
        self.expect_error("POST", "/api/export", {"reportId": ""}, expect=400)
        self.expect_error("POST", "/api/export", {"reportId": 123}, expect=400)
        self.expect_error("POST", "/api/export", {"reportId": rid, "format": "pdf"}, expect=400, contains="md")
        self.expect_error("POST", "/api/export", {"reportId": rid, "format": 123}, expect=400)
        self.expect_error("POST", "/api/export", {"reportId": "rep_missing", "format": "md"}, expect=404, contains="未找到")
        self.expect_error("POST", "/api/export", raw=b"nope", expect=400, contains="JSON")
        exports = self.data_dir.resolve() / "exports"
        self.assertEqual(list(exports.glob("*")), [], "失败的导出不应留下文件")
        # 空白 format 按默认 md 处理
        data, _ = self.call("POST", "/api/export", {"reportId": rid, "format": ""})
        self.assertTrue(data["filename"].endswith(".md"))
        data2, _ = self.call("POST", "/api/export", {"reportId": rid, "format": "markdown"})
        self.assertTrue(data2["filename"].endswith(".md"))

    def test_open_folder_validation_only(self):
        # 不真正弹资源管理器：patch 掉 open_folder，仅验证 target 校验、路径与返回值。
        self.expect_error("POST", "/api/open-folder", {"target": "system32"}, expect=400, contains="target")
        with mock.patch("backend.server.storage_module.open_folder", return_value=True) as fake:
            data, _ = self.call("POST", "/api/open-folder", {"target": "exports"})
            self.assertEqual(data["ok"], True)
            self.assertEqual(Path(data["path"]).resolve(), (self.data_dir / "exports").resolve())
            fake.assert_called_once_with(str((self.data_dir / "exports").resolve()))
            data2, _ = self.call("POST", "/api/open-folder", {})
            self.assertEqual(data2["ok"], True)
            self.assertEqual(Path(data2["path"]).resolve(), (self.data_dir / "exports").resolve())
            data3, _ = self.call("POST", "/api/open-folder", {"target": "data"})
            self.assertEqual(data3["ok"], True)
            self.assertEqual(Path(data3["path"]).resolve(), self.data_dir.resolve())
            self.assertEqual(fake.call_count, 3)
            self.assertTrue((self.data_dir / "exports").is_dir())

    # ======================================================================
    # 8. 静态资源 / SPA / 路径穿越
    # ======================================================================

    def test_static_files_spa_and_mime(self):
        index_bytes = (self.web_dir / "index.html").read_bytes()
        favicon_bytes = (self.web_dir / "favicon.svg").read_bytes()

        status, hdrs, body = self.http("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-type"), "text/html; charset=utf-8")
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(body, index_bytes)
        # SEC-01：静态资源不返回通配 CORS 头；跨源站点无法读取
        self.assertNotIn("access-control-allow-origin", hdrs)

        status, hdrs, body = self.http("GET", "/assets/app.js")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-type"), "text/javascript; charset=utf-8")
        self.assertIn("immutable", hdrs.get("cache-control", ""))
        app_js_bytes = (self.web_dir / "assets" / "app.js").read_bytes()
        self.assertEqual(body, app_js_bytes)

        status, hdrs, body = self.http("GET", "/favicon.svg")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-type"), "image/svg+xml")
        self.assertEqual(body, favicon_bytes)

        status, hdrs, body = self.http("GET", "/index.html")
        self.assertEqual(status, 200)
        self.assertEqual(body, index_bytes)

        # SPA 前端路由（无扩展名）回退 index.html
        for route in ("/history", "/review/abc", "/settings"):
            status, hdrs, body = self.http("GET", route)
            self.assertEqual(status, 200, route)
            self.assertEqual(hdrs.get("content-type"), "text/html; charset=utf-8")
            self.assertEqual(body, index_bytes)

        # 缺失的资源（有扩展名 / assets 下）→ 404 JSON，不能回退成 HTML
        for path in ("/assets/nope.js", "/nope.txt", "/assets/logo.png"):
            status, hdrs, body = self.http("GET", path)
            self.assertEqual(status, 404, path)
            self.assertEqual(hdrs.get("content-type"), "application/json; charset=utf-8")
            self.assertIn("error", json.loads(body.decode("utf-8")))

        # HEAD：有 Content-Length、无 body
        status, hdrs, body = self.http("HEAD", "/assets/app.js")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertEqual(int(hdrs.get("content-length", "-1")), len(app_js_bytes))

        # 静态路径不接受 POST
        status, hdrs, payload = self.http("POST", "/index.html")
        self.assertEqual(status, 405)
        self.assertIn("GET", hdrs.get("allow", ""))
        self.assertIn("error", json.loads(payload.decode("utf-8")))

    def test_static_path_traversal_blocked(self):
        attempts = [
            "/../secret.txt",
            "/%2e%2e/secret.txt",
            "/%2e%2e%2fsecret.txt",
            "/assets/..%2f..%2fsecret.txt",
            "/assets/%2e%2e/%2e%2e/secret.txt",
            "/..%5csecret.txt",
            "/assets/..%5c..%5csecret.txt",
            "/C:%5cWindows%5cwin.ini",
            "/assets/..%2f..%2f..%2fsecret.txt",
        ]
        for path in attempts:
            with self.subTest(path=path):
                status, _hdrs, body = self.http("GET", path)
                self.assertEqual(status, 404, f"{path} 应被拒绝，实际 {status}：{body[:120]!r}")
                self.assertNotIn(b"TOP-SECRET", body)
                data = json.loads(body.decode("utf-8"))
                self.assertIn("error", data)
        # 正常文件仍可访问，确认上面的拒绝不是因为整个静态服务坏掉
        status, _hdrs, body = self.http("GET", "/assets/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"zhangfa-test-asset", body)
        # 空字节路径 → 400
        status, _hdrs, _body = self.http("GET", "/%00")
        self.assertEqual(status, 400)

    def test_static_missing_dist_returns_503_hint(self):
        empty_web = self.tmp / "empty-web"
        empty_web.mkdir()
        self.start_server(web_dir=empty_web)
        status, hdrs, body = self.http("GET", "/")
        self.assertEqual(status, 503)
        self.assertEqual(hdrs.get("content-type"), "text/html; charset=utf-8")
        text = body.decode("utf-8")
        self.assertIn("前端页面尚未构建", text)
        self.assertIn("build.ps1", text)
        self.assertIn("web/dist/index.html", text)
        # API 不受影响
        health, _ = self.call("GET", "/api/health")
        self.assertTrue(health["ok"])
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["meta"]["dataDir"], str(self.data_dir.resolve()))

    # ======================================================================
    # 9. 404 / 405 / 畸形请求
    # ======================================================================

    def test_api_not_found_and_method_not_allowed(self):
        for method, path, expected in [
            ("GET", "/api/nope", 404),
            ("POST", "/api/nope", 404),
            ("GET", "/api", 404),
            ("GET", "/api/reports/a/b/c", 404),
            ("POST", "/api/health", 405),
            ("DELETE", "/api/health", 405),
            ("GET", "/api/project", 405),
            ("DELETE", "/api/project", 405),
            ("GET", "/api/lexicon", 405),
            ("DELETE", "/api/lexicon", 405),
            ("GET", "/api/lexicon/reset", 405),
            ("GET", "/api/demo", 405),
            ("GET", "/api/check", 405),
            ("POST", "/api/reports", 405),
            ("GET", "/api/reports/bulk-delete", 405),
            ("PUT", "/api/reports/bulk-delete", 405),
            ("DELETE", "/api/reports/bulk-delete", 405),
            ("PUT", "/api/reports/rep_x", 405),
            ("GET", "/api/export", 405),
            ("GET", "/api/open-folder", 405),
        ]:
            with self.subTest(method=method, path=path):
                data, hdrs = self.call(method, path, expect=expected)
                self.assertIn("error", data)
                self.assertTrue(has_cjk(data["error"]))
                self.assertNotIn("access-control-allow-origin", hdrs)
                if expected == 405:
                    self.assertTrue(hdrs.get("allow"), "405 应带 Allow 响应头")
        # 405 的 Allow 应列出真正支持的方法
        _data, hdrs = self.call("GET", "/api/project", expect=405)
        self.assertIn("PUT", hdrs.get("allow", ""))
        _data, hdrs = self.call("POST", "/api/health", expect=405)
        self.assertIn("GET", hdrs.get("allow", ""))
        # 状态未被破坏
        health, _ = self.call("GET", "/api/health")
        self.assertTrue(health["ok"])

    def test_malformed_http_inputs(self):
        # 非 UTF-8
        self.expect_error("POST", "/api/check", raw=b"\xff\xfe\x00bad", expect=400, contains="JSON")
        # 非法路径编码
        self.expect_error("GET", "/api/%FF", expect=400, contains="路径")
        # 非法的 Content-Length
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.putrequest("POST", "/api/check")
            conn.putheader("If-Match", str(self._rev))
            conn.putheader("Content-Length", "abc")
            conn.putheader("Content-Type", "application/json")
            conn.endheaders()
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, 400)
            self.assertIn("Content-Length", json.loads(body.decode("utf-8"))["error"])
        finally:
            conn.close()
        # 超大数据声明：直接拒绝，不读 body、不崩溃
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.putrequest("POST", "/api/check")
            conn.putheader("If-Match", str(self._rev))
            conn.putheader("Content-Length", str(9 * 1024 * 1024))
            conn.putheader("Content-Type", "application/json")
            conn.endheaders()
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, 400)
            self.assertIn("请求体过大", json.loads(body.decode("utf-8"))["error"])
        finally:
            conn.close()
        # 服务应继续可用
        health, _ = self.call("GET", "/api/health")
        self.assertTrue(health["ok"])

    # ======================================================================
    # 10. 持久化 / 原子写 / 损坏恢复 / 并发
    # ======================================================================

    def test_restart_persists_project_report_and_lexicon(self):
        self.call("PUT", "/api/project", make_project(title="重启前的标题"))
        self.call(
            "PUT",
            "/api/lexicon",
            {"entries": [make_lex_entry("攥紧", "action", polarity="neutral", bodyPart="手臂手部")]},
        )
        report = self.create_report(title="重启前的标题")["report"]
        before, _ = self.call("GET", "/api/bootstrap")

        # 关闭并重新起一个服务（同一 data_dir，新 Storage 实例）
        server, thread = self._servers.pop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        self.start_server()

        after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after["project"], before["project"])
        self.assertEqual(after["lexicon"], before["lexicon"])
        self.assertEqual(after["reports"], before["reports"])
        self.assertEqual(after["reports"][0]["id"], report["id"])
        detail, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(detail["report"], report)
        self.assertEqual(after["meta"]["dataDir"], str(self.data_dir.resolve()))

    def test_state_file_is_atomic_utf8_and_no_tmp_leftovers(self):
        self.call("PUT", "/api/project", make_project(title="中文标题不转义"))
        self.create_report(title="中文标题不转义")
        state_path = self.data_dir / "state.json"
        raw = state_path.read_text(encoding="utf-8")
        self.assertIn("中文标题不转义", raw, "state.json 应使用 ensure_ascii=False 保留中文")
        self.assertNotIn("\\u4e2d\\u6587", raw)
        parsed = json.loads(raw)
        self.assertEqual(
            set(parsed.keys()),
            {"version", "lexiconSeedVersion", "project", "lexicon", "reports", "revision"},
        )
        self.assertEqual(parsed["version"], 1)
        self.assertEqual(parsed["revision"], 2, "PUT project(+1) 与 POST check(+1) 各让 revision 加一")
        leftovers = list(self.data_dir.glob("state.json.*.tmp")) + list(self.data_dir.glob("*.tmp"))
        self.assertEqual(leftovers, [], f"原子写完成后不应残留临时文件：{leftovers}")
        # 新实例读取成功 → 落盘一定完整
        store = Storage(self.data_dir)
        self.assertEqual(store.get_project()["title"], "中文标题不转义")
        self.assertEqual(len(store.list_reports()), 1)
        self.assertEqual(len(list((self.data_dir / "exports").glob("*"))), 0, "仅保存/审校不应产生导出文件")

    def test_corrupt_state_is_backed_up_and_reseeded(self):
        state_path = self.data_dir / "state.json"
        corrupt_text = "{ this is definitely not valid json"
        state_path.write_text(corrupt_text, encoding="utf-8")
        store = Storage(self.data_dir)
        boot = store.bootstrap()
        self.assertEqual(boot["reports"], [])
        self.assertIn("雾港来信", boot["project"]["title"])
        self.assertGreaterEqual(len(boot["lexicon"]), 170)
        backups = list(self.data_dir.glob("state.corrupt-*.json"))
        self.assertEqual(len(backups), 1, f"损坏的 state.json 应保留一份备份：{backups}")
        self.assertEqual(backups[0].read_text(encoding="utf-8"), corrupt_text)
        rebuilt = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(rebuilt["version"], 1)
        self.assertEqual(rebuilt["project"]["title"], boot["project"]["title"])
        self.assertEqual(rebuilt["reports"], [])

    def test_concurrent_project_writes_keep_state_consistent(self):
        errors: list[BaseException] = []
        titles = [f"并发保存-{i}" for i in range(8)]

        def worker(title: str) -> None:
            try:
                data, _ = self.call("PUT", "/api/project", make_project(title=title, article=f"{title} 的正文。"))
                if data["project"]["title"] != title:
                    errors.append(AssertionError(f"返回标题不符：{data['project']['title']!r} != {title!r}"))
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,)) for t in titles]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [], f"并发写入出错：{errors!r}")
        state = self.read_state()
        self.assertIn(state["project"]["title"], titles)
        self.assertEqual(state["reports"], [])
        self.assertEqual(list(self.data_dir.glob("*.tmp")), [])
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"]["title"], state["project"]["title"])

    # ======================================================================
    # 11. 环境变量 / 参数校验
    # ======================================================================

    def test_default_data_dir_honours_env(self):
        env_dir = self.tmp / "env-data"
        with mock.patch.dict(os.environ, {"ZHANGFA_DATA_DIR": str(env_dir)}):
            self.assertEqual(default_data_dir(), env_dir.resolve())
            store = Storage()
            self.assertEqual(store.data_dir, env_dir.resolve())
            boot = store.bootstrap()
            self.assertEqual(boot["meta"]["dataDir"], str(env_dir.resolve()))
            self.assertTrue((env_dir / "state.json").is_file())
            self.assertGreaterEqual(len(boot["lexicon"]), 170)
        # 去掉环境变量后不再指向 env_dir
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ZHANGFA_DATA_DIR", None)
            self.assertNotEqual(default_data_dir(), env_dir.resolve())

    def test_create_server_rejects_invalid_ports(self):
        for bad in (-1, 70000, True, "8787", 1.5):
            with self.subTest(port=bad):
                with self.assertRaises(ValueError):
                    create_server(port=bad, data_dir=self.data_dir, web_dir=self.web_dir)

    # ======================================================================
    # 12. v2：词性占比 / 用词复用 / 允许非正式表达（V2_CONTRACT.md V2-A/D/G）
    # ======================================================================

    def _restart_server(self):
        """关闭当前服务并用同一 data_dir 重新启动（模拟进程重启）。"""
        server, thread = self._servers.pop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        return self.start_server()

    def test_v2_legacy_payload_gets_defaults_and_persists(self):
        """缺 v2 新字段的旧 payload：补齐默认后合法、落盘，重启后仍在。"""
        legacy = make_project()
        legacy["rules"].pop("allowInformal", None)
        legacy.pop("sentimentRequirement", None)
        legacy.pop("repetition", None)

        data, _ = self.call("PUT", "/api/project", legacy)
        saved = data["project"]
        self.assertEqual(
            saved["sentimentRequirement"],
            {
                "enabled": dict(DEFAULT_SENTIMENT_ENABLED),
                "targets": dict(DEFAULT_SENTIMENT_TARGETS),
            },
        )
        self.assertEqual(saved["repetition"], dict(DEFAULT_REPETITION))
        self.assertIs(saved["rules"]["allowInformal"], False)
        v1_rule_keys = ("pureDialogue", "nameTag", "namePosition", "attachAction", "attachAdjective")
        self.assertEqual(
            {key: saved["rules"][key] for key in v1_rule_keys},
            {key: DEFAULT_RULES[key] for key in v1_rule_keys},
        )

        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"], saved)
        state = self.read_state()
        self.assertEqual(state["project"]["sentimentRequirement"], saved["sentimentRequirement"])
        self.assertEqual(state["project"]["repetition"], saved["repetition"])
        self.assertIs(state["project"]["rules"]["allowInformal"], False)

        # 只有 article 的最小旧 payload 同样补齐并落盘
        minimal, _ = self.call("PUT", "/api/project", {"article": "只有正文。"})
        self.assertEqual(
            minimal["project"]["sentimentRequirement"]["enabled"], dict(DEFAULT_SENTIMENT_ENABLED)
        )
        self.assertEqual(
            minimal["project"]["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS)
        )
        self.assertEqual(minimal["project"]["repetition"], dict(DEFAULT_REPETITION))
        self.assertIs(minimal["project"]["rules"]["allowInformal"], False)
        self.assertEqual(minimal["project"]["shares"], dict(DEFAULT_SHARES))
        self.assertEqual(minimal["project"]["characters"], [])
        state = self.read_state()
        self.assertEqual(state["project"]["repetition"], dict(DEFAULT_REPETITION))
        self.assertEqual(
            state["project"]["sentimentRequirement"], minimal["project"]["sentimentRequirement"]
        )

        # 重启（同一 data_dir，新 Storage 实例）后默认值与保存结果依然在
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["project"], minimal["project"])

    def test_v2_sentiment_requirement_normalization(self):
        """sentimentRequirement：中性强制启用；启用项最大余数归一 100；未启用项 0；幂等。"""
        all_on = {"positive": True, "neutral": True, "negative": True}
        cases = [
            ("空对象沿用默认", {}, all_on, {"positive": 25, "neutral": 55, "negative": 20}),
            (
                "启用项按最大余数归一（10/20/30 → 17/33/50）",
                {"enabled": all_on, "targets": {"positive": 10, "neutral": 20, "negative": 30}},
                all_on,
                {"positive": 17, "neutral": 33, "negative": 50},
            ),
            (
                "neutral=false 被强制改回 true，且不参与权重",
                {
                    "enabled": {"positive": False, "neutral": False, "negative": True},
                    "targets": {"positive": 40, "neutral": 40, "negative": 20},
                },
                {"positive": False, "neutral": True, "negative": True},
                {"positive": 0, "neutral": 67, "negative": 33},
            ),
            (
                "三项都关 → 仅中性启用并占 100",
                {
                    "enabled": {"positive": False, "neutral": False, "negative": False},
                    "targets": {"positive": 40, "neutral": 40, "negative": 20},
                },
                {"positive": False, "neutral": True, "negative": False},
                {"positive": 0, "neutral": 100, "negative": 0},
            ),
            (
                "仅给 enabled（neutral=false）→ 启用为默认全开、目标默认",
                {"enabled": {"neutral": False}},
                all_on,
                {"positive": 25, "neutral": 55, "negative": 20},
            ),
            (
                "缺省子键取默认值后归一（25/10/20 → 46/18/36）",
                {"enabled": {"neutral": False}, "targets": {"neutral": 10}},
                all_on,
                {"positive": 46, "neutral": 18, "negative": 36},
            ),
            (
                "关闭正面 + 缺省目标（55/20 → 73/27）",
                {"enabled": {"positive": False, "neutral": True, "negative": True}},
                {"positive": False, "neutral": True, "negative": True},
                {"positive": 0, "neutral": 73, "negative": 27},
            ),
            (
                "启用项权重为零仍保持启用（0/100/0）",
                {
                    "enabled": {"positive": True, "neutral": True, "negative": False},
                    "targets": {"positive": 0, "neutral": 100, "negative": 0},
                },
                {"positive": True, "neutral": True, "negative": False},
                {"positive": 0, "neutral": 100, "negative": 0},
            ),
            (
                "启用项合计为 100 时原样保留（40/60 → 40/60）",
                {
                    "enabled": {"positive": True, "neutral": True, "negative": False},
                    "targets": {"positive": 40, "neutral": 60, "negative": 0},
                },
                {"positive": True, "neutral": True, "negative": False},
                {"positive": 40, "neutral": 60, "negative": 0},
            ),
            (
                "启用项目标全 0 → 启用项均分 34/33/33",
                {"targets": {"positive": 0, "neutral": 0, "negative": 0}},
                all_on,
                {"positive": 34, "neutral": 33, "negative": 33},
            ),
            (
                "权重相同按 positive → neutral → negative 固定顺序取余",
                {"targets": {"positive": 1, "neutral": 1, "negative": 1}},
                all_on,
                {"positive": 34, "neutral": 33, "negative": 33},
            ),
            (
                "关闭负向后 10/20 归一为 33/67/0",
                {
                    "enabled": {"positive": True, "neutral": True, "negative": False},
                    "targets": {"positive": 10, "neutral": 20, "negative": 30},
                },
                {"positive": True, "neutral": True, "negative": False},
                {"positive": 33, "neutral": 67, "negative": 0},
            ),
        ]

        def put(requirement):
            body = {"article": "词性归一。", "sentimentRequirement": requirement}
            data, _ = self.call("PUT", "/api/project", body)
            return data["project"]["sentimentRequirement"]

        for name, requirement, expected_enabled, expected_targets in cases:
            with self.subTest(case=name):
                result = put(requirement)
                self.assertEqual(result["enabled"], expected_enabled)
                self.assertEqual(result["targets"], expected_targets)
                self.assertEqual(sum(result["targets"].values()), 100)
                self.assertEqual(list(result["targets"].keys()), ["positive", "neutral", "negative"])
                self.assertIs(result["enabled"]["neutral"], True)
                for value in result["targets"].values():
                    self.assertIs(type(value), int)

        # 最后一次写入已落盘；再次提交同一归一结果必须幂等
        boot, _ = self.call("GET", "/api/bootstrap")
        last = boot["project"]["sentimentRequirement"]
        last_expected = {
            "enabled": {"positive": True, "neutral": True, "negative": False},
            "targets": {"positive": 33, "neutral": 67, "negative": 0},
        }
        self.assertEqual(last, last_expected)
        self.assertEqual(put(last), last_expected, "已归一的目标再次保存必须保持不变（幂等）")
        self.assertEqual(self.read_state()["project"]["sentimentRequirement"], last_expected)

    def test_v2_repetition_and_allow_informal_roundtrip(self):
        """repetition 四键与 rules.allowInformal 的类型/边界往返（含 25.0→25、重启持久化）。"""
        project = make_project(
            repetition={
                "shareEnabled": False,
                "shareLimit": 5,
                "countEnabled": True,
                "countLimit": 100,
            },
            rules={**DEFAULT_RULES, "allowInformal": True},
        )
        data, _ = self.call("PUT", "/api/project", project)
        saved = data["project"]
        self.assertEqual(
            saved["repetition"],
            {"shareEnabled": False, "shareLimit": 5, "countEnabled": True, "countLimit": 100},
        )
        self.assertIs(saved["rules"]["allowInformal"], True)
        self.assertIs(type(saved["repetition"]["shareLimit"]), int)
        self.assertIs(type(saved["repetition"]["countLimit"]), int)
        for key in ("pureDialogue", "nameTag", "namePosition", "attachAction", "attachAdjective"):
            self.assertEqual(saved["rules"][key], DEFAULT_RULES[key])
        self.assertEqual(saved["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))

        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"], saved)
        state = self.read_state()
        self.assertEqual(state["project"]["repetition"], saved["repetition"])
        self.assertIs(state["project"]["rules"]["allowInformal"], True)

        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["project"]["repetition"], saved["repetition"])
        self.assertIs(boot2["project"]["rules"]["allowInformal"], True)

        # 另一端边界：shareLimit=50、countLimit=5；JSON 的 50.0 这类整数浮点归一为 int
        project2 = make_project(
            repetition={"shareLimit": 50.0, "countLimit": 5},
            rules={**DEFAULT_RULES, "allowInformal": False},
        )
        data2, _ = self.call("PUT", "/api/project", project2)
        rep2 = data2["project"]["repetition"]
        self.assertEqual(
            rep2, {"shareEnabled": True, "shareLimit": 50, "countEnabled": True, "countLimit": 5}
        )
        self.assertIs(type(rep2["shareLimit"]), int)
        self.assertIs(type(rep2["countLimit"]), int)
        self.assertIs(data2["project"]["rules"]["allowInformal"], False)

        # 部分字段缺省 → 其余取默认；allowInformal 缺省 False
        project3 = make_project(repetition={"countEnabled": False})
        project3["rules"].pop("allowInformal", None)
        data3, _ = self.call("PUT", "/api/project", project3)
        self.assertEqual(
            data3["project"]["repetition"],
            {"shareEnabled": True, "shareLimit": 25, "countEnabled": False, "countLimit": 10},
        )
        self.assertIs(data3["project"]["rules"]["allowInformal"], False)
        self.assertEqual(self.read_state()["project"]["repetition"], data3["project"]["repetition"])

    def test_v2_strict_validation_returns_422_chinese_errors(self):
        """v2 新字段严格校验：类型错 / 越界 / 非整数 / neutral=false 等 422，且不污染 state。"""
        cases = [
            ("sentimentRequirement 非对象", {"sentimentRequirement": []}, "必须为对象"),
            ("sentimentRequirement 为 null", {"sentimentRequirement": None}, "必须为对象"),
            ("enabled 非对象", {"sentimentRequirement": {"enabled": "all"}}, "enabled）必须为对象"),
            ("positive 非布尔", {"sentimentRequirement": {"enabled": {"positive": "yes"}}}, "布尔"),
            ("neutral 非布尔（1 不算 true）", {"sentimentRequirement": {"enabled": {"neutral": 1}}}, "布尔"),
            (
                "negative 非布尔（null 不当作缺省）",
                {"sentimentRequirement": {"enabled": {"negative": None}}},
                "布尔",
            ),
            (
                "targets 非对象",
                {"sentimentRequirement": {"targets": [10, 20, 30]}},
                "targets）必须为对象",
            ),
            ("target 字符串数字不算整数", {"sentimentRequirement": {"targets": {"positive": "30"}}}, "整数"),
            ("target 小数非整数", {"sentimentRequirement": {"targets": {"positive": 12.5}}}, "整数"),
            ("target 布尔不算整数", {"sentimentRequirement": {"targets": {"positive": True}}}, "整数"),
            ("target 为 null", {"sentimentRequirement": {"targets": {"negative": None}}}, "整数"),
            ("target 超上限 101", {"sentimentRequirement": {"targets": {"positive": 101}}}, "0–100"),
            ("target 低于下限 -1", {"sentimentRequirement": {"targets": {"neutral": -1}}}, "0–100"),
            ("repetition 非对象", {"repetition": "default"}, "必须为对象"),
            ("repetition 为 null", {"repetition": None}, "必须为对象"),
            ("shareEnabled 非布尔", {"repetition": {"shareEnabled": 1}}, "布尔"),
            ("shareEnabled 字符串布尔", {"repetition": {"shareEnabled": "false"}}, "布尔"),
            ("shareLimit 低于 5", {"repetition": {"shareLimit": 4}}, "5–50"),
            ("shareLimit 高于 50", {"repetition": {"shareLimit": 51}}, "5–50"),
            ("shareLimit 小数", {"repetition": {"shareLimit": 25.5}}, "整数"),
            ("shareLimit 字符串", {"repetition": {"shareLimit": "25"}}, "整数"),
            ("shareLimit 布尔", {"repetition": {"shareLimit": True}}, "整数"),
            ("countEnabled 非布尔（0 不算 false）", {"repetition": {"countEnabled": 0}}, "布尔"),
            ("countLimit 低于 5", {"repetition": {"countLimit": 4}}, "5–100"),
            ("countLimit 高于 100", {"repetition": {"countLimit": 101}}, "5–100"),
            ("countLimit 小数", {"repetition": {"countLimit": 10.5}}, "整数"),
            ("countLimit 字符串", {"repetition": {"countLimit": "10"}}, "整数"),
            ("allowInformal 字符串", {"rules": {"allowInformal": "false"}}, "布尔"),
            ("allowInformal 数字", {"rules": {"allowInformal": 1}}, "布尔"),
            ("allowInformal 为 null", {"rules": {"allowInformal": None}}, "布尔"),
        ]
        before, _ = self.call("GET", "/api/bootstrap")
        for name, payload, contains in cases:
            with self.subTest(case=name):
                self.expect_error("PUT", "/api/project", payload, expect=422, contains=contains)
        after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after, before, "422 校验失败不得污染项目或 state")

        # /api/check 复合同样的严格校验（返回 422），不能保存项目或生成报告
        bad_rep = make_project(
            repetition={"shareEnabled": True, "shareLimit": 51, "countEnabled": True, "countLimit": 10}
        )
        self.expect_error("POST", "/api/check", {"project": bad_rep}, expect=422, contains="5–50")
        bad_informal = make_project(rules={**DEFAULT_RULES, "allowInformal": "yes"})
        self.expect_error("POST", "/api/check", {"project": bad_informal}, expect=422, contains="布尔")
        after_check, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after_check, before, "422 的 check 请求不得保存项目或产生报告")

    def test_v2_check_report_language_sections_history_and_export(self):
        """v2 规则生效时报告包含全部新字段；关闭后只保留中性占比与欧化；历史与导出不裁剪。"""
        project = make_project(
            repetition={"shareEnabled": True, "shareLimit": 5, "countEnabled": True, "countLimit": 5},
            sentimentRequirement={
                "enabled": {"positive": True, "neutral": True, "negative": False},
                "targets": {"positive": 60, "neutral": 40, "negative": 0},
            },
            rules={**DEFAULT_RULES, "allowInformal": True},
        )
        data, _ = self.call("POST", "/api/check", {"project": project})
        saved = data["project"]
        report = data["report"]
        self.assertEqual(
            saved["sentimentRequirement"],
            {
                "enabled": {"positive": True, "neutral": True, "negative": False},
                "targets": {"positive": 60, "neutral": 40, "negative": 0},
            },
        )
        self.assertEqual(
            saved["repetition"],
            {"shareEnabled": True, "shareLimit": 5, "countEnabled": True, "countLimit": 5},
        )
        self.assertIs(saved["rules"]["allowInformal"], True)

        # --- 报告包含 v2 的 5 个顶层字段 + v3 新增的 polarityCheck / sentenceDiversity ---
        for key in ("languageChecks", "sentimentCheck", "repetition", "europeanized", "informal", "polarityCheck", "sentenceDiversity"):
            self.assertIn(key, report)
        language = report["languageChecks"]
        self.assertEqual(
            [(item["key"], item["label"]) for item in language],
            [
                ("sentiment_share", "词性占比"),
                ("word_repeat_share", "单类词频占比"),
                ("word_repeat_count", "单词重复次数"),
                ("europeanized", "欧化句式校验"),
                ("polarity", "角色与场景倾向"),
                ("sentence_diversity", "句式多样性"),
            ],
        )
        rule_keys = {item["key"] for item in report["ruleChecks"]}
        self.assertTrue(
            rule_keys.isdisjoint(
                {
                    "sentiment_share",
                    "word_repeat_share",
                    "word_repeat_count",
                    "europeanized",
                    "polarity",
                    "sentence_diversity",
                }
            ),
            f"语言项不应混入 ruleChecks：{sorted(rule_keys)}",
        )

        # --- v3 角色/场景倾向 与 句式多样性（默认启用、未显式配置也生效） ---
        polarity = report["polarityCheck"]
        self.assertIs(polarity["enabled"], True)
        self.assertIs(polarity["characterEnabled"], True)
        self.assertIs(polarity["sceneEnabled"], True)
        self.assertEqual(polarity["status"], "fail")
        self.assertEqual(len(polarity["characters"]), 2)
        self.assertEqual(len(polarity["scenes"]), 1)
        character_targets = {"positive": 35, "neutral": 20, "negative": 45}
        scene_targets = {"positive": 20, "neutral": 20, "negative": 60}
        for item in polarity["characters"]:
            self.assertEqual(item["target"], character_targets)
            self.assertEqual(sum(item["target"].values()), 100)
            self.assertEqual(item["status"], "fail")
        for item in polarity["scenes"]:
            self.assertEqual(item["target"], scene_targets)
            self.assertEqual(sum(item["target"].values()), 100)
        diversity = report["sentenceDiversity"]
        self.assertIs(diversity["enabled"], True)
        self.assertEqual(diversity["windowSize"], 5)
        self.assertEqual(diversity["maxRepeat"], 2)
        self.assertEqual(diversity["status"], "fail")
        self.assertGreaterEqual(len(diversity["violations"]), 1)
        self.assertEqual(diversity["totalLines"], len(diversity["lines"]))
        self.assertIn("polarity", report["stats"])
        self.assertEqual(sum(report["stats"]["polarity"].values()), report["stats"]["polarityHits"])

        # --- 词性占比：三行固定顺序；未启用项 target=0；中性强制启用 ---
        rows = report["sentimentCheck"]["rows"]
        self.assertEqual([row["key"] for row in rows], ["positive", "neutral", "negative"])
        self.assertEqual([row["label"] for row in rows], ["正面", "中性", "负面"])
        self.assertEqual([row["enabled"] for row in rows], [True, True, False])
        self.assertEqual([row["target"] for row in rows], [60, 40, 0])
        self.assertEqual([type(row["target"]) for row in rows], [int, int, int])
        self.assertTrue(all(row["enabled"] is True for row in rows if row["key"] == "neutral"))
        negative_row = next(row for row in rows if row["key"] == "negative")
        self.assertIn("未启用", negative_row["note"])
        self.assertIsInstance(report["sentimentCheck"]["detail"], str)
        self.assertTrue(report["sentimentCheck"]["detail"])

        # --- 用词复用 ---
        repetition = report["repetition"]
        share = repetition["share"]
        count = repetition["count"]
        self.assertIs(share["enabled"], True)
        self.assertEqual(share["limit"], 5)
        self.assertIn(share["status"], {"pass", "warn", "fail"})
        self.assertIsInstance(share["items"], list)
        self.assertEqual(len(share["scopes"]), 8)
        self.assertEqual(
            {scope["wordClass"] for scope in share["scopes"]},
            {"动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词"},
        )
        self.assertIsInstance(share["detail"], str)
        self.assertIs(count["enabled"], True)
        self.assertEqual(count["limit"], 5)
        self.assertEqual(count["minWordLength"], 2)
        self.assertIn(count["status"], {"pass", "warn", "fail"})
        self.assertIsInstance(count["items"], list)
        self.assertEqual(
            count["overCount"], sum(1 for item in count["items"] if item.get("over") is True)
        )
        for item in count["items"]:
            self.assertTrue({"word", "category", "wordClass", "count", "over"}.issubset(item.keys()))

        # --- 欧化句式 ---
        europeanized = report["europeanized"]
        self.assertIs(europeanized["enabled"], True)
        self.assertIs(europeanized["penalized"], False)
        self.assertEqual(europeanized["status"], "pass")
        patterns = europeanized["patterns"]
        self.assertEqual(
            {item["key"] for item in patterns},
            {"long_attributive", "de_chain", "dang_shi", "empty_verb", "zhi_yi"},
        )
        self.assertEqual(europeanized["total"], sum(item["count"] for item in patterns))
        self.assertTrue(europeanized["methodNote"])

        # --- 允许非正式表达 ---
        informal = report["informal"]
        self.assertIs(informal["enabled"], True)
        self.assertEqual(informal["status"], "allowed")
        self.assertTrue(informal["note"])
        self.assertEqual(
            [item["key"] for item in informal["features"]],
            ["modal_particles", "filler_words", "ellipsis_dash"],
        )
        self.assertGreaterEqual(len(informal["suggestions"]), 3)

        # --- 详情 / 历史 / state / 导出都不裁剪 v2 字段 ---
        detail, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(detail["report"], report)
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual(listed["reports"][0]["id"], report["id"])
        self.assertEqual(set(listed["reports"][0].keys()), SUMMARY_KEYS)
        state = self.read_state()
        self.assertEqual(state["reports"][0]["languageChecks"], language)
        self.assertEqual(state["reports"][0]["sentimentCheck"], report["sentimentCheck"])
        self.assertEqual(state["reports"][0]["repetition"], repetition)
        self.assertEqual(state["reports"][0]["europeanized"], europeanized)
        self.assertEqual(state["reports"][0]["informal"], informal)
        self.assertEqual(state["reports"][0]["polarityCheck"], report["polarityCheck"])
        self.assertEqual(state["reports"][0]["sentenceDiversity"], report["sentenceDiversity"])
        self.assertEqual(state["reports"][0]["markdown"], report["markdown"])
        self.assertEqual(state["project"]["sentimentRequirement"], saved["sentimentRequirement"])
        self.assertEqual(state["project"]["repetition"], saved["repetition"])
        self.assertEqual(state["project"]["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(state["project"]["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertIs(state["project"]["rules"]["allowInformal"], True)

        export_dir = self.data_dir.resolve() / "exports"
        md_res, _ = self.call("POST", "/api/export", {"reportId": report["id"], "format": "md"})
        md_path = Path(md_res["path"])
        self.assertEqual(md_path.parent.resolve(), export_dir)
        md_text = md_path.read_text(encoding="utf-8")
        expected_md = report["markdown"]
        if not expected_md.endswith("\n"):
            expected_md += "\n"
        self.assertEqual(md_text, expected_md)
        for heading in ("阅读口径", "文本概览", "词库画像与创作线索", "待核对问题", "原文照录", "方法与边界", "作者工作台"):
            self.assertIn(heading, md_text)
        for retired in ("词性占比", "用词复用", "五级极性", "七库"):
            self.assertNotIn(retired, md_text)
        self.assertIn("综合达成度", md_text)
        js_res, _ = self.call("POST", "/api/export", {"reportId": report["id"], "format": "json"})
        exported = json.loads(Path(js_res["path"]).read_text(encoding="utf-8"))
        self.assertEqual(exported, report)
        for key in ("languageChecks", "sentimentCheck", "repetition", "europeanized", "informal", "polarityCheck", "sentenceDiversity"):
            self.assertIn(key, exported)

        # --- 关闭两复用开关 + 恢复严格表达：仅保留 词性占比 与 欧化句式 ---
        off_project = make_project(
            repetition={"shareEnabled": False, "countEnabled": False},
            rules={**DEFAULT_RULES, "allowInformal": False},
        )
        off_data, _ = self.call("POST", "/api/check", {"project": off_project})
        off_report = off_data["report"]
        self.assertEqual(
            [(item["key"], item["label"]) for item in off_report["languageChecks"]],
            [
                ("sentiment_share", "词性占比"),
                ("word_repeat_share", "单类词频占比"),
                ("word_repeat_count", "单词重复次数"),
                ("europeanized", "欧化句式校验"),
                ("polarity", "角色与场景倾向"),
                ("sentence_diversity", "句式多样性"),
            ],
        )
        # 关闭复用开关不影响 v3 两项：仍启用且照常判定
        self.assertIs(off_report["languageChecks"][4]["enabled"], True)
        self.assertEqual(off_report["languageChecks"][4]["status"], "fail")
        self.assertIs(off_report["languageChecks"][5]["enabled"], True)
        self.assertEqual(off_report["languageChecks"][5]["status"], "fail")
        self.assertIs(off_report["polarityCheck"]["enabled"], True)
        self.assertIs(off_report["sentenceDiversity"]["enabled"], True)
        off_share = off_report["repetition"]["share"]
        off_count = off_report["repetition"]["count"]
        self.assertIs(off_share["enabled"], False)
        self.assertEqual(off_share["limit"], 25)
        self.assertEqual(off_share["status"], "pass")
        self.assertIs(off_count["enabled"], False)
        self.assertEqual(off_count["limit"], 10)
        self.assertEqual(off_count["status"], "pass")
        self.assertEqual(off_count["overCount"], 0)
        # 4.1.0：欧化仅在存在高置信度命中（highTotal > 0）时计分/扣分；total == 0 → 不计分
        self.assertIs(off_report["europeanized"]["penalized"], False)
        self.assertEqual(off_report["europeanized"]["total"], 0)
        self.assertEqual(off_report["europeanized"]["highTotal"], 0)
        self.assertEqual(off_report["europeanized"]["status"], "pass")
        self.assertIs(off_report["informal"]["enabled"], False)
        self.assertEqual(off_report["informal"]["status"], "strict")
        self.assertTrue(off_report["informal"]["note"])
        self.assertEqual(
            [row["target"] for row in off_report["sentimentCheck"]["rows"]], [25, 55, 20]
        )
        self.assertEqual(
            [row["enabled"] for row in off_report["sentimentCheck"]["rows"]], [True, True, True]
        )

        # 历史保留两份：最新在前；旧报告详情仍可读
        listed2, _ = self.call("GET", "/api/reports")
        self.assertEqual(
            [item["id"] for item in listed2["reports"]], [off_report["id"], report["id"]]
        )
        old_detail, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(old_detail["report"]["languageChecks"], language)
        self.assertEqual(old_detail["report"]["informal"]["status"], "allowed")

    def test_v3_default_demo_report(self):
        """默认 demo（v4.2 词库 2553 条）：77 分 / good；词性占比 / 倾向 / 句式多样性未达标，单类词频占比通过。"""
        boot, _ = self.call("GET", "/api/bootstrap")
        project = boot["project"]
        self.assertEqual(project["sentimentRequirement"]["enabled"], dict(DEFAULT_SENTIMENT_ENABLED))
        self.assertEqual(project["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))
        self.assertEqual(project["repetition"], dict(DEFAULT_REPETITION))
        self.assertEqual(project["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(project["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertIs(project["rules"]["allowInformal"], False)

        data, _ = self.call("POST", "/api/check", {"project": project})
        report = data["report"]
        self.assertEqual(report["meta"]["version"], ENGINE_VERSION)
        self.assertEqual(report["score"], 77)
        self.assertEqual(report["verdict"], "good")
        self.assertEqual(report["verdictLabel"], "良好")
        self.assertEqual(
            {key: report["stats"][key] for key in ("pass", "warn", "fail")},
            {"pass": 10, "warn": 3, "fail": 3},
        )
        self.assertEqual(
            [(item["key"], item["status"], item["enabled"]) for item in report["languageChecks"]],
            [
                ("sentiment_share", "fail", True),
                ("word_repeat_share", "pass", True),
                ("word_repeat_count", "pass", True),
                ("europeanized", "pass", True),
                ("polarity", "fail", True),
                ("sentence_diversity", "fail", True),
            ],
        )
        self.assertEqual(report["sentimentCheck"]["status"], "fail")
        self.assertEqual(
            [(row["key"], row["actual"], row["target"]) for row in report["sentimentCheck"]["rows"]],
            [("positive", 12, 25), ("neutral", 79, 55), ("negative", 9, 20)],
        )
        self.assertEqual(report["europeanized"]["total"], 0)
        self.assertEqual(report["europeanized"]["highTotal"], 0)
        self.assertIs(report["europeanized"]["penalized"], False)
        self.assertEqual(report["europeanized"]["status"], "pass")
        self.assertEqual(report["informal"]["status"], "strict")

        polarity = report["polarityCheck"]
        self.assertIs(polarity["enabled"], True)
        self.assertEqual(polarity["status"], "fail")
        self.assertEqual([c["name"] for c in polarity["characters"]], ["林夏", "周予"])
        self.assertEqual([c["status"] for c in polarity["characters"]], ["fail", "fail"])
        self.assertEqual(
            [c["actual"] for c in polarity["characters"]],
            [
                {"positive": 9, "neutral": 71, "negative": 20},
                {"positive": 20, "neutral": 77, "negative": 3},
            ],
        )
        self.assertEqual([s["name"] for s in polarity["scenes"]], ["场景 1", "场景 2"])
        self.assertEqual([s["status"] for s in polarity["scenes"]], ["fail", "fail"])

        diversity = report["sentenceDiversity"]
        self.assertIs(diversity["enabled"], True)
        self.assertEqual(diversity["status"], "fail")
        self.assertEqual(diversity["windowSize"], 5)
        self.assertEqual(diversity["maxRepeat"], 2)
        self.assertEqual(diversity["totalLines"], 13)
        # v4：9 条 pattern 违规 + 11 条句首锚点（opening）违规 = 20 条；pattern 在前、opening 在后
        self.assertEqual(len(diversity["violations"]), 20)
        self.assertEqual(len(diversity["patternViolations"]), 9)
        self.assertEqual(len(diversity["openingViolations"]), 11)
        self.assertEqual(
            [v["kind"] for v in diversity["violations"]],
            ["pattern"] * 9 + ["opening"] * 11,
        )
        for item in diversity["violations"]:
            self.assertGreater(item["count"], item["limit"])
            self.assertEqual(item["limit"], 2)
        for item in diversity["openingViolations"]:
            self.assertEqual(item["kind"], "opening")
            self.assertEqual(item["patternKey"], "opening|person")
            self.assertEqual(item["anchor"], "person")
            self.assertEqual(item["anchorLabel"], "人物/代词开头")
            self.assertEqual(item["windowSize"], 5)
            self.assertIn("段", item["detail"])
            self.assertIn("人物名/人称代词开头", item["detail"])
            self.assertEqual(item["lineIndexes"], item["paragraphIndexes"])
        self.assertEqual(diversity["totalParagraphs"], 16)
        self.assertEqual(diversity["personOpeningCount"], 12)
        self.assertEqual(
            [(s["key"], s["label"], s["count"]) for s in diversity["openingStats"]],
            [
                ("character", "人物名开头", 12),
                ("pronoun", "人称代词开头", 0),
                ("quoted", "引号开头", 1),
                ("other", "其他开头", 3),
            ],
        )
        self.assertEqual(diversity["openingStats"][0]["paragraphIndexes"], [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15])
        self.assertIn("句首锚点", diversity["detail"])

        warn_keys = {item["key"] for item in report["ruleChecks"] if item["status"] == "warn"}
        self.assertEqual(warn_keys, {"name_tag", "attach_action", "attach_adjective"})
        self.assertEqual({item["key"] for item in report["ruleChecks"] if item["status"] == "fail"}, set())
        issue_codes = {item["code"] for item in report["issues"]}
        for code in ("sentiment_share", "polarity_character", "polarity_scene", "sentence_diversity"):
            self.assertIn(code, issue_codes)

    def test_v2_legacy_check_request_gets_defaults(self):
        """POST /api/check 收到缺 v2 字段的项目：按默认补齐后再审校，报告包含 v2 段。"""
        legacy = make_project()
        legacy["rules"].pop("allowInformal", None)
        legacy.pop("sentimentRequirement", None)
        legacy.pop("repetition", None)
        legacy.pop("polarityRequirement", None)
        legacy.pop("sentenceDiversity", None)
        data, _ = self.call("POST", "/api/check", {"project": legacy})
        saved = data["project"]
        report = data["report"]
        self.assertEqual(saved["sentimentRequirement"]["enabled"], dict(DEFAULT_SENTIMENT_ENABLED))
        self.assertEqual(saved["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))
        self.assertEqual(saved["repetition"], dict(DEFAULT_REPETITION))
        self.assertEqual(saved["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(saved["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertIs(saved["rules"]["allowInformal"], False)
        self.assertEqual(
            [(item["key"], item["label"]) for item in report["languageChecks"]],
            [
                ("sentiment_share", "词性占比"),
                ("word_repeat_share", "单类词频占比"),
                ("word_repeat_count", "单词重复次数"),
                ("europeanized", "欧化句式校验"),
                ("polarity", "角色与场景倾向"),
                ("sentence_diversity", "句式多样性"),
            ],
        )
        self.assertEqual([row["target"] for row in report["sentimentCheck"]["rows"]], [25, 55, 20])
        self.assertTrue(all(row["enabled"] for row in report["sentimentCheck"]["rows"]))
        self.assertIs(report["europeanized"]["penalized"], False)
        self.assertEqual(report["europeanized"]["total"], 0)
        self.assertEqual(report["europeanized"]["highTotal"], 0)
        self.assertEqual(report["europeanized"]["status"], "pass")
        self.assertEqual(report["informal"]["status"], "strict")
        # v3 两项也按默认启用并进入报告
        self.assertIs(report["polarityCheck"]["enabled"], True)
        self.assertEqual(report["languageChecks"][4]["key"], "polarity")
        self.assertIs(report["languageChecks"][4]["enabled"], True)
        self.assertEqual(report["sentenceDiversity"]["windowSize"], 5)
        self.assertEqual(report["sentenceDiversity"]["maxRepeat"], 2)
        self.assertIs(report["languageChecks"][5]["enabled"], True)
        detail, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(detail["report"], report)
        state = self.read_state()
        self.assertEqual(state["project"]["repetition"], dict(DEFAULT_REPETITION))
        self.assertEqual(state["project"]["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(state["project"]["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertEqual(state["reports"][0]["languageChecks"], report["languageChecks"])
        self.assertEqual(state["reports"][0]["polarityCheck"], report["polarityCheck"])
        self.assertEqual(state["reports"][0]["sentenceDiversity"], report["sentenceDiversity"])

    def test_v2_legacy_state_and_legacy_report_load_without_error(self):
        """磁盘上的旧 state（项目与报告均缺 v2 字段）：启动/详情/导出/列表都不崩。"""
        first = self.create_report(title="旧版报告甲")["report"]
        second = self.create_report(title="旧版报告乙")["report"]
        state_path = self.data_dir / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["project"].pop("sentimentRequirement", None)
        state["project"].pop("repetition", None)
        state["project"]["rules"].pop("allowInformal", None)
        state["project"]["updatedAt"] = "2025-01-02T03:04:05+08:00"
        state["project"]["title"] = "旧项目"
        self.assertEqual({r["id"] for r in state["reports"]}, {first["id"], second["id"]})
        old_markdown = "# 旧版报告甲\n\n## 一、总评\n\n旧版报告正文。\n"
        v2_keys = (
            "languageChecks",
            "sentimentCheck",
            "repetition",
            "europeanized",
            "informal",
            "polarityCheck",
            "sentenceDiversity",
        )
        for item in state["reports"]:
            for key in v2_keys:
                item.pop(key, None)
            item["createdAt"] = "2025-01-02T03:04:05+08:00"
            item["projectTitle"] = "旧版项目"
            item["title"] = "旧版项目"
            if item["id"] == first["id"]:
                item["markdown"] = old_markdown
            else:
                # 旧版 state 里连 markdown 也可能没有：导出时必须回退重建
                item.pop("markdown", None)
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        self._restart_server()
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"]["title"], "旧项目")
        self.assertEqual(boot["project"]["updatedAt"], "2025-01-02T03:04:05+08:00")
        self.assertEqual(boot["project"]["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))
        self.assertEqual(boot["project"]["repetition"], dict(DEFAULT_REPETITION))
        self.assertIs(boot["project"]["rules"]["allowInformal"], False)
        self.assertEqual([r["id"] for r in boot["reports"]], [second["id"], first["id"]])
        for summary in boot["reports"]:
            self.assertEqual(set(summary.keys()), SUMMARY_KEYS)
            self.assertEqual(summary["createdAt"], "2025-01-02T03:04:05+08:00")

        # 详情原样返回旧报告（不注入、不裁剪）
        stored_first = next(r for r in state["reports"] if r["id"] == first["id"])
        old_first, _ = self.call("GET", f"/api/reports/{first['id']}")
        self.assertEqual(old_first["report"], stored_first)
        for key in v2_keys:
            self.assertNotIn(key, old_first["report"])
        old_second, _ = self.call("GET", f"/api/reports/{second['id']}")
        self.assertNotIn("markdown", old_second["report"])

        # 导出：JSON 原样；旧 markdown 原样；缺失 markdown 时回退重建且含新章节
        js, _ = self.call("POST", "/api/export", {"reportId": first["id"], "format": "json"})
        self.assertEqual(json.loads(Path(js["path"]).read_text(encoding="utf-8")), stored_first)
        md, _ = self.call("POST", "/api/export", {"reportId": first["id"], "format": "md"})
        self.assertEqual(Path(md["path"]).read_text(encoding="utf-8"), old_markdown)
        rebuilt, _ = self.call("POST", "/api/export", {"reportId": second["id"], "format": "md"})
        rebuilt_text = Path(rebuilt["path"]).read_text(encoding="utf-8")
        self.assertTrue(rebuilt_text.strip())
        self.assertIn("旧版项目", rebuilt_text)
        for heading in ("阅读口径", "文本概览", "词库画像与创作线索", "待核对问题", "原文照录", "方法与边界", "作者工作台"):
            self.assertIn(heading, rebuilt_text)
        for retired in ("词性占比", "用词复用", "五级极性", "七库"):
            self.assertNotIn(retired, rebuilt_text)
        self.assertIn("综合达成度", rebuilt_text)

        # 旧库上仍可创建新报告；旧报告仍在历史中可读
        new_report = self.create_report(title="旧库里的新报告")["report"]
        self.assertEqual(new_report["languageChecks"][0]["key"], "sentiment_share")
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual(
            [r["id"] for r in listed["reports"]], [new_report["id"], second["id"], first["id"]]
        )
        again, _ = self.call("GET", f"/api/reports/{first['id']}")
        self.assertEqual(again["report"], stored_first)

    def test_v3_lexicon_accepts_single_char_and_5000_entries(self):
        """validate_lexicon 不收紧单字词/5 字词/非汉字；5000 上限与去重仍生效，且无每类上限。"""
        merged = [
            make_lex_entry("啊", "emotion", wordClass="副词", emotionTag="喜悦"),
            make_lex_entry("深吸一口气", "action", wordClass="动词", polarity="neutral", bodyPart="躯干"),
            make_lex_entry("雨", "scene", wordClass="名词", polarity="weak_negative", sceneKind="天象气候"),
            make_lex_entry("A", "appearance", wordClass="名词", polarity="weak_positive", appearanceKind="容貌"),
            make_lex_entry("ok", "expression", wordClass="动词", polarity="neutral", expressionRegion="口唇"),
            make_lex_entry("—", "imagery", wordClass="拟声词", imageryKind="暗黑意象"),
        ]
        data, _ = self.call("PUT", "/api/lexicon", {"entries": merged})
        self.assertEqual(
            [item["word"] for item in data["lexicon"]], ["啊", "深吸一口气", "雨", "A", "ok", "—"]
        )
        self.assertEqual(
            [item["category"] for item in data["lexicon"]],
            ["emotion", "action", "scene", "appearance", "expression", "imagery"],
        )
        # 单字词、5 字词、非汉字、标点符号都允许（词库是数据驱动，不靠正则限制字词形态）
        self.assertEqual(data["lexicon"][0]["wordClass"], "副词")
        self.assertEqual(data["lexicon"][1]["word"], "深吸一口气")
        self.assertEqual(data["lexicon"][3]["word"], "A")

        many = [make_lex_entry(f"情绪{i:04d}", "emotion") for i in range(MAX_LEXICON_ENTRIES)]
        full, _ = self.call("PUT", "/api/lexicon", {"entries": many})
        self.assertEqual(len(full["lexicon"]), MAX_LEXICON_ENTRIES)
        self.assertEqual(len({item["word"] for item in full["lexicon"]}), MAX_LEXICON_ENTRIES)
        self.assertTrue(
            all(item["category"] == "emotion" for item in full["lexicon"]),
            "同一分类允许任意多条，不存在每类上限",
        )
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["meta"]["lexiconCount"], MAX_LEXICON_ENTRIES)
        self.assertEqual(len(boot["lexicon"]), MAX_LEXICON_ENTRIES)
        self.assertEqual(len(self.read_state()["lexicon"]), MAX_LEXICON_ENTRIES)

        too_many = many + [make_lex_entry("多一条", "emotion")]
        self.expect_error("PUT", "/api/lexicon", {"entries": too_many}, expect=400, contains="5000")
        after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(len(after["lexicon"]), MAX_LEXICON_ENTRIES)
        self.assertEqual(len(self.read_state()["lexicon"]), MAX_LEXICON_ENTRIES)

    def test_v2_storage_validation_and_engine_normalization_agree(self):
        """validate_project 的输出与 engine.normalize_project 的归一必须一致且幂等。"""
        from backend import engine

        raw_payloads = [
            {"article": "只有正文。"},
            {
                "article": "x",
                "sentimentRequirement": {
                    "enabled": {"positive": False, "neutral": False, "negative": True},
                    "targets": {"positive": 40, "neutral": 40, "negative": 20},
                },
            },
            {
                "article": "x",
                "sentimentRequirement": {
                    "enabled": {"positive": True, "neutral": True, "negative": False},
                    "targets": {"positive": 10, "neutral": 20, "negative": 30},
                },
            },
            {"article": "x", "sentimentRequirement": {"targets": {"positive": 0, "neutral": 0, "negative": 0}}},
            {
                "article": "x",
                "sentimentRequirement": {"enabled": {"positive": False, "neutral": True, "negative": True}},
            },
            {
                "article": "x",
                "sentimentRequirement": {"enabled": {"neutral": False}, "targets": {"neutral": 10}},
            },
            {
                "article": "x",
                "repetition": {
                    "shareEnabled": False,
                    "shareLimit": 5,
                    "countEnabled": True,
                    "countLimit": 100,
                },
                "rules": {"allowInformal": True},
            },
            {
                "article": "x",
                "repetition": {"shareLimit": 50.0, "countLimit": 5},
                "rules": {"allowInformal": False},
            },
            {"article": "x", "sentimentRequirement": {"targets": {"positive": 1, "neutral": 1, "negative": 1}}},
            {
                "article": "x",
                "sentimentRequirement": {"targets": {"positive": 100, "neutral": 0, "negative": 0}},
            },
            {
                "article": "x",
                "sentimentRequirement": {
                    "enabled": {"positive": True, "neutral": True, "negative": False},
                    "targets": {"positive": 0, "neutral": 100, "negative": 0},
                },
            },
            {"article": "x", "repetition": {"shareLimit": 25.0, "countLimit": 10.0}},
        ]
        for raw in raw_payloads:
            with self.subTest(payload=raw):
                validated = validate_project(raw)
                self.assertEqual(engine.normalize_project(raw), validated)
                self.assertEqual(engine.normalize_project(validated), validated)
                self.assertEqual(validate_project(validated), validated)


    # ======================================================================
    # 13-G. v3 HTTP 集成：v1/v2 词库迁移、bulk-delete、新项目配置（V3_CONTRACT.md §2.4 / §3 / §2.2）
    # ======================================================================

    # -- 迁移 / 批量删除辅助 -------------------------------------------------

    def _write_state_raw(self, state: dict) -> None:
        """把给定 state 原样写回 state.json（用于构造 v1/v2 旧 state 与旧报告）。"""
        (self.data_dir / "state.json").write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _legacy_report_from(self, report: dict, markdown: str | None = None) -> dict:
        """把 v3 报告退化为 v2 旧报告形态：去掉 v3 新增字段，保留旧字段与指定 markdown。"""
        old = json.loads(json.dumps(report, ensure_ascii=False))
        for key in (
            "languageChecks",
            "sentimentCheck",
            "repetition",
            "europeanized",
            "informal",
            "polarityCheck",
            "sentenceDiversity",
        ):
            old.pop(key, None)
        old["createdAt"] = "2025-01-02T03:04:05"
        old["projectTitle"] = "二〇二五年的旧报告"
        old["title"] = "二〇二五年的旧报告"
        if markdown is not None:
            old["markdown"] = markdown
        return old

    # -- (A) v1 / v2 → v3 词库迁移（真实 HTTP + 重启） -------------------------

    def test_v1_393_lexicon_and_legacy_report_migrate_to_v3(self):
        """v1 旧 state（393 条旧词库、无 marker、旧报告）：启动迁移到 v3，旧词/自拟/旧报告全保留。"""
        old = legacy_v1_lexicon(load_legacy_v2_lexicon())
        self.assertEqual(len(old), 393, "应从 v2 快照切出 v1 的 393 条旧词库")
        custom = dict(old[0], id="v1_custom", word="旧版自拟情绪", builtin=False, note="v1 自拟")
        old.append(custom)
        news = self.create_report(title="迁移前已有报告")["report"]
        legacy = self._legacy_report_from(news)
        state = self.read_state()
        state.pop("lexiconSeedVersion", None)  # v1 没有 lexiconSeedVersion
        state["lexicon"] = old
        state["reports"] = [legacy]
        self._write_state_raw(state)
        self._restart_server()

        boot, _ = self.call("GET", "/api/bootstrap")
        seed = validate_lexicon(samples.default_lexicon())
        merged = boot["lexicon"]
        self.assertEqual(len(merged), len(seed) + 1, "v1 393 条旧词 + 自拟 1 条 → 新 seed + 1")
        self.assertEqual(boot["meta"]["lexiconCount"], len(seed) + 1)
        self.assertEqual(len({e["id"] for e in merged}), len(merged), "迁移后 id 不得重复")
        by_id = {e["id"]: e for e in merged}
        self.assertIn("v1_custom", by_id)
        self.assertEqual(
            sorted((e for e in merged if e["id"] != "v1_custom"), key=lambda e: e["id"]),
            sorted(seed, key=lambda e: e["id"]),
            "旧内置词应全部替换为同词的新 seed 词条，并补齐全部新 seed 词",
        )
        self.assertTrue(all(e["builtin"] for e in merged if e["id"] != "v1_custom"))
        mine = by_id["v1_custom"]
        self.assertEqual(mine["word"], "旧版自拟情绪")
        self.assertEqual(mine["category"], "emotion")
        self.assertIs(mine["builtin"], False)
        self.assertEqual(mine["note"], "v1 自拟")
        self.assertIsNone(mine["polarity"])
        self.assertEqual(validate_lexicon(merged), merged, "迁移结果必须通过 v3 严格校验")

        saved = self.read_state()
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(saved["lexicon"], merged)
        self.assertEqual(saved["reports"], [legacy], "旧报告必须原样保留、不改写")

        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in listed["reports"]], [legacy["id"]])
        self.assertEqual(set(listed["reports"][0].keys()), SUMMARY_KEYS)
        detail, _ = self.call("GET", f"/api/reports/{legacy['id']}")
        self.assertEqual(detail["report"], legacy, "旧报告详情不应被改写")
        exp_md, _ = self.call("POST", "/api/export", {"reportId": legacy["id"], "format": "md"})
        md_path = Path(exp_md["path"])
        self.assertTrue(md_path.is_file())
        self.assertEqual(md_path.read_text(encoding="utf-8"), legacy["markdown"])
        exp_json, _ = self.call("POST", "/api/export", {"reportId": legacy["id"], "format": "json"})
        self.assertEqual(json.loads(Path(exp_json["path"]).read_text(encoding="utf-8")), legacy)

        # 迁移幂等：重启后词库/报告/state 完全不变
        before = self.read_state()
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["lexicon"], merged)
        self.assertEqual(boot2["reports"], boot["reports"])
        self.assertEqual(self.read_state(), before)

        # 迁移后仍可正常审校，新报告使用 v3 引擎
        fresh = self.create_report(title="迁移后的新报告")["report"]
        self.assertEqual(fresh["meta"]["version"], ENGINE_VERSION)
        self.assertEqual([r["id"] for r in self.read_state()["reports"]], [fresh["id"], legacy["id"]])
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

    def test_v1_markerless_state_without_reports_still_migrates(self):
        """只有 393 条旧词库、没有 marker、没有报告的最小 v1 state：启动即迁移，marker 写回 3.0.0。"""
        old = legacy_v1_lexicon(load_legacy_v2_lexicon())
        state = self.read_state()
        state.pop("lexiconSeedVersion", None)
        state["lexicon"] = old
        state["reports"] = []
        self._write_state_raw(state)
        self._restart_server()

        boot, _ = self.call("GET", "/api/bootstrap")
        seed = validate_lexicon(samples.default_lexicon())
        self.assertEqual(len(boot["lexicon"]), len(seed))
        self.assertEqual(
            sorted(boot["lexicon"], key=lambda e: e["id"]),
            sorted(seed, key=lambda e: e["id"]),
        )
        self.assertEqual(boot["reports"], [])
        self.assertEqual(boot["meta"]["reportCount"], 0)
        saved = self.read_state()
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(saved["lexicon"], boot["lexicon"])

    def test_v2_969_state_migrates_to_exact_v3_seed_and_marker_upgrades(self):
        """v2 marker 2.0.0 + 969 条旧词库 → 升级为完整 v3 seed，marker → 3.0.0（幂等）。"""
        old = load_legacy_v2_lexicon()
        self.assertEqual(len(old), 969)
        state = self.read_state()
        state["lexicon"] = old
        state["lexiconSeedVersion"] = "2.0.0"
        self._write_state_raw(state)
        self._restart_server()

        seed = validate_lexicon(samples.default_lexicon())
        boot, _ = self.call("GET", "/api/bootstrap")
        saved = self.read_state()
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION, "旧 marker 2.0.0 必须升级为 3.0.0")
        self.assertEqual(saved["lexicon"], boot["lexicon"])
        self.assertEqual(len(boot["lexicon"]), len(seed))
        self.assertEqual(
            sorted(boot["lexicon"], key=lambda e: e["id"]),
            sorted(seed, key=lambda e: e["id"]),
            "v2 969 条旧词迁移后应恰为新 seed 全集（旧词保留 + 新词补齐，无重复无残留）",
        )
        self.assertTrue(all(e["builtin"] for e in boot["lexicon"]))
        self.assertEqual({e["category"] for e in boot["lexicon"]}, set(CATEGORIES))
        self.assertFalse(any(e["category"] == "modality" for e in boot["lexicon"]))
        self.assertEqual(validate_lexicon(boot["lexicon"]), boot["lexicon"])

        before = self.read_state()
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["lexicon"], boot["lexicon"])
        self.assertEqual(self.read_state(), before, "迁移幂等：再次重启 state 完全不变")

    def test_v2_migration_maps_fields_and_keeps_custom_entries(self):
        """旧字段映射（神态/语气/心理/手部/全身/场景 5 类/复杂 tag）对自拟旧词生效；坏条目忽略；自拟不丢。"""
        old = load_legacy_v2_lexicon()
        self.assertEqual(len(old), 969)
        used = {e["word"] for e in old} | {e["word"] for e in samples.default_lexicon()} | {"无分类词"}

        def fresh(base: str) -> str:
            word = base
            while word in used:
                word += "甲"
            used.add(word)
            return word

        customs = [
            {
                "id": "cust_neck", "word": fresh("缩脖试词"), "category": "action",
                "sentiment": "negative", "wordClass": "动词", "bodyPart": "颈肩",
                "builtin": False, "note": "自拟颈肩",
            },
            {
                "id": "cust_face", "word": fresh("咧嘴试词"), "category": "modality",
                "modalityKind": "神态", "sentiment": "positive", "wordClass": "动词",
                "builtin": False, "note": "自拟神态",
            },
            {
                "id": "cust_tone", "word": fresh("嘟囔试词"), "category": "modality",
                "modalityKind": "语气", "sentiment": "neutral", "wordClass": "动词",
                "builtin": False, "note": "自拟语气",
            },
            {
                "id": "cust_mind", "word": fresh("走神试词"), "category": "modality",
                "modalityKind": "心理", "sentiment": "neutral", "wordClass": "形容词",
                "builtin": False, "note": "自拟心理",
            },
            {
                "id": "cust_body", "word": fresh("扑腾试词"), "category": "action",
                "sentiment": "positive", "wordClass": "动词", "bodyPart": "全身",
                "builtin": False, "note": "自拟全身",
            },
            {
                "id": "cust_scene", "word": fresh("旧时试词"), "category": "scene",
                "sentiment": "positive", "wordClass": "名词", "sceneKind": "时间",
                "builtin": False,
            },
            {
                "id": "cust_kind", "word": fresh("旧氛试词"), "category": "scene",
                "sentiment": "negative", "wordClass": "名词", "sceneKind": "氛围",
                "builtin": False,
            },
            {
                "id": "cust_cplx", "word": fresh("旧版复杂情绪试词"), "category": "emotion",
                "sentiment": "neutral", "wordClass": "形容词", "emotionTag": "复杂",
                "builtin": False, "note": "自拟复杂",
            },
        ]
        garbage = [None, "bad-entry", 42, {"id": "junk1"}, {"id": "junk2", "word": "无分类词"}]
        state = self.read_state()
        state["lexicon"] = old + customs + garbage
        state["lexiconSeedVersion"] = "2.0.0"
        self._write_state_raw(state)
        self._restart_server()

        boot, _ = self.call("GET", "/api/bootstrap")
        seed = validate_lexicon(samples.default_lexicon())
        merged = boot["lexicon"]
        self.assertEqual(len(merged), len(seed) + len(customs), "旧 969 + 自拟 8 条 → 新 seed + 8；坏条目忽略")
        self.assertEqual(len({e["id"] for e in merged}), len(merged))
        self.assertEqual(validate_lexicon(merged), merged, "映射后的自拟旧词必须合法")
        by_id = {e["id"]: e for e in merged}
        for entry in customs:
            self.assertIn(entry["id"], by_id, f"自拟旧词丢失：{entry['word']}")
            self.assertIs(by_id[entry["id"]]["builtin"], False, f"自拟旧词不应被替换：{entry['word']}")
        self.assertFalse(any(e["category"] == "modality" for e in merged))

        neck = by_id["cust_neck"]
        self.assertEqual(neck["category"], "action")
        self.assertEqual(neck["polarity"], "weak_negative")
        self.assertEqual(neck["bodyPart"], "颈肩", "颈肩保持原映射")
        self.assertEqual(neck["note"], "自拟颈肩")

        face = by_id["cust_face"]
        self.assertEqual(face["category"], "expression")
        self.assertEqual(face["expressionRegion"], "面部整体", "旧 modality 神态 → expression 面部整体")
        self.assertEqual(face["polarity"], "weak_positive")

        tone = by_id["cust_tone"]
        self.assertEqual(tone["category"], "expression")
        self.assertEqual(tone["expressionRegion"], "口唇", "旧 modality 语气 → expression 口唇")
        self.assertEqual(tone["polarity"], "neutral")

        mind = by_id["cust_mind"]
        self.assertEqual(mind["category"], "psyche", "旧 modality 心理 → psyche")
        self.assertEqual(mind["psycheDimension"], "认知")
        self.assertIsNone(mind["polarity"], "非极性库 polarity 必须为 null")
        self.assertIsNone(mind["speechAct"])

        body = by_id["cust_body"]
        self.assertEqual(body["bodyPart"], "躯干", "旧 action 全身 → 躯干")
        self.assertIs(body["compositeAction"], True, "旧 action 全身 → compositeAction=true")
        self.assertEqual(body["polarity"], "weak_positive")

        scene = by_id["cust_scene"]
        self.assertEqual(scene["sceneKind"], "时间节律", "旧 scene 时间 → 时间节律")
        self.assertEqual(scene["polarity"], "weak_positive")

        kind = by_id["cust_kind"]
        self.assertEqual(kind["sceneKind"], "氛围基调", "旧 scene 氛围 → 氛围基调")
        self.assertEqual(kind["polarity"], "weak_negative")

        cplx = by_id["cust_cplx"]
        self.assertEqual(cplx["category"], "emotion")
        self.assertEqual(cplx["emotionTag"], "矛盾/纠结", "旧 emotionTag 复杂 → 矛盾/纠结")
        self.assertIsNone(cplx["polarity"])
        self.assertEqual(cplx["note"], "自拟复杂")

        self.assertNotIn(
            "复杂",
            {e.get("emotionTag") for e in merged if e["category"] == "emotion"},
            "旧内置词/自拟词的 emotionTag 复杂 都应迁移为 矛盾/纠结",
        )
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

    def test_v2_migrated_lexicon_user_deletion_persists_and_reset_restores_v3(self):
        """迁移后的 v3 词库可编辑：用户删词后重启不回填；reset 重建完整 v3 seed。"""
        old = load_legacy_v2_lexicon()
        custom = dict(old[0], id="keep_custom", word="迁移里的自拟词", builtin=False, note="保留")
        state = self.read_state()
        state["lexicon"] = old + [custom]
        state["lexiconSeedVersion"] = "2.0.0"
        self._write_state_raw(state)
        self._restart_server()

        seed = validate_lexicon(samples.default_lexicon())
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(len(boot["lexicon"]), len(seed) + 1)
        self.assertIn("keep_custom", {e["id"] for e in boot["lexicon"]})

        # 用户把词库替换为 seed 前 10 条 + 1 条自拟（等价于删掉其余迁移来的词）
        kept = [dict(e) for e in seed[:10]]
        mine = make_lex_entry("自拟保留词", "psyche", psycheDimension="意志", note="我自己的词")
        saved, _ = self.call("PUT", "/api/lexicon", {"entries": kept + [mine]})
        self.assertEqual(len(saved["lexicon"]), 11)
        self.assertEqual({e["id"] for e in saved["lexicon"][:10]}, {e["id"] for e in kept})
        self.assertEqual(saved["lexicon"][-1]["word"], "自拟保留词")
        self.assertIs(saved["lexicon"][-1]["builtin"], False)
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

        # 重启：marker 已是 3.0.0 且词条均为 v3 形态 → 不补回被删除的旧词（不是一次性升级每次启动都做）
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["lexicon"], saved["lexicon"])
        self.assertEqual(len(boot2["lexicon"]), 11)
        self.assertNotIn("lem_011", {e["id"] for e in boot2["lexicon"]})
        self._restart_server()
        boot3, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot3["lexicon"], saved["lexicon"])

        # reset → 重建当前 v3 内置 seed（不保留自拟词）
        reset, _ = self.call("POST", "/api/lexicon/reset", {})
        self.assertEqual(len(reset["lexicon"]), len(seed))
        self.assertEqual(
            sorted(reset["lexicon"], key=lambda e: e["id"]),
            sorted(seed, key=lambda e: e["id"]),
        )
        state_after = self.read_state()
        self.assertEqual(state_after["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(state_after["lexicon"], reset["lexicon"])
        self.assertTrue(all(e["builtin"] for e in state_after["lexicon"]))

    def test_legacy_corrupt_or_empty_lexicon_still_bootstraps_full_v3_seed(self):
        """旧 marker 下词库损坏（非数组）或为空：仍迁移/补齐为完整 v3 seed，旧报告不丢。"""
        seed = validate_lexicon(samples.default_lexicon())
        created = self.create_report(title="词库损坏也要保留的报告")["report"]

        state = self.read_state()
        state["lexicon"] = "not-a-list"
        state["lexiconSeedVersion"] = "2.0.0"
        self._write_state_raw(state)
        self._restart_server()
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(len(boot["lexicon"]), len(seed))
        self.assertEqual(
            sorted(boot["lexicon"], key=lambda e: e["id"]),
            sorted(seed, key=lambda e: e["id"]),
        )
        self.assertEqual([r["id"] for r in boot["reports"]], [created["id"]], "迁移不得丢失旧报告")
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

        state = self.read_state()
        state["lexicon"] = []
        state["lexiconSeedVersion"] = "2.0.0"
        self._write_state_raw(state)
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["lexicon"], seed)
        self.assertEqual([r["id"] for r in boot2["reports"]], [created["id"]])
        self.assertEqual(self.read_state()["lexicon"], seed)

    def test_v3_lexicon_with_old_seed_marker_is_idempotent_and_updates_marker(self):
        """词库已是 v3 形态但 lexiconSeedVersion 仍为 2.0.0：只升 marker、不改词条、不重复追加。"""
        seed = validate_lexicon(samples.default_lexicon())
        mine = make_lex_entry("自拟保留词", "scene", polarity="weak_negative", sceneKind="氛围基调", note="自拟")
        entries = seed + [mine]
        saved, _ = self.call("PUT", "/api/lexicon", {"entries": entries})
        self.assertEqual(len(saved["lexicon"]), len(seed) + 1)

        state = self.read_state()
        state["lexiconSeedVersion"] = "2.0.0"
        self._write_state_raw(state)
        self._restart_server()

        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["lexicon"], saved["lexicon"], "已是 v3 形态的词条应原样保留（不重复追加、不丢自拟）")
        self.assertEqual(len(boot["lexicon"]), len(seed) + 1)
        saved_after = self.read_state()
        self.assertEqual(saved_after["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(saved_after["lexicon"], saved["lexicon"])

        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["lexicon"], saved["lexicon"])
        self.assertEqual(len(boot2["lexicon"]), len(seed) + 1)

    # -- (B) POST /api/reports/bulk-delete -----------------------------------

    def test_bulk_delete_mixed_ids_removes_only_existing_and_returns_remaining(self):
        """混合已知/未知 id：只删存在报告，返回 deleted/deletedIds/剩余摘要（新→旧），单删 DELETE 保留。"""
        created = [self.create_report(title=f"批量删除 {i}")["report"] for i in range(5)]
        ids = [r["id"] for r in created]
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in listed["reports"]], list(reversed(ids)))

        status, hdrs, payload = self.http(
            "POST",
            "/api/reports/bulk-delete",
            body={"ids": [ids[1], "rep_missing_a", ids[3], "rep_missing_b"]},
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", hdrs.get("content-type", ""))
        data = json.loads(payload.decode("utf-8"))
        self.assertEqual(set(data.keys()), {"deleted", "deletedIds", "reports", "revision"})
        self.assertEqual(data["revision"], 6, "5 次 check + 1 次 bulk-delete")
        self.assertEqual(data["deleted"], 2)
        self.assertEqual(data["deletedIds"], [ids[3], ids[1]], "deletedIds 按历史列表顺序（新→旧）")
        self.assertEqual(sorted(data["deletedIds"]), sorted([ids[1], ids[3]]))
        remaining_ids = [ids[0], ids[2], ids[4]]
        self.assertEqual([r["id"] for r in data["reports"]], list(reversed(remaining_ids)))
        for summary in data["reports"]:
            self.assertEqual(set(summary.keys()), SUMMARY_KEYS)

        state = self.read_state()
        self.assertEqual([r["id"] for r in state["reports"]], list(reversed(remaining_ids)))
        self.assertEqual(
            [r["score"] for r in state["reports"]],
            [created[i]["score"] for i in (4, 2, 0)],
        )
        after, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in after["reports"]], list(reversed(remaining_ids)))
        self.assertEqual(after["reports"], data["reports"])
        self.expect_error("GET", f"/api/reports/{ids[1]}", expect=404, contains="未找到")
        detail, _ = self.call("GET", f"/api/reports/{ids[0]}")
        self.assertEqual(detail["report"]["id"], ids[0])

    def test_bulk_delete_rejects_empty_or_missing_ids(self):
        """ids 缺失 / 非数组 / 空数组 / null → 422，且不改 state。"""
        self.create_report(title="保留")
        before = self.read_state()
        for body in ({}, {"ids": []}, {"ids": None}, {"ids": "x"}, {"other": 1}):
            msg = self.expect_error("POST", "/api/reports/bulk-delete", body, expect=422)
            self.assertIn("ids", msg)
        self.assertEqual(self.read_state(), before)

    def test_bulk_delete_rejects_bad_id_types_and_keeps_state(self):
        """任一 id 元素不是非空字符串 → 422 原子拒绝（前面合法 id 也不能被部分删除）。"""
        first = self.create_report(title="保留一")["report"]
        second = self.create_report(title="保留二")["report"]
        before = self.read_state()
        bad_bodies = [
            {"ids": [first["id"], 123]},
            {"ids": [first["id"], None]},
            {"ids": [first["id"], ""]},
            {"ids": [first["id"], "   "]},
            {"ids": [first["id"], ["nested"]]},
            {"ids": [first["id"], {"id": second["id"]}]},
            {"ids": [first["id"], True]},
        ]
        for body in bad_bodies:
            msg = self.expect_error("POST", "/api/reports/bulk-delete", body, expect=422)
            self.assertIn("非空字符串", msg)
        self.assertEqual(self.read_state(), before, "含坏元素的请求不得部分删除")
        after, _ = self.call("GET", "/api/reports")
        self.assertEqual(len(after["reports"]), 2)
        self.assertEqual(self.read_state()["reports"], before["reports"])

    def test_bulk_delete_unknown_ids_are_ignored_without_rewriting_state(self):
        """全部未知 id：deleted=0、deletedIds=[]，不写盘（state.json 文本逐字节不变）。"""
        kept = self.create_report(title="未知 id 不命中")["report"]
        path = self.data_dir / "state.json"
        before_text = path.read_text(encoding="utf-8")
        data, _ = self.call(
            "POST", "/api/reports/bulk-delete",
            {"ids": ["rep_missing_x", "  rep_missing_y  ", "也不存在"]},
        )
        self.assertEqual(data["deleted"], 0)
        self.assertEqual(data["deletedIds"], [])
        self.assertEqual(data["reports"], self.call("GET", "/api/reports")[0]["reports"])
        self.assertEqual([r["id"] for r in data["reports"]], [kept["id"]])
        self.assertEqual(path.read_text(encoding="utf-8"), before_text, "未命中时不应重写 state.json")
        self.assertEqual(self.read_state()["reports"][0]["id"], kept["id"])

    def test_bulk_delete_all_reports_then_new_report_has_fresh_list(self):
        """一次删光全部报告：返回空 reports、state 报告为空，之后新审校正常入历史且可再批量删。"""
        created = [self.create_report(title=f"全删 {i}")["report"] for i in range(3)]
        data, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [r["id"] for r in created]})
        self.assertEqual(data["deleted"], 3)
        self.assertEqual(data["deletedIds"], [r["id"] for r in reversed(created)])
        self.assertEqual(data["reports"], [])
        state = self.read_state()
        self.assertEqual(state["reports"], [])
        self.assertEqual(self.call("GET", "/api/reports")[0]["reports"], [])

        fresh = self.create_report(title="全删后的新报告")["report"]
        self.assertEqual(fresh["meta"]["version"], ENGINE_VERSION)
        after, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in after["reports"]], [fresh["id"]])
        self.assertEqual(self.read_state()["reports"][0]["id"], fresh["id"])

        again, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [fresh["id"], fresh["id"]]})
        self.assertEqual(again["deleted"], 1)
        self.assertEqual(again["deletedIds"], [fresh["id"]])
        self.assertEqual(again["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])

    def test_bulk_delete_repeated_batches_and_single_delete_still_works(self):
        """连续批量删除 + 已有单删 DELETE 共存；已删除/未知 id 再次提交只计命中。"""
        created = [self.create_report(title=f"连续批量 {i}")["report"] for i in range(7)]
        ids = [r["id"] for r in created]

        data, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [ids[0], ids[1], ids[2]]})
        self.assertEqual(data["deleted"], 3)
        self.assertEqual([r["id"] for r in data["reports"]], [ids[6], ids[5], ids[4], ids[3]])

        # 单删仍可用，响应结构保持旧行为 {ok, reports}
        single, _ = self.call("DELETE", f"/api/reports/{ids[3]}")
        self.assertIs(single["ok"], True)
        self.assertEqual([r["id"] for r in single["reports"]], [ids[6], ids[5], ids[4]])

        again, _ = self.call(
            "POST", "/api/reports/bulk-delete",
            {"ids": [ids[3], ids[4], "rep_unknown", ids[6]]},
        )
        self.assertEqual(again["deleted"], 2)
        self.assertEqual(again["deletedIds"], [ids[6], ids[4]])
        self.assertEqual([r["id"] for r in again["reports"]], [ids[5]])
        self.expect_error("DELETE", f"/api/reports/{ids[4]}", expect=404, contains="未找到")
        self.assertEqual([r["id"] for r in self.read_state()["reports"]], [ids[5]])

    def test_bulk_delete_keeps_project_and_lexicon(self):
        """批量删除只动 reports：项目、词库、seed marker、其余 meta 都不变。"""
        kept = self.create_report(title="保留一")["report"]
        doomed = self.create_report(title="保留二")["report"]
        before, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(before["meta"]["reportCount"], 2)

        data, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [doomed["id"]]})
        self.assertEqual(data["deleted"], 1)
        self.assertEqual([r["id"] for r in data["reports"]], [kept["id"]])
        self.assertEqual(data["reports"], self.call("GET", "/api/reports")[0]["reports"])

        after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(after["project"], before["project"], "批量删除不应改动项目")
        self.assertEqual(after["lexicon"], before["lexicon"], "批量删除不应改动词库")
        self.assertEqual(after["lexicon"], self.read_state()["lexicon"])
        self.assertEqual(after["meta"]["lexiconCount"], before["meta"]["lexiconCount"])
        self.assertEqual(after["meta"]["reportCount"], 1)
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(self.read_state()["project"], before["project"])

    def test_bulk_delete_survives_restart_and_does_not_touch_project_or_lexicon(self):
        """批量删除落盘：重启后已删报告不回来、保留报告详情可读；项目/词库与删除前逐字段一致。"""
        kept = self.create_report(title="重启后仍在")["report"]
        doomed = self.create_report(title="重启前删除")["report"]
        # create_report 的 POST /api/check 会保存项目（title 变为"重启前删除"），
        # 所以必须以删除前的 bootstrap 为基线比较项目/词库。
        before, _ = self.call("GET", "/api/bootstrap")
        data, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [doomed["id"]]})
        self.assertEqual(data["deleted"], 1)
        self.assertEqual(self.read_state()["project"], before["project"])
        self.assertEqual(self.read_state()["lexicon"], before["lexicon"])

        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual([r["id"] for r in boot2["reports"]], [kept["id"]])
        self.assertEqual(boot2["meta"]["reportCount"], 1)
        self.assertEqual(boot2["project"], before["project"])
        self.assertEqual(boot2["lexicon"], before["lexicon"])
        detail, _ = self.call("GET", f"/api/reports/{kept['id']}")
        self.assertEqual(detail["report"]["id"], kept["id"])
        self.expect_error("GET", f"/api/reports/{doomed['id']}", expect=404, contains="未找到")
        state = self.read_state()
        self.assertEqual([r["id"] for r in state["reports"]], [kept["id"]])
        self.assertEqual(state["project"], before["project"])
        self.assertEqual(state["lexicon"], before["lexicon"])

    def test_bulk_delete_write_failure_returns_500_and_keeps_state(self):
        """写盘失败：HTTP 500 + 中文错误；磁盘 state 原样、内存 history 也原样；随后服务恢复可用。"""
        created = [self.create_report(title=f"写盘失败 {i}")["report"] for i in range(3)]
        ids = [r["id"] for r in created]
        before = self.read_state()
        before_text = (self.data_dir / "state.json").read_text(encoding="utf-8")
        with mock.patch.object(Storage, "_save_state", side_effect=RuntimeError("模拟磁盘写入失败")):
            msg = self.expect_error(
                "POST", "/api/reports/bulk-delete", {"ids": [ids[0], ids[1]]}, expect=500
            )
        # DATA-03：通用 500 不再把内部异常文本泄漏给客户端（日志里仍完整记录）。
        self.assertNotIn("模拟磁盘写入失败", msg)
        self.assertIn("服务器内部错误", msg)
        self.assertEqual((self.data_dir / "state.json").read_text(encoding="utf-8"), before_text)
        self.assertEqual(self.read_state(), before, "写盘失败时磁盘 state 必须保持原样")
        after, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in after["reports"]], list(reversed(ids)))
        self.assertEqual(len(self.read_state()["reports"]), 3)

        # 模拟失败后服务仍能正常工作
        ok, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [ids[0]]})
        self.assertEqual(ok["deleted"], 1)
        self.assertEqual([r["id"] for r in ok["reports"]], [ids[2], ids[1]])
        self.assertEqual([r["id"] for r in self.read_state()["reports"]], [ids[2], ids[1]])

    def test_bulk_delete_malformed_json_is_400_and_leaves_state(self):
        """非 JSON / 非对象 JSON → 400（不进入删除逻辑），state 与报告不受影响。"""
        kept = self.create_report(title="坏 JSON 不删")["report"]
        before = self.read_state()
        self.expect_error(
            "POST", "/api/reports/bulk-delete",
            raw=b"{not-json", headers={"Content-Type": "application/json"},
            expect=400, contains="JSON",
        )
        self.expect_error(
            "POST", "/api/reports/bulk-delete",
            raw=b'{"ids": [1, 2', headers={"Content-Type": "application/json"},
            expect=400,
        )
        self.expect_error(
            "POST", "/api/reports/bulk-delete",
            raw=b'["x"]', headers={"Content-Type": "application/json"},
            expect=400, contains="JSON 对象",
        )
        self.assertEqual(self.read_state(), before)
        after, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in after["reports"]], [kept["id"]])

    def test_bulk_delete_cors_preflight_and_headers(self):
        """bulk-delete 的 CORS：只对同源/白名单来源回显确切 Origin；默认拒绝其它来源。"""
        created = self.create_report(title="CORS 批量删除")["report"]
        same_origin = f"http://127.0.0.1:{self.port}"
        status, hdrs, payload = self.http(
            "OPTIONS",
            "/api/reports/bulk-delete",
            headers={
                "Origin": same_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, if-match",
            },
        )
        self.assertEqual(status, 204)
        self.assertEqual(payload, b"")
        self.assertEqual(hdrs.get("access-control-allow-origin"), same_origin)
        self.assertEqual(hdrs.get("vary"), "Origin")
        methods = hdrs.get("access-control-allow-methods", "")
        for method in ("GET", "POST", "PUT", "DELETE", "OPTIONS"):
            self.assertIn(method, methods)
        allow_headers = hdrs.get("access-control-allow-headers", "")
        self.assertIn("Content-Type", allow_headers)
        self.assertIn("If-Match", allow_headers)

        data, post_hdrs = self.call(
            "POST", "/api/reports/bulk-delete", {"ids": [created["id"]]},
            headers={"Origin": same_origin},
        )
        self.assertEqual(data["deleted"], 1)
        self.assertEqual(post_hdrs.get("access-control-allow-origin"), same_origin)
        self.assertEqual(post_hdrs.get("vary"), "Origin")

        # 默认拒绝其它来源（含 localhost:5173）：预检 403，写请求 403 且无副作用、无 CORS 头。
        before = self.read_state()
        status, hdrs, _ = self.http(
            "OPTIONS",
            "/api/reports/bulk-delete",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
        )
        self.assertEqual(status, 403)
        self.assertNotIn("access-control-allow-origin", hdrs)
        status, hdrs, payload = self.http(
            "POST", "/api/reports/bulk-delete", body={"ids": [created["id"]]},
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(status, 403)
        self.assertNotIn("access-control-allow-origin", hdrs)
        self.assertEqual(json.loads(payload.decode("utf-8")).get("code"), "cross_origin_forbidden")
        self.assertEqual(self.read_state(), before, "跨源删除必须无副作用")

    def test_bulk_delete_concurrent_requests_are_serialized(self):
        """两个并发 bulk-delete 各删一条：都被处理、不丢更新、最终 history 为空（Storage 锁 + HTTP 线程化）。"""
        reports = [self.create_report(title=f"并发批量删除 {i}")["report"] for i in range(2)]
        ids = [r["id"] for r in reports]
        results: list[tuple[int, dict]] = []
        errors: list[Exception] = []

        def worker(rid: str) -> None:
            try:
                status, _hdrs, payload = self.http(
                    "POST", "/api/reports/bulk-delete", body={"ids": [rid]}
                )
                results.append((status, json.loads(payload.decode("utf-8"))))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(rid,)) for rid in ids]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual([status for status, _ in results], [200, 200])
        self.assertEqual(sorted(data["deleted"] for _, data in results), [1, 1])
        self.assertEqual(sorted(data["deletedIds"][0] for _, data in results), sorted(ids))
        for _, data in results:
            self.assertEqual(set(data.keys()), {"deleted", "deletedIds", "reports", "revision"})
        self.assertEqual(sorted(data["revision"] for _, data in results), [3, 4])
        self.assertEqual(self.read_state()["reports"], [])
        self.assertEqual(self.call("GET", "/api/reports")[0]["reports"], [])

    def test_bulk_delete_preserves_legacy_reports_readable_and_exportable(self):
        """旧格式报告与新报告共存：批量删除新报告后，旧报告仍可 list / 详情 / 导出（不被改写）。"""
        modern = self.create_report(title="现代报告")["report"]
        old = self._legacy_report_from(modern, markdown="# 二〇二五年旧版报告\n\n旧版正文。\n")
        old["id"] = "rep_legacy_1700000000000_0001"
        old["title"] = "旧版保留报告"
        state = self.read_state()
        state["reports"] = [modern, old]
        self._write_state_raw(state)
        self._restart_server()

        deleted, _ = self.call(
            "POST", "/api/reports/bulk-delete", {"ids": [modern["id"], "rep_missing"]}
        )
        self.assertEqual(deleted["deleted"], 1)
        self.assertEqual(deleted["deletedIds"], [modern["id"]])
        self.assertEqual([r["id"] for r in deleted["reports"]], [old["id"]])
        self.assertEqual(set(deleted["reports"][0].keys()), SUMMARY_KEYS)

        detail, _ = self.call("GET", f"/api/reports/{old['id']}")
        self.assertEqual(detail["report"], old)
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in listed["reports"]], [old["id"]])
        self.assertEqual(listed["reports"], deleted["reports"])

        exp_md, _ = self.call("POST", "/api/export", {"reportId": old["id"], "format": "md"})
        md_path = Path(exp_md["path"])
        self.assertEqual(md_path.read_text(encoding="utf-8"), "# 二〇二五年旧版报告\n\n旧版正文。\n")
        exp_json, _ = self.call("POST", "/api/export", {"reportId": old["id"], "format": "json"})
        self.assertEqual(json.loads(Path(exp_json["path"]).read_text(encoding="utf-8")), old)

        # 旧报告删掉后 404；state 里只剩旧报告
        again, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": [old["id"]]})
        self.assertEqual(again["deleted"], 1)
        self.assertEqual(again["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])
        self.expect_error("GET", f"/api/reports/{old['id']}", expect=404, contains="未找到")

    def test_bulk_delete_accepts_exactly_100_ids(self):
        """上限 100：恰好 100 个 id 合法；101 个（即使重复）→ 422 且不删任何东西。"""
        created = self.create_report(title="一百个 id 中一条命中")["report"]
        rid = created["id"]
        body_ids = [f"missing-{i}" for i in range(99)] + [rid]
        self.assertEqual(len(body_ids), 100)
        data, _ = self.call("POST", "/api/reports/bulk-delete", {"ids": body_ids})
        self.assertEqual(data["deleted"], 1)
        self.assertEqual(data["deletedIds"], [rid])
        self.assertEqual(data["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])

        # 101 个（同一个 id 重复）→ 仍按数量先判 422，不能删掉已存在的报告
        kept = self.create_report(title="101 个 id 不可删")["report"]
        msg = self.expect_error(
            "POST", "/api/reports/bulk-delete", {"ids": [kept["id"]] * 101}, expect=422
        )
        self.assertIn("100", msg)
        self.assertEqual([r["id"] for r in self.read_state()["reports"]], [kept["id"]])

    def test_bulk_delete_trims_ids_and_deduplicates(self):
        """id 两端空白被去掉；同一请求内重复 id 只删一次、只计一次；返回按历史顺序。"""
        a = self.create_report(title="去重 A")["report"]
        b = self.create_report(title="去重 B")["report"]
        data, _ = self.call(
            "POST", "/api/reports/bulk-delete",
            {"ids": [f"  {a['id']}  ", b["id"], a["id"], b["id"]]},
        )
        self.assertEqual(data["deleted"], 2)
        self.assertEqual(data["deletedIds"], [b["id"], a["id"]])
        self.assertEqual(data["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])

    def test_bulk_delete_on_empty_history_returns_empty_result(self):
        """空历史（全新数据）：未知 id → 200 + 空结果，且不重写 state 文件。"""
        path = self.data_dir / "state.json"
        before_text = path.read_text(encoding="utf-8")
        data, hdrs = self.call("POST", "/api/reports/bulk-delete", {"ids": ["rep_nothing_here"]})
        self.assertEqual(data, {"deleted": 0, "deletedIds": [], "reports": [], "revision": 0})
        self.assertIn("application/json", hdrs.get("content-type", ""))
        self.assertEqual(path.read_text(encoding="utf-8"), before_text, "空历史未命中不应重写 state")
        self.assertEqual(self.call("GET", "/api/reports")[0]["reports"], [])

    # -- (C) v3 项目配置（polarityRequirement / sentenceDiversity）HTTP 往返 ----

    def test_v3_project_config_roundtrip_and_persists(self):
        """自定义 v3 配置保存→state→bootstrap→重启全部一致；旧 v2 字段保持默认。"""
        payload = make_project(
            polarityRequirement={
                "character": {"enabled": True, "targets": {"positive": 50, "neutral": 10, "negative": 40}},
                "scene": {"enabled": False, "targets": {"positive": 10, "neutral": 30, "negative": 60}},
            },
            sentenceDiversity={"enabled": True, "windowSize": 8, "maxRepeat": 3},
        )
        data, _ = self.call("PUT", "/api/project", payload)
        project = data["project"]
        self.assertEqual(project["polarityRequirement"], payload["polarityRequirement"])
        self.assertEqual(project["sentenceDiversity"], payload["sentenceDiversity"])
        self.assertEqual(project["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))
        self.assertEqual(project["repetition"], dict(DEFAULT_REPETITION))
        self.assertEqual(project["title"], "雨夜来客")
        self.assertIn("updatedAt", project)
        self.assertEqual(self.read_state()["project"], project)

        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"], project)
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["project"], project)
        self.assertEqual(
            boot2["project"]["polarityRequirement"]["character"]["targets"],
            {"positive": 50, "neutral": 10, "negative": 40},
        )
        self.assertEqual(
            boot2["project"]["polarityRequirement"]["scene"],
            {"enabled": False, "targets": {"positive": 10, "neutral": 30, "negative": 60}},
        )
        self.assertEqual(
            boot2["project"]["sentenceDiversity"],
            {"enabled": True, "windowSize": 8, "maxRepeat": 3},
        )

    def test_v3_project_rejects_invalid_polarity_requirement(self):
        """polarityRequirement 的非法结构/开关/目标（越界、小数、字符串、布尔）→ 422，state 不变。"""
        before = self.read_state()
        cases = [
            ({"polarityRequirement": []}, "polarityRequirement"),
            ({"polarityRequirement": None}, "polarityRequirement"),
            ({"polarityRequirement": "x"}, "polarityRequirement"),
            ({"polarityRequirement": {"character": None}}, "character"),
            ({"polarityRequirement": {"scene": []}}, "scene"),
            ({"polarityRequirement": {"character": {"enabled": "yes"}}}, "enabled"),
            ({"polarityRequirement": {"character": {"enabled": 1}}}, "enabled"),
            ({"polarityRequirement": {"scene": {"enabled": None}}}, "enabled"),
            ({"polarityRequirement": {"scene": {"targets": []}}}, "targets"),
            ({"polarityRequirement": {"scene": {"targets": None}}}, "targets"),
            ({"polarityRequirement": {"scene": {"targets": {"positive": 101}}}}, "0–100"),
            ({"polarityRequirement": {"character": {"targets": {"negative": -1}}}}, "0–100"),
            ({"polarityRequirement": {"character": {"targets": {"neutral": 1.5}}}}, "整数"),
            ({"polarityRequirement": {"character": {"targets": {"positive": "20"}}}}, "整数"),
            ({"polarityRequirement": {"character": {"targets": {"positive": True}}}}, "整数"),
        ]
        for override, needle in cases:
            payload = make_project()
            payload.update(override)
            msg = self.expect_error("PUT", "/api/project", payload, expect=422, contains=needle)
            self.assertIn("倾向", msg)
        self.assertEqual(self.read_state(), before, "非法请求不得改动 state")

    def test_v3_project_rejects_invalid_sentence_diversity(self):
        """sentenceDiversity 非法结构/窗口/重复上限 → 422，state 不变。

        v4 起 maxRepeat 大于等于窗口不再 422：夹紧为 windowSize-1（见下方附加断言）。
        """
        before = self.read_state()
        cases = [
            ({"sentenceDiversity": []}, "sentenceDiversity"),
            ({"sentenceDiversity": None}, "sentenceDiversity"),
            ({"sentenceDiversity": "x"}, "sentenceDiversity"),
            ({"sentenceDiversity": {"enabled": 1}}, "enabled"),
            ({"sentenceDiversity": {"enabled": "yes"}}, "enabled"),
            ({"sentenceDiversity": {"windowSize": 2}}, "3–20"),
            ({"sentenceDiversity": {"windowSize": 21}}, "3–20"),
            ({"sentenceDiversity": {"windowSize": 5.5}}, "整数"),
            ({"sentenceDiversity": {"windowSize": "5"}}, "整数"),
            ({"sentenceDiversity": {"windowSize": True}}, "整数"),
            ({"sentenceDiversity": {"maxRepeat": 0}}, "1–10"),
            ({"sentenceDiversity": {"maxRepeat": 11}}, "1–10"),
            ({"sentenceDiversity": {"maxRepeat": 2.5}}, "整数"),
            ({"sentenceDiversity": {"maxRepeat": "2"}}, "整数"),
            ({"sentenceDiversity": {"maxRepeat": True}}, "整数"),
        ]
        for override, needle in cases:
            payload = make_project()
            payload.update(override)
            msg = self.expect_error("PUT", "/api/project", payload, expect=422, contains=needle)
            self.assertIn("句式多样性", msg)
        self.assertEqual(self.read_state(), before, "非法请求不得改动 state")
        # v4：旧数据里的 maxRepeat ≥ windowSize 不再拒绝，而是夹紧后接受（4/10 → 4/3）
        payload = make_project(sentenceDiversity={"windowSize": 4, "maxRepeat": 10})
        data, _ = self.call("PUT", "/api/project", payload)
        self.assertEqual(
            data["project"]["sentenceDiversity"], {"enabled": True, "windowSize": 4, "maxRepeat": 3}
        )

    def test_v3_project_defaults_partial_config_and_normalization(self):
        """缺省补默认、部分字段回落默认、目标最大余数归一（0→34/33/33）、整数 float 接受。"""
        # 1) 旧 v2 payload（没有 v3 新字段）→ 自动补默认，旧字段保持不变
        plain = make_project()
        data, _ = self.call("PUT", "/api/project", plain)
        saved = data["project"]
        self.assertEqual(saved["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(saved["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertEqual(saved["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))
        self.assertEqual(saved["repetition"], dict(DEFAULT_REPETITION))
        self.assertEqual(saved["title"], plain["title"])
        self.assertEqual(saved["article"], plain["article"])
        self.assertEqual(saved["rules"], plain["rules"])

        # 2) 只给部分字段：缺桶回落默认后再归一；缺 enabled → true
        payload = make_project(
            polarityRequirement={"scene": {"targets": {"positive": 50}}},
            sentenceDiversity={"maxRepeat": 1},
        )
        data, _ = self.call("PUT", "/api/project", payload)
        saved = data["project"]
        self.assertEqual(
            saved["polarityRequirement"]["character"],
            {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
        )
        self.assertEqual(
            saved["polarityRequirement"]["scene"],
            {"enabled": True, "targets": {"positive": 39, "neutral": 15, "negative": 46}},
        )
        self.assertEqual(saved["sentenceDiversity"], {"enabled": True, "windowSize": 5, "maxRepeat": 1})

        # 3) 合计为 0 → 34/33/33；未知键忽略；enabled False 保留
        payload = make_project(
            polarityRequirement={
                "character": {"enabled": False, "targets": {"positive": 0, "neutral": 0, "negative": 0}},
                "scene": {"targets": {"positive": 20, "neutral": 20, "negative": 20, "extra": 99}},
            }
        )
        data, _ = self.call("PUT", "/api/project", payload)
        saved = data["project"]
        self.assertEqual(
            saved["polarityRequirement"]["character"],
            {"enabled": False, "targets": {"positive": 34, "neutral": 33, "negative": 33}},
        )
        self.assertEqual(
            saved["polarityRequirement"]["scene"],
            {"enabled": True, "targets": {"positive": 34, "neutral": 33, "negative": 33}},
        )
        self.assertNotIn("extra", saved["polarityRequirement"]["scene"]["targets"])

        # 4) 最大余数归一：10/10/10 → 34/33/33（余数并列按 positive → neutral → negative 顺序）
        payload = make_project(
            polarityRequirement={"character": {"targets": {"positive": 10, "neutral": 10, "negative": 10}}}
        )
        data, _ = self.call("PUT", "/api/project", payload)
        self.assertEqual(
            data["project"]["polarityRequirement"]["character"]["targets"],
            {"positive": 34, "neutral": 33, "negative": 33},
        )

        # 5) 整数 float 可接受且落为 int；enabled 缺省 → true；v4 夹紧 maxRepeat ≤ windowSize-1（10 → 9）
        payload = make_project(sentenceDiversity={"windowSize": 10.0, "maxRepeat": 10.0})
        data, _ = self.call("PUT", "/api/project", payload)
        self.assertEqual(
            data["project"]["sentenceDiversity"],
            {"enabled": True, "windowSize": 10, "maxRepeat": 9},
        )
        self.assertIsInstance(data["project"]["sentenceDiversity"]["windowSize"], int)
        self.assertEqual(self.read_state()["project"], data["project"])

    def test_v3_disabled_checks_reflected_in_report(self):
        """禁用角色/场景倾向与句式多样性：报告仍含统计结构、状态 pass、不参与扣分；languageChecks 为 6 项。"""
        project = make_project(
            polarityRequirement={"character": {"enabled": False}, "scene": {"enabled": False}},
            sentenceDiversity={"enabled": False},
        )
        report = self.create_report(project)["report"]
        self.assertEqual(report["meta"]["version"], ENGINE_VERSION)
        polarity = report["polarityCheck"]
        self.assertIs(polarity["enabled"], False)
        self.assertIs(polarity["characterEnabled"], False)
        self.assertIs(polarity["sceneEnabled"], False)
        self.assertEqual(polarity["status"], "pass")
        self.assertGreaterEqual(len(polarity["characters"]), 1)
        for row in polarity["characters"]:
            self.assertIs(row["enabled"], False)
            self.assertEqual(row["status"], "pass")
            self.assertEqual(row["target"], {"positive": 35, "neutral": 20, "negative": 45})
            self.assertEqual(set(row["actual"].keys()), {"positive", "neutral", "negative"})
        self.assertGreaterEqual(len(polarity["scenes"]), 1)
        for row in polarity["scenes"]:
            self.assertIs(row["enabled"], False)
            self.assertEqual(row["status"], "pass")
            self.assertEqual(row["target"], {"positive": 20, "neutral": 20, "negative": 60})

        diversity = report["sentenceDiversity"]
        self.assertIs(diversity["enabled"], False)
        self.assertEqual(diversity["status"], "pass")
        self.assertEqual(diversity["violations"], [])
        self.assertEqual(diversity["windowSize"], 5)
        self.assertEqual(diversity["maxRepeat"], 2)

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
        by_key = {c["key"]: c for c in checks}
        self.assertIs(by_key["polarity"]["enabled"], False)
        self.assertEqual(by_key["polarity"]["status"], "pass")
        self.assertIs(by_key["sentence_diversity"]["enabled"], False)
        self.assertEqual(by_key["sentence_diversity"]["status"], "pass")
        self.assertIs(by_key["sentiment_share"]["enabled"], True)

        # 默认配置下两项检查处于启用状态（并给出真实结论）
        enabled = self.create_report()["report"]
        self.assertEqual(enabled["meta"]["version"], ENGINE_VERSION)
        self.assertIs(enabled["polarityCheck"]["enabled"], True)
        self.assertIs(enabled["sentenceDiversity"]["enabled"], True)
        self.assertIn(enabled["polarityCheck"]["status"], ("pass", "warn", "fail"))
        self.assertIn(enabled["sentenceDiversity"]["status"], ("pass", "warn", "fail"))
        enabled_checks = {c["key"]: c for c in enabled["languageChecks"]}
        self.assertIs(enabled_checks["polarity"]["enabled"], True)
        self.assertIs(enabled_checks["sentence_diversity"]["enabled"], True)


    # ======================================================================
    # 14. v4 HTTP 集成：逐角色倾向字段、v3→v4 项目/词库迁移、/api/check 贯通
    # ======================================================================

    @staticmethod
    def _as_v3_report(report: dict) -> dict:
        """把 v4 报告降为 v3 形态（去掉句首锚点与句式多样性 v4 新字段），模拟迁移前的旧报告。"""
        old = json.loads(json.dumps(report, ensure_ascii=False))
        div = old["sentenceDiversity"]
        for key in (
            "patternViolations",
            "openingViolations",
            "openingStats",
            "totalParagraphs",
            "personOpeningCount",
        ):
            div.pop(key, None)
        for violation in div.get("violations", []):
            for key in ("kind", "anchor", "anchorLabel", "paragraphIndexes"):
                violation.pop(key, None)
        for line in div.get("lines", []):
            for key in ("openingAnchor", "openingLabel", "openingWord"):
                line.pop(key, None)
        return old

    @staticmethod
    def _v4_user_project_payload() -> dict:
        """用户式 v3 项目：4 个角色（无 v4 字段）、组 40/35/25 且关闭、场景 30/15/55、多样性 3/3。"""
        return make_project(
            title="示例稿",
            characters=[{"name": "阿岚"}, {"name": "阿禾"}, {"name": "小满"}, {"name": "阿青"}],
            polarityRequirement={
                "character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
                "scene": {"enabled": True, "targets": {"positive": 30, "neutral": 15, "negative": 55}},
            },
            sentenceDiversity={"enabled": True, "windowSize": 3, "maxRepeat": 3},
        )

    def test_v4_user_like_v3_state_migrates_project_and_keeps_reports(self):
        """用户式 v3 state（4 角色无 v4 字段、组开关关闭 40/35/25、多样性 3/3）：加载即迁移并落盘、幂等、旧报告不动。"""
        payload = self._v4_user_project_payload()
        put, _ = self.call("PUT", "/api/project", payload)
        self.assertEqual(
            put["project"]["sentenceDiversity"],
            {"enabled": True, "windowSize": 3, "maxRepeat": 2},
            "PUT 即把 3/3 夹紧为 3/2",
        )
        self.assertIs(put["project"]["polarityRequirement"]["character"]["enabled"], False, "PUT 不套 state 迁移")

        created, _ = self.call("POST", "/api/check", {"project": put["project"]})
        old_report = self._as_v3_report(created["report"])

        # 把 state 改回「v3 形态」：字符只有 id/name、组开关关闭、多样性 3/3、旧 marker、仅一份旧报告
        state = self.read_state()
        state["project"]["characters"] = [
            {"id": char["id"], "name": char["name"]} for char in state["project"]["characters"]
        ]
        state["project"]["polarityRequirement"]["character"]["enabled"] = False
        state["project"]["sentenceDiversity"] = {"enabled": True, "windowSize": 3, "maxRepeat": 3}
        state["lexiconSeedVersion"] = "3.0.0"
        state["reports"] = [old_report]
        self._write_state_raw(state)
        self._restart_server()

        boot, _ = self.call("GET", "/api/bootstrap")
        project = boot["project"]
        self.assertEqual([c["name"] for c in project["characters"]], ["阿岚", "阿禾", "小满", "阿青"])
        for char in project["characters"]:
            self.assertEqual(set(char), {"id", "name", "polarityEnabled", "polarityTargets"})
            self.assertIs(char["polarityEnabled"], True, "旧角色迁移后全部启用")
            self.assertEqual(
                char["polarityTargets"],
                {"positive": 40, "neutral": 35, "negative": 25},
                "旧角色的逐角色目标 = 旧组 targets",
            )
        self.assertEqual(
            project["polarityRequirement"]["character"],
            {"enabled": True, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
            "旧组开关迁移后置 true；组 targets 保留",
        )
        self.assertEqual(
            project["polarityRequirement"]["scene"],
            {"enabled": True, "targets": {"positive": 30, "neutral": 15, "negative": 55}},
            "场景组原样保留",
        )
        self.assertEqual(project["sentenceDiversity"], {"enabled": True, "windowSize": 3, "maxRepeat": 2}, "3/3→3/2")

        saved = self.read_state()
        self.assertEqual(saved["project"], project, "迁移结果应立即落盘")
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(saved["reports"], [old_report], "旧报告原样保留")

        # 幂等：再次重启不得重复迁移、state 不变
        before = self.read_state()
        self._restart_server()
        boot_again, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot_again["project"], project)
        self.assertEqual(
            boot_again["reports"], [storage_module.summarize_report(old_report)], "旧报告 summary 原样保留"
        )
        self.assertEqual(self.read_state(), before, "第二次加载不再改动 state")

        # 旧报告：列表 / 详情 / 导出均不变
        listed, _ = self.call("GET", "/api/reports")
        self.assertEqual([r["id"] for r in listed["reports"]], [old_report["id"]])
        detail, _ = self.call("GET", f"/api/reports/{old_report['id']}")
        self.assertEqual(detail["report"], old_report)
        md, _ = self.call("POST", "/api/export", {"reportId": old_report["id"], "format": "md"})
        expected_md = old_report["markdown"]
        if not expected_md.endswith("\n"):
            expected_md += "\n"
        self.assertEqual(Path(md["path"]).read_text(encoding="utf-8"), expected_md)
        js, _ = self.call("POST", "/api/export", {"reportId": old_report["id"], "format": "json"})
        self.assertEqual(json.loads(Path(js["path"]).read_text(encoding="utf-8")), old_report)

        # /api/check 贯通：迁移后的项目按逐角色 40/35/25 与 3/2 审校
        checked, _ = self.call("POST", "/api/check", {"project": project})
        report = checked["report"]
        pol = report["polarityCheck"]
        self.assertIs(pol["enabled"], True)
        self.assertIs(pol["characterEnabled"], True)
        self.assertEqual([r["name"] for r in pol["characters"]], ["阿岚", "阿禾", "小满", "阿青"])
        for row in pol["characters"]:
            self.assertIs(row["enabled"], True)
            self.assertEqual(row["target"], {"positive": 40, "neutral": 35, "negative": 25})
        div = report["sentenceDiversity"]
        self.assertEqual((div["windowSize"], div["maxRepeat"]), (3, 2))
        self.assertEqual(div["maxRepeat"], min(div["maxRepeat"], div["windowSize"] - 1))
        for violation in div["violations"]:
            self.assertEqual(violation["windowSize"], 3)
            self.assertEqual(violation["limit"], 2)
        self.assertEqual(report["meta"]["version"], ENGINE_VERSION)
        latest = self.read_state()["reports"]
        self.assertEqual([r["id"] for r in latest], [report["id"], old_report["id"]])
        again, _ = self.call("GET", f"/api/reports/{old_report['id']}")
        self.assertEqual(again["report"], old_report, "新审校不改写旧报告")

    def test_v4_v4_shaped_state_with_old_diversity_is_clamped_and_persisted(self):
        """角色已是 v4 形态、但 state 里句式多样性仍是 3/3：读取时夹紧为 3/2 并落盘（幂等）。"""
        payload = make_project(
            characters=[{"name": "甲"}, {"name": "乙"}],
            polarityRequirement={
                "character": {"enabled": True, "targets": {"positive": 40, "neutral": 35, "negative": 25}}
            },
            sentenceDiversity={"enabled": True, "windowSize": 3, "maxRepeat": 2},
        )
        put, _ = self.call("PUT", "/api/project", payload)
        self.assertEqual(put["project"]["sentenceDiversity"]["maxRepeat"], 2)
        state = self.read_state()
        for char in state["project"]["characters"]:
            self.assertIn("polarityEnabled", char, "PUT 后的角色已是 v4 形态")
            self.assertIn("polarityTargets", char)
        self.assertEqual(state["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

        state["project"]["sentenceDiversity"] = {"enabled": True, "windowSize": 3, "maxRepeat": 3}
        self._write_state_raw(state)
        self._restart_server()

        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(
            boot["project"]["sentenceDiversity"],
            {"enabled": True, "windowSize": 3, "maxRepeat": 2},
            "角色已 v4 形态时，3/3 依然夹紧为 3/2",
        )
        self.assertEqual([c["name"] for c in boot["project"]["characters"]], ["甲", "乙"])
        for char in boot["project"]["characters"]:
            self.assertIs(char["polarityEnabled"], True)
            self.assertEqual(char["polarityTargets"], {"positive": 40, "neutral": 35, "negative": 25})
        saved = self.read_state()
        self.assertEqual(saved["project"], boot["project"], "仅句式多样性夹紧也要把结果落盘")
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

        before = self.read_state()
        self._restart_server()
        boot_again, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot_again["project"], boot["project"])
        self.assertEqual(self.read_state(), before, "第二次加载不再改写 state")

    def test_v4_put_old_payload_fills_character_defaults_without_migration(self):
        """PUT 旧 v3 payload（角色无 v4 字段）：200 补齐逐角色默认；不做 state 迁移（不强制组开、不覆盖显式值）。"""
        payload = make_project(
            characters=[{"name": "甲"}, {"name": "乙"}],
            polarityRequirement={"character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}}},
            sentenceDiversity={"enabled": True, "windowSize": 3, "maxRepeat": 3},
        )
        data, _ = self.call("PUT", "/api/project", payload)
        saved = data["project"]
        self.assertIs(
            saved["polarityRequirement"]["character"]["enabled"],
            False,
            "PUT 旧 payload 不套用 state 迁移，不强制组级开关",
        )
        self.assertEqual(
            saved["polarityRequirement"]["character"]["targets"],
            {"positive": 40, "neutral": 35, "negative": 25},
        )
        self.assertEqual(saved["polarityRequirement"]["scene"], DEFAULT_POLARITY_REQUIREMENT["scene"])
        self.assertEqual(saved["sentenceDiversity"], {"enabled": True, "windowSize": 3, "maxRepeat": 2})
        for char in saved["characters"]:
            self.assertIs(char["polarityEnabled"], True)
            self.assertEqual(char["polarityTargets"], {"positive": 40, "neutral": 35, "negative": 25})
        self.assertEqual(self.read_state()["project"], saved)

        # 最旧的 payload：连 polarityRequirement / sentenceDiversity 都没有 → 逐角色默认 35/20/45
        minimal = make_project(characters=[{"name": "甲"}])
        minimal.pop("polarityRequirement", None)
        minimal.pop("sentenceDiversity", None)
        data2, _ = self.call("PUT", "/api/project", minimal)
        chars = data2["project"]["characters"]
        self.assertEqual(
            [(c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in chars],
            [("甲", True, {"positive": 35, "neutral": 20, "negative": 45})],
        )
        self.assertEqual(data2["project"]["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)

    def test_v4_put_per_character_fields_roundtrip_and_normalization(self):
        """逐角色字段：显式关闭/目标保留并归一（1/1/1→34/33/33、0/0/0→34/33/33），缺省角色继承组目标，PUT 幂等。"""
        payload = make_project(
            characters=[
                {"name": "甲", "polarityEnabled": False, "polarityTargets": {"positive": 1, "neutral": 1, "negative": 1}},
                {"name": "乙", "polarityTargets": {"positive": 60, "neutral": 20, "negative": 20}},
                {"name": "丙", "polarityEnabled": True, "polarityTargets": {"positive": 0, "neutral": 0, "negative": 0}},
                {"name": "丁"},
            ],
            polarityRequirement={"character": {"enabled": True, "targets": {"positive": 40, "neutral": 35, "negative": 25}}},
        )
        data, _ = self.call("PUT", "/api/project", payload)
        saved = data["project"]
        by_name = {c["name"]: c for c in saved["characters"]}
        self.assertEqual([c["name"] for c in saved["characters"]], ["甲", "乙", "丙", "丁"], "角色顺序保持")
        self.assertEqual(
            (by_name["甲"]["polarityEnabled"], by_name["甲"]["polarityTargets"]),
            (False, {"positive": 34, "neutral": 33, "negative": 33}),
        )
        self.assertEqual(
            (by_name["乙"]["polarityEnabled"], by_name["乙"]["polarityTargets"]),
            (True, {"positive": 60, "neutral": 20, "negative": 20}),
        )
        self.assertEqual(
            (by_name["丙"]["polarityEnabled"], by_name["丙"]["polarityTargets"]),
            (True, {"positive": 34, "neutral": 33, "negative": 33}),
        )
        self.assertEqual(
            (by_name["丁"]["polarityEnabled"], by_name["丁"]["polarityTargets"]),
            (True, {"positive": 40, "neutral": 35, "negative": 25}),
        )
        self.assertEqual(self.read_state()["project"], saved)

        # 幂等：把响应再次 PUT 回去，除 updatedAt（每次 PUT 刷新）外结果完全一致；
        # bootstrap 与重启后仍一致。
        without_time = lambda project: {k: v for k, v in project.items() if k != "updatedAt"}  # noqa: E731
        again, _ = self.call("PUT", "/api/project", saved)
        self.assertEqual(without_time(again["project"]), without_time(saved))
        self.assertRegex(again["project"]["updatedAt"], r"[+-]\d{2}:\d{2}$")
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["project"], again["project"])
        self._restart_server()
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["project"], again["project"])

    def test_v4_put_character_field_validation_rejects_with_422(self):
        """逐角色字段非法（开关类型 / 目标非对象 / 缺桶 / 越界 / 非整数 / 字符串）→ 422，state 不变。"""
        good = make_project(characters=[{"name": "甲"}])
        self.call("PUT", "/api/project", good)
        before = self.read_state()
        bad_chars = [
            [{"name": "甲", "polarityEnabled": "yes"}],
            [{"name": "甲", "polarityEnabled": 1}],
            [{"name": "甲", "polarityEnabled": None}],
            [{"name": "甲", "polarityTargets": [40, 35, 25]}],
            [{"name": "甲", "polarityTargets": None}],
            [{"name": "甲", "polarityTargets": {"positive": 40, "neutral": 35}}],
            [{"name": "甲", "polarityTargets": {"positive": 40, "neutral": 35, "negative": None}}],
            [{"name": "甲", "polarityTargets": {"positive": -1, "neutral": 35, "negative": 66}}],
            [{"name": "甲", "polarityTargets": {"positive": 40, "neutral": 35, "negative": 101}}],
            [{"name": "甲", "polarityTargets": {"positive": 40.5, "neutral": 35, "negative": 24.5}}],
            [{"name": "甲", "polarityTargets": {"positive": "40", "neutral": 35, "negative": 25}}],
            [{"name": "甲", "polarityTargets": {"positive": True, "neutral": 35, "negative": 25}}],
        ]
        for chars in bad_chars:
            with self.subTest(chars=chars):
                payload = make_project(characters=chars)
                message = self.expect_error("PUT", "/api/project", payload, expect=422)
                self.assertIn("角色", message)
                self.assertEqual(self.read_state(), before, "422 不得改动 state")
        # 非法时连其他字段也不应被写入
        payload = make_project(title="不应写入", characters=[{"name": "甲", "polarityEnabled": "yes"}])
        self.expect_error("PUT", "/api/project", payload, expect=422)
        self.assertEqual(self.read_state(), before)

    def test_v4_check_reflects_per_character_enable_and_targets(self):
        """/api/check：逐角色关闭仍统计但 pass；整体只按启用角色+场景判定；组级开关是总闸（全部未启用）。"""
        payload = make_project(
            characters=[
                {"name": "林晚", "polarityEnabled": True, "polarityTargets": {"positive": 40, "neutral": 35, "negative": 25}},
                {"name": "陈默", "polarityEnabled": False, "polarityTargets": {"positive": 20, "neutral": 20, "negative": 60}},
            ],
            polarityRequirement={"character": {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}}},
        )
        data, _ = self.call("POST", "/api/check", {"project": payload})
        report = data["report"]
        pol = report["polarityCheck"]
        self.assertIs(pol["enabled"], True)
        self.assertIs(pol["characterEnabled"], True)
        self.assertEqual([r["name"] for r in pol["characters"]], ["林晚", "陈默"])
        first, second = pol["characters"]
        self.assertIs(first["enabled"], True)
        self.assertEqual(first["target"], {"positive": 40, "neutral": 35, "negative": 25})
        self.assertIn(first["status"], ("pass", "warn", "fail"))
        self.assertIs(second["enabled"], False)
        self.assertEqual(second["status"], "pass", "关闭的角色不参与判定 → pass")
        self.assertEqual(second["target"], {"positive": 20, "neutral": 20, "negative": 60}, "仍保留逐角色目标")
        self.assertGreater(second["totalHits"], 0, "关闭的角色仍保留统计")
        self.assertIn("启用 1", pol["detail"])
        self.assertIn("未启用 1", pol["detail"])
        # 返回的 project 已补齐 v4 字段，并随报告落盘
        chars = data["project"]["characters"]
        self.assertEqual(chars[0]["polarityEnabled"], True)
        self.assertEqual(chars[0]["polarityTargets"], {"positive": 40, "neutral": 35, "negative": 25})
        self.assertEqual(chars[1]["polarityEnabled"], False)
        self.assertEqual(chars[1]["polarityTargets"], {"positive": 20, "neutral": 20, "negative": 60})
        saved = self.read_state()
        self.assertEqual(saved["reports"][0]["id"], report["id"])
        self.assertEqual(saved["project"]["characters"], chars)

        # 组级开关关闭 → 组内全部角色未启用（逐角色 enabled 保留，但有效启用=False）
        payload["polarityRequirement"]["character"]["enabled"] = False
        data2, _ = self.call("POST", "/api/check", {"project": payload})
        pol2 = data2["report"]["polarityCheck"]
        self.assertIs(pol2["enabled"], True, "场景组仍启用 → 整体 enabled 为 true")
        self.assertIs(pol2["characterEnabled"], False, "组级开关关闭 → 没有任何角色有效启用")
        self.assertIn("组级开关关闭", pol2["detail"])
        for row in pol2["characters"]:
            self.assertIs(row["enabled"], False)
            self.assertEqual(row["status"], "pass")
            self.assertGreater(row["totalHits"], 0, "组级开关关闭仍保留统计")
        self.assertEqual(pol2["characters"][0]["target"], {"positive": 40, "neutral": 35, "negative": 25})
        self.assertEqual(pol2["characters"][1]["target"], {"positive": 20, "neutral": 20, "negative": 60})

    def test_v4_check_old_payload_gets_defaults_and_new_report_shape(self):
        """旧 v3 payload POST /api/check：200 补齐逐角色默认（不强制组开），报告含逐角色 targets 与句首锚点新字段。"""
        legacy = make_project(characters=[{"name": "林晚"}, {"name": "陈默"}])
        legacy["polarityRequirement"] = {
            "character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
            "scene": {"enabled": True, "targets": {"positive": 30, "neutral": 15, "negative": 55}},
        }
        legacy["sentenceDiversity"] = {"enabled": True, "windowSize": 3, "maxRepeat": 3}
        self.assertNotIn("polarityEnabled", legacy["characters"][0])

        data, _ = self.call("POST", "/api/check", {"project": legacy})
        project = data["project"]
        for char in project["characters"]:
            self.assertIs(char["polarityEnabled"], True)
            self.assertEqual(char["polarityTargets"], {"positive": 40, "neutral": 35, "negative": 25})
        self.assertIs(
            project["polarityRequirement"]["character"]["enabled"],
            False,
            "POST /api/check 的缺省补齐不套用 state 迁移（旧组开关保留）",
        )
        self.assertEqual(project["sentenceDiversity"], {"enabled": True, "windowSize": 3, "maxRepeat": 2})

        report = data["report"]
        pol = report["polarityCheck"]
        self.assertIs(pol["enabled"], True)
        self.assertIs(pol["characterEnabled"], False, "组级开关关闭 → 全部角色未启用")
        for row in pol["characters"]:
            self.assertEqual(row["target"], {"positive": 40, "neutral": 35, "negative": 25})
            self.assertIs(row["enabled"], False)
            self.assertEqual(row["status"], "pass")
        div = report["sentenceDiversity"]
        self.assertEqual((div["windowSize"], div["maxRepeat"]), (3, 2))
        for key in ("patternViolations", "openingViolations", "openingStats", "totalParagraphs", "personOpeningCount"):
            self.assertIn(key, div)
        self.assertEqual([s["key"] for s in div["openingStats"]], ["character", "pronoun", "quoted", "other"])
        self.assertEqual(sum(s["count"] for s in div["openingStats"]), div["totalParagraphs"])
        self.assertTrue(div["violations"], "SAMPLE_ARTICLE 在 3 段窗口下应检出违规")
        for violation in div["violations"]:
            self.assertIn(violation["kind"], ("pattern", "opening"))
            self.assertEqual(violation["windowSize"], 3)
        self.assertEqual(div["openingViolations"], [v for v in div["violations"] if v["kind"] == "opening"])
        self.assertEqual(div["patternViolations"], [v for v in div["violations"] if v["kind"] == "pattern"])
        self.assertTrue(div["openingViolations"], "SAMPLE_ARTICLE 应有句首锚点违规")
        for violation in div["openingViolations"]:
            self.assertEqual(violation["anchor"], "person")
            self.assertEqual(violation["anchorLabel"], "人物/代词开头")
            self.assertEqual(violation["limit"], 2)
            self.assertIn("段", violation["detail"])
            self.assertEqual(violation["lineIndexes"], violation["paragraphIndexes"])
        self.assertEqual(report["meta"]["version"], ENGINE_VERSION)
        self.assertEqual(self.read_state()["reports"][0]["id"], report["id"])

    def test_v4_lexicon_marker_3_0_migrates_keeping_custom_and_old_words(self):
        """v3 marker（3.0.0）：补齐 v4 新词、保留全部旧词与自拟（含与新增 seed 同词的自拟），幂等、可 reset。"""
        seed = validate_lexicon(samples.default_lexicon())
        self.assertGreaterEqual(
            tuple(int(part) for part in DEFAULT_LEXICON_VERSION.split(".")), (4, 3)
        )
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["lexicon"], seed, "全新 state 的词库应是规范化后的 v4 seed")
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

        report = self.create_report(title="词库迁移前报告")["report"]
        state = self.read_state()
        full = state["lexicon"]
        self.assertEqual(full, seed)
        missing = full[-10:]
        old_seed = full[:-10]
        custom_emotion = dict(old_seed[0], id="v3_custom_emotion", word="旧版自拟情绪", builtin=False, note="v3 自拟")
        custom_action = dict(old_seed[1], id="v3_custom_action", word="旧版自拟动作", builtin=False)
        collision = dict(missing[0], id="v3_custom_collision", builtin=False, note="与 v4 新词同词的自拟")
        state["lexicon"] = old_seed + [custom_emotion, custom_action, collision]
        state["lexiconSeedVersion"] = "3.0.0"
        state["reports"] = [report]
        self._write_state_raw(state)
        self._restart_server()

        boot2, _ = self.call("GET", "/api/bootstrap")
        merged = boot2["lexicon"]
        seed_by_id = {e["id"]: e for e in seed}
        self.assertEqual(len(merged), len(seed) + 2, "1962 旧词 + 3 自拟 + 9 新词 = seed+2（同词自拟顶替 1 条新 seed）")
        by_id = {e["id"]: e for e in merged}
        self.assertEqual(len(by_id), len(merged), "迁移结果不应有重复 id")
        for cid in ("v3_custom_emotion", "v3_custom_action", "v3_custom_collision"):
            self.assertIn(cid, by_id)
            self.assertIs(by_id[cid]["builtin"], False)
        self.assertNotIn(missing[0]["id"], by_id, "与自拟同词的新增 seed 应让位给自拟")
        self.assertEqual(by_id["v3_custom_collision"]["word"], missing[0]["word"])
        self.assertEqual(by_id["v3_custom_emotion"]["note"], "v3 自拟")
        for entry in merged:
            if entry["id"].startswith("v3_custom_"):
                continue
            self.assertEqual(entry, seed_by_id[entry["id"]], "其余旧词应与 v4 seed 同词条完全一致")
        self.assertEqual(validate_lexicon(merged), merged)

        saved = self.read_state()
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(saved["lexicon"], merged)
        self.assertEqual(saved["reports"], [report], "词库迁移不改旧报告")

        # 幂等：再重启一次 state 不变
        before = self.read_state()
        self._restart_server()
        boot3, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot3["lexicon"], merged)
        self.assertEqual(self.read_state(), before)

        # 迁移只做一次：marker 已是当前版本（4.3.0），删掉一条内置词后重启不会补回
        state2 = self.read_state()
        state2["lexicon"] = [e for e in state2["lexicon"] if e["id"] != seed[0]["id"]]
        self._write_state_raw(state2)
        self._restart_server()
        boot4, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(len(boot4["lexicon"]), len(merged) - 1)
        self.assertNotIn(seed[0]["id"], {e["id"] for e in boot4["lexicon"]})

        # reset → 回到完整 v4 seed（自拟清空），报告保留
        reset, _ = self.call("POST", "/api/lexicon/reset")
        self.assertEqual(reset["lexicon"], seed)
        after = self.read_state()
        self.assertEqual(after["lexicon"], seed)
        self.assertEqual(after["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertEqual(after["reports"], [report], "reset 不应动历史")


# ==========================================================================
# 13. v3 词库严格校验（纯单测，不启 HTTP）：7 库 / 5 级极性 / 8 类词性（内置 7 类）/ 新标签 / 语境 / 上限
# ==========================================================================


class V3LexiconValidationTests(unittest.TestCase):
    """``validate_lexicon`` 的严格 v3 校验：正例、反例、消息、幂等。"""

    maxDiff = None

    def assertLexError(self, entries, contains=None):
        with self.assertRaises(ValidationError) as ctx:
            validate_lexicon(entries)
        message = str(ctx.exception)
        self.assertEqual(ctx.exception.status, 400)
        self.assertTrue(has_cjk(message), f"错误提示应为中文：{message!r}")
        if contains is not None:
            self.assertIn(contains, message)
        return message

    def test_v3_lexicon_accepts_all_seven_categories(self):
        entries = [make_lex_entry(f"示例{i}", cat) for i, cat in enumerate(CATEGORIES)]
        validated = validate_lexicon(entries)
        self.assertEqual([e["category"] for e in validated], list(CATEGORIES))
        self.assertEqual(len(validated), 7)
        for entry in validated:
            self.assertEqual(entry["category"] in POLARITY_CATEGORIES, entry["polarity"] is not None)
            self.assertIn(entry["wordClass"], WORD_CLASSES)
            self.assertIs(entry["contextSensitive"], False)
            self.assertIsNone(entry["contextPositive"])
            self.assertIsNone(entry["contextNegative"])
            self.assertIsNone(entry["speechAct"])
            self.assertIs(entry["builtin"], False)
            self.assertNotIn("compositeAction", entry)
            self.assertNotIn("note", entry)
        self.assertEqual(validate_lexicon(validated), validated, "校验结果应幂等")
        self.assertEqual(validate_lexicon([]), [], "空词库是合法的（reset 后可 PUT 空）")

    def test_v3_lexicon_does_not_mutate_input(self):
        entries = [
            make_lex_entry(
                "低语风",
                "expression",
                contextSensitive=True,
                contextPositive=" 她低声道。 ",
                contextNegative="他低吼一声。",
                note="  备注  ",
                speechAct="感叹",
                compositeAction=False,
            )
        ]
        before = json.loads(json.dumps(entries, ensure_ascii=False))
        validated = validate_lexicon(entries)
        self.assertEqual(entries, before, "validate_lexicon 不应修改调用方入参")
        self.assertIsNot(validated[0], entries[0])
        self.assertEqual(validated[0]["contextPositive"], "她低声道。", "语境例句应 strip")
        self.assertEqual(validated[0]["note"], "备注")
        self.assertEqual(validated[0]["speechAct"], "感叹")
        self.assertNotIn("compositeAction", validated[0], "compositeAction=false 不输出该键")

    def test_v3_lexicon_accepts_every_tag_enum_value(self):
        entries = []
        for field, values in TAG_ENUMS.items():
            category = next(cat for cat, f in TAG_FIELDS.items() if f == field)
            for value in values:
                entries.append(make_lex_entry(f"枚举{category}{value}", category, **{field: value}))
        entries.append(make_lex_entry("复合动作", "action", compositeAction=True))
        entries.extend(make_lex_entry(f"言语{act}", "action", speechAct=act) for act in SPEECH_ACTS)
        validated = validate_lexicon(entries)
        self.assertEqual(len(validated), len(entries))
        by_word = {e["word"]: e for e in validated}
        for field, values in TAG_ENUMS.items():
            category = next(cat for cat, f in TAG_FIELDS.items() if f == field)
            for value in values:
                self.assertEqual(by_word[f"枚举{category}{value}"][field], value)
        self.assertIs(by_word["复合动作"]["compositeAction"], True)
        self.assertEqual([by_word[f"言语{act}"]["speechAct"] for act in SPEECH_ACTS], list(SPEECH_ACTS))
        self.assertEqual(len(TAG_ENUMS["bodyPart"]), 7, "动作库 7 个身体部位（全身→躯干 + composite）")
        self.assertEqual(len(TAG_ENUMS["sceneKind"]), 6, "场景库 6 类")
        self.assertEqual(len(TAG_ENUMS["emotionTag"]), 25, "情感库 25 个标签（含 矛盾/纠结，不含旧 复杂）")

    def test_v3_lexicon_category_validation(self):
        self.assertLexError("不是数组", "数组")
        self.assertLexError(["不是对象"], "对象")
        self.assertLexError([None], "对象")
        missing = make_lex_entry("无分类", "emotion")
        missing.pop("category")
        self.assertLexError([missing], "分类")
        self.assertLexError([dict(make_lex_entry("未知类", "emotion"), category="metaphor")], "分类")
        self.assertLexError([dict(make_lex_entry("旧类", "emotion"), category="modality")], "旧版词库")

    def test_v3_lexicon_id_and_word_required_and_bounded(self):
        base = make_lex_entry("基础词", "emotion")
        for field in ("id", "word"):
            with self.subTest(missing=field):
                dropped = dict(base)
                dropped.pop(field)
                self.assertLexError([dropped], f"「{field}」")
        self.assertLexError([make_lex_entry("空id", "emotion", id="   ")], "「id」")
        self.assertLexError([dict(make_lex_entry("空词", "emotion"), word="   ")], "「word」")
        self.assertLexError([make_lex_entry("长id", "emotion", id="x" * 121)], "120")
        self.assertLexError([make_lex_entry("字" * 61, "emotion")], "60")
        self.assertLexError([make_lex_entry("数id", "emotion", id=123)], "「id」")
        self.assertLexError([dict(make_lex_entry("数词", "emotion"), word=123)], "「word」")
        # 单字词、非汉字、标点仍允许（词库数据驱动，没有字词形态正则）
        ok = validate_lexicon([
            make_lex_entry("啊", "emotion", wordClass="副词"),
            make_lex_entry("A", "appearance", wordClass="名词"),
            make_lex_entry("—", "imagery", wordClass="拟声词"),
        ])
        self.assertEqual([e["word"] for e in ok], ["啊", "A", "—"])

    def test_v3_lexicon_word_class_has_eight_values(self):
        self.assertEqual(
            list(WORD_CLASSES),
            ["动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词"],
        )
        self.assertEqual(len(set(WORD_CLASSES)), 8)
        entries = [make_lex_entry(f"词性{i}", "emotion", wordClass=wc) for i, wc in enumerate(WORD_CLASSES)]
        self.assertEqual([e["wordClass"] for e in validate_lexicon(entries)], list(WORD_CLASSES))
        for old_or_bad in ("名词性", "介词", "动词性", "未知", ""):
            with self.subTest(wordClass=old_or_bad):
                self.assertLexError([make_lex_entry("坏词性", "emotion", wordClass=old_or_bad)], "词性")
        self.assertLexError([make_lex_entry("缺词性", "emotion", wordClass=None)], "词性")
        self.assertLexError([make_lex_entry("数词性", "emotion", wordClass=3)], "词性")

    def test_v3_lexicon_polarity_required_for_four_polar_categories(self):
        self.assertEqual(set(POLARITY_CATEGORIES), {"action", "expression", "appearance", "scene"})
        self.assertEqual(list(POLARITIES), ["strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative"])
        for cat in POLARITY_CATEGORIES:
            with self.subTest(category=cat):
                self.assertLexError([make_lex_entry("缺极性", cat, polarity=None)], "极性")
                self.assertLexError([make_lex_entry("旧极性", cat, polarity="positive")], "极性")
                self.assertLexError([make_lex_entry("旧极性负", cat, polarity="negative")], "极性")
                self.assertLexError([make_lex_entry("非法极性", cat, polarity="very_negative")], "极性")
                for i, pol in enumerate(POLARITIES):
                    e = make_lex_entry(f"极性{cat}{i}", cat, polarity=pol)
                    self.assertEqual(validate_lexicon([e])[0]["polarity"], pol)

    def test_v3_lexicon_non_polarity_categories_require_null_polarity(self):
        self.assertEqual(set(NON_POLARITY_CATEGORIES), {"emotion", "psyche", "imagery"})
        for cat in NON_POLARITY_CATEGORIES:
            with self.subTest(category=cat):
                self.assertLexError([make_lex_entry("非极性带极性", cat, polarity="neutral")], "必须为 null")
                self.assertLexError([make_lex_entry("非极性带极性二", cat, polarity="weak_positive")], "必须为 null")
                missing = make_lex_entry("缺极性字段", cat)
                missing.pop("polarity")
                self.assertIsNone(validate_lexicon([missing])[0]["polarity"])
                self.assertIsNone(validate_lexicon([make_lex_entry("非极性词", cat)])[0]["polarity"])

    def test_v3_lexicon_requires_matching_tag_field(self):
        for cat, field in TAG_FIELDS.items():
            with self.subTest(category=cat, missing=field):
                missing = make_lex_entry("缺标签", cat)
                missing.pop(field)
                self.assertLexError([missing], f"「{field}」")
        bad_tags = [
            ("emotion", "emotionTag", "开心"),
            ("emotion", "emotionTag", "复杂"),
            ("action", "bodyPart", "手部"),
            ("action", "bodyPart", "全身"),
            ("expression", "expressionRegion", "嘴角"),
            ("psyche", "psycheDimension", "思维"),
            ("appearance", "appearanceKind", "长相"),
            ("scene", "sceneKind", "天气"),
            ("imagery", "imageryKind", "黑暗意象"),
        ]
        for cat, field, value in bad_tags:
            with self.subTest(category=cat, value=value):
                self.assertLexError([make_lex_entry("错标签", cat, **{field: value})], f"「{field}」")
        # 跨库标签字段必须缺席
        self.assertLexError([make_lex_entry("串场情", "emotion", bodyPart="头部")], "不应带标签字段")
        self.assertLexError([make_lex_entry("串场动", "action", emotionTag="喜悦")], "不应带标签字段")
        self.assertLexError([make_lex_entry("串场景", "scene", psycheDimension="认知")], "不应带标签字段")
        self.assertLexError([make_lex_entry("串场象", "imagery", sceneKind="天象气候")], "不应带标签字段")

    def test_v3_lexicon_context_sensitive_pair_validation(self):
        ok = validate_lexicon([
            make_lex_entry(
                "低语例句",
                "expression",
                contextSensitive=True,
                contextPositive="  她低声道。  ",
                contextNegative="他低吼一声。",
            )
        ])[0]
        self.assertIs(ok["contextSensitive"], True)
        self.assertEqual(ok["contextPositive"], "她低声道。")
        self.assertEqual(ok["contextNegative"], "他低吼一声。")

        exact = validate_lexicon([
            make_lex_entry(
                "恰好百六",
                "action",
                contextSensitive=True,
                contextPositive="正" * MAX_CONTEXT_CHARS,
                contextNegative="负" * MAX_CONTEXT_CHARS,
            )
        ])[0]
        self.assertEqual(len(exact["contextPositive"]), MAX_CONTEXT_CHARS)
        self.assertEqual(len(exact["contextNegative"]), MAX_CONTEXT_CHARS)

        # 未开启时，语境字段一律归一为 null（不报错、不保留）
        off = validate_lexicon([
            make_lex_entry("未开语境", "expression", contextPositive="正例", contextNegative="负例")
        ])[0]
        self.assertIs(off["contextSensitive"], False)
        self.assertIsNone(off["contextPositive"])
        self.assertIsNone(off["contextNegative"])
        off2 = validate_lexicon([
            make_lex_entry("明确关闭", "expression", contextSensitive=False, contextPositive="正例", contextNegative="负例")
        ])[0]
        self.assertIsNone(off2["contextPositive"])
        self.assertIsNone(off2["contextNegative"])

        self.assertLexError([make_lex_entry("缺正例", "expression", contextSensitive=True, contextNegative="负例")], "contextPositive")
        self.assertLexError([make_lex_entry("缺负例", "expression", contextSensitive=True, contextPositive="正例")], "contextNegative")
        self.assertLexError([make_lex_entry("空正例", "expression", contextSensitive=True, contextPositive="  ", contextNegative="负例")], "contextPositive")
        self.assertLexError([make_lex_entry("空负例", "expression", contextSensitive=True, contextPositive="正例", contextNegative="  ")], "contextNegative")
        self.assertLexError([make_lex_entry("长正例", "expression", contextSensitive=True, contextPositive="正" * 161, contextNegative="负例")], "160")
        self.assertLexError([make_lex_entry("长负例", "expression", contextSensitive=True, contextPositive="正例", contextNegative="负" * 161)], "160")
        self.assertLexError([make_lex_entry("数字正例", "expression", contextSensitive=True, contextPositive=123, contextNegative="负例")], "contextPositive")
        self.assertLexError([make_lex_entry("坏开关", "expression", contextSensitive="true")], "contextSensitive")
        self.assertLexError([make_lex_entry("无极性语境", "emotion", contextSensitive=True, contextPositive="正", contextNegative="负")], "contextSensitive")
        self.assertLexError([make_lex_entry("无极性语境二", "imagery", contextSensitive=True, contextPositive="正", contextNegative="负")], "contextSensitive")

    def test_v3_lexicon_composite_action_rules(self):
        ok = validate_lexicon([make_lex_entry("点头", "action", compositeAction=True)])[0]
        self.assertIs(ok["compositeAction"], True)
        self.assertNotIn("compositeAction", validate_lexicon([make_lex_entry("点头", "action")])[0])
        self.assertNotIn("compositeAction", validate_lexicon([make_lex_entry("点头", "action", compositeAction=False)])[0])
        for cat in ("emotion", "expression", "psyche", "appearance", "scene", "imagery"):
            with self.subTest(category=cat):
                self.assertLexError([make_lex_entry("复合", cat, compositeAction=True)], "compositeAction")
        self.assertLexError([make_lex_entry("复合串", "action", compositeAction="yes")], "compositeAction")
        self.assertLexError([make_lex_entry("复合数", "action", compositeAction=1)], "compositeAction")

    def test_v3_lexicon_speech_act_rules(self):
        self.assertEqual(list(SPEECH_ACTS), ["疑问", "肯定", "否定", "感叹"])
        entries = [make_lex_entry(f"言语{i}", "action", speechAct=act) for i, act in enumerate(SPEECH_ACTS)]
        self.assertEqual([e["speechAct"] for e in validate_lexicon(entries)], list(SPEECH_ACTS))
        self.assertLexError([make_lex_entry("言语x", "action", speechAct="反问")], "speechAct")
        self.assertLexError([make_lex_entry("言语y", "action", speechAct="陈述")], "speechAct")
        self.assertLexError([make_lex_entry("言语z", "action", speechAct=1)], "speechAct")
        self.assertIsNone(validate_lexicon([make_lex_entry("无言语", "action")])[0]["speechAct"])
        # 合法 speechAct 不限定分类（表达库也可带）
        self.assertEqual(validate_lexicon([make_lex_entry("感叹", "expression", speechAct="感叹")])[0]["speechAct"], "感叹")

    def test_v3_lexicon_duplicate_word_in_same_category_rejected(self):
        msg = self.assertLexError(
            [
                make_lex_entry("冷笑", "action", id="dup_a"),
                make_lex_entry("冷笑", "action", id="dup_b"),
            ],
            "重复",
        )
        self.assertIn("冷笑", msg)
        # 同形词跨库允许（各库独立）
        ok = validate_lexicon([
            make_lex_entry("冷", "action", id="same_1"),
            make_lex_entry("冷", "scene", id="same_2"),
        ])
        self.assertEqual(len(ok), 2)
        # 同库同词但词性 / 标签不同也算重复
        self.assertLexError(
            [
                make_lex_entry("冷笑", "action", id="dup_c", wordClass="形容词"),
                make_lex_entry("冷笑", "action", id="dup_d", bodyPart="眼神"),
            ],
            "重复",
        )

    def test_v3_lexicon_rejects_legacy_schema_on_put(self):
        legacy_cases = [
            ("旧 sentiment 字段", make_lex_entry("旧情", "emotion", sentiment="positive"), "旧版词库"),
            ("旧 modalityKind 字段", make_lex_entry("旧动作", "action", modalityKind="神态"), "旧版词库"),
            ("旧 modality 分类", dict(make_lex_entry("旧类", "emotion"), category="modality"), "旧版词库"),
            ("旧 bodyPart 手部", make_lex_entry("旧手", "action", bodyPart="手部"), "bodyPart"),
            ("旧 bodyPart 全身", make_lex_entry("旧身", "action", bodyPart="全身"), "bodyPart"),
            ("旧 sceneKind 天气", make_lex_entry("旧天", "scene", sceneKind="天气"), "sceneKind"),
            ("旧 emotionTag 复杂", make_lex_entry("旧复", "emotion", emotionTag="复杂"), "emotionTag"),
            ("旧 sentiment 2 级极性", make_lex_entry("旧极", "action", polarity="positive"), "极性"),
            ("旧词性 介词", make_lex_entry("旧介", "emotion", wordClass="介词"), "词性"),
        ]
        for label, entry, contains in legacy_cases:
            with self.subTest(case=label):
                self.assertLexError([entry], contains)

    def test_v3_lexicon_size_limit(self):
        many = [make_lex_entry(f"上限词{i:04d}", "emotion") for i in range(MAX_LEXICON_ENTRIES)]
        self.assertEqual(len(validate_lexicon(many)), MAX_LEXICON_ENTRIES)
        self.assertLexError(many + [make_lex_entry("上限超额", "emotion")], "5000")

    def test_v3_lexicon_note_and_builtin_normalization(self):
        out = validate_lexicon([make_lex_entry("备注词", "emotion", note="  情绪备注  ", builtin=True)])[0]
        self.assertEqual(out["note"], "情绪备注")
        self.assertIs(out["builtin"], True)
        self.assertEqual(
            list(out.keys()),
            [
                "id",
                "word",
                "category",
                "wordClass",
                "polarity",
                "emotionTag",
                "contextSensitive",
                "contextPositive",
                "contextNegative",
                "speechAct",
                "builtin",
                "note",
            ],
        )
        self.assertNotIn("note", validate_lexicon([make_lex_entry("无备注", "emotion", note="   ")])[0])
        self.assertNotIn("note", validate_lexicon([make_lex_entry("空备注", "emotion", note=None)])[0])
        self.assertIs(validate_lexicon([make_lex_entry("内置默认", "emotion", builtin=True)])[0]["builtin"], True)
        self.assertIs(validate_lexicon([make_lex_entry("非内置", "emotion")])[0]["builtin"], False)
        self.assertLexError([make_lex_entry("坏内置", "emotion", builtin="yes")], "builtin")
        self.assertLexError([make_lex_entry("长备注", "emotion", note="备" * 301)], "300")
        self.assertLexError([make_lex_entry("坏备注", "emotion", note=123)], "note")


# ==========================================================================
# 14. v3 项目配置：polarityRequirement / sentenceDiversity（纯单测，不启 HTTP）
# ==========================================================================


class V3ProjectConfigUnitTests(unittest.TestCase):
    """``validate_project`` 对 v3 两个新配置的默认补齐、最大余数归一、边界与 422 校验。"""

    maxDiff = None

    def assertProjectError(self, payload, contains=None):
        with self.assertRaises(ProjectFieldError) as ctx:
            validate_project(payload)
        exc = ctx.exception
        self.assertEqual(exc.status, 422)
        self.assertTrue(has_cjk(str(exc)), f"错误提示应为中文：{exc}")
        if contains is not None:
            self.assertIn(contains, str(exc))
        return str(exc)

    def test_v3_default_constants_match_contract(self):
        self.assertEqual(
            DEFAULT_POLARITY_REQUIREMENT,
            {
                "character": {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
                "scene": {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
            },
        )
        self.assertEqual(DEFAULT_SENTENCE_DIVERSITY, {"enabled": True, "windowSize": 5, "maxRepeat": 2})
        self.assertEqual(list(DEFAULT_SENTENCE_DIVERSITY), ["enabled", "windowSize", "maxRepeat"])

    def test_v3_project_defaults_are_filled_when_missing(self):
        project = validate_project({"article": "只有正文。"})
        self.assertEqual(project["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(project["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertIs(project["polarityRequirement"]["character"]["enabled"], True)
        self.assertIs(project["polarityRequirement"]["scene"]["enabled"], True)
        self.assertIs(project["sentenceDiversity"]["enabled"], True)
        self.assertIsNot(project["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertIsNot(project["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        # 修改返回值不得污染模块级默认常量
        project["polarityRequirement"]["character"]["targets"]["positive"] = 99
        project["sentenceDiversity"]["windowSize"] = 20
        self.assertEqual(DEFAULT_POLARITY_REQUIREMENT["character"]["targets"]["positive"], 35)
        self.assertEqual(DEFAULT_SENTENCE_DIVERSITY["windowSize"], 5)

    def test_v3_project_new_fields_idempotent_and_input_not_mutated(self):
        payload = {
            "article": "正文。",
            "polarityRequirement": {
                "character": {"enabled": False, "targets": {"positive": 10, "neutral": 20, "negative": 30}}
            },
            "sentenceDiversity": {"windowSize": 7, "maxRepeat": 3},
        }
        before = json.loads(json.dumps(payload, ensure_ascii=False))
        validated = validate_project(payload)
        self.assertEqual(payload, before, "validate_project 不应修改调用方入参")
        self.assertEqual(validate_project(validated), validated)
        self.assertEqual(
            validated["polarityRequirement"]["character"],
            {"enabled": False, "targets": {"positive": 17, "neutral": 33, "negative": 50}},
        )
        self.assertEqual(validated["polarityRequirement"]["scene"], DEFAULT_POLARITY_REQUIREMENT["scene"])
        self.assertEqual(validated["sentenceDiversity"], {"enabled": True, "windowSize": 7, "maxRepeat": 3})

    def test_v3_project_partial_polarity_requirement_merges_defaults(self):
        p = validate_project({"article": "x", "polarityRequirement": {"character": {"enabled": False}}})
        self.assertEqual(
            p["polarityRequirement"]["character"],
            {"enabled": False, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
        )
        self.assertEqual(p["polarityRequirement"]["scene"], DEFAULT_POLARITY_REQUIREMENT["scene"])
        # 只给一条桶：其余桶用默认值，再一起归一到 100
        p2 = validate_project({"article": "x", "polarityRequirement": {"scene": {"targets": {"positive": 50}}}})
        self.assertIs(p2["polarityRequirement"]["scene"]["enabled"], True)
        self.assertEqual(
            p2["polarityRequirement"]["scene"]["targets"],
            {"positive": 39, "neutral": 15, "negative": 46},
        )
        self.assertEqual(p2["polarityRequirement"]["character"], DEFAULT_POLARITY_REQUIREMENT["character"])
        p3 = validate_project({"article": "x", "polarityRequirement": {"character": {"targets": {"positive": 50}}}})
        self.assertEqual(
            p3["polarityRequirement"]["character"]["targets"],
            {"positive": 44, "neutral": 17, "negative": 39},
        )

    def test_v3_polarity_targets_normalize_by_largest_remainder(self):
        cases = [
            # (输入 targets, 期望归一 targets)
            ({"positive": 1, "neutral": 1, "negative": 1}, {"positive": 34, "neutral": 33, "negative": 33}),
            ({"positive": 0, "neutral": 0, "negative": 0}, {"positive": 34, "neutral": 33, "negative": 33}),
            ({"positive": 100, "neutral": 0, "negative": 0}, {"positive": 100, "neutral": 0, "negative": 0}),
            ({"positive": 100, "neutral": 100, "negative": 100}, {"positive": 34, "neutral": 33, "negative": 33}),
            ({"positive": 1, "neutral": 1, "negative": 4}, {"positive": 17, "neutral": 16, "negative": 67}),
            ({"positive": 10, "neutral": 20, "negative": 30}, {"positive": 17, "neutral": 33, "negative": 50}),
            ({"positive": 1, "neutral": 2, "negative": 3}, {"positive": 17, "neutral": 33, "negative": 50}),
            ({"positive": 7, "neutral": 11, "negative": 13}, {"positive": 23, "neutral": 35, "negative": 42}),
            ({"positive": 50, "neutral": 25, "negative": 25}, {"positive": 50, "neutral": 25, "negative": 25}),
            ({"positive": 0, "neutral": 100, "negative": 0}, {"positive": 0, "neutral": 100, "negative": 0}),
            ({"positive": 3, "neutral": 3, "negative": 4}, {"positive": 30, "neutral": 30, "negative": 40}),
            ({"positive": 5, "neutral": 95, "negative": 0}, {"positive": 5, "neutral": 95, "negative": 0}),
            ({"positive": 1, "neutral": 1, "negative": 2}, {"positive": 25, "neutral": 25, "negative": 50}),
        ]
        for raw, expected in cases:
            with self.subTest(targets=raw):
                got = validate_project(
                    {"article": "x", "polarityRequirement": {"character": {"targets": raw}}}
                )["polarityRequirement"]["character"]["targets"]
                self.assertEqual(got, expected)
                self.assertEqual(sum(got.values()), 100)
                self.assertEqual(list(got), ["positive", "neutral", "negative"])
                self.assertTrue(all(type(v) is int for v in got.values()))

    def test_v3_polarity_targets_accept_zero_and_100_boundaries(self):
        for raw, expected in [
            ({"positive": 0, "neutral": 100, "negative": 0}, {"positive": 0, "neutral": 100, "negative": 0}),
            ({"positive": 100, "neutral": 0, "negative": 0}, {"positive": 100, "neutral": 0, "negative": 0}),
            ({"positive": 0, "neutral": 0, "negative": 100}, {"positive": 0, "neutral": 0, "negative": 100}),
        ]:
            with self.subTest(targets=raw):
                got = validate_project(
                    {"article": "x", "polarityRequirement": {"character": {"targets": raw}}}
                )["polarityRequirement"]["character"]["targets"]
                self.assertEqual(got, expected)
        # enabled=false 时仍归一（targets 总和=0 → 34/33/33）
        off = validate_project(
            {
                "article": "x",
                "polarityRequirement": {
                    "character": {"enabled": False, "targets": {"positive": 0, "neutral": 0, "negative": 0}}
                },
            }
        )["polarityRequirement"]["character"]
        self.assertIs(off["enabled"], False)
        self.assertEqual(off["targets"], {"positive": 34, "neutral": 33, "negative": 33})

    def test_v3_polarity_requirement_validation_422(self):
        cases = [
            ([], "polarityRequirement"),
            ("x", "polarityRequirement"),
            ({"character": {"enabled": "yes"}}, "enabled"),
            ({"character": {"enabled": 1}}, "enabled"),
            ({"character": {"targets": "50/20/30"}}, "targets"),
            ({"character": {"targets": []}}, "targets"),
            ({"character": []}, "character"),
            ({"scene": []}, "scene"),
            ({"character": {"targets": {"positive": 101}}}, "positive"),
            ({"character": {"targets": {"positive": -1}}}, "positive"),
            ({"character": {"targets": {"positive": 1.5}}}, "positive"),
            ({"character": {"targets": {"positive": 20.5}}}, "positive"),
            ({"character": {"targets": {"positive": "20"}}}, "positive"),
            ({"character": {"targets": {"positive": True}}}, "positive"),
            ({"scene": {"enabled": 1}}, "enabled"),
            ({"scene": {"targets": {"negative": 200}}}, "negative"),
            ({"scene": {"targets": {"neutral": None}}}, "neutral"),
        ]
        for raw, contains in cases:
            with self.subTest(polarityRequirement=raw):
                self.assertProjectError({"article": "x", "polarityRequirement": raw}, contains)

    def test_v3_sentence_diversity_defaults_and_boundaries(self):
        """v4：范围边界仍接受；maxRepeat ≥ windowSize 时夹紧为 windowSize-1（3/3→3/2、10/10→10/9、4/4→4/3）。"""
        cases = [
            ({}, {"enabled": True, "windowSize": 5, "maxRepeat": 2}),
            ({"enabled": False}, {"enabled": False, "windowSize": 5, "maxRepeat": 2}),
            ({"enabled": True, "windowSize": 3, "maxRepeat": 1}, {"enabled": True, "windowSize": 3, "maxRepeat": 1}),
            ({"windowSize": 20, "maxRepeat": 10}, {"enabled": True, "windowSize": 20, "maxRepeat": 10}),
            ({"windowSize": 3, "maxRepeat": 3}, {"enabled": True, "windowSize": 3, "maxRepeat": 2}),
            ({"windowSize": 10, "maxRepeat": 10}, {"enabled": True, "windowSize": 10, "maxRepeat": 9}),
            ({"windowSize": 4, "maxRepeat": 4}, {"enabled": True, "windowSize": 4, "maxRepeat": 3}),
            ({"windowSize": 4, "maxRepeat": 10}, {"enabled": True, "windowSize": 4, "maxRepeat": 3}),
            ({"windowSize": 20, "maxRepeat": 1}, {"enabled": True, "windowSize": 20, "maxRepeat": 1}),
            ({"windowSize": 5, "maxRepeat": 1}, {"enabled": True, "windowSize": 5, "maxRepeat": 1}),
        ]
        for raw, expected in cases:
            with self.subTest(sentenceDiversity=raw):
                got = validate_project({"article": "x", "sentenceDiversity": raw})["sentenceDiversity"]
                self.assertEqual(got, expected)
                self.assertEqual(
                    validate_project({"article": "x", "sentenceDiversity": got})["sentenceDiversity"], got
                )
        # 没给任何新字段时与显式给默认值等价
        implicit = validate_project({"article": "x"})["sentenceDiversity"]
        explicit = validate_project({"article": "x", "sentenceDiversity": {"enabled": True, "windowSize": 5, "maxRepeat": 2}})[
            "sentenceDiversity"
        ]
        self.assertEqual(implicit, explicit)

    def test_v3_sentence_diversity_validation_422(self):
        """v4：范围/类型非法仍 422；maxRepeat ≥ windowSize 不再属于非法，而是夹紧（见 boundary 测试）。"""
        cases = [
            ([], "sentenceDiversity"),
            ("x", "sentenceDiversity"),
            ({"enabled": "yes"}, "enabled"),
            ({"enabled": 1}, "enabled"),
            ({"windowSize": 2}, "windowSize"),
            ({"windowSize": 21}, "windowSize"),
            ({"windowSize": 5.5}, "windowSize"),
            ({"windowSize": "5"}, "windowSize"),
            ({"windowSize": True}, "windowSize"),
            ({"windowSize": None}, "windowSize"),
            ({"maxRepeat": 0}, "maxRepeat"),
            ({"maxRepeat": 11}, "maxRepeat"),
            ({"maxRepeat": 2.5}, "maxRepeat"),
            ({"maxRepeat": True}, "maxRepeat"),
            ({"maxRepeat": "2"}, "maxRepeat"),
            ({"windowSize": 2, "maxRepeat": 1}, "windowSize"),
            ({"windowSize": 2, "maxRepeat": 10}, "windowSize"),
        ]
        for raw, contains in cases:
            with self.subTest(sentenceDiversity=raw):
                self.assertProjectError({"article": "x", "sentenceDiversity": raw}, contains)
        # v4：maxRepeat ≥ windowSize 一律夹紧为 windowSize-1（不再 422）
        self.assertEqual(
            validate_project({"article": "x", "sentenceDiversity": {"windowSize": 4, "maxRepeat": 4}})["sentenceDiversity"],
            {"enabled": True, "windowSize": 4, "maxRepeat": 3},
        )
        self.assertEqual(
            validate_project({"article": "x", "sentenceDiversity": {"windowSize": 3, "maxRepeat": 5}})["sentenceDiversity"],
            {"enabled": True, "windowSize": 3, "maxRepeat": 2},
        )

    def test_v2_only_payload_keeps_old_fields_and_fills_new_defaults(self):
        raw = make_project()
        raw["rules"].pop("allowInformal", None)
        raw.pop("sentimentRequirement", None)
        raw.pop("repetition", None)
        self.assertNotIn("polarityRequirement", raw)
        self.assertNotIn("sentenceDiversity", raw)
        validated = validate_project(raw)
        self.assertEqual(validated["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(validated["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)
        self.assertIs(validated["rules"]["allowInformal"], False)
        self.assertEqual(validated["sentimentRequirement"]["targets"], dict(DEFAULT_SENTIMENT_TARGETS))
        self.assertEqual(validated["repetition"], dict(DEFAULT_REPETITION))
        # 旧 v2 字段的既有行为保留：显式 sentimentRequirement 仍按原规则归一
        old = validate_project(
            {
                "article": "x",
                "sentimentRequirement": {
                    "enabled": {"positive": True, "neutral": True, "negative": False},
                    "targets": {"positive": 10, "neutral": 20, "negative": 30},
                },
            }
        )
        self.assertEqual(old["sentimentRequirement"]["targets"], {"positive": 33, "neutral": 67, "negative": 0})
        self.assertEqual(old["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)

    def test_v3_project_unknown_extra_keys_are_ignored_and_defaults_kept(self):
        p = validate_project(
            {
                "article": "x",
                "polarityRequirement": {"character": {"unknown": 1}, "other": {"enabled": True}},
                "sentenceDiversity": {"extra": 1, "windowSize": 6},
            }
        )
        self.assertEqual(p["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertNotIn("unknown", p["polarityRequirement"]["character"])
        self.assertNotIn("other", p["polarityRequirement"])
        self.assertEqual(p["sentenceDiversity"], {"enabled": True, "windowSize": 6, "maxRepeat": 2})
        self.assertNotIn("extra", p["sentenceDiversity"])




# ==========================================================================
# 15. v4 逐角色倾向配置、v3→v4 项目迁移与 3/3 夹紧（纯单测，不启 HTTP）
# ==========================================================================


class V4CharacterConfigUnitTests(unittest.TestCase):
    """逐角色 polarityEnabled / polarityTargets 校验归一、组 targets 继承、v3→v4 迁移与多样性夹紧。"""

    maxDiff = None

    def assertProjectError(self, payload, contains=None):
        with self.assertRaises(ProjectFieldError) as ctx:
            validate_project(payload)
        exc = ctx.exception
        self.assertEqual(exc.status, 422)
        self.assertTrue(has_cjk(str(exc)), f"错误提示应为中文：{exc}")
        if contains is not None:
            self.assertIn(contains, str(exc))
        return str(exc)

    def test_v4_default_constants_match_contract(self):
        self.assertGreaterEqual(
            tuple(int(part) for part in DEFAULT_LEXICON_VERSION.split(".")), (4, 3)
        )
        self.assertEqual(
            DEFAULT_POLARITY_REQUIREMENT,
            {
                "character": {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
                "scene": {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
            },
        )
        self.assertEqual(DEFAULT_SENTENCE_DIVERSITY, {"enabled": True, "windowSize": 5, "maxRepeat": 2})
        p = validate_project({"article": "正文。"})
        self.assertEqual(p["characters"], [])
        self.assertEqual(p["polarityRequirement"], DEFAULT_POLARITY_REQUIREMENT)
        self.assertEqual(p["sentenceDiversity"], DEFAULT_SENTENCE_DIVERSITY)

    def test_v4_character_defaults_follow_group_targets(self):
        # 默认组目标 35/20/45
        p = validate_project({"article": "正文。", "characters": [{"name": "甲"}]})
        char = p["characters"][0]
        self.assertEqual(set(char), {"id", "name", "polarityEnabled", "polarityTargets"})
        self.assertIs(char["polarityEnabled"], True)
        self.assertEqual(char["polarityTargets"], {"positive": 35, "neutral": 20, "negative": 45})
        self.assertEqual(char["name"], "甲")

        # 自定义组 targets 40/35/25 → 缺省角色继承；显式关闭保留
        p2 = validate_project(
            {
                "article": "正文。",
                "characters": [{"name": "甲"}, {"name": "乙", "polarityEnabled": False}],
                "polarityRequirement": {
                    "character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}}
                },
            }
        )
        self.assertEqual(
            [(c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in p2["characters"]],
            [
                ("甲", True, {"positive": 40, "neutral": 35, "negative": 25}),
                ("乙", False, {"positive": 40, "neutral": 35, "negative": 25}),
            ],
        )
        self.assertIs(p2["polarityRequirement"]["character"]["enabled"], False, "validate_project 保留显式组开关")

        # 组 targets 未归一（10/20/30）→ 先归一 17/33/50，再作为角色缺省目标
        p3 = validate_project(
            {
                "article": "正文。",
                "characters": [{"name": "甲"}],
                "polarityRequirement": {"character": {"targets": {"positive": 10, "neutral": 20, "negative": 30}}},
            }
        )
        self.assertEqual(
            p3["polarityRequirement"]["character"]["targets"], {"positive": 17, "neutral": 33, "negative": 50}
        )
        self.assertEqual(p3["characters"][0]["polarityTargets"], {"positive": 17, "neutral": 33, "negative": 50})

        # 组 targets 全 0 → 34/33/33
        p4 = validate_project(
            {
                "article": "正文。",
                "characters": [{"name": "甲"}],
                "polarityRequirement": {"character": {"targets": {"positive": 0, "neutral": 0, "negative": 0}}},
            }
        )
        self.assertEqual(
            p4["polarityRequirement"]["character"]["targets"], {"positive": 34, "neutral": 33, "negative": 33}
        )
        self.assertEqual(p4["characters"][0]["polarityTargets"], {"positive": 34, "neutral": 33, "negative": 33})
        self.assertIsNot(
            p4["characters"][0]["polarityTargets"], p4["polarityRequirement"]["character"]["targets"], "角色与组目标不共享 dict"
        )

    def test_v4_character_targets_normalize_by_largest_remainder(self):
        cases = [
            ({"positive": 40, "neutral": 35, "negative": 25}, {"positive": 40, "neutral": 35, "negative": 25}),
            ({"positive": 1, "neutral": 1, "negative": 1}, {"positive": 34, "neutral": 33, "negative": 33}),
            ({"positive": 0, "neutral": 0, "negative": 0}, {"positive": 34, "neutral": 33, "negative": 33}),
            ({"positive": 10, "neutral": 10, "negative": 10}, {"positive": 34, "neutral": 33, "negative": 33}),
            ({"positive": 1, "neutral": 2, "negative": 3}, {"positive": 17, "neutral": 33, "negative": 50}),
            ({"positive": 5, "neutral": 5, "negative": 0}, {"positive": 50, "neutral": 50, "negative": 0}),
            ({"positive": 60, "neutral": 20, "negative": 20}, {"positive": 60, "neutral": 20, "negative": 20}),
            ({"positive": 33, "neutral": 34, "negative": 33}, {"positive": 33, "neutral": 34, "negative": 33}),
            ({"positive": 100, "neutral": 0, "negative": 0}, {"positive": 100, "neutral": 0, "negative": 0}),
            ({"positive": 25.0, "neutral": 35.0, "negative": 40.0}, {"positive": 25, "neutral": 35, "negative": 40}),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                p = validate_project({"article": "正文。", "characters": [{"name": "甲", "polarityTargets": raw}]})
                self.assertEqual(p["characters"][0]["polarityTargets"], expected)
                self.assertEqual(sum(p["characters"][0]["polarityTargets"].values()), 100)

    def test_v4_character_enabled_type_validation(self):
        for bad in ("yes", "true", 1, 0, None, [], {}):
            with self.subTest(polarityEnabled=bad):
                msg = self.assertProjectError(
                    {"article": "正文。", "characters": [{"name": "甲", "polarityEnabled": bad}]},
                    contains="polarityEnabled",
                )
                self.assertIn("甲", msg)
                self.assertIn("倾向判定开关", msg)

    def test_v4_character_targets_validation(self):
        bad_targets = [
            [40, 35, 25],
            "40/35/25",
            None,
            {},
            {"positive": 40},
            {"positive": 40, "neutral": 35},
            {"neutral": 35, "negative": 25},
            {"positive": 40, "neutral": 35, "negative": None},
            {"positive": -1, "neutral": 35, "negative": 66},
            {"positive": 40, "neutral": 35, "negative": 101},
            {"positive": 40.5, "neutral": 35, "negative": 24.5},
            {"positive": "40", "neutral": 35, "negative": 25},
            {"positive": True, "neutral": 35, "negative": 25},
        ]
        for bad in bad_targets:
            with self.subTest(polarityTargets=bad):
                msg = self.assertProjectError(
                    {"article": "正文。", "characters": [{"name": "甲", "polarityTargets": bad}]},
                    contains="倾向目标",
                )
                self.assertIn("甲", msg)
                self.assertTrue("polarityTargets" in msg or "正" in msg or "中" in msg or "负" in msg, msg)

    def test_v4_character_fields_are_independent_and_input_not_mutated(self):
        payload = {
            "article": "正文。",
            "characters": [
                {"name": "甲", "polarityEnabled": False, "polarityTargets": {"positive": 40, "neutral": 35, "negative": 25}},
                {"name": "乙"},
            ],
            "polarityRequirement": {"character": {"enabled": False, "targets": {"positive": 45, "neutral": 25, "negative": 30}}},
        }
        before = json.loads(json.dumps(payload, ensure_ascii=False))
        validated = validate_project(payload)
        self.assertEqual(payload, before, "validate_project 不应修改调用方入参")
        self.assertEqual(validate_project(validated), validated, "validate_project 幂等")
        a, b = validated["characters"]
        group_targets = validated["polarityRequirement"]["character"]["targets"]
        self.assertEqual(group_targets, {"positive": 45, "neutral": 25, "negative": 30})
        self.assertIsNot(a["polarityTargets"], group_targets)
        self.assertIsNot(b["polarityTargets"], group_targets)
        self.assertIsNot(a["polarityTargets"], b["polarityTargets"])
        self.assertEqual(b["polarityTargets"], group_targets, "缺省角色继承组目标")
        a["polarityTargets"]["positive"] = 99
        self.assertEqual(payload["characters"][0]["polarityTargets"]["positive"], 40)
        self.assertEqual(DEFAULT_POLARITY_REQUIREMENT["character"]["targets"]["positive"], 35)

    def test_v4_character_extra_keys_are_ignored(self):
        p = validate_project(
            {
                "article": "正文。",
                "characters": [
                    {
                        "name": "甲",
                        "id": "char_custom",
                        "polarityEnabled": True,
                        "polarityTargets": {"positive": 40, "neutral": 35, "negative": 25, "extra": 1},
                        "extra": "x",
                    }
                ],
            }
        )
        char = p["characters"][0]
        self.assertEqual(set(char), {"id", "name", "polarityEnabled", "polarityTargets"})
        self.assertEqual(char["id"], "char_custom")
        self.assertEqual(char["polarityTargets"], {"positive": 40, "neutral": 35, "negative": 25})
        self.assertNotIn("extra", char)
        self.assertNotIn("extra", char["polarityTargets"])

    def test_v4_migrate_project_to_v4_adds_defaults_and_preserves_group_targets(self):
        raw = {
            "title": "旧项目",
            "article": "正文。",
            "characters": [{"id": "char_a", "name": "甲"}, {"id": "char_b", "name": "乙"}],
            "polarityRequirement": {
                "character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
                "scene": {"enabled": True, "targets": {"positive": 30, "neutral": 15, "negative": 55}},
            },
            "sentenceDiversity": {"enabled": True, "windowSize": 3, "maxRepeat": 3},
        }
        before = json.loads(json.dumps(raw, ensure_ascii=False))
        migrated, changed = storage_module._migrate_project_to_v4(raw)
        self.assertIs(changed, True)
        self.assertEqual(raw, before, "迁移不得修改传入的原对象")
        migrated_chars = migrated["characters"]
        self.assertEqual(migrated_chars[0]["id"], "char_a")
        self.assertEqual(migrated_chars[1]["id"], "char_b")
        self.assertEqual(
            [(c["name"], c["polarityEnabled"], c["polarityTargets"]) for c in migrated_chars],
            [
                ("甲", True, {"positive": 40, "neutral": 35, "negative": 25}),
                ("乙", True, {"positive": 40, "neutral": 35, "negative": 25}),
            ],
        )
        self.assertEqual(
            migrated["polarityRequirement"]["character"],
            {"enabled": True, "targets": {"positive": 40, "neutral": 35, "negative": 25}},
            "旧组开关置 true；旧组 targets 保留",
        )
        self.assertEqual(
            migrated["polarityRequirement"]["scene"], before["polarityRequirement"]["scene"], "场景组不动"
        )
        self.assertEqual(
            migrated["sentenceDiversity"],
            {"enabled": True, "windowSize": 3, "maxRepeat": 3},
            "迁移函数不动 diversity（由 validate_project 夹紧为 3/2）",
        )
        validated = validate_project(migrated)
        self.assertEqual(validated["sentenceDiversity"], {"enabled": True, "windowSize": 3, "maxRepeat": 2})
        self.assertIs(validated["polarityRequirement"]["character"]["enabled"], True)
        self.assertEqual(
            [c["polarityTargets"] for c in validated["characters"]],
            [{"positive": 40, "neutral": 35, "negative": 25}, {"positive": 40, "neutral": 35, "negative": 25}],
        )
        # 再迁移一次 → 不再改动（幂等）
        again, changed2 = storage_module._migrate_project_to_v4(migrated)
        self.assertIs(changed2, False)
        self.assertIs(again, migrated)
        self.assertEqual(validate_project(again), validated)

    def test_v4_migrate_project_partial_characters_and_v4_shape_noop(self):
        # 部分角色已有 v4 字段仍按旧项目处理：所有角色统一写旧组目标、全部启用
        raw = {
            "article": "x",
            "characters": [
                {"name": "甲", "polarityEnabled": False, "polarityTargets": {"positive": 1, "neutral": 1, "negative": 98}},
                {"name": "乙"},
            ],
            "polarityRequirement": {"character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}}},
        }
        migrated, changed = storage_module._migrate_project_to_v4(raw)
        self.assertIs(changed, True)
        self.assertEqual(
            [(c["polarityEnabled"], c["polarityTargets"]) for c in migrated["characters"]],
            [
                (True, {"positive": 40, "neutral": 35, "negative": 25}),
                (True, {"positive": 40, "neutral": 35, "negative": 25}),
            ],
            "旧项目迁移为每个角色统一写旧组 targets 并启用",
        )

        # 全部角色都带 v4 字段 → 不迁移（原样返回；显式关闭/目标保留、组开关保留）
        v4 = {
            "article": "x",
            "characters": [
                {"name": "甲", "polarityEnabled": False, "polarityTargets": {"positive": 20, "neutral": 30, "negative": 50}},
                {"name": "乙", "polarityEnabled": True, "polarityTargets": {"positive": 10, "neutral": 20, "negative": 70}},
            ],
            "polarityRequirement": {"character": {"enabled": False, "targets": {"positive": 40, "neutral": 35, "negative": 25}}},
            "sentenceDiversity": {"enabled": True, "windowSize": 5, "maxRepeat": 3},
        }
        same, changed2 = storage_module._migrate_project_to_v4(v4)
        self.assertIs(changed2, False)
        self.assertIs(same, v4)
        validated = validate_project(v4)
        self.assertIs(validated["characters"][0]["polarityEnabled"], False)
        self.assertEqual(validated["characters"][0]["polarityTargets"], {"positive": 20, "neutral": 30, "negative": 50})
        self.assertIs(validated["polarityRequirement"]["character"]["enabled"], False, "已是 v4 形态 → 组开关保留")
        self.assertEqual(validated["sentenceDiversity"], {"enabled": True, "windowSize": 5, "maxRepeat": 3})

        # 无 characters / 空 → 不迁移
        for empty in ({"article": "x"}, {"article": "x", "characters": []}):
            out, changed3 = storage_module._migrate_project_to_v4(empty)
            self.assertIs(changed3, False)
            self.assertIs(out, empty)

    def test_v4_migrate_project_without_group_uses_default_targets(self):
        raw = {"article": "x", "characters": [{"name": "甲"}]}
        migrated, changed = storage_module._migrate_project_to_v4(raw)
        self.assertIs(changed, True)
        self.assertEqual(
            migrated["characters"][0]["polarityTargets"], {"positive": 35, "neutral": 20, "negative": 45}
        )
        self.assertEqual(
            migrated["polarityRequirement"]["character"],
            {"enabled": True},
            "旧项目没有组级 polarityRequirement：迁移只补组开关，targets 交给 validate_project 补默认",
        )
        validated = validate_project(migrated)
        self.assertEqual(
            validated["polarityRequirement"]["character"],
            {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
        )
        self.assertEqual(
            validated["characters"][0]["polarityTargets"], {"positive": 35, "neutral": 20, "negative": 45}
        )

        # 旧组 targets 缺桶 → 缺的桶按默认值兜底后归一（缺 negative → 45）
        raw2 = {
            "article": "x",
            "characters": [{"name": "甲"}],
            "polarityRequirement": {"character": {"enabled": False, "targets": {"positive": 40, "neutral": 35}}},
        }
        migrated2, changed2 = storage_module._migrate_project_to_v4(raw2)
        self.assertIs(changed2, True)
        expected = storage_module._normalize_polarity_targets({"positive": 40, "neutral": 35, "negative": 45})
        self.assertEqual(expected, {"positive": 33, "neutral": 29, "negative": 38})
        self.assertEqual(migrated2["characters"][0]["polarityTargets"], expected)
        validated2 = validate_project(migrated2)
        self.assertEqual(validated2["characters"][0]["polarityTargets"], expected)
        self.assertIs(validated2["polarityRequirement"]["character"]["enabled"], True)

    def test_v4_diversity_clamps_max_repeat_to_window_minus_one(self):
        cases = [
            ({"enabled": True, "windowSize": 3, "maxRepeat": 3}, {"enabled": True, "windowSize": 3, "maxRepeat": 2}),
            ({"enabled": True, "windowSize": 3, "maxRepeat": 10}, {"enabled": True, "windowSize": 3, "maxRepeat": 2}),
            ({"enabled": True, "windowSize": 5, "maxRepeat": 5}, {"enabled": True, "windowSize": 5, "maxRepeat": 4}),
            ({"enabled": True, "windowSize": 4, "maxRepeat": 3}, {"enabled": True, "windowSize": 4, "maxRepeat": 3}),
            ({"enabled": True, "windowSize": 20, "maxRepeat": 10}, {"enabled": True, "windowSize": 20, "maxRepeat": 10}),
            ({"enabled": False, "windowSize": 3, "maxRepeat": 3}, {"enabled": False, "windowSize": 3, "maxRepeat": 2}),
        ]
        for raw, expected in cases:
            with self.subTest(sentenceDiversity=raw):
                p = validate_project({"article": "正文。", "sentenceDiversity": raw})
                self.assertEqual(p["sentenceDiversity"], expected)
                self.assertEqual(validate_project(p)["sentenceDiversity"], expected, "夹紧后幂等")
                self.assertLessEqual(
                    p["sentenceDiversity"]["maxRepeat"], p["sentenceDiversity"]["windowSize"] - 1
                )

    def test_v4_diversity_invalid_bounds_still_422(self):
        bad = [
            {"windowSize": 2, "maxRepeat": 1},
            {"windowSize": 21, "maxRepeat": 1},
            {"windowSize": 5, "maxRepeat": 0},
            {"windowSize": 5, "maxRepeat": 11},
            {"windowSize": 5.5, "maxRepeat": 2},
            {"windowSize": "5", "maxRepeat": 2},
            {"windowSize": 5, "maxRepeat": True},
            {"windowSize": True, "maxRepeat": 2},
            {"enabled": "yes", "windowSize": 5, "maxRepeat": 2},
        ]
        for raw in bad:
            with self.subTest(sentenceDiversity=raw):
                self.assertProjectError({"article": "正文。", "sentenceDiversity": raw})
        # 边界值合法：windowSize 3/20、maxRepeat 1/10
        for window, repeat in ((3, 1), (20, 10), (3, 2)):
            with self.subTest(windowSize=window, maxRepeat=repeat):
                p = validate_project(
                    {"article": "x", "sentenceDiversity": {"windowSize": window, "maxRepeat": repeat}}
                )
                self.assertEqual((p["sentenceDiversity"]["windowSize"], p["sentenceDiversity"]["maxRepeat"]), (window, repeat))

if __name__ == "__main__":
    unittest.main(verbosity=2)
