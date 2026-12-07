"""Step 10: 生成结构化证据表 + 引用性质判定 + 自主决策轨迹。

课程对"证据"的要求非常具体：每条判断都要能通过证据编号回查到原文片段与大致位置，
并且要把"核查状态"与"引用性质"分开。本脚本据此产出三个东西：

  output/证据表.csv / evidence.json   一行一条证据（E01…），字段见下
  output/过程记录_trace.jsonl          每一步决策的触发证据、动作、结果（可审计）
  output/覆盖统计.md                   语料、检索、正文核查、过滤各环节的数量与比例

引用性质（role）标签，严格对应课程给的分类：
  method_adopt  方法采用      method_extend 方法扩展
  resource_reuse 数据/工具复用  baseline 基线对比
  praise        正面评价（无采用） background 背景提及
  negative      负向/局限批评    unknown 用途未知（含缺全文、片段未核对）
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
RES = os.path.join(HERE, "..", "results")
OUT = os.path.join(HERE, "..", "output")
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, HERE)

FAME_TITLE = {
    "图灵奖": "图灵奖得主", "ACL Fellow": "ACL Fellow", "ISCA Fellow": "ISCA Fellow",
    "IEEE Fellow": "IEEE Fellow", "ACL 前主席": "ACL 前主席", "Kaldi": "Kaldi 作者",
    "ESPnet": "ESPnet 作者",
}

ADOPT = [r"\bwe (?:use|employ|adopt|apply|leverage|utilize|build on|built on)\b",
         r"\bbased on\b", r"\bfollow(?:ing)? (?:the )?(?:approach|method|framework|work)\b",
         r"\binspired by\b", r"\busing (?:the )?(?:approach|method|framework)\b"]
EXTEND = [r"\bextend", r"\bimprov(?:e|ed|ing) (?:up)?on\b", r"\bgeneraliz", r"\benhance",
          r"\bfurther (?:develop|work)\b", r"\bmodif(?:y|ied)"]
RESOURCE = [r"\bdataset\b", r"\bcorpus\b", r"\btoolkit\b", r"\bcode\b", r"\brelease"]
BASELINE = [r"\bbaseline\b", r"\bcompar(?:e|ed|ison) (?:with|to)\b", r"\boutperform"]
PRAISE = [r"\beffective\b", r"\bsuperior\b", r"\bstate[- ]of[- ]the[- ]art\b", r"\bsota\b",
          r"\bsignificant(?:ly)? improv", r"\bexcellent\b", r"\bpromising\b", r"\bstrong\b",
          r"\bwell suited\b", r"\badvantages?\b", r"\bachiev(?:e|ed|es) good\b"]
NEGATIVE = [r"\bfail", r"\blimited\b", r"\bworse\b", r"\bsuffer", r"\bdegrad",
            r"\bshortcoming", r"\bdrawback", r"\bcannot\b", r"\bdoes not\b"]
BACKGROUND = [r"\bprevious(?:ly)?\b", r"\brelated work\b", r"\bsurvey\b", r"\bet al\.\s*\[\d+\]"]

LLM_ROLE = """判断下面这段"引用者论文正文"对被引论文的使用方式。
被引论文: {cited}
引用者论文: {citing}
正文片段:
\"\"\"{window}\"\"\"

只输出 JSON：{{"role":"method_adopt|method_extend|resource_reuse|baseline|praise|background|negative|unknown",
"evidence":"原样摘录不超过80字的片段","reason":"一句话"}}
判定口径：method_adopt=把该工作的方法/模型/框架用于自己的系统；method_extend=在其基础上改进扩展；
resource_reuse=只用了其数据/工具/代码；baseline=仅作对比基线；praise=有明确正面评价但未采用；
background=相关工作罗列或背景交代；negative=指出缺陷或劣势；unknown=片段不足以判断。
不得编造片段里没有的内容。"""


def role_rules(text: str) -> str:
    t = (text or "").lower()
    if not t.strip():
        return "unknown"
    if any(re.search(p, t) for p in NEGATIVE):
        return "negative"
    if any(re.search(p, t) for p in EXTEND):
        return "method_extend"
    if any(re.search(p, t) for p in ADOPT):
        return "method_adopt"
    if re.search(r"\bdataset\b|\bcorpus\b|\btoolkit\b", t) and not re.search(r"\bmethod\b|\bmodel\b", t):
        return "resource_reuse"
    if any(re.search(p, t) for p in BASELINE):
        return "baseline"
    if any(re.search(p, t) for p in PRAISE):
        return "praise"
    if any(re.search(p, t) for p in BACKGROUND):
        return "background"
    return "unknown"


def main():
    works = json.load(open(os.path.join(DATA, "works_selected.json"), encoding="utf-8"))["selected"]
    wmap = {f"W{i}": w for i, w in enumerate(works, 1)}
    checks = json.load(open(os.path.join(DATA, "fulltext_checks.json"), encoding="utf-8"))
    cls = {x["citing_paper_id"]: x for x in
           json.load(open(os.path.join(RES, "citations_classified.json"), encoding="utf-8"))
           if x.get("citing_paper_id")}

    import deepseek_client as ds

    # LLM 兜底判定结果按条目缓存：同一份输入多次运行必须得到同一份证据表。
    # （实测 temperature=0 时仍会有 ±1 条标签漂移，因此必须把首次判定固化下来，
    #  并把这种不稳定性写进报告的局限里。）
    # LLM 兜底判定结果按条目缓存：同一份输入多次运行必须得到同一份证据表。
    # 缓存统一放在主项目 02 下（所有目标共用），可用 CITATION_LLM_CACHE 覆盖。
    def _project_root():
        p = HERE
        for _ in range(6):
            p = os.path.dirname(p)
            if os.path.exists(os.path.join(p, ".citation_agent_root")):
                return p
        p = HERE
        for _ in range(6):
            p = os.path.dirname(p)
            if os.path.basename(p) == "02_著名学者引用智能体":
                return p
        return None
    _root = _project_root()
    _shared = os.path.join(_root, "data", "llm_role_cache.json") if _root else None
    llm_cache_path = os.environ.get("CITATION_LLM_CACHE") or (
        _shared if _shared and os.path.isdir(os.path.dirname(_shared))
        else os.path.join(DATA, "llm_role_cache.json"))
    llm_cache = json.load(open(llm_cache_path, encoding="utf-8")) if os.path.exists(llm_cache_path) else {}

    n_llm = 0
    for r in checks:
        # 关键规则：没有读到正文，就只能是"用途未知"。
        # 绝不能拿 Semantic Scholar 的片段代替正文来判"方法采用"——那正是课程禁止的"脱离原文"。
        if r["status"] in ("download_failed", "parse_failed"):
            r.update(role="unknown", role_method="no_fulltext")
            continue
        if r["match"] == "none":          # 读到正文但定位不到引用句
            r.update(role="unknown", role_method="no_match")
            continue
        # 句子必须带引用标记，否则不把邻近句的评价算到被引论文头上
        if not r.get("has_marker"):
            r.update(role="unknown", role_method="no_citation_marker")
            continue
        # 参考文献级核验：标记指向的文献不是被引论文 -> 直接降级（GROBID 思路的轻量实现）
        if r.get("bib_check") == "mismatch":
            r.update(role="unknown", role_method="bib_mismatch")
            continue
        base = r.get("sentence") or r.get("window") or ""
        role = role_rules(base)
        r["role"] = role
        r["role_method"] = "rule"
        # 规则判不出、但正文已核到的，交给 LLM 按固定 schema 复核
        if role == "unknown" and r["status"] == "checked" and r.get("window"):
            key = f"{r['work']}|{r['citing_paper_id']}"
            if key in llm_cache:
                d = llm_cache[key]
                r["role"] = d.get("role", "unknown")
                r["role_method"] = "rule+llm(cached)"
                r["llm_evidence"] = (d.get("evidence") or "")[:200]
                continue
            try:
                q = LLM_ROLE.format(cited=(r["work_title"] or "")[:110],
                                    citing=(r["citing_title"] or "")[:110],
                                    window=r["window"][:1200])
                resp = ds.answer("deepseek-flash", q, temperature=0)
                m = re.search(r"\{.*\}", resp["content"], re.S)
                d = json.loads(m.group(0)) if m else {}
                if d.get("role") in ("method_adopt", "method_extend", "resource_reuse", "baseline",
                                     "praise", "background", "negative", "unknown"):
                    r["role"] = d["role"]
                    r["role_method"] = "rule+llm"
                    r["llm_evidence"] = (d.get("evidence") or "")[:200]
                    n_llm += 1
                    llm_cache[key] = {"role": d["role"],
                                      "evidence": d.get("evidence") or "",
                                      "reason": d.get("reason") or ""}
            except Exception:
                pass

    json.dump(llm_cache, open(llm_cache_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # 身份与头衔
    for r in checks:
        x = cls.get(r["citing_paper_id"]) or {}
        fa = x.get("famous_author") or {}
        r["famous_name"] = fa.get("name")
        r["famous_h"] = fa.get("h_index")
        r["famous_verified"] = bool(x.get("famous_verified"))
        r["self_citation"] = bool(x.get("self_citation"))
        titles = [v for k, v in FAME_TITLE.items() if any(k in s for s in (fa.get("reasons") or []))]
        r["famous_title"] = "; ".join(sorted(set(titles))) or ("高被引学者" if fa else "")

    # 人工复核修正（逐条读原文后修正，理由写在 data/manual_fixes.json）
    mf = {}
    mfp = os.path.join(DATA, "manual_fixes.json")
    if os.path.exists(mfp):
        for f in json.load(open(mfp, encoding="utf-8"))["fixes"]:
            mf[(f["work"], f["citing_paper_id"])] = f
    n_fix = 0
    for r in checks:
        f = mf.get((r["work"], r["citing_paper_id"]))
        if f:
            r["auto_role"] = r["role"]
            r["role"] = f["role"]
            r["manual_fix"] = True
            r["fix_reason"] = f["reason"]
            r["role_method"] = "manual"
            n_fix += 1
        else:
            r["manual_fix"] = False
    print(f"人工修正 {n_fix} 条")

    # 证据强度：只有"读到正文且精确/部分命中"才算强证据；
    # 按作者扩展定位得到的句子可能只是参考文献条目，降为弱证据，不进入结论统计。
    for r in checks:
        r["strength"] = ("强" if (r["status"] == "checked" and r["match"] in ("exact", "partial"))
                         else ("弱" if r["match"] == "author_only" else "无"))
        r["counts_as_positive"] = bool(r["role"] in ("method_adopt", "method_extend", "praise")
                                       and r["strength"] == "强")

    # 证据编号：按代表作、是否正向实质、匹配质量排序
    order = {"method_adopt": 0, "method_extend": 0, "praise": 1, "baseline": 2,
             "resource_reuse": 2, "background": 3, "negative": 4, "unknown": 5}
    checks.sort(key=lambda r: (r["work"], not r.get("counts_as_positive"), not r["famous_verified"],
                               order.get(r["role"], 9), -(r.get("citing_year") or 0)))
    for i, r in enumerate(checks, 1):
        r["evidence_id"] = f"E{i:03d}"

    json.dump(checks, open(os.path.join(OUT, "evidence.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    with open(os.path.join(OUT, "证据表.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["证据编号", "代表作", "引用论文", "引用年", "引用者(第一作者)", "知名学者",
                    "身份核验", "引用性质", "证据强度", "参考文献核验", "人工修正", "原文短引",
                    "位置(页)", "小节", "正文命中方式", "核查状态", "来源链接", "所读版本", "置信度"])
        for r in checks:
            authors = r.get("citing_authors") or []
            first = authors[0]["name"] if authors else ""
            conf = "高" if (r["match"] == "exact" and r["status"] == "checked") else \
                   ("中" if r["status"] == "checked" else ("低" if r["status"] == "download_failed" else "中低"))
            w.writerow([r["evidence_id"], r["work"], r.get("citing_title"), r.get("citing_year"),
                        first,
                        (r.get("famous_name") or "") + (f"（{r['famous_title']}）" if r.get("famous_title") else ""),
                        "Crossref 作者列表命中" if r.get("famous_verified") else ("自引" if r.get("self_citation") else "未核验为知名学者"),
                        r["role"],
                        r.get("strength", ""),
                        {"match": "标记指向被引论文", "mismatch": "标记指向其他文献（已降级）",
                         "unresolved": "条目未解析", "no_reflist": "无参考文献段",
                         "no_marker": "无数字标记", "no_text": "无正文"}.get(r.get("bib_check"), ""),
                        ("是：" + (r.get("fix_reason") or "")[:80]) if r.get("manual_fix") else "否",
                        (r.get("quote") or "")[:160].replace("\n", " "),
                        r.get("page") or "",
                        r.get("section") or "",
                        {"exact": "片段精确命中", "partial": "片段部分命中",
                         "author_only": "按作者+年份扩展定位", "none": "未命中"}.get(r["match"], ""),
                        {"checked": "正文已核查", "checked_no_match": "正文已读但未定位到引用",
                         "download_failed": "缺全文（仅数据库记录）",
                         "parse_failed": "正文解析失败"}.get(r["status"], ""),
                        r.get("oa_pdf"), r.get("fetch_url"),
                        conf])

    # ---- 覆盖统计 ----
    st = Counter(r["status"] for r in checks)
    mt = Counter(r["match"] for r in checks)
    ro = Counter(r["role"] for r in checks)
    pos_roles = {"method_adopt", "method_extend", "praise"}
    by_work = defaultdict(Counter)
    for r in checks:
        by_work[r["work"]][r["status"]] += 1
        by_work[r["work"]]["positive" if r.get("counts_as_positive") else "other"] += 1

    lines = ["# 覆盖统计（自动生成）\n",
             "## 1. 正文核查覆盖\n",
             "| 代表作 | 待核查 | 正文已核查 | 缺全文 | 未定位 | 正向实质 |",
             "|---|---:|---:|---:|---:|---:|"]
    for w in sorted(by_work):
        c = by_work[w]
        lines.append(f"| {w} | {sum(c[k] for k in ('checked','checked_no_match','download_failed','parse_failed'))} | "
                     f"{c['checked']} | {c['download_failed']} | {c['checked_no_match']} | {c['positive']} |")
    tot = len(checks)
    lines += ["", f"- 参与核查的引用论文：**{tot}** 篇",
              f"- 正文成功获取并核查：**{st['checked']}**（{st['checked']/tot:.1%}）",
              f"- 正文已读但未定位到引用句：**{st['checked_no_match']}**",
              f"- 缺全文（出版社拦截/仅数据库记录）：**{st['download_failed']}**（{st['download_failed']/tot:.1%}）",
              f"- 命中方式：精确 {mt['exact']}，部分 {mt['partial']}，按作者扩展定位 {mt['author_only']}，未命中 {mt['none']}",
              "", "## 2. 引用性质分布", "",
              "| 性质 | 数量 |", "|---|---:|"]
    for k, v in ro.most_common():
        lines.append(f"| {k} | {v} |")
    lines += ["", f"- 正向实质（方法采用/扩展/明确正面评价，且正文强命中）："
                  f"**{sum(1 for r in checks if r.get('counts_as_positive'))}** 条",
              f"- 其中知名学者（经 Crossref 核验）："
              f"**{sum(1 for r in checks if r.get('famous_verified') and r.get('counts_as_positive'))}** 条",
              f"- 弱证据（仅按作者扩展定位，可能落在参考文献里，不计入结论）："
              f"**{sum(1 for r in checks if r.get('strength') == '弱')}** 条",
              "", "## 3. 参考文献级核验（吸收 GROBID 思路的轻量实现）", "",
              "| 结果 | 数量 | 含义 |", "|---|---:|---|"]
    bib_cn = {"match": "句子里的 [n] 确实指向被引论文", "mismatch": "指向其他文献，已降级为用途未知",
              "unresolved": "编号解析不到条目", "no_reflist": "全文无参考文献段",
              "no_marker": "无数字标记（作者-年份制）", "no_text": "无正文"}
    bc = Counter(r.get("bib_check") for r in checks)
    for k, v in bc.most_common():
        lines.append(f"| {k} | {v} | {bib_cn.get(k, '')} |")
    open(os.path.join(OUT, "覆盖统计.md"), "w", encoding="utf-8").write("\n".join(lines))

    print("证据表:", len(checks), "条 | LLM 复核:", n_llm)
    print("状态:", dict(st))
    print("性质:", dict(ro))
    print("已写 output/证据表.csv, output/evidence.json, output/覆盖统计.md")


if __name__ == "__main__":
    main()
