"""补齐：对最终正向证据不足 4 条的代表作，把剩余可核查的开放全文引用全部查完。"""
import json
import os
import sys

sys.argv = ["step9_fulltext_check.py", "12", "4"]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import step9_fulltext_check as s9

DATA = s9.DATA
works = json.load(open(os.path.join(DATA, "works_selected.json"), encoding="utf-8"))["selected"]
ctx = {r["paper_id"]: r for r in json.load(open(os.path.join(DATA, "contexts.json"), encoding="utf-8"))}
oa = {c["citing_paper_id"]: c for c in
      json.load(open(os.path.join(DATA, "citing_oa.json"), encoding="utf-8")) if c.get("citing_paper_id")}
s9.oa_global = oa
checks = json.load(open(os.path.join(DATA, "fulltext_checks.json"), encoding="utf-8"))
ev = json.load(open(os.path.join(os.path.dirname(DATA), "output", "evidence.json"), encoding="utf-8"))
pos = {}
for e in ev:
    if e.get("counts_as_positive"):
        pos[e["work"]] = pos.get(e["work"], 0) + 1
checked = {(r["work"], r["citing_paper_id"]) for r in checks}

for wi, w in enumerate(works, 1):
    work = f"W{wi}"
    if pos.get(work, 0) >= 4:
        continue
    cands = []
    for c in ctx[w["paper_id"]]["citations"]:
        o = oa.get(c["citing_paper_id"]) or {}
        if not o.get("oa_pdf"):
            continue
        url = s9.rewrite_url(o["oa_pdf"], o.get("arxiv_id"), c.get("citing_doi"))
        if url and (work, c["citing_paper_id"]) not in checked:
            cands.append((c, url))
    if not cands:
        print(f"[{work}] 已无可查候选（正向 {pos.get(work, 0)}）")
        continue
    cr = next((c for c in json.load(open(os.path.join(DATA, "corpus_verified.json"), encoding="utf-8"))
               if (c.get("doi") or "").lower() == (w.get("doi") or "").lower()), {})
    fam = (cr.get("cr_authors") or [""])[0].split()[-1] if cr.get("cr_authors") else ""
    print(f"[{work}] 正向 {pos.get(work, 0)}，补查 {len(cands)} 条", flush=True)
    recs = s9.check_batch(cands, work, w, fam)
    checks.extend(recs)
    json.dump(checks, open(os.path.join(DATA, "fulltext_checks.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
print("补查完成，总记录:", len(checks))
