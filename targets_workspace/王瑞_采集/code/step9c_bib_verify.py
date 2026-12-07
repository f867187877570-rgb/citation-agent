"""Step 9c: 参考文献级核验（吸收 GROBID 的思路，但用轻量实现）。

为什么需要这一步？
    前面只核到"这句话里出现了 [54] 这样的引用标记"，但**没有核 [54] 到底指向谁**。
    GROBID 的价值正是把 PDF 解析成"正文 + 参考文献条目"，从而让引用标记可以回填。
    本地跑 GROBID 需要 Java 服务，这里用同一思路做个轻量替代：
        在正文里定位 REFERENCES 段 → 按 [n] 切出条目 → 把句子里的标记解析成真实条目 →
        与被引论文（标题词覆盖 / 作者姓 + 年份）比对。

判定结果:
    match      标记指向的条目确实是被引论文（证据更硬）
    mismatch   标记解析成功，但指向的是别的文献（**必须降级**，这正是"挂着引用但其实没引"的典型）
    unresolved 解析不到条目（排版异常/编号缺失）
    no_reflist 全文里没有参考文献段
    no_marker  句子里没有数字引用标记（可能是作者-年份制）
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
FT = os.path.join(DATA, "fulltext")
OUT = os.path.join(DATA, "fulltext_checks.json")

STOP = {"the", "and", "for", "with", "from", "this", "that", "using", "based", "towards",
        "via", "into", "their", "these", "such", "have", "has", "are", "was", "were"}
MARK_RE = re.compile(r"\[(\d{1,3}(?:\s*[,，–—-]\s*\d{1,3})*)\]")


def words(s: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z]{4,}", s or "") if w.lower() not in STOP]


def ref_section(text: str) -> str:
    idx = -1
    for kw in ("References", "REFERENCES", "Bibliography", "BIBLIOGRAPHY", "参考文献"):
        i = text.rfind(kw)
        if i > idx:
            idx = i
    return text[idx:] if idx > 0 else ""


def parse_entries(sec: str) -> dict[int, str]:
    """把参考文献段按 [n] 切条，只接受**递增编号**，避免正文里的 [12] 被误当条目。

    返回 {n: entry_text}；条目长度上限 400 字符，超长的视为解析失败（多为跨条粘连）。
    """
    hits = [(int(m.group(1)), m.start()) for m in re.finditer(r"\[(\d{1,3})\]", sec)]
    entries, expect = {}, 1
    accepted = []
    for n, pos in hits:
        if n == expect or n == expect + 1:     # 允许偶尔缺号
            accepted.append((n, pos))
            expect = n + 1
    for i, (n, pos) in enumerate(accepted):
        end = accepted[i + 1][1] if i + 1 < len(accepted) else min(len(sec), pos + 600)
        body = sec[pos:end].strip()
        if 20 < len(body) <= 400:
            entries[n] = body
    return entries


def longest_common_run(a: list[str], b: list[str]) -> int:
    """两段词序列的最长公共连续词数。"""
    best = 0
    bset = {}
    for i, w in enumerate(b):
        bset.setdefault(w, []).append(i)
    for i, w in enumerate(a):
        for j in bset.get(w, [])[:20]:
            k = 0
            while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                k += 1
            best = max(best, k)
    return best


def entry_matches(entry: str, title: str, first_author: str, year) -> bool:
    """条目是否就是被引论文：连续 4 个标题词，或 3 个词 + 作者姓，或 作者姓+年份。"""
    tw = words(title)
    ew = words(entry)
    run = longest_common_run(tw, ew)
    fam = (first_author or "").split()[-1].lower() if first_author else ""
    if run >= 4:
        return True
    if run >= 3 and fam and fam in entry.lower():
        return True
    if fam and fam in entry.lower() and (not year or str(year) in entry):
        return True
    return False


def main():
    checks = json.load(open(OUT, encoding="utf-8"))
    corpus = {(c.get("doi") or "").lower(): c for c in
              json.load(open(os.path.join(DATA, "corpus_verified.json"), encoding="utf-8")) if c.get("doi")}

    stats = Counter()
    for r in checks:
        r["bib_check"] = "no_text"
        r["bib_detail"] = ""
        if r.get("status") != "checked" or not r.get("sentence"):
            stats[r["bib_check"]] += 1
            continue
        path = os.path.join(DATA, r.get("text_file") or "")
        if not os.path.exists(path):
            stats[r["bib_check"]] += 1
            continue
        text = open(path, encoding="utf-8").read()
        marks = MARK_RE.findall(r["sentence"])
        if not marks:
            r["bib_check"] = "no_marker"
            stats["no_marker"] += 1
            continue
        nums = []
        for grp in marks:
            nums += [int(x) for x in re.findall(r"\d{1,3}", grp)]
        sec = ref_section(text)
        if not sec:
            r["bib_check"] = "no_reflist"
            stats["no_reflist"] += 1
            continue
        entries = parse_entries(sec)
        cr = corpus.get((r.get("work_doi") or "").lower()) or {}
        title = cr.get("cr_title") or r.get("work_title") or ""
        first = (cr.get("cr_authors") or [""])[0]
        year = cr.get("cr_year") or r.get("work_year")
        hit, resolved = False, 0
        for n in nums:
            e = entries.get(n)
            if not e:
                continue
            resolved += 1
            if entry_matches(e, title, first, year):
                hit = True
                r["bib_detail"] = f"[{n}] {e[:160]}"
                break
        if hit:
            r["bib_check"] = "match"
        elif resolved:
            r["bib_check"] = "mismatch"
            r["bib_detail"] = f"句中出现 {marks}，但对应条目均非被引论文"
        else:
            r["bib_check"] = "unresolved"
        stats[r["bib_check"]] += 1

    json.dump(checks, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("参考文献级核验:", dict(stats))
    mm = [r for r in checks if r["bib_check"] == "mismatch"]
    print(f"标记指向其他文献（应降级）: {len(mm)} 条")
    for r in mm[:6]:
        print("  ", r["evidence_id"] if "evidence_id" in r else r["work"], "|",
              (r.get("sentence") or "")[:110])


if __name__ == "__main__":
    main()
