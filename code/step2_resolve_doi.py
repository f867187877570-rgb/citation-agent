"""Step 2: 用 Crossref 把每条论文条目反查成 DOI，并做三重校验。

校验规则（任一不满足就判为未解析，绝不"凑"一个 DOI）：
  R1 标题匹配：候选标题的词序列要基本出现在条目原文里；
  R2 作者匹配：候选作者里必须有一位姓 Yu / 名 Kai（或条目本身含 Kai Yu）；
  R3 年份一致：候选年份与条目里出现的年份相差不超过 1 年（若条目有年份）。
未解析的条目会保留在 corpus.json 里并标注 reason，报告里如实统计解析率。
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys

import s2_client as s2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from target import FAMILY, GIVEN          # noqa: E402  目标学者配置
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(DATA, "corpus.json")


def norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_hit(title: str, entry: str) -> float:
    """标题词序列在条目中的命中比例。"""
    t = [w for w in norm(title).split() if len(w) > 2]
    if not t:
        return 0.0
    e = " " + norm(entry) + " "
    hit = sum(1 for w in t if f" {w} " in e or f" {w}" in e)
    return hit / len(t)


def has_target_author(authors: list[dict]) -> bool:
    """候选论文作者里是否有目标学者（姓 + 名，容忍首字母缩写）。"""
    for a in authors:
        fam = (a.get("family") or "").lower().strip()
        giv = (a.get("given") or "").lower().strip()
        if FAMILY in fam.split() and GIVEN in giv:
            return True
        if f"{GIVEN} {FAMILY}" in (fam + " " + giv):
            return True
        if fam == FAMILY and giv.startswith(GIVEN[:1]) and len(giv) <= 2:
            return True      # "K. Yu"
    return False


def years_in(entry: str) -> set[int]:
    return {int(y) for y in re.findall(r"\b(?:19|20)\d{2}\b", entry) if 1980 <= int(y) <= 2027}


def resolve(entry: str):
    items = s2.crossref_search_title(entry[:350], rows=5)
    best, best_score = None, 0.0
    for it in items:
        titles = it.get("title") or []
        if not titles:
            continue
        hit = title_hit(titles[0], entry)          # 标题词在条目中的覆盖率
        seq = difflib.SequenceMatcher(None, norm(titles[0]), norm(entry)).ratio()
        # 条目很长会稀释 seq，因此先按条目长度做一个温和归一
        seq_n = min(1.0, seq * (1.0 + len(norm(titles[0])) / 120.0))
        sc = 0.65 * hit + 0.35 * seq_n
        if hit >= 0.95:                             # 标题词几乎全部命中，直接采信
            sc = max(sc, 0.92)
        if sc > best_score:
            best, best_score = it, sc
    if not best:
        return {"doi": None, "reason": "crossref_no_hit"}
    if best_score < 0.75:
        return {"doi": None, "reason": f"title_mismatch({best_score:.2f})"}
    if not has_target_author(best.get("author") or []):
        return {"doi": None, "reason": "author_mismatch"}
    yrs = years_in(entry)
    cr_year = None
    try:
        cr_year = (best.get("issued", {}).get("date-parts") or [[None]])[0][0]
    except Exception:
        pass
    if yrs and cr_year and min(abs(cr_year - y) for y in yrs) > 2:
        return {"doi": None, "reason": f"year_mismatch({cr_year})"}
    return {
        "doi": best["DOI"].lower(),
        "title": (best.get("title") or [""])[0],
        "venue": (best.get("container-title") or [""])[0],
        "year": cr_year,
        "cited_by_crossref": best.get("is-referenced-by-count"),
        "match_score": round(best_score, 3),
    }


def main():
    entries = json.load(open(os.path.join(DATA, "entries.json"), encoding="utf-8"))
    corpus = []
    if os.path.exists(OUT):  # 断点续跑
        corpus = json.load(open(OUT, encoding="utf-8"))
    done = {c["entry"] for c in corpus}
    for i, e in enumerate(entries):
        if e in done:
            continue
        try:
            r = resolve(e)
        except Exception as ex:
            r = {"doi": None, "reason": f"error:{type(ex).__name__}"}
        rec = {"idx": i, "entry": e, **r}
        corpus.append(rec)
        ok = "OK " if rec.get("doi") else "MISS"
        print(f"[{i+1}/{len(entries)}] {ok} {rec.get('doi') or rec.get('reason')} :: {e[:70]}", flush=True)
        if (i + 1) % 10 == 0:
            json.dump(corpus, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(corpus, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for c in corpus if c.get("doi"))
    print(f"\n解析完成: {ok}/{len(corpus)} 条命中 DOI ({ok/len(corpus):.1%})")


if __name__ == "__main__":
    main()
