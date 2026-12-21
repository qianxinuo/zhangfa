"""章法 · 叙事要素审校台 — 标准库 HTTP 服务。

用法::

    python -m backend.server --port 8787 --data-dir .\data\zhangfa

- 只监听 ``127.0.0.1``；JSON UTF-8；错误统一为 ``{"error": "中文提示"}``；
- ``create_server(port=0, data_dir=None) -> (server, port)`` 供桌面启动器与测试复用；
- 静态资源来自 ``web/dist``（PyInstaller 下来自 ``_MEIPASS/web/dist``）；
- CORS ``*`` 且处理 OPTIONS 预检，方便 Vite 开发服务器直连本服务。
"""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from . import APP_NAME, APP_VERSION
from . import storage as storage_module
from .storage import (
    NotFoundError,
    Storage,
    StorageError,
    ValidationError,
)

logger = logging.getLogger("zhangfa.server")

MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MB，远大于一篇文章 + 词库的体量

_MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
    ".xml": "application/xml; charset=utf-8",
}

_MISSING_WEB_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>章法 · 前端页面尚未构建</title>
<style>
  html,body{margin:0;height:100%;background:#F3EEE5;color:#202822;
    font-family:"Noto Sans SC","Microsoft YaHei UI","Segoe UI",sans-serif;}
  main{max-width:640px;margin:12vh auto 0;padding:40px 44px;background:#FBF8F2;
    border:1px solid #E3D9CA;border-radius:20px;box-shadow:0 18px 50px rgba(32,40,34,.08);}
  h1{font-family:"STSong","SimSun",serif;font-size:28px;margin:0 0 16px;letter-spacing:.04em;}
  p{line-height:1.9;color:#4F5A52;margin:10px 0;}
  code{background:#F3EEE5;border:1px solid #E3D9CA;border-radius:6px;padding:1px 7px;
    font-family:Consolas,"Cascadia Mono",monospace;font-size:.92em;}
  em{font-style:normal;color:#BE4B33;}
</style>
</head>
<body>
<main>
  <h1>章法 · 前端页面尚未构建</h1>
  <p>本地服务已经启动，但没有找到 <code>web/dist/index.html</code>。</p>
  <p>请在项目根目录运行 <code>build.ps1</code>，或在 <code>web</code> 目录执行
     <code>pnpm install</code> 与 <code>pnpm build</code> 后刷新本页。</p>
  <p><em>数据服务本身无需前端即可使用：<code>/api/health</code> 可正常访问。</em></p>
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------


class MethodNotAllowedError(StorageError):
    """路径存在但方法不对 → 405。"""

    status = 405

    def __init__(self, allowed: tuple[str, ...]):
        super().__init__("该接口不支持此请求方法")
        self.allowed = tuple(allowed)


def _require_method(method: str, allowed: tuple[str, ...]) -> None:
    if method not in allowed:
        raise MethodNotAllowedError(allowed)


# ---------------------------------------------------------------------------
# 服务器与路径解析
# ---------------------------------------------------------------------------


def resolve_web_dir() -> Path:
    """查找前端构建产物目录（源码运行与 PyInstaller 冻结环境均可）。"""
    candidates: list[Path] = []
    env = (os.environ.get("ZHANGFA_WEB_DIR") or "").strip()
    if env:
        candidates.append(Path(os.path.expandvars(os.path.expanduser(env))))
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "web" / "dist")
        try:
            candidates.append(Path(sys.executable).resolve().parent / "web" / "dist")
        except OSError:
            pass
    candidates.append(Path(__file__).resolve().parent.parent / "web" / "dist")

    for candidate in candidates:
        try:
            if (candidate / "index.html").is_file():
                return candidate.resolve()
        except OSError:
            continue
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate.resolve()
        except OSError:
            continue
    return candidates[-1]


class ZhangfaHTTPServer(ThreadingHTTPServer):
    """带 storage / web_dir 的 ThreadingHTTPServer。"""

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, server_address: tuple[str, int], handler_cls, *, storage: Storage, web_dir: Path):
        self.storage = storage
        self.web_dir = web_dir
        super().__init__(server_address, handler_cls)


def create_server(port: int = 0, data_dir: Optional[Any] = None, web_dir: Optional[Any] = None):
    """创建并绑定服务（尚未开始 serve）。

    返回 ``(server, port)``；``port=0`` 时由系统选择空闲端口。
    只绑定 ``127.0.0.1``。
    """
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
        raise ValueError("端口必须是 0–65535 之间的整数")
    store = Storage(data_dir)
    resolved_web = Path(web_dir).resolve() if web_dir is not None else resolve_web_dir()
    server = ZhangfaHTTPServer(("127.0.0.1", port), ZhangfaHandler, storage=store, web_dir=resolved_web)
    actual_port = int(server.server_address[1])
    logger.info("服务已绑定 127.0.0.1:%d（数据目录：%s）", actual_port, store.data_dir)
    return server, actual_port


# ---------------------------------------------------------------------------
# 请求处理
# ---------------------------------------------------------------------------


class ZhangfaHandler(BaseHTTPRequestHandler):
    server: ZhangfaHTTPServer
    server_version = f"Zhangfa/{APP_VERSION}"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # -- 日志：默认静默（写入 debug），由 app.py 统一接管日志 -----------------

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.debug("%s - %s", self.address_string(), fmt % args)

    # -- 通用响应头 ----------------------------------------------------------

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        head: bool = False,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _send_json(
        self,
        status: int,
        payload: Any,
        *,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send_bytes(
            status,
            body,
            "application/json; charset=utf-8",
            head=getattr(self, "_head_only", False),
            extra_headers=headers,
        )

    # -- HTTP 方法入口 -------------------------------------------------------

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_HEAD(self) -> None:
        self._dispatch("HEAD")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    # -- 分发 ----------------------------------------------------------------

    def _dispatch(self, method: str) -> None:
        self._head_only = method == "HEAD"
        try:
            parsed = urllib.parse.urlsplit(self.path)
            raw_path = parsed.path or "/"
            try:
                path = urllib.parse.unquote(raw_path, errors="strict")
            except UnicodeDecodeError as exc:
                raise ValidationError("请求路径编码无效") from exc
            if "\x00" in path:
                raise ValidationError("请求路径无效")
            if path == "/api" or path.startswith("/api/"):
                route_method = "GET" if method == "HEAD" else method
                self._handle_api(route_method, path)
            elif method in ("GET", "HEAD"):
                self._serve_static(path, head=(method == "HEAD"))
            else:
                self._send_json(
                    405,
                    {"error": "该接口不支持此请求方法"},
                    extra_headers={"Allow": "GET, HEAD, OPTIONS"},
                )
        except StorageError as exc:
            extra: Optional[dict[str, str]] = None
            if isinstance(exc, MethodNotAllowedError):
                extra = {"Allow": ", ".join(exc.allowed) + ", OPTIONS"}
            try:
                self._send_json(getattr(exc, "status", 500), {"error": str(exc) or "请求处理失败"}, extra_headers=extra)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001 - 统一 500，不中断服务
            logger.exception("处理请求失败：%s %s", method, getattr(self, "path", "?"))
            try:
                self._send_json(500, {"error": f"服务器内部错误：{exc}"})
            except Exception:  # noqa: BLE001
                self.close_connection = True

    # -- 请求体 --------------------------------------------------------------

    def _read_json_body(self, *, required: bool = True) -> dict:
        header = self.headers.get("Content-Length")
        if header is None:
            length = 0
        else:
            try:
                length = int(header.strip())
            except (TypeError, ValueError) as exc:
                raise ValidationError("请求头 Content-Length 无效") from exc
            if length < 0:
                raise ValidationError("请求头 Content-Length 无效")
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            raise ValidationError("请求体过大（上限 8 MB）")
        raw = b""
        if length:
            raw = self.rfile.read(length)
            if len(raw) < length:
                self.close_connection = True
                raise ValidationError("请求体不完整，请重试")
        if not raw.strip():
            if required:
                raise ValidationError("请求体不能为空")
            return {}
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("请求体不是有效的 JSON") from exc
        if not isinstance(data, dict):
            raise ValidationError("请求体应为 JSON 对象")
        return data

    # -- API 路由 ------------------------------------------------------------

    def _handle_api(self, method: str, path: str) -> None:
        store = self.server.storage
        norm = path.rstrip("/") or "/"

        if norm == "/api/health":
            _require_method(method, ("GET",))
            self._send_json(200, {"ok": True, "name": APP_NAME, "version": APP_VERSION})
            return

        if norm == "/api/bootstrap":
            _require_method(method, ("GET",))
            self._send_json(200, store.bootstrap())
            return

        if norm == "/api/project":
            _require_method(method, ("PUT",))
            body = self._read_json_body()
            project = store.set_project(body)
            self._send_json(200, {"project": project})
            return

        if norm == "/api/lexicon":
            _require_method(method, ("PUT",))
            body = self._read_json_body()
            if "entries" not in body:
                raise ValidationError("缺少 entries 字段")
            lexicon = store.set_lexicon(body.get("entries"))
            self._send_json(200, {"lexicon": lexicon})
            return

        if norm == "/api/lexicon/reset":
            _require_method(method, ("POST",))
            self._read_json_body(required=False)
            lexicon = store.reset_lexicon()
            self._send_json(200, {"lexicon": lexicon})
            return

        if norm == "/api/demo":
            _require_method(method, ("POST",))
            self._read_json_body(required=False)
            project = store.reset_demo()
            self._send_json(200, {"project": project})
            return

        if norm == "/api/check":
            _require_method(method, ("POST",))
            body = self._read_json_body()
            if "project" not in body:
                raise ValidationError("缺少 project 字段")
            report, project, reports = store.check(body.get("project"))
            self._send_json(200, {"report": report, "project": project, "reports": reports})
            return

        if norm == "/api/reports":
            _require_method(method, ("GET",))
            self._send_json(200, {"reports": store.list_reports()})
            return

        if norm == "/api/reports/bulk-delete":
            # v3：批量删除（body {"ids": [...]}，1–100 个非空字符串；未知 id 忽略）。
            # 必须放在 /api/reports/<id> 前缀分支之前，否则会被当作报告 id "bulk-delete"。
            _require_method(method, ("POST",))
            body = self._read_json_body()
            result = store.delete_reports(body)
            self._send_json(200, result)
            return

        if norm.startswith("/api/reports/"):
            report_id = norm[len("/api/reports/"):]
            if not report_id or "/" in report_id:
                raise NotFoundError("未找到该审校报告，可能已被删除")
            if method == "GET":
                self._send_json(200, {"report": store.get_report(report_id)})
                return
            if method == "DELETE":
                reports = store.delete_report(report_id)
                self._send_json(200, {"ok": True, "reports": reports})
                return
            _require_method(method, ("GET", "DELETE"))
            return

        if norm == "/api/export":
            _require_method(method, ("POST",))
            body = self._read_json_body()
            result = store.export_report(body.get("reportId"), body.get("format", "md"))
            self._send_json(200, result)
            return

        if norm == "/api/open-folder":
            _require_method(method, ("POST",))
            body = self._read_json_body(required=False)
            target = body.get("target", "exports")
            if target is None:
                target = "exports"
            if target not in ("exports", "data"):
                raise ValidationError("target 仅支持 exports 或 data")
            folder = store.exports_dir if target == "exports" else store.data_dir
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise StorageError(f"无法创建目录：{folder}（{exc}）") from exc
            if not storage_module.open_folder(str(folder)):
                logger.warning("打开文件夹失败（已忽略）：%s", folder)
            self._send_json(200, {"ok": True, "path": str(folder)})
            return

        raise NotFoundError("接口不存在")

    # -- 静态资源 ------------------------------------------------------------

    def _serve_static(self, path: str, *, head: bool = False) -> None:
        web_dir = self.server.web_dir
        index_path = web_dir / "index.html"
        if not index_path.is_file():
            self._send_bytes(
                503,
                _MISSING_WEB_HTML.encode("utf-8"),
                "text/html; charset=utf-8",
                head=head,
                extra_headers={"Cache-Control": "no-store"},
            )
            return

        rel = path.lstrip("/").replace("\\", "/")
        if rel == "":
            rel = "index.html"
        segments = [segment for segment in rel.split("/") if segment != ""]
        if not segments or any(segment == ".." or ":" in segment for segment in segments):
            raise NotFoundError("资源不存在")
        rel = "/".join(segments)

        root = web_dir.resolve()
        try:
            candidate = (root / rel).resolve()
        except OSError as exc:
            raise NotFoundError("资源不存在") from exc
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise NotFoundError("资源不存在") from exc
        if not candidate.is_file():
            # SPA 兜底：无扩展名的前端路由回退到 index.html；其余（含 assets）返回 404。
            name = segments[-1]
            if "." not in name and not rel.startswith("assets/"):
                candidate = index_path.resolve()
                rel = "index.html"
            else:
                raise NotFoundError("资源不存在")

        try:
            data = candidate.read_bytes()
        except FileNotFoundError as exc:
            raise NotFoundError("资源不存在") from exc
        except OSError as exc:
            raise StorageError(f"读取静态资源失败：{exc}") from exc

        suffix = candidate.suffix.lower()
        content_type = _MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if rel == "index.html":
            cache_control = "no-store"
        elif rel.startswith("assets/"):
            cache_control = "public, max-age=31536000, immutable"
        else:
            cache_control = "public, max-age=600"
        self._send_bytes(
            200,
            data,
            content_type,
            head=head,
            extra_headers={"Cache-Control": cache_control},
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.server",
        description="章法 · 叙事要素审校台 本地 HTTP 服务（仅监听 127.0.0.1）",
    )
    parser.add_argument("--port", type=int, default=8787, help="监听端口，默认 8787；0 表示自动选择空闲端口")
    parser.add_argument("--data-dir", default=None, help="数据目录（默认 %%LOCALAPPDATA%%\\Zhangfa 或 ZHANGFA_DATA_DIR）")
    args = parser.parse_args(argv)

    if not (0 <= args.port <= 65535):
        parser.error("--port 必须在 0–65535 之间")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    try:
        server, port = create_server(port=args.port, data_dir=args.data_dir)
    except OSError as exc:
        print(f"无法启动服务：{exc}", file=sys.stderr)
        return 1
    except StorageError as exc:
        print(f"无法初始化数据：{exc}", file=sys.stderr)
        return 1

    url = f"http://127.0.0.1:{port}/"
    print(f"{APP_NAME} 本地服务已启动：{url}", flush=True)
    print(f"数据目录：{server.storage.data_dir}", flush=True)
    print("按 Ctrl+C 停止服务。", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n正在停止服务…", flush=True)
    finally:
        try:
            server.server_close()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
