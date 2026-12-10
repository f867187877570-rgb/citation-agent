"""publish_results.py —— 把每个调研目标的最终结果归集到 output/调研结果<姓名>/。

背景：各项目的 `output/` 是"工作目录"（报告、证据、覆盖统计、决策轨迹都混在一起，且
包含课程设计报告等非调研产物）。课程/交付希望**按目标一人一个文件夹**，因此加这一层归集：

    大作业/output/调研结果俞凯/
        调研报告_俞凯.pdf / .docx / .md
        证据表.csv
        evidence.json
        覆盖统计.md
        process/trace.jsonl
        README_结果说明.md
        manifest.json

它是幂等的：每次运行后重跑一次，内容整体刷新，不残留旧文件。

用法:
    python publish_results.py            # 发布全部已建库目标
    python publish_results.py kaiyu      # 只发布一个
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from glob import glob

HERE = os.path.dirname(os.path.abspath(__file__))      # 02/scripts
ROOT = os.path.dirname(HERE)                            # 02_著名学者引用智能体
# 结果统一归集到主项目（02）的 output 下：output/调研结果<姓名>/
OUT_ROOT = os.path.join(ROOT, "output")
REG = os.path.join(ROOT, "webui", "targets.json")

FILE_PATTERNS = [
    "调研报告_*.md", "调研报告_*.docx", "调研报告_*.pdf",
    "证据表.csv", "evidence.json", "覆盖统计.md",
    "运行输入.md",
]


def load_targets():
    return json.load(open(REG, encoding="utf-8"))["targets"]


def stats_of(project: str) -> dict:
    ev = os.path.join(ROOT, project, "output", "evidence.json")
    if not os.path.exists(ev):
        return {}
    rows = json.load(open(ev, encoding="utf-8"))
    pos = sum(1 for r in rows if r.get("counts_as_positive"))
    return {
        "evidence": len(rows),
        "positive": pos,
        "famous_positive": sum(1 for r in rows if r.get("counts_as_positive") and r.get("famous_verified")),
        "checked": sum(1 for r in rows if r.get("status") == "checked"),
        "download_failed": sum(1 for r in rows if r.get("status") == "download_failed"),
    }


def publish(t: dict) -> dict | None:
    project = t.get("project")
    if t.get("status") != "ready" or not project:
        return None
    src = os.path.join(ROOT, project, "output")
    if not os.path.isdir(src):
        return {"id": t["id"], "ok": False, "error": f"缺少工作目录 {src}"}

    dst = os.path.join(OUT_ROOT, f"调研结果{t['name_cn']}")
    os.makedirs(os.path.join(dst, "process"), exist_ok=True)

    # 幂等：先清掉旧文件，但跳过被其它程序占用的（例如正被 PDF 阅读器打开）
    locked = []
    for f in glob(os.path.join(dst, "**", "*"), recursive=True):
        if os.path.isfile(f):
            try:
                os.remove(f)
            except PermissionError:
                locked.append(os.path.basename(f))

    copied = []

    def _copy(src_f, dst_f):
        try:
            shutil.copy2(src_f, dst_f)
            copied.append(os.path.relpath(dst_f, dst))
        except PermissionError:
            locked.append(os.path.basename(dst_f))

    for pat in FILE_PATTERNS:
        for f in sorted(glob(os.path.join(src, pat))):
            _copy(f, os.path.join(dst, os.path.basename(f)))
    for extra in ("trace.jsonl", "full_run.log"):
        p = os.path.join(src, "process", extra)
        if os.path.exists(p):
            _copy(p, os.path.join(dst, "process", extra))
    if locked:
        print(f"  [警告] 以下文件被占用，未能更新（关闭阅读器后重跑即可）："
              f"{', '.join(sorted(set(locked)))}")

    st = stats_of(project)
    manifest = {
        "target": {k: t.get(k) for k in ("id", "name_cn", "name_en", "affiliation", "homepage")},
        "project": project,
        "published_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": copied,
        "stats": st,
    }
    json.dump(manifest, open(os.path.join(dst, "manifest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    readme = f"""# 调研结果：{t['name_cn']}（{t.get('name_en','')}）

> 由 `publish_results.py` 从 `{project}/output/` 自动归集；重跑调研后再次执行即可刷新本目录。

| 项 | 值 |
|---|---|
| 机构 | {t.get('affiliation','')} |
| 主页 | {t.get('homepage','') or '—'} |
| 归集时间 | {manifest['published_at']} |
| 证据条数 | {st.get('evidence','—')} |
| 其中正向实质 | {st.get('positive','—')} |
| 其中知名学者 | {st.get('famous_positive','—')} |
| 正文已核查 | {st.get('checked','—')} |
| 缺全文 | {st.get('download_failed','—')} |

## 文件说明

- `调研报告_{t['name_cn']}.pdf` —— 最终中文调研报告（可直接提交）
- `调研报告_{t['name_cn']}.md` —— 报告源文件（可diff/可改）
- `证据表.csv` —— 结构化证据表（一行一条，含原文短引与页码）
- `evidence.json` —— 证据的结构化版本（含完整句子与核验字段）
- `覆盖统计.md` —— 每篇代表作核查/缺全文/未定位的数量
- `process/trace.jsonl` —— 8 条自主决策（触发证据 → 动作 → 结果）
- `manifest.json` —— 本次归集的元数据与数字快照
"""
    open(os.path.join(dst, "README_结果说明.md"), "w", encoding="utf-8").write(readme)
    return {"id": t["id"], "ok": True, "dir": dst, "files": len(copied), "stats": st}


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    results = []
    for t in load_targets():
        if only and t["id"] != only:
            continue
        r = publish(t)
        if r is None:
            results.append({"id": t["id"], "ok": False,
                            "error": f"status={t.get('status')}，未建库"})
            continue
        results.append(r)
        if r.get("ok"):
            print(f"✔ {t['name_cn']}: {r['dir']}（{r['files']} 个文件）")
        else:
            print(f"✘ {t['name_cn']}: {r.get('error')}")
    # 汇总写一份索引
    idx = os.path.join(OUT_ROOT, "索引.md")
    os.makedirs(OUT_ROOT, exist_ok=True)
    lines = ["# 调研结果索引\n",
             "| 目标 | 结果目录 | 证据 | 正向 | 知名学者 | 缺全文 | 归集时间 |",
             "|---|---|---:|---:|---:|---:|---|"]
    for t in load_targets():
        d = os.path.join(OUT_ROOT, f"调研结果{t['name_cn']}")
        mf = os.path.join(d, "manifest.json")
        if os.path.exists(mf):
            m = json.load(open(mf, encoding="utf-8"))
            s = m.get("stats", {})
            lines.append(f"| {t['name_cn']} | `output/调研结果{t['name_cn']}/` | {s.get('evidence','—')} | "
                         f"{s.get('positive','—')} | {s.get('famous_positive','—')} | "
                         f"{s.get('download_failed','—')} | {m['published_at']} |")
    open(idx, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("索引:", idx)


if __name__ == "__main__":
    main()
