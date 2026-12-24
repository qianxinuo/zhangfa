"""章法 · 叙事要素审校台 — 后端包（仅 Python 标准库）。

模块划分：
- ``backend.storage``  本地 JSON 持久化、校验、历史与导出
- ``backend.server``   本地 HTTP 服务与静态资源托管
- ``backend.engine``   确定性中文叙事分析引擎（由 engine 模块提供）
- ``backend.samples``  演示项目与内置词库（由 engine 模块提供）
"""

APP_NAME = "章法"
APP_VERSION = "1.7.0"

__all__ = ["APP_NAME", "APP_VERSION", "__version__"]
__version__ = APP_VERSION
