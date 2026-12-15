"""server.py —— 调研智能体的 WebUI 后端（仅用标准库，无第三方依赖）。

功能对应课程"交互界面与可视化展示"扩展项：
  GET  /                    单页界面
  GET  /api/targets         已注册目标列表
  POST /api/resolve         输入调研目标：唯一命中直接返回；有冲突返回候选（供点选）
  POST /api/run             启动一次运行（后台子进程），返回 run_id
  GET  /api/stream?run=...   SSE：实时推送阶段与日志
  GET  /api/report?run=...   运行结束后返回渲染好的报告 + 证据表 + 覆盖统计
  GET  /files?target=&name= 下载报告 PDF / 证据表 CSV / Markdown

设计原则：不引第三方 Web 框架（本机没有 FastAPI/Flask 也能跑），
运行真实流水线（run_agent.py），界面只是它的观察窗。
"""
from __future__ import annotations

import csv
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

# 在非 UTF-8 控制台（如 cp936/cp932）下，print 中文会抛 UnicodeEncodeError，
# 导致从 exe/快捷方式启动时服务直接退出。统一改成 UTF-8 并容错。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)                 # 02_著名学者引用智能体/
sys.path.insert(0, HERE)
import md2html                                 # noqa: E402

TARGETS = json.load(open(os.path.join(HERE, "targets.json"), encoding="utf-8"))["targets"]
RUNS: dict[str, dict] = {}
PORT = int(os.environ.get("WEBUI_PORT", "8765"))


# ---------------- 目标解析 ----------------
def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def cand(t: dict, runnable: bool, reason: str = "") -> dict:
    # ready 但目录缺失（被清理/移动）时自动降级为不可运行
    if t.get("status") == "ready" and t.get("project") and not os.path.isdir(os.path.join(BASE, t["project"])):
        runnable, reason = False, "工作目录缺失，可点「启动采集」重建"
    return {k: t.get(k) for k in ("id", "name_cn", "name_en", "affiliation", "homepage",
                                  "status", "note", "project", "s2_author_id", "acl_person")} | {
        "runnable": runnable, "reason": reason}


AUTHOR_CACHE = os.path.join(HERE, "_author_cache.json")
CACHE_TTL = 30 * 24 * 3600          # 机构缓存 30 天；只缓存查到的结果，查不到不落盘


def _load_author_cache() -> dict:
    try:
        return json.load(open(AUTHOR_CACHE, encoding="utf-8"))
    except Exception:
        return {}


def _save_author_cache(c: dict):
    try:
        json.dump(c, open(AUTHOR_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def _tokens(name: str) -> list[str]:
    """英文按词、中文按字切分；先把 Lü / é 之类的变音符号归一成 ASCII。"""
    import unicodedata
    s = unicodedata.normalize("NFKD", (name or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("ü", "u").replace("ø", "o").replace("ß", "ss")
    return re.findall(r"[a-z]+|[\u4e00-\u9fff]", s)


def name_score(query: str, cand: str) -> int:
    """姓名匹配打分：100 完全一致；90 词集相同；60 允许一个多余词且尾词一致；否则 0。"""
    q, c = _tokens(query), _tokens(cand)
    if not q or not c:
        return 0
    if "".join(q) == "".join(c):
        return 100
    if len(q) == len(c):
        ok = 0
        for t in q:
            if t in c or any(len(t) == 1 and x.startswith(t) for x in c) or \
               any(len(x) == 1 and t.startswith(x) for x in c):
                ok += 1
        return 90 if ok == len(q) else 0
    if abs(len(q) - len(c)) == 1 and q[-1] == c[-1]:
        small, big = (q, c) if len(q) < len(c) else (c, q)
        if all(any(x == t or (len(x) == 1 and t.startswith(x)) for t in big) for x in small):
            return 60
    return 0


def _oa_get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "citation-agent/1.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.load(r)


def _inst_of(author_obj: dict) -> str:
    insts = author_obj.get("last_known_institutions") or []
    if insts:
        return insts[0].get("display_name") or ""
    return ""


def openalex_author(name: str) -> dict:
    """用 OpenAlex 补机构：姓名模糊匹配；多家同名机构时如实并列，不硬选一个。"""
    key = re.sub(r"[\s\-_.·]", "", (name or "")).lower()
    if not key:
        return {}
    cache = _load_author_cache()
    hit = cache.get(key)
    if hit and time.time() - hit.get("at", 0) < CACHE_TTL and hit.get("affiliation"):
        return hit

    info = {}
    try:
        d = _oa_get("https://api.openalex.org/authors?" + urllib.parse.urlencode(
            {"search": name, "per-page": 25, "mailto": "citation-agent@example.com"}))
        cands = []
        for a in d.get("results") or []:
            sc = name_score(name, a.get("display_name") or "")
            inst = _inst_of(a)
            if sc >= 60 and inst:
                cands.append((sc, a.get("works_count") or 0, inst))
        if cands:
            # 先按匹配分，再按作品数排序；把不同机构并列出来
            cands.sort(key=lambda x: (-x[0], -x[1]))
            top = cands[0][0]
            insts = []
            for sc, works, inst in cands:
                if sc < top:
                    break
                if inst not in insts:
                    insts.append(inst)
            if len(insts) == 1:
                info = {"affiliation": insts[0], "works": cands[0][1], "src": "openalex-name"}
            else:
                info = {"affiliation": "同名多机构：" + " / ".join(insts[:3]),
                        "src": "openalex-name-multi"}
    except Exception:
        pass

    if info:
        info["at"] = time.time()
        cache[key] = info
        _save_author_cache(cache)
    return info


def openalex_by_doi(doi: str, name: str) -> dict:
    """用代表作 DOI 查 OpenAlex 作品，再从作者列表里按姓名匹配拿机构。"""
    if not doi:
        return {}
    try:
        d = _oa_get("https://api.openalex.org/works/doi:" + urllib.parse.quote(doi))
    except Exception:
        return {}
    best, best_score = None, 0
    for au in d.get("authorships") or []:
        an = (au.get("author") or {}).get("display_name") or ""
        sc = name_score(name, an)
        if sc > best_score:
            best, best_score = au, sc
    if not best or best_score < 60:
        return {}
    insts = [i.get("display_name") for i in (best.get("institutions") or []) if i.get("display_name")]
    if not insts:
        return {}
    return {"affiliation": insts[0], "src": "openalex-doi", "at": time.time()}


def pinyin_variants(name: str) -> list[str]:
    """中文姓名 → 英文拼音写法（供 OpenAlex 检索）。

    例如 陆奇 → ["Qi Lu", "Lu Qi"]；欧阳明 → ["Ming Ouyang", "Ouyang Ming", "Ming Ou Yang"]。
    依赖 pypinyin；未安装时返回空列表，不影响其它功能。
    """
    cn = "".join(re.findall(r"[\u4e00-\u9fff]", name or ""))
    if not cn:
        return []
    try:
        from pypinyin import lazy_pinyin
    except Exception:
        return []
    syl = [x for x in lazy_pinyin(cn) if x.strip()]
    if not syl:
        return []
    compound = ("欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "尉迟", "公孙", "慕容",
                "长孙", "宇文", "司徒", "司空", "令狐", "夏侯", "轩辕", "独孤", "南宫",
                "西门", "东郭", "百里", "呼延", "端木", "澹台", "公冶", "拓跋")
    chars = list(cn)
    is_compound = len(chars) >= 3 and "".join(chars[:2]) in compound
    if is_compound:
        surname = "".join(syl[:2])
        given = "".join(syl[2:])
    else:
        surname = syl[0]
        given = "".join(syl[1:])
    if not given:
        return []
    cap = lambda x: x[:1].upper() + x[1:]
    out = [f"{cap(given)} {cap(surname)}", f"{cap(surname)} {cap(given)}"]
    if is_compound:                           # 复姓再给一个拆开的写法：Ming Ou Yang
        out.append(f"{cap(given)} {cap(syl[0])} {cap(syl[1])}")
    gsyl = syl[2:] if is_compound else syl[1:]
    if len(gsyl) >= 2:                        # 双字名再给拆开 / 连字符写法：Fei Fei Li、Fei-Fei Li
        g2 = " ".join(cap(x) for x in gsyl)
        out.append(f"{g2} {cap(surname)}")
        out.append(f"{'-'.join(cap(x) for x in gsyl)} {cap(surname)}")
    seen, uniq = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


def openalex_cn(name: str) -> dict:
    """中文姓名：转拼音后到 OpenAlex 检索同名档案，返回机构（标注为拼音匹配）。"""
    variants = pinyin_variants(name)
    if not variants:
        return {}
    insts, used = [], ""
    for v in variants:
        try:
            d = _oa_get("https://api.openalex.org/authors?" + urllib.parse.urlencode(
                {"search": v, "per-page": 10, "mailto": "citation-agent@example.com"}))
        except Exception:
            continue
        for a in d.get("results") or []:
            sc = name_score(v, a.get("display_name") or "")
            inst = _inst_of(a)
            if sc >= 90 and inst:
                if inst not in insts:
                    insts.append(inst)
                used = used or v
        if insts:
            break
    if not insts:
        return {}
    if len(insts) == 1:
        return {"affiliation": insts[0], "src": "openalex-pinyin",
                "variant": used, "at": time.time()}
    return {"affiliation": "同名多机构（拼音 " + used + "）：" + " / ".join(insts[:3]),
            "src": "openalex-pinyin-multi", "variant": used, "at": time.time()}


def enrich_affiliation(name: str, doi: str = "") -> dict:
    """机构补全总入口：缓存 → DOI 核验（最可信）→ 姓名匹配。返回 {affiliation, src, confidence}。"""
    key = re.sub(r"[\s\-_.·]", "", (name or "")).lower()
    cache = _load_author_cache()
    hit = cache.get(key)
    if hit and time.time() - hit.get("at", 0) < CACHE_TTL and hit.get("affiliation"):
        return hit
    info = {}
    if doi:
        info = openalex_by_doi(doi, name)          # 有 DOI 时优先，能直接落到作者条目
        if info.get("affiliation"):
            info["confidence"] = "high"
    is_cn = bool(re.search(r"[\u4e00-\u9fff]", name or ""))
    if not info.get("affiliation") and is_cn:
        info = openalex_cn(name) or {}             # 中文名优先走拼音（OpenAlex 中文档案噪声大）
        if info.get("affiliation"):
            info["confidence"] = ("low" if info.get("src") == "openalex-pinyin-multi"
                                  else "medium")
    if not info.get("affiliation"):
        info = openalex_author(name) or {}
        if info.get("affiliation"):
            info["confidence"] = ("low" if info.get("src") == "openalex-name-multi"
                                  else "medium")
    if info.get("affiliation"):
        cache[key] = info
        _save_author_cache(cache)
    return info


def s2_candidates(q: str) -> tuple[list[dict], str]:
    """按姓名联网检索作者；返回 (候选列表, 状态说明)。

    每个候选带上：单位、主页、论文数/引用数/h-index、被引最高的 3 篇代表作。
    同名人数由返回结果里同名（归一化后相同）的候选数决定。
    """
    code_dir = os.path.join(BASE, "code")
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    try:
        import s2_client as s2
    except Exception as e:
        return [], f"无法加载 Semantic Scholar 客户端：{e}"

    try:
        raw = s2.author_search(q, limit=8)
    except Exception as e:
        msg = str(e)
        if "429" in msg or "Too Many" in msg:
            return [], "Semantic Scholar 暂时限流（429），请稍后重试或改用英文名"
        return [], f"联网检索失败：{type(e).__name__}"

    # 中文名：若 S2 没给出同名的英文档案，再用拼音补检一次（李飞飞 → Fei-Fei Li）
    via = ""
    if re.search(r"[\u4e00-\u9fff]", q or ""):
        def _k(n):
            return re.sub(r"[\s\-_.·]", "", (n or "")).lower()
        if not any(_k(a.get("name")) == _k(q) for a in raw):
            for v in pinyin_variants(q)[:2]:
                try:
                    more = s2.author_search(v, limit=8)
                except Exception:
                    break
                hit = [a for a in more if name_score(v, a.get("name") or "") >= 90]
                if hit:
                    raw = raw + hit
                    via = v
                    break

    # 去重（同一 authorId 只保留一次），并按被引数排序
    seen, rows = set(), []
    for a in raw:
        aid = a.get("authorId")
        if not aid or aid in seen:
            continue
        seen.add(aid)
        rows.append(a)
    rows.sort(key=lambda a: a.get("citationCount") or 0, reverse=True)

    # 同名判定：归一化姓名完全一致（去空格/连字符/大小写）
    def key(n):
        return re.sub(r"[\s\-_.·]", "", (n or "")).lower()

    qk = key(q)
    exact = [a for a in rows if key(a.get("name")) == qk]
    if not exact and via:
        exact = [a for a in rows if name_score(via, a.get("name") or "") >= 90]
    pool = exact if exact else rows[:3]

    out = []
    for a in pool[:8]:
        papers = a.get("papers") or []
        papers = [p for p in papers if p.get("title")]
        papers.sort(key=lambda p: p.get("citationCount") or 0, reverse=True)
        top, top_doi = [], ""
        for p in papers[:3]:
            doi = ((p.get("externalIds") or {}).get("DOI") or "").lower()
            top.append({"title": p.get("title"), "year": p.get("year"), "venue": p.get("venue"),
                        "cites": p.get("citationCount"), "doi": doi})
            top_doi = top_doi or doi
        if not top:                      # 搜索接口没返回 papers 时补一次
            try:
                top = s2.author_top_papers(a["authorId"], k=3)
            except Exception:
                top = []
        aff = "；".join([x for x in (a.get("affiliations") or []) if x]) or ""
        extra = ""
        if not aff and not top_doi:
            # 代表作没带 DOI 时，再翻一次该档案的论文列表找一个 DOI，供 OpenAlex 反查
            try:
                ps = s2.author_papers(a["authorId"], limit=20,
                                      fields="title,year,externalIds,citationCount")
                ps.sort(key=lambda p: p.get("citationCount") or 0, reverse=True)
                for p in ps:
                    d = ((p.get("externalIds") or {}).get("DOI") or "").lower()
                    if d:
                        top_doi = d
                        break
            except Exception:
                pass
        if not aff:                       # S2 没给机构 → OpenAlex（DOI 核验优先，其次姓名/拼音匹配）
            got = enrich_affiliation(a.get("name") or "", top_doi)
            inst = got.get("affiliation") or ""
            conf = got.get("confidence") or ""
            src = got.get("src") or ""
            if inst:
                is_cn = bool(re.search(r"[\u4e00-\u9fff]", a.get("name") or ""))
                if conf == "high":
                    aff = f"{inst}（据代表作 DOI 核验）"
                elif src.startswith("openalex-pinyin"):
                    variant = got.get("variant") or ""
                    aff = (f"{inst}（需人工核实）" if src.endswith("-multi")
                           else f"{inst}（按拼音 {variant} 匹配）")
                elif conf == "low":
                    aff = f"{inst}（需人工核实）"
                elif is_cn:
                    # 中文名在 OpenAlex 上同名档案很多，只作候选提示，不当作已确认机构
                    aff = f"未登记（OpenAlex 同名候选：{inst}）"
                else:
                    aff = f"{inst}（OpenAlex 同名档案）"
        if not aff:
            aff = "（S2/OpenAlex 未登记机构）"
        out.append({
            "id": f"s2:{a['authorId']}", "name_cn": "", "name_en": a.get("name"),
            "affiliation": aff, "homepage": a.get("homepage") or "",
            "s2_author_id": str(a["authorId"]), "acl_person": "",
            "status": "not_built", "project": None, "runnable": False,
            "note": (f"{a.get('paperCount') or '?'} 篇 / {a.get('citationCount') or '?'} 次引用 / "
                     f"h-index {a.get('hIndex') if a.get('hIndex') is not None else '?'}"
                     + (f" ｜ 同名 {len(exact)} 位" if len(exact) > 1 else "") + extra),
            "papers": top,
            "reason": "S2 候选：点击「启动采集」拉取种子后即可调研",
        })
    if not out:
        return [], f"Semantic Scholar 未检索到「{q}」的作者档案"
    if exact and via:
        tag = f"按拼音「{via}」检索到 {len(exact)} 位同名学者"
    elif exact:
        tag = f"找到 {len(exact)} 位同名学者"
    else:
        tag = "未找到完全同名的档案，以下为最接近的 3 条"
    return out, tag


def resolve(q: str) -> dict:
    nq = norm(q)
    if not nq:
        return {"kind": "choose", "reason": "请输入调研目标（姓名或英文名）",
                "candidates": [cand(t, t["status"] == "ready") for t in TARGETS]}
    hits = []
    for t in TARGETS:
        keys = [norm(t["name_cn"]), norm(t["name_en"])] + [norm(a) for a in t.get("aliases", [])]
        if any(nq == k or (len(nq) >= 2 and (nq in k or k in nq)) for k in keys if k):
            hits.append(t)
    if len(hits) == 1:
        t = hits[0]
        ready = t["status"] == "ready"
        return {"kind": "resolved", "target": cand(t, ready,
                                                    "" if ready else "该目标尚未建库，无法直接运行"),
                "hint": "唯一命中，可直接开始" if ready else "命中唯一目标，但尚未建库"}
    if len(hits) > 1:
        return {"kind": "choose", "reason": f"「{q}」匹配到 {len(hits)} 个候选，请选择具体目标",
                "candidates": [cand(t, t["status"] == "ready",
                                    "" if t["status"] == "ready" else "同名/未建库") for t in hits]}
    # 没有本地命中：联网按姓名检索作者（含单位、主页、代表作）
    remote, note = s2_candidates(q)
    if len(remote) == 1:
        return {"kind": "resolved", "target": remote[0],
                "hint": f"{note}，可直接「启动采集」"}
    if remote:
        return {"kind": "choose",
                "reason": f"「{q}」：{note}。请按单位与代表作选择具体学者",
                "candidates": remote}
    if note:
        return {"kind": "choose", "reason": note,
                "candidates": [cand(t, t["status"] == "ready") for t in TARGETS]}
    return {"kind": "choose", "reason": f"未找到「{q}」。可先选一个已建库目标，或换用英文名/机构名",
            "candidates": [cand(t, t["status"] == "ready") for t in TARGETS]}


# ---------------- 运行 ----------------
def output_dir(project: str) -> str:
    return os.path.join(BASE, project, "output")


def load_registry():
    global TARGETS
    TARGETS = json.load(open(os.path.join(HERE, "targets.json"), encoding="utf-8"))["targets"]


def _int_param(v, default, lo=1, hi=500):
    try:
        n = int(v)
    except Exception:
        return default
    return max(lo, min(hi, n))


def start_run(target_id: str, mode: str = "rebuild", works=12, cap=12,
              min_pos=4, min_check=12, start_year=0, end_year=9999,
              sources="s2,oc,crossref,oa", rules="R1,R2,R3,R4,R5",
              min_cites=60, min_oa=15, top_k=12, budget=0) -> dict:
    t = next((x for x in TARGETS if x["id"] == target_id), None)
    if not t:
        return {"ok": False, "error": "未知目标"}
    if t["status"] != "ready" or not t.get("project"):
        return {"ok": False, "error": t.get("note") or "该目标尚未建库"}
    proj = os.path.join(BASE, t["project"])
    code = os.path.join(proj, "code")
    if not os.path.isdir(code):
        return {"ok": False, "error": f"找不到项目目录 {code}"}

    works = _int_param(top_k if top_k else works, 12, 1, 30)
    cap = _int_param(cap, 12, 1, 100)
    min_pos = _int_param(min_pos, 4, 1, 50)
    min_check = _int_param(min_check, cap, 1, 200)
    start_year = _int_param(start_year, 0, 0, 2100)
    end_year = _int_param(end_year, 9999, 0, 2100)
    min_cites = _int_param(min_cites, 60, 0, 100000)
    min_oa = _int_param(min_oa, 15, 0, 10000)
    budget = _int_param(budget, 0, 0, 5000)
    src = ",".join([x for x in str(sources).split(",") if x]) or "s2,oc,crossref,oa"
    rls = ",".join([x for x in str(rules).split(",") if x]) or "R1,R2,R3,R4,R5"
    if mode == "replay":
        args = [sys.executable, "run_agent.py", "--replay"]
    else:
        args = [sys.executable, "run_agent.py", "--rebuild" if mode == "rebuild" else "--full",
                "--works", str(works), "--top-k", str(works), "--cap", str(cap),
                "--min-pos", str(min_pos), "--min-check", str(min_check),
                "--from", str(start_year), "--to", str(end_year),
                "--sources", src, "--rules", rls,
                "--min-cites", str(min_cites), "--min-oa", str(min_oa), "--budget", str(budget)]
    return spawn(args, code, t, "run")


def start_collect(payload: dict) -> dict:
    """为未采集目标建立项目并跑采集链。payload 可只给 id（从注册表补齐），也可带候选信息。"""
    # 先按 id 找注册表条目（如果调用方只传了 id）
    t = next((x for x in TARGETS if x["id"] == payload.get("id")), None)
    name_en = (payload.get("name_en") or (t or {}).get("name_en") or "").strip()
    name_cn = (payload.get("name_cn") or (t or {}).get("name_cn") or "").strip()
    if not name_en and not name_cn:
        return {"ok": False, "error": "缺少姓名"}
    s2_id = payload.get("s2_author_id") or (t or {}).get("s2_author_id") or ""
    acl = payload.get("acl_person") or (t or {}).get("acl_person") or ""
    if not s2_id and not acl:
        return {"ok": False, "error": "缺少可用的消歧线索（S2 作者 ID 或 ACL 作者页），无法自动采集"}

    # 未登记则按姓名再找一次，仍没有就新建
    if t is None:
        t = next((x for x in TARGETS
                  if (name_en and x.get("name_en", "").lower() == name_en.lower())
                  or (name_cn and x.get("name_cn") == name_cn)), None)
    if t is None:
        safe = re.sub(r"[^\w\u4e00-\u9fff]+", "", name_cn or name_en)[:12]
        t = {"id": f"s2_{payload.get('s2_author_id') or safe}", "name_cn": name_cn or name_en,
             "name_en": name_en, "aliases": [name_cn, name_en], "affiliation": payload.get("affiliation", ""),
             "homepage": payload.get("homepage", ""), "orcid": payload.get("orcid", ""),
             "s2_author_id": payload.get("s2_author_id", ""), "acl_person": payload.get("acl_person", ""),
             "project": f"targets_workspace/04_采集_{safe}", "status": "not_built", "note": "待采集"}
        TARGETS.append(t)

    if not t.get("project"):
        safe = re.sub(r"[^\w\u4e00-\u9fff]+", "", name_cn or name_en)[:12]
        t["project"] = f"targets_workspace/04_采集_{safe}"

    job = {**t, **{k: v for k, v in payload.items() if v}}
    job["project"] = t["project"]
    os.makedirs(os.path.join(HERE, "_payloads"), exist_ok=True)
    pj = os.path.join(HERE, "_payloads", f"{t['id']}.json")
    json.dump(job, open(pj, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    return spawn([sys.executable, os.path.join(BASE, "scripts", "collect_target.py"), pj],
                 BASE, t, "collect")


def spawn(args, cwd, target, kind):
    run_id = uuid.uuid4().hex[:8]
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", bufsize=1, env=env)
    q: queue.Queue = queue.Queue()
    st = {"id": run_id, "target": target, "proc": proc, "queue": q, "status": "running",
          "stage": "", "lines": [], "started": time.time(), "mode": kind, "kind": kind}
    RUNS[run_id] = st

    def pump():
        for line in proc.stdout:
            line = line.rstrip("\n")
            m = re.match(r"=== 运行 (\S+) ===", line)
            if m:
                st["stage"] = m.group(1)
            st["lines"].append(line)
            q.put(("log", line))
        code_ = proc.wait()
        st["status"] = "done" if code_ == 0 else "failed"
        st["elapsed"] = round(time.time() - st["started"], 1)

        if kind == "collect":
            # 采集完成后刷新注册表，界面即可看到新目标
            try:
                load_registry()
                q.put(("log", "[采集] 注册表已刷新，可在目标列表中开始调研"))
            except Exception as e:
                q.put(("log", f"[采集] 刷新注册表失败：{e}"))
        else:
            # 调研结束后自动归集到 output/调研结果<姓名>/
            try:
                pub = subprocess.run([sys.executable, os.path.join(BASE, "scripts", "publish_results.py"), target["id"]],
                                     capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=180)
                for line in (pub.stdout or "").splitlines():
                    q.put(("log", "[归集] " + line))
            except Exception as e:
                q.put(("log", f"[归集] 失败：{e}"))
        q.put(("done", st["status"]))

    threading.Thread(target=pump, daemon=True).start()
    return {"ok": True, "run_id": run_id, "kind": kind, "target": cand(target, True)}


def build_report(project: str) -> dict:
    out = output_dir(project)
    reports = sorted([f for f in os.listdir(out) if f.startswith("调研报告_") and f.endswith(".md")],
                     key=lambda f: os.path.getmtime(os.path.join(out, f)), reverse=True)
    rep_md = os.path.join(out, reports[0]) if reports else None
    report_html = md2html.render(open(rep_md, encoding="utf-8").read()) if rep_md else "<p>未找到报告</p>"

    cov = os.path.join(out, "覆盖统计.md")
    coverage_html = md2html.render(open(cov, encoding="utf-8").read()) if os.path.exists(cov) else ""

    rows = []
    ev = os.path.join(out, "证据表.csv")
    if os.path.exists(ev):
        with open(ev, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))

    files = {}
    for name in ("调研报告_俞凯.pdf", "调研报告_王瑞.pdf", "调研报告_俞凯.md",
                 "调研报告_王瑞.md", "证据表.csv", "覆盖统计.md", "evidence.json"):
        p = os.path.join(out, name)
        if os.path.exists(p):
            files[name] = os.path.getsize(p)
    return {"report_html": report_html, "coverage_html": coverage_html,
            "evidence": rows, "files": files}


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "CitationAgentWebUI/1.0"

    def log_message(self, *a):          # 静音，避免刷屏
        pass

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            body = open(os.path.join(HERE, "index.html"), "rb").read()
            return self._send(200, body, "text/html; charset=utf-8")
        if u.path == "/api/targets":
            return self._json([cand(t, t["status"] == "ready") for t in TARGETS])
        if u.path == "/api/stream":
            return self._stream(parse_qs(u.query).get("run", [""])[0])
        if u.path == "/api/report":
            qs = parse_qs(u.query)
            run = RUNS.get(qs.get("run", [""])[0])
            proj = run["target"]["project"] if run else (qs.get("project", [""])[0] or None)
            if not proj:
                return self._json({"ok": False, "error": "缺少 project 或 run"}, 400)
            return self._json({"ok": True, **build_report(proj)})
        if u.path == "/files":
            qs = parse_qs(u.query)
            t = next((x for x in TARGETS if x["id"] == qs.get("target", [""])[0]), None)
            name = os.path.basename(unquote(qs.get("name", [""])[0]))
            if not t or not t.get("project"):
                return self._json({"ok": False, "error": "unknown target"}, 404)
            p = os.path.join(output_dir(t["project"]), name)
            if not os.path.exists(p):
                return self._json({"ok": False, "error": "not found"}, 404)
            ctype = ("application/pdf" if name.endswith(".pdf") else
                     "text/csv; charset=utf-8" if name.endswith(".csv") else
                     "text/markdown; charset=utf-8")
            return self._send(200, open(p, "rb").read(), ctype)
        return self._json({"ok": False, "error": "not found"}, 404)

    def _stream(self, run_id: str):
        st = RUNS.get(run_id)
        if not st:
            return self._json({"ok": False, "error": "unknown run"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.write(f"event: stage\ndata: {json.dumps(st['stage'], ensure_ascii=False)}\n\n"
                             .encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    kind, payload = st["queue"].get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    if st["status"] != "running":
                        break
                    continue
                data = json.dumps(payload, ensure_ascii=False)
                if kind == "log":
                    self.wfile.write(f"event: log\ndata: {data}\n\n".encode("utf-8"))
                else:
                    # done 事件只发纯文本 `done` / `failed`：
                    # 之前发了 JSON 字符串 `"done"`（带引号），前端 `e.data === "done"` 永远不成立，
                    # 于是每次运行都显示“运行失败”。
                    self.wfile.write(f"event: done\ndata: {payload}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    break
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        u = urlparse(self.path)
        try:
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8") or "{}")
        except Exception:
            body = {}
        if u.path == "/api/resolve":
            return self._json(resolve(str(body.get("query", ""))))
        if u.path == "/api/run":
            res = start_run(str(body.get("target_id", "")), str(body.get("mode", "rebuild")),
                            body.get("works", 12), body.get("cap", 12),
                            body.get("min_pos", 4), body.get("min_check", 12),
                            body.get("start_year", 0), body.get("end_year", 9999),
                            body.get("sources", "s2,oc,crossref,oa"),
                            body.get("rules", "R1,R2,R3,R4,R5"),
                            body.get("min_cites", 60), body.get("min_oa", 15),
                            body.get("top_k", 12), body.get("budget", 0))
            return self._json(res, 200 if res.get("ok") else 400)
        if u.path == "/api/collect":
            res = start_collect(body)
            return self._json(res, 200 if res.get("ok") else 400)
        return self._json({"ok": False, "error": "not found"}, 404)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"WebUI: http://127.0.0.1:{PORT}")
    print("已注册目标:", ", ".join(f"{t['name_cn']}({t['status']})" for t in TARGETS))
    srv.serve_forever()


if __name__ == "__main__":
    main()
