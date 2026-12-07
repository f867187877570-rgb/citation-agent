"""Step 4: 抓取"引用上下文"——引用论文里真正提到导师论文的那几句话。

为什么必须抓上下文？
    "正面引用 vs 常规引用"无法从引用计数推出，只能看引用者原句的态度。
    Semantic Scholar 的 citations 接口返回 contexts（引用句片段）、intents
    （background / methodology / result）和 isInfluential（是否被当作重要基础）。

策略:
    按 S2 引用数从高到低，对 Top-N 论文逐篇抓取（每篇最多 MAX_PER_PAPER 条），
    落地 data/contexts.json；断点续跑，每条都保留 citing paper 的 DOI/作者，便于复核。
    分页用 50 而不是 100：响应体更小，避免长时间阻塞。
"""
from __future__ import annotations

import json
import os
import sys

import s2_client as s2

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(DATA, "contexts.json")

TOP_N = int(sys.argv[1]) if len(sys.argv) > 1 else 15
MAX_PER_PAPER = 60
PAGE = 50


def main():
    papers = json.load(open(os.path.join(DATA, "papers.json"), encoding="utf-8"))
    papers = [p for p in papers if (p.get("s2_cited_by") or 0) > 0]
    papers.sort(key=lambda p: -(p.get("s2_cited_by") or 0))
    todo = papers[:TOP_N]
    print(f"待抓取论文 {len(todo)} 篇（S2 引用数 Top-{TOP_N}）", flush=True)

    records = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else []
    done = {r["paper_id"] for r in records}
    for i, p in enumerate(todo):
        if p.get("s2_paper_id") in done:
            continue
        got, offset = [], 0
        while offset < min(p.get("s2_cited_by") or 0, MAX_PER_PAPER):
            try:
                page = s2.citations(p["s2_paper_id"], limit=PAGE, offset=offset)
            except Exception as e:
                print("  fail:", str(e)[:120], flush=True)
                break
            if not page:
                break
            for c in page:
                cp = c.get("citingPaper") or {}
                got.append({
                    "citing_paper_id": cp.get("paperId"),
                    "citing_title": cp.get("title"),
                    "citing_year": cp.get("year"),
                    "citing_venue": cp.get("venue"),
                    "citing_authors": [{"id": a.get("authorId"), "name": a.get("name")}
                                       for a in (cp.get("authors") or [])],
                    "citing_doi": ((cp.get("externalIds") or {}).get("DOI") or "").lower() or None,
                    "contexts": c.get("contexts") or [],
                    "intents": c.get("intents") or [],
                    "is_influential": bool(c.get("isInfluential")),
                })
            offset += PAGE
            if len(page) < PAGE:
                break
        records.append({
            "paper_id": p["s2_paper_id"],
            "doi": p["doi"],
            "title": p["title"],
            "year": p["year"],
            "s2_cited_by": p.get("s2_cited_by"),
            "fetched": len(got),
            "citations": got,
        })
        with_ctx = sum(1 for g in got if g["contexts"])
        print(f"[{i+1}/{len(todo)}] {(p['title'] or '')[:50]} | 抓取 {len(got)} 条，含上下文 {with_ctx} 条", flush=True)
        json.dump(records, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("完成 ->", OUT, flush=True)


if __name__ == "__main__":
    main()
