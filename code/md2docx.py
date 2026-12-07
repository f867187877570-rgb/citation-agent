"""md2docx.py —— 把本项目的 Markdown 报告转成排版可用的 DOCX（再由它转 PDF）。

只支持项目里实际用到的 Markdown 子集：标题(#/##/###)、段落、无序/有序列表、表格、代码块、
水平线、行内 **粗体** 与 `代码`。刻意保持简单：转换器越复杂，样式越容易跑偏。
"""
from __future__ import annotations

import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, Cm, RGBColor

CN_FONT = "宋体"
CN_HEAD = "黑体"
EN_FONT = "Times New Roman"


def set_run_font(run, size=None, bold=None, cn=CN_FONT, en=EN_FONT):
    run.font.name = en
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.append(rFonts)
    rFonts.set(qn("w:eastAsia"), cn)
    rFonts.set(qn("w:ascii"), en)
    rFonts.set(qn("w:hAnsi"), en)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold


def add_inline(par, text, size=10.5):
    """处理 **粗体** 与 `代码`。"""
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for tk in tokens:
        if not tk:
            continue
        if tk.startswith("**") and tk.endswith("**") and len(tk) > 4:
            r = par.add_run(tk[2:-2])
            set_run_font(r, size=size, bold=True)
        elif tk.startswith("`") and tk.endswith("`") and len(tk) > 2:
            r = par.add_run(tk[1:-1])
            set_run_font(r, size=size - 0.5, bold=False, en="Consolas")
        else:
            r = par.add_run(tk)
            set_run_font(r, size=size)


def build(md_path: str, docx_path: str, title: str | None = None):
    md = open(md_path, encoding="utf-8").read()
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.2)
    sec.top_margin = sec.bottom_margin = Cm(2.2)

    # 正文默认样式
    st = doc.styles["Normal"]
    st.font.name = EN_FONT
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), CN_FONT)

    lines = md.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if line.startswith("```"):
            i += 1
            code = []
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            r = p.add_run("\n".join(code))
            set_run_font(r, size=9, en="Consolas")
            continue
        if re.fullmatch(r"---+", line.strip()):
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            text = m.group(2).strip()
            if level == 1:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = p.add_run(text)
                set_run_font(r, size=18, bold=True, cn=CN_HEAD)
                p.paragraph_format.space_after = Pt(10)
            else:
                p = doc.add_paragraph()
                r = p.add_run(text)
                set_run_font(r, size={2: 14, 3: 12, 4: 11}.get(level, 11), bold=True, cn=CN_HEAD)
                p.paragraph_format.space_before = Pt(10 if level == 2 else 6)
                p.paragraph_format.space_after = Pt(4)
            i += 1
            continue
        if line.lstrip().startswith("|") and line.count("|") >= 2:
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(lines[i].strip())
                i += 1
            rows = [r for r in rows if not re.fullmatch(r"\|[\s:|-]+\|?", r)]
            grid = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            if not grid:
                continue
            ncol = max(len(r) for r in grid)
            table = doc.add_table(rows=len(grid), cols=ncol)
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            for ri, row in enumerate(grid):
                for ci in range(ncol):
                    cell = table.cell(ri, ci)
                    cell.text = ""
                    p = cell.paragraphs[0]
                    txt = row[ci] if ci < len(row) else ""
                    add_inline(p, txt, size=8.5)
                    if ri == 0:
                        for r_ in p.runs:
                            r_.bold = True
            doc.add_paragraph()
            continue
        if re.match(r"^[-*]\s+", line):
            p = doc.add_paragraph(style="List Bullet")
            add_inline(p, re.sub(r"^[-*]\s+", "", line))
            p.paragraph_format.space_after = Pt(2)
            i += 1
            continue
        if re.match(r"^\d+\.\s+", line):
            # 用显式编号文本，而不是 Word 的 List Number 样式：
            # 样式会让后续每个有序列表接着上一段继续编号（1..5 之后变成 6..），排版会错。
            num = re.match(r"^(\d+)\.\s+", line).group(1)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.74)
            p.paragraph_format.first_line_indent = Cm(-0.74)
            p.paragraph_format.space_after = Pt(2)
            add_inline(p, f"{num}. " + re.sub(r"^\d+\.\s+", "", line))
            i += 1
            continue
        if line.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            add_inline(p, line.lstrip("> ").strip(), size=9.5)
            for r_ in p.runs:
                r_.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
            i += 1
            continue
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        p.paragraph_format.line_spacing = 1.25
        p.paragraph_format.space_after = Pt(4)
        add_inline(p, line)
        i += 1

    doc.save(docx_path)
    print("saved", docx_path)


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
