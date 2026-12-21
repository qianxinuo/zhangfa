#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""章法 · 叙事要素审校台 — 桌面启动器。

用法::

    python app.py                     # 自动选端口、启动服务、用 Edge 应用窗口打开
    python app.py --no-window         # 只启动本地服务（自动化 / 测试）
    python app.py --port 8787 --data-dir .\\zhangfa-data
    python app.py --version

行为：
- 数据目录：``--data-dir`` > ``ZHANGFA_DATA_DIR`` > ``%LOCALAPPDATA%\\Zhangfa``；
  未显式指定且默认位置不可写时，自动回退到发布 exe 同级的 ``ZhangfaData`` 等候选（见 ``_data_dir_candidates``）；
- 只监听 127.0.0.1；未指定 ``--port`` 时由系统分配空闲端口；
- 优先用 Microsoft Edge 的 app mode 打开独立窗口（专用 profile：``<data_dir>\\edge-profile``），
  等该窗口 / 浏览器进程退出后再关闭本地服务；没有 Edge 时回退到系统默认浏览器；
- 找不到 ``web/dist``：窗口模式下给出明确报错（并写日志）；``--no-window`` 下仅告警并继续提供 API；
- 启动失败、未捕获异常、服务日志全部写入 ``<data_dir>\\app.log``（PyInstaller ``--noconsole`` 也可见）；
- 运行期在 ``<data_dir>\\runtime.json`` 记录 ``{pid, port, url, mode, startedAt}``，正常退出时清理；
- 无第三方 Python 依赖（pywebview 等一概不用）。
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from backend import APP_NAME, APP_VERSION  # noqa: E402
from backend import server as server_module  # noqa: E402
from backend.storage import (  # noqa: E402
    DataDirBusyError,
    DataDirLock,
    DataDirLockError,
    StorageError,
    default_data_dir,
)

APP_TITLE = "章法 · 叙事要素审校台"
HOST = "127.0.0.1"
WINDOW_SIZE = "1480,940"
LOG_NAME = "app.log"
RUNTIME_NAME = "runtime.json"

# 记录模块加载时 stderr 是否存在：PyInstaller --noconsole 下为 None，此时错误用 MessageBox 呈现。
_ORIGINAL_STDERR = sys.stderr

logger = logging.getLogger("zhangfa.launcher")
_FAULT_LOG_FILE = None  # 保持 faulthandler 的文件句柄存活


class StartupError(RuntimeError):
    """可直接展示给用户的启动阶段错误。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _resource_base() -> Path:
    """PyInstaller 解包目录（_MEIPASS）或源码目录。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return _HERE


def _clean_data_dir_arg(value: Optional[str]) -> Optional[str]:
    """DATA-08：清洗 --data-dir / ZHANGFA_DATA_DIR；空串、纯空白或只含引号 → None。

    纯空白绝不能被当成“当前工作目录”：
    - 命令行显式传 ``--data-dir "   "`` 时由 ``main`` 报参数错误（退出码 2），不做任何目录创建；
    - 环境变量为空白时视同未设置，回落默认数据目录。
    """
    if value is None:
        return None
    text = str(value).strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    text = text.strip()
    return text or None


def _resolve_data_dir(cli_value: Optional[str]) -> Path:
    explicit = _clean_data_dir_arg(cli_value)
    if explicit:
        return Path(os.path.expandvars(os.path.expanduser(explicit))).resolve()
    return default_data_dir()


def _exe_side_data_dir() -> Path:
    """便携回退目录：与发布 exe（或源码 app.py）同级的 ZhangfaData。

    SFX 会把原始 exe 所在目录通过 ``ZHANGFA_SFX_EXE_DIR`` 传给解包后的 core；
    frozen 的 ``sys.executable`` 位于 ``ZhangfaRuntime\\v<ver>`` 缓存里，不能直接当锚点，
    否则升级版本会连同数据目录一起被弃用。
    """
    if is_frozen():
        sfx_dir = (os.environ.get("ZHANGFA_SFX_EXE_DIR") or "").strip().strip('"')
        base = Path(sfx_dir) if sfx_dir else Path(sys.executable).resolve().parent
    else:
        base = _HERE
    return base / "ZhangfaData"


def _data_dir_candidates(cli_value: Optional[str]) -> list[Path]:
    """按优先级返回数据目录候选。

    显式指定（--data-dir / ZHANGFA_DATA_DIR）时只尊重该路径，不做静默改道；
    未指定时优先 %LOCALAPPDATA%\\Zhangfa，若当前进程无权写入（受限令牌、ACL、
    安全软件拦截等），依次回退到 exe 同目录、文档、用户主目录与临时目录。
    """
    explicit = _clean_data_dir_arg(cli_value)
    if not explicit:
        env = _clean_data_dir_arg(os.environ.get("ZHANGFA_DATA_DIR"))
        if env:
            explicit = env
    if explicit:
        return [Path(os.path.expandvars(os.path.expanduser(explicit))).resolve()]

    candidates: list[Path] = []

    def add(path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved not in candidates:
            candidates.append(resolved)

    add(default_data_dir())
    add(_exe_side_data_dir())
    try:
        add(Path.home() / "Documents" / "Zhangfa")
        add(Path.home() / ".zhangfa")
    except (OSError, RuntimeError):
        pass
    try:
        add(Path(tempfile.gettempdir()) / "ZhangfaData")
    except (OSError, RuntimeError):
        pass
    return candidates


def _prepare_data_dir(cli_value: Optional[str]) -> tuple[Path, list[tuple[Path, str]]]:
    """选用第一个确实可创建、可写文件的候选目录。

    返回 (选中的目录, 之前失败的候选及原因)。全部失败时抛出 OSError，
    异常消息列出所有尝试过的路径，方便用户定位。
    """
    errors: list[tuple[Path, str]] = []
    for candidate in _data_dir_candidates(cli_value):
        probe = candidate / f".zhangfa-write-test-{os.getpid()}.tmp"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            try:
                if probe.exists():
                    probe.unlink()
            except OSError:
                pass
            errors.append((candidate, str(exc)))
            continue
        return candidate, errors
    detail = "\n".join(f"  - {path}：{reason}" for path, reason in errors) or "  （没有可用候选）"
    raise OSError(f"没有可写的数据目录，已尝试：\n{detail}")


def _ensure_std_streams() -> None:
    """窗口化 exe 的 sys.stdout/stderr 为 None；给 argparse / print 一个安全落点。"""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            except OSError:
                pass


def _say(message: str) -> None:
    """向控制台输出（若存在）；永远不因窗口化 exe 的无 stdout 而抛错。"""
    stream = sys.stdout if sys.stdout is not None else _ORIGINAL_STDERR
    if stream is None:
        return
    try:
        print(message, file=stream, flush=True)
    except (OSError, ValueError):
        pass


def _say_err(message: str) -> None:
    """向 stderr 输出错误（若存在）；--no-window 下致命错误必须能在 stderr 看到。"""
    stream = sys.stderr if sys.stderr is not None else _ORIGINAL_STDERR
    if stream is None:
        return
    try:
        print(message, file=stream, flush=True)
    except (OSError, ValueError):
        pass


def _message_box(text: str, title: str = APP_TITLE, *, error: bool = True) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, str(text), str(title), flags | 0x4000)  # MB_TOPMOST
    except Exception:  # noqa: BLE001 - 弹窗失败不能影响日志
        pass


def _fatal_dialog(message: str, *, no_window: bool, log_path: Optional[Path]) -> None:
    text = message
    if log_path is not None:
        text += f"\n\n日志文件：{log_path}"
    if not no_window and (is_frozen() or _ORIGINAL_STDERR is None):
        _message_box(text, f"{APP_TITLE} — 启动失败")


# ---------------------------------------------------------------------------
# 日志 / 异常钩子
# ---------------------------------------------------------------------------


def setup_logging(data_dir: Path) -> Path:
    """日志同时写 <data_dir>/app.log（轮转）；源码运行且有终端时也输出到 stderr。"""
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / LOG_NAME
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001
            pass
    try:
        file_handler = RotatingFileHandler(str(log_path), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError as exc:
        # 数据目录不可写时至少让终端可见；调用方会据此提示用户。
        _say(f"警告：无法写入日志文件 {log_path}：{exc}")
    if _ORIGINAL_STDERR is not None:
        # 源码运行 / 有控制台时同步输出；--noconsole 冻结环境只有文件日志。
        console = logging.StreamHandler(sys.stderr if sys.stderr is not None else _ORIGINAL_STDERR)
        console.setFormatter(fmt)
        root.addHandler(console)
    return log_path


def _enable_faulthandler(log_path: Path) -> None:
    """窗口化 exe 崩溃（如访问冲突）时把原生堆栈也写进 app.log。"""
    global _FAULT_LOG_FILE
    try:
        import faulthandler

        _FAULT_LOG_FILE = open(str(log_path), "a", encoding="utf-8")
        faulthandler.enable(file=_FAULT_LOG_FILE, all_threads=True)
    except Exception:  # noqa: BLE001
        pass


def _install_excepthooks() -> None:
    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logger.critical("未捕获异常", exc_info=(exc_type, exc, tb))

    sys.excepthook = _hook

    def _thread_hook(args):
        if issubclass(args.exc_type, SystemExit):
            return
        logger.error(
            "线程 %s 未捕获异常",
            getattr(getattr(args, "thread", None), "name", "?"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    threading.excepthook = _thread_hook


# ---------------------------------------------------------------------------
# 运行期信息文件
# ---------------------------------------------------------------------------


def _write_runtime(path: Path, payload: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        logger.warning("写入运行期信息失败（忽略）：%s", exc)


def _remove_runtime(path: Path) -> None:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("pid") not in (None, os.getpid()):
                return  # 属于另一个实例，别动
    except Exception:  # noqa: BLE001
        pass
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 服务就绪探测
# ---------------------------------------------------------------------------


def _wait_until_ready(port: int, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    health_url = f"http://{HOST}:{port}/api/health"
    last_error: Optional[BaseException] = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception as exc:  # noqa: BLE001 - 服务可能还在启动
            last_error = exc
        time.sleep(0.12)
    logger.warning("等待本地服务就绪超时：%s", last_error)
    return False


# ---------------------------------------------------------------------------
# Edge 查找 / 启动 / 等待窗口退出
# ---------------------------------------------------------------------------


def find_edge() -> Optional[Path]:
    """定位 Microsoft Edge；可用 ZHANGFA_EDGE 覆盖（测试用）。"""
    override = (os.environ.get("ZHANGFA_EDGE") or "").strip().strip('"')
    if override:
        candidate = Path(os.path.expandvars(os.path.expanduser(override)))
        if candidate.is_file():
            return candidate
        logger.warning("ZHANGFA_EDGE 指向的文件不存在：%s，继续查找系统 Edge。", candidate)
    candidates: list[Path] = []
    for base in (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
        os.environ.get("LOCALAPPDATA"),
    ):
        if base:
            candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for name in ("msedge.exe", "msedge", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _edge_arguments(url: str, profile_dir: Path) -> list[str]:
    return [
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={WINDOW_SIZE}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--disable-features=msEdgeStartupBoost",
    ]


def _launch_edge(edge: Path, url: str, profile_dir: Path) -> Optional[subprocess.Popen]:
    args = [str(edge)] + _edge_arguments(url, profile_dir)
    logger.info("启动 Edge 应用窗口：%s", " ".join(args))
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    try:
        return subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creationflags,
        )
    except OSError as exc:
        logger.error("无法启动 Edge：%s", exc)
        return None


def _terminate_process(proc: subprocess.Popen, *, timeout: float = 4.0) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except Exception:  # noqa: BLE001
            pass


def _visible_window_count_for_pid(pid: int) -> int:
    """属于 pid 的、可见且有标题的顶层窗口数（Win32；其他平台返回 0）。"""
    if os.name != "nt":
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        count = 0

        def _callback(hwnd, _lparam):
            nonlocal count
            try:
                if user32.IsWindowVisible(hwnd):
                    owner = wintypes.DWORD(0)
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
                    if owner.value == pid and user32.GetWindowTextLengthW(hwnd) > 0:
                        count += 1
            except Exception:  # noqa: BLE001
                pass
            return True

        callback = enum_proc(_callback)
        user32.EnumWindows(callback, 0)
        return count
    except Exception:  # noqa: BLE001 - 探测失败时退化为按进程等待
        return 0


def _list_edge_profile_pids(profile_dir: Path) -> list[int]:
    """列出命令行里带本程序专用 profile 的 msedge.exe 进程（仅用于交接/兜底等待）。"""
    if os.name != "nt":
        return []
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        return []
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
        "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($env:ZHANGFA_EDGE_PROFILE.ToLower()) } | "
        "ForEach-Object { $_.ProcessId }"
    )
    try:
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        env = dict(os.environ)
        env["ZHANGFA_EDGE_PROFILE"] = str(profile_dir)
        completed = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:  # noqa: BLE001 - 查询失败不影响主流程
        return []
    pids: list[int] = []
    for line in (completed.stdout or "").splitlines():
        line = line.strip()
        if line.isdigit():
            value = int(line)
            if value not in pids and value != os.getpid():
                pids.append(value)
    return pids


def _wait_for_profile_pids(profile_dir: Path, stop_event: threading.Event, logger_: logging.Logger) -> str:
    """等待仍在运行的、使用本程序专用 profile 的 Edge 主进程全部退出。"""
    while not stop_event.is_set():
        if not _list_edge_profile_pids(profile_dir):
            return "closed"
        if stop_event.wait(1.0):
            break
    return "interrupted"


def _wait_for_edge(
    proc: subprocess.Popen,
    profile_dir: Path,
    stop_event: threading.Event,
    *,
    startup_grace: float = 2.0,
    window_grace: float = 6.0,
    no_window_warn_after: float = 30.0,
) -> str:
    """等待 Edge 应用窗口关闭。

    返回 ``"closed"``（窗口关闭 / 进程退出）、``"interrupted"``（收到停止信号）、
    ``"crashed"``（启动即异常退出）或 ``"noop"``（进程很快退出且无同 profile 实例）。
    """
    started = time.monotonic()
    saw_window = False
    empty_since: Optional[float] = None
    warned_no_window = False
    while True:
        if stop_event.is_set():
            logger.info("收到停止信号，关闭由本程序启动的 Edge 进程（PID %s）", proc.pid)
            _terminate_process(proc)
            return "interrupted"
        code = proc.poll()
        if code is not None:
            break
        now = time.monotonic()
        if os.name == "nt":
            count = _visible_window_count_for_pid(proc.pid)
            if count > 0:
                if not saw_window:
                    saw_window = True
                    logger.info("Edge 应用窗口已出现（PID %s，可见顶层窗口 %d 个）", proc.pid, count)
                empty_since = None
            elif saw_window:
                if empty_since is None:
                    empty_since = now
                elif now - empty_since >= window_grace:
                    logger.info(
                        "Edge 窗口已关闭，但浏览器进程仍在后台运行（PID %s），结束该进程并退出。", proc.pid
                    )
                    _terminate_process(proc)
                    return "closed"
            elif not warned_no_window and now - started > no_window_warn_after:
                warned_no_window = True
                logger.warning(
                    "已等待 %.0f 秒仍未观察到属于 PID %s 的可见窗口；继续等待该进程退出（或按 Ctrl+C）。",
                    now - started,
                    proc.pid,
                )
        time.sleep(0.25)

    runtime = time.monotonic() - started
    logger.info("Edge 进程（PID %s）已退出，退出码 %s，历时 %.1f 秒。", proc.pid, code, runtime)

    if runtime < startup_grace and not saw_window:
        # 可能是：1) 交接给同一 profile 的既有 Edge 实例（Popen 进程退出码 0）；
        # 2) Edge 启动即崩溃（如受限环境）。稍等片刻再确认是否有同 profile 的进程仍在。
        if code == 0:
            for _ in range(4):
                if stop_event.is_set():
                    return "interrupted"
                pids = _list_edge_profile_pids(profile_dir)
                if pids:
                    logger.info("Edge 启动进程已移交窗口给既有实例（PID %s），继续等待其关闭。", pids)
                    return _wait_for_profile_pids(profile_dir, stop_event, logger)
                time.sleep(0.4)
            logger.warning("Edge 启动进程立即退出且未发现同 profile 的实例（退出码 0）。")
            return "noop"
        return "crashed"
    return "closed"


# ---------------------------------------------------------------------------
# 浏览器回退
# ---------------------------------------------------------------------------


def _open_default_browser(url: str) -> None:
    try:
        opened = webbrowser.open(url, new=2)
        logger.info("已请求系统默认浏览器打开 %s（结果：%s）", url, opened)
    except Exception:  # noqa: BLE001
        logger.exception("调用系统默认浏览器失败；请手动访问 %s", url)


def _idle_until_stop(stop_event: threading.Event, worker: Optional[threading.Thread]) -> None:
    while not stop_event.wait(0.4):
        if worker is not None and not worker.is_alive():
            logger.error("HTTP 服务线程意外退出。")
            break


def _run_window_mode(
    url: str,
    data_dir: Path,
    stop_event: threading.Event,
    worker: Optional[threading.Thread],
    log_path: Path,
) -> None:
    edge = find_edge()
    if edge is None:
        logger.warning("未找到 Microsoft Edge，改用系统默认浏览器打开：%s", url)
        _open_default_browser(url)
        logger.info("默认浏览器模式无法感知窗口关闭；本地服务将持续运行，按 Ctrl+C 或结束本进程即可停止。")
        _idle_until_stop(stop_event, worker)
        return

    profile_dir = data_dir / "edge-profile"
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("无法创建 Edge 专用 profile 目录 %s：%s（仍尝试启动）", profile_dir, exc)

    proc = _launch_edge(edge, url, profile_dir)
    if proc is None:
        logger.warning("Edge 启动失败，回退到系统默认浏览器。")
        _open_default_browser(url)
        _idle_until_stop(stop_event, worker)
        return

    status = _wait_for_edge(proc, profile_dir, stop_event)
    if status == "closed":
        logger.info("Edge 应用窗口已关闭，正在停止本地服务…")
        return
    if status == "interrupted":
        return

    # crashed / noop：把原因写清楚，再回退默认浏览器（Edge 自身异常时默认浏览器可能同样失败）。
    logger.error(
        "Edge 应用窗口未能保持打开（状态：%s，退出码：%s）。详见日志：%s",
        status,
        proc.poll(),
        log_path,
    )
    logger.warning("回退到系统默认浏览器；本地服务将持续运行，按 Ctrl+C 或结束本进程即可停止。")
    _open_default_browser(url)
    _idle_until_stop(stop_event, worker)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="章法",
        description=f"{APP_TITLE} — 桌面启动器（本地服务 + Edge 应用窗口）",
    )
    parser.add_argument("--port", type=int, default=0, help="本地服务端口（默认 0：自动选择空闲端口）")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="数据目录（默认 ZHANGFA_DATA_DIR 或 %%LOCALAPPDATA%%\\Zhangfa；默认位置不可写时自动回退到 exe 同目录 ZhangfaData 等）",
    )
    parser.add_argument(
        "--no-window",
        action="store_true",
        help="不打开浏览器窗口，只启动本地服务（自动化测试用；按 Ctrl+C 停止）",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    _ensure_std_streams()
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not (0 <= args.port <= 65535):
        parser.error("--port 必须在 0–65535 之间")
    if args.data_dir is not None and _clean_data_dir_arg(args.data_dir) is None:
        # DATA-08：纯空白/空串的 --data-dir 绝不能被解析成当前工作目录。
        parser.error("--data-dir 不能为空或仅包含空白字符；请提供有效目录，或省略该参数使用默认数据目录")

    try:
        data_dir, fallback_errors = _prepare_data_dir(args.data_dir)
    except OSError as exc:
        tried = (
            f"已尝试的位置：\n{exc}\n\n"
            if "已尝试" in str(exc)
            else f"数据目录：{args.data_dir or default_data_dir()}\n\n"
        )
        message = (
            "无法创建或访问数据目录。\n\n"
            f"{tried}"
            "请检查目录写入权限，或使用 --data-dir 指定一个可写目录。"
        )
        _say(message)
        if not args.no_window and (is_frozen() or _ORIGINAL_STDERR is None):
            # 双击 exe 时没有控制台，_say 的输出不可见，必须用弹窗告知。
            _message_box(message, f"{APP_TITLE} — 启动失败")
        return 1

    # DATA-02：按规范化数据目录获取跨进程独占锁（进程存活期间持有，退出自动释放）。
    # 必须在任何修改数据（setup_logging / Storage 初始化 / runtime.json）之前获取；
    # 锁由操作系统随进程退出释放，残留的锁文件不会阻塞后续实例。
    lock = DataDirLock(data_dir)
    try:
        lock.acquire()
    except DataDirBusyError as exc:
        # 第二实例：明确告知并直接非零退出，绝不触碰数据。
        _say_err(str(exc))
        _fatal_dialog(str(exc), no_window=args.no_window, log_path=None)
        return 1
    except (DataDirLockError, StorageError, OSError) as exc:
        message = f"无法锁定数据目录（{data_dir}）：{exc}"
        _say_err(message)
        _fatal_dialog(message, no_window=args.no_window, log_path=None)
        return 1
    try:
        return _run_after_lock(args, data_dir, fallback_errors)
    finally:
        lock.release()


def _run_after_lock(args: argparse.Namespace, data_dir: Path, fallback_errors: list[tuple[Path, str]]) -> int:
    """已持有数据目录独占锁后的启动流程（原 main 的主体）。"""
    try:
        log_path = setup_logging(data_dir)
    except OSError as exc:
        _say(f"无法初始化日志：{exc}")
        return 1

    _install_excepthooks()
    _enable_faulthandler(log_path)
    logger.info("=" * 72)
    for failed_path, reason in fallback_errors:
        logger.warning("数据目录候选不可写，已跳过：%s（%s）", failed_path, reason)
    if fallback_errors:
        logger.warning("已自动改用备用数据目录：%s", data_dir)
    logger.info(
        "%s %s 启动（frozen=%s，pid=%s，python=%s，data_dir=%s）",
        APP_NAME,
        APP_VERSION,
        is_frozen(),
        os.getpid(),
        sys.version.split()[0],
        data_dir,
    )
    logger.info("前端资源目录：%s", _resource_base() / "web" / "dist")

    stop_event = threading.Event()

    def _on_signal(signum, _frame):
        if not stop_event.is_set():
            logger.info("收到信号 %s，准备停止…", signum)
        stop_event.set()

    # Windows 下用 CREATE_NEW_PROCESS_GROUP 启动后可通过 CTRL_BREAK_EVENT 触发 SIGBREAK 优雅退出；
    # 同时注册 SIGINT / SIGTERM，控制台 Ctrl+C 与常规终止信号都能走到 finally 清理端口。
    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass

    server = None
    worker: Optional[threading.Thread] = None
    runtime_path = data_dir / RUNTIME_NAME
    try:
        try:
            server, port = server_module.create_server(port=args.port, data_dir=data_dir)
        except OSError as exc:
            if args.port:
                raise StartupError(
                    f"无法在端口 {args.port} 启动本地服务（端口可能已被占用）。\n"
                    "请关闭占用该端口的程序，或去掉 --port 让程序自动选择空闲端口。\n"
                    f"系统信息：{exc}"
                ) from exc
            raise StartupError(f"无法启动本地服务：{exc}") from exc
        except StorageError as exc:
            raise StartupError(f"无法初始化数据：{exc}") from exc

        web_dir = server.web_dir
        if not (web_dir / "index.html").is_file():
            logger.warning("未找到前端构建产物：%s", web_dir / "index.html")
            if not args.no_window:
                raise StartupError(
                    "未找到前端页面（web/dist/index.html）。\n"
                    "请先运行 build.ps1 构建前端与发布包，或使用完整发布包中的 章法.exe。\n"
                    f"查找位置：{web_dir}"
                )

        worker = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="zhangfa-http",
            daemon=True,
        )
        worker.start()
        if not _wait_until_ready(port):
            raise StartupError(f"本地服务启动超时，请查看日志：{log_path}")

        url = f"http://{HOST}:{port}/"
        mode = "no-window" if args.no_window else "window"
        _write_runtime(
            runtime_path,
            {
                "pid": os.getpid(),
                "port": port,
                "url": url,
                "mode": mode,
                "dataDir": str(data_dir),
                "webDir": str(web_dir),
                "version": APP_VERSION,
                "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            },
        )
        logger.info("本地服务已就绪：%s（数据目录：%s）", url, data_dir)
        _say(f"{APP_NAME} · 本地服务：{url}")
        _say(f"数据目录：{data_dir}")
        _say(f"日志文件：{log_path}")

        if args.no_window:
            _say("（--no-window：不打开窗口；按 Ctrl+C 停止服务）")
            logger.info("以 --no-window 模式运行，等待停止信号…")
            _idle_until_stop(stop_event, worker)
        else:
            _run_window_mode(url, data_dir, stop_event, worker, log_path)

        if worker is not None and not worker.is_alive() and not stop_event.is_set():
            logger.error("HTTP 服务线程已意外退出。")
            return 1
        return 0
    except StartupError as exc:
        logger.error("启动失败：%s", exc)
        _say_err(str(exc))
        _fatal_dialog(str(exc), no_window=args.no_window, log_path=log_path)
        return 1
    except Exception as exc:  # noqa: BLE001 - 顶层兜底，保证窗口化 exe 的异常可见
        logger.exception("运行失败：%s", exc)
        _say_err(f"章法运行出错：{exc}")
        _fatal_dialog(f"章法运行出错：{exc}", no_window=args.no_window, log_path=log_path)
        return 1
    finally:
        stop_event.set()
        if worker is not None and worker.is_alive():
            try:
                server.shutdown()  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001
                pass
            try:
                worker.join(timeout=5.0)
            except Exception:  # noqa: BLE001
                pass
        if server is not None:
            try:
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        _remove_runtime(runtime_path)
        logger.info("程序已退出（pid=%s）。", os.getpid())
        for handler in list(logging.getLogger().handlers):
            try:
                handler.flush()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    sys.exit(main())
