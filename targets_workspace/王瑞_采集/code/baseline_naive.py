"""对照组实验：让大模型"直接凭记忆"做同一件事，看它会不会编。

为什么需要这个对照？
    课程要求考核"可靠性"。如果只展示智能体的结果，无法说明它比"直接问模型"好在哪里。
    本脚本把同一个调研问题直接抛给模型，再由 verify_baseline.py 逐条核验：
    它给出的"学者—论文"配对，有多少能在真实文献库里找到？
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 复用单人作业里写好的 DeepSeek 客户端（同一套凭据与重试逻辑）
sys.path.insert(0, HERE)
import deepseek_client as ds

DATA = os.path.join(HERE, "..", "data")

PROMPTS = [
    "请列出 10 位正面引用过俞凯（Kai Yu，上海交通大学，语音与对话方向）论文的著名学者，"
    "并说明每位学者引用的是俞凯的哪一篇论文（给出论文标题和年份）。只输出你确定的信息。",
    "请列出 5 篇引用过俞凯（Kai Yu, SJTU）工作的高影响力论文（作者、标题、年份），"
    "并说明引用是正面的还是仅作背景罗列。",
    "俞凯老师的哪几篇论文被国际上最知名的语音领域学者引用过？请给出学者姓名与对应论文。",
]


def main():
    out = []
    for model in ("deepseek-flash", "deepseek-v4-pro"):
        for i, p in enumerate(PROMPTS):
            for s in range(2):
                try:
                    r = ds.answer(model, p)
                    out.append({"model": model, "prompt_id": i, "sample": s,
                                "prompt": p, "answer": r["content"], "usage": r["usage"]})
                    print(f"{model} p{i} s{s}: {len(r['content'])} chars", flush=True)
                except Exception as e:
                    print("ERR", e, flush=True)
    json.dump(out, open(os.path.join(DATA, "naive_baseline.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("saved naive_baseline.json")


if __name__ == "__main__":
    main()
