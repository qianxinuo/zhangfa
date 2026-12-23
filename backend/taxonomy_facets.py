"""章法 v1.6.0 七维分类目录与报告聚合（纯标准库、确定性）。

静态标签来自 ``taxonomy_annotations.json``，不在请求时按关键词猜标签。
``build_catalog`` / ``build_report_facets`` 保持旧调用点不变，但返回的结构
已切换到新本体；旧 facets.py 只作为历史兼容代码保留。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

try:  # backend.* 导入
    from . import taxonomy
except ImportError:  # 脚本直接以 backend 为 sys.path
    import taxonomy  # type: ignore

SCHEMA_VERSION = "2.0.0"
_SNAPSHOT_PATH = Path(__file__).with_name("taxonomy_annotations.json")
_SNAPSHOT: dict[str, Any] | None = None


def snapshot() -> dict[str, Any]:
    global _SNAPSHOT
    if _SNAPSHOT is None:
        _SNAPSHOT = json.loads(_SNAPSHOT_PATH.read_text(encoding="utf-8"))
    return _SNAPSHOT


def _dim_values(dim: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["code"]: v for v in dim["values"]}


def _entry_vector(ann: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: list(ann.get(k, [])) for k in taxonomy.DIMENSION_KEYS[:-1]}
    out.update({
        "polarityValue": ann.get("polarityValue"),
        "polarityTags": list(ann.get("polarityTags", [])),
        "polarityBasis": ann.get("polarityBasis", "unrated"),
        "annotationStatus": ann.get("annotationStatus", "unrated"),
        "confidence": ann.get("confidence", "medium"),
    })
    return out


def _annotation_stats(entries: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    count_by_dim: dict[str, dict[str, int]] = {}
    for key in taxonomy.DIMENSION_KEYS[:-1]:
        counts: dict[str, int] = {}
        for ann in entries.values():
            for code in ann.get(key, []):
                counts[code] = counts.get(code, 0) + 1
        count_by_dim[key] = counts
    pv = {code: 0 for code in taxonomy.POLARITY_CODE_VALUE}
    pv["unrated"] = 0
    ptag: dict[str, int] = {}
    status: dict[str, int] = {}
    origin: dict[str, int] = {}
    for ann in entries.values():
        val = ann.get("polarityValue")
        if isinstance(val, bool) or not isinstance(val, int) or val not in (-3, -2, -1, 0, 1, 2, 3):
            pv["unrated"] += 1
        else:
            pv[taxonomy.polarity_code_for(val)] += 1
        for code in ann.get("polarityTags", []):
            ptag[code] = ptag.get(code, 0) + 1
        st = ann.get("annotationStatus", "unrated")
        status[st] = status.get(st, 0) + 1
        og = ann.get("origin", "builtin-v16-annotated")
        origin[og] = origin.get(og, 0) + 1
    rated = sum(v for k, v in pv.items() if k != "unrated")
    return {
        "valueCounts": count_by_dim,
        "valueTagCounts": ptag,
        "polarityValue": {"counts": pv, "rated": rated, "unrated": pv["unrated"]},
        "annotationStatus": status,
        "origin": origin,
    }


def _custom_annotations(lexicon: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """用户自建词只有显式提供新本体标签时才进入目录，且必须通过同一验证。"""
    valid = {k: taxonomy.value_map(k) for k in taxonomy.DIMENSION_KEYS}
    out: dict[str, dict[str, Any]] = {}
    for entry in lexicon or ():
        if not isinstance(entry, Mapping) or entry.get("builtin", False):
            continue
        eid = entry.get("id")
        word = entry.get("word")
        ann = entry.get("taxonomy")
        if not isinstance(eid, str) or not isinstance(word, str) or not isinstance(ann, dict):
            continue
        try:
            for key in taxonomy.DIMENSION_KEYS[:-1]:
                vals = ann.get(key)
                if not isinstance(vals, list) or any(not isinstance(c, str) or c not in valid[key] for c in vals):
                    raise ValueError(key)
            pv = ann.get("polarityValue")
            if pv is not None and (isinstance(pv, bool) or not isinstance(pv, int) or pv not in taxonomy.POLARITY_CODE_VALUE.values()):
                raise ValueError("polarityValue")
            ptag = ann.get("polarityTags", [])
            if not isinstance(ptag, list) or any(not isinstance(c, str) or c not in valid["polarityValue"] or valid["polarityValue"][c].get("axis") == "value" for c in ptag):
                raise ValueError("polarityTags")
        except ValueError:
            continue
        clean = _entry_vector(ann)
        clean.update({
            "word": word, "category": "custom", "origin": "custom-v16",
            "sourceId": eid, "gloss": str(ann.get("gloss", "")),
        })
        out[eid] = clean
    return out


def build_catalog(lexicon: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """返回稳定 ID 索引的七维目录；内置词条 + 独立 lex16 + 已标注自建词。"""
    raw = snapshot()
    entries: dict[str, dict[str, Any]] = {}
    for eid, ann in raw["entries"].items():
        item = copy.deepcopy(ann)
        item.update(_entry_vector(ann))
        entries[eid] = item
    entries.update(_custom_annotations(lexicon))
    stats = _annotation_stats(entries)
    stats["entryCount"] = len(entries)
    stats["annotatedBuiltin"] = raw["counts"]["annotatedBuiltin"]
    stats["independentLexemes"] = raw["counts"]["independentLexemes"]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taxonomyVersion": taxonomy.TAXONOMY_VERSION,
        "batch": raw["batch"],
        "method": raw["method"],
        "dimensions": taxonomy.dimension_defs(),
        "entries": entries,
        "stats": stats,
    }


def _polar_rows() -> list[dict[str, Any]]:
    rows = [
        {"code": "p3", "value": 3, "label": "极度正面", "tone": "positive"},
        {"code": "p2", "value": 2, "label": "强烈正面", "tone": "positive"},
        {"code": "p1", "value": 1, "label": "轻微正面", "tone": "positive"},
        {"code": "p0", "value": 0, "label": "绝对中性", "tone": "neutral"},
        {"code": "n1", "value": -1, "label": "轻微负面", "tone": "negative"},
        {"code": "n2", "value": -2, "label": "强烈负面", "tone": "negative"},
        {"code": "n3", "value": -3, "label": "极度负面", "tone": "negative"},
    ]
    return rows


def _mark_rows(marks: Sequence[tuple[int, Mapping[str, Any]]], entries_by_word: Mapping[str, Mapping[str, Any]], key: str) -> list[dict[str, Any]]:
    labels: dict[str, str] = {}
    if key == "polarityValue":
        labels = {v: l for v, l in [(-3, "极度负面"), (-2, "强烈负面"), (-1, "轻微负面"), (0, "绝对中性"), (1, "轻微正面"), (2, "强烈正面"), (3, "极度正面")]}
    else:
        labels = {c: v["label"] for c, v in taxonomy.value_map(key).items()}
    counts: dict[str, int] = {}
    examples: dict[str, list[str]] = {}
    total = 0
    for _pi, mark in marks:
        entry = entries_by_word.get(str(mark.get("word") or ""))
        if not entry:
            continue
        if key == "polarityValue":
            v = entry.get("polarityValue")
            if isinstance(v, bool) or not isinstance(v, int):
                continue
            codes = [str(v)]
        else:
            codes = [str(c) for c in entry.get(key, [])]
        for code in codes:
            counts[code] = counts.get(code, 0) + 1
            total += 1
            ex = examples.setdefault(code, [])
            w = str(mark.get("word") or "")
            if w and w not in ex and len(ex) < 6:
                ex.append(w)
    out = []
    for code, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        out.append({
            "code": code, "label": labels.get(code, code), "count": n,
            "share": round(n / total * 100, 1) if total else 0.0,
            "examples": examples.get(code, []),
        })
    return out


def build_report_facets(
    report: Mapping[str, Any],
    lexicon: Sequence[Mapping[str, Any]],
    *,
    context_enabled: bool | None = None,
    legacy_builder: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """按正文实际命中词构造七维报告画像；空标签不参与均值。"""
    raw = snapshot()
    annotation_entries = dict(raw["entries"])
    annotation_entries.update(_custom_annotations(lexicon))
    entries_by_word: dict[str, dict[str, Any]] = {}
    for eid, ann in annotation_entries.items():
        word = str(ann.get("word") or "").strip()
        if word and word not in entries_by_word:
            item = {"id": eid, "word": word}
            item.update(_entry_vector(ann))
            entries_by_word[word] = item
    paragraphs = report.get("paragraphs") if isinstance(report.get("paragraphs"), list) else []
    marked: list[tuple[int, Mapping[str, Any]]] = []
    for p_index, para in enumerate(paragraphs):
        if not isinstance(para, Mapping):
            continue
        for span in para.get("spans") or ():
            if not isinstance(span, Mapping):
                continue
            for mark in span.get("marks") or ():
                if isinstance(mark, Mapping):
                    marked.append((p_index, mark))
    words: dict[str, dict[str, Any]] = {}
    for p_index, mark in marked:
        word = str(mark.get("word") or "")
        if not word:
            continue
        item = words.setdefault(word, {"count": 0, "occurrences": []})
        item["count"] += 1
        item["occurrences"].append({"paragraphIndex": p_index, "start": mark.get("start"), "end": mark.get("end")})
    unmatched_words: list[str] = []
    for word, item in words.items():
        entry = entries_by_word.get(word)
        if entry:
            item["entryId"] = entry["id"]
            item["facets"] = {k: entry[k] for k in taxonomy.DIMENSION_KEYS[:-1]}
            item["facets"].update({
                "polarityValue": entry["polarityValue"], "polarityTags": entry["polarityTags"],
                "polarityBasis": entry["polarityBasis"], "annotationStatus": entry["annotationStatus"],
            })
        else:
            item["facets"] = None
            unmatched_words.append(word)
    dimensions = taxonomy.dimension_defs()
    summary: dict[str, Any] = {}
    for dim in dimensions:
        key = dim["key"]
        if key == "polarityValue":
            continue
        rows = _mark_rows(marked, entries_by_word, key)
        summary[key] = rows
        summary.setdefault("byDimension", {})[key] = rows
    # 旧 prompt 助手读取的扁平结构（至少保留这些键；新前端读 byDimension）。
    for key in ("pos", "descriptionObjects", "domains", "domainSubdomains", "imageryFunctions", "aestheticTones"):
        summary.setdefault(key, [])
    rated_sum = rated_count = unrated_hits = 0
    dist = {r["code"]: 0 for r in _polar_rows()}
    for _pi, mark in marked:
        entry = entries_by_word.get(str(mark.get("word") or ""))
        if not entry:
            continue
        value = entry.get("polarityValue")
        if isinstance(value, bool) or not isinstance(value, int):
            unrated_hits += 1
            continue
        rated_sum += value
        rated_count += 1
        dist[taxonomy.polarity_code_for(value)] += 1
    polarity_distribution = [
        {**row, "count": dist[row["code"]],
         "share": round(dist[row["code"]] / rated_count * 100, 1) if rated_count else 0.0}
        for row in _polar_rows()
    ]
    polarity = {
        "distribution": polarity_distribution,
        "rated": rated_count,
        "unrated": unrated_hits,
        "total": rated_count + unrated_hits,
        "average": round(rated_sum / rated_count, 2) if rated_count else None,
        "coverage": round((rated_count + unrated_hits) / max(1, len(marked)) * 100, 1) if marked else 0.0,
        "note": "均值只按已标定的 -3～+3 词次计算；未标注不是 0，不进入分母。",
    }
    # 多标签命中率：至少有一个标签的命中词次 / 全部命中词次。
    tagged_hits = 0
    for _pi, mark in marked:
        entry = entries_by_word.get(str(mark.get("word") or ""))
        if entry and any(entry.get(k) for k in ("pos", "descriptionObjects", "domains", "domainSubdomains", "aestheticTones")):
            tagged_hits += 1
    coverage = {
        "markCount": len(marked), "mappedHits": tagged_hits,
        "unmappedHits": len(marked) - tagged_hits, "uniqueWords": len(words),
        "unmatchedWords": sorted(set(unmatched_words)),
        "taggedRate": round(tagged_hits / max(1, len(marked)) * 100, 1) if marked else 0.0,
    }
    summary.update({
        "markCount": len(marked), "uniqueWords": len(words),
        "polarity": polarity, "byDimension": summary.get("byDimension", {}),
        "coverage": coverage,
    })
    out: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "taxonomyVersion": taxonomy.TAXONOMY_VERSION,
        "dimensions": dimensions,
        "words": words,
        "summary": summary,
    }
    # 短语结构、可选语境候选仍沿用原有保守规则；它们是独立的辅助层。
    legacy = legacy_builder(report, lexicon, context_enabled=bool(context_enabled)) if legacy_builder else {}
    if isinstance(legacy, dict):
        out["phrases"] = legacy.get("phrases", {})
        ctx = legacy.get("context") if isinstance(legacy.get("context"), Mapping) else {}
        out["context"] = ctx
        if ctx.get("enabled"):
            effective = legacy.get("summary", {}).get("polarity", {}).get("effective")
            if isinstance(effective, dict):
                polarity["effective"] = effective
    return out
