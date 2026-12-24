"""backend-fix 回归测试（W1/W2 审计修复）。

覆盖：
- SEC-01：Host 校验（仅 loopback）、默认拒绝跨源、同源 / 显式白名单回显、OPTIONS 预检；
- DATA-01：端口独占（Windows SO_EXCLUSIVEADDRUSE / allow_reuse_address=False）；
- DATA-02：data-dir 单实例锁、revision / If-Match（428 / 400 / 409 / 成功 +1）、重启持久化；
- DATA-03：数值校验（NaN / ±Infinity / 溢出）、state.json 损坏隔离与备份、导出严格 JSON、500 不泄漏；
- DATA-04：长文计算移出锁（并发 GET 不被阻塞）、并发 check 同 revision 一胜一 409；
- keep-alive：提前拒绝（403/405/409/428/400/404）时排空/关闭连接，OPTIONS 带 body 不串流；
- lexicon 4.1.0（ENG-03）：旧 marker 迁移清退 builtin 场景代词/介词/泛方位词，用户自建与报告保留，幂等。
- W3/W4（task-8）：DATA-05 巨型整数/溢出数值不 500；DATA-06 语义损坏先备份再按字段抢救/降级；
  DATA-07 词条 id 唯一（PUT 重复 422、旧 state 确定性改名）；DATA-08 空白 --data-dir 不落 CWD；
  bootstrap `meta.engineVersion`（旧规则报告识别）。

沿用 ``test_server.ServerTestCase`` 的服务器/临时目录辅助；本文件只通过真实 HTTP 与磁盘文件断言。
"""

from __future__ import annotations

import copy
import http.client
import json
import math
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from backend import APP_NAME, APP_VERSION, samples
from backend import engine as engine_module
from backend import server as server_module
from backend import storage as storage_module
from backend.engine import ENGINE_VERSION
from backend.lexicon_seed import DEFAULT_LEXICON_VERSION as SEED_LEXICON_VERSION
from backend.lexicon_seed import RETIRED_SCENE_WORDS
from backend.server import MAX_BODY_BYTES, create_server
from backend.storage import (
    DEFAULT_LEXICON_VERSION,
    DEFAULT_SHARES,
    DEFAULT_TITLE,
    LOCK_NAME,
    MAX_ARTICLE_CHARS,
    MAX_REPORT_WORD_COUNT,
    MAX_SAFE_JSON_INT,
    DataDirBusyError,
    DataDirLock,
    Storage,
    _is_number,
    _json_safe,
    _normalize_report_score,
    _normalize_report_word_count,
    _sanitize_loaded_report,
)
from backend.tests import test_server as _server_tests
from backend.tests.test_server import SAMPLE_ARTICLE, make_lex_entry, make_project

ROOT = Path(__file__).resolve().parents[2]
APP_SCRIPT = ROOT / "app.py"


# ---------------------------------------------------------------------------
# 通用辅助
# ---------------------------------------------------------------------------


def _reject_json_constant(token: str):
    raise AssertionError(f"响应/文件中出现非严格 JSON 常量：{token}")


def _strict_json_loads(text: str):
    return json.loads(text, parse_constant=_reject_json_constant)


def _decode(payload: bytes):
    return json.loads(payload.decode("utf-8"))


def _http_request(
    port: int,
    method: str,
    path: str,
    *,
    body=None,
    raw: bytes | None = None,
    headers: dict | None = None,
    host: str | None = None,
    timeout: float = 120.0,
    conn: http.client.HTTPConnection | None = None,
):
    """发单个 HTTP 请求；可自定义 Host/Origin、复用连接。不维护 revision。"""
    hdrs = dict(headers or {})
    data = raw
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    if host is not None:
        hdrs["Host"] = host
    own = conn is None
    if own:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    else:
        conn.timeout = timeout
        if conn.sock is not None:
            conn.sock.settimeout(timeout)
    assert conn is not None
    try:
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        payload = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, payload
    finally:
        if own:
            conn.close()


def _raw_exchange(port: int, request_bytes: bytes, *, timeout: float = 20.0) -> bytes:
    """原始 socket 发请求并读到 EOF（用于流水线 / 非法 Host / 超大 body 场景）。"""
    chunks: list[bytes] = []
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request_bytes)
        while True:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def _split_http_responses(raw: bytes) -> list[tuple[int, dict[str, str], bytes]]:
    """按 Content-Length 拆分同一连接上的多个 HTTP/1.1 响应（测试只发非 chunked 响应）。"""
    responses: list[tuple[int, dict[str, str], bytes]] = []
    rest = raw
    while rest:
        if not rest.startswith(b"HTTP/1.1 "):
            raise AssertionError(f"响应边界异常：{rest[:120]!r}")
        head, sep, rest = rest.partition(b"\r\n\r\n")
        if not sep:
            raise AssertionError("响应头不完整")
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split()[1])
        headers: dict[str, str] = {}
        for line in lines[1:]:
            key, _, value = line.partition(":")
            headers[key.strip().lower()] = value.strip()
        length = int(headers.get("content-length", "0"))
        body = rest[:length]
        rest = rest[length:]
        responses.append((status, headers, body))
    return responses


def _start_app(data_dir: Path, port: int = 0) -> subprocess.Popen:
    """以 --no-window 启动真实的 app.py 子进程（用于 data-dir 锁 / 端口冲突 / 版本验证）。"""
    cmd = [
        sys.executable,
        "-X",
        "utf8",
        str(APP_SCRIPT),
        "--no-window",
        "--port",
        str(port),
        "--data-dir",
        str(data_dir),
    ]
    return subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _wait_app_ready(proc: subprocess.Popen, data_dir: Path, *, timeout: float = 45.0) -> dict:
    """等待 app.py 写出 runtime.json 且 /api/health 可访问；提前退出则给出诊断。"""
    runtime_path = data_dir / "runtime.json"
    deadline = time.monotonic() + timeout
    last = "runtime.json 尚未出现"
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            out, err = proc.communicate(timeout=10)
            raise AssertionError(
                f"app.py 提前退出（rc={rc}，data-dir={data_dir}）\nstdout={out!r}\nstderr={err!r}"
            )
        try:
            runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            last = f"读取 runtime.json 失败：{exc}"
        else:
            port = runtime.get("port")
            if runtime.get("pid") == proc.pid and isinstance(port, int) and port > 0:
                try:
                    status, _hdrs, _payload = _http_request(port, "GET", "/api/health", timeout=5)
                except OSError as exc:
                    last = f"健康检查连接失败：{exc}"
                else:
                    if status == 200:
                        return runtime
                    last = f"健康检查状态码 {status}"
            else:
                last = f"runtime.json 的 pid={runtime.get('pid')!r} 不是当前进程 {proc.pid}"
        time.sleep(0.05)
    raise AssertionError(f"等待 app.py 就绪超时（{timeout}s，data-dir={data_dir}）：{last}")


def _stop_app(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
    finally:
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


class _BaseFixCase(unittest.TestCase):
    """复用 ServerTestCase 的夹具与请求辅助，但不继承其 113 个 test_*（避免重复执行旧测试）。"""

    # 只别名 helper（不含任何 test_*），子类只跑本文件新增的测试。
    tearDown = _server_tests.ServerTestCase.tearDown
    start_server = _server_tests.ServerTestCase.start_server
    _sync_revision = _server_tests.ServerTestCase._sync_revision
    http = _server_tests.ServerTestCase.http
    call = _server_tests.ServerTestCase.call
    expect_error = _server_tests.ServerTestCase.expect_error
    read_state = _server_tests.ServerTestCase.read_state
    create_report = _server_tests.ServerTestCase.create_report

    def setUp(self) -> None:
        # 默认清空白名单环境变量，避免宿主环境干扰“默认拒绝跨源”断言。
        self._env_patcher = mock.patch.dict(os.environ, {"ZHANGFA_ALLOWED_ORIGINS": ""})
        self._env_patcher.start()
        self.addCleanup(self._env_patcher.stop)
        _server_tests.ServerTestCase.setUp(self)

    def request(self, method, path, *, body=None, raw=None, headers=None, host=None, port=None, timeout=120.0):
        return _http_request(
            port or self.port, method, path, body=body, raw=raw, headers=headers, host=host, timeout=timeout
        )

    def stop_server(self, server=None) -> None:
        target = server or self.server
        for index, (srv, thread) in enumerate(self._servers):
            if srv is target:
                try:
                    srv.shutdown()
                finally:
                    srv.server_close()
                thread.join(timeout=5)
                del self._servers[index]
                return
        raise AssertionError("未找到要停止的 server")

    def _new_server(self, *, data_dir=None, web_dir=None, allowed_origins=None):
        kwargs = {}
        if allowed_origins is not None:
            kwargs["allowed_origins"] = allowed_origins
        server, port = create_server(
            port=0,
            data_dir=data_dir if data_dir is not None else self.data_dir,
            web_dir=web_dir if web_dir is not None else self.web_dir,
            **kwargs,
        )
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        self._servers.append((server, thread))
        return server, port


# ---------------------------------------------------------------------------
# SEC-01：Host 校验 / 跨源默认拒绝 / 同源与白名单
# ---------------------------------------------------------------------------


class SecurityHardeningTests(_BaseFixCase):
    def test_cross_origin_requests_are_forbidden_without_side_effects(self):
        """所有 API 读/写/删/导出/预检/未知路径在非法 Origin 下一律 403 且无副作用。"""
        created = self.create_report(title="跨源测试报告")
        report_id = created["report"]["id"]
        rev = created["revision"]
        self.assertEqual(self._rev, rev)

        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        exports_dir = self.data_dir / "exports"
        exports_before = sorted(p.name for p in exports_dir.glob("*")) if exports_dir.is_dir() else []
        boot_before = self.call("GET", "/api/bootstrap")[0]

        port = self.port
        other_port = 5173 if port != 5173 else 5174
        origins = [
            "https://example.com",
            "http://localhost:5173",
            f"http://127.0.0.1:{other_port}",
            "http://127.0.0.1:1" if port != 1 else "http://127.0.0.1:2",
            "null",
            f"http://127.0.0.1:{port}.evil.example",
            "http://127.0.0.1.evil.example",
            f"https://127.0.0.1:{port}",
            f"http://127.0.0.1:{port}/",
        ]
        write_headers = {"If-Match": str(rev)}
        cases = [
            ("GET", "/api/health", None, None, None),
            ("GET", "/api/bootstrap", None, None, None),
            ("GET", "/api/reports", None, None, None),
            ("GET", f"/api/reports/{report_id}", None, None, None),
            ("GET", "/api/not-a-route", None, None, None),
            ("POST", "/api/export", {"reportId": report_id, "format": "json"}, None, None),
            ("POST", "/api/export", {"reportId": report_id, "format": "md"}, None, None),
            ("POST", "/api/open-folder", {"target": "exports"}, None, None),
            ("POST", "/api/open-folder", {"target": "data"}, None, None),
            ("PUT", "/api/project", {"title": "跨源篡改标题", "article": "跨源篡改正文。"}, None, write_headers),
            ("PUT", "/api/lexicon", {"entries": [make_lex_entry("跨源词", "action")]}, None, write_headers),
            ("POST", "/api/lexicon/reset", {}, None, write_headers),
            ("POST", "/api/demo", {}, None, write_headers),
            ("POST", "/api/check", {"project": make_project(title="跨源审校标题")}, None, write_headers),
            ("DELETE", f"/api/reports/{report_id}", None, None, write_headers),
            ("POST", "/api/reports/bulk-delete", {"ids": [report_id]}, None, write_headers),
            ("POST", "/api/not-a-route", {"x": 1}, None, None),
            ("PATCH", "/api/project", {"title": "PATCH 篡改"}, None, write_headers),
            ("PATCH", "/api/not-a-route", None, None, None),
            ("POST", "/api/health", {"x": 1}, None, None),
            ("OPTIONS", "/api/check", None, {"Access-Control-Request-Method": "POST"}, None),
            ("OPTIONS", "/api/project", None, {"Access-Control-Request-Method": "PUT"}, None),
            ("OPTIONS", "/api/not-a-route", None, None, None),
        ]
        with mock.patch.object(storage_module, "open_folder") as open_mock:
            for origin in origins:
                for method, path, body, extra, hdrs in cases:
                    headers = {"Origin": origin}
                    if extra:
                        headers.update(extra)
                    if hdrs:
                        headers.update(hdrs)
                    status, rh, payload = self.request(method, path, body=body, headers=headers)
                    label = f"{method} {path} Origin={origin!r}"
                    self.assertEqual(status, 403, f"{label} → {status}: {payload[:200]!r}")
                    self.assertNotIn("access-control-allow-origin", rh, label)
                    self.assertNotIn("access-control-allow-headers", rh, label)
                    data = _decode(payload)
                    self.assertEqual(data.get("code"), "cross_origin_forbidden", label)
                    self.assertTrue((data.get("error") or "").strip(), label)
            open_mock.assert_not_called()

        # 任何被拒请求都没有写盘 / 导出 / 改内存状态。
        self.assertEqual(state_path.read_bytes(), state_before, "跨源请求不得修改 state.json")
        self.assertEqual(
            sorted(p.name for p in exports_dir.glob("*")) if exports_dir.is_dir() else [],
            exports_before,
            "跨源 export 不得产生导出文件",
        )
        boot_after = self.call("GET", "/api/bootstrap")[0]
        self.assertEqual(boot_after["revision"], rev)
        self.assertEqual(boot_after["project"]["title"], boot_before["project"]["title"])
        self.assertEqual([r["id"] for r in boot_after["reports"]], [r["id"] for r in boot_before["reports"]])

    def test_same_origin_loopback_hosts_and_cors_echo(self):
        """同源（Origin == http://<Host>）回显确切 Origin；无 Origin 的非浏览器调用照常可用。"""
        port = self.port
        pairs = [
            (f"127.0.0.1:{port}", f"http://127.0.0.1:{port}"),
            (f"localhost:{port}", f"http://localhost:{port}"),
            (f"LOCALHOST:{port}", f"http://localhost:{port}"),
            (f"[::1]:{port}", f"http://[::1]:{port}"),
            ("localhost", "http://localhost"),
            ("[::1]", "http://[::1]"),
        ]
        for host, origin in pairs:
            status, rh, payload = self.request("GET", "/api/health", headers={"Origin": origin}, host=host)
            self.assertEqual(status, 200, f"{host} / {origin}: {payload[:200]!r}")
            self.assertEqual(_decode(payload)["ok"], True)
            self.assertEqual(rh.get("access-control-allow-origin"), origin)
            self.assertNotEqual(rh.get("access-control-allow-origin"), "*")
            self.assertIn("Origin", rh.get("vary", ""))
            self.assertIn("Content-Type", rh.get("access-control-allow-headers", ""))
            self.assertIn("If-Match", rh.get("access-control-allow-headers", ""))
            self.assertIn("If-Match", rh.get("access-control-allow-headers", ""))
            self.assertIn("PUT", rh.get("access-control-allow-methods", ""))
            self.assertIn("DELETE", rh.get("access-control-allow-methods", ""))

        # 无 Origin：不返回任何 CORS 头
        status, rh, payload = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertNotIn("access-control-allow-origin", rh)
        rev = _decode(payload)["revision"]
        self.assertEqual(rev, 0)

        # OPTIONS 预检：同源 → 204 + 回显 + 预检头
        for host, origin in [
            (f"127.0.0.1:{port}", f"http://127.0.0.1:{port}"),
            (f"localhost:{port}", f"http://localhost:{port}"),
            (f"[::1]:{port}", f"http://[::1]:{port}"),
            ("localhost", "http://localhost"),
        ]:
            status, rh, payload = self.request(
                "OPTIONS",
                "/api/check",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type, if-match",
                },
                host=host,
            )
            self.assertEqual(status, 204, f"OPTIONS {host} / {origin}: {payload[:200]!r}")
            self.assertEqual(payload, b"")
            self.assertEqual(rh.get("content-length"), "0")
            self.assertEqual(rh.get("access-control-allow-origin"), origin)
            self.assertIn("Origin", rh.get("vary", ""))
            self.assertIn("POST", rh.get("access-control-allow-methods", ""))
            self.assertIn("If-Match", rh.get("access-control-allow-headers", ""))

        # 同源写：Host=localhost:<port> + Origin=http://localhost:<port> → 200，revision +1，ETag 同步
        status, rh, payload = self.request(
            "PUT",
            "/api/project",
            body={"title": "同源写入", "article": "这是同源写入的正文。"},
            headers={"Origin": f"http://localhost:{port}", "If-Match": str(rev)},
            host=f"localhost:{port}",
        )
        self.assertEqual(status, 200, payload[:300])
        data = _decode(payload)
        self.assertEqual(data["revision"], rev + 1)
        self.assertEqual(data["project"]["title"], "同源写入")
        self.assertEqual(rh.get("access-control-allow-origin"), f"http://localhost:{port}")
        self.assertEqual(rh.get("etag"), f'"{rev + 1}"')

        # 无 Origin 写照常可用，且不带 CORS 头
        self._rev = rev + 1
        data2, rh2 = self.call("PUT", "/api/project", {"title": "无来源写入", "article": "这是无来源写入的正文。"})
        self.assertEqual(data2["revision"], rev + 2)
        self.assertNotIn("access-control-allow-origin", rh2)

        # 静态资源只校验 Host：非法 Origin 不报错也不回 CORS 头；Host 伪造则 403
        status, rh, payload = self.request("GET", "/", headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 200)
        self.assertNotIn("access-control-allow-origin", rh)
        self.assertIn("text/html", rh.get("content-type", ""))
        status, rh, payload = self.request("GET", "/", host="evil.example")
        self.assertEqual(status, 403)
        self.assertEqual(_decode(payload).get("code"), "invalid_host")
        self.assertNotIn("access-control-allow-origin", rh)

    def test_explicit_allowlist_echoes_origin_and_blocks_others(self):
        wl_dir = self.tmp / "data-allowlist"
        _server, port = self._new_server(
            data_dir=wl_dir,
            allowed_origins=["http://127.0.0.1:5173", "https://Dev.Example.Test/"],
        )
        boot = _decode(self.request("GET", "/api/bootstrap", port=port)[2])
        rev = boot["revision"]
        allowed = ["http://127.0.0.1:5173", "https://dev.example.test"]
        for origin in allowed:
            st, rh, payload = self.request("GET", "/api/health", port=port, headers={"Origin": origin})
            self.assertEqual(st, 200, payload[:200])
            self.assertEqual(rh.get("access-control-allow-origin"), origin)
            self.assertIn("origin", rh.get("vary", "").lower())
            self.assertIn("If-Match", rh.get("access-control-allow-headers", ""))
            self.assertNotEqual(rh.get("access-control-allow-origin"), "*")
            # 白名单 OPTIONS 预检 → 204，并回显确切 Origin
            st, rh, payload = self.request(
                "OPTIONS",
                "/api/check",
                port=port,
                headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
            )
            self.assertEqual(st, 204, payload[:200])
            self.assertEqual(rh.get("access-control-allow-origin"), origin)

        # 白名单写：允许的来源可用，且回显确切 Origin / Vary
        allow_1 = allowed[0]
        st, rh, payload = self.request(
            "PUT",
            "/api/project",
            port=port,
            body={"title": "白名单写入", "article": "这是白名单写入的正文。"},
            headers={"Origin": allow_1, "If-Match": str(rev)},
        )
        self.assertEqual(st, 200, payload[:300])
        data = _decode(payload)
        self.assertEqual(data["revision"], rev + 1)
        self.assertEqual(rh.get("access-control-allow-origin"), allow_1)
        self.assertIn("origin", rh.get("vary", "").lower())
        self.assertEqual(rh.get("etag"), f'"{rev + 1}"')

        blocked = [
            "http://127.0.0.1:5174",
            "http://127.0.0.1:5175",
            "http://localhost:5173",
            "http://127.0.0.1:5173.evil.example",
            "https://127.0.0.1:5173",
            "http://evil.example",
            "null",
            "https://dev.example.test:443",
            "http://dev.example.test",
            "http://127.0.0.1:5173/",
        ]
        for origin in blocked:
            st, rh, payload = self.request("GET", "/api/health", port=port, headers={"Origin": origin})
            label = f"ORIGIN={origin!r}"
            self.assertEqual(st, 403, f"{label}: {payload[:200]!r}")
            self.assertEqual(_decode(payload).get("code"), "cross_origin_forbidden", label)
            self.assertNotIn("access-control-allow-origin", rh, label)

        # 白名单 Origin + 非法 Host：仍必须被 Host 校验拒绝，且不能回显 CORS
        st, rh, payload = self.request(
            "GET", "/api/health", port=port, headers={"Origin": allow_1}, host="evil.example"
        )
        self.assertEqual(st, 403)
        self.assertEqual(_decode(payload).get("code"), "invalid_host")
        self.assertNotIn("access-control-allow-origin", rh)

    def test_env_allowlist_and_wildcard_is_never_allowed(self):
        with mock.patch.dict(
            os.environ,
            {"ZHANGFA_ALLOWED_ORIGINS": "http://127.0.0.1:5173, https://Dev.Example.Test/"},
        ):
            _server, port = self._new_server(data_dir=self.tmp / "data-env-allow")
            st, rh, _ = self.request("GET", "/api/health", port=port, headers={"Origin": "http://127.0.0.1:5173"})
            self.assertEqual(st, 200)
            self.assertEqual(rh.get("access-control-allow-origin"), "http://127.0.0.1:5173")
            st, rh, payload = self.request(
                "GET", "/api/health", port=port, headers={"Origin": "https://dev.example.test"}
            )
            self.assertEqual(st, 200, payload[:200])
            self.assertEqual(rh.get("access-control-allow-origin"), "https://dev.example.test")
            for origin in ("http://localhost:5173", "http://127.0.0.1:5174", "https://evil.example"):
                st, rh, payload = self.request("GET", "/api/health", port=port, headers={"Origin": origin})
                self.assertEqual(st, 403, f"环境变量白名单不应放行 {origin!r}")
                self.assertNotIn("access-control-allow-origin", rh)
            # 无 Origin 调用照常
            st, _rh, _payload = self.request("GET", "/api/health", port=port)
            self.assertEqual(st, 200)

        # 通配符永远不等于允许：`*` 被忽略，Origin: * 与任意站点一律 403
        with mock.patch.dict(os.environ, {"ZHANGFA_ALLOWED_ORIGINS": "*"}):
            _server, port = self._new_server(data_dir=self.tmp / "data-env-star")
            for origin in ("*", "http://127.0.0.1:5173", "http://localhost:5173", "https://example.com"):
                st, rh, payload = self.request("GET", "/api/health", port=port, headers={"Origin": origin})
                self.assertEqual(st, 403, f"Origin={origin!r} 不应被允许")
                self.assertEqual(_decode(payload).get("code"), "cross_origin_forbidden")
                self.assertNotIn("access-control-allow-origin", rh)

        normalized = server_module._normalize_allowed_origins(
            ["*", "http://A.test:1/", "http://a.test:1", "file://x", "http://x/y", "null", " https://B.test "]
        )
        self.assertEqual(normalized, frozenset({"http://a.test:1", "https://b.test"}))

    def test_host_header_validation_rejects_dns_rebinding_and_malformed_hosts(self):
        port = self.port
        created = self.create_report(title="Host 测试报告")
        rev = created["revision"]
        self._rev = rev
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        boot_before = self.call("GET", "/api/bootstrap")[0]

        bad_hosts = [
            "evil.example",
            f"127.0.0.1.{port}.evil.example",
            f"evil.example:{port}",
            "127.0.0.2",
            "0.0.0.0",
            "169.254.169.254",
            "localhost.",
            f"localhost:{port}:80",
            f"127.0.0.1:{port}@evil.example",
            f"127.0.0.1:{port}.evil.example",
            "127.0.0.1:0",
            "127.0.0.1:65536",
            "127.0.0.1:abc",
            "[::2]:80",
            "[::1",
            "localhost: 80",
            "127.0.0.1, evil.example",
            "",
        ]
        for host in bad_hosts:
            for origin in (None, f"http://{host}" if host else "http://evil.example"):
                headers = {"Origin": origin} if origin else {}
                status, rh, payload = self.request("GET", "/api/bootstrap", headers=headers, host=host)
                label = f"Host={host!r} Origin={origin!r}"
                self.assertEqual(status, 403, f"{label} → {status}: {payload[:200]!r}")
                self.assertEqual(_decode(payload).get("code"), "invalid_host", label)
                self.assertNotIn("access-control-allow-origin", rh, label)

        # 代表性命中：静态资源 / 写 / 删 / 预检 都必须在副作用前被 Host 校验拦下
        origin_ok = f"http://127.0.0.1:{port}"
        for host in ("evil.example", "127.0.0.2", "127.0.0.1:65536"):
            checks = [
                ("GET", "/", None, None),
                ("GET", "/assets/app.js", None, None),
                ("PUT", "/api/project", {"title": "Host 篡改", "article": "Host 篡改正文。"}, {"If-Match": str(rev)}),
                ("POST", "/api/check", {"project": make_project(title="Host 篡改审校")}, {"If-Match": str(rev)}),
                ("DELETE", f"/api/reports/{created['report']['id']}", None, {"If-Match": str(rev)}),
                ("OPTIONS", "/api/check", None, {"Access-Control-Request-Method": "POST"}),
            ]
            for method, path, body, hdrs in checks:
                headers = {"Origin": origin_ok}
                if hdrs:
                    headers.update(hdrs)
                status, rh, payload = self.request(method, path, body=body, headers=headers, host=host)
                label = f"Host={host!r} {method} {path}"
                self.assertEqual(status, 403, f"{label} → {status}: {payload[:200]!r}")
                self.assertEqual(_decode(payload).get("code"), "invalid_host", label)
                self.assertNotIn("access-control-allow-origin", rh, label)

        # 原始 socket：重复 Host / 缺失 Host → 403 invalid_host；单个合法 Host → 200
        def raw_get(host_lines: str) -> bytes:
            request = f"GET /api/bootstrap HTTP/1.1\r\n{host_lines}Connection: close\r\n\r\n".encode("ascii")
            return _raw_exchange(port, request)

        resp = raw_get(f"Host: 127.0.0.1:{port}\r\nHost: 127.0.0.1:{port}\r\n")
        self.assertTrue(resp.startswith(b"HTTP/1.1 403"), resp[:200])
        self.assertIn(b"invalid_host", resp)
        self.assertNotIn(b"access-control-allow-origin", resp.lower())

        resp = raw_get("")
        self.assertTrue(resp.startswith(b"HTTP/1.1 403") or resp == b"", f"缺失 Host 应被拒绝：{resp[:200]!r}")
        if resp:
            self.assertIn(b"invalid_host", resp)

        resp = raw_get(f"Host: 127.0.0.1:{port}\r\n")
        self.assertTrue(resp.startswith(b"HTTP/1.1 200"), resp[:200])
        self.assertIn(b'"revision"', resp)

        # 不产生任何副作用
        self.assertEqual(state_path.read_bytes(), state_before, "Host 伪造请求不得修改 state.json")
        boot_after = self.call("GET", "/api/bootstrap")[0]
        self.assertEqual(boot_after["revision"], rev)
        self.assertEqual(boot_after["project"]["title"], boot_before["project"]["title"])
        self.assertEqual([r["id"] for r in boot_after["reports"]], [r["id"] for r in boot_before["reports"]])


# ---------------------------------------------------------------------------
# DATA-01：端口独占
# ---------------------------------------------------------------------------


class PortExclusivityTests(_BaseFixCase):
    def test_socket_flags_disable_address_reuse(self):
        self.assertIs(server_module.ZhangfaHTTPServer.allow_reuse_address, False)
        self.assertIs(server_module.ZhangfaHTTPServer.allow_reuse_port, False)
        self.assertIs(server_module.ZhangfaHTTPServer.daemon_threads, True)
        self.assertIs(self.server.allow_reuse_address, False)
        self.assertIs(self.server.allow_reuse_port, False)

    def test_second_instance_on_same_port_cannot_bind(self):
        other = self.tmp / "data-second-bind"
        with self.assertRaises(OSError):
            create_server(port=self.port, data_dir=other, web_dir=self.web_dir)
        self.assertFalse((other / "state.json").exists(), "绑定失败时不得初始化/改动第二份数据目录")
        status, _hdrs, payload = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200, msg=payload[:200])
        self.assertEqual(_decode(payload)["revision"], 0)

        # 关闭原实例后同一固定端口可重新绑定（证明失败只因独占，而非端口永久不可用）
        server, port = self.server, self.port
        self.stop_server(server)
        new_server, new_port = create_server(port=port, data_dir=self.data_dir, web_dir=self.web_dir)
        try:
            self.assertEqual(new_port, port)
        finally:
            new_server.server_close()

    def test_app_exits_nonzero_when_port_is_taken(self):
        other = self.tmp / "data-port-conflict"
        proc = _start_app(other, port=self.port)
        try:
            out, err = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate(timeout=10)
            self.fail(f"端口冲突时 app.py 未退出：stdout={out!r} stderr={err!r}")
        self.assertNotEqual(proc.returncode, 0, f"stdout={out!r} stderr={err!r}")
        self.assertIn("无法在端口", err or "", f"stderr={err!r}")
        self.assertIn(str(self.port), err or "")
        self.assertFalse((other / "state.json").exists(), "端口冲突时不得改动数据目录")
        self.assertFalse((other / "runtime.json").exists(), "端口冲突时不得写 runtime.json")
        status, _hdrs, _payload = self.request("GET", "/api/health")
        self.assertEqual(status, 200, "原实例必须继续正常服务")


# ---------------------------------------------------------------------------
# DATA-02：revision / If-Match 契约
# ---------------------------------------------------------------------------


class RevisionContractTests(_BaseFixCase):
    def _assert_error_shape(self, data, *, code: str, revision: int):
        self.assertIsInstance(data, dict)
        self.assertTrue((data.get("error") or "").strip(), f"错误响应缺少 error：{data!r}")
        self.assertRegex(data["error"], r"[\u4e00-\u9fff]", "错误提示应为中文")
        self.assertEqual(data.get("code"), code, data)
        self.assertIs(type(data.get("revision")), int, data)
        self.assertEqual(data["revision"], revision, data)

    def test_bootstrap_reports_revision_and_etag(self):
        status, hdrs, payload = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        data = _strict_json_loads(payload.decode("utf-8"))
        self.assertIs(type(data["revision"]), int)
        self.assertEqual(data["revision"], 0)
        self.assertEqual(hdrs.get("etag"), '"0"')
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        for key in ("project", "lexicon", "reports", "meta"):
            self.assertIn(key, data)
        self.assertEqual(self.read_state()["revision"], 0)

    def test_missing_invalid_and_stale_if_match_are_rejected_without_side_effects(self):
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        project_body = {"title": "不应被写入的标题", "article": "不应被写入的正文。"}
        write_cases = [
            ("PUT", "/api/project", project_body),
            ("PUT", "/api/lexicon", {"entries": [make_lex_entry("缺头词", "action")]}),
            ("POST", "/api/lexicon/reset", {}),
            ("POST", "/api/demo", {}),
            ("POST", "/api/check", {"project": make_project(title="不应被审校")}),
            ("DELETE", "/api/reports/missing-report-id", None),
            ("POST", "/api/reports/bulk-delete", {"ids": ["missing-report-id"]}),
        ]

        # 缺失 If-Match → 428 revision_required + 当前 revision
        for method, path, body in write_cases:
            status, _hdrs, payload = self.request(method, path, body=body)
            self.assertEqual(status, 428, f"{method} {path}: {payload[:200]!r}")
            self._assert_error_shape(_decode(payload), code="revision_required", revision=0)

        # 格式非法 → 400 revision_invalid + 当前 revision
        invalid_values = ["abc", "", "*", "1, 2", "-1", "1.0", '"1" extra', "W/", '"3', "3" , "0x1", "NaN"]
        for value in invalid_values:
            status, _hdrs, payload = self.request(
                "PUT", "/api/project", body=project_body, headers={"If-Match": value}
            )
            label = f"If-Match={value!r}"
            if value == "3":
                # "3" 格式合法但与当前 revision 0 不匹配 → 409
                self.assertEqual(status, 409, f"{label}: {payload[:200]!r}")
                self._assert_error_shape(_decode(payload), code="revision_conflict", revision=0)
                continue
            self.assertEqual(status, 400, f"{label}: {payload[:200]!r}")
            self._assert_error_shape(_decode(payload), code="revision_invalid", revision=0)

        # 不匹配（格式合法）→ 409 revision_conflict + 当前 revision；7 个端点全部覆盖
        for method, path, body in write_cases:
            status, _hdrs, payload = self.request(method, path, body=body, headers={"If-Match": "999"})
            self.assertEqual(status, 409, f"{method} {path}: {payload[:200]!r}")
            self._assert_error_shape(_decode(payload), code="revision_conflict", revision=0)

        # 全部被拒：磁盘字节不变、无备份产生、revision 仍为 0
        self.assertEqual(state_path.read_bytes(), state_before, "428/400/409 不得写盘")
        self.assertEqual(list(self.data_dir.glob("state.corrupt-*")), [], "revision 校验失败不应触发修复备份")
        status, _hdrs, payload = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(_decode(payload)["revision"], 0)

    def test_successful_mutations_advance_revision_and_survive_restart(self):
        state_path = self.data_dir / "state.json"
        seen_revisions = [0]

        def check_success(data, hdrs, expected_rev, label):
            self.assertEqual(data.get("revision"), expected_rev, f"{label}: {data.get('revision')!r}")
            self.assertIs(type(data.get("revision")), int)
            self.assertEqual(hdrs.get("etag"), f'"{expected_rev}"', f"{label} ETag")
            self.assertEqual(self.read_state()["revision"], expected_rev, f"{label} state revision")
            seen_revisions.append(expected_rev)

        # 1) PUT /api/project（数字 If-Match）
        data, hdrs = self.call(
            "PUT",
            "/api/project",
            {"title": "修订一", "article": "这是修订一的正文。"},
            headers={"If-Match": "0"},
        )
        check_success(data, hdrs, 1, "PUT project")
        self.assertEqual(data["project"]["title"], "修订一")
        self.assertEqual(self.read_state()["project"]["title"], "修订一")
        self.assertEqual(self.read_state()["revision"], 1)

        # 2) PUT /api/lexicon（带引号 If-Match）
        entries = [make_lex_entry("自有词甲", "action"), make_lex_entry("自有词乙", "scene")]
        data, hdrs = self.call("PUT", "/api/lexicon", {"entries": entries}, headers={"If-Match": '"1"'})
        check_success(data, hdrs, 2, "PUT lexicon")
        self.assertEqual(len(data["lexicon"]), 2)
        self.assertEqual([e["word"] for e in data["lexicon"]], ["自有词甲", "自有词乙"])
        self.assertEqual(len(self.read_state()["lexicon"]), 2)

        # 3) POST /api/lexicon/reset
        data, hdrs = self.call("POST", "/api/lexicon/reset", {})
        check_success(data, hdrs, 3, "reset lexicon")
        self.assertEqual(self.read_state()["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)
        self.assertGreaterEqual(len(data["lexicon"]), 1600)

        # 4) POST /api/demo
        data, hdrs = self.call("POST", "/api/demo", {})
        check_success(data, hdrs, 4, "demo")
        self.assertNotEqual(data["project"]["title"], "修订一")
        self.assertEqual(self.read_state()["project"]["title"], data["project"]["title"])

        # 5) POST /api/check
        data, hdrs = self.call("POST", "/api/check", {"project": make_project(title="修订一审校")})
        check_success(data, hdrs, 5, "check")
        report = data["report"]
        self.assertEqual(report["projectTitle"], "修订一审校")
        self.assertEqual(len(data["reports"]), 1)
        self.assertEqual(data["project"]["title"], "修订一审校")
        self.assertEqual(self.read_state()["project"]["title"], "修订一审校")
        self.assertEqual(len(self.read_state()["reports"]), 1)

        # 6) DELETE /api/reports/<id>（带引号 If-Match）
        data, hdrs = self.call("DELETE", f"/api/reports/{report['id']}", headers={"If-Match": '"5"'})
        check_success(data, hdrs, 6, "DELETE report")
        self.assertIs(data["ok"], True)
        self.assertEqual(data["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])

        # 删除不存在的报告：404，不消耗 revision、不写盘
        rev_before = self.read_state()["revision"]
        state_before = state_path.read_bytes()
        status, _hdrs, payload = self.request(
            "DELETE", "/api/reports/not-exist-id", headers={"If-Match": str(rev_before)}
        )
        self.assertEqual(status, 404, payload[:200])
        self.assertEqual(state_path.read_bytes(), state_before)
        self.assertEqual(self.read_state()["revision"], rev_before)

        # 7) POST /api/reports/bulk-delete：先造两条报告，再混合删除（含不存在 id）
        first = self.create_report(title="批量一")
        second = self.create_report(title="批量二")
        expected_title = second["project"]["title"]
        rev = second["revision"]
        self.assertEqual(rev, 8, "两次 check 应各 +1")
        first_id = first["report"]["id"]
        second_id = second["report"]["id"]
        # 命中 0 条：200、deleted=0、不 bump revision、不写盘
        state_before = state_path.read_bytes()
        data, hdrs = self.call("POST", "/api/reports/bulk-delete", {"ids": ["missing-id", "another-missing"]})
        self.assertEqual(data["deleted"], 0)
        self.assertEqual(data["deletedIds"], [])
        self.assertEqual(data["revision"], rev)
        self.assertEqual(hdrs.get("etag"), f'"{rev}"')
        self.assertEqual(state_path.read_bytes(), state_before, "bulk-delete 命中 0 条不应写盘")
        # 混合删除：deletedIds 只含真实命中的 id，新 revision = rev + 1
        data, hdrs = self.call(
            "POST",
            "/api/reports/bulk-delete",
            {"ids": [first_id, "missing-id", second_id, first_id]},
        )
        check_success(data, hdrs, rev + 1, "bulk-delete")
        self.assertEqual(data["deleted"], 2)
        self.assertEqual(set(data["deletedIds"]), {first_id, second_id})
        self.assertEqual(data["reports"], [])
        self.assertEqual(self.read_state()["reports"], [])
        final_rev = rev + 1

        # 重启后 revision 与数据保持一致；旧 revision 的写请求仍被 409 拒绝；新 revision 可写
        self.stop_server()
        self.start_server()
        status, hdrs, payload = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        boot = _strict_json_loads(payload.decode("utf-8"))
        self.assertEqual(boot["revision"], final_rev)
        self.assertEqual(hdrs.get("etag"), f'"{final_rev}"')
        self.assertEqual(boot["project"]["title"], expected_title)
        self.assertEqual(boot["reports"], [])
        self.assertEqual(self.read_state()["revision"], final_rev)

        status, _hdrs, payload = self.request(
            "PUT",
            "/api/project",
            body={"title": "重启后以旧 revision 写", "article": "应当被 409 拒绝。"},
            headers={"If-Match": str(final_rev - 1)},
        )
        self.assertEqual(status, 409, payload[:200])
        self._assert_error_shape(_decode(payload), code="revision_conflict", revision=final_rev)
        self.assertEqual(self.read_state()["project"]["title"], expected_title)

        self._rev = final_rev
        data, _hdrs = self.call("PUT", "/api/project", {"title": "重启后新 revision 写入", "article": "重启后的正文。"})
        self.assertEqual(data["revision"], final_rev + 1)
        self.assertEqual(self.read_state()["project"]["title"], "重启后新 revision 写入")
        self.assertEqual(self.read_state()["revision"], final_rev + 1)

    def test_old_state_without_revision_defaults_to_zero(self):
        old_dir = (self.tmp / "data-old-rev").resolve()
        store = Storage(old_dir)
        store.set_project(make_project(title="旧版数据标题"), expected_revision=0)
        raw = json.loads((old_dir / "state.json").read_text(encoding="utf-8"))
        raw.pop("revision", None)
        (old_dir / "state.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

        _server, port = self._new_server(data_dir=old_dir)
        status, hdrs, payload = self.request("GET", "/api/bootstrap", port=port)
        self.assertEqual(status, 200, payload[:200])
        data = _decode(payload)
        self.assertEqual(data["revision"], 0)
        self.assertEqual(data["project"]["title"], "旧版数据标题")
        self.assertEqual(hdrs.get("etag"), '"0"')
        self.assertEqual(list(old_dir.glob("state.corrupt-*")), [], "缺 revision 属正常旧数据，不应备份为损坏")

        status, _hdrs, payload = self.request(
            "PUT",
            "/api/project",
            port=port,
            body={"title": "旧版数据再次写入", "article": "旧版数据再次写入的正文。"},
            headers={"If-Match": "0"},
        )
        self.assertEqual(status, 200, payload[:300])
        self.assertEqual(_decode(payload)["revision"], 1)
        saved = json.loads((old_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(saved["project"]["title"], "旧版数据再次写入")
        self.assertEqual(saved["lexiconSeedVersion"], DEFAULT_LEXICON_VERSION)

    def test_invalid_revision_values_are_repaired_and_backed_up(self):
        for index, bad in enumerate(("5", -1, True, "NaN")):
            with self.subTest(bad=bad):
                d = (self.tmp / f"data-badrev-{index}").resolve()
                store = Storage(d)
                store.set_project(make_project(title="坏 revision 前的标题"), expected_revision=0)
                state_path = d / "state.json"
                raw = json.loads(state_path.read_text(encoding="utf-8"))
                raw["revision"] = bad
                state_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
                original = state_path.read_bytes()

                _server, port = self._new_server(data_dir=d)
                status, _hdrs, payload = self.request("GET", "/api/bootstrap", port=port)
                self.assertEqual(status, 200, f"revision={bad!r}: {payload[:200]!r}")
                data = _decode(payload)
                self.assertEqual(data["revision"], 0, f"revision={bad!r} 应回退为 0")
                self.assertEqual(data["project"]["title"], "坏 revision 前的标题", "未受影响的数据必须保留")
                backups = list(d.glob("state.corrupt-*.json"))
                self.assertEqual(len(backups), 1, f"revision={bad!r} 修复前应备份原文件")
                self.assertEqual(backups[0].read_bytes(), original)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["revision"], 0)
                self.assertEqual(saved["project"]["title"], "坏 revision 前的标题")


# ---------------------------------------------------------------------------
# DATA-02：data-dir 单实例（DataDirLock + 真实 app.py 子进程）
# ---------------------------------------------------------------------------


class DataDirLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.gettempdir()) / f"zhangfa-datadir-lock-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.tmp.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_lock_is_exclusive_and_released(self):
        first = DataDirLock(self.tmp)
        first.acquire()
        try:
            self.assertTrue((self.tmp / LOCK_NAME).exists())
            second = DataDirLock(self.tmp)
            with self.assertRaises(DataDirBusyError) as ctx:
                second.acquire()
            self.assertEqual(ctx.exception.code, "data_dir_in_use")
            self.assertEqual(ctx.exception.status, 409)
            self.assertIn("该数据目录已被另一个实例使用", str(ctx.exception))
            # acquire 失败后不应残留 fd 持有
            self.assertIsNone(second._fd)
        finally:
            first.release()

        third = DataDirLock(self.tmp)
        third.acquire()
        try:
            self.assertIsNotNone(third._fd)
        finally:
            third.release()
        self.assertTrue((self.tmp / LOCK_NAME).exists(), "锁文件保留，不靠删除文件释放")
        # 重复 release 幂等
        third.release()

    def test_stale_lock_file_does_not_block(self):
        lock_path = self.tmp / LOCK_NAME
        lock_path.write_bytes(b"999999\nstale-lock-from-crashed-process\n")
        lock = DataDirLock(self.tmp)
        lock.acquire()
        try:
            self.assertIsNotNone(lock._fd)
        finally:
            lock.release()
        # 进程内可重复获取（模拟退出后再次启动）
        again = DataDirLock(self.tmp)
        again.acquire()
        again.release()


class AppSingleInstanceTests(_BaseFixCase):
    def test_second_app_instance_same_data_dir_exits_nonzero_without_touching_data(self):
        app_dir = (self.tmp / "app-data").resolve()
        first = _start_app(app_dir)
        second = None
        try:
            runtime = _wait_app_ready(first, app_dir)
            port = runtime["port"]
            self.assertEqual(runtime["pid"], first.pid)
            self.assertEqual(runtime["version"], APP_VERSION)
            self.assertEqual(runtime["mode"], "no-window")

            # 版本随 APP_VERSION（/api/health 与 bootstrap meta.version 同源）；
            # bootstrap meta.engineVersion 为评分引擎版本（供前端识别旧规则报告）
            health = _decode(self.request("GET", "/api/health", port=port)[2])
            self.assertEqual(health["version"], APP_VERSION)
            self.assertEqual(set(health.keys()), {"ok", "name", "version"}, "health 不新增 engineVersion")
            boot = _decode(self.request("GET", "/api/bootstrap", port=port)[2])
            self.assertEqual(boot["meta"]["version"], APP_VERSION)
            self.assertEqual(boot["meta"]["engineVersion"], ENGINE_VERSION)
            self.assertEqual(boot["meta"]["engineVersion"], engine_module.ENGINE_VERSION)
            self.assertEqual(boot["revision"], 0)

            # 首个实例写入 revision 1
            status, _hdrs, payload = self.request(
                "PUT",
                "/api/project",
                port=port,
                body={"title": "首个实例写入", "article": "这是首个实例写入的正文。"},
                headers={"If-Match": "0"},
            )
            self.assertEqual(status, 200, payload[:300])
            self.assertEqual(_decode(payload)["revision"], 1)

            state_before = (app_dir / "state.json").read_bytes()
            runtime_before = (app_dir / "runtime.json").read_bytes()

            # 第二实例：同 data-dir → 明确报错并非零退出，绝不先改数据
            second = _start_app(app_dir)
            try:
                out, err = second.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                second.kill()
                out, err = second.communicate(timeout=10)
                self.fail(f"同数据目录第二实例未退出：stdout={out!r} stderr={err!r}")
            self.assertNotEqual(second.returncode, 0, f"stdout={out!r} stderr={err!r}")
            self.assertIn("该数据目录已被另一个实例使用", err or "", f"stderr={err!r}")
            self.assertEqual((app_dir / "state.json").read_bytes(), state_before, "第二实例不得改动 state.json")
            self.assertEqual((app_dir / "runtime.json").read_bytes(), runtime_before, "第二实例不得覆盖 runtime.json")
            self.assertEqual(list(app_dir.glob("state.corrupt-*")), [], "第二实例不得触发修复/备份")

            # 第一实例仍正常服务
            boot2 = self.call("GET", "/api/bootstrap", port=port)[0]
            self.assertEqual(boot2["revision"], 1)
            self.assertEqual(boot2["project"]["title"], "首个实例写入")
        finally:
            if second is not None and second.poll() is None:
                _stop_app(second)
            _stop_app(first)

        # 第一实例退出（锁随进程释放）后：同数据目录可再次启动，revision 与数据保持
        third = _start_app(app_dir)
        try:
            runtime3 = _wait_app_ready(third, app_dir)
            self.assertEqual(runtime3["pid"], third.pid)
            health3 = _decode(self.request("GET", "/api/health", port=runtime3["port"])[2])
            self.assertEqual(health3["version"], APP_VERSION)
            boot3 = _decode(self.request("GET", "/api/bootstrap", port=runtime3["port"])[2])
            self.assertEqual(boot3["revision"], 1)
            self.assertEqual(boot3["project"]["title"], "首个实例写入")
            self.assertEqual(boot3["meta"]["version"], APP_VERSION)
            self.assertEqual(boot3["meta"]["engineVersion"], ENGINE_VERSION)

            # 第三个实例持有锁期间，第四个实例仍被拒
            fourth = _start_app(app_dir)
            try:
                out4, err4 = fourth.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                fourth.kill()
                out4, err4 = fourth.communicate(timeout=10)
                self.fail(f"第四实例未退出：stdout={out4!r} stderr={err4!r}")
            self.assertNotEqual(fourth.returncode, 0)
            self.assertIn("该数据目录已被另一个实例使用", err4 or "", f"stderr={err4!r}")
            self.assertEqual(_decode(self.request("GET", "/api/bootstrap", port=runtime3["port"])[2])["revision"], 1)
        finally:
            _stop_app(third)


# ---------------------------------------------------------------------------
# keep-alive：提前拒绝排空 body / OPTIONS 带 body
# ---------------------------------------------------------------------------


class KeepAliveRegressionTests(_BaseFixCase):
    def _reset_after_early_reject(self, conn, first_sock, label):
        self.assertIsNotNone(conn.sock, f"{label} 后连接被关闭，未能保持 keep-alive")
        self.assertIs(conn.sock, first_sock, f"{label} 后换了新连接，证明旧连接被关闭")
        status, _hdrs, payload = _http_request(self.port, "GET", "/api/bootstrap", conn=conn)
        self.assertEqual(status, 200, f"{label} 后同连接 GET 应 200：{payload[:200]!r}")
        self.assertEqual(_decode(payload)["revision"], 0)

    def test_stale_put_409_then_same_connection_get_bootstrap(self):
        """真实浏览器复现路径：stale PUT（带 JSON body，If-Match 旧值）→409→同连接 GET=200。"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            status, _hdrs, payload = _http_request(self.port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200)
            self.assertEqual(_decode(payload)["revision"], 0)
            first_sock = conn.sock
            self.assertIsNotNone(first_sock)

            body1 = {"title": "先写入", "article": "这是先写入的正文。"}
            status, hdrs, payload = _http_request(
                self.port, "PUT", "/api/project", body=body1, headers={"If-Match": '"0"'}, conn=conn
            )
            self.assertEqual(status, 200, payload[:200])
            self.assertEqual(_decode(payload)["revision"], 1)

            stale_body = {
                "title": "未保存的旧页面标题",
                "article": "【本地未保存】" * 600,
                "revision": 0,
            }
            status, hdrs, payload = _http_request(
                self.port, "PUT", "/api/project", body=stale_body, headers={"If-Match": '"0"'}, conn=conn
            )
            data = _decode(payload)
            self.assertEqual(status, 409, payload[:300])
            self.assertEqual(data.get("code"), "revision_conflict")
            self.assertEqual(data.get("revision"), 1)
            self.assertNotEqual(hdrs.get("connection", "").lower(), "close", "未超限的 body 应排空后保持 keep-alive")
            self.assertIs(conn.sock, first_sock, "409 后必须仍是同一条连接")

            # 关键回归：同连接 GET bootstrap 必须是 200，而非 400（旧 bug：body 残留成请求行）
            status, _hdrs, payload = _http_request(self.port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200, payload[:300])
            self.assertIs(conn.sock, first_sock)
            data = _decode(payload)
            self.assertEqual(data["revision"], 1)
            self.assertEqual(data["project"]["title"], "先写入", "stale 写入不得生效")
            self.assertNotIn("未保存的旧页面标题", data["project"]["title"])

            # 同连接再写一次（带引号/裸数字都接受）
            status, _hdrs, payload = _http_request(
                self.port,
                "PUT",
                "/api/project",
                body={"title": "第二次写入", "article": "第二次写入的正文。"},
                headers={"If-Match": "1"},
                conn=conn,
            )
            self.assertEqual(status, 200, payload[:200])
            self.assertEqual(_decode(payload)["revision"], 2)
            self.assertIs(conn.sock, first_sock)
        finally:
            conn.close()

    def test_keepalive_after_428_400_405_403_and_404_with_body(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            status, _hdrs, payload = _http_request(self.port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200)
            first_sock = conn.sock
            body = {"title": "不应生效", "article": "不应生效的正文。" * 200}

            # 428：缺 If-Match，带 JSON body
            status, _hdrs, payload = _http_request(self.port, "PUT", "/api/project", body=body, conn=conn)
            self.assertEqual(status, 428, payload[:200])
            self.assertEqual(_decode(payload).get("code"), "revision_required")
            self._reset_after_early_reject(conn, first_sock, "428")

            # 400：If-Match 格式非法，带 JSON body
            status, _hdrs, payload = _http_request(
                self.port, "PUT", "/api/project", body=body, headers={"If-Match": "abc"}, conn=conn
            )
            self.assertEqual(status, 400, payload[:200])
            self.assertEqual(_decode(payload).get("code"), "revision_invalid")
            self._reset_after_early_reject(conn, first_sock, "400")

            # 405：POST /api/bootstrap，带 body
            status, _hdrs, payload = _http_request(self.port, "POST", "/api/bootstrap", body={"x": 1}, conn=conn)
            self.assertEqual(status, 405, payload[:200])
            self._reset_after_early_reject(conn, first_sock, "405")

            # 403：跨源 PUT（带 body + 当前 If-Match），不得回 CORS 头
            status, rh, payload = _http_request(
                self.port,
                "PUT",
                "/api/project",
                body=body,
                headers={"Origin": "https://evil.example", "If-Match": "0"},
                conn=conn,
            )
            self.assertEqual(status, 403, payload[:200])
            self.assertEqual(_decode(payload).get("code"), "cross_origin_forbidden")
            self.assertNotIn("access-control-allow-origin", rh)
            self._reset_after_early_reject(conn, first_sock, "403")

            # 404：export 未知报告，带 body
            status, _hdrs, payload = _http_request(
                self.port,
                "POST",
                "/api/export",
                body={"reportId": "missing-report", "format": "json"},
                conn=conn,
            )
            self.assertEqual(status, 404, payload[:200])
            self._reset_after_early_reject(conn, first_sock, "404")

            # 400：body 非 JSON（已带正确 If-Match，body 被读取路径消费）
            status, _hdrs, payload = _http_request(
                self.port, "PUT", "/api/project", raw=b"{not-json" * 50, headers={"If-Match": "0"}, conn=conn
            )
            self.assertEqual(status, 400, payload[:200])
            self._reset_after_early_reject(conn, first_sock, "bad-json")
        finally:
            conn.close()

    def test_options_with_body_then_get_on_same_connection(self):
        """合法 OPTIONS 可能带 body（Content-Length）：204 前必须排空，下一条同连接请求不得串流。"""
        port = self.port
        origin = f"http://127.0.0.1:{port}"
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200)
            first_sock = conn.sock

            # 合法同源 OPTIONS + 非空 body → 204，连接保持；随后同连接 GET=200
            options_body = {"probe": "x" * 2048}
            status, rh, payload = _http_request(
                port,
                "OPTIONS",
                "/api/project",
                body=options_body,
                headers={"Origin": origin, "Access-Control-Request-Method": "PUT"},
                conn=conn,
            )
            self.assertEqual(status, 204, payload[:200])
            self.assertEqual(payload, b"")
            self.assertEqual(rh.get("content-length"), "0")
            self.assertEqual(rh.get("access-control-allow-origin"), origin)
            self.assertNotEqual(rh.get("connection", "").lower(), "close")
            self.assertIs(conn.sock, first_sock, "带 body 的合法 OPTIONS 后连接应保持 keep-alive")
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200, payload[:300])
            self.assertIs(conn.sock, first_sock)
            self.assertEqual(_decode(payload)["revision"], 0)

            # 非法 Origin 的 OPTIONS + body → 403，body 排空；同连接 GET 仍 200
            status, rh, payload = _http_request(
                port,
                "OPTIONS",
                "/api/project",
                body=options_body,
                headers={"Origin": "https://evil.example"},
                conn=conn,
            )
            self.assertEqual(status, 403, payload[:200])
            self.assertEqual(_decode(payload).get("code"), "cross_origin_forbidden")
            self.assertNotIn("access-control-allow-origin", rh)
            self.assertIs(conn.sock, first_sock)
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200, payload[:300])
            self.assertEqual(_decode(payload)["revision"], 0)

            # 无 Origin 的 OPTIONS + body 也合法（非浏览器预检）→ 204 → GET 200
            status, rh, payload = _http_request(port, "OPTIONS", "/api/health", body={"probe": 1}, conn=conn)
            self.assertEqual(status, 204, payload[:200])
            self.assertNotIn("access-control-allow-origin", rh)
            self.assertIs(conn.sock, first_sock)
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap", conn=conn)
            self.assertEqual(status, 200, payload[:300])
        finally:
            conn.close()

    def test_pipelined_requests_after_rejected_and_accepted_bodies(self):
        port = self.port
        host_line = f"Host: 127.0.0.1:{port}\r\n"

        # A) stale POST /api/demo + Content-Length: 0，紧跟 GET bootstrap（同一 TCP 包）
        req_a = (
            f"POST /api/demo HTTP/1.1\r\n{host_line}If-Match: 999\r\nContent-Length: 0\r\n\r\n"
            f"GET /api/bootstrap HTTP/1.1\r\n{host_line}Connection: close\r\n\r\n"
        ).encode("ascii")
        responses = _split_http_responses(_raw_exchange(port, req_a))
        self.assertEqual([r[0] for r in responses], [409, 200], [r[2][:120] for r in responses])
        self.assertEqual(_decode(responses[0][2]).get("code"), "revision_conflict")
        self.assertEqual(_decode(responses[1][2])["revision"], 0)
        self.assertEqual(responses[0][1].get("connection", "").lower() != "close", True)

        # B) stale PUT（带 JSON body）紧跟 GET bootstrap：409 后请求体被排空，GET 读到 200 + revision 0
        stale_body = json.dumps(
            {"title": "流水线未保存标题", "article": "【未保存】" * 800, "revision": 0}, ensure_ascii=False
        ).encode("utf-8")
        req_b = (
            f"PUT /api/project HTTP/1.1\r\n{host_line}If-Match: 999\r\n"
            f"Content-Type: application/json; charset=utf-8\r\nContent-Length: {len(stale_body)}\r\n\r\n"
        ).encode("ascii") + stale_body + (
            f"GET /api/bootstrap HTTP/1.1\r\n{host_line}Connection: close\r\n\r\n"
        ).encode("ascii")
        responses = _split_http_responses(_raw_exchange(port, req_b))
        self.assertEqual([r[0] for r in responses], [409, 200], [r[2][:120] for r in responses])
        boot = _strict_json_loads(responses[1][2].decode("utf-8"))
        self.assertEqual(boot["revision"], 0)
        self.assertNotEqual(boot["project"]["title"], "流水线未保存标题")
        self.assertEqual(json.loads((self.data_dir / "state.json").read_text(encoding="utf-8"))["revision"], 0)

        # C) valid PUT（带 JSON body）紧跟 GET bootstrap：200(rev1) → 200(rev1, 新标题)
        good_body = json.dumps(
            {"title": "流水线成功标题", "article": "流水线成功写入的正文。"}, ensure_ascii=False
        ).encode("utf-8")
        req_c = (
            f"PUT /api/project HTTP/1.1\r\n{host_line}If-Match: 0\r\n"
            f"Content-Type: application/json; charset=utf-8\r\nContent-Length: {len(good_body)}\r\n\r\n"
        ).encode("ascii") + good_body + (
            f"GET /api/bootstrap HTTP/1.1\r\n{host_line}Connection: close\r\n\r\n"
        ).encode("ascii")
        responses = _split_http_responses(_raw_exchange(port, req_c))
        self.assertEqual([r[0] for r in responses], [200, 200], [r[2][:120] for r in responses])
        self.assertEqual(_decode(responses[0][2])["revision"], 1)
        boot = _strict_json_loads(responses[1][2].decode("utf-8"))
        self.assertEqual(boot["revision"], 1)
        self.assertEqual(boot["project"]["title"], "流水线成功标题")

    def test_unreadable_bodies_close_the_connection_explicitly(self):
        port = self.port
        host_line = f"Host: 127.0.0.1:{port}\r\n"
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()

        # 1) Content-Length 超过单请求上限：提前 428 拒绝，不读 body，明确 Connection: close
        oversized = (
            f"POST /api/check HTTP/1.1\r\n{host_line}Content-Length: {MAX_BODY_BYTES + 1}\r\n"
            "Content-Type: application/json\r\n\r\n"
        ).encode("ascii")
        raw = _raw_exchange(port, oversized)
        responses = _split_http_responses(raw)
        self.assertEqual(len(responses), 1, "超大 body 请求必须直接关闭连接，不能再解析后续数据")
        self.assertEqual(responses[0][0], 428)
        self.assertEqual(responses[0][1].get("connection", "").lower(), "close")
        self.assertEqual(_decode(responses[0][2]).get("code"), "revision_required")

        # 2) Transfer-Encoding: chunked：不支持，400 且明确关闭连接（不把 chunk 当下一请求）
        chunked = (
            f"POST /api/check HTTP/1.1\r\n{host_line}If-Match: 0\r\nTransfer-Encoding: chunked\r\n"
            "Content-Type: application/json\r\n\r\n5\r\nhello\r\n0\r\n\r\n"
        ).encode("ascii")
        raw = _raw_exchange(port, chunked)
        responses = _split_http_responses(raw)
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0][0], 400)
        self.assertEqual(responses[0][1].get("connection", "").lower(), "close")
        self.assertIn("分块", _decode(responses[0][2]).get("error", ""))

        # 3) Content-Length 非法（非数字）：_sniff_body 标记 pending 但长度未知 → 提前 428 + close
        bad_length = (
            f"POST /api/check HTTP/1.1\r\n{host_line}Content-Length: abc\r\n\r\n"
        ).encode("ascii")
        raw = _raw_exchange(port, bad_length)
        responses = _split_http_responses(raw)
        if responses:
            self.assertEqual(responses[0][0], 428)
            self.assertEqual(responses[0][1].get("connection", "").lower(), "close")

        self.assertEqual(state_path.read_bytes(), state_before, "不可排空 body 的请求不得产生副作用")
        status, _hdrs, payload = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200, payload[:200])
        self.assertEqual(_decode(payload)["revision"], 0)


# ---------------------------------------------------------------------------
# DATA-03：数值校验（拒绝非有限 / 溢出）、损坏隔离/恢复、严格 JSON
# ---------------------------------------------------------------------------


def _raw_json(payload) -> bytes:
    """把字符串占位符替换为 Python json 能读写、但严格 JSON 禁止的数值字面量。

    - ``"__NAN__"`` → ``NaN``；``"__INF__"`` → ``Infinity``；``"__NINF__"`` → ``-Infinity``；
    - ``"__E400__"`` → ``1e400``（解析为 float inf）；``"__BIGINT__"`` → 10**400（1 后 400 个 0）。
    """
    text = json.dumps(payload, ensure_ascii=False)
    for placeholder, literal in (
        ('"__NAN__"', "NaN"),
        ('"__INF__"', "Infinity"),
        ('"__NINF__"', "-Infinity"),
        ('"__E400__"', "1e400"),
        ('"__BIGINT__"', "1" + "0" * 400),
    ):
        text = text.replace(placeholder, literal)
    return text.encode("utf-8")


def _strict_state(path: Path) -> dict:
    """以严格 JSON（拒绝 NaN / Infinity）读取 state.json。"""
    return _strict_json_loads(path.read_text(encoding="utf-8"))


def _project_with(base: dict, path: tuple, value) -> dict:
    """深拷贝 base 后把嵌套 path 末端设为 value（value 可为 "__NAN__" 等占位符）。"""
    project = copy.deepcopy(base)
    target = project
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return project


class NumericValidationTests(_BaseFixCase):
    """DATA-03：NaN / ±Infinity / 1e400 / 10**400 在输入、引擎报告、state、导出各层都不 500。"""

    def test_numeric_helpers_reject_non_finite_and_overflow(self):
        for bad in (True, False, None, "1", float("nan"), float("inf"), float("-inf")):
            self.assertFalse(_is_number(bad), f"_is_number({bad!r}) 应为 False")
        for good in (0, 1, 1.5, 10**400):
            self.assertTrue(_is_number(good), f"_is_number({good!r}) 应为 True")

        for bad_score in (float("nan"), float("inf"), float("-inf"), 10**400, "88", None, True):
            self.assertEqual(_normalize_report_score(bad_score), 0, f"score={bad_score!r}")
        self.assertEqual(_normalize_report_score(150), 100)
        self.assertEqual(_normalize_report_score(-3), 0)
        self.assertEqual(_normalize_report_score(77.6), 78)

        for bad_count in (float("nan"), float("inf"), float("-inf"), "10", None, True):
            self.assertEqual(_normalize_report_word_count(bad_count), 0, f"wordCount={bad_count!r}")
        self.assertEqual(_normalize_report_word_count(-5), 0)
        # 超大整数转 float 时 OverflowError → 0；有限但超上限的数值夹到上限
        self.assertEqual(_normalize_report_word_count(10**400), 0)
        self.assertEqual(_normalize_report_word_count(MAX_REPORT_WORD_COUNT + 100), MAX_REPORT_WORD_COUNT)
        self.assertEqual(_normalize_report_word_count(3.7), 3)

        safe = _json_safe(
            {
                "nan": float("nan"),
                "inf": float("inf"),
                "big": 10**400,
                "small": -(10**400),
                "ok": [1, 2.5],
                "path": Path("x"),
            }
        )
        self.assertEqual(
            safe,
            {
                "nan": None,
                "inf": None,
                "big": MAX_SAFE_JSON_INT,
                "small": -MAX_SAFE_JSON_INT,
                "ok": [1, 2.5],
                "path": "x",
            },
        )
        dumped = json.dumps(safe, allow_nan=False)
        self.assertNotIn("NaN", dumped)
        self.assertNotIn("Infinity", dumped)

        clean, changed = _sanitize_loaded_report(
            {
                "id": "x",
                "score": float("nan"),
                "wordCount": float("inf"),
                "issues": "bad",
                "projectTitle": 5,
                "createdAt": None,
                "extra": {"n": float("nan")},
            }
        )
        self.assertTrue(changed)
        self.assertEqual(clean["score"], 0)
        self.assertEqual(clean["wordCount"], 0)
        self.assertIsInstance(clean["score"], int)
        self.assertIsInstance(clean["wordCount"], int)
        self.assertEqual(clean["issues"], [])
        self.assertEqual(clean["projectTitle"], "")
        self.assertEqual(clean["createdAt"], "")
        self.assertEqual(clean["extra"], {"n": None})

        good = {
            "id": "x",
            "score": 80,
            "wordCount": 10,
            "issues": [],
            "projectTitle": "t",
            "createdAt": "2026-01-01T00:00:00+08:00",
        }
        again, changed_again = _sanitize_loaded_report(good)
        self.assertFalse(changed_again)
        self.assertEqual(again, good)

    def test_project_put_rejects_non_finite_and_overflow_numbers(self):
        self.call("GET", "/api/bootstrap")
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        base = make_project(
            repetition={
                "shareEnabled": True,
                "shareLimit": 25,
                "countEnabled": True,
                "countLimit": 10,
            },
            sentimentRequirement={
                "enabled": {"positive": True, "neutral": True, "negative": True},
                "targets": {"positive": 25, "neutral": 55, "negative": 20},
            },
            sentenceDiversity={"enabled": True, "windowSize": 5, "maxRepeat": 2},
        )
        cases = [
            ("shares.dialogue NaN", ("shares", "dialogue"), "__NAN__", 400, "必须为 0–100 的数字"),
            ("shares.dialogue +Infinity", ("shares", "dialogue"), "__INF__", 400, "必须为 0–100 的数字"),
            ("shares.dialogue -Infinity", ("shares", "dialogue"), "__NINF__", 400, "必须为 0–100 的数字"),
            ("shares.dialogue 1e400", ("shares", "dialogue"), "__E400__", 400, "必须为 0–100 的数字"),
            ("shares.dialogue 10**400", ("shares", "dialogue"), "__BIGINT__", 400, "必须在 0–100 之间"),
            ("shareLimit NaN", ("repetition", "shareLimit"), "__NAN__", 422, "必须为 5–50 的整数"),
            ("shareLimit +Infinity", ("repetition", "shareLimit"), "__INF__", 422, "必须为 5–50 的整数"),
            ("shareLimit 1e400", ("repetition", "shareLimit"), "__E400__", 422, "必须为 5–50 的整数"),
            ("shareLimit 10**400", ("repetition", "shareLimit"), "__BIGINT__", 422, "必须在 5–50 之间"),
            ("countLimit -Infinity", ("repetition", "countLimit"), "__NINF__", 422, "必须为 5–100 的整数"),
            (
                "sentiment target NaN",
                ("sentimentRequirement", "targets", "positive"),
                "__NAN__",
                422,
                "必须为 0–100 的整数",
            ),
            ("diversity window NaN", ("sentenceDiversity", "windowSize"), "__NAN__", 422, "必须为 3–20 的整数"),
            ("allowInformal NaN", ("rules", "allowInformal"), "__NAN__", 422, "布尔"),
        ]
        for label, path, value, expect, contains in cases:
            with self.subTest(case=label):
                project = _project_with(base, path, value)
                raw = _raw_json(project)
                status, hdrs, payload = self.request(
                    "PUT",
                    "/api/project",
                    raw=raw,
                    headers={"If-Match": "0", "Content-Type": "application/json; charset=utf-8"},
                )
                self.assertEqual(status, expect, payload[:300])
                data = json.loads(payload.decode("utf-8"))
                self.assertIn(contains, data.get("error", ""), data)
                self.assertNotIn("code", data)
                self.assertNotIn("Traceback", payload.decode("utf-8", "replace"))
                self.assertNotIn("etag", hdrs)
                self.assertEqual(state_path.read_bytes(), state_before, f"{label} 失败后不得写盘")

        data, hdrs = self.call("PUT", "/api/project", base)
        self.assertEqual(data["revision"], 1)
        self.assertEqual(hdrs.get("etag"), '"1"')
        self.assertEqual(_strict_state(state_path)["revision"], 1)
        self.assertEqual(_strict_state(state_path)["project"]["title"], base["title"])

    def test_check_rejects_poisoned_inputs_without_side_effects(self):
        self.call("GET", "/api/bootstrap")
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        base = make_project(
            repetition={
                "shareEnabled": True,
                "shareLimit": 25,
                "countEnabled": True,
                "countLimit": 10,
            },
            sentenceDiversity={"enabled": True, "windowSize": 5, "maxRepeat": 2},
        )
        cases = [
            ("shares NaN", ("shares", "dialogue"), "__NAN__", 400, "必须为 0–100 的数字"),
            ("shares 10**400", ("shares", "dialogue"), "__BIGINT__", 400, "必须在 0–100 之间"),
            ("shareLimit NaN", ("repetition", "shareLimit"), "__NAN__", 422, "必须为 5–50 的整数"),
            ("windowSize Infinity", ("sentenceDiversity", "windowSize"), "__INF__", 422, "必须为 3–20 的整数"),
        ]
        for label, path, value, expect, contains in cases:
            with self.subTest(case=label):
                project = _project_with(base, path, value)
                raw = _raw_json({"project": project})
                status, hdrs, payload = self.request(
                    "POST",
                    "/api/check",
                    raw=raw,
                    headers={"If-Match": "0", "Content-Type": "application/json; charset=utf-8"},
                )
                self.assertEqual(status, expect, payload[:300])
                data = json.loads(payload.decode("utf-8"))
                self.assertIn(contains, data.get("error", ""), data)
                self.assertNotIn("etag", hdrs)
                self.assertEqual(state_path.read_bytes(), state_before, f"{label} 失败后不得写盘")
                self.assertEqual(self._rev, 0, "失败的 check 不应推进 revision 缓存")

        data, hdrs = self.call("POST", "/api/check", {"project": make_project(title="校验后合法检查")})
        self.assertEqual(data["revision"], 1)
        self.assertEqual(hdrs.get("etag"), '"1"')
        self.assertEqual(data["report"]["projectTitle"], "校验后合法检查")
        self.assertEqual(len(data["reports"]), 1)
        self.assertEqual(len(_strict_state(state_path)["reports"]), 1)

    def test_poisoned_engine_report_is_normalized_before_persisting_and_export(self):
        real_analyze = engine_module.analyze

        def fake_analyze(*args, **kwargs):
            report = real_analyze(*args, **kwargs)
            report["score"] = float("nan")
            report["wordCount"] = float("inf")
            report["extra"] = {
                "nan": float("nan"),
                "inf": float("-inf"),
                "big": 10**400,
                "ok": 1.5,
            }
            report["stats"]["pass"] = float("nan")
            report["issues"][-1]["value"] = float("inf")
            return report

        with mock.patch.object(engine_module, "analyze", side_effect=fake_analyze):
            data, hdrs = self.call(
                "POST",
                "/api/check",
                {"project": make_project(title="投毒引擎报告")},
                headers={"If-Match": "0"},
            )
        self.assertEqual(data["revision"], 1)
        self.assertEqual(hdrs.get("etag"), '"1"')
        report = data["report"]
        # 新报告的公开分数来自工作台；投毒的旧顶层分数不能覆盖它，
        # 也不应被当成新的作者目标达成度写回。
        expected_score = report["workbench"]["score"]
        self.assertIsInstance(report["score"], int)
        self.assertEqual(report["score"], expected_score)
        self.assertEqual(report["wordCount"], 0)
        self.assertIsInstance(report["wordCount"], int)
        self.assertEqual(
            report["extra"],
            {"nan": None, "inf": None, "big": MAX_SAFE_JSON_INT, "ok": 1.5},
        )
        self.assertIsNone(report["stats"]["pass"])
        self.assertIsNone(report["issues"][-1]["value"])

        state_path = self.data_dir / "state.json"
        state_text = state_path.read_text(encoding="utf-8")
        self.assertNotIn("NaN", state_text)
        self.assertNotIn("Infinity", state_text)
        self.assertNotIn("1" + "0" * 400, state_text)
        state = _strict_state(state_path)
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["reports"][0]["score"], expected_score)
        self.assertEqual(state["reports"][0]["wordCount"], 0)

        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["revision"], 1)
        summary = boot["reports"][0]
        self.assertEqual(summary["score"], expected_score)
        self.assertEqual(summary["wordCount"], 0)
        self.assertEqual(summary["issueCount"], len(report["issues"]))

        detail, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(detail["report"], report)

        exported, _ = self.call("POST", "/api/export", {"reportId": report["id"], "format": "json"})
        export_path = Path(exported["path"])
        self.assertTrue(export_path.is_file())
        exported_text = export_path.read_text(encoding="utf-8")
        self.assertNotIn("NaN", exported_text)
        self.assertNotIn("Infinity", exported_text)
        exported_data = _strict_json_loads(exported_text)
        self.assertEqual(exported_data["score"], expected_score)
        self.assertEqual(exported_data["wordCount"], 0)
        self.assertEqual(exported_data["extra"]["big"], MAX_SAFE_JSON_INT)
        self.assertIsNone(exported_data["extra"]["nan"])

        md, _ = self.call("POST", "/api/export", {"reportId": report["id"], "format": "md"})
        self.assertTrue(Path(md["path"]).is_file())

        # 重启后 revision / 报告保持一致
        self.stop_server(self.server)
        self.start_server()
        self._rev = None
        boot2, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot2["revision"], 1)
        self.assertEqual([r["id"] for r in boot2["reports"]], [report["id"]])
        detail2, _ = self.call("GET", f"/api/reports/{report['id']}")
        self.assertEqual(detail2["report"]["score"], expected_score)
        self.assertEqual(detail2["report"]["extra"], report["extra"])

        again, _ = self.call("POST", "/api/check", {"project": make_project(title="投毒后再审校")})
        self.assertEqual(again["revision"], 2)
        self.assertEqual(len(again["reports"]), 2)
        self.assertEqual(again["reports"][0]["title"], "投毒后再审校")

    def test_poisoned_state_entries_are_repaired_in_place_with_backup(self):
        created = self.create_report(title="好报告")
        good_id = created["report"]["id"]
        self.stop_server()
        state_path = self.data_dir / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        lex_count = len(state["lexicon"])
        good = copy.deepcopy(state["reports"][0])
        bad = {
            "id": "rep_bad_nan",
            "score": "__NAN__",
            "wordCount": "__INF__",
            "issues": "not-a-list",
            "projectTitle": 123,
            "createdAt": None,
            "articleSnapshot": 42,
            "markdown": 7,
            "stats": {"pass": "__NAN__"},
            "extra": {"nan": "__NAN__", "inf": "__INF__", "big": "__BIGINT__", "ok": 1.5},
        }
        partial = {"id": "rep_partial", "score": 120, "wordCount": -5, "projectTitle": 5}
        state["reports"] = [good, "not-a-dict", {"id": ""}, {"id": None}, bad, dict(good), partial]
        state["lexicon"].append({"id": "bad-entry", "word": "坏词条", "category": "emotion"})
        state["revision"] = 7
        poison_text = _raw_json(state).decode("utf-8")
        state_path.write_text(poison_text, encoding="utf-8")
        poison_bytes = state_path.read_bytes()

        srv, port = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:300])
            boot = _strict_json_loads(payload.decode("utf-8"))
            self.assertEqual(boot["revision"], 7)
            self.assertEqual(boot["project"]["title"], "好报告")
            self.assertEqual(
                [r["id"] for r in boot["reports"]], [good_id, "rep_bad_nan", "rep_partial"]
            )
            by_id = {r["id"]: r for r in boot["reports"]}
            self.assertEqual(by_id[good_id]["score"], good["score"])
            bad_summary = by_id["rep_bad_nan"]
            self.assertEqual(bad_summary["score"], 0)
            self.assertEqual(bad_summary["wordCount"], 0)
            self.assertEqual(bad_summary["issueCount"], 0)
            self.assertEqual(bad_summary["title"], "未命名")
            self.assertEqual(bad_summary["excerpt"], "")
            partial_summary = by_id["rep_partial"]
            self.assertEqual(partial_summary["score"], 100)
            self.assertEqual(partial_summary["wordCount"], 0)
            self.assertEqual(len(boot["lexicon"]), lex_count)
            self.assertNotIn("bad-entry", [e["id"] for e in boot["lexicon"]])

            backups = list(self.data_dir.glob("state.corrupt-*.json"))
            self.assertEqual(len(backups), 1, [p.name for p in backups])
            self.assertEqual(backups[0].read_bytes(), poison_bytes)

            repaired = _strict_state(state_path)
            self.assertEqual(repaired["revision"], 7)
            self.assertEqual(repaired["lexiconSeedVersion"], SEED_LEXICON_VERSION)
            self.assertEqual(len(repaired["lexicon"]), lex_count)
            self.assertEqual(
                [r["id"] for r in repaired["reports"]], [good_id, "rep_bad_nan", "rep_partial"]
            )
            stored_bad = repaired["reports"][1]
            self.assertEqual(stored_bad["score"], 0)
            self.assertIsInstance(stored_bad["score"], int)
            self.assertEqual(stored_bad["wordCount"], 0)
            self.assertIsInstance(stored_bad["wordCount"], int)
            self.assertEqual(stored_bad["issues"], [])
            self.assertEqual(stored_bad["projectTitle"], "")
            self.assertEqual(stored_bad["createdAt"], "")
            self.assertEqual(
                stored_bad["extra"],
                {"nan": None, "inf": None, "big": MAX_SAFE_JSON_INT, "ok": 1.5},
            )
            self.assertIsNone(stored_bad["stats"]["pass"])
            self.assertEqual(repaired["reports"][0], good)
            stored_partial = repaired["reports"][2]
            self.assertEqual(stored_partial["score"], 100)
            self.assertEqual(stored_partial["wordCount"], 0)
            self.assertEqual(stored_partial["projectTitle"], "")
            self.assertEqual(stored_partial["issues"], [])
            repaired_text = state_path.read_text(encoding="utf-8")
            self.assertNotIn("NaN", repaired_text)
            self.assertNotIn("Infinity", repaired_text)
            self.assertNotIn("1" + "0" * 400, repaired_text)

            for rid in (good_id, "rep_bad_nan", "rep_partial"):
                st, _h, pl = _http_request(port, "GET", f"/api/reports/{rid}")
                self.assertEqual(st, 200, pl[:200])
            st, _h, pl = _http_request(port, "GET", "/api/reports/rep_bad_nan")
            self.assertEqual(_decode(pl)["report"]["score"], 0)
            st, _h, pl = _http_request(port, "GET", "/api/reports")
            self.assertEqual(st, 200, pl[:200])
            self.assertEqual(
                [r["id"] for r in _decode(pl)["reports"]], [good_id, "rep_bad_nan", "rep_partial"]
            )

            st, _h, pl = _http_request(
                port, "POST", "/api/export", body={"reportId": "rep_bad_nan", "format": "json"}
            )
            self.assertEqual(st, 200, pl[:200])
            exported = _decode(pl)
            exported_text = Path(exported["path"]).read_text(encoding="utf-8")
            self.assertNotIn("NaN", exported_text)
            self.assertNotIn("Infinity", exported_text)
            self.assertEqual(_strict_json_loads(exported_text)["score"], 0)
            st, _h, pl = _http_request(
                port, "POST", "/api/export", body={"reportId": "rep_bad_nan", "format": "md"}
            )
            self.assertEqual(st, 200, pl[:200])
        finally:
            self.stop_server(srv)

        # 二次启动：幂等（不再修复/不再新增备份、rev 与报告不变），随后 check 用 rev 7 成功 → rev 8
        srv2, port2 = self._new_server()
        try:
            st, _h, pl = _http_request(port2, "GET", "/api/bootstrap")
            self.assertEqual(st, 200, pl[:200])
            boot2 = _strict_json_loads(pl.decode("utf-8"))
            self.assertEqual(boot2["revision"], 7)
            self.assertEqual(
                [r["id"] for r in boot2["reports"]], [good_id, "rep_bad_nan", "rep_partial"]
            )
            self.assertEqual(len(list(self.data_dir.glob("state.corrupt-*.json"))), 1)
            st, _h, pl = _http_request(
                port2,
                "POST",
                "/api/check",
                body={"project": make_project(title="修复后审校")},
                headers={"If-Match": "7"},
            )
            self.assertEqual(st, 200, pl[:300])
            after = _decode(pl)
            self.assertEqual(after["revision"], 8)
            self.assertEqual(len(after["reports"]), 4)
            self.assertEqual(after["reports"][0]["id"], after["report"]["id"])
            self.assertEqual(len(list(self.data_dir.glob("state.corrupt-*.json"))), 1)
        finally:
            self.stop_server(srv2)


# ---------------------------------------------------------------------------
# W3/W4（task-8）：meta.engineVersion、DATA-05、DATA-06、DATA-07、DATA-08
# ---------------------------------------------------------------------------


class BootstrapEngineVersionTests(_BaseFixCase):
    """bootstrap meta 新增 ``engineVersion``（= 评分引擎版本）；``version`` 仍为 APP_VERSION。"""

    def test_bootstrap_meta_exposes_engine_version_and_keeps_existing_fields(self):
        boot, _hdrs = self.call("GET", "/api/bootstrap")
        meta = boot["meta"]
        self.assertEqual(
            set(meta.keys()),
            {"dataDir", "lexiconCount", "reportCount", "version", "engineVersion"},
        )
        self.assertEqual(meta["version"], APP_VERSION, "meta.version 仍跟应用版本 APP_VERSION")
        self.assertEqual(meta["engineVersion"], ENGINE_VERSION, "meta.engineVersion 取评分引擎版本")
        self.assertEqual(meta["engineVersion"], engine_module.ENGINE_VERSION)
        self.assertEqual(meta["dataDir"], str(self.data_dir.resolve()))
        self.assertEqual(set(boot.keys()), {"project", "lexicon", "reports", "meta", "revision", "facets"})
        self.assertNotIn("engineVersion", boot, "engineVersion 只在 meta 中，bootstrap 顶层结构不变")
        # /api/health 保持原契约（不新增 engineVersion；版本仍跟 APP_VERSION）
        health, _hdrs = self.call("GET", "/api/health")
        self.assertEqual(set(health.keys()), {"ok", "name", "version"})
        self.assertEqual(health["version"], APP_VERSION)

    def test_old_rule_report_keeps_its_engine_version_while_meta_tracks_current(self):
        created = self.create_report(title="旧规则报告保留")
        report_id = created["report"]["id"]
        self.assertEqual(created["report"]["engineVersion"], ENGINE_VERSION)
        state_path = self.data_dir / "state.json"
        self.stop_server()
        state = _strict_state(state_path)
        state["reports"][0]["engineVersion"] = "4.1.0"
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        srv, port = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:300])
            boot = _strict_json_loads(payload.decode("utf-8"))
            self.assertEqual(boot["meta"]["engineVersion"], ENGINE_VERSION, "meta 始终给当前引擎版本")
            self.assertEqual(boot["meta"]["version"], APP_VERSION)
            # bootstrap 的 reports 是列表摘要（summarize_report 字段，不含 engineVersion）；
            # 旧报告的 engineVersion 由详情接口原样保留并下发给报告页。
            self.assertEqual(boot["reports"][0]["id"], report_id)
            detail = _strict_json_loads(
                _http_request(port, "GET", f"/api/reports/{report_id}")[2].decode("utf-8")
            )
            self.assertEqual(detail["report"]["engineVersion"], "4.1.0")
        finally:
            self.stop_server(srv)


class NumericOverflowRegressionTests(_BaseFixCase):
    """DATA-05 扩展：巨型整数 / 溢出浮点 / 极端请求体在 400/422 内被拒，绝不 500、无副作用。"""

    def test_huge_integers_and_overflow_numbers_are_rejected_not_500(self):
        base = self.call("GET", "/api/bootstrap")[0]["project"]
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        big = 10**400
        cases = [
            (("shares", "dialogue"), big, 400, "0–100"),
            (("shares", "dialogue"), -big, 400, "0–100"),
            (("shares", "dialogue"), float("inf"), 400, "0–100"),
            (("shares", "dialogue"), float("nan"), 400, "0–100"),
            (("toggles", "action"), big, 400, "布尔"),
            (("toggles", "action"), float("inf"), 400, "布尔"),
            (("repetition", "shareLimit"), big, 422, "5–50"),
            (("repetition", "shareLimit"), -big, 422, "5–50"),
            (("repetition", "shareLimit"), float("inf"), 422, "5–50"),
            (("repetition", "countLimit"), big, 422, "5–100"),
            (("repetition", "countLimit"), float("-inf"), 422, "5–100"),
            (("sentimentRequirement", "targets", "positive"), big, 422, "0–100"),
            (("sentimentRequirement", "targets", "positive"), float("nan"), 422, "0–100"),
            (("polarityRequirement", "character", "targets", "positive"), big, 422, "0–100"),
            (("polarityRequirement", "character", "targets", "positive"), float("inf"), 422, "0–100"),
            (("characters", 0, "polarityTargets", "positive"), big, 422, "0–100"),
            (("characters", 0, "polarityTargets", "positive"), float("nan"), 422, "0–100"),
            (("sentenceDiversity", "windowSize"), big, 422, "3–20"),
            (("sentenceDiversity", "windowSize"), float("inf"), 422, "3–20"),
            (("rules", "allowInformal"), big, 422, "布尔"),
            (("rules", "allowInformal"), float("nan"), 422, "布尔"),
        ]
        for path, value, want_status, want_text in cases:
            with self.subTest(path=path, value=value):
                payload = _project_with(base, path, value)
                status, hdrs, raw_payload = self.request(
                    "PUT", "/api/project", raw=_raw_json(payload), headers={"If-Match": "0"}
                )
                self.assertEqual(status, want_status, raw_payload[:300])
                data = json.loads(raw_payload.decode("utf-8"))
                self.assertIn(want_text, data.get("error", ""), data)
                text = raw_payload.decode("utf-8", "replace")
                for leak in ("Traceback", "OverflowError", "int too large", "ValueError", 'File "'):
                    self.assertNotIn(leak, text, f"错误响应不得泄漏内部异常文本：{text[:200]}")
                self.assertNotIn("etag", hdrs)
                self.assertEqual(state_path.read_bytes(), state_before, f"{path} 被拒后 state.json 不得变化")
                self.assertEqual(self.call("GET", "/api/bootstrap")[0]["revision"], 0)
        # 被拒后仍可正常提交（revision 0 → 1）
        good, _good_hdrs = self.call("PUT", "/api/project", base)
        self.assertEqual(good["revision"], 1)

    def test_overlong_json_integer_and_deep_nesting_are_400_not_500(self):
        state_path = self.data_dir / "state.json"
        self.call("GET", "/api/bootstrap")
        state_before = state_path.read_bytes()
        huge_int = b'{"title": "x", "article": "y", "toggles": {"action": ' + b"1" + b"0" * 5000 + b"}}"
        deep = b'{"title": ' + b"[" * 3000 + b"1" + b"]" * 3000 + b', "article": "x"}'
        for label, raw in (("5000 位整数", huge_int), ("3000 层嵌套", deep)):
            with self.subTest(case=label):
                status, _hdrs, payload = self.request(
                    "PUT", "/api/project", raw=raw, headers={"If-Match": "0"}, timeout=30
                )
                self.assertEqual(status, 400, payload[:300])
                data = json.loads(payload.decode("utf-8"))
                self.assertIn("JSON", data.get("error", ""))
                text = payload.decode("utf-8", "replace")
                for leak in ("Traceback", "int too large", "Exceeds the limit", "RecursionError"):
                    self.assertNotIn(leak, text)
                self.assertEqual(state_path.read_bytes(), state_before)
        self.assertEqual(self.call("GET", "/api/bootstrap")[0]["revision"], 0)

    def test_if_match_with_giant_integer_is_400_not_500(self):
        state_path = self.data_dir / "state.json"
        state_before = state_path.read_bytes()
        status, hdrs, payload = self.request(
            "PUT",
            "/api/project",
            body=make_project(title="不该写入的标题"),
            headers={"If-Match": "9" * 5000},
        )
        self.assertEqual(status, 400, payload[:300])
        data = json.loads(payload.decode("utf-8"))
        self.assertEqual(data.get("code"), "revision_invalid")
        self.assertEqual(data.get("revision"), 0)
        self.assertIn("If-Match", data.get("error", ""))
        self.assertNotIn("Traceback", payload.decode("utf-8", "replace"))
        self.assertEqual(state_path.read_bytes(), state_before)
        self.assertIn("雾港来信", self.call("GET", "/api/bootstrap")[0]["project"]["title"])
        good, _good_hdrs = self.call("PUT", "/api/project", make_project(title="巨型 If-Match 被拒后正常写入"))
        self.assertEqual(good["revision"], 1)


class StateRepairTests(_BaseFixCase):
    """DATA-06：语义损坏的 state 必须先备份、按字段抢救/降级，保留未受影响数据并记录修复摘要。"""

    def test_project_field_damage_is_isolated_and_repaired_with_backup(self):
        base = make_project(
            title="我的作品",
            chapterLabel="第二章 · 夜航",
            article="这是必须保留下来的正文。",
            shares={"dialogue": 60, "narration": 10, "action": 20, "modality": 5, "scene": 5},
        )
        saved = self.call("PUT", "/api/project", base)[0]["project"]
        created = self.create_report(project=saved)
        report_id = created["report"]["id"]
        self.assertEqual(created["revision"], 2)
        self.stop_server()

        state_path = self.data_dir / "state.json"
        poisoned = _strict_state(state_path)
        poisoned["project"]["title"] = 123
        poisoned["project"]["shares"]["dialogue"] = 10**400
        poisoned["project"]["toggles"]["action"] = "yes"
        poisoned["project"]["characters"][0]["polarityTargets"] = "bad"
        poisoned["project"]["updatedAt"] = 123
        poisoned["revision"] = 7
        poisoned_bytes = json.dumps(poisoned, ensure_ascii=False).encode("utf-8")
        state_path.write_bytes(poisoned_bytes)
        lost_character = saved["characters"][0]["name"]
        kept_character = saved["characters"][1]["name"]

        with self.assertLogs("zhangfa.storage", level="WARNING") as captured:
            srv, port = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:400])
            boot = _strict_json_loads(payload.decode("utf-8"))
            project = boot["project"]
            self.assertEqual(boot["revision"], 7, "修复不得重置 revision（旧数据未失效）")
            self.assertEqual(project["title"], DEFAULT_TITLE, "非法标题回退中性默认「未命名」")
            self.assertEqual(project["chapterLabel"], "第二章 · 夜航")
            self.assertEqual(project["article"], "这是必须保留下来的正文。")
            self.assertEqual(project["shares"]["dialogue"], DEFAULT_SHARES["dialogue"])
            for key, value in (("narration", 10), ("action", 20), ("modality", 5), ("scene", 5)):
                self.assertEqual(project["shares"][key], value, f"shares.{key} 合法值必须保留")
            self.assertEqual(project["toggles"]["action"], True, "非法 toggles.action 回退默认 True")
            self.assertEqual([c["name"] for c in project["characters"]], [kept_character], "合法角色必须保留")
            self.assertNotIn(lost_character, [c["name"] for c in project["characters"]])
            self.assertEqual([r["id"] for r in boot["reports"]], [report_id], "报告不受项目字段修复影响")
            detail_status, _detail_hdrs, detail_raw = _http_request(port, "GET", f"/api/reports/{report_id}")
            self.assertEqual(detail_status, 200, detail_raw[:300])
            detail = _strict_json_loads(detail_raw.decode("utf-8"))
            self.assertEqual(detail["report"]["projectTitle"], "我的作品")
            logs = "\n".join(captured.output)
            self.assertIn("修复摘要", logs)
            self.assertIn("state.corrupt-", logs)
            self.assertIn("title", logs)
            self.assertIn("updatedAt", logs)

            backups = sorted(self.data_dir.glob("state.corrupt-*.json"))
            self.assertEqual(len(backups), 1, "修复前必须先备份原始 state.json")
            self.assertEqual(backups[0].read_bytes(), poisoned_bytes, "备份必须与损坏原文件逐字节一致")
            repaired = _strict_state(state_path)
            self.assertEqual(repaired["revision"], 7)
            self.assertEqual(repaired["project"]["title"], DEFAULT_TITLE)
            self.assertEqual(repaired["project"]["article"], "这是必须保留下来的正文。")
            self.assertEqual(repaired["project"]["shares"]["dialogue"], DEFAULT_SHARES["dialogue"])
            self.assertIsInstance(repaired["project"]["updatedAt"], str, "非法 updatedAt 回退为可解析时间并落盘")
            self.assertEqual([r["id"] for r in repaired["reports"]], [report_id])
            self.assertEqual(repaired["lexiconSeedVersion"], SEED_LEXICON_VERSION, "词库 marker 不受影响")
        finally:
            self.stop_server(srv)

        # 二次启动：修复结果已落盘 → 幂等，不再产生新备份
        srv2, port2 = self._new_server()
        try:
            boot2 = _strict_json_loads(_http_request(port2, "GET", "/api/bootstrap")[2].decode("utf-8"))
            self.assertEqual(boot2["revision"], 7)
            self.assertEqual(boot2["project"]["title"], DEFAULT_TITLE)
            self.assertEqual(boot2["project"]["article"], "这是必须保留下来的正文。")
            self.assertEqual(len(list(self.data_dir.glob("state.corrupt-*.json"))), 1)
            # 修复后继续写入：基于当前 revision 7 → 8
            status, _h, payload = _http_request(
                port2,
                "PUT",
                "/api/project",
                body={"title": "修复后继续写", "article": "修复后写入的正文。"},
                headers={"If-Match": "7"},
            )
            self.assertEqual(status, 200, payload[:300])
            self.assertEqual(_decode(payload)["revision"], 8)
            self.assertEqual(_strict_state(state_path)["revision"], 8)
        finally:
            self.stop_server(srv2)

    def test_whole_section_damage_falls_back_but_keeps_unaffected_data(self):
        base_dir = self.tmp / "semantic-base"
        base_dir.mkdir(parents=True, exist_ok=True)
        seed_store = Storage(base_dir)
        saved_project = seed_store.set_project(
            make_project(title="我的作品", article="这是必须保留下来的正文。"), expected_revision=0
        )[0]
        seed_store.check(saved_project, expected_revision=1)
        state = _strict_state(base_dir / "state.json")
        report_id = state["reports"][0]["id"]
        seed_count = len(state["lexicon"])
        state["lexicon"].append(make_lex_entry("私有保留词", "action"))
        state["revision"] = 5
        base_text = json.dumps(state, ensure_ascii=False)
        default_project = samples.default_project()

        cases = [
            ("project_not_object", lambda s: s.__setitem__("project", "坏项目")),
            ("lexicon_not_list", lambda s: s.__setitem__("lexicon", {"bad": 1})),
            ("reports_not_list", lambda s: s.__setitem__("reports", "坏报告列表")),
        ]
        for name, mutate in cases:
            with self.subTest(case=name):
                d = self.tmp / f"semantic-{name}"
                d.mkdir(parents=True, exist_ok=True)
                poisoned = json.loads(base_text)
                mutate(poisoned)
                poisoned_bytes = json.dumps(poisoned, ensure_ascii=False).encode("utf-8")
                (d / "state.json").write_bytes(poisoned_bytes)

                store = Storage(d)
                boot = store.bootstrap()
                self.assertEqual(boot["revision"], 5, "修一个坏区段不得重置 revision")
                backups = list(d.glob("state.corrupt-*.json"))
                self.assertEqual(len(backups), 1, f"{name}: 修复前必须备份")
                self.assertEqual(backups[0].read_bytes(), poisoned_bytes)
                repaired = _strict_state(d / "state.json")
                self.assertEqual(repaired["revision"], 5)

                if name == "project_not_object":
                    self.assertEqual(boot["project"]["title"], default_project["title"], "整段坏项目 → 默认项目")
                    self.assertEqual(boot["project"]["article"], default_project["article"])
                    self.assertEqual([r["id"] for r in boot["reports"]], [report_id])
                    self.assertIn("私有保留词", {e["word"] for e in boot["lexicon"]})
                    self.assertEqual(len(boot["lexicon"]), seed_count + 1)
                elif name == "lexicon_not_list":
                    self.assertEqual(boot["project"]["title"], "我的作品", "项目不得被连带回退")
                    self.assertEqual(boot["project"]["article"], "这是必须保留下来的正文。")
                    self.assertEqual([r["id"] for r in boot["reports"]], [report_id])
                    self.assertEqual(len(boot["lexicon"]), seed_count, "坏词库回退内置词库")
                    self.assertNotIn("私有保留词", {e["word"] for e in boot["lexicon"]})
                    self.assertEqual(repaired["lexiconSeedVersion"], SEED_LEXICON_VERSION)
                else:
                    self.assertEqual(boot["project"]["title"], "我的作品")
                    self.assertEqual(boot["reports"], [], "坏报告列表被忽略但其它数据保留")
                    self.assertIn("私有保留词", {e["word"] for e in boot["lexicon"]})
                    self.assertEqual(len(boot["lexicon"]), seed_count + 1)

                # 幂等：再次载入不再产生新备份
                store2 = Storage(d)
                boot2 = store2.bootstrap()
                self.assertEqual(boot2["revision"], 5)
                self.assertEqual(len(list(d.glob("state.corrupt-*.json"))), 1)

    def test_backup_failure_and_repair_write_failure_never_destroy_state(self):
        # 语义损坏 + 备份失败 → 报错含原文件路径 / 未修改 / 恢复步骤；原 state 原样保留
        d1 = self.tmp / "repair-backup-fail"
        d1.mkdir(parents=True, exist_ok=True)
        seed = Storage(d1)
        seed.set_project(make_project(title="保留标题", article="保留正文。"), expected_revision=0)
        state_path = d1 / "state.json"
        poisoned = _strict_state(state_path)
        poisoned["project"]["title"] = 123
        poisoned["revision"] = 4
        poisoned_bytes = json.dumps(poisoned, ensure_ascii=False).encode("utf-8")
        state_path.write_bytes(poisoned_bytes)

        with mock.patch.object(storage_module.shutil, "copy2", side_effect=OSError("模拟备份失败")):
            with self.assertRaises(storage_module.StorageError) as ctx:
                Storage(d1)
        message = str(ctx.exception)
        self.assertIn("自动备份失败", message)
        self.assertIn("未修改原文件", message)
        self.assertIn(str(state_path.resolve()), message)
        self.assertIn("恢复步骤", message)
        self.assertEqual(state_path.read_bytes(), poisoned_bytes, "备份失败时绝不能覆盖/删除原 state.json")
        self.assertEqual(list(d1.glob("state.corrupt-*")), [])
        self.assertEqual(list(d1.glob("state.json.*.tmp")), [])

        # 语法损坏 + 备份失败 → 同样不动原文件
        d2 = self.tmp / "repair-badjson-backup-fail"
        d2.mkdir(parents=True, exist_ok=True)
        (d2 / "state.json").write_bytes(b"{not-json")
        with mock.patch.object(storage_module.shutil, "copy2", side_effect=OSError("模拟备份失败")):
            with self.assertRaises(storage_module.StorageError) as ctx2:
                Storage(d2)
        message2 = str(ctx2.exception)
        self.assertIn("自动备份失败", message2)
        self.assertIn(str((d2 / "state.json").resolve()), message2)
        self.assertIn("恢复步骤", message2)
        self.assertEqual((d2 / "state.json").read_bytes(), b"{not-json")

        # 备份成功但修复结果写回失败 → 原文件不变；错误给出备份路径与恢复步骤
        d3 = self.tmp / "repair-save-fail"
        d3.mkdir(parents=True, exist_ok=True)
        seed3 = Storage(d3)
        seed3.set_project(make_project(title="保留标题", article="保留正文。"), expected_revision=0)
        state_path3 = d3 / "state.json"
        poisoned3 = _strict_state(state_path3)
        poisoned3["project"]["title"] = 123
        poisoned_bytes3 = json.dumps(poisoned3, ensure_ascii=False).encode("utf-8")
        state_path3.write_bytes(poisoned_bytes3)
        with mock.patch.object(
            storage_module.Storage,
            "_save_state",
            side_effect=storage_module.StorageError("保存数据失败：模拟写回失败"),
        ):
            with self.assertRaises(storage_module.StorageError) as ctx3:
                Storage(d3)
        message3 = str(ctx3.exception)
        self.assertIn("修复结果写回失败", message3)
        self.assertIn("仍是原文件", message3)
        self.assertIn("恢复步骤", message3)
        self.assertEqual(state_path3.read_bytes(), poisoned_bytes3, "写回失败时原 state.json 必须保持原样")
        backups3 = list(d3.glob("state.corrupt-*.json"))
        self.assertEqual(len(backups3), 1)
        self.assertEqual(backups3[0].read_bytes(), poisoned_bytes3)
        self.assertIn(backups3[0].name, message3)
        # 解除故障后重启可正常修复（备份仍在）
        recovered = Storage(d3).bootstrap()
        self.assertEqual(recovered["project"]["title"], DEFAULT_TITLE)
        self.assertEqual(recovered["project"]["article"], "保留正文。")

    def test_environment_and_seed_errors_do_not_backup_or_reset_state(self):
        """DATA-06：读取权限错误、内置种子加载失败属于环境错误，不得误备份/重置用户 state。"""
        d = self.tmp / "repair-env-error"
        d.mkdir(parents=True, exist_ok=True)
        seed_store = Storage(d)
        seed_store.set_project(
            make_project(title="环境错误也要保住", article="这段正文不能被重置。"), expected_revision=0
        )
        state_path = d / "state.json"
        poisoned = _strict_state(state_path)
        poisoned["project"]["title"] = 123
        poisoned["revision"] = 6
        poisoned_bytes = json.dumps(poisoned, ensure_ascii=False).encode("utf-8")
        state_path.write_bytes(poisoned_bytes)

        # 1) 读取 state 失败（权限不足等 OSError）：报错并给恢复步骤，不备份、不覆盖原文件
        with mock.patch.object(
            storage_module.Storage,
            "_read_state_file",
            side_effect=PermissionError("模拟无读取权限"),
        ):
            with self.assertRaises(storage_module.StorageError) as ctx:
                Storage(d)
        message = str(ctx.exception)
        self.assertIn("读取 state.json 失败", message)
        self.assertIn("原文件未改动", message)
        self.assertIn("恢复步骤", message)
        self.assertIn(str(state_path.resolve()), message)
        self.assertNotIn("模拟无读取权限", message, "不得回显原始 OSError 文本")
        self.assertEqual(state_path.read_bytes(), poisoned_bytes, "读取失败时原 state.json 必须保持原样")
        self.assertEqual(list(d.glob("state.corrupt-*")), [], "环境错误不得误备份为用户数据损坏")
        self.assertEqual(list(d.glob("state.json.*.tmp")), [])

        # 2) 内置词库种子加载失败（环境/安装问题）：同样不得把 state 当损坏去备份/重置
        with mock.patch.object(storage_module, "_seed_version", side_effect=ImportError("模拟词库种子缺失")):
            with self.assertRaises(storage_module.StorageError) as ctx2:
                Storage(d)
        message2 = str(ctx2.exception)
        self.assertIn("运行环境异常", message2)
        self.assertIn("未读取或修改 state.json", message2)
        self.assertEqual(state_path.read_bytes(), poisoned_bytes, "种子错误不得改动用户 state.json")
        self.assertEqual(list(d.glob("state.corrupt-*")), [], "种子错误不得误触发备份/重置")

        # 3) 环境恢复后：正常走 DATA-06 修复（先备份后修复），不受此前失败影响
        with self.assertLogs("zhangfa.storage", level="WARNING") as captured:
            boot = Storage(d).bootstrap()
        self.assertEqual(boot["revision"], 6)
        self.assertEqual(boot["project"]["title"], DEFAULT_TITLE)
        self.assertEqual(boot["project"]["article"], "这段正文不能被重置。")
        backups = list(d.glob("state.corrupt-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), poisoned_bytes)
        recovered = _strict_state(state_path)
        self.assertEqual(recovered["revision"], 6)
        self.assertEqual(recovered["project"]["article"], "这段正文不能被重置。")
        self.assertIn("修复摘要", "\n".join(captured.output))


class LexiconIdUniquenessTests(_BaseFixCase):
    """DATA-07：词条 id 必须唯一；PUT 重复 422 不写盘；旧 state 重复 id 确定性改名、不丢词条。"""

    def test_put_duplicate_lexicon_ids_is_422_and_writes_nothing(self):
        state_path = self.data_dir / "state.json"
        seed_count = len(self.call("GET", "/api/bootstrap")[0]["lexicon"])
        state_before = state_path.read_bytes()
        first = make_lex_entry("重复甲", "action")
        second = make_lex_entry("重复乙", "action")
        third = make_lex_entry("重复丙", "emotion")
        second["id"] = first["id"]
        third["id"] = first["id"]
        status, hdrs, payload = self.request(
            "PUT", "/api/lexicon", body={"entries": [first, second, third]}, headers={"If-Match": "0"}
        )
        self.assertEqual(status, 422, payload[:300])
        data = json.loads(payload.decode("utf-8"))
        self.assertEqual(data.get("code"), "duplicate_lexicon_id")
        self.assertIn("重复", data.get("error", ""))
        self.assertIn(first["id"], data.get("error", ""))
        self.assertIn("第 1 条", data.get("error", ""))
        self.assertIn("第 2 条", data.get("error", ""))
        self.assertNotIn("etag", hdrs)
        self.assertEqual(state_path.read_bytes(), state_before)
        boot_after, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot_after["revision"], 0)
        self.assertEqual(len(boot_after["lexicon"]), seed_count)

        # 相同 id 但不同词/类目也算重复 → 422 且不写盘
        other = make_lex_entry("重复丁", "scene")
        other["id"] = first["id"]
        status2, _h, payload2 = self.request(
            "PUT", "/api/lexicon", body={"entries": [first, other]}, headers={"If-Match": "0"}
        )
        self.assertEqual(status2, 422, payload2[:300])
        self.assertEqual(json.loads(payload2.decode("utf-8")).get("code"), "duplicate_lexicon_id")
        self.assertEqual(state_path.read_bytes(), state_before)

        # 改成唯一 id 后正常写入（revision 0 → 1）
        second["id"] = first["id"] + "_b"
        third["id"] = first["id"] + "_c"
        data2, hdrs2 = self.call("PUT", "/api/lexicon", {"entries": [first, second, third]})
        self.assertEqual(data2["revision"], 1)
        self.assertEqual([e["id"] for e in data2["lexicon"]], [first["id"], second["id"], third["id"]])
        self.assertEqual(hdrs2.get("etag"), '"1"')

    def test_5000_entries_with_duplicate_id_are_rejected_without_writing(self):
        state_path = self.data_dir / "state.json"
        self.call("GET", "/api/bootstrap")
        state_before = state_path.read_bytes()
        entries = [make_lex_entry(f"批量词{i:04d}", "action") for i in range(5000)]
        entries[4321]["id"] = entries[17]["id"]
        started = time.monotonic()
        status, _hdrs, payload = self.request(
            "PUT", "/api/lexicon", body={"entries": entries}, headers={"If-Match": "0"}, timeout=120
        )
        elapsed = time.monotonic() - started
        self.assertEqual(status, 422, payload[:300])
        data = json.loads(payload.decode("utf-8"))
        self.assertEqual(data.get("code"), "duplicate_lexicon_id")
        self.assertIn(entries[17]["id"], data.get("error", ""))
        self.assertIn("第 18 条", data.get("error", ""))
        self.assertIn("第 4322 条", data.get("error", ""))
        self.assertLess(elapsed, 20.0, "5000 条重复 id 校验应在合理时间内返回 422")
        self.assertEqual(state_path.read_bytes(), state_before)
        self.assertEqual(self.call("GET", "/api/bootstrap")[0]["revision"], 0)

        entries[4321]["id"] = "fixed_id_4321"
        data2, _hdrs2 = self.call("PUT", "/api/lexicon", {"entries": entries})
        self.assertEqual(data2["revision"], 1)
        self.assertEqual(len(data2["lexicon"]), 5000)
        self.assertEqual(len({e["id"] for e in data2["lexicon"]}), 5000)

    def test_legacy_state_duplicate_ids_are_renamed_deterministically(self):
        self.call("GET", "/api/bootstrap")
        self.stop_server()
        state_path = self.data_dir / "state.json"
        state = _strict_state(state_path)
        seed_count = len(state["lexicon"])
        extra = []
        for word, category, entry_id in [
            ("重复词一", "action", "dupid_alpha"),
            ("重复词二", "action", "dupid_alpha"),
            ("重复词三", "emotion", "dupid_alpha"),
            ("重复词四", "emotion", "dupid_alpha-2"),
            ("重复词五", "scene", "dupid_alpha-3"),
        ]:
            entry = make_lex_entry(word, category)
            entry["id"] = entry_id
            extra.append(entry)
        state["lexicon"].extend(extra)
        state["revision"] = 9
        poisoned_bytes = json.dumps(state, ensure_ascii=False).encode("utf-8")
        state_path.write_bytes(poisoned_bytes)

        with self.assertLogs("zhangfa.storage", level="WARNING") as captured:
            srv, port = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:400])
            boot = _strict_json_loads(payload.decode("utf-8"))
            self.assertEqual(boot["revision"], 9)
            lexicon = boot["lexicon"]
            ids = [e["id"] for e in lexicon]
            self.assertEqual(len(lexicon), seed_count + 5, "重复 id 规范化不得丢词条")
            self.assertEqual(len(set(ids)), len(ids), "载入后所有词条 id 必须唯一")
            extra_words = {x["word"] for x in extra}
            words = {e["word"]: e["id"] for e in lexicon if e["word"] in extra_words}
            self.assertEqual(words.keys(), extra_words)
            self.assertEqual(words["重复词一"], "dupid_alpha", "首个出现者保留原 id")
            self.assertEqual(words["重复词四"], "dupid_alpha-2", "原本唯一的 id 保持不动")
            self.assertEqual(words["重复词五"], "dupid_alpha-3")
            for word in ("重复词二", "重复词三"):
                renamed = words[word]
                self.assertTrue(renamed.startswith("dupid_alpha-"), renamed)
                self.assertNotIn(renamed, {"dupid_alpha", "dupid_alpha-2", "dupid_alpha-3"})
                self.assertTrue(renamed[len("dupid_alpha-") :].isdigit(), renamed)
            self.assertIn("重复的词条 id", "\n".join(captured.output))
            backups = list(self.data_dir.glob("state.corrupt-*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), poisoned_bytes)
            repaired = _strict_state(state_path)
            self.assertEqual(repaired["revision"], 9)
            self.assertEqual(len(repaired["lexicon"]), seed_count + 5)
            self.assertEqual(len({e["id"] for e in repaired["lexicon"]}), seed_count + 5)
            self.assertEqual(repaired["lexiconSeedVersion"], SEED_LEXICON_VERSION)
            # 词条内容与顺序保持（除重复 id 改名外不变）
            self.assertEqual([e["word"] for e in repaired["lexicon"]], [e["word"] for e in lexicon])
            self.assertEqual(repaired["lexicon"][-5:], lexicon[-5:])
        finally:
            self.stop_server(srv)

        # 二次启动：幂等，不再备份；id 映射一致
        srv2, port2 = self._new_server()
        try:
            boot2 = _strict_json_loads(_http_request(port2, "GET", "/api/bootstrap")[2].decode("utf-8"))
            self.assertEqual(boot2["revision"], 9)
            self.assertEqual(len(boot2["lexicon"]), seed_count + 5)
            self.assertEqual([e["id"] for e in boot2["lexicon"]], ids)
            self.assertEqual(len(list(self.data_dir.glob("state.corrupt-*.json"))), 1)
            status, _h, payload = _http_request(
                port2,
                "PUT",
                "/api/project",
                body={"title": "改名后可继续写", "article": "重复 id 修复后可正常更新。"},
                headers={"If-Match": "9"},
            )
            self.assertEqual(status, 200, payload[:300])
            self.assertEqual(_decode(payload)["revision"], 10)
        finally:
            self.stop_server(srv2)

    def test_4_0_0_migration_with_duplicate_ids_renames_without_dropping_words(self):
        self.call("PUT", "/api/project", {"title": "迁移前项目", "article": "迁移保留正文。"})
        self.stop_server()
        state_path = self.data_dir / "state.json"
        state = _strict_state(state_path)
        seed_count = len(state["lexicon"])
        first = make_lex_entry("迁移重复甲", "action")
        first["id"] = "mig_dup"
        second = make_lex_entry("迁移重复乙", "emotion")
        second["id"] = "mig_dup"
        state["lexicon"].extend([first, second])
        state["lexiconSeedVersion"] = "4.0.0"
        state["revision"] = 3
        state_path.write_bytes(json.dumps(state, ensure_ascii=False).encode("utf-8"))

        srv, port = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:400])
            boot = _strict_json_loads(payload.decode("utf-8"))
            self.assertEqual(boot["revision"], 3)
            words = {e["word"]: e for e in boot["lexicon"]}
            self.assertIn("迁移重复甲", words)
            self.assertIn("迁移重复乙", words)
            self.assertEqual(len(boot["lexicon"]), seed_count + 2, "迁移 + 重复 id 改名不得丢词条")
            self.assertEqual(len({e["id"] for e in boot["lexicon"]}), seed_count + 2)
            self.assertEqual(words["迁移重复甲"]["id"], "mig_dup")
            self.assertNotEqual(words["迁移重复乙"]["id"], "mig_dup")
            self.assertTrue(words["迁移重复乙"]["id"].startswith("mig_dup-"))
            repaired = _strict_state(state_path)
            self.assertEqual(repaired["lexiconSeedVersion"], SEED_LEXICON_VERSION)
            self.assertEqual(len({e["id"] for e in repaired["lexicon"]}), seed_count + 2)
            self.assertEqual(len(list(self.data_dir.glob("state.corrupt-*.json"))), 1)
            self.assertEqual(boot["project"]["title"], "迁移前项目")
        finally:
            self.stop_server(srv)

    def test_5000_entry_legacy_state_with_duplicate_ids_loads_with_unique_ids(self):
        """DATA-07：5000 条旧 state 词库存在 2500 对重复 id → 全部保留、确定性改名、只备份一次。"""
        d = self.tmp / "dup5000"
        d.mkdir(parents=True, exist_ok=True)
        Storage(d)
        state_path = d / "state.json"
        state = _strict_state(state_path)
        entries = [make_lex_entry(f"旧词{i:04d}", "action") for i in range(5000)]
        for index, entry in enumerate(entries):
            entry["id"] = f"legacy_{index // 2:04d}"
        state["lexicon"] = entries
        state["revision"] = 11
        poisoned_bytes = json.dumps(state, ensure_ascii=False).encode("utf-8")
        state_path.write_bytes(poisoned_bytes)

        with self.assertLogs("zhangfa.storage", level="WARNING") as captured:
            boot = Storage(d).bootstrap()
        lexicon = boot["lexicon"]
        ids = [entry["id"] for entry in lexicon]
        self.assertEqual(len(lexicon), 5000)
        self.assertEqual(len(set(ids)), 5000, "5000 条词库载入后 id 必须全部唯一")
        self.assertEqual(
            ids[:4],
            ["legacy_0000", "legacy_0000-2", "legacy_0001", "legacy_0001-2"],
            "确定性改名：首个保留原 id，后来者从 -2 起递增",
        )
        self.assertEqual(
            {entry["word"] for entry in lexicon},
            {f"旧词{i:04d}" for i in range(5000)},
            "任何词条都不得丢失",
        )
        self.assertEqual(boot["revision"], 11)
        self.assertIn("重复的词条 id", "\n".join(captured.output))
        backups = list(d.glob("state.corrupt-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), poisoned_bytes)
        repaired = _strict_state(state_path)
        self.assertEqual(len(repaired["lexicon"]), 5000)
        self.assertEqual([entry["id"] for entry in repaired["lexicon"]], ids)
        self.assertEqual(repaired["revision"], 11)
        self.assertEqual(repaired["lexiconSeedVersion"], SEED_LEXICON_VERSION)
        again = Storage(d).bootstrap()
        self.assertEqual([entry["id"] for entry in again["lexicon"]], ids, "二次加载 id 映射一致（幂等）")
        self.assertEqual(len(list(d.glob("state.corrupt-*.json"))), 1, "二次加载不得再备份")
        self.assertEqual(again["revision"], 11)


class DataDirArgumentTests(_BaseFixCase):
    """DATA-08：--data-dir 为空/纯空白时不得回落 CWD；应参数错误退出 2 且不创建任何文件。"""

    def test_blank_data_dir_is_rejected_before_any_file_is_created(self):
        cwd = (self.tmp / "blank-data-dir-cwd").resolve()
        cwd.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.pop("ZHANGFA_DATA_DIR", None)
        env.pop("ZHANGFA_ALLOWED_ORIGINS", None)
        for value in ("   ", "", " \t  ", '""', ' "   " '):
            with self.subTest(value=value):
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", str(APP_SCRIPT), "--no-window", "--port", "0", "--data-dir", value],
                    cwd=str(cwd),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=40,
                )
                self.assertEqual(proc.returncode, 2, f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
                self.assertIn("--data-dir", proc.stderr)
                self.assertIn("空白", proc.stderr)
                self.assertEqual(list(cwd.iterdir()), [], f"--data-dir={value!r} 不得把当前工作目录当数据目录")
                for leftover in ("state.json", "runtime.json", "app.log", "exports"):
                    self.assertFalse((cwd / leftover).exists(), f"{leftover} 不应被创建于 CWD")

    def test_blank_env_data_dir_is_ignored_and_falls_back_to_default(self):
        sys.path.insert(0, str(ROOT))
        try:
            import app as app_module
        finally:
            sys.path.pop(0)
        local = (self.tmp / "localappdata").resolve()
        with mock.patch.dict(
            os.environ,
            {"ZHANGFA_DATA_DIR": "   ", "LOCALAPPDATA": str(local), "APPDATA": str(local)},
        ):
            candidates = app_module._data_dir_candidates(None)
            self.assertEqual(candidates[0], (local / "Zhangfa").resolve())
            self.assertNotEqual(candidates[0], Path.cwd().resolve())
        with mock.patch.dict(os.environ, {"ZHANGFA_DATA_DIR": "   "}):
            explicit = app_module._data_dir_candidates(str(self.tmp / "explicit-dir"))
            self.assertEqual(explicit[0], (self.tmp / "explicit-dir").resolve())

    def test_valid_explicit_data_dir_still_starts_and_exposes_meta(self):
        app_dir = (self.tmp / "good-data-dir").resolve()
        proc = _start_app(app_dir)
        try:
            runtime = _wait_app_ready(proc, app_dir)
            boot = _decode(self.request("GET", "/api/bootstrap", port=runtime["port"])[2])
            self.assertEqual(boot["meta"]["engineVersion"], ENGINE_VERSION)
            self.assertEqual(boot["meta"]["version"], APP_VERSION)
            self.assertEqual(boot["meta"]["dataDir"], str(app_dir))
            self.assertEqual(boot["revision"], 0)
            self.assertTrue((app_dir / "state.json").exists())
        finally:
            _stop_app(proc)

    def test_unrecoverable_state_is_backed_up_and_rebuilt(self):
        ref_lex_count = len(self.call("GET", "/api/bootstrap")[0]["lexicon"])
        cases = [
            ("invalid-json", '{"version": 1, "project": '),
            ("root-array", "[]"),
            ("root-null", "null"),
            ("bad-version", '{"version": 999, "revision": 5, "lexiconSeedVersion": "4.1.0"}'),
            ("empty-file", ""),
        ]
        for name, text in cases:
            with self.subTest(case=name):
                data_dir = self.tmp / f"corrupt-{name}"
                data_dir.mkdir()
                state_path = data_dir / "state.json"
                state_path.write_text(text, encoding="utf-8")
                srv, port = self._new_server(data_dir=data_dir)
                try:
                    status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
                    self.assertEqual(status, 200, payload[:300])
                    boot = _strict_json_loads(payload.decode("utf-8"))
                    self.assertEqual(boot["revision"], 0)
                    self.assertEqual(boot["reports"], [])
                    self.assertEqual(len(boot["lexicon"]), ref_lex_count)
                    self.assertTrue(boot["project"]["title"])
                    self.assertEqual(boot["meta"]["version"], APP_VERSION)
                    backups = list(data_dir.glob("state.corrupt-*.json"))
                    self.assertEqual(len(backups), 1, [p.name for p in backups])
                    self.assertEqual(backups[0].read_bytes(), text.encode("utf-8"))
                    rebuilt = _strict_state(state_path)
                    self.assertEqual(rebuilt["revision"], 0)
                    self.assertEqual(rebuilt["reports"], [])
                    self.assertEqual(rebuilt["lexiconSeedVersion"], SEED_LEXICON_VERSION)
                    self.assertEqual(len(rebuilt["lexicon"]), ref_lex_count)
                finally:
                    self.stop_server(srv)


# ---------------------------------------------------------------------------
# DATA-04：长文计算移出锁 + 冲突核对
# ---------------------------------------------------------------------------


class Data04ConcurrencyTests(_BaseFixCase):
    def test_concurrent_gets_are_not_blocked_while_analyze_runs(self):
        real_analyze = engine_module.analyze
        entered = threading.Event()
        release = threading.Event()

        def fake_analyze(*args, **kwargs):
            entered.set()
            if not release.wait(20):
                raise RuntimeError("测试等待 release 超时")
            return real_analyze(*args, **kwargs)

        result: dict = {}

        def run_check():
            try:
                status, hdrs, payload = self.request(
                    "POST",
                    "/api/check",
                    body={"project": make_project(title="锁外分析")},
                    headers={"If-Match": "0"},
                    timeout=90,
                )
                result.update(
                    status=status, headers=hdrs, data=json.loads(payload.decode("utf-8"))
                )
            except Exception as exc:  # noqa: BLE001
                result["exc"] = repr(exc)

        with mock.patch.object(engine_module, "analyze", side_effect=fake_analyze):
            thread = threading.Thread(target=run_check, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(15), "POST /api/check 未进入 engine.analyze")
                self.assertTrue(thread.is_alive(), "analyze 暂停期间 check 线程应仍在运行")
                latencies = []
                for _ in range(5):
                    started = time.perf_counter()
                    status, _hdrs, payload = self.request("GET", "/api/bootstrap", timeout=3.0)
                    latencies.append(time.perf_counter() - started)
                    self.assertEqual(status, 200, payload[:200])
                    boot = _decode(payload)
                    self.assertEqual(boot["revision"], 0)
                    self.assertEqual(boot["reports"], [])
                started = time.perf_counter()
                status, _hdrs, payload = self.request("GET", "/api/reports", timeout=3.0)
                reports_latency = time.perf_counter() - started
                self.assertEqual(status, 200, payload[:200])
                self.assertEqual(_decode(payload), {"reports": []})
                self.assertLess(max(latencies), 1.0, f"并发 GET 被 analyze 阻塞：最大 {max(latencies):.3f}s")
                self.assertLess(
                    reports_latency, 1.0, f"并发 GET /api/reports 被阻塞：{reports_latency:.3f}s"
                )
                self.assertTrue(thread.is_alive(), "GET 完成前 check 应仍在 analyze 中（证明未被锁串行）")
            finally:
                release.set()
                thread.join(timeout=60)
        self.assertNotIn("exc", result, result.get("exc"))
        self.assertEqual(result.get("status"), 200, str(result.get("data"))[:300])
        self.assertEqual(result["data"]["revision"], 1)
        self.assertEqual(result["headers"].get("etag"), '"1"')
        self.assertEqual(len(result["data"]["reports"]), 1)
        self.assertEqual(result["data"]["report"]["projectTitle"], "锁外分析")
        self.assertEqual(_strict_state(self.data_dir / "state.json")["revision"], 1)

    def test_500k_check_does_not_serialize_concurrent_get(self):
        article = (SAMPLE_ARTICLE * (MAX_ARTICLE_CHARS // len(SAMPLE_ARTICLE) + 1))[:MAX_ARTICLE_CHARS]
        self.assertEqual(len(article), 500000)
        real_analyze = engine_module.analyze
        started_event = threading.Event()
        finished_event = threading.Event()

        def fake_analyze(*args, **kwargs):
            started_event.set()
            try:
                return real_analyze(*args, **kwargs)
            finally:
                finished_event.set()

        result: dict = {}

        def run_check():
            try:
                status, hdrs, payload = self.request(
                    "POST",
                    "/api/check",
                    body={"project": make_project(title="五十万字长文", article=article)},
                    headers={"If-Match": "0"},
                    timeout=180,
                )
                result.update(
                    status=status, headers=hdrs, data=json.loads(payload.decode("utf-8"))
                )
            except Exception as exc:  # noqa: BLE001
                result["exc"] = repr(exc)

        with mock.patch.object(engine_module, "analyze", side_effect=fake_analyze):
            thread = threading.Thread(target=run_check, daemon=True)
            thread.start()
            try:
                self.assertTrue(started_event.wait(60), "500k 检查未开始 analyze")
                self.assertFalse(finished_event.is_set(), "analyze 应仍在计算 500k 字长文")
                latencies = []
                for _ in range(8):
                    started = time.perf_counter()
                    status, _hdrs, payload = self.request("GET", "/api/bootstrap", timeout=3.0)
                    latencies.append(time.perf_counter() - started)
                    self.assertEqual(status, 200, payload[:200])
                    data = _decode(payload)
                    self.assertEqual(data["revision"], 0)
                    self.assertEqual(data["reports"], [])
                self.assertTrue(thread.is_alive(), "GET 期间 500k check 应仍在运行")
                self.assertLess(
                    max(latencies),
                    1.0,
                    "500k analyze 期间并发 GET 延迟应 < 1s，实测 %.3fs" % max(latencies),
                )
            finally:
                thread.join(timeout=180)
        self.assertNotIn("exc", result, result.get("exc"))
        self.assertEqual(result.get("status"), 200, str(result.get("data"))[:300])
        self.assertEqual(result["data"]["revision"], 1)
        self.assertEqual(result["headers"].get("etag"), '"1"')
        report = result["data"]["report"]
        self.assertEqual(len(report["articleSnapshot"]), MAX_ARTICLE_CHARS)
        self.assertGreater(report["wordCount"], 0)
        self.assertEqual(len(result["data"]["reports"]), 1)

    def test_concurrent_checks_on_same_revision_one_wins_one_conflicts(self):
        real_analyze = engine_module.analyze
        barrier = threading.Barrier(2, timeout=20)

        def fake_analyze(*args, **kwargs):
            barrier.wait()
            return real_analyze(*args, **kwargs)

        results: list[dict] = []
        results_lock = threading.Lock()
        titles = ["并发甲", "并发乙"]

        def run_check(title):
            entry: dict = {"title": title}
            try:
                status, hdrs, payload = self.request(
                    "POST",
                    "/api/check",
                    body={"project": make_project(title=title)},
                    headers={"If-Match": "0"},
                    timeout=90,
                )
                entry.update(
                    status=status, headers=hdrs, data=json.loads(payload.decode("utf-8"))
                )
            except Exception as exc:  # noqa: BLE001
                entry["exc"] = repr(exc)
            with results_lock:
                results.append(entry)

        with mock.patch.object(engine_module, "analyze", side_effect=fake_analyze):
            threads = [threading.Thread(target=run_check, args=(title,), daemon=True) for title in titles]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=90)
        for entry in results:
            self.assertNotIn("exc", entry, entry.get("exc"))
        self.assertEqual(len(results), 2)
        self.assertEqual(sorted(e["status"] for e in results), [200, 409], results)
        winner = next(e for e in results if e["status"] == 200)
        loser = next(e for e in results if e["status"] == 409)
        self.assertEqual(winner["data"]["revision"], 1)
        self.assertEqual(winner["headers"].get("etag"), '"1"')
        self.assertEqual(winner["data"]["project"]["title"], winner["title"])
        self.assertEqual(winner["data"]["report"]["projectTitle"], winner["title"])
        self.assertEqual(
            [r["id"] for r in winner["data"]["reports"]], [winner["data"]["report"]["id"]]
        )
        self.assertEqual(loser["data"]["code"], "revision_conflict")
        self.assertEqual(loser["data"]["revision"], 1)
        self.assertEqual(
            loser["data"]["error"],
            "数据已被其他操作更新（当前 revision 为 1，请求基于 0），请刷新后重试",
        )
        self.assertNotIn("etag", loser["headers"])
        self.assertNotIn("access-control-allow-origin", loser["headers"])

        state = _strict_state(self.data_dir / "state.json")
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["project"]["title"], winner["title"])
        self.assertEqual(len(state["reports"]), 1)
        self.assertEqual(state["reports"][0]["projectTitle"], winner["title"])
        serialized = json.dumps(state, ensure_ascii=False)
        self.assertNotIn(loser["title"], serialized, "失败请求的标题/报告不得落盘")
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["revision"], 1)
        self.assertEqual([r["id"] for r in boot["reports"]], [winner["data"]["report"]["id"]])
        self.assertEqual(boot["reports"][0]["title"], winner["title"])

    def test_write_during_analyze_yields_409_without_committing_stale_result(self):
        real_analyze = engine_module.analyze
        entered = threading.Event()
        release = threading.Event()

        def fake_analyze(*args, **kwargs):
            entered.set()
            if not release.wait(30):
                raise RuntimeError("测试等待 release 超时")
            return real_analyze(*args, **kwargs)

        result: dict = {}

        def run_check():
            try:
                status, hdrs, payload = self.request(
                    "POST",
                    "/api/check",
                    body={"project": make_project(title="基于旧 revision 的审校")},
                    headers={"If-Match": "0"},
                    timeout=90,
                )
                result.update(
                    status=status, headers=hdrs, data=json.loads(payload.decode("utf-8"))
                )
            except Exception as exc:  # noqa: BLE001
                result["exc"] = repr(exc)

        with mock.patch.object(engine_module, "analyze", side_effect=fake_analyze):
            thread = threading.Thread(target=run_check, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(15), "check 未进入 engine.analyze")
                put, put_hdrs = self.call(
                    "PUT",
                    "/api/project",
                    {"title": "计算期间的写入", "article": "计算期间写入的正文。"},
                    headers={"If-Match": "0"},
                )
                self.assertEqual(put["revision"], 1)
                self.assertEqual(put["project"]["title"], "计算期间的写入")
                self.assertEqual(put_hdrs.get("etag"), '"1"')
            finally:
                release.set()
                thread.join(timeout=60)
        self.assertNotIn("exc", result, result.get("exc"))
        self.assertEqual(result.get("status"), 409, str(result.get("data"))[:300])
        self.assertEqual(result["data"]["code"], "revision_conflict")
        self.assertEqual(result["data"]["revision"], 1)
        self.assertEqual(
            result["data"]["error"],
            "数据已被其他操作更新（当前 revision 为 1，请求基于 0），请刷新后重试",
        )
        self.assertNotIn("etag", result["headers"])
        state = _strict_state(self.data_dir / "state.json")
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["project"]["title"], "计算期间的写入")
        self.assertEqual(state["reports"], [])
        self.assertNotIn("基于旧 revision 的审校", json.dumps(state, ensure_ascii=False))
        boot, _ = self.call("GET", "/api/bootstrap")
        self.assertEqual(boot["revision"], 1)
        self.assertEqual(boot["reports"], [])

        retried, retry_hdrs = self.call(
            "POST",
            "/api/check",
            {"project": make_project(title="重试成功")},
            headers={"If-Match": "1"},
        )
        self.assertEqual(retried["revision"], 2)
        self.assertEqual(retry_hdrs.get("etag"), '"2"')
        self.assertEqual(retried["report"]["projectTitle"], "重试成功")
        self.assertEqual(len(retried["reports"]), 1)
        state2 = _strict_state(self.data_dir / "state.json")
        self.assertEqual(state2["revision"], 2)
        self.assertEqual([r["projectTitle"] for r in state2["reports"]], ["重试成功"])

    def test_failed_check_leaves_no_partial_state_and_does_not_leak_internal_errors(self):
        state_path = self.data_dir / "state.json"
        self.call("GET", "/api/bootstrap")
        state_before = state_path.read_bytes()

        def check_raw(title):
            return self.request(
                "POST",
                "/api/check",
                body={"project": make_project(title=title)},
                headers={"If-Match": "0"},
                timeout=60,
            )

        # A) 引擎 ValueError → 400，中文错误透传（可读），无副作用
        with mock.patch.object(engine_module, "analyze", side_effect=ValueError("模拟输入无法分析")):
            status, hdrs, payload = check_raw("失败A")
        self.assertEqual(status, 400, payload[:300])
        data = json.loads(payload.decode("utf-8"))
        self.assertIn("模拟输入无法分析", data.get("error", ""))
        self.assertNotIn("etag", hdrs)
        self.assertEqual(state_path.read_bytes(), state_before)

        # B) 引擎 RuntimeError → 500，通用中文错误，不泄漏内部消息 / traceback
        with mock.patch.object(engine_module, "analyze", side_effect=RuntimeError("内部秘密 token-xyz")):
            status, hdrs, payload = check_raw("失败B")
        self.assertEqual(status, 500, payload[:300])
        self.assertEqual(
            json.loads(payload.decode("utf-8")),
            {"error": "服务器内部错误，请稍后重试或查看日志", "code": "internal_error"},
        )
        raw_text = payload.decode("utf-8", "replace")
        for secret in ("token-xyz", "RuntimeError", "Traceback", 'File "'):
            self.assertNotIn(secret, raw_text)
        self.assertNotIn("etag", hdrs)
        self.assertEqual(state_path.read_bytes(), state_before)

        # C) 引擎返回非对象 → 500「无效的报告数据」，不半写、不泄漏 traceback
        with mock.patch.object(engine_module, "analyze", return_value="不是报告"):
            status, _hdrs, payload = check_raw("失败C")
        self.assertEqual(status, 500, payload[:300])
        data = json.loads(payload.decode("utf-8"))
        self.assertIn("无效的报告数据", data.get("error", ""))
        self.assertNotIn("Traceback", payload.decode("utf-8", "replace"))
        self.assertEqual(state_path.read_bytes(), state_before)

        # D) 落盘失败（os.replace OSError）→ 500「保存数据失败」，不回显原始异常文本，旧 state 不变、无 tmp 残留
        with mock.patch.object(storage_module.os, "replace", side_effect=OSError("模拟落盘失败")):
            status, _hdrs, payload = check_raw("失败D")
        self.assertEqual(status, 500, payload[:300])
        data = json.loads(payload.decode("utf-8"))
        self.assertIn("保存数据失败", data.get("error", ""))
        self.assertIn("原文件未改动", data.get("error", ""))
        self.assertNotIn("模拟落盘失败", payload.decode("utf-8", "replace"), "500 不得回显原始异常文本")
        self.assertNotIn("Traceback", payload.decode("utf-8", "replace"))
        self.assertEqual(state_path.read_bytes(), state_before, "落盘失败后 state.json 必须保持原样")
        self.assertEqual(list(self.data_dir.glob("state.json.*.tmp")), [], "失败后不得残留临时文件")
        boot, _ = self.call("GET", "/api/bootstrap", auto_revision=False)
        self.assertEqual(boot["revision"], 0)
        self.assertEqual(boot["reports"], [])
        self.assertEqual(boot["project"]["title"], "雾港来信")

        # E) 失败之后仍可正常提交（无半提交/无卡死）→ rev 0 → 1
        data, hdrs = self.call("POST", "/api/check", {"project": make_project(title="失败后成功")})
        self.assertEqual(data["revision"], 1)
        self.assertEqual(hdrs.get("etag"), '"1"')
        self.assertEqual(data["report"]["projectTitle"], "失败后成功")
        self.assertEqual(len(data["reports"]), 1)
        self.assertEqual(len(_strict_state(state_path)["reports"]), 1)


# ---------------------------------------------------------------------------
# lexicon 4.1.0（ENG-03）：旧 state 迁移清退旧内置场景词、保留用户自建、幂等
# ---------------------------------------------------------------------------


class LexiconMigrationTests(_BaseFixCase):
    def test_4_0_0_state_migration_retires_only_builtin_scene_words(self):
        self.call("PUT", "/api/project", {"title": "迁移前项目", "article": "迁移保留正文。"})
        saved_project = self.call("GET", "/api/bootstrap")[0]["project"]
        created = self.create_report(project=saved_project)
        report_id = created["report"]["id"]
        self.assertEqual(created["project"]["title"], "迁移前项目")
        self.assertEqual(created["revision"], 2)
        self.stop_server()

        state_path = self.data_dir / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["revision"], 2)
        self.assertEqual(state["project"]["title"], "迁移前项目")
        self.assertEqual(len(state["reports"]), 1)
        self.assertEqual(state["reports"][0]["id"], report_id)
        base_count = len(state["lexicon"])
        scene_words = {e["word"] for e in state["lexicon"] if e["category"] == "scene"}
        candidates = [w for w in sorted(RETIRED_SCENE_WORDS) if w not in scene_words]
        self.assertGreaterEqual(len(candidates), 2)
        retired_builtin_word, retired_custom_word = candidates[0], candidates[1]
        template = next(e for e in state["lexicon"] if e["category"] == "scene" and e["builtin"] is True)
        old_builtin = copy.deepcopy(template)
        old_builtin.update({"id": "lscn-old-retired-builtin", "word": retired_builtin_word, "builtin": True})
        retired_custom = copy.deepcopy(template)
        retired_custom.update(
            {"id": "lscn-user-retired-custom", "word": retired_custom_word, "builtin": False}
        )
        kept_custom = copy.deepcopy(template)
        kept_custom.update({"id": "lscn-user-kept-custom", "word": "自定义海雾走廊", "builtin": False})
        state["lexicon"].extend([old_builtin, retired_custom, kept_custom])
        state["lexiconSeedVersion"] = "4.0.0"
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        srv, port = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:300])
            boot = _strict_json_loads(payload.decode("utf-8"))
            self.assertEqual(SEED_LEXICON_VERSION, DEFAULT_LEXICON_VERSION)
            self.assertEqual(boot["revision"], 2)
            self.assertEqual(boot["project"]["title"], "迁移前项目")
            self.assertEqual([r["id"] for r in boot["reports"]], [report_id])
            words = {e["word"]: e for e in boot["lexicon"]}
            self.assertEqual(len(boot["lexicon"]), base_count + 2, "只清退 1 条旧内置 retired 场景词，保留 2 条用户自建")
            self.assertNotIn(retired_builtin_word, words, "旧内置 retired 场景词应被清退")
            self.assertIn(retired_custom_word, words, "用户自建（builtin=False）的 retired 同名词必须保留")
            self.assertIs(words[retired_custom_word]["builtin"], False)
            self.assertIn("自定义海雾走廊", words)
            self.assertIs(words["自定义海雾走廊"]["builtin"], False)
            backups = list(self.data_dir.glob("state.corrupt-*.json"))
            self.assertEqual(backups, [], "正常迁移不是损坏修复，不应产生 corrupt 备份")
            migrated = _strict_state(state_path)
            self.assertEqual(migrated["lexiconSeedVersion"], SEED_LEXICON_VERSION)
            self.assertEqual(migrated["revision"], 2)
            self.assertEqual(migrated["project"]["title"], "迁移前项目")
            self.assertEqual(len(migrated["reports"]), 1)
            self.assertEqual(len(migrated["lexicon"]), base_count + 2)
            self.assertNotIn(retired_builtin_word, {e["word"] for e in migrated["lexicon"]})
            report_still = _strict_json_loads(
                _http_request(port, "GET", f"/api/reports/{report_id}")[2].decode("utf-8")
            )
            self.assertEqual(report_still["report"]["id"], report_id)
        finally:
            self.stop_server(srv)

        # 二次启动：marker 已是当前词库版本，不再清理用户自建同名 retired 词（幂等）
        srv2, port2 = self._new_server()
        try:
            status, _hdrs, payload = _http_request(port2, "GET", "/api/bootstrap")
            self.assertEqual(status, 200, payload[:300])
            boot2 = _strict_json_loads(payload.decode("utf-8"))
            self.assertEqual(boot2["revision"], 2)
            self.assertEqual(len(boot2["lexicon"]), base_count + 2)
            words2 = {e["word"] for e in boot2["lexicon"]}
            self.assertIn(retired_custom_word, words2, "二次启动必须幂等，不得再次清退用户自建词")
            self.assertNotIn(retired_builtin_word, words2)
            self.assertEqual(list(self.data_dir.glob("state.corrupt-*.json")), [])
            self._rev = None
            reset, reset_hdrs = self.call("POST", "/api/lexicon/reset", {}, port=port2)
            self.assertEqual(reset["revision"], 3)
            self.assertEqual(reset_hdrs.get("etag"), '"3"')
            self.assertEqual(len(reset["lexicon"]), base_count)
            self.assertNotIn("自定义海雾走廊", {e["word"] for e in reset["lexicon"]})
            self.assertNotIn(retired_custom_word, {e["word"] for e in reset["lexicon"]})
            state_after = _strict_state(state_path)
            self.assertEqual(state_after["revision"], 3)
            self.assertEqual(state_after["lexiconSeedVersion"], SEED_LEXICON_VERSION)
            self.assertEqual(len(state_after["lexicon"]), base_count)
            self.assertEqual(len(state_after["reports"]), 1)
        finally:
            self.stop_server(srv2)
