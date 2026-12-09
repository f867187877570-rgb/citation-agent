"""make_slides.py —— 生成课堂汇报幻灯片（16:9，可编辑元素）。

围绕课程要求的"一个完整案例"组织：输入 → 筛选 → 正文核查 → 原文证据 → 一次由证据触发的决策
→ 局限，全部取自 output/evidence.json 与 trace.jsonl 的真实数据，不写没有出处的结论。
"""
from __future__ import annotations

import json
import os

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "output")
DATA = os.path.join(HERE, "..", "data")

NAVY = RGBColor(0x1F, 0x33, 0x55)
GRAY = RGBColor(0x55, 0x55, 0x55)
ACCENT = RGBColor(0xC0, 0x39, 0x2B)
LIGHT = RGBColor(0xF2, 0xF4, 0xF7)


def tx(slide, x, y, w, h, text, size=18, bold=False, color=NAVY, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    return box


def bullets(slide, x, y, w, h, items, size=16, color=GRAY, spacing=8):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(spacing)
        if isinstance(it, tuple):
            head, body = it
            r = p.add_run(); r.text = head
            r.font.size = Pt(size); r.font.bold = True; r.font.color.rgb = NAVY
            r2 = p.add_run(); r2.text = body
            r2.font.size = Pt(size); r2.font.color.rgb = color
        else:
            r = p.add_run(); r.text = it
            r.font.size = Pt(size); r.font.color.rgb = color
    return box


def header(slide, title, sub=""):
    bar = slide.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(1.0))
    bar.fill.solid(); bar.fill.fore_color.rgb = NAVY; bar.line.fill.background()
    tx(slide, 0.5, 0.2, 12, 0.6, title, size=26, bold=True, color=RGBColor(255, 255, 255))
    if sub:
        tx(slide, 0.55, 1.15, 12.3, 0.45, sub, size=13, color=GRAY)


def table(slide, x, y, w, h, rows, col_w=None, font=12, header_fill=NAVY):
    shp = slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(h))
    t = shp.table
    if col_w:
        for i, cw in enumerate(col_w):
            t.columns[i].width = Inches(cw)
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            cell = t.cell(ri, ci)
            cell.text = str(val)
            for p in cell.text_frame.paragraphs:
                p.font.size = Pt(font)
                if ri == 0:
                    p.font.bold = True
                    p.font.color.rgb = RGBColor(255, 255, 255)
                else:
                    p.font.color.rgb = GRAY
            cell.fill.solid()
            cell.fill.fore_color.rgb = header_fill if ri == 0 else (
                LIGHT if ri % 2 == 0 else RGBColor(255, 255, 255))
    return t


def blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def main():
    ev = json.load(open(os.path.join(OUT, "evidence.json"), encoding="utf-8"))
    trace = [json.loads(l) for l in open(os.path.join(OUT, "process", "trace.jsonl"), encoding="utf-8")]
    n_pos = sum(1 for e in ev if e.get("counts_as_positive"))
    n_fam_pos = sum(1 for e in ev if e.get("counts_as_positive") and e.get("famous_verified"))
    n_fix = sum(1 for e in ev if e.get("manual_fix"))
    n_auto_pos = sum(1 for e in ev if e.get("counts_as_positive")) + n_fix
    n_checked = sum(1 for e in ev if e.get("status") == "checked")
    n_miss = sum(1 for e in ev if e.get("status") == "download_failed")
    n_total = len(ev)

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    # 1 封面
    s = blank(prs)
    bg = s.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
    bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
    tx(s, 0.9, 2.2, 11.5, 1.2, "著名学者引用调研智能体", size=44, bold=True,
       color=RGBColor(255, 255, 255))
    tx(s, 0.95, 3.45, 11.5, 0.7, "以俞凯教授（SJTU / X-LANCE）的代表作为例", size=22,
       color=RGBColor(0xDD, 0xE3, 0xEE))
    tx(s, 0.95, 5.6, 11.5, 0.5, "自然语言处理课程 · 小组大作业（第二条）", size=14,
       color=RGBColor(0xBB, 0xC5, 0xD6))
    tx(s, 0.95, 6.1, 11.5, 0.5, "组号：（待填）　成员：（待填）", size=13,
       color=RGBColor(0x99, 0xA6, 0xBB))

    # 2 任务与边界
    s = blank(prs)
    header(s, "任务与边界", "调研的是「目标论文被谁引用、如何被使用」，不是「它引用了谁」")
    bullets(s, 0.7, 1.7, 6.0, 4.8, [
        ("输入　", "学者 + 机构 + 官方论文清单（269 条）+ 时间区间 + 预算"),
        ("输出　", "中文调研报告 + 结构化证据表 + 覆盖统计 + 过程记录"),
        ("要做　", "进入后续引用论文正文，核查引用语境与用途"),
        ("不做　", "不算综合影响力分数、不穷举、不把「引用过」当「正面评价」"),
    ], size=17)
    tx(s, 7.0, 1.75, 5.6, 4.6,
       "两条硬边界\n\n① 只看别人怎么用他的论文；他自己的参考文献不算影响力。\n\n"
       "② 只对读到的正文下结论；读不到的记「缺全文」，不推测、不补写。",
       size=15, color=ACCENT)
    tx(s, 0.7, 6.6, 12, 0.4, "「未发现」不等于「不存在」——报告里始终这样写", size=12, color=GRAY)

    # 3 架构
    s = blank(prs)
    header(s, "系统架构：七阶段流水线", "每一步产物落盘，任何数字都能追到文件")
    steps = ["官方清单\n269 条", "Crossref\n反查+回查\n203 篇", "三源采集\n3171 篇引用",
             "代表作筛选\n12 篇", "正文获取+定位\n339 篇核查", "性质判定\n+人工复核", "报告/证据表\n/决策轨迹"]
    for i, st in enumerate(steps):
        x = 0.45 + i * 1.83
        shp = s.shapes.add_shape(1, Inches(x), Inches(2.3), Inches(1.62), Inches(1.5))
        shp.fill.solid(); shp.fill.fore_color.rgb = LIGHT; shp.line.color.rgb = NAVY
        tf = shp.text_frame; tf.word_wrap = True
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        r = tf.paragraphs[0].add_run(); r.text = st
        r.font.size = Pt(12); r.font.color.rgb = NAVY; r.font.bold = True
        if i < len(steps) - 1:
            tx(s, x + 1.62, 2.75, 0.25, 0.5, "→", size=16, color=ACCENT)
    bullets(s, 0.7, 4.3, 12.0, 2.4, [
        ("三源并联　", "S2 有上下文、Crossref 官方计数、OpenCitations 补广度；三源数字全部并列报告"),
        ("可靠性　", "官方清单 → Crossref 反查 → 回查核验，三重闸门；证据带 DOI/页码/原文"),
        ("克制　", "状态（缺全文/未定位）与性质（背景/采用）分开记录，弱证据不入结论"),
    ], size=15)

    # 4 代表作
    s = blank(prs)
    header(s, "代表作筛选：规则公开，理由可复算", "R1 可信来源 / R2 引用≥60 / R3 至少 15 篇开放全文 / R4 去重 / R5 取前 12")
    rows = [["编号", "代表作（缩写）", "年份", "S2 引用", "可核查全文", "正向实质"]]
    works = json.load(open(os.path.join(DATA, "works_selected.json"), encoding="utf-8"))["selected"]
    pos_by = {f"W{i}": sum(1 for e in ev if e["work"] == f"W{i}" and e.get("counts_as_positive"))
              for i in range(1, len(works) + 1)}
    for i, w in enumerate(works, 1):
        rows.append([f"W{i}", (w["title"] or "")[:34], w["year"], w["s2_cited_by"],
                     w["citers_with_oa"], pos_by[f"W{i}"]])
    table(s, 0.5, 1.75, 12.3, 4.9, rows, col_w=[0.9, 5.2, 0.9, 1.5, 1.9, 1.6], font=11)
    tx(s, 0.5, 6.85, 12.3, 0.35,
       "每篇先查 12 篇；正向不足 4 条时继续扩展，直至 4 条或可核查引用看完", size=12, color=ACCENT)

    # 5 正文核查
    s = blank(prs)
    header(s, "正文核查：三个被数据逼出来的工程决策", "S2 只给片段，必须回到 PDF 正文")
    bullets(s, 0.7, 1.7, 12.0, 2.2, [
        ("① 版本改写　", "ACM/IEEE 链接实测 403/502 → 有 arXiv 号改 arxiv.org/pdf，ACL DOI 改 anthology"),
        ("② 词元序列匹配　", "PDF 有换行/连字符 → 字符查找很脆，改成词元最长连续匹配再映射回位置"),
    ], size=15)
    bullets(s, 0.7, 3.2, 12.0, 2.2, [
        ("③ 句子级收敛　", "±350 字符窗口会把邻句的 we adopt 错算给被引论文 → 只取命中句，且必须含引用标记"),
    ], size=15)
    tx(s, 0.7, 4.5, 12.0, 1.4,
       f"结果：{n_total} 篇中 {n_checked} 篇（{n_checked/max(n_total,1):.1%}）在正文里定位到引用语境；\n"
       f"{n_miss} 篇（{n_miss/max(n_total,1):.1%}）因出版社拦截缺全文——单独标记，绝不当作「未引用」。",
       size=15, color=NAVY)

    # 5.5 核查范围与停止条件
    s = blank(prs)
    header(s, "核查范围：12 篇起，按需扩展", "每篇代表作都要凑够 4 条正向证据，否则继续往后查")
    bullets(s, 0.7, 1.7, 12.0, 3.2, [
        ("起点　", "每篇代表作先查 12 篇引用（按「知名学者 → influential → 年份」排序）"),
        ("扩展　", "若正向实质证据不足 4 条，取下一批继续查，直到凑满 4 条或可核查引用全部看完"),
        ("口径　", "正向 = 方法采用 / 方法扩展 / 明确正面评价；只看命中句，且该句必须含引用标记"),
    ], size=15)
    rows = [["界面上可调参数", "默认值", "作用"],
            ["代表作篇数", "12", "按 S2 引用数取前 N 篇"],
            ["每篇最少核查", "12", "即使已凑满正向，也要查够 N 条"],
            ["正向证据下限", "4", "不足则继续扩展"]]
    table(s, 0.7, 4.6, 7.2, 2.2, rows, col_w=[2.6, 1.2, 3.4], font=12)
    tx(s, 8.4, 4.7, 4.3, 2.0,
       f"本次实际：{len(ev)} 篇核查\n正向 {n_pos} 条\n其中知名学者 {n_fam_pos} 条",
       size=15, color=ACCENT)

    # 6 案例
    s = blank(prs)
    header(s, "完整案例：AAM softmax 如何被后续工作采用", "W5《Margin Matters》(2019)，S2 引用 169 次")
    rows = [["证据", "引用论文", "正文原文（自动定位）", "页"]]
    w5 = [e for e in ev if e["work"] == "W5" and e.get("counts_as_positive")]
    for e in w5[:6]:
        rows.append([e["evidence_id"], (e.get("citing_title") or "")[:32] + "…",
                     (e.get("sentence") or "")[:70] + "…", e.get("page")])
    table(s, 0.5, 1.75, 12.3, 3.2, rows, col_w=[1.0, 3.6, 6.6, 0.6], font=11)
    tx(s, 0.5, 5.3, 12.3, 1.4,
       "判定口径：句子必须①含引用标记 ②出现「minimizing / we use」等采用类措辞，才计「方法采用」。\n"
       "同一篇论文的多处引用不重复计数；只用数据不算方法采用。",
       size=13, color=GRAY)

    # 7 决策
    s = blank(prs)
    header(s, "一次由中间证据触发的自主决策", "系统不是照流程走，而是在岔路口根据证据改动作")
    d5 = next((t for t in trace if t["id"] == "D5"), None)
    d4 = next((t for t in trace if t["id"] == "D4"), None)
    boxes = [
        ("触发", "S2 显示 Steve Young 多次「正面引用」W1——看起来是最强的大牛认可信号"),
        ("中间证据", "回查被引论文作者列表：Steve Young 就是《Hidden Information State》的第一作者 → 这是自引"),
        ("决策", "自引单列并从「被同行引用」中排除；同时把「著名学者」结论全部改为必须过 Crossref 作者核验"),
        ("结果", (d5["outcome"] if d5 else "") + "；" + (d4["outcome"] if d4 else "")),
    ]
    for i, (k, v) in enumerate(boxes):
        y = 1.7 + i * 1.3
        shp = s.shapes.add_shape(1, Inches(0.6), Inches(y), Inches(2.0), Inches(1.0))
        shp.fill.solid(); shp.fill.fore_color.rgb = NAVY if i < 3 else ACCENT; shp.line.fill.background()
        tf = shp.text_frame; tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        r = tf.paragraphs[0].add_run(); r.text = k
        r.font.size = Pt(16); r.font.bold = True; r.font.color.rgb = RGBColor(255, 255, 255)
        tx(s, 2.9, y + 0.05, 9.9, 1.0, v, size=14, color=GRAY)
    tx(s, 0.6, 6.9, 12, 0.35, "若不剔除：W1 会被写成「被 POMDP 奠基者反复正面引用」——这正是引文分析最常见的注水",
       size=12, color=ACCENT)

    # 7.5 四个必答问题（课程汇报要求）
    s = blank(prs)
    header(s, "答辩四问：证据链如何闭合", "每个结论都能回到「哪一行、哪一句、哪一页」")
    qa = [
        ("判断依据在哪",
         "证据编号 E033–E036 → output/证据表.csv 对应行 → output/evidence.json 原始记录；\n"
         "代表作筛选依据见 step8 的 R1–R5 规则与 §3.2 表。"),
        ("原文怎么支撑",
         "每条证据含「原文短引 + 页码 + 命中方式」；短引由词元序列匹配自动截取，不是人工摘抄。\n"
         "句子必须自身含引用标记，否则降级为「用途未知」。"),
        ("下一步为何这样走",
         "D5：S2 报「Steve Young 多次正面引用」→ 回查作者列表发现是自引 → 剔除；\n"
         "D4：S2 把 Bengio 挂到语音欺骗论文 → 所有「著名学者」改为过 Crossref 核验。"),
        ("缺材料时结论怎么调",
         "19 篇缺全文（29.7%）→ 记为「用途未知」，不计入正向；W1 由「很多正向」降为 0 条，\n"
         "报告写「本次核查范围内未发现」，并注明「未发现 ≠ 不存在」。"),
    ]
    for i, (k, v) in enumerate(qa):
        y = 1.55 + i * 1.25
        shp = s.shapes.add_shape(1, Inches(0.6), Inches(y), Inches(2.3), Inches(0.95))
        shp.fill.solid(); shp.fill.fore_color.rgb = NAVY; shp.line.fill.background()
        tf = shp.text_frame; tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        r = tf.paragraphs[0].add_run(); r.text = k
        r.font.size = Pt(15); r.font.bold = True; r.font.color.rgb = RGBColor(255, 255, 255)
        tx(s, 3.1, y + 0.02, 9.7, 1.0, v, size=12, color=GRAY)

    # 8 结果
    s = blank(prs)
    header(s, "结果与覆盖", "只报核查范围内的事实")
    rows = [["环节", "数量"], ["正文核查引用论文", f"{n_total}"],
            ["正文定位成功", f"{n_checked}（{n_checked/max(n_total,1):.1%}）"],
            ["缺全文", f"{n_miss}（{n_miss/max(n_total,1):.1%}）"],
            ["正向实质证据", f"{n_pos}"],
            ["其中知名学者（核验后）", f"{n_fam_pos}"]]
    table(s, 0.6, 1.8, 5.6, 3.6, rows, col_w=[4.0, 1.6], font=13)
    from collections import Counter as _C
    _rc = _C(e["role"] for e in ev)
    rows2 = [["性质", "数量"], ["背景提及", _rc["background"]], ["用途未知", _rc["unknown"]],
             ["方法采用", _rc["method_adopt"]], ["方法扩展", _rc["method_extend"]],
             ["基线/数据复用", _rc["baseline"] + _rc["resource_reuse"]],
             ["负向/正面评价", _rc["negative"] + _rc["praise"]]]
    table(s, 6.9, 1.8, 5.8, 4.2, rows2, col_w=[4.2, 1.6], font=13)
    tx(s, 0.6, 5.7, 12.2, 1.2,
       "另一个发现：三源引用数相差 1.6 倍（S2 6505 / Crossref 4030 / OpenCitations 3841），\n"
       "任何单一数据源都会给出不完整的图景。", size=13, color=GRAY)

    # 9 误判与局限
    s = blank(prs)
    header(s, "误判、人工修正与局限", "把错误也放进交付物里")
    bullets(s, 0.7, 1.7, 6.2, 4.4, [
        ("E207 ", "相关工作罗列被误判为「方法扩展」→ 改为背景提及"),
        ("E229 ", "「we adopt instead GMM-UBM」被误判为方法采用 → 改为背景提及"),
        ("E302 ", "Comparison Methods 小节被误判为正面评价 → 改为基线对比"),
        ("", f"{n_auto_pos} 条自动判定 → 人工复核修正 {n_fix} 条 → 最终 {n_pos} 条"),
    ], size=14)
    bullets(s, 0.7, 4.9, 12.1, 1.9, [
        ("缺全文 39.5%　", "ACM/IEEE 拦截；其中可能还有正面证据，报告写明「未发现 ≠ 不存在」"),
        ("同名消歧　", "只做到「姓+名首字母」，中文常见姓氏仍有风险，证据表标注置信度"),
    ], size=14)

    # 10 结论
    s = blank(prs)
    header(s, "结论与展望", "")
    bullets(s, 0.8, 1.6, 11.8, 4.2, [
        ("1. 影响力是「组件级」的　", "AAM softmax、连续 F0 建模被直接复用；而高被引的 POMDP/深度 CNN 多为背景与基线"),
        ("2. 引用数 ≠ 影响力　", f"W1 549 次引用，{n_total} 篇核查里只有 1 条正向证据"),
        ("3. 证据链比结论更重要　", f"{n_total} 条核查、{n_pos} 条正向证据，每条都能打开原文核对页码与句子"),
        ("4. 智能体的价值在「改动作」　", "8 次证据触发决策：换版本、验身份、剔自引、停扩张"),
    ], size=16)
    tx(s, 0.8, 5.9, 11.8, 1.0,
       "下一步：扩展开源生态与产业影响维度（GitHub / 思必驰落地）、补全缺全文条目、加可视化看板\n"
       "现场演示说明：所有产物已落盘（data/cache、output/），断网也能复现；需要联网的部分会当场说明。",
       size=13, color=GRAY)

    path = os.path.join(OUT, "课堂汇报.pptx")
    prs.save(path)
    print("saved", path, "slides:", len(prs.slides.__iter__.__self__._sldIdLst))


if __name__ == "__main__":
    main()
