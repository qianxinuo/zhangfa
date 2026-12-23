"""受控词表的数据治理：新增细分标签、启停标签，并写入追加式变更历史。

词表本体在 ``taxonomy_registry.json``；本模块不定义任何标签集合，仅复用
``taxonomy.validate_registry_document`` 校验维度、轴、稳定 code 与父子约束。
新增标签只改数据，不修改源码或枚举；应用重启后由 taxonomy 加载并随目录 / 筛选生效。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import taxonomy

DEFAULT_PATH = taxonomy.TAXONOMY_REGISTRY_PATH
_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


class TaxonomyAdminError(ValueError):
    """治理命令的输入不合法或违反受控词表约束。"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _require_text(label: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TaxonomyAdminError(f"{label} 必须是非空文本")
    return value.strip()


def _bump_patch(version: str) -> str:
    parts = version.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise TaxonomyAdminError(f"词表 version 必须是 x.y.z：{version!r}")
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"


def _load_raw(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    taxonomy.validate_registry_document(document)
    return document


def _find_value(document: dict[str, Any], dimension: str, code: str) -> tuple[dict[str, Any], dict[str, Any]]:
    for dim in document["dimensions"]:
        if dim["key"] == dimension:
            for value in dim["values"]:
                if value["code"] == code:
                    return dim, value
            raise TaxonomyAdminError(f"{dimension} 中没有标签 {code}")
    raise TaxonomyAdminError(f"没有维度 {dimension}")


def _append_history(document: dict[str, Any], *, action: str, version: str, actor: str, reason: str) -> None:
    history = document.setdefault("history", [])
    history.append({
        "revision": len(history) + 1, "version": version, "action": action,
        "at": _now(), "actor": actor, "reason": reason,
    })


def _write_atomic(path: Path, document: dict[str, Any]) -> None:
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def add_tag(
    path: str | Path | None = None, *, dimension: str, code: str, label: str,
    axis: str, parent_id: str | None = None, definition: str, includes: str,
    excludes: str, actor: str, reason: str,
) -> dict[str, Any]:
    """在受控词表中新增一个标签；整表校验通过后原子写盘并返回更新后的词表。"""
    target = Path(path) if path is not None else DEFAULT_PATH
    document = _load_raw(target)
    if not isinstance(code, str) or not _CODE_RE.fullmatch(code):
        raise TaxonomyAdminError("code 必须为小写字母开头的 2–48 位小写字母/数字/下划线")
    label = _require_text("label", label)
    definition = _require_text("definition", definition)
    includes = _require_text("includes", includes)
    excludes = _require_text("excludes", excludes)
    actor = _require_text("actor", actor)
    reason = _require_text("reason", reason)
    if any(v["code"] == code for dim in document["dimensions"] for v in dim["values"]):
        raise TaxonomyAdminError(f"受控 code 已存在：{code}")
    dim = next((item for item in document["dimensions"] if item["key"] == dimension), None)
    if dim is None:
        raise TaxonomyAdminError(f"没有维度 {dimension}")
    if axis not in {a["id"] for a in dim["axes"]}:
        raise TaxonomyAdminError(f"{dimension} 没有轴 {axis}")
    if parent_id is not None:
        allowed = next(item for item in document["dimensions"] if item["key"] == ("domains" if dimension == "domainSubdomains" else dimension))
        if parent_id not in {v["code"] for v in allowed["values"]}:
            raise TaxonomyAdminError(f"{dimension} 的父级 {parent_id} 不存在")
        if dimension == "domainSubdomains" and parent_id not in ("nature", "society", "mind", "supernatural"):
            raise TaxonomyAdminError("domainSubdomains 的父级必须是一级主领域")
    new_version = _bump_patch(document["version"])
    axis_label = next(a["label"] for a in dim["axes"] if a["id"] == axis)
    dim["values"].append({
        "code": code, "label": label, "axis": axis, "axisLabel": axis_label, "parentId": parent_id,
        "definition": definition, "includes": includes, "excludes": excludes,
        "active": True, "version": new_version,
    })
    dim["version"] = new_version
    document["version"] = new_version
    document["updatedAt"] = _now()
    _append_history(document, action="add-tag", version=new_version, actor=actor, reason=reason)
    taxonomy.validate_registry_document(document)
    _write_atomic(target, document)
    return document


def set_active(
    path: str | Path | None, *, dimension: str, code: str, active: bool,
    actor: str, reason: str,
) -> dict[str, Any]:
    """启用／停用已有标签；不允许把某维度某一轴停到没有可用标签。"""
    target = Path(path) if path is not None else DEFAULT_PATH
    document = _load_raw(target)
    actor = _require_text("actor", actor)
    reason = _require_text("reason", reason)
    dim, value = _find_value(document, dimension, code)
    if value["active"] == bool(active):
        raise TaxonomyAdminError(f"{dimension}/{code} 已是 active={bool(active)}")
    if not active:
        same_axis = [v for v in dim["values"] if v["axis"] == value["axis"] and v["active"] and v["code"] != code]
        if not same_axis:
            raise TaxonomyAdminError(f"不能停用 {dimension}/{axis} 轴上最后一个可用标签")
    new_version = _bump_patch(document["version"])
    value["active"] = bool(active)
    value["version"] = new_version
    dim["version"] = new_version
    document["version"] = new_version
    document["updatedAt"] = _now()
    _append_history(document, action=("activate-tag" if active else "deactivate-tag"), version=new_version, actor=actor, reason=reason)
    taxonomy.validate_registry_document(document)
    _write_atomic(target, document)
    return document
