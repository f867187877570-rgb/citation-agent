"""Step 1: 把导师官方论文清单（homepage 提供的 publication_2023.pdf）解析成结构化条目。

为什么不直接用 Semantic Scholar 的作者档案？
    S2 的 "Kai Yu" 被拆成了多个 profile（本实验抓到的一个只有 53 篇、777 次引用），
    按作者名检索会把大量语音方向的论文漏掉、还会混入同名者。
    因此本智能体以“导师主页提供的官方论文清单”为权威来源（authority source），
    再用 Crossref 反查 DOI 做二次确认 —— 这正是"可靠性"设计的核心。
"""
from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from target import NAME_FILTER, TIME_RANGE   # noqa: E402  目标学者配置
DATA = os.path.join(HERE, "..", "data")


def load_entries() -> list[str]:
    raw = open(os.path.join(DATA, "publication_raw.txt"), encoding="utf-8").read()
    # 修复 PDF 断行：行尾连字符 + 换行 -> 合并
    txt = re.sub(r"-\s*\n\s*", "", raw)
    txt = re.sub(r"\s*\n\s*", " ", txt)
    txt = re.sub(r"\s{2,}", " ", txt)
    # 条目以 "数字. " 开头
    parts = re.split(r"(?=\b\d{1,3}\.\s)", txt)
    entries = []
    for p in parts:
        m = re.match(r"^\s*(\d{1,3})\.\s*(.+)$", p, re.S)
        if not m:
            continue
        body = m.group(2).strip()
        if len(body) < 25:
            continue
        # 只保留含目标学者姓名的条目（排除他人论文混入）
        if not re.search(NAME_FILTER, body):
            continue
        # 调查范围：时间区间过滤（区间外条目剔除并计数）
        years = [int(y) for y in re.findall(r"\b(?:19|20)\d{2}\b", body)]
        if years and TIME_RANGE and not any(TIME_RANGE[0] <= y <= TIME_RANGE[1] for y in years):
            continue
        entries.append(body)
    # 去重
    seen, out = set(), []
    for e in entries:
        k = e[:80].lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    return out


if __name__ == "__main__":
    es = load_entries()
    print("entries:", len(es))
    for i, e in enumerate(es[:5]):
        print(f"[{i}] {e[:220]}")
    json.dump(es, open(os.path.join(DATA, "entries.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
