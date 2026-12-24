"""章法 · 叙事要素审校台 — 本地 JSON 持久化层。

仅依赖 Python 标准库。数据默认保存于 ``%LOCALAPPDATA%\\Zhangfa``，
可用环境变量 ``ZHANGFA_DATA_DIR`` 或 ``Storage(data_dir=...)`` 覆盖。

职责：
- 首次运行写入演示项目 + 内置词库（来自 ``backend.samples``）；
- 原子写 ``state.json``（同目录临时文件 + ``os.replace``，UTF-8、ensure_ascii=False）；
- 最多保留 30 条审校历史（最新在前）；
- ``state.json`` 带整数 ``revision``（乐观并发）：每次成功提交 +1，变更请求必须带当前 revision；
- 导出 Markdown / JSON 到 ``<data_dir>/exports``；
- 所有 Web 输入的形状 / 枚举校验（错误信息为中文；v1 字段错误 → 400，v2/v3 新增字段错误 → 422）；
- v1/v2 旧 state 的词库在载入时一次性迁移到 v3（7 库 / 5 级极性），旧报告原样保留。
- 损坏 state：语法损坏整体备份后重建；字段级语义损坏先备份 ``state.corrupt-*``，再逐项修复/回退，
  保留未受影响的数据（项目 / 词库 / 报告互不牵连）。
"""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

try:  # 与 backend/__init__.py 的版本号保持单一来源（发布时由 lead 统一升级）
    from . import APP_NAME, APP_VERSION
except ImportError:  # pragma: no cover - 兼容以脚本方式直接加载 storage.py 的历史场景
    APP_NAME = "章法"
    APP_VERSION = "1.0.0"
SCHEMA_VERSION = 1
MAX_REPORTS = 30

MAX_ARTICLE_CHARS = 500_000
MAX_TITLE_CHARS = 200
MAX_CHAPTER_CHARS = 200
MAX_CHARACTERS = 50
MAX_NAME_CHARS = 40
MAX_WORD_CHARS = 60
MAX_NOTE_CHARS = 300
MAX_LEXICON_ENTRIES = 5_000
MAX_BULK_DELETE = 100

# DATA-02：按数据目录的跨进程独占锁文件（app.py 启动时持有；进程退出/崩溃由 OS 自动释放）。
LOCK_NAME = ".zhangfa.lock"

# 报告数值的安全上限：报告里的字数不可能超过文章长度，巨大整数只可能是脏数据；
# 夹到 JS 安全整数上限以内，避免前端 JSON.parse 后变成 Infinity。
MAX_REPORT_WORD_COUNT = 2_147_483_647

# v3：7 大词库 / 5 级极性 / 8 词性（见 V3_CONTRACT.md §2.1）
CATEGORIES = ("emotion", "action", "expression", "psyche", "appearance", "scene", "imagery")
CATEGORY_LABELS = {
    "emotion": "情感",
    "action": "动作",
    "expression": "神态表情",
    "psyche": "心理状态",
    "appearance": "外貌描写",
    "scene": "场景",
    "imagery": "比喻/意象",
}
POLARITIES = ("strong_positive", "weak_positive", "neutral", "weak_negative", "strong_negative")
POLARITY_LABELS = {
    "strong_positive": "强正面",
    "weak_positive": "弱正面",
    "neutral": "中性",
    "weak_negative": "弱负面",
    "strong_negative": "强负面",
}
# 带极性的 4 个类目 / 不标极性的 3 个类目
POLARITY_CATEGORIES = ("action", "expression", "appearance", "scene")
NON_POLARITY_CATEGORIES = ("emotion", "psyche", "imagery")
WORD_CLASSES = ("动词", "形容词", "副词", "名词", "量词", "代词", "介词/方位词", "拟声词")
SPEECH_ACTS = ("疑问", "肯定", "否定", "感叹")
EMOTION_TAGS = (
    "喜悦", "爱意", "期待", "平静",
    "愤怒", "悲伤", "恐惧", "厌恶", "愧疚", "焦虑",
    "惊讶", "怅然", "羞耻/尴尬", "轻蔑/鄙视", "感动/感激",
    "孤独/疏离", "希望/憧憬", "自豪/骄傲", "嫉妒/羡慕", "同情/怜悯",
    "敬畏/震撼", "好奇/兴趣", "委屈", "矛盾/纠结", "麻木/空洞",
)
BODY_PARTS = ("头部", "面部", "眼神", "颈肩", "手臂手部", "躯干", "下肢")
EXPRESSION_REGIONS = ("眉部", "眼部", "口唇", "面部整体")
PSYCHE_DIMENSIONS = ("认知", "意志", "动机", "感知")
APPEARANCE_KINDS = ("容貌", "体型", "服饰", "气质", "伤残/特征")
SCENE_KINDS = ("天象气候", "时间节律", "地理空间", "光线色彩", "声响环境", "氛围基调")
IMAGERY_KINDS = ("暗黑意象", "哥特意象", "宗教意象")

# 每个分类必须且只能带的标签字段（emotion → emotionTag …）
TAG_FIELDS = {
    "emotion": "emotionTag",
    "action": "bodyPart",
    "expression": "expressionRegion",
    "psyche": "psycheDimension",
    "appearance": "appearanceKind",
    "scene": "sceneKind",
    "imagery": "imageryKind",
}
TAG_ENUMS = {
    "emotionTag": EMOTION_TAGS,
    "bodyPart": BODY_PARTS,
    "expressionRegion": EXPRESSION_REGIONS,
    "psycheDimension": PSYCHE_DIMENSIONS,
    "appearanceKind": APPEARANCE_KINDS,
    "sceneKind": SCENE_KINDS,
    "imageryKind": IMAGERY_KINDS,
}
MAX_CONTEXT_CHARS = 160

# 旧 v1/v2 数据迁移到 v3、v3→v4 项目迁移的映射（见 V3_CONTRACT.md §2.4、V4_CONTRACT.md §2.2）
# v4：storage 迁移目标版本；与 lexicon_seed.DEFAULT_LEXICON_VERSION 保持一致。
# 4.1.0 = v4 + ENG-03；4.2.0 = 词库增补 175 条；4.3.0 = 词库增补 450 条；
# 4.4.0 = 公开来源启发、人工二次审校的缺词补位 102 条（不直接导入来源标签）。
DEFAULT_LEXICON_VERSION = "4.4.0"
LEGACY_LEXICON_VERSIONS = ("1.0.0", "2.0.0")
LEGACY_CATEGORIES = ("emotion", "action", "modality", "scene")
LEGACY_SENTIMENT_POLARITY = {
    "positive": "weak_positive",
    "negative": "weak_negative",
    "neutral": "neutral",
}
LEGACY_EXPRESSION_REGIONS = {"神态": "面部整体", "语气": "口唇"}
LEGACY_BODY_PARTS = {"手部": "手臂手部", "全身": "躯干", "发声": "头部"}
LEGACY_SCENE_KINDS = {
    "天气": "天象气候",
    "时间": "时间节律",
    "空间": "地理空间",
    "自然": "天象气候",
    "氛围": "氛围基调",
}
LEGACY_EMOTION_TAGS = {"复杂": "矛盾/纠结"}

ELEMENT_KEYS = ("dialogue", "narration", "action", "modality", "scene")
TOGGLE_KEYS = ("narration", "action", "modality", "scene")

DEFAULT_TITLE = "未命名"
DEFAULT_SHARES = {"dialogue": 55, "narration": 15, "action": 12, "modality": 8, "scene": 10}
DEFAULT_TOGGLES = {"narration": True, "action": True, "modality": True, "scene": True}
DEFAULT_RULES = {
    "pureDialogue": False,
    "nameTag": True,
    "namePosition": "before",
    "attachAction": True,
    "attachAdjective": True,
    "allowInformal": False,
}

# v2：词性占比要求 / 用词复用（见 V2_CONTRACT.md V2-A）
SENTIMENT_KEYS = ("positive", "neutral", "negative")
SENTIMENT_LABELS = {"positive": "正面", "neutral": "中性", "negative": "负面"}
DEFAULT_SENTIMENT_ENABLED = {"positive": True, "neutral": True, "negative": True}
DEFAULT_SENTIMENT_TARGETS = {"positive": 25, "neutral": 55, "negative": 20}
DEFAULT_REPETITION = {
    "shareEnabled": True,
    "shareLimit": 25,
    "countEnabled": True,
    "countLimit": 10,
}
TARGET_MIN = 0
TARGET_MAX = 100
SHARE_LIMIT_MIN = 5
SHARE_LIMIT_MAX = 50
COUNT_LIMIT_MIN = 5
COUNT_LIMIT_MAX = 100

# v3：角色 / 场景倾向要求 + 句式多样性（见 V3_CONTRACT.md §2.2）
POLARITY_GROUPS = ("character", "scene")
POLARITY_GROUP_LABELS = {"character": "角色", "scene": "场景"}
DEFAULT_POLARITY_REQUIREMENT = {
    "character": {"enabled": True, "targets": {"positive": 35, "neutral": 20, "negative": 45}},
    "scene": {"enabled": True, "targets": {"positive": 20, "neutral": 20, "negative": 60}},
}
DEFAULT_SENTENCE_DIVERSITY = {"enabled": True, "windowSize": 5, "maxRepeat": 2}
DIVERSITY_WINDOW_MIN = 3
DIVERSITY_WINDOW_MAX = 20
DIVERSITY_REPEAT_MIN = 1
DIVERSITY_REPEAT_MAX = 10

# 语料迁移时给缺失旧标签的条目兜底（正常旧种子都带齐标签）
_LEGACY_FALLBACK_TAGS = {
    "emotion": "平静",
    "action": "躯干",
    "expression": "面部整体",
    "psyche": "认知",
    "appearance": "容貌",
    "scene": "氛围基调",
    "imagery": "暗黑意象",
}

logger = logging.getLogger("zhangfa.storage")


# ---------------------------------------------------------------------------
# 错误类型（server 负责映射为 HTTP 状态码）
# ---------------------------------------------------------------------------


class StorageError(Exception):
    """存储层错误基类；``status`` 为建议的 HTTP 状态码。"""

    status = 500

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        if status is not None:
            self.status = status


class ValidationError(StorageError):
    """输入不合法 → 400。"""

    status = 400


class ProjectFieldError(ValidationError):
    """v2 新增字段不合法 → 422。

    v1 既有字段的校验错误保持 400（已有客户端与测试依赖），只有
    ``sentimentRequirement`` / ``repetition`` / ``rules.allowInformal``
    这些 v2 字段的类型或范围错误使用 422（见 V2_CONTRACT.md V2-D）。
    """

    status = 422


class LexiconIdConflictError(ValidationError):
    """词库词条 ``id`` 重复 → 422（DATA-07）。

    ``id`` 是词条的身份标识（也是前端列表 key），必须唯一；PUT /api/lexicon 提交重复
    id 时拒绝且不写盘。旧 state 中已存在的重复 id 由 ``_normalize_lexicon_ids`` 在载入
    时确定性重新分配，不丢词条。
    """

    status = 422
    code = "duplicate_lexicon_id"


class NotFoundError(StorageError):
    """资源不存在 → 404。"""

    status = 404


class DataDirBusyError(StorageError):
    """数据目录已被另一个章法实例占用（跨进程锁获取失败）。"""

    status = 409
    code = "data_dir_in_use"


class DataDirLockError(StorageError):
    """无法创建/锁定数据目录锁文件（权限、只读目录等环境问题）。"""

    status = 500
    code = "data_dir_lock_failed"


class RevisionError(StorageError):
    """revision 相关的客户端错误基类；``revision`` 为服务端当前值。"""

    code = "revision_error"

    def __init__(self, message: str, *, revision: int = 0):
        super().__init__(message)
        self.revision = int(revision)


class RevisionRequiredError(RevisionError):
    """变更请求缺少 If-Match 头 → 428。"""

    status = 428
    code = "revision_required"


class RevisionInvalidError(RevisionError):
    """If-Match 头格式非法（不是当前 revision 整数）→ 400。"""

    status = 400
    code = "revision_invalid"


class RevisionConflictError(RevisionError):
    """If-Match 与当前 revision 不一致（期间已有写入）→ 409；不写盘、无副作用。"""

    status = 409
    code = "revision_conflict"


class StateCorruptError(ValueError):
    """state.json 整体不可恢复（根节点不是对象 / 版本不支持等）；由 _ensure_loaded 备份后重建。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def now_iso() -> str:
    """当前本地时间，带时区偏移的 ISO 8601 字符串（精确到秒）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def default_data_dir() -> Path:
    """数据目录：ZHANGFA_DATA_DIR > %LOCALAPPDATA%\\Zhangfa > ~/.zhangfa。"""
    env = (os.environ.get("ZHANGFA_DATA_DIR") or "").strip()
    if env:
        return Path(os.path.expandvars(os.path.expanduser(env))).resolve()
    local = (os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or "").strip()
    if local:
        return (Path(local) / "Zhangfa").resolve()
    return (Path.home() / ".zhangfa").resolve()


def _unique_id(prefix: str, used: set) -> str:
    for _ in range(200):
        candidate = f"{prefix}_{uuid.uuid4().hex[:8]}"
        if candidate not in used:
            used.add(candidate)
            return candidate
    candidate = f"{prefix}_{uuid.uuid4().hex}"
    used.add(candidate)
    return candidate


def _is_number(value: Any) -> bool:
    """有限数值（含整数）；拒绝 bool、NaN、±Infinity。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float):
        return math.isfinite(value)
    return True


def _coerce_bool(value: Any, label: str) -> bool:
    if isinstance(value, bool):
        return value
    raise ValidationError(f"{label} 必须为布尔值（true / false）")


def _coerce_percent(value: Any, label: str) -> Any:
    if not _is_number(value):
        raise ValidationError(f"{label} 必须为 0–100 的数字")
    if isinstance(value, int):
        # 整数先做范围判断，避免 float(10**400) 抛 OverflowError → 500。
        if value < 0 or value > 100:
            raise ValidationError(f"{label} 必须在 0–100 之间")
        return int(value)
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{label} 必须为 0–100 的数字") from exc
    if not math.isfinite(number):
        raise ValidationError(f"{label} 必须为 0–100 的数字")
    if number < 0 or number > 100:
        raise ValidationError(f"{label} 必须在 0–100 之间")
    if number.is_integer():
        return int(number)
    return round(number, 2)


_MISSING = object()


def _coerce_v2_bool(value: Any, label: str) -> bool:
    """v2 字段用的严格布尔校验（类型错误 → 422）。"""
    if isinstance(value, bool):
        return value
    raise ProjectFieldError(f"{label} 必须为布尔值（true / false）")


def _coerce_v2_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    """v2 字段用的严格整数校验：bool / 字符串 / 非整数 / 越界一律 422。"""
    if isinstance(value, bool):
        raise ProjectFieldError(f"{label} 必须为 {minimum}–{maximum} 的整数")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        # JSON 中 25.0 与 25 数值等价，归一为 int 后再交给范围校验。
        number = int(value)
    else:
        raise ProjectFieldError(f"{label} 必须为 {minimum}–{maximum} 的整数")
    if number < minimum or number > maximum:
        raise ProjectFieldError(f"{label} 必须在 {minimum}–{maximum} 之间")
    return number


def _normalize_sentiment(enabled: dict, targets: dict) -> tuple[dict, dict]:
    """归一 v2 词性占比：中性强制启用；启用项目标按最大余数归一为合计 100 的整数；未启用项置 0。

    - 启用项目标之和 > 0：最大余数法；余数相同按 positive → neutral → negative 的固定顺序，结果确定。
    - 启用项目标全为 0（边界输入）：在启用项之间均分 100，保证合计仍为 100 且至少中性启用。
    """
    normalized_enabled = {
        "positive": bool(enabled.get("positive", DEFAULT_SENTIMENT_ENABLED["positive"])),
        "neutral": True,
        "negative": bool(enabled.get("negative", DEFAULT_SENTIMENT_ENABLED["negative"])),
    }
    active = [key for key in SENTIMENT_KEYS if normalized_enabled[key]]
    normalized_targets = {key: 0 for key in SENTIMENT_KEYS}

    weights: dict[str, int] = {}
    for key in active:
        raw = targets.get(key, DEFAULT_SENTIMENT_TARGETS[key])
        try:
            weights[key] = max(0, int(raw))
        except (TypeError, ValueError, OverflowError):
            weights[key] = 0
    total = sum(weights.values())

    if total <= 0:
        base, extra = divmod(100, len(active))
        for index, key in enumerate(active):
            normalized_targets[key] = base + (1 if index < extra else 0)
        return normalized_enabled, normalized_targets

    floors: dict[str, int] = {}
    remainders: dict[str, float] = {}
    for key in active:
        exact = weights[key] * 100 / total
        floors[key] = int(math.floor(exact))
        remainders[key] = exact - floors[key]
    leftover = 100 - sum(floors.values())
    order = sorted(active, key=lambda key: (-remainders[key], SENTIMENT_KEYS.index(key)))
    for key in order[:leftover]:
        floors[key] += 1
    for key in active:
        normalized_targets[key] = floors[key]
    return normalized_enabled, normalized_targets


def _normalize_polarity_targets(targets: dict) -> dict:
    """v3 角色/场景倾向三桶目标归一：最大余数法合计 100；合计为 0 时 34/33/33。

    与 engine._largest_remainder 口径一致：余数相同按 positive → neutral → negative 的固定顺序。
    """
    weights = {key: int(targets.get(key, 0)) for key in SENTIMENT_KEYS}
    total = sum(weights.values())
    if total <= 0:
        return {"positive": 34, "neutral": 33, "negative": 33}
    floors: dict[str, int] = {}
    remainders: dict[str, float] = {}
    for key in SENTIMENT_KEYS:
        exact = weights[key] * 100 / total
        base = int(math.floor(exact + 1e-9))
        floors[key] = base
        remainders[key] = exact - base
    leftover = 100 - sum(floors.values())
    order = sorted(SENTIMENT_KEYS, key=lambda key: (-remainders[key], SENTIMENT_KEYS.index(key)))
    for key in order[:leftover]:
        floors[key] += 1
    return {key: floors[key] for key in SENTIMENT_KEYS}


# ---------------------------------------------------------------------------
# Project 校验 / 规范化
# ---------------------------------------------------------------------------


def validate_project(payload: Any) -> dict:
    """校验并规范化 Project；不合法时抛出 ``ValidationError``（中文提示）。

    返回的 dict 仅包含契约中的 Project 字段（不含 ``updatedAt``，由调用方设置）。
    缺失的可选字段使用合理默认值；类型错误则明确拒绝。
    """
    if not isinstance(payload, dict):
        raise ValidationError("项目数据格式不正确：应为 JSON 对象")

    # title / chapterLabel
    title = payload.get("title", "")
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise ValidationError("项目标题（title）必须为字符串")
    title = title.strip()
    if len(title) > MAX_TITLE_CHARS:
        raise ValidationError(f"项目标题过长（最多 {MAX_TITLE_CHARS} 字）")

    chapter_label = payload.get("chapterLabel", "")
    if chapter_label is None:
        chapter_label = ""
    if not isinstance(chapter_label, str):
        raise ValidationError("章节名（chapterLabel）必须为字符串")
    chapter_label = chapter_label.strip()
    if len(chapter_label) > MAX_CHAPTER_CHARS:
        raise ValidationError(f"章节名过长（最多 {MAX_CHAPTER_CHARS} 字）")

    # article（保留原始换行与空白，不 strip）
    article = payload.get("article", "")
    if article is None:
        article = ""
    if not isinstance(article, str):
        raise ValidationError("文章内容（article）必须为字符串")
    if len(article) > MAX_ARTICLE_CHARS:
        raise ValidationError(f"文章过长（最多 {MAX_ARTICLE_CHARS} 字）")

    # polarityRequirement（v3）：缺省整段补默认；提供时严格校验类型/范围（422）并按最大余数法归一
    # v4：character.targets 同时作为「新角色 / 缺省 polarityTargets」的默认目标，故先于 characters 解析。
    raw_polarity = payload.get("polarityRequirement", _MISSING)
    if raw_polarity is _MISSING:
        raw_polarity = {}
    elif not isinstance(raw_polarity, dict):
        raise ProjectFieldError("角色与场景倾向要求（polarityRequirement）必须为对象")
    polarity_requirement: dict = {}
    for group in POLARITY_GROUPS:
        group_label = POLARITY_GROUP_LABELS[group]
        group_defaults = DEFAULT_POLARITY_REQUIREMENT[group]
        raw_group = raw_polarity.get(group, _MISSING)
        if raw_group is _MISSING:
            raw_group = {}
        elif not isinstance(raw_group, dict):
            raise ProjectFieldError(f"倾向要求「{group_label}（{group}）」必须为对象")
        group_enabled = _coerce_v2_bool(
            raw_group.get("enabled", group_defaults["enabled"]),
            f"{group_label}倾向目标开关（polarityRequirement.{group}.enabled）",
        )
        raw_polarity_targets = raw_group.get("targets", _MISSING)
        if raw_polarity_targets is _MISSING:
            raw_polarity_targets = {}
        elif not isinstance(raw_polarity_targets, dict):
            raise ProjectFieldError(
                f"{group_label}倾向目标（polarityRequirement.{group}.targets）必须为对象"
            )
        group_targets: dict = {}
        for key in SENTIMENT_KEYS:
            group_targets[key] = _coerce_v2_int(
                raw_polarity_targets.get(key, group_defaults["targets"][key]),
                f"{group_label}倾向目标「{SENTIMENT_LABELS[key]}（{key}）」",
                TARGET_MIN,
                TARGET_MAX,
            )
        polarity_requirement[group] = {
            "enabled": group_enabled,
            "targets": _normalize_polarity_targets(group_targets),
        }

    # characters（v4：每个角色带 polarityEnabled / polarityTargets）
    raw_chars = payload.get("characters", [])
    if raw_chars is None:
        raw_chars = []
    if not isinstance(raw_chars, list):
        raise ValidationError("角色列表（characters）必须为数组")
    if len(raw_chars) > MAX_CHARACTERS:
        raise ValidationError(f"角色数量过多（最多 {MAX_CHARACTERS} 个）")
    characters: list[dict] = []
    used_ids: set = set()
    seen_names: set = set()
    for index, item in enumerate(raw_chars):
        if not isinstance(item, dict):
            raise ValidationError(f"第 {index + 1} 个角色格式不正确：应为对象")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValidationError(f"第 {index + 1} 个角色缺少名称")
        name = name.strip()
        if len(name) > MAX_NAME_CHARS:
            raise ValidationError(f"第 {index + 1} 个角色名称过长（最多 {MAX_NAME_CHARS} 字）")
        if name in seen_names:
            # 同名角色去重，保留先出现的一个
            continue
        char_id = item.get("id")
        if not isinstance(char_id, str) or not char_id.strip():
            char_id = _unique_id("char", used_ids)
        else:
            char_id = char_id.strip()
            if char_id in used_ids:
                char_id = _unique_id("char", used_ids)
        used_ids.add(char_id)
        seen_names.add(name)
        # v4：逐角色倾向开关（缺省 true）与逐角色三桶目标（缺省沿用组级 character.targets）
        raw_polarity_enabled = item.get("polarityEnabled", _MISSING)
        if raw_polarity_enabled is _MISSING:
            polarity_enabled = True
        else:
            polarity_enabled = _coerce_v2_bool(
                raw_polarity_enabled,
                f"第 {index + 1} 个角色「{name}」的倾向判定开关（polarityEnabled）",
            )
        raw_character_targets = item.get("polarityTargets", _MISSING)
        if raw_character_targets is _MISSING:
            character_targets = dict(polarity_requirement["character"]["targets"])
        else:
            if not isinstance(raw_character_targets, dict):
                raise ProjectFieldError(
                    f"第 {index + 1} 个角色「{name}」的倾向目标（polarityTargets）必须为对象"
                )
            parsed_character_targets: dict = {}
            for key in SENTIMENT_KEYS:
                if key not in raw_character_targets:
                    raise ProjectFieldError(
                        f"第 {index + 1} 个角色「{name}」的倾向目标（polarityTargets）"
                        f"缺少「{SENTIMENT_LABELS[key]}（{key}）」"
                    )
                parsed_character_targets[key] = _coerce_v2_int(
                    raw_character_targets[key],
                    f"第 {index + 1} 个角色「{name}」的倾向目标「{SENTIMENT_LABELS[key]}（{key}）」",
                    TARGET_MIN,
                    TARGET_MAX,
                )
            character_targets = _normalize_polarity_targets(parsed_character_targets)
        characters.append(
            {
                "id": char_id,
                "name": name,
                "polarityEnabled": polarity_enabled,
                "polarityTargets": character_targets,
            }
        )
    if len(characters) > MAX_CHARACTERS:
        raise ValidationError(f"角色数量过多（最多 {MAX_CHARACTERS} 个）")

    # toggles
    raw_toggles = payload.get("toggles", {})
    if raw_toggles is None:
        raw_toggles = {}
    if not isinstance(raw_toggles, dict):
        raise ValidationError("要素开关（toggles）必须为对象")
    toggles = {
        key: _coerce_bool(raw_toggles.get(key, DEFAULT_TOGGLES[key]), f"要素开关「{key}」")
        for key in TOGGLE_KEYS
    }

    # shares
    raw_shares = payload.get("shares", {})
    if raw_shares is None:
        raw_shares = {}
    if not isinstance(raw_shares, dict):
        raise ValidationError("要素占比（shares）必须为对象")
    shares = {}
    for key in ELEMENT_KEYS:
        shares[key] = _coerce_percent(raw_shares.get(key, DEFAULT_SHARES[key]), f"要素占比「{key}」")
    if sum(float(shares[key]) for key in ELEMENT_KEYS) <= 0:
        raise ValidationError("要素占比合计必须大于 0")

    # rules
    raw_rules = payload.get("rules", {})
    if raw_rules is None:
        raw_rules = {}
    if not isinstance(raw_rules, dict):
        raise ValidationError("写作规则（rules）必须为对象")
    name_position = raw_rules.get("namePosition", DEFAULT_RULES["namePosition"])
    if name_position is None:
        name_position = DEFAULT_RULES["namePosition"]
    if not isinstance(name_position, str) or name_position not in ("before", "after"):
        raise ValidationError("角色名位置（namePosition）只能是 before 或 after")
    rules = {
        "pureDialogue": _coerce_bool(raw_rules.get("pureDialogue", DEFAULT_RULES["pureDialogue"]), "纯对话模式"),
        "nameTag": _coerce_bool(raw_rules.get("nameTag", DEFAULT_RULES["nameTag"]), "角色名标注"),
        "namePosition": name_position,
        "attachAction": _coerce_bool(raw_rules.get("attachAction", DEFAULT_RULES["attachAction"]), "名字附加动作"),
        "attachAdjective": _coerce_bool(
            raw_rules.get("attachAdjective", DEFAULT_RULES["attachAdjective"]), "名字附加形容词"
        ),
        "allowInformal": _coerce_v2_bool(
            raw_rules.get("allowInformal", DEFAULT_RULES["allowInformal"]), "允许非正式表达（allowInformal）"
        ),
    }

    # sentimentRequirement（v2）：缺省整段补默认；提供时严格校验类型/范围（422）再归一
    raw_sentiment = payload.get("sentimentRequirement", _MISSING)
    if raw_sentiment is _MISSING:
        sentiment_enabled = dict(DEFAULT_SENTIMENT_ENABLED)
        sentiment_targets = dict(DEFAULT_SENTIMENT_TARGETS)
    else:
        if not isinstance(raw_sentiment, dict):
            raise ProjectFieldError("词性占比要求（sentimentRequirement）必须为对象")
        raw_enabled = raw_sentiment.get("enabled", _MISSING)
        if raw_enabled is _MISSING:
            sentiment_enabled = dict(DEFAULT_SENTIMENT_ENABLED)
        else:
            if not isinstance(raw_enabled, dict):
                raise ProjectFieldError("词性占比开关（sentimentRequirement.enabled）必须为对象")
            sentiment_enabled = {}
            for key in SENTIMENT_KEYS:
                if key in raw_enabled:
                    sentiment_enabled[key] = _coerce_v2_bool(
                        raw_enabled[key], f"词性占比开关「{SENTIMENT_LABELS[key]}（{key}）」"
                    )
                else:
                    sentiment_enabled[key] = DEFAULT_SENTIMENT_ENABLED[key]
        raw_targets = raw_sentiment.get("targets", _MISSING)
        if raw_targets is _MISSING:
            sentiment_targets = dict(DEFAULT_SENTIMENT_TARGETS)
        else:
            if not isinstance(raw_targets, dict):
                raise ProjectFieldError("词性占比目标（sentimentRequirement.targets）必须为对象")
            sentiment_targets = {}
            for key in SENTIMENT_KEYS:
                if key in raw_targets:
                    sentiment_targets[key] = _coerce_v2_int(
                        raw_targets[key],
                        f"词性占比目标「{SENTIMENT_LABELS[key]}（{key}）」",
                        TARGET_MIN,
                        TARGET_MAX,
                    )
                else:
                    sentiment_targets[key] = DEFAULT_SENTIMENT_TARGETS[key]
    sentiment_enabled, sentiment_targets = _normalize_sentiment(sentiment_enabled, sentiment_targets)

    # sentenceDiversity（v3）：缺省整段补默认；windowSize 3–20；maxRepeat 1–10
    # v4：maxRepeat 以 windowSize−1 为上限自动夹紧（旧值 3/3 等归一为 3/2，不再 422）
    raw_diversity = payload.get("sentenceDiversity", _MISSING)
    if raw_diversity is _MISSING:
        sentence_diversity = dict(DEFAULT_SENTENCE_DIVERSITY)
    else:
        if not isinstance(raw_diversity, dict):
            raise ProjectFieldError("句式多样性设置（sentenceDiversity）必须为对象")
        sentence_diversity = {
            "enabled": _coerce_v2_bool(
                raw_diversity.get("enabled", DEFAULT_SENTENCE_DIVERSITY["enabled"]),
                "句式多样性开关（sentenceDiversity.enabled）",
            ),
            "windowSize": _coerce_v2_int(
                raw_diversity.get("windowSize", DEFAULT_SENTENCE_DIVERSITY["windowSize"]),
                "句式多样性窗口大小（sentenceDiversity.windowSize）",
                DIVERSITY_WINDOW_MIN,
                DIVERSITY_WINDOW_MAX,
            ),
            "maxRepeat": _coerce_v2_int(
                raw_diversity.get("maxRepeat", DEFAULT_SENTENCE_DIVERSITY["maxRepeat"]),
                "句式多样性重复上限（sentenceDiversity.maxRepeat）",
                DIVERSITY_REPEAT_MIN,
                DIVERSITY_REPEAT_MAX,
            ),
        }
        sentence_diversity["maxRepeat"] = min(
            sentence_diversity["maxRepeat"], sentence_diversity["windowSize"] - 1
        )

    # 多维标签分析选项（v5）：缺省关闭 AI 语境分析。只接受布尔值，不联网、不调用外部模型。
    raw_analysis = payload.get("analysisOptions", _MISSING)
    if raw_analysis is _MISSING or raw_analysis is None:
        raw_analysis = {}
    if not isinstance(raw_analysis, dict):
        raise ProjectFieldError("多维标签分析选项（analysisOptions）必须为对象")
    unknown_analysis = sorted(set(raw_analysis) - {"contextAi"})
    if unknown_analysis:
        raise ProjectFieldError(f"多维标签分析选项（analysisOptions）含未知字段：{'、'.join(unknown_analysis)}")
    analysis_options = {
        "contextAi": _coerce_v2_bool(
            raw_analysis.get("contextAi", False),
            "AI 语境分析开关（analysisOptions.contextAi）",
        )
    }

    # repetition（v2）：缺省整段补默认；提供时严格校验类型/范围（422），不做静默夹紧
    raw_repetition = payload.get("repetition", _MISSING)
    if raw_repetition is _MISSING:
        repetition = dict(DEFAULT_REPETITION)
    else:
        if not isinstance(raw_repetition, dict):
            raise ProjectFieldError("用词复用设置（repetition）必须为对象")
        repetition = {
            "shareEnabled": _coerce_v2_bool(
                raw_repetition.get("shareEnabled", DEFAULT_REPETITION["shareEnabled"]),
                "单类词频占比开关（repetition.shareEnabled）",
            ),
            "shareLimit": _coerce_v2_int(
                raw_repetition.get("shareLimit", DEFAULT_REPETITION["shareLimit"]),
                "单类词频占比上限（shareLimit）",
                SHARE_LIMIT_MIN,
                SHARE_LIMIT_MAX,
            ),
            "countEnabled": _coerce_v2_bool(
                raw_repetition.get("countEnabled", DEFAULT_REPETITION["countEnabled"]),
                "单词重复次数开关（repetition.countEnabled）",
            ),
            "countLimit": _coerce_v2_int(
                raw_repetition.get("countLimit", DEFAULT_REPETITION["countLimit"]),
                "单词重复次数上限（countLimit）",
                COUNT_LIMIT_MIN,
                COUNT_LIMIT_MAX,
            ),
        }

    return {
        "title": title,
        "chapterLabel": chapter_label,
        "article": article,
        "characters": characters,
        "toggles": toggles,
        "shares": shares,
        "sentimentRequirement": {"enabled": sentiment_enabled, "targets": sentiment_targets},
        "polarityRequirement": polarity_requirement,
        "repetition": repetition,
        "rules": rules,
        "sentenceDiversity": sentence_diversity,
        "analysisOptions": analysis_options,
    }


# ---------------------------------------------------------------------------
# DATA-06：语义损坏 state 的项目字段级抢救
# ---------------------------------------------------------------------------

_PROJECT_SALVAGE_ORDER = (
    "title",
    "chapterLabel",
    "article",
    "shares",
    "toggles",
    "rules",
    "repetition",
    "sentenceDiversity",
    "analysisOptions",
    "sentimentRequirement",
    "polarityRequirement",
    "characters",
)


def _salvage_project(raw_project: Any) -> tuple[dict, list[str]]:
    """把语义损坏的 project 按字段/子字段抢救为合法 Project（DATA-06）。

    基线是中性安全默认（标题「未命名」、空正文、空角色、默认设置），按
    ``_PROJECT_SALVAGE_ORDER`` 逐字段尝试用 ``validate_project`` 验证：

    - 合法的整段保留原值；
    - 非法 dict 再按子键逐项抢救（``shares.dialogue`` 坏了不影响 ``narration``）；
    - 非法 list（``characters``）逐项保留合法项；
    - 其余回退为安全默认值。

    返回 ``(project, notes)``；``notes`` 是中文修复摘要（只含字段名与校验提示，不含用户
    正文）。不修改入参，也不会抛异常——最坏情况返回安全默认项目。
    """
    notes: list[str] = []
    defaults = validate_project({"title": DEFAULT_TITLE})
    raw = raw_project if isinstance(raw_project, dict) else {}
    if not isinstance(raw_project, dict):
        notes.append("项目数据不是对象")
    accepted: dict = {}

    def _error_of(overlay: dict) -> Optional[str]:
        try:
            validate_project(overlay)
        except Exception as exc:  # noqa: BLE001 - 校验提示用于修复摘要
            return str(exc) or type(exc).__name__
        return None

    for key in _PROJECT_SALVAGE_ORDER:
        if key not in raw:
            continue
        value = raw[key]
        trial = dict(accepted)
        trial[key] = value
        error = _error_of(trial)
        if error is None:
            accepted[key] = value
            continue
        if isinstance(value, dict) and isinstance(defaults.get(key), dict) and value:
            # dict 字段：逐子键抢救（如 shares.dialogue 坏了不影响 narration）
            sub: dict = {}
            for sub_key, sub_value in value.items():
                if sub_key not in defaults[key]:
                    continue
                trial2 = dict(accepted)
                trial2[key] = {**sub, sub_key: sub_value}
                error2 = _error_of(trial2)
                if error2 is None:
                    sub[sub_key] = sub_value
                else:
                    notes.append(f"项目字段「{key}.{sub_key}」无效（{error2}），已回退默认值")
            if sub:
                accepted[key] = sub
            notes.append(f"项目字段「{key}」部分无效，已保留其余有效子项")
            continue
        if isinstance(value, list) and isinstance(defaults.get(key), list) and value:
            # list 字段（characters）：逐项保留合法项
            kept: list = []
            for item_index, item_value in enumerate(value):
                trial2 = dict(accepted)
                trial2[key] = [*kept, item_value]
                error2 = _error_of(trial2)
                if error2 is None:
                    kept.append(item_value)
                else:
                    notes.append(f"项目字段「{key}」第 {item_index + 1} 项无效（{error2}），已隔离")
            if kept:
                accepted[key] = kept
            notes.append(f"项目字段「{key}」部分无效，已保留其余有效项")
            continue
        notes.append(f"项目字段「{key}」无效（{error}），已回退默认值")

    merged = copy.deepcopy(defaults)
    merged.update(accepted)
    try:
        project = validate_project(merged)
    except Exception as exc:  # noqa: BLE001 - 最后兜底：中性安全默认项目
        notes.append(f"项目数据无法逐字段恢复（{exc}），已回退为安全默认项目")
        project = validate_project({"title": DEFAULT_TITLE})
    raw_updated = raw.get("updatedAt")
    if isinstance(raw_updated, str) and raw_updated.strip():
        project["updatedAt"] = raw_updated
    else:
        if "updatedAt" in raw:
            notes.append("项目字段「updatedAt」无效，已回退当前时间")
        project["updatedAt"] = now_iso()
    return project, notes


# ---------------------------------------------------------------------------
# Lexicon 校验 / 规范化
# ---------------------------------------------------------------------------


def validate_lexicon(entries: Any) -> list[dict]:
    """校验并规范化 v3 词库（7 库 / 5 级极性 / 8 词性）。

    仅接受 v3 schema：旧版 sentiment / modality / modalityKind 字段一律拒绝（旧数据只在
    Storage 载入迁移时兼容）。返回只含白名单字段的新列表，不修改入参；重复词按
    (category, word) 判定（同库同词不重复，跨库允许同词）。
    """
    if not isinstance(entries, list):
        raise ValidationError("词库（lexicon）必须为数组")
    if len(entries) > MAX_LEXICON_ENTRIES:
        raise ValidationError(f"词库条目不能超过 {MAX_LEXICON_ENTRIES} 条")

    result: list[dict] = []
    seen_pairs: set = set()
    seen_ids: dict[str, int] = {}
    for index, raw in enumerate(entries):
        where = f"第 {index + 1} 条词条"
        if not isinstance(raw, dict):
            raise ValidationError(f"{where}必须为对象")

        # 旧 schema（v1/v2）不再接受：只在 state 迁移时兼容读取
        if "sentiment" in raw or "modalityKind" in raw or raw.get("category") == "modality":
            raise ValidationError(
                f"{where}使用旧版词库字段（sentiment/modality），v3 不再接受；"
                "旧数据只通过 state 迁移兼容，请提交 v3 schema"
            )

        entry_id = raw.get("id")
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise ValidationError(f"{where}缺少必填字段「id」")
        entry_id = entry_id.strip()
        if len(entry_id) > 120:
            raise ValidationError(f"{where}的「id」不能超过 120 个字符")
        if entry_id in seen_ids:
            # DATA-07：id 是词条身份标识（前端列表 key），必须唯一；重复 → 422 且不写盘。
            raise LexiconIdConflictError(
                f"词库中存在重复的词条 id：「{entry_id}」（第 {seen_ids[entry_id]} 条与第 {index + 1} 条）；"
                "每条词条的 id 必须唯一"
            )
        seen_ids[entry_id] = index + 1

        raw_word = raw.get("word")
        if not isinstance(raw_word, str) or not raw_word.strip():
            raise ValidationError(f"{where}缺少必填字段「word」")
        word = raw_word.strip()
        if len(word) > MAX_WORD_CHARS:
            raise ValidationError(f"{where}的「word」不能超过 {MAX_WORD_CHARS} 个字符")

        category = raw.get("category")
        if category not in CATEGORIES:
            raise ValidationError(
                f"{where}分类（category）非法：{category!r}；应为 {'/'.join(CATEGORIES)}"
            )

        word_class = raw.get("wordClass")
        if word_class not in WORD_CLASSES:
            raise ValidationError(
                f"{where}词性（wordClass）非法：{word_class!r}；应为 {'/'.join(WORD_CLASSES)}"
            )

        polarity = raw.get("polarity")
        if category in POLARITY_CATEGORIES:
            if polarity not in POLARITIES:
                raise ValidationError(
                    f"{where}「{CATEGORY_LABELS[category]}」库缺少合法极性（polarity）：{polarity!r}；"
                    f"应为 {'/'.join(POLARITIES)}"
                )
        else:
            if polarity is not None:
                raise ValidationError(
                    f"{where}「{CATEGORY_LABELS[category]}」库不使用极性，polarity 必须为 null"
                )

        tag_field = TAG_FIELDS[category]
        for other_field in TAG_ENUMS:
            if other_field != tag_field and raw.get(other_field) is not None:
                raise ValidationError(
                    f"{where}「{CATEGORY_LABELS[category]}」库不应带标签字段「{other_field}」"
                )
        tag_value = raw.get(tag_field)
        if tag_value not in TAG_ENUMS[tag_field]:
            raise ValidationError(
                f"{where}标签「{tag_field}」非法：{tag_value!r}；应为 {'/'.join(TAG_ENUMS[tag_field])}"
            )

        composite = raw.get("compositeAction", False)
        if not isinstance(composite, bool):
            raise ValidationError(f"{where}的「compositeAction」必须为布尔值（true / false）")
        if composite and category != "action":
            raise ValidationError(f"{where}只有动作库（action）可设置 compositeAction=true")

        context_sensitive = raw.get("contextSensitive", False)
        if not isinstance(context_sensitive, bool):
            raise ValidationError(f"{where}的「contextSensitive」必须为布尔值（true / false）")
        if context_sensitive and category not in POLARITY_CATEGORIES:
            raise ValidationError(
                f"{where}「{CATEGORY_LABELS[category]}」库不使用极性，不能开启 contextSensitive"
            )

        context_positive = None
        context_negative = None
        if context_sensitive:
            for field, label in (
                ("contextPositive", "正面语境例句"),
                ("contextNegative", "负面语境例句"),
            ):
                value = raw.get(field)
                if not isinstance(value, str) or not value.strip():
                    raise ValidationError(
                        f"{where}开启 contextSensitive 时「{field}」（{label}）必填且不能为空"
                    )
                value = value.strip()
                if len(value) > MAX_CONTEXT_CHARS:
                    raise ValidationError(
                        f"{where}的「{field}」（{label}）不能超过 {MAX_CONTEXT_CHARS} 字"
                    )
                if field == "contextPositive":
                    context_positive = value
                else:
                    context_negative = value

        speech_act = raw.get("speechAct")
        if speech_act is not None and speech_act not in SPEECH_ACTS:
            raise ValidationError(
                f"{where}言语行为（speechAct）非法：{speech_act!r}；应为 {'/'.join(SPEECH_ACTS)}"
            )

        builtin = raw.get("builtin", False)
        if not isinstance(builtin, bool):
            raise ValidationError(f"{where}的「builtin」必须为布尔值（true / false）")

        note = raw.get("note")
        if note is not None and not isinstance(note, str):
            raise ValidationError(f"{where}的「note」必须为字符串")
        note = (note or "").strip()
        if len(note) > MAX_NOTE_CHARS:
            raise ValidationError(f"{where}的「note」不能超过 {MAX_NOTE_CHARS} 字")

        pair = (category, word)
        if pair in seen_pairs:
            raise ValidationError(
                f"词库中存在重复词条：「{word}」（{CATEGORY_LABELS[category]} / {category}）"
            )
        seen_pairs.add(pair)

        entry: dict = {
            "id": entry_id,
            "word": word,
            "category": category,
            "wordClass": word_class,
            "polarity": polarity,
            tag_field: tag_value,
            "contextSensitive": context_sensitive,
            "contextPositive": context_positive,
            "contextNegative": context_negative,
            "speechAct": speech_act,
            "builtin": builtin,
        }
        if composite:
            entry["compositeAction"] = True
        if note:
            entry["note"] = note
        result.append(entry)

    return result


def _normalize_lexicon_ids(entries: Any) -> tuple[Any, int]:
    """旧 state 中重复的词条 id → 确定性唯一 id（DATA-07）。

    策略（确定性、只依赖输入顺序；重复载入幂等）：

    - 同一 id 首次出现的词条保留原 id；
    - 后续重复项按出现顺序改为 ``{原 id}-{n}``（n 从 2 起递增；过长时截断原 id 前缀以
      满足 120 字符上限），并跳过原文件中已存在或已分配过的 id；
    - 不丢弃任何词条，也不改写词本身；返回 ``(新列表, 被改写的条数)``。

    非 dict / 非法 id 的条目原样返回，交由 ``validate_lexicon`` 逐条隔离。仅用于 state
    载入/迁移的容错，不用于 PUT /api/lexicon 的校验。
    """
    if not isinstance(entries, list):
        return entries, 0
    reserved: set[str] = set()
    for item in entries:
        if isinstance(item, dict):
            raw_id = item.get("id")
            if isinstance(raw_id, str) and raw_id.strip():
                reserved.add(raw_id.strip())
    used: set[str] = set()
    result: list = []
    changed = 0
    for item in entries:
        if not isinstance(item, dict):
            result.append(item)
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            result.append(item)
            continue
        entry_id = raw_id.strip()
        if entry_id not in used:
            used.add(entry_id)
            result.append(item)
            continue
        counter = 2
        while True:
            suffix = f"-{counter}"
            candidate = entry_id[: 120 - len(suffix)] + suffix
            if candidate not in used and candidate not in reserved:
                break
            counter += 1
        used.add(candidate)
        changed += 1
        cloned = dict(item)
        cloned["id"] = candidate
        result.append(cloned)
    return result, changed


# ---------------------------------------------------------------------------
# 旧词库迁移（v1/v2 → v3，见 V3_CONTRACT.md §2.4）
# ---------------------------------------------------------------------------


def _is_legacy_lexicon_entry(raw: Any) -> bool:
    """是否旧 v1/v2 形态词条（带 sentiment / modalityKind，或旧类目 modality）。"""
    return isinstance(raw, dict) and (
        "sentiment" in raw or "modalityKind" in raw or raw.get("category") == "modality"
    )


def _build_v3_entry(
    *,
    entry_id: str,
    word: str,
    category: str,
    word_class: str,
    polarity: Optional[str],
    tag: str,
    composite: bool = False,
    context_sensitive: bool = False,
    context_positive: Optional[str] = None,
    context_negative: Optional[str] = None,
    speech_act: Optional[str] = None,
    builtin: bool = False,
    note: Optional[str] = None,
) -> dict:
    """按固定字段顺序组装一条 v3 词条（迁移 / seed 归一 / reset 共用）。"""
    entry: dict = {
        "id": entry_id,
        "word": word,
        "category": category,
        "wordClass": word_class,
        "polarity": polarity,
        TAG_FIELDS[category]: tag,
        "contextSensitive": bool(context_sensitive),
        "contextPositive": context_positive if context_sensitive else None,
        "contextNegative": context_negative if context_sensitive else None,
        "speechAct": speech_act,
        "builtin": bool(builtin),
    }
    if composite and category == "action":
        entry["compositeAction"] = True
    if note:
        entry["note"] = note
    return entry


def _legacy_entry_to_v3(raw: Any) -> Optional[dict]:
    """把单条 v1/v2 旧词条（emotion/action/modality/scene + sentiment）映射为 v3。

    映射：modality 神态/语气 → expression（神态→面部整体，语气→口唇），心理 → psyche（认知）；
    sentiment positive→weak_positive、negative→weak_negative、neutral→neutral（非极性库 → null）；
    bodyPart 手部→手臂手部、全身→躯干+compositeAction=true、发声→头部；scene 五类 → 六类；
    emotionTag 复杂 → 矛盾/纠结；无法识别的标签回退到该库默认标签。
    """
    if not isinstance(raw, dict):
        return None
    category = raw.get("category")
    word = str(raw.get("word") or "").strip()[:MAX_WORD_CHARS]
    if not word or category not in LEGACY_CATEGORIES:
        return None

    polarity: Optional[str] = None
    composite = False
    if category == "emotion":
        new_category = "emotion"
        raw_tag = raw.get("emotionTag")
        tag = LEGACY_EMOTION_TAGS.get(raw_tag, raw_tag)
        if tag not in EMOTION_TAGS:
            tag = _LEGACY_FALLBACK_TAGS["emotion"]
    elif category == "action":
        new_category = "action"
        polarity = LEGACY_SENTIMENT_POLARITY.get(raw.get("sentiment"), "neutral")
        body_part = raw.get("bodyPart")
        if body_part == "全身":
            composite = True
        body_part = LEGACY_BODY_PARTS.get(body_part, body_part)
        tag = body_part if body_part in BODY_PARTS else _LEGACY_FALLBACK_TAGS["action"]
    elif category == "modality":
        kind = raw.get("modalityKind")
        if kind == "心理":
            new_category = "psyche"
            tag = raw.get("psycheDimension")
            if tag not in PSYCHE_DIMENSIONS:
                tag = "认知"
        else:
            new_category = "expression"
            polarity = LEGACY_SENTIMENT_POLARITY.get(raw.get("sentiment"), "neutral")
            tag = raw.get("expressionRegion")
            if tag not in EXPRESSION_REGIONS:
                tag = LEGACY_EXPRESSION_REGIONS.get(kind, "面部整体")
    else:  # scene
        new_category = "scene"
        polarity = LEGACY_SENTIMENT_POLARITY.get(raw.get("sentiment"), "neutral")
        kind = raw.get("sceneKind")
        tag = LEGACY_SCENE_KINDS.get(kind, kind)
        if tag not in SCENE_KINDS:
            tag = _LEGACY_FALLBACK_TAGS["scene"]

    word_class = raw.get("wordClass")
    if word_class not in WORD_CLASSES:
        word_class = "名词"
    entry_id = raw.get("id")
    if not isinstance(entry_id, str) or not entry_id.strip():
        digest = hashlib.sha1(f"{new_category}|{word}".encode("utf-8")).hexdigest()[:12]
        entry_id = f"legacy_{digest}"
    entry_id = entry_id.strip()[:120]
    note = str(raw.get("note") or "").strip()[:MAX_NOTE_CHARS] or None
    return _build_v3_entry(
        entry_id=entry_id,
        word=word,
        category=new_category,
        word_class=word_class,
        polarity=polarity,
        tag=tag,
        composite=composite,
        builtin=bool(raw.get("builtin", False)),
        note=note,
    )


def _new_seed_entry_to_v3(raw: Any) -> Optional[dict]:
    """把已是 v3 形态的条目（新 seed / 已升级 state）整理成统一字段顺序。

    对缺失/非法的可选字段做防御性兜底（不抛错）：新 seed 与旧 v3 state 都走这里。
    """
    if not isinstance(raw, dict):
        return None
    category = raw.get("category")
    word = str(raw.get("word") or "").strip()[:MAX_WORD_CHARS]
    if not word or category not in CATEGORIES:
        return None
    tag_field = TAG_FIELDS[category]
    tag = raw.get(tag_field)
    if tag not in TAG_ENUMS[tag_field]:
        tag = _LEGACY_FALLBACK_TAGS[category]

    polarity = raw.get("polarity")
    if category in POLARITY_CATEGORIES:
        if polarity not in POLARITIES:
            polarity = "neutral"
    else:
        polarity = None

    word_class = raw.get("wordClass")
    if word_class not in WORD_CLASSES:
        word_class = "名词"
    entry_id = raw.get("id")
    if not isinstance(entry_id, str) or not entry_id.strip():
        digest = hashlib.sha1(f"{category}|{word}".encode("utf-8")).hexdigest()[:12]
        entry_id = f"seed_{digest}"
    entry_id = entry_id.strip()[:120]

    context_positive = raw.get("contextPositive")
    context_negative = raw.get("contextNegative")
    context_sensitive = raw.get("contextSensitive") is True
    if context_sensitive:
        if not isinstance(context_positive, str) or not context_positive.strip():
            context_sensitive = False
        elif not isinstance(context_negative, str) or not context_negative.strip():
            context_sensitive = False
    if context_sensitive:
        context_positive = context_positive.strip()[:MAX_CONTEXT_CHARS]
        context_negative = context_negative.strip()[:MAX_CONTEXT_CHARS]
    else:
        context_positive = None
        context_negative = None

    speech_act = raw.get("speechAct")
    if speech_act not in SPEECH_ACTS:
        speech_act = None
    note = str(raw.get("note") or "").strip()[:MAX_NOTE_CHARS] or None
    return _build_v3_entry(
        entry_id=entry_id,
        word=word,
        category=category,
        word_class=word_class,
        polarity=polarity,
        tag=tag,
        composite=raw.get("compositeAction") is True,
        context_sensitive=context_sensitive,
        context_positive=context_positive,
        context_negative=context_negative,
        speech_act=speech_act,
        builtin=bool(raw.get("builtin", True)),
        note=note,
    )


def _seed_v3_entries() -> list[dict]:
    """读取当前 seed 并归一为 v3 词条（按 (category, word) 去重；同词以先出现者为准）。"""
    from backend.lexicon_seed import build_lexicon  # noqa: PLC0415

    entries: list[dict] = []
    seen_pairs: set = set()
    for raw in build_lexicon():
        entry = _new_seed_entry_to_v3(raw)
        if entry is None:
            continue
        pair = (entry["category"], entry["word"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        entries.append(entry)
    if not entries:
        raise StorageError(
            "内置词库种子尚未升级到 v3（lexicon_seed 未提供 7 库新词条），无法迁移或初始化词库"
        )
    return entries


def _seed_version() -> str:
    """新数据 / 迁移后写入的 lexiconSeedVersion：取自当前 seed（4.1.0 起为 "4.1.0"）。

    迁移以「state marker != 本版本」为触发条件：保留「新数据 seed 版本从 seed 取」的
    v3 语义，可避免 seed 尚未升级时把 marker 提前写成新版本而导致新词不再补入。
    """
    from backend.lexicon_seed import DEFAULT_LEXICON_VERSION as seed_version  # noqa: PLC0415

    return str(seed_version or DEFAULT_LEXICON_VERSION)


def _cleanup_retired_scene_words(entries: list[dict]) -> tuple[list[dict], int]:
    """清退旧版内置场景库里的代词 / 纯介词 / 泛方位词（ENG-03，4.1.0 迁移专用）。

    只删除 ``builtin is True and category == "scene" and word in RETIRED_SCENE_WORDS`` 的
    旧内置词条：用户自建/改名词条（``builtin=False``，即使同词）保留，其他分类、报告不动。
    调用方保证只在旧 marker 迁移时调用；正常加载 4.1.0 state 不会走到这里（幂等）。
    """
    from backend.lexicon_seed import RETIRED_SCENE_WORDS  # noqa: PLC0415

    kept: list[dict] = []
    removed = 0
    for entry in entries:
        if (
            isinstance(entry, dict)
            and entry.get("builtin") is True
            and entry.get("category") == "scene"
            and entry.get("word") in RETIRED_SCENE_WORDS
        ):
            removed += 1
            continue
        kept.append(entry)
    return kept, removed


def _migrate_project_to_v4(raw_project: Any) -> tuple[Any, bool]:
    """v3 及更早项目 → v4 形态（读 state 时调用；幂等；不修改入参）。

    判定（V4_CONTRACT.md §2.2）：``characters`` 中任一角色缺 ``polarityEnabled`` 或
    ``polarityTargets`` → 视为 v3 及更早项目：

    - 为每个角色写入 ``polarityEnabled=True``、``polarityTargets=旧
      polarityRequirement.character.targets``（规范化 100）；
    - 把组级 ``polarityRequirement.character.enabled`` 置 True（旧组总闸是弃用语义，
      升级后每个已有角色立即参与判定；组 targets 保留，作为新角色默认目标）；
    - ``sentenceDiversity`` 的 ``maxRepeat >= windowSize`` 由 ``validate_project`` 夹为
      ``windowSize - 1``（3/3 → 3/2）。

    返回 ``(project, migrated)``；``migrated=True`` 时由 ``_ensure_loaded`` 原子写回。
    """
    if not isinstance(raw_project, dict):
        return raw_project, False
    raw_chars = raw_project.get("characters")
    if not isinstance(raw_chars, list):
        return raw_project, False
    legacy = any(
        isinstance(item, dict)
        and ("polarityEnabled" not in item or "polarityTargets" not in item)
        for item in raw_chars
    )
    if not legacy:
        return raw_project, False

    migrated = copy.deepcopy(raw_project)
    # 旧组 targets（v3 已归一到 100；缺失/异常桶按默认值兜底），再统一归一到 100。
    default_targets = DEFAULT_POLARITY_REQUIREMENT["character"]["targets"]
    raw_polarity = raw_project.get("polarityRequirement")
    raw_group = raw_polarity.get("character") if isinstance(raw_polarity, dict) else None
    raw_targets = raw_group.get("targets") if isinstance(raw_group, dict) else None
    old_targets: dict = {}
    for key in SENTIMENT_KEYS:
        value = (
            raw_targets.get(key, default_targets[key])
            if isinstance(raw_targets, dict)
            else default_targets[key]
        )
        if isinstance(value, bool) or not isinstance(value, int) or value < TARGET_MIN or value > TARGET_MAX:
            value = default_targets[key]
        old_targets[key] = value
    group_targets = _normalize_polarity_targets(old_targets)

    for item in migrated["characters"]:
        if not isinstance(item, dict):
            continue  # 非法结构交给 validate_project 报错
        item["polarityEnabled"] = True
        item["polarityTargets"] = dict(group_targets)

    polarity_requirement = migrated.get("polarityRequirement")
    if not isinstance(polarity_requirement, dict):
        polarity_requirement = {}
        migrated["polarityRequirement"] = polarity_requirement
    character_group = polarity_requirement.get("character")
    if not isinstance(character_group, dict):
        character_group = {}
        polarity_requirement["character"] = character_group
    character_group["enabled"] = True
    return migrated, True


def _sentence_diversity_needs_v4_clamp(raw_project: Any) -> bool:
    """旧项目 ``sentenceDiversity.maxRepeat >= windowSize`` 时需要把夹紧结果落盘。

    ``_migrate_project_to_v4`` 只在角色缺 v4 字段时触发；若角色字段已齐、但句式多样性
    仍是旧语义（例如手工/旧插件写出的 3/3），读取时同样应得到 3/2 并写回，这样迁移
    幂等、下次加载不再重复。非法值交给 ``validate_project`` 报错。
    """
    if not isinstance(raw_project, dict):
        return False
    raw_diversity = raw_project.get("sentenceDiversity")
    if not isinstance(raw_diversity, dict):
        return False
    window = raw_diversity.get("windowSize")
    repeat = raw_diversity.get("maxRepeat")
    if isinstance(window, bool) or not isinstance(window, int):
        return False
    if isinstance(repeat, bool) or not isinstance(repeat, int):
        return False
    return repeat >= window


def _migrate_lexicon_to_v3(lexicon: Any, seed_entries: list[dict]) -> list[dict]:
    """把 state 里的旧词库迁移为 v3（幂等：已是 v3 形态的条目原样归一保留）。

    - 旧 v1/v2 条目（sentiment / modalityKind / 旧类目）→ 经映射转 v3；
    - builtin=true 的旧内置词：若新 seed 有同 (映射后 category, word) 的新词条，用新 seed 词条替换；
    - builtin=false 的自拟 / 用户词条：绝不替换，只做形态转换后保留，且优先占用该 (category, word)；
    - 再按 (category, word) 去重，并追加新 seed 中尚不存在的词条（补足全部新 seed 词）；
    - 结果受 MAX_LEXICON_ENTRIES（5000）约束。
    """
    seed_by_pair: dict = {}
    for entry in seed_entries:
        pair = (entry["category"], entry["word"])
        if pair not in seed_by_pair:
            seed_by_pair[pair] = entry

    merged: list[dict] = []
    seen_pairs: set = set()
    seen_ids: set = set()

    def add(entry: Optional[dict]) -> None:
        if entry is None or len(merged) >= MAX_LEXICON_ENTRIES:
            return
        pair = (entry["category"], entry["word"])
        if pair in seen_pairs:
            return
        merged.append(entry)
        seen_pairs.add(pair)
        seen_ids.add(entry["id"])

    for raw in lexicon if isinstance(lexicon, list) else []:
        if not isinstance(raw, dict):
            continue
        if _is_legacy_lexicon_entry(raw):
            converted = _legacy_entry_to_v3(raw)
            if converted is None:
                continue
            pair = (converted["category"], converted["word"])
            if converted["builtin"] and pair in seed_by_pair:
                add(copy.deepcopy(seed_by_pair[pair]))
            else:
                add(converted)
        else:
            add(_new_seed_entry_to_v3(raw))

    for pair, seed_entry in seed_by_pair.items():
        if len(merged) >= MAX_LEXICON_ENTRIES:
            break
        if pair in seen_pairs:
            continue
        entry = copy.deepcopy(seed_entry)
        if entry["id"] in seen_ids:
            # id 碰撞（旧自拟词与 seed 撞 id）：给 seed 词条换一个稳定 id，词本身仍补入
            digest = hashlib.sha1(f"{pair[0]}|{pair[1]}".encode("utf-8")).hexdigest()[:12]
            entry["id"] = f"seed_{digest}"
        add(entry)

    return merged

# ---------------------------------------------------------------------------
# 报告摘要 / 导出文件名
# ---------------------------------------------------------------------------


MAX_SAFE_JSON_INT = 2**53 - 1


def _normalize_report_score(value: Any) -> int:
    """把报告分数规范为 0–100 的整数；NaN / ±Infinity / 溢出 / 非数值 → 0。"""
    if not _is_number(value):
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(number):
        return 0
    try:
        score = int(round(number))
    except (OverflowError, ValueError):
        return 0
    return max(0, min(100, score))


def _normalize_report_word_count(value: Any) -> int:
    """把报告字数规范为非负整数并夹到安全上限；NaN / ±Infinity / 溢出 → 0。"""
    if not _is_number(value):
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(number):
        return 0
    if number <= 0:
        return 0
    if number >= MAX_REPORT_WORD_COUNT:
        return MAX_REPORT_WORD_COUNT
    try:
        return int(number)
    except (OverflowError, ValueError):
        return 0


def _json_safe(value: Any, repaired: Optional[list] = None) -> Any:
    """递归生成 JSON 安全副本：非有限 float → None，超出 JS 安全范围的整数 → 夹紧，未知类型 → str。

    传入 ``repaired`` 列表时，会记录发生修复的项（用于判断是否需要备份/落盘）。
    """
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        if repaired is not None:
            repaired.append("non-finite")
        return None
    if isinstance(value, int):
        if -MAX_SAFE_JSON_INT <= value <= MAX_SAFE_JSON_INT:
            return int(value)
        if repaired is not None:
            repaired.append("integer-overflow")
        return max(-MAX_SAFE_JSON_INT, min(MAX_SAFE_JSON_INT, value))
    if isinstance(value, dict):
        result: dict = {}
        for key, item in value.items():
            safe_key = key if isinstance(key, str) else str(key)
            result[safe_key] = _json_safe(item, repaired)
        return result
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, repaired) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if repaired is not None:
        repaired.append(f"unsupported:{type(value).__name__}")
    return str(value)


def _sanitize_loaded_report(report: dict) -> tuple[dict, bool]:
    """修复从 state.json 读出的单条报告：顶层数值/结构规范化 + 递归去除非有限数。

    返回 ``(修复后的报告, 是否有改动)``。报告 id 合法性由调用方判定。
    """
    repaired: list = []
    clean = _json_safe(report, repaired)
    changed = bool(repaired)

    score = _normalize_report_score(clean.get("score"))
    if clean.get("score") != score or not isinstance(clean.get("score"), int) or isinstance(clean.get("score"), bool):
        changed = True
    clean["score"] = score

    word_count = _normalize_report_word_count(clean.get("wordCount"))
    if clean.get("wordCount") != word_count or not isinstance(clean.get("wordCount"), int) or isinstance(clean.get("wordCount"), bool):
        changed = True
    clean["wordCount"] = word_count

    if not isinstance(clean.get("issues"), list):
        clean["issues"] = []
        changed = True
    if not isinstance(clean.get("projectTitle"), str):
        clean["projectTitle"] = ""
        changed = True
    if not isinstance(clean.get("createdAt"), str):
        clean["createdAt"] = ""
        changed = True
    if _canonicalize_author_report(clean):
        changed = True
    return clean, changed


def _author_public_scoring(report: Any) -> Optional[dict]:
    """读取新报告工作台给出的公开分数；旧报告或畸形数据返回 None。"""
    if not isinstance(report, dict):
        return None
    from backend.taxonomy_workbench import public_scoring  # noqa: PLC0415

    return public_scoring(report.get("workbench"))


def _canonicalize_author_report(report: dict, public: Optional[dict] = None) -> bool:
    """让新报告的公开字段只来自 ``workbench`` 这一个权威分数来源。

    旧引擎在 ``analyze`` 末尾仍会先写旧质量分，随后才挂上 ``workbench``。
    这里在落盘/载入/摘要边界统一投影：旧值完整退到 ``legacyAudit`` 只读留档，
    公开的 score / verdict / verdictLabel / summary / issues 全部用作者目标
    口径。旧报告没有 ``workbench``，不会进入这里，行为保持不变。
    """
    if not isinstance(report, dict):
        return False
    if public is None:
        public = _author_public_scoring(report)
    if public is None:
        return False
    changed = False

    # 首次规范化时先留存旧质量分的原始结果（包括已退役规则的问题列表），
    # 后续重复载入不覆盖它。
    if "legacyAudit" not in report:
        report["legacyAudit"] = {
            "scoring": "legacy-quality-preliminary",
            "score": report.get("score"),
            "verdict": report.get("verdict"),
            "verdictLabel": report.get("verdictLabel"),
            "summary": report.get("summary"),
            "issues": copy.deepcopy(report.get("issues")) if isinstance(report.get("issues"), list) else [],
        }
        changed = True

    # 历史卡片的“待改进”数必须与报告页「问题与建议」展示的是同一份 issues：
    # 旧七库/五级极性的退役规则只保留在 legacyAudit，不再参与公开计数。
    try:
        from backend import engine  # noqa: PLC0415

        canonical_issues = engine._v16_issues(report)
    except Exception:
        canonical_issues = [
            issue for issue in (report.get("issues") or [])
            if isinstance(issue, dict)
            and not re.match(
                r"^(?:share_[a-z_]+|sentiment_share|word_repeat_(?:share|count)|polarity_character|polarity_scene)$",
                str(issue.get("code") or ""),
            )
        ]
    if report.get("issues") != canonical_issues:
        report["issues"] = canonical_issues
        changed = True

    for key in ("score", "verdict", "verdictLabel", "summary"):
        value = public[key]
        if report.get(key) != value:
            report[key] = value
            changed = True
    return changed


def summarize_report(report: Any) -> dict:
    """把完整 Report 压缩为列表页使用的 ReportSummary。"""
    if not isinstance(report, dict):
        report = {}
    title = report.get("projectTitle")
    if not isinstance(title, str) or not title.strip():
        title = report.get("title") if isinstance(report.get("title"), str) else ""
    title = (title or "").strip() or DEFAULT_TITLE

    chapter_label = report.get("chapterLabel")
    if not isinstance(chapter_label, str):
        chapter_label = ""

    created_at = report.get("createdAt")
    if not isinstance(created_at, str):
        created_at = ""

    public = _author_public_scoring(report)
    if public is not None:
        score = public["score"]
        verdict = public["verdict"]
        verdict_label = public["verdictLabel"]
    else:
        score = _normalize_report_score(report.get("score", 0))
        verdict = report.get("verdict")
        if not isinstance(verdict, str) or not verdict:
            verdict = "off_track"
        verdict_label = report.get("verdictLabel")
        if not isinstance(verdict_label, str) or not verdict_label:
            verdict_label = ""

    word_count = _normalize_report_word_count(report.get("wordCount", 0))

    if public is not None:
        try:
            from backend import engine  # noqa: PLC0415

            issue_count = len(engine._v16_issues(report))
        except Exception:
            issue_count = sum(
                1 for issue in (report.get("issues") or [])
                if isinstance(issue, dict)
                and not re.match(
                    r"^(?:share_[a-z_]+|sentiment_share|word_repeat_(?:share|count)|polarity_character|polarity_scene)$",
                    str(issue.get("code") or ""),
                )
            )
    else:
        issues = report.get("issues")
        issue_count = len(issues) if isinstance(issues, list) else 0

    snapshot = report.get("articleSnapshot")
    if not isinstance(snapshot, str):
        snapshot = ""

    return {
        "id": str(report.get("id") or ""),
        "title": title,
        "chapterLabel": chapter_label,
        "createdAt": created_at,
        "score": score,
        "verdict": verdict,
        "verdictLabel": verdict_label,
        "wordCount": word_count,
        "issueCount": issue_count,
        "excerpt": make_excerpt(snapshot),
    }


def make_excerpt(text: str, limit: int = 72) -> str:
    compact = re.sub(r"\s+", " ", text or "").strip()
    if len(compact) <= limit:
        return compact
    return compact[:limit].rstrip() + "…"


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def safe_filename_part(text: str, limit: int = 48) -> str:
    cleaned = _INVALID_FILENAME_CHARS.sub("", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(".")
    cleaned = cleaned[:limit].strip().strip(".")
    return cleaned or DEFAULT_TITLE


def _new_report_id(used: set) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    for _ in range(200):
        candidate = f"rep_{stamp}_{uuid.uuid4().hex[:6]}"
        if candidate not in used:
            used.add(candidate)
            return candidate
    candidate = f"rep_{uuid.uuid4().hex}"
    used.add(candidate)
    return candidate


def _finalize_report(report: Any, project: dict, used_ids: set) -> dict:
    """为引擎报告补齐最小必要字段，并保证 id 唯一。"""
    if not isinstance(report, dict):
        raise StorageError("分析引擎返回了无效的报告数据")
    report = copy.deepcopy(report)
    rid = report.get("id")
    if not isinstance(rid, str) or not rid.strip() or rid in used_ids:
        rid = _new_report_id(used_ids)
    rid = rid.strip()
    used_ids.add(rid)
    report["id"] = rid

    created_at = report.get("createdAt")
    if not isinstance(created_at, str) or not created_at.strip():
        report["createdAt"] = now_iso()

    title = report.get("projectTitle")
    if not isinstance(title, str) or not title.strip():
        report["projectTitle"] = project.get("title") or DEFAULT_TITLE
    if not isinstance(report.get("chapterLabel"), str):
        report["chapterLabel"] = project.get("chapterLabel", "")
    if not isinstance(report.get("articleSnapshot"), str):
        report["articleSnapshot"] = project.get("article", "")
    if not isinstance(report.get("markdown"), str):
        report["markdown"] = ""
    if not isinstance(report.get("aiPrompt"), str):
        report["aiPrompt"] = ""

    # DATA-03：引擎结果落盘前统一做 JSON 安全化（非有限数 → None、溢出整数夹紧），
    # 顶层 score/wordCount 规范为有限整数；这样 _save_state(allow_nan=False) 与导出都不会被脏数据打爆。
    report, _ = _sanitize_loaded_report(report)
    return report


# ---------------------------------------------------------------------------
# 打开文件夹（尽力而为，不阻塞）
# ---------------------------------------------------------------------------


def open_folder(path: Any) -> bool:
    """用系统文件管理器打开目录（尽力而为）；失败不抛异常。"""
    target = str(path)
    try:
        if sys.platform == "win32":
            try:
                os.startfile(target)  # type: ignore[attr-defined]
                return True
            except OSError:
                subprocess.Popen(["explorer.exe", target], close_fds=True)
                return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", target], close_fds=True)
            return True
        subprocess.Popen(["xdg-open", target], close_fds=True)
        return True
    except Exception:  # noqa: BLE001 - 尽力而为
        logger.warning("无法打开目录：%s", target, exc_info=True)
        return False


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


class DataDirLock:
    """按数据目录的跨进程独占锁（非阻塞；进程存活期间持有，退出/崩溃由 OS 自动释放）。

    - Windows：``msvcrt.locking(fd, LK_NBLCK, 1)``（等价独占字节锁）；
    - POSIX：``fcntl.flock(fd, LOCK_EX | LOCK_NB)``。

    锁文件 ``<data_dir>/.zhangfa.lock`` 常驻不删；是否被占用只看内核锁状态，
    因此陈旧锁文件（上次进程崩溃遗留）不会阻塞下一次启动。

    注意：锁只由 ``app.py`` 主入口获取；``Storage`` / ``create_server`` 本身不强制单实例
    （同进程的单元测试会同时打开多个 ``Storage`` 指向同一目录）。
    """

    def __init__(self, data_dir: Any):
        self.data_dir = Path(os.path.expandvars(os.path.expanduser(str(data_dir)))).resolve()
        self.lock_path = self.data_dir / LOCK_NAME
        self._fd: Optional[int] = None

    def acquire(self) -> "DataDirLock":
        if self._fd is not None:
            return self
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        except OSError as exc:
            raise DataDirLockError(f"无法打开数据目录锁文件（{self.lock_path}）：{exc}") from exc
        busy = False
        try:
            try:
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
            except OSError:
                pass
            if sys.platform == "win32":
                import msvcrt  # noqa: PLC0415 - 仅 Windows

                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    if getattr(exc, "errno", None) in (errno.EACCES, errno.EDEADLK, errno.EAGAIN):
                        busy = True
                    raise
            else:
                import fcntl  # noqa: PLC0415 - 仅 POSIX

                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    if getattr(exc, "errno", None) in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                        busy = True
                    raise
        except OSError as exc:
            try:
                os.close(fd)
            except OSError:
                pass
            if busy:
                raise DataDirBusyError(f"该数据目录已被另一个实例使用：{self.data_dir}") from exc
            raise DataDirLockError(f"无法锁定数据目录（{self.lock_path}）：{exc}") from exc
        self._fd = fd
        return self

    def release(self) -> None:
        fd = self._fd
        self._fd = None
        if fd is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt  # noqa: PLC0415

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl  # noqa: PLC0415

                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            logger.warning("释放数据目录锁失败（进程退出后由系统回收）", exc_info=True)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self) -> "DataDirLock":
        return self.acquire()

    def __exit__(self, *exc_info: Any) -> bool:
        self.release()
        return False


class Storage:
    """``<data_dir>/state.json`` 的线程安全读写门面。"""

    def __init__(self, data_dir: Optional[Any] = None):
        if data_dir is None:
            self.data_dir = default_data_dir()
        else:
            self.data_dir = Path(os.path.expandvars(os.path.expanduser(str(data_dir)))).resolve()
        self.state_path = self.data_dir / "state.json"
        self.exports_dir = self.data_dir / "exports"
        self._lock = threading.RLock()
        self._state: Optional[dict] = None
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.exports_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.error("创建数据目录失败（%s）：%s", self.data_dir, exc)
            raise StorageError(f"无法创建数据目录 {self.data_dir}：请检查路径与写入权限") from exc
        self._ensure_loaded()

    # -- 加载 / 初始化 ------------------------------------------------------

    def _ensure_loaded(self) -> None:
        with self._lock:
            if self._state is not None:
                return
            self._state_repaired = False
            self._state_repair_notes = []
            rebuild_backup: Optional[Path] = None

            # DATA-06：先把运行环境（内置词库种子）预热。种子/依赖缺失属于环境错误，
            # 绝不能误判为 state 损坏而去备份/重置用户数据。
            try:
                _seed_version()
            except Exception as exc:  # noqa: BLE001 - 环境错误：明确报错、不动 state
                raise StorageError(
                    "运行环境异常：无法加载内置词库种子，未读取或修改 state.json。"
                    "请检查安装完整性（backend/lexicon_seed.py 是否缺失/损坏）后重试。"
                ) from exc

            def _repair_summary() -> str:
                notes = list(getattr(self, "_state_repair_notes", []) or [])
                return "；".join(notes) if notes else "字段规范化"

            def _unbacked_message(reason: str) -> str:
                return (
                    f"state.json 已损坏（{reason}），但自动备份失败，未修改原文件。"
                    f"原文件：{self.state_path}。恢复步骤：请先手动复制该文件到安全位置并保存现场，"
                    "再修复其中的格式/无效字段，或移走 state.json 后重启（服务会重新初始化演示数据）。"
                )

            if self.state_path.exists():
                try:
                    self._state = self._read_state_file()
                except StateCorruptError as exc:
                    # 结构不可恢复（根节点/版本不对）：必须先成功备份原文件，再重建演示数据
                    backup = self._backup_corrupt_state()
                    if backup is None:
                        raise StorageError(_unbacked_message(str(exc))) from exc
                    rebuild_backup = backup
                    logger.warning(
                        "state.json 结构无法恢复（%s），原文件已备份为 %s；将重新初始化演示数据",
                        exc,
                        backup.name,
                    )
                except StorageError:
                    # 环境 / 种子暂未就绪等非损坏错误：不要备份并重建用户数据
                    raise
                except FileNotFoundError:
                    # 极小概率：exists() 之后文件被外部删除 → 按首次运行初始化
                    self._state = None
                except OSError as exc:
                    # 读取权限等环境问题：不误备份用户数据；给出原文件路径与恢复步骤
                    logger.error("读取 state.json 失败：%s", exc)
                    raise StorageError(
                        f"读取 state.json 失败（原文件未改动）：{self.state_path}。"
                        "恢复步骤：请检查文件读取权限后重试；如文件已损坏，可先手动复制保存现场，"
                        "再移走 state.json 并重启（服务会重新初始化演示数据）。"
                    ) from exc
                except Exception as exc:  # noqa: BLE001 - JSON 语法损坏等 → 备份后重建
                    backup = self._backup_corrupt_state()
                    if backup is None:
                        raise StorageError(_unbacked_message(f"无法解析：{exc}")) from exc
                    rebuild_backup = backup
                    logger.warning(
                        "state.json 无法解析（%s），原文件已备份为 %s；将重新初始化演示数据",
                        exc,
                        backup.name,
                    )
                else:
                    lexicon_migrated = bool(getattr(self, "_lexicon_seed_migrated", False))
                    project_migrated = bool(getattr(self, "_project_migrated", False))
                    repaired = bool(getattr(self, "_state_repaired", False))
                    if repaired:
                        # 字段级语义损坏：必须先成功备份原文件，再写回修复结果（保留未受影响的数据）
                        backup = self._backup_corrupt_state()
                        if backup is None:
                            raise StorageError(_unbacked_message(_repair_summary()))
                        summary = _repair_summary()
                        logger.warning(
                            "state.json 存在损坏字段，已就地修复/隔离并保留未受影响的数据"
                            "（修复摘要：%s）；原文件已备份为 %s；修复结果写回 %s",
                            summary,
                            backup,
                            self.state_path,
                        )
                        try:
                            self._save_state(self._state)
                        except StorageError as save_exc:
                            raise StorageError(
                                f"state.json 已自动修复，但修复结果写回失败（{save_exc}）；"
                                "当前 state.json 仍是原文件（未改动）。"
                                f"原文件备份：{backup}。恢复步骤：复制 {backup} 到安全位置后，"
                                "修复其中的无效字段并替换 state.json，或移走 state.json 后重启"
                                "（服务会重新初始化演示数据）。"
                            ) from save_exc
                    elif lexicon_migrated or project_migrated:
                        self._save_state(self._state)
                    if lexicon_migrated:
                        logger.info(
                            "已将旧版词库迁移到 %s（%s 条），保留原有自拟词条与修改。",
                            DEFAULT_LEXICON_VERSION,
                            len(self._state["lexicon"]),
                        )
                    if project_migrated:
                        logger.info(
                            "已将旧版项目迁移到 v4：逐角色倾向开关/目标已补齐，句式多样性上限已夹紧。"
                        )
                    return
            try:
                self._state = self._seed_state()
            except Exception as exc:  # noqa: BLE001 - 种子/样例异常：给出备份路径与恢复步骤
                if rebuild_backup is not None:
                    raise StorageError(
                        f"重建 state.json 失败（{exc}）；损坏的原文件已备份为 {rebuild_backup}。"
                        "恢复步骤：先排查运行环境（内置词库种子/样例数据）后重启；也可手动修复 "
                        f"{rebuild_backup} 后替换 state.json，或移走 state.json 再重启（服务会重新初始化演示数据）。"
                    ) from exc
                raise
            try:
                self._save_state(self._state)
            except StorageError as exc:
                if rebuild_backup is not None:
                    raise StorageError(
                        f"重建 state.json 失败（{exc}）；损坏的原文件已备份为 {rebuild_backup}。"
                        f"恢复步骤：检查数据目录写入权限后重启；如仍失败，可修复 {rebuild_backup} "
                        "中的问题后替换 state.json，或移走 state.json 再重启（服务会重新初始化演示数据）。"
                    ) from exc
                raise

    def _backup_corrupt_state(self) -> Optional[Path]:
        try:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = self.data_dir / f"state.corrupt-{stamp}.json"
            counter = 2
            while backup.exists():
                backup = self.data_dir / f"state.corrupt-{stamp}-{counter}.json"
                counter += 1
            shutil.copy2(self.state_path, backup)
            return backup
        except OSError as exc:
            logger.error("备份损坏的 state.json 失败（原文件未改动）：%s", exc)
            return None

    def _seed_project(self) -> dict:
        # 延迟导入：engine 模块由另一代理并行实现；同时便于 PyInstaller 静态分析。
        from backend import samples  # noqa: PLC0415

        project = validate_project(samples.default_project())
        project["updatedAt"] = now_iso()
        return project

    def _seed_state(self) -> dict:
        lexicon = _seed_v3_entries()
        return {
            "version": SCHEMA_VERSION,
            "lexiconSeedVersion": _seed_version(),
            "project": self._seed_project(),
            "lexicon": lexicon,
            "reports": [],
            "revision": 0,
        }

    @staticmethod
    def _merge_seed_lexicon(lexicon: list) -> list[dict]:
        """旧版（v1/v2）词库迁移到 v3：映射旧词条 + 用新 seed 替换同词内置词 + 追加全部新 seed 词。

        规则见 ``_migrate_lexicon_to_v3``；对已是 v3 形态的词条同样幂等（保留 builtin 标记与用户词）。
        """
        return _migrate_lexicon_to_v3(lexicon, _seed_v3_entries())

    def _coerce_state(self, raw: Any) -> dict:
        if not isinstance(raw, dict):
            raise StateCorruptError("state.json 根节点不是对象")
        version = raw.get("version", SCHEMA_VERSION)
        if version != SCHEMA_VERSION:
            raise StateCorruptError(f"不支持的 state.json 版本：{version!r}")
        seed_version = _seed_version()
        repaired = False
        notes: list[str] = []
        self._state_repair_notes = notes
        self._state_repaired = False

        # ---- 项目：按字段抢救（DATA-06）；只有完全不是对象时才回退默认项目 ----
        raw_project = raw.get("project")
        self._project_migrated = False
        project: dict
        if not isinstance(raw_project, dict):
            repaired = True
            notes.append("项目数据缺失或不是对象，已回退为默认项目")
            project = self._seed_project()
        else:
            salvage_notes: list[str] = []
            try:
                # v3 → v4 项目迁移（读 state 时；补齐逐角色字段 + 组级总闸启用 + 3/3 夹紧），
                # v4 形态的 state 不会再次迁移（幂等）。
                migrated_project, project_migrated = _migrate_project_to_v4(raw_project)
                # 角色已是 v4 形态、但句式多样性仍是旧语义（maxRepeat >= windowSize）时，
                # validate_project 会夹紧为 windowSize-1；同样把结果落盘（幂等，下次不再改写）。
                diversity_clamped = _sentence_diversity_needs_v4_clamp(raw_project)
                self._project_migrated = project_migrated or diversity_clamped
                project, salvage_notes = _salvage_project(migrated_project)
            except Exception as exc:  # noqa: BLE001 - 迁移失败：按原始字段继续抢救
                salvage_notes = [f"项目迁移失败（{exc}），已按字段抢救"]
                try:
                    project, rescued = _salvage_project(raw_project)
                    salvage_notes.extend(rescued)
                except Exception:  # noqa: BLE001 - 理论不可达：回退默认项目
                    project = self._seed_project()
            if salvage_notes:
                repaired = True
                notes.extend(salvage_notes)

        # ---- 词库：旧版迁移失败回退内置词库；当前版损坏则逐条隔离并保留有效词条 ----
        raw_lexicon = raw.get("lexicon")
        self._lexicon_seed_migrated = False
        lexicon: list[dict] = []

        def _isolate_lexicon(candidates: list) -> list[dict]:
            """逐条隔离坏词条；同 (category, word) 重复时保留先出现者。"""
            valid: list[dict] = []
            seen: set = set()
            for item in candidates:
                if len(valid) >= MAX_LEXICON_ENTRIES:
                    break
                try:
                    one = validate_lexicon([item])[0]
                except Exception:  # noqa: BLE001 - 单条坏词条 → 隔离
                    continue
                pair = (one["category"], one["word"])
                if pair in seen:
                    continue  # 重复词条：保留先出现者
                seen.add(pair)
                valid.append(one)
            return valid

        if not isinstance(raw_lexicon, list):
            repaired = True
            notes.append("词库不是数组，已回退为内置词库")
            logger.warning("state.json 的词库不是数组，已回退为内置词库")
            lexicon = _seed_v3_entries()
            self._lexicon_seed_migrated = True
        else:
            has_legacy_entries = any(
                isinstance(item, dict) and _is_legacy_lexicon_entry(item) for item in raw_lexicon
            )
            marker_version = raw.get("lexiconSeedVersion")
            needs_migration = marker_version != seed_version or has_legacy_entries
            if needs_migration:
                # v1（无 marker）/ v2（2.0.0）/ v3（3.0.0）/ v4（4.0.0）→ 当前 seed 版本（4.1.0）：
                # 迁移一次并由 _ensure_loaded 原子写回。
                # ENG-03：仅当 marker 是旧版本时清退旧内置场景代词/泛方位词；已是当前版本的
                # state（含用户自建同名词条）幂等加载，绝不重复清理。
                try:
                    merged_lexicon = self._merge_seed_lexicon(raw_lexicon)
                    if marker_version != seed_version:
                        merged_lexicon, retired_count = _cleanup_retired_scene_words(merged_lexicon)
                        if retired_count:
                            logger.info(
                                "词库迁移 %s → %s：已清退 %d 条旧版内置场景代词/介词/泛方位词",
                                marker_version,
                                seed_version,
                                retired_count,
                            )
                    merged_lexicon, renamed = _normalize_lexicon_ids(merged_lexicon)
                    if renamed:
                        repaired = True
                        notes.append(
                            f"旧词库有 {renamed} 条重复的词条 id，已按出现顺序重新分配唯一 id（保留全部词条）"
                        )
                    lexicon = validate_lexicon(merged_lexicon)
                    self._lexicon_seed_migrated = True
                except Exception as exc:  # noqa: BLE001 - 旧词库损坏：回退内置词库（原文件已备份）
                    logger.warning("state.json 的旧版词库迁移失败（%s），已回退为内置词库", exc)
                    notes.append(f"旧版词库迁移失败（{exc}），已回退为内置词库")
                    lexicon = _seed_v3_entries()
                    self._lexicon_seed_migrated = True
                    repaired = True
            else:
                normalized_lexicon, renamed = _normalize_lexicon_ids(raw_lexicon)
                if renamed:
                    repaired = True
                    notes.append(
                        f"词库有 {renamed} 条重复的词条 id，已按出现顺序重新分配唯一 id（保留全部词条）"
                    )
                try:
                    lexicon = validate_lexicon(normalized_lexicon)
                except Exception as exc:  # noqa: BLE001 - 逐条隔离坏词条，保留有效词条
                    logger.warning("state.json 的词库存在无效词条（%s），将逐条隔离并保留有效词条", exc)
                    repaired = True
                    lexicon = _isolate_lexicon(normalized_lexicon)
                    notes.append(
                        f"词库存在无效词条（{exc}），已逐条隔离并保留 {len(lexicon)} 条有效词条"
                    )

        # ---- 报告：非数组/坏条目隔离；每条做数值与 JSON 安全化 ----
        raw_reports = raw.get("reports")
        if not isinstance(raw_reports, list):
            repaired = True
            notes.append("报告列表不是数组，已忽略")
            raw_reports = []
        reports: list[dict] = []
        seen_ids: set = set()
        dropped_reports = 0
        repaired_reports = 0
        for item in raw_reports:
            if not isinstance(item, dict):
                repaired = True
                dropped_reports += 1
                continue
            rid = item.get("id")
            if not isinstance(rid, str) or not rid.strip() or rid in seen_ids:
                repaired = True
                dropped_reports += 1
                continue
            seen_ids.add(rid)
            try:
                clean, item_repaired = _sanitize_loaded_report(item)
            except Exception:  # noqa: BLE001 - 单条坏报告 → 隔离
                repaired = True
                dropped_reports += 1
                continue
            if item_repaired:
                repaired = True
                repaired_reports += 1
            reports.append(clean)
        if dropped_reports:
            notes.append(f"报告列表中有 {dropped_reports} 条无效/重复条目已隔离（保留 {len(reports)} 条）")
        if repaired_reports:
            notes.append(f"有 {repaired_reports} 条报告的无效数值/字段已规范化")

        # ---- revision：旧 state 缺失默认 0（不视为损坏、不备份）；类型非法 → 0 ----
        raw_revision = raw.get("revision", 0)
        revision = 0
        if isinstance(raw_revision, bool) or not isinstance(raw_revision, int) or raw_revision < 0:
            repaired = True
            notes.append("revision 字段非法，已重置为 0")
        else:
            revision = raw_revision

        self._state_repaired = repaired
        if repaired:
            logger.warning(
                "state.json 存在损坏字段，已修复/隔离（修复摘要：%s；原文件将备份为 state.corrupt-*）",
                "；".join(notes) or "字段规范化",
            )
        return {
            "version": SCHEMA_VERSION,
            "lexiconSeedVersion": seed_version,
            "project": project,
            "lexicon": lexicon,
            "reports": reports[:MAX_REPORTS],
            "revision": revision,
        }

    def _read_state_file(self) -> dict:
        with open(self.state_path, "r", encoding="utf-8-sig") as fh:
            raw = json.load(fh)
        return self._coerce_state(raw)

    def _write_state_temp(self, state: dict) -> str:
        """序列化并写到同目录临时文件（fsync 完成）；尚未替换 state.json。

        DATA-04：把最重的 JSON 序列化、写盘与 fsync 放到调用方锁外执行，提交时只需
        短暂持锁做 revision 复核 + ``os.replace``。成功时返回临时文件路径，调用方
        必须随后调用 :meth:`_publish_state_temp`，或自行清理该文件。
        """
        try:
            payload = json.dumps(state, ensure_ascii=False, indent=2, default=_json_default, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise StorageError("保存数据失败：状态包含无法序列化的数据") from exc
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.error("创建数据目录失败（%s）：%s", self.data_dir, exc)
            raise StorageError(f"无法写入数据目录 {self.data_dir}：请检查路径与写入权限") from exc
        tmp_name: Optional[str] = None
        try:
            fd, tmp_name = tempfile.mkstemp(prefix="state.json.", suffix=".tmp", dir=str(self.data_dir))
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
                fh.write("\n")
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
        except OSError as exc:
            logger.error("写入 state.json 失败：%s", exc)
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
            raise StorageError("保存数据失败：无法写入 state.json，请检查磁盘空间与写入权限（原文件未改动）") from exc
        return tmp_name

    def _publish_state_temp(self, tmp_name: str) -> None:
        """把已写好的临时文件原子替换为 state.json（调用方负责 revision 复核/清理）。"""
        try:
            os.replace(tmp_name, self.state_path)
        except OSError as exc:
            logger.error("写入 state.json 失败：%s", exc)
            raise StorageError("保存数据失败：无法写入 state.json，请检查磁盘空间与写入权限（原文件未改动）") from exc

    @staticmethod
    def _discard_state_temp(tmp_name: Optional[str]) -> None:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    def _save_state(self, state: dict) -> None:
        """原子写：同目录临时文件 → fsync → os.replace；严格 JSON（allow_nan=False）。"""
        tmp_name = self._write_state_temp(state)
        try:
            self._publish_state_temp(tmp_name)
        except StorageError:
            self._discard_state_temp(tmp_name)
            raise

    # -- 读取 ----------------------------------------------------------------

    def _snapshot(self) -> dict:
        """整库深拷贝快照（兼容旧调用；普通读路径已改为只复制返回值，避免锁内 O(state) 深拷贝）。"""
        with self._lock:
            self._ensure_loaded()
            return copy.deepcopy(self._state)  # type: ignore[arg-type]

    def _summaries(self, reports: Iterable[dict]) -> list[dict]:
        return [summarize_report(item) for item in reports if isinstance(item, dict)]

    def bootstrap(self) -> dict:
        # DATA-04：锁内只抓不可变引用，深拷贝与摘要计算放到锁外；状态写入采用整库替换，
        # 因此这里取到的旧引用在锁释放后仍是稳定快照。
        with self._lock:
            self._ensure_loaded()
            state = self._state or {}
            project = state["project"]
            lexicon = state["lexicon"]
            reports = state["reports"]
            revision = int(state.get("revision", 0))
        from backend import facets  # noqa: PLC0415 - 延迟导入，避免导入期循环依赖

        # 多维标签目录与旧 lexicon 并行返回：旧字段原样保留，前端按稳定 id 关联。
        facet_catalog = facets.build_catalog(lexicon)
        return {
            "project": copy.deepcopy(project),
            "lexicon": copy.deepcopy(lexicon),
            "reports": self._summaries(reports),
            "revision": revision,
            "facets": facet_catalog,
            "meta": {
                "dataDir": str(self.data_dir),
                "lexiconCount": len(lexicon),
                "reportCount": len(reports),
                "version": APP_VERSION,
                "engineVersion": _engine_version(),
            },
        }

    def get_project(self) -> dict:
        with self._lock:
            self._ensure_loaded()
            project = self._state["project"]  # type: ignore[index]
        return copy.deepcopy(project)

    def get_lexicon(self) -> list:
        with self._lock:
            self._ensure_loaded()
            lexicon = self._state["lexicon"]  # type: ignore[index]
        return copy.deepcopy(lexicon)

    def list_reports(self) -> list[dict]:
        with self._lock:
            self._ensure_loaded()
            reports = list(self._state["reports"])  # type: ignore[index]
        return self._summaries(reports)

    def get_report(self, report_id: Any) -> dict:
        rid = normalize_report_id(report_id)
        found: Optional[dict] = None
        with self._lock:
            self._ensure_loaded()
            for report in self._state["reports"]:  # type: ignore[index]
                if isinstance(report, dict) and str(report.get("id")) == rid:
                    found = report
                    break
        if found is not None:
            return copy.deepcopy(found)
        raise NotFoundError("未找到该审校报告，可能已被删除")

    # -- 写入 ----------------------------------------------------------------

    def _current_revision_locked(self) -> int:
        self._ensure_loaded()
        state = self._state or {}
        revision = state.get("revision", 0)
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            return 0
        return revision

    def revision(self) -> int:
        """当前 state revision（只读；用于 If-Match 缺失/格式非法时回传当前值）。"""
        with self._lock:
            return self._current_revision_locked()

    def _require_revision_locked(self, expected: Any) -> int:
        """锁内校验 expected revision；不符/缺失/非法分别抛 409/428/400（含当前值）。"""
        current = self._current_revision_locked()
        if expected is None:
            raise RevisionRequiredError("缺少 If-Match 请求头：请先读取当前 revision 后重试", revision=current)
        if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
            raise RevisionInvalidError('If-Match 头必须为当前 revision 整数（如 3 或 "3"）', revision=current)
        if expected != current:
            raise RevisionConflictError(
                f"数据已被其他操作更新（当前 revision 为 {current}，请求基于 {expected}），请刷新后重试",
                revision=current,
            )
        return current

    def assert_revision(self, expected: Any) -> int:
        """校验 If-Match 是否等于当前 revision；不符即抛 409（无任何副作用）。"""
        with self._lock:
            return self._require_revision_locked(expected)

    def _commit(self, new_state: dict, *, expected_revision: Any) -> int:
        """先校验 revision、再落盘、成功后才替换内存状态（失败时磁盘与内存都保持旧值）。

        返回提交后的新 revision（旧值 + 1）。
        """
        current = self._require_revision_locked(expected_revision)
        new_revision = current + 1
        new_state["revision"] = new_revision
        self._save_state(new_state)
        self._state = new_state
        return new_revision

    def set_project(self, payload: Any, *, expected_revision: Any = None) -> tuple[dict, int]:
        project = validate_project(payload)
        with self._lock:
            self._ensure_loaded()
            new_state = copy.deepcopy(self._state)  # type: ignore[arg-type]
            project["updatedAt"] = now_iso()
            new_state["project"] = project
            new_revision = self._commit(new_state, expected_revision=expected_revision)
            return copy.deepcopy(project), new_revision

    def set_lexicon(self, entries: Any, *, expected_revision: Any = None) -> tuple[list[dict], int]:
        lexicon = validate_lexicon(entries)
        with self._lock:
            self._ensure_loaded()
            new_state = copy.deepcopy(self._state)  # type: ignore[arg-type]
            new_state["lexicon"] = lexicon
            new_revision = self._commit(new_state, expected_revision=expected_revision)
            return copy.deepcopy(lexicon), new_revision

    def reset_lexicon(self, *, expected_revision: Any = None) -> tuple[list[dict], int]:
        lexicon = _seed_v3_entries()
        with self._lock:
            self._ensure_loaded()
            new_state = copy.deepcopy(self._state)  # type: ignore[arg-type]
            new_state["lexicon"] = lexicon
            new_state["lexiconSeedVersion"] = _seed_version()
            new_revision = self._commit(new_state, expected_revision=expected_revision)
            return copy.deepcopy(lexicon), new_revision

    def reset_demo(self, *, expected_revision: Any = None) -> tuple[dict, int]:
        from backend import samples  # noqa: PLC0415

        project = validate_project(samples.default_project())
        with self._lock:
            self._ensure_loaded()
            new_state = copy.deepcopy(self._state)  # type: ignore[arg-type]
            project["updatedAt"] = now_iso()
            new_state["project"] = project
            new_revision = self._commit(new_state, expected_revision=expected_revision)
            return copy.deepcopy(project), new_revision

    def check(self, payload: Any, *, expected_revision: Any = None) -> tuple[dict, dict, list[dict], int]:
        """保存项目 → 用已存词库调用引擎分析 → 生成报告入历史（事务式一次落盘）。

        DATA-04：长文分析（``engine.analyze``）、报告规范化、摘要计算、state 序列化与写临时文件
        全部在锁外执行；锁内只做 revision 校验/取词库快照，以及提交时的「复核 revision →
        os.replace → 替换内存引用」。期间有写入时提交阶段复核失败 → 409，丢弃临时文件，
        不提交旧结果。任何异常都不会留下半提交 state。

        返回 ``(report, project, reports_summaries, new_revision)``。
        """
        project = validate_project(payload)
        if not project["article"].strip():
            raise ValidationError("文章内容为空")

        from backend import engine  # noqa: PLC0415

        # 阶段 1（短锁）：校验 revision + 取词库快照；随后立即释放锁，供 GET / 其他请求并发。
        with self._lock:
            self._ensure_loaded()
            self._require_revision_locked(expected_revision)
            lexicon_snapshot = copy.deepcopy(self._state["lexicon"])  # type: ignore[index]

        # 阶段 2（无锁）：长文计算可以耗时数秒，不得阻塞并发读。
        try:
            report = engine.analyze(copy.deepcopy(project), lexicon_snapshot)
        except ValueError as exc:
            raise ValidationError(str(exc) or "文章内容为空") from exc

        # 阶段 3a（短锁）：再次校验 revision，只抓取不可变读快照与已用报告 id。
        # 不在这里做任何 O(整库) 的深拷贝/序列化——这些全部移到锁外。
        with self._lock:
            self._ensure_loaded()
            self._require_revision_locked(expected_revision)
            base_state = self._state
            assert base_state is not None
            revision = int(base_state.get("revision", 0))
            used_ids = {
                str(item.get("id"))
                for item in base_state["reports"]
                if isinstance(item, dict) and item.get("id")
            }

        # 阶段 3b（无锁）：规范化报告、生成摘要、构建写时复制的新 state。
        # 旧 state 永不原地修改（所有写入都是整库替换），因此这里共享旧报告引用是安全的。
        now = now_iso()
        project["updatedAt"] = now
        try:
            report = _finalize_report(report, project, used_ids)
        except (TypeError, ValueError, OverflowError) as exc:
            logger.error("分析结果规范化失败：%s", exc)
            raise StorageError("分析结果无效，未保存：报告内容不完整或含非法数值") from exc
        new_state = dict(base_state)
        new_state["project"] = project
        new_state["reports"] = ([report] + list(base_state["reports"]))[:MAX_REPORTS]
        new_state["revision"] = revision + 1
        # 先完成全部摘要计算（可能因脏数据失败），成功后才写盘；避免半提交或“已落盘却 500”。
        summaries = self._summaries(new_state["reports"])

        # 阶段 3c（无锁）：序列化 + 写同目录临时文件（含 fsync）——最重的部分不持锁。
        tmp_name: Optional[str] = self._write_state_temp(new_state)
        try:
            # 阶段 3d（极短锁）：revision 未变才原子替换并发布内存状态；否则丢弃临时文件。
            with self._lock:
                self._require_revision_locked(expected_revision)
                self._publish_state_temp(tmp_name)
                tmp_name = None
                self._state = new_state
                new_revision = revision + 1
        finally:
            self._discard_state_temp(tmp_name)
        return (
            copy.deepcopy(report),
            copy.deepcopy(project),
            summaries,
            new_revision,
        )

    def delete_report(self, report_id: Any, *, expected_revision: Any = None) -> tuple[list[dict], int]:
        rid = normalize_report_id(report_id)
        with self._lock:
            self._ensure_loaded()
            new_state = copy.deepcopy(self._state)  # type: ignore[arg-type]
            reports = [item for item in new_state["reports"] if str(item.get("id")) != rid]
            if len(reports) == len(new_state["reports"]):
                raise NotFoundError("未找到该审校报告，可能已被删除")
            new_state["reports"] = reports
            summaries = self._summaries(reports)
            new_revision = self._commit(new_state, expected_revision=expected_revision)
            return summaries, new_revision

    def delete_reports(self, payload: Any, *, expected_revision: Any = None) -> tuple[dict, int]:
        """批量删除审校报告（POST /api/reports/bulk-delete）。

        body ``{"ids": [...]}``：1–100 个非空字符串，去重；未知 id 忽略；空数组 / 类型错 → 422。
        所有命中项一次原子落盘；返回 ``{"deleted", "deletedIds", "reports"}``（剩余 summary 列表）。
        """
        if not isinstance(payload, dict):
            raise ProjectFieldError('请求体必须为 JSON 对象，形如 {"ids": [...]}')
        if "ids" not in payload:
            raise ProjectFieldError("缺少 ids 字段（应为 1–100 个报告 id 的非空数组）")
        raw_ids = payload.get("ids")
        if not isinstance(raw_ids, list):
            raise ProjectFieldError("ids 必须为数组")
        if not raw_ids:
            raise ProjectFieldError("ids 不能为空，至少提供 1 个报告 id")
        if len(raw_ids) > MAX_BULK_DELETE:
            raise ProjectFieldError(f"一次最多删除 {MAX_BULK_DELETE} 条报告")

        ids: list[str] = []
        seen: set = set()
        for index, item in enumerate(raw_ids):
            if not isinstance(item, str) or not item.strip():
                raise ProjectFieldError(f"ids 第 {index + 1} 项必须为非空字符串")
            rid = item.strip()
            if rid not in seen:
                seen.add(rid)
                ids.append(rid)

        with self._lock:
            self._ensure_loaded()
            current = self._require_revision_locked(expected_revision)
            new_state = copy.deepcopy(self._state)  # type: ignore[arg-type]
            wanted = set(ids)
            kept: list[dict] = []
            deleted_ids: list[str] = []
            for item in new_state["reports"]:
                rid = str(item.get("id")) if isinstance(item, dict) else ""
                if rid in wanted:
                    deleted_ids.append(rid)
                else:
                    kept.append(item)
            new_revision = current
            if deleted_ids:
                new_state["reports"] = kept
                new_revision = self._commit(new_state, expected_revision=expected_revision)
            result = {
                "deleted": len(deleted_ids),
                "deletedIds": deleted_ids,
                "reports": self._summaries(kept),
            }
            return result, new_revision

    # -- 导出 ----------------------------------------------------------------

    def export_report(self, report_id: Any, fmt: Any = "md") -> dict:
        rid = normalize_report_id(report_id)
        if fmt is None or fmt == "":
            fmt = "md"
        if not isinstance(fmt, str):
            raise ValidationError("导出格式仅支持 md 或 json")
        fmt = fmt.strip().lower()
        if fmt == "markdown":
            fmt = "md"
        if fmt not in ("md", "json"):
            raise ValidationError("导出格式仅支持 md 或 json")

        with self._lock:
            self._ensure_loaded()
            report = None
            for item in self._state["reports"]:  # type: ignore[index]
                if isinstance(item, dict) and str(item.get("id")) == rid:
                    report = item
                    break
            if report is None:
                raise NotFoundError("未找到该审校报告，可能已被删除")
            report = copy.deepcopy(report)

            if fmt == "md":
                markdown = report.get("markdown")
                if not isinstance(markdown, str) or not markdown.strip():
                    from backend import engine  # noqa: PLC0415

                    markdown = engine.build_markdown(report)
                content = markdown if markdown.endswith("\n") else markdown + "\n"
            else:
                # DATA-03：导出必须是严格 JSON（不允许 Infinity / NaN），也不得因脏数据 500。
                try:
                    content = json.dumps(_json_safe(report), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                except (TypeError, ValueError) as exc:
                    raise StorageError("报告包含无法导出的数据，请重新审校后再导出") from exc

            try:
                self.exports_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.error("创建导出目录失败：%s", exc)
                raise StorageError("无法创建导出目录：请检查数据目录写入权限") from exc

            title = report.get("projectTitle")
            if not isinstance(title, str) or not title.strip():
                title = report.get("title") if isinstance(report.get("title"), str) else ""
            safe_title = safe_filename_part(title or DEFAULT_TITLE)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            base = f"章法审校报告_{safe_title}_{stamp}"
            suffix = f".{fmt}"

            path = self.exports_dir / (base + suffix)
            counter = 2
            while path.exists():
                path = self.exports_dir / f"{base}_{counter}{suffix}"
                counter += 1

            try:
                with open(path, "x", encoding="utf-8", newline="\n") as fh:
                    fh.write(content)
            except OSError as exc:
                logger.error("写入导出文件失败：%s", exc)
                raise StorageError("写入导出文件失败：请检查磁盘空间与写入权限") from exc
            return {"path": str(path), "filename": path.name}


def normalize_report_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("缺少报告 ID（reportId）")
    rid = value.strip()
    if len(rid) > 200:
        raise ValidationError("报告 ID 不合法")
    if "/" in rid or "\\" in rid or "\x00" in rid:
        raise NotFoundError("未找到该审校报告，可能已被删除")
    return rid


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    raise TypeError(f"无法序列化的类型：{type(value).__name__}")


def _engine_version() -> str:
    """当前评分引擎版本（bootstrap ``meta.engineVersion``，供前端识别旧规则报告）。"""
    from backend import engine  # noqa: PLC0415 - 延迟导入，避免与 engine 的循环依赖

    return str(getattr(engine, "ENGINE_VERSION", ""))
