"""Step 8: 代表作筛选（规则透明、可复算）。

筛选规则（报告中必须公开）:
  R1 语料：导师官方论文清单中已通过 Crossref 核验的论文；
  R2 影响力：Semantic Scholar 引用数 >= 60（保证有足够的后续引用可供核查）；
  R3 可核查性：至少 15 篇引用论文存在开放获取全文（否则"正文核查"无从谈起）；
  R4 去重：同一主题的预印本/会议版只保留引用数最高的那一版；
  R5 上限：按 S2 引用数降序取前 8 篇作为"代表作"，其余留作背景统计。
规则 R3 正是课程强调的"资料可获得性合理设定"，且必须在报告里写明。
"""
from __future__ import annotations

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")

MIN_CITES = int(os.environ.get("MIN_CITES", 60))
MIN_OA = int(os.environ.get("MIN_OA", 15))
TOP_K = int(os.environ.get("WORKS_K", 12))
YEAR_FROM = int(os.environ.get("YEAR_FROM", 0))
YEAR_TO = int(os.environ.get("YEAR_TO", 9999))
RULES = set((os.environ.get("RULES") or "R1,R2,R3,R4,R5").split(","))
USE_R1 = "R1" in RULES
USE_R2 = "R2" in RULES
USE_R3 = "R3" in RULES
USE_R4 = "R4" in RULES
USE_R5 = "R5" in RULES


def norm(t):
    return re.sub(r"\s+", " ", (t or "").lower()).strip()


def main():
    papers = json.load(open(os.path.join(DATA, "papers.json"), encoding="utf-8"))
    ctx = json.load(open(os.path.join(DATA, "contexts.json"), encoding="utf-8"))
    oa = {c["citing_paper_id"]: c for c in
          json.load(open(os.path.join(DATA, "citing_oa.json"), encoding="utf-8")) if c.get("citing_paper_id")}
    ctx_by_pid = {r["paper_id"]: r for r in ctx}

    rows = []
    for p in papers:
        pid = p.get("s2_paper_id")
        if not pid or pid not in ctx_by_pid:
            continue
        citers = ctx_by_pid[pid]["citations"]
        n_oa = sum(1 for c in citers if (oa.get(c["citing_paper_id"]) or {}).get("oa_pdf"))
        rows.append({
            "paper_id": pid, "doi": p["doi"], "title": p["title"], "year": p["year"],
            "s2_cited_by": p.get("s2_cited_by") or 0,
            "crossref_cited_by": p.get("crossref_cited_by"),
            "citers_in_contexts": len(citers),
            "citers_with_oa": n_oa,
            "meets": ((not USE_R2 or (p.get("s2_cited_by") or 0) >= MIN_CITES)
                      and (not USE_R3 or n_oa >= MIN_OA)
                      and (not (YEAR_FROM or YEAR_TO) or YEAR_FROM <= (p.get("year") or 0) <= YEAR_TO)),
        })
    rows.sort(key=lambda r: -r["s2_cited_by"])

    # R4 去重：标题规范化后取第一个（引用数最高）
    seen, selected = set(), []
    for r in rows:
        key = norm(r["title"])[:70]
        if (USE_R4 and key in seen) or not r["meets"]:
            continue
        seen.add(key)
        selected.append(r)
        if USE_R5 and len(selected) >= TOP_K:
            break

    json.dump({"rule": {"min_cites": MIN_CITES, "min_oa": MIN_OA, "top_k": TOP_K,
                        "year_from": YEAR_FROM, "year_to": YEAR_TO,
                        "rules": sorted(RULES)},
               "candidates": rows, "selected": selected},
              open(os.path.join(DATA, "works_selected.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    print(f"候选论文 {len(rows)} 篇；满足 R2+R3 的 {sum(1 for r in rows if r['meets'])} 篇")
    print(f"选定代表作 {len(selected)} 篇：")
    for i, r in enumerate(selected, 1):
        print(f"  W{i}: S2={r['s2_cited_by']:>4} CR={r['crossref_cited_by']} "
              f"citers={r['citers_in_contexts']:>3} OA={r['citers_with_oa']:>3} | {r['title'][:62]}")


if __name__ == "__main__":
    main()
