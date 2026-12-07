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


def _load_author_cache() -> dict:
    try:
        return json.load(open(AUTHOR_CACHE, encoding="utf-8"))
    except Exception:
        return {}


def openalex_author(name: str) -> dict:
    """用 OpenAlex 补机构信息（S2 的作者检索经常不返回 affiliations）。

    只接受归一化姓名完全一致的第一条结果；结果写入本地缓存，避免重复请求。
    """
    key = re.sub(r"[\s\-_.·]", "", (name or "")).lower()
    if not key:
        return {}
    cache = _load_author_cache()
    if key in cache:
        return cache[key]
    info = {}
    try:
        url = ("https://api.openalex.org/authors?"
               + urllib.parse.urlencode({"search": name, "per-page": 5,
                                         "mailto": "citation-agent@example.com"}))
        req = urllib.request.Request(url, headers={"User-Agent": "citation-agent/1.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.load(r).get("results") or []
        for a in data:
            if re.sub(r"[\s\-_.·]", "", (a.get("display_name") or "")).lower() != key:
                continue
            insts = a.get("last_known_institutions") or []
            info = {
                "affiliation": (insts[0].get("display_name") if insts else "") or "",
                "works": a.get("works_count"),
                "cited": a.get("cited_by_count"),
                "openalex": a.get("id"),
            }
            break
    except Exception:
        info = {}
    cache[key] = info
    try:
        json.dump(cache, open(AUTHOR_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass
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
    pool = exact if exact else rows[:3]

    out = []
    for a in pool[:8]:
        papers = a.get("papers") or []
        papers = [p for p in papers if p.get("title")]
        papers.sort(key=lambda p: p.get("citationCount") or 0, reverse=True)
        top = [{"title": p.get("title"), "year": p.get("year"), "venue": p.get("venue"),
                "cites": p.get("citationCount")} for p in papers[:3]]
        if not top:                      # 搜索接口没返回 papers 时补一次
            try:
                top = s2.author_top_papers(a["authorId"], k=3)
            except Exception:
                top = []
        aff = "；".join([x for x in (a.get("affiliations") or []) if x]) or ""
        extra = ""
        if not aff:                       # S2 没给机构 → 用 OpenAlex 补
            oa = openalex_author(a.get("name") or "")
            if oa.get("affiliation"):
                aff = oa["affiliation"]
                extra = f"（OpenAlex：{oa.get('works')} 篇 / {oa.get('cited')} 次引用）"
        if not aff:
            aff = "（机构未登记）"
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
    tag = f"找到 {len(exact)} 位同名学者" if exact else "未找到完全同名的档案，以下为最接近的 3 条"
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


def start_run(target_id: str, mode: str = "rebuild") -> dict:
    t = next((x for x in TARGETS if x["id"] == target_id), None)
    if not t:
        return {"ok": False, "error": "未知目标"}
    if t["status"] != "ready" or not t.get("project"):
        return {"ok": False, "error": t.get("note") or "该目标尚未建库"}
    proj = os.path.join(BASE, t["project"])
    code = os.path.join(proj, "code")
    if not os.path.isdir(code):
        return {"ok": False, "error": f"找不到项目目录 {code}"}

    args = [sys.executable, "run_agent.py", "--rebuild" if mode == "rebuild" else "--full"]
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
            res = start_run(str(body.get("target_id", "")), str(body.get("mode", "rebuild")))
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
