# -*- coding: utf-8 -*-
"""生成《小组分工与排期表》Word 文档。"""
from pathlib import Path
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT = Path(r"E:\projects\multimodal-rag-platform\docs\INT6164大作业\小组分工与排期表.docx")

CN_BODY = "宋体"
CN_HEAD = "黑体"
EN_FONT = "Times New Roman"


def set_run_font(run, cn_font=CN_BODY, size=10.5, bold=False, color=(0, 0, 0)):
    run.font.name = EN_FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(*color)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), cn_font)


def add_title(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(text)
    set_run_font(r, CN_HEAD, 18, True)
    p.paragraph_format.space_after = Pt(12)
    return p


def add_h1(doc, text):
    p = doc.add_paragraph()
    r = p.add_run(text)
    set_run_font(r, CN_HEAD, 12, True)
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    return p


def add_body(doc, text, indent=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    r = p.add_run(text)
    set_run_font(r, CN_BODY, 10.5)
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    if indent:
        pf.first_line_indent = Pt(21)
    return p


def shade_cell(cell, hex_color="F2F2F2"):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hex_color)
    tcpr.append(shd)


def set_cell_text(cell, text, bold=False, size=10.5, align="left", cn=CN_BODY):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER}[align]
    r = p.add_run(text)
    set_run_font(r, cn, size, bold)
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.first_line_indent = Pt(0)
    # 垂直居中
    tcpr = cell._tc.get_or_add_tcPr()
    va = OxmlElement("w:vAlign")
    va.set(qn("w:val"), "center")
    tcpr.append(va)


def set_table_borders(table):
    tbl = table._tbl
    tblpr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "0")
        e.set(qn("w:color"), "808080")
        borders.append(e)
    tblpr.append(borders)


def make_table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(table)
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        set_cell_text(hdr[i], h, bold=True, align="center", cn=CN_HEAD)
        shade_cell(hdr[i])
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            align = "center" if i == 0 else "left"
            set_cell_text(cells[i], val, align=align)
    # 行不跨页
    for row in table.rows:
        trpr = row._tr.get_or_add_trPr()
        cant = OxmlElement("w:cantSplit")
        trpr.append(cant)
    if widths:
        for i, w in enumerate(widths):
            for row in table.rows:
                row.cells[i].width = Cm(w)
    return table


def main():
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.5)
    sec.bottom_margin = Cm(2.5)
    sec.left_margin = Cm(2.5)
    sec.right_margin = Cm(2.5)

    add_title(doc, "「知枢 KnowHub」小组分工与排期表")
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = sub.add_run("INT6164 数据库系统设计大作业　｜　小组人数 5 人　｜　截止 2026-11-20（周五）")
    set_run_font(r, CN_BODY, 10.5)
    sub.paragraph_format.space_after = Pt(10)

    add_h1(doc, "一、角色与分工")
    add_body(doc, "报告章节归属严格对齐课程大作业第五节交付物；五人各负责一块内容，章节归属互不交叉。表中成员 1–5 为占位，姓名请在提交前替换为实际成员。")

    role_headers = ["成员", "负责部分", "主笔报告章节", "主要交付物"]
    role_rows = [
        ["成员 1", "场景与需求", "第 1、2 章：应用场景与问题定义；需求与数据分析",
         "功能/非功能需求清单、公开数据来源/类型/规模/增长假设、访问模式与利益相关者表"],
        ["成员 2", "系统架构与选型", "第 3、5 章：系统与数据架构；技术选型与论证",
         "总体架构图、数据流图、部署策略、技术选型对比表"],
        ["成员 3", "数据模型与存储", "第 4 章模型部分：数据模型与数据库设计",
         "ER 图、关系/文档/向量索引模式、分区分片/缓存/冷热分层策略、典型查询示例"],
        ["成员 4", "知识图谱与图数据库", "第 4 章图谱部分：知识图谱与 GraphRAG 检索流程",
         "本体 schema、三元组样例、图数据库选型对比、Cypher 查询样例、图谱权衡分析"],
        ["成员 5", "治理评估与路演", "第 6、7 章：治理/安全/隐私/伦理；评估与权衡；路演 PPT",
         "质量/元数据/血缘/权限/审计方案、评估指标与公开基准方案、权衡分析、汇报 PPT"],
    ]
    make_table(doc, role_headers, role_rows, widths=[2.0, 3.0, 5.0, 6.5])

    add_h1(doc, "二、排期（2026-11-12 至 2026-11-20）")
    add_body(doc, "排期按 D0–D8 排布，11-20 为终稿提交日并预留缓冲；每日结束前在小组内同步当日产出，各人按本表认领自己的任务。")

    sched_headers = ["日期", "阶段", "当日任务与交付物", "负责人"]
    sched_rows = [
        ["11-12 周四（D0）", "启动对齐", "确认选题与项目名「知枢 KnowHub」；建立文档目录与大纲；五人认领各自章节；收集公开数据集入口资料。", "全员"],
        ["11-13 周五（D1）", "需求与调研", "成员 1 完成需求初稿（功能/非功能、利益相关者）；成员 2/3/4/5 收集各自章节候选技术与公开数据集资料。", "成员 1 主笔，其余各自调研"],
        ["11-14 周六（D2）", "需求与架构", "成员 1 需求与数据分析定稿；成员 2 出总体架构与数据流初稿；成员 4 提交图谱本体草案；成员 5 列出治理与评估框架。", "成员 1/2/4/5"],
        ["11-15 周日（D3）", "模型与选型", "成员 3 完成 ER/文档/向量模型设计；成员 4 完成图模型与 Cypher 样例；成员 2 完成技术选型对比表。", "成员 3/4/2"],
        ["11-16 周一（D4）", "治理与评估", "成员 5 完成治理安全隐私与评估/权衡章节；成员 2 完成架构图、数据流图；成员 3/4 补齐典型查询场景。", "成员 5/2/3/4"],
        ["11-17 周二（D5）", "初稿提交", "各人提交本人章节稿件；成员 4 补 GraphRAG 双路召回流程；各人附本章参考文献；成员 1 核对数据假设与来源标注。", "全员"],
        ["11-18 周三（D6）", "校对与 PPT", "按目录顺序合并稿件，统一一致性、图表编号与文献格式；成员 5 出 PPT 初稿；完成分工贡献表。", "成员 5 主笔 PPT，全员提供素材"],
        ["11-19 周四（D7）", "彩排与预提交", "PPT 完善与路演彩排；准备问答预案；报告导出终稿；处理互查意见。", "全员"],
        ["11-20 周五（D8）", "终稿提交", "提交报告与 PPT；预留缓冲处理最后修改。", "全员"],
    ]
    make_table(doc, sched_headers, sched_rows, widths=[2.6, 2.2, 8.2, 3.5])

    add_h1(doc, "三、协作约定")
    for item in [
        "统一文档口径：场景名称、技术名词、数据规模假设以大纲与报告初稿为准，避免各章表述冲突。",
        "引用规范：外部事实与数据须标注来源；公开数据集与场景假设文本在报告中明确区分，不得虚构文献。",
        "每日同步：当日晚同步进度、阻塞项与次日计划；延期风险提前一天告知小组。",
        "评测基准：检索与问答评测在 DuReader、MS MARCO、DocVQA、ChartQA 公开子集上进行，不使用本地私有样例。",
    ]:
        p = doc.add_paragraph(style=None)
        p.paragraph_format.line_spacing = 1.5
        p.paragraph_format.first_line_indent = Pt(21)
        r = p.add_run("· " + item)
        set_run_font(r, CN_BODY, 10.5)

    doc.save(OUT)
    print("saved:", OUT)


if __name__ == "__main__":
    main()
