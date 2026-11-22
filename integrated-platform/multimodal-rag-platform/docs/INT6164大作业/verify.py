# -*- coding: utf-8 -*-
import re
from pathlib import Path
from docx import Document
from pptx import Presentation

d = Path(r"E:\projects\multimodal-rag-platform\docs\INT6164大作业")
forbidden = ["组长", "50 题", "0.82", "0.68", "19.2", "chunks.jsonl", "内部 PoC", "统稿", "终审"]

def docx_text(p):
    doc = Document(p)
    parts = [para.text for para in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            for c in row.cells:
                parts.append(c.text)
    return "\n".join(parts)

def pptx_text(p):
    prs = Presentation(p)
    parts = []
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                parts.append(sh.text_frame.text)
            if sh.has_table:
                for row in sh.table.rows:
                    for c in row.cells:
                        parts.append(c.text)
        if s.has_notes_slide:
            parts.append(s.notes_slide.notes_text_frame.text)
    return "\n".join(parts)

report = docx_text(d / "小组报告_知枢KnowHub.docx")
division = docx_text(d / "小组分工与排期表.docx")
ppt = pptx_text(d / "路演汇报_知枢KnowHub.pptx")

cn = len(re.findall(r"[\u4e00-\u9fff]", report))
print("报告中文字数:", cn)
for name, text in [("报告", report), ("分工表", division), ("PPT", ppt)]:
    hits = [w for w in forbidden if w in text]
    print(name, "禁用词残留:", hits if hits else "无")

for kw in ["DuReader", "MS MARCO", "DocVQA", "ChartQA", "CN-DBpedia", "Wikidata"]:
    print("数据集", kw, "报告出现:", kw in report, "PPT 出现:", kw in ppt)
