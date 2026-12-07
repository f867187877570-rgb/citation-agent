"""Step 9b: 把"窗口判定"收紧为"句子判定"（修正误判的关键一步）。

问题（来自抽检）:
    先用 ±350 字符窗口判引用性质，会把**相邻句子**里的 "we adopt / we extend" 错算到被引论文头上。
    例如一篇光纤传感论文提到"这类网络已被用于语音识别"，窗口里恰好有 "implemented"，
    就被判成"方法采用"——这正是课程反对的"拔高"。

修正:
    1. 只取**命中位置所在的那一句**（必要时加上前一句，用于承接主语）；
    2. 该句必须含引用标记（[12] / (Qian et al., 2016) / 被引论文第一作者姓 / 标题片段），
       否则一律降级为 unknown —— 宁可漏，不可错；
    3. 重写 quote 为该句原文，保证报告里的"原文短引"就是判断依据本身。
"""
from __future__ import annotations

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
FT = os.path.join(DATA, "fulltext")
OUT = os.path.join(DATA, "fulltext_checks.json")


def norm_space(t: str) -> str:
    t = t.replace("\u00ad", "").replace("\ufb01", "fi").replace("\ufb02", "fl")
    t = re.sub(r"-\s*\n\s*", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def tokenize(text: str):
    toks, poss = [], []
    for m in re.finditer(r"[A-Za-z0-9]+", text):
        toks.append(m.group(0).lower())
        poss.append(m.start())
    return toks, poss


def best_run(text_toks, needle_toks):
    idx = {}
    for i, t in enumerate(text_toks):
        idx.setdefault(t, []).append(i)
    best_i, best_len = -1, 0
    for start in idx.get(needle_toks[0], [])[:400]:
        k = 0
        while k < len(needle_toks) and start + k < len(text_toks) and text_toks[start + k] == needle_toks[k]:
            k += 1
        if k > best_len:
            best_i, best_len = start, k
            if k == len(needle_toks):
                break
    return best_i, best_len


def locate(text, ctxs, surname=""):
    toks, poss = tokenize(text)
    best = (-1, 0, 0)
    for ctx in ctxs:
        for seg in [p.strip(" .;,'\"") for p in re.split(r"…|\.\.\.", ctx)] or [ctx]:
            needle = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", seg or "")]
            if len(needle) < 6:
                continue
            i, k = best_run(toks, needle)
            if k > best[1]:
                best = (i, k, len(needle))
    i, k, n = best
    if i >= 0 and n and k >= max(8, int(n * 0.6)):
        return poss[i], ("exact" if k == n else "partial")
    if surname:
        fam = surname.lower()
        for cand in (f"{fam} et al", f"{fam} and", f"{fam} ("):
            j = text.lower().find(cand)
            if j >= 0:
                return j, "author_only"
    return -1, "none"


def sentence_around(text: str, pos: int) -> str:
    left = max(0, pos - 500)
    right = min(len(text), pos + 500)
    seg = text[left:right]
    rel = pos - left
    # 找左边界
    lb = 0
    for m in re.finditer(r"[.!?。！？]\s", seg[:rel]):
        lb = m.end()
    # 找右边界
    rb = len(seg)
    m = re.search(r"[.!?。！？]\s", seg[rel:])
    if m:
        rb = rel + m.end()
    return seg[lb:rb].strip()


def has_marker(sent: str, surname: str) -> bool:
    if re.search(r"\[\d+(?:\s*[,–-]\s*\d+)*\]", sent):
        return True
    if surname and surname.lower() in sent.lower():
        return True
    if re.search(r"\([A-Z][a-zA-Z\-]+ et al\.,?\s*(19|20)\d{2}\)", sent):
        return True
    return False


def main():
    checks = json.load(open(OUT, encoding="utf-8"))
    corpus = {c["doi"].lower(): c for c in
              json.load(open(os.path.join(DATA, "corpus_verified.json"), encoding="utf-8")) if c.get("doi")}

    fixed = 0
    for r in checks:
        if r["status"] != "checked" or not r.get("text_file"):
            r["sentence"] = ""
            r["has_marker"] = False
            continue
        path = os.path.join(DATA, r["text_file"])
        if not os.path.exists(path):
            continue
        text = norm_space(open(path, encoding="utf-8").read())
        cr = corpus.get((r["work_doi"] or "").lower()) or {}
        surname = (cr["cr_authors"][0].split()[-1] if cr.get("cr_authors") else "")
        pos, match = locate(text, r.get("contexts") or [], surname)
        if pos < 0:
            r["sentence"], r["has_marker"], r["refined"] = "", False, "no_pos"
            continue
        sent = sentence_around(text, pos)
        mk = has_marker(sent, surname)
        r.update(sentence=sent[:600], has_marker=mk, refined="ok",
                 quote=sent[:400], window=sent[:600])
        fixed += 1
    json.dump(checks, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n_marker = sum(1 for r in checks if r.get("has_marker"))
    print(f"收紧完成：{fixed} 条重算句子；其中 {n_marker} 条句子含引用标记（可作为判定依据）")
    print(f"无引用标记将被降级：{sum(1 for r in checks if r.get('status')=='checked' and not r.get('has_marker'))} 条")


if __name__ == "__main__":
    main()
