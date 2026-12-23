# -*- coding: utf-8 -*-
"""G3 固定语料 W3/W4：ENG-09 / ENG-10 / ENG-11 / DOC-02（引擎 4.2.0）。

- ENG-09 hitWordChars：demo 真实命中字数（spans.marks 按字符去重）与归属区覆盖字数分离；
  跨类同词按字符去重但命中次数仍分别计入；旧报告缺少 hitWordChars 时回退重算 / 明确标注。
- ENG-10 sentence_diversity 滑窗合并：逐窗明细保留（violations 仍是 9 + 11），
  issue 按句式 / 句首锚点各合并为 1 条（demo 3 → 2 条），title / detail / windowCount / lineCount 可追溯。
- ENG-11 中文弯单引号 ‘’ 对白：顶层可识别；嵌套在 “” / ‘’ 内只计外层一次；
  ASCII 撇号（It’s / Don’t）不参与配对；原有四类引号 “”「」『』"" 不回归。
- DOC-02：非正式表达示例按句 / 引号边界截取（不截半句）；复用超限的候选列表
  （近义建议）在 repetition items、issue detail、prompt、markdown 中统一为完整 5 项。
"""
from __future__ import annotations

import json
import unittest

from backend import engine, samples

CREATED_AT = "2026-01-02T03:04:05"
REPORT_ID = "rep_g3_w3w4"

_LEXICON = None
_DEMO = None


def _lex():
    global _LEXICON
    if _LEXICON is None:
        _LEXICON = samples.default_lexicon()
    return _LEXICON


def _demo():
    global _DEMO
    if _DEMO is None:
        _DEMO = engine.analyze(
            samples.build_demo_project(), _lex(), report_id=REPORT_ID, created_at=CREATED_AT
        )
    return _DEMO


def _analyze(article, characters=None, **overrides):
    project = samples.build_demo_project()
    project["article"] = article
    if characters is not None:
        project["characters"] = characters
    for key, value in overrides.items():
        project[key] = value
    return engine.analyze(project, _lex(), report_id="rep_g3_w3w4_case", created_at=CREATED_AT)


def _fresh(obj):
    return json.loads(json.dumps(obj, ensure_ascii=False))


def _legacy(report):
    """构造旧报告视图，验证旧报告的兼容导出；新报告只走七维口径。"""
    view = _fresh(report)
    view["facets"] = None
    view["aiPrompt"] = engine.build_ai_prompt(view)
    view["markdown"] = engine.build_markdown(view)
    return view


def _mark_entries(report):
    rows = []
    for paragraph_index, paragraph in enumerate(report["paragraphs"]):
        for span in paragraph["spans"]:
            for mark in span["marks"]:
                rows.append((paragraph_index, span["kind"], mark))
    return rows


class Eng09HitWordCharsTests(unittest.TestCase):
    """ENG-09：hitWordChars 是词库真实命中字数，不等于归属区覆盖字数。"""

    def test_demo_hit_word_chars_exact_and_consistent_with_shares_prompt_markdown(self):
        demo = _demo()
        hit = demo["hitWordChars"]
        self.assertEqual(
            hit,
            {"dialogue": 45, "narration": 12, "action": 66, "modality": 50, "scene": 45, "total": 218},
        )
        self.assertEqual(sum(hit[k] for k in engine.ELEMENT_KEYS), hit["total"])
        shares = {s["key"]: s for s in demo["shares"]}
        self.assertEqual({k: shares[k]["hitWordChars"] for k in engine.ELEMENT_KEYS}, {k: hit[k] for k in engine.ELEMENT_KEYS})
        self.assertEqual(
            {k: shares[k]["matchedChars"] for k in engine.ELEMENT_KEYS},
            {"dialogue": 582, "narration": 136, "action": 175, "modality": 73, "scene": 111},
        )
        for key in engine.ELEMENT_KEYS:
            self.assertLessEqual(shares[key]["hitWordChars"], shares[key]["matchedChars"], key)
        # 归属区覆盖字数合计 1077；词库命中 106 处、真实命中字数 218 —— 三个口径互不冒充。
        self.assertEqual(sum(s["matchedChars"] for s in demo["shares"] if s["enabled"]), 1077)
        self.assertEqual(demo["stats"]["totalHits"], 106)
        self.assertNotEqual(hit["total"], demo["stats"]["totalHits"])
        # prompt：覆盖字数与真实命中字数分两行并列。
        legacy = _legacy(demo)
        prompt = legacy["aiPrompt"]
        self.assertIn(
            "- 要素归属区覆盖字数（配比归一用）：对话 582、旁白 136、动作描写 175、情态描写 73、场景描写 111（合计 1077）",
            prompt,
        )
        self.assertIn(
            "- 词库真实命中字数（spans.marks 按字符去重）：对话 45、旁白 12、动作描写 66、情态描写 50、场景描写 45（合计 218）",
            prompt,
        )
        # markdown：要素配比表新增「词库命中字数」列，与 hitWordChars 同源。
        md = legacy["markdown"]
        self.assertIn("| 要素 | 目标 | 实测 | 偏差 | 归属区覆盖字数 | 词库命中字数 | 判定 | 说明 |", md)
        self.assertIn("| 对话 | 55% | 54% | -1pp | 582 | 45 | 通过 | 目标 55% · 实测 54% |", md)
        self.assertIn("| 旁白 | 15% | 13% | -2pp | 136 | 12 | 通过 | 目标 15% · 实测 13% |", md)
        self.assertIn("| 动作描写 | 15% | 16% | +1pp | 175 | 66 | 通过 | 目标 15% · 实测 16% |", md)
        self.assertIn("| 情态描写 | 6% | 7% | +1pp | 73 | 50 | 通过 | 目标 6% · 实测 7% |", md)
        self.assertIn("| 场景描写 | 9% | 10% | +1pp | 111 | 45 | 通过 | 目标 9% · 实测 10% |", md)
        self.assertIn("「词库命中字数」为 spans.marks 按字符去重的真实命中字数。", md)

    def test_cross_category_same_word_dedupes_chars_but_hits_count_per_category(self):
        # 「忏悔」内置词库同时属 emotion 与 imagery：每处文字命中 2 条词条（totalHits 计 2 次），
        # 但 hitWordChars 按字符去重只算 2 个字。
        article = "林夏说：“我忏悔，我忏悔。”\n林夏忏悔。"
        report = _analyze(article, characters=[{"name": "林夏", "aliases": []}])
        self.assertEqual(report["stats"]["totalHits"], 6)
        self.assertEqual(report["stats"]["categoryHits"]["emotion"], 3)
        self.assertEqual(report["stats"]["categoryHits"]["imagery"], 3)
        hit = report["hitWordChars"]
        self.assertEqual(
            hit,
            {"dialogue": 4, "narration": 2, "action": 0, "modality": 0, "scene": 0, "total": 6},
        )
        rows = _mark_entries(report)
        self.assertEqual(len(rows), 6)
        # 文字层面只有 3 个位置（对白 2 处 + 旁白 1 处），每个位置 2 条词条 mark。
        positions = {(p, m["start"], m["end"]) for p, _, m in rows}
        self.assertEqual(len(positions), 3)
        self.assertEqual(sum(1 for _, kind, _ in rows if kind == "dialogue"), 4)
        self.assertEqual(sum(1 for _, kind, _ in rows if kind == "narration"), 2)
        share_hit = {s["key"]: s["hitWordChars"] for s in report["shares"]}
        self.assertEqual((share_hit["dialogue"], share_hit["narration"]), (4, 2))
        share_matched = {s["key"]: s["matchedChars"] for s in report["shares"]}
        self.assertEqual((share_matched["dialogue"], share_matched["narration"]), (10, 9))

    def test_old_report_fallback_recompute_shares_and_explicit_note(self):
        demo = _demo()
        stripped = _fresh(demo)
        stripped["facets"] = None
        stripped.pop("hitWordChars")
        for share in stripped["shares"]:
            share.pop("hitWordChars", None)
        # 1) 缺 hitWordChars 但保留 paragraphs[*].spans[*].marks → 重算得到同一结果。
        self.assertEqual(engine._report_hit_word_chars(stripped), demo["hitWordChars"])
        prompt = engine.build_ai_prompt(stripped)
        self.assertIn(
            "- 词库真实命中字数（spans.marks 按字符去重）：对话 45、旁白 12、动作描写 66、情态描写 50、场景描写 45（合计 218）",
            prompt,
        )
        md = engine.build_markdown(stripped)
        self.assertIn("| 对话 | 55% | 54% | -1pp | 582 | 45 | 通过 |", md)
        # 2) 只有 shares[*].hitWordChars → 从 shares 回退。
        shares_only = _fresh(demo)
        shares_only["facets"] = None
        shares_only.pop("hitWordChars")
        shares_only.pop("paragraphs")
        self.assertEqual(engine._report_hit_word_chars(shares_only), demo["hitWordChars"])
        # 3) 两者都没有（旧报告）→ None，prompt / markdown 明确标注，不拿覆盖字数冒充命中字数。
        old = _fresh(shares_only)
        for share in old["shares"]:
            share.pop("hitWordChars", None)
        self.assertIsNone(engine._report_hit_word_chars(old))
        old_prompt = engine.build_ai_prompt(old)
        self.assertIn(
            "旧报告未提供 spans.marks，无法重算（上列覆盖字数仅用于配比归一，不等于命中字数）",
            old_prompt,
        )
        old_md = engine.build_markdown(old)
        self.assertIn("本报告未提供命中明细，无法重算。", old_md)
        self.assertIn("| 对话 | 55% | 54% | -1pp | 582 | — | 通过 |", old_md)
        self.assertIsNone(engine._report_hit_word_chars({}))


class Eng10SentenceDiversityMergeTests(unittest.TestCase):
    """ENG-10：滑窗逐窗检测保留，issue 按句式 / 句首锚点各合并为 1 条（不重复报）。"""

    def test_demo_detection_kept_but_issues_merged_per_pattern(self):
        demo = _demo()
        sd = demo["sentenceDiversity"]
        # 逐窗明细一条不少：pattern 9 窗 + opening 11 窗 = 20 条 violations。
        self.assertEqual(len(sd["patternViolations"]), 9)
        self.assertEqual(len(sd["openingViolations"]), 11)
        self.assertEqual(len(sd["violations"]), 20)
        self.assertEqual(
            [
                (g["patternLabel"], g["windowCount"], g["lineCount"], g["maxCount"], g["firstIndex"], g["lastIndex"])
                for g in sd["patternGroups"]
            ],
            [("名前 · 动作/神态+形容词式", 9, 12, 5, 0, 12)],
        )
        self.assertEqual(
            [
                (g["patternLabel"], g["windowCount"], g["lineCount"], g["maxCount"], g["firstIndex"], g["lastIndex"])
                for g in sd["openingGroups"]
            ],
            [("人物/代词开头式", 11, 15, 5, 1, 15)],
        )
        self.assertEqual(
            sd["detail"],
            "共 13 句对白、2 种句式；5 句滑窗内同一句式超过 2 次，命中 9 个违规窗口，合并为 1 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：12/16 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 11 个违规窗口，合并为 1 条问题。",
        )
        issues = [i for i in demo["issues"] if i["code"] == "sentence_diversity"]
        self.assertEqual(len(issues), 2)
        self.assertEqual(
            [i["title"] for i in issues],
            [
                "句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次（命中 9 个窗口 / 涉及 12 句）",
                "句式多样性不足：「人物/代词开头式」在 5 段内出现 5 次（命中 11 个窗口 / 涉及 15 段）",
            ],
        )
        self.assertEqual([(i["windowCount"], i["lineCount"]) for i in issues], [(9, 12), (11, 15)])
        self.assertEqual([i["paragraphIndex"] for i in issues], [2, 1])
        self.assertEqual([("start" in i, "end" in i) for i in issues], [(True, True), (False, False)])
        self.assertEqual([i["severity"] for i in issues], ["warning", "warning"])
        self.assertTrue(issues[0]["detail"].startswith("第 1–5 句（5 句窗口）中「名前 · 动作/神态+形容词式」出现 5 次，超过上限 2 次。"))
        self.assertIn("共命中 9 个违规窗口，涉及第 1–12 句对白，单窗最多重复 5 次。", issues[0]["detail"])
        self.assertIn("逐窗：第 1–5 句（5 次）、第 2–6 句（5 次）", issues[0]["detail"])
        self.assertTrue(issues[1]["detail"].startswith("第 2–6 段（5 段窗口）中人物名/人称代词开头出现 3 次，超过上限 2 次。"))
        self.assertIn("共命中 11 个违规窗口，涉及第 2–16 段，单窗最多出现 5 次。", issues[1]["detail"])
        # 同源：prompt / markdown 使用合并后的 title 与 detail，不再出现按窗口重复的旧标题。
        legacy = _legacy(demo)
        prompt = legacy["aiPrompt"]
        md = legacy["markdown"]
        self.assertIn("命中 9 个违规窗口，合并为 1 条问题", prompt)
        self.assertIn("命中 11 个违规窗口，合并为 1 条问题", md)
        self.assertIn("### 8. 句式多样性不足：「名前 · 动作/神态+形容词式」在 5 句内重复 5 次（命中 9 个窗口 / 涉及 12 句）", md)
        self.assertNotIn("在 5 句内重复 5 次\n", prompt)

    def test_two_patterns_grouped_separately_and_issue_limit_keeps_both_kinds(self):
        # 单元级：k1 / k2 交替 6 句 → 窗口 0–4 命中 k1（3 次）、窗口 1–5 命中 k2（3 次），各成一组。
        lines = []
        for i in range(6):
            key = "k1" if i % 2 == 0 else "k2"
            lines.append(
                {
                    "patternKey": key,
                    "patternLabel": "甲式" if key == "k1" else "乙式",
                    "text": "甲%d" % i,
                    "paragraphIndex": i,
                    "speaker": "林夏",
                    "_excerpt": "甲%d" % i,
                    "_issueStart": 0,
                    "_issueEnd": 1,
                }
            )
        openings = [{"openingAnchor": "other", "openingLabel": "其他", "openingWord": ""} for _ in range(6)]
        sd = engine._build_sentence_diversity(
            lines,
            {"enabled": True, "windowSize": 5, "maxRepeat": 2},
            paragraphs=["段落%d" % i for i in range(6)],
            openings=openings,
        )
        self.assertEqual(
            [(g["patternLabel"], g["windowCount"], g["lineCount"], g["maxCount"], g["firstIndex"], g["lastIndex"]) for g in sd["patternGroups"]],
            [("甲式", 1, 3, 3, 0, 4), ("乙式", 1, 3, 3, 1, 5)],
        )
        self.assertEqual(sd["openingGroups"], [])
        self.assertEqual(
            sd["detail"],
            "共 6 句对白、2 种句式；5 句滑窗内同一句式超过 2 次，命中 2 个违规窗口，合并为 2 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：0/6 段以人物名或人称代词开头；5 段窗口内人物/代词开头均不超过 2 次。",
        )
        # 端到端：两种句式各违规 1 窗 + 句首锚点 2 窗 → 3 条 issue（2 条句式 + 1 条句首，两类各至少一条）。
        article = "\n".join(
            [
                "林夏低声道：“别走。”",
                "林夏说：“你回来了？”",
                "林夏轻声道：“别走。”",
                "林夏说：“你回来了？”",
                "林夏沉声道：“别走。”",
                "林夏说：“你回来了？”",
            ]
        )
        report = _analyze(article, characters=[{"name": "林夏", "aliases": []}])
        issues = [i for i in report["issues"] if i["code"] == "sentence_diversity"]
        self.assertEqual(len(issues), 3)
        self.assertEqual(
            [i["title"] for i in issues],
            [
                "句式多样性不足：「名前 · 动作/神态式」在 5 句内重复 3 次（命中 1 个窗口 / 涉及 3 句）",
                "句式多样性不足：「名前 · 仅标名式」在 5 句内重复 3 次（命中 1 个窗口 / 涉及 3 句）",
                "句式多样性不足：「人物/代词开头式」在 5 段内出现 5 次（命中 2 个窗口 / 涉及 6 段）",
            ],
        )
        self.assertEqual([(i["windowCount"], i["lineCount"]) for i in issues], [(1, 3), (1, 3), (2, 6)])
        self.assertEqual(
            report["sentenceDiversity"]["detail"],
            "共 6 句对白、2 种句式；5 句滑窗内同一句式超过 2 次，命中 2 个违规窗口，合并为 2 条问题（详见 issues，最多列 3 条）；"
            "句首锚点：6/6 段以人物名或人称代词开头；5 段窗口内人物/代词开头超过 2 次，命中 2 个违规窗口，合并为 1 条问题。",
        )


class Eng11CurlySingleQuoteTests(unittest.TestCase):
    """ENG-11：中文弯单引号 ‘’ 对白顶层识别；嵌套只计外层一次；ASCII 撇号不误配。"""

    def test_top_level_single_curly_quotes_become_dialogue(self):
        report = _analyze("‘你好。’她说。")
        self.assertEqual([(l["text"], l["speaker"]) for l in report["dialogueLines"]], [("你好。", None)])
        report2 = _analyze("林夏说：‘你好。’")
        self.assertEqual([(l["text"], l["speaker"]) for l in report2["dialogueLines"]], [("你好。", "林夏")])
        self.assertEqual(engine._find_quote_pairs("林夏说：‘你好。’"), [(4, 8)])
        self.assertEqual(engine._find_quote_pairs("‘你好。’她说。"), [(0, 4)])

    def test_nested_single_curly_quotes_counted_once_at_outer_level(self):
        # “…” 内嵌 ‘…’：只把外层 “…” 当对白，内层不重复计。
        article = "林夏说：“她低声道：‘走吧。’”"
        self.assertEqual(engine._find_quote_pairs(article), [(4, 15)])
        report = _analyze(article)
        self.assertEqual(len(report["dialogueLines"]), 1)
        self.assertEqual(
            (report["dialogueLines"][0]["text"], report["dialogueLines"][0]["speaker"]),
            ("她低声道：‘走吧。’", "林夏"),
        )
        # ‘…’ 内嵌 “…”：同样只计外层。
        article2 = "林夏说：‘她低声道：“走吧。”’"
        self.assertEqual(engine._find_quote_pairs(article2), [(4, 15)])
        report2 = _analyze(article2)
        self.assertEqual(len(report2["dialogueLines"]), 1)
        self.assertEqual(report2["dialogueLines"][0]["text"], "她低声道：“走吧。”")
        self.assertEqual(report2["dialogueLines"][0]["speaker"], "林夏")
        # 两段对白各自成行，不因嵌套串行。
        report3 = _analyze("林夏说：“甲：‘乙。’”\n周予说：‘丙。’")
        self.assertEqual(
            [(l["text"], l["speaker"]) for l in report3["dialogueLines"]],
            [("甲：‘乙。’", "林夏"), ("丙。", "周予")],
        )

    def test_ascii_apostrophes_do_not_pair_as_quotes(self):
        self.assertEqual(engine._find_quote_pairs("It’s fine. Don’t go."), [])
        self.assertEqual(engine._find_quote_pairs("don’t"), [])
        report = _analyze("林夏说：“It’s fine. Don’t go.”")
        self.assertEqual([(l["text"], l["speaker"]) for l in report["dialogueLines"]], [("It’s fine. Don’t go.", "林夏")])
        report2 = _analyze("林夏说：‘It’s fine. Don’t go.’")
        self.assertEqual([(l["text"], l["speaker"]) for l in report2["dialogueLines"]], [("It’s fine. Don’t go.", "林夏")])
        # 引号外的撇号不产生对白。
        report3 = _analyze("林夏don’t知道。")
        self.assertEqual(report3["dialogueLines"], [])
        # 撇号夹在引号之间也不破坏原四类里的 ASCII 双引号。
        report4 = _analyze('林夏说："It’s fine."')
        self.assertEqual([(l["text"], l["speaker"]) for l in report4["dialogueLines"]], [("It’s fine.", "林夏")])
        # ‘ 后接英文单词时仍是开引号（不能因为后一个字符是 ASCII 字母就整段当撇号跳过）。
        self.assertEqual(engine._find_quote_pairs("他说‘OK’"), [(2, 5)])
        report5 = _analyze("他说‘OK’")
        self.assertEqual([l["text"] for l in report5["dialogueLines"]], ["OK"])
        self.assertEqual(engine._find_quote_pairs("他说：“OK。”"), [(3, 7)])
        self.assertEqual(engine._find_quote_pairs("‘It’s fine.’"), [(0, 11)])
        # 词内左单引号（don‘t）与所有格（林夏’s）仍按撇号跳过。
        self.assertEqual(engine._find_quote_pairs("don‘t"), [])
        self.assertEqual(engine._find_quote_pairs("林夏’s book"), [])

    def test_existing_four_quote_types_still_supported(self):
        cases = [("“", "”"), ("「", "」"), ("『", "』"), ('"', '"')]
        for open_q, close_q in cases:
            article = f"林夏说：{open_q}好。{close_q}"
            self.assertEqual(engine._find_quote_pairs(article), [(4, 7)], article)
            report = _analyze(article)
            self.assertEqual(
                [(l["text"], l["speaker"]) for l in report["dialogueLines"]],
                [("好。", "林夏")],
                article,
            )
        report = _analyze("林夏说：“甲。”\n周予说：「乙。」\n林夏说：『丙。』\n周予说：\"丁。\"")
        self.assertEqual(
            [(l["text"], l["speaker"]) for l in report["dialogueLines"]],
            [("甲。", "林夏"), ("乙。", "周予"), ("丙。", "林夏"), ("丁。", "周予")],
        )


class Doc02ExcerptAndCandidatesTests(unittest.TestCase):
    """DOC-02：示例截到句 / 引号边界；候选（近义建议）在 issue / prompt / markdown 统一。"""

    def test_demo_informal_examples_stop_at_sentence_or_quote_boundary(self):
        demo = _demo()
        features = {f["key"]: f for f in demo["informal"]["features"]}
        modal = features["modal_particles"]["examples"]
        filler = features["filler_words"]["examples"]
        self.assertEqual(modal, ["“嗯，回来了。船晚点了，让你等了这么久。码头的雾…”"])
        self.assertEqual(filler, ["三年前，周予就是从这里坐船走的。"])
        # 旧版按 26 字硬截会停在「…让你等了这么」或「码头的」半句上；现在整段引号闭合，缺省部分用省略号。
        self.assertTrue(modal[0].startswith("“") and modal[0].endswith("”"))
        self.assertIn("码头的雾…”", modal[0])
        self.assertNotIn("让你等了这么”", modal[0])
        for feature in demo["informal"]["features"]:
            for example in feature["examples"]:
                if example.startswith("“"):
                    self.assertTrue(example.endswith("”"), example)
                else:
                    self.assertTrue(example.endswith(("。", "！", "？")), example)
        # prompt / markdown 与报告同源，示例不再截半句。
        legacy = _legacy(demo)
        self.assertIn("例：「“嗯，回来了。船晚点了，让你等了这么久。码头的雾…”」", legacy["aiPrompt"])
        self.assertIn("例：「三年前，周予就是从这里坐船走的。」", legacy["aiPrompt"])
        self.assertIn("| 语气词 / 句末助词 | 1 | 「“嗯，回来了。船晚点了，让你等了这么久。码头的雾…”」 |", legacy["markdown"])
        self.assertIn("| 口头禅 / 填充语 | 1 | 「三年前，周予就是从这里坐船走的。」 |", legacy["markdown"])

    def test_sentence_excerpt_helper_respects_sentence_clause_and_quote_boundaries(self):
        # 整句不超过 26 字：原样返回整句。
        self.assertEqual(engine._sentence_excerpt("林夏说：“短句。”", 6), "林夏说：“短句。”")
        # 长句命中在引号内：保留引号（闭合）并在引号内以省略号收束，总长不超过 limit。
        long_quote = "林夏说：“这是一句非常非常长的对白，长到超过了二十六个字符的上限所以必须截断但是引号一定要闭合才行。”"
        excerpt = engine._sentence_excerpt(long_quote, long_quote.index("非"))
        self.assertEqual(excerpt, "“这是一句非常非常长的对白，长到超过了二十六个字…”")
        self.assertTrue(excerpt.startswith("“") and excerpt.endswith("”"))
        self.assertLessEqual(len(excerpt), 26)
        # 长句命中不在引号内：取包含命中的小句（保留句读），不截半句。
        long_text = "他慢慢地走到窗边坐下，看着窗外的雨停了才开口说话，然后才慢慢转身离开。"
        self.assertEqual(
            engine._sentence_excerpt(long_text, long_text.index("雨")),
            "看着窗外的雨停了才开口说话，",
        )
        # 单个小句仍超 26 字：按 limit 截断并补省略号。
        long_clause = "他看着窗外，沉默了很久很久很久很久很久很久很久很久很久很久很久很久很久很久很久很久。"
        clipped = engine._sentence_excerpt(long_clause, long_clause.index("沉"))
        self.assertEqual(clipped, "沉默了很久很久很久很久很久很久很久很久很久很久很久…")
        self.assertEqual(len(clipped), 26)
        # 引号未闭合：退回按小句 / 整句截断，不补出不存在的闭合引号。
        unbalanced = "他说：“没有闭合的引号里面有很多很多字很多很多字很多很多字很多很多字"
        un = engine._sentence_excerpt(unbalanced, unbalanced.index("没"))
        self.assertTrue(un.endswith("…"))
        self.assertFalse(un.endswith("”"))

    def test_repetition_alternatives_full_five_items_across_issue_prompt_markdown(self):
        project = samples.build_demo_project()
        project["article"] = "林夏的声音很低。" * 12
        project["characters"] = [{"name": "林夏", "aliases": []}]
        report = engine.analyze(project, _lex(), report_id="rep_g3_w3w4_alt", created_at=CREATED_AT)
        expected = ["嗓音", "声响", "响动", "唇角", "唇边"]
        rep = report["repetition"]
        share_over = [i for i in rep["share"]["items"] if i.get("over")]
        count_over = [i for i in rep["count"]["items"] if i.get("over")]
        self.assertEqual([i["word"] for i in share_over], ["声音"])
        self.assertEqual([i["word"] for i in count_over], ["声音"])
        self.assertEqual(share_over[0]["alternatives"], expected)
        self.assertEqual(count_over[0]["alternatives"], expected)
        issues = {i["code"]: i for i in report["issues"] if i["code"] in ("word_repeat_share", "word_repeat_count")}
        self.assertEqual(set(issues), {"word_repeat_share", "word_repeat_count"})
        for code in ("word_repeat_share", "word_repeat_count"):
            self.assertIn("建议替换：嗓音、声响、响动、唇角、唇边。", issues[code]["detail"])
            self.assertNotIn("共 3 个", issues[code]["detail"])
        # prompt 列出全量 5 个（旧版只截前 3 个，与报告 / markdown 不一致）。
        legacy_report = _legacy(report)
        prompt = legacy_report["aiPrompt"]
        self.assertIn(
            "- 单类词频占比：「神态表情·声音」100%（12/12，上限 25%）→ 近义建议：嗓音、声响、响动、唇角、唇边",
            prompt,
        )
        self.assertIn(
            "- 单词重复次数：「神态表情·声音」12 次（上限 10 次）→ 近义建议：嗓音、声响、响动、唇角、唇边",
            prompt,
        )
        md = legacy_report["markdown"]
        self.assertIn("| 神态表情 | 声音 | 名词 | 12 | 12 | 100% | 25% | 超限 | 嗓音、声响、响动、唇角、唇边 |", md)
        self.assertIn("| 神态表情 | 声音 | 名词 | 12 | 10 次 | 超限 | 嗓音、声响、响动、唇角、唇边 |", md)
        self.assertIn("建议替换：嗓音、声响、响动、唇角、唇边。", md)
        # 同源：issue / prompt / markdown 里出现的近义建议完全一致，无截断版本。
        for piece in (issues["word_repeat_share"]["detail"], issues["word_repeat_count"]["detail"], prompt, md):
            self.assertNotIn("唇角、唇边（共", piece)


if __name__ == "__main__":
    unittest.main()
