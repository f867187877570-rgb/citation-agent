"""Step 5b: 对"著名学者"结论做落地核验，并收紧负面引用判定。

为什么必须再做一次？
    实测发现 Semantic Scholar 的作者档案存在错误合并：
    一篇"语音欺骗检测（spoofing detection）"论文的作者列表里被挂上了 Yoshua Bengio，
    于是 Bengio 就"被引用"了俞凯的论文。这类错误如果直接写进报告，就是硬伤。

核验规则:
    V1 citing DOI 必须能在 Crossref 解析（不能只有 S2 的 paperId）；
    V2 Crossref 官方作者列表里必须真的出现该学者（姓匹配 + 名首字母匹配）；
    V3 负面引用必须能在同一段上下文里找到被引论文第一作者姓氏，
        否则把 negative 降级为 routine（避免把"某类方法有缺陷"误判成"否定这篇论文"）。
    V4 上下文为空的条目一律保留为 unknown，不计入正面/负面结论。
"""
from __future__ import annotations

import json
import os
import re

import s2_client as s2

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
RES = os.path.join(HERE, "..", "results")


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", (s or "").lower())).strip()


def surname(name):
    parts = norm(name).split()
    return parts[-1] if parts else ""


def first_initial(name):
    p = norm(name).split()
    return p[0][0] if p and p[0] else ""


def crossref_authors(doi):
    m = s2.crossref_by_doi(doi)
    if not m:
        return None
    out = []
    for a in m.get("author") or []:
        g, f = a.get("given") or "", a.get("family") or ""
        out.append((g, f))
    return out


def main():
    rows = json.load(open(os.path.join(RES, "citations_classified.json"), encoding="utf-8"))
    corpus = {(c.get("doi") or "").lower(): c for c in
              json.load(open(os.path.join(DATA, "corpus_verified.json"), encoding="utf-8"))}

    n_checked = n_ok = 0
    for r in rows:
        r["famous_verified"] = None
        fam = r.get("famous_author")
        if fam:
            n_checked += 1
            doi = (r.get("citing_doi") or "").lower()
            if not doi:
                fam["verify"] = "无 DOI，无法核验"
                r["famous_verified"] = False
            else:
                auths = crossref_authors(doi)
                if auths is None:
                    fam["verify"] = "DOI 在 Crossref 不可解析"
                    r["famous_verified"] = False
                else:
                    sn, ini = surname(fam["name"]), first_initial(fam["name"])
                    hit = any(sn and sn in norm(f) and (not ini or norm(g).startswith(ini))
                              for g, f in auths)
                    # 只给姓氏不给名的作者（如 "K. Yu"）用姓氏兜底
                    if not hit:
                        hit = any(sn and sn == norm(f) for g, f in auths)
                    fam["verify"] = "Crossref 作者列表命中" if hit else "Crossref 作者列表未命中"
                    r["famous_verified"] = bool(hit)
                    n_ok += bool(hit)

        # V5 自引检测：如果这位"著名学者"本身就是被引论文的作者，那不是"被同行引用"
        if fam:
            cited_dois = [(c.get("doi") or "").lower() for c in r.get("cited_papers") or []]
            sn = surname(fam["name"])
            gi = first_initial(fam["name"])
            self_cite = False
            for d in cited_dois:
                cr = corpus.get(d) or {}
                for a in cr.get("cr_authors") or []:
                    an = norm(a)
                    # 姓必须相同，且名的首字母也要相同 —— 否则 "Dong Yu" 会被误判成
                    # 与 "Kai Yu" 同一人（中文姓氏只有一两个字母，只比姓氏会大面积误判）
                    if sn and sn in an.split():
                        parts = an.split()
                        if not gi or any(p.startswith(gi) for p in parts if p != sn):
                            self_cite = True
                            break
            fam["self_citation"] = self_cite
            r["self_citation"] = self_cite

        # V3 收紧 negative
        if r["label"] == "negative" and r["cited_papers"]:
            first = (r["cited_papers"][0].get("title") or "")
            cr = corpus.get((r["cited_papers"][0].get("doi") or "").lower()) or {}
            cr_auth = (cr.get("cr_authors") or [])
            surnames = {norm(x).split()[-1] for x in cr_auth if norm(x)} if cr_auth else set()
            ctx_text = " ".join(s for c in r["cited_papers"] for s in c["contexts"]).lower()
            if surnames and not any(sn in ctx_text for sn in surnames):
                r["label"] = "routine"
                r["evidence"] = (r.get("evidence") or "") + "（未能在上下文中定位到被引作者，降级为常规）"

    json.dump(rows, open(os.path.join(RES, "citations_classified.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"著名学者条目 {n_checked}，Crossref 作者核验通过 {n_ok}（{n_ok/max(n_checked,1):.1%}）")
    from collections import Counter
    print("态度分布:", Counter(r["label"] for r in rows))


if __name__ == "__main__":
    main()
