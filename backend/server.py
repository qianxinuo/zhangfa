"""章法 · 叙事要素审校台 — 标准库 HTTP 服务。

用法::

    python -m backend.server --port 8787 --data-dir .\\data\\zhangfa

- 只监听 ``127.0.0.1``；JSON UTF-8；错误统一为 ``{"error": "中文提示", "code": "..."}``；
- SEC-01：Host 仅接受 loopback（``127.0.0.1`` / ``localhost`` / ``[::1]``，可带端口），否则 403；
  跨源默认拒绝，仅同源（``Origin == http://<Host>``）或显式白名单
  （``allowed_origins`` / ``ZHANGFA_ALLOWED_ORIGINS``，精确 origin）放行并回显该 Origin；
- ``create_server(port=0, data_dir=None, allowed_origins=None) -> (server, port)`` 供桌面启动器与测试复用；
- 静态资源来自 ``web/dist``（PyInstaller 下来自 ``_MEIPASS/web/dist``）；
- DATA-02：所有状态变更请求必须带 ``If-Match``（当前整数 revision）；成功响应带新 ``revision`` 与 ``ETag``。
"""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import re
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from . import APP_NAME, APP_VERSION
from . import storage as storage_module
from .storage import (
    NotFoundError,
    RevisionInvalidError,
    RevisionRequiredError,
    Storage,
    StorageError,
    ValidationError,
)

logger = logging.getLogger("zhangfa.server")

MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MB，远大于一篇文章 + 词库的体量

# SEC-01：Host 只允许 loopback（可带端口）；Origin 白名单只接受精确的 http(s) origin。
_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?$")
_ALLOWED_ORIGIN_RE = re.compile(r"^https?://[^\s/?#]+$")
_IF_MATCH_INT_RE = re.compile(r"^[0-9]+$")

_INTERNAL_ERROR_MESSAGE = "服务器内部错误，请稍后重试或查看日志"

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


class SecurityError(StorageError):
    """SEC-01：Host / Origin 安全校验失败 → 403（无 CORS 头、无副作用）。"""

    status = 403
    code = "forbidden"


class InvalidHostError(SecurityError):
    """Host 不是允许的 loopback 主机（含 DNS rebinding 域名）→ 403。"""

    code = "invalid_host"


class CrossOriginForbiddenError(SecurityError):
    """请求带有非允许来源的 Origin → 403（任何路由/副作用之前）。"""

    code = "cross_origin_forbidden"

    def __init__(self) -> None:
        super().__init__("跨源请求被拒绝：仅允许同源或显式配置的开发来源")


def _require_method(method: str, allowed: tuple[str, ...]) -> None:
    if method not in allowed:
        raise MethodNotAllowedError(allowed)


def _normalize_allowed_origins(value: Any) -> frozenset[str]:
    """规范化显式跨源白名单：精确 origin（去空白、尾斜杠；scheme/host 小写）；忽略通配与非法项。"""
    if value is None:
        return frozenset()
    if isinstance(value, str):
        raw_items: list[Any] = value.split(",")
    else:
        try:
            raw_items = list(value)
        except TypeError:
            logger.warning("allowed_origins 配置无效（%r），已忽略", value)
            return frozenset()
    result: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            continue
        candidate = item.strip().rstrip("/")
        if not candidate:
            continue
        if "*" in candidate or not _ALLOWED_ORIGIN_RE.match(candidate):
            logger.warning("忽略无效的 allowed_origins 项：%r（仅支持精确 origin，如 http://127.0.0.1:5173）", item)
            continue
        scheme, _, rest = candidate.partition("://")
        result.add(f"{scheme.lower()}://{rest.lower()}")
    return frozenset(result)


def _env_allowed_origins() -> frozenset[str]:
    return _normalize_allowed_origins(os.environ.get("ZHANGFA_ALLOWED_ORIGINS", ""))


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
    # DATA-01：禁止地址/端口复用，同端口第二个实例必须 bind 失败（不能两个进程同时监听）。
    allow_reuse_address = False
    allow_reuse_port = False
    request_queue_size = 64

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls,
        *,
        storage: Optional[Storage],
        web_dir: Path,
        allowed_origins: frozenset[str] = frozenset(),
    ):
        self.storage = storage
        self.web_dir = web_dir
        self.allowed_origins = frozenset(allowed_origins)
        super().__init__(server_address, handler_cls)

    def server_bind(self) -> None:
        # DATA-01：Windows 下显式 SO_EXCLUSIVEADDRUSE（禁止其他 socket 复用同一端口），再 bind。
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                logger.warning("无法设置 SO_EXCLUSIVEADDRUSE，回退为系统默认独占行为", exc_info=True)
        super().server_bind()


def create_server(
    port: int = 0,
    data_dir: Optional[Any] = None,
    web_dir: Optional[Any] = None,
    *,
    allowed_origins: Optional[Any] = None,
):
    """创建并绑定服务（尚未开始 serve）。

    返回 ``(server, port)``；``port=0`` 时由系统选择空闲端口。
    只绑定 ``127.0.0.1``；先完成端口绑定再加载数据（同端口冲突时不触碰数据目录）。
    ``allowed_origins``：显式跨源白名单（精确 origin 列表，或逗号分隔字符串）；默认空。
    环境变量 ``ZHANGFA_ALLOWED_ORIGINS`` 会与参数合并（两者都允许）；不会默认放行任何来源。
    """
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
        raise ValueError("端口必须是 0–65535 之间的整数")
    resolved_web = Path(web_dir).resolve() if web_dir is not None else resolve_web_dir()
    origins = _normalize_allowed_origins(allowed_origins) | _env_allowed_origins()
    # DATA-01：先独占绑定端口，再加载数据 —— 同端口第二个实例直接 bind 失败，且无任何数据副作用。
    server = ZhangfaHTTPServer(
        ("127.0.0.1", port),
        ZhangfaHandler,
        storage=None,
        web_dir=resolved_web,
        allowed_origins=origins,
    )
    try:
        store = Storage(data_dir)
    except BaseException:
        server.server_close()
        raise
    server.storage = store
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
        # SEC-01：只有同源 / 白名单来源才回显确切 Origin；否则不发任何 CORS 头。
        origin = getattr(self, "_cors_origin", None)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, If-Match")
            self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("X-Content-Type-Options", "nosniff")

    # -- SEC-01：Host / Origin 校验 ------------------------------------------

    def _reset_security_state(self) -> None:
        self._cors_origin: Optional[str] = None
        self._head_only = False
        self._body_pending = False
        self._body_length: Optional[int] = None
        self._body_chunked = False

    # -- 未读请求体 / keep-alive 安全 ----------------------------------------

    def _sniff_body(self) -> None:
        """记录本请求是否带请求体。

        HTTP/1.1 keep-alive 下，若在读取请求体之前就发送错误响应（403/405/409/428/400 等），
        残留的 body 会被下一条请求行误当成请求体（串流）。``_send_bytes`` 会据此排空或关闭连接。
        """
        self._body_pending = False
        self._body_length = None
        self._body_chunked = False
        if self.headers.get("Transfer-Encoding"):
            self._body_chunked = True
            self._body_pending = True
            return
        header = self.headers.get("Content-Length")
        if header is None:
            return
        try:
            length = int(header.strip())
        except (TypeError, ValueError):
            self._body_pending = True  # 长度无法解析：错误响应后直接关连接
            return
        if length < 0:
            self._body_pending = True
            return
        if length > 0:
            self._body_length = length
            self._body_pending = True

    def _discard_unread_body(self) -> None:
        """发送响应前排空尚未消费的请求体（仅限 Content-Length 合法且 ≤ 单请求上限）。

        正常路径 ``_read_json_body`` 已消费请求体并清除 ``_body_pending``；这里的排空只服务于
        提前拒绝（Host/Origin 校验、405、If-Match 缺失/非法/冲突、404 等）。无法安全排空时
        （分块传输、长度非法、超过 8 MB、读取不完整）则关闭连接，绝不把 body 留给下一条请求。
        """
        if not getattr(self, "_body_pending", False):
            return
        self._body_pending = False
        length = getattr(self, "_body_length", None)
        if (
            getattr(self, "_body_chunked", False)
            or length is None
            or length <= 0
            or length > MAX_BODY_BYTES
        ):
            self.close_connection = True
            return
        try:
            data = self.rfile.read(length)
        except Exception:  # noqa: BLE001 - 读取失败时关闭连接即可
            data = b""
        if len(data) < length:
            self.close_connection = True

    def _validated_host(self) -> str:
        """校验 Host：仅 loopback（127.0.0.1 / localhost / [::1]，可带端口），否则 403。"""
        values = self.headers.get_all("Host") or []
        if len(values) != 1:
            raise InvalidHostError("Host 请求头无效：只接受本机地址 127.0.0.1、localhost 或 [::1]")
        host = (values[0] or "").strip().lower()
        if not _HOST_RE.match(host):
            raise InvalidHostError("Host 请求头无效：只接受本机地址 127.0.0.1、localhost 或 [::1]")
        port_text = _HOST_RE.match(host).group(2)  # type: ignore[union-attr]
        if port_text is not None and not (1 <= int(port_text) <= 65535):
            raise InvalidHostError("Host 请求头中的端口无效")
        return host

    def _origin_header(self) -> Optional[str]:
        """读取 Origin 头：无 → None；多个 → 非法哨兵（一律拒绝）。"""
        values = self.headers.get_all("Origin") or []
        if not values:
            return None
        if len(values) > 1:
            return "\x00invalid"
        return (values[0] or "").strip()

    def _request_origin(self, host_header: str) -> Optional[str]:
        """返回应允许并回显的 Origin；None 表示非浏览器调用（无 Origin）。

        非法跨源（空 Origin、多个 Origin、``null``、其他站点）→ CrossOriginForbiddenError(403)。
        默认拒绝跨源：仅显式白名单，或 ``Origin == http://<Host>``（同源）放行。
        """
        origin = self._origin_header()
        if origin is None:
            return None
        if not origin or origin == "\x00invalid":
            raise CrossOriginForbiddenError()
        normalized = origin.lower()
        if normalized in self.server.allowed_origins:
            return origin
        # 同源：Origin 必须与 http://<Host> 完全一致（Host 已通过 loopback 校验；仅 http）。
        if normalized == f"http://{host_header}":
            return origin
        raise CrossOriginForbiddenError()

    def _error_payload(self, exc: StorageError) -> dict:
        """中文错误 JSON：error + 可选稳定 code / 当前 revision。"""
        payload: dict[str, Any] = {"error": str(exc) or "请求处理失败"}
        code = getattr(exc, "code", None)
        if isinstance(code, str) and code:
            payload["code"] = code
        revision = getattr(exc, "revision", None)
        if isinstance(revision, int) and not isinstance(revision, bool):
            payload["revision"] = revision
        return payload

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        head: bool = False,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        # keep-alive 安全：提前拒绝时先排空未读请求体；无法安全排空则关闭连接并在响应里声明。
        self._discard_unread_body()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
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
        # SEC-01：预检同样校验 Host / Origin；非法 Origin → 403（无 CORS 头）；合法 → 204。
        self._reset_security_state()
        self._sniff_body()
        try:
            host = self._validated_host()
            origin = self._request_origin(host)
            if origin is not None:
                self._cors_origin = origin
            # keep-alive 安全：合法预检也可能带请求体（如 OPTIONS + Content-Length），
            # 204 响应前必须排空；无法安全排空时关闭连接并在响应里声明。
            self._discard_unread_body()
            self.send_response(204)
            self.send_header("Content-Length", "0")
            if self.close_connection:
                self.send_header("Connection", "close")
            self._send_cors_headers()
            self.end_headers()
        except StorageError as exc:
            try:
                self._send_json(getattr(exc, "status", 500), self._error_payload(exc))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
        except Exception:  # noqa: BLE001 - 预检失败不中断服务
            logger.exception("处理 OPTIONS 请求失败：%s", getattr(self, "path", "?"))
            try:
                self._send_json(500, {"error": _INTERNAL_ERROR_MESSAGE, "code": "internal_error"})
            except Exception:  # noqa: BLE001
                self.close_connection = True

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

    def do_PATCH(self) -> None:
        # SEC-01：PATCH 也走统一入口，非法跨源在路由前即 403（同源则由路由返回 405/404）。
        self._dispatch("PATCH")

    # -- 分发 ----------------------------------------------------------------

    def _dispatch(self, method: str) -> None:
        self._reset_security_state()
        self._head_only = method == "HEAD"
        self._sniff_body()
        try:
            # SEC-01：Host 校验对所有请求（含静态资源、未知路径）生效；非 loopback → 403。
            host = self._validated_host()
            parsed = urllib.parse.urlsplit(self.path)
            raw_path = parsed.path or "/"
            try:
                path = urllib.parse.unquote(raw_path, errors="strict")
            except UnicodeDecodeError as exc:
                raise ValidationError("请求路径编码无效") from exc
            if "\x00" in path:
                raise ValidationError("请求路径无效")
            is_api = path == "/api" or path.startswith("/api/")
            if is_api:
                # SEC-01：API 请求（含写/删/导出/未知路径）先校验 Origin；
                # 非法跨源在任何路由/副作用之前直接 403，且不发送任何 CORS 头。
                origin = self._request_origin(host)
                if origin is not None:
                    self._cors_origin = origin
                route_method = "GET" if method == "HEAD" else method
                self._handle_api(route_method, path)
            elif method in ("GET", "HEAD"):
                # 静态资源只按 Host 校验；非允许 Origin 不报错，但绝不回 CORS 头。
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
                self._send_json(getattr(exc, "status", 500), self._error_payload(exc), extra_headers=extra)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception:  # noqa: BLE001 - 统一 500；只记日志，不把内部异常文本回给客户端
            logger.exception("处理请求失败：%s %s", method, getattr(self, "path", "?"))
            try:
                self._send_json(500, {"error": _INTERNAL_ERROR_MESSAGE, "code": "internal_error"})
            except Exception:  # noqa: BLE001
                self.close_connection = True

    # -- DATA-02：If-Match / revision ----------------------------------------

    @staticmethod
    def _parse_if_match(raw: str, current: int) -> int:
        """解析 If-Match：接受 ``3``、``"3"``（也兼容 ``W/"3"``）；其余 → 400。"""
        candidate = (raw or "").strip()
        if candidate[:2].lower() == "w/":
            candidate = candidate[2:].strip()
        if len(candidate) >= 2 and candidate.startswith('"') and candidate.endswith('"'):
            candidate = candidate[1:-1]
        if not _IF_MATCH_INT_RE.match(candidate):
            raise RevisionInvalidError('If-Match 头格式非法：应为当前 revision 整数（如 3 或 "3"）', revision=current)
        try:
            return int(candidate)
        except ValueError as exc:
            raise RevisionInvalidError('If-Match 头格式非法：应为当前 revision 整数（如 3 或 "3"）', revision=current) from exc

    def _require_if_match(self, store: Storage) -> int:
        """校验 If-Match：缺失→428、格式非法→400、不匹配→409（均带当前 revision）。

        在解析请求体 / 执行任何路由副作用之前调用；不匹配绝不写盘。
        """
        values = self.headers.get_all("If-Match") or []
        if not values:
            raise RevisionRequiredError("缺少 If-Match 请求头：请先读取当前 revision 后重试", revision=store.revision())
        if len(values) > 1:
            raise RevisionInvalidError("If-Match 头只能提供一个 revision", revision=store.revision())
        current = store.revision()
        expected = self._parse_if_match(values[0] or "", current)
        store.assert_revision(expected)
        return expected

    @staticmethod
    def _revision_headers(revision: int) -> dict[str, str]:
        return {"ETag": f'"{revision}"'}

    # -- 请求体 --------------------------------------------------------------

    def _read_json_body(self, *, required: bool = True) -> dict:
        header = self.headers.get("Content-Length")
        if header is None:
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                self._body_pending = False
                raise ValidationError("不支持分块传输的请求体，请使用 Content-Length")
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
                self._body_pending = False
                raise ValidationError("请求体不完整，请重试")
        self._body_pending = False
        if not raw.strip():
            if required:
                raise ValidationError("请求体不能为空")
            return {}
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            # json.loads 对超长整数抛普通 ValueError（int 位数上限）、深层嵌套抛 RecursionError；
            # 都属于请求体问题 → 400，不能漏成 500（DATA-05）。
            raise ValidationError("请求体不是有效的 JSON（可能包含超大整数或嵌套过深）") from exc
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
            payload = store.bootstrap()
            revision = int(payload.get("revision", 0))
            self._send_json(200, payload, extra_headers=self._revision_headers(revision))
            return

        if norm == "/api/project":
            _require_method(method, ("PUT",))
            expected = self._require_if_match(store)
            body = self._read_json_body()
            project, revision = store.set_project(body, expected_revision=expected)
            self._send_json(
                200,
                {"project": project, "revision": revision},
                extra_headers=self._revision_headers(revision),
            )
            return

        if norm == "/api/lexicon":
            _require_method(method, ("PUT",))
            expected = self._require_if_match(store)
            body = self._read_json_body()
            if "entries" not in body:
                raise ValidationError("缺少 entries 字段")
            lexicon, revision = store.set_lexicon(body.get("entries"), expected_revision=expected)
            self._send_json(
                200,
                {"lexicon": lexicon, "revision": revision},
                extra_headers=self._revision_headers(revision),
            )
            return

        if norm == "/api/lexicon/reset":
            _require_method(method, ("POST",))
            expected = self._require_if_match(store)
            self._read_json_body(required=False)
            lexicon, revision = store.reset_lexicon(expected_revision=expected)
            self._send_json(
                200,
                {"lexicon": lexicon, "revision": revision},
                extra_headers=self._revision_headers(revision),
            )
            return

        if norm == "/api/demo":
            _require_method(method, ("POST",))
            expected = self._require_if_match(store)
            self._read_json_body(required=False)
            project, revision = store.reset_demo(expected_revision=expected)
            self._send_json(
                200,
                {"project": project, "revision": revision},
                extra_headers=self._revision_headers(revision),
            )
            return

        if norm == "/api/check":
            _require_method(method, ("POST",))
            expected = self._require_if_match(store)
            body = self._read_json_body()
            if "project" not in body:
                raise ValidationError("缺少 project 字段")
            report, project, reports, revision = store.check(body.get("project"), expected_revision=expected)
            self._send_json(
                200,
                {"report": report, "project": project, "reports": reports, "revision": revision},
                extra_headers=self._revision_headers(revision),
            )
            return

        if norm == "/api/reports":
            _require_method(method, ("GET",))
            self._send_json(200, {"reports": store.list_reports()})
            return

        if norm == "/api/reports/bulk-delete":
            # v3：批量删除（body {"ids": [...]}，1–100 个非空字符串；未知 id 忽略）。
            # 必须放在 /api/reports/<id> 前缀分支之前，否则会被当作报告 id "bulk-delete"。
            _require_method(method, ("POST",))
            expected = self._require_if_match(store)
            body = self._read_json_body()
            result, revision = store.delete_reports(body, expected_revision=expected)
            payload = dict(result)
            payload["revision"] = revision
            self._send_json(200, payload, extra_headers=self._revision_headers(revision))
            return

        if norm.startswith("/api/reports/"):
            report_id = norm[len("/api/reports/"):]
            if not report_id or "/" in report_id:
                raise NotFoundError("未找到该审校报告，可能已被删除")
            if method == "GET":
                self._send_json(200, {"report": store.get_report(report_id)})
                return
            _require_method(method, ("GET", "DELETE"))
            expected = self._require_if_match(store)
            reports, revision = store.delete_report(report_id, expected_revision=expected)
            self._send_json(
                200,
                {"ok": True, "reports": reports, "revision": revision},
                extra_headers=self._revision_headers(revision),
            )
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
                logger.error("创建目录失败（%s）：%s", folder, exc)
                raise StorageError("无法创建目录：请检查数据目录写入权限") from exc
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
            logger.error("读取静态资源失败：%s", exc)
            raise StorageError("读取静态资源失败") from exc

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
