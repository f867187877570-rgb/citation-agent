"""Step 3b: 补齐 Crossref 官方引用计数，形成"三源交叉校验"表。

为什么单独一步？
    step2 用 Crossref 检索接口解析 DOI 时没有取 is-referenced-by-count 字段，
    而"引用数"本身是评估数据源全面性的关键指标：三个源对同一篇论文给出的引用数
    可以差出数倍，这个差异必须在报告里如实呈现，而不是只报一个好看的数字。
"""
from __future__ import annotations

import json
import os

import s2_client as s2

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")


def main():
    papers = json.load(open(os.path.join(DATA, "papers.json"), encoding="utf-8"))
    n = 0
    for p in papers:
        m = s2.crossref_by_doi(p["doi"])
        if m:
            p["crossref_cited_by"] = m.get("is-referenced-by-count")
            p["crossref_title"] = (m.get("title") or [""])[0]
            p["crossref_venue"] = (m.get("container-title") or [""])[0]
            n += 1
        else:
            p["crossref_cited_by"] = None
    json.dump(papers, open(os.path.join(DATA, "papers.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    tot = sum(p.get("crossref_cited_by") or 0 for p in papers)
    print(f"补齐 {n}/{len(papers)} 篇；Crossref 引用总数 {tot}")


if __name__ == "__main__":
    main()
