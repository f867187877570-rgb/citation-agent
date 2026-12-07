"""Step 7: 为引用论文补齐"可读全文"线索（开放获取 PDF / arXiv 版本）。

为什么需要这一步？
    课程要求"进入后续引用论文正文核查引用语境"，而 Semantic Scholar 只给引用句片段。
    要做正文核查，就必须拿到 PDF：优先 arXiv/ACL 等开放版本，其次任何 openAccessPdf。
    拿不到正文的，必须如实记为"缺全文/用途未知"，不能拿片段当正文。
"""
from __future__ import annotations

import json
import os

import s2_client as s2

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(DATA, "citing_oa.json")


def chunk(xs, n):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def main():
    citing = json.load(open(os.path.join(DATA, "citing.json"), encoding="utf-8"))
    ids, by_doi = [], {}
    for c in citing:
        pid = c.get("citing_paper_id")
        if pid:
            ids.append(pid)
            by_doi[pid] = c
    print(f"引用论文（有 S2 paperId）{len(ids)} 篇，批量查开放获取版本 ...", flush=True)

    got = {}
    for part in chunk(ids, 400):
        try:
            res = s2.get_json(
                "https://api.semanticscholar.org/graph/v1/paper/batch?fields="
                "title,year,externalIds,openAccessPdf",
                {"ids": part})
        except Exception as e:
            print("  batch fail:", str(e)[:120], flush=True)
            continue
        for p in res or []:
            if p and p.get("paperId"):
                got[p["paperId"]] = p
        print(f"  {len(got)}/{len(ids)}", flush=True)

    n_oa = 0
    for pid, c in by_doi.items():
        p = got.get(pid) or {}
        oa = p.get("openAccessPdf") or {}
        ext = p.get("externalIds") or {}
        c["arxiv_id"] = ext.get("ArXiv")
        c["oa_pdf"] = oa.get("url")
        c["oa_status"] = oa.get("status")
        if c["oa_pdf"]:
            n_oa += 1
    json.dump(citing, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"有开放获取 PDF 的引用论文：{n_oa}/{len(by_doi)} = {n_oa/len(by_doi):.1%}", flush=True)


if __name__ == "__main__":
    main()
