"""把 proposal/構想書.md 轉成 Word（.docx）。

支援：# / ## / ### 標題、段落、- 清單、1. 編號清單、| 表格 |、> 引言、![說明](圖片路徑)、**粗體**、分頁（\\newpage）。
用法：uv run python proposal/build_docx.py
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

HERE = Path(__file__).parent
SRC = HERE / "構想書.md"
OUT = HERE / "構想書.docx"
FONT = "微軟正黑體"


def set_font(run, size=None, bold=None):
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold


def add_inline(par, text, size=None):
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            set_font(par.add_run(part[2:-2]), size, True)
        elif part.startswith("`") and part.endswith("`"):
            r = par.add_run(part[1:-1])
            set_font(r, size)
            r.font.name = "Consolas"
        else:
            set_font(par.add_run(part), size)


def style_doc(doc):
    for name in ["Normal", "Heading 1", "Heading 2", "Heading 3", "Title", "List Bullet", "List Number"]:
        st = doc.styles[name]
        st.font.name = FONT
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    doc.styles["Normal"].font.size = Pt(11)
    for sec in doc.sections:
        sec.left_margin = sec.right_margin = Cm(2.2)


def add_table(doc, rows):
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    cells = [r for r in cells if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
    table = doc.add_table(rows=len(cells), cols=len(cells[0]))
    table.style = "Table Grid"
    for i, row in enumerate(cells):
        for j, text in enumerate(row[:len(cells[0])]):
            par = table.cell(i, j).paragraphs[0]
            add_inline(par, text.replace("<br/>", "\n"), size=10)
            if i == 0:
                for r in par.runs:
                    r.bold = True
    doc.add_paragraph()


def build(src=SRC, out=OUT):
    doc = Document()
    style_doc(doc)
    repo = os.environ.get("REPO_URL", "https://github.com/JRay-Lin/policy-persona-sim")
    lines = src.read_text(encoding="utf-8").replace("{{REPO_URL}}", repo).splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("|"):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i]); i += 1
            add_table(doc, block)
            continue
        if line.startswith("```"):
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.8)
                r = p.add_run(lines[i]); r.font.name = "Consolas"; r.font.size = Pt(9.5)
                i += 1
            i += 1
            continue
        if line.strip() == "\\newpage":
            doc.add_page_break()
        elif m := re.match(r"!\[(.*?)\]\((.+?)\)", line.strip()):
            doc.add_picture(str((src.parent / m.group(2)).resolve()), width=Cm(16))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            if m.group(1):
                cap = doc.add_paragraph()
                add_inline(cap, m.group(1), size=9)
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif m := re.match(r"(#{1,3}) (.*)", line):
            level = len(m.group(1))
            if level == 1 and i == 0:
                h = doc.add_heading(level=0)
            else:
                h = doc.add_heading(level=level)
            add_inline(h, m.group(2))
        elif m := re.match(r"\s*[-*] (.*)", line):
            add_inline(doc.add_paragraph(style="List Bullet"), m.group(1))
        elif m := re.match(r"\s*\d+\. (.*)", line):
            add_inline(doc.add_paragraph(style="List Number"), m.group(1))
        elif line.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.8)
            add_inline(p, line.lstrip("> ").strip())
            for r in p.runs:
                r.italic = True
        elif line.strip():
            add_inline(doc.add_paragraph(), line.strip())
        i += 1
    doc.save(out)
    return out


if __name__ == "__main__":
    print(build())
