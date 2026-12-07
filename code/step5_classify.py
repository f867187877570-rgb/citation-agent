"""Step 5: 引用态度分类（正面 / 常规 / 负面 / 未知）+ 著名学者判定。

判据都有明确出处，便于答辩时逐条复核:
  规则层：引用句里的评价性措辞（endorse / adopt / outperform ...）与 S2 的 intents、isInfluential。
  模型层：规则拿不准时，交给 LLM 按固定 schema 判定，并要求原样摘录证据片段（evidence）。
            模型只做"分类"，不允许生成新事实；上下文为空直接判 unknown，绝不脑补。
著名学者判定（两条规则取并集，并标注触发原因）:
  (a) 学术声誉白名单（图灵奖 / ACL-ISCA Fellow 等可公开核验的头衔）；
  (b) 客观指标：S2 h-index >= 60 或总被引 >= 30000。

性能考量:
    引用条目可能上千条，LLM 只用于"值得判、且规则判不了"的部分（冲突样本、长上下文），
    并且只对著名学者做精细判定，其余保留规则标签 —— 这是有意为之的成本/精度折中。
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
RES = os.path.join(HERE, "..", "results")

FAME_ALLOWLIST = {
    "yoshua bengio": "图灵奖(2018)", "geoffrey hinton": "图灵奖(2018)",
    "yann lecun": "图灵奖(2018)", "jurgen schmidhuber": "LSTM 提出者",
    "michael i. jordan": "机器学习领军, AAAS Fellow",
    "christopher manning": "ACL 前主席, Stanford", "dan jurafsky": "ACL Fellow",
    "daniel jurafsky": "ACL Fellow", "noah a. smith": "ACL Fellow",
    "yoav goldberg": "ACL Fellow", "luke zettlemoyer": "ACL Fellow",
    "percy liang": "Stanford, 高被引", "graham neubig": "CMU, 高被引",
    "mirella lapata": "ACL Fellow", "regina barzilay": "ACL Fellow, MIT",
    "kyunghyun cho": "NYU, 高被引", "sebastian riedel": "UCL, 高被引",
    "mike lewis": "Meta AI", "omer levy": "AI2", "samuel r. bowman": "NYU",
    "eduard hovy": "ACL Fellow", "kathleen mckeown": "ACL Fellow",
    "claire cardie": "ACL Fellow",
    "daniel povey": "Kaldi 作者", "steve renals": "ISCA Fellow",
    "mark gales": "ISCA Fellow, Cambridge", "phil woodland": "ISCA Fellow",
    "philip c. woodland": "ISCA Fellow", "haizhou li": "ISCA Fellow",
    "chin-hui lee": "ISCA Fellow", "shinji watanabe": "ESPnet 作者",
    "tara sainath": "Google, 高被引", "dong yu": "Microsoft, 语音领军",
    "li deng": "IEEE Fellow, 语音领军", "frank soong": "IEEE Fellow",
    "geoffrey zweig": "Microsoft", "hermann ney": "ISCA Fellow, RWTH",
    "reinhold haeb-umbach": "ISCA Fellow", "nelson morgan": "IEEE Fellow",
    "hynek hermansky": "ISCA Fellow", "jan cernocky": "ISCA Fellow",
    "lukas burget": "ISCA Fellow", "pascale fung": "IEEE Fellow, HKUST",
    "peng liu": "ISCA Fellow", "steve young": "ISCA Fellow, CUED",
    "alex waibel": "ISCA Fellow", "jean-claude junqua": "IEEE Fellow",
}

POS_CUES = ["state-of-the-art", "state of the art", "outperform", "significantly improve",
            "significantly better", "superior", "effective", "successful", "success",
            "inspired by", "following", "build on", "built upon", "extends", "adopt",
            "leverage", "strong performance", "excellent", "promising", "surpass",
            "achieves", "improves over", "powerful", "remarkable", "outperforms"]
NEG_CUES = ["however", "fail", "fails", "failure", "limited", "cannot", "suffer", "worse",
            "shortcoming", "drawback", "does not", "unable", "nevertheless", "criticiz",
            "restrict", "degrade", "inferior", "poor"]

LLM_PROMPT = """你是严格的引用态度标注员。下面给出引用者论文中提到被引论文的原文片段。

被引论文: {cited}
引用者论文: {citing}
引用上下文:
\"\"\"{ctx}\"\"\"

只依据上下文判断态度，输出 JSON（不要多余文字）：
{{"label": "positive" | "routine" | "negative" | "unknown",
  "evidence": "从上下文原样摘录的关键短语（不超过 80 字）",
  "reason": "一句话理由"}}

标准：positive=明确认可/采用/继承/称其有效或更强；routine=仅罗列或背景交代；
negative=指出缺陷/失败/不如；unknown=上下文不足。不得编造上下文里没有的评价。"""


def normalize_name(n: str) -> str:
    n = (n or "").lower()
    n = re.sub(r"[^a-z\u4e00-\u9fff\.\- ]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def fame_of(authors, profiles):
    best = None
    for a in authors:
        nm = normalize_name(a.get("name"))
        prof = profiles.get(str(a.get("id")) or "") or {}
        h = prof.get("hIndex") or 0
        c = prof.get("citationCount") or 0
        reasons, allow = [], None
        for k, why in FAME_ALLOWLIST.items():
            if nm == k or nm.startswith(k + " ") or (k in nm and len(nm) - len(k) < 6):
                allow = why
                break
        if allow:
            reasons.append(f"白名单:{allow}")
        if h >= 60 or c >= 30000:
            reasons.append(f"h-index={h}/citations={c}")
        if reasons:
            cand = {"id": a.get("id"), "name": a.get("name"), "h_index": h, "citations": c,
                    "affiliations": prof.get("affiliations"), "reasons": reasons,
                    "score": h + (1e5 if allow else 0)}
            if best is None or cand["score"] > best["score"]:
                best = cand
    return best


def rule_label(ctxs):
    text = " ".join(ctxs).lower()
    if not text.strip():
        return "unknown", ""
    pos = [c for c in POS_CUES if c in text]
    neg = [c for c in NEG_CUES if c in text]
    if neg and len(neg) > len(pos):
        return "negative", neg[0]
    if pos and not neg:
        return "positive", pos[0]
    if pos and neg:
        return "conflict", ",".join(pos[:2] + neg[:2])
    return "routine", ""


def main():
    ctx = json.load(open(os.path.join(DATA, "contexts.json"), encoding="utf-8"))
    profiles = json.load(open(os.path.join(DATA, "authors.json"), encoding="utf-8"))

    by_citer = {}
    for rec in ctx:
        for c in rec["citations"]:
            key = c["citing_paper_id"] or c.get("citing_doi") or c["citing_title"]
            e = by_citer.setdefault(key, {
                "citing_paper_id": c["citing_paper_id"], "citing_doi": c.get("citing_doi"),
                "title": c["citing_title"], "year": c["citing_year"], "venue": c["citing_venue"],
                "authors": c["citing_authors"], "cited": [],
            })
            e["cited"].append({"doi": rec["doi"], "title": rec["title"], "year": rec["year"],
                               "contexts": c["contexts"], "intents": c["intents"],
                               "is_influential": c["is_influential"]})

    # 先算 fame，再决定哪些需要 LLM
    items = []
    for key, e in by_citer.items():
        ctxs = [s for c in e["cited"] for s in c["contexts"]]
        label, cue = rule_label(ctxs)
        fame = fame_of(e["authors"], profiles)
        items.append((e, ctxs, label, cue, fame))

    need_llm = [(i, it) for i, it in enumerate(items)
                if it[1] and (it[4] or it[2] == "conflict" or
                              (it[2] == "routine" and len(" ".join(it[1])) > 300))]
    print(f"引用条目 {len(items)}，需 LLM 复核 {len(need_llm)}", flush=True)

    import sys
    sys.path.insert(0, HERE)
    import deepseek_client as ds

    def adjudicate(pair):
        idx, (e, ctxs, label, cue, fame) = pair
        try:
            q = LLM_PROMPT.format(cited=(e["cited"][0]["title"] or "")[:120],
                                  citing=(e["title"] or "")[:120],
                                  ctx=(" || ".join(ctxs))[:1500])
            r = ds.answer("deepseek-flash", q)
            m = re.search(r"\{.*\}", r["content"], re.S)
            d = json.loads(m.group(0)) if m else {}
            lab = d.get("label")
            if lab in ("positive", "routine", "negative", "unknown"):
                return idx, lab, d.get("evidence") or "", "rule+llm"
        except Exception:
            pass
        return idx, ("routine" if label == "conflict" else label), cue, "rule"

    results = {i: (it[2], it[3], "rule") for i, it in enumerate(items)}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for idx, lab, ev, meth in ex.map(adjudicate, need_llm):
            results[idx] = (lab, ev, meth)

    out = []
    for i, (e, ctxs, _, _, fame) in enumerate(items):
        lab, ev, meth = results.get(i, ("unknown", "", "rule"))
        out.append({
            **{k: e[k] for k in ("citing_paper_id", "citing_doi", "title", "year", "venue", "authors")},
            "cited_papers": e["cited"], "n_contexts": len(ctxs),
            "label": lab, "evidence": ev, "method": meth, "famous_author": fame,
        })

    json.dump(out, open(os.path.join(RES, "citations_classified.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    from collections import Counter
    fam = [x for x in out if x["famous_author"]]
    print("态度分布(全部):", Counter(x["label"] for x in out))
    print("态度分布(著名学者):", Counter(x["label"] for x in fam))
    print(f"著名学者 {len(fam)} 位")


if __name__ == "__main__":
    main()
