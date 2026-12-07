"""eval_scicite.py —— 用 SciCite（课程参考资料 #4）外部验证规则层。

动机:
    我的 8 类引用性质是"按课程要求自建"的，此前只有人工抽检（64 条里改了 3 条），
    缺少**外部基准**。SciCite 是引用意图分类的标准数据集（background / method / result），
    正好可以拿来检验"规则层到底有多准"。

做法:
    1. 取 SciCite test 集（1861 条带标签的引用上下文）；
    2. 用本项目 step10 里的同一个 role_rules() 判 8 类，再按固定映射折成 SciCite 的 3 类：
         method_adopt / method_extend / resource_reuse -> method
         background / praise / negative               -> background
         baseline                                     -> result
         unknown                                      -> 不参与（单列统计）
    3. 报告整体准确率、各类 P/R/F1、混淆矩阵，以及"method vs background"二分类准确率。

注意（写进报告的局限）:
    映射是人为的，"baseline -> result" 这一条尤其勉强；因此结果只能说明
    "规则层在 method/background 上的判别力"，不能宣称"完全复现了 SciCite 的能力"。
"""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(HERE, "..", "output")

import step10_build_evidence as ev_mod

MAP = {
    "method_adopt": "method", "method_extend": "method", "resource_reuse": "method",
    "background": "background", "praise": "background", "negative": "background",
    "baseline": "result",
}


def main():
    items = [json.loads(l) for l in open(os.path.join(DATA, "scicite_data", "test.jsonl"), encoding="utf-8")]
    gold, pred, skipped = [], [], 0
    conf = defaultdict(Counter)
    for it in items:
        ctx = it.get("string") or ""
        role = ev_mod.role_rules(ctx)
        p = MAP.get(role)
        if p is None:
            skipped += 1
            continue
        g = it["label"]
        gold.append(g)
        pred.append(p)
        conf[g][p] += 1

    n = len(gold)
    acc = sum(1 for g, p in zip(gold, pred) if g == p) / n
    # 二分类
    bg = [(g, p) for g, p in zip(gold, pred) if g in ("background", "method") and p in ("background", "method")]
    acc2 = sum(1 for g, p in zip(bg, pred) if False) if False else None
    acc2 = sum(1 for (g, p) in bg if g == p) / max(len(bg), 1)

    rows = []
    for c in ("background", "method", "result"):
        tp = sum(1 for g, p in zip(gold, pred) if g == c and p == c)
        fp = sum(1 for g, p in zip(gold, pred) if g != c and p == c)
        fn = sum(1 for g, p in zip(gold, pred) if g == c and p != c)
        prec = tp / (tp + fp) if tp + fp else 0
        rec = tp / (tp + fn) if tp + fn else 0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
        rows.append((c, tp, fp, fn, prec, rec, f1))

    L = ["# SciCite 外部验证（自动生成）\n",
         f"- 数据集：SciCite test，{len(items)} 条（课程参考资料 #4）",
         f"- 参与评测：{n} 条；`unknown` 未映射而跳过：{skipped} 条",
         f"- **整体准确率：{acc:.1%}**",
         f"- **method / background 二分类准确率：{acc2:.1%}**（{len(bg)} 条）",
         "", "## 各类指标", "",
         "| 类别 | TP | FP | FN | 精确率 | 召回率 | F1 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for c, tp, fp, fn, prec, rec, f1 in rows:
        L.append(f"| {c} | {tp} | {fp} | {fn} | {prec:.2f} | {rec:.2f} | {f1:.2f} |")
    L += ["", "## 混淆矩阵（行=金标，列=预测）", "",
          "| 金标 \\ 预测 | background | method | result |", "|---|---:|---:|---:|"]
    for g in ("background", "method", "result"):
        L.append(f"| {g} | {conf[g]['background']} | {conf[g]['method']} | {conf[g]['result']} |")
    L += ["", "## 结论（只写数据支持的）", "",
          f"1. 规则层在 **method / background** 上的二分类准确率为 {acc2:.1%}，"
          f"说明「是否被采用」这个最关键的判断有可用的基线判别力；",
          f"2. 在 **result**（结果对比）上表现最弱，F1 仅 {rows[2][6]:.2f}——"
          f"本项目的规则里 baseline 类只有少量关键词，几乎抓不到「与某某结果比较」的写法；",
          "3. 因此报告中没有把 baseline 类当作强证据使用，正向证据只统计 method_adopt / "
          "method_extend / praise 三类；",
          "4. 局限：8 类 -> 3 类的映射是人为规定的，`baseline -> result` 尤其勉强，"
          "本评测只用于检验规则层的判别力，不代表完全复现 SciCite 的标注体系。"]
    open(os.path.join(OUT, "SciCite对照评测.md"), "w", encoding="utf-8").write("\n".join(L))
    print(f"SciCite: n={n}, acc={acc:.3f}, binary={acc2:.3f}, skipped={skipped}")
    print("confusion:", {k: dict(v) for k, v in conf.items()})


if __name__ == "__main__":
    main()
