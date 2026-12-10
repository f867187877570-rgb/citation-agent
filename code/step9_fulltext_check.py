"""Step 9: 正文核查（本智能体核心环节，v2）。

相比 v1 的三处改进（都是被测试数据逼出来的）:
  改进 1 下载失败归因：ACM/IEEE/TAACL 等出版社站点直接 403/502，属于"页面抓不到"而不是
         "论文不存在"。因此加了一组**版本改写规则**（arXiv 号 -> arxiv.org/pdf；ACL DOI ->
        aclanthology.org；同时跳过已知封闭站点），抓不到就如实标 download_failed。
  改进 2 定位算法换成**词元序列匹配**：PDF 里句子常被换行、连字符、页眉页脚打断，
        字符级 find 很脆；改成把正文和片段都切成词元，找最长连续命中，再映射回字符位置。
  改进 3 片段缺失时的扩展阅读：S2 没给引用句时，不直接判"未引用"，而是按"被引论文作者姓 +
         年份/编号"去正文里找引用位置；找到就记为 author_only 并保留上下文窗口。

输出:
  data/fulltext_checks.json
  data/fulltext/<id>.txt（抽取文本，便于人工复核；PDF 用完即删）
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
FT = os.path.join(DATA, "fulltext")
OUT = os.path.join(DATA, "fulltext_checks.json")
CAP = int(sys.argv[1]) if len(sys.argv) > 1 else 12      # 每批核查篇数
MIN_POS = int(sys.argv[2]) if len(sys.argv) > 2 else 4    # 正向实质证据下限
MIN_CHECK = int(sys.argv[3]) if len(sys.argv) > 3 else CAP  # 每篇最少核查的引用篇数
BUDGET = int(os.environ.get("BUDGET", 0) or 0)              # 全局核查上限（0 = 不限）
UA = "Mozilla/5.0 (citation-agent; mailto:student@sjtu.edu.cn)"
BLOCKED_HOSTS = ("dl.acm.org", "ieeexplore.ieee.org", "jstage.jst.go.jp",
                 "link.springer.com", "www.sciencedirect.com")


def norm_space(t: str) -> str:
    t = t.replace("\u00ad", "").replace("\ufb01", "fi").replace("\ufb02", "fl")
    t = re.sub(r"-\s*\n\s*", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def rewrite_url(url: str, arxiv_id: str | None, doi: str | None) -> str | None:
    if arxiv_id:
        return f"https://arxiv.org/pdf/{arxiv_id}"
    if doi and doi.lower().startswith("10.18653/v1/"):
        return f"https://aclanthology.org/{doi.split('/', 1)[1]}.pdf"
    if any(h in url for h in BLOCKED_HOSTS):
        return None  # 已知会 403/超时，直接判为不可获取，省时间
    return url


def segments(ctx: str) -> list[str]:
    parts = [p.strip(" .;,'\"") for p in re.split(r"…|\.\.\.", ctx)]
    return [p for p in parts if len(p) >= 30]


def tokenize(text: str):
    """返回 (tokens_lower, 起始字符位置数组)。"""
    toks, poss = [], []
    for m in re.finditer(r"[A-Za-z0-9]+", text):
        toks.append(m.group(0).lower())
        poss.append(m.start())
    return toks, poss


def best_run(text_toks, poss, needle_toks):
    """在正文词元里找与 needle 最长连续匹配的起点。"""
    n = len(needle_toks)
    if n == 0:
        return -1, 0
    idx = {}
    for i, t in enumerate(text_toks):
        idx.setdefault(t, []).append(i)
    best_i, best_len = -1, 0
    for start in idx.get(needle_toks[0], [])[:400]:
        k = 0
        while k < n and start + k < len(text_toks) and text_toks[start + k] == needle_toks[k]:
            k += 1
        if k > best_len:
            best_i, best_len = start, k
            if k == n:
                break
    return best_i, best_len


def locate(text: str, ctxs: list[str], cited_first_author: str = ""):
    toks, poss = tokenize(text)
    # ① 片段匹配
    best = (-1, 0, None)
    for ctx in ctxs:
        for seg in segments(ctx) or ([ctx] if len(ctx) > 30 else []):
            needle = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", seg)]
            if len(needle) < 6:
                continue
            i, k = best_run(toks, poss, needle)
            if k > best[1]:
                best = (i, k, len(needle))
    i, k, n = best
    if i >= 0 and n and k >= max(8, int(n * 0.6)):
        pos = poss[i]
        return ("exact" if k == n else "partial", pos)
    # ② 扩展阅读：按被引论文作者姓找引用位置
    if cited_first_author:
        fam = cited_first_author.split()[-1].lower()
        for cand in (f"{fam} et al", f"{fam} and", f"{fam} 20"):
            j = text.lower().find(cand)
            if j >= 0:
                return ("author_only", j)
    return ("none", -1)


def page_of(offsets, pos):
    for i, off in enumerate(offsets):
        if pos < off:
            return i
    return len(offsets)


def section_of(text, pos):
    head = text[max(0, pos - 5000):pos]
    cands = re.findall(r"(\d{1,2}(?:\.\d{1,2})*)\s+([A-Z][A-Za-z\- ]{3,60})", head)
    return f"{cands[-1][0]} {cands[-1][1].strip()}" if cands else ""


def fetch_pdf(url, dest, timeout=50):
    if os.path.exists(dest) and os.path.getsize(dest) > 20000:
        return True, dest
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        if len(data) < 20000 or not data.startswith(b"%PDF"):
            return False, f"not_pdf({len(data)}B)"
        open(dest, "wb").write(data)
        return True, dest
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:80]}"


def extract(pdf_path):
    doc = pymupdf.open(pdf_path)
    pages, offsets, total = [], [0], 0
    for p in doc:
        t = p.get_text()
        pages.append(t)
        total += len(t) + 1
        offsets.append(total)
    return "\n".join(pages), offsets


def check_batch(batch, work, w, fam):
    """并行下载 + 抽取 + 定位一批引用论文，返回记录列表。"""
    def dl(item):
        c, url = item
        dest = os.path.join(FT, f"{c['citing_paper_id']}.pdf")
        ok, info = fetch_pdf(url, dest)
        return c, url, ok, info, dest

    recs = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(dl, it): it for it in batch}
        for fut in as_completed(futs):
            c, url, ok, info, dest = fut.result()
            rec = {"work": work, "work_title": w["title"], "work_doi": w["doi"],
                   "citing_paper_id": c["citing_paper_id"], "citing_doi": c.get("citing_doi"),
                   "citing_title": c["citing_title"], "citing_year": c.get("citing_year"),
                   "citing_authors": c.get("citing_authors"), "contexts": c["contexts"],
                   "intents": c["intents"], "is_influential": c["is_influential"],
                   "oa_pdf": (oa_global.get(c["citing_paper_id"]) or {}).get("oa_pdf"),
                   "arxiv_id": (oa_global.get(c["citing_paper_id"]) or {}).get("arxiv_id"),
                   "fetch_url": url}
            if not ok:
                rec.update(status="download_failed", error=info, match="none", page=None,
                           section="", quote="", window="", text_file=None)
                recs.append(rec)
                continue
            try:
                text_raw, offsets = extract(dest)
                text = norm_space(text_raw)
                mtype, pos = locate(text, c["contexts"], fam)
                sent, mk = "", False
                if pos >= 0:
                    try:
                        import step9b_refine_sentences as sb
                        sent = sb.sentence_around(text, pos)[:600]
                        mk = sb.has_marker(sent, fam)
                    except Exception:
                        sent = text[max(0, pos - 200):pos + 200]
                rec.update(status="checked" if mtype != "none" else "checked_no_match",
                           match=mtype,
                           page=page_of(offsets, pos) if pos >= 0 else None,
                           section=section_of(text, pos) if pos >= 0 else "",
                           quote=(text[pos:pos + 400] if pos >= 0 else ""),
                           window=(text[max(0, pos - 350):pos + 350] if pos >= 0 else ""),
                           sentence=sent, has_marker=mk,
                           text_file=f"fulltext/{c['citing_paper_id']}.txt")
                open(os.path.join(FT, f"{c['citing_paper_id']}.txt"), "w", encoding="utf-8").write(text)
                os.remove(dest)
            except Exception as e:
                rec.update(status="parse_failed", error=f"{type(e).__name__}: {e}", match="none",
                           page=None, section="", quote="", window="", text_file=None)
            recs.append(rec)
    return recs


def main():
    os.makedirs(FT, exist_ok=True)
    works = json.load(open(os.path.join(DATA, "works_selected.json"), encoding="utf-8"))["selected"]
    ctx = {r["paper_id"]: r for r in json.load(open(os.path.join(DATA, "contexts.json"), encoding="utf-8"))}
    global oa_global
    oa_global = {c["citing_paper_id"]: c for c in
                 json.load(open(os.path.join(DATA, "citing_oa.json"), encoding="utf-8"))
                 if c.get("citing_paper_id")}
    cls = {x["citing_paper_id"]: x for x in
           json.load(open(os.path.join(HERE, "..", "results", "citations_classified.json"), encoding="utf-8"))
           if x.get("citing_paper_id")}
    corpus = {c["doi"].lower(): c for c in
              json.load(open(os.path.join(DATA, "corpus_verified.json"), encoding="utf-8")) if c.get("doi")}

    from step10_build_evidence import role_rules
    POS = {"method_adopt", "method_extend", "praise"}

    def is_pos(rec):
        # 与 step9b/step10 口径一致：只看命中句，且该句必须含引用标记
        if rec.get("has_marker") is False:
            return False
        sent = rec.get("sentence") or rec.get("window") or rec.get("quote") or ""
        return role_rules(sent) in POS

    global_checked = [0]
    prev = {}
    if os.path.exists(OUT):
        for r in json.load(open(OUT, encoding="utf-8")):
            # 保留全部记录（含下载失败），避免每次重跑把失败条目丢掉、总数漂移
            prev[(r["work"], r["citing_paper_id"])] = r
    print(f"已有核查记录 {len(prev)} 条（其中失败 "
          f"{sum(1 for r in prev.values() if r.get('status') in ('download_failed','parse_failed'))} 条将重试）",
          flush=True)

    def save():
        json.dump(list(prev.values()), open(OUT, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)

    for wi, w in enumerate(works, 1):
        work = f"W{wi}"
        cr = corpus.get((w.get("doi") or "").lower()) or {}
        fam = (cr["cr_authors"][0] or "").split()[-1] if cr.get("cr_authors") else ""
        citers = ctx[w["paper_id"]]["citations"]
        cand = []
        for c in citers:
            o = oa_global.get(c["citing_paper_id"]) or {}
            if not o.get("oa_pdf"):
                continue
            url = rewrite_url(o["oa_pdf"], o.get("arxiv_id"), c.get("citing_doi"))
            if url:
                cand.append((c, url))

        def rank(item):
            c, _ = item
            x = cls.get(c["citing_paper_id"]) or {}
            famous = bool(x.get("famous_author") and x.get("famous_verified") and not x.get("self_citation"))
            return (not famous, not c.get("is_influential"), -(c.get("citing_year") or 0))

        cand.sort(key=rank)
        done = {(wk, pid) for (wk, pid), rec in prev.items()
                if wk == work and rec.get("status") not in ("download_failed", "parse_failed")}
        pos = sum(1 for (wk, pid), rec in prev.items() if wk == work and is_pos(rec))
        todo = [(c, u) for (c, u) in cand
                if (work, c["citing_paper_id"]) not in done]
        total = len(done)
        print(f"[{work}] 已有 {len(done)} 条 / 正向 {pos}；本轮可查 {len(todo)} 条", flush=True)

        idx = 0
        while idx < len(todo) and (pos < MIN_POS or total < MIN_CHECK):
            if BUDGET and global_checked[0] >= BUDGET:
                print(f"[{work}] 达到全局预算 {BUDGET} 篇，停止扩展", flush=True)
                break
            batch = todo[idx:idx + CAP]
            idx += len(batch)
            recs = check_batch(batch, work, w, fam)
            for rec in recs:
                prev[(work, rec["citing_paper_id"])] = rec
                if is_pos(rec):
                    pos += 1
            total += len(recs)
            global_checked[0] += len(recs)
            save()
            print(f"[{work}] 已查 {total} 条，正向 {pos}/{MIN_POS}", flush=True)

        print(f"[{work}] 结束：共查 {total} 条，正向 {pos} 条"
              + ("（达到目标）" if pos >= MIN_POS else "（引用已遍历完）"), flush=True)

    from collections import Counter
    res = list(prev.values())
    print("\n状态:", Counter(r["status"] for r in res))
    print("命中:", Counter(r["match"] for r in res))
    print(f"每篇代表作核查数: {Counter(r['work'] for r in res)}")


if __name__ == "__main__":
    main()
