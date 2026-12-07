"""collect_target.py —— 为"尚未采集"的目标建立项目并跑采集链（供 WebUI 调用）。

背景：WebUI 里未建库的目标原本只能禁用。本脚本让界面可以直接"启动采集"：
  1. 建项目目录（从 02_著名学者引用智能体/code 复制代码骨架，不带数据）；
  2. 按候选信息生成 code/target.py（姓名/别名/姓/名/ORCID/时间区间）；
  3. 生成种子论文清单：ACL Anthology 作者页（若有）+ Semantic Scholar 档案（若有），按 DOI 取并集；
  4. 依次跑 step1..step6（解析 → DOI 反查 → 回查核验 → 三源采集 → 上下文 → 阶段统计）；
  5. 成功后回写 webui/targets.json 的 status/project/note，界面随即可以"开始调研"。

用法:
    python collect_target.py payload.json [--seed-only]
payload.json 字段:
    id, name_cn, name_en, affiliation, homepage, orcid, s2_author_id, acl_person, project, aliases
"""
from __future__ import annotations

import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))      # 02/scripts
BASE = os.path.dirname(HERE)                            # 02_著名学者引用智能体
REG = os.path.join(BASE, "webui", "targets.json")
SKELETON = os.path.join(BASE, "code")
WORKSPACE = "targets_workspace"                          # 采集项目统一放在 02/targets_workspace 下

STEPS = ["step1_parse_publications.py", "step2_resolve_doi.py", "step2b_verify.py",
         "step3_collect_citations.py", "step3b_crossref_counts.py",
         "step4_fetch_contexts.py", "step5_classify.py", "step5b_verify_fame.py",
         "step6_report.py"]


def log(msg):
    print(msg, flush=True)


def name_parts(name_en: str):
    parts = [p for p in re.split(r"\s+", name_en.strip()) if p]
    if len(parts) < 2:
        return "", ""
    return parts[-1], " ".join(parts[:-1])


def build_target_py(p: dict) -> str:
    fam, giv = name_parts(p.get("name_en") or "")
    aliases = list(dict.fromkeys([p.get("name_cn", ""), p.get("name_en", "")] + (p.get("aliases") or [])))
    rx = "|".join(re.escape(a) for a in aliases if a)
    return f'''"""target.py —— 由 collect_target.py 自动生成（目标：{p.get('name_cn') or p.get('name_en')}）。"""

TARGET = {{
    "name_cn": {p.get("name_cn")!r},
    "name_en": {p.get("name_en")!r},
    "affiliation": {p.get("affiliation")!r},
    "homepage": {p.get("homepage")!r},
    "orcid": {p.get("orcid")!r},
    "aliases": {aliases!r},
    "entry_regex": r"""({rx})""",
    "family": {fam.lower()!r},
    "given": {giv.lower()!r},
    "time_range": [1990, 2027],
    "sources": ["Semantic Scholar", "Crossref", "OpenCitations", "开放获取全文"],
    "budget": "免费接口共享配额（S2 限速 6 秒/次）",
}}

NAME_FILTER = TARGET["entry_regex"]
FAMILY = TARGET["family"]
GIVEN = TARGET["given"]
TIME_RANGE = TARGET["time_range"]
'''


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "ignore")


def seed_from_acl(person: str) -> list[dict]:
    if not person:
        return []
    try:
        page = fetch(f"https://aclanthology.org/people/{person}/")
    except Exception as e:
        log(f"[seed] ACL 失败: {e}")
        return []
    out, seen = [], set()
    for m in re.finditer(r"href=/(\d{4}\.[a-z0-9\-]+\.\d+)/?[^>]*>([^<]{5,300})</a>", page):
        aid, title = m.group(1), html.unescape(m.group(2)).strip()
        if aid in seen or not title:
            continue
        seen.add(aid)
        out.append({"doi": f"10.18653/v1/{aid}", "title": title, "year": int(aid[:4]),
                    "venue": "ACL Anthology"})
    log(f"[seed] ACL 作者页 {person}: {len(out)} 篇")
    return out


def seed_from_s2(author_id: str, name_en: str, coauthor_hint: list[str] | None = None) -> list[dict]:
    if not author_id:
        return []
    sys.path.insert(0, SKELETON)
    import s2_client as s2  # noqa: E402
    out = []
    try:
        papers = s2.author_papers(author_id, limit=300,
                                   fields="title,year,venue,externalIds,citationCount,authors")
    except Exception as e:
        log(f"[seed] S2 失败: {e}")
        return []
    hints = [h.lower() for h in (coauthor_hint or []) if h]
    dropped = 0
    for p in papers:
        doi = ((p.get("externalIds") or {}).get("DOI") or "").lower()
        names = [(a.get("name") or "").lower().replace("-", " ") for a in p.get("authors") or []]
        if not doi or (name_en.lower() not in names):
            continue
        # 同名档案常混入他人论文：给一个合作者提示，命中才收（没给提示则不过滤）
        if hints and not any(any(h in n for n in names) for h in hints):
            dropped += 1
            continue
        out.append({"doi": doi, "title": p["title"], "year": p.get("year"),
                    "venue": p.get("venue") or ""})
    if hints and not out and dropped:
        log(f"[seed] 合作者过滤后为空（丢弃 {dropped} 篇），回退为不过滤")
        return seed_from_s2(author_id, name_en, None)
    log(f"[seed] S2 档案 {author_id}: {len(out)} 篇" + (f"（合作者过滤丢弃 {dropped} 篇）" if hints else ""))
    return out


def main():
    payload_path = sys.argv[1]
    seed_only = "--seed-only" in sys.argv
    p = json.load(open(payload_path, encoding="utf-8-sig"))
    project = p["project"]
    proj_dir = os.path.join(BASE, project)
    code_dir = os.path.join(proj_dir, "code")
    data_dir = os.path.join(proj_dir, "data")

    # ① 骨架
    os.makedirs(code_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(os.path.join(proj_dir, "results"), exist_ok=True)
    os.makedirs(os.path.join(proj_dir, "output", "process"), exist_ok=True)
    copied = 0
    for f in os.listdir(SKELETON):
        if f.endswith(".py") and f != "target.py":
            shutil.copy2(os.path.join(SKELETON, f), os.path.join(code_dir, f))
            copied += 1
    log(f"[骨架] 复制 {copied} 个脚本 -> {code_dir}")

    # ② target.py
    open(os.path.join(code_dir, "target.py"), "w", encoding="utf-8").write(build_target_py(p))
    log(f"[配置] target.py 已生成（family={name_parts(p.get('name_en') or '')[0].lower()}）")

    # ③ 种子
    rows = seed_from_acl(p.get("acl_person", "")) + seed_from_s2(p.get("s2_author_id", ""),
                                                                 p.get("name_en", ""),
                                                                 p.get("coauthor_hint") or [])
    seen, uniq = set(), []
    for r in rows:
        d = r["doi"].lower()
        if d not in seen:
            seen.add(d)
            uniq.append(r)
    if not uniq:
        log("[种子] 未获得任何论文，采集终止")
        return 2
    lines = [f"{i}. {p.get('name_en') or p.get('name_cn')} et al. {r['title']}. "
             f"{r.get('venue','')}, {r.get('year','')}" for i, r in enumerate(uniq, 1)]
    io.open(os.path.join(data_dir, "publication_raw.txt"), "w", encoding="utf-8").write("\n".join(lines))
    log(f"[种子] 去重后 {len(uniq)} 条 -> data/publication_raw.txt")

    if seed_only:
        log("COLLECT_SEED_OK")
        return 0

    # ④ 采集链
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for step in STEPS:
        log(f"=== 运行 {step} ===")
        r = subprocess.run([sys.executable, step], cwd=code_dir, env=env,
                           capture_output=False)
        if r.returncode != 0:
            log(f"[失败] {step} 返回码 {r.returncode}")
            return r.returncode

    # ⑤ 回写注册表
    reg = json.load(open(REG, encoding="utf-8"))
    for t in reg["targets"]:
        if t["id"] == p["id"]:
            t.update({"project": project, "status": "ready",
                      "note": f"已采集 {len(uniq)} 条种子（collect_target 生成）"})
            break
    else:
        reg["targets"].append({"id": p["id"], "name_cn": p.get("name_cn") or p.get("name_en"),
                               "name_en": p.get("name_en"), "aliases": p.get("aliases") or [],
                               "affiliation": p.get("affiliation", ""), "homepage": p.get("homepage", ""),
                               "project": project, "status": "ready",
                               "note": f"已采集 {len(uniq)} 条种子（collect_target 生成）"})
    json.dump(reg, open(REG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"COLLECT_OK {len(uniq)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
