"""章法 · 七维文学描写标签本体（v2.0.0，随应用 v1.6.0 发布）。

受控词表存于同目录的 ``taxonomy_registry.json``，本模块只负责加载、校验和
查询；新增／停用细分标签、调整定义应修改数据并经治理命令留痕，不改本文件。

七个词条维度：词性、描写对象、客观领域、领域细分、意象功能、美学基调、
数值极性。短语结构 / 语境候选是报告层的另两项辅助分析，不属于七维。
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

_REGISTRY_SCHEMA_VERSION = "1.0.0"
_DEFAULT_REGISTRY_PATH = Path(__file__).resolve().with_name("taxonomy_registry.json")
_REGISTRY_PATH = Path(os.environ["ZHANGFA_TAXONOMY_REGISTRY"]).resolve() if os.environ.get("ZHANGFA_TAXONOMY_REGISTRY") else _DEFAULT_REGISTRY_PATH
_DIMENSION_SCHEMA = (
    "pos", "descriptionObjects", "domains", "domainSubdomains",
    "imageryFunctions", "aestheticTones", "polarityValue",
)

REVIEW_BATCH = "v16-review-2026-12-23"
REVIEW_METHOD = (
    "v1.6 七维本体迁移与逐批复核：旧分类只作检索线索；"
    "reviewed=有逐词复核记录的编辑标注，provisional=机器迁移初标（medium，待人工终审），"
    "context_dependent=语境依赖，not_applicable=该词不适用相关语义维度，unrated=未标定极性"
)
ANNOTATION_STATUSES = ("reviewed", "provisional", "context_dependent", "not_applicable", "unrated")


class TaxonomyRegistryError(ValueError):
    """受控词表数据不符合结构或父子关系约束。"""


def validate_registry_document(document: Any) -> None:
    """校验一份受控词表；只抛异常、不改入参。供加载器与治理命令共用。"""
    if not isinstance(document, dict):
        raise TaxonomyRegistryError("taxonomy registry 根节点必须是对象")
    if document.get("registrySchemaVersion") != _REGISTRY_SCHEMA_VERSION:
        raise TaxonomyRegistryError("taxonomy registry schemaVersion 不受支持")
    if not isinstance(document.get("version"), str) or not document["version"].strip():
        raise TaxonomyRegistryError("taxonomy registry 缺少 version")
    dims = document.get("dimensions")
    if not isinstance(dims, list) or len(dims) != len(_DIMENSION_SCHEMA):
        raise TaxonomyRegistryError("dimensions 必须恰好包含七个维度")
    if tuple(d.get("key") for d in dims if isinstance(d, dict)) != _DIMENSION_SCHEMA:
        raise TaxonomyRegistryError("dimensions 顺序或稳定键不符七维 schema")
    all_codes: set[str] = set()
    value_maps: dict[str, set[str]] = {}
    for dim in dims:
        key = dim["key"]
        if not isinstance(dim.get("label"), str) or not dim["label"].strip():
            raise TaxonomyRegistryError(f"{key}: 缺少维度显示名")
        if not isinstance(dim.get("description"), str) or not dim["description"].strip():
            raise TaxonomyRegistryError(f"{key}: 缺少维度定义")
        if dim.get("kind") not in ("multi", "polarity"):
            raise TaxonomyRegistryError(f"{key}: kind 必须是 multi 或 polarity")
        if not isinstance(dim.get("allowsNull"), bool) or not isinstance(dim.get("cascade"), bool):
            raise TaxonomyRegistryError(f"{key}: allowsNull/cascade 必须是布尔值")
        axes = dim.get("axes")
        values = dim.get("values")
        if not isinstance(axes, list) or not axes or not isinstance(values, list) or not values:
            raise TaxonomyRegistryError(f"{key}: axes 与 values 必须是非空数组")
        axis_ids: set[str] = set()
        for axis in axes:
            if not isinstance(axis, dict) or not isinstance(axis.get("id"), str) or not axis["id"]:
                raise TaxonomyRegistryError(f"{key}: 非法 axis")
            if not isinstance(axis.get("label"), str) or not axis["label"].strip():
                raise TaxonomyRegistryError(f"{key}: axis 缺少显示名")
            if axis.get("order") is None or isinstance(axis["order"], bool) or not isinstance(axis["order"], int):
                raise TaxonomyRegistryError(f"{key}: axis.order 必须是整数")
            if axis["id"] in axis_ids:
                raise TaxonomyRegistryError(f"{key}: axis 重复 {axis['id']}")
            axis_ids.add(axis["id"])
        codes: set[str] = set()
        for value in values:
            if not isinstance(value, dict):
                raise TaxonomyRegistryError(f"{key}: value 必须是对象")
            code = value.get("code")
            if not isinstance(code, str) or not code:
                raise TaxonomyRegistryError(f"{key}: value 缺少 code")
            if code in all_codes or code in codes:
                raise TaxonomyRegistryError(f"受控 code 重复: {code}")
            if value.get("axis") not in axis_ids:
                raise TaxonomyRegistryError(f"{key}/{code}: axis 不存在")
            for field in ("label", "definition", "includes", "excludes", "version"):
                if not isinstance(value.get(field), str) or not value[field].strip():
                    raise TaxonomyRegistryError(f"{key}/{code}: 缺少 {field}")
            if not isinstance(value.get("active"), bool):
                raise TaxonomyRegistryError(f"{key}/{code}: active 必须是布尔值")
            parent = value.get("parentId")
            if parent is not None and (not isinstance(parent, str) or not parent):
                raise TaxonomyRegistryError(f"{key}/{code}: parentId 必须是非空字符串或 null")
            codes.add(code)
            all_codes.add(code)
        value_maps[key] = codes
    for dim in dims:
        key = dim["key"]
        for value in dim["values"]:
            parent = value.get("parentId")
            if parent is None:
                continue
            allowed = value_maps["domains"] if key == "domainSubdomains" else value_maps[key]
            if parent not in allowed:
                raise TaxonomyRegistryError(f"{key}/{value['code']}: 未知父级 {parent}")
            if key == "domainSubdomains" and parent not in ("nature", "society", "mind", "supernatural"):
                raise TaxonomyRegistryError(f"domainSubdomains/{value['code']}: 二级必须绑定一级主领域")


def _read_registry(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TaxonomyRegistryError(f"无法读取 taxonomy registry {path}: {exc}") from exc
    try:
        validate_registry_document(document)
    except TaxonomyRegistryError as exc:
        raise TaxonomyRegistryError(f"{path}: {exc}") from exc
    return document


_REGISTRY = _read_registry(_REGISTRY_PATH)
TAXONOMY_VERSION: str = _REGISTRY["version"]
_DIMENSIONS: list[dict[str, Any]] = _REGISTRY["dimensions"]
DIMENSION_KEYS = tuple(d["key"] for d in _DIMENSIONS)
DIMENSION_LABELS = {d["key"]: d["label"] for d in _DIMENSIONS}
_DIMENSION_DESCRIPTIONS = {d["key"]: d["description"] for d in _DIMENSIONS}
_DIMENSION_KINDS = {d["key"]: d["kind"] for d in _DIMENSIONS}
_DIMENSION_ALLOWS_NULL = {d["key"]: d["allowsNull"] for d in _DIMENSIONS}
_DIMENSION_CASCADE = {d["key"]: d["cascade"] for d in _DIMENSIONS}
_AXES = {d["key"]: d["axes"] for d in _DIMENSIONS}
AXIS_LABELS = {key: {a["id"]: a["label"] for a in axes} for key, axes in _AXES.items()}
AXIS_ORDER = {key: tuple(sorted(axes, key=lambda a: a["order"])) for key, axes in _AXES.items()}
AXIS_ORDER = {key: tuple(a["id"] for a in axes) for key, axes in AXIS_ORDER.items()}
PHRASE_VALUES = tuple(dict(v) for v in _REGISTRY.get("phraseValues", []))

_RAW: dict[str, tuple[tuple[str, str, str, str | None, str, str, str], ...]] = {}
_ACTIVE: dict[str, dict[str, bool]] = {}
_VERSIONS: dict[str, dict[str, str]] = {}
for _dim in _DIMENSIONS:
    _key = _dim["key"]
    _RAW[_key] = tuple(
        (v["code"], v["label"], v["axis"], v["parentId"], v["definition"], v["includes"], v["excludes"])
        for v in _dim["values"]
    )
    _ACTIVE[_key] = {v["code"]: v["active"] for v in _dim["values"]}
    _VERSIONS[_key] = {v["code"]: v["version"] for v in _dim["values"]}

# 数值极性：主标量（-3..+3 或 None）+ 并列的复合 / 反转 / 唤醒标签。
POLARITY_VALUE_CODES = ("n3", "n2", "n1", "p0", "p1", "p2", "p3")
POLARITY_CODE_VALUE = {"n3": -3, "n2": -2, "n1": -1, "p0": 0, "p1": 1, "p2": 2, "p3": 3}
POLARITY_VALUE_LABEL = {"n3": "极度负面", "n2": "强烈负面", "n1": "轻微负面", "p0": "绝对中性", "p1": "轻微正面", "p2": "强烈正面", "p3": "极度正面"}

_RAW_VALUES: dict[str, dict[str, tuple]] = {
    dim: {row[0]: row for row in rows} for dim, rows in _RAW.items()
}


def _public_row(dim: str, row: tuple) -> dict[str, Any]:
    code, label, axis, parent, definition, includes, excludes = row
    return {
        "code": code, "label": label, "axis": axis, "axisLabel": AXIS_LABELS[dim][axis],
        "parentId": parent, "definition": definition, "includes": includes, "excludes": excludes,
        "active": _ACTIVE[dim][code], "version": _VERSIONS[dim][code],
    }


def dimension_defs() -> list[dict[str, Any]]:
    """七维定义（含轴与每个标签的治理元数据），作为新副本返回。"""
    result: list[dict[str, Any]] = []
    for dim in _DIMENSIONS:
        key = dim["key"]
        rows = _RAW[key]
        values = [_public_row(key, row) for row in rows]
        axes = [{"id": a["id"], "label": a["label"], "order": a["order"]} for a in _AXES[key]]
        order = {row[0]: index for index, row in enumerate(rows)}
        result.append({
            "key": key, "label": dim["label"], "kind": _DIMENSION_KINDS[key],
            "scope": dim.get("scope", "word"), "version": dim["version"],
            "description": _DIMENSION_DESCRIPTIONS[key], "axes": axes, "values": values,
            "allowsNull": _DIMENSION_ALLOWS_NULL[key], "cascade": _DIMENSION_CASCADE[key],
            "order": order,
        })
    return copy.deepcopy(result)


def value_map(dim: str) -> dict[str, dict[str, Any]]:
    return {row[0]: _public_row(dim, row) for row in _RAW[dim]}


def value_codes(dim: str) -> list[str]:
    return [row[0] for row in _RAW[dim]]


def value_label(dim: str, code: str) -> str:
    row = _RAW.get(dim, {}).get(code)
    return row[1] if row else code


def subdomain_parent(code: str) -> str | None:
    row = _RAW["domainSubdomains"].get(code)
    return row[3] if row else None


def subdomains_of(domain: str) -> list[str]:
    return [row[0] for row in _RAW["domainSubdomains"] if row[3] == domain]


def polar_tag_for(value: int | None) -> str:
    if value is None:
        return "unrated"
    for code, candidate in POLARITY_CODE_VALUE.items():
        if candidate == value:
            return code
    raise ValueError(f"polarity out of range: {value!r}")


def polarity_code_for(value: int | None) -> str:
    return polar_tag_for(value)


def all_tags() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for dim in DIMENSION_KEYS:
        for row in _RAW[dim]:
            item = _public_row(dim, row)
            item["dimension"] = dim
            item["dimensionLabel"] = DIMENSION_LABELS[dim]
            rows.append(item)
    return copy.deepcopy(rows)


__all__ = [
    "TAXONOMY_VERSION", "REVIEW_BATCH", "REVIEW_METHOD", "ANNOTATION_STATUSES",
    "DIMENSION_KEYS", "DIMENSION_LABELS", "AXIS_LABELS", "AXIS_ORDER", "PHRASE_VALUES",
    "POLARITY_VALUE_CODES", "POLARITY_CODE_VALUE", "POLARITY_VALUE_LABEL",
    "TaxonomyRegistryError", "validate_registry_document", "dimension_defs", "value_map",
    "value_codes", "value_label", "subdomain_parent", "subdomains_of", "polar_tag_for",
    "polarity_code_for", "all_tags", "TAXONOMY_REGISTRY_PATH",
]
TAXONOMY_REGISTRY_PATH = _REGISTRY_PATH
