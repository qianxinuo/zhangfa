"""七维词库上的作者工作台。

这里不读取旧七库 ``category``，也不读取旧五级极性。写作配比、角色/场景
倾向、句式和重复都以 Taxonomy 2.0 的词条字段或文本结构重新计算；分数
只表示「稿件与作者设定目标的接近程度」，不是作品质量分。
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

WB_SCHEMA = "2.0"
POS_KEYS = ("positive", "neutral", "negative")
POS_LABELS = {"positive": "正面", "neutral": "中性", "negative": "负面"}
ELEMENT_KEYS = ("dialogue", "narration", "action", "modality", "scene")
ELEMENT_LABELS = {
    "dialogue": "人物对话",
    "narration": "旁白",
    "action": "动作描写",
    "modality": "情态描写",
    "scene": "场景描写",
}
SCENE_OBJECTS = {"environment", "auditory", "tactile", "olfactory_gustatory", "kinaesthetic"}
STATUS_RANK = {"off": 0, "pass": 1, "warn": 2, "fail": 3}
STATUS_LABELS = {"pass": "达标", "warn": "有偏差", "fail": "未达标", "off": "未启用"}
# 对外公开的判定值必须和内部工作台判定区分开：旧报告的 excellent/good/
# needs_work/off_track 是旧“文学质量分”的档位，新报告的作者目标达成度
# 不能复用这些名字，否则历史页、筛选器和报告头会把两套量表混在一起。
PUBLIC_AUTHOR_VERDICTS = {
    "good": {"verdict": "author_aligned", "label": "贴近预期", "tone": "success"},
    "ok": {"verdict": "author_close", "label": "尚有偏差", "tone": "warning"},
    "low": {"verdict": "author_apart", "label": "偏离预期", "tone": "danger"},
    None: {"verdict": "author_unset", "label": "未设目标", "tone": "neutral"},
}
WB_METHOD = (
    "配比由七维标签投影：引号内文字计为人物对话；引号外按分句命中的七维标签归类——"
    "含 pos_action 计动作，含 pos_modifier/形容词/副词或心智域计情态，"
    "描写对象含环境或听觉/触觉/嗅觉味觉/动感计场景，其余计旁白。"
    "角色与场景倾向按作者启用项统计已标定 -3..+3 词次：正值→正面、0→中性、负值→负面；"
    "null 未标注不参与，也不按 0 计。综合达成度是各启用检查「与作者目标接近度」的等权平均。"
)


def _lr(weights: dict[str, float], keys: tuple[str, ...] = POS_KEYS, total: int = 100) -> dict[str, int]:
    """最大余数法：只对 keys 归一，结果合计 total。"""
    raw = {k: max(0.0, float(weights.get(k, 0) or 0)) for k in keys}
    s = sum(raw.values())
    if s <= 0 or total <= 0:
        return {k: 0 for k in keys}
    vals = {k: raw[k] * total / s for k in keys}
    out = {k: int(vals[k]) for k in keys}
    left = total - sum(out.values())
    for k in sorted(keys, key=lambda x: (-(vals[x] - out[x]), keys.index(x)))[:left]:
        out[k] += 1
    return out


def _status(diff: int) -> str:
    gap = abs(int(diff))
    return "pass" if gap <= 5 else "warn" if gap <= 12 else "fail"


def _match_score(diff: int) -> int:
    """偏差 0–2 个点满分，此后每多 1 个点扣 5 分，最低 0。"""
    return max(0, 100 - max(0, abs(int(diff)) - 2) * 5)


def public_scoring(workbench: Any) -> dict[str, Any] | None:
    """把作者工作台结果投影成对外公开的一份权威分数字段。

    只有带 ``kind=author-expectations`` 的工作台才是新报告；旧报告没有这个
    对象，继续保留它们自己的旧字段。分数字段允许为 None（作者尚未启用任何
    可计算目标），此时不能把它当 0 分。
    """
    if not isinstance(workbench, dict) or workbench.get("kind") != "author-expectations":
        return None
    raw = workbench.get("score")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw)):
        score: int | None = None
    else:
        score = max(0, min(100, int(round(float(raw)))))
    if score is None:
        meta = PUBLIC_AUTHOR_VERDICTS[None]
    elif score >= 85:
        meta = PUBLIC_AUTHOR_VERDICTS["good"]
    elif score >= 70:
        meta = PUBLIC_AUTHOR_VERDICTS["ok"]
    else:
        meta = PUBLIC_AUTHOR_VERDICTS["low"]
    summary = workbench.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = (
            f"按作者设定的目标衡量：达标 {int(workbench.get('passCount') or 0)}、"
            f"偏差提醒 {int(workbench.get('warnCount') or 0)}、未达标 {int(workbench.get('failCount') or 0)}。"
        )
    return {
        "score": score,
        "verdict": meta["verdict"],
        "verdictLabel": meta["label"],
        "verdictTone": meta["tone"],
        "summary": summary,
    }


def _worst(statuses: list[str]) -> str:
    return max(statuses, key=lambda x: STATUS_RANK.get(x, 0)) if statuses else "off"


def _bucket(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return "positive" if n > 0 else "negative" if n < 0 else "neutral"


def _share_unit(key: str, label: str, counts: dict[str, int], targets: dict[str, Any], enabled: dict[str, bool], enabled_all: bool = True) -> dict:
    active = [k for k in POS_KEYS if enabled.get(k, True)]
    total = sum(max(0, int(counts.get(k, 0) or 0)) for k in active)
    actual = _lr({k: float(counts.get(k, 0) or 0) for k in active}, tuple(active)) if total else {k: 0 for k in POS_KEYS}
    tgt = _lr({k: float(targets.get(k, 0) or 0) for k in active}, tuple(active)) if active else {k: 0 for k in POS_KEYS}
    rows: list[dict] = []
    for k in POS_KEYS:
        on = bool(enabled_all and enabled.get(k, True))
        if not on:
            rows.append({"key": k, "label": POS_LABELS[k], "target": None, "actual": None, "diff": None,
                         "count": int(counts.get(k, 0) or 0), "status": "off", "score": None})
            continue
        diff = int(actual.get(k, 0)) - int(tgt.get(k, 0))
        rows.append({"key": k, "label": POS_LABELS[k], "target": tgt.get(k, 0), "actual": actual.get(k, 0),
                     "diff": diff, "count": int(counts.get(k, 0) or 0), "status": _status(diff),
                     "score": _match_score(diff)})
    on_rows = [r for r in rows if r["status"] != "off"]
    if not (enabled_all and active):
        for r in on_rows:
            r["status"] = "off"
            r["score"] = None
        return {"key": key, "label": label, "enabled": False, "status": "off", "score": None,
                "rows": rows, "totalRated": total, "empty": total == 0}
    # 一个已启用分项都没有命中时是“无从判定”：不是失败，也不给满分；不计入综合分。
    if not on_rows or sum(int(counts.get(k, 0) or 0) for k in active) == 0:
        for r in on_rows:
            r["status"] = "off"
            r["score"] = None
        return {"key": key, "label": label, "enabled": bool(enabled_all and active), "status": "off",
                 "score": None, "rows": rows, "totalRated": total, "empty": total == 0}
    return {"key": key, "label": label, "enabled": bool(enabled_all and active), "status": _worst([r["status"] for r in on_rows if r["status"] != "pass"] or ["pass"]),
            "score": round(sum(int(r["score"]) for r in on_rows) / len(on_rows)), "rows": rows, "totalRated": total, "empty": False}


def _all_occurrences(report: dict) -> list[dict]:
    out: list[dict] = []
    facets = report.get("facets") if isinstance(report.get("facets"), dict) else {}
    words = facets.get("words") if isinstance(facets.get("words"), dict) else {}
    for word, info in words.items():
        if not isinstance(info, dict):
            continue
        f = info.get("facets") if isinstance(info.get("facets"), dict) else {}
        for occ in info.get("occurrences") or []:
            if not isinstance(occ, dict):
                continue
            out.append({"word": word, "paragraphIndex": occ.get("paragraphIndex"), "start": occ.get("start"),
                        "end": occ.get("end"), "facets": f})
    return out


def _quote_flag(paragraphs: list[dict], dialogue_lines: list[dict]) -> tuple[list[list[bool]], list[dict]]:
    flags: list[list[bool]] = []
    lines_by_p: dict[int, list[dict]] = defaultdict(list)
    for d in dialogue_lines:
        if isinstance(d, dict):
            lines_by_p[int(d.get("paragraphIndex", -1))].append(d)
    for p in paragraphs:
        text = str(p.get("text") or "")
        row = [False] * len(text)
        for d in lines_by_p.get(int(p.get("index", 0)), []):
            a = max(0, int(d.get("start", 0)))
            b = min(len(text), int(d.get("end", 0)))
            for i in range(a, b):
                row[i] = True
        flags.append(row)
    return flags, [lines_by_p.get(int(p.get("index", 0)), []) for p in paragraphs]


def _classification(occ: dict, info: dict | None = None) -> str:
    f = (info or {}).get("facets") if info else occ.get("facets")
    f = f if isinstance(f, dict) else {}
    pos = set(f.get("pos") or [])
    objs = set(f.get("descriptionObjects") or [])
    doms = set(f.get("domains") or [])
    scores = {
        "action": 1 if "pos_action" in pos else 0,
        "modality": 1 if ({"pos_modifier", "adjective", "adverb", "adjective"} & pos or doms & {"mind"}) else 0,
        "scene": 1 if objs & SCENE_OBJECTS else 0,
    }
    best = max(scores.values(), default=0)
    if best <= 0:
        return "narration"
    # 平手顺序：动作 → 情态 → 场景；最后是旁白兜底。
    for key in ("action", "modality", "scene"):
        if scores[key] == best:
            return key
    return "narration"


def _composition(report: dict, norm: dict, by_paragraph: dict[int, list[dict]], flags: list[list[bool]], lines_by_p: list[list[dict]]) -> dict:
    shares_cfg = norm.get("shares") if isinstance(norm.get("shares"), dict) else {}
    toggles = norm.get("toggles") if isinstance(norm.get("toggles"), dict) else {}
    active = [k for k in ELEMENT_KEYS if k == "dialogue" or toggles.get(k, True)]
    chars: Counter[str] = Counter()
    top_words: dict[str, Counter[str]] = {k: Counter() for k in ELEMENT_KEYS}
    paragraphs = report.get("paragraphs") if isinstance(report.get("paragraphs"), list) else []
    for p in paragraphs:
        pi = int(p.get("index", 0))
        text = str(p.get("text") or "")
        mask = flags[pi] if pi < len(flags) else []
        # 对话：引号区间计入人物对话。
        for d in lines_by_p[pi]:
            a = max(0, int(d.get("start", 0))); b = min(len(text), int(d.get("end", 0)))
            part = text[a:b]
            chars["dialogue"] += sum(1 for c in part if not c.isspace())
        # 引号外按分句；按新七维 tags 投票决定这个分句的笔墨类型。
        i = 0
        while i < len(text):
            if i < len(mask) and mask[i]:
                i += 1
                continue
            a = i
            while i < len(text) and not (i < len(mask) and mask[i]):
                c = text[i]
                i += 1
                if c in "。！？!?；;\n":
                    break
            b = i
            chunk = text[a:b]
            n = sum(1 for c in chunk if not c.isspace())
            if n == 0:
                continue
            votes = {"action": 0, "modality": 0, "scene": 0}
            hit_words: list[str] = []
            for occ in by_paragraph.get(pi, []):
                st = int(occ.get("start", -1))
                if a <= st < b and not (st < len(mask) and mask[st]):
                    key = _classification(occ)
                    if key in votes:
                        votes[key] += 1
                        hit_words.append(occ["word"])
            best = max(votes.values())
            group = "narration"
            if best > 0:
                for key in ("action", "modality", "scene"):
                    if votes[key] == best:
                        group = key
                        break
            chars[group] += n
            top_words[group].update(hit_words)
    active_chars = sum(max(0, int(chars.get(k, 0) or 0)) for k in active)
    actual = _lr({k: float(chars.get(k, 0) or 0) for k in active}, tuple(active)) if active_chars else {k: 0 for k in ELEMENT_KEYS}
    target = _lr({k: float(shares_cfg.get(k, 0) or 0) for k in active}, tuple(active)) if active_chars else {k: 0 for k in ELEMENT_KEYS}
    rows: list[dict] = []
    for k in ELEMENT_KEYS:
        on = k in active
        if not on:
            rows.append({"key": k, "label": ELEMENT_LABELS[k], "target": None, "actual": None, "diff": None,
                         "count": int(chars.get(k, 0) or 0), "status": "off", "score": None,
                         "topWords": [w for w, _ in top_words[k].most_common(4)]})
            continue
        diff = int(actual.get(k, 0)) - int(target.get(k, 0))
        rows.append({"key": k, "label": ELEMENT_LABELS[k], "target": target.get(k, 0), "actual": actual.get(k, 0),
                     "diff": diff, "count": int(chars.get(k, 0) or 0), "status": _status(diff), "score": _match_score(diff),
                     "topWords": [w for w, _ in top_words[k].most_common(4)]})
    on_rows = [r for r in rows if r["status"] != "off"]
    return {"key": "composition", "title": "笔墨配比（七维映射）", "eyebrow": "COMPOSITION", "enabled": bool(on_rows),
            "status": _worst([r["status"] for r in on_rows if r["status"] != "pass"] or ["pass"]) if on_rows else "off",
            "score": round(sum(int(r["score"]) for r in on_rows) / len(on_rows)) if on_rows else None,
            "rows": rows, "totalChars": active_chars, "excludedChars": sum(int(chars.get(k, 0) or 0) for k in ELEMENT_KEYS if k not in active),
            "summary": "按新七维标签把稿件投影成作者设定的笔墨目标。", "methodNote": WB_METHOD}


def _polarity_summary_block(report: dict, norm: dict, occs: list[dict]) -> tuple[dict, list[dict]]:
    counts: Counter[str] = Counter(); unrated = 0; total = 0
    rated_sum = 0.0
    words_by_bucket: dict[str, Counter[str]] = {k: Counter() for k in POS_KEYS}
    for o in occs:
        total += 1
        pv = o["facets"].get("polarityValue") if isinstance(o.get("facets"), dict) else None
        b = _bucket(pv)
        if b is None:
            unrated += 1
            continue
        counts[b] += 1; rated_sum += float(pv); words_by_bucket[b][o["word"]] += 1
    sr = norm.get("sentimentRequirement") if isinstance(norm.get("sentimentRequirement"), dict) else {}
    enabled = sr.get("enabled") if isinstance(sr.get("enabled"), dict) else {k: True for k in POS_KEYS}
    enabled = {k: bool(enabled.get(k, True)) for k in POS_KEYS}
    targets = sr.get("targets") if isinstance(sr.get("targets"), dict) else {}
    unit = _share_unit("globalPolarity", "全篇极性配比", counts, targets, enabled)
    unit.update({"title": "全篇极性配比", "eyebrow": "POLARITY MIX", "description": "已标定的 -3…+3 数值极性按正、零、负归一；未标注不参与，也不按 0 计。",
                 "unrated": unrated, "totalHits": total, "rated": sum(counts.values()),
                 "average": round(rated_sum / sum(counts.values()), 2) if sum(counts.values()) else None,
                 "topWords": {k: [w for w, _ in words_by_bucket[k].most_common(6)] for k in POS_KEYS},
                 "methodNote": "正面 = polarityValue ≥ +1；中性 = 0；负面 = polarityValue ≤ -1；未标注（null）不计。"})
    return unit, []


def _top_bucket_words(occ_list: list[dict], limit: int = 8) -> list[dict]:
    c = Counter(o["word"] for o in occ_list)
    return [{"word": w, "count": n, "buckets": {k: sum(1 for o in occ_list if o["word"] == w and _bucket(o["facets"].get("polarityValue")) == k) for k in POS_KEYS}}
            for w, n in c.most_common(limit)]


def _tendency_units(report: dict, norm: dict, occs: list[dict], flags: list[list[bool]]) -> tuple[list[dict], list[dict], int, list[dict]]:
    paragraphs = report.get("paragraphs") if isinstance(report.get("paragraphs"), list) else []
    texts = {int(p.get("index", 0)): str(p.get("text") or "") for p in paragraphs}
    lines = report.get("dialogueLines") if isinstance(report.get("dialogueLines"), list) else []
    lines_by_p: dict[int, list[dict]] = defaultdict(list)
    for d in lines:
        if isinstance(d, dict):
            lines_by_p[int(d.get("paragraphIndex", -1))].append(d)
    raw_chars = norm.get("characters") if isinstance(norm.get("characters"), list) else []
    names = [str(c.get("name") or "") for c in raw_chars if c.get("name")]
    req = norm.get("polarityRequirement") if isinstance(norm.get("polarityRequirement"), dict) else {}
    char_req = req.get("character") if isinstance(req.get("character"), dict) else {}
    scene_req = req.get("scene") if isinstance(req.get("scene"), dict) else {}
    char_enabled = bool(char_req.get("enabled", True))
    scene_enabled = bool(scene_req.get("enabled", True))
    char_target_default = char_req.get("targets") if isinstance(char_req.get("targets"), dict) else {}
    scene_target_default = scene_req.get("targets") if isinstance(scene_req.get("targets"), dict) else {}
    char_occ: dict[str, list[dict]] = defaultdict(list)
    char_buckets: dict[str, Counter] = defaultdict(Counter)
    char_para: dict[str, set[int]] = defaultdict(set)
    unattributed: list[dict] = []
    for o in occs:
        b = _bucket(o["facets"].get("polarityValue"))
        if b is None:
            continue
        pi = int(o.get("paragraphIndex", 0)); st = int(o.get("start", -1)); en = int(o.get("end", -1))
        text = texts.get(pi, "")
        owner: str | None = None
        for d in lines_by_p.get(pi, []):
            if int(d.get("start", 0)) <= st < int(d.get("end", 0)):
                sp = str(d.get("speaker") or "")
                if sp in names:
                    owner = sp
                break
        if owner is None and not any(int(d.get("start", 0)) <= st < int(d.get("end", 0)) for d in lines_by_p.get(pi, [])):
            # 旁白：归给同段最近的角色名（只在命中的新标签不是环境/听觉等场景词时）。
            if not (set(o["facets"].get("descriptionObjects") or []) & SCENE_OBJECTS):
                pos_list: list[tuple[int, str]] = []
                for name in names:
                    start = 0
                    while True:
                        ix = text.find(name, start)
                        if ix < 0:
                            break
                        pos_list.append((abs(ix - st), name)); start = ix + len(name)
                if pos_list:
                    owner = min(pos_list)[1]
        if owner:
            char_occ[owner].append(o); char_buckets[owner][b] += 1; char_para[owner].add(pi)
        else:
            unattributed.append(o)
    chars_out: list[dict] = []
    for c in raw_chars:
        name = str(c.get("name") or "")
        if not name:
            continue
        enabled = char_enabled and bool(c.get("polarityEnabled", True))
        target = c.get("polarityTargets") if isinstance(c.get("polarityTargets"), dict) else char_target_default
        unit = _share_unit("character_" + str(c.get("id") or name), name, dict(char_buckets.get(name, {})), target,
                           {k: True for k in POS_KEYS}, enabled_all=enabled)
        unit.update({"kind": "character", "title": name, "id": c.get("id") or name, "totalHits": sum(char_buckets.get(name, Counter()).values()),
                     "paragraphIndexes": sorted(char_para.get(name, set())), "topWords": _top_bucket_words(char_occ.get(name, []), 6),
                     "description": "按对白说话人、归属句与同段最近角色名归属；再按新数值极性分桶。"})
        chars_out.append(unit)

    # 场景：以新标签的 environment / 非视觉感官词为场景锚点，连续段落合成一个场景片段。
    scene_anchor_paras = set()
    scene_object_words: set[str] = set()
    for o in occs:
        if set(o["facets"].get("descriptionObjects") or []) & SCENE_OBJECTS:
            scene_object_words.add(o["word"])
            pi = int(o.get("paragraphIndex", 0)); st = int(o.get("start", -1))
            # 引号里提到场景词，不把整段当作场景锚点。
            if not any(int(d.get("start", 0)) <= st < int(d.get("end", 0)) for d in lines_by_p.get(pi, [])):
                scene_anchor_paras.add(pi)
    groups: list[list[int]] = []
    for pi in sorted(scene_anchor_paras):
        if groups and pi == groups[-1][-1] + 1:
            groups[-1].append(pi)
        else:
            groups.append([pi])
    scenes_out: list[dict] = []
    for gi, group in enumerate(groups, 1):
        gset = set(group)
        sel = [o for o in occs if int(o.get("paragraphIndex", 0)) in gset and _bucket(o["facets"].get("polarityValue")) is not None]
        # 场景片段只统计引号外词；引号内按角色归属。
        sel = [o for o in sel if not any(int(d.get("start", 0)) <= int(o.get("start", -1)) < int(d.get("end", 0)) for d in lines_by_p.get(int(o.get("paragraphIndex", 0)), []))]
        buckets = Counter(_bucket(o["facets"].get("polarityValue")) for o in sel)
        unit = _share_unit("scene_" + str(gi), f"场景 {gi}", dict(buckets), scene_target_default,
                           {k: True for k in POS_KEYS}, enabled_all=scene_enabled)
        first_text = texts.get(group[0], "")
        unit.update({"kind": "scene", "title": f"场景 {gi}", "id": f"scene_{gi}", "paragraphIndexes": group,
                     "totalHits": len(sel), "topWords": _top_bucket_words(sel, 6),
                     "excerpt": first_text[:42] + ("…" if len(first_text) > 42 else ""),
                     "description": "连续的场景描写段落（由新标签的环境/非视觉感官词触发）记为一个场景片段。"})
        scenes_out.append(unit)
    return chars_out, scenes_out, len(unattributed), _top_bucket_words(unattributed, 6)


def _repetition(report: dict, norm: dict, occs: list[dict]) -> dict:
    req = norm.get("repetition") if isinstance(norm.get("repetition"), dict) else {}
    share_on = bool(req.get("shareEnabled", True)); count_on = bool(req.get("countEnabled", True))
    share_limit = int(req.get("shareLimit", 25) or 25); count_limit = int(req.get("countLimit", 10) or 10)
    total = len(occs)
    by_word: dict[str, list[dict]] = defaultdict(list)
    for o in occs:
        by_word[o["word"]].append(o)
    items: list[dict] = []
    for word, lst in sorted(by_word.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(lst) < 2:
            continue
        pct = round(len(lst) * 100.0 / total, 1) if total else 0
        items.append({"word": word, "count": len(lst), "share": pct,
                      "overShare": bool(share_on and pct > share_limit), "overCount": bool(count_on and len(lst) > count_limit)})
    share_items = [x for x in items if x["overShare"]] if share_on else []
    count_items = [x for x in items if x["overCount"]] if count_on else []
    share_unit = {"enabled": share_on, "limit": share_limit, "status": ("fail" if share_items else "pass") if share_on else "off",
                  "score": max(0, 100 - 20 * len(share_items)) if share_on else None, "flagged": share_items}
    count_unit = {"enabled": count_on, "limit": count_limit, "status": ("fail" if count_items else "pass") if count_on else "off",
                  "score": max(0, 100 - 20 * len(count_items)) if count_on else None, "flagged": count_items}
    statuses = [u["status"] for u in (share_unit, count_unit) if u["status"] != "off"]
    scores = [u["score"] for u in (share_unit, count_unit) if u["score"] is not None]
    return {"key": "repetition", "title": "词语重复限制", "eyebrow": "REPETITION", "enabled": bool(statuses),
            "status": _worst([s for s in statuses if s != "pass"] or (["pass"] if statuses else ["off"])),
            "score": round(sum(scores) / len(scores)) if scores else None,
            "totalHits": total, "topWords": items[:12], "share": share_unit, "count": count_unit,
            "summary": "按同一词在全部七维命中词次中的出现占比与绝对次数约束；空集或低于阈值即通过。",
        "methodNote": "占比 = 该词命中次数 ÷ 全部七维命中次数 ×100%；各标签共用七维命中总数作分母。"}


def _sentence_unit(report: dict, norm: dict) -> dict:
    sd = report.get("sentenceDiversity") if isinstance(report.get("sentenceDiversity"), dict) else {}
    enabled = bool(sd.get("enabled", norm.get("sentenceDiversity", {}).get("enabled", True)))
    violations = sd.get("violations") if isinstance(sd.get("violations"), list) else []
    vcount = len(violations)
    status = "pass" if vcount == 0 else "fail"
    return {"key": "sentenceDiversity", "title": "句式变化", "eyebrow": "SENTENCE RHYTHM", "enabled": enabled,
            "status": status if enabled else "off", "score": (100 if vcount == 0 else max(0, 100 - 20 * vcount)) if enabled else None,
            "windowSize": sd.get("windowSize"), "maxRepeat": sd.get("maxRepeat"), "totalLines": sd.get("totalLines"),
            "totalParagraphs": sd.get("totalParagraphs"), "patternCount": sd.get("patternCount"),
            "patterns": sd.get("patterns") or [], "violations": violations, "patternGroups": sd.get("patternGroups") or [],
            "openingStats": sd.get("openingStats") or {}, "detail": sd.get("detail") or "",
            "summary": "按作者设定的滑动窗口与同类句式上限检查句首/句式复现；只解析文本结构。",
            "methodNote": "句式结构由引号、段落、标点和句首形式做确定性统计，不是文学作品质量评级。"}


def build_workbench(report: dict, norm: dict) -> dict:
    """返回作者自设目标下的工作台结果（report.workbench）。"""
    facets = report.get("facets") if isinstance(report.get("facets"), dict) else {}
    words = facets.get("words") if isinstance(facets.get("words"), dict) else {}
    occs = _all_occurrences(report)
    by_paragraph: dict[int, list[dict]] = defaultdict(list)
    for o in occs:
        by_paragraph[int(o.get("paragraphIndex", 0))].append(o)
    paragraphs = report.get("paragraphs") if isinstance(report.get("paragraphs"), list) else []
    lines = report.get("dialogueLines") if isinstance(report.get("dialogueLines"), list) else []
    flags, lines_by_p = _quote_flag(paragraphs, lines)
    composition = _composition(report, norm, by_paragraph, flags, lines_by_p)
    global_pol, _ = _polarity_summary_block(report, norm, occs)
    chars, scenes, unattr_count, unattr_top = _tendency_units(report, norm, occs, flags)
    repetition = _repetition(report, norm, occs)
    sentence = _sentence_unit(report, norm)
    req = norm.get("polarityRequirement") if isinstance(norm.get("polarityRequirement"), dict) else {}
    char_req = req.get("character") if isinstance(req.get("character"), dict) else {}
    scene_req = req.get("scene") if isinstance(req.get("scene"), dict) else {}
    # 贡献项：配置启用的每个子规则等权；没有命中的角色/场景仍保留展示但不拉分。
    contributions: list[dict] = []
    for row in composition["rows"]:
        if row["status"] != "off":
            contributions.append({"group": "composition", "key": row["key"], "label": "配比 · " + row["label"], "score": row["score"], "status": row["status"], "target": row["target"], "actual": row["actual"]})
    for row in global_pol["rows"]:
        if row["status"] != "off" and not global_pol.get("empty"):
            contributions.append({"group": "globalPolarity", "key": row["key"], "label": "全篇极性 · " + row["label"], "score": row["score"], "status": row["status"], "target": row["target"], "actual": row["actual"]})
    char_enabled_group = bool(char_req.get("enabled", True))
    for c in chars:
        if c["enabled"] and not c.get("empty") and c.get("totalRated", 0) > 0:
            for row in c["rows"]:
                if row["status"] != "off":
                    contributions.append({"group": "character", "key": c["id"] + ":" + row["key"], "label": c["title"] + " · " + row["label"], "score": row["score"], "status": row["status"], "target": row["target"], "actual": row["actual"]})
    for s in scenes:
        if s["enabled"] and not s.get("empty") and s.get("totalRated", 0) > 0:
            for row in s["rows"]:
                if row["status"] != "off":
                    contributions.append({"group": "scene", "key": s["id"] + ":" + row["key"], "label": s["title"] + " · " + row["label"], "score": row["score"], "status": row["status"], "target": row["target"], "actual": row["actual"]})
    if sentence["enabled"]:
        contributions.append({"group": "sentenceDiversity", "key": "sentence", "label": "句式变化", "score": sentence["score"], "status": sentence["status"]})
    if repetition["enabled"]:
        contributions.append({"group": "repetition", "key": "repetition", "label": "词语重复限制", "score": repetition["score"], "status": repetition["status"]})
    score = round(sum(c["score"] for c in contributions) / len(contributions)) if contributions else None
    verdict = "good" if score is not None and score >= 85 else "ok" if score is not None and score >= 70 else "low"
    verdict_label = (
        "未启用任何目标" if score is None
        else {"good": "贴近预期", "ok": "尚有偏差", "low": "偏离预期"}[verdict]
    )
    status = "pass" if verdict == "good" else "warn" if verdict == "ok" else "fail" if score is not None else "off"
    failed = sum(1 for c in contributions if c["status"] == "fail")
    warned = sum(1 for c in contributions if c["status"] == "warn")
    passed = sum(1 for c in contributions if c["status"] == "pass")
    ws = norm.get("shares") if isinstance(norm.get("shares"), dict) else {}
    summary = (f"按作者设定的目标衡量，启用 {len(contributions)} 个子规则：达标 {passed}、偏差提醒 {warned}、未达标 {failed}。"
               "这是稿件与自己的写作约定之间的距离，不是文学的优劣评分。") if score is not None else "未启用任何可计算的写作目标。"
    groups = [composition, global_pol, repetition, sentence]
    return {
        "schemaVersion": WB_SCHEMA, "kind": "author-expectations", "methodNote": WB_METHOD,
        "score": score, "verdict": verdict, "verdictLabel": verdict_label, "status": status,
        "summary": summary, "passCount": passed, "warnCount": warned, "failCount": failed,
        "enabledRuleCount": len(contributions), "contributions": contributions,
        "groups": groups, "composition": composition, "globalPolarity": global_pol,
        "characters": chars, "scenes": scenes, "sentenceDiversity": sentence, "repetition": repetition,
        "tendencyMeta": {"characterEnabled": bool(char_req.get("enabled", True)), "sceneEnabled": bool(scene_req.get("enabled", True)),
                         "unattributedCount": unattr_count, "unattributedTopWords": unattr_top},
    }


def markdown_lines(workbench: Any) -> list[str]:
    """给 v1.7 Markdown 导出用的作者目标达成段。"""
    if not isinstance(workbench, dict):
        return []
    out = ["## 作者工作台 · 与自己设定的目标对照", ""]
    out.append(f"- 综合达成度：**{workbench.get('score', '—') if workbench.get('score') is not None else '—'} 分**（{workbench.get('verdictLabel', '')}）。{workbench.get('summary', '')}")
    out.append("- 口径：" + str(workbench.get("methodNote", "")))
    comp = workbench.get("composition") or {}
    if comp.get("rows"):
        out.append("- 笔墨配比（目标 → 实测，偏差；仅展示启用的类别）：")
        for r in comp["rows"]:
            if r.get("status") == "off":
                continue
            d = int(r.get("diff") or 0)
            out.append(f"  - {r.get('label')}：{r.get('target')}% → {r.get('actual')}%（{d:+d} 个百分点）· {STATUS_LABELS.get(r.get('status'), r.get('status'))}")
    gp = workbench.get("globalPolarity") or {}
    if gp.get("rows"):
        out.append("- 全篇极性配比（新 -3..+3；正面 >0 / 中性 =0 / 负面 <0，未标注不计）：")
        for r in gp["rows"]:
            if r.get("status") == "off":
                continue
            out.append(f"  - {r.get('label')}：{r.get('target')}% → {r.get('actual')}%（命中 {r.get('count', 0)} 次）")
        if gp.get("unrated"):
            average = gp.get("average")
            out.append(f"  - 未标注 {gp.get('unrated')} 次不进入分母；已标定均值 {'—' if average is None else average}。")
    out.append("- 角色倾向（按新数值极性；null 不计）：")
    for c in workbench.get("characters") or []:
        if not c.get("enabled"):
            out.append(f"  - {c.get('title')}：未启用")
            continue
        if c.get("empty") or not c.get("totalRated"):
            out.append(f"  - {c.get('title')}：暂无已标定词次，不作达成度判定。")
            continue
        rr = " / ".join(f"{r.get('label')} {r.get('target')}%→{r.get('actual')}%" for r in c.get("rows", []) if r.get("status") != "off")
        out.append(f"  - {c.get('title')}（{STATUS_LABELS.get(c.get('status'), c.get('status'))}）：{rr}；{c.get('totalHits', 0)} 个已标定词次")
    out.append("- 场景倾向：")
    if workbench.get("scenes"):
        for s in workbench["scenes"]:
            if s.get("empty") or not s.get("totalRated"):
                out.append(f"  - {s.get('title')}：暂无已标定词次，不作达成度判定。")
                continue
            rr = " / ".join(f"{r.get('label')} {r.get('target')}%→{r.get('actual')}%" for r in s.get("rows", []) if r.get("status") != "off")
            out.append(f"  - {s.get('title')}（第 {'、'.join(str(x+1) for x in s.get('paragraphIndexes', []))} 段，{STATUS_LABELS.get(s.get('status'), s.get('status'))}）：{rr}；{s.get('totalHits', 0)} 个词次")
    else:
        out.append("  - 未检出由新标签环境/非视觉感官词触发的场景片段。")
    tm = workbench.get("tendencyMeta") or {}
    out.append(f"  - 未归属已标定词次 {tm.get('unattributedCount', 0)} 个，不计入任何角色。")
    sd = workbench.get("sentenceDiversity") or {}
    out.append(f"- 句式变化：{'启用' if sd.get('enabled') else '未启用'}；窗口 {sd.get('windowSize')} 句、同类句式最多 {sd.get('maxRepeat')} 次；{sd.get('detail', '')}")
    rep = workbench.get("repetition") or {}
    out.append(f"- 词语重复限制：占比阈值 {rep.get('share', {}).get('limit')}%（{'启用' if rep.get('share', {}).get('enabled') else '停用'}）、次数阈值 {rep.get('count', {}).get('limit')} 次（{'启用' if rep.get('count', {}).get('enabled') else '停用'}）；总命中 {rep.get('totalHits')} 词次。")
    flagged = [x for x in (rep.get("topWords") or []) if x.get("overShare") or x.get("overCount")]
    if flagged:
        out.append("  - 超限：" + "、".join(f"{x['word']}（{x['count']} 次，{x['share']}%）" for x in flagged))
    out.append("")
    return out


def prompt_lines(workbench: Any) -> list[str]:
    """给 v1.7 AI Prompt 用：保留作者目标和可核算事实，不把达成度当文学评价。"""
    if not isinstance(workbench, dict):
        return []
    score = workbench.get("score")
    score_text = "—" if score is None else str(score)
    out = ["", "## 作者工作台：自设目标与达成度", "",
           f"- 综合达成度 {score_text} 分（{workbench.get('verdictLabel', '')}）；只表示与作者目标的一致度，绝对不是文学质量评价，不得改用或捏造别的总分。",
           "- " + str(workbench.get("methodNote", ""))]
    comp = workbench.get("composition") or {}
    if comp.get("rows"):
        out.append("- 笔墨配比：" + "；".join(f"{r.get('label')} 目标{r.get('target')}%→实测{r.get('actual')}%（{int(r.get('diff') or 0):+d}pp，{STATUS_LABELS.get(r.get('status'), r.get('status'))}）" for r in comp["rows"] if r.get("status") != "off"))
    gp = workbench.get("globalPolarity") or {}
    if gp.get("rows"):
        out.append("- 全篇极性配比（新 −3..+3 数值）：" + "；".join(f"{r.get('label')} 目标{r.get('target')}%→实测{r.get('actual')}%（{r.get('count', 0)}次，{STATUS_LABELS.get(r.get('status'), r.get('status'))}）" for r in gp["rows"] if r.get("status") != "off") + f"；未标注 {gp.get('unrated', 0)} 次不计。")
    out.append("- 角色倾向（只按新数值极性分正/中/负；null 不计）：")
    for c in workbench.get("characters") or []:
        if c.get("enabled"):
            if c.get("empty") or not c.get("totalRated"):
                out.append(f"  - {c.get('title')}：暂无已标定词次，不作达成度判定。")
                continue
            out.append(f"  - {c.get('title')}：目标 " + " / ".join(f"{r.get('label')}{r.get('target')}%" for r in c["rows"] if r.get("status") != "off") + "；实测 " + " / ".join(f"{r.get('label')}{r.get('actual')}%(命中{r.get('count',0)})" for r in c["rows"] if r.get("status") != "off") + f"；{STATUS_LABELS.get(c.get('status'), c.get('status'))}。")
    if workbench.get("scenes"):
        out.append("- 场景倾向：")
        for s in workbench["scenes"]:
            if s.get("empty") or not s.get("totalRated"):
                out.append(f"  - {s.get('title')}（第{'、'.join(str(x+1) for x in s.get('paragraphIndexes', []))}段）：暂无已标定词次，不作达成度判定。")
                continue
            out.append(f"  - {s.get('title')}（第{'、'.join(str(x+1) for x in s.get('paragraphIndexes', []))}段）：" + " / ".join(f"{r.get('label')}{r.get('target')}%→{r.get('actual')}%" for r in s["rows"] if r.get("status") != "off") + f"；{STATUS_LABELS.get(s.get('status'), s.get('status'))}。")
    out.append("- 句式变化：" + f"窗口{sd_val(workbench,'windowSize','—')}句、同类句式最多{sd_val(workbench,'maxRepeat','—')}次；{sd_val(workbench,'detail','')}")
    rep = workbench.get("repetition") or {}
    out.append(f"- 词语重复限制：占比上限 {rep.get('share', {}).get('limit')}%，次数上限 {rep.get('count', {}).get('limit')}；" + ("；".join(f"超限词 {x['word']} {x['count']}次/{x['share']}%" for x in rep.get("topWords", []) if x.get("overShare") or x.get("overCount")) or "无超限词。"))
    out.append("- 请按作者目标逐项复核偏差：可以解释造成偏差的词句与写法，给出可选的调整对照，但不要为了追分擅自改变人物、情节或叙述视角；明确区分「结构性偏差」与「作者有意为之」。")
    return out


def sd_val(workbench: dict, key: str, default: Any = None) -> Any:
    sd = workbench.get("sentenceDiversity") if isinstance(workbench, dict) else {}
    return (sd or {}).get(key, default)
