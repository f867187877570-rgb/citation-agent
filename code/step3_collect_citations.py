"""Step 3: 采集引用数据（双源并联）。

数据源分工:
  OpenCitations —— 免费、无需 key，提供 DOI 级"谁引用了谁"（广度高，但只覆盖有 DOI 且
                  被开放引文库收录的引用，存在漏检）。
  Semantic Scholar —— 提供引用上下文（contexts）与 isInfluential，用于判断"正面引用"；
                   batch 接口可一次拿 500 篇元数据，省配额。
  Crossref —— 提供官方 is-referenced-by-count，用于交叉校验引用总数。

输出:
  data/papers.json     每篇被引论文的合并元数据与三源引用计数
  data/citing.json     去重后的引用记录（citing DOI/paperId + 作者 + 来源）
  data/authors.json    引用者画像（h-index 等），用于"著名学者"判定
"""
from __future__ import annotations

import json
import os
import urllib.parse

import s2_client as s2

SOURCES = set((os.environ.get("SOURCES") or "s2,oc,crossref,oa").split(","))
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")


def chunk(xs, n):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def opencitations_citers(doi: str) -> list[str]:
    url = f"https://opencitations.net/index/api/v1/citations/{urllib.parse.quote(doi)}"
    try:
        r = s2.get_json(url)
    except Exception:
        return []
    out = []
    for x in r if isinstance(r, list) else []:
        c = (x.get("citing") or "").strip().lower()
        if c:
            out.append(c)
    return out


def s2_papers_batch(dois: list[str]) -> dict:
    """DOI 列表 -> {doi_lower: paper}"""
    got = {}
    ids = [f"DOI:{d}" for d in dois]
    for part in chunk(ids, 400):
        try:
            res = s2.get_json(
                "https://api.semanticscholar.org/graph/v1/paper/batch?fields="
                + urllib.parse.quote("title,year,venue,authors,externalIds,citationCount,influentialCitationCount,publicationDate"),
                {"ids": part})
        except Exception as e:
            print("batch fail:", e, flush=True)
            continue
        for p in res or []:
            if not p:
                continue
            doi = ((p.get("externalIds") or {}).get("DOI") or "").lower()
            if doi:
                got[doi] = p
    return got


def main():
    corpus = json.load(open(os.path.join(DATA, "corpus.json"), encoding="utf-8"))
    papers = [c for c in corpus if c.get("doi")]
    # 去重（同一 DOI 可能对应主页上的重复条目）
    by_doi = {}
    for p in papers:
        by_doi.setdefault(p["doi"], p)
    dois = list(by_doi)
    print(f"被引论文（去重后）: {len(dois)}", flush=True)

    print("① Semantic Scholar 批量取被引论文元数据 ...", flush=True)
    s2meta = s2_papers_batch(dois)

    citers_map = {}
    if "oc" not in SOURCES:
        print("② 跳过 OpenCitations（本次来源未勾选）", flush=True)
    else:
        print("② OpenCitations 取引用者 DOI（并发）...", flush=True)
        from concurrent.futures import ThreadPoolExecutor as _TPE, as_completed as _ac
        with _TPE(max_workers=8) as ex:
            futs = {ex.submit(opencitations_citers, doi): doi for doi in dois}
            n = 0
            for fut in _ac(futs):
                doi = futs[fut]
                try:
                    citers_map[doi] = fut.result()
                except Exception:
                    citers_map[doi] = []
                n += 1
                if n % 25 == 0:
                    print(f"   {n}/{len(dois)}", flush=True)

    records = []
    for doi in dois:
        rec = {
            "doi": doi,
            "title": by_doi[doi].get("title"),
            "year": by_doi[doi].get("year"),
            "venue": by_doi[doi].get("venue"),
            "crossref_cited_by": by_doi[doi].get("cited_by_crossref"),
            "s2_cited_by": (s2meta.get(doi) or {}).get("citationCount"),
            "s2_paper_id": (s2meta.get(doi) or {}).get("paperId"),
            "s2_influential": (s2meta.get(doi) or {}).get("influentialCitationCount"),
            "opencitations_citers": citers_map.get(doi, []),
            "opencitations_count": len(citers_map.get(doi, [])),
        }
        records.append(rec)
    json.dump(records, open(os.path.join(DATA, "papers.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # 汇总引用者
    citer_doi = {}
    for r in records:
        for c in r["opencitations_citers"]:
            citer_doi.setdefault(c, set()).add(r["doi"])
    print(f"③ 引用者 DOI 去重: {len(citer_doi)}", flush=True)

    print("④ 取引用论文元数据 ...", flush=True)
    cmeta = s2_papers_batch(list(citer_doi))
    citing = []
    for doi, cited in citer_doi.items():
        p = cmeta.get(doi) or {}
        citing.append({
            "citing_doi": doi,
            "citing_paper_id": p.get("paperId"),
            "title": p.get("title"),
            "year": p.get("year"),
            "venue": p.get("venue"),
            "authors": [{"id": a.get("authorId"), "name": a.get("name")} for a in (p.get("authors") or [])],
            "cited_dois": sorted(cited),
            "sources": ["opencitations"],
            "s2_resolved": bool(p),
        })
    json.dump(citing, open(os.path.join(DATA, "citing.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # 作者画像
    aids = sorted({a["id"] for c in citing for a in c["authors"] if a.get("id")})
    print(f"⑤ 引用者作者数: {len(aids)}，批量取 h-index ...", flush=True)
    authors = {}
    for part in chunk(aids, 400):
        try:
            res = s2.get_json(
                "https://api.semanticscholar.org/graph/v1/author/batch?fields=name,hIndex,citationCount,paperCount,affiliations",
                {"ids": part})
        except Exception as e:
            print("author batch fail:", e, flush=True)
            continue
        for a in res or []:
            if a:
                authors[a["authorId"]] = a
    json.dump(authors, open(os.path.join(DATA, "authors.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("完成: papers.json / citing.json / authors.json", flush=True)


if __name__ == "__main__":
    main()
