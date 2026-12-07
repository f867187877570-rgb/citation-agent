"""Step 2b: 对已解析的 DOI 做"落地核验"（reliability gate）。

为什么还要核验一次？
    检索式匹配存在假阳性：例如某条中文条目被匹配到一篇医学论文（作者同名 Kai Yu）。
    这类错误一旦进入引用统计，会让整个调研的可信度崩塌。
    因此对每个 DOI 直接回查 Crossref 官方记录，逐项比对：
      V1 标题：DOI 记录里的标题词必须覆盖条目原文标题词（>= 0.8）
      V2 作者：DOI 记录作者中必须存在 Yu + (Kai|K.)
      V3 年份：与条目年份相差 <= 2
    三项全过才进入 corpus_verified.json；不通过的记录 reason，供报告统计"剔除率"。
"""
from __future__ import annotations

import json
import os
import re
import sys

import s2_client as s2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from target import FAMILY, GIVEN, TARGET   # noqa: E402

TARGET_ORCID = (TARGET.get("orcid") or "").strip()
DATA = os.path.join(HERE, "..", "data")


def norm(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def coverage(title: str, entry: str) -> float:
    tw = [w for w in norm(title).split() if len(w) > 2]
    if not tw:
        return 0.0
    e = " " + norm(entry) + " "
    return sum(1 for w in tw if w in e) / len(tw)


def has_target(authors) -> bool:
    """作者列表里是否有目标学者；若配置了 ORCID，优先用 ORCID 精确匹配。"""
    for a in authors or []:
        orc = (a.get("ORCID") or "").rstrip("/").split("/")[-1]
        if TARGET_ORCID and orc and orc.lower() == TARGET_ORCID.lower():
            return True
        fam = (a.get("family") or "").lower().strip()
        giv = (a.get("given") or "").lower().strip()
        if FAMILY in fam.split() and GIVEN in giv:
            return True
        if f"{GIVEN} {FAMILY}" in (fam + " " + giv):
            return True
        if fam == FAMILY and (not giv or giv.startswith(GIVEN[:1])):
            return True
    return False


def years(entry: str):
    return {int(y) for y in re.findall(r"\b(?:19|20)\d{2}\b", entry) if 1980 <= int(y) <= 2027}


def main():
    corpus = json.load(open(os.path.join(DATA, "corpus.json"), encoding="utf-8"))
    out = []
    for c in corpus:
        doi = c.get("doi")
        if not doi:
            out.append({**c, "verified": False, "verify_reason": "no_doi"})
            continue
        m = s2.crossref_by_doi(doi)
        if not m:
            out.append({**c, "verified": False, "verify_reason": "crossref_404"})
            continue
        title = (m.get("title") or [""])[0]
        cov = coverage(title, c["entry"])
        yu = has_target(m.get("author"))
        yrs = years(c["entry"])
        cy = None
        try:
            cy = (m.get("issued", {}).get("date-parts") or [[None]])[0][0]
        except Exception:
            pass
        ok_title = cov >= 0.8
        ok_year = (not yrs or not cy or min(abs(cy - y) for y in yrs) <= 2)
        reasons = []
        if not ok_title:
            reasons.append(f"title_cov={cov:.2f}")
        if not yu:
            reasons.append("no_kai_yu_author")
        if not ok_year:
            reasons.append(f"year={cy}")
        out.append({
            **c,
            "cr_title": title,
            "cr_venue": (m.get("container-title") or [""])[0],
            "cr_year": cy,
            "cr_authors": [f"{a.get('given','')} {a.get('family','')}".strip()
                           for a in (m.get("author") or [])],
            "title_cov": round(cov, 3),
            "has_kai_yu": yu,
            "verified": not reasons,
            "verify_reason": ";".join(reasons) if reasons else "ok",
        })
    json.dump(out, open(os.path.join(DATA, "corpus_verified.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    n = len(out)
    v = sum(1 for x in out if x["verified"])
    print(f"核验通过 {v}/{n} = {v/n:.1%}")
    from collections import Counter
    print(Counter(x["verify_reason"] for x in out if not x["verified"]).most_common(8))


if __name__ == "__main__":
    main()
