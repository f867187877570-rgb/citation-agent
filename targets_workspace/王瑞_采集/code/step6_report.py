"""Step 6: 生成"著名学者引用调研"结果表 + 可靠性/全面性指标（Markdown + CSV）。

产物:
  results/著名学者引用清单.csv   一行一条：学者、h-index、被引论文、态度、上下文证据、DOI
  results/调研结果汇总.md         自动生成的事实部分（人工解读写在报告里，不混进自动产物）
"""
from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
RES = os.path.join(HERE, "..", "results")


def pct(a, b):
    return f"{(100.0 * a / b):.1f}%" if b else "-"


def main():
    papers = json.load(open(os.path.join(DATA, "papers.json"), encoding="utf-8"))
    citing = json.load(open(os.path.join(DATA, "citing.json"), encoding="utf-8"))
    cls = json.load(open(os.path.join(RES, "citations_classified.json"), encoding="utf-8"))
    corpus = json.load(open(os.path.join(DATA, "corpus.json"), encoding="utf-8"))

    resolved = [p for p in papers if p.get("doi")]
    # ---- 全面性指标：三源覆盖 ----
    tot_s2 = sum(p.get("s2_cited_by") or 0 for p in resolved)
    tot_cr = sum(p.get("crossref_cited_by") or 0 for p in resolved)
    tot_oc = sum(p.get("opencitations_count") or 0 for p in resolved)
    covered = [p for p in resolved if (p.get("s2_cited_by") or 0) > 0]

    lines = []
    lines.append("# 自动统计结果（由 step6_report.py 生成）\n")
    lines.append("## 1. 语料与数据源覆盖\n")
    lines.append(f"- 导师官方论文清单条目：**{len(corpus)}** 条")
    lines.append(f"- 成功解析到 DOI：**{sum(1 for c in corpus if c.get('doi'))}** 条"
                 f"（{pct(sum(1 for c in corpus if c.get('doi')), len(corpus))}）")
    lines.append(f"- 去重后被引论文：**{len(resolved)}** 篇，其中有引用记录的 **{len(covered)}** 篇")
    lines.append("")
    lines.append("| 数据源 | 统计到的引用总量 | 说明 |")
    lines.append("|---|---:|---|")
    lines.append(f"| Semantic Scholar | {tot_s2} | 含引用上下文，主力判据 |")
    lines.append(f"| Crossref | {tot_cr} | 出版方登记的官方计数 |")
    lines.append(f"| OpenCitations | {tot_oc} | 开放引文库，用于广度补全 |")
    lines.append("")
    lines.append(f"- 抓取到上下文的引用记录：**{len(citing)}** 条（OpenCitations），"
                 f"进入态度判定的引用者 **{len(cls)}** 个")
    lines.append("")

    # 单篇覆盖表
    lines.append("### 单篇论文的引用数（按 Semantic Scholar 排序，Top-20）\n")
    lines.append("| 论文 | 年份 | S2 | Crossref | OpenCitations |")
    lines.append("|---|---|---:|---:|---:|")
    for p in sorted(resolved, key=lambda x: -(x.get("s2_cited_by") or 0))[:20]:
        t = (p.get("title") or "")[:70].replace("|", "/")
        lines.append(f"| {t} | {p.get('year')} | {p.get('s2_cited_by')} | "
                     f"{p.get('crossref_cited_by')} | {p.get('opencitations_count')} |")
    lines.append("")

    # ---- 态度分布 ----
    lines.append("## 2. 引用态度分布\n")
    c_all = Counter(x["label"] for x in cls)
    lines.append("| 态度 | 数量 | 占比 |")
    lines.append("|---|---:|---:|")
    for k in ("positive", "routine", "negative", "unknown"):
        lines.append(f"| {k} | {c_all.get(k,0)} | {pct(c_all.get(k,0), len(cls))} |")
    lines.append("")

    # ---- 著名学者 ----
    fam_all = [x for x in cls if x.get("famous_author")]
    fam_ok = [x for x in fam_all if x.get("famous_verified")]
    fam_self = [x for x in fam_ok if x.get("self_citation")]
    fam = sorted([x for x in fam_ok if not x.get("self_citation")],
                 key=lambda x: -(x["famous_author"].get("h_index") or 0))
    lines.append("## 3. 著名学者引用清单（已通过 Crossref 作者核验，并剔除自引）\n")
    lines.append(f"初步识别著名学者条目 **{len(fam_all)}** 条，"
                 f"通过 Crossref 官方作者列表核验 **{len(fam_ok)}** 条"
                 f"（{pct(len(fam_ok), len(fam_all))}）；"
                 f"其中 **{len(fam_self)}** 条属于自引（引用者本人就是被引论文作者），已单列剔除，"
                 f"剩余 **{len(fam)}** 条为外部学者引用。\n")
    lines.append("| 学者 | h-index | 态度 | 引用年份 | 被引论文 | 原文证据 | 核验 |")
    lines.append("|---|---:|---|---:|---|---|---|")
    for x in fam:
        fa = x["famous_author"]
        cp = x["cited_papers"][0]
        ev = (x.get("evidence") or "").replace("|", "/")[:90]
        lines.append(f"| {fa['name']} | {fa.get('h_index')} | {x['label']} | {x.get('year')} | "
                     f"{(cp.get('title') or '')[:45]} | {ev} | {fa.get('verify','')} |")
    lines.append("")

    os.makedirs(RES, exist_ok=True)
    open(os.path.join(RES, "调研结果汇总.md"), "w", encoding="utf-8").write("\n".join(lines))

    # CSV
    with open(os.path.join(RES, "著名学者引用清单.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["学者", "h_index", "总被引", "判定依据", "机构(S2)", "态度", "引用年", "引用者论文",
                    "被引论文", "证据", "引用者DOI", "被引DOI"])
        for x in fam:
            fa = x["famous_author"]
            cp = x["cited_papers"][0]
            w.writerow([fa["name"], fa.get("h_index"), fa.get("citations"),
                        "; ".join(fa.get("reasons") or []),
                        "; ".join(fa.get("affiliations") or []) or "",
                        x["label"], x.get("year"),
                        x.get("title"), cp.get("title"), x.get("evidence"),
                        x.get("citing_doi"), cp.get("doi")])
    print("已生成 results/调研结果汇总.md 与 results/著名学者引用清单.csv")
    print("态度分布:", dict(c_all), "| 著名学者:", len(fam))


if __name__ == "__main__":
    main()
